"""Looks for a newer release of the app on GitHub.

The app lives in a public GitHub repository, and every release is
published there. The GitHub API normally supplies the latest release.
The public release page can also identify it when the API is unavailable.

The module can also download the new version and put it in place of the
running one. That is done in two steps, because a running program cannot
replace its own file: the new file is written next to the old one and a
small helper swaps the two once the app has closed.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import Future
from dataclasses import dataclass
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path

from . import __version__, wininet

# The repository the releases are published in.
REPO_OWNER = "HaonanBian"
REPO_NAME = "BatteryTray"

# The endpoint that reports the latest release.
LATEST_RELEASE_URL = (
    f"https://api.github.com/repos/{REPO_OWNER}/{REPO_NAME}/releases/latest")

# The page a user can open to see the releases.
_RELEASES = f"https://github.com/{REPO_OWNER}/{REPO_NAME}/releases"
RELEASES_PAGE_URL = f"{_RELEASES}/latest"
_VERSION_PATTERN = r"[0-9]{1,9}\.[0-9]{1,9}\.[0-9]{1,9}"
_CACHE_SECONDS = 300
_MAX_COOLDOWN = 24 * 3600

# How long to wait for the answer of GitHub, in seconds. The check runs in
# the background, so a slow answer must not hold anything up.
TIMEOUT = 15

# The user agent that identifies the app. GitHub asks for one.
USER_AGENT = "BatteryTray"

# The variables the bootloader of the frozen program leaves for the
# programs it starts. A copy of the program that is started with them
# believes that its files are already unpacked and does not unpack them
# itself. The folder they point at belongs to the copy that is being
# replaced, and it is deleted when that copy exits, so the new copy dies
# with "Failed to load Python DLL". They are removed before it starts.
FROZEN_ENVIRONMENT = (
    "_MEIPASS",
    "_MEIPASS2",
    "_PYI_APPLICATION_HOME_DIR",
    "_PYI_ARCHIVE_FILE",
    "_PYI_PARENT_PROCESS_LEVEL",
    "_PYI_SPLASH_IPC",
)


def clean_environment(environment: dict[str, str] | None = None) -> dict[str, str]:
    """Returns an environment without the variables of the bootloader.

    The program is frozen with PyInstaller. Its bootloader unpacks the
    program into a folder in the temporary directory and tells the child
    process where that folder is. A program that is started later with
    that answer believes the folder is still there, skips the unpacking
    and fails to load its own Python runtime.
    """
    source = os.environ if environment is None else environment
    removed = {name.upper() for name in FROZEN_ENVIRONMENT}
    return {name: value for name, value in source.items()
            if name.upper() not in removed}


class UpdateError(Exception):
    """Something went wrong while looking for an update."""


class _RetryableError(UpdateError):
    """A temporary failure that can be retried without user intervention."""


_RETRYABLE_HTTP = (403, 408, 429, 500, 502, 503, 504)
# Make the first three download attempts back to back, then give the
# connection time to recover. The entries are delays before attempts 2–5.
_DOWNLOAD_DELAYS = (0, 0, 10, 30)


def retry_transient(operation, on_retry=None, *, delays=(2, 4)):
    """Run on the worker thread. Only temporary failures consume retries."""
    for attempt, delay in enumerate(delays, 1):
        try:
            return operation()
        except _RetryableError as exc:
            if on_retry is not None:
                try:
                    on_retry(attempt, str(exc))
                except Exception:
                    pass  # A closed progress window must not stop a download.
            if delay:
                time.sleep(delay)
    return operation()


@dataclass(frozen=True)
class Release:
    """One published release."""

    version: str
    url: str
    notes: str = ""
    # The file that can be downloaded, the name it is offered under and
    # where it can be fetched from.
    asset_name: str = ""
    asset_url: str = ""
    # The installer and the single file copy, so the user can pick the one
    # that fits the way the app was installed.
    setup_name: str = ""
    setup_url: str = ""
    # The plain executable, which is the only file that can replace the
    # running copy of the app.
    program_name: str = ""
    program_url: str = ""
    # The size of the file the update installs, in bytes. Zero when GitHub
    # did not say.
    asset_size: int = 0

    @property
    def download_url(self) -> str:
        """The page the update can be downloaded from."""
        return self.asset_url or self.url

    @property
    def update_url(self) -> str:
        """The file the automatic update installs."""
        return self.program_url

    @property
    def size_text(self) -> str:
        """The size of the download as one short line."""
        return size_text(self.asset_size)


def parse_version(text: str) -> tuple[int, ...]:
    """Turns a version string into a tuple of numbers.

    ``v1.2.0`` and ``1.2.0`` both become ``(1, 2, 0)``. A part that is
    not a number ends the comparison, so ``1.2.0-beta`` becomes
    ``(1, 2, 0)`` as well.
    """
    cleaned = str(text or "").strip().lstrip("vV").split("-", 1)[0]
    parts: list[int] = []
    for chunk in cleaned.split("."):
        digits = ""
        for char in chunk:
            if not char.isdigit():
                break
            digits += char
        if not digits:
            break
        parts.append(int(digits))
    return tuple(parts)


def is_newer(latest: str, current: str) -> bool:
    """Whether ``latest`` is a newer version than ``current``."""
    # Old clients compare the numeric part, so a 2.x install sees 3.0.0-beta.1.
    # Once on the beta, compare its sequence and allow the final 3.0.0 too.
    def key(text):
        number = parse_version(text)
        match = re.fullmatch(r"[vV]?\d+(?:\.\d+)*-beta\.(\d+)", text.strip(), re.I)
        return number, (0, int(match[1])) if match else (1, 0)

    return key(latest) > key(current)


def _find_asset(assets: list[dict], marker: str) -> tuple[str, str]:
    """Finds the file whose name contains the given marker.

    The marker is what tells the three files of a release apart: the
    installer carries ``Setup``, the single file copy carries ``.exe``
    and the portable archive carries ``portable``.
    """
    name, url, _size = _find_asset_entry(assets, marker)
    return name, url


def _find_asset_entry(assets: list[dict], marker: str) -> tuple[str, str, int]:
    """The name, the address and the size of the file with the marker."""
    for asset in assets:
        name = str(asset.get("name", ""))
        if marker.lower() in name.lower():
            return name, str(asset.get("browser_download_url", "")), _size_of(asset)
    return "", "", 0


def _size_of(asset: dict) -> int:
    """The size of a release file in bytes, or zero when it is unknown."""
    try:
        return max(0, int(asset.get("size") or 0))
    except (TypeError, ValueError):
        return 0


def size_text(size: int) -> str:
    """A size in bytes as the short form shown in the update window."""
    if not size:
        return ""
    megabytes = size / (1024 * 1024)
    if megabytes >= 1:
        return f"{megabytes:.1f} MB"
    kilobytes = size / 1024
    if kilobytes >= 1:
        return f"{kilobytes:.0f} KB"
    return f"{size} B"


def _find_program(assets: list[dict]) -> tuple[str, str]:
    """Finds the single file copy of the app.

    The portable archive holds the program in a folder, so it cannot be
    put in place of the running file. Only the plain executable can do
    that, which is why it is the one the update uses.
    """
    for asset in assets:
        name = str(asset.get("name", ""))
        if not name.lower().endswith(".exe"):
            continue
        if "setup" in name.lower() or "installer" in name.lower():
            continue
        return name, str(asset.get("browser_download_url", ""))
    return "", ""


def _find_program_entry(assets: list[dict]) -> tuple[str, str, int]:
    """The name, the address and the size of the single file copy."""
    for asset in assets:
        name = str(asset.get("name", ""))
        if not name.lower().endswith(".exe"):
            continue
        if "setup" in name.lower() or "installer" in name.lower():
            continue
        return name, str(asset.get("browser_download_url", "")), _size_of(asset)
    return "", "", 0


def _pick_asset(assets: list[dict]) -> tuple[str, str]:
    """Chooses the file that should be downloaded.

    The single file executable is preferred, because it can be replaced
    without going through the installation wizard. The portable archive
    comes next and the installer last.
    """
    name, url, _size = _pick_asset_entry(assets)
    return name, url


def _pick_asset_entry(assets: list[dict]) -> tuple[str, str, int]:
    """The name, the address and the size of the file the update installs."""
    name, url, size = _find_program_entry(assets)
    if name:
        return name, url, size
    for wanted in ("-portable.zip", ".exe"):
        name, url, size = _find_asset_entry(assets, wanted)
        if name:
            return name, url, size
    if assets:
        first = assets[0]
        return (str(first.get("name", "")),
                str(first.get("browser_download_url", "")), _size_of(first))
    return "", "", 0


def parse_release(payload: dict) -> Release:
    """Reads a release out of the answer of the GitHub API."""
    tag = str(payload.get("tag_name") or "")
    if not tag:
        raise UpdateError("GitHub 没有返回版本号")
    assets = payload.get("assets")
    if not isinstance(assets, list):
        assets = []
    asset_name, asset_url, asset_size = _pick_asset_entry(assets)
    setup_name, setup_url = _find_asset(assets, "Setup")
    program_name, program_url = _find_program(assets)
    return Release(
        version=tag,
        url=str(payload.get("html_url") or RELEASES_PAGE_URL),
        notes=str(payload.get("body") or ""),
        asset_name=asset_name,
        asset_url=asset_url,
        setup_name=setup_name,
        setup_url=setup_url,
        program_name=program_name,
        program_url=program_url,
        asset_size=asset_size,
    )


def _fetch_api(timeout: int) -> Release:
    """Keep transient retries for the API, except when GitHub says to wait."""

    try:
        response = wininet.open_url(
            LATEST_RELEASE_URL,
            headers={
                "Accept": "application/vnd.github+json",
                "User-Agent": USER_AGENT,
            },
            timeout=timeout,
        )
        try:
            if response.status != 200 or response.url != LATEST_RELEASE_URL:
                raise UpdateError("无法确认 GitHub 接口地址")
            body = b"".join(iter(lambda: response.read(), b""))
        finally:
            response.close()
    except wininet.HttpError as exc:
        if exc.code in (403, 429):
            raise
        error = _RetryableError if exc.code in _RETRYABLE_HTTP else UpdateError
        raise error(f"GitHub 返回了错误 {exc.code}") from exc
    except (wininet.UrlError, OSError) as exc:
        raise _RetryableError(f"连不上 GitHub：{exc}") from exc

    try:
        payload = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise _RetryableError("GitHub 的回答读不出来") from exc
    if not isinstance(payload, dict) or not isinstance(payload.get("tag_name"), str):
        raise UpdateError("GitHub 的回答不是预期的格式")
    tag = payload["tag_name"]
    if not re.fullmatch("v?" + _VERSION_PATTERN + r"(?:-beta\.[0-9]{1,9})?", tag):
        raise UpdateError("GitHub 版本号无效")
    # The API can also include a setup program, an archive and other tools.
    # Only the matching single-file build may replace the running executable.
    version = tag.removeprefix("v")
    allowed = (f"BatteryTray-{version}.exe", f"BatteryTray-Setup-{version}.exe",
               f"BatteryTray-{version}-portable.zip")
    assets = payload.get("assets")
    if isinstance(assets, list):
        payload["assets"] = [
            a for a in assets if isinstance(a, dict)
            and a.get("name") in allowed and a.get("state", "uploaded") == "uploaded"
            and a.get("browser_download_url") == f"{_RELEASES}/download/{tag}/{a['name']}"
        ]
    payload["html_url"] = f"{_RELEASES}/tag/{tag}"
    return parse_release(payload)


class _AssetLinks(HTMLParser):
    """Read only links from GitHub's attachment list, never the release notes."""

    def __init__(self):
        super().__init__()
        self.links = set()

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self.links.add(dict(attrs).get("href"))


