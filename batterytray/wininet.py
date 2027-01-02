"""HTTP through the WinINet API, so the program does not ship OpenSSL.

Python's ``urllib`` pulls in the whole TLS stack, and ``libssl`` plus
``libcrypto`` are two megabytes of the executable. Windows already has a
TLS client in ``wininet.dll``, so the update check and the download of a
new version go through that instead of through OpenSSL.

The module exposes one function, :func:`open_url`, that behaves like the
part of :func:`urllib.request.urlopen` the app uses: it returns a small
response object whose :meth:`read` delivers the body in pieces.
"""

from __future__ import annotations

import ctypes
import re
from ctypes import wintypes


class UrlError(Exception):
    """The connection could not be made; the caller may retry."""


class HttpError(Exception):
    """The server answered, but with an error status."""

    def __init__(self, code: int, headers: dict[str, str] | None = None,
                 body: bytes = b""):
        super().__init__(f"HTTP {code}")
        self.code = code
        self.headers = {name.lower(): str(value).strip()
                        for name, value in (headers or {}).items()}
        self.body = body


INTERNET_OPEN_TYPE_PRECONFIG = 0
INTERNET_SERVICE_HTTP = 3
INTERNET_FLAG_RELOAD = 0x80000000
INTERNET_FLAG_NO_CACHE_WRITE = 0x04000000
INTERNET_FLAG_SECURE = 0x00800000

HTTP_QUERY_STATUS_CODE = 19
HTTP_QUERY_CONTENT_LENGTH = 5
HTTP_QUERY_CUSTOM = 65535
HTTP_QUERY_FLAG_NUMBER = 0x20000000

INTERNET_OPTION_CONNECT_TIMEOUT = 2
INTERNET_OPTION_RECEIVE_TIMEOUT = 6
INTERNET_OPTION_SEND_TIMEOUT = 5
INTERNET_OPTION_URL = 34

DEFAULT_HTTPS_PORT = 443


class Response:
    """A body being read from a WinINet request."""

    def __init__(self, session, connect, request, status, length):
        self._session = session
        self._connect = connect
        self._request = request
        self.status = status
        self.length = length
        self.url = _effective_url(request)
        self._closed = False

    def read(self, size: int = 65536) -> bytes:
        try:
            return _read(self._request, size)
        except UrlError:
            self.close()
            raise

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        _wininet.dll.InternetCloseHandle(self._request)
        _wininet.dll.InternetCloseHandle(self._connect)
        _wininet.dll.InternetCloseHandle(self._session)


class _WinInet:
    """Lazy wrappers around wininet.dll."""

    def __init__(self):
        self._dll = None

    @property
    def dll(self):
        if self._dll is None:
            dll = ctypes.WinDLL("wininet", use_last_error=True)
            dll.InternetOpenW.argtypes = [
                wintypes.LPCWSTR, wintypes.DWORD, wintypes.LPCWSTR,
                wintypes.LPCWSTR, wintypes.DWORD]
            dll.InternetOpenW.restype = wintypes.HANDLE
            dll.InternetConnectW.argtypes = [
                wintypes.HANDLE, wintypes.LPCWSTR, wintypes.WORD,
                wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                wintypes.DWORD, ctypes.c_size_t]
            dll.InternetConnectW.restype = wintypes.HANDLE
            dll.HttpOpenRequestW.argtypes = [
                wintypes.HANDLE, wintypes.LPCWSTR, wintypes.LPCWSTR,
                wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.LPCWSTR,
                wintypes.DWORD, ctypes.c_size_t]
            dll.HttpOpenRequestW.restype = wintypes.HANDLE
            dll.HttpSendRequestW.argtypes = [
                wintypes.HANDLE, wintypes.LPCWSTR, wintypes.DWORD,
                wintypes.LPCWSTR, wintypes.DWORD]
            dll.HttpSendRequestW.restype = wintypes.BOOL
            dll.HttpQueryInfoW.argtypes = [
                wintypes.HANDLE, wintypes.DWORD, ctypes.c_void_p,
                wintypes.LPDWORD, wintypes.LPDWORD]
            dll.HttpQueryInfoW.restype = wintypes.BOOL
            dll.InternetReadFile.argtypes = [
                wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD,
                wintypes.LPDWORD]
            dll.InternetReadFile.restype = wintypes.BOOL
            dll.InternetSetOptionW.argtypes = [
                wintypes.HANDLE, wintypes.DWORD, ctypes.c_void_p,
                wintypes.DWORD]
            dll.InternetSetOptionW.restype = wintypes.BOOL
            dll.InternetQueryOptionW.argtypes = [
                wintypes.HANDLE, wintypes.DWORD, ctypes.c_void_p,
                wintypes.LPDWORD]
            dll.InternetQueryOptionW.restype = wintypes.BOOL
            dll.InternetCloseHandle.argtypes = [wintypes.HANDLE]
            dll.InternetCloseHandle.restype = wintypes.BOOL
            self._dll = dll
        return self._dll


_wininet = _WinInet()


