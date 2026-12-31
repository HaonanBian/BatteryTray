"""Upgrade and desktop checks. Run with pytest alongside verify_all.py."""

import io
import json
from unittest.mock import Mock

import pytest

from batterytray import __version__, update
from batterytray.app import Device, TrayApp
from batterytray.trial import app as desktop
from batterytray.trial.settings import DesktopConfig


@pytest.mark.parametrize("latest,current,expected", [
    ("v3.0.0-beta.1", "2.3.1", True),
    ("v3.0.0-beta.1", "3.0.0-beta.1", False),
    ("v3.0.0-beta.10", "3.0.0-beta.2", True),
    ("v3.0.0-beta.3", "3.0.0-beta.10", False),
    ("v3.0.0", "3.0.0-beta.1", True),
    ("v3.0.0-beta.1", "3.0.0", False),
    ("v2.3.2", "3.0.0-beta.1", False),
    ("v3.0.1", "3.0.0-beta.1", True),
    ("v3.0.1", "2.3.2", True),
    ("v3.0.1", "3.0.1", False),
    ("v3.0.2", "3.0.1", True),
    ("v3.0.2", "3.0.2", False),
])
def test_beta_update_order(latest, current, expected):
    assert update.is_newer(latest, current) is expected


@pytest.mark.parametrize("poll,threshold", [(45, 17), (15, 1), (3600, 100), (180, 20)])
def test_upgrade_preserves_legacy_settings(monkeypatch, tmp_path, poll, threshold):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    folder = tmp_path / "BatteryTray"
    folder.mkdir()
    path = folder / "config.json"
    old = dict(poll_interval=poll, low_battery_threshold=threshold,
               devices=["Mouse"], enabled_kinds=["mouse"], custom_names={"Mouse": "鼠标"},
               autostart=True, show_every_device=False, show_mouse_runtime=False,
               notify_low_battery=False, skipped_version="2.3.0", tray_theme="dark")
    original = json.dumps(old)
    path.write_text(original, encoding="utf8")
    cfg = DesktopConfig.load()
    assert path.read_text(encoding="utf8") == original
    draft = dict(cfg.controls(), theme=3, mainLink=False, settingsLink=True)
    cfg.changed(draft).save()
    saved = DesktopConfig.load()
    assert saved.controls() == draft
    assert all(getattr(saved, k) == v for k, v in old.items())
    assert not (tmp_path / "BatteryTrayTrial").exists()
    device = Device("Mouse", 65, kind="mouse")
    beta = desktop.DesktopApp(saved)
    assert beta._icon_name(device) == TrayApp._icon_name(device)
    assert desktop.device_row(device)["id"] == beta._icon_name(device)
    assert beta._icon_name(device) != desktop.TrialApp._icon_name(device)
    assert beta._tray_art(device)[1].startswith(f"BatteryTray {__version__} · ")


def test_bad_color_does_not_reset_legacy_settings(monkeypatch, tmp_path):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    DesktopConfig(poll_interval=45, night=["invalid"], style=50,
                  custom_names={"Mouse": "鼠标"}, notify_low_battery=False).save()
    cfg = DesktopConfig.load()
    assert cfg.poll_interval == 45 and not cfg.notify_low_battery
    assert cfg.custom_names == {"Mouse": "鼠标"}
    assert cfg.night == [None, None, None] and cfg.style == 2


@pytest.mark.parametrize("key,value", [("poll", 14), ("poll", 3601),
                                       ("threshold", True), ("threshold", 101)])
def test_invalid_draft_rejected(key, value):
    cfg = DesktopConfig()
    draft = cfg.controls()
    draft[key] = value
    with pytest.raises(ValueError):
        cfg.changed(draft)


def test_beta_keeps_update_and_startup_menu(monkeypatch, tmp_path):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    app = desktop.DesktopApp(DesktopConfig())
    app._window = Mock()
    menu = {item.text: item for item in app._tray_menu(Mock())}
    assert {"Start with Windows", "打开启动文件夹", "检查更新"} <= menu.keys()
    menu["检查更新"]._action(None, None)
    app._window.post.assert_called_once_with(app._window.open_update_check)
    preview = desktop.TrialApp(DesktopConfig())
    assert "检查更新" not in [item.text for item in preview._tray_menu(Mock())]


