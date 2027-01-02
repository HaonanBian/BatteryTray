"""Reproduce Windows retaining a mouse battery after the link drops."""

import ctypes
import datetime
from unittest.mock import Mock

import pytest

from batterytray import app
from batterytray.config import Config
from batterytray.drivers import bluetooth as bt


MODEL = "ROG KERIS WIRELESS AIMPOINT"
ADDRESS = "00:11:22:33:44:55"


@pytest.fixture
def scan(monkeypatch):
    api = Mock()
    monkeypatch.setattr(bt, "setupapi", api)
    monkeypatch.setattr(bt, "_read_registry_devices", lambda: {})
    monkeypatch.setattr(bt, "_cached_radio_connected_addresses", lambda: {0x22334455: (True, MODEL)})
    monkeypatch.setattr(bt, "_radio_connected_addresses", lambda: {})
    monkeypatch.setattr(bt, "_read_byte_property", lambda *a: 93)
    monkeypatch.setattr(bt, "_friendly_name", lambda *a: MODEL)
    monkeypatch.setattr(bt, "_read_address", lambda *a: ADDRESS)
    monkeypatch.setattr(bt, "_container_id", lambda *a: "current")
    monkeypatch.setattr(bt, "_kind_from_class_of_device", lambda record: "mouse")
    monkeypatch.setattr(bt, "_read_boolean_property", lambda *a: False)
    monkeypatch.setattr(bt, "_links", type("Links", (), {})())
    now = datetime.datetime.now(datetime.UTC).replace(tzinfo=None)
    monkeypatch.setattr(bt, "_read_filetime_property", lambda *a, **kw: now)
    monkeypatch.setattr(bt, "_registry_last_connected", lambda record: now)
    monkeypatch.setattr(bt, "_registry_last_seen", lambda record: now)

    def read(online):
        api.SetupDiEnumDeviceInfo.side_effect = [True, False]
        monkeypatch.setattr(bt, "container_connected", lambda container: online)
        return bt.read_devices()[0]

    return read


@pytest.mark.parametrize("hide", [True, False])
def test_refresh_immediately_after_disconnect_and_reconnect(scan, hide):
    config = Config(hide_disconnected=hide)
    tray = app.TrayApp(config)
    for online in (True, False, False, True):
        raw = scan(online)
        assert bt.mouse_links() == {"current": online}
        assert raw.percent == 93 and raw.connected is online
        rows, failures = app._collect_devices_inner(config, [], [], {"bluetooth": [raw]})
        assert not failures
        assert len(rows) == int(online or not hide)
        if rows:
            assert rows[0].percent == (93 if online else None)
            assert rows[0].subtitle == ("蓝牙连接" if online else "未连接")
        assert bool(tray._tray_devices(rows)) is online


@pytest.mark.parametrize("node", [None, False, True])
def test_no_container_ignores_old_radio_and_timestamps(scan, monkeypatch, node):
    monkeypatch.setattr(bt, "_read_boolean_property", lambda *a: node)
    assert scan(None).connected is (node is True)
    assert bt.mouse_links() == {}
    monkeypatch.setattr(bt, "_radio_connected_addresses", lambda: {0x22334455: (True, MODEL)})
    assert scan(None).connected


def test_one_name_two_pairings_and_live_receiver(scan, monkeypatch):
    scan(False)
    bt.setupapi.SetupDiEnumDeviceInfo.side_effect = [True, True, False]
    monkeypatch.setattr(bt, "_read_address", Mock(side_effect=[ADDRESS, "00:11:22:33:44:66"]))
    monkeypatch.setattr(bt, "_container_id", Mock(side_effect=["old", "new"]))
    monkeypatch.setattr(bt, "container_connected", lambda key: key == "new")
    data = bt.read_devices()
    assert bt.mouse_links() == {"old": False, "new": True}
    cfg = Config(hide_disconnected=True)
    rows, _ = app._collect_devices_inner(cfg, [], [], {"bluetooth": data})
    assert [(d.bluetooth_container, d.address) for d in rows] == [("new", "00:11:22:33:44:66")]
    receiver = app.asusmouse.AsusDevice(MODEL + "（2.4G）", 67, False, 0x1A68, "2.4G")
    rows, _ = app._collect_devices_inner(cfg, [], [], {"asus": [receiver], "bluetooth": data})
    assert [(d.product_id, d.percent) for d in rows] == [(0x1A68, 67)]


@pytest.mark.parametrize("previous,current", [(False, True), (True, False), (True, None)])
def test_passive_link_watch_wakes_a_single_poll(monkeypatch, previous, current):
    tray = app.TrayApp(Config(poll_interval=3600, hide_disconnected=True))
    monkeypatch.setattr(bt, "mouse_links", lambda: {"link": previous})
    check = Mock(side_effect=[previous, current])
    monkeypatch.setattr(bt, "container_connected", check)
    tray._wake.wait = Mock(side_effect=[False, False])
    tray._wait_for_refresh()
    assert [c.args for c in tray._wake.wait.call_args_list] == [(2,), (2,)]
    assert check.call_count == 2
    tray._wake.wait = Mock(return_value=True)
    tray._wait_for_refresh()
    assert check.call_count == 2  # Manual refresh does not wait for a link change.


@pytest.mark.parametrize("value,tag,length,expected", [
    (0, 17, 1, False), (255, 17, 1, True), (255, 3, 1, None), (255, 17, 0, None)])
def test_container_query_validates_windows_result_and_frees_it(monkeypatch, value, tag, length, expected):
    api = Mock()
    raw = ctypes.c_ubyte(value)
    prop = bt._DEVPROPERTY(type=tag, size=length, data=ctypes.addressof(raw))

    def query(kind, name, flags, requested, key, count, result):
        assert (kind, name, requested) == (2, "target", 1)
        ctypes.cast(count, ctypes.POINTER(ctypes.c_ulong))[0] = 1
        ctypes.cast(result, ctypes.POINTER(bt._PropertyPtr))[0] = ctypes.pointer(prop)
        return 0

    api.DevGetObjectProperties.side_effect = query
    monkeypatch.setattr(bt, "_query", api)
    assert bt.container_connected("target") is expected
    api.DevFreeObjectProperties.assert_called_once()
