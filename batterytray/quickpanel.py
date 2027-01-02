"""The popup that opens from the tray.

The tray itself shows one ring-shaped device icon per device. Clicking any of
those icons opens this slightly larger list: the same ring icon, the device
name, its connection state and the exact percentage. The rows are stacked
vertically, with a separator between them.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import time
import tkinter as tk
from tkinter import font as tkfont

from PIL import ImageTk

from .dpi import scale_pixels
from .dwm import apply_rounded_corners, frame_handle
from .icon import build_device_icon
from .runtime import runtime_text
from .widgets import BG, BG_CARD_HOVER, BG_DIVIDER, FG, FG_MUTED, GlassButton

user32 = ctypes.WinDLL("user32", use_last_error=True)

# The hook handles and the callback parameters are 64 bit, so the signatures
# have to be declared; the defaults would truncate them.
user32.CallNextHookEx.argtypes = [
    ctypes.c_void_p, ctypes.c_int, wt.WPARAM, wt.LPARAM]
user32.CallNextHookEx.restype = ctypes.c_longlong
user32.SetWindowsHookExW.argtypes = [
    ctypes.c_int, ctypes.c_void_p, wt.HINSTANCE, wt.DWORD]
user32.SetWindowsHookExW.restype = wt.HHOOK
user32.UnhookWindowsHookEx.argtypes = [wt.HHOOK]
user32.UnhookWindowsHookEx.restype = wt.BOOL

WH_MOUSE_LL = 14
WM_LBUTTONDOWN = 0x0201
_BUTTON_DOWN = (WM_LBUTTONDOWN, 0x0204, 0x0207, 0x020B)

# The panel uses the palette of the main window, so that it does not look
# like a window of a different program.
PANEL_BG = BG
PANEL_BORDER = BG_DIVIDER
DIVIDER = BG_DIVIDER
FG = FG
MUTED = FG_MUTED
CHARGING = "#8FC3DF"

# The colour of a row while the pointer is over it.
ROW_HOVER = BG_CARD_HOVER

PANEL_WIDTH = 340
# Leave a fixed column for the percentage, including the widest 100% reading.
TIME_RIGHT_MARGIN = 72
ROW_HEIGHT = 58
ICON_SIZE = 38


class MouseWatcher:
    """Watches the mouse with a global hook.

    Keep the press position so that moving back over the popup cannot
    change the result. Only the Tk event loop may touch the widgets.
    """

    def __init__(self):
        self._click = None
        self._hook = None
        self._procedure = None
        self._hook_type = ctypes.WINFUNCTYPE(
            ctypes.c_longlong, ctypes.c_int, wt.WPARAM, wt.LPARAM)

    def start(self) -> None:
        if self._hook is not None:
            return

        def hook(code, wparam, lparam):
            if code >= 0 and wparam in _BUTTON_DOWN:
                point = wt.POINT.from_address(lparam)
                self._click = (point.x, point.y, wparam)
            return user32.CallNextHookEx(self._hook, code, wparam, lparam)

        self._procedure = self._hook_type(hook)
        self._hook = user32.SetWindowsHookExW(
            WH_MOUSE_LL, ctypes.cast(self._procedure, ctypes.c_void_p),
            None, 0)
        if not self._hook:
            self._procedure = None

    def stop(self) -> None:
        self._click = None
        if self._hook is not None:
            user32.UnhookWindowsHookEx(self._hook)
            self._hook = None
            self._procedure = None

    def take_click(self) -> tuple[int, int, int] | None:
        click, self._click = self._click, None
        return click


def pick_number_family(root: tk.Misc) -> str:
    """The display face for the percentage."""
    available = set(tkfont.families(root))
    for name in ("Segoe UI Variable Display Light", "Segoe UI Light",
                 "Segoe UI", "Tahoma"):
        if name in available:
            return name
    return "TkDefaultFont"


class DeviceRow(tk.Frame):
    """One device in the popup: ring icon, name, status and percentage."""

    def __init__(self, master: tk.Misc, family: str, number_family: str,
                 dpi: float, on_open=None):
        s = lambda px: scale_pixels(px, dpi)  # noqa: E731
        super().__init__(master, bg=PANEL_BG,
                         width=s(PANEL_WIDTH), height=s(ROW_HEIGHT))
        self.pack_propagate(False)
        self.family = family
        self.number_family = number_family
        self.dpi = dpi
        self.on_open = on_open
        self._original_name = ""
        self._full_name = ""
        self._kind = "device"
        self._icon_photo = None
        self._icon_key = None
        self._hover = False

        self._name_font = (family, -s(13), "bold")
        self._status_font = (family, -s(10))
        self._percent_font = (number_family, -s(19))
        self._icon_font = ("Segoe MDL2 Assets", -s(12))

        self.icon_label = tk.Label(self, bg=PANEL_BG, bd=0)
        self.icon_label.place(x=s(10), y=s(10))

        self.name_label = tk.Label(
            self, text="", bg=PANEL_BG, fg=FG, font=self._name_font,
            anchor="w")
        self.name_label.place(x=s(58), y=s(8), anchor="nw")

        self.state_label = tk.Label(
            self, text="", bg=PANEL_BG, fg=MUTED, font=self._status_font,
            anchor="w")
        self.state_label.place(x=s(58), y=s(31), anchor="nw")

        self.percent_label = tk.Label(
            self, text="--", bg=PANEL_BG, fg=FG, font=self._percent_font,
            anchor="e")
        self.percent_label.place(relx=1.0, x=-s(14), y=s(8), anchor="ne")

        self.runtime_label = tk.Label(
            self, text="", bg=PANEL_BG, fg=MUTED, font=self._status_font,
            anchor="e")

        for widget in (self, *self.winfo_children()):
            widget.bind("<Double-Button-1>", self._open_main)
            widget.bind("<Enter>", self._enter)
            widget.bind("<Leave>", self._leave)

    # ------------------------------------------------------------------
    # Hover
    # ------------------------------------------------------------------

    def _fill(self) -> str:
        return ROW_HOVER if self._hover else PANEL_BG

    def _enter(self, _event=None) -> None:
        if self._hover:
            return
        self._hover = True
        for widget in (self, *self.winfo_children()):
            widget.configure(bg=self._fill())

    def _leave(self, _event=None) -> None:
        if not self._hover:
            return
        self._hover = False
        for widget in (self, *self.winfo_children()):
            widget.configure(bg=PANEL_BG)

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------

    def _open_main(self, _event=None) -> None:
        if self.on_open is not None:
            self.on_open()

    # ------------------------------------------------------------------
    # Content
    # ------------------------------------------------------------------

    def update(self, device, *, show_runtime: bool = True) -> None:
        """Refreshes the row with a new reading."""
        self._original_name = getattr(device, "original_name", device.name)
        self._full_name = device.name
        self._kind = getattr(device, "kind", "device")

        size = scale_pixels(ICON_SIZE, self.dpi)
        key = (self._kind, size, device.percent, device.charging)
        if key != self._icon_key:
            # The old picture is dropped here and not left to the garbage
            # collector: its finalizer calls back into tkinter, and doing
            # that from inside another tkinter call ends the process with
            # an access violation. Releasing it here keeps the call on a
            # path where tkinter is not busy.
            self._icon_photo = None
            self._icon_photo = ImageTk.PhotoImage(
                build_device_icon(self._kind, device.percent,
                                  device.charging, device.connected, size=size))
            self._icon_key = key
        self.icon_label.configure(image=self._icon_photo)

        if device.percent is None:
            value, color = "--", MUTED
        else:
            value = f"{device.percent}%"
            color = FG
        self.percent_label.configure(text=value, fg=color)

        full = device.can_track_charge and device.percent == 100
        if not device.connected:
            text, state_color = "未连接", MUTED
        elif full:
            text = device.connection if device.connection in ("USB", "有线连接") else "已连接"
            state_color = MUTED
        elif device.charging:
            text, state_color = "充电中", CHARGING
        else:
            # A device without a level is still there; the line says how it
            # is connected rather than calling it missing.
            text, state_color = device.subtitle, MUTED
        self.state_label.configure(text=text, fg=state_color)
        self._clip_name()
        if full:
            self._set_runtime("已充满", CHARGING)
        else:
            self._set_runtime(runtime_text(device) if show_runtime else "")

    def _set_runtime(self, text: str, color: str = MUTED) -> None:
        """Keep the last character in the same column as other rows and updates."""
        self.runtime_label.configure(text=text, fg=color)
        if not text:
            self.runtime_label.place_forget()
            return
        self.runtime_label.place(relx=1.0, x=-scale_pixels(TIME_RIGHT_MARGIN, self.dpi),
                                 y=scale_pixels(31, self.dpi), anchor="ne")

    def destroy(self) -> None:
        """Releases the icon before the row itself goes away.

        The picture belongs to this row and its finalizer calls back into
        tkinter. Dropping it here means it is gone while the interpreter
        is still there, instead of during some later call that happens to
        trigger a garbage collection.
        """
        self._icon_photo = None
        super().destroy()

    def _clip_name(self) -> None:
        """Keeps a long name inside the row, before the percentage."""
        room = scale_pixels(PANEL_WIDTH - 58 - 64, self.dpi)
        measure = tkfont.Font(root=self, font=self._name_font)
        if measure.measure(self._full_name) <= room:
            self.name_label.configure(text=self._full_name)
            return
        for length in range(len(self._full_name) - 1, 0, -1):
            candidate = self._full_name[:length] + "…"
            if measure.measure(candidate) <= room:
                self.name_label.configure(text=candidate)
                return
        self.name_label.configure(text="…")


class QuickPanel(tk.Toplevel):
    """The vertical device list shown when a tray icon is clicked.

    The popup deliberately has no heading. Optional shortcuts at the bottom
    lead to the main window and settings dialog.
    """

    def __init__(self, master: tk.Misc, on_open=None, *, on_settings=None,
                 show_main_button: bool = True,
                 show_settings_button: bool = True):
        super().__init__(master)

        self.dpi = master.dpi
        self.family = master.family
        self.number_family = pick_number_family(self)
        self.on_open = on_open
        self.on_settings = on_settings
        self._rows: list[DeviceRow] = []
        self._visible = False
        self._watch_id = None
        self._outside_press = None
        self._watcher = MouseWatcher()

        self.overrideredirect(True)
        # The panel is not kept above the other windows of the desktop.
        # It is raised when it opens, and after that it is an ordinary
        # window: the user may put another window over it.
        self.configure(bg=PANEL_BORDER)
        self.title("BatteryTray 电量")
        self.withdraw()

        self.rows_frame = tk.Frame(self, bg=PANEL_BG)
        self.rows_frame.pack(fill="both", expand=True, padx=1, pady=1)

        self.footer = tk.Frame(self, bg=PANEL_BG)
        self.main_button = GlassButton(
            self.footer, "主窗口", self.family, self.dpi,
            command=self._open_main, background=PANEL_BG)
        self.settings_button = GlassButton(
            self.footer, "设置", self.family, self.dpi,
            command=self._open_settings, background=PANEL_BG)
        self.set_action_visibility(show_main_button=show_main_button,
                                   show_settings_button=show_settings_button)

        for widget in (self, self.rows_frame):
            widget.bind("<Button-1>", lambda _event: "break")

        self.protocol("WM_DELETE_WINDOW", self.hide)

    # ------------------------------------------------------------------
    # Content
    # ------------------------------------------------------------------

    def _open_main(self) -> None:
        """Closes the panel and opens the main window."""
        self.hide()
        if self.on_open is not None:
            self.on_open()

    def _open_settings(self) -> None:
        """Closes the panel and opens the settings dialog."""
        self.hide()
        if self.on_settings is not None:
            self.on_settings()

    def set_action_visibility(self, *, show_main_button: bool,
                              show_settings_button: bool) -> None:
        """Changes which shortcuts are shown in the panel footer."""
        if show_main_button or show_settings_button:
            self.footer.pack(fill="x", padx=1, pady=(0, 1))
        else:
            self.footer.pack_forget()

        padx = scale_pixels(12, self.dpi)
        pady = scale_pixels(7, self.dpi)
        if show_main_button:
            self.main_button.pack(side="left", padx=padx, pady=pady)
        else:
            self.main_button.pack_forget()
        if show_settings_button:
            self.settings_button.pack(side="right" if show_main_button else "left",
                                      padx=padx, pady=pady)
        else:
            self.settings_button.pack_forget()
        self._resize()

    def set_devices(self, devices: list, *, show_runtime: bool = True) -> None:
        """Rebuilds one row per connected device."""
        devices = [d for d in devices if getattr(d, "connected", True)]

        for child in self.rows_frame.winfo_children():
            child.destroy()
        self._rows.clear()

        if not devices:
            tk.Label(self.rows_frame, text="未检测到设备", bg=PANEL_BG,
                     fg=MUTED,
                     font=(self.family, -scale_pixels(9, self.dpi))).pack(
                         padx=scale_pixels(18, self.dpi),
                         pady=scale_pixels(16, self.dpi))
            self._resize()
            return

        for index, device in enumerate(devices):
            row = DeviceRow(self.rows_frame, self.family, self.number_family,
                            self.dpi, on_open=self._open_main)
            row.update(device, show_runtime=show_runtime)
            row.pack(fill="x")
            self._rows.append(row)
            if index < len(devices) - 1:
                separator = tk.Frame(self.rows_frame, bg=DIVIDER, height=1)
                separator.pack(fill="x", padx=scale_pixels(14, self.dpi))

        self._resize()

    def _resize(self) -> None:
        self.update_idletasks()
        width = scale_pixels(PANEL_WIDTH + 2, self.dpi)
        height = max(scale_pixels(ROW_HEIGHT + 2, self.dpi),
                     self.rows_frame.winfo_reqheight() + 2)
        if self.footer.winfo_manager():
            # Let the font determine the button height. The extra pixel
            # preserves the bottom border below the footer.
            height += self.footer.winfo_reqheight() + 1
        self._panel_width = width
        self._panel_height = height
        self.geometry(f"{width}x{height}")

    # ------------------------------------------------------------------
    # Showing and hiding
    # ------------------------------------------------------------------

    def show(self) -> None:
        """Shows the list next to the notification area."""
        self.update_idletasks()
        width = self._panel_width
        height = self._panel_height

        point = wt.POINT()
        user32.GetCursorPos(ctypes.byref(point))
        screen_w = user32.GetSystemMetrics(0)
        screen_h = user32.GetSystemMetrics(1)

        x = point.x - width // 2
        y = point.y - height - scale_pixels(16, self.dpi)
        if y < 0:
            y = point.y + scale_pixels(24, self.dpi)

        margin = scale_pixels(8, self.dpi)
        x = max(margin, min(x, screen_w - width - margin))
        y = max(margin, min(y, screen_h - height - margin))

        self.geometry(f"+{x}+{y}")
        self.deiconify()
        # The panel comes to the front for the moment it opens only. It is
        # not kept there: after that it is an ordinary window, and another
        # window may be put over it.
        self.lift()
        self.attributes("-topmost", True)
        self.after(80, self._drop_topmost)
        self._visible = True
        self._round_corners()
        self._watcher.start()
        self._watch()

    def _drop_topmost(self) -> None:
        """Lets the other windows cover the panel again."""
        try:
            self.attributes("-topmost", False)
        except tk.TclError:
            pass

    def _round_corners(self) -> None:
        def apply():
            hwnd = frame_handle(self)
            if hwnd:
                apply_rounded_corners(hwnd)

        self.after_idle(apply)
        self.after(120, apply)

    def hide(self) -> None:
        if not self._visible:
            return
        self._visible = False
        if self._watch_id is not None:
            self.after_cancel(self._watch_id)
            self._watch_id = None
        self._watcher.stop()
        self.withdraw()

    def destroy(self) -> None:
        # The parent can be destroyed while the panel is still open.
        # Unhook before Windows can call a collected ctypes callback.
        self.hide()
        super().destroy()

    def toggle(self) -> None:
        if self._visible:
            self.hide()
        else:
            # pystray invokes toggle on button-up after a press on the icon
            # may already have hidden the panel.
            press, self._outside_press = self._outside_press, None
            if press is not None:
                x, y, when = press
                point = wt.POINT()
                if (time.monotonic() - when <= user32.GetDoubleClickTime() / 1000
                        and user32.GetCursorPos(ctypes.byref(point))
                        and abs(point.x - x) <= user32.GetSystemMetrics(36)
                        and abs(point.y - y) <= user32.GetSystemMetrics(37)):
                    return
            self.show()

    def _watch(self) -> None:
        """Hides the list when the user clicks outside of it."""
        self._watch_id = None
        if not self._visible:
            return
        click = self._watcher.take_click()
        if click:
            x, y, button = click
            if not self._inside(x, y):
                if button == WM_LBUTTONDOWN:
                    self._outside_press = x, y, time.monotonic()
                self.hide()
                return
        self._watch_id = self.after(50, self._watch)

    def _inside(self, x: int, y: int) -> bool:
        left = self.winfo_rootx()
        top = self.winfo_rooty()
        return (left <= x < left + self.winfo_width()
                and top <= y < top + self.winfo_height())
