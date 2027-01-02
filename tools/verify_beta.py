"""Upgrade and desktop checks. Run with pytest alongside verify_all.py."""

import io
import json
import threading
from dataclasses import replace
from unittest.mock import Mock

import pytest

from batterytray import __version__, update
from batterytray.app import Device, TrayApp
from batterytray.drivers import mouseadapter, mouseconfig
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
    ("v3.1.0", "2.3.2", True),
    ("v3.1.0", "3.0.2", True),
    ("v3.1.0", "3.1.0", False),
    ("v3.1.1", "2.3.2", True),
    ("v3.1.1", "3.0.2", True),
    ("v3.1.1", "3.1.0", True),
    ("v3.1.1", "3.1.1", False),
    ("v3.1.2", "3.1.1", True),
    ("v3.1.2", "3.1.2", False),
    ("v3.1.1", "3.1.2", False),
    ("v3.1.3", "3.1.2", True),
    ("v3.1.3", "3.1.3", False),
    ("v3.1.2", "3.1.3", False),
    ("v3.1.4", "3.1.3", True),
    ("v3.1.4", "3.1.4", False),
    ("v3.1.3", "3.1.4", False),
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
    assert not any("使用许可" in label for label in menu)
    assert menu["查看电量"].default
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


def test_one_hid_snapshot_per_poll_and_fresh_one_off_reads(monkeypatch):
    from batterytray.drivers import hidsupport as hid

    source = [{"vendor_id": 1, "path": "one"}, {"vendor_id": 2, "path": "two"}]
    scan = Mock(side_effect=lambda *args: [dict(d) for d in source
                                          if not args or d["vendor_id"] == args[0]])
    monkeypatch.setattr(hid.hid, "enumerate", scan)
    hid.begin_cycle()
    try:
        hid.enumerate_interfaces(1)[0]["path"] = "edited"
        assert hid.enumerate_interfaces(2) == source[1:]
        assert hid.enumerate_interfaces() == source
        assert hid.enumerate_interfaces(3) == []
        scan.assert_called_once_with()
    finally:
        hid.end_cycle()
    source.clear()
    hid.begin_cycle()
    try:
        assert hid.enumerate_interfaces(1) == []
        assert scan.call_count == 2
    finally:
        hid.end_cycle()
    assert hid.enumerate_interfaces(1) == []
    scan.assert_called_with(1)


def test_failed_full_scan_preserves_vendor_reads_and_diagnostic_error(monkeypatch):
    from batterytray.drivers import hidsupport as hid

    monkeypatch.setattr(hid, "_failure_count", 0)
    monkeypatch.setattr(hid, "_last_error", "")
    scan = Mock(side_effect=[OSError("full"), [{"vendor_id": 1}], OSError("report")])
    monkeypatch.setattr(hid.hid, "enumerate", scan)
    hid.begin_cycle()
    try:
        assert hid.enumerate_interfaces(1) == hid.enumerate_interfaces(1) == [{"vendor_id": 1}]
        scan.assert_called_with(1)
        assert hid.enumerate_interfaces() == []
        assert hid.failure_count() == 1 and hid.last_error() == "full"
    finally:
        hid.end_cycle()
    with hid.capture_probes():
        assert hid.enumerate_interfaces(1) == []
        assert hid.enumerate_interfaces() == []
        assert hid.failure_count() == 1 and hid.last_error() == "report"
    assert scan.call_count == 3


def test_bluetooth_only_looks_up_names_for_reported_batteries(monkeypatch):
    from batterytray.drivers import bluetooth

    api = Mock()
    api.SetupDiEnumDeviceInfo.side_effect = [True, True, True, False]
    monkeypatch.setattr(bluetooth, "setupapi", api)
    monkeypatch.setattr(bluetooth, "_read_registry_devices", lambda: {})
    monkeypatch.setattr(bluetooth, "_cached_radio_connected_addresses", lambda: {})
    monkeypatch.setattr(bluetooth, "_read_byte_property", Mock(side_effect=[None, 0, 62]))
    lookup = Mock(return_value="")
    monkeypatch.setattr(bluetooth, "_friendly_name", lookup)
    assert bluetooth.read_devices() == []
    lookup.assert_called_once()
    api.SetupDiDestroyDeviceInfoList.assert_called_once_with(api.SetupDiGetClassDevsW.return_value)


