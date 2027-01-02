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
from ..mouseui import mouse_available, mouse_connected
from ..icon import effective_tray_theme
from ..runtime import runtime_text
from .icons import tray_image
from .mouse import MouseSession
from .settings import DesktopConfig


def device_row(d: Device):
    # Do not expose the hardware address, driver objects or device handles.
    return dict(id=TrayApp._icon_name(d), name=d.name, original=d.original_name,
                kind=d.kind, pct=d.percent, charging=d.charging, connected=d.connected,
                connection=d.subtitle, runtime=runtime_text(d), details=d.detail_rows)


class DesktopApp(TrayApp):
    config: DesktopConfig
    mouse_read_only = False
    isolated = False
    title = f"BatteryTray {__version__}"
    fallback = False
    last_poll = ""
    polling_failed = False

    def _tray_art(self, device):
        title = self._icon_title(device) if device else "未检测到已连接的设备"
        return tray_image(self.config, device), (self.title + " · " + title)[:127]

    def _poll(self):
        try:
            super()._poll()
        except Exception:
            logging.exception("Device refresh failed")
            self.polling_failed = True
        else:
            self.polling_failed = False
            self.last_poll = time.strftime("%H:%M:%S")
        # A visible window needs an acknowledgement even for an unchanged
        # reading. A future host gets the latest state on its first open.
        if self._window.host is not None:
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
                if getattr(sys, "frozen", False):
                    from installer.legacy import migrate_uninstaller
                    migrate_uninstaller()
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
            if self.fallback and poller.is_alive():
                poller.join(5)
            self._release_guard(watcher)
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
        self._tk_wake = None
        self._tk_worker = None
        self.toast = None
        self.dialog = None
        self.mouse = None
        self._keris_detail = {}
        self.update_available = False
        self._closing = False
        self.host = None
        self._open_id = 0
        self._update_open_id = 0
        self._update_state = None
        self._release = None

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
            # Tk owns the Windows message pump from here on. Only wake it
            # when work arrives, including after the last toast has closed.
            self._root.bind("<<TrayPending>>", self._drain)
            self._tk_wake = threading.Event()
            self._tk_worker = threading.Thread(target=self._notify_tk, daemon=True)
            self._tk_worker.start()
            self._root.after(0, self._drain)
            self._root.mainloop()

    def _notify_tk(self):
        # event_generate can block until Tk processes the request. Keep
        # hardware reads, icon callbacks and the host reader independent.
        while self._tk_wake.wait():
            self._tk_wake.clear()
            root = self._root
            if self._closing or root is None:
                return
            try:
                root.event_generate("<<TrayPending>>", when="tail")
            except RuntimeError:
                if self._closing:
                    return
                raise

    def after(self, delay, callback):
        # TrayApp schedules shutdown here after an interactive update.
        if self._root is not None:
            return self._root.after(delay, callback)
        timer = threading.Timer(delay / 1000, self.post, args=(callback,))
        timer.daemon = True
        timer.start()
        return timer

    def destroy(self):
        self._closing = True
        self._close_mouse()
        if self._tk_wake is not None:
            self._tk_wake.set()
        # A concurrent event_generate needs the Tcl interpreter to finish.
        # Keep its message pump alive until the notifier has returned.
        if self._tk_worker is not None and self._tk_worker.is_alive():
            self._root.after(10, self.destroy)
            return
        if self._root is not None:
            self._root.destroy()
            self._root = None

    def _start_host(self):
        """Only a request for a WebView window needs the desktop process."""
        base = (Path(sys._MEIPASS) / "trial" if getattr(sys, "frozen", False)
                else Path(__file__).resolve().parents[2] / "build/trial/host")
        profile = Path(os.environ.get("LOCALAPPDATA") or config_dir().parent) / config_dir().name
        title = self.app.title if self.app.isolated else "BatteryTray"
        self.host = subprocess.Popen(
            [str(base / "BatteryTray.UI.exe"), str(profile / "WebView2"), title],
            cwd=base, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            text=True, encoding="utf-8", creationflags=subprocess.CREATE_NO_WINDOW,
        )
        threading.Thread(target=self._listen, args=(self.host,), daemon=True).start()

    def post(self, func, *args):
        self.pending.put((func, args))
        if self._tk_wake is not None:
            self._tk_wake.set()

    def _run_next(self):
        func, args = self.pending.get()
        try:
            func(*args)
        except Exception:
            logging.exception("Desktop UI callback failed")

    def _drain(self, event=None):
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
        self._close_mouse()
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

    def remember_keris(self, device, state):
        key = TrayApp._icon_name(device)
        if state.get("kerisBle") and state.get("phase") == "ready":
            self._keris_detail[key] = state["dpi"]
        elif state["phase"] == "failed":
            self._keris_detail.pop(key, None)
        self.publish()

    def _device_rows(self):
        devices = self.app.visible()
        if self.mouse is not None and not self.mouse.state.get("offline"):
            target = self.mouse.device
            if not mouse_available(devices, target.original_name, target.product_id, target.address):
                self.mouse.disconnected()
        rows = [device_row(d) for d in devices]
        present = {d["id"] for d in rows if d["connected"]}
        self._keris_detail = {k: v for k, v in self._keris_detail.items() if k in present}
        for row in rows:
            if row["id"] in self._keris_detail:
                row["details"].append(("上次读取的 DPI", str(self._keris_detail[row["id"]])))
        return rows

    def publish(self, cmd="snapshot"):
        if self._closing or self.app._stop.is_set():
            return
        if cmd in ("home", "settings", "panel", "update", "mouse"):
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
        rows = self._device_rows()
        extra = {}
        if cmd == "update":
            self._update_open_id = self._open_id
            extra["updateState"] = self._update_state
        elif cmd == "mouse":
            extra["mouseState"] = self.mouse.state
        self.send(cmd, openId=self._open_id, settings=cfg.controls(), **extra,
                  version=None if self.app.isolated else __version__,
                  updateAvailable=self.update_available,
                  devices=rows,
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
        if self.app.isolated or self._closing or self.app._stop.is_set():
            return
        if self._update_state is not None:
            self.publish("update")  # Focus the existing view, including a running download.
        else:
            self._check_update()

    def _set_update_state(self, phase, **details):
        self._update_state = dict(phase=phase, **details)
        self.send("updateState", updateState=self._update_state)

    def _check_update(self):
        self._release = None
        request = dict(phase="checking")
        opening = self._update_state is None
        self._update_state = request
        if opening:
            self.publish("update")
        else:
            self.send("updateState", updateState=request)
        if self.host is None:
            return

        def found(release):
            # The user may already have closed and reopened the window.
            if self._update_state is not request:
                return
            self._release = release
            self.app.note_update_found(release)
            if release is None:
                self._set_update_state("current")
            else:
                self._show_release("available")

        def failed(reason):
            if self._update_state is request:
                self._set_update_state("checkFailed", reason=reason)

        def retry(attempt, reason):
            if self._update_state is request:
                # Keep the same identity until this check finishes or is closed.
                request.update(phase="retrying", operation="check",
                               attempt=attempt, reason=reason)
                self.send("updateState", updateState=request)

        self.app.check_update_async(on_result=found, on_error=failed,
                                    on_retry=retry, refresh=not opening)

    def _show_release(self, phase, reason=""):
        from ..release_notes import clean_notes

        release = self._release
        self._set_update_state(phase, version=release.version.lstrip("vV"),
                               size=release.size_text, notes=clean_notes(release.notes),
                               automatic=bool(release.program_url), setup=bool(release.setup_url),
                               reason=reason)

    def _update_action(self, action):
        if self.app.isolated or not self._update_state:
            return
        phase = self._update_state["phase"]
        if phase in ("checking", "downloading", "retrying", "done"):
            return
        release = self._release
        if action == "check":
            self._check_update()
        elif phase == "checkFailed" and action == "releases":
            if not self._open_release_link(update.RELEASES_PAGE_URL):
                self._set_update_state(phase, reason="无法打开浏览器，请检查默认浏览器设置。")
        elif release is None:
            return
        elif action == "skip":
            self.app.skip_update_version(release.version)
            self._update_state = self._release = None
            self.send("dismissUpdate")
        elif action in ("notes", "setup"):
            # Only the parent knows the URLs. The page can select a link, never supply one.
            url = release.setup_url if action == "setup" else release.url
            if not self._open_release_link(url):
                self._show_release(phase, "无法打开浏览器，请检查默认浏览器设置。")
        elif action == "install" and release.program_url:
            self._download_update(release)

    @staticmethod
    def _open_release_link(url):
        import webbrowser

        try:
            return url.startswith("https://") and webbrowser.open(url)
        except (webbrowser.Error, OSError):
            logging.exception("Could not open release link")
            return False

    def _download_update(self, release):
        version = release.version.lstrip("vV")

        def progress(read, total):
            percent = min(100, read * 100 // total) if total else None
            received = update.size_text(read)
            if (self._update_state.get("percent") == percent
                    and self._update_state.get("received") == received):
                return
            self._set_update_state("downloading", version=version, percent=percent,
                                   received=received, size=update.size_text(total))

        def retry(attempt, reason):
            self._set_update_state("retrying", version=version, attempt=attempt, reason=reason)

        self._set_update_state("downloading", version=version, percent=None)
        self.app.download_update_async(
            release, on_progress=progress, on_retry=retry,
            on_done=lambda: self._set_update_state("done", version=version),
            on_error=lambda reason: self._show_release("installFailed", reason))

    def _close_mouse(self):
        if self.mouse is not None:
            self.mouse.close()
            self.mouse = None

    def _open_mouse(self, device):
        if not mouse_connected(device):
            self.app.request_refresh()
            return
        if self.mouse is not None and self.mouse.state.get("offline"):
            self._close_mouse()
        if self.mouse is not None:
            # Keep unsaved edits and the handle bound to the original device.
            self.send("focusMouse")
            return
        self.mouse = MouseSession(self, device, self._open_id + 1,
                                  read_only=self.app.mouse_read_only)
        self.publish("mouse")
        self.mouse.worker.start()

    def _mouse_event(self, event):
        session = self.mouse
        if (not session or type(event.get("openId")) is not int
                or event["openId"] != session.open_id):
            return
        if event["op"] == "mouseClosed":
            self._close_mouse()
            return
        target = session.device
        if not mouse_available(self.app.visible(), target.original_name, target.product_id, target.address):
            session.disconnected()
            self.app.request_refresh()
            return
        session.action(event)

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
                self._close_mouse()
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
            elif op == "updateAction":
                self._update_action(event.get("action"))
            elif op == "updateClosed" and event.get("openId") == self._update_open_id:
                # A hidden download continues even if the idle host is retired.
                state = self._update_state
                if state and (state.get("operation") == "check" or
                              state["phase"] not in ("downloading", "retrying", "done")):
                    self._update_state = self._release = None
            elif op in ("mouseAction", "mouseClosed"):
                self._mouse_event(event)
            elif op in ("rename", "mouse"):
                device = next((d for d in self.app.visible()
                               if TrayApp._icon_name(d) == event.get("id")), None)
                if op == "mouse" and device is None:
                    self.publish()
                    return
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
                elif device.kind == "mouse":
                    self._open_mouse(device)
            elif op == "fatal":
                logging.error("WebView2: %s", event.get("message"))
                self._disconnected(host)
        except (ValueError, OSError) as exc:
            logging.exception("Could not apply UI change")
            self.send("error", message=str(exc) if isinstance(exc, ValueError)
                      else "无法保存，请检查配置目录的写入权限")
