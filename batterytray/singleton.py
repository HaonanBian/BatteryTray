"""Single-instance guard using a named mutex."""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt

MUTEX_NAME = "Local\\BatteryTray-single-instance"
SHOW_EVENT_NAME = "Local\\BatteryTray-show-window"
ERROR_ALREADY_EXISTS = 183
EVENT_MODIFY_STATE = 0x0002
SW_SHOWNORMAL = 1


def request_show() -> bool:
    """Asks the copy that is already running to bring its window up.

    Returns ``False`` when no copy is listening, for instance because the
    running one is an older build without the event.
    """
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenEventW.restype = wt.HANDLE
    kernel32.OpenEventW.argtypes = [wt.DWORD, wt.BOOL, ctypes.c_wchar_p]
    kernel32.SetEvent.argtypes = [wt.HANDLE]
    kernel32.CloseHandle.argtypes = [wt.HANDLE]

    handle = kernel32.OpenEventW(EVENT_MODIFY_STATE, False, SHOW_EVENT_NAME)
    if not handle:
        return False
    try:
        return bool(kernel32.SetEvent(handle))
    finally:
        kernel32.CloseHandle(handle)


def raise_window(title: str) -> bool:
    """Shows the top-level window called *title*, if there is one.

    The window of the running copy exists even while it sits in the tray, so
    this works with builds that do not know about the event yet.
    """
    user32 = ctypes.windll.user32
    found: list[int] = []
    callback_type = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)

    def callback(hwnd, _lparam):
        length = user32.GetWindowTextLengthW(hwnd)
        if length:
            buffer = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buffer, length + 1)
            if buffer.value == title:
                found.append(hwnd)
        return True

    user32.EnumWindows(callback_type(callback), 0)
    for hwnd in found:
        user32.ShowWindow(hwnd, SW_SHOWNORMAL)
        user32.SetForegroundWindow(hwnd)
    return bool(found)


def show_running_instance() -> bool:
    """Answers a second launch by showing the copy that is already running."""
    if request_show():
        return True
    if raise_window("BatteryTray"):
        return True
    ctypes.windll.user32.MessageBoxW(
        None,
        "BatteryTray 已经在运行。\n如果在托盘区没有看到它的图标，"
        "请从托盘的展开箭头里找到它。",
        "BatteryTray",
        0x40,
    )
    return False


def acquire() -> "SingleInstance | None":
    """Tries to become the only running instance.

    Returns ``None`` when another instance already holds the mutex.
    """
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.restype = wt.HANDLE
    kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wt.BOOL, ctypes.c_wchar_p]
    kernel32.CloseHandle.argtypes = [wt.HANDLE]

    handle = kernel32.CreateMutexW(None, True, MUTEX_NAME)
    if not handle:
        return None
    if ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
        kernel32.CloseHandle(handle)
        return None
    return SingleInstance(handle, kernel32)


class SingleInstance:
    """Holds the mutex for as long as the app runs."""

    def __init__(self, handle: wt.HANDLE, kernel32):
        self._handle = handle
        self._kernel32 = kernel32
        kernel32.CreateEventW.restype = wt.HANDLE
        kernel32.CreateEventW.argtypes = [
            ctypes.c_void_p,
            wt.BOOL,
            wt.BOOL,
            ctypes.c_wchar_p,
        ]
        self._show_event = kernel32.CreateEventW(
            None, False, False, SHOW_EVENT_NAME
        )
        kernel32.WaitForSingleObject.argtypes = [wt.HANDLE, wt.DWORD]
        kernel32.SetEvent.argtypes = [wt.HANDLE]

    def wait_show(self, seconds: float | None = None) -> bool:
        """Wait for a show request or shutdown, optionally with a timeout."""
        if not self._show_event:
            return False
        timeout = 0xFFFFFFFF if seconds is None else int(seconds * 1000)
        return self._kernel32.WaitForSingleObject(self._show_event, timeout) == 0

    def wake_listener(self) -> None:
        """Unblock the listener before closing its handle."""
        if self._show_event:
            self._kernel32.SetEvent(self._show_event)

    def release(self) -> None:
        """Releases the mutex and closes the handle."""
        if self._show_event:
            self._kernel32.CloseHandle(self._show_event)
            self._show_event = 0
        if self._handle:
            self._kernel32.CloseHandle(self._handle)
            self._handle = None

    def __enter__(self) -> "SingleInstance":
        return self

    def __exit__(self, *exc: object) -> None:
        self.release()