def test_listener_wakes_for_show_and_stops_before_release(monkeypatch):
    from uuid import uuid4

    key = "Local\\BatteryTray-listener-" + uuid4().hex
    monkeypatch.setattr(desktop.singleton, "MUTEX_NAME", key)
    monkeypatch.setattr(desktop.singleton, "SHOW_EVENT_NAME", key + "-show")
    app = desktop.DesktopApp(DesktopConfig())
    app._guard = desktop.singleton.acquire()
    shown = threading.Event()
    app._post_to_window = Mock(side_effect=lambda callback: shown.set())
    watcher = threading.Thread(target=app._watch_show_requests, daemon=True)
    watcher.start()
    try:
        assert desktop.singleton.request_show()
        assert shown.wait(2)
    finally:
        app._stop.set()
        app._release_guard(watcher)
    assert not watcher.is_alive()
    app._post_to_window.assert_called_once_with(app._show_window)
    assert not desktop.singleton.request_show()


def test_late_placeholder_does_not_leave_a_tray_thread(monkeypatch):
    app = desktop.DesktopApp(DesktopConfig())

    def make_icon(name, **kwargs):
        icon = Mock()
        icon.name = name
        return icon

    monkeypatch.setattr(desktop.pystray, "Icon", make_icon)
    app._sync_tray_icons([])
    placeholder = app._icons["BatteryTray-none"]
    app._sync_tray_icons([Device("Mouse", 66)])
    placeholder.stop.reset_mock()
    placeholder.run_detached.call_args.kwargs["setup"](placeholder)
    placeholder.stop.assert_called_once_with()
    current = next(iter(app._icons.values()))
    current.run_detached.call_args.kwargs["setup"](current)
    assert current.visible is True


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


def test_unchanged_poll_only_wakes_an_active_host(tray_window, monkeypatch):
    monkeypatch.setattr(TrayApp, "_poll", lambda self: None)
    window = tray_window
    window.app._poll()
    assert window.pending.empty()
    window.toggle_panel()
    assert latest_packet(window)["refreshed"] == window.app.last_poll
    window.host.stdin.write.reset_mock()
    window.app._poll()
    window._drain()
    window.host.stdin.write.assert_called_once()
    assert latest_packet(window)["cmd"] == "snapshot"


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
    desktop.threading.Thread.return_value.is_alive.return_value = False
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
    root.bind.assert_called_once_with("<<TrayPending>>", window._drain)
    root.after.assert_called_once_with(0, window._drain)


def test_tk_wakes_on_demand_and_stops_on_shutdown(tray_window):
    window = tray_window
    window._root = root = Mock()
    window._tk_wake = threading.Event()
    notified = threading.Event()
    root.event_generate.side_effect = lambda *args, **kw: notified.set()
    worker = threading.Thread(target=window._notify_tk, daemon=True)
    worker.start()
    try:
        for available in (True, False):
            notified.clear()
            window.post(window.set_update_available, available)
            assert notified.wait(2)
            window._drain()
            assert window.update_available is available
    finally:
        window.destroy()
        worker.join(2)
    assert not worker.is_alive()
    assert root.event_generate.call_count == 2
    root.event_generate.assert_called_with("<<TrayPending>>", when="tail")


def test_close_keeps_tk_alive_during_a_cross_thread_notification(tray_window):
    window = tray_window
    window._root = root = Mock()
    window._tk_worker = worker = Mock()
    worker.is_alive.side_effect = [True, False]
    window._tk_wake = threading.Event()
    window.destroy()
    assert window._closing and window._tk_wake.is_set()
    root.destroy.assert_not_called()
    root.after.assert_called_once_with(10, window.destroy)
    root.after.call_args.args[1]()
    root.destroy.assert_called_once_with()
    assert window._root is None


