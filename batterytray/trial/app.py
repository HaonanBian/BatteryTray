"""The original polling and notification stack with a separate desktop shell."""

from __future__ import annotations

import json
import logging
import os
import queue
import subprocess
import sys
import threading
import time
from dataclasses import replace
from pathlib import Path

import pystray

from .. import __version__, singleton, update
from ..app import Device, TrayApp
from ..config import config_dir
from ..dpi import set_dpi_aware
from ..icon import effective_tray_theme
from ..runtime import runtime_text
from .icons import tray_image
from .settings import DesktopConfig


def device_row(d: Device):
    # Do not expose the hardware address, driver objects or device handles.
    return dict(id=TrayApp._icon_name(d), name=d.name, original=d.original_name,
                kind=d.kind, pct=d.percent, charging=d.charging, connected=d.connected,
                connection=d.subtitle, runtime=runtime_text(d), details=d.detail_rows)


class DesktopApp(TrayApp):
    config: DesktopConfig
    isolated = False
    title = f"BatteryTray {__version__}"
    fallback = False
    last_poll = ""
    polling_failed = False

    def _tray_art(self, device):
        title = self._icon_title(device) if device else "未检测到已连接的设备"
        return tray_image(self.config, device), (self.title + " · " + title)[:127]

    def _tray_menu(self, icon):
        items = list(super()._tray_menu(icon))
        items.insert(-1, pystray.MenuItem("使用许可（禁止商用）", self._open_license))
        return pystray.Menu(*items)

    def _open_license(self):
        folder = (Path(sys._MEIPASS) / "licenses" if getattr(sys, "frozen", False)
                  else Path(__file__).resolve().parents[2])
        subprocess.Popen(["notepad.exe", str(folder / "LICENSE")])

    def _poll(self):
        try:
            super()._poll()
        except Exception:
            logging.exception("Device refresh failed")
            self.polling_failed = True
        else:
            self.polling_failed = False
            self.last_poll = time.strftime("%H:%M:%S")
        # A manual refresh must finish even if nothing changed.
        self._post_to_window(self._window.publish)

    def _apply_to_window(self, window, devices):
        # A settings save may have occurred during a hardware read.
        self._sync_tray_icons(self.visible())

    def visible(self):
        with self._lock:
            current = list(self.devices)
        cfg = self.config
        return [replace(d, name=cfg.display_name(d.original_name)) for d in current
                if (cfg.devices or d.kind in cfg.kinds)
                and (not cfg.hide_disconnected or (d.connected and d.percent is not None))]

    def apply_config(self, config):
        # The UI is acknowledged only after the new file is in place.
        config.save()
        self.config = config
        self._shown_signature = None
        self.request_refresh()
        self._sync_tray_icons(self.visible())

    def run(self):
        guard = singleton.acquire()
        if not guard:
            if self.isolated:
                singleton.request_show()
            else:
                singleton.show_running_instance()
            return
        self._guard = guard
        watcher = threading.Thread(target=self._watch_show_requests, daemon=True)
        poller = threading.Thread(target=self._loop, daemon=True)
        try:
            folder = config_dir()
            folder.mkdir(parents=True, exist_ok=True)
            if not self.isolated:
                update.remove_helper_folder()
            log_name = "trial.log" if self.isolated else "desktop.log"
            logging.basicConfig(filename=folder / log_name, encoding="utf-8",
                                level=logging.WARNING)
            self._window = DesktopWindow(self)
            watcher.start()
            self._sync_tray_icons([])
            if self.isolated or self.show_window_on_start:
                self._window.show()
            if not self.isolated:
                self.check_update_silently()
            poller.start()
            self._window.mainloop()
        except Exception as exc:
            logging.exception("Desktop startup failed")
            if self.isolated:
                from tkinter import messagebox

                messagebox.showerror(self.title, f"无法启动试用版。\n{exc}")
            else:
                self.fallback = True
        finally:
            self._stop.set()
            self._wake.set()
            if self._window:
                self._window.stop_host()
            with self._icon_lock:
                for icon in self._icons.values():
                    icon.stop()
                self._icons.clear()
            if watcher.is_alive():
                watcher.join(1)
            if self.fallback and poller.is_alive():
                poller.join(5)
            guard.release()
        # An in-place upgrade must remain usable without the Edge runtime.
        # Stop the old tray and release its mutex before starting the Tk UI.
        if self.fallback:
            classic = TrayApp(self.config)
            classic.show_window_on_start = True
            classic.run()


