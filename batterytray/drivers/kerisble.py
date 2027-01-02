"""ROG Keris Wireless Aimpoint (P709) over its Windows FFF0 GATT service.

The BLE transport uses 20-byte frames, with no HID report ID. The selected
PnP address, VID and PID must all be part of the same present interface.
"""

from __future__ import annotations

import ctypes as ct
import re
import struct
import time
import uuid
from ctypes import wintypes as wt
from dataclasses import replace

from . import asusmouse as rog
from .bluetooth import GUID

_SERVICE = "{0000fff0-0000-1000-8000-00805f9b34fb}"
_INTERFACE = re.compile(
    re.escape("\\\\?\\bthledevice#" + _SERVICE) +
    r"_dev_vid&020b05_pid&1a6a(?:_rev&[0-9a-f]{4})?_([0-9a-f]{12})#[^#]+#" +
    re.escape(_SERVICE)
)
_SIZE = 20


def is_keris(name: str) -> bool:
    return " ".join(name.replace("_", " ").upper().split()) == "ROG KERIS WIRELESS AIMPOINT"


def _paths() -> list[str]:
    """Current service interfaces only. Exclude historic pairings."""
    cm = ct.WinDLL("cfgmgr32")
    guid = GUID.from_buffer_copy(uuid.UUID(_SERVICE).bytes_le)
    count = wt.DWORD()
    for _ in range(2):
        if cm.CM_Get_Device_Interface_List_SizeW(ct.byref(count), ct.byref(guid), None, 0):
            break
        buf = ct.create_unicode_buffer(count.value)
        status = cm.CM_Get_Device_Interface_ListW(ct.byref(guid), None, buf, count, 0)
        if not status:
            return [path for path in buf[:].split("\0") if path]
        if status != 0x1A:  # CR_BUFFER_SMALL, hotplug between calls
            break
    raise rog.AsusMouseError("无法枚举月刃蓝牙服务，请刷新设备列表。")


def _select(address: str) -> str:
    address = address.replace(":", "").replace("-", "").lower()
    if not re.fullmatch("[a-f0-9]{12}", address) or address == "0" * 12:
        raise rog.AsusMouseError("无法确认月刃蓝牙地址，请刷新设备列表。")
    matches = [p for p in _paths() if (m := _INTERFACE.fullmatch(p.lower()))
               and m[1] == address]
    if len(matches) != 1:
        raise rog.AsusMouseError("未找到唯一匹配的月刃蓝牙服务。请确认连接后重新读取。")
    return matches[0]


class _UUID(ct.Structure):
    _fields_ = [("short", wt.BYTE), ("value", GUID)]


class _Service(ct.Structure):
    _fields_ = [("uuid", _UUID), ("handle", wt.WORD)]


class _Characteristic(ct.Structure):
    _fields_ = [("service", wt.WORD), ("uuid", _UUID), ("handle", wt.WORD),
                ("value", wt.WORD), ("broadcast", wt.BYTE), ("read", wt.BYTE),
                ("write", wt.BYTE), ("write_no_response", wt.BYTE),
                ("signed", wt.BYTE), ("notify", wt.BYTE), ("indicate", wt.BYTE),
                ("extended", wt.BYTE)]


def _check(status: int) -> None:
    if status:
        raise rog.AsusMouseError(
            f"月刃蓝牙通信失败（0x{status & 0xffffffff:08X}）。请唤醒鼠标，关闭奥创设备页后重试。")