def _fetch_page(timeout: int) -> Release:
    headers = {"User-Agent": USER_AGENT, "Accept": "text/html"}
    response = wininet.open_url(RELEASES_PAGE_URL, headers=headers, timeout=timeout)
    try:
        page = response.url
        match = re.fullmatch(re.escape(_RELEASES) + f"/tag/v({_VERSION_PATTERN})", page)
        if response.status != 200 or not match:
            raise UpdateError("无法确认正式版标签")
    finally:
        response.close()

    version = match[1]
    tag = f"v{version}"
    listing = f"{_RELEASES}/expanded_assets/{tag}"
    response = wininet.open_url(listing, headers=headers, timeout=timeout)
    try:
        if response.status != 200 or response.url != listing:
            raise UpdateError("无法确认发布附件来源")
        body = bytearray()
        while chunk := response.read():
            body.extend(chunk)
            if len(body) > 1024 * 1024:
                raise UpdateError("发布附件列表过大")
    finally:
        response.close()

    links = _AssetLinks()
    links.feed(body.decode("utf-8"))
    links.close()
    name = f"BatteryTray-{version}.exe"
    url = f"{_RELEASES}/download/{tag}/{name}"
    if url not in links.links and url.removeprefix("https://github.com") not in links.links:
        raise UpdateError("无法确认单文件更新包")
    return Release(tag, page, asset_name=name, asset_url=url, program_name=name, program_url=url)