def _split(url: str) -> tuple[bool, str, int, str]:
    """Splits an ``https://host[:port]/path`` URL into its parts."""
    match = re.match(r"^(https?)://([^/:]+)(?::(\d+))?(/.*)?$", url, re.IGNORECASE)
    if not match:
        raise UrlError(f"无法识别的地址：{url}")
    scheme, host, port, path = match.groups()
    secure = scheme.lower() == "https"
    if port is None:
        port = DEFAULT_HTTPS_PORT if secure else 80
    else:
        port = int(port)
    if not path:
        path = "/"
    return secure, host, port, path


def _query_number(request, level: int) -> int:
    value = wintypes.DWORD(0)
    size = wintypes.DWORD(ctypes.sizeof(value))
    if _wininet.dll.HttpQueryInfoW(request, level | HTTP_QUERY_FLAG_NUMBER,
                                   ctypes.byref(value), ctypes.byref(size),
                                   None):
        return int(value.value)
    return 0


def _effective_url(request) -> str:
    """The URL after redirects. An unknown destination must fail validation."""
    value = ctypes.create_unicode_buffer(4096)
    size = wintypes.DWORD(ctypes.sizeof(value))
    if _wininet.dll.InternetQueryOptionW(request, INTERNET_OPTION_URL, value,
                                         ctypes.byref(size)):
        return value.value
    return ""


def _read(request, size: int) -> bytes:
    buffer = ctypes.create_string_buffer(size)
    read = wintypes.DWORD(0)
    if not _wininet.dll.InternetReadFile(request, buffer, size, ctypes.byref(read)):
        raise UrlError(f"WinINet 读文件失败 {ctypes.get_last_error()}")
    return buffer.raw[:read.value]


def _http_error(request, status: int) -> HttpError:
    if status not in (403, 429):
        return HttpError(status)
    headers = {}
    for name in ("x-ratelimit-remaining", "x-ratelimit-reset", "retry-after"):
        # HTTP_QUERY_CUSTOM takes the header name and returns its value in place.
        value = ctypes.create_unicode_buffer(name, 256)
        size = wintypes.DWORD(ctypes.sizeof(value))
        if _wininet.dll.HttpQueryInfoW(request, HTTP_QUERY_CUSTOM, value,
                                       ctypes.byref(size), None):
            headers[name] = value.value.strip()
    body = b""
    if (status == 403 and headers.get("x-ratelimit-remaining") != "0"
            and not headers.get("retry-after")):
        # Some secondary limits are only identified in GitHub's JSON message.
        try:
            while len(body) < 4096:
                chunk = _read(request, 4096 - len(body))
                if not chunk:
                    break
                body += chunk
        except UrlError:
            pass  # Keep the original HTTP status even if the body is unavailable.
    return HttpError(status, headers, body)


def open_url(url: str, headers: dict | None = None, timeout: int = 15) -> Response:
    """Opens *url* and returns a :class:`Response` to read from.

    Raises :class:`UrlError` when the connection cannot be made and
    :class:`HttpError` when the server answered with an error status.
    """
    secure, host, port, path = _split(url)

    flags = INTERNET_FLAG_RELOAD | INTERNET_FLAG_NO_CACHE_WRITE
    if secure:
        flags |= INTERNET_FLAG_SECURE

    session = _wininet.dll.InternetOpenW("BatteryTray", INTERNET_OPEN_TYPE_PRECONFIG,
                                         None, None, 0)
    if not session:
        raise UrlError(f"WinINet 打不开 {ctypes.get_last_error()}")

    try:
        milliseconds = ctypes.c_int(max(timeout, 1) * 1000)
        for option in (INTERNET_OPTION_CONNECT_TIMEOUT,
                       INTERNET_OPTION_RECEIVE_TIMEOUT,
                       INTERNET_OPTION_SEND_TIMEOUT):
            _wininet.dll.InternetSetOptionW(session, option,
                                            ctypes.byref(milliseconds),
                                            ctypes.sizeof(milliseconds))

        connect = _wininet.dll.InternetConnectW(session, host, port, None, None,
                                                INTERNET_SERVICE_HTTP, 0, 0)
        if not connect:
            raise UrlError(f"WinINet 连不上 {host} {ctypes.get_last_error()}")

        request = None
        try:
            request = _wininet.dll.HttpOpenRequestW(
                connect, "GET", path, "HTTP/1.1", None, None, flags, 0)
            if not request:
                raise UrlError(f"WinINet 打不开请求 {ctypes.get_last_error()}")

            header_text = None
            if headers:
                header_text = "\r\n".join(f"{name}: {value}"
                                          for name, value in headers.items()) \
                    + "\r\n"

            # The wide API requires an explicit length in UTF-16 code units.
            header_length = len(header_text.encode("utf-16-le")) // 2 if header_text else 0
            sent = _wininet.dll.HttpSendRequestW(
                request, header_text, header_length, None, 0)
            if not sent:
                raise UrlError(f"WinINet 请求失败 {ctypes.get_last_error()}")

            status = _query_number(request, HTTP_QUERY_STATUS_CODE)
            if status >= 400:
                raise _http_error(request, status)

            length = _query_number(request, HTTP_QUERY_CONTENT_LENGTH)
            return Response(session, connect, request, status, length)
        except BaseException:
            if request:
                _wininet.dll.InternetCloseHandle(request)
            _wininet.dll.InternetCloseHandle(connect)
            raise
    except BaseException:
        _wininet.dll.InternetCloseHandle(session)
        raise