class TrialApp(DesktopApp):
    """Local preview only. Never register for startup or offer updates."""

    isolated = True
    title = "BatteryTray 试用版"

    @staticmethod
    def _icon_name(device):
        return "Trial-" + TrayApp._icon_name(device)

    def _tray_menu(self, icon):
        item = pystray.MenuItem
        return pystray.Menu(
            item("查看电量", self._toggle_panel, default=True),
            item("打开主窗口 · 试用版", self._show_window),
            item("立即刷新", self.request_refresh),
            item("设置", self._open_settings),
            item("设备诊断", lambda: self._post_to_window(self._window.diagnose)),
            pystray.Menu.SEPARATOR,
            item("退出试用版", self._quit),
        )


class DesktopWindow:
    """Dispatch tray and WebView events on the main thread, even before Tk starts."""

    def __init__(self, app: DesktopApp):
        self.dpi = set_dpi_aware()
        self._root = None
        self.app = app
        self.pending = queue.SimpleQueue()
        self.toast = None
        self.dialog = None
        self.update_available = False
        self._closing = False
        self.host = None
        self._open_id = 0

    def _tk_root(self):
        if self._root is None:
            import tkinter as tk
            from ..window import pick_font_family

            root = tk.Tk()
            root.withdraw()
            root.title(self.app.title)
            root.protocol("WM_DELETE_WINDOW", self.app._quit)
            root.dpi = self.dpi
            root.family = pick_font_family(root)
            root.app = self.app
            root.set_update_available = self.set_update_available
            self._root = root
        return self._root

    def mainloop(self):
        # pystray owns its own Windows message loop. Until a native dialog
        # needs Tk we can sleep between callbacks, with no periodic timer.
        while self._root is None and not self._closing:
            self._run_next()
        if not self._closing:
            self._root.after(0, self._drain)
            self._root.mainloop()

    def after(self, delay, callback):
        # TrayApp schedules shutdown here after an interactive update.
        return self._tk_root().after(delay, callback)

    def destroy(self):
        self._closing = True
        if self._root is not None:
            self._root.destroy()
            self._root = None

    def _start_host(self):
        """Only a request for a WebView window needs the desktop process."""
        base = (Path(sys._MEIPASS) / "trial" if getattr(sys, "frozen", False)
                else Path(__file__).resolve().parents[2] / "build/trial/host")
        profile = Path(os.environ.get("LOCALAPPDATA") or config_dir().parent) / config_dir().name
        self.host = subprocess.Popen(
            [str(base / "BatteryTray.UI.exe"), str(profile / "WebView2"), self.app.title],
            cwd=base, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            text=True, encoding="utf-8", creationflags=subprocess.CREATE_NO_WINDOW,
        )
        threading.Thread(target=self._listen, args=(self.host,), daemon=True).start()

    def post(self, func, *args):
        self.pending.put((func, args))

    def _run_next(self):
        func, args = self.pending.get()
        try:
            func(*args)
        except Exception:
            logging.exception("Desktop UI callback failed")

    def _drain(self):
        if self._root is not None:
            self._root.after(50, self._drain)
        while not self.pending.empty() and not self._closing:
            self._run_next()

    def _listen(self, host):
        try:
            with host.stdout:
                for line in host.stdout:
                    if len(line) <= 16384:
                        self.post(self._dispatch, host, json.loads(line))
        except (ValueError, OSError):
            logging.exception("Reading the interface process failed")
        finally:
            self.post(self._disconnected, host)

    def _disconnected(self, host):
        if host is self.host and not self._closing and not self.app._stop.is_set():
            self._closing = True
            if self.app.isolated:
                from tkinter import messagebox

                messagebox.showerror(self.app.title,
                                     "界面进程已退出。请检查 Microsoft Edge WebView2 运行时后重试。")
            else:
                logging.warning("WebView2 unavailable, switching to the classic window")
                self.app.fallback = True
            self.destroy()

    def send(self, cmd, **values):
        if self._closing or self.host is None:
            return
        try:
            self.host.stdin.write(json.dumps(dict(cmd=cmd, **values),
                                               ensure_ascii=True) + "\n")
            self.host.stdin.flush()
        except (OSError, ValueError):
            self.post(self._disconnected, self.host)

    def stop_host(self):
        self._closing = True
        if self.host is not None:
            host, self.host = self.host, None
            self._stop_process(host)

    @staticmethod
    def _stop_process(host):
        try:
            host.stdin.close()
        except OSError:
            pass
        try:
            host.wait(timeout=4)
        except subprocess.TimeoutExpired:
            host.terminate()
            host.wait(timeout=3)

    def publish(self, cmd="snapshot"):
        if self._closing or self.app._stop.is_set():
            return
        if cmd in ("home", "settings", "panel"):
            self._open_id += 1
            if self.host is None:
                try:
                    self._start_host()
                except OSError:
                    logging.exception("Could not start the desktop interface")
                    self._disconnected(None)
                    return
        elif self.host is None:
            return
        cfg = self.app.config
        self.send(cmd, openId=self._open_id, settings=cfg.controls(),
                  version=None if self.app.isolated else __version__,
                  updateAvailable=self.update_available,
                  devices=[device_row(d) for d in self.app.visible()],
                  taskDark=effective_tray_theme("system") == "dark",
                  refreshed=self.app.last_poll, failed=self.app.polling_failed)

    def show(self):
        self.publish("home")

    def open_settings(self):
        self.publish("settings")

    def toggle_panel(self):
        self.publish("panel")

    def set_update_available(self, available):
        self.update_available = available
        self.publish()

    def open_update_check(self):
        if not self.app.isolated and not self._focus_dialog():
            from ..window import show_update_dialog

            self.dialog = show_update_dialog(self._tk_root())

    def diagnose(self):
        from ..diagnosticdialog import DiagnosticDialog

        if not self._focus_dialog():
            root = self._tk_root()
            self.dialog = DiagnosticDialog(root, root.family, root.dpi)

    def _focus_dialog(self):
        if self.dialog is None or not self.dialog.winfo_exists():
            return False
        self.dialog.deiconify()
        self.dialog.lift()
        self.dialog.focus_force()
        return True

    def notify_low_battery(self, device):
        from ..toast import LowBatteryToast

        if self.toast is None or not self.toast.winfo_exists():
            self.toast = LowBatteryToast(self._tk_root(), on_open=self.show)
        self.toast.show(device.name, device.percent)

    def _dispatch(self, host, event):
        if host is not self.host or self._closing or not isinstance(event, dict):
            return
        op = event.get("op")
        if op == "idle":
            # A tray click can cross an idle notification in the pipes. Only
            # retire the host if it has seen our most recent open request.
            if event.get("openId") == self._open_id:
                self.host = None
                threading.Thread(target=self._stop_process, args=(host,)).start()
            return
        try:
            if op == "save":
                self.app.apply_config(self.app.config.changed(event.get("settings")))
                self.publish("saved")
            elif op == "refresh":
                self.app.request_refresh()
            elif op == "diagnose":
                self.diagnose()
            elif op == "update":
                self.open_update_check()
            elif op in ("rename", "mouse"):
                device = next((d for d in self.app.visible()
                               if TrayApp._icon_name(d) == event.get("id")), None)
                if device is None:
                    raise ValueError("设备列表有变化，请刷新后重试")
                if op == "rename":
                    name = event.get("name")
                    if (not isinstance(name, str) or len(name) > 32
                            or any(ord(c) < 32 for c in name)):
                        raise ValueError("设备名称最多 32 个字符")
                    cfg = replace(self.app.config, custom_names=self.app.config.custom_names.copy())
                    cfg.set_custom_name(device.original_name, name)
                    self.app.apply_config(cfg)
                    self.publish("renamed")
                elif device.kind == "mouse" and not self._focus_dialog():
                    from ..mousesettingsdialog import MouseSettingsDialog

                    # The original name identifies the vendor even after a rename.
                    root = self._tk_root()
                    self.dialog = MouseSettingsDialog(root, device.original_name, device.product_id,
                                                      root.family, root.dpi)
            elif op == "fatal":
                logging.error("WebView2: %s", event.get("message"))
                self._disconnected(host)
        except (ValueError, OSError) as exc:
            logging.exception("Could not apply UI change")
            self.send("error", message=str(exc) if isinstance(exc, ValueError)
                      else "无法保存，请检查配置目录的写入权限")
