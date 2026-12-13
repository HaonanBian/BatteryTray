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

    def __init__(self, code: int):
        super().__init__(f"HTTP {code}")
        self.code = code


INTERNET_OPEN_TYPE_PRECONFIG = 0
INTERNET_SERVICE_HTTP = 3
INTERNET_FLAG_RELOAD = 0x80000000
INTERNET_FLAG_NO_CACHE_WRITE = 0x04000000
INTERNET_FLAG_SECURE = 0x00800000

HTTP_QUERY_STATUS_CODE = 19
HTTP_QUERY_CONTENT_LENGTH = 5
HTTP_QUERY_FLAG_NUMBER = 0x20000000

INTERNET_OPTION_CONNECT_TIMEOUT = 2
INTERNET_OPTION_RECEIVE_TIMEOUT = 6
INTERNET_OPTION_SEND_TIMEOUT = 5

DEFAULT_HTTPS_PORT = 443


class Response:
    """A body being read from a WinINet request."""

    def __init__(self, session, connect, request, status, length):
        self._session = session
        self._connect = connect
        self._request = request
        self.status = status
        self.length = length
        self._closed = False

    def read(self, size: int = 65536) -> bytes:
        buffer = ctypes.create_string_buffer(size)
        read = wintypes.DWORD(0)
        ok = _wininet.dll.InternetReadFile(self._request, buffer, size, ctypes.byref(read))
        if not ok:
            self.close()
            raise UrlError(f"WinINet 读文件失败 {ctypes.get_last_error()}")
        if read.value == 0:
            return b""
        return buffer.raw[: read.value]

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

            sent = _wininet.dll.HttpSendRequestW(
                request, header_text, -1 if header_text else 0, None, 0)
            if not sent:
                code = ctypes.get_last_error()
                _wininet.dll.InternetCloseHandle(request)
                raise UrlError(f"WinINet 请求失败 {code}")

            status = _query_number(request, HTTP_QUERY_STATUS_CODE)
            length = _query_number(request, HTTP_QUERY_CONTENT_LENGTH)
            if status >= 400:
                _wininet.dll.InternetCloseHandle(request)
                _wininet.dll.InternetCloseHandle(connect)
                _wininet.dll.InternetCloseHandle(session)
                raise HttpError(status)

            return Response(session, connect, request, status, length)
        except BaseException:
            if request is not None:
                _wininet.dll.InternetCloseHandle(request)
            _wininet.dll.InternetCloseHandle(connect)
            raise
    except BaseException:
        _wininet.dll.InternetCloseHandle(session)
        raise