def _retry_after(value: str, now: int) -> int:
    """Retry-After can be a delay or a GMT date. The frozen app omits email."""
    if re.fullmatch(r"[0-9]{1,10}", value):
        return now + int(value)
    try:
        _, day, month, year, clock, zone = value.split()
        if zone != "GMT":
            return 0
        months = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
        hour, minute, second = map(int, clock.split(":"))
        return int(datetime(int(year), months.index(month) + 1, int(day),
                            hour, minute, second, tzinfo=timezone.utc).timestamp())
    except (ValueError, OverflowError, OSError):
        return 0


def _limit_until(error: wininet.HttpError, now: int) -> int:
    headers = error.headers
    exhausted = headers.get("x-ratelimit-remaining") == "0"
    retry = _retry_after(headers.get("retry-after", ""), now)
    body = error.body.lower()
    if (error.code != 429 and not exhausted and not retry
            and b"rate limit exceeded" not in body and b"secondary rate limit" not in body):
        return 0  # A plain 403 is not evidence of an exhausted quota.
    reset = headers.get("x-ratelimit-reset", "")
    if exhausted and re.fullmatch(r"[0-9]{1,10}", reset):
        retry = max(retry, int(reset))
    return min(retry, now + _MAX_COOLDOWN) if retry > now else now + 60


