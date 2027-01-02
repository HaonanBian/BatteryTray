"""Replay Keris AimPoint configuration traffic with no physical HID access."""

import hid
import pytest

from batterytray import app, mouseui
from batterytray.config import Config
from batterytray.drivers import asusmouse, bluetooth, mouseadapter


MODEL = "ROG KERIS WIRELESS AIMPOINT"
# Synthetic read replies without their transport-specific report ID.
REPLIES = {
    "120700": "12 07 00 00 2d 02 14 58 10 01",  # 45%
    "120400": "12 04 00 00 ff ff ff ff ff ff ff ff 02",  # 500 Hz
    "120402": "12 04 02 00 07 00 07 00 0f 00 0f 00 1f 00 1f 00 3f 00 3f 00",
    "120000": "12 00 00 00 00 00 00 00 00 00 01 02",  # second stage
    "120500": "12 05 00 00 f0 01 f1 01 f2 01 e5 01 00 00 e6 01 e8 01 e9 01",
}


def interface(pid, alternate=False):
    channel = "MI_02&Col03" if alternate else "MI_00"
    path = f"hid#VID_0B05&PID_{pid:04X}&{channel}#1".encode()
    return dict(vendor_id=0x0B05, product_id=pid, product_string=MODEL,
                usage_page=0xFFC1 if alternate else 0xFF01, usage=1,
                path=path, serial_number=f"test-{pid}")


@pytest.mark.parametrize("pid,connection,strip_zero,fallback", [
    (0x1A66, "USB", True, False),
    (0x1A66, "USB", False, False),
    (0x1A68, "2.4G", True, False),
    (0x1A68, "2.4G", False, False),
    (0x1A68, "2.4G", True, True),
])
def test_keris_settings_read(monkeypatch, pid, connection, strip_zero, fallback):
    primary = interface(pid)
    alternate = interface(pid, alternate=True)
    interfaces = [alternate, primary] if pid == 0x1A68 else [primary]
    expected = [primary["path"]] + ([alternate["path"]] if fallback else [])
    opened, closed = [], []

    class Handle:
        reply = b""

        def open_path(self, path):
            assert path in expected
            opened.append(path)
            self.path = path
            self.numbered = path == alternate["path"]
            self.size = 64 if self.numbered else 65

        def write(self, packet):
            assert len(packet) == self.size
            assert packet[0] == (3 if self.numbered else 0)
            assert packet[1] == 0x12 and not any(packet[4:])
            payload = bytes.fromhex(REPLIES[packet[1:4].hex()])
            if fallback and not self.numbered:
                return len(packet)  # silent primary interface
            report = (packet[:1] + payload).ljust(self.size, b"\0")
            self.reply = report[1:] if strip_zero and not self.numbered else report
            return len(packet)

        def read(self, size, timeout_ms):
            assert size == self.size
            data, self.reply = self.reply, b""
            return list(data)

        def close(self):
            closed.append(self.path)

    monkeypatch.setattr(hid, "enumerate", lambda vendor_id=None: interfaces.copy())
    monkeypatch.setattr(hid, "device", Handle)
    monkeypatch.setattr(asusmouse.time, "sleep", lambda _: None)
    bt = bluetooth.BluetoothDevice(MODEL, "00:11:22:33:44:55", 92, "mouse")
    readings = {"asus": asusmouse.read_devices(), "bluetooth": [bt]}
    devices, failures = app._collect_devices_inner(Config(), [], [], readings)
    assert not failures and len(devices) == 1
    selected = devices[0]
    assert (selected.product_id, selected.connection, selected.percent) == (pid, connection, 45)
    assert ("DPI", "800") in selected.detail_rows
    assert opened == closed == expected

    # Another PID appears between polling and opening the selected device.
    interfaces.insert(0, interface(0x1A68 if pid == 0x1A66 else 0x1A66))
    adapter = mouseadapter.open_mouse(selected.original_name, selected.product_id)
    assert adapter is not None
    try:
        values = adapter.get_settings()
        assert mouseui.settings_complete(values, adapter.vendor)
        assert (values.active_stage, values.dpi, values.polling_rate) == (1, selected.dpi, 500)
        assert [stage.dpi for stage in values.stages] == [400, 800, 1600, 3200]
        options = adapter.function_options()
        labels = {btn.button_id: mouseui.function_label(btn, options, adapter.vendor)
                  for btn in adapter.list_buttons()}
        assert len(labels) == 8
        assert labels[0x01F0] == "默认值"
        assert labels[0x01E4] == "鼠标按键：前进键"
        assert labels[0x01E5] == "无操作"
    finally:
        adapter.close()
    assert opened == closed == expected * 2


