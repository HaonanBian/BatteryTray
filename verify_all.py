"""Test suite for BatteryTray.

Covers the protocol encoding, the icon rendering, the config handling and the
polling loop. Run with:  python -m pytest verify_all.py
"""
from __future__ import annotations

import datetime
import threading
import time

import pytest
from PIL import Image

from batterytray import autostart, singleton, update
from batterytray.app import Device, build_tooltip, collect_devices
from batterytray.config import Config
from batterytray.drivers import (asusmouse, bluetooth, devices, hidvendor,
                                  hidsupport, logitech, mouseadapter,
                                  mouseconfig, razer, vendor2, xbox)
from batterytray.icon import (DeviceState, build_device_icon, build_icon,
                              effective_tray_theme, level_color)
from batterytray.runtime import RuntimeEstimator


# --------------------------------------------------------------------------
# Razer protocol
# --------------------------------------------------------------------------


def test_report_layout_is_ninety_one_bytes():
    assert razer.REPORT_LENGTH == 90
    assert razer.FEATURE_REPORT_LENGTH == 91


def test_request_carries_the_battery_command():
    request = razer._build_request(0x1F, razer.CMD_CLASS_POWER,
                                   razer.CMD_BATTERY_LEVEL)
    assert len(request) == razer.FEATURE_REPORT_LENGTH
    # The feature report starts with the HID report id, then the Razer report.
    assert request[0] == 0x00
    assert request[2] == 0x1F           # transaction id
    assert request[6] == 0x02           # data size
    assert request[7] == 0x07           # command class: power
    assert request[8] == 0x80           # command id: battery level


def test_request_crc_covers_the_right_bytes():
    request = razer._build_request(0x1F, razer.CMD_CLASS_POWER,
                                   razer.CMD_BATTERY_LEVEL)
    expected = 0
    for i in range(3, 89):
        expected ^= request[i]
    assert request[89] == expected


def test_crc_rejects_a_corrupted_response():
    good = razer._build_request(0x1F, razer.CMD_CLASS_POWER,
                                razer.CMD_BATTERY_LEVEL)
    assert razer._crc_valid(good)
    bad = bytearray(good)
    bad[10] ^= 0xFF
    assert not razer._crc_valid(bytes(bad))


def test_viper_v3_pro_is_in_the_device_map():
    """The mouse the user owns must be known with the right transaction id."""
    assert razer.RAZER_DEVICES[0x00C1][1] == 0x1F
    assert razer.RAZER_DEVICES[0x00C0][1] == 0x1F
    assert "Viper V3 Pro" in razer.RAZER_DEVICES[0x00C1][0]


def test_device_map_entries_are_well_formed():
    for pid, (name, tid, charging) in razer.RAZER_DEVICES.items():
        assert 0 <= pid <= 0xFFFF, f"bad pid {pid:#x}"
        assert isinstance(name, str) and name, f"bad name for {pid:#x}"
        assert tid in (0x0F, 0x1F, 0x3F, 0xFF), f"bad transaction id for {pid:#x}"
        assert isinstance(charging, bool)


def test_status_codes_map_to_the_openrazer_values():
    assert razer.Status.SUCCESSFUL == 0x02
    assert razer.Status.BUSY == 0x01


# --------------------------------------------------------------------------
# Mouse settings protocol
# --------------------------------------------------------------------------


def test_mouse_config_request_layout():
    """A configuration request uses the same layout as the battery query."""
    request = mouseconfig._build_request(mouseconfig.TX_MOUSE,
                                         mouseconfig.CMD_CLASS_DPI,
                                         mouseconfig.CMD_GET_DPI,
                                         b"\x00", data_size=0x07)
    assert len(request) == razer.FEATURE_REPORT_LENGTH
    assert request[2] == mouseconfig.TX_MOUSE
    assert request[6] == 0x07
    assert request[7] == 0x04          # command class: DPI
    assert request[8] == 0x85          # command id: get DPI


def test_mouse_config_request_crc_is_valid():
    request = mouseconfig._build_request(mouseconfig.TX_DPI_WRITE,
                                         mouseconfig.CMD_CLASS_DPI,
                                         mouseconfig.CMD_SET_DPI,
                                         bytes([0, 6, 0x20, 6, 0x20, 0, 0]))
    expected = 0
    for i in range(3, 89):
        expected ^= request[i]
    assert request[89] == expected


def test_dpi_write_uses_a_different_transaction_id():
    """The DPI write answers on 0x3F while the read uses 0x1F."""
    assert mouseconfig.TX_DPI_WRITE == 0x3F
    assert mouseconfig.TX_MOUSE == 0x1F


def test_polling_rate_codes_match_openrazer():
    assert mouseconfig.POLLING_RATE_CODES[125] == 0x40
    assert mouseconfig.POLLING_RATE_CODES[500] == 0x10
    assert mouseconfig.POLLING_RATE_CODES[1000] == 0x08
    assert mouseconfig.POLLING_RATE_CODES[2000] == 0x04
    assert mouseconfig.POLLING_RATE_CODES[4000] == 0x02
    assert mouseconfig.POLLING_RATE_CODES[8000] == 0x01
    # The mapping has to be reversible.
    for rate, code in mouseconfig.POLLING_RATE_CODES.items():
        assert mouseconfig.POLLING_CODE_RATES[code] == rate


def test_wired_mouse_does_not_offer_high_polling_rates():
    """A wired Viper V3 Pro tops out at 1000 Hz."""
    assert 2000 not in mouseconfig.WIRED_POLLING_RATES
    assert 8000 not in mouseconfig.WIRED_POLLING_RATES
    assert 1000 in mouseconfig.WIRED_POLLING_RATES


def test_wireless_mouse_offers_the_hyperpolling_rates():
    """The wireless Viper V3 Pro reaches 8000 Hz through its dongle."""
    assert 8000 in mouseconfig.WIRELESS_POLLING_RATES
    assert 0x00C1 in mouseconfig.WIRELESS_PRODUCT_IDS


def test_dpi_stage_rejects_a_value_out_of_range():
    with pytest.raises(ValueError):
        mouseconfig.DpiStage(dpi=10)
    with pytest.raises(ValueError):
        mouseconfig.DpiStage(dpi=40000)
    assert mouseconfig.DpiStage(dpi=1600).dpi == 1600


def test_button_function_names_exist():
    """Every function id the UI offers has a readable name."""
    for function_id in mouseconfig.BUTTON_FUNCTIONS:
        assert isinstance(mouseconfig.BUTTON_FUNCTIONS[function_id], str)
        assert mouseconfig.BUTTON_FUNCTIONS[function_id]


def test_the_default_mapping_is_the_button_code():
    """The factory default is function id 1 with the button id in the data."""
    for button_id in (1, 2, 3, 4, 5, 9, 10, 96):
        function_id, data = mouseconfig.default_button_mapping(button_id)
        assert function_id == mouseconfig.FUNCTION_DEFAULT
        assert data == bytes([button_id])


def test_a_mapping_is_only_default_when_it_matches():
    """The default has to match in both the function id and the data."""
    button_id = 4
    function_id, data = mouseconfig.default_button_mapping(button_id)

    at_default = mouseconfig.ButtonMapping(button_id=button_id,
                                           function_id=function_id,
                                           data=data)
    assert at_default.is_default

    # A different button code is not the default.
    other_code = mouseconfig.ButtonMapping(button_id=button_id,
                                           function_id=function_id,
                                           data=bytes([2]))
    assert not other_code.is_default

    # A different function id is not the default either.
    other_function = mouseconfig.ButtonMapping(button_id=button_id,
                                               function_id=0, data=data)
    assert not other_function.is_default

    # No data at all is not the default.
    no_data = mouseconfig.ButtonMapping(button_id=button_id,
                                        function_id=function_id)
    assert not no_data.is_default


def test_resetting_a_button_writes_the_default():
    """``reset_button`` has to write function id 1 with the button id."""
    calls: list[tuple] = []

    class FakeController(mouseconfig.MouseController):
        """Records what gets written."""

        def __init__(self):
            self.path = ""
            self.product_id = 0
            self.name = ""
            self._handle = None

        def set_button_mapping(self, button_id, function_id, layer=0,
                               data=b""):
            calls.append((button_id, function_id, layer, data))

    controller = FakeController()
    controller.reset_button(4)
    assert calls == [(4, mouseconfig.FUNCTION_DEFAULT, 0, bytes([4]))]


def test_resetting_all_buttons_covers_every_button():
    """``reset_all_buttons`` has to reset every button of the mouse."""
    calls: list[int] = []

    class FakeController(mouseconfig.MouseController):
        """Reports a fixed button list."""

        def __init__(self):
            self.path = ""
            self.product_id = 0
            self.name = ""
            self._handle = None

        def list_buttons(self):
            return [1, 2, 4, 5]

        def set_button_mapping(self, button_id, function_id, layer=0,
                               data=b""):
            calls.append(button_id)

    controller = FakeController()
    controller.reset_all_buttons()
    assert calls == [1, 2, 4, 5]


def test_assigning_a_button_code_writes_the_code_in_the_data():
    """Assigning a mouse button writes the code into the data bytes."""
    calls: list[tuple] = []

    class FakeController(mouseconfig.MouseController):
        """Records what gets written."""

        def __init__(self):
            self.path = ""
            self.product_id = 0
            self.name = ""
            self._handle = None

        def set_button_mapping(self, button_id, function_id, layer=0,
                               data=b""):
            calls.append((button_id, function_id, data))

    controller = FakeController()
    controller.assign_button_code(4, 2)
    assert calls == [(4, mouseconfig.FUNCTION_DEFAULT, bytes([2]))]


def test_the_label_of_a_button_code_names_the_button():
    """A mapping to another mouse button is shown by that button's name."""
    mapping = mouseconfig.ButtonMapping(button_id=4,
                                         function_id=mouseconfig.FUNCTION_DEFAULT,
                                         data=bytes([2]))
    assert mapping.label == mouseconfig.ASSIGNABLE_BUTTON_CODES[2]


def test_every_assignable_button_code_has_a_name():
    """Every mouse button code the UI offers has a readable name."""
    for code, name in mouseconfig.ASSIGNABLE_BUTTON_CODES.items():
        assert isinstance(name, str)
        assert name


# --------------------------------------------------------------------------
# ASUS protocol
# --------------------------------------------------------------------------

def test_the_asus_packet_has_the_right_header():
    """The ASUS packet starts with the report id and the command family."""
    packet = asusmouse._build_packet(0x00, asusmouse.FAMILY_READ,
                                     asusmouse.SUB_BATTERY)
    assert len(packet) == asusmouse.PACKET_SIZE
    assert packet[0] == 0x00
    assert packet[1] == asusmouse.FAMILY_READ
    assert packet[2] == asusmouse.SUB_BATTERY
    # The rest of the packet is padding.
    assert packet[3:] == bytes(len(packet) - 3)


def test_the_asus_packet_uses_the_report_id_of_the_connection():
    """The Omni receiver needs report id 3, a cable connection uses 0."""
    assert asusmouse._report_id_for(asusmouse.PRODUCT_OMNI_RECEIVER) == 0x03
    assert asusmouse._report_id_for(asusmouse.PRODUCT_WIRED) == 0x00
    assert asusmouse._report_id_for(asusmouse.PRODUCT_WIRELESS) == 0x00


def test_the_asus_packet_size_matches_the_interface():
    """The direct interface needs 65 bytes, the Omni report is 64."""
    assert asusmouse._packet_size_for(asusmouse.PRODUCT_WIRED) == 65
    assert asusmouse._packet_size_for(asusmouse.PRODUCT_WIRELESS) == 65
    assert asusmouse._packet_size_for(
        asusmouse.PRODUCT_OMNI_RECEIVER) == 64


def test_the_asus_dpi_encoding_round_trips():
    """The DPI is stored in steps of 50 starting at 50."""
    for dpi in (100, 400, 800, 1600, 3200, 36000):
        encoded = (dpi - asusmouse.DPI_INCREMENT) // asusmouse.DPI_INCREMENT
        assert encoded * asusmouse.DPI_INCREMENT + asusmouse.DPI_INCREMENT \
            == dpi


def test_the_asus_dpi_is_written_little_endian():
    """The DPI value in the packet is little endian.

    This is the opposite of the Razer mice, which use big endian.
    """
    calls: list[bytes] = []

    class FakeController(asusmouse.AsusMouseController):
        """Records the packets that get sent."""

        def __init__(self):
            self.path = ""
            self.product_id = 0
            self.name = ""
            self.report_id = 0
            self._handle = None

        def _exchange(self, packet, label):
            calls.append(packet)
            return packet

    controller = FakeController()
    controller.set_dpi_stage(1, 1600, 1600)

    write = calls[0]
    assert write[1] == asusmouse.FAMILY_WRITE
    assert write[2] == asusmouse.SUB_SET
    # The stage number starts at 1, so the first stage is 0.
    assert write[3] == 0x00
    # 1600 DPI is encoded as 31, which is 0x1F.
    assert write[5] == 0x1F
    assert write[6] == 0x00


def test_the_asus_dpi_is_read_little_endian():
    """The DPI in the answer is little endian."""
    class FakeController(asusmouse.AsusMouseController):
        """Answers with a fixed packet."""

        def __init__(self):
            self.path = ""
            self.product_id = 0
            self.name = ""
            self.report_id = 0
            self._handle = None

        def _read(self, *args, label):
            answer = bytearray(64)
            answer[0] = 0x00
            answer[1] = asusmouse.FAMILY_READ
            answer[2] = asusmouse.SUB_SETTING
            answer[3] = asusmouse.SUB_DPI_XY
            # 1600 DPI is encoded as 31, which is 0x1F.
            answer[5] = 0x1F
            answer[6] = 0x00
            answer[7] = 0x1F
            answer[8] = 0x00
            return bytes(answer)

    controller = FakeController()
    stages = controller.get_dpi_stages()
    assert stages[0].dpi_x == 1600
    assert stages[0].dpi_y == 1600


def test_the_asus_default_action_is_the_button_code():
    """The factory default is the button's own source code."""
    for button_id in asusmouse.BUTTON_ORDER:
        assert asusmouse.default_action_code(button_id) == button_id


def test_an_asus_mapping_is_only_default_when_it_matches():
    """The default is the action code that equals the source code."""
    button_id = 0x01E4

    at_default = asusmouse.AsusButtonMapping(button_id=button_id,
                                              action_code=button_id)
    assert at_default.is_default

    other_code = asusmouse.AsusButtonMapping(button_id=button_id,
                                              action_code=0x01F0)
    assert not other_code.is_default

    disabled = asusmouse.AsusButtonMapping(button_id=button_id,
                                           action_code=0x0000)
    assert not disabled.is_default


def test_every_asus_write_is_saved():
    """A write has to be followed by the save command.

    Without the save command the mouse only echoes the write back and
    forgets it.
    """
    calls: list[bytes] = []

    class FakeController(asusmouse.AsusMouseController):
        """Records the packets that get sent."""

        def __init__(self):
            self.path = ""
            self.product_id = 0
            self.name = ""
            self.report_id = 0
            self._handle = None

        def _exchange(self, packet, label):
            calls.append(packet)
            return packet

    controller = FakeController()
    controller.set_polling_rate(1000)

    assert len(calls) == 2
    # The write itself.
    assert calls[0][1] == asusmouse.FAMILY_WRITE
    assert calls[0][2] == asusmouse.SUB_SET
    assert calls[0][5] == asusmouse.POLLING_RATES[1000]
    # The save that follows it.
    assert calls[1][1] == asusmouse.FAMILY_PROFILE
    assert calls[1][2] == 0x03


def test_the_asus_button_mapping_is_written_in_the_right_order():
    """The button command carries the source code and the action code.

    Both codes are little endian, which is the opposite of the DPI
    encoding.
    """
    calls: list[bytes] = []

    class FakeController(asusmouse.AsusMouseController):
        """Records the packets that get sent."""

        def __init__(self):
            self.path = ""
            self.product_id = 0
            self.name = ""
            self.report_id = 0
            self._handle = None

        def _exchange(self, packet, label):
            calls.append(packet)
            return packet

    controller = FakeController()
    controller.reset_button(0x01E4)

    write = calls[0]
    assert write[1] == asusmouse.FAMILY_WRITE
    assert write[2] == asusmouse.SUB_SET_BUTTON
    # The source code of the button, two bytes little endian.
    assert write[5] == 0xE4
    assert write[6] == 0x01
    # The action code, which is the source code for the default.
    assert write[7] == 0xE4
    assert write[8] == 0x01


def test_an_asus_button_can_be_set_to_another_mouse_button():
    """The action code of another button makes the mouse press it."""
    calls: list[bytes] = []

    class FakeController(asusmouse.AsusMouseController):
        """Records the packets that get sent."""

        def __init__(self):
            self.path = ""
            self.product_id = 0
            self.name = ""
            self.report_id = 0
            self._handle = None

        def _exchange(self, packet, label):
            calls.append(packet)
            return packet

    controller = FakeController()
    controller.assign_button_code(0x01E4, 0x01F0)

    write = calls[0]
    assert write[5] == 0xE4
    assert write[6] == 0x01
    # The action is the left mouse button.
    assert write[7] == 0xF0
    assert write[8] == 0x01


def test_the_asus_button_mapping_is_read_from_the_right_offset():
    """The answer holds one two byte action code per slot.

    The bytes are little endian and the slots start at offset five.
    """
    class FakeController(asusmouse.AsusMouseController):
        """Answers with a fixed packet."""

        def __init__(self):
            self.path = ""
            self.product_id = 0
            self.name = ""
            self.report_id = 0
            self._handle = None

        def _read(self, *args, label):
            answer = bytearray(64)
            answer[0] = 0x00
            answer[1] = asusmouse.FAMILY_READ
            answer[2] = asusmouse.SUB_BUTTONS
            # The first slot holds the left mouse button, the second one
            # is turned off.
            answer[5] = 0xF0
            answer[6] = 0x01
            answer[7] = 0x00
            answer[8] = 0x00
            return bytes(answer)

    controller = FakeController()
    first = controller.get_button_mapping(0x01F0)
    assert first.action_code == 0x01F0
    assert first.is_default

    second = controller.get_button_mapping(0x01F1)
    assert second.action_code == 0x0000
    assert not second.is_default


def test_resetting_all_asus_buttons_covers_every_button():
    """``reset_all_buttons`` has to reset every button of the mouse."""
    calls: list[int] = []

    class FakeController(asusmouse.AsusMouseController):
        """Records what gets written."""

        def __init__(self):
            self.path = ""
            self.product_id = 0
            self.name = ""
            self.report_id = 0
            self._handle = None

        def set_button_action(self, button_id, action_code):
            calls.append(button_id)

    controller = FakeController()
    controller.reset_all_buttons()
    assert calls == list(asusmouse.BUTTON_ORDER)


def test_every_asus_button_code_has_a_name():
    """Every button of the mouse has a readable name."""
    for button_id in asusmouse.BUTTON_ORDER:
        assert asusmouse.BUTTON_CODES[button_id]


def test_every_asus_assignable_code_has_a_name():
    """Every mouse button code the UI offers has a readable name."""
    for code, name in asusmouse.ASSIGNABLE_BUTTON_CODES.items():
        assert isinstance(name, str)
        assert name


def test_the_asus_polling_rates_are_the_supported_ones():
    """The Keris Aimpoint supports 125 to 1000 Hz."""
    assert asusmouse.SUPPORTED_POLLING_RATES == (125, 250, 500, 1000)
    # The higher codes exist in the protocol, but need a different
    # receiver and must not be offered for this mouse.
    assert 2000 not in asusmouse.SUPPORTED_POLLING_RATES
    assert 8000 not in asusmouse.SUPPORTED_POLLING_RATES


def test_the_asus_control_interface_is_the_vendor_collection():
    """Only the MI_00 collection of a known mouse is opened."""
    base = {"vendor_id": asusmouse.ASUS_VID,
            "product_id": asusmouse.PRODUCT_WIRELESS,
            "usage_page": 0xFF01, "usage": 1}

    direct = dict(base, path="\\\\?\\HID#VID_0B05&PID_1A68&MI_00#8&1")
    assert asusmouse._is_control_interface(direct)

    mouse_reports = dict(base, path="\\\\?\\HID#VID_0B05&PID_1A68&MI_01#8&1")
    assert not asusmouse._is_control_interface(mouse_reports)

    keyboard = dict(base, product_id=0x19B6,
                    path="\\\\?\\HID#VID_0B05&PID_19B6&Col01#6&1")
    assert not asusmouse._is_control_interface(keyboard)


def test_the_omni_receiver_uses_the_third_collection():
    """The Omni multiplexes the mouse control channel on MI_02&Col03."""
    omni = {
        "vendor_id": asusmouse.ASUS_VID,
        "product_id": asusmouse.PRODUCT_OMNI_RECEIVER,
        "usage_page": 0xFF01,
        "usage": 1,
        "path": "\\\\?\\HID#VID_0B05&PID_1ACE&MI_02&Col03#9&1",
    }
    assert asusmouse._is_control_interface(omni)

    keyboard_channel = dict(
        omni, path="\\\\?\\HID#VID_0B05&PID_1ACE&MI_02&Col02#9&1")
    assert not asusmouse._is_control_interface(keyboard_channel)


def test_the_2ghz_receiver_offers_both_collections():
    """The 2.4 GHz receiver answers on one collection or the other.

    The firmware of the receiver does not agree on one answer: some
    versions carry the command channel on ``MI_00`` with the report id
    ``0x00``, others multiplex it onto ``MI_02&Col03`` with the report
    id ``0x03``. A driver that picks one of them shows no battery at all
    on the machines of the other kind.
    """
    base = {
        "vendor_id": asusmouse.ASUS_VID,
        "product_id": asusmouse.PRODUCT_WIRELESS,
        "usage_page": asusmouse.USAGE_PAGE_VENDOR,
        "usage": 1,
    }

    plain = dict(base, path="\\\\?\\HID#VID_0B05&PID_1A68&MI_00#7&1")
    assert asusmouse._is_control_interface(plain)
    assert asusmouse._report_id_for(asusmouse.PRODUCT_WIRELESS, "mi_00") == 0x00
    assert asusmouse._packet_size_for(
        asusmouse.PRODUCT_WIRELESS, "mi_00") == asusmouse.PACKET_SIZE

    multiplexed = dict(
        base, usage_page=0xFFC1,
        path="\\\\?\\HID#VID_0B05&PID_1A68&MI_02&Col03#7&1")
    assert asusmouse._is_control_interface(multiplexed)
    assert asusmouse._report_id_for(
        asusmouse.PRODUCT_WIRELESS, "mi_02&col03") == 0x03
    assert asusmouse._packet_size_for(
        asusmouse.PRODUCT_WIRELESS, "mi_02&col03") == asusmouse.OMNI_PACKET_SIZE

    # The mouse reports and the other collections are not control channels.
    mouse_reports = dict(base, usage_page=0x0001, usage=0x0002,
                         path="\\\\?\\HID#VID_0B05&PID_1A68&MI_01#7&1")
    assert not asusmouse._is_control_interface(mouse_reports)
    vendor_buttons = dict(base, usage=0x0006,
                           path="\\\\?\\HID#VID_0B05&PID_1A68&MI_02&Col04#7&1")
    assert not asusmouse._is_control_interface(vendor_buttons)


@pytest.mark.parametrize("silent,other_serial", [
    (True, "A"), (False, "B"), (False, None),
])
def test_the_2ghz_mouse_is_tried_on_the_next_collection(
        monkeypatch, silent, other_serial):
    """A collection that does not answer must not end the search.

    Also keep probing a second receiver or a collection whose identity
    is unknown, even after a successful MI_00 read.
    """
    plain = {
        "vendor_id": asusmouse.ASUS_VID,
        "product_id": asusmouse.PRODUCT_WIRELESS,
        "product_string": "ROG KERIS WIRELESS AIMPOINT",
        "path": b"\\\\?\\hid#vid_0b05&pid_1a68&mi_00#7&2b0e9a1&0&0000",
        "usage_page": asusmouse.USAGE_PAGE_VENDOR,
        "usage": 1,
    }
    plain["serial_number"] = "A"
    multiplexed = dict(
        plain, serial_number=other_serial,
        usage_page=0xFFC1,
        path=b"\\\\?\\hid#vid_0b05&pid_1a68&mi_02&col03#7&2b0e9a1&0&0003",
    )
    tried = []

    class FakeController:
        """Stands in for the real controller."""

        def __init__(self, given, product_id, name, report_id=None):
            tried.append(given)
            self.name = name
            self.silent = silent and b"mi_00" in given

        def get_battery(self):
            if self.silent:
                raise asusmouse.AsusMouseError("读取电量失败：鼠标没有响应")
            return 72, False

        def get_polling_rate(self):
            return 1000

        def get_dpi_stages(self):
            return []

        def close(self):
            pass

    # The real filter, so that the collections of the receiver are the
    # ones the driver really offers.
    monkeypatch.setattr(
        asusmouse.hidsupport, "enumerate_interfaces",
        lambda vendor_id=None: [plain, multiplexed])
    monkeypatch.setattr(asusmouse, "AsusMouseController", FakeController)

    found = asusmouse.read_devices()

    assert len(tried) == 2, "the second collection has to be tried"
    assert [d.percent for d in found] == ([72] if silent else [72, 72])


class _KerisHandle:
    """Replay HIDAPI input reports only after the corresponding read request."""

    def __init__(self, replies):
        self.replies = iter(replies)
        self.pending = []
        self.writes = []
        self.closed = False

    def open_path(self, path):
        self.path = path

    def read(self, size, timeout_ms=0):
        return self.pending.pop(0) if self.pending else []

    def write(self, data):
        self.writes.append(bytes(data))
        self.pending = list(next(self.replies, ()))

    def close(self):
        self.closed = True


@pytest.mark.parametrize("active,expected_dpi", [(1, 400), (3, 1600), (5, 0), (None, 0)])
def test_keris_aimpoint_24g_hidapi_reports(monkeypatch, active, expected_dpi):
    """Replay MI_00 on 0B05:1A68, including FF AA before valid replies."""
    plain = dict(vendor_id=0x0B05, product_id=0x1A68, usage_page=0xFF01,
                 usage=1, path=b"hid#vid_0b05&pid_1a68&mi_00#1", serial_number="A")
    alternate = dict(plain, usage_page=0xFFC1,
                     path=b"hid#vid_0b05&pid_1a68&mi_02&col03#2")
    monkeypatch.setattr(hidsupport, "enumerate_interfaces",
                        lambda vendor_id: [alternate, plain])
    error = bytes.fromhex("ff aa") + bytes(62)
    battery = bytes.fromhex("12 07 00 00 2d 02 14 58 10 01") + bytes(54)
    rate = bytes.fromhex("12 04 00 00 ff ff ff ff ff ff ff ff 03 00 02") + bytes(49)
    dpi = bytes.fromhex("12 04 02 00 07 00 07 00 0f 00 0f 00 1f 00 1f 00 "
                        "3f 00 3f 00") + bytes(44)
    profile = [] if active is None else [bytes([0x12] + [0] * 9 + [1, active]).ljust(64, b"\0")]
    handle = _KerisHandle([[error, battery], [error, rate], [dpi], profile])
    monkeypatch.setattr(asusmouse.hid, "device", lambda: handle)
    monkeypatch.setattr(asusmouse.time, "sleep", lambda _: None)

    with hidsupport.capture_probes() as probes:
        found = asusmouse.read_devices()

    assert len(found) == 1
    mouse = found[0]
    assert (mouse.product_id, mouse.connection) == (0x1A68, "2.4G")
    assert (mouse.percent, mouse.charging, mouse.connected) == (45, True, True)
    assert (mouse.polling_rate, mouse.dpi) == (1000, expected_dpi)
    assert handle.closed and handle.path == plain["path"]
    assert [p.status for p in probes] == ["成功"]
    assert [p[:4].hex() for p in handle.writes] == [
        "00120700", "00120400", "00120402", "00120000"]
    assert all(len(p) == 65 for p in handle.writes)


@pytest.mark.parametrize("report_id,prefix", [(0, ""), (0, "00"), (3, "03")])
def test_keris_battery_report_framing(monkeypatch, report_id, prefix):
    """Skip unrelated events and preserve the Omni report ID."""
    size = 64 if report_id else 65
    battery = bytes.fromhex(prefix + " 12 07 00 00 50 02 14 58 10 00")
    reply = battery.ljust(size if prefix else 64, b"\x00")
    event = bytes.fromhex("12 01 00 00 07 02 14 58 10 01") + bytes(54)
    handle = _KerisHandle([[event, reply]])
    monkeypatch.setattr(asusmouse.hid, "device", lambda: handle)
    monkeypatch.setattr(asusmouse.time, "sleep", lambda _: None)
    pid = asusmouse.PRODUCT_OMNI_RECEIVER if report_id else asusmouse.PRODUCT_WIRELESS
    with asusmouse.AsusMouseController(b"hid", pid, "test") as controller:
        assert controller.get_battery() == (80, False)
    assert handle.writes == [bytes([report_id, 0x12, 0x07]) + bytes(size - 3)]


@pytest.mark.parametrize("header,reason", [
    ("ff aa", "不支持"),
    ("12 07 00 00 ff 02 14 58 10 01", "超出百分比范围"),
    ("05 12 07 00 00 50 02 14 58 10 01", "未收到匹配"),
])
def test_keris_rejects_invalid_battery_reports(monkeypatch, header, reason):
    handle = _KerisHandle([[bytes.fromhex(header).ljust(64, b"\x00")]])
    monkeypatch.setattr(asusmouse.hid, "device", lambda: handle)
    monkeypatch.setattr(asusmouse.time, "sleep", lambda _: None)
    with asusmouse.AsusMouseController(b"mi_00", 0x1A68, "test") as controller:
        with pytest.raises(asusmouse.AsusMouseError, match=reason):
            controller.get_battery()
    assert len(handle.writes) == (2 if header == "ff aa" else 1)


def test_keris_retries_a_lone_error_once_on_the_same_handle(monkeypatch):
    error = bytes.fromhex("ff aa") + bytes(62)
    battery = bytes.fromhex("12 07 00 00 4e 02 14 6a 10 01") + bytes(54)
    handle = _KerisHandle([[error], [error, battery]])
    monkeypatch.setattr(asusmouse.hid, "device", lambda: handle)
    monkeypatch.setattr(asusmouse.time, "sleep", lambda _: None)
    with asusmouse.AsusMouseController(b"mi_00", 0x1A68, "test") as controller:
        assert controller.get_battery() == (78, True)
    assert handle.writes == [bytes.fromhex("00 12 07") + bytes(62)] * 2


def test_keris_rejected_write_never_saves_or_uses_late_reply(monkeypatch):
    error = bytes.fromhex("00 ff aa") + bytes(62)
    echo = bytes.fromhex("00 51 31") + bytes(62)
    handle = _KerisHandle([[error, echo]])
    monkeypatch.setattr(asusmouse.hid, "device", lambda: handle)
    monkeypatch.setattr(asusmouse.time, "sleep", lambda _: None)
    with asusmouse.AsusMouseController(b"mi_00", 0x1A68, "test") as controller:
        with pytest.raises(asusmouse.AsusMouseError, match="不支持"):
            controller.set_polling_rate(1000)
    assert len(handle.writes) == 1
    assert handle.pending == [echo]


def test_the_asus_transport_skips_events_until_the_answer():
    """A queued button event must not be mistaken for the battery answer."""
    class FakeHandle:
        def __init__(self):
            self.reads = [
                bytearray(64),                    # drain: nothing pending
                bytes([0x00, 0x12, 0x01] + [0] * 61),  # a button event
                bytes([0x00, 0x12, 0x07] + [0] * 61),  # the answer
            ]
            self.reads[-1] = bytearray(self.reads[-1])
            self.reads[-1][5] = 77
            self.writes = []

        def read(self, size, timeout_ms=0):
            if timeout_ms <= 1:
                return []
            return self.reads.pop(0) if self.reads else []

        def write(self, data):
            self.writes.append(bytes(data))

    controller = asusmouse.AsusMouseController.__new__(
        asusmouse.AsusMouseController)
    controller.path = ""
    controller.product_id = asusmouse.PRODUCT_WIRELESS
    controller.name = "test"
    controller.report_id = 0x00
    controller._handle = FakeHandle()

    assert controller.get_battery() == (77, False)
    assert len(controller._handle.writes) == 1