class _ReleaseChecker:
    """Share a single check between startup, the tray and the main window."""

    def __init__(self):
        self._lock = threading.Lock()
        self._pending = None
        self._cached = None
        self._expires = 0
        self._until = 0

    def fetch(self, timeout, refresh, on_retry):
        with self._lock:
            pending = self._pending
            if pending is None:
                if not refresh and self._cached and time.time() < self._expires:
                    return self._cached
                self._cached = None  # A failed refresh must not reuse an older success.
                self._pending = request = Future()
        if pending is not None:
            return pending.result()

        try:
            release = self._check(timeout, on_retry)
            self._cached = release
            self._expires = time.time() + _CACHE_SECONDS
            if self._until:
                self._expires = min(self._expires, self._until)
            request.set_result(release)
            return release
        except BaseException as exc:
            request.set_exception(exc)
            raise
        finally:
            with self._lock:
                self._pending = None

    def _check(self, timeout, on_retry):
        # Only the deadline survives restart. Never trust a download URL from disk.
        from .config import config_dir

        path = Path(os.environ.get("LOCALAPPDATA") or config_dir().parent)
        path = path / config_dir().name / "github-api-until"
        now = int(time.time())
        if not self._until:
            try:
                with path.open("rb") as handle:
                    deadline = int(handle.read(32))
                if now < deadline <= now + _MAX_COOLDOWN:
                    self._until = deadline
            except (ValueError, OSError):
                pass
        if now >= self._until:
            self._until = 0
            try:
                return retry_transient(lambda: _fetch_api(timeout), on_retry)
            except wininet.HttpError as exc:
                self._until = _limit_until(exc, int(time.time()))
                reason = "GitHub 接口拒绝访问（403）"
                if self._until:
                    try:
                        path.parent.mkdir(parents=True, exist_ok=True)
                        path.write_text(str(self._until), encoding="ascii")
                    except OSError:
                        pass  # Still respect the cooldown in this process.
            except UpdateError as exc:
                reason = str(exc)
        if self._until:
            resume = time.strftime("%H:%M:%S", time.localtime(self._until))
            reason = f"GitHub 已限流，{resume} 后可重试"
        try:
            return _fetch_page(timeout)
        except (wininet.HttpError, wininet.UrlError, OSError, UpdateError, ValueError) as exc:
            raise UpdateError(f"{reason}。请查看发布页。") from exc


