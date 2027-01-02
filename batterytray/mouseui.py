"""Shared interpretation of the settings reported by each mouse driver."""

from __future__ import annotations

from .drivers import bluetooth, mouseadapter, mouseconfig


def mouse_connected(device) -> bool:
    return (device.kind == "mouse" and device.connected
            and (not device.bluetooth_container
                 or bluetooth.container_connected(device.bluetooth_container) is not False))


def mouse_available(devices, name, product_id, address) -> bool:
    """Check the original transport and address, including clicks between polls."""
    return any(d.original_name == name
               and d.product_id == product_id and d.address == address
               and mouse_connected(d)
               for d in devices)


def default_stages(settings: mouseadapter.MouseSettings, vendor: str) -> tuple[int, ...]:
    """Offer a reset only for a known, fully reported stage layout."""
    if vendor == "asus":
        # P709 has the same four slots over USB, 2.4 GHz and Bluetooth.
        defaults = (400, 800, 1600, 3200)
    elif vendor == "razer":
        defaults = mouseconfig.DEFAULT_STAGES
    else:
        return ()
    return defaults if len(settings.stages) == len(defaults) else ()


def settings_complete(settings: mouseadapter.MouseSettings, vendor: str) -> bool:
    """Only enable writes when the device supplied the necessary values."""
    if settings.polling_rate not in settings.supported_rates:
        return False
    if vendor == "asus":
        # ROG writes individual stages, even when the active stage is unknown.
        return bool(settings.stages)
    return (vendor == "razer"
            and mouseconfig.MIN_DPI <= settings.dpi <= mouseconfig.MAX_DPI)


def function_label(mapping: mouseadapter.ButtonMapping,
                   options: dict[str, tuple[str, int, int]], vendor: str) -> str:
    """Match a button assignment to a menu label without truncating ROG codes."""
    if mapping.is_default:
        return "默认值"
    if vendor == "razer" and mapping.function_id != mouseconfig.FUNCTION_DEFAULT:
        return mapping.label
    size = 2 if vendor == "asus" else 1
    if len(mapping.data) >= size:
        assigned = int.from_bytes(mapping.data[:size], "little")
        for label, (kind, _, code) in options.items():
            if kind == "code" and code == assigned:
                return label
    return mapping.label
