"""Exercise the fallback Tk dialog without opening any HID devices."""

import gc
import sys
import threading
import time
from dataclasses import replace
from unittest.mock import Mock

import pytest

from batterytray import mousesettingsdialog as dialog
from batterytray.drivers import kerisble, mouseadapter
from batterytray.drivers.mouseconfig import DpiStage
from batterytray.mouseui import function_label, settings_complete


SETTINGS = mouseadapter.MouseSettings(
    dpi=1200, polling_rate=500, stages=[DpiStage(400), DpiStage(1200)],
    active_stage=1, supported_rates=(125, 250, 500, 1000), has_stages=True)


def test_vendor_specific_button_labels_and_required_settings():
    options = {"右键": ("code", 0, 0x1F1)}
    mapping = mouseadapter.ButtonMapping(0x1F0, 0x1F1, bytes([0xF1, 1]), False, "未知")
    assert function_label(mapping, options, "asus") == "右键"
    assert function_label(replace(mapping, is_default=True), options, "asus") == "默认值"
    options = {"中键": ("code", 0, 3)}
    mapping = mouseadapter.ButtonMapping(1, 1, bytes([3]), False, "未知")
    assert function_label(mapping, options, "razer") == "中键"
    assert function_label(replace(mapping, function_id=6), options, "razer") == "未知"
    assert not settings_complete(replace(SETTINGS, stages=[]), "asus")
    assert settings_complete(replace(SETTINGS, stages=[]), "razer")
    assert not settings_complete(replace(SETTINGS, dpi=0), "razer")
    assert not settings_complete(replace(SETTINGS, polling_rate=8000), "asus")


@pytest.fixture
def mouse():
    controller = Mock(spec=mouseadapter.MouseAdapter)
    controller.vendor = "asus"
    controller.get_settings.return_value = SETTINGS
    controller.list_buttons.return_value = [
        mouseadapter.ButtonMapping(0x1F0, 0x1F1, bytes([0xF1, 1]), False, "右键")]
    controller.function_options.return_value = {
        "默认值": ("default", 0, 0), "鼠标按键：右键": ("code", 0, 0x1F1)}
    controller.button_name.return_value = "左键"
    return controller


@pytest.fixture(scope="module")
def root():
    if sys.platform != "win32":
        pytest.skip("The Tk dialog uses Windows window metrics")
    root = dialog.tk.Tk()
    root.withdraw()
    yield root
    root.destroy()


@pytest.fixture
def window(root, mouse, monkeypatch):
    # Collect cycles from earlier Tk instances on the UI thread.
    gc.collect()
    monkeypatch.setattr(mouseadapter, "open_mouse", Mock(return_value=mouse))
    monkeypatch.setattr(dialog, "prepare_dialog", lambda widget, master: widget.withdraw())
    window = dialog.MouseSettingsDialog(
        root, "ROG KERIS WIRELESS AIMPOINT", 0x1A68, "Segoe UI", 120.0)
    yield window
    window.destroy()


def wait_for_result(window):
    deadline = time.monotonic() + 3
    while window._busy or window._timer is not None:
        assert time.monotonic() < deadline, window.status_label.cget("text")
        window.update()
        time.sleep(0.005)


def assert_unread(window):
    assert window.dpi_spin.get() == window.poll_var.get() == "未读取"
    assert not window._stage_vars and not window._button_rows
    assert not any(button.winfo_manager() for button in window._dpi_controls[1:])
    for field in (window.apply_button, window.factory_button, window.reset_stages_button,
                  window.dpi_spin, window.poll_menu):
        assert field.cget("state") == "disabled"


def test_mouse_disconnect_disables_open_tk_dialog(window, mouse):
    wait_for_result(window)
    assert window._can_write()
    assert not window.check_connection([])
    assert_unread(window)
    window._apply()
    window._load_async()
    assert "断开" in window.status_label.cget("text")
    assert not window.retry_button.winfo_manager()
    mouse.apply_settings.assert_not_called()
    mouse.close.assert_called_once()
    mouseadapter.open_mouse.assert_called_once()


def test_read_error_retry_and_reload_do_not_show_stale_values(window, mouse):
    mouseadapter.open_mouse.side_effect = [
        mouseadapter.MouseSettingsError("蓝牙连接无法读取设置"), mouse, None]
    assert_unread(window)
    wait_for_result(window)
    assert "蓝牙" in window.status_label.cget("text")
    assert_unread(window)
    assert window.retry_button.winfo_manager()
    window.retry_button.invoke()
    assert_unread(window)
    wait_for_result(window)
    assert window.dpi_spin.get() == "1200"
    assert window.poll_var.get() == "500 Hz"
    assert window._button_rows[0][2].get() == "鼠标按键：右键"
    assert window.apply_button.cget("state") == "normal"
    assert not window.retry_button.winfo_manager()
    window._load_async()
    assert_unread(window)
    wait_for_result(window)
    assert_unread(window)
    mouse.close.assert_called_once()
    mouse.apply_settings.assert_not_called()
    mouse.reset_to_factory.assert_not_called()