_checker = _ReleaseChecker()


def fetch_latest(timeout: int = TIMEOUT, *, refresh=False, on_retry=None) -> Release:
    """Explicit refreshes bypass successful results but respect the API cooldown."""
    return _checker.fetch(timeout, refresh, on_retry)


def check_for_update(current: str = __version__,
                     timeout: int = TIMEOUT, **options) -> Release | None:
    """Looks for a newer release.

    Returns the newer release, or ``None`` when the app is already up to
    date. Raises :class:`UpdateError` when the check itself failed.
    """
    release = fetch_latest(timeout=timeout, **options)
    if not is_newer(release.version, current):
        return None
    return release


# --------------------------------------------------------------------------
# Downloading and replacing the running copy
# --------------------------------------------------------------------------


def running_executable() -> Path | None:
    """The file the running copy of the app was started from.

    ``None`` when the app runs from the source instead of a built
    executable; there is nothing to replace in that case.
    """
    if not getattr(sys, "frozen", False):
        return None
    try:
        return Path(sys.executable).resolve()
    except (OSError, ValueError):
        return None


def _looks_like_program(path: Path) -> bool:
    """Says whether the file starts like a Windows program.

    A download can go wrong in a way that leaves a file of the right
    size behind, for example when the server answers with an error
    page. Such a file cannot be run, so it is caught here.
    """
    try:
        with path.open("rb") as handle:
            return handle.read(2) == b"MZ"
    except OSError:
        return False


def download_file(url: str, target: Path, progress=None,
                  timeout: int = 60, attempts: int = 1 + len(_DOWNLOAD_DELAYS),
                  on_retry=None) -> Path:
    """Downloads a file to the given path.

    The file is written next to the target first and moved into place
    afterwards, so a broken download never leaves a half written file
    behind.

    The connection to GitHub drops from time to time, so a download
    that breaks off is tried again. A file that is not a program is
    refused, because it cannot be run and there is no point in putting
    it in place of the running one.

    ``on_retry`` is called with the number of the attempt and the
    reason, so that the user can be told that the download is still
    going on.
    """
    if not url:
        raise UpdateError("没有下载地址")

    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)

    delays = (_DOWNLOAD_DELAYS[min(i, len(_DOWNLOAD_DELAYS) - 1)]
              for i in range(attempts - 1))
    try:
        return retry_transient(lambda: _download_once(url, target, progress, timeout),
                               on_retry, delays=delays)
    except _RetryableError as exc:
        raise UpdateError(f"下载失败：{exc}") from exc


