"""P709 Bluetooth settings, using a simulated service for all mutations."""
import struct
from unittest.mock import Mock

import pytest

from batterytray import app
from batterytray.drivers import asusmouse as rog, kerisble as ble, mouseadapter as adapter
from batterytray.trial.mouse import MouseSession

MODEL = "ROG KERIS WIRELESS AIMPOINT"
MAC = "01:23:45:67:89:AB"
PATH = (r"\\?\BTHLEDevice#" + ble._SERVICE + "_Dev_VID&020b05_PID&1a6a_REV&0001_0123456789ab"
        "#8&aaaa&0&000b#" + ble._SERVICE)


class Sim:
    def __init__(self):
        self.info = bytes.fromhex("12 00 00 00 09 00 03 00 05 07 03 03 ff").ljust(20, b"\0")
        self.xy = bytearray.fromhex("12 04 02 00 07 00 07 00 0f 00 0f 00 1f 00 1f 00 3f 00 3f 00")
        self.perf = bytearray.fromhex("12 04 00 00 ff ff ff ff ff ff ff ff 03 10 02 00 00 00 00 00")
        self.keys = bytearray.fromhex("12 05 00 00 f0 01 f1 01 f2 01 e4 01 e5 01 e6 01 e8 01 e9 01")
        self.writes = []
        self.ignore = False
        self.close = Mock()

    def exchange(self, frame):
        assert len(frame) == 20
        if frame[0] == 0x12:
            return bytes({(0, 0): self.info, (4, 0): self.perf,
                          (4, 2): self.xy, (5, 0): self.keys}[tuple(frame[1:3])])
        self.writes.append(frame)
        if self.ignore:
            return frame
        assert frame[0] == 0x51
        if frame[1] == 0x21:
            src, action = struct.unpack_from("<HH", frame, 4)
            struct.pack_into("<H", self.keys, 4 + 2 * rog.BUTTON_ORDER.index(src), action)
        elif frame[2] == 4:
            self.perf[13] = frame[4] << 4
        else:
            assert frame[1] == 0x31 and 12 <= frame[2] < 16
            pos = 4 + (frame[2] - 12) * 4
            self.xy[pos:pos + 4] = frame[4:8]
        return frame


@pytest.fixture
def sim(monkeypatch):
    link = Sim()
    def connect(addr):
        assert addr == MAC
        return link
    monkeypatch.setattr(ble, "_Gatt", connect)
    monkeypatch.setattr(rog, "open_mouse", Mock(side_effect=AssertionError("USB fallback")))
    return link


def test_target_only(monkeypatch):
    other = PATH.replace("0123456789ab", "1123456789ab")
    wrong = PATH.replace("1a6a", "1a68")
    monkeypatch.setattr(ble, "_paths", lambda: [other, wrong, PATH])
    assert ble._select(MAC) == PATH
    for value in ("", "mock", "00" * 6, "11" * 6):
        with pytest.raises(rog.AsusMouseError):
            ble._select(value)
    monkeypatch.setattr(ble, "_paths", lambda: [PATH, PATH])
    with pytest.raises(rog.AsusMouseError):
        ble._select(MAC)


def test_bind_and_read(sim):
    with pytest.raises(adapter.MouseSettingsError):
        adapter.open_mouse("ROG KERIS II", address=MAC)
    mouse = adapter.open_mouse(MODEL.replace(" ", "_"), 0x1A6A, address=MAC)
    s = mouse.get_settings()
    assert s.keris_ble and s.max_dpi == 36000
    assert (s.dpi, s.active_stage, s.polling_rate, s.supported_rates) == (1600, 2, 250, (125, 250))
    assert [stage.dpi for stage in s.stages] == [400, 800, 1600, 3200]
    assert [m.function_id for m in mouse.list_buttons()] == list(rog.BUTTON_ORDER)
    for reset in (mouse.reset_all_buttons, mouse.reset_to_factory):
        with pytest.raises(adapter.MouseSettingsError):
            reset()
    mouse.close()
    sim.close.assert_called_once()
    assert not sim.writes