def test_missing_host_releases_mutex_before_fallback(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    guard = Mock()
    monkeypatch.setattr(desktop.singleton, "acquire", lambda: guard)
    monkeypatch.setattr(update, "remove_helper_folder", Mock())
    monkeypatch.setattr(desktop, "DesktopWindow", Mock(side_effect=FileNotFoundError))
    classic = []

    def run(app):
        guard.release.assert_called_once_with()
        classic.append(app)

    monkeypatch.setattr(TrayApp, "run", run)
    cfg = DesktopConfig(theme=3)
    desktop.DesktopApp(cfg).run()
    assert len(classic) == 1 and classic[0].config is cfg
    assert classic[0].show_window_on_start


@pytest.fixture
def tray_window(tmp_path, monkeypatch):
    """Run the desktop bridge without starting Tk, hardware or WebView2."""
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setattr(desktop, "set_dpi_aware", lambda: 1)
    monkeypatch.setattr(desktop, "effective_tray_theme", lambda theme: "light")
    monkeypatch.setattr(desktop.subprocess, "Popen", Mock(side_effect=lambda *a, **kw: Mock()))
    monkeypatch.setattr(desktop, "threading", Mock())
    app = desktop.DesktopApp(DesktopConfig())
    app._window = desktop.DesktopWindow(app)
    return app._window


@pytest.mark.parametrize("style", [0, 1, 2])
def test_tray_icon_encodes_without_full_pillow_scan(tray_window, monkeypatch, style):
    from PIL import Image

    monkeypatch.setattr(Image, "init", Mock(side_effect=AssertionError("full codec scan")))
    tray_window.app.config.style = style
    for d in (None, Device("Mouse", 9, kind="mouse"), Device("Keyboard", 100, True, "keyboard")):
        image, _ = tray_window.app._tray_art(d)
        output = io.BytesIO()
        image.save(output, "ICO")
        output.seek(0)
        with Image.open(output, formats=["ICO"]) as decoded:
            assert decoded.size == image.size
            assert decoded.convert("RGBA").tobytes() == image.convert("RGBA").tobytes()
    Image.init.assert_not_called()


@pytest.mark.parametrize("isolated", [False, True])
def test_only_the_updatable_app_sends_its_version(tray_window, isolated):
    tray_window.app.isolated = isolated
    tray_window.show()
    message = json.loads(tray_window.host.stdin.write.call_args.args[0])
    assert message["version"] == (None if isolated else __version__)
    title = desktop.subprocess.Popen.call_args.args[0][-1]
    if not isolated:
        assert title == "BatteryTray"
    tray_window.stop_host()


def test_tray_queue_handles_open_refresh_and_exit_without_tk(tray_window):
    window = tray_window
    window.app._show_window()
    window.post(window.set_update_available, True)
    window.post(window.app._quit)
    window.mainloop()
    assert window.host is not None and window.update_available
    assert window._root is None and window._closing
    window.stop_host()


def test_low_battery_switches_to_tk_once_and_preserves_pending_events(tray_window, monkeypatch):
    from batterytray import toast, window as classic

    root, notice = Mock(), Mock()
    tk = Mock(return_value=root)
    monkeypatch.setattr("tkinter.Tk", tk)
    monkeypatch.setattr(classic, "pick_font_family", lambda root: "test")
    monkeypatch.setattr(toast, "LowBatteryToast", notice)
    window = tray_window
    window.app._notify(Device("Mouse", 8))
    window.app._notify(Device("Keyboard", 6))
    window.post(window.set_update_available, True)
    window.post(window.destroy)
    root.mainloop.side_effect = window._drain
    window.mainloop()
    tk.assert_called_once_with()
    root.withdraw.assert_called_once_with()
    root.protocol.assert_called_once_with("WM_DELETE_WINDOW", window.app._quit)
    root.mainloop.assert_called_once_with()
    notice.assert_called_once_with(root, on_open=window.show)
    assert [c.args for c in notice.return_value.show.call_args_list] == [("Mouse", 8), ("Keyboard", 6)]
    assert window.update_available and window.host is None
    root.destroy.assert_called_once_with()


def test_native_dialogs_share_root_and_keep_original_mouse_identity(tray_window, monkeypatch):
    from batterytray import diagnosticdialog, mousesettingsdialog, window as classic

    root = Mock()
    tk = Mock(return_value=root)
    monkeypatch.setattr("tkinter.Tk", tk)
    monkeypatch.setattr(classic, "pick_font_family", lambda root: "test")
    diagnostic, mouse = Mock(), Mock()
    monkeypatch.setattr(diagnosticdialog, "DiagnosticDialog", diagnostic)
    monkeypatch.setattr(mousesettingsdialog, "MouseSettingsDialog", mouse)
    window = tray_window
    window.diagnose()
    diagnostic.assert_called_once_with(root, "test", window.dpi)
    assert root.app is window.app
    root.set_update_available(True)
    assert window.update_available and window.host is None
    diagnostic.return_value.winfo_exists.return_value = False
    device = Device("Mouse", 79, kind="mouse", product_id=123, original_name="Original")
    window.app.devices = [device]
    window.show()
    window._dispatch(window.host, {"op": "mouse", "id": TrayApp._icon_name(device)})
    mouse.assert_called_once_with(root, "Original", 123, "test", window.dpi)
    tk.assert_called_once_with()
    window._disconnected(window.host)
    assert window.app.fallback
    root.destroy.assert_called_once_with()


@pytest.fixture
def update_window(tray_window):
    tray_window.app.check_update_async = Mock()
    tray_window.app.download_update_async = Mock()
    tray_window.app._check_update()
    tray_window._drain()
    return tray_window


def latest_packet(window):
    return json.loads(window.host.stdin.write.call_args.args[0])


def update_action(window, action):
    window._dispatch(window.host, dict(op="updateAction", action=action))


def test_update_from_tray_and_home_shares_one_webview_without_tk(update_window):
    window = update_window
    host = window.host
    first = latest_packet(window)
    assert first["cmd"] == "update" and first["updateState"] == {"phase": "checking"}
    assert window._root is None and window.dialog is None
    window.show()
    window._dispatch(host, {"op": "update"})
    window.app.check_update_async.assert_called_once()
    assert window.host is host
    window._dispatch(host, dict(op="updateClosed", openId=first["openId"]))
    window.app.check_update_async.call_args.kwargs["on_result"](None)
    assert latest_packet(window)["updateState"]["phase"] == "current"
    assert not window.update_available and window._root is None
    update_action(window, "check")
    assert latest_packet(window)["updateState"]["phase"] == "checking"
    window.app.check_update_async.call_args.kwargs["on_error"]("连接超时")
    assert latest_packet(window)["updateState"] == dict(phase="checkFailed", reason="连接超时")
    update_action(window, "check")
    assert window.app.check_update_async.call_count == 3


def test_closed_update_drops_late_results_and_errors(update_window):
    window = update_window
    first = latest_packet(window)
    callbacks = window.app.check_update_async.call_args.kwargs
    window._dispatch(window.host, dict(op="updateClosed", openId=first["openId"]))
    window.open_update_check()
    callbacks["on_error"]("迟到的检查结果")
    callbacks["on_result"](update.Release("v4", "https://example.test"))
    assert latest_packet(window)["updateState"]["phase"] == "checking"
    assert not window.update_available
    assert window.app.check_update_async.call_count == 2


def test_preview_cannot_open_or_act_on_updates(tray_window):
    tray_window.app.isolated = True
    tray_window.app.check_update_async = Mock()
    tray_window.open_update_check()
    assert tray_window.host is None
    tray_window.show()
    tray_window._dispatch(tray_window.host, {"op": "update"})
    update_action(tray_window, "check")
    tray_window.app.check_update_async.assert_not_called()


def test_update_release_links_and_skip_stay_in_parent(update_window, monkeypatch):
    window = update_window
    link = Mock(return_value=True)
    monkeypatch.setattr("webbrowser.open", link)
    release = update.Release("v3.0.3", "https://example.test/release",
                             notes="## 改进\n- **窗口**\n- [下载](https://example.test)",
                             setup_url="https://example.test/setup", asset_url="https://example.test/a.zip")
    window.app.check_update_async.call_args.kwargs["on_result"](release)
    state = latest_packet(window)["updateState"]
    assert state["notes"] == "改进\n· 窗口\n· 下载"
    assert state["setup"] and not state["automatic"] and window.update_available
    assert "https" not in str(state)
    update_action(window, "install")
    window.app.download_update_async.assert_not_called()
    window._dispatch(window.host, dict(op="updateAction", action="notes", url="unused"))
    link.assert_called_once_with(release.url)
    update_action(window, "setup")
    link.assert_called_with(release.setup_url)
    link.return_value = False
    update_action(window, "notes")
    assert "浏览器" in latest_packet(window)["updateState"]["reason"]
    update_action(window, "skip")
    assert not window.update_available and DesktopConfig.load().skipped_version == "3.0.3"
    assert latest_packet(window)["cmd"] == "dismissUpdate"


def test_update_progress_retry_reopen_and_restart(update_window):
    window = update_window
    first = latest_packet(window)
    release = update.Release("v3.0.3", "https://example.test", asset_size=2097152,
                             program_url="https://example.test/program.exe")
    window.app.check_update_async.call_args.kwargs["on_result"](release)
    state = latest_packet(window)["updateState"]
    assert state["automatic"] and not state["setup"] and state["size"] == "2.0 MB"
    update_action(window, "install")
    download = window.app.download_update_async
    assert download.call_args.args == (release,)
    callbacks = download.call_args.kwargs
    for action in ("install", "check", "skip"):
        update_action(window, action)
    download.assert_called_once()
    window.app.check_update_async.assert_called_once()
    callbacks["on_progress"](256, 0)
    assert latest_packet(window)["updateState"]["percent"] is None
    callbacks["on_retry"](1, "连接断开")
    assert latest_packet(window)["updateState"]["phase"] == "retrying"
    host = window.host
    for op in ("updateClosed", "idle"):
        window._dispatch(host, dict(op=op, openId=first["openId"]))
    callbacks["on_progress"](30, 60)
    assert window.host is None
    window.open_update_check()
    assert window.host is not host
    assert latest_packet(window)["updateState"]["percent"] == 50
    callbacks["on_error"]("文件写入失败")
    failure = latest_packet(window)["updateState"]
    assert failure["phase"] == "installFailed" and failure["reason"] == "文件写入失败"
    update_action(window, "install")
    assert download.call_count == 2
    download.call_args.kwargs["on_done"]()
    assert latest_packet(window)["updateState"]["phase"] == "done"
    window.app._schedule_stop(1.5)
    desktop.threading.Timer.assert_called_once_with(1.5, window.post, args=(window.app._quit,))
    assert window._root is None


def test_tray_only_never_starts_webview_for_polls_or_updates(tray_window):
    window = tray_window
    window.publish()
    window.set_update_available(True)
    window.send("error", message="no UI")
    window.stop_host()
    window.show()
    desktop.subprocess.Popen.assert_not_called()
    assert not window.app.fallback


@pytest.mark.parametrize("command", ["home", "settings", "panel"])
def test_first_open_uses_latest_state_and_reuses_host(tray_window, command):
    window = tray_window
    window.set_update_available(True)
    window.app.devices = [Device("Mouse", 61, kind="mouse")]
    window.app.last_poll = "11:12:13"
    window.publish(command)
    host = window.host
    first = json.loads(host.stdin.write.call_args.args[0])
    assert first["cmd"] == command and first["openId"] == 1
    assert first["devices"][0]["pct"] == 61 and first["updateAvailable"]
    assert first["refreshed"] == "11:12:13"
    assert first["devices"][0]["runtime"] == "正在收集电量数据…"
    assert window._root is None
    window.open_settings()
    window._dispatch(host, {"op": "idle", "openId": 1})
    assert window.host is host
    desktop.subprocess.Popen.assert_called_once()
    window.stop_host()
    host.stdin.close.assert_called_once()
    host.wait.assert_called_once()


def test_idle_teardown_and_reopen_ignore_retired_host_messages(tray_window):
    window = tray_window
    window.show()
    old = window.host
    old.stdout = io.StringIO('{"op":"idle","openId":1}\n{"op":"fatal"}\n')
    window._listen(old)
    window._drain()
    assert window.host is None and not window.app.fallback
    worker = desktop.threading.Thread.call_args.kwargs
    worker["target"](*worker["args"])
    old.stdin.close.assert_called_once()
    old.wait.assert_called_once()

    window.app.devices = [Device("Keyboard", 74, kind="keyboard")]
    window.publish()
    assert window.host is None
    window.toggle_panel()
    current = window.host
    assert current is not old
    assert json.loads(current.stdin.write.call_args.args[0])["devices"][0]["pct"] == 74
    window._dispatch(old, {"op": "fatal"})
    window._disconnected(old)
    assert not window.app.fallback and window.host is current
    window._disconnected(current)
    assert window.app.fallback
    assert window._closing


def test_delayed_launch_failure_uses_classic_fallback(tray_window):
    desktop.subprocess.Popen.side_effect = FileNotFoundError
    tray_window.open_settings()
    assert tray_window.app.fallback and tray_window.host is None
    assert tray_window._closing


def test_broken_active_host_pipe_still_falls_back(tray_window):
    tray_window.show()
    tray_window.host.stdin.flush.side_effect = BrokenPipeError
    tray_window.publish()
    tray_window._drain()
    assert tray_window.app.fallback
    assert tray_window._closing