def _download_once(url: str, target: Path, progress, timeout: int) -> Path:
    """Downloads the file once.

    Raises :class:`_RetryableError` when the attempt failed in a way
    that another attempt might fix.
    """
    # The temporary file sits in the same folder, so the move does not
    # cross a file system boundary.
    try:
        handle, temporary = tempfile.mkstemp(prefix="batterytray-download-",
                                             dir=str(target.parent))
    except OSError as exc:
        raise UpdateError(
            f"无法在程序目录写入文件：{exc}。"
            "请以管理员身份运行后再试") from exc
    os.close(handle)
    temporary_path = Path(temporary)

    try:
        response = wininet.open_url(url, headers={"User-Agent": USER_AGENT},
                                    timeout=timeout)
        total = response.length
        read = 0
        try:
            with open(temporary_path, "wb") as handle:
                while True:
                    chunk = response.read(256 * 1024)
                    if not chunk:
                        break
                    handle.write(chunk)
                    read += len(chunk)
                    if progress is not None:
                        progress(read, total)
        finally:
            response.close()
    except wininet.HttpError as exc:
        temporary_path.unlink(missing_ok=True)
        if exc.code in _RETRYABLE_HTTP:
            raise _RetryableError(f"服务器返回 {exc.code}") from exc
        raise UpdateError(f"下载失败：服务器返回 {exc.code}") from exc
    except (wininet.UrlError, ConnectionError, TimeoutError) as exc:
        temporary_path.unlink(missing_ok=True)
        raise _RetryableError(str(exc)) from exc
    except OSError as exc:
        temporary_path.unlink(missing_ok=True)
        raise UpdateError(f"保存文件失败：{exc}") from exc

    if total and read < total:
        temporary_path.unlink(missing_ok=True)
        raise _RetryableError("文件不完整")

    # A file that is not a program would break the app. This happens
    # when the server answers with something else than the file.
    if target.suffix.lower() == ".exe" and not _looks_like_program(
            temporary_path):
        temporary_path.unlink(missing_ok=True)
        raise UpdateError("下载失败：拿到的不是有效的程序文件")

    try:
        shutil.move(str(temporary_path), str(target))
    except OSError as exc:
        temporary_path.unlink(missing_ok=True)
        raise UpdateError(f"保存文件失败：{exc}") from exc
    return target


def _replace_script(target: Path, source: Path, backup: Path,
                    pid: int) -> Path:
    """Writes the script that swaps the old file for the new one.

    A running program cannot replace its own file, so the swap has to
    happen after the app has closed. The script waits for the process to
    be gone before it touches the files, and it starts the new copy
    afterwards.

    The old file is only put aside, never thrown away before the new one
    is in its place: when the swap goes wrong the old copy is moved back,
    because a user who cannot start the app has no way to fix that on
    their own.

    The new copy is started with ``start``, which lets it live on after
    the interpreter is gone. The helper runs without a window of its own,
    so this does not put anything on the screen.
    """
    folder = Path(tempfile.gettempdir()) / "batterytray-update"
    folder.mkdir(parents=True, exist_ok=True)
    script = folder / "replace.bat"
    # The list of the running programs is written to a file, because the
    # pipe of a command does not survive the quoting of a batch file.
    listing = folder / "tasks.txt"
    # The files are written as they are, without the extra carriage
    # return that writing text on Windows would add: a line that ends in
    # two of them confuses the command interpreter.
    script.write_text(
        "@echo off\r\n"
        # Wait until the running copy is really gone. The loop gives up
        # after about a minute and a half, so a stuck process cannot
        # block the update forever.
        "set waited=0\r\n"
        ":wait\r\n"
        f'tasklist /nh /fo csv /fi "PID eq {pid}" > "{listing}"\r\n'
        f'findstr /c:"\\"{pid}\\"" "{listing}" > nul\r\n'
        "if errorlevel 1 goto gone\r\n"
        "ping 127.0.0.1 -n 2 > nul\r\n"
        "set /a waited=waited+1\r\n"
        "if %waited% LSS 60 goto wait\r\n"
        ":gone\r\n"
        f'del /q "{listing}" > nul 2>nul\r\n'
        # Put the running copy aside. When that does not work, the old
        # copy is left where it is: an app that still works is better
        # than none.
        f'move /y "{target}" "{backup}" > nul 2>nul\r\n'
        f'if exist "{target}" goto done\r\n'
        # Move the new copy into its place.
        f'move /y "{source}" "{target}" > nul 2>nul\r\n'
        # Without the new file the old one has to come back, otherwise
        # the user is left without the app.
        f'if not exist "{target}" goto restore\r\n'
        # The new copy must not inherit the answers of the bootloader of
        # the running copy: they point at the folder that was unpacked
        # for it, and that folder is deleted when it exits.
        + "".join(f'set "{name}="\r\n' for name in FROZEN_ENVIRONMENT)
        # The new copy is only started when the swap worked. It must not be
        # started from a window of its own: a batch file that is opened with
        # ``start`` is run by a command interpreter that stays open
        # afterwards, and the user is left with a black window.
        + f'start "" "{target}"\r\n'
        # The old file is kept for a while, in case the new one fails.
        "ping 127.0.0.1 -n 3 > nul\r\n"
        f'del /q "{backup}" > nul 2>nul\r\n'
        "goto done\r\n"
        ":restore\r\n"
        f'move /y "{backup}" "{target}" > nul 2>nul\r\n'
        ":done\r\n"
        # The folder itself is left for the new copy to sweep up: a
        # running batch file cannot remove the folder it is read from.
        "del \"%~f0\"\r\n"
        "exit /b 0\r\n",
        encoding="mbcs", errors="replace", newline="")
    return script