class ReplayHandle:
    """Queue one simulated response sequence per outgoing command."""

    def __init__(self):
        self.writes = []
        self.pending = []

    def open_path(self, path):
        self.path = path

    def write(self, packet):
        self.writes.append(packet)
        self.pending = self.reply(packet)
        return len(packet)

    def read(self, size, timeout_ms):
        return list(self.pending.pop(0)) if self.pending else []

    def close(self):
        pass


@pytest.fixture
def replay(monkeypatch):
    handle = ReplayHandle()
    monkeypatch.setattr(hid, "device", lambda: handle)
    monkeypatch.setattr(asusmouse.time, "sleep", lambda _: None)
    return handle


@pytest.mark.parametrize("pid,alternate,strip_zero", [
    (0x1A66, False, True), (0x1A68, False, True),
    (0x1A68, False, False), (0x1A68, True, False),
])
def test_keris_dpi_write_save_and_readback(replay, pid, alternate, strip_zero):
    def answer(packet):
        if packet[1] == 0x12:
            payload = bytes.fromhex(REPLIES[packet[1:4].hex()])
            packet = (packet[:1] + payload).ljust(len(packet), b"\0")
        return [packet[1:] if strip_zero else packet]

    replay.reply = answer
    path = interface(pid, alternate)["path"]
    stages = [asusmouse.AsusDpiStage(n, n) for n in (400, 800, 1600, 3200)]
    with asusmouse.AsusMouseController(path, pid, MODEL) as mouse:
        settings = mouse.apply_settings(stages=stages)
    assert settings.dpi_stages == stages and settings.active_dpi_stage == 2
    writes = [p for p in replay.writes if p[1] != 0x12]
    assert len(writes) == 8
    for i, value in enumerate((7, 15, 31, 63)):
        assert writes[2 * i][1:7] == bytes([0x51, 0x31, i, 0, value, 0])
        assert writes[2 * i + 1][1:3] == b"\x50\x03"
    assert all(p[0] == (3 if alternate else 0) for p in replay.writes)


def test_keris_button_and_save_accept_stripped_echo(replay):
    replay.reply = lambda packet: [packet[1:]]
    with asusmouse.AsusMouseController(b"mi_00", 0x1A68, MODEL) as mouse:
        mouse.reset_button(0x01F0)
    assert [p[1:3] for p in replay.writes] == [b"\x51\x21", b"\x50\x03"]


@pytest.mark.parametrize("failed_command", [0x51, 0x50])
@pytest.mark.parametrize("fault,reason", [
    ("unsupported", "不支持"), ("wrong-command", "未收到匹配"),
    ("wrong-id", "未收到匹配"), ("truncated", "未收到匹配"),
    ("short-echo", "未收到匹配"),
    ("timeout", "没有响应"),
])
def test_dpi_write_or_save_failure_stops_without_retry(replay, failed_command, fault, reason):
    def answer(packet):
        if packet[1] != failed_command:
            return [packet]
        return {
            "unsupported": [b"\xff\xaa" + bytes(62), packet],
            "wrong-command": [b"\x51\x21" + bytes(62)],
            "wrong-id": [b"\x03" + packet[1:]],
            "truncated": [packet[1:-1]],
            "short-echo": [packet[:3]],
            "timeout": [],
        }[fault]

    replay.reply = answer
    with asusmouse.AsusMouseController(b"mi_00", 0x1A68, MODEL) as mouse:
        with pytest.raises(asusmouse.AsusMouseError, match=reason):
            mouse.apply_settings(stages=[asusmouse.AsusDpiStage(400, 400)] * 2)
    assert [p[1] for p in replay.writes] == ([0x51] if failed_command == 0x51 else [0x51, 0x50])


@pytest.mark.parametrize("returned", [[], [400], [400, 900]])
def test_keris_incomplete_or_wrong_dpi_readback_is_an_error(replay, monkeypatch, returned):
    replay.reply = lambda packet: [packet]
    data = asusmouse.AsusMouseSettings(
        dpi_stages=[asusmouse.AsusDpiStage(n, n) for n in returned])
    with asusmouse.AsusMouseController(b"mi_00", 0x1A68, MODEL) as mouse:
        monkeypatch.setattr(mouse, "get_settings", lambda: data)
        with pytest.raises(asusmouse.AsusMouseError, match="DPI.*回读"):
            mouse.apply_settings(stages=[asusmouse.AsusDpiStage(n, n) for n in (400, 800)])
    assert [p[1] for p in replay.writes] == [0x51, 0x50] * 2


def test_single_dpi_also_requires_readback(replay, monkeypatch):
    replay.reply = lambda packet: [packet]
    with asusmouse.AsusMouseController(b"mi_00", 0x1A66, MODEL) as mouse:
        monkeypatch.setattr(mouse, "get_settings", asusmouse.AsusMouseSettings)
        with pytest.raises(asusmouse.AsusMouseError, match="DPI.*回读"):
            mouse.apply_settings(dpi=800)
    assert [p[1] for p in replay.writes] == [0x51, 0x50]