@pytest.mark.parametrize("field,pos,value", [
    ("xy", 2, 0), ("xy", 5, 255), ("xy", 4, 1), ("perf", 13, 255), ("info", 11, 0)
])
def test_invalid_reads(sim, field, pos, value):
    data = bytearray(getattr(sim, field))
    data[pos] = value
    setattr(sim, field, data)
    with pytest.raises(adapter.MouseSettingsError):
        adapter.open_mouse(MODEL, address=MAC).get_settings()
    assert not sim.writes


def test_write_changed_values_and_verify(sim):
    mouse = adapter.open_mouse(MODEL, address=MAC)
    s = mouse.get_settings()
    mouse.list_buttons()
    mouse.apply_settings(None, 250, s.stages)
    assert not sim.writes
    mouse.apply_settings(None, 125, [s.stage(36000), *s.stages[1:]])
    mouse.set_button(0x1e4, "code", 0, 0x1e5)
    mouse.set_button(0x1e4, "default", 0, 0)
    assert sim.writes == [bytes.fromhex(h).ljust(20, b"\0") for h in (
        "51 31 0c 00 cf 02 cf 02", "51 31 04 00 00 00",
        "51 21 00 00 e4 01 e5 01", "51 21 00 00 e4 01 e4 01")]
    assert mouse.get_settings().stages[0].dpi == 36000


@pytest.mark.parametrize("kind", ["rate", "stage", "button"])
def test_readback_required_even_with_ack(sim, kind):
    mouse = adapter.open_mouse(MODEL, address=MAC)
    s = mouse.get_settings()
    mouse.list_buttons()
    sim.ignore = True
    with pytest.raises(adapter.MouseSettingsError, match="回读"):
        if kind == "button":
            mouse.set_button(0x1e4, "code", 0, 0x1e5)
        elif kind == "rate":
            mouse.apply_settings(None, 125, [])
        else:
            mouse.apply_settings(None, 125, [s.stage(500), *s.stages[1:]])
    assert len(sim.writes) == 1


def test_stale_or_unsafe_drafts_do_not_write(sim):
    mouse = adapter.open_mouse(MODEL, address=MAC)
    s = mouse.get_settings()
    mouse.list_buttons()
    with pytest.raises(adapter.MouseSettingsError):
        mouse.set_button(0x1f0, "function", 0, 0)
    with pytest.raises(adapter.MouseSettingsError):
        mouse.apply_settings(None, 1000, s.stages)
    sim.info = sim.info[:10] + b"\x02" + sim.info[11:]
    with pytest.raises(adapter.MouseSettingsError, match="变化"):
        mouse.apply_settings(None, 125, [])
    assert not sim.writes


def test_webview_ble_session(sim):
    window = Mock(_closing=False)
    window.post.side_effect = lambda f, *args: f(*args)
    device = app.Device("我的鼠标", 90, original_name=MODEL, address=MAC, connection="蓝牙连接")
    session = MouseSession(window, device, 1)
    import queue
    states = queue.Queue()
    window.send.side_effect = lambda cmd, mouseState: states.put(mouseState)
    session.worker.start()
    try:
        ready = states.get(timeout=3)
        assert ready["kerisBle"] and ready["editable"] and MAC not in str(ready)
        session.action(dict(action="factory", confirmed=True))
        assert not sim.writes
        session.action(dict(action="apply", stages=[500, 800, 1600, 3200],
                            rate=250, active=2, buttons=["默认值"] * 8))
        assert states.get(timeout=3)["phase"] == "writing"
        final = states.get(timeout=3)
        assert final["notice"] == "已应用" and final["stages"][0] == 500
        assert len(sim.writes) == 1
        assert final["defaultStages"] == (400, 800, 1600, 3200)
        session.action(dict(action="apply", stages=list(final["defaultStages"]),
                            rate=final["rate"], active=final["active"], buttons=["默认值"] * 8))
        assert states.get(timeout=3)["phase"] == "writing"
        restored = states.get(timeout=3)
        assert restored["stages"] == [400, 800, 1600, 3200]
        assert restored["active"] == 2 and restored["rate"] == 250
        assert len(sim.writes) == 2
        assert sim.writes[-1] == bytes.fromhex("51 31 0c 00 07 00 07 00").ljust(20, b"\0")
    finally:
        session.close()
        session.worker.join(2)
    sim.close.assert_called_once()