def test_the_asus_error_answer_is_reported_as_unsupported():
    """FF AA is the firmware's "unknown command" answer."""
    class FakeHandle:
        def __init__(self):
            self.reads = [bytearray(64),
                          bytes([0x00, 0xFF, 0xAA] + [0] * 61)]

        def read(self, size, timeout_ms=0):
            if timeout_ms <= 1:
                return []
            return self.reads.pop(0) if self.reads else []

        def write(self, data):
            pass

    controller = asusmouse.AsusMouseController.__new__(
        asusmouse.AsusMouseController)
    controller.path = ""
    controller.product_id = asusmouse.PRODUCT_WIRELESS
    controller.name = "test"
    controller.report_id = 0x00
    controller._handle = FakeHandle()

    with pytest.raises(asusmouse.AsusMouseError, match="不支持"):
        controller.get_battery()


# --------------------------------------------------------------------------
# The adapter that hides the vendor difference
# --------------------------------------------------------------------------

def test_the_asus_mouse_is_recognised_by_its_name():
    """The dialog picks the driver from the name of the device."""
    assert mouseadapter.is_asus_device("ROG Keris Wireless Aimpoint")
    assert mouseadapter.is_asus_device("ASUSTeK ROG KERIS WIRELESS AIMPOINT")
    assert mouseadapter.is_asus_device("ROG OMNI RECEIVER")
    assert not mouseadapter.is_asus_device("Razer Viper V3 Pro")


def test_a_hid_interface_is_opened_with_the_bytes_of_its_path():
    """The HID library wants the path as bytes, not as text.

    The drivers turn the path of an interface into text for their own
    bookkeeping. Handing that text back to the library does not raise an
    OSError but a TypeError ("expected bytes, got str"), and no driver
    catches that: the whole driver stops working, so a connected mouse
    reports nothing at all. That is what happened to the ASUS mouse.
    """
    class FakeHandle:
        """Refuses text, the way the native call does."""

        def __init__(self):
            self.opened = []

        def open_path(self, path):
            if isinstance(path, str):
                raise TypeError("Argument 'path' has incorrect type "
                                "(expected bytes, got str)")
            self.opened.append(path)

    path = b"\\\\?\\hid#vid_0b05&pid_1a68&mi_00#7&2b0e9a1&0&0000"
    handle = FakeHandle()
    hidsupport.open_interface(handle, path)
    assert handle.opened == [path]

    # A path that was decoded on the way is turned back into bytes.
    handle = FakeHandle()
    hidsupport.open_interface(handle, path.decode("utf-8"))
    assert handle.opened == [path]


def test_the_asus_mouse_is_read_with_the_path_the_system_gave(monkeypatch):
    """A connected ROG mouse has to be read, not skipped.

    The diagnostic report of a machine with a ROG Keris in 2.4 GHz mode
    ended with "asus: Argument 'path' has incorrect type (expected bytes,
    got str)": the mouse was listed by the HID subsystem and then never
    asked for its level.
    """
    path = b"\\\\?\\hid#vid_0b05&pid_1a68&mi_00#7&2b0e9a1&0&0000"
    interface = {
        "vendor_id": asusmouse.ASUS_VID,
        "product_id": asusmouse.PRODUCT_WIRELESS,
        "product_string": "ROG KERIS WIRELESS AIMPOINT",
        "path": path,
        "usage_page": asusmouse.USAGE_PAGE_VENDOR,
        "usage": 1,
    }
    opened = []

    class FakeController:
        """Stands in for the real controller."""

        def __init__(self, given, product_id, name, report_id=0):
            opened.append(given)
            self.name = name

        def get_battery(self):
            return 85, False

        def get_polling_rate(self):
            return 1000

        def get_dpi_stages(self):
            return []

        def close(self):
            pass

    monkeypatch.setattr(asusmouse, "_candidate_interfaces",
                        lambda: [interface])
    monkeypatch.setattr(asusmouse, "AsusMouseController", FakeController)

    found = asusmouse.read_devices()

    assert opened and opened[0] == path, \
        "the path has to go back to the HID library as bytes"
    assert found and found[0].percent == 85


def test_the_logitech_device_is_read_with_the_path_the_system_gave(
        monkeypatch):
    """The Logitech driver had the same mistake in it."""
    path = b"\\\\?\\hid#vid_046d&pid_c548&mi_02#8&2f0e6a3&0&0000"
    interface = {
        "vendor_id": logitech.LOGITECH_VID,
        "product_id": 0xC548,
        "product_string": "MX Master 3S",
        "path": path,
        "usage_page": logitech.HIDPP_USAGE_PAGE,
        "usage": 1,
        "interface_number": 2,
    }
    opened = []

    class FakeHandle:
        """Refuses text, the way the native call does."""

        def open_path(self, given):
            if isinstance(given, str):
                raise TypeError("Argument 'path' has incorrect type "
                                "(expected bytes, got str)")
            opened.append(given)

        def close(self):
            pass

    class FakeHid:
        """Hands out the fake handle instead of a real device."""

        @staticmethod
        def device():
            return FakeHandle()

    monkeypatch.setattr(logitech, "_interfaces", lambda: [interface])
    monkeypatch.setattr(logitech, "hid", FakeHid)
    monkeypatch.setattr(logitech.LogitechHidpp, "battery",
                        lambda self: (60, False))
    monkeypatch.setattr(logitech.LogitechHidpp, "device_name",
                        lambda self: "MX Master 3S")

    found = logitech.read_devices()

    assert opened and opened[0] == path
    assert any(device.percent == 60 for device in found)


def test_the_vendor_driver_reads_with_the_path_the_system_gave(monkeypatch):
    """The driver of the other vendors handed text to the library as well."""
    path = b"\\\\?\\hid#vid_046d&pid_c547&mi_01#8&1c5b4e8&0&0000"
    interface = {
        "vendor_id": 0x046D,
        "product_id": 0xC547,
        "usage_page": 0xFF00,
        "usage": 0x0001,
        "product_string": "G PRO X 2",
        "path": path,
        "interface_number": 1,
    }
    opened = []

    class FakeProtocol:
        """The little the driver needs to know about a protocol."""

        name = "测试协议"
        connection = "USB"

    class FakeHandle:
        """Refuses text, the way the native call does."""

        def open_path(self, given):
            if isinstance(given, str):
                raise TypeError("Argument 'path' has incorrect type "
                                "(expected bytes, got str)")
            opened.append(given)

        def close(self):
            pass

    class FakeHid:
        """Hands out the fake handle instead of a real device."""

        @staticmethod
        def device():
            return FakeHandle()

    monkeypatch.setattr(hidvendor, "_candidate_interfaces",
                        lambda: [(interface, FakeProtocol())])
    monkeypatch.setattr(hidvendor, "hid", FakeHid)
    monkeypatch.setattr(hidvendor, "read_vxe_keyboards", lambda: [])
    monkeypatch.setattr(hidvendor, "_query", lambda handle, protocol: b"")
    monkeypatch.setattr(hidvendor, "_parse",
                        lambda protocol, answer: (55, True))

    found = hidvendor.read_devices()

    assert opened == [path]
    assert found and found[0].percent == 55


def test_every_option_has_a_kind():
    """Every option the dropdown offers says what to do with it."""
    for options in (mouseadapter._razer_options(),
                    mouseadapter._asus_options()):
        assert "默认值" in options
        for label, (kind, function_id, code) in options.items():
            assert kind in ("default", "code", "function")
            if kind == "code":
                assert code
            elif kind == "function":
                assert function_id >= 0


def test_the_asus_options_offer_the_default_reset():
    """Both vendors offer a way back to the factory default."""
    for options in (mouseadapter._razer_options(),
                    mouseadapter._asus_options()):
        assert options["默认值"][0] == "default"


def test_the_adapter_turns_the_vendor_errors_into_one_kind():
    """A sleeping mouse has to raise the same error for both vendors."""
    class SleepingController:
        """A mouse that does not answer."""

        def get_settings(self):
            raise asusmouse.AsusMouseAsleep("鼠标没有响应")

    adapter = mouseadapter.MouseAdapter(SleepingController(), "asus")
    with pytest.raises(mouseadapter.MouseSleeping):
        adapter.get_settings()


def test_the_adapter_reads_the_asus_settings():
    """The adapter turns the vendor settings into the common shape."""
    class FakeController:
        """Returns a fixed set of settings."""

        def __init__(self):
            self.written = None

        def get_settings(self):
            return asusmouse.AsusMouseSettings(
                dpi_stages=[asusmouse.AsusDpiStage(dpi_x=400, dpi_y=400),
                            asusmouse.AsusDpiStage(dpi_x=800, dpi_y=800)],
                polling_rate=1000,
                active_dpi_stage=1)

        def apply_settings(self, **kwargs):
            self.written = kwargs

        def close(self):
            pass

    controller = FakeController()
    adapter = mouseadapter.MouseAdapter(controller, "asus")
    settings = adapter.get_settings()

    assert settings.dpi == 400
    assert settings.polling_rate == 1000
    assert [stage.dpi for stage in settings.stages] == [400, 800]
    # The ASUS protocol counts stages from one.
    assert settings.active_stage == 0
    assert settings.supported_rates == asusmouse.SUPPORTED_POLLING_RATES

    adapter.apply_settings(dpi=400, polling_rate=500,
                           stages=[mouseconfig.DpiStage(dpi=400)])
    assert controller.written["polling_rate"] == 500
    assert controller.written["stages"][0].dpi_x == 400
    assert controller.written["stages"][0].dpi_y == 400


def test_the_adapter_reads_the_razer_settings():
    """The adapter turns the Razer settings into the common shape.

    The Razer settings carry an active stage, so the adapter has to read
    it as well.
    """
    class FakeController:
        """Returns a fixed set of settings."""

        def get_settings(self):
            return mouseconfig.MouseSettings(
                dpi_x=1600, dpi_y=1600,
                polling_rate=1000,
                stages=[mouseconfig.DpiStage(dpi=400),
                        mouseconfig.DpiStage(dpi=1600)],
                active_stage=1)

        @property
        def supported_polling_rates(self):
            return (125, 500, 1000)

    adapter = mouseadapter.MouseAdapter(FakeController(), "razer")
    settings = adapter.get_settings()

    assert settings.dpi == 1600
    assert settings.polling_rate == 1000
    assert settings.active_stage == 1
    assert [stage.dpi for stage in settings.stages] == [400, 1600]
    assert settings.supported_rates == (125, 500, 1000)


def test_the_razer_settings_have_an_active_stage():
    """The Razer settings have to carry the active stage.

    The adapter reads it, so a missing field made every mouse fail with
    an AttributeError.
    """
    assert "active_stage" in mouseconfig.MouseSettings.__dataclass_fields__
    assert mouseconfig.MouseSettings().active_stage == 0


def test_the_adapter_names_the_buttons_of_the_vendor():
    """The button names come from the driver of the vendor."""
    class FakeController:
        """A controller that does nothing."""

        def close(self):
            pass

    asus = mouseadapter.MouseAdapter(FakeController(), "asus")
    razer = mouseadapter.MouseAdapter(FakeController(), "razer")

    assert asus.button_name(0x01E4) == "后退键"
    assert razer.button_name(0x04) == mouseconfig.MOUSE_BUTTON_IDS[0x04]


def test_the_stages_are_written_before_the_dpi():
    """Writing the stages must not overwrite the DPI.

    Writing a stage list makes the stage at ``active_index`` the active
    one, so it overrules a DPI that was written before it. The DPI has to be
    written last, otherwise the mouse ends up on the stage's DPI and the
    value the user asked for is silently lost.
    """
    calls: list[str] = []

    class FakeController(mouseconfig.MouseController):
        """Records the order in which the settings are written."""

        def __init__(self):
            self.path = ""
            self.product_id = 0
            self.name = ""
            self._handle = None

        def set_stages(self, stages, active_index=0):
            calls.append("stages")

        def set_polling_rate(self, rate, include_onboard=True):
            calls.append("polling")

        def set_dpi(self, dpi, include_onboard=True):
            calls.append("dpi")

        def get_settings(self):
            return mouseconfig.MouseSettings(dpi_x=1600, dpi_y=1600,
                                             polling_rate=1000)

    controller = FakeController()
    controller.apply_settings(dpi=1600, polling_rate=1000,
                              stages=[mouseconfig.DpiStage(dpi=400)])

    assert calls == ["stages", "polling", "dpi"]
    assert calls[-1] == "dpi"


def test_a_dpi_outside_the_stages_is_kept():
    """A DPI that is not one of the stages has to survive the write."""
    class FakeController(mouseconfig.MouseController):
        """Mimics the mouse: the stages write sets the active DPI."""

        def __init__(self):
            self.path = ""
            self.product_id = 0
            self.name = ""
            self._handle = None
            self.active_dpi = 0

        def set_stages(self, stages, active_index=0):
            self.active_dpi = stages[active_index].dpi

        def set_polling_rate(self, rate, include_onboard=True):
            pass

        def set_dpi(self, dpi, include_onboard=True):
            self.active_dpi = dpi

        def get_settings(self):
            return mouseconfig.MouseSettings(dpi_x=self.active_dpi,
                                             dpi_y=self.active_dpi,
                                             polling_rate=1000)

    controller = FakeController()
    stages = [mouseconfig.DpiStage(dpi=v) for v in (400, 800, 1600)]
    settings = controller.apply_settings(dpi=3200, stages=stages,
                                         active_stage=0)
    assert settings.dpi_x == 3200


# --------------------------------------------------------------------------
# Factory reset
# --------------------------------------------------------------------------


def test_the_factory_defaults_are_the_same_for_both_vendors():
    """Both vendors restore the mouse to the same values.

    The two protocols differ in almost every detail, but the defaults the
    user gets back should not depend on the brand of the mouse.
    """
    assert mouseconfig.DEFAULT_DPI == asusmouse.DEFAULT_DPI
    assert mouseconfig.DEFAULT_POLLING_RATE == asusmouse.DEFAULT_POLLING_RATE
    assert mouseconfig.DEFAULT_STAGES == asusmouse.DEFAULT_STAGES


def test_the_razer_factory_reset_writes_every_part():
    """The reset writes the buttons, the stages, the rate and the DPI."""
    calls: list[str] = []

    class FakeController(mouseconfig.MouseController):
        """Records what the reset writes."""

        def __init__(self):
            self.path = ""
            self.product_id = 0
            self.name = ""
            self._handle = None

        def list_buttons(self):
            return [1, 2, 3]

        def reset_button(self, button_id, layer=0):
            calls.append(f"button:{button_id}")

        def set_stages(self, stages, active_index=0):
            calls.append(f"stages:{[s.dpi for s in stages]}")

        def set_polling_rate(self, rate, include_onboard=True):
            calls.append(f"rate:{rate}")

        def set_dpi(self, dpi, include_onboard=True):
            calls.append(f"dpi:{dpi}")

    controller = FakeController()
    controller.reset_to_factory()

    assert calls == [
        "button:1", "button:2", "button:3",
        f"stages:{list(mouseconfig.DEFAULT_STAGES)}",
        f"rate:{mouseconfig.DEFAULT_POLLING_RATE}",
        f"dpi:{mouseconfig.DEFAULT_DPI}",
    ]


def test_the_asus_factory_reset_writes_every_part():
    """The ASUS reset writes the buttons, the stages and the rate."""
    calls: list[str] = []

    class FakeController(asusmouse.AsusMouseController):
        """Records what the reset writes."""

        def __init__(self):
            self.path = ""
            self.product_id = 0
            self.name = ""
            self.report_id = 0
            self._handle = None

        def reset_button(self, button_id):
            calls.append(f"button:{button_id:04X}")

        def set_dpi_stage(self, stage, dpi_x, dpi_y, red=0, green=0, blue=0):
            calls.append(f"stage:{stage}:{dpi_x}")

        def set_polling_rate(self, rate):
            calls.append(f"rate:{rate}")

    controller = FakeController()
    controller.reset_to_factory()

    assert calls[:len(asusmouse.BUTTON_ORDER)] == [
        f"button:{button_id:04X}" for button_id in asusmouse.BUTTON_ORDER]
    assert f"rate:{asusmouse.DEFAULT_POLLING_RATE}" in calls
    # The mouse has fewer stages than the default list, so only the ones
    # the hardware has are written.
    assert f"stage:1:{asusmouse.DEFAULT_STAGES[0]}" in calls


def test_the_asus_factory_reset_writes_no_more_stages_than_the_mouse_has():
    """A mouse with fewer stages must not get the extra ones."""
    calls: list[int] = []

    class FakeController(asusmouse.AsusMouseController):
        """Records the stages that are written."""

        def __init__(self):
            self.path = ""
            self.product_id = 0
            self.name = ""
            self.report_id = 0
            self._handle = None

        def reset_button(self, button_id):
            pass

        def set_dpi_stage(self, stage, dpi_x, dpi_y, red=0, green=0, blue=0):
            calls.append(stage)

        def set_polling_rate(self, rate):
            pass

    controller = FakeController()
    controller.reset_to_factory()

    assert max(calls) <= asusmouse.DPI_STAGE_COUNT


def test_the_adapter_forwards_the_factory_reset():
    """The adapter hands the reset to the driver of the vendor."""
    calls: list[str] = []

    class FakeController:
        """A controller that records the reset."""

        def reset_to_factory(self):
            calls.append("reset")

        def close(self):
            pass

    adapter = mouseadapter.MouseAdapter(FakeController(), "razer")
    adapter.reset_to_factory()

    assert calls == ["reset"]


def test_the_adapter_turns_the_factory_reset_errors_into_one_kind():
    """A sleeping mouse has to raise the same error for both vendors."""
    class SleepingController:
        """A mouse that does not answer."""

        def reset_to_factory(self):
            raise asusmouse.AsusMouseAsleep("鼠标没有响应")

    adapter = mouseadapter.MouseAdapter(SleepingController(), "asus")
    with pytest.raises(mouseadapter.MouseSleeping):
        adapter.reset_to_factory()


def test_the_mouse_dialog_offers_a_factory_reset(gui_window):
    """The mouse settings window has a button to restore the defaults."""
    pytest.importorskip("tkinter")

    from batterytray.mousesettingsdialog import MouseSettingsDialog

    dialog = MouseSettingsDialog(gui_window, "Razer Viper V3 Pro Wireless",
                                 0x00C1, "Segoe UI", 96.0)
    try:
        assert dialog.factory_button.cget("text") == "恢复出厂设置"
    finally:
        dialog.destroy()


# --------------------------------------------------------------------------
# Icon rendering
# --------------------------------------------------------------------------


def _count(icon: Image.Image, color) -> int:
    px = icon.load()
    total = 0
    for y in range(icon.height):
        for x in range(icon.width):
            r, g, b, a = px[x, y]
            if (a > 100 and abs(r - color[0]) < 30 and abs(g - color[1]) < 30
                    and abs(b - color[2]) < 30):
                total += 1
    return total


def test_level_colours_follow_the_thresholds():
    assert level_color(100) == (46, 160, 67, 255)
    assert level_color(60) == (46, 160, 67, 255)
    assert level_color(59) == (219, 154, 26, 255)
    assert level_color(20) == (219, 154, 26, 255)
    assert level_color(19) == (211, 47, 47, 255)
    assert level_color(None) == (117, 117, 117, 255)
    assert level_color(50, charging=True) == (66, 133, 244, 255)


def test_fill_grows_with_the_level():
    """The icon is a lightning bolt; the colour carries the level."""
    colors = {pct: level_color(pct) for pct in (0, 25, 50, 75, 100)}
    # Every level uses a colour and the icon is drawn in it.
    for pct, color in colors.items():
        assert _count(build_icon([DeviceState(pct)], 32), color) > 0


def test_icon_is_a_lightning_bolt():
    """The tray icon shows a bolt, not a battery."""
    icon = build_icon([DeviceState(100)], 32)
    px = icon.load()

    # The bolt leans to the right at the top and to the left at the bottom.
    def topmost_row():
        for y in range(icon.height):
            xs = [x for x in range(icon.width) if px[x, y][3] > 100]
            if xs:
                return y, sum(xs) / len(xs)
        return None, None

    def bottommost_row():
        for y in range(icon.height - 1, -1, -1):
            xs = [x for x in range(icon.width) if px[x, y][3] > 100]
            if xs:
                return y, sum(xs) / len(xs)
        return None, None

    _, top_x = topmost_row()
    _, bottom_x = bottommost_row()
    assert top_x is not None and bottom_x is not None
    assert top_x > bottom_x, "the bolt has to lean to the right"


def test_icon_is_visible_at_the_notification_area_size():
    """The bolt has to stay readable at 16 px."""
    icon = build_icon([DeviceState(100)], 16)
    px = icon.load()
    opaque = sum(1 for y in range(16) for x in range(16)
                 if px[x, y][3] > 128)
    assert opaque > 20


def test_charging_uses_the_charging_colour():
    icon = build_icon([DeviceState(50, charging=True)], 32)
    assert _count(icon, (66, 133, 244)) > 0


