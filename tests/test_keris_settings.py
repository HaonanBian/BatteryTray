"""Mouse settings selection and stage handling, with no live HID access."""

from unittest.mock import Mock

import pytest

from batterytray import app
from batterytray.config import Config
from batterytray.drivers import asusmouse, bluetooth, hidsupport, mouseadapter, mouseconfig


KERIS = "ROG KERIS WIRELESS AIMPOINT"
VIPER = "Razer Viper V3 Pro Wireless"


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("No real HID access is allowed in these tests")

    monkeypatch.setattr(hidsupport, "enumerate_interfaces", unexpected)
    monkeypatch.setattr(asusmouse.hid, "device", unexpected)
    monkeypatch.setattr(mouseconfig, "_HidHandle", unexpected)


def test_keris_bluetooth_row_cannot_claim_a_receiver(monkeypatch):
    bt = bluetooth.BluetoothDevice(KERIS, "mock", 65, "mouse")
    readings = {"bluetooth": [bt]}
    rows, errors = app._collect_devices_inner(Config(), [], [], readings)
    assert not errors and len(rows) == 1
    assert rows[0].product_id is None
    with pytest.raises(mouseadapter.MouseSettingsError, match="蓝牙.*USB.*2.4 GHz"):
        mouseadapter.open_mouse(rows[0].original_name, rows[0].product_id)

    # The next poll may return a dedicated USB row. Only selecting that row
    # supplies its PID to the driver, even with a retained Bluetooth entry.
    pid = asusmouse.PRODUCT_WIRELESS
    readings["asus"] = [asusmouse.AsusDevice(
        asusmouse.ASUS_DEVICES[pid], 70, False, pid, "2.4G")]
    rows, errors = app._collect_devices_inner(Config(), [], [], readings)
    assert not errors and len(rows) == 1
    assert (rows[0].product_id, rows[0].connection) == (pid, "2.4G")
    open_device = Mock()
    monkeypatch.setattr(asusmouse, "open_mouse", open_device)
    assert mouseadapter.open_mouse(rows[0].original_name, rows[0].product_id)
    open_device.assert_called_once_with(pid)


@pytest.mark.parametrize("name,pid", [
    (KERIS, asusmouse.PRODUCT_BLUETOOTH), (VIPER, None),
    ("Logitech G Pro", 0x00C1), ("FROG Mouse", 0x1A68), ("ROG Mouse", 0xDEAD),
])
def test_unidentified_or_unsupported_device_never_opens_another_mouse(name, pid):
    with pytest.raises(mouseadapter.MouseSettingsError):
        mouseadapter.open_mouse(name, pid)


@pytest.mark.parametrize("name,pid,driver", [
    (KERIS, 0x1A68, asusmouse), (VIPER, 0x00C1, mouseconfig),
])
def test_duplicate_pid_is_refused_before_opening_handles(monkeypatch, name, pid, driver):
    first = dict(product_id=pid, path=b"hid#mi_00#one")
    second = dict(first, path=b"hid#mi_00#two")
    monkeypatch.setattr(driver, "_candidate_interfaces", lambda: [first, second])
    with pytest.raises(mouseadapter.MouseSettingsError, match="同型号"):
        mouseadapter.open_mouse(name, pid)
    second.update(path=b"hid#mi_02&col03#two", serial_number="B")
    first.update(serial_number="A")
    with pytest.raises(mouseadapter.MouseSettingsError, match="同型号"):
        mouseadapter.open_mouse(name, pid)


@pytest.mark.parametrize("failure", [asusmouse.AsusMouseError, asusmouse.AsusMouseAsleep])
def test_single_keris_tries_second_collection_without_crossing_pid(monkeypatch, failure):
    other = dict(product_id=asusmouse.PRODUCT_WIRED, path=b"hid#mi_00#cable")
    plain = dict(product_id=0x1A68, path=b"hid#mi_00#receiver")
    mux = dict(plain, path=b"hid#mi_02&col03#receiver")
    monkeypatch.setattr(asusmouse, "_candidate_interfaces", lambda: [other, plain, mux])
    failed, ok = Mock(), Mock()
    failed.get_battery.side_effect = failure("未收到回复")
    controller = Mock(side_effect=[failed, ok])
    monkeypatch.setattr(asusmouse, "AsusMouseController", controller)
    adapter = mouseadapter.open_mouse(KERIS, 0x1A68)
    assert [call.args[0] for call in controller.call_args_list] == [plain["path"], mux["path"]]
    failed.close.assert_called_once()
    adapter.close()
    ok.close.assert_called_once()


def test_only_sleeping_replies_are_still_reported_as_sleep(monkeypatch):
    plain = dict(product_id=0x1A68, path=b"hid#mi_00#receiver")
    monkeypatch.setattr(asusmouse, "_candidate_interfaces", lambda: [plain])
    controller = Mock()
    controller.get_battery.side_effect = asusmouse.AsusMouseAsleep("未收到回复")
    monkeypatch.setattr(asusmouse, "AsusMouseController", Mock(return_value=controller))
    with pytest.raises(mouseadapter.MouseSleeping):
        mouseadapter.open_mouse(KERIS, 0x1A68)
    controller.close.assert_called_once()


@pytest.mark.parametrize("reported,active,dpi", [(2, 1, 800), (3, -1, 0), (None, -1, 0)])
def test_current_keris_dpi_requires_a_valid_profile(reported, active, dpi):
    controller = Mock()
    controller.get_battery.return_value = (50, False)
    controller.get_polling_rate.return_value = 500
    controller.get_dpi_stages.return_value = [
        asusmouse.AsusDpiStage(400, 400), asusmouse.AsusDpiStage(800, 800)]
    if reported is None:
        controller.get_profile.side_effect = asusmouse.AsusMouseError("读取配置文件失败")
    else:
        controller.get_profile.return_value = (1, reported)
    controller.get_settings.return_value = asusmouse.AsusMouseController.get_settings(controller)
    adapter = mouseadapter.MouseAdapter(controller, "asus")
    settings = adapter.get_settings()
    assert (settings.active_stage, settings.dpi) == (active, dpi)
    assert [stage.dpi for stage in settings.stages] == [400, 800]
    adapter.apply_settings(None, 500, settings.stages, active_stage=active)
    controller.apply_settings.assert_called_once_with(
        polling_rate=500, stages=controller.get_dpi_stages.return_value)


@pytest.mark.parametrize("reported,active", [(2, 1), (0, -1), (3, -1)])
def test_razer_active_stage_survives_the_adapter(monkeypatch, reported, active):
    controller = mouseconfig.MouseController.__new__(mouseconfig.MouseController)
    controller._handle = None
    controller.product_id = 0x00C1
    response = bytearray(91)
    response[9:12] = bytes([1, reported, 2])
    response[13:15] = (400).to_bytes(2, "big")
    response[20:22] = (800).to_bytes(2, "big")
    monkeypatch.setattr(mouseconfig, "_query_checked", lambda *a, **kw: response)
    monkeypatch.setattr(controller, "get_dpi", lambda storage: (800, 800))
    monkeypatch.setattr(controller, "get_polling_rate", lambda: 1000)
    adapter = mouseadapter.MouseAdapter(controller, "razer")
    settings = adapter.get_settings()
    assert settings.active_stage == active
    assert [s.active for s in settings.stages] == [False, reported == 2]
    write = Mock()
    monkeypatch.setattr(controller, "apply_settings", write)
    adapter.apply_settings(800, 1000, settings.stages, active_stage=1)
    write.assert_called_once_with(dpi=800, polling_rate=1000, stages=settings.stages,
                                  active_stage=1)