def remove_helper_folder() -> None:
    """Removes what an earlier update left in the temporary folder.

    The helper cannot delete the folder it is read from, so the copy that
    it started does it: by the time the program runs, nothing needs the
    folder any more.
    """
    folder = Path(tempfile.gettempdir()) / "batterytray-update"
    try:
        shutil.rmtree(folder)
    except OSError:
        pass


def _folder_can_be_written(folder: Path) -> bool:
    """Says whether a new file may be put into the given folder.

    The check is done by really writing a small file, because the
    rights of the folder can be more strict than what the system
    reports.
    """
    handle = None
    probe = None
    try:
        handle, name = tempfile.mkstemp(prefix="batterytray-write-",
                                        dir=str(folder))
        os.close(handle)
        handle = None
        probe = Path(name)
        probe.unlink()
        probe = None
        return True
    except OSError:
        return False
    finally:
        if handle is not None:
            os.close(handle)
        if probe is not None:
            try:
                probe.unlink()
            except OSError:
                pass


def apply_update(source: Path, target: Path | None = None) -> bool:
    """Puts the downloaded file in place of the running copy.

    The app is closed by the caller first. The swap itself is done by a
    small helper, because the running program still holds its own file
    open for a moment after it closes.
    """
    if target is None:
        target = running_executable()
    if target is None:
        raise UpdateError("这个版本不是单独的可执行文件，无法自动更新")

    source = Path(source)
    target = Path(target)
    if not source.is_file():
        raise UpdateError("下载的文件不见了")

    # The new file has to be a program. A download can deliver an error
    # page or a wrapper around the file instead of the program itself
    # (that is what happened to the 1.3.1 release), and a file like that
    # cannot be started. It would take the place of the working copy and
    # leave the user without any app at all, so it is refused here.
    if not _looks_like_program(source):
        raise UpdateError("下载的文件不是有效的程序文件，更新已取消")

    # The new file has to be written next to the running one. When the
    # program sits in a folder that only the administrator may write
    # to, the swap cannot work. That is worth saying, because the
    # program would otherwise close and nothing would happen.
    if not _folder_can_be_written(target.parent):
        raise UpdateError(
            "没有权限修改程序所在文件夹，请以管理员身份运行后再试，"
            "或到下载页面手动替换")

    backup = target.with_suffix(target.suffix + ".old")
    try:
        script = _replace_script(target, source, backup, os.getpid())
        subprocess.Popen(["cmd.exe", "/c", str(script)], cwd=str(script.parent),
                         env=clean_environment(),
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError) as exc:
        # A sharing violation can clear while the staged file stays intact.
        # A successful launch must never be repeated.
        if getattr(exc, "winerror", None) in (32, 33, 170):
            raise _RetryableError(f"更新程序暂时被占用：{exc}") from exc
        raise UpdateError(f"无法启动更新程序：{exc}") from exc
    return True