def test_diagnostic_dialog_reuses_tk_root(tray_window, monkeypatch):
    from batterytray import diagnosticdialog, window as classic

    root = Mock()
    tk = Mock(return_value=root)
    monkeypatch.setattr("tkinter.Tk", tk)
    monkeypatch.setattr(classic, "pick_font_family", lambda root: "test")
    diagnostic = Mock()
    monkeypatch.setattr(diagnosticdialog, "DiagnosticDialog", diagnostic)
    window = tray_window
    window.diagnose()
    diagnostic.assert_called_once_with(root, "test", window.dpi)
    assert root.app is window.app
    root.set_update_available(True)
    assert window.update_available and window.host is None
    diagnostic.return_value.winfo_exists.return_value = False
    window.diagnose()
    assert diagnostic.call_count == 2
    window.show()
    tk.assert_called_once_with()
    window._disconnected(window.host)
    assert window.app.fallback
    root.destroy.assert_called_once_with()


@pytest.fixture
def mouse_window(tray_window, monkeypatch):
    """Run a real mouse worker and message queue with a simulated adapter."""
    window = tray_window
    original = "ROG Keris Wireless Aimpoint（2.4G）"
    window.app.config.set_custom_name(original, "我的鼠标")
    window.app.devices = [Device(original, 79, kind="mouse", product_id=0x1A68, connection="2.4G")]
    adapter = Mock(spec=mouseadapter.MouseAdapter, vendor="asus")
    adapter.get_settings.return_value = mouseadapter.MouseSettings(
        dpi=800, polling_rate=500, stages=[mouseconfig.DpiStage(n) for n in (400, 800, 1600, 3200)],
        active_stage=1, supported_rates=(125, 250, 500, 1000), has_stages=True)
    adapter.list_buttons.return_value = [
        mouseadapter.ButtonMapping(0x1E4, 0x1E4, b"\xe4\x01", True, "后退键")]
    adapter.button_name.return_value = "后退键"
    adapter.function_options.return_value = {"默认值": ("default", 0, 0), "无操作": ("function", 0, 0)}
    monkeypatch.setattr(mouseadapter, "open_mouse", Mock(return_value=adapter))
    window.show()
    yield window, adapter
    if window.mouse:
        worker = window.mouse.worker
        window.destroy()
        worker.join(2)
        assert not worker.is_alive()


def open_mouse_window(window):
    device = window.app.devices[0]
    window._dispatch(window.host, dict(op="mouse", id=TrayApp._icon_name(device)))
    return latest_packet(window)


def next_mouse_state(window):
    # Wait only for the pending worker callback, just as the main loop does.
    callback, args = window.pending.get(timeout=2)
    callback(*args)
    packet = latest_packet(window)
    assert packet["cmd"] == "mouseState"
    return packet["mouseState"]


def mouse_action(window, action, **fields):
    window._dispatch(window.host, dict(op="mouseAction", openId=window.mouse.open_id,
                                       action=action, **fields))


def mouse_draft(**overrides):
    return dict(rate=250, stages=[400, 900, 1600, 3200], active=1, buttons=["无操作"]) | overrides


def test_mouse_failure_retry_uses_original_identity_without_tk(mouse_window):
    window, adapter = mouse_window
    mouseadapter.open_mouse.side_effect = [None, mouseadapter.MouseSleeping(), adapter]
    packet = open_mouse_window(window)
    assert packet["cmd"] == "mouse" and packet["mouseState"]["phase"] == "loading"
    assert packet["mouseState"]["name"] == "我的鼠标"
    assert window._root is None and window.dialog is None
    for message in ("配置接口", "休眠"):
        state = next_mouse_state(window)
        assert state["phase"] == "failed" and message in state["reason"]
        assert "dpi" not in state and "rate" not in state
        mouse_action(window, "apply", **mouse_draft())
        mouse_action(window, "retry")
        assert latest_packet(window)["mouseState"]["phase"] == "loading"
    ready = next_mouse_state(window)
    assert ready["phase"] == "ready" and ready["editable"]
    assert (ready["dpi"], ready["rate"], ready["active"]) == (800, 500, 1)
    assert open_mouse_window(window)["cmd"] == "focusMouse"
    assert [c.args for c in mouseadapter.open_mouse.call_args_list] == [
        (window.app.devices[0].original_name, 0x1A68)] * 3
    adapter.apply_settings.assert_not_called()