def test_partial_read_preserves_known_values_but_blocks_writes(window, mouse):
    mouse.get_settings.return_value = replace(SETTINGS, polling_rate=0)
    wait_for_result(window)
    assert window.dpi_spin.get() == "1200"
    assert window.poll_var.get() == "未读取"
    assert window.retry_button.winfo_manager()
    window._apply()
    window._ask_factory_reset()
    window._reset_all_buttons()
    mouse.apply_settings.assert_not_called()
    mouse.reset_all_buttons.assert_not_called()
    mouse.reset_to_factory.assert_not_called()


def test_sleeping_mouse_releases_the_failed_handle_and_allows_retry(window, mouse):
    mouse.get_settings.side_effect = [mouseadapter.MouseSleeping(), SETTINGS]
    wait_for_result(window)
    assert_unread(window)
    assert "休眠" in window.status_label.cget("text")
    mouse.close.assert_called_once()
    window.retry_button.invoke()
    wait_for_result(window)
    assert window._can_write()


def test_razer_preserves_the_chosen_stage_and_rejects_incomplete_edits(window, mouse):
    mouse.vendor = "razer"
    mouse.get_settings.return_value = replace(SETTINGS, active_stage=-1)
    wait_for_result(window)
    window._stage_vars[1].set("1500")
    window.apply_button.invoke()
    mouse.apply_settings.assert_not_called()
    window._active_var.set(1)
    window.dpi_var.set("")
    window.apply_button.invoke()
    mouse.apply_settings.assert_not_called()
    window.dpi_var.set("1250")
    window.apply_button.invoke()
    wait_for_result(window)
    mouse.apply_settings.assert_called_once_with(
        dpi=1250, polling_rate=None, stages=[DpiStage(400), DpiStage(1500)], active_stage=1)


def test_button_menu_writes_only_the_selected_action_and_clears_failed_state(window, mouse):
    wait_for_result(window)
    menu = window._button_controls[0].winfo_children()[0]
    menu.invoke(0)
    wait_for_result(window)
    mouse.set_button.assert_called_once_with(0x1F0, "default", 0, 0)
    assert window._button_rows[0][2].get() == "默认值"
    mouse.set_button.side_effect = mouseadapter.MouseSettingsError("连接已断开")
    menu.invoke(1)
    wait_for_result(window)
    assert "连接已断开" in window.status_label.cget("text")
    assert_unread(window)
    mouse.close.assert_called_once()


@pytest.mark.parametrize("known", [True, False])
def test_rog_writes_the_edited_stage_without_guessing_the_active_one(window, mouse, known):
    if not known:
        mouse.get_settings.return_value = replace(SETTINGS, active_stage=-1, dpi=0)
    wait_for_result(window)
    if known:
        window.dpi_var.set("1500")
    else:
        assert window.dpi_spin.get() == "未读取"
        assert window.dpi_spin.cget("state") == "disabled"
        window._stage_vars[1].set("1500")
    window.apply_button.invoke()
    wait_for_result(window)
    kwargs = mouse.apply_settings.call_args.kwargs
    assert kwargs["stages"] == [DpiStage(400), DpiStage(1500)]
    assert kwargs["dpi"] is None
    assert "active_stage" not in kwargs
    assert kwargs["polling_rate"] is None


@pytest.mark.parametrize("ble, active", [(False, 3), (False, -1), (True, 3)])
def test_reset_stages_only_edits_the_rog_draft_until_apply(window, mouse, ble, active):
    stage = mouseadapter.KerisStage if ble else DpiStage
    original = [stage(n) for n in (600, 900, 1700, 3600)]
    mouse.get_settings.return_value = replace(
        SETTINGS, keris_ble=ble, stages=original, active_stage=active,
        dpi=3600 if active >= 0 else 0, polling_rate=125,
        supported_rates=kerisble.RATES if ble else SETTINGS.supported_rates)
    wait_for_result(window)
    window._stage_vars[0].set("")
    window.reset_stages_button.invoke()
    assert [v.get() for v in window._stage_vars] == ["400", "800", "1600", "3200"]
    assert window.dpi_var.get() == ("3200" if active >= 0 else "未读取")
    assert window._active_var.get() == active
    assert window.poll_var.get() == "125 Hz"
    assert "应用" in window.status_label.cget("text")
    assert window._settings.stages == original
    mouse.apply_settings.assert_not_called()
    window.apply_button.invoke()
    assert window.reset_stages_button.cget("state") == "disabled"
    wait_for_result(window)
    window.apply_button.invoke()
    wait_for_result(window)
    mouse.apply_settings.assert_called_once_with(
        dpi=None, polling_rate=None, stages=[stage(n) for n in (400, 800, 1600, 3200)])
    mouse.set_button.assert_not_called()
    mouse.reset_to_factory.assert_not_called()
    mouse.reset_all_buttons.assert_not_called()