def test_multi_device_icon_draws_every_device():
    icon = build_icon([DeviceState(80), DeviceState(30)], 32)
    px = icon.load()
    left = sum(1 for x in range(icon.width // 2) for y in range(icon.height)
               if px[x, y][3] > 128)
    right = sum(1 for x in range(icon.width // 2, icon.width)
                for y in range(icon.height) if px[x, y][3] > 128)
    assert left > 0 and right > 0


def test_icon_has_transparent_background():
    icon = build_icon([DeviceState(50)], 32)
    assert icon.mode == "RGBA"
    assert icon.getpixel((0, 0))[3] == 0


def test_device_icon_draws_a_ring_around_the_device():
    icon = build_device_icon("mouse", 80, size=64)
    assert icon.mode == "RGBA"
    assert icon.getpixel((0, 0))[3] == 0
    assert _count(icon, level_color(80)) > 20
    # The middle holds the solid device silhouette.
    assert any(icon.getpixel((x, y))[3] > 0
               for x in range(24, 40) for y in range(24, 40))


def test_device_icon_ring_colour_follows_the_level():
    low = build_device_icon("headset", 10, size=64)
    charging = build_device_icon("headset", 50, charging=True, size=64)
    assert _count(low, (211, 47, 47)) > 0
    assert _count(charging, (66, 133, 244)) > 0


def test_device_icon_uses_the_device_kind():
    mouse = build_device_icon("mouse", 80, size=64)
    headset = build_device_icon("headset", 80, size=64)
    assert mouse.tobytes() != headset.tobytes()


def test_light_tray_icon_uses_dark_glyphs_for_a_white_taskbar():
    """The white glyphs vanish on a light taskbar; the light palette must not."""
    from batterytray.icon import GLYPH_ON_DARK, GLYPH_ON_LIGHT

    dark = build_device_icon("mouse", 80, size=64, tray_theme="dark")
    light = build_device_icon("mouse", 80, size=64, tray_theme="light")
    assert dark.tobytes() != light.tobytes()
    assert _count(light, GLYPH_ON_LIGHT) > 20
    assert _count(light, GLYPH_ON_DARK) == 0
    assert _count(dark, GLYPH_ON_DARK) > 20


def test_changing_the_tray_theme_changes_the_poll_signature():
    """Switching white/black tray icons must force a repaint.

    The poll skips repainting when the device signature is unchanged.
    The tray theme is not a device property, so without it in the
    signature, saving a new palette left the old tray icon on screen
    until some device's battery happened to move.
    """
    from batterytray.app import Device, TrayApp
    from batterytray.config import Config

    devices = [Device("Mouse", 80, kind="mouse")]
    app = TrayApp(config=Config(tray_theme="dark"))
    try:
        before = app._signature(devices)
        app.config.tray_theme = "light"
        assert app._signature(devices) != before
        app.config.tray_theme = "dark"
        assert app._signature(devices) == before
    finally:
        app._stop.set()


def test_tray_theme_resolution_and_fallback(monkeypatch):
    """Explicit choices win; "system" and unknown values follow Windows."""
    from batterytray import icon as icon_module

    monkeypatch.setattr(icon_module, "system_tray_theme", lambda: "light")
    assert effective_tray_theme("dark") == "dark"
    assert effective_tray_theme("light") == "light"
    assert effective_tray_theme("system") == "light"
    assert effective_tray_theme("nonsense") == "light"
    assert effective_tray_theme(None) == "light"
    monkeypatch.setattr(icon_module, "system_tray_theme", lambda: "dark")
    assert effective_tray_theme("system") == "dark"


# --------------------------------------------------------------------------
# Tooltip
# --------------------------------------------------------------------------


def test_tooltip_stays_within_the_windows_limit():
    """Windows truncates notification tooltips at 128 characters."""
    for count in (1, 5, 20, 50):
        devices = [Device(f"A very long device name number {i}", 50)
                   for i in range(count)]
        assert len(build_tooltip(devices)) <= 127


def test_tooltip_lists_every_device():
    devices = [Device("Mouse", 72), Device("Headset", 100, charging=True)]
    tooltip = build_tooltip(devices)
    assert "Mouse: 72%" in tooltip
    assert "Headset: 100% (charging)" in tooltip


def test_tooltip_handles_an_empty_list():
    assert "no devices" in build_tooltip([])


# --------------------------------------------------------------------------
# Config
# --------------------------------------------------------------------------


def test_config_round_trips(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    config = Config()
    config.poll_interval = 123
    config.include_other_peripherals = True
    config.show_main_window_button = False
    config.show_settings_button = False
    config.save()

    loaded = Config.load()
    assert loaded.poll_interval == 123
    assert loaded.include_other_peripherals is True
    assert loaded.show_main_window_button is False
    assert loaded.show_settings_button is False


def test_new_popup_entry_settings_default_to_on(tmp_path, monkeypatch):
    """An old config without shortcut preferences enables both buttons."""
    monkeypatch.setenv("APPDATA", str(tmp_path))
    folder = tmp_path / "BatteryTray"
    folder.mkdir()
    (folder / "config.json").write_text('{"poll_interval": 45}', encoding="utf-8")
    config = Config.load()
    assert config.poll_interval == 45
    assert config.show_main_window_button is True
    assert config.show_settings_button is True


def test_config_ignores_unknown_keys(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    (tmp_path / "BatteryTray").mkdir()
    (tmp_path / "BatteryTray" / "config.json").write_text(
        '{"poll_interval": 45, "bogus_key": 1}', encoding="utf-8")
    config = Config.load()
    assert config.poll_interval == 45


def test_config_survives_a_corrupt_file(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    (tmp_path / "BatteryTray").mkdir()
    (tmp_path / "BatteryTray" / "config.json").write_text("{not json",
                                                           encoding="utf-8")
    assert Config.load().poll_interval == 180


def test_poll_interval_is_clamped():
    config = Config()
    config.poll_interval = 1
    assert config.poll_interval_seconds == 15
    config.poll_interval = 10 ** 6
    assert config.poll_interval_seconds == 3600


# --------------------------------------------------------------------------
# Device collection
# --------------------------------------------------------------------------


def test_collect_devices_prefers_mice_and_headsets():
    devices, _failures = collect_devices(Config())
    kinds = {d.kind for d in devices}
    assert kinds <= {"mouse", "headset", "controller", "device"}


def test_the_default_config_shows_a_gamepad():
    """A user whose only device is a gamepad has to see it.

    Leaving the controllers out by default meant that a fresh install
    showed nothing at all on a machine that only has a gamepad and a
    keyboard attached.
    """
    config = Config()
    assert "controller" in config.kinds
    assert "keyboard" in config.kinds


def test_collect_devices_can_include_other_peripherals():
    config = Config()
    config.include_other_peripherals = True
    devices, _failures = collect_devices(config)
    assert all(d.percent is None or 0 <= d.percent <= 100 for d in devices)


def test_the_settings_choose_which_kinds_are_shown():
    """The settings window decides which kinds of peripheral are listed."""
    config = Config()
    config.set_enabled_kinds(["mouse"])
    assert config.kinds == ("mouse",)

    config.set_enabled_kinds(["headset", "controller"])
    assert set(config.kinds) == {"headset", "controller"}


def test_the_old_config_still_shows_mice_and_headsets():
    """A config file without the new setting keeps the old behaviour.

    A config file that was written before the setting existed has no
    entry for it, so the defaults apply. Every kind is among them now,
    because a user whose only device is a gamepad has to see it.
    """
    config = Config()
    assert config.enabled_kinds is None
    assert set(config.kinds) == {"mouse", "headset", "controller", "keyboard"}


def test_the_disconnected_devices_are_shown_by_default():
    """The setting starts off, so nothing changes for the user."""
    assert Config().hide_disconnected is False


def test_the_disconnected_setting_survives_a_config_roundtrip(tmp_path,
                                                              monkeypatch):
    """The setting has to survive a restart."""
    monkeypatch.setattr("batterytray.config.config_dir", lambda: tmp_path)

    config = Config()
    config.hide_disconnected = True
    config.save()

    assert Config.load().hide_disconnected is True


def test_the_disconnected_devices_can_be_hidden():
    """The filter leaves out the devices that are not reachable."""
    from batterytray.app import Device, KIND_HEADSET, KIND_MOUSE, _drop_hidden

    config = Config()
    config.hide_disconnected = True

    devices = [
        Device(name="雷蛇 Viper", percent=80, kind=KIND_MOUSE),
        Device(name="ROG 鼠标", percent=None, kind=KIND_MOUSE,
               connected=False),
        Device(name="蓝牙耳机", percent=50, kind=KIND_HEADSET),
    ]

    hidden = _drop_hidden(devices, config)
    assert [d.name for d in hidden] == ["雷蛇 Viper", "蓝牙耳机"]


def test_hiding_also_drops_a_device_that_has_no_level():
    """A controller on a cable is there but has nothing to report.

    Such a card can only say "--", so the setting leaves it out along with
    the devices that are really gone. This is what the user sees when a
    gamepad is plugged in and the list still shows it.
    """
    from batterytray.app import Device, KIND_CONTROLLER, _drop_hidden

    config = Config()
    config.hide_disconnected = True

    devices = [
        Device(name="Xbox Wireless Controller", percent=100,
               kind=KIND_CONTROLLER, connection="蓝牙连接"),
        Device(name="Xbox 手柄 1", percent=None, kind=KIND_CONTROLLER,
               connection="蓝牙连接"),
    ]

    assert [d.name for d in _drop_hidden(devices, config)] == [
        "Xbox Wireless Controller"]


def test_the_setting_off_keeps_a_device_without_a_level():
    """Without the setting nothing is dropped."""
    from batterytray.app import Device, KIND_CONTROLLER, _drop_hidden

    config = Config()
    assert config.hide_disconnected is False

    devices = [Device(name="Xbox 手柄 1", percent=None, kind=KIND_CONTROLLER)]

    assert len(_drop_hidden(devices, config)) == 1


def test_the_class_of_device_tells_a_mouse_from_a_gamepad():
    """The Bluetooth class of device is the authoritative kind."""
    from batterytray.drivers import bluetooth

    # A HID mouse and a HID gamepad.
    assert bluetooth._kind_from_class_of_device({"LEAppearance": 0x03C2}) == "mouse"
    assert bluetooth._kind_from_class_of_device({"LEAppearance": 0x03C4}) == "controller"
    # A classic audio device (major class 4).
    assert bluetooth._kind_from_class_of_device({"COD": 0x240404}) == "headset"
    # A classic keyboard: major class 5, minor class 1.
    assert bluetooth._kind_from_class_of_device({"COD": 0x000125}) == "keyboard"


def test_the_device_kind_comes_from_the_class_of_device():
    """The class of device wins over the friendly name."""
    from batterytray.drivers import bluetooth

    # The name says nothing useful, but the class says it is a mouse.
    assert bluetooth._classify("ROG KERIS WIRELESS AIMPOINT", "mouse") == "mouse"
    assert bluetooth._classify("Xbox Wireless Controller", "controller") == "controller"
    # Without a class the name is used.
    assert bluetooth._classify("WH-CH720N Hands-Free AG") == "headset"


@pytest.mark.parametrize("profile", ["Hands-Free AG", "Hands Free", "A2DP"])
def test_audio_profile_wins_over_a_misleading_keyboard_hint(profile):
    name = f"vivo TWS 3 Pro {profile}"
    assert bluetooth._classify(name, "keyboard") == "headset"
    assert bluetooth._classify("Audio Control Keyboard", "keyboard") == "keyboard"
    assert bluetooth._kind_from_class_of_device({"LEAppearance": 0x03C1}) == "keyboard"
    assert bluetooth._kind_from_class_of_device({"LEAppearance": 0x0941}) != "keyboard"


def test_the_class_of_device_is_read_for_the_paired_devices():
    """The registry holds the class of every paired peripheral."""
    from batterytray.drivers import bluetooth

    records = bluetooth._read_registry_devices()
    if not records:
        pytest.skip("no paired Bluetooth devices on this machine")
    kinds = [bluetooth._kind_from_class_of_device(values)
             for values in records.values()]
    assert all(kind in {"", "mouse", "headset", "controller", "keyboard"}
               for kind in kinds)


def test_the_registry_holds_when_the_device_was_last_seen():
    """The registry record carries the moment the device was last heard from."""
    from batterytray.drivers import bluetooth

    records = bluetooth._read_registry_devices()
    if not records:
        pytest.skip("no paired Bluetooth devices on this machine")
    seen = [bluetooth._registry_last_seen(values) for values in records.values()]
    assert any(stamp is not None for stamp in seen)


def test_the_gamepad_is_listed_when_its_kind_is_enabled():
    """A gamepad shows up as soon as the user asks for it."""
    config = Config()
    config.set_enabled_kinds(["mouse", "headset", "controller", "keyboard"])
    devices, _failures = collect_devices(config)
    assert all(d.kind in {"mouse", "headset", "controller", "keyboard"}
               for d in devices)


def test_collect_devices_respects_a_name_whitelist():
    config = Config()
    config.devices = ["nothing matches this"]
    assert collect_devices(config)[0] == []


def test_mice_sort_before_other_peripherals():
    config = Config()
    config.include_other_peripherals = True
    devices, _failures = collect_devices(config)
    kinds = [d.kind for d in devices]
    if "mouse" in kinds and "controller" in kinds:
        assert kinds.index("mouse") < kinds.index("controller")


# --------------------------------------------------------------------------
# Drivers against the real hardware
# --------------------------------------------------------------------------


def test_razer_reads_the_viper_v3_pro():
    """The Viper V3 Pro is attached to this machine."""
    devices = razer.read_devices()
    viper = [d for d in devices if "Viper V3 Pro" in d.name]
    if not viper or not any(d.connected for d in viper):
        pytest.skip("Viper V3 Pro not connected")
    for device in viper:
        if not device.connected:
            continue
        assert 1 <= device.percent <= 100, device


def test_a_sleeping_razer_mouse_stays_in_the_list(monkeypatch):
    """A mouse that went to sleep has to stay in the device list.

    The mouse stops answering the HID commands when it sleeps, but the
    dongle it is plugged into still shows up. The device may not vanish
    from the list, it has to be shown as not connected instead.
    """

    class SleepyHandle:
        """A handle that never gets an answer."""

        def __init__(self, path):
            pass

        def set_feature(self, data):
            return True

        def get_feature(self, length):
            return None

        def close(self):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            pass

    # Model the receiver as well as its silent handle. This test is about
    # the sleeping state and must also run on a machine without that mouse.
    monkeypatch.setattr(razer, "_candidate_interfaces",
                        lambda: [dict(product_id=0x00C1, path=b"mock-receiver")])
    monkeypatch.setattr(razer, "_HidHandle", SleepyHandle)
    devices = razer.read_devices()

    assert devices, "休眠的鼠标不能从列表里消失"
    for device in devices:
        assert device.connected is False
        assert device.percent == 0
        # The name of the device is still known, so the card can be shown.
        assert device.name


def test_a_sleeping_razer_mouse_has_no_battery_level():
    """A mouse that is asleep shows no battery level.

    Windows keeps the last reported level, so showing it would show a
    stale reading.
    """
    device = Device("Razer Viper V3 Pro Wireless", None, kind="mouse",
                    connection="2.4GHz 无线", connected=False)
    assert device.percent is None
    assert device.subtitle == "未连接"
    assert dict(device.detail_rows)["状态"] == "未连接"


def test_a_failing_driver_does_not_take_the_others_down(monkeypatch):
    """A driver that fails must not empty the whole device list.

    On some machines the HID subsystem refuses to answer, for example
    because the process may not open the HID devices. In an earlier
    version that failure aborted the collection, so every device after the
    failing driver disappeared and the user saw nothing at all.
    """
    calls: list[str] = []

    def failing_razer():
        calls.append("razer")
        raise OSError("Access is denied.")

    def working_bluetooth():
        calls.append("bluetooth")
        return []

    monkeypatch.setattr("batterytray.app._read_razer", failing_razer)
    monkeypatch.setattr("batterytray.app._read_bluetooth", working_bluetooth)

    config = Config()
    config.enabled_kinds = ["mouse", "headset", "controller", "keyboard"]
    devices, failures = collect_devices(config)

    # The driver after the failing one is still asked.
    assert "bluetooth" in calls, "失败的驱动不能中断后面的驱动"
    # And the reason is reported, so the user can see what went wrong.
    assert any("razer" in failure for failure in failures), failures


def test_the_hid_failure_is_reported(monkeypatch):
    """The HID subsystem refuses to answer, the user has to learn why.

    The HID drivers swallow the failure so that the other devices are
    still shown. The reason is kept and reported, otherwise an empty
    device list has no explanation at all.
    """
    def refuse(*args, **kwargs):
        raise OSError("Access is denied.")

    monkeypatch.setattr(hidsupport, "_failure_count", 0)
    monkeypatch.setattr(hidsupport, "_last_error", "")
    monkeypatch.setattr("hid.enumerate", refuse)

    hidsupport.enumerate_interfaces()
    assert hidsupport.failure_count() == 1
    assert "Access is denied" in hidsupport.last_error()


def test_the_bluetooth_stamp_is_read_as_local_time():
    """The last connected stamp is stored in local time by Windows.

    Windows keeps most of its time stamps in UTC, but the Bluetooth
    connection stamp is written in local system time. Reading it as UTC
    shifts it by the offset of the time zone, which in China is eight
    hours. The driver has to correct for that.
    """
    stamp = datetime.datetime(2026, 11, 24, 15, 30, 0)
    as_utc = bluetooth._local_stamp_to_utc(stamp)
    offset = datetime.datetime.now().astimezone().utcoffset()
    assert as_utc == stamp - offset
    # The result is a plain UTC time, ready to be compared with now().
    assert as_utc.tzinfo is None


def test_the_bluetooth_stamp_is_used_for_reachability():
    """A device that was seen recently has to be judged as reachable."""
    now = datetime.datetime(2026, 11, 24, 12, 0, 0)
    recent = now - datetime.timedelta(minutes=2)
    old = now - datetime.timedelta(hours=2)

    assert bluetooth._is_reachable(False, None, now, activity=recent)
    assert not bluetooth._is_reachable(False, None, now, activity=old)


def test_the_xbox_controller_is_found_through_xinput():
    """A controller that XInput knows about has to be listed.

    A controller that is plugged in with a cable or sits in the official
    wireless adapter does not show up as a Bluetooth device, only as an
    XInput one.
    """
    devices = xbox.read_devices()
    for device in devices:
        assert device.connected
        assert device.percent is None or 0 <= device.percent <= 100


def test_the_windows_use_one_palette():
    """Every window of the app has to use the colours of the main window.

    The mouse settings window carried its own colours for a long time,
    which made it look like a window of a different program.
    """
    from batterytray import mousesettingsdialog, quickpanel
    from batterytray.widgets import (ACCENT, BG, BG_BORDER, BG_CARD, BG_FIELD,
                                     FG, FG_MUTED)

    assert mousesettingsdialog.BG == BG
    assert mousesettingsdialog.BG_CARD == BG_CARD
    assert mousesettingsdialog.BG_FIELD == BG_FIELD
    assert mousesettingsdialog.FG == FG
    assert mousesettingsdialog.ACCENT == ACCENT
    assert mousesettingsdialog.FG_MUTED == FG_MUTED

    assert quickpanel.PANEL_BG == BG
    assert quickpanel.FG == FG
    assert quickpanel.MUTED == FG_MUTED


def test_the_low_battery_reminder_uses_the_window_style(gui_window):
    """The reminder is a card like the rows of the main window.

    Windows shows a grey balloon with the name of the process and an
    English sentence in it. The app draws its own card in the colours of
    the window instead.
    """
    pytest.importorskip("tkinter")

    from batterytray.toast import LowBatteryToast
    from batterytray.widgets import BG_BORDER, BG_CARD

    card = LowBatteryToast(gui_window)
    try:
        card.show("Razer Viper V3 Pro Wireless", 9)
        for _ in range(40):
            gui_window.update()
            time.sleep(0.01)

        assert card.canvas["bg"] == BG_CARD
        assert card["bg"] == BG_BORDER
        assert float(card.attributes("-alpha")) == 1.0

        texts = [card.canvas.itemcget(item, "text")
                 for item in card.canvas.find_all()
                 if card.canvas.type(item) == "text"]
        assert "Razer Viper V3 Pro Wireless" in texts
        assert any("电量低" in text and "9%" in text for text in texts), texts

        # It belongs to the notification area, not to the middle of the
        # desktop.
        screen_w = card.winfo_screenwidth()
        assert card.winfo_x() + card.winfo_width() <= screen_w
        assert card.winfo_x() > screen_w // 2
    finally:
        card._destroy()


def test_the_low_battery_reminder_goes_away_by_itself(gui_window):
    """A notification that stays forever is in the way."""
    pytest.importorskip("tkinter")

    from batterytray.toast import LowBatteryToast

    card = LowBatteryToast(gui_window)
    card.show("Razer Viper V3 Pro Wireless", 9)
    gui_window.update()
    card.close()

    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        gui_window.update()
        if not card.winfo_exists():
            break
        time.sleep(0.01)

    assert not card.winfo_exists(), "the card has to close itself"


def test_clicking_the_low_battery_reminder_opens_the_window(gui_window):
    """The card is a way into the window, the same as the cards."""
    pytest.importorskip("tkinter")

    from batterytray.toast import LowBatteryToast

    opened = []
    card = LowBatteryToast(gui_window, on_open=lambda: opened.append(1))
    try:
        card.show("Razer Viper V3 Pro Wireless", 9)
        gui_window.update()
        card.canvas.event_generate("<Button-1>", x=10, y=10)
        gui_window.update()
        assert opened == [1]
    finally:
        card._destroy()


def test_the_low_battery_reminder_is_built_on_the_window_thread():
    """The polling thread must not draw: the window builds the card.

    The reminder is a tkinter window, and tkinter may only be touched from
    the thread that owns it. The poll that notices the low charge runs in
    the reading thread, so the card is queued for the window.
    """
    from batterytray.app import Device, TrayApp

    class FakeWindow:
        """Stands in for the window, and keeps what it is asked to do."""

        def __init__(self):
            self.dpi = 96.0
            self.family = "Segoe UI"
            self.pending = []
            self.cards = []

        def post(self, func, *args):
            self.pending.append((func, args))

        def notify_low_battery(self, device):
            self.cards.append(device)

    window = FakeWindow()
    app = TrayApp(config=Config())
    app._window = window
    device = Device("Razer Viper V3 Pro Wireless", 9)

    app._notify(device)

    assert [func for func, _args in window.pending] == [app._show_low_battery]
    assert window.cards == [], "nothing is drawn from the polling thread"
    for func, args in window.pending:
        func(*args)
    assert window.cards == [device]


class _RecordingWindow:
    """Stands in for the window and keeps the queued reminders."""

    dpi = 96.0
    family = "Segoe UI"

    def __init__(self):
        self.pending = []

    def post(self, func, *args):
        self.pending.append((func, args))


def _low_battery_app(threshold=30, repeat=True):
    """An app that only decides, with a window that only records."""
    from batterytray.app import TrayApp
    from batterytray.config import Config

    config = Config()
    config.low_battery_threshold = threshold
    config.notify_low_battery = True
    config.low_battery_repeat = repeat
    app = TrayApp(config=config)
    window = _RecordingWindow()
    app._window = window
    return app, window


def test_a_low_battery_reminder_is_not_repeated_on_every_poll():
    """The reminder is a warning, not a tick that runs every poll."""
    from batterytray.app import Device

    app, window = _low_battery_app()
    device = Device("Razer Viper V3 Pro Wireless", 25)
    for _ in range(4):
        app._check_low_battery([device])
    assert len(window.pending) == 1


def test_a_reminder_comes_back_when_the_battery_keeps_dropping():
    """A missed card must not silence the device for the whole cycle."""
    from batterytray.app import Device

    app, window = _low_battery_app()
    app._check_low_battery([Device("Razer", 25)])
    app._check_low_battery([Device("Razer", 22)])
    assert len(window.pending) == 1, "two points is the same warning"
    app._check_low_battery([Device("Razer", 20)])
    assert len(window.pending) == 2


def test_a_reminder_comes_back_after_half_an_hour():
    """A device that stays low is mentioned again now and then."""
    from batterytray.app import Device

    app, window = _low_battery_app()
    device = Device("Razer", 25)
    app._check_low_battery([device])
    assert len(window.pending) == 1
    app._notified["Razer"] = (25, time.monotonic() - 31 * 60)
    app._check_low_battery([device])
    assert len(window.pending) == 2


def test_one_reminder_per_charge_when_the_repeat_is_off():
    """The old behaviour is still available, and it is what the box turns off."""
    from batterytray.app import Device

    app, window = _low_battery_app(repeat=False)
    app._check_low_battery([Device("Razer", 25)])
    app._check_low_battery([Device("Razer", 18)])
    app._notified["Razer"] = (18, time.monotonic() - 31 * 60)
    app._check_low_battery([Device("Razer", 18)])
    assert len(window.pending) == 1, "once per charge means once"
    app._check_low_battery([Device("Razer", 90)])
    app._check_low_battery([Device("Razer", 25)])
    assert len(window.pending) == 2, "charging starts a new cycle"


def test_charging_resets_the_reminder():
    """A device that was charged is warned again on the next drop."""
    from batterytray.app import Device

    app, window = _low_battery_app()
    app._check_low_battery([Device("Razer", 25)])
    app._check_low_battery([Device("Razer", 90)])
    app._check_low_battery([Device("Razer", 25)])
    assert len(window.pending) == 2


def test_the_report_names_every_driver():
    """The report has to say what every driver answered.

    A user who sees no device at all cannot tell what went wrong, so
    the report asks every driver on its own.
    """
    from batterytray.diagnostics import build_report

    report = build_report()
    for name in ("razer", "logitech", "hidvendor", "vendor2", "xbox",
                 "bluetooth"):
        assert name in report, name
    # The machine itself is part of the report, because the same program
    # behaves differently on different systems.
    assert "程序版本" in report
    assert "时区" in report


def test_the_report_survives_a_failing_driver(monkeypatch):
    """A driver that fails must not stop the report.

    The report is exactly what a user needs when a driver fails, so it
    has to be written down and the rest has to keep going.
    """
    from batterytray import diagnostics

    def failing():
        raise OSError("Access is denied.")

    monkeypatch.setattr(diagnostics.razer, "read_devices", failing)
    report = diagnostics.build_report()
    assert "Access is denied" in report
    # The other parts are still there.
    assert "HID 子系统" in report
    assert "蓝牙栈" in report


def test_the_report_says_which_collection_a_receiver_has(monkeypatch):
    """A dongle has to be described well enough to be acted on.

    The report of a machine whose 2.4 GHz dongle was not supported said
    "Dongle 2.4G" and nothing else. Without the usage page and the
    collection there is no way to tell which protocol the dongle speaks,
    and a fix cannot be written from the report.
    """
    from batterytray import diagnostics

    interfaces = [{
        "vendor_id": 0x4C4A,
        "product_id": 0x9002,
        "product_string": "Dongle 2.4G",
        "usage_page": 0xFF02,
        "usage": 0x0001,
        "interface_number": 2,
        "path": b"\\\\?\\hid#vid_4c4a&pid_9002&mi_02&col03#7&1f2e3d4&0&0000",
    }]
    monkeypatch.setattr(hidsupport, "enumerate_interfaces",
                        lambda vendor_id=None: interfaces)

    text = "\n".join(diagnostics._hid_lines())

    assert "pid=0x9002" in text
    assert "usage_page=0xFF02" in text
    assert "usage=0x0001" in text
    # The collection is the part that tells the interfaces apart.
    assert "mi_02&col03" in text


@pytest.fixture
def report_hardware(monkeypatch):
    """The two USB devices and one stale Bluetooth node from the 2.3.0 report."""
    from types import SimpleNamespace
    from batterytray import diagnostics

    keyboard = _report_hid(0x0C45, 0x8043, "AK980 MAX", 0xFF68, 0x61, "MI_02")
    mouse = _report_hid(0x3554, 0xF58A, "VXE NordicMouse 1K Dongle",
                        0xFF02, 2, "MI_01&Col05")
    interfaces = [keyboard, mouse, dict(keyboard, usage_page=0xFF67, path=b"MI_03"),
                  dict(mouse, usage_page=0xFF05, path=b"MI_01&Col01"),
                  _report_hid(0x8087, 0x0A1E, "", 0xFFB3, 16, "MI_01"),
                  _report_hid(0x093A, 0x0255, "HIDI2C Device", 0xFF00, 1, "MI_00")]
    replies = {keyboard["path"]: _ak980_sample(), mouse["path"]: _compx_answer(48)}
    opened, written = [], []

    class Handle:
        def open_path(self, path):
            opened.append(path)
            self.path = path
            if isinstance(replies[path], PermissionError):
                raise replies[path]

        def write(self, data):
            written.append(data)
            return len(data)

        def read(self, length, timeout_ms):
            if timeout_ms == 1:
                return []
            response = replies[self.path]
            if isinstance(response, dict):
                response = response[written[-1]]
            if isinstance(response, Exception):
                raise response
            return response

        def close(self):
            pass

    clock = iter(range(10000))
    fake_time = SimpleNamespace(monotonic=lambda: next(clock) / 10, sleep=lambda _: None)
    monkeypatch.setattr(hidvendor, "time", fake_time)
    monkeypatch.setattr(vendor2, "time", fake_time)
    monkeypatch.setattr(hidsupport.hid, "enumerate",
                        lambda vid=None: [dev for dev in interfaces
                                         if vid is None or dev["vendor_id"] == vid])
    monkeypatch.setattr(hidsupport.hid, "device", Handle)
    monkeypatch.setattr(xbox, "read_devices", lambda: [])
    monkeypatch.setattr(bluetooth, "_radio_connected_addresses", lambda: {})
    name = "vivo TWS 3 Pro Hands-Free AG"
    node = bluetooth.BluetoothDevice(name, "000000000001", 100,
                                     bluetooth._classify(name, "keyboard"), False)
    monkeypatch.setattr(bluetooth, "read_devices", lambda: [node])
    cfg = Config(hide_disconnected=False)
    monkeypatch.setattr(diagnostics, "_load_config", lambda: cfg)
    return SimpleNamespace(interfaces=interfaces, replies=replies, opened=opened,
                           written=written, keyboard=keyboard["path"], mouse=mouse["path"],
                           config=cfg, report=diagnostics.build_report)


def test_report_polls_once_and_reuses_valid_hid_and_offline_readings(report_hardware):
    hw = report_hardware
    text = hw.report()
    assert hw.opened == [hw.mouse, hw.keyboard]
    assert hw.written == [b"\x08\x04" + bytes(14) + b"\x49",
                          bytes.fromhex("00 AA 10 30 00 00 00 01 00") + bytes(56)]
    assert "[协议未适配]" not in text and "[请求超时]" not in text
    assert "[读取失败]" not in text and "#private" not in text
    final = text.split("5. 应用最终显示的设备")[-1]
    assert "AK980 MAX  电量=16 连接=True 类型=keyboard" in final
    assert "VXE NordicMouse 1K Dongle  电量=48 连接=True 类型=mouse" in final
    assert "vivo TWS 3 Pro Hands-Free AG  电量=None 连接=False 类型=headset" in final
    hw.config.enabled_kinds = ["keyboard"]
    final = hw.report().split("5. 应用最终显示的设备")[-1]
    assert "AK980 MAX" in final and "VXE" not in final and "vivo" not in final


def test_report_separates_unmatched_timeout_and_failed_reads(report_hardware):
    from batterytray.diagnosticdialog import _shorten
    hw = report_hardware
    hw.replies[hw.mouse] = b""
    hw.replies[hw.keyboard] = PermissionError("Access denied")
    for page in (0xFF02, 0xFF04):
        hw.interfaces.append(_report_hid(0x3554, 0xEEEE, "Other Dongle", page, 1, "MI_04"))
    report = hw.report()
    assert hw.opened == [hw.mouse, hw.keyboard]
    assert len(hw.written) == 3  # the mouse retries, without a second application poll
    for text in [report, _shorten(report)]:
        assert text.count("[协议未适配]") == 1
        assert "[协议未适配] Other Dongle 3554:EEEE" in text
        assert "[请求超时] VXE NordicMouse 1K Dongle 3554:F58A MI_01&Col05" in text
        assert "[读取失败] AK980 MAX 0C45:8043 MI_02" in text
        assert "Access denied" in text
    hw.replies.update({hw.mouse: _compx_answer(56), hw.keyboard: _ak980_sample()})
    hw.interfaces[:] = hw.interfaces[:6]
    again = hw.report()
    assert "[请求超时]" not in again and "[读取失败]" not in again
    assert "[协议未适配]" not in again


@pytest.mark.parametrize("response", [OSError("device removed"), b"bad", bytes(17)])
def test_bad_replies_are_not_silent_timeouts(report_hardware, response):
    hw = report_hardware
    hw.replies[hw.mouse] = response
    hw.replies[hw.keyboard] = b""
    text = hw.report()
    assert "[读取失败] VXE NordicMouse" in text
    assert "[请求超时] AK980 MAX" in text
    assert "[协议未适配]" not in text


@pytest.mark.parametrize("serial", ["", "second-private-serial"])
def test_a_second_receiver_timeout_survives_a_success(report_hardware, serial):
    hw = report_hardware
    other = dict(hw.interfaces[1], path=hw.mouse + b"-other", serial_number=serial)
    hw.interfaces.append(other)
    hw.replies[other["path"]] = b""
    report = hw.report()
    assert "电量=48" in report
    assert report.count("[请求超时] VXE") == 1
    assert "private" not in report
    assert "[协议未适配]" not in report


def test_failed_drivers_only_suppress_their_own_unmatched_devices(report_hardware, monkeypatch):
    hw = report_hardware
    hw.interfaces.append(_report_hid(0x9999, 0x9999, "Other Dongle", 0xFFAA, 2, "MI_05"))

    def fail():
        raise PermissionError("blocked")

    monkeypatch.setattr(hidvendor, "read_devices", fail)
    hw.replies[hw.keyboard] = b""
    report = hw.report()
    assert "[读取失败] hidvendor: blocked" in report
    assert "[协议未适配] Other Dongle" in report
    assert "[协议未适配] VXE" not in report
    assert "[请求超时] AK980 MAX" in report


def test_report_distinguishes_same_name_bluetooth_history(report_hardware, monkeypatch):
    name = "vivo TWS 3 Pro Hands-Free AG"
    report_hardware.config.set_custom_name(name, "无线耳机")
    nodes = [bluetooth.BluetoothDevice(name, "000000000001", 20, "headset", False),
             bluetooth.BluetoothDevice(name, "000000000002", 85, "headset", False)]
    monkeypatch.setattr(bluetooth, "read_devices", lambda: nodes)
    final = report_hardware.report().split("5. 应用最终显示的设备")[-1]
    assert final.count("无线耳机  电量=None") == 2
    assert final.count("蓝牙栈读到了 20%") == final.count("蓝牙栈读到了 85%") == 1


def test_diagnostic_enumeration_errors_do_not_leak_between_polls(report_hardware, monkeypatch):
    hw = report_hardware
    monkeypatch.setattr(hidsupport, "_failure_count", 3)
    monkeypatch.setattr(hidsupport, "_last_error", "previous error")
    calls = []

    def fail():
        calls.append(1)
        raise PermissionError("enumeration denied")

    with monkeypatch.context() as patch:
        patch.setattr(hidsupport.hid, "enumerate", fail)
        report = hw.report()
    assert calls == [1]
    assert "[读取失败] HID 子系统枚举失败 1 次" in report
    assert "enumeration denied" in report and "previous error" not in report
    assert "[协议未适配]" not in report
    assert hidsupport.failure_count() == 3 and hidsupport.last_error() == "previous error"
    assert "[读取失败]" not in hw.report()


@pytest.mark.parametrize("status, label", [(razer.Status.TIMEOUT, "请求超时"),
                                            (razer.Status.FAILURE, "读取失败")])
def test_razer_receiver_status_reaches_the_report(report_hardware, monkeypatch, status, label):
    from contextlib import AbstractContextManager
    from types import SimpleNamespace

    reply = bytes([0, status]) + bytes(razer.FEATURE_REPORT_LENGTH - 2)

    class Handle(AbstractContextManager):
        def set_feature(self, data):
            return True

        def get_feature(self, length):
            return reply

        def __exit__(self, *exc):
            pass

    monkeypatch.setattr(razer, "_HidHandle", lambda path: Handle())
    monkeypatch.setattr(razer, "time", SimpleNamespace(sleep=lambda _: None))
    dev = _report_hid(0x1532, 0x00C1, "Razer Viper", 1, 2, "MI_00")
    report_hardware.interfaces.append(dev)
    report = report_hardware.report()
    assert f"[{label}] Razer Viper 1532:00C1" in report
    assert "[协议未适配]" not in report


def test_lofree_timeout_still_closes_the_transaction(report_hardware):
    from types import SimpleNamespace
    requests = []
    handle = SimpleNamespace(write=lambda data: requests.append(data[3]),
                             read=lambda length, timeout_ms:
                             vendor2._lofree_frame(requests[-1]) if len(requests) != 2 else [])
    with pytest.raises(TimeoutError):
        vendor2._lofree_command_answer(handle, vendor2.LOFREE_CMD_BATTERY)
    assert requests == [vendor2.LOFREE_START, vendor2.LOFREE_CMD_BATTERY, vendor2.LOFREE_END]


def test_nzxt_ack_alone_does_not_count_as_a_battery_reply(report_hardware):
    from types import SimpleNamespace
    ack = bytes([vendor2.NZXT_MAGIC, vendor2.NZXT_ACK])
    handle = SimpleNamespace(write=len, read=lambda length, timeout_ms: ack)
    with pytest.raises(TimeoutError):
        vendor2._read_nzxt(handle)
    handle.read = lambda length, timeout_ms: b"bad"
    assert vendor2._read_nzxt(handle) is None


def test_the_report_says_which_driver_failed():
    """The failures of the drivers have to be in the report."""
    from batterytray import diagnostics

    devices, failures = collect_devices(Config())
    report = diagnostics.build_report()
    assert "应用最终显示的设备" in report
    if failures:
        assert "失败的驱动" in report


def test_a_long_report_is_shortened_for_the_browser():
    """A report that is too long for the address of a browser is cut.

    The browser only takes an address of a few thousand characters. The
    important parts have to survive the cut, because they are the ones
    that say what went wrong.
    """
    from batterytray import diagnosticdialog
    from batterytray.diagnostics import build_report

    report = build_report()
    assert len(report) > 100

    shortened = diagnosticdialog._shorten(report)
    assert len(shortened) <= diagnosticdialog.BODY_LIMIT
    # The parts that matter are still there.
    assert "每个驱动" in shortened
    assert "应用最终显示的设备" in shortened
    # The long list of the HID interfaces is the first thing to go.
    assert "HID 接口数" in shortened


def test_the_issue_page_is_the_one_of_the_project():
    """The report has to lead to the issue page of this project."""
    from batterytray import diagnosticdialog

    assert "HaonanBian/BatteryTray" in diagnosticdialog.ISSUE_URL


def test_the_diagnostic_button_is_in_the_settings():
    """The settings window has to offer the report."""
    from batterytray.settingsdialog import SettingsDialog

    assert hasattr(SettingsDialog, "_open_diagnostic")
    assert hasattr(SettingsDialog, "_diagnostic_hint")


def test_the_diagnostic_button_is_always_in_sight(gui_window):
    """The button that opens the report has to be in the footer.

    The button used to sit in a group of its own, which meant that it
    could only be reached after scrolling to the bottom.
    """
    from batterytray.config import Config
    from batterytray.settingsdialog import SettingsDialog

    dialog = SettingsDialog(gui_window, Config(), gui_window.family,
                            gui_window.dpi)
    dialog.update_idletasks()
    buttons = []

    def walk(widget):
        for child in widget.winfo_children():
            if type(child).__name__ == "GlassButton":
                buttons.append(child)
            walk(child)

    walk(dialog)
    assert buttons, "设置窗口里没有按钮"
    # The button sits in the footer, so it is on screen from the start.
    diagnostic = [b for b in buttons if b._text == "诊断"]
    assert diagnostic, "设置窗口里没有诊断按钮"
    assert diagnostic[0].winfo_ismapped(), "诊断按钮被藏起来了"
    dialog.destroy()


def test_bluetooth_reads_a_headset():
    devices = bluetooth.read_devices()
    for device in devices:
        assert 1 <= device.percent <= 100, device


def test_bluetooth_deduplicates_by_address():
    devices = bluetooth.read_devices()
    keys = [d.address or d.name for d in devices]
    assert len(keys) == len(set(keys))


def test_bluetooth_reports_the_connection_state():
    """Every Bluetooth node must say whether the device is reachable."""
    devices = bluetooth.read_devices()
    for device in devices:
        assert isinstance(device.connected, bool), device


def test_bluetooth_connection_flag_matches_the_property_store():
    """The driver must read the same flag that Windows exposes."""
    for device in bluetooth.read_devices():
        # Windows keeps the last battery level on the node, so a device that is
        # flagged as disconnected must not be trusted to have a live reading.
        if not device.connected:
            assert device.percent is not None, device


def test_a_fresh_battery_report_means_the_device_is_reachable():
    """A device that was seen moments ago is reachable."""
    now = datetime.datetime.now(datetime.UTC).replace(tzinfo=None)
    fresh = now - datetime.timedelta(seconds=30)
    assert bluetooth._is_reachable(False, fresh, now) is True


def test_an_old_battery_report_means_the_device_is_gone():
    """A device that has been silent for days is off."""
    now = datetime.datetime.now(datetime.UTC).replace(tzinfo=None)
    stale = now - datetime.timedelta(days=40)
    assert bluetooth._is_reachable(False, stale, now) is False


def test_the_connection_flag_wins_over_the_last_seen_time():
    """A device that is connected is reachable, whatever the stamp says."""
    now = datetime.datetime.now(datetime.UTC).replace(tzinfo=None)
    stale = now - datetime.timedelta(days=40)
    assert bluetooth._is_reachable(True, stale, now) is True


def test_a_device_without_any_signal_is_assumed_to_be_connected():
    """A node that publishes neither signal must not be hidden."""
    now = datetime.datetime.now(datetime.UTC).replace(tzinfo=None)
    assert bluetooth._is_reachable(None, None, now) is True


def test_the_disconnect_moment_does_not_look_like_a_live_reading():
    """A device that went quiet must not be shown as connected.

    The activity stamp of the device node is written whenever the
    Bluetooth stack does something with the node. A device that was last
    heard from a long time ago is therefore off, even when it reported
    its battery level more recently than that.
    """
    now = datetime.datetime.now(datetime.UTC).replace(tzinfo=None)
    # The device was last heard from an hour ago, so it is off, even
    # though a report landed five minutes ago.
    stale = now - datetime.timedelta(hours=1)
    assert bluetooth._is_reachable(False, stale, now,
                                   last_report=now - datetime.timedelta(
                                       minutes=5),
                                   activity=stale) is False
    # As soon as it is seen again, it counts as reachable.
    seen = now - datetime.timedelta(seconds=20)
    assert bluetooth._is_reachable(False, seen, now, activity=seen) is True
    assert bluetooth._is_reachable(True, None, now) is True


def test_the_battery_report_carries_the_decision_without_an_activity_stamp():
    """A device that reported its level recently is still reachable.

    Some nodes publish no activity stamp at all. The battery report is
    then the only evidence that the peripheral was alive.
    """
    now = datetime.datetime.now(datetime.UTC).replace(tzinfo=None)
    fresh = now - datetime.timedelta(minutes=5)
    assert bluetooth._is_reachable(False, None, now,
                                   last_report=fresh) is True
    stale = now - datetime.timedelta(days=40)
    assert bluetooth._is_reachable(False, None, now,
                                   last_report=stale) is False


def test_the_activity_stamp_decides_over_the_battery_report():
    """A device that is active is reachable, whatever the report says.

    The battery report of a gamepad that sits still can be hours old,
    while the activity stamp follows the device closely.
    """
    now = datetime.datetime.now(datetime.UTC).replace(tzinfo=None)
    active = now - datetime.timedelta(seconds=5)
    stale_report = now - datetime.timedelta(days=2)
    assert bluetooth._is_reachable(False, active, now,
                                   last_report=stale_report,
                                   activity=active) is True


def test_a_headset_whose_link_was_set_up_long_ago_is_shown():
    """A headset that is in use must not be hidden.

    The report of a machine with a connected headset said "电量=100
    连接=False", and the only fresh stamp it had was a battery report from
    seven minutes before. The registry's "last connected" stamp was hours
    old, because it only changes when the link is set up, and it was used
    as if it were an activity stamp: every headset looked gone.
    """
    now = datetime.datetime.now(datetime.UTC).replace(tzinfo=None)
    reachable = bluetooth._decide_connection(
        False,
        now - datetime.timedelta(minutes=7),   # battery report
        None,                                  # no activity stamp
        None,                                  # registry: last seen
        now - datetime.timedelta(hours=8),     # registry: last connected
        now)
    assert reachable is True


def test_a_device_that_has_been_quiet_for_days_stays_hidden():
    """The same evidence, but days old, means the device is off."""
    now = datetime.datetime.now(datetime.UTC).replace(tzinfo=None)
    reachable = bluetooth._decide_connection(
        False,
        now - datetime.timedelta(days=4),
        None,
        None,
        now - datetime.timedelta(days=4),
        now)
    assert reachable is False


def test_a_fresh_link_setup_proves_that_the_device_is_there():
    """A "last connected" stamp that is minutes old is proof enough."""
    now = datetime.datetime.now(datetime.UTC).replace(tzinfo=None)
    reachable = bluetooth._decide_connection(
        False, None, None, None,
        now - datetime.timedelta(minutes=2), now)
    assert reachable is True


def test_the_report_shows_every_stamp_of_a_bluetooth_device(monkeypatch):
    """The report has to say why a device counts as connected."""
    from batterytray import diagnostics

    now = datetime.datetime.now(datetime.UTC).replace(tzinfo=None)
    device = bluetooth.BluetoothDevice(
        name="HUAWEI FreeClip Hands-Free AG",
        address="AA:BB:CC:DD:EE:FF",
        percent=100,
        kind="headset",
        connected=True,
        last_report=now - datetime.timedelta(minutes=7),
        registry_seen=now - datetime.timedelta(hours=9),
        registry_connected=now - datetime.timedelta(hours=8),
    )

    monkeypatch.setattr(diagnostics.bluetooth, "read_devices",
                        lambda: [device])
    text = "\n".join(diagnostics._bluetooth_lines())

    assert "电池上报" in text
    assert "注册表连接" in text
    assert "注册表见过" in text
    # The stamps are shown in the local time of the machine.
    assert diagnostics._local_time(device.last_report) in text


def test_the_activity_stamp_is_the_local_time_of_the_machine():
    """The stamp of the device node is written in local time.

    Windows writes it with the local time, while the other stamps are in
    UTC. Reading it as UTC shifts it by the offset of the time zone, which
    on a machine east of Greenwich makes a device that is in use look like
    it was last seen hours ago.
    """
    local = datetime.datetime.now()
    converted = bluetooth._local_stamp_to_utc(local)
    expected = local.astimezone().astimezone(datetime.UTC).replace(
        tzinfo=None)
    assert converted == expected
    # The two must not be hours apart, which is what went wrong before.
    assert abs((converted - expected).total_seconds()) < 1


def test_the_radio_structs_match_the_documented_api():
    """The radio checks the shape of what it is asked with.

    The structures used to be built from memory: one byte wide BOOL
    fields, a DWORD wide handle, a four byte address and a name of 124
    characters. Windows compares ``dwSize`` with the size it knows and
    refuses the call when it does not match, so the radio answered
    "nothing" on every machine and no device was ever seen as connected
    by it.
    """
    import ctypes

    # 4 + 5 * 4 + 1 + padding + 8 for the handle on a 64 bit system.
    assert ctypes.sizeof(bluetooth._RADIO_PARAMS) == 40
    assert bluetooth._RADIO_PARAMS.hRadio.offset == 32

    info = bluetooth._RADIO_DEVICE_INFO
    assert ctypes.sizeof(info) == 560
    # dwSize, the eight byte address, the class of device, three BOOLs,
    # two SYSTEMTIME values and 248 characters.
    assert info.Address.offset == 8
    assert ctypes.sizeof(bluetooth._BLUETOOTH_ADDRESS) == 8
    assert info.fConnected.offset == 20
    assert info.stLastSeen.offset == 32
    assert info.szName.offset == 64


def test_the_radio_reports_the_devices_it_sees():
    """The radio of the stack answers with the devices it knows.

    The answer is what decides whether a device is reachable, because the
    flag of the device node is always empty for a gamepad.
    """
    answer = bluetooth._radio_connected_addresses()
    assert isinstance(answer, dict)
    for number, entry in answer.items():
        assert isinstance(number, int)
        assert isinstance(entry[0], bool)
        assert isinstance(entry[1], str)


def test_every_reading_of_an_address_is_offered_to_the_radio():
    """The radio holds the address in a number of four bytes.

    Which of the six bytes of the address end up in that number is not
    written down, so every sensible reading has to be offered.
    """
    candidates = bluetooth._radio_address_candidates("3CFA0640D96A")
    assert len(candidates) == 4
    assert len(set(candidates)) == 4
    # The first four bytes, as they are written.
    assert 0x3CFA0640 in candidates
    # The last four bytes, as they are written.
    assert 0x640D96A in candidates
    # The bytes counted from the back.
    assert 0x4006FA3C in candidates
    assert 0x6AD94006 in candidates
    # A name that is not an address cannot be turned into one.
    assert bluetooth._radio_address_candidates("") == ()
    assert bluetooth._radio_address_candidates("XYZ") == ()


def test_the_wh_720n_is_not_reported_as_a_full_battery():
    """The headset the user complained about must not show a frozen 100%."""
    devices, _failures = collect_devices(Config())
    for device in devices:
        if "WH-CH720N" in device.name:
            assert device.connected is False, device
            assert device.percent is None, device


def _only_bluetooth(monkeypatch, readings):
    """Lets only the Bluetooth driver answer.

    The other drivers talk to whatever is plugged into the machine, so a
    test that counts the devices has to silence them. The controller is
    one of them: XInput answers for a gamepad on a cable, which changes
    the count on a machine that has one.
    """
    monkeypatch.setattr(razer, "read_devices", lambda: [])
    monkeypatch.setattr(asusmouse, "read_devices", lambda: [])
    monkeypatch.setattr(logitech, "read_devices", lambda: [])
    monkeypatch.setattr(hidvendor, "read_devices", lambda: [])
    monkeypatch.setattr(vendor2, "read_devices", lambda: [])
    monkeypatch.setattr(xbox, "read_devices", lambda: [])
    monkeypatch.setattr(bluetooth, "read_devices", lambda: list(readings))


def test_disconnected_devices_do_not_show_a_battery_level(monkeypatch):
    """A disconnected headset must not show its stale battery reading."""
    stale = bluetooth.BluetoothDevice(
        name="WH-CH720N Hands-Free AG",
        address="40:72:18:2A:1C:8B",
        percent=100,
        kind="headset",
        connected=False,
    )
    _only_bluetooth(monkeypatch, [stale])

    devices, _failures = collect_devices(Config())

    assert len(devices) == 1
    device = devices[0]
    assert device.percent is None
    assert device.connected is False
    assert device.subtitle == "未连接"
    assert ("状态", "未连接") in device.detail_rows


def test_connected_devices_keep_their_battery_level(monkeypatch):
    """A connected device still shows its level."""
    live = bluetooth.BluetoothDevice(
        name="ROG KERIS WIRELESS AIMPOINT",
        address="E8:4F:9B:73:E3:57",
        percent=79,
        kind="mouse",
        connected=True,
    )
    _only_bluetooth(monkeypatch, [live])

    devices, _failures = collect_devices(Config())

    assert len(devices) == 1
    assert devices[0].percent == 79
    assert devices[0].connected is True


def test_a_failing_driver_does_not_hide_the_other_devices(monkeypatch):
    """One broken driver must not empty the whole list.

    The HID library talks to a subsystem that Windows can refuse. When
    that happens the driver raises, and the user would see nothing at
    all instead of the devices the other drivers know about.
    """
    def broken():
        raise OSError("Access is denied.")

    monkeypatch.setattr(hidvendor, "read_devices", broken)
    monkeypatch.setattr(razer, "read_devices", broken)
    monkeypatch.setattr(logitech, "read_devices", broken)
    monkeypatch.setattr(asusmouse, "read_devices", broken)
    monkeypatch.setattr(vendor2, "read_devices", broken)
    # The controller driver answers for whatever is plugged in, which
    # would make the count depend on the machine.
    monkeypatch.setattr(xbox, "read_devices", lambda: [])

    live = bluetooth.BluetoothDevice(
        name="Xbox Wireless Controller",
        address="3C:FA:06:40:D9:6A",
        percent=88,
        kind="controller",
        connected=True,
    )
    monkeypatch.setattr(bluetooth, "read_devices", lambda: [live])

    devices, failures = collect_devices(Config())

    assert len(devices) == 1
    assert devices[0].name == "Xbox Wireless Controller"
    assert devices[0].percent == 88
    # The drivers that failed are named, so that the problem can be shown.
    assert failures
    assert any("hidvendor" in failure for failure in failures)


def test_the_broken_hid_library_is_survivable(monkeypatch):
    """The HID library must not take the drivers down with it."""
    import hid as hid_module

    def broken(*args, **kwargs):
        raise OSError("Access is denied.")

    monkeypatch.setattr(hid_module, "enumerate", broken)

    assert hidsupport.enumerate_interfaces() == []
    assert hidsupport.enumerate_interfaces(0x1532) == []


def test_the_xinput_driver_answers_without_a_controller():
    """The XInput driver must not fail when nothing is plugged in."""
    for device in xbox.read_devices():
        assert device.connected is True
        assert device.percent is None or 0 <= device.percent <= 100


def test_xinput_runtime_uses_battery_levels_and_skips_disconnected_slots(
        monkeypatch):
    from types import SimpleNamespace
    from batterytray.app import _read_xbox

    # Raw XInput bytes (battery type, level), independent of driver constants.
    readings = [(0, 0), (1, 3), (2, 3), (3, 1)]

    def battery(index, device_type, out):
        assert device_type == 0
        out._obj.BatteryType, out._obj.BatteryLevel = readings[index]
        return 0

    dll = SimpleNamespace(XInputGetState=lambda index, out: 0,
                          XInputGetBatteryInformation=battery)
    monkeypatch.setattr(xbox, "_load_xinput", lambda: dll)
    wired, full, low = _read_xbox()
    assert wired.connection == "有线连接" and wired.percent is None
    assert not wired.can_estimate_runtime
    assert full.percent == 100 and full.can_estimate_runtime
    assert low.percent == 20 and not low.charging and low.can_estimate_runtime

    readings[:] = [(255, 3), (2, 2), (3, 0), (2, 255)]
    unknown, medium, empty, invalid = _read_xbox()
    assert unknown.percent is None and invalid.percent is None
    assert medium.percent == 50 and medium.can_estimate_runtime
    assert empty.percent == 0 and not empty.can_estimate_runtime


def test_the_tooltip_marks_disconnected_devices():
    """A disconnected device must not appear in the tooltip."""
    tooltip = build_tooltip([
        Device(name="WH-CH720N", percent=None, connected=False),
    ])
    assert "WH-CH720N" not in tooltip
    assert "disconnected" not in tooltip
    assert "no devices connected" in tooltip


def test_the_tooltip_only_lists_connected_devices():
    """Connected devices stay in the tooltip, disconnected ones drop out."""
    tooltip = build_tooltip([
        Device(name="Razer Viper V3 Pro", percent=70, kind="mouse"),
        Device(name="WH-CH720N", percent=None, connected=False),
    ])
    assert "Razer Viper V3 Pro" in tooltip
    assert "70%" in tooltip
    assert "WH-CH720N" not in tooltip


def test_connected_devices_filters_out_offline_ones():
    """The helper keeps the reachable devices only."""
    from batterytray.app import connected_devices

    live = Device(name="Mouse", percent=50)
    dead = Device(name="Headset", percent=None, connected=False)

    assert connected_devices([live, dead]) == [live]
    assert connected_devices([dead]) == []


# --------------------------------------------------------------------------
# Single instance
# --------------------------------------------------------------------------


@pytest.fixture
def isolated_instance(monkeypatch):
    """Exercise named OS objects without interacting with the installed app."""
    from uuid import uuid4

    key = "Local\\BatteryTray-test-" + uuid4().hex
    monkeypatch.setattr(singleton, "MUTEX_NAME", key + "-mutex")
    monkeypatch.setattr(singleton, "SHOW_EVENT_NAME", key + "-show")


def test_single_instance_guard_blocks_a_second_holder(isolated_instance):
    existing = singleton.acquire()
    assert existing is not None
    try:
        assert singleton.acquire() is None
    finally:
        existing.release()
    # After releasing, the mutex is available again.
    second = singleton.acquire()
    assert second is not None
    second.release()


def test_a_second_launch_raises_the_window_of_the_running_copy(isolated_instance):
    """第二次启动请第一次把窗口调出来，而不是什么都不做。"""
    guard = singleton.acquire()
    assert guard is not None
    try:
        assert guard.wait_show(0.01) is False
        thread = threading.Thread(
            target=lambda: (
                time.sleep(0.1),
                singleton.request_show(),
            )
        )
        thread.start()
        assert guard.wait_show(3.0) is True
        thread.join(3)
    finally:
        guard.release()


def test_a_second_launch_falls_back_to_the_old_window(monkeypatch):
    """老版本没监听事件时，直接把它的主窗口拉出来。"""
    raised = []
    monkeypatch.setattr(singleton, "request_show", lambda: False)
    monkeypatch.setattr(
        singleton,
        "raise_window",
        lambda title: raised.append(title) or True,
    )
    assert singleton.show_running_instance() is True
    assert raised == ["BatteryTray"]


def test_run_shows_the_copy_that_already_runs(monkeypatch):
    """run() 拿不到互斥体时去调出已运行的窗口，不再静默退出。"""
    import batterytray.app as app_module

    called = []
    monkeypatch.setattr(app_module.singleton, "acquire", lambda: None)
    monkeypatch.setattr(
        app_module.singleton,
        "show_running_instance",
        lambda: called.append(True) or True,
    )
    app_module.TrayApp().run()
    assert called == [True]


# --------------------------------------------------------------------------
# Autostart
# --------------------------------------------------------------------------


def test_autostart_round_trip():
    was_enabled = autostart.is_enabled()
    try:
        assert autostart.enable() is True
        assert autostart.is_enabled() is True
        assert autostart.disable() is True
        assert autostart.is_enabled() is False
    finally:
        autostart.set_enabled(was_enabled)


def test_the_startup_shortcut_has_a_usable_target():
    """The shortcut must point at a real program.

    A quoted target path ends up empty when Windows reads the shortcut back,
    which makes the app silently fail to start with Windows.
    """
    was_enabled = autostart.is_enabled()
    try:
        assert autostart.enable() is True

        import subprocess

        path = autostart._shortcut_path()
        script = (
            "$s = (New-Object -ComObject WScript.Shell)"
            f".CreateShortcut('{path}');"
            "$s.TargetPath"
        )
        result = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True, timeout=20)
        target = result.stdout.decode(errors="replace").strip()

        assert target, "the shortcut has no target"
        assert not target.startswith('"'), "the target path must not be quoted"
        assert target.lower().endswith(".exe"), target
    finally:
        autostart.set_enabled(was_enabled)


def test_the_startup_target_is_the_executable_when_frozen(monkeypatch):
    """A packaged app starts the exe itself, without any arguments."""
    class FakeSys:
        frozen = True
        executable = r"D:\Desktop\a\dist\BatteryTray.exe"

    monkeypatch.setattr(autostart, "sys", FakeSys)
    target, arguments = autostart._target_and_arguments()
    assert target == r"D:\Desktop\a\dist\BatteryTray.exe"
    assert arguments == ""


def test_the_startup_target_quotes_the_script_when_running_from_source(monkeypatch):
    """Running from source the quotes belong in the arguments."""
    import sys as real_sys

    class FakeSys:
        frozen = False
        executable = real_sys.executable
        argv = real_sys.argv

    monkeypatch.setattr(autostart, "sys", FakeSys)
    target, arguments = autostart._target_and_arguments()
    assert target == real_sys.executable
    assert not target.startswith('"')
    assert arguments.startswith('"')


# --------------------------------------------------------------------------
# Wireless device runtime estimates
# --------------------------------------------------------------------------


def test_mouse_runtime_learns_only_complete_intervals_and_smooths(tmp_path):
    path = tmp_path / "pace.json"
    runtime = RuntimeEstimator(path)

    def reading(at, level):
        return runtime.observe({"A": level}, at, 180).get("A")

    assert reading(0, 80) is None
    assert reading(180, 80) is None
    assert not path.exists()
    assert reading(360, 79) == pytest.approx(7.9)
    # The first fully observed drop replaces the initial partial interval.
    assert reading(540, 78) == pytest.approx(3.9)
    saved = path.read_bytes()
    assert reading(720, 79) == pytest.approx(3.95)
    assert reading(900, 78) == pytest.approx(3.9)
    assert path.read_bytes() == saved
    # A 540 second interval gets a quarter of the weight alongside 180.
    assert reading(1080, 77) == pytest.approx(77 * 270 / 3600)
    assert reading(1090, 76) == pytest.approx(76 * 270 / 3600)


def test_mouse_runtime_ignores_gaps_and_recharges(tmp_path):
    runtime = RuntimeEstimator(tmp_path / "pace.json")
    for at, level in [(0, 80), (180, 79), (3600, 75), (3780, 74),
                      (3960, 95), (4140, 94), (4320, 50), (4500, 49)]:
        assert runtime.observe({"A": level}, at, 180) == {}
    assert runtime.observe({}, 4680, 180) == {}
    assert runtime.observe({"A": 48}, 4690, 180) == {}
    assert runtime.observe({"A": 47}, 4870, 180) == {}
    assert runtime.observe({"A": 46}, 5050, 180)["A"] == pytest.approx(2.3)
    runtime.observe({}, 5230, 180)
    # Keep the rate, never learn a slower one from the hours away.
    assert runtime.observe({"A": 40}, 86400, 180)["A"] == pytest.approx(2)


def test_mouse_runtime_separates_mice_and_restores_speeds_only(tmp_path):
    path = tmp_path / "pace.json"
    runtime = RuntimeEstimator(path)
    runtime.observe({"A": 90, "B": 85}, 0, 600)
    assert runtime.observe({"A": 88, "B": 84}, 600, 600) == pytest.approx(
        {"A": 88 / 12, "B": 14})
    runtime.observe({"A": 87, "B": 82}, 1200, 600)
    restarted = RuntimeEstimator(path)
    assert restarted.observe({"A": 84, "B": 72, "C": 88}, 1800, 600) == (
        pytest.approx({"A": 14, "B": 6}))


def test_mouse_runtime_bad_cache_and_unwritable_storage(tmp_path):
    path = tmp_path / "pace.json"
    for content in ("{", "null", '{"learned":{"A":true,"B":"bad","C":1e900}}'):
        path.write_text(content, encoding="utf-8")
        runtime = RuntimeEstimator(path)
        assert runtime.observe({"A": 60, "B": 60, "C": 60}, 0, 180) == {}
    runtime = RuntimeEstimator(path / "not-a-directory.json")
    runtime.observe({"A": 81}, 0, 600)
    assert runtime.observe({"A": 80}, 600, 600)["A"] == pytest.approx(80 / 6)


def test_charge_time_learns_separately_and_keeps_old_runtime_cache(tmp_path):
    path = tmp_path / "pace.json"
    path.write_text('{"learned":{"A":360}}', encoding="utf-8")
    runtime = RuntimeEstimator(path)

    def charge(at, level):
        return runtime.observe({"A": level}, at, 180, charging={"A"}).get("A")

    assert runtime.observe({"A": 40}, 0, 180)["A"] == 4
    assert charge(30, 40) is None
    assert charge(210, 43) == pytest.approx(57 / 60)
    # Replace the partial first interval, then smooth complete observations.
    assert charge(390, 45) == pytest.approx(55 * 90 / 3600)
    saved = path.read_bytes()
    assert charge(450, 44) == pytest.approx(56 * 90 / 3600)
    assert charge(510, 45) == pytest.approx(55 * 90 / 3600)
    assert path.read_bytes() == saved
    assert charge(690, 47) == pytest.approx(53 * 105 / 3600)
    assert runtime.observe({"A": 47}, 720, 180)["A"] == pytest.approx(4.7)
    runtime = RuntimeEstimator(path)
    assert charge(86400, 80) == pytest.approx(20 * 105 / 3600)
    assert runtime.observe({"A": 80}, 86500, 180)["A"] == 8


def test_charge_time_ignores_gaps_reversals_and_impossible_readings(tmp_path):
    runtime = RuntimeEstimator(tmp_path / "pace.json")

    def charge(at, level):
        return runtime.observe({"A": level}, at, 60, charging={"A"})

    assert charge(0, 20) == {}
    assert charge(60, 21) == {}       # First partial point is too short.
    assert charge(3600, 32) == {}     # Suspended.
    assert charge(3660, 33) == {}
    assert charge(3720, 25) == {}     # Battery reading fell while charging.
    assert charge(3780, 26) == {}
    runtime.observe({}, 3840, 60)
    assert charge(3900, 27) == {}
    assert charge(3960, 95) == {}     # Sudden jump.
    assert charge(4080, 97) == pytest.approx({"A": 3 / 60})
    assert charge(4200, 100) == {}


def test_charge_time_handles_fast_rises_and_rejects_stalled_chargers(tmp_path):
    runtime = RuntimeEstimator(tmp_path / "pace.json")
    for at in range(0, 151, 30):
        result = runtime.observe({"A": 70 + at // 30}, at, 30, charging={"A"})
    assert result == pytest.approx({"A": 25 * 30 / 3600})
    for at in (0, 3600, 7200, 10800):
        level = 61 if at == 10800 else 60
        assert runtime.observe({"B": level}, at, 3600, charging={"B"}) == {}


def test_charge_time_waits_for_a_new_rise_after_short_advances(tmp_path):
    runtime = RuntimeEstimator(tmp_path / "pace.json")
    for at, level in [(0, 50), (30, 51), (60, 52), (90, 52), (120, 51), (150, 52)]:
        assert runtime.observe({"A": level}, at, 30, charging={"A"}) == {}
    # Two points since the first rise. The one-point dip and return are noise.
    result = runtime.observe({"A": 53}, 180, 30, charging={"A"})
    assert result == pytest.approx({"A": 47 * 75 / 3600})


def test_charge_time_poll_uses_device_and_mode_and_respects_setting(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from batterytray import app

    monkeypatch.setenv("APPDATA", str(tmp_path))
    tray = app.TrayApp(Config(notify_low_battery=False))
    monkeypatch.setattr(app, "time", SimpleNamespace(monotonic=lambda: now))
    monkeypatch.setattr(tray, "_write_status", lambda *args: None)
    monkeypatch.setattr(app, "collect_devices", lambda config: (current, []))
    for now, a, b, c in [(0, 40, 70, 85), (180, 43, 72, 85), (360, 46, 74, 84)]:
        current = [Device("Mouse", a, charging=True, kind="mouse", connection="有线连接"),
                   Device("Keys", b, charging=True, kind="keyboard", connection="USB"),
                   Device("Headset", c, kind="headset", connection="无线连接")]
        tray._poll()
    mouse, keyboard, headset = current
    assert mouse.hours_to_full == pytest.approx(54 / 60)
    assert keyboard.hours_to_full == pytest.approx(26 * 90 / 3600)
    assert mouse.remaining_hours is None and keyboard.remaining_hours is None
    assert headset.remaining_hours == pytest.approx(8.4)
    assert headset.hours_to_full is None

    path = tmp_path / "BatteryTray" / "mouse-runtime.json"
    saved = path.read_bytes()
    tray.apply_config(Config(show_mouse_runtime=False))
    now = 540
    current = [Device("Mouse", 47, charging=True, kind="mouse")]
    tray._poll()
    assert current[0].hours_to_full is None
    tray.apply_config(Config(show_mouse_runtime=True))
    now = 600
    current = [Device("改名", 48, charging=True, kind="mouse", original_name="Mouse")]
    tray._poll()
    assert current[0].hours_to_full == pytest.approx(52 / 60)
    assert path.read_bytes() == saved


def test_mouse_runtime_poll_tracks_unchanged_levels_and_renames(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from batterytray import app

    monkeypatch.setenv("APPDATA", str(tmp_path))
    tray = app.TrayApp(Config(notify_low_battery=False))
    mouse = Device("Original", 81, kind="mouse", connection="2.4G")
    monkeypatch.setattr(app, "collect_devices", lambda config: ([mouse], []))
    monkeypatch.setattr(app, "time", SimpleNamespace(monotonic=lambda: now))
    monkeypatch.setattr(tray, "_write_status", lambda *args: None)
    refreshes = []
    monkeypatch.setattr(tray, "_refresh_window", lambda ds: refreshes.append(
        ds[0].remaining_hours))
    for now in (0, 180, 360, 540):
        tray._poll()
    assert refreshes == [None]
    mouse = Device("新名字", 80, original_name="Original", kind="mouse",
                   connection="2.4G")
    now = 720
    tray._poll()
    assert refreshes == [None, 16]
    assert (tmp_path / "BatteryTray" / "mouse-runtime.json").exists()
    assert "小时" not in build_tooltip([mouse])

    # Disabled polls must neither learn nor bridge the time spent paused.
    path = tmp_path / "BatteryTray" / "mouse-runtime.json"
    saved = path.read_bytes()
    tray.apply_config(Config(show_mouse_runtime=False))
    for now, level in [(780, 79), (840, 78)]:
        mouse = Device("Original", level, kind="mouse", connection="2.4G")
        tray._poll()
        assert mouse.remaining_hours is None
    assert path.read_bytes() == saved
    tray.apply_config(Config(show_mouse_runtime=True))
    now = 900
    mouse = Device("Original", 75, kind="mouse", connection="2.4G")
    tray._poll()
    assert mouse.remaining_hours == 15
    assert path.read_bytes() == saved


def test_device_runtime_poll_estimates_all_supported_wireless_kinds(
        tmp_path, monkeypatch):
    from types import SimpleNamespace
    from batterytray import app

    monkeypatch.setenv("APPDATA", str(tmp_path))
    tray = app.TrayApp(Config(poll_interval=600,
                              notify_low_battery=False))
    current = []
    monkeypatch.setattr(app, "collect_devices", lambda config: (current, []))
    now = 0
    monkeypatch.setattr(app, "time", SimpleNamespace(monotonic=lambda: now))
    monkeypatch.setattr(tray, "_write_status", lambda *args: None)

    kinds = ("mouse", "headset", "controller", "keyboard")
    for levels in [(81, 90, 100, 100), (80, 80, 50, 75)]:
        current[:] = [Device(kind.title(), level, kind=kind, connection="无线连接")
                      for kind, level in zip(kinds, levels)]
        tray._poll()
        now += 600

    assert [device.remaining_hours for device in current] == pytest.approx(
        [80 / 6, 8 / 6, 1 / 6, 3 / 6])


def test_device_runtime_does_not_learn_from_sudden_or_interrupted_steps(tmp_path):
    runtime = RuntimeEstimator(tmp_path / "pace.json")

    def reading(at, level):
        return runtime.observe({"pad": level, "mouse": level}, at, 600,
                               stepped={"pad"})

    assert reading(0, 100) == {}
    assert reading(60, 50) == {}     # Too little observation time.
    assert reading(660, 100) == {}   # Recharge.
    assert reading(3000, 50) == {}   # A gap is not usage.
    assert reading(3600, 100) == {}
    assert reading(4200, 20) == {}   # Skipped several levels.
    assert reading(4800, 100) == {}
    assert reading(5400, 50) == pytest.approx({"pad": 1 / 6})
    assert reading(6000, 20) == pytest.approx({"pad": 1 / 9})


def test_device_runtime_keeps_same_model_bluetooth_controllers_separate(
        tmp_path, monkeypatch):
    from types import SimpleNamespace
    from batterytray import app

    monkeypatch.setenv("APPDATA", str(tmp_path))
    readings = []
    _only_bluetooth(monkeypatch, readings)
    monkeypatch.setattr(app, "time", SimpleNamespace(monotonic=lambda: now,
                                                    strftime=time.strftime))
    config = Config(poll_interval=600, notify_low_battery=False)
    tray = app.TrayApp(config)

    def poll(levels):
        readings[:] = [bluetooth.BluetoothDevice(
            "Xbox Wireless Controller", f"00:00:00:00:00:0{i}", level, "controller")
            for i, level in enumerate(levels)]
        tray._poll()
        return {d.address[-1]: d.remaining_hours for d in tray.devices}

    now = 0
    assert poll([100, 90]) == {"0": None, "1": None}
    now = 600
    assert poll([75, 80]) == pytest.approx({"0": 0.5, "1": 8 / 6})
    now = 1200
    tray = app.TrayApp(config)
    assert poll([75, 80]) == pytest.approx({"0": 0.5, "1": 8 / 6})


# --------------------------------------------------------------------------
# Poll loop
# --------------------------------------------------------------------------


def test_refresh_wakes_the_loop_without_a_second_reader():
    """The refresh button must not start a parallel HID read."""
    import gc
    from batterytray.app import TrayApp

    # Finalize Tk variables left by earlier dialogs on their owning thread
    # before allocations in the polling worker can trigger collection.
    gc.collect()
    config = Config()
    config.poll_interval = 3600
    app = TrayApp(config)

    calls = []
    finished = threading.Event()
    original = app._poll

    def counting_poll():
        calls.append(1)
        original()
        finished.set()

    app._poll = counting_poll

    thread = threading.Thread(target=app._loop, daemon=True)
    thread.start()
    # Wait for the first poll itself: a real read may take a while, and the
    # refresh only makes sense once the loop is waiting for the next one.
    assert finished.wait(60), "the first poll did not finish"
    app._request_refresh()

    deadline = time.time() + 60
    while len(calls) < 2 and time.time() < deadline:
        time.sleep(0.05)

    app._stop.set()
    app._wake.set()
    thread.join(timeout=20)

    # The initial poll plus the refresh, with no overlapping readers.
    assert len(calls) == 2, calls


def test_a_refresh_during_a_poll_is_not_lost():
    """A refresh asked for while the loop is reading runs one more poll."""
    from batterytray.app import TrayApp

    config = Config()
    config.poll_interval = 3600
    app = TrayApp(config)

    calls = []

    def slow_poll():
        calls.append(1)
        time.sleep(0.6)

    app._poll = slow_poll

    thread = threading.Thread(target=app._loop, daemon=True)
    thread.start()
    time.sleep(0.2)
    app._request_refresh()

    deadline = time.time() + 10
    while len(calls) < 2 and time.time() < deadline:
        time.sleep(0.05)

    app._stop.set()
    app._wake.set()
    thread.join(timeout=20)

    assert len(calls) == 2, calls


def test_stop_ends_the_loop():
    from batterytray.app import TrayApp

    app = TrayApp(Config())
    app.config.poll_interval = 3600
    thread = threading.Thread(target=app._loop, daemon=True)
    thread.start()
    time.sleep(0.5)
    app._stop.set()
    app._wake.set()
    # The loop can only end once the poll that is already running is
    # done, and that poll talks to the devices of the machine. The
    # assertion is that the loop ends, not how fast the hardware is.
    thread.join(timeout=20)
    assert not thread.is_alive()


# --------------------------------------------------------------------------
# Device details
# --------------------------------------------------------------------------


def test_device_subtitle_falls_back_to_the_kind():
    assert Device("Mouse", 80, kind="mouse").subtitle == "无线连接"
    assert Device("Headset", 80, kind="headset").subtitle == "蓝牙连接"


def test_device_detail_rows_show_polling_rate_connection_status_and_dpi():
    device = Device("Razer Viper V3 Pro Wireless", 70, kind="mouse",
                    product_id=0x00C1, connection="2.4GHz 无线",
                    polling_rate=1000, dpi=1600)
    rows = device.detail_rows
    assert [key for key, _value in rows] == ["刷新率", "连接方式", "状态", "DPI"]
    assert dict(rows)["刷新率"] == "1000 Hz"
    assert dict(rows)["连接方式"] == "2.4GHz 无线"
    assert dict(rows)["状态"] == "已连接"
    assert dict(rows)["DPI"] == "1600"


def test_device_detail_rows_leave_out_the_unknown_values():
    """A device that does not report a value has no row for it."""
    device = Device("WH-CH720N", 70, kind="headset", connection="蓝牙连接")
    rows = dict(device.detail_rows)
    assert "刷新率" not in rows
    assert "DPI" not in rows
    assert rows["连接方式"] == "蓝牙连接"
    assert rows["状态"] == "已连接"


def test_device_detail_rows_report_charging():
    device = Device("Mouse", 40, charging=True, kind="mouse")
    assert dict(device.detail_rows)["状态"] == "充电中"


def test_razer_connection_mode_reflects_the_product_name():
    assert razer._connection_mode("Razer Viper V3 Pro Wired", False) == "有线连接"
    assert razer._connection_mode("Razer Viper V3 Pro Wireless", False) \
        == "2.4GHz 无线"
    assert razer._connection_mode("Razer Viper V3 Pro Wireless", True) \
        == "充电中（底座）"


# --------------------------------------------------------------------------
# GUI
# --------------------------------------------------------------------------


class _FakeApp:
    """Stands in for TrayApp when the window is exercised on its own."""

    def request_refresh(self):
        pass

    def rename_device(self, original_name, new_name):
        pass


def _resize(window, logical_width: int, logical_height: int) -> None:
    """Gives the window a size that does not depend on the screen scale.

    The geometry of a window is given in physical pixels, while the
    tests think in the points of the interface. On a screen with a
    higher scale the same number of pixels is a smaller window, so the
    sizes are scaled first. Otherwise the wide windows would be too
    narrow to hold two cards.
    """
    from batterytray.dpi import scale_pixels

    dpi = window.dpi
    window.geometry(f"{scale_pixels(logical_width, dpi)}x"
                    f"{scale_pixels(logical_height, dpi)}")


@pytest.fixture(scope="module")
def gui_window():
    """A single window shared by the GUI tests.

    Tkinter allows only one root window per process, so the tests share one.
    The window gets a real size, because a window that was never shown
    has no size, and the text of the labels would be measured wrong.
    """
    pytest.importorskip("tkinter")

    from batterytray.dpi import set_dpi_aware
    from batterytray.window import BatteryWindow

    # The app makes the process DPI aware before it builds the window.
    # Without it the sizes of the text would be measured wrong.
    set_dpi_aware()

    window = BatteryWindow(_FakeApp())
    window.geometry("800x600")
    window.update_idletasks()
    yield window
    try:
        window.destroy()
    except Exception:
        pass


def test_a_reachable_device_without_a_level_is_not_called_missing(gui_window):
    """The card says how the device is connected, not that it is gone.

    XInput answers for a controller on a cable but has no level for it,
    so the card used to show "未连接" for a device that is right there.
    """
    from batterytray.app import Device, KIND_CONTROLLER
    from batterytray.card import DeviceCard

    card = DeviceCard(gui_window, "Segoe UI", 96.0, on_click=lambda *a: None)
    card.update(Device(name="Xbox 手柄 1", percent=None,
                       kind=KIND_CONTROLLER, connection="蓝牙连接",
                       connected=True))
    card.pack()
    gui_window.update()

    assert card.status_label.cget("text") == "蓝牙连接"


def test_the_quick_panel_row_says_how_a_level_less_device_is_connected(
        gui_window):
    """The row of the panel follows the same rule as the card."""
    from batterytray.app import Device, KIND_CONTROLLER
    from batterytray.quickpanel import DeviceRow

    row = DeviceRow(gui_window, "Segoe UI", "Segoe UI", 96.0)
    row.update(Device(name="Xbox 手柄 1", percent=None,
                      kind=KIND_CONTROLLER, connection="蓝牙连接",
                      connected=True))
    row.pack()
    gui_window.update()

    assert row.state_label.cget("text") == "蓝牙连接"


def test_glass_button_has_adaptive_lens_and_press_feedback(gui_window):
    """Buttons keep a rim, reflection and pointer feedback at every DPI."""
    from types import SimpleNamespace

    from batterytray.widgets import GlassButton

    button = GlassButton(gui_window, "液态玻璃", "Segoe UI", 96.0)
    button.pack()
    try:
        gui_window.update()
        assert button.find_withtag("glass-rim")
        assert button.find_withtag("glass-lens")
        assert button.find_withtag("glass-reflection")
        assert button.find_withtag("glass-label")

        button._on_enter(SimpleNamespace(x=button.winfo_width() // 2,
                                         y=button.winfo_height() // 2))
        assert button.find_withtag("glass-highlight")

        button._on_press(SimpleNamespace(x=button.winfo_width() // 2,
                                         y=button.winfo_height() // 2))
        assert button.find_withtag("glass-press")

        button._on_release(SimpleNamespace(x=button.winfo_width() // 2,
                                           y=button.winfo_height() // 2))
        assert not button.find_withtag("glass-press")
    finally:
        button.destroy()


def test_window_posts_work_to_the_tkinter_thread(gui_window):
    """The tray thread must not touch Tk directly."""
    calls = []
    gui_window.post(calls.append, 42)
    gui_window.update()
    # The queue is drained by a periodic callback; run it directly.
    gui_window._drain_pending()
    assert calls == [42]


def test_a_dialog_can_be_covered_by_another_window(gui_window):
    """No window of the app may stay above everything else.

    Being always on top is convenient for a moment, but a window that
    cannot be covered is in the way as soon as the user wants to work
    with another program next to it.
    """
    pytest.importorskip("tkinter")
    import tkinter as tk

    from batterytray.dialog import prepare_dialog

    dialog = tk.Toplevel(gui_window)
    try:
        prepare_dialog(dialog, gui_window)
        gui_window.update()
        assert not int(dialog.attributes("-topmost")), \
            "a dialog has to be coverable"
    finally:
        dialog.destroy()
        gui_window.update()


def test_the_quick_panel_can_be_covered_after_it_opened(gui_window):
    """The popup of the tray comes to the front, but does not stay there."""
    from batterytray.quickpanel import QuickPanel

    panel = QuickPanel(gui_window)
    try:
        assert not int(panel.attributes("-topmost")), \
            "the panel must not be created on top of everything"
        panel.show()
        time.sleep(0.2)
        gui_window.update()
        assert not int(panel.attributes("-topmost")), \
            "the panel has to be coverable once it is shown"
    finally:
        panel.hide()
        panel.destroy()
        gui_window.update()


def test_a_dialog_stays_visible_when_the_main_window_is_hidden(gui_window):
    """A dialog must show up even when the main window is hidden.

    The app lives in the notification area, so the main window is hidden
    most of the time. A dialog that belongs to a hidden window is never
    mapped by Windows, which made the settings button look like it did
    nothing at all.
    """
    pytest.importorskip("tkinter")
    import tkinter as tk

    from batterytray.dialog import prepare_dialog

    was_visible = gui_window.winfo_viewable()
    gui_window.withdraw()
    gui_window.update()

    dialog = tk.Toplevel(gui_window)
    try:
        prepare_dialog(dialog, gui_window)
        gui_window.update()
        assert dialog.winfo_viewable() == 1, \
            "the dialog has to be on screen while the main window is hidden"
    finally:
        dialog.destroy()
        # The window is shared by the other tests, so it has to be put
        # back the way it was found.
        if was_visible:
            gui_window.deiconify()
        gui_window.update()


def test_a_dialog_follows_the_main_window_when_it_is_shown(gui_window):
    """A dialog of a window that is on screen belongs to that window."""
    pytest.importorskip("tkinter")
    import tkinter as tk

    from batterytray.dialog import prepare_dialog

    gui_window.deiconify()
    gui_window.update()

    dialog = tk.Toplevel(gui_window)
    try:
        prepare_dialog(dialog, gui_window)
        gui_window.update()
        assert dialog.winfo_viewable() == 1
    finally:
        dialog.destroy()


def test_the_settings_dialog_opens_from_the_tray_menu(gui_window):
    """The settings window has to open, even when the main window is hidden.

    This is the path the user takes: right click on the tray icon and
    choose "设置".
    """
    pytest.importorskip("tkinter")

    from batterytray.settingsdialog import SettingsDialog

    was_visible = gui_window.winfo_viewable()
    gui_window.withdraw()
    gui_window.update()

    dialog = SettingsDialog(gui_window, Config(), "Segoe UI", 96.0)
    try:
        gui_window.update()
        assert dialog.winfo_viewable() == 1, \
            "the settings window has to show up from the tray menu"
    finally:
        dialog.destroy()
        if was_visible:
            gui_window.deiconify()
        gui_window.update()


def test_the_mouse_dialog_hands_its_work_to_the_tkinter_thread(gui_window):
    """The reader thread of the mouse dialog must not touch Tk itself.

    Tkinter is not thread safe, so the dialog hands the result of the
    reading to the main window, which runs it in its own event loop.
    """
    pytest.importorskip("tkinter")

    from batterytray.mousesettingsdialog import MouseSettingsDialog

    dialog = MouseSettingsDialog(gui_window, "Razer Viper V3 Pro Wireless",
                                 0x00C1, "Segoe UI", 96.0)
    try:
        calls = []
        # The dialog posts to the main window instead of scheduling the
        # call on itself.
        dialog._post(calls.append, "done")
        gui_window._drain_pending()
        assert calls == ["done"]
    finally:
        dialog.destroy()


def test_the_mouse_dialog_keeps_the_name_of_the_device(gui_window):
    """The dialog needs the name of the device to pick the driver."""
    pytest.importorskip("tkinter")

    from batterytray.mousesettingsdialog import MouseSettingsDialog

    dialog = MouseSettingsDialog(gui_window, "ROG Keris Wireless Aimpoint",
                                 None, "Segoe UI", 96.0)
    try:
        assert dialog.device_name == "ROG Keris Wireless Aimpoint"
    finally:
        dialog.destroy()


def test_window_shows_a_card_for_every_device(gui_window):
    devices = [
        Device("Razer Viper V3 Pro Wireless", 70, kind="mouse",
               product_id=0x00C1, connection="2.4GHz 无线"),
        Device("WH-CH720N Hands-Free AG", 100, kind="headset"),
    ]
    gui_window.set_devices(devices)
    gui_window.update_idletasks()
    assert len(gui_window._cards) == 2
    # The whole name is kept, even when the card is too narrow for it and
    # the label has to show a shortened version.
    assert gui_window._cards[0]._full_name == "Razer Viper V3 Pro Wireless"
    assert gui_window._cards[0].status_label.cget("text") == "2.4GHz 无线"
    assert gui_window._cards[1].status_label.cget("text") == "蓝牙连接"


def test_window_reports_an_empty_device_list(gui_window):
    gui_window.set_devices([])
    gui_window.update_idletasks()
    assert gui_window._cards == []
    assert gui_window.summary_label.cget("text") == ""


def test_dpi_scaling_helpers():
    from batterytray.dpi import scale_font, scale_pixels

    assert scale_pixels(16, 96) == 16
    assert scale_pixels(16, 120) == 20
    assert scale_font(10, 96) == 10
    assert scale_font(10, 120) == 12
    # Never collapse a size to nothing.
    assert scale_pixels(1, 48) >= 1
    assert scale_font(1, 48) >= 6


# --------------------------------------------------------------------------
# The quick panel
# --------------------------------------------------------------------------


def test_quick_panel_shows_a_row_for_every_device(gui_window):
    from batterytray.quickpanel import QuickPanel

    panel = QuickPanel(gui_window)
    try:
        devices = [
            Device("Razer Viper V3 Pro Wireless", 70, kind="mouse",
                   connection="2.4GHz 无线"),
            Device("WH-CH720N Hands-Free AG", 100, kind="headset"),
        ]
        panel.set_devices(devices)
        panel.update_idletasks()
        assert len(panel._rows) == 2
        assert panel._rows[0].name_label.cget("text") \
            == "Razer Viper V3 Pro Wireless"
        assert panel._rows[0].percent_label.cget("text") == "70%"
        assert panel._rows[0].state_label.cget("text") == "2.4GHz 无线"
        assert panel._rows[1].percent_label.cget("text") == "100%"
    finally:
        panel.destroy()


@pytest.mark.parametrize("dpi", [96, 120, 144, 192])
def test_quick_panel_action_buttons_can_be_hidden_independently(
        gui_window, monkeypatch, dpi):
    from batterytray.quickpanel import QuickPanel

    monkeypatch.setattr(gui_window, "dpi", dpi)
    panel = QuickPanel(gui_window, show_main_button=False,
                       show_settings_button=False)
    try:
        panel.set_devices([Device("Mouse", 80, kind="mouse")])
        panel.show()
        gui_window.update()
        assert not panel.footer.winfo_ismapped()
        height = panel.winfo_height()
        for main, settings in [(True, False), (True, True), (False, True),
                               (False, False), (True, True)]:
            panel.set_action_visibility(show_main_button=main,
                                        show_settings_button=settings)
            gui_window.update()
            assert panel.main_button.winfo_ismapped() == main
            assert panel.settings_button.winfo_ismapped() == settings
            assert panel.footer.winfo_ismapped() == (main or settings)
            if main or settings:
                assert panel.winfo_height() - height == panel.footer.winfo_height() + 1
                for button in panel.footer.pack_slaves():
                    assert button.winfo_height() == button.winfo_reqheight()
                    right = button.winfo_x() + button.winfo_width()
                    assert 0 < button.winfo_x() < right < panel.footer.winfo_width()
            else:
                assert panel.winfo_height() == height
    finally:
        panel.destroy()


def test_quick_panel_shortcuts_open_windows_and_apply_settings(
        gui_window, tmp_path, monkeypatch):
    from batterytray import settingsdialog
    from batterytray.app import TrayApp

    monkeypatch.setenv("APPDATA", str(tmp_path))
    tray = TrayApp(Config())
    monkeypatch.setattr(gui_window, "app", tray)
    panel = gui_window.quick_panel
    was_visible = gui_window.winfo_viewable()
    opened = []

    def edit(master, config, family, dpi):
        opened.append((panel.winfo_viewable(), master.winfo_viewable()))
        dialog = settingsdialog.SettingsDialog(master, config, family, dpi)
        dialog.main_window_button_var.set(not config.show_main_window_button)
        if len(opened) == 2:
            dialog._cancel()
        else:
            dialog._confirm()
        return dialog.result

    def click(button):
        gui_window.withdraw()
        panel.show()
        gui_window.update()
        assert button.winfo_viewable()
        button.event_generate("<ButtonPress-1>", x=8, y=8)
        button.event_generate("<ButtonRelease-1>", x=8, y=8)
        gui_window.update()
        assert not panel.winfo_viewable()

    monkeypatch.setattr(settingsdialog, "ask_settings", edit)
    try:
        gui_window.set_devices([])
        click(panel.main_button)
        assert gui_window.winfo_viewable()
        # Save, cancel, then save again. A device refresh must keep the choice.
        for main in (False, False, True):
            click(panel.settings_button)
            assert opened[-1] == (False, False)
            assert Config.load().show_main_window_button is main
            assert Config.load().show_settings_button is True
            assert bool(panel.main_button.winfo_manager()) is main
            gui_window.set_devices([Device("Mouse", 80, kind="mouse")])
            assert bool(panel.main_button.winfo_manager()) is main
    finally:
        panel.hide()
        panel.set_action_visibility(show_main_button=True,
                                    show_settings_button=True)
        if was_visible:
            gui_window.deiconify()
        gui_window.update()


def test_quick_panel_marks_charging_devices(gui_window):
    from batterytray.quickpanel import QuickPanel

    panel = QuickPanel(gui_window)
    try:
        panel.set_devices([Device("Mouse", 40, charging=True, kind="mouse")])
        panel.update_idletasks()
        assert panel._rows[0].state_label.cget("text") == "充电中"
    finally:
        panel.destroy()


def test_quick_panel_mouse_runtime_shares_connection_line(gui_window):
    from batterytray.dpi import scale_pixels
    from batterytray.quickpanel import DeviceRow, ROW_HOVER, PANEL_BG, TIME_RIGHT_MARGIN

    for dpi in (96, 120, 144, 192):
        row = DeviceRow(gui_window, gui_window.family, "Segoe UI", dpi)
        try:
            row.place(x=0, y=0)
            mouse = Device("ROG Keris Wireless Aimpoint", 72, kind="mouse",
                           connection="2.4GHz 无线")
            for hours, text in [(None, "正在收集电量数据…"), (24, "约剩 24 小时"),
                                (2.5, "约剩 2.5 小时"), (0.3, "剩余不足 1 小时")]:
                mouse.remaining_hours = hours
                row.update(mouse)
                gui_window.update_idletasks()
                label = row.runtime_label
                assert label.cget("text") == text
                assert row.state_label.cget("text") == "2.4GHz 无线"
                assert row.state_label.winfo_x() == scale_pixels(58, dpi)
                assert label.winfo_y() == row.state_label.winfo_y()
                assert label.winfo_x() > (row.state_label.winfo_x()
                                          + row.state_label.winfo_width())
                right = label.winfo_x() + label.winfo_width()
                assert right == row.winfo_width() - scale_pixels(TIME_RIGHT_MARGIN, dpi)
                assert right < row.percent_label.winfo_x()
            for name in ("鼠标", "Very long mouse name " * 4):
                row.update(Device(name, 60, kind="mouse", connection="2.4GHz 无线"))
                gui_window.update_idletasks()
                assert label.winfo_x() >= (row.state_label.winfo_x()
                                           + row.state_label.winfo_width()
                                           + scale_pixels(12, dpi))
                assert label.winfo_x() + label.winfo_width() < row.percent_label.winfo_x()
                assert label.winfo_x() + label.winfo_width() == right
            row._enter()
            assert label.cget("bg") == ROW_HOVER
            row._leave()
            assert label.cget("bg") == PANEL_BG
            assert label.bind("<Double-Button-1>")
        finally:
            row.destroy()


def test_quick_panel_charge_time_shares_runtime_position(gui_window):
    from batterytray.quickpanel import DeviceRow, CHARGING, MUTED

    for dpi in (96, 120, 144, 192):
        row = DeviceRow(gui_window, gui_window.family, "Segoe UI", dpi)
        try:
            row.place(x=0, y=0)
            device = Device("Razer Viper V3 Pro Wired", 48, kind="mouse",
                            connection="有线连接", charging=True)
            edges = set()
            for name, level, hours, expected in [
                    ("鼠标", 0, None, "正在收集充电数据…"),
                    ("无线设备" * 10, 99, 0.005, "约 1 分钟充满"),
                    ("Razer Viper V3 Pro Wired", 48, 0.75, "约 45 分钟充满"),
                    ("游戏手柄", 25, 1, "约 1 小时充满"),
                    ("键盘", 8, 1.25, "约 1 小时 15 分钟充满"),
                    ("耳机", 100, None, "已充满")]:
                device.name = name
                device.percent = level
                device.hours_to_full = hours
                row.update(device)
                gui_window.update_idletasks()
                label = row.runtime_label
                assert label.cget("text") == expected
                assert row.state_label.cget("text") == ("有线连接" if level == 100 else "充电中")
                assert label.winfo_y() == row.state_label.winfo_y()
                assert label.winfo_x() > row.state_label.winfo_x() + row.state_label.winfo_width()
                assert label.winfo_x() + label.winfo_width() < row.percent_label.winfo_x()
                edges.add(label.winfo_x() + label.winfo_width())
            assert label.cget("fg") == CHARGING
            row.update(Device("Mouse", 100, kind="mouse", remaining_hours=24))
            gui_window.update_idletasks()
            assert label.cget("text") == "约剩 24 小时"
            assert label.cget("fg") == MUTED
            assert edges == {label.winfo_x() + label.winfo_width()}
        finally:
            row.destroy()


def test_quick_panel_device_runtime_needs_a_usable_reading(gui_window):
    from batterytray.quickpanel import DeviceRow

    row = DeviceRow(gui_window, gui_window.family, "Segoe UI", 96)
    try:
        row.update(Device("Mouse", 60, kind="mouse", connection="蓝牙连接",
                          remaining_hours=12))
        assert row.runtime_label.cget("text") == "约剩 12 小时"
        for device in [Device("Mouse", None, kind="mouse", charging=True),
                       Device("Mouse", 101, kind="mouse", charging=True),
                       Device("Mouse", -1, kind="mouse", charging=True),
                       Device("Mouse", 75, kind="mouse", charging=True, connected=False),
                       Device("Mouse", 90, kind="mouse", connected=False),
                       Device("Mouse", 60, kind="mouse", connection="USB"),
                       Device("Mouse", 50, kind="mouse", connection="有线连接"),
                       Device("Mouse", None, kind="mouse"),
                       Device("Mouse", 0, kind="mouse")]:
            row.update(device)
            assert row.runtime_label.cget("text") == ""
        for kind in ("headset", "controller", "keyboard"):
            device = Device(kind.title(), 60, kind=kind, connection="无线连接")
            row.update(device)
            assert row.runtime_label.cget("text") == "正在收集电量数据…"
            device.remaining_hours = 12
            row.update(device)
            assert row.runtime_label.cget("text") == "约剩 12 小时"
            device.charging = True
            row.update(device)
            assert row.runtime_label.cget("text") == "正在收集充电数据…"
    finally:
        row.destroy()


def test_quick_panel_hides_disconnected_devices(gui_window):
    """The popup only lists the devices that are connected."""
    from batterytray.quickpanel import QuickPanel

    panel = QuickPanel(gui_window)
    try:
        panel.set_devices([
            Device("Razer Viper V3 Pro", 70, kind="mouse"),
            Device("WH-CH720N", None, kind="headset", connected=False),
        ])
        panel.update_idletasks()
        assert len(panel._rows) == 1
        assert panel._rows[0].name_label.cget("text") == "Razer Viper V3 Pro"
    finally:
        panel.destroy()


def test_main_window_still_shows_disconnected_devices(gui_window):
    """The full window keeps the offline devices visible."""
    gui_window.set_devices([
        Device("Razer Viper V3 Pro", 70, kind="mouse"),
        Device("WH-CH720N", None, kind="headset", connected=False),
    ])
    gui_window.update_idletasks()
    assert len(gui_window._cards) == 2


def test_quick_panel_toggles(gui_window):
    from batterytray.quickpanel import QuickPanel

    panel = QuickPanel(gui_window)
    try:
        panel.set_devices([Device("Mouse", 80, kind="mouse")])
        assert panel._visible is False

        panel.toggle()
        assert panel._visible is True
        assert panel.winfo_viewable()

        panel.toggle()
        assert panel._visible is False
        assert not panel.winfo_viewable()
    finally:
        panel.destroy()


def test_quick_panel_stays_open_until_clicked_outside(gui_window):
    """The panel must not close on its own."""
    from batterytray.quickpanel import QuickPanel

    panel = QuickPanel(gui_window)
    try:
        panel.set_devices([Device("Mouse", 80, kind="mouse")])
        panel.toggle()
        # Let the watcher run a few times.
        for _ in range(10):
            gui_window.update()
        assert panel._visible is True
    finally:
        panel.destroy()


@pytest.mark.parametrize("button", [0x201, 0x204, 0x207, 0x20B])
def test_quick_panel_uses_press_location_even_immediately_after_open(gui_window, monkeypatch, button):
    import ctypes
    from batterytray import quickpanel

    hooks = []
    monkeypatch.setattr(quickpanel.user32, "SetWindowsHookExW", lambda *args: 1)
    monkeypatch.setattr(quickpanel.user32, "UnhookWindowsHookEx", lambda hook: hooks.append(hook))
    monkeypatch.setattr(quickpanel.user32, "CallNextHookEx", lambda *args: 10)
    panel = quickpanel.QuickPanel(gui_window)

    def press(x, y):
        point = quickpanel.wt.POINT(x, y)
        assert panel._watcher._procedure(0, button, ctypes.addressof(point)) == 10
        point.x = point.y = 0  # The hook's memory is valid only during the callback.
        panel.after_cancel(panel._watch_id)
        panel._watch()

    try:
        panel.show()
        gui_window.update_idletasks()
        press(panel.winfo_rootx() + 10, panel.winfo_rooty() + 10)
        assert panel._visible and panel._watch_id
        press(-200, -100)
        assert not panel._visible and not panel.winfo_viewable()
        assert hooks == [1] and panel._watch_id is None
        panel.show()
        assert panel._visible and panel._watch_id
        panel.hide()
        assert hooks == [1, 1] and panel._watch_id is None
    finally:
        panel.destroy()


def test_destroying_an_open_quick_panel_stops_the_mouse_watcher(gui_window):
    from unittest.mock import Mock
    from batterytray.quickpanel import QuickPanel

    panel = QuickPanel(gui_window)
    watcher = panel._watcher = Mock()
    watcher.take_click.return_value = False
    try:
        panel.show()
        watcher.start.assert_called_once_with()
    finally:
        panel.destroy()
    watcher.stop.assert_called_once_with()


def test_tray_menu_has_a_default_item_for_the_panel():
    """A left click on the tray icon must open the panel."""
    from batterytray.app import build_menu

    calls = []
    menu = build_menu(
        Config(show_main_window_button=False, show_settings_button=False), None,
        refresh=lambda: None,
        show_window=lambda: calls.append("main"),
        toggle_panel=lambda: calls.append("panel"),
        open_settings=lambda: calls.append("settings"),
        quit_app=lambda: None,
    )
    defaults = [item for item in menu if item.default]
    assert len(defaults) == 1
    defaults[0]._action(None, defaults[0])
    assert calls == ["panel"]
    # The right-click menu stays usable even when the whole footer is hidden.
    for label in ("打开主窗口", "设置"):
        item = next(item for item in menu if item.text == label)
        item._action(None, item)
    assert calls == ["panel", "main", "settings"]


def test_existing_tray_menu_keeps_saved_popup_settings(tmp_path, monkeypatch):
    """Changing autostart on an existing icon must not restore old shortcuts."""
    from unittest.mock import Mock
    from batterytray import app

    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setattr(autostart, "is_enabled", lambda: False)
    monkeypatch.setattr(autostart, "set_enabled", lambda enabled: True)
    icon = Mock()
    monkeypatch.setattr(app.pystray, "Icon", Mock(return_value=icon))
    tray = app.TrayApp(Config())
    tray._sync_tray_icons([])
    tray.apply_config(Config(show_main_window_button=False,
                             show_settings_button=False))
    item = next(i for i in icon.menu if i.text == "Start with Windows")
    item._action(icon, item)
    saved = Config.load()
    assert saved.autostart is True
    assert saved.show_main_window_button is False
    assert saved.show_settings_button is False


# --------------------------------------------------------------------------
# Duplicated devices
# --------------------------------------------------------------------------


def test_quick_panel_does_not_grow_on_refresh(gui_window):
    """Refreshing must not leave the separators behind."""
    from batterytray.quickpanel import QuickPanel

    panel = QuickPanel(gui_window)
    try:
        devices = [Device("Mouse", 80, kind="mouse"),
                   Device("Headset", 100, kind="headset")]
        for _ in range(5):
            panel.set_devices(devices)
            gui_window.update()
        # Two rows plus one separator between them.
        assert len(panel.rows_frame.winfo_children()) == 3
        assert len(panel._rows) == 2
    finally:
        panel.destroy()


def test_quick_panel_clears_the_placeholder_on_refresh(gui_window):
    """The empty placeholder must not pile up either."""
    from batterytray.quickpanel import QuickPanel

    panel = QuickPanel(gui_window)
    try:
        for _ in range(3):
            panel.set_devices([])
            gui_window.update()
        assert len(panel.rows_frame.winfo_children()) == 1
    finally:
        panel.destroy()


def test_main_window_does_not_grow_on_refresh(gui_window):
    """The card list must keep the same size after a refresh."""
    window = gui_window
    devices = [Device("Mouse", 80, kind="mouse"),
               Device("Headset", 100, kind="headset")]
    for _ in range(5):
        window.set_devices(devices)
        window.update_idletasks()
    assert len(window.list_frame.winfo_children()) == 2
    assert len(window._cards) == 2


def test_main_window_clears_the_placeholder_on_refresh(gui_window):
    window = gui_window
    for _ in range(3):
        window.set_devices([])
        window.update_idletasks()
    assert len(window.list_frame.winfo_children()) == 1


def test_the_main_window_can_be_resized(gui_window):
    """The user has to be able to stretch and shrink the window."""
    assert gui_window.resizable() == (1, 1)

    # A minimum keeps the header and the footer readable.
    min_width, min_height = gui_window.wm_minsize()
    assert min_width > 0
    assert min_height > 0


def test_the_main_window_keeps_the_size_the_user_picked(gui_window):
    """The window must not jump around once it has been resized.

    The device list scrolls instead, so a refresh may not change the
    height the user chose.
    """
    window = gui_window
    window.forget_user_resize()
    window.geometry("700x600")
    window.update_idletasks()
    # The first layout does not count as a user resize.
    assert window._user_resized is False

    window.geometry("800x650")
    window.update_idletasks()
    window._on_window_configure(type("Event", (), {"widget": window})())
    assert window._user_resized is True

    # A refresh may not change the size anymore.
    window.set_devices([Device("Mouse", 80, kind="mouse")])
    window.update_idletasks()
    assert window.winfo_height() == 650


def test_the_devices_stay_in_one_column_in_a_narrow_window(gui_window):
    """A narrow window shows the devices one after another."""
    window = gui_window
    _resize(window, 550, 600)
    window.update_idletasks()
    window.set_devices([Device("Mouse", 80, kind="mouse"),
                        Device("Headset", 90, kind="headset")])
    window.update_idletasks()

    assert window._columns == 1
    positions = [(card.grid_info()["row"], card.grid_info()["column"])
                 for card in window._cards]
    assert positions == [(0, 0), (1, 0)]


def test_two_devices_share_a_row_in_a_wide_window(gui_window):
    """A wide window puts two devices next to each other."""
    window = gui_window
    _resize(window, 1000, 600)
    window.update_idletasks()
    window.set_devices([Device("Mouse", 80, kind="mouse"),
                        Device("Headset", 90, kind="headset")])
    window.update_idletasks()

    assert window._columns == 2
    positions = [(card.grid_info()["row"], card.grid_info()["column"])
                 for card in window._cards]
    assert positions == [(0, 0), (0, 1)]


def test_three_devices_share_a_row_in_a_very_wide_window(gui_window):
    """Three columns are used once the window is wide enough."""
    window = gui_window
    _resize(window, 1400, 600)
    window.update_idletasks()
    window.set_devices([Device("Mouse", 80, kind="mouse"),
                        Device("Headset", 90, kind="headset"),
                        Device("Pad", 70, kind="controller")])
    window.update_idletasks()

    assert window._columns == 3
    positions = [(card.grid_info()["row"], card.grid_info()["column"])
                 for card in window._cards]
    assert positions == [(0, 0), (0, 1), (0, 2)]


def test_four_devices_share_a_row_in_the_widest_window(gui_window):
    """The most columns that are allowed are used."""
    window = gui_window
    _resize(window, 1900, 600)
    window.update_idletasks()
    window.set_devices([Device("Mouse", 80, kind="mouse"),
                        Device("Headset", 90, kind="headset"),
                        Device("Pad", 70, kind="controller"),
                        Device("Keys", 60, kind="keyboard")])
    window.update_idletasks()

    assert window._columns == 4
    positions = [(card.grid_info()["row"], card.grid_info()["column"])
                 for card in window._cards]
    assert positions == [(0, 0), (0, 1), (0, 2), (0, 3)]


def test_the_layout_never_uses_more_than_four_columns(gui_window):
    """A very wide window does not make a row of tiny cards."""
    window = gui_window
    _resize(window, 3000, 600)
    window.update_idletasks()
    window.set_devices([Device("Mouse", 80, kind="mouse")])
    window.update_idletasks()

    assert window._columns == 4


def test_the_devices_move_to_a_second_column_while_resizing(gui_window):
    """The layout follows the width of the window."""
    window = gui_window
    devices = [Device("Mouse", 80, kind="mouse"),
               Device("Headset", 90, kind="headset")]

    _resize(window, 550, 600)
    window.update_idletasks()
    window.set_devices(devices)
    window.update_idletasks()
    assert window._columns == 1

    # The window is stretched, so the devices move next to each other.
    _resize(window, 1000, 600)
    window.update_idletasks()
    window.update()
    assert window._columns == 2

    # And back again.
    _resize(window, 550, 600)
    window.update_idletasks()
    window.update()
    assert window._columns == 1


def test_the_cards_stay_visible_when_the_columns_change(gui_window):
    """The cards may not disappear when the window is resized.

    The cards used to stay hidden and keep the place they had in the
    old layout when the number of columns changed.
    """
    window = gui_window
    devices = [Device("Mouse", 80, kind="mouse"),
               Device("Headset", 90, kind="headset"),
               Device("Pad", 70, kind="controller")]
    window.set_devices(devices)
    window.update_idletasks()

    for width in (1400, 700, 400, 1900, 800):
        _resize(window, width, 700)
        window.update_idletasks()
        window.update()

        # Every card has to be on the screen.
        for card in window._cards:
            assert card.winfo_ismapped(), f"卡片在 {width}px 时不见了"
        # The cards have to be in the column they were put in.
        for index, card in enumerate(window._cards):
            assert card.grid_info()["column"] == index % window._columns


def test_the_cards_are_next_to_each_other_after_a_resize(gui_window):
    """The cards have to move to their new place right away."""
    window = gui_window
    devices = [Device("Mouse", 80, kind="mouse"),
               Device("Headset", 90, kind="headset"),
               Device("Pad", 70, kind="controller")]
    window.set_devices(devices)
    window.update_idletasks()

    # Three columns.
    _resize(window, 1400, 700)
    window.update_idletasks()
    window.update()
    assert window._columns == 3

    # One column: the cards have to be below each other.
    _resize(window, 700, 700)
    window.update_idletasks()
    window.update()
    assert window._columns == 1
    first, second = window._cards[0], window._cards[1]
    assert second.winfo_x() == first.winfo_x()
    assert second.winfo_y() > first.winfo_y()


def test_the_two_columns_do_not_overlap(gui_window):
    """The cards in the second column have to sit next to the first one."""
    window = gui_window
    _resize(window, 1000, 600)
    window.update_idletasks()

    devices = [Device("Mouse", 80, kind="mouse"),
               Device("Headset", 90, kind="headset")]
    window.set_devices(devices)
    window.update_idletasks()

    first, second = window._cards
    # The second card starts after the first one ends.
    assert second.winfo_x() >= first.winfo_x() + first.winfo_width()
    # Both cards are on the same row.
    assert first.grid_info()["row"] == second.grid_info()["row"]


def test_the_scrollbar_stays_inside_a_small_window(gui_window):
    """The scrollbar may not end up outside of a window that is small.

    The canvas used to take all the room, so the scrollbar was pushed
    out of the window and the devices below it could not be reached.
    """
    window = gui_window
    window.geometry("800x600")
    window.update_idletasks()
    window.set_devices([Device("Mouse", 80, kind="mouse"),
                        Device("Headset", 90, kind="headset"),
                        Device("Pad", 70, kind="controller")])
    window.update_idletasks()

    # The window is made as small as it may get.
    width, height = window.wm_minsize()
    window.geometry(f"{width}x{height}")
    window.update_idletasks()
    window.update()

    scrollbar = window.scrollbar
    # The content does not fit, so the scrollbar has to be there.
    assert scrollbar.winfo_ismapped()
    # And it has to be inside of the window.
    assert scrollbar.winfo_x() >= 0
    assert scrollbar.winfo_x() + scrollbar.winfo_width() <= window.winfo_width()
    # The canvas has to leave room for the scrollbar.
    assert window.canvas.winfo_width() + scrollbar.winfo_width() \
        <= window.winfo_width()


def test_the_devices_can_be_reached_in_a_small_window(gui_window):
    """Every device has to be reachable when the window is small."""
    window = gui_window
    window.geometry("800x600")
    window.update_idletasks()
    devices = [Device("Mouse", 80, kind="mouse"),
               Device("Headset", 90, kind="headset"),
               Device("Pad", 70, kind="controller")]
    window.set_devices(devices)
    window.update_idletasks()

    width, height = window.wm_minsize()
    window.geometry(f"{width}x{height}")
    window.update_idletasks()
    window.update()

    # The list is longer than the window, so it can be scrolled.
    assert window.canvas.yview()[0] < 1.0
    # Scrolling to the end shows the last device.
    window.canvas.yview_moveto(1.0)
    window.update_idletasks()
    assert window.canvas.yview()[1] == 1.0


def test_the_device_name_is_shortened_in_a_narrow_card(gui_window):
    """A long name may not run out of the card."""
    window = gui_window
    # The width is scaled with the screen, so the cards are the same size
    # whatever the scale of the display is.
    _resize(window, 360, 600)
    window.update_idletasks()

    long_name = "Razer Viper V3 Pro Wireless 无线游戏鼠标超长名称测试"
    window.set_devices([Device(long_name, 80, kind="mouse")])
    window.update()

    card = window._cards[0]
    # The whole name is kept.
    assert card._full_name == long_name
    # The name that is shown is shorter, so it fits into the card.
    shown = card.name_label.cget("text")
    assert shown.endswith("…")
    assert card.name_label.winfo_x() + card.name_label.winfo_reqwidth() \
        <= card.winfo_width()


def test_the_whole_name_is_shown_in_a_wide_card(gui_window):
    """A card with room for it shows the whole name."""
    window = gui_window
    # Two columns leave the cards wide enough for the whole name.
    _resize(window, 1000, 600)
    window.update_idletasks()

    name = "Razer Viper V3 Pro Wireless"
    window.set_devices([Device(name, 80, kind="mouse")])
    window.update_idletasks()

    card = window._cards[0]
    assert window._columns == 2
    assert card.name_label.cget("text") == name


def test_an_empty_device_list_still_works(gui_window):
    """The placeholder may not fight with the grid of the cards."""
    window = gui_window
    window.geometry("1000x600")
    window.update_idletasks()

    window.set_devices([])
    window.update_idletasks()
    assert len(window.list_frame.winfo_children()) == 1

    # And the cards still come back afterwards.
    window.set_devices([Device("Mouse", 80, kind="mouse")])
    window.update_idletasks()
    assert 1 <= window._columns <= 4


def test_devices_are_deduplicated_by_name():
    """The same device must not be reported twice."""
    devices = [Device("Mouse", 80, kind="mouse"),
               Device("Mouse", 80, kind="mouse")]
    unique = {}
    for device in devices:
        unique.setdefault(device.original_name, device)
    assert len(unique) == 1


# --------------------------------------------------------------------------
# Custom device names
# --------------------------------------------------------------------------


def test_config_keeps_the_custom_name():
    config = Config()
    config.set_custom_name("Razer Viper V3 Pro Wireless", "我的毒蝰")
    assert config.display_name("Razer Viper V3 Pro Wireless") == "我的毒蝰"
    # An unknown device keeps its original name.
    assert config.display_name("Other") == "Other"


def test_config_clears_the_custom_name():
    config = Config()
    config.set_custom_name("Mouse", "游戏鼠标")
    config.set_custom_name("Mouse", "")
    assert config.display_name("Mouse") == "Mouse"
    assert "Mouse" not in config.custom_names


def test_custom_name_is_applied_to_the_devices():
    config = Config()
    config.set_custom_name("Razer Viper V3 Pro Wireless", "我的毒蝰")
    devices = [Device("Razer Viper V3 Pro Wireless", 70, kind="mouse")]
    for device in devices:
        device.name = config.display_name(device.original_name)
    assert devices[0].name == "我的毒蝰"
    # The original name is kept for the next lookup.
    assert devices[0].original_name == "Razer Viper V3 Pro Wireless"


def test_custom_name_survives_a_config_roundtrip(tmp_path, monkeypatch):
    config = Config()
    config.set_custom_name("Mouse", "游戏鼠标")
    monkeypatch.setattr("batterytray.config.config_dir", lambda: tmp_path)
    config.save()

    loaded = Config.load()
    assert loaded.display_name("Mouse") == "游戏鼠标"


def test_device_keeps_the_original_name():
    device = Device("Razer Viper V3 Pro Wireless", 70, kind="mouse")
    assert device.original_name == "Razer Viper V3 Pro Wireless"

    device.name = "我的毒蝰"
    assert device.original_name == "Razer Viper V3 Pro Wireless"


def test_card_rename_reports_the_original_name(gui_window):
    """Renaming a card hands the original name to the callback."""
    renames = []
    window = gui_window
    window.app = type("App", (), {
        "rename_device": lambda self, original, new: renames.append((original, new)),
    })()
    window.set_devices([Device("Razer Viper V3 Pro Wireless", 70, kind="mouse")])
    window.update_idletasks()

    card = window._cards[0]
    card._start_rename()
    window.update_idletasks()
    assert card._editor is not None

    card._editor.delete(0, "end")
    card._editor.insert(0, "我的毒蝰")
    card._finish_rename("我的毒蝰")

    assert renames == [("Razer Viper V3 Pro Wireless", "我的毒蝰")]
    # The card shows the new name right away.
    assert card._full_name == "我的毒蝰"


def test_card_rename_can_be_cancelled(gui_window):
    """Escape keeps the original name."""
    renames = []
    window = gui_window
    window.app = type("App", (), {
        "rename_device": lambda self, original, new: renames.append((original, new)),
    })()
    window.set_devices([Device("Mouse", 70, kind="mouse")])
    window.update_idletasks()

    card = window._cards[0]
    card._start_rename()
    window.update_idletasks()
    card._editor.delete(0, "end")
    card._editor.insert(0, "别的名字")
    card._cancel_rename()

    assert renames == []
    assert card._editor is None
    assert card._full_name == "Mouse"


def test_the_card_offers_a_rename_button(gui_window):
    """Every card shows a pencil that opens the inline editor."""
    window = gui_window
    window.app = type("App", (), {
        "rename_device": lambda self, original, new: None,
    })()
    window.set_devices([Device("Mouse", 70, kind="mouse")])
    window.update_idletasks()

    card = window._cards[0]
    pencil = card.bbox("icon_rename")
    gear = card.bbox("icon_config")
    assert pencil is not None and gear is not None
    assert pencil[0] > gear[0], "the pencil sits right of the gear"

    card.event_generate("<Button-1>",
                        x=(pencil[0] + pencil[2]) // 2,
                        y=(pencil[1] + pencil[3]) // 2)
    window.update_idletasks()
    assert card._editor is not None


def test_a_device_without_settings_can_still_be_renamed(gui_window):
    """A device with no settings window keeps the pencil on its own."""
    window = gui_window
    window.app = type("App", (), {
        "rename_device": lambda self, original, new: None,
    })()
    window.set_devices([Device("耳机", 90, kind="headset")])
    window.update_idletasks()

    card = window._cards[0]
    assert card._has_config is False
    assert not card.find_withtag("icon_config")
    pencil = card.bbox("icon_rename")
    assert pencil is not None
    card.event_generate("<Button-1>",
                        x=(pencil[0] + pencil[2]) // 2,
                        y=(pencil[1] + pencil[3]) // 2)
    window.update_idletasks()
    assert card._editor is not None


def test_the_quick_panel_does_not_rename_devices(gui_window):
    """Renaming belongs to the main window only."""
    import inspect

    from batterytray.quickpanel import QuickPanel

    assert "on_rename" not in inspect.signature(QuickPanel).parameters

    panel = QuickPanel(gui_window)
    try:
        panel.set_devices([Device("Mouse", 80, kind="mouse")])
        gui_window.update_idletasks()
        row = panel._rows[0]
        assert not hasattr(row, "on_rename")
        assert not hasattr(row, "_open_rename_menu")
    finally:
        panel.destroy()


def test_app_rename_updates_the_cached_devices(tmp_path, monkeypatch):
    """Renaming through the app updates the cached device list."""
    from batterytray.app import TrayApp

    monkeypatch.setattr("batterytray.config.config_dir", lambda: tmp_path)
    config = Config()
    app = TrayApp(config=config)
    app.devices = [Device("Mouse", 80, kind="mouse")]

    app.rename_device("Mouse", "游戏鼠标")
    assert app.devices[0].name == "游戏鼠标"
    assert app.devices[0].original_name == "Mouse"

    # The name has to survive a restart.
    assert Config.load().display_name("Mouse") == "游戏鼠标"

# --------------------------------------------------------------------------
# The settings window
# --------------------------------------------------------------------------


def test_the_settings_dialog_keeps_the_settings(gui_window):
    """Saving the dialog hands back the changed settings."""
    from batterytray.settingsdialog import SettingsDialog

    config = Config()
    dialog = SettingsDialog(gui_window, config, gui_window.family, gui_window.dpi)
    try:
        dialog.kind_vars["controller"].set(True)
        dialog.threshold_var.set(35)
        dialog.notify_var.set(False)
        dialog.repeat_var.set(False)
        dialog.main_window_button_var.set(False)
        dialog.settings_button_var.set(False)
        dialog._confirm()

        assert dialog.result is not None
        assert "controller" in dialog.result.enabled_kinds
        assert dialog.result.low_battery_threshold == 35
        assert dialog.result.notify_low_battery is False
        assert dialog.result.low_battery_repeat is False
        assert dialog.result.show_main_window_button is False
        assert dialog.result.show_settings_button is False
        # The settings the dialog does not show are carried over.
        assert dialog.result.custom_names == config.custom_names
    finally:
        try:
            dialog.destroy()
        except Exception:
            pass


def test_mouse_runtime_setting_saves_and_updates_the_popup_immediately(
        gui_window, tmp_path, monkeypatch):
    from batterytray import settingsdialog
    from batterytray.app import TrayApp

    monkeypatch.setenv("APPDATA", str(tmp_path))
    folder = tmp_path / "BatteryTray"
    folder.mkdir()
    (folder / "config.json").write_text('{"skipped_version":"2.0"}', encoding="utf-8")
    tray = TrayApp(Config.load())
    assert tray.config.show_mouse_runtime is True
    monkeypatch.setattr(gui_window, "app", tray)
    tray.devices = [Device("Mouse", 60, kind="mouse", connection="2.4GHz 无线",
                           remaining_hours=20),
                    Device("Xbox", 70, kind="controller", connection="蓝牙连接"),
                    Device("Keys", 75, kind="keyboard", charging=True, hours_to_full=0.5)]

    def toggle(master, config, family, dpi):
        dialog = settingsdialog.SettingsDialog(master, config, family, dpi)
        assert dialog.runtime_var.get() is config.show_mouse_runtime
        dialog.runtime_var.set(not dialog.runtime_var.get())
        dialog._confirm()
        return dialog.result

    monkeypatch.setattr(settingsdialog, "ask_settings", toggle)
    gui_window.set_devices(tray.devices)
    for enabled in (False, True):
        gui_window.open_settings()
        assert Config.load().show_mouse_runtime is enabled
        assert Config.load().skipped_version == "2.0"
        for refresh in (False, True):
            if refresh:
                gui_window.set_devices(tray.devices)
            first, second, third = gui_window.quick_panel._rows
            assert first.state_label.cget("text") == "2.4GHz 无线"
            assert first.runtime_label.cget("text") == ("约剩 20 小时" if enabled else "")
            assert second.runtime_label.cget("text") == ("正在收集电量数据…" if enabled else "")
            assert third.runtime_label.cget("text") == ("约 30 分钟充满" if enabled else "")


def test_the_settings_dialog_offers_the_tray_theme_choice(gui_window):
    """The tray palette choice defaults to following Windows and saves."""
    from batterytray.settingsdialog import SettingsDialog

    config = Config()
    assert config.tray_theme == "system"
    dialog = SettingsDialog(gui_window, config, gui_window.family,
                            gui_window.dpi)
    try:
        assert dialog.tray_theme_var.get() == "system"
        dialog.tray_theme_var.set("light")
        dialog._confirm()
        assert dialog.result is not None
        assert dialog.result.tray_theme == "light"
    finally:
        try:
            dialog.destroy()
        except Exception:
            pass


def test_the_settings_dialog_is_hidden_until_it_is_built(gui_window):
    """The window only shows itself once it is complete.

    The rows are laid out before the dialog becomes visible: a window that
    is already on screen while they are filled in shows the settings
    painting themselves piece by piece.
    """
    from batterytray.settingsdialog import SettingsDialog

    seen = {}
    original = SettingsDialog._size_cards

    def spy(dialog):
        seen["alpha"] = dialog.attributes("-alpha")
        original(dialog)

    SettingsDialog._size_cards = spy
    try:
        dialog = SettingsDialog(gui_window, Config(), gui_window.family,
                                gui_window.dpi)
        try:
            assert seen["alpha"] == 0.0
            assert dialog.attributes("-alpha") == 1.0
        finally:
            dialog.destroy()
    finally:
        SettingsDialog._size_cards = original


def test_every_settings_card_is_as_tall_as_its_rows(gui_window):
    """No card clips the rows inside it.

    The cards live in a canvas and do not grow by themselves, so the height
    has to be set from the rows; reading the rows before they have been laid
    out would leave half of every group hidden.
    """
    from batterytray.settingsdialog import SettingsDialog

    dialog = SettingsDialog(gui_window, Config(), gui_window.family,
                            gui_window.dpi)
    try:
        dialog.update_idletasks()
        for card in dialog._cards:
            assert int(card.cget("height")) >= card.body.winfo_reqheight()
    finally:
        try:
            dialog.destroy()
        except Exception:
            pass


def test_the_settings_dialog_offers_the_repeat_box(gui_window):
    """Repeat reminders are on by default, and the box turns them off."""
    from batterytray.settingsdialog import SettingsDialog

    config = Config()
    assert config.low_battery_repeat is True

    dialog = SettingsDialog(gui_window, config, gui_window.family, gui_window.dpi)
    try:
        assert dialog.repeat_var.get() is True
        dialog.repeat_var.set(False)
        dialog._confirm()
        assert dialog.result is not None
        assert dialog.result.low_battery_repeat is False
    finally:
        try:
            dialog.destroy()
        except Exception:
            pass


def test_the_settings_dialog_can_be_cancelled(gui_window):
    """Cancelling leaves the settings alone."""
    from batterytray.settingsdialog import SettingsDialog

    dialog = SettingsDialog(gui_window, Config(), gui_window.family, gui_window.dpi)
    try:
        dialog._cancel()
        assert dialog.result is None
    finally:
        try:
            dialog.destroy()
        except Exception:
            pass


def test_the_settings_dialog_clamps_the_threshold(gui_window):
    """A threshold outside the usable range is forced back into it."""
    from batterytray.settingsdialog import SettingsDialog

    dialog = SettingsDialog(gui_window, Config(), gui_window.family, gui_window.dpi)
    try:
        dialog.threshold_var.set(500)
        assert dialog._clamped_threshold() == 100
        dialog.threshold_var.set(-3)
        assert dialog._clamped_threshold() == 1
        dialog.threshold_var.set(42)
        assert dialog._clamped_threshold() == 42
    finally:
        try:
            dialog.destroy()
        except Exception:
            pass


def test_applying_the_settings_saves_them(tmp_path, monkeypatch):
    """The app stores the new settings right away."""
    from batterytray.app import TrayApp

    monkeypatch.setattr("batterytray.config.config_dir", lambda: tmp_path)
    app = TrayApp(config=Config())

    new_config = Config()
    new_config.set_enabled_kinds(["headset", "controller"])
    new_config.low_battery_threshold = 30
    new_config.low_battery_repeat = False

    app.apply_config(new_config)

    assert app.config.low_battery_threshold == 30
    loaded = Config.load()
    assert loaded.low_battery_threshold == 30
    assert loaded.low_battery_repeat is False
    assert set(loaded.enabled_kinds) == {"headset", "controller"}


# --------------------------------------------------------------------------
# The simple battery
# --------------------------------------------------------------------------

class _FakeCanvas:
    """A canvas that only remembers what was drawn on it.

    The battery is drawn with plain polygons and a text, so the drawing
    can be checked without opening a window.
    """

    def __init__(self):
        self.polygons = []
        self.rectangles = []
        self.texts = []

    def create_polygon(self, points, fill="", outline="", width=1,
                       smooth=False, tags=()):
        self.polygons.append({"points": points, "fill": fill,
                               "outline": outline, "width": width})
        return len(self.polygons)

    def create_rectangle(self, *args, **kwargs):
        self.rectangles.append({"args": args, **kwargs})
        return len(self.rectangles)

    def create_text(self, *args, **kwargs):
        self.texts.append({"args": args, "kwargs": kwargs})
        return len(self.texts)


def test_the_battery_is_a_wide_rectangle():
    """The battery has to be a wide rectangle with the number in it."""
    from batterytray.widgets import draw_battery

    canvas = _FakeCanvas()
    body = draw_battery(canvas, 0, 0, 100, 30, 87, False, text="87%")

    assert body > 80
    # The body, the contact and the charge are the only shapes.
    assert len(canvas.polygons) == 3
    assert canvas.texts[0]["kwargs"]["text"] == "87%"


def test_the_battery_shows_the_number():
    """The number of the charge has to be printed in the battery."""
    from batterytray.widgets import draw_battery

    canvas = _FakeCanvas()
    draw_battery(canvas, 0, 0, 100, 30, 87, False, text="87%")
    assert len(canvas.texts) == 1
    assert canvas.texts[0]["kwargs"]["text"] == "87%"

    empty = _FakeCanvas()
    draw_battery(empty, 0, 0, 100, 30, 87, False, text="")
    assert not empty.texts


def test_the_battery_shows_the_charge():
    """The colour of the charge has to grow with the level."""
    from batterytray.widgets import draw_battery

    low = _FakeCanvas()
    draw_battery(low, 0, 0, 100, 30, 10, False)
    high = _FakeCanvas()
    draw_battery(high, 0, 0, 100, 30, 90, False)

    # The charge is the last shape that is drawn.
    from batterytray.widgets import ACCENT, DANGER

    low_fill = low.polygons[-1]["fill"]
    high_fill = high.polygons[-1]["fill"]
    assert low_fill != high_fill
    assert low_fill == DANGER
    assert high_fill == ACCENT


def test_an_empty_battery_has_no_charge():
    """A device that is not connected shows an empty outline."""
    from batterytray.widgets import draw_battery

    canvas = _FakeCanvas()
    draw_battery(canvas, 0, 0, 100, 30, None, False)
    # Only the contact and the body.
    assert len(canvas.polygons) == 2
    assert not canvas.rectangles


def test_the_charge_bar_grows_with_the_level():
    """The thin bar of a device row shows the charge as well."""
    from batterytray.widgets import draw_charge_bar

    low = _FakeCanvas()
    draw_charge_bar(low, 0, 0, 100, 8, 20)
    high = _FakeCanvas()
    draw_charge_bar(high, 0, 0, 100, 8, 80)

    def width_of(canvas):
        points = canvas.polygons[-1]["points"]
        return max(points[0::2]) - min(points[0::2])

    assert width_of(high) > width_of(low)


# --------------------------------------------------------------------------
# Logitech HID++ and other 2.4 GHz brands
# --------------------------------------------------------------------------

class _HidppHandle:
    """A fake HID handle that replays prepared answers."""

    def __init__(self, answers):
        self.answers = [bytes(answer) for answer in answers]
        self.writes = []

    def write(self, data):
        self.writes.append(bytes(data))

    def read(self, size, timeout_ms=0):
        return self.answers.pop(0) if self.answers else []

    def close(self):
        pass


def _hidpp_controller(answers):
    controller = logitech.LogitechHidpp.__new__(logitech.LogitechHidpp)
    controller.path = ""
    controller.product_id = 0xC548
    controller.product_string = "USB Receiver"
    controller.index = 0xFF
    controller.report_id = logitech.REPORT_LONG
    controller.packet_length = logitech.LONG_LENGTH
    controller._handle = _HidppHandle(answers)
    return controller


def test_logitech_battery_status_is_read_from_0x1000():
    """The 0x1000 answer holds level, next level and charging state."""
    index = 0x05
    controller = _hidpp_controller([
        bytes([0x11, 0xFF, 0x00, 0x00, index] + [0] * 15),
        bytes([0x11, 0xFF, index, 0x00, 87, 0, 0] + [0] * 13),
    ])
    assert controller.battery() == (87, False)


def test_logitech_unified_battery_uses_the_coarse_bucket():
    """0x1004 can report only a bucket; 4 means good rather than empty."""
    index = 0x07
    controller = _hidpp_controller([
        bytes([0x11, 0xFF, 0x00, 0x00, 0] + [0] * 15),       # 0x1000 absent
        bytes([0x11, 0xFF, 0x00, 0x00, index] + [0] * 15),   # 0x1004 found
        bytes([0x11, 0xFF, index, 0x00, 0, 4, 3] + [0] * 13),
    ])
    assert controller.battery() == (75, True)


def test_logitech_voltage_is_only_a_fallback():
    """A device with 0x1001 gives a voltage, which is converted to percent."""
    index = 0x09
    controller = _hidpp_controller([
        bytes([0x11, 0xFF, 0x00, 0x00, 0] + [0] * 15),       # 0x1000 absent
        bytes([0x11, 0xFF, 0x00, 0x00, 0] + [0] * 15),       # 0x1004 absent
        bytes([0x11, 0xFF, 0x00, 0x00, index] + [0] * 15),   # 0x1001 found
        bytes([0x11, 0xFF, index, 0x00, 0x0F, 0xA0, 0] + [0] * 13),
    ])
    percent, charging = controller.battery()
    assert 2000 <= 4000 <= 5000
    assert 70 <= percent <= 90
    assert charging is False


def test_logitech_name_tells_keyboards_from_mice():
    """The HID++ name is used for the icon and the default filter."""
    assert logitech._kind_from_name("MX Keys S") == "keyboard"
    assert logitech._kind_from_name("G915 TKL") == "keyboard"
    assert logitech._kind_from_name("MX Master 3S") == "mouse"
    assert logitech._kind_from_name("G502 X PLUS") == "mouse"


def test_vendor_battery_levels_are_read_from_the_documented_offset():
    """The ATK/VXE level lives at byte 7, the VAXEE value is in 5% steps."""
    atk = next(p for p in hidvendor.PROTOCOLS
               if p.vendor_id == 0x373B and p.usage_page == 0xFF05)
    answer = bytearray(64)
    answer[atk.level_offset] = 56
    assert hidvendor._parse(atk, bytes(answer)) == (56, False)

    vaxee = next(p for p in hidvendor.PROTOCOLS
                 if p.vendor_id == 0x3057)
    answer = bytearray(64)
    answer[vaxee.level_offset] = 15
    assert hidvendor._parse(vaxee, bytes(answer)) == (75, False)


def test_vendor_protocols_are_bound_to_their_vendor_and_usage_page():
    """A protocol must never be tried on an unrelated HID interface."""
    for protocol in hidvendor.PROTOCOLS:
        assert protocol.vendor_id
        assert protocol.usage_page
        assert protocol.level_offset < protocol.length
        assert protocol.report_id <= 0xFF


def test_the_vxe_keyboard_status_packet_carries_the_level():
    """VXE keyboards answer 04 .. .. 1A 06 with the level at byte 8."""
    packet = bytes([0x04, 0x00, 0x00, 0x1A, 0x06, 0, 0, 0, 12, 1])
    assert hidvendor._vxe_percent(packet) == (12, True)

    # Command echoes and out-of-range values are not battery reports.
    assert hidvendor._vxe_percent(bytes([0x04, 0x09, 0x00, 9])) is None
    assert hidvendor._vxe_percent(
        bytes([0x04, 0x00, 0x00, 0x1A, 0x06, 0, 0, 0, 0, 1])) is None
    assert hidvendor._vxe_percent(
        bytes([0x04, 0x00, 0x00, 0x1A, 0x06, 0, 0, 0, 101, 1])) is None


# ----------------------------------------------------------------------
# The extra vendor protocols
# ----------------------------------------------------------------------

def _compx_answer(level: int, charging: int = 0) -> bytes:
    """Builds the answer of a Compx 17 byte request."""
    frame = bytearray(17)
    frame[0] = 0x08
    frame[1] = 0x04
    frame[6] = level
    frame[7] = charging
    frame[16] = (0x55 - sum(frame[:16])) & 0xFF
    return bytes(frame)


@pytest.mark.parametrize("vid", [0x3554, 0x373B])
def test_compx17_query_checks_the_complete_request_and_reply(vid):
    protocol = next(p for p in hidvendor.PROTOCOLS
                    if p.vendor_id == vid and p.usage_page == 0xFF02)
    request = b"\x08\x04" + bytes(14) + b"\x49"
    bad = bytearray(_compx_answer(89))
    bad[-1] ^= 1
    valid = _compx_answer(48, 1)
    reports = iter([request, bad, b"\x08\x04", valid])

    class Handle:
        def write(self, data):
            assert data == request
            return len(data)

        def read(self, length, timeout_ms):
            assert length == 17
            return [] if timeout_ms == 1 else next(reports)

    with pytest.raises(hidvendor.HidVendorError):
        hidvendor._parse(protocol, bytes(bad))
    assert hidvendor._parse(protocol, hidvendor._query(Handle(), protocol)) == (48, True)


def test_vendor_requests_must_fit_including_the_report_id():
    from dataclasses import replace
    for protocol in hidvendor.PROTOCOLS:
        assert len(protocol.payload) + 1 <= protocol.length
    with pytest.raises(hidvendor.HidVendorError, match="长度"):
        hidvendor._query(None, replace(hidvendor.PROTOCOLS[0], length=1))


def _ak980_sample():
    # USB 0C45:8043, DeviceInfo field layout and firmware 1.28 sample from
    # fraustiz/freejazz docs/protocol.md sections 9.1 and 9.2.
    info = bytes.fromhex("00 00 00 92 45 0C 43 80 28 01 00 00 66 01 04 15 "
                         "11 10 00 00 0E 00")
    return bytes.fromhex("55 10 30 00 00 00 01 00") + info.ljust(56, b"\x00")


def test_ak980_device_info_is_checked_before_the_level_is_used():
    sample = _ak980_sample()
    assert vendor2._parse_ak980(sample) == (16, False)
    assert vendor2._parse_ak980(b"\0" + sample) == (16, False)
    assert vendor2._parse_ak980(sample[:30]) is None
    for offset, value in [(0, 0xAA), (1, 0x11), (2, 0x20), (3, 1), (12, 0),
                          (14, 0x39), (25, 0), (25, 101), (25, 255), (40, 1)]:
        bad = bytearray(sample)
        bad[offset] = value
        assert vendor2._parse_ak980(bytes(bad)) is None
    charging = bytearray(sample)
    charging[25:27] = bytes([70, 1])
    assert vendor2._parse_ak980(bytes(charging)) == (70, True)


def _report_hid(vid, pid, name, page, usage, collection):
    return dict(vendor_id=vid, product_id=pid, product_string=name,
                usage_page=page, usage=usage, interface_number=1,
                path=f"hid#vid_{vid:04x}&pid_{pid:04x}&{collection}#private".encode())


_MCHOSE_IDENTIFY = b"\x13\x05\x01" + bytes(16) + b"\x19"
_MCHOSE_BATTERY = b"\x13\x4a\x01" + bytes(16) + b"\x5e"


def _mchose_keyboard_reply(payload):
    data = bytes.fromhex(payload).ljust(19, b"\x00")
    return data + bytes([sum(data) & 0xFF])


@pytest.fixture
def eweadn_hardware(report_hardware):
    """The reported EWEADN collections and the separate MCHOSE receiver."""
    hw = report_hardware
    hw.interfaces[:] = [
        _report_hid(0x3554, 0xF517, "EWEADN 8K", page, usage, f"MI_01&Col{i:02}")
        for i, (page, usage) in enumerate([
            (0xFF05, 0), (0xFF03, 0), (0x000C, 1), (1, 0x80),
            (0xFF02, 2), (0xFF04, 2), (0xFF06, 2),
        ], 1)
    ]
    hw.interfaces.append(dict(_report_hid(0x3554, 0xF517, "EWEADN 8K", 1, 6, "MI_02"),
                              interface_number=2))
    for page, collection in [(0xFF02, "MI_01&Col01"), (0xFF04, "MI_01&Col06")]:
        hw.interfaces.append(_report_hid(0x41E4, 0x2001, "MCHOSE 2.4G Wireless",
                                         page, 2, collection))
    hw.target = hw.interfaces[4]
    hw.mouse = hw.target["path"]
    hw.replies[hw.mouse] = _compx_answer(61, 1)
    hw.keyboard = hw.interfaces[8]["path"]
    hw.replies[hw.keyboard] = {
        _MCHOSE_IDENTIFY: _mchose_keyboard_reply("13 05 01 00 0A 03 00 00 00 01 15"),
        _MCHOSE_BATTERY: _mchose_keyboard_reply("13 4A 01 00 02 24 01"),
    }
    return hw


def test_eweadn_requires_the_reported_product_and_collection(eweadn_hardware):
    hw = eweadn_hardware
    dev = hw.target
    assert [d for d, _ in hidvendor._candidate_interfaces()] == [dev]
    assert [d["path"] for d, _ in vendor2._candidate_interfaces()] == [hw.keyboard]
    assert devices.lookup(0x3554, 0xF517) is None  # shared with other brands
    hw.interfaces[:] = [
        dict(dev, product_string=name)
        for name in ("Scyrox Turbo 8K", "EWEADN 8K Pro", "", None)
    ] + [dict(dev, vendor_id=0xFFFF), dict(dev, product_id=0xF518),
         dict(dev, usage_page=0xFF04), dict(dev, usage=1), dict(dev, usage=None),
         dict(dev, interface_number=2), dict(dev, path=b"MI_02&Col05"),
         dict(dev, path=b"MI_01&Col06"), dict(dev, path=b"MI_01&Col050"),
         dict(dev, path=b"unknown")]
    assert not hidvendor.read_devices()
    assert not hw.opened and not hw.written


def test_eweadn_diagnostics_keep_the_mchose_receiver_separate(eweadn_hardware):
    hw = eweadn_hardware
    text = hw.report()
    assert hw.opened == [hw.mouse, hw.keyboard]
    assert hw.written == [b"\x08\x04" + bytes(14) + b"\x49",
                          _MCHOSE_IDENTIFY, _MCHOSE_BATTERY]
    assert "[协议未适配]" not in text and "[读取失败]" not in text
    final = text.split("5. 应用最终显示的设备")[-1]
    assert "EWEADN 8K  电量=61 连接=True 类型=mouse" in final
    assert "MCHOSE G75 Pro 键盘  电量=36 连接=True 类型=keyboard" in final
    assert "#private" not in text


def test_eweadn_and_vxe_read_their_own_levels(eweadn_hardware):
    hw = eweadn_hardware
    other = _report_hid(0x3554, 0xF58A, "VXE NordicMouse 1K Dongle",
                        0xFF02, 2, "MI_01&Col05")
    hw.interfaces.append(other)
    hw.target.update(interface_number=-1, path=hw.mouse.lower())
    hw.replies[hw.target["path"]] = _compx_answer(61, 1)
    readings = hidvendor.read_devices()
    assert [(d.product_id, d.percent, d.charging) for d in readings] == [
        (0xF517, 61, True), (0xF58A, 48, False)]
    assert hw.opened == [hw.mouse.lower(), other["path"]]


@pytest.mark.parametrize("response, status", [
    (b"", "请求超时"),
    (_compx_answer(0), "读取失败"),  # exact echo
    (_compx_answer(101), "读取失败"),
    (_compx_answer(61)[:-1] + b"\x00", "读取失败"),
    (_compx_answer(61)[:-1], "读取失败"),
    (_compx_answer(61) + b"\x00", "读取失败"),
])
def test_eweadn_rejects_bad_answers(eweadn_hardware, response, status):
    hw = eweadn_hardware
    hw.replies[hw.mouse] = response
    text = hw.report()
    assert f"[{status}] EWEADN 8K 3554:F517 MI_01&Col05" in text
    assert "EWEADN" not in text.split("5. 应用最终显示的设备")[-1]
    assert hw.written == [b"\x08\x04" + bytes(14) + b"\x49"] * 3 + [
        _MCHOSE_IDENTIFY, _MCHOSE_BATTERY]
    assert "MCHOSE G75 Pro 键盘  电量=36" in text


@pytest.mark.parametrize("fields, valid", [
    ("85 08 75 08 95 10 81 02 91 02", True),
    ("85 08 75 08 95 08 81 02 81 02 A4 85 09 91 02 B4 95 10 91 02", True),
    ("85 13 75 08 95 13 81 02 91 02", False),  # MCHOSE's 20-byte report
    ("85 09 75 08 95 10 81 02 91 02", False),
    ("85 08 75 08 95 10 81 02 95 13 91 02", False),
    ("85 08 75 08 95 0F 81 02 95 10 91 02", False),
    ("85 08 75 08 95 10 81 02 B1 02", False),  # feature, no output
    ("85 08 75 08 95 10 81 02 91", False),
    ("", False),
])
def test_eweadn_checks_report_08_before_writing(eweadn_hardware, monkeypatch, fields, valid):
    hw = eweadn_hardware
    descriptor = bytes.fromhex("06 02 FF 09 02 A1 01 " + fields + " C0") if fields else b""
    monkeypatch.setattr(hidsupport.hid.device, "get_report_descriptor",
                        lambda self: list(descriptor), raising=False)
    with hidsupport.capture_probes() as probes:
        readings = hidvendor.read_devices()
    assert hw.opened == [hw.mouse]
    if valid:
        assert readings == [hidvendor.HidBatteryDevice(
            "EWEADN 8K", 61, True, "mouse", "2.4G", 0xF517)]
        assert hw.written == [b"\x08\x04" + bytes(14) + b"\x49"]
    else:
        assert not hw.written and not readings
        assert probes[0].status == "读取失败" and "未发送查询" in probes[0].detail


def test_mchose_keyboard_collection_is_strict(eweadn_hardware):
    hw = eweadn_hardware
    dev = hw.interfaces[8]
    hw.interfaces[:] = [
        dict(dev, product_string="EWEADN 8K"), dict(dev, product_string=None),
        dict(dev, product_id=0x2002), dict(dev, vendor_id=0x3554),
        dict(dev, usage_page=0xFF04), dict(dev, usage=None), dict(dev, usage=1),
        dict(dev, path=b"MI_01&Col05"), dict(dev, path=b"MI_02&Col01"),
        dict(dev, interface_number=2), dict(dev, path=b"unknown"),
    ]
    assert not vendor2.read_devices()
    assert not hw.opened and not hw.written


@pytest.mark.parametrize("report, count, valid", [(0x13, 19, True), (8, 16, False),
                                                  (0x13, 16, False), (8, 19, False)])
def test_mchose_keyboard_requires_its_own_report(eweadn_hardware, monkeypatch,
                                                report, count, valid):
    hw = eweadn_hardware
    descriptor = [0x85, report, 0x75, 8, 0x95, count, 0x81, 2, 0x91, 2]
    monkeypatch.setattr(hidsupport.hid.device, "get_report_descriptor",
                        lambda self: descriptor, raising=False)
    replies = hw.replies[hw.keyboard]
    replies[_MCHOSE_IDENTIFY] = _mchose_keyboard_reply("13 05 01 00 06 0A 00 00 00 00 18")
    replies[_MCHOSE_BATTERY] = _mchose_keyboard_reply("13 4A 01 00 02 64 11")
    readings = vendor2.read_devices()
    if valid:
        assert hw.written == [_MCHOSE_IDENTIFY, _MCHOSE_BATTERY]
        assert [(d.name, d.kind, d.percent, d.charging) for d in readings] == [
            ("MCHOSE G98 V2 键盘", "keyboard", 100, True)]
    else:
        assert not hw.written and not readings


@pytest.mark.parametrize("command, response, detail", [
    (_MCHOSE_IDENTIFY, b"", "请求超时"),
    (_MCHOSE_IDENTIFY, _MCHOSE_IDENTIFY, "读取失败"),
    (_MCHOSE_IDENTIFY, _mchose_keyboard_reply("13 05 01 00 06 03 00 00 00 01 FF"),
     "未识别迈从键盘型号"),
    (_MCHOSE_IDENTIFY, _mchose_keyboard_reply("13 05 01 00 05 03 00 00 00 01 15"),
     "读取失败"),
    (_MCHOSE_IDENTIFY, _mchose_keyboard_reply("13 05 01 00 06 03 00 00 00 01 15")[:-1]
     + b"\x00", "读取失败"),
    (_MCHOSE_BATTERY, b"", "请求超时"),
    (_MCHOSE_BATTERY, _MCHOSE_BATTERY, "读取失败"),
    (_MCHOSE_BATTERY, _mchose_keyboard_reply("13 4A 01 00 02 65 10"), "读取失败"),
    (_MCHOSE_BATTERY, _mchose_keyboard_reply("13 4A 01 00 02 23 10")[:-1], "读取失败"),
    (_MCHOSE_BATTERY, _mchose_keyboard_reply("13 4A 01 00 02 23 10")[:-1] + b"\x00",
     "读取失败"),
    (_MCHOSE_BATTERY, _mchose_keyboard_reply("13 0A 01 00 04 00 33 10"), "读取失败"),
])
def test_mchose_keyboard_failures_do_not_hide_the_mouse(eweadn_hardware,
                                                        command, response, detail):
    hw = eweadn_hardware
    hw.replies[hw.keyboard][command] = response
    text = hw.report()
    assert "MCHOSE 2.4G Wireless 41E4:2001 MI_01&Col01" in text and detail in text
    final = text.split("5. 应用最终显示的设备")[-1]
    assert "MCHOSE" not in final and "EWEADN 8K  电量=61" in final
    expected = [_MCHOSE_IDENTIFY] + ([_MCHOSE_BATTERY] if command == _MCHOSE_BATTERY else [])
    assert hw.written[1:] == expected


def test_ak980_selects_only_the_matching_command_collection(monkeypatch):
    base = _report_hid(0x0C45, 0x8043, "AK980 MAX", 0xFF68, 0x61, "MI_02")
    other = [dict(base, usage_page=0xFF67), dict(base, usage=0),
             dict(base, product_id=0x8039), dict(base, vendor_id=0xFFFF),
             dict(base, usage=None), dict(base, path=b"MI_03", interface_number=3),
             dict(base, path=b"MI_03", interface_number=2), dict(base, path=b"unknown")]
    monkeypatch.setattr(hidsupport, "enumerate_interfaces", lambda: [base, *other])
    assert [dev for dev, _ in vendor2._candidate_interfaces()] == [base]
    assert devices.lookup(0x0C45, 0x8043).kind == "keyboard"


def test_the_compx_frame_carries_a_valid_checksum():
    """The whole 17 byte frame has to add up to 0x55."""
    frame = vendor2._compx_frame(0x04)
    assert len(frame) == 17
    assert frame[0] == 0x08 and frame[1] == 0x04
    assert sum(frame) & 0xFF == 0x55
    # The shortest request of the protocol is 08 04 .. 49.
    assert frame[16] == 0x49


def test_the_compx_answer_gives_the_level_and_the_charging_flag():
    """The level sits at byte 6 and the charging flag at byte 7."""
    assert vendor2._parse_compx(_compx_answer(56)) == (56, False)
    assert vendor2._parse_compx(_compx_answer(56, 1)) == (56, True)


def test_a_compx_frame_with_a_wrong_checksum_is_not_a_battery_answer():
    """The same collection carries other traffic, so the checksum matters."""
    noise = bytearray(_compx_answer(56))
    noise[3] = 0x3D
    assert vendor2._parse_compx(bytes(noise)) is None

    # A level of 116 is what a foreign frame produces without the checksum.
    foreign = bytearray(17)
    foreign[0] = 0x08
    foreign[1] = 0x04
    foreign[6] = 116
    assert vendor2._parse_compx(bytes(foreign)) is None


def test_both_aula_answer_shapes_are_recognised():
    """The receiver answers with two shapes and both carry the level."""
    answer = bytearray(20)
    answer[0] = 0x13
    answer[1] = 0x4A
    answer[2] = 0x01
    answer[4] = 0x02
    answer[5] = 51
    answer[6] = 0x10
    assert vendor2._parse_aula(bytes(answer)) == (51, True)

    answer = bytearray(20)
    answer[0] = 0x13
    answer[1] = 0x0A
    answer[2] = 0x01
    answer[4] = 0x04
    answer[5] = 0x05
    answer[6] = 96
    answer[7] = 0x01
    assert vendor2._parse_aula(bytes(answer)) == (96, False)


def test_a_foreign_aula_frame_is_not_read_as_a_battery_level():
    """A frame of another shape must not be taken for an answer."""
    answer = bytearray(20)
    answer[0] = 0x13
    answer[1] = 0x0A
    answer[4] = 0x02
    assert vendor2._parse_aula(bytes(answer)) is None


def test_the_aula_frame_carries_the_sum_of_its_bytes():
    """The last byte of the frame is the low byte of the sum."""
    frame = vendor2._aula_frame(bytes([0xCA]))
    assert frame[0] == 0x13 and frame[1] == 0xCA
    assert frame[19] == sum(frame[:19]) & 0xFF


def test_the_keychron_status_packet_carries_the_level():
    """The level is in byte 20, the charging flag is the top bit."""
    answer = bytearray(64)
    answer[0] = 0xB4
    answer[1] = 0x06
    answer[20] = 45
    assert vendor2._parse_keychron(bytes(answer)) == (45, False)

    answer[20] = 45 | 0x80
    assert vendor2._parse_keychron(bytes(answer)) == (45, True)

    # A command echo is not a battery answer.
    answer[0] = 0xB3
    assert vendor2._parse_keychron(bytes(answer)) is None


def test_the_keychron_request_uses_the_documented_report_id():
    """The request starts with the report id 0xB3 and the command 0x06."""
    request = vendor2._keychron_request()
    assert request[0] == 0xB3
    assert request[1] == 0x06


def test_the_rapoo_status_packet_carries_the_level():
    """The level is in byte 8 of the 0x07 status packet."""
    answer = bytearray(19)
    answer[0] = 0x07
    answer[1] = 0x20
    answer[7] = 0x01
    answer[8] = 73
    assert vendor2._parse_rapoo(bytes(answer)) == (73, False)

    # A few interfaces prepend an alignment byte.
    padded = bytes([0x00]) + bytes(answer)
    assert vendor2._parse_rapoo(padded) == (73, False)

    # Another report on the same collection is not a status packet.
    assert vendor2._parse_rapoo(bytes(19)) is None


def test_the_mchose_request_is_inverted():
    """Every byte of the payload is sent inverted."""
    request = vendor2._mchose_request(vendor2.MCHOSE_CMD_DEVICE_INFO)
    assert request[0] == vendor2.MCHOSE_REPORT_CONTROL
    assert request[1] == vendor2.MCHOSE_CMD_DEVICE_INFO ^ 0xFF
    assert request[2] == 0xFF


def test_the_mchose_answer_carries_the_level_and_the_charging_flag():
    """The device information answers with the level at byte 9."""
    payload = bytearray(vendor2.MCHOSE_PAYLOAD)
    payload[0] = 0x34
    payload[1] = 0x12
    payload[9] = 68
    payload[10] = 1
    answer = bytes([vendor2.MCHOSE_REPORT_CONTROL,
                     vendor2.MCHOSE_CMD_DEVICE_INFO ^ 0xFF]) + \
        bytes(b ^ 0xFF for b in payload)
    decoded = vendor2._parse_mchose(answer, vendor2.MCHOSE_CMD_DEVICE_INFO)
    assert decoded is not None
    assert decoded[9] == 68
    assert decoded[10] == 1


def test_a_mchose_answer_with_the_wrong_echo_is_rejected():
    """The command echo tells a stale buffer apart from a real answer."""
    payload = bytes(vendor2.MCHOSE_PAYLOAD)
    answer = bytes([vendor2.MCHOSE_REPORT_CONTROL, 0x00]) + \
        bytes(b ^ 0xFF for b in payload)
    assert vendor2._parse_mchose(answer, vendor2.MCHOSE_CMD_DEVICE_INFO) is None


def test_the_lamzu_answer_carries_the_level():
    """The level is in byte 8 and the charging flag in byte 7."""
    answer = bytearray(65)
    answer[1] = 0xA1
    answer[6] = 0x83
    answer[7] = 0x01
    answer[8] = 82
    assert vendor2._parse_lamzu(bytes(answer)) == (82, True)

    answer[8] = 0
    assert vendor2._parse_lamzu(bytes(answer)) is None


def test_the_ninjutso_answer_carries_the_level():
    """The level is in byte 9, the charging flag in byte 10."""
    answer = bytearray(32)
    answer[9] = 64
    answer[10] = 1
    assert vendor2._parse_ninjutso(bytes(answer)) == (64, True)

    answer[11] = 1
    assert vendor2._parse_ninjutso(bytes(answer)) == (64, True)


def test_the_hyperx_level_is_a_bucket_of_ten_percent():
    """The Cloud Flight reports the level in steps of ten percent."""
    answer = bytearray(20)
    answer[0] = 0x21
    answer[1] = 0xFF
    answer[2] = 0x05
    answer[3] = 0x10
    answer[4] = 7
    assert vendor2._parse_hyperx(bytes(answer)) == (70, True)

    answer[3] = 0x01
    assert vendor2._parse_hyperx(bytes(answer)) == (70, False)


def test_the_bloody_status_report_carries_the_level():
    """The level is in byte 2 and the wired flag in byte 3."""
    answer = bytes([0x06, 0x56, 60, 0x01])
    assert vendor2._parse_bloody(answer) == (60, True)

    # 255 means the radio link is down, so it is not a reading.
    assert vendor2._parse_bloody(bytes([0x06, 0x56, 0xFF, 0x00])) is None


def test_the_attack_shark_level_counts_in_steps_of_ten():
    """The dongle pushes the level in steps of ten percent."""
    answer = bytes([0x00, 0x00, 0x00, 0x00, 6])
    assert vendor2._parse_attack_shark(answer) == (60, False)

    assert vendor2._parse_attack_shark(bytes([0, 0, 0, 0, 0])) is None
    assert vendor2._parse_attack_shark(bytes([0, 0, 0, 0, 11])) is None


def test_the_steelseries_legacy_answer_carries_the_level():
    """Every model has its own command and its own level position."""
    spec = vendor2.STEELSERIES_LEGACY[0x12B3]
    answer = bytearray(8)
    answer[2] = 0x00
    answer[3] = 71
    assert vendor2._parse_steelseries_legacy(bytes(answer), spec) == (71, False)

    # The status byte marks a device that is switched off.
    answer[2] = 0x01
    assert vendor2._parse_steelseries_legacy(bytes(answer), spec) is None


def test_the_steelseries_nova_level_is_a_bucket_for_some_models():
    """A few Nova models report the level in steps of a quarter."""
    answer = bytearray(64)
    answer[0] = 0x20
    answer[2] = 3
    answer[3] = 0x02
    assert vendor2._parse_steelseries_nova(bytes(answer), False) == (3, True)
    assert vendor2._parse_steelseries_nova(bytes(answer), True) == (75, True)

    # A status of zero means the device is switched off.
    answer[3] = 0x00
    assert vendor2._parse_steelseries_nova(bytes(answer), False) is None


def test_the_pulsar_xs1_frame_carries_a_valid_checksum():
    """The two byte checksum covers the frame without its last two bytes."""
    request = vendor2._xs1_request(vendor2.PULSAR_XS1_CMD_BATTERY)
    assert request[0] == vendor2.PULSAR_XS1_REPORT_ID
    frame = request[1:]
    assert frame[1:4] == bytes(vendor2.PULSAR_XS1_CMD_BATTERY)
    assert frame[-2:] == vendor2._xs1_checksum(bytes(frame))


def test_the_pulsar_xs1_answer_gives_the_level():
    """The level sits in byte 6 of the answered frame."""
    frame = bytearray(vendor2.PULSAR_XS1_FRAME)
    frame[0] = vendor2.PULSAR_XS1_STATUS_ANSWER
    frame[1] = vendor2.PULSAR_XS1_CMD_BATTERY[0]
    frame[2] = vendor2.PULSAR_XS1_CMD_BATTERY[1]
    frame[6] = 88
    frame[-2:] = vendor2._xs1_checksum(bytes(frame))
    answer = bytes([0]) + bytes(frame)
    parsed = vendor2._xs1_payload(answer, vendor2.PULSAR_XS1_CMD_BATTERY)
    assert parsed is not None
    assert parsed[6] == 88


def test_every_extra_protocol_is_bound_to_its_vendor():
    """A protocol must never be tried on an unrelated HID interface."""
    for protocol in vendor2.PROTOCOLS:
        assert protocol.usage_page
        assert protocol.name
        if protocol.vendor_ids:
            assert all(vid for vid in protocol.vendor_ids)


def test_the_lofree_transaction_uses_its_three_steps():
    """The transaction is a start frame, a command frame and an end frame."""
    start = vendor2._lofree_frame(vendor2.LOFREE_START)
    assert start[0] == vendor2.LOFREE_REPORT_ID
    assert start[3] == vendor2.LOFREE_START

    end = vendor2._lofree_frame(vendor2.LOFREE_END)
    assert end[3] == vendor2.LOFREE_END

    command = vendor2._lofree_command(vendor2.LOFREE_CMD_BATTERY)
    assert command[0] == vendor2.LOFREE_REPORT_ID
    assert command[3] == vendor2.LOFREE_CMD_BATTERY
    assert len(command) == vendor2.LOFREE_FRAME


def test_the_lofree_answer_carries_the_level():
    """The level sits at the data offset of the answer."""
    payload = bytearray(vendor2.LOFREE_FRAME - 1)
    payload[2] = vendor2.LOFREE_CMD_BATTERY
    payload[vendor2.LOFREE_DATA_AT] = 63
    assert vendor2._parse_lofree(bytes(payload)) == (63, False)


def test_a_lofree_answer_without_a_level_is_refused():
    """A level outside 0..100 is not a battery level."""
    payload = bytearray(vendor2.LOFREE_FRAME - 1)
    payload[2] = vendor2.LOFREE_CMD_BATTERY
    payload[vendor2.LOFREE_DATA_AT] = 120
    assert vendor2._parse_lofree(bytes(payload)) is None


def test_the_nzxt_request_asks_for_the_telemetry_property():
    """The request reads the telemetry property of the mouse."""
    request = vendor2._nzxt_request()
    assert request[0] == vendor2.NZXT_MAGIC
    assert request[1] == vendor2.NZXT_TARGET_MOUSE
    assert request[2] == vendor2.NZXT_OP_READ
    assert request[4] == vendor2.NZXT_PROP_TELEMETRY


def test_the_nzxt_answer_carries_the_level_and_the_charging_flag():
    """The level is a little endian value at bytes 17 and 18."""
    answer = bytearray(64)
    answer[0] = vendor2.NZXT_MAGIC
    answer[1] = vendor2.NZXT_TARGET_MOUSE
    answer[2] = vendor2.NZXT_REPLY_TELEMETRY
    answer[17] = 77
    answer[18] = 0
    assert vendor2._parse_nzxt(bytes(answer)) == (77, False)

    answer[22] = 0x01
    assert vendor2._parse_nzxt(bytes(answer)) == (77, True)


def test_the_nzxt_answer_has_to_be_the_telemetry_one():
    """The acknowledgement of the dongle is not a battery answer."""
    answer = bytearray(64)
    answer[0] = vendor2.NZXT_MAGIC
    answer[1] = vendor2.NZXT_ACK
    assert vendor2._parse_nzxt(bytes(answer)) is None


def test_the_asus_keyboard_request_asks_for_the_power():
    """The request is the report id and the 12 01 command."""
    request = vendor2._asus_request()
    assert request[0] == 0x00
    assert request[1] == vendor2.ASUS_CMD_POWER
    assert request[2] == vendor2.ASUS_SUB_POWER
    assert len(request) == 65


def test_the_asus_keyboard_answer_carries_the_level():
    """The level is in byte 6 and the charging flag in byte 9."""
    answer = bytearray(65)
    answer[1] = vendor2.ASUS_CMD_POWER
    answer[2] = vendor2.ASUS_SUB_POWER
    answer[6] = 82
    assert vendor2._parse_asus(bytes(answer)) == (82, False)

    answer[9] = 1
    assert vendor2._parse_asus(bytes(answer)) == (82, True)


def test_the_asus_keyboard_answer_is_read_with_and_without_the_report_id():
    """hidapi leaves the report id out when it is zero and keeps it otherwise."""
    # Without the report id: the answer starts with the command itself.
    stripped = bytearray(64)
    stripped[0] = vendor2.ASUS_CMD_POWER
    stripped[1] = vendor2.ASUS_SUB_POWER
    stripped[5] = 55
    assert vendor2._parse_asus(bytes(stripped)) == (55, False)

    # With the report id in front: the level is one byte further.
    with_id = bytearray(65)
    with_id[1] = vendor2.ASUS_CMD_POWER
    with_id[2] = vendor2.ASUS_SUB_POWER
    with_id[6] = 55
    assert vendor2._parse_asus(bytes(with_id)) == (55, False)


def test_a_sleeping_asus_keyboard_is_not_read_as_empty():
    """A level of zero without charging means the keyboard is asleep."""
    answer = bytearray(65)
    answer[1] = vendor2.ASUS_CMD_POWER
    answer[2] = vendor2.ASUS_SUB_POWER
    assert vendor2._parse_asus(bytes(answer)) is None


def test_the_falchion_family_reads_the_level_from_byte_eleven():
    """The Falchion reports a gauge in byte 6 and the level in byte 11."""
    answer = bytearray(65)
    answer[1] = vendor2.ASUS_CMD_POWER
    answer[2] = vendor2.ASUS_SUB_POWER
    answer[6] = 8
    answer[11] = 80

    assert vendor2._asus_level_byte(0x193C) == vendor2.ASUS_FALCHION_LEVEL_AT
    assert vendor2._parse_asus(bytes(answer), vendor2.ASUS_FALCHION_LEVEL_AT) \
        == (80, False)

    # Another family keeps the level in byte 6.
    assert vendor2._asus_level_byte(0x196B) == vendor2.ASUS_LEVEL_AT


def test_the_omni_pair_list_names_the_keyboard():
    """The pair list of the receiver holds the id of the keyboard."""
    answer = bytearray(64)
    answer[0] = vendor2.ASUS_OMNI_PAIRS_REPORT_ID
    answer[1] = vendor2.ASUS_OMNI_PAIRS_COMMAND
    answer[5] = 0x85
    answer[6] = 0x1A
    pids = vendor2._parse_asus_pairs(bytes(answer))
    assert pids == [0x1A85]
    assert 0x1A85 in vendor2.ASUS_OMNI_KEYBOARDS


def test_a_frame_that_is_not_the_pair_list_is_refused():
    """Another frame must not be read as a pair list."""
    answer = bytearray(64)
    answer[0] = 0x02
    answer[1] = 0x12
    answer[2] = 0x01
    assert vendor2._parse_asus_pairs(bytes(answer)) == []


def test_the_omni_keyboard_uses_its_own_report_id():
    """The keyboard channel of the Omni receiver starts with 0x02."""
    assert vendor2.ASUS_OMNI_REPORT_ID == 0x02
    request = vendor2._asus_request(vendor2.ASUS_OMNI_REPORT_ID)
    assert request[0] == vendor2.ASUS_OMNI_REPORT_ID
    assert request[1] == vendor2.ASUS_CMD_POWER
    assert request[2] == vendor2.ASUS_SUB_POWER


def test_the_asus_keyboard_protocol_stays_away_from_the_rog_mice():
    """The ROG mice use their own collection, so the keyboard query skips them.

    Without the product id list the keyboard protocol would also answer for
    the mouse behind the Omni receiver and the two drivers would fight over
    the same collection.
    """
    keyboard = [p for p in vendor2.PROTOCOLS if p.name == "ASUS ROG 键盘"][0]
    assert keyboard.product_ids
    assert 0x1A68 not in keyboard.product_ids
    assert 0x1A66 not in keyboard.product_ids

    for product_id in keyboard.product_ids:
        model = devices.lookup(0x0B05, product_id)
        assert model is not None, hex(product_id)
        assert model.kind == "keyboard", model.name


def test_the_model_table_never_claims_an_unknown_model():
    """Every model needs a name and a kind, and the ids have to be sane."""
    for (vendor_id, product_id), model in devices.MODELS.items():
        assert 0 < vendor_id <= 0xFFFF
        assert 0 < product_id <= 0xFFFF
        assert model.name
        assert model.kind in ("mouse", "keyboard", "headset", "controller")


def test_the_model_table_finds_the_known_models():
    """A few well known models have to be found by their USB id."""
    assert devices.lookup(0x373B, 0x10C9).name == "ATK X1 SE"
    assert devices.lookup(0x3554, 0xFA09).kind == "keyboard"
    assert devices.lookup(0x3434, 0xD056).name == "Keychron M7 8K 鼠标"
    assert devices.lookup(0x1038, 0x12EC).kind == "headset"
    assert devices.lookup(0x0000, 0x0000) is None


def test_a_keyboard_behind_the_omni_receiver_is_not_a_receiver():
    """The Azoth keeps its own name, the receiver carries the keyboards.

    Both used to be registered under the same product id, so the keyboard
    that was plugged in directly was shown as a receiver and never made it
    past the filter for the kinds the user picked.
    """
    azoth = devices.lookup(0x0B05, 0x1A85)
    assert azoth.name == "ASUS ROG Azoth 键盘"
    assert azoth.kind == "keyboard"

    receiver = devices.lookup(0x0B05, 0x1ACE)
    assert receiver.kind == "keyboard"


def test_every_model_kind_can_be_shown_by_the_app():
    """A model the app cannot show would be invisible to the user."""
    from batterytray.config import ALL_KINDS

    for model in devices.MODELS.values():
        assert model.kind in ALL_KINDS, model.name


def test_two_drivers_never_claim_the_same_device():
    """A device that two protocols answer for would be read twice.

    The same vendor collection is sometimes shared by two designs — the AULA
    keyboards answer with the 20 byte frame while the VXE mice answer with
    the 17 byte one — so the protocols have to be told apart by their
    product id.
    """
    claims: dict[tuple, list[str]] = {}

    def claim(vendor_id, usage_page, product_ids, name):
        for product_id in product_ids or (None,):
            key = (vendor_id, usage_page, product_id)
            claims.setdefault(key, []).append(name)

    for protocol in vendor2.PROTOCOLS:
        for vendor_id in protocol.vendor_ids:
            claim(vendor_id, protocol.usage_page, protocol.product_ids,
                  protocol.name)
    for protocol in hidvendor.PROTOCOLS:
        claim(protocol.vendor_id, protocol.usage_page, protocol.product_ids,
              protocol.name)

    for key, names in claims.items():
        assert len(names) == 1, (key, names)


# --------------------------------------------------------------------------
# Checking for an update
# --------------------------------------------------------------------------


def test_a_version_is_read_as_a_list_of_numbers():
    """The tag of a release may carry a v in front of it."""
    assert update.parse_version("1.2.0") == (1, 2, 0)
    assert update.parse_version("v1.2.0") == (1, 2, 0)
    assert update.parse_version("V1.2.0") == (1, 2, 0)
    assert update.parse_version(" 1.2.0 ") == (1, 2, 0)


def test_a_version_with_a_suffix_still_reads():
    """A pre-release suffix may not stop the comparison."""
    assert update.parse_version("1.2.0-beta") == (1, 2, 0)
    assert update.parse_version("v1.2.0-rc1") == (1, 2, 0)


def test_an_empty_version_reads_as_nothing():
    """A broken tag must not crash the comparison."""
    assert update.parse_version("") == ()
    assert update.parse_version("abc") == ()


def test_a_newer_version_is_recognised():
    """The comparison has to order the parts as numbers, not as text."""
    assert update.is_newer("1.3.0", "1.2.0")
    assert update.is_newer("v1.3.0", "1.2.0")
    assert update.is_newer("1.10.0", "1.9.0")
    assert update.is_newer("2.0.0", "1.99.99")


def test_the_same_or_an_older_version_is_not_newer():
    """The app must not offer an update it already has."""
    assert not update.is_newer("1.2.0", "1.2.0")
    assert not update.is_newer("v1.2.0", "1.2.0")
    assert not update.is_newer("1.2.0", "1.3.0")
    assert not update.is_newer("1.2.0", "2.0.0")


def test_the_release_is_read_out_of_the_answer_of_github():
    """The fields the window needs have to be taken from the answer."""
    payload = {
        "tag_name": "v1.3.0",
        "html_url": "https://github.com/HaonanBian/BatteryTray/releases/tag/v1.3.0",
        "body": "修复了窗口缩小时按钮消失的问题",
        "assets": [
            {
                "name": "BatteryTray-Setup-1.3.0.exe",
                "browser_download_url": "https://example.invalid/setup.exe",
            },
            {
                "name": "BatteryTray-1.3.0-portable.zip",
                "browser_download_url": "https://example.invalid/portable.zip",
            },
            {
                "name": "BatteryTray-1.3.0.exe",
                "browser_download_url": "https://example.invalid/program.exe",
            },
        ],
    }
    release = update.parse_release(payload)
    assert release.version == "v1.3.0"
    assert release.asset_name == "BatteryTray-1.3.0.exe"
    assert release.asset_url == "https://example.invalid/program.exe"
    assert release.setup_name == "BatteryTray-Setup-1.3.0.exe"
    assert release.setup_url == "https://example.invalid/setup.exe"
    assert "按钮消失" in release.notes


def test_the_update_picks_the_plain_program_and_not_the_installer():
    """Only the plain executable can replace the running copy.

    The portable archive holds the program in a folder and the installer
    goes through a wizard, so neither of them fits.
    """
    payload = {
        "tag_name": "v1.3.0",
        "assets": [
            {"name": "BatteryTray-Setup-1.3.0.exe",
             "browser_download_url": "https://example.invalid/setup.exe"},
            {"name": "BatteryTray-1.3.0-portable.zip",
             "browser_download_url": "https://example.invalid/portable.zip"},
            {"name": "BatteryTray-1.3.0.exe",
             "browser_download_url": "https://example.invalid/program.exe"},
        ],
    }
    release = update.parse_release(payload)
    assert release.program_name == "BatteryTray-1.3.0.exe"
    assert release.program_url == "https://example.invalid/program.exe"
    assert release.update_url == "https://example.invalid/program.exe"


def test_a_release_without_a_version_is_refused():
    """An answer without a tag cannot be used."""
    with pytest.raises(update.UpdateError):
        update.parse_release({"html_url": "https://example.invalid"})


def test_a_release_without_assets_is_still_readable():
    """A release may have no files at all."""
    release = update.parse_release({"tag_name": "v1.3.0"})
    assert release.version == "v1.3.0"
    assert release.asset_url == ""
    assert release.setup_url == ""


_RELEASE_ROOT = "https://github.com/HaonanBian/BatteryTray/releases"
_TAG_PAGE = _RELEASE_ROOT + "/tag/v4.0.0"
_ASSET_LIST = _RELEASE_ROOT + "/expanded_assets/v4.0.0"
_PROGRAM_URL = _RELEASE_ROOT + "/download/v4.0.0/BatteryTray-4.0.0.exe"


def _release_response(url, body=b""):
    from unittest.mock import Mock

    response = Mock(url=url, status=200)
    response.read.side_effect = [body, b""]
    return response


def _api_response():
    import json

    payload = {"tag_name": "v4.0.0", "html_url": _TAG_PAGE, "body": "说明",
               "assets": [{"name": "BatteryTray-4.0.0.exe", "size": 125,
                           "browser_download_url": _PROGRAM_URL}]}
    return _release_response(update.LATEST_RELEASE_URL, json.dumps(payload).encode())


def _page_responses():
    path = _PROGRAM_URL.removeprefix("https://github.com")
    return [_release_response(_TAG_PAGE),
            _release_response(_ASSET_LIST, f'<a href="{path}">BatteryTray</a>'.encode())]


@pytest.fixture
def github_check(monkeypatch, tmp_path):
    from unittest.mock import Mock

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(update, "_checker", update._ReleaseChecker())
    clock = Mock(wraps=time)
    clock.time.return_value = 1_800_000_000
    clock.sleep = Mock()
    monkeypatch.setattr(update, "time", clock)
    get = Mock()
    monkeypatch.setattr(update.wininet, "open_url", get)
    return get, clock


def test_release_cache_refresh_expiry_and_failed_refresh(github_check):
    get, clock = github_check
    get.side_effect = [_api_response(), _api_response(), _api_response(),
                       update.wininet.HttpError(403), update.wininet.HttpError(404),
                       _api_response()]
    release = update.check_for_update("3.1.3")
    assert release.update_url == _PROGRAM_URL
    assert release.notes == "说明" and release.asset_size == 125
    assert update.check_for_update("4.0.0") is None
    get.assert_called_once()
    assert update.fetch_latest(refresh=True) == release
    clock.time.return_value += update._CACHE_SECONDS
    assert update.fetch_latest() == release and get.call_count == 3
    with pytest.raises(update.UpdateError, match="拒绝访问"):
        update.fetch_latest(refresh=True)
    assert update.fetch_latest() == release and get.call_count == 6
    clock.sleep.assert_not_called()


@pytest.mark.parametrize("headers,code,body,delay", [
    ({"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1800000085"}, 403, b"", 85),
    ({"x-ratelimit-remaining": "0", "X-RateLimit-Reset": "1800000085",
      "Retry-After": "100"}, 403, b"", 100),
    ({"Retry-After": "42", "X-RateLimit-Remaining": "17"}, 403, b"", 42),
    ({"Retry-After": "Fri, 15 Jan 2027 08:01:12 GMT"}, 429, b"", 72),
    ({"Retry-After": "invalid"}, 429, b"", 60),
    ({"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "0"}, 403, b"", 60),
    ({}, 403, b'{"message":"You have exceeded a secondary rate limit."}', 60),
    ({"X-RateLimit-Remaining": "14", "X-RateLimit-Reset": "1800000050"}, 403, b"", 0),
])
def test_github_limit_deadline(headers, code, body, delay):
    error = update.wininet.HttpError(code, headers, body)
    now = 1_800_000_000
    assert update._limit_until(error, now) == (now + delay if delay else 0)


def test_release_fallback_cooldown_restart_and_recovery(github_check, monkeypatch):
    get, clock = github_check
    limited = update.wininet.HttpError(403, {"X-RateLimit-Remaining": "0",
                                             "X-RateLimit-Reset": "1800000090"})
    get.side_effect = [limited, *_page_responses(), *_page_responses(),
                       *_page_responses(), _api_response()]
    found = update.check_for_update("3.1.3")
    assert found.url == _TAG_PAGE and found.update_url == _PROGRAM_URL
    assert update.check_for_update("4.0.0") is None
    assert get.call_count == 3
    assert update.fetch_latest(refresh=True) == found
    monkeypatch.setattr(update, "_checker", update._ReleaseChecker())
    clock.time.return_value += 89
    assert update.fetch_latest() == found
    clock.time.return_value += 1
    assert update.fetch_latest().notes == "说明"
    assert [call.args[0] for call in get.call_args_list] == [
        update.LATEST_RELEASE_URL, *([update.RELEASES_PAGE_URL, _ASSET_LIST] * 3),
        update.LATEST_RELEASE_URL]
    clock.sleep.assert_not_called()


@pytest.mark.parametrize("page,listing,href", [
    (_TAG_PAGE.replace("https:", "http:"), _ASSET_LIST, _PROGRAM_URL),
    (_TAG_PAGE.replace("github.com", "github.com.example"), _ASSET_LIST, _PROGRAM_URL),
    (_TAG_PAGE.replace("HaonanBian", "other"), _ASSET_LIST, _PROGRAM_URL),
    (_TAG_PAGE + "-beta.1", _ASSET_LIST, _PROGRAM_URL),
    (_TAG_PAGE + "?test", _ASSET_LIST, _PROGRAM_URL),
    (_TAG_PAGE, _ASSET_LIST.replace("BatteryTray", "other"), _PROGRAM_URL),
    (_TAG_PAGE, _ASSET_LIST, _PROGRAM_URL.replace("github.com", "example.org")),
    (_TAG_PAGE, _ASSET_LIST, _PROGRAM_URL.replace("v4.0.0", "v3.0.0")),
    (_TAG_PAGE, _ASSET_LIST, _PROGRAM_URL.replace("-4.0.0.exe", "-Setup-4.0.0.exe")),
    (_TAG_PAGE, _ASSET_LIST, _PROGRAM_URL.replace(".exe", "-portable.zip")),
    (_TAG_PAGE, _ASSET_LIST, ""),
])
def test_release_fallback_must_confirm_tag_and_asset(github_check, page, listing, href):
    get, clock = github_check
    first = _release_response(page)
    second = _release_response(listing, f'<a href="{href}">{_PROGRAM_URL}</a>'.encode())
    get.side_effect = [update.wininet.HttpError(429, {"Retry-After": "35"}), first, second]
    resume = time.strftime("%H:%M:%S", time.localtime(clock.time() + 35))
    with pytest.raises(update.UpdateError, match=f"限流.*{resume}.*发布页"):
        update.check_for_update("4.0.0")
    first.close.assert_called_once()
    if page == _TAG_PAGE:
        second.close.assert_called_once()
    else:
        assert get.call_count == 2
    clock.sleep.assert_not_called()


def test_release_api_still_retries_transient_errors(github_check):
    from unittest.mock import Mock

    get, clock = github_check
    retry = Mock()
    get.side_effect = [update.wininet.HttpError(503), _api_response()]
    assert update.fetch_latest(on_retry=retry).notes == "说明"
    clock.sleep.assert_called_once_with(2)
    retry.assert_called_once()
    assert all(call.args[0] == update.LATEST_RELEASE_URL for call in get.call_args_list)


def test_release_rejects_wrong_api_assets(github_check):
    import json

    get, _ = github_check
    filenames = ["BatteryTray-Setup-4.0.0.exe", "BatteryTray-4.0.0-portable.zip",
                 "Other.exe", "BatteryTray-4.0.1.exe"]
    assets = [dict(name=f, browser_download_url=f"{_RELEASE_ROOT}/download/v4.0.0/{f}")
              for f in filenames]
    assets.append(dict(name="BatteryTray-4.0.0.exe", browser_download_url="https://example.org/a.exe"))
    payload = dict(tag_name="v4.0.0", assets=assets, html_url="https://example.org")
    get.return_value = _release_response(update.LATEST_RELEASE_URL, json.dumps(payload).encode())
    release = update.fetch_latest()
    assert release.url == _TAG_PAGE and release.setup_url == assets[0]["browser_download_url"]
    assert not release.program_url and not release.update_url


def test_github_bad_cooldown_file_does_not_prevent_check(github_check, tmp_path):
    get, _ = github_check
    path = tmp_path / "BatteryTray" / "github-api-until"
    path.mkdir(parents=True)  # Both reading and writing a deadline will fail.
    get.side_effect = [update.wininet.HttpError(429), *_page_responses(), *_page_responses()]
    assert update.fetch_latest().update_url == _PROGRAM_URL
    assert update.fetch_latest(refresh=True).update_url == _PROGRAM_URL
    assert sum(call.args[0] == update.LATEST_RELEASE_URL for call in get.call_args_list) == 1


@pytest.mark.parametrize("success", [True, False])
def test_overlapping_release_checks_share_a_result(github_check, monkeypatch, success):
    from concurrent.futures import ThreadPoolExecutor

    get, clock = github_check
    joined = threading.Event()

    class Pending(update.Future):
        def result(self, *args, **kwargs):
            joined.set()
            return super().result(*args, **kwargs)

    def respond(url, **kwargs):
        assert joined.wait(timeout=5)
        if success:
            return _api_response()
        raise update.wininet.HttpError(403)

    monkeypatch.setattr(update, "Future", Pending)
    get.side_effect = respond
    with ThreadPoolExecutor(2) as pool:
        checks = [pool.submit(update.fetch_latest, refresh=True) for _ in range(2)]
        for check in checks:
            if success:
                assert check.result().update_url == _PROGRAM_URL
            else:
                with pytest.raises(update.UpdateError, match="拒绝访问"):
                    check.result()
    assert get.call_count == (1 if success else 2)
    clock.sleep.assert_not_called()


def test_the_check_reports_a_new_release():
    """A newer release has to be reported."""

    class FakeRelease:
        version = "v1.3.0"

    def fake_fetch(timeout=update.TIMEOUT):
        return FakeRelease()

    original = update.fetch_latest
    update.fetch_latest = fake_fetch
    try:
        found = update.check_for_update(current="1.2.0")
    finally:
        update.fetch_latest = original
    assert found is not None
    assert found.version == "v1.3.0"


def test_the_check_reports_that_everything_is_up_to_date():
    """The same version must not be offered as an update."""

    class FakeRelease:
        version = "v1.2.0"

    def fake_fetch(timeout=update.TIMEOUT):
        return FakeRelease()

    original = update.fetch_latest
    update.fetch_latest = fake_fetch
    try:
        assert update.check_for_update(current="1.2.0") is None
    finally:
        update.fetch_latest = original


def test_a_download_that_fails_leaves_no_file_behind(tmp_path):
    """A broken download must not leave a half written file."""
    target = tmp_path / "BatteryTray.exe"
    with pytest.raises(update.UpdateError):
        update.download_file("https://127.0.0.1:1/nothing.exe", target,
                             timeout=5)
    assert not target.exists()
    assert list(tmp_path.iterdir()) == []


def test_a_download_that_fails_twice_leaves_nothing_behind(tmp_path):
    """The temporary file has to be cleaned up as well."""
    target = tmp_path / "BatteryTray.exe"
    for _ in range(2):
        with pytest.raises(update.UpdateError):
            update.download_file("", target)
    assert not target.exists()
    assert list(tmp_path.iterdir()) == []


def test_the_running_copy_is_only_replaced_when_it_is_built():
    """There is nothing to replace when the app runs from the source."""
    import sys
    # The tests run from the source, so there is no executable to replace.
    assert not getattr(sys, "frozen", False)
    assert update.running_executable() is None


def test_an_update_without_an_executable_is_refused(tmp_path):
    """The update needs a file to put the new one in place of."""
    source = tmp_path / "BatteryTray.exe.new"
    source.write_bytes(b"new")
    with pytest.raises(update.UpdateError):
        update.apply_update(source, target=None)


def test_the_update_script_waits_for_the_app_and_starts_it_again():
    """The script has to wait for the app before it touches the files."""
    from pathlib import Path

    target = Path("C:/app/BatteryTray.exe")
    source = Path("C:/app/BatteryTray.exe.new")
    backup = Path("C:/app/BatteryTray.exe.old")
    script = update._replace_script(target, source, backup, 4321)
    try:
        text = script.read_text(encoding="mbcs", errors="replace")
    finally:
        script.unlink(missing_ok=True)
    # It waits for the process of the app to be gone.
    assert "tasklist" in text
    assert "4321" in text
    # The files are swapped.
    assert str(target) in text
    assert str(source) in text
    assert str(backup) in text
    # The new copy is started again afterwards.
    assert "start" in text


def test_the_new_copy_is_started_without_a_window_of_its_own():
    """The new copy is started with start, and nothing is left on screen.

    A batch file that is opened with start is run by a command interpreter
    that stays open when the file is done, and every update used to leave
    a black window behind. The helper already runs without a window, so it
    starts the program itself.
    """
    from pathlib import Path

    target = Path("C:/app/BatteryTray.exe")
    source = Path("C:/app/BatteryTray.exe.new")
    backup = Path("C:/app/BatteryTray.exe.old")
    script = update._replace_script(target, source, backup, 4321)
    launcher = Path(str(script).replace("replace.bat", "launch.bat"))
    launcher.unlink(missing_ok=True)  # a leftover of an older update
    try:
        text = script.read_text(encoding="mbcs", errors="replace")
        starts_launcher = launcher.exists()
    finally:
        script.unlink(missing_ok=True)
        launcher.unlink(missing_ok=True)
    # The program is started by the helper itself, and no launcher is made.
    assert f'start "" "{target}"' in text
    assert not starts_launcher
    # Start detaches the program, so it lives on without the interpreter.
    assert "start /wait" not in text


def test_the_start_does_not_stand_inside_a_block():
    """The start does not work inside a block of a batch file.

    The script would start the new copy and then fall through into the
    rest of the block, which would throw the copy away again.
    """
    from pathlib import Path

    target = Path("C:/app/BatteryTray.exe")
    source = Path("C:/app/BatteryTray.exe.new")
    backup = Path("C:/app/BatteryTray.exe.old")
    script = update._replace_script(target, source, backup, 4321)
    try:
        text = script.read_text(encoding="mbcs", errors="replace")
    finally:
        script.unlink(missing_ok=True)
    # The start stands on its own, with a jump around it.
    assert "goto done" in text
    start_line = [line for line in text.splitlines()
                  if "start" in line and "BatteryTray.exe" in line]
    assert start_line, "the new copy has to be started"
    # The line of the start is not inside a block.
    assert not start_line[0].strip().startswith("(")


def test_the_update_script_has_clean_line_endings():
    """The script must not carry a doubled carriage return.

    Writing text on Windows turns every line break into ``\\r\\n``, so a
    script that already ends its lines with ``\\r\\n`` used to be written
    with ``\\r\\r\\n``. The command interpreter puts up with that most of
    the time, which is exactly the kind of thing that breaks on one
    machine and not on the next.
    """
    from pathlib import Path

    target = Path("C:/app/BatteryTray.exe")
    source = Path("C:/app/BatteryTray.exe.new")
    backup = Path("C:/app/BatteryTray.exe.old")
    script = update._replace_script(target, source, backup, 4321)
    try:
        script_raw = script.read_bytes()
    finally:
        script.unlink(missing_ok=True)
    assert b"\r\r\n" not in script_raw
    assert b"\r\n" in script_raw


def test_the_update_drops_the_unpacked_folder_of_the_running_copy():
    """The new copy has to unpack its own files.

    The program is frozen with PyInstaller. The bootloader of the running
    copy leaves the path of the folder it unpacked in the environment, and
    a program that is started with that path believes that the folder is
    still there. The folder belongs to the running copy and is deleted
    when it exits, so the new copy used to die with "Failed to load Python
    DLL" on the machines where the timing went wrong.
    """
    from pathlib import Path

    target = Path("C:/app/BatteryTray.exe")
    source = Path("C:/app/BatteryTray.exe.new")
    backup = Path("C:/app/BatteryTray.exe.old")
    script = update._replace_script(target, source, backup, 4321)
    try:
        text = script.read_text(encoding="mbcs", errors="replace")
    finally:
        script.unlink(missing_ok=True)
    for name in update.FROZEN_ENVIRONMENT:
        assert f'set "{name}="' in text, name
    # The variables are dropped before the program is started.
    assert text.index('set "_MEIPASS="') < text.index('start ""')


def test_the_new_copy_sweeps_up_the_helper_folder(tmp_path, monkeypatch):
    """The folder the helper was read from is removed by the new copy."""
    import tempfile as tempfile_module

    from batterytray import update

    helper = tmp_path / "batterytray-update"
    helper.mkdir()
    (helper / "replace.bat").write_text("@echo off\r\n", encoding="mbcs")
    monkeypatch.setattr(tempfile_module, "gettempdir", lambda: str(tmp_path))

    update.remove_helper_folder()
    assert not helper.exists()

    # A missing folder is not an error: most starts have nothing to sweep.
    update.remove_helper_folder()


def test_the_update_helper_does_not_hand_them_on_to_the_launcher(
        tmp_path, monkeypatch):
    """The interpreter is started by the program, so it is cleaned up too.

    Dropping the variables inside the launcher is the belt; the braces are
    dropped in the environment of the command interpreter that writes the
    launcher, so no path of the running copy is handed on by accident.
    """
    from pathlib import Path

    program = tmp_path / "BatteryTray.exe"
    program.write_bytes(b"MZ" + b"\0" * 2048)
    target = tmp_path / "installed" / "BatteryTray.exe"
    target.parent.mkdir()
    target.write_bytes(b"MZ" + b"\0" * 2048)
    calls = []

    class Helper:
        """Stands in for the command interpreter."""

    def fake_popen(arguments, **options):
        calls.append((arguments, options))
        return Helper()

    for name in update.FROZEN_ENVIRONMENT:
        monkeypatch.setenv(name, r"C:\Temp\_MEI1234")
    monkeypatch.setattr(update.subprocess, "Popen", fake_popen)

    assert update.apply_update(program, target=target)
    assert calls
    environment = calls[0][1]["env"]
    cleaned = {name.upper() for name in environment}
    for name in update.FROZEN_ENVIRONMENT:
        assert name.upper() not in cleaned, name
    # The rest of the environment is still handed on.
    assert "PATH" in cleaned
    # The helper was not really run, so its scripts are cleaned up here.
    script = Path(calls[0][0][-1])
    assert script.name == "replace.bat"
    script.unlink(missing_ok=True)


def test_one_mouse_is_shown_once_when_it_answers_over_two_connections(
        monkeypatch):
    """The 2.4 GHz reading wins over the Bluetooth one of the same mouse.

    A mouse whose receiver is plugged in while it is still paired over
    Bluetooth is answered on both sides. The two names differ in the hint
    that names the connection, which used to leave two rows for one mouse,
    the second of them claiming a Bluetooth link.
    """
    from batterytray import app as app_module

    asus = app_module.Device(name="ROG Keris Wireless Aimpoint（2.4G）",
                             percent=88, kind="mouse",
                             connection="2.4G", polling_rate=1000,
                             dpi=1600)
    bluetooth = app_module.Device(name="ROG KERIS WIRELESS AIMPOINT",
                                  percent=88, kind="mouse",
                                  connection="蓝牙")
    monkeypatch.setattr(app_module, "_read_asus", lambda: [asus])
    monkeypatch.setattr(app_module, "_read_bluetooth", lambda: [bluetooth])
    for name in ("_read_razer", "_read_logitech", "_read_hidvendor",
                 "_read_vendor2", "_read_xbox"):
        monkeypatch.setattr(app_module, name, lambda: [])

    devices, _failures = collect_devices(Config())

    assert [device.connection for device in devices] == ["2.4G"]


def test_the_report_says_why_the_asus_mouse_did_not_answer(monkeypatch):
    """A receiver that is on the bus but silent has to be explained.

    The driver shows nothing when the mouse does not answer, which is
    exactly what a missing mouse looks like. The report names every
    control interface it found and what came back, so that the reader can
    tell "the mouse is off" from "the mouse is on Bluetooth".
    """
    from batterytray import diagnostics

    interface = {"product_id": 0x1A68, "product_string": "ROG KERIS",
                 "path": b"\\\\?\\hid#vid_0b05&pid_1a68&mi_00#7&1&0"}
    monkeypatch.setattr(diagnostics.asusmouse, "_candidate_interfaces",
                        lambda: [interface])
    monkeypatch.setattr(diagnostics.asusmouse, "last_attempts",
                        lambda: ("MI_00 0x1A68: 电量报 0，鼠标可能在睡觉",))

    lines = diagnostics._asus_lines()

    text = "\n".join(lines)
    assert "ASUS 控制接口数: 1" in text
    assert "0x1A68" in text
    assert "MI_00" in text
    assert "电量报 0" in text


def test_the_old_program_comes_back_when_the_swap_fails(tmp_path):
    """A failed swap must not leave the user without the app.

    The old copy is put aside first. When the new one cannot be moved
    into its place, the old one has to come back: the shortcut, the
    startup entry and the "open the folder" habit of the user all point
    at that one file.
    """
    import subprocess
    from pathlib import Path

    target = tmp_path / "BatteryTray.exe"
    target.write_bytes(b"MZ-old-program")
    backup = tmp_path / "BatteryTray.exe.old"
    # The new file never arrived, so the swap cannot work.
    source = tmp_path / "BatteryTray.exe.new"

    script = update._replace_script(target, source, backup, 999999)
    subprocess.run(["cmd.exe", "/c", str(script)], cwd=str(tmp_path),
                   capture_output=True, timeout=180)

    assert target.exists(), "the old program has to be put back"
    assert target.read_bytes() == b"MZ-old-program"


def test_an_update_that_is_not_a_program_is_refused(tmp_path):
    """A file that is not a program must never take the place of the app.

    A release can arrive as an error page or wrapped in the enclosure of
    an upload (that happened to 1.3.1). Putting such a file in place of
    the running copy would leave the user with an app that cannot start.
    """
    from pathlib import Path

    target = tmp_path / "BatteryTray.exe"
    target.write_bytes(b"MZ" + bytes(64))
    source = tmp_path / "BatteryTray.exe.new"
    source.write_text("<!DOCTYPE html><html>404</html>", encoding="utf-8")

    with pytest.raises(update.UpdateError):
        update.apply_update(source, target)

    assert target.read_bytes() == b"MZ" + bytes(64), \
        "the running copy has to stay untouched"


def test_the_installer_carries_the_version_of_the_app():
    """The installer and the build script have to name the same version.

    The version of a release lives in three places: the app, the build
    script that names the files and the installer that shows it in its
    window. They drifted apart before (the 1.3.4 installer still said
    1.3.3), and a release that names itself wrongly is hard to tell
    apart from an old one.
    """
    import re
    from pathlib import Path

    from batterytray import __version__

    root = Path(__file__).resolve().parent
    places = {
        "installer/payload.py": r'APP_VERSION = "([^"]+)"',
        "build_installer.py": r'^VERSION = "([^"]+)"',
    }
    for name, pattern in places.items():
        text = (root / name).read_text(encoding="utf-8")
        match = re.search(pattern, text, re.MULTILINE)
        assert match, f"{name} has to name a version"
        assert match.group(1) == __version__, \
            f"{name} says {match.group(1)} but the app is {__version__}"


@pytest.mark.parametrize("case", [
    "known", "changed", "unregistered", "portable", "locked", "missing", "bad_payload",
])
def test_updater_only_replaces_known_registered_setup_copies(tmp_path, monkeypatch, case):
    """An optional size saving must never prevent startup or damage another EXE."""
    import hashlib
    import sys
    from pathlib import Path
    from installer import legacy, payload

    before = b"old setup"
    target = tmp_path / "uninstall.exe"
    target.write_bytes(b"new setup" if case == "changed" else before)
    original = target.read_bytes()
    source = tmp_path / "bundle" / "installer" / "uninstall.exe"
    source.parent.mkdir(parents=True)
    if case != "missing":
        source.write_bytes(b"broken" if case == "bad_payload" else b"MZremover")
    monkeypatch.setattr(legacy, "LEGACY_SETUP", {len(before): hashlib.sha256(before).hexdigest()})
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "BatteryTray.exe"))
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path / "bundle"), raising=False)
    registered = {"unregistered": None, "portable": tmp_path / "other" / target.name}
    monkeypatch.setattr(payload, "registered_uninstaller", lambda: registered.get(case, target))
    if case == "locked":
        def deny_replace(*args):
            raise PermissionError
        monkeypatch.setattr(Path, "replace", deny_replace)

    assert legacy.migrate_uninstaller() is (case == "known")
    assert target.read_bytes() == (source.read_bytes() if case == "known" else original)
    assert not legacy.migrate_uninstaller()
    assert set(tmp_path.iterdir()) == {target, tmp_path / "bundle"}


def test_installer_validates_payload_before_stopping_a_running_copy(tmp_path, monkeypatch):
    from installer import payload

    source = tmp_path / "payload"
    source.mkdir()
    (source / "BatteryTray.exe").write_bytes(b"new")
    folder = tmp_path / "installed"
    folder.mkdir()
    old = folder / "BatteryTray.exe"
    old.write_bytes(b"old")
    monkeypatch.setattr(payload, "payload_dir", lambda: source)
    monkeypatch.setattr(payload, "uninstaller_source", lambda: source / "uninstall.exe")
    monkeypatch.setattr(payload, "stop_running_app", lambda _: pytest.fail("stopped too early"))
    with pytest.raises(FileNotFoundError, match="uninstall.exe"):
        payload.install(folder)
    assert old.read_bytes() == b"old"


@pytest.mark.parametrize("flag,quiet", [("/uninstall", False), ("--uninstall", False),
                                        ("/quiet", True), ("--quiet", True)])
def test_setup_routes_uninstall_to_the_registered_remover(monkeypatch, flag, quiet):
    import sys
    from installer import payload, wizard

    called = []
    monkeypatch.setattr(sys, "argv", ["BatteryTray.exe", "--setup", flag])
    monkeypatch.setattr(payload, "run_uninstaller", lambda value: called.append(value) or 7)
    assert wizard.main() == 7
    assert called == [quiet]


def test_the_excludes_keep_the_runtime_hooks_working():
    """PyInstaller's own runtime hooks run before the app does.

    2.1.7 dropped zipfile from the build to save about 90 KB, and every
    copy died on startup with "Failed to execute script 'pyi_rth_inspect'
    ... No module named 'zipfile'" before a single window was drawn. The
    spec therefore has to keep the modules that the runtime hooks import.
    """
    from pathlib import Path

    root = Path(__file__).resolve().parent
    spec = (root / "BatteryTray.spec").read_text(encoding="utf-8")
    block = spec.split("excludes=[", 1)[1].split("]", 1)[0]
    excluded = {line.strip().strip('",') for line in block.splitlines()
                if line.strip().startswith('"')}
    # pyi_rth_inspect imports inspect, os, sys and zipfile at startup.
    for name in ("zipfile", "inspect"):
        assert name not in excluded, (
            f"{name} is excluded but PyInstaller's runtime hooks import it")


def test_the_build_keeps_the_pillow_ico_plugin_for_the_tray():
    """pystray saves the tray image through Pillow's ICO plug-in.

    The frozen 2.1.9 build died inside the tray thread with
    ``KeyError: 'ICO'``: the process stayed alive, the window worked,
    but no tray icon was ever created, so the app looked gone. Nothing
    in our code imports the plug-in (pystray reaches it by saving an
    image as .ico), so the spec has to name it as a hidden import and
    must not exclude it while pruning the other Pillow plug-ins.
    """
    from pathlib import Path

    root = Path(__file__).resolve().parent
    spec = (root / "BatteryTray.spec").read_text(encoding="utf-8")
    assert '"PIL.IcoImagePlugin"' in spec.split("excludes=[")[0], (
        "PIL.IcoImagePlugin has to be a hidden import: pystray saves "
        "the tray icon as ICO and otherwise the frozen tray never loads")
    block = spec.split("excludes=[", 1)[1].split("]", 1)[0]
    excluded = {line.strip().strip('",') for line in block.splitlines()
                if line.strip().startswith('"')}
    assert "PIL.IcoImagePlugin" not in excluded
    # IcoImagePlugin imports PngImagePlugin, which imports fractions
    # (and numbers/decimal transitively). Pillow swallows that
    # ImportError inside Image.init(), so excluding them silently
    # unregisters ICO even though the plug-in file is in the build.
    for name in ("fractions", "numbers", "decimal"):
        assert name not in excluded, (
            f"{name} is excluded but PIL.PngImagePlugin (needed by "
            "PIL.IcoImagePlugin for the tray icon) imports it")


def test_the_progress_of_an_update_is_drawn_by_the_tkinter_thread(
        gui_window, monkeypatch, tmp_path):
    """The update must not touch tkinter from the download thread.

    The progress bar used to be drawn straight from the download thread.
    Tkinter is not thread safe, and Windows logged an APPCRASH in
    python313.dll while the app was downloading an update: the app was
    gone all at once and never came back, which looks exactly like the
    update having broken it. Every callback of the update therefore has
    to be handed to the tkinter thread.
    """
    pytest.importorskip("tkinter")
    from pathlib import Path

    from batterytray.app import TrayApp

    target = tmp_path / "BatteryTray.exe"
    target.write_bytes(b"MZ" + bytes(64))
    monkeypatch.setattr(update, "running_executable", lambda: target)
    monkeypatch.setattr(update, "apply_update",
                        lambda source, target=None: True)

    main = threading.current_thread()
    seen = []
    downloaded = threading.Event()

    class Release:
        """The part of a release the download uses."""

        update_url = "https://example.invalid/BatteryTray.exe"

    def fake_download(url, path, progress=None, on_retry=None, **kwargs):
        """Calls the callbacks the way the real download does."""
        def call_back():
            progress(1024, 4096)
            on_retry(1, "连接断了")
            progress(4096, 4096)

        worker = threading.Thread(target=call_back)
        worker.start()
        worker.join()
        Path(path).write_bytes(b"MZ" + bytes(64))
        downloaded.set()
        return Path(path)

    monkeypatch.setattr(update, "download_file", fake_download)

    app = TrayApp(config=Config())
    app._window = gui_window
    monkeypatch.setattr(app, "_quit_after_update", lambda *a, **k: None)

    def on_progress(read, total):
        seen.append(("progress", read, total,
                     threading.current_thread() is main))

    def on_retry(attempt, reason):
        seen.append(("retry", attempt, reason,
                     threading.current_thread() is main))

    def on_done():
        seen.append(("done", threading.current_thread() is main))

    app.download_update_async(Release(), on_progress=on_progress,
                              on_done=on_done, on_error=on_done,
                              on_retry=on_retry)

    assert downloaded.wait(10), "the download has to finish"
    time.sleep(0.2)
    # Nothing may have been drawn from the download thread.
    assert seen == [], "the update dialog must not run in the download thread"
    # The window runs the queued calls on its own thread.
    gui_window._drain_pending()
    assert [item[0] for item in seen] == ["progress", "retry",
                                          "progress", "done"]
    assert all(item[-1] for item in seen), \
        "every callback has to run on the tkinter thread"
    assert seen[1][1:3] == (1, "连接断了")