def test_mouse_closed_discards_queued_result_and_stale_actions(mouse_window):
    window, adapter = mouse_window
    old = open_mouse_window(window)["openId"]
    worker = window.mouse.worker
    publish, args = window.pending.get(timeout=2)
    window._dispatch(window.host, dict(op="mouseClosed", openId=old))
    worker.join(2)
    assert window.mouse is None and not worker.is_alive()
    adapter.close.assert_called_once()
    new = open_mouse_window(window)
    assert new["openId"] != old
    publish(*args)
    assert latest_packet(window) == new
    assert next_mouse_state(window)["editable"]
    for stale_id in (old, str(new["openId"]), float(new["openId"])):
        window._dispatch(window.host, dict(op="mouseClosed", openId=stale_id))
        window._dispatch(window.host, dict(op="mouseAction", action="factory", confirmed=True,
                                           openId=stale_id))
    assert window.mouse.open_id == new["openId"] and window.mouse.state["phase"] == "ready"
    adapter.reset_to_factory.assert_not_called()


@pytest.mark.parametrize("read_only", [True, False])
def test_mouse_read_only_or_partial_values_block_all_writes(mouse_window, read_only):
    window, adapter = mouse_window
    window.app.mouse_read_only = read_only
    if not read_only:
        adapter.get_settings.return_value = replace(adapter.get_settings.return_value, polling_rate=0)
        adapter.list_buttons.side_effect = mouseadapter.MouseSettingsError("按键不可用")
    open_mouse_window(window)
    state = next_mouse_state(window)
    assert not state["editable"] and state["dpi"] == 800
    assert not state["defaultStages"]
    assert state["readOnly"] is read_only and state["complete"] is read_only
    if not read_only:
        assert state["rate"] is None and not state["buttons"]
    mouse_action(window, "apply", **mouse_draft())
    for action in ("resetButtons", "factory"):
        mouse_action(window, action, confirmed=True)
    assert latest_packet(window)["mouseState"] == state
    adapter.apply_settings.assert_not_called()
    adapter.set_button.assert_not_called()
    adapter.reset_all_buttons.assert_not_called()
    adapter.reset_to_factory.assert_not_called()


@pytest.mark.parametrize("action,method", [("factory", "reset_to_factory"),
                                           ("resetButtons", "reset_all_buttons")])
def test_mouse_resets_require_explicit_confirmation_and_reread(mouse_window, action, method):
    window, adapter = mouse_window
    open_mouse_window(window)
    ready = next_mouse_state(window)
    mouse_action(window, action)
    mouse_action(window, action, confirmed=1)
    assert latest_packet(window)["mouseState"] == ready
    mouse_action(window, action, confirmed=True)
    assert latest_packet(window)["mouseState"]["phase"] == "writing"
    mouse_action(window, action, confirmed=True)
    assert next_mouse_state(window)["notice"]
    getattr(adapter, method).assert_called_once_with()
    assert adapter.get_settings.call_count == 2