class _Gatt:
    """Single Windows service handle. No pairing, scanning or notification changes."""

    def __init__(self, address: str, *, read_only=False):
        path = _select(address)
        self._kernel = ct.WinDLL("kernel32", use_last_error=True)
        self._api = ct.WinDLL("BluetoothApis")
        create = self._kernel.CreateFileW
        create.restype = wt.HANDLE
        create.argtypes = [wt.LPCWSTR, wt.DWORD, wt.DWORD, ct.c_void_p,
                           wt.DWORD, wt.DWORD, wt.HANDLE]
        access = 0x80000000 if read_only else 0xC0000000
        handle = create(path, access, 3, None, 3, 0, None)
        if handle == wt.HANDLE(-1).value:
            _check(ct.get_last_error() or 1)
        self._handle = wt.HANDLE(handle)
        try:
            count = wt.WORD()
            services = (_Service * 8)()
            _check(self._api.BluetoothGATTGetServices(
                self._handle, len(services), services, ct.byref(count), 0))
            selected = [s for s in services[:count.value]
                        if s.uuid.short and s.uuid.value.Data1 & 0xffff == 0xFFF0]
            if len(selected) != 1:
                raise rog.AsusMouseError("月刃蓝牙服务标识不匹配。")
            chars = (_Characteristic * 16)()
            _check(self._api.BluetoothGATTGetCharacteristics(
                self._handle, ct.byref(selected[0]), len(chars), chars, ct.byref(count), 0))
            self._chars = sorted(chars[:count.value], key=lambda c: c.handle)
            if (any(c.service != selected[0].handle or not c.uuid.short for c in self._chars)
                    or [c.uuid.value.Data1 & 0xffff for c in self._chars] != [0xFFF1, 0xFFF2, 0xFFF4]
                    or not self._chars[0].write or not self._chars[1].read):
                raise rog.AsusMouseError("月刃蓝牙接口与已知型号不符，已停止通信。")
            self._tx, self._rx, _ = self._chars
        except BaseException:
            self.close()
            raise

    def exchange(self, frame: bytes) -> bytes:
        if self._handle is None or len(frame) != _SIZE:
            raise rog.AsusMouseError("蓝牙连接已关闭或请求长度错误。")
        value = ct.create_string_buffer(struct.pack("<I", _SIZE) + frame)
        _check(self._api.BluetoothGATTSetCharacteristicValue(
            self._handle, ct.byref(self._tx), value, None, 0))
        # Force a device read. Windows can otherwise return the previous command.
        data = ct.create_string_buffer(520)
        for delay in (0.015, 0.05, 0.1):
            time.sleep(delay)
            _check(self._api.BluetoothGATTGetCharacteristicValue(
                self._handle, ct.byref(self._rx), len(data), data, None, 4))
            size, = struct.unpack_from("<I", data)
            if size == _SIZE and data[4:6] == frame[:2]:
                return data[4:4 + _SIZE]
        raise rog.AsusMouseError("未收到匹配的月刃蓝牙回复，请移动鼠标后重试。")

    def close(self):
        if self._handle is not None:
            self._kernel.CloseHandle(self._handle)
            self._handle = None


RATES = (125, 250)
_CHANGED = "鼠标配置已变化，请重新读取后再操作。"


