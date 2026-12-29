"""The 17-byte Compx battery exchange shared by both HID drivers.

Reference: 435311382/Volt, src/ProtocolsVendor.cs (Compx17Protocol).
The report ID is part of the 17 bytes, including for the checksum.
"""


def frame(command: int, body: bytes = b"") -> bytes:
    if len(body) > 14:
        raise ValueError("Compx payload exceeds 14 bytes")
    data = bytes((0x08, command)) + body.ljust(14, b"\x00")
    return data + bytes(((0x55 - sum(data)) & 0xFF,))


def is_reply(data: bytes, command: int = 0x04) -> bool:
    return (len(data) >= 17 and data[:2] == bytes((0x08, command))
            and sum(data[:17]) & 0xFF == 0x55)


def parse(data: bytes) -> tuple[int, bool] | None:
    if not is_reply(data) or data[6] > 100:
        return None
    return data[6], data[7] != 0


def is_battery_reply(data: bytes) -> bool:
    """Skip echoed requests and empty reports while waiting for a live level."""
    reading = parse(data)
    return reading is not None and reading[0] > 0