def test_mouse_apply_uses_reported_button_and_reads_back(mouse_window):
    window, adapter = mouse_window
    window.app.request_refresh = Mock()
    open_mouse_window(window)
    assert next_mouse_state(window)["editable"]
    draft = mouse_draft()
    stages = [mouseconfig.DpiStage(n) for n in draft["stages"]]
    adapter.get_settings.return_value = replace(
        adapter.get_settings.return_value, polling_rate=250, stages=stages, dpi=900)
    adapter.list_buttons.return_value = [mouseadapter.ButtonMapping(0x1E4, 0, bytes(2), False, "无操作")]
    mouse_action(window, "apply", **draft)
    result = next_mouse_state(window)
    assert (result["notice"], result["dpi"], result["rate"]) == ("已应用", 900, 250)
    assert result["buttons"][0]["label"] == "无操作"
    adapter.apply_settings.assert_called_once_with(dpi=None, polling_rate=250,
                                                    stages=stages, active_stage=1)
    adapter.set_button.assert_called_once_with(0x1E4, "function", 0, 0)
    window.app.request_refresh.assert_called_once_with()


@pytest.mark.parametrize("active", [-1, 1, 3])
def test_mouse_reset_stage_draft_only_applies_changed_dpi(mouse_window, active):
    window, adapter = mouse_window
    original = adapter.get_settings.return_value
    values = [450, 1200, 1800, 6400]
    adapter.get_settings.return_value = replace(
        original, active_stage=active, dpi=values[active] if active >= 0 else 0,
        stages=[original.stage(n) for n in values])
    open_mouse_window(window)
    state = next_mouse_state(window)
    assert state["defaultStages"] == [400, 800, 1600, 3200]
    assert state["stages"] == values
    mouse_action(window, "resetStages", confirmed=True)
    assert latest_packet(window)["mouseState"] == state
    adapter.apply_settings.assert_not_called()
    adapter.get_settings.return_value = replace(
        original, active_stage=active, dpi=state["defaultStages"][active] if active >= 0 else 0)
    draft = dict(stages=state["defaultStages"], active=state["active"], rate=state["rate"],
                 buttons=[b["label"] for b in state["buttons"]])
    for _ in range(2):
        mouse_action(window, "apply", **draft)
        result = next_mouse_state(window)
        assert result["notice"] == "已应用" and result["active"] == active
        assert result["stages"] == draft["stages"]
    adapter.apply_settings.assert_called_once_with(
        dpi=None, polling_rate=None, stages=original.stages, active_stage=active)
    adapter.set_button.assert_not_called()
    adapter.reset_all_buttons.assert_not_called()
    adapter.reset_to_factory.assert_not_called()


@pytest.mark.parametrize("count", [0, 3, 4])
def test_mouse_stage_defaults_match_reported_layout(mouse_window, count):
    window, adapter = mouse_window
    original = adapter.get_settings.return_value
    adapter.vendor = "razer"
    adapter.get_settings.return_value = replace(
        original, stages=original.stages[:count], has_stages=bool(count))
    open_mouse_window(window)
    state = next_mouse_state(window)
    assert state["defaultStages"] == ([400, 800, 1600] if count == 3 else [])


def test_mouse_stale_stage_readback_cannot_claim_success(mouse_window):
    window, adapter = mouse_window
    open_mouse_window(window)
    next_mouse_state(window)
    mouse_action(window, "apply", **mouse_draft(rate=500, buttons=["默认值"]))
    result = next_mouse_state(window)
    assert result["phase"] == "failed" and "回读" in result["reason"]
    assert "notice" not in result
    adapter.apply_settings.assert_called_once()


@pytest.mark.parametrize("invalid", [
    dict(rate=8000), dict(rate=500.0), dict(active=True), dict(active=2), dict(stages=[]),
    dict(stages=[400, 999, 1600, 3200]), dict(buttons=[]), dict(buttons=["未知功能"])])
def test_mouse_validates_entire_draft_before_writing(mouse_window, invalid):
    window, adapter = mouse_window
    open_mouse_window(window)
    assert next_mouse_state(window)["editable"]
    mouse_action(window, "apply", **mouse_draft(**invalid))
    assert next_mouse_state(window)["phase"] == "failed"
    adapter.apply_settings.assert_not_called()
    adapter.set_button.assert_not_called()


def test_mouse_connection_changed_blocks_write(mouse_window):
    window, adapter = mouse_window
    open_mouse_window(window)
    assert next_mouse_state(window)["editable"]
    window.app.devices[0].product_id = 0x1A66
    mouse_action(window, "factory", confirmed=True)
    assert latest_packet(window)["mouseState"]["phase"] == "failed"
    adapter.reset_to_factory.assert_not_called()


