"""Battery levels of controllers reported by XInput.

The two bytes are the battery type and a coarse level. XInput does not
report charging status. A Bluetooth controller can have an active XInput
slot but no XInput battery. Its level comes from the Bluetooth driver.

https://learn.microsoft.com/windows/win32/api/xinput/ns-xinput-xinput_battery_information
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
from dataclasses import dataclass

# The number of players XInput knows about.
MAX_USERS = 4

# The kinds of battery a controller can have.
BATTERY_TYPE_DISCONNECTED = 0x00
BATTERY_TYPE_WIRED = 0x01
BATTERY_TYPE_ALKALINE = 0x02
BATTERY_TYPE_NIMH = 0x03
BATTERY_TYPE_UNKNOWN = 0xFF

# Representative percentages for XInput's four levels. Keep low at the
# default warning threshold and medium at the existing midpoint.
_LEVEL_PERCENT = {0: 0, 1: 20, 2: 50, 3: 100}

# The error that XInput answers with when nothing is plugged in.
ERROR_SUCCESS = 0
ERROR_DEVICE_NOT_CONNECTED = 1167


class XINPUT_GAMEPAD(ctypes.Structure):
    """The state of the buttons and the sticks of a gamepad."""

    _fields_ = [
        ("wButtons", wt.WORD),
        ("bLeftTrigger", ctypes.c_ubyte),
        ("bRightTrigger", ctypes.c_ubyte),
        ("sThumbLX", wt.SHORT),
        ("sThumbLY", wt.SHORT),
        ("sThumbRX", wt.SHORT),
        ("sThumbRY", wt.SHORT),
    ]


class XINPUT_STATE(ctypes.Structure):
    """The full state of a controller."""

    _fields_ = [
        ("dwPacketNumber", wt.DWORD),
        ("Gamepad", XINPUT_GAMEPAD),
    ]


class XINPUT_BATTERY_INFORMATION(ctypes.Structure):
    """The battery of a controller."""

    _fields_ = [
        ("BatteryType", ctypes.c_ubyte),
        ("BatteryLevel", ctypes.c_ubyte),
    ]


@dataclass(frozen=True)
class XboxDevice:
    """One controller that XInput knows about."""

    name: str
    percent: int | None
    charging: bool
    connected: bool
    wireless: bool | None


def _load_xinput() -> ctypes.WinDLL | None:
    """Loads the XInput library.

    Several versions exist. The newest one is tried first, because it
    knows the newest controllers.
    """
    for name in ("xinput1_4", "xinput1_3", "xinput9_1_0"):
        try:
            dll = ctypes.WinDLL(name)
            if hasattr(dll, "XInputGetBatteryInformation"):
                return dll
        except OSError:
            continue
    return None


def read_devices() -> list[XboxDevice]:
    """Reads the battery of every controller that XInput knows about.

    A controller that is plugged into a cable has no battery, so it is
    reported with an unknown level instead of a made up one.
    """
    dll = _load_xinput()
    if dll is None:
        return []

    dll.XInputGetBatteryInformation.argtypes = [
        wt.DWORD, ctypes.c_ubyte, ctypes.POINTER(XINPUT_BATTERY_INFORMATION)]
    dll.XInputGetBatteryInformation.restype = wt.DWORD
    dll.XInputGetState.argtypes = [
        ctypes.c_ulong, ctypes.POINTER(XINPUT_STATE)]
    dll.XInputGetState.restype = wt.DWORD

    found: list[XboxDevice] = []
    for user in range(MAX_USERS):
        state = XINPUT_STATE()
        # The state is asked for first, because it says whether there is
        # a controller at all.
        if dll.XInputGetState(user, ctypes.byref(state)) != ERROR_SUCCESS:
            continue

        battery = XINPUT_BATTERY_INFORMATION()
        result = dll.XInputGetBatteryInformation(user, 0,
                                                 ctypes.byref(battery))
        if result == ERROR_DEVICE_NOT_CONNECTED:
            continue
        battery_type = (battery.BatteryType if result == ERROR_SUCCESS
                        else BATTERY_TYPE_UNKNOWN)
        if battery_type == BATTERY_TYPE_DISCONNECTED:
            continue
        wireless = None
        if battery_type in (BATTERY_TYPE_ALKALINE, BATTERY_TYPE_NIMH):
            wireless = True
        elif battery_type == BATTERY_TYPE_WIRED:
            wireless = False
        found.append(XboxDevice(
            name=f"Xbox 手柄 {user + 1}",
            percent=_LEVEL_PERCENT.get(battery.BatteryLevel) if wireless else None,
            charging=False,
            connected=True,
            wireless=wireless,
        ))
    return found