def test_reset_stages_preserves_pending_ble_edits(window, mouse):
    stage = mouseadapter.KerisStage
    mouse.get_settings.return_value = replace(
        SETTINGS, keris_ble=True, stages=[stage(n) for n in (400, 1200, 1600, 3200)],
        polling_rate=125, supported_rates=kerisble.RATES)
    mouse.list_buttons.return_value = [replace(mouse.list_buttons.return_value[0], button_id=0x1F1)]
    wait_for_result(window)
    window._button_controls[0].winfo_children()[0].invoke(0)
    window.poll_var.set("250 Hz")
    assert window.reset_stages_button.cget("text") == "重置"
    window.reset_stages_button.invoke()
    assert window._button_rows[0][2].get() == "默认值"
    assert window.poll_var.get() == "250 Hz"
    mouse.set_button.assert_not_called()
    mouse.apply_settings.assert_not_called()
    window.apply_button.invoke()
    wait_for_result(window)
    mouse.set_button.assert_called_once_with(0x1F1, "default", 0, 0)
    mouse.apply_settings.assert_called_once_with(
        dpi=None, polling_rate=250, stages=[stage(n) for n in (400, 800, 1600, 3200)])


def test_reset_stages_preserves_razer_sensitivity_and_selected_stage(window, mouse):
    mouse.vendor = "razer"
    mouse.get_settings.return_value = replace(
        SETTINGS, stages=[DpiStage(500), DpiStage(1200, active=True), DpiStage(1800)])
    wait_for_result(window)
    window._active_var.set(2)
    window.dpi_var.set("1150")
    window.reset_stages_button.invoke()
    assert window._active_var.get() == 2
    assert window.dpi_var.get() == "1150"
    mouse.apply_settings.assert_not_called()
    window.apply_button.invoke()
    wait_for_result(window)
    mouse.apply_settings.assert_called_once_with(
        dpi=1150, polling_rate=None, stages=[DpiStage(n) for n in (400, 800, 1600)], active_stage=2)


@pytest.mark.parametrize("vendor, stages, rate", [
    ("razer", [], 500), ("asus", [DpiStage(600)] * 4, 0)])
def test_reset_stages_requires_a_writable_stage_list(window, mouse, vendor, stages, rate):
    mouse.vendor = vendor
    mouse.get_settings.return_value = replace(
        SETTINGS, stages=stages, has_stages=bool(stages), polling_rate=rate)
    wait_for_result(window)
    before = [v.get() for v in window._stage_vars]
    assert window.reset_stages_button.cget("state") == "disabled"
    window._reset_stages()
    assert [v.get() for v in window._stage_vars] == before
    mouse.apply_settings.assert_not_called()


def test_factory_reset_requires_confirmation_and_reloads(window, mouse, monkeypatch):
    confirm = Mock(side_effect=[False, True])
    monkeypatch.setattr(dialog, "ask_confirm", confirm)
    wait_for_result(window)
    window.factory_button.invoke()
    mouse.reset_to_factory.assert_not_called()
    mouseadapter.open_mouse.return_value = None
    window.factory_button.invoke()
    wait_for_result(window)
    mouse.reset_to_factory.assert_called_once()
    assert_unread(window)


def test_close_during_read_releases_handle_after_operation(window, mouse):
    entered, finish, closed = threading.Event(), threading.Event(), threading.Event()

    def read():
        entered.set()
        finish.wait(3)
        return SETTINGS

    mouse.get_settings.side_effect = read
    mouse.close.side_effect = closed.set
    window._load_async()
    try:
        assert entered.wait(2)
        window.close_button.invoke()
        assert window._closed
        mouse.close.assert_not_called()
    finally:
        finish.set()
    assert closed.wait(2)
    mouse.close.assert_called_once()


def test_close_before_a_queued_ui_callback_releases_the_handle_once(window, mouse, monkeypatch):
    posted = threading.Event()
    callbacks = []

    def post(func, *args):
        callbacks.append((func, args))
        posted.set()

    monkeypatch.setattr(window.master, "post", post, raising=False)
    window._load_async()
    assert posted.wait(2)
    window.destroy()
    for func, args in callbacks:
        func(*args)
    mouse.close.assert_called_once()