def test_offline_mouse_and_stale_click_cannot_open_settings(mouse_window, monkeypatch):
    from batterytray.drivers import bluetooth

    window, adapter = mouse_window
    d = window.app.devices[0]
    d.connected, d.percent = False, None
    open_mouse_window(window)
    assert window.mouse is None
    d.connected, d.percent, d.bluetooth_container = True, 93, "link"
    monkeypatch.setattr(bluetooth, "container_connected", lambda key: False)
    open_mouse_window(window)
    assert window.mouse is None
    mouseadapter.open_mouse.assert_not_called()
    adapter.get_settings.assert_not_called()


@pytest.mark.parametrize("hidden", [False, True])
def test_mouse_snapshot_retires_worker_and_forgets_dpi(mouse_window, hidden):
    window, adapter = mouse_window
    device = window.app.devices[0]
    first = open_mouse_window(window)["openId"]
    assert next_mouse_state(window)["editable"]
    worker = window.mouse.worker
    window._keris_detail[TrayApp._icon_name(device)] = 800
    window.app.devices = [] if hidden else [replace(device, connected=False, percent=None)]
    window.publish()
    worker.join(2)
    assert not worker.is_alive()
    assert window.mouse.state["offline"] and window.mouse.state["connection"] == "未连接"
    assert not window._keris_detail
    assert "dpi" not in window.mouse.state
    adapter.close.assert_called_once()
    mouse_action(window, "retry")
    mouse_action(window, "apply", **mouse_draft())
    adapter.apply_settings.assert_not_called()
    mouseadapter.open_mouse.assert_called_once()
    window.app.devices = [device]
    assert open_mouse_window(window)["openId"] != first
    assert next_mouse_state(window)["editable"]
    assert mouseadapter.open_mouse.call_count == 2


def test_mouse_disconnect_discards_late_read(mouse_window):
    window, adapter = mouse_window
    open_mouse_window(window)
    publish, args = window.pending.get(timeout=2)
    window.app.devices = []
    window.publish()
    offline = window.mouse.state.copy()
    publish(*args)
    assert offline["offline"] and window.mouse.state == offline
    mouse_action(window, "factory", confirmed=True)
    adapter.reset_to_factory.assert_not_called()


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


def test_check_failure_offers_only_official_page_and_a_fresh_check(update_window, monkeypatch):
    window = update_window
    link = Mock(return_value=True)
    monkeypatch.setattr("webbrowser.open", link)
    check = window.app.check_update_async
    assert check.call_args.kwargs["refresh"] is False
    check.call_args.kwargs["on_error"]("GitHub 已限流")
    window._dispatch(window.host, dict(op="updateAction", action="releases", url="https://example.org"))
    link.assert_called_once_with(update.RELEASES_PAGE_URL)
    update_action(window, "install")
    window.app.download_update_async.assert_not_called()
    update_action(window, "check")
    assert check.call_args.kwargs["refresh"] is True
    check.call_args.kwargs["on_result"](None)
    update_action(window, "releases")
    link.assert_called_once()


@pytest.mark.parametrize("filename", ["BatteryTray-Setup-4.0.0.exe", "BatteryTray-4.0.0-portable.zip"])
def test_classic_update_never_installs_setup_or_zip(filename, monkeypatch):
    from batterytray import updatedialog, window as classic

    link = Mock(return_value=True)
    monkeypatch.setattr("webbrowser.open", link)
    release = update.parse_release(dict(tag_name="v4.0.0", html_url="https://example.test/release",
                                        assets=[dict(name=filename, browser_download_url="https://example.test/file")]))
    assert not release.update_url and release.asset_url
    dialog = Mock(release=release)
    dialog._download.side_effect = lambda: updatedialog.UpdateDialog._download(dialog)
    updatedialog.UpdateDialog._install(dialog)
    dialog.on_install.assert_not_called()
    link.assert_called_once_with(release.url)
    updatedialog.UpdateDialog.show_failed(dialog, "GitHub 已限流")
    assert dialog.release is None
    dialog._download()
    link.assert_called_with(update.RELEASES_PAGE_URL)
    parent = Mock()
    factory = Mock(return_value=dialog)
    monkeypatch.setattr(updatedialog, "UpdateDialog", factory)
    classic.show_update_dialog(parent)
    assert parent.app.check_update_async.call_args.kwargs["refresh"] is False
    factory.call_args.kwargs["on_check"]()
    assert parent.app.check_update_async.call_args.kwargs["refresh"] is True


