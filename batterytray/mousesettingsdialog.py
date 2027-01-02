"""The mouse settings dialog.

Lets the user read and change the configuration of a mouse: the DPI, the
polling rate, the DPI stages and the button mapping. Everything is written
to the mouse's own memory, so the settings survive a reboot and work on
another PC.

Two protocols are supported. The Razer mice use the feature report
protocol of :mod:`batterytray.drivers.mouseconfig`, the ASUS ROG mice use
the HID protocol of :mod:`batterytray.drivers.asusmouse`. The two differ
enough that they keep their own driver, but they expose the same
interface, so the dialog does not have to care which one it is talking to.

The dialog is opened from the mouse card in the main window.
"""

from __future__ import annotations

import queue
import threading
import tkinter as tk
from dataclasses import replace
from tkinter import font as tkfont

from .dialog import prepare_dialog
from .drivers import mouseadapter, mouseconfig
from .drivers.mouseconfig import DpiStage
from .dpi import scale_font, scale_pixels
from .mouseui import default_stages, function_label, mouse_available, settings_complete
from .widgets import (
    ACCENT,
    BG,
    BG_BORDER,
    BG_CARD,
    BG_FIELD,
    BG_SCROLL,
    BG_SCROLL_HANDLE,
    DANGER,
    FG,
    FG_DIM,
    FG_MUTED,
    WARNING,
)

# The ink on top of the accent colour of a button.
ACCENT_INK = "#142019"
# The colour of a plain button of the dark theme.
BUTTON_BG = "#2A3138"
BUTTON_HOVER = "#333B43"

# The DPI values the picker offers. The mouse accepts any value from 100 to
# 35000, so the entry also accepts a typed number.
DPI_PRESETS = (400, 800, 1600, 3200, 6400, 12800, 25600)


def pick_font_family(root: tk.Misc) -> str:
    """Chooses the best UI font available on this system."""
    available = set(tkfont.families(root))
    for name in ("Microsoft YaHei UI", "Segoe UI", "Tahoma"):
        if name in available:
            return name
    return "TkDefaultFont"


class ConfirmDialog(tk.Toplevel):
    """Asks the user to confirm something that cannot be undone.

    The dialog of Tkinter is white and does not fit to the dark window it
    would open on top of, so the question is asked in a small window of
    the same colour instead.
    """

    def __init__(self, master: tk.Misc, family: str, dpi: float,
                 title: str, message: str, confirm_text: str = "确定"):
        super().__init__(master)
        self.dpi = dpi
        self.family = family
        self.result = False

        self.title(title)
        self.configure(bg=BG)
        self.resizable(False, False)
        prepare_dialog(self, master)

        s = lambda px: scale_pixels(px, dpi)  # noqa: E731
        f = lambda pt: scale_font(pt, dpi)  # noqa: E731

        tk.Label(self, text=message, bg=BG, fg=FG,
                 font=(family, f(9)), justify="left",
                 wraplength=s(300)).pack(anchor="w", padx=s(20),
                                         pady=(s(20), s(16)))

        buttons = tk.Frame(self, bg=BG)
        buttons.pack(fill="x", padx=s(20), pady=(0, s(18)))

        tk.Button(buttons, text="取消", bg=BUTTON_BG, fg=FG_DIM,
                  activebackground=BUTTON_HOVER, activeforeground=FG,
                  relief="flat", bd=0, cursor="hand2",
                  font=(family, f(9)),
                  command=self._cancel).pack(side="right")

        tk.Button(buttons, text=confirm_text, bg=DANGER, fg="#FFFFFF",
                  activebackground="#E8A9AF", activeforeground="#FFFFFF",
                  relief="flat", bd=0, cursor="hand2",
                  font=(family, f(9), "bold"),
                  command=self._confirm).pack(side="right",
                                              padx=(0, s(8)))

        self.bind("<Escape>", lambda _event: self._cancel())
        self.protocol("WM_DELETE_WINDOW", self._cancel)

        self.update_idletasks()
        self._centre()

    def _centre(self) -> None:
        """Places the dialog in the middle of the screen."""
        import ctypes

        self.update_idletasks()
        width = self.winfo_reqwidth()
        height = self.winfo_reqheight()
        user32 = ctypes.WinDLL("user32")
        screen_w = user32.GetSystemMetrics(0)
        screen_h = user32.GetSystemMetrics(1)
        x = (screen_w - width) // 2
        y = (screen_h - height) // 3
        self.geometry(f"+{max(0, x)}+{max(0, y)}")

    def _confirm(self) -> None:
        """Agrees to the action."""
        self.result = True
        self.destroy()

    def _cancel(self) -> None:
        """Refuses the action."""
        self.result = False
        self.destroy()