class KerisController:
    """Use the active onboard profile. Never fall back to a USB device."""

    def __init__(self, address: str):
        self._link = _Gatt(address)
        self._snapshot = None
        self._buttons = {}

    def close(self):
        self._link.close()

    def _query(self, sub: int, page=0) -> bytes:
        header = bytes((rog.FAMILY_READ, sub, page))
        reply = self._link.exchange(header.ljust(_SIZE, b"\0"))
        if len(reply) != _SIZE or not reply.startswith(header):
            raise rog.AsusMouseError("月刃蓝牙返回了其他设置页，请重新读取。")
        return reply

    def _write(self, sub: int, *words: int):
        frame = struct.pack("<BB" + "H" * len(words), rog.FAMILY_WRITE, sub, *words)
        reply = self._link.exchange(frame.ljust(_SIZE, b"\0"))
        if len(reply) != _SIZE or not reply.startswith(frame[:2]):
            raise rog.AsusMouseError("月刃没有确认写入。请重新读取。")

    def _profile(self):
        data = self._query(rog.SUB_DEVICE_INFO)
        profile, active = data[10:12]
        if profile > rog.PROFILE_COUNT or not 1 <= active <= rog.DPI_STAGE_COUNT:
            raise rog.AsusMouseError("月刃未返回有效的配置或当前 DPI 挡位。")
        return profile, active

    def _read_settings(self):
        profile, active = self._profile()
        # Page zero reports FFFF for separate-axis stages on P709. Page 2
        # contains all four X/Y pairs, starting at byte 4 (no HID prefix).
        pairs = self._query(rog.SUB_SETTING, rog.SUB_DPI_XY)
        stages = []
        for x, y in struct.iter_unpack("<HH", pairs[4:]):
            if x != y:
                raise rog.AsusMouseError("鼠标使用独立 X/Y DPI。为保留两轴设置，请先在奥创中核对。")
            dpi = (x + 1) * rog.DPI_INCREMENT
            if not rog.MIN_DPI <= dpi <= rog.MAX_DPI:
                raise rog.AsusMouseError("月刃返回了无效的 DPI 挡位。")
            stages.append(rog.AsusDpiStage(dpi, dpi))
        # The wired rate is in the low byte. P709 BLE uses the upper
        # nibble of the same little-endian field (1003 on FW 3.00.09).
        code = self._query(rog.SUB_SETTING)[13] >> 4
        if code >= len(RATES):
            raise rog.AsusMouseError("无法识别月刃蓝牙回报率，请重新读取。")
        if self._profile() != (profile, active):
            raise rog.AsusMouseError(_CHANGED)
        return rog.AsusMouseSettings(dpi_stages=stages, polling_rate=RATES[code],
                                     active_profile=profile, active_dpi_stage=active)

    def get_settings(self):
        self._buttons.clear()
        self._snapshot = None
        self._snapshot = self._read_settings()
        return self._snapshot

    def _require_same_settings(self):
        if self._snapshot is None or self._read_settings() != self._snapshot:
            raise rog.AsusMouseError(_CHANGED)

    def apply_settings(self, *, polling_rate=None, stages=()):
        if (polling_rate is not None and (type(polling_rate) is not int or polling_rate not in RATES)
                or stages and len(stages) != rog.DPI_STAGE_COUNT):
            raise rog.AsusMouseError("请检查蓝牙回报率和挡位数量。")
        for stage in stages:
            if (type(stage.dpi_x) is not int or stage.dpi_x != stage.dpi_y
                    or not rog.MIN_DPI <= stage.dpi_x <= rog.MAX_DPI
                    or stage.dpi_x % rog.DPI_INCREMENT):
                raise rog.AsusMouseError("DPI 必须在 100–36000 之间且为 50 的整数倍。")
        self._require_same_settings()
        expected = replace(self._snapshot, dpi_stages=list(self._snapshot.dpi_stages))
        self._snapshot = None
        for index, stage in enumerate(stages):
            if stage == expected.dpi_stages[index]:
                continue
            value = stage.dpi_x // rog.DPI_INCREMENT - 1
            # P709 X/Y selectors 0x0C..0x0F. No USB profile-save command.
            self._write(rog.SUB_SET, 0x0C + index, value, value)
            expected.dpi_stages[index] = stage
            if self._read_settings() != expected:
                raise rog.AsusMouseError(f"第 {index + 1} 挡 DPI 回读不一致，已停止后续写入。")
        if polling_rate is not None and polling_rate != expected.polling_rate:
            self._write(rog.SUB_SET, 4, RATES.index(polling_rate))
            expected.polling_rate = polling_rate
            if self._read_settings() != expected:
                raise rog.AsusMouseError("蓝牙回报率回读不一致，已停止后续写入。")
        self._snapshot = expected

    def _read_buttons(self):
        # Page 0 holds all eight physical buttons. Do not touch the extended page.
        codes = struct.unpack_from("<8H", self._query(rog.SUB_BUTTONS), 4)
        if 0xFFFF in codes or self._snapshot is None or self._profile()[0] != self._snapshot.active_profile:
            raise rog.AsusMouseError("未读到完整的月刃按键映射。")
        return dict(zip(rog.BUTTON_ORDER, codes))

    def list_buttons(self):
        self._buttons = self._read_buttons()
        return list(self._buttons)

    def get_button_mapping(self, button_id):
        return rog.AsusButtonMapping(button_id, self._buttons[button_id])

    def set_button_action(self, button_id, action_code):
        if (button_id not in self._buttons or button_id == 0x01F0
                or action_code not in rog.ACTION_CODES):
            raise rog.AsusMouseError("请保留左键并选择有效的按键映射。")
        self._require_same_settings()
        if self._read_buttons() != self._buttons:
            raise rog.AsusMouseError(_CHANGED)
        if self._buttons[button_id] == action_code:
            return
        expected = {**self._buttons, button_id: action_code}
        self._buttons.clear()
        self._write(rog.SUB_SET_BUTTON, 0, button_id, action_code)
        if self._read_buttons() != expected:
            raise rog.AsusMouseError("按键映射回读不一致，已停止后续写入。")
        self._buttons = expected

    def reset_button(self, button_id):
        self.set_button_action(button_id, button_id)

    assign_button_code = set_button_action