def test_skipped_version_checked_after_cached_release(tray_window, monkeypatch):
    from batterytray import app as classic

    app = tray_window.app
    monkeypatch.setattr(classic, "threading", Mock())
    monkeypatch.setattr(update, "_checker", update._ReleaseChecker())
    get = Mock(side_effect=[update.Release("v4.0.0", "page"), update.Release("v4.0.1", "page")])
    monkeypatch.setattr(update._checker, "_check", get)
    result = Mock()
    for skipped, refresh, expected in [("", False, "v4.0.0"), ("4.0.0", False, None),
                                       ("v4.0.0", True, "v4.0.1")]:
        app.config.skipped_version = skipped
        app.check_update_async(on_result=result, refresh=refresh)
        classic.threading.Thread.call_args.kwargs["target"]()
        tray_window._drain()
        found = result.call_args.args[0]
        assert (found.version if found else None) == expected
    assert get.call_count == 2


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


@pytest.mark.parametrize("recover", [True, False])
def test_download_retries_immediately_then_waits(tmp_path, monkeypatch, recover):
    events = []
    response = Mock(length=4)
    response.read.side_effect = [b"MZok", b""]
    failures = [update.wininet.UrlError("offline")] * 4
    connect = Mock(side_effect=failures + [response if recover else update.wininet.HttpError(503)])
    monkeypatch.setattr(update.wininet, "open_url", connect)
    monkeypatch.setattr(update, "time", Mock(sleep=lambda seconds: events.append(("wait", seconds))))
    target = tmp_path / "BatteryTray.exe"

    def download():
        return update.download_file("https://example.invalid/program.exe", target,
                                    on_retry=lambda n, reason: events.append(("retry", n)))

    if recover:
        assert download().read_bytes() == b"MZok"
        response.close.assert_called_once()
    else:
        with pytest.raises(update.UpdateError, match="503"):
            download()
        assert not list(tmp_path.iterdir())
    assert connect.call_count == 5
    assert events == [("retry", 1), ("retry", 2), ("retry", 3), ("wait", 10),
                      ("retry", 4), ("wait", 30)]


def test_missing_download_does_not_retry(tmp_path, monkeypatch):
    connect = Mock(side_effect=update.wininet.HttpError(404))
    monkeypatch.setattr(update.wininet, "open_url", connect)
    with pytest.raises(update.UpdateError, match="404"):
        update.download_file("https://example.invalid/missing", tmp_path / "missing.exe")
    connect.assert_called_once()
    assert not list(tmp_path.iterdir())


def test_retried_check_can_finish_but_closed_check_cannot(update_window):
    window = update_window
    callbacks = window.app.check_update_async.call_args.kwargs
    callbacks["on_retry"](1, "连接中断")
    state = latest_packet(window)["updateState"]
    assert state["phase"] == "retrying" and state["operation"] == "check"
    window._dispatch(window.host, dict(op="updateClosed", openId=window._update_open_id))
    window.open_update_check()
    callbacks["on_result"](None)
    callbacks["on_retry"](2, "迟到的消息")
    assert latest_packet(window)["updateState"]["phase"] == "checking"
    current = window.app.check_update_async.call_args.kwargs
    current["on_retry"](1, "连接中断")
    current["on_result"](None)
    assert latest_packet(window)["updateState"]["phase"] == "current"