def ask_confirm(master: tk.Misc, family: str, dpi: float, title: str,
                message: str, confirm_text: str = "确定") -> bool:
    """Asks the user a yes or no question.

    Returns ``True`` when the user agreed.
    """
    dialog = ConfirmDialog(master, family, dpi, title, message, confirm_text)
    master.wait_window(dialog)
    return dialog.result


class MouseSettingsDialog(tk.Toplevel):
    """The mouse configuration window."""

    def __init__(self, master: tk.Misc, device_name: str, product_id: int | None,
                 family: str, dpi: float, *, address: str = ""):
        super().__init__(master)
        self.dpi = dpi
        self.family = family
        self.product_id = product_id
        self.address = address
        self._max_dpi = mouseadapter.asusmouse.MAX_DPI if address else mouseconfig.MAX_DPI
        self._pending_buttons = {}
        # The name of the device, needed to pick the right driver when the
        # mouse is opened.
        self.device_name = device_name
        self.controller: mouseadapter.MouseAdapter | None = None
        self._settings: mouseadapter.MouseSettings | None = None
        self._busy = False
        self._closed = False
        self._offline = False
        self._ownership = threading.Lock()
        self._pending = queue.SimpleQueue()
        self._timer = None
        # The stage and button rows are rebuilt when the mouse answers.
        self._stage_vars: list[tk.StringVar] = []
        self._stage_controls: list[tk.Widget] = []
        self._active_var = tk.IntVar(self, value=-1)
        self._button_rows: list[tuple[int, tk.Frame, tk.StringVar]] = []
        self._button_controls: list[tk.Widget] = []

        self.title(f"鼠标设置 — {device_name}")
        self.configure(bg=BG)
        # The window can be resized. The content is put into a canvas that
        # scrolls, so a window that is too small for all the rows still
        # shows everything.
        self.resizable(True, True)
        self.minsize(scale_pixels(460, dpi), scale_pixels(400, dpi))
        self.geometry(f"{scale_pixels(640, dpi)}x{scale_pixels(680, dpi)}")
        prepare_dialog(self, master)

        self._build()
        self._set_busy(False)
        self.update_idletasks()
        self._centre()
        # The wheel is bound to the whole window, because the pointer may
        # rest on a label or a card while the user scrolls.
        self.bind("<MouseWheel>", self._on_mousewheel)
        self.bind("<Button-4>", self._on_mousewheel)
        self.bind("<Button-5>", self._on_mousewheel)
        # Reading the mouse takes a moment, so it happens off the UI thread.
        self._timer = self.after(60, self._load_async)

    # ------------------------------------------------------------------
    # Layout
    # ------------------------------------------------------------------

    def _build(self) -> None:
        """Builds the dialog layout."""
        s = lambda px: self._scale(px)  # noqa: E731

        # The window uses grid on its own level, so the scrollable area
        # really follows the size of the window. With pack the canvas
        # would keep the height it had when the window was opened and
        # the rows below the border would be cut off.
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(0, weight=1)

        # ---- The scrollable body ----
        # The rows of the button mapping can be many, so the content sits
        # in a canvas. The window can then be made smaller and the canvas
        # scrolls the rows that do not fit.
        wrap = tk.Frame(self, bg=BG)
        wrap.grid(row=0, column=0, sticky="nsew")
        wrap.grid_columnconfigure(0, weight=1)
        wrap.grid_columnconfigure(1, weight=0, minsize=0)
        wrap.grid_rowconfigure(0, weight=1)

        self.canvas = tk.Canvas(wrap, bg=BG, highlightthickness=0, bd=0,
                                height=s(120))
        self.scrollbar = tk.Scrollbar(
            wrap, orient="vertical", command=self.canvas.yview,
            width=s(10), troughcolor=BG, bg=BG_SCROLL,
            activebackground=BG_SCROLL_HANDLE, bd=0, highlightthickness=0)
        self.canvas.configure(yscrollcommand=self.scrollbar.set)
        self.canvas.grid(row=0, column=0, sticky="nsew",
                         padx=(s(20), s(6)), pady=(s(16), 0))
        self.scrollbar.grid(row=0, column=1, sticky="ns",
                            padx=(0, s(4)), pady=(s(16), 0))
        # The bar only helps when the rows do not fit.
        self.scrollbar.grid_remove()

        body = tk.Frame(self.canvas, bg=BG)
        self._body_id = self.canvas.create_window((0, 0), window=body,
                                                  anchor="nw")
        body.bind("<Configure>", self._on_body_configure)
        self.canvas.bind("<Configure>", self._on_canvas_configure)

        # ---- Status line ----
        self.status_label = tk.Label(body, text="正在读取鼠标设置…", bg=BG,
                                     fg=FG_DIM, font=(self.family, self._f(8)),
                                     anchor="w", justify="left", wraplength=s(410))
        self.status_label.pack(fill="x")

        # ---- DPI ----
        tk.Frame(body, bg="#232428", height=1).pack(fill="x", pady=s(12))
        tk.Label(body, text="DPI 灵敏度", bg=BG, fg=FG,
                 font=(self.family, self._f(10), "bold")).pack(anchor="w")

        dpi_row = tk.Frame(body, bg=BG)
        dpi_row.pack(fill="x", pady=(s(8), 0))

        self.dpi_var = tk.StringVar(self)
        self.dpi_spin = tk.Spinbox(
            dpi_row, from_=mouseconfig.MIN_DPI, to=self._max_dpi,
            increment=50, width=8, textvariable=self.dpi_var,
            bg=BG_FIELD, fg=FG, insertbackground=ACCENT, relief="flat", bd=0,
            highlightthickness=1, highlightbackground=BG_BORDER,
            highlightcolor=ACCENT, buttonbackground=BG_CARD,
            font=(self.family, self._f(10)))
        self.dpi_spin.pack(side="left")
        self.dpi_var.set("未读取")
        self._dpi_controls = [self.dpi_spin]
        # The spin box would change its number when the wheel turns, so
        # the wheel is used to scroll the page instead.
        self.dpi_spin.bind("<MouseWheel>", self._wheel_on_field)
        self.dpi_spin.bind("<Button-4>", self._wheel_on_field)
        self.dpi_spin.bind("<Button-5>", self._wheel_on_field)

        tk.Label(dpi_row, text=f"范围 {mouseconfig.MIN_DPI}–"
                               f"{self._max_dpi}",
                 bg=BG, fg=FG_MUTED,
                 font=(self.family, self._f(8))).pack(side="left",
                                                        padx=(s(10), 0))

        presets = tk.Frame(body, bg=BG)
        presets.pack(fill="x", pady=(s(6), 0))
        # The buttons are put in a grid, so they move to a second line when
        # the window becomes too narrow for all of them.
        for index, value in enumerate(DPI_PRESETS):
            btn = tk.Button(presets, text=str(value), bg=BG_CARD, fg=FG_DIM,
                            activebackground=BUTTON_HOVER, activeforeground=ACCENT,
                            relief="flat", bd=0, cursor="hand2",
                            font=(self.family, self._f(8)),
                            command=lambda v=value: self.dpi_var.set(v))
            btn.grid(row=index // 4, column=index % 4, sticky="w",
                     padx=(0, s(5)), pady=(0, s(4)))
            self._dpi_controls.append(btn)

        # ---- Polling rate ----
        tk.Frame(body, bg="#232428", height=1).pack(fill="x", pady=s(12))
        tk.Label(body, text="回报率", bg=BG, fg=FG,
                 font=(self.family, self._f(10), "bold")).pack(anchor="w")

        poll_row = tk.Frame(body, bg=BG)
        poll_row.pack(fill="x", pady=(s(8), 0))
        self.poll_var = tk.StringVar(self, value="未读取")
        self.poll_menu = tk.Menubutton(poll_row, textvariable=self.poll_var)
        self.poll_menu.configure(
            bg=BG_FIELD, fg=FG, activebackground=BUTTON_HOVER,
            activeforeground=ACCENT, relief="flat", bd=0,
            highlightthickness=1, highlightbackground=BG_BORDER,
            highlightcolor=ACCENT, font=(self.family, self._f(9)),
            indicatoron=True, anchor="w")
        # The dropdown list needs its own menu to pick up the dark colours.
        self._rates = tk.Menu(self.poll_menu, tearoff=0,
                              bg=BG_FIELD, fg=FG, activebackground=BUTTON_HOVER,
                              activeforeground=ACCENT, relief="flat", bd=0,
                              font=(self.family, self._f(9)))
        self.poll_menu["menu"] = self._rates
        self.poll_menu.pack(side="left")
        self.poll_hint = tk.Label(poll_row, text="", bg=BG, fg=FG_MUTED,
                                  font=(self.family, self._f(8)))
        self.poll_hint.pack(side="left", padx=(s(10), 0))

        # ---- DPI stages ----
        tk.Frame(body, bg="#232428", height=1).pack(fill="x", pady=s(12))
        stages_header = tk.Frame(body, bg=BG)
        stages_header.pack(fill="x")
        tk.Label(stages_header, text="DPI 挡位", bg=BG, fg=FG,
                 font=(self.family, self._f(10), "bold")).pack(side="left")
        self.reset_stages_button = tk.Button(
            stages_header, text="重置", bg=BUTTON_BG, fg=FG,
            activebackground=BUTTON_HOVER, activeforeground=ACCENT,
            relief="flat", bd=0, cursor="hand2", font=(self.family, self._f(8)),
            command=self._reset_stages)
        self.reset_stages_button.pack(side="right")
        self.stage_hint = tk.Label(stages_header, bg=BG, fg=FG_MUTED,
                                   font=(self.family, self._f(8)))
        self.stage_hint.pack(side="left", padx=(s(10), 0))

        self.stages_box = tk.Frame(body, bg=BG_CARD)
        self.stages_box.pack(fill="x", pady=(s(8), 0))
        self._fill_stages([], "读取中…")

        # ---- Button mapping ----
        tk.Frame(body, bg="#232428", height=1).pack(fill="x", pady=s(12))
        tk.Label(body, text="按键映射", bg=BG, fg=FG,
                 font=(self.family, self._f(10), "bold")).pack(anchor="w")
        tk.Label(body, text="选择按键功能后立即写入鼠标",
                 bg=BG, fg=FG_MUTED,
                 font=(self.family, self._f(8))).pack(anchor="w",
                                                        pady=(s(2), 0))

        self.buttons_box = tk.Frame(body, bg=BG_CARD)
        self.buttons_box.pack(fill="x", pady=(s(8), 0))
        self._fill_buttons([], "读取中…")

        # ---- Buttons ----
        # They sit in the second row of the window, so they keep their
        # place at the bottom while the area above them changes size.
        tk.Frame(self, bg="#232428", height=1).grid(row=1, column=0,
                                                     sticky="ew")
        buttons = tk.Frame(self, bg=BG)
        buttons.grid(row=2, column=0, sticky="ew", padx=s(20), pady=s(16))

        self.close_button = tk.Button(buttons, text="关闭", bg=BUTTON_BG, fg=FG,
                                      activebackground=BUTTON_HOVER,
                                      activeforeground=FG, relief="flat", bd=0,
                                      cursor="hand2",
                                      font=(self.family, self._f(9)),
                                      command=self._cancel)
        self.close_button.pack(side="right")

        self.apply_button = tk.Button(buttons, text="应用", bg=ACCENT,
                                       fg=ACCENT_INK, activebackground="#BADFC7",
                                       activeforeground=ACCENT_INK, relief="flat",
                                       bd=0, cursor="hand2",
                                       font=(self.family, self._f(9), "bold"),
                                       command=self._apply)
        self.apply_button.pack(side="right", padx=(0, s(8)))
        self.retry_button = tk.Button(
            buttons, text="重新读取", bg=BUTTON_BG, fg=FG,
            activebackground=BUTTON_HOVER, activeforeground=ACCENT,
            relief="flat", bd=0, cursor="hand2",
            font=(self.family, self._f(9)), command=self._load_async)

        # The factory reset sits on the left, away from the buttons the
        # user presses by accident.
        self.factory_button = tk.Button(
            buttons, text="恢复出厂设置", bg=BUTTON_BG, fg=DANGER,
            activebackground=BUTTON_HOVER, activeforeground=DANGER,
            relief="flat", bd=0, cursor="hand2",
            font=(self.family, self._f(9)),
            command=self._ask_factory_reset)
        self.factory_button.pack(side="left")

        self.protocol("WM_DELETE_WINDOW", self._cancel)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _f(self, points: int) -> int:
        """Scales a font size."""
        from .dpi import scale_font

        return scale_font(points, self.dpi)

    def _scale(self, pixels: int) -> int:
        """Scales a pixel measurement."""
        from .dpi import scale_pixels

        return scale_pixels(pixels, self.dpi)

    def _on_body_configure(self, _event=None) -> None:
        """Keeps the scrollable area as large as the rows inside it."""
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))
        self._update_scrollbar()

    def _on_canvas_configure(self, event) -> None:
        """Lets the rows use the full width of the window."""
        self.canvas.itemconfigure(self._body_id, width=event.width)
        self.status_label.configure(wraplength=max(1, event.width - self._scale(8)))
        self._update_scrollbar()

    def _update_scrollbar(self) -> None:
        """Shows the scroll bar only when the rows do not fit."""
        # The bar is always placed anew. Placing a widget that is already
        # placed does nothing, so it would keep the place it had when the
        # window was taller and end up outside of the window.
        self.scrollbar.grid_remove()
        bbox = self.canvas.bbox("all")
        if bbox is None:
            return
        content_height = bbox[3] - bbox[1]
        if content_height > self.canvas.winfo_height():
            self.scrollbar.grid(row=0, column=1, sticky="ns",
                                padx=(0, self._scale(4)),
                                pady=(self._scale(16), 0))

    def _on_mousewheel(self, event) -> None:
        """Scrolls the rows with the mouse wheel."""
        self._scroll(event)

    def _wheel_on_field(self, event):
        """Scrolls the page while the wheel turns over a number field.

        The event is stopped here, so the window does not scroll a second
        time and the number in the field does not change.
        """
        self._scroll(event)
        # The spin box would change its number without this.
        return "break"

    def _scroll(self, event) -> None:
        """Moves the visible part of the rows."""
        if getattr(event, "num", None) == 4:
            self.canvas.yview_scroll(-2, "units")
            return
        if getattr(event, "num", None) == 5:
            self.canvas.yview_scroll(2, "units")
            return

        delta = getattr(event, "delta", 0)
        if not delta:
            return
        if self.canvas.bbox("all") is None:
            return
        top = self.canvas.yview()[0]
        bottom = self.canvas.yview()[1]
        if top <= 0 and bottom >= 1:
            # Everything is visible, there is nothing to scroll.
            return
        # A notch of the wheel is 120 units on Windows.
        steps = int(-delta / 120) * 2 or (-2 if delta > 0 else 2)
        self.canvas.yview_scroll(steps, "units")

    def _centre(self) -> None:
        """Places the dialog in the middle of the screen.

        The size of the window is the one that was asked for, not the one
        the rows would need, so the dialog does not jump when the mouse
        answers.
        """
        import ctypes

        self.update_idletasks()
        width = self.winfo_width()
        height = self.winfo_height()
        user32 = ctypes.WinDLL("user32")
        screen_w = user32.GetSystemMetrics(0)
        screen_h = user32.GetSystemMetrics(1)
        x = (screen_w - width) // 2
        y = (screen_h - height) // 3
        self.geometry(f"+{max(0, x)}+{max(0, y)}")

    def _set_status(self, text: str, color: str = FG_DIM) -> None:
        """Updates the status line."""
        self.status_label.configure(text=text, fg=color)

    def _can_write(self) -> bool:
        return (not self._closed and not self._offline and not self._busy and self.controller is not None
                and self._settings is not None
                and settings_complete(self._settings, self.controller.vendor))

    def _set_busy(self, busy: bool) -> None:
        """Keep all write controls disabled until the device has answered."""
        self._busy = busy
        ready = self._can_write()
        state = "normal" if ready else "disabled"
        for widget in (self.apply_button, self.factory_button, self.poll_menu,
                       *self._stage_controls, *self._button_controls):
            widget.configure(state=state)
        self.reset_stages_button.configure(
            state="normal" if ready and default_stages(self._settings, self.controller.vendor)
            else "disabled")
        if self._settings and self._settings.keris_ble:
            self.factory_button.configure(state="disabled")
        for widget in self._dpi_controls:
            widget.configure(state=state if ready and self._settings.dpi else "disabled")
            if widget is not self.dpi_spin:
                if self._settings and self._settings.dpi:
                    widget.grid()
                else:
                    widget.grid_remove()
        self.retry_button.configure(state="disabled" if busy or self._offline else "normal")
        self.close_button.configure(state="disabled" if busy and self._settings else "normal")

    def _post(self, func, *args) -> None:
        """Use the main window's event queue or our own for a plain Tk root."""
        post = getattr(self.master, "post", None)
        if post is not None:
            post(func, *args)
        else:
            self._pending.put((func, args))

    def _poll_result(self) -> None:
        """Only poll while a worker is running on a plain Tk root."""
        try:
            func, args = self._pending.get_nowait()
        except queue.Empty:
            self._timer = self.after(30, self._poll_result)
        else:
            self._timer = None
            func(*args)

    def check_connection(self, devices) -> bool:
        if self._closed or self._offline:
            return False
        if mouse_available(devices, self.device_name, self.product_id, self.address):
            return True
        self._offline = True
        self._show_disconnected()
        return False

    def _show_disconnected(self) -> None:
        self._clear_settings("未连接")
        self.retry_button.pack_forget()
        self._set_busy(False)
        self._set_status("鼠标已断开，请重新连接后再打开设置。", DANGER)

    def _run_io(self, operation, done) -> None:
        """The worker owns the handle until it finishes, even during shutdown."""
        app = getattr(self.master, "app", None)
        if hasattr(app, "devices") and not self.check_connection(app.devices):
            app.request_refresh()
            return
        self._set_busy(True)
        controller, self.controller = self.controller, None
        reading = controller is None

        def finish(result, error):
            if self._closed:
                return
            if self._offline:
                self._show_disconnected()
                return
            if error:
                self._load_failed(error)
                if hasattr(app, "request_refresh"):
                    app.request_refresh()
                return
            self._set_busy(False)
            done(result)

        def worker():
            nonlocal controller
            result = error = None
            try:
                if reading:
                    controller = mouseadapter.open_mouse(self.device_name, self.product_id,
                                                         address=self.address)
                    if controller is None:
                        raise mouseadapter.MouseSettingsError(
                            "未找到这只鼠标的设置接口，请检查连接后重试。")
                result = operation(controller)
            except mouseadapter.MouseSleeping:
                error = "鼠标已休眠，请移动鼠标后重新读取。"
            except Exception as exc:
                error = f"{'读取' if reading else '写入'}失败：{exc}"

            with self._ownership:
                if not self._closed:
                    self.controller = controller
                    self._post(finish, result, error)
                    return
            if controller is not None:
                controller.close()

        if getattr(self.master, "post", None) is None:
            self._timer = self.after(30, self._poll_result)
        threading.Thread(target=worker, daemon=True).start()

    # ------------------------------------------------------------------
    # Loading
    # ------------------------------------------------------------------

    def _clear_settings(self, placeholder: str) -> None:
        """Remove all previously loaded values, including dynamic controls."""
        if self.controller is not None:
            self.controller.close()
            self.controller = None
        self._settings = None
        self.dpi_var.set("未读取")
        self.poll_var.set("未读取")
        self._rates.delete(0, "end")
        self.poll_hint.configure(text="")
        self.stage_hint.configure(text="")
        self._active_var.set(-1)
        self._fill_stages([], placeholder)
        self._fill_buttons([], placeholder)
        self.canvas.yview_moveto(0)

    def _load_async(self) -> None:
        """Reads the mouse settings without blocking the UI."""
        if self._closed or self._busy or self._offline:
            return
        if self._timer is not None:
            self.after_cancel(self._timer)
            self._timer = None
        self.retry_button.pack_forget()
        self._clear_settings("读取中…")
        self._set_status("正在读取鼠标设置…")
        self._run_io(lambda mouse: (mouse.get_settings(), mouse.list_buttons()),
                     lambda result: self._load_done(self.controller, *result))

    def _load_done(self, controller: mouseadapter.MouseAdapter,
                   settings: mouseadapter.MouseSettings,
                   buttons: list[mouseadapter.ButtonMapping]) -> None:
        """Fills the dialog with the values read from the mouse."""
        if self._closed:
            controller.close()
            return
        if self._timer is not None:
            self.after_cancel(self._timer)
            self._timer = None
        self.controller = controller
        self._settings = settings
        self.dpi_var.set(settings.dpi or "未读取")
        self._active_var.set(settings.active_stage)
        self.poll_var.set(f"{settings.polling_rate} Hz" if settings.polling_rate else "未读取")
        rates = settings.supported_rates
        self._rates.delete(0, "end")
        for rate in rates:
            self._rates.add_radiobutton(label=f"{rate} Hz", variable=self.poll_var,
                                        value=f"{rate} Hz")
        if rates:
            self.poll_hint.configure(text="蓝牙推算值，待实测" if settings.keris_ble else f"最高 {max(rates)} Hz")

        self._fill_stages(settings.stages)
        self._fill_buttons(buttons)
        self._set_busy(False)
        if not self._can_write():
            self._show_retry("部分设置未读取，暂时无法写入。请检查连接后重新读取。")
        elif controller.vendor == "asus" and not settings.dpi:
            self._set_status("未读取当前挡位，可分别修改各挡 DPI 和回报率。", WARNING)
        else:
            self._set_status("DPI 和回报率修改后点「应用」", FG_DIM)

    def _show_retry(self, message: str) -> None:
        self._set_status(message, DANGER)
        self.retry_button.pack(side="right", padx=(0, self._scale(8)))

    def _load_failed(self, message: str) -> None:
        """Never leave defaults or stale settings on screen after an error."""
        self._clear_settings("未读取")
        self._set_busy(False)
        self._show_retry(message)

    def _fill_stages(self, stages: list[DpiStage], placeholder="未读取 DPI 挡位") -> None:
        """Builds the rows that edit the DPI stages."""
        for child in self.stages_box.winfo_children():
            child.destroy()
        self._stage_vars.clear()
        self._stage_controls.clear()

        if not stages:
            tk.Label(self.stages_box, text=placeholder, bg=BG_CARD, fg=FG_MUTED,
                     font=(self.family, self._f(8))).pack(pady=self._scale(8))
            return

        rog = self.controller.vendor == "asus"
        self.stage_hint.configure(text="使用鼠标上的 DPI 键切换" if rog else "选择起始挡位")
        for index, stage in enumerate(stages):
            row = tk.Frame(self.stages_box, bg=BG_CARD)
            row.pack(fill="x", padx=self._scale(12), pady=self._scale(3))

            if rog:
                # ROG can edit the values but cannot switch stages in software.
                suffix = " · 当前" if index == self._active_var.get() else ""
                tk.Label(row, text=f"第 {index + 1} 挡{suffix}", bg=BG_CARD, fg=FG,
                         font=(self.family, self._f(9))).pack(side="left", padx=self._scale(6))
            else:
                radio = tk.Radiobutton(
                    row, text=f"第 {index + 1} 挡", value=index, variable=self._active_var,
                    bg=BG_CARD, fg=FG, activebackground=BG_CARD, activeforeground=ACCENT,
                    selectcolor=BG_FIELD, highlightthickness=0, bd=0,
                    indicatoron=True, cursor="hand2")
                radio.pack(side="left")
                self._stage_controls.append(radio)

            # The current DPI on ROG is the active stage itself.
            var = (self.dpi_var if rog and index == self._active_var.get()
                   else tk.StringVar(self, value=str(stage.dpi)))
            spin = tk.Spinbox(
                row, from_=mouseconfig.MIN_DPI, to=self._max_dpi,
                increment=50, width=8, textvariable=var, bg=BG_FIELD, fg=FG,
                insertbackground=ACCENT, relief="flat", bd=0,
                highlightthickness=1, highlightbackground=BG_BORDER,
                highlightcolor=ACCENT, buttonbackground=BG_CARD,
                font=(self.family, self._f(9)))
            spin.pack(side="left")
            # The wheel scrolls the page, not the number in the field.
            spin.bind("<MouseWheel>", self._wheel_on_field)
            spin.bind("<Button-4>", self._wheel_on_field)
            spin.bind("<Button-5>", self._wheel_on_field)

            self._stage_vars.append(var)
            self._stage_controls.append(spin)

    def _reset_stages(self) -> None:
        """Only edit the draft. ROG's current DPI shares its active stage variable."""
        if not self._can_write():
            return
        defaults = default_stages(self._settings, self.controller.vendor)
        if not defaults or len(defaults) != len(self._stage_vars):
            return
        for var, dpi in zip(self._stage_vars, defaults):
            var.set(dpi)
        self._set_status("已填入默认挡位，点击「应用」写入鼠标")

    def _fill_buttons(self, buttons: list[mouseadapter.ButtonMapping],
                      placeholder="未读取按键列表") -> None:
        """Builds the rows that edit the button mapping."""
        for child in self.buttons_box.winfo_children():
            child.destroy()
        self._button_rows.clear()
        self._pending_buttons.clear()
        self._button_controls.clear()

        if not buttons:
            tk.Label(self.buttons_box, text=placeholder, bg=BG_CARD, fg=FG_MUTED,
                     font=(self.family, self._f(8))).pack(pady=self._scale(8))
            return

        options = self.controller.function_options()
        for mapping in buttons:
            button_id = mapping.button_id
            row = tk.Frame(self.buttons_box, bg=BG_CARD)
            row.pack(fill="x", padx=self._scale(12), pady=self._scale(3))
            row.grid_columnconfigure(1, weight=1)

            name = self.controller.button_name(button_id)
            tk.Label(row, text=name, bg=BG_CARD, fg=FG_DIM,
                     font=(self.family, self._f(9)),
                     anchor="w").grid(row=0, column=0, sticky="w",
                                      padx=(0, self._scale(10)))

            var = tk.StringVar(self, value=function_label(mapping, options, self.controller.vendor))

            picker = tk.Menubutton(row, textvariable=var, relief="flat", bd=0,
                                    bg=BG_FIELD, fg=FG,
                                    activebackground=BUTTON_HOVER,
                                    activeforeground=ACCENT,
                                    highlightthickness=1,
                                    highlightbackground=BG_BORDER,
                                    highlightcolor=ACCENT,
                                    font=(self.family, self._f(9)),
                                    indicatoron=True, anchor="w",
                                    cursor="hand2")
            dropdown = tk.Menu(picker, tearoff=0, bg=BG_FIELD, fg=FG,
                               activebackground=BUTTON_HOVER,
                               activeforeground=ACCENT, relief="flat", bd=0,
                               font=(self.family, self._f(9)))
            for label, option in options.items():
                dropdown.add_command(
                    label=label,
                    command=lambda b=button_id, o=option, sv=var, sl=label:
                    self._choose_button(b, o, sv, sl))
            picker.configure(menu=dropdown)
            picker.grid(row=0, column=1, sticky="ew")
            self._button_rows.append((button_id, row, var))
            if self._settings.keris_ble and button_id == 0x01F0:
                picker.configure(state="disabled")
            else:
                self._button_controls.append(picker)

        if self._settings.keris_ble:
            return
        # One button restores every button at once.
        reset = tk.Button(
            self.buttons_box, text="全部恢复默认", bg=BG_CARD, fg=FG_DIM,
            activebackground=BUTTON_HOVER, activeforeground=ACCENT,
            relief="flat", bd=0, cursor="hand2",
            font=(self.family, self._f(8)), padx=self._scale(10),
            pady=self._scale(4), command=self._reset_all_buttons)
        reset.pack(anchor="w", padx=self._scale(12),
                   pady=(self._scale(6), self._scale(8)))
        self._button_controls.append(reset)

    def _choose_button(self, button_id: int, option: tuple[str, int, int],
                       var: tk.StringVar, label: str) -> None:
        """Only display the new assignment once the write succeeds."""
        if not self._can_write():
            return
        if self._settings.keris_ble:
            self._pending_buttons[button_id] = option
            var.set(label)
            self._set_status("点击「应用」写入按键映射", FG_DIM)
            return
        name = self.controller.button_name(button_id)

        def done(_result):
            var.set(label)
            self._set_status(f"{name} 已改为 {label}", ACCENT)

        self._set_status("正在写入按键映射…")
        self._run_io(lambda mouse: mouse.set_button(button_id, *option), done)

    def _reset_all_buttons(self) -> None:
        """Restores every button to its factory default."""
        if not self._can_write():
            return

        def done(_result):
            for _button_id, _row, var in self._button_rows:
                var.set("默认值")
            self._set_status("所有按键已恢复默认", ACCENT)

        self._set_status("正在恢复默认按键…")
        self._run_io(lambda mouse: mouse.reset_all_buttons(), done)

    # ------------------------------------------------------------------
    # Factory reset
    # ------------------------------------------------------------------

    def _ask_factory_reset(self) -> None:
        """Asks the user to confirm the factory reset.

        The reset cannot be undone, so the user has to confirm it before
        anything is written to the mouse.
        """
        if not self._can_write():
            return
        self._set_busy(True)
        confirmed = ask_confirm(
            self, self.family, self.dpi, "恢复出厂设置",
            f"确定要把 {self.device_name} 的所有设置恢复出厂吗？\n\n"
            "DPI、回报率、DPI 挡位和全部按键映射都会回到默认值，\n"
            "此操作无法撤销。",
            confirm_text="恢复出厂")
        if self._closed:
            return
        self._set_busy(False)
        if confirmed and self._can_write():
            self._set_status("正在恢复出厂设置…")
            self._run_io(lambda mouse: mouse.reset_to_factory(),
                         lambda _result: self._load_async())

    # ------------------------------------------------------------------
    # Applying
    # ------------------------------------------------------------------

    def _apply(self) -> None:
        """Do not invent a replacement for invalid input or an unknown stage."""
        if not self._can_write():
            return

        settings = self._settings
        rog = self.controller.vendor == "asus"
        try:
            rate = int(self.poll_var.get().split()[0])
            if rate not in settings.supported_rates:
                raise ValueError
            dpi = None if rog else DpiStage(dpi=int(self.dpi_var.get())).dpi
            stages = [settings.stage(int(var.get())) for var in self._stage_vars]
        except (ValueError, IndexError):
            self._set_status("请检查 DPI 和回报率，所有数值均须在支持范围内。", DANGER)
            return

        active = self._active_var.get()
        changed = (active != settings.active_stage
                   or [stage.dpi for stage in stages] != [stage.dpi for stage in settings.stages])
        if changed and not rog and not 0 <= active < len(stages):
            self._set_status("请选择起始 DPI 挡位。", DANGER)
            return
        if rog and any(stage.dpi % 50 for stage in stages):
            self._set_status("请将各挡 DPI 设置为 50 的整数倍。", DANGER)
            return

        # Razer stage writes also select the starting DPI. Reapply the separate
        # sensitivity in that case, but never send an unchanged polling rate.
        new_dpi = dpi if not rog and (changed or dpi != settings.dpi) else None
        new_rate = rate if rate != settings.polling_rate else None
        changes = dict(dpi=new_dpi, polling_rate=new_rate, stages=stages if changed else [])
        if not rog and changed:
            changes["active_stage"] = active
        pending = self._pending_buttons.copy()
        if not (changed or new_dpi or new_rate or pending):
            self._set_status("设置没有变化")
            return
        self._set_status("正在写入鼠标…")

        def apply(mouse):
            if changed or new_dpi or new_rate:
                mouse.apply_settings(**changes)
            for key, option in pending.items():
                mouse.set_button(key, *option)

        def done(_result):
            current = stages[active].dpi if rog and active >= 0 else dpi
            self._settings = replace(settings, stages=stages, active_stage=active,
                                     dpi=current or 0, polling_rate=rate)
            self._pending_buttons.clear()
            self._set_status("设置已应用", ACCENT)

        self._run_io(apply, done)

    def _cancel(self) -> None:
        """Closes the dialog."""
        self.destroy()

    def destroy(self) -> None:
        """Release an idle handle, or let the worker close it when finished."""
        with self._ownership:
            if self._closed:
                return
            self._closed = True
            controller, self.controller = self.controller, None
        if self._timer is not None:
            self.after_cancel(self._timer)
            self._timer = None
        if controller is not None:
            controller.close()
        super().destroy()


def ask_mouse_settings(master: tk.Misc, device_name: str,
                       product_id: int | None, family: str,
                       dpi: float, *, address: str = "") -> None:
    """Shows the mouse settings window and waits for it to close."""
    dialog = MouseSettingsDialog(master, device_name, product_id, family, dpi, address=address)
    master._mouse_dialog = dialog
    try:
        master.wait_window(dialog)
    finally:
        master._mouse_dialog = None
