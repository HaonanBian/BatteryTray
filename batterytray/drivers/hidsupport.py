"""A shared helper for listing the HID interfaces of the machine.

The ``hid`` package talks to the HID subsystem of Windows through a
native library. On some machines that library is refused, for example
because the process may not open the HID device or because the subsystem
is not available at all. The failure then reaches the caller as an
exception.

A driver that cannot even list the interfaces has nothing to report, but
it must not take the other drivers down with it. Every driver therefore
asks through this helper, which turns the failure into an empty list.

The failure is remembered as well. A driver that quietly gets nothing back
looks exactly like a machine that has no HID device attached, so the reason
would be lost. The counter lets the app report it.
"""

from __future__ import annotations

import re
import threading
from contextlib import contextmanager
from dataclasses import dataclass

import hid


# How many times the HID subsystem refused to answer since the app started.
_failure_count = 0
_last_error = ""

# One enumeration per poll cycle. A single poll asks every driver in turn,
# and each of them used to enumerate all HID interfaces on its own, so the
# same native call ran half a dozen times per minute. While a cycle is open
# (see :func:`begin_cycle`) the answer is reused; outside a cycle nothing is
# cached, so a one-off question (mouse settings, a diagnostic report) still
# sees the devices as they are right now. The cache lives on the thread that
# opened the cycle, because the poll loop and the diagnostic report run on
# different threads.
_cycle = threading.local()


@dataclass(frozen=True)
class Probe:
    """One battery query, including failures normally skipped by a driver."""

    interface: dict
    protocol: str
    status: str
    detail: str


@contextmanager
def capture_probes():
    """Keep only this report's queries, isolated from the polling thread."""
    previous = getattr(_cycle, "probes", None)
    previous_errors = getattr(_cycle, "errors", None)
    probes: list[Probe] = []
    _cycle.probes = probes
    _cycle.errors = []
    begin_cycle()
    try:
        yield probes
    finally:
        end_cycle()
        _cycle.probes = previous
        _cycle.errors = previous_errors


def diagnosing() -> bool:
    return getattr(_cycle, "probes", None) is not None


def record_probe(dev: dict, protocol: str,
                 error: Exception | str | None = None) -> None:
    """Only a deadline or an OS timeout is a timeout, never just a missing device."""
    if not diagnosing():
        return
    status = "成功"
    detail = ""
    if isinstance(error, Exception) and isinstance(error.__cause__, TimeoutError):
        error = error.__cause__
    if error is not None:
        status = "请求超时" if isinstance(error, TimeoutError) else "读取失败"
        detail = str(error) or type(error).__name__
    _cycle.probes.append(Probe(dev, protocol, status, detail))


def begin_cycle() -> None:
    """Starts a poll cycle whose enumeration may be shared by all drivers."""
    _cycle.cache = {}
    _cycle.depth = getattr(_cycle, "depth", 0) + 1


def end_cycle() -> None:
    """Ends the innermost poll cycle and drops its cached enumeration."""
    depth = getattr(_cycle, "depth", 0) - 1
    _cycle.depth = max(0, depth)
    if depth <= 0:
        _cycle.cache = None


def enumerate_interfaces(vendor_id: int | None = None) -> list[dict]:
    """Lists the HID interfaces of the machine.

    Returns an empty list when the HID subsystem cannot be reached. The
    caller then simply finds no device, which is the same outcome as a
    machine that has no HID device attached.
    """
    cache = getattr(_cycle, "cache", None)
    if cache is None:
        return _enumerate(vendor_id) or []

    # Every poll needs the full list for the multi-vendor drivers. Filter
    # that snapshot in memory, returning independent records to each caller.
    if None not in cache:
        cache[None] = _enumerate()
    entries = cache[None]
    if entries is not None:
        return [dict(d) for d in entries
                if vendor_id is None or d.get("vendor_id") == vendor_id]

    # A failed full scan must not prevent a narrower request succeeding.
    # Diagnostics deliberately report just the original snapshot/error.
    if vendor_id is None or diagnosing():
        return []
    if vendor_id not in cache:
        cache[vendor_id] = _enumerate(vendor_id)
    return [dict(d) for d in cache[vendor_id] or ()]


def _enumerate(vendor_id: int | None = None) -> list[dict] | None:
    """Distinguish a failed enumeration from a successful empty one."""
    global _failure_count, _last_error
    try:
        if vendor_id is None:
            return list(hid.enumerate())
        return list(hid.enumerate(vendor_id))
    except Exception as error:
        # The HID subsystem refused to answer. There is nothing to report,
        # but the reason is kept so that the app can tell it to the user.
        message = str(error) or type(error).__name__
        if diagnosing():
            _cycle.errors.append(message)
        else:
            _failure_count += 1
            _last_error = message
        return None


def failure_count() -> int:
    """How often the HID subsystem refused to answer."""
    return len(_cycle.errors) if diagnosing() else _failure_count


def last_error() -> str:
    """The reason the HID subsystem gave the last time it refused."""
    if diagnosing():
        return _cycle.errors[-1] if _cycle.errors else ""
    return _last_error


def open_interface(handle, path: bytes | str) -> None:
    """Opens the interface that a path from ``enumerate`` points at.

    The path is handed to a C function of the HID library, and that
    function wants bytes. The drivers keep a readable copy of the path
    for their bookkeeping, and handing that copy back does not raise an
    OSError but a TypeError, which no driver catches: the whole driver
    stops working and a connected mouse looks like no mouse at all. That
    is what happened to the ASUS mouse.

    Every driver therefore opens its interface through this helper, and
    a path that was turned into text on the way is turned back here.
    """
    if isinstance(path, str):
        path = path.encode("utf-8", errors="surrogateescape")
    handle.open_path(path)


def ambiguous_mouse_interfaces(candidates: list[dict]) -> bool:
    """Check whether a selected PID could address more than one mouse.

    One receiver may expose both MI_00 and MI_02&Col03. Two different
    paths for the same collection, or two different serials, cannot be
    selected safely by PID alone. Some receivers lack a unique serial.
    """
    serials = {dev["serial_number"] for dev in candidates if dev.get("serial_number")}
    if len(serials) > 1:
        return True
    paths = {}
    for dev in candidates:
        path = dev.get("path") or ""
        if isinstance(path, bytes):
            path = path.decode("utf-8", errors="surrogateescape")
        path = path.casefold()
        match = re.search(r"mi_[0-9a-f]{2}(?:&col[0-9a-f]{2})?", path)
        channel = match.group() if match else dev.get("interface_number")
        if paths.setdefault(channel, path) != path:
            return True
    return False


def matches_ff02_collection(dev: dict, product: str, collection: int) -> bool:
    """Verify the product and Windows MI_01 collection before opening a receiver."""
    path = dev.get("path") or ""
    if isinstance(path, bytes):
        path = path.decode("utf-8", errors="replace")
    return ((dev.get("product_string") or "").strip().casefold() == product.casefold()
            and dev.get("usage_page") == 0xFF02 and dev.get("usage") == 2
            and dev.get("interface_number") in (None, -1, 1)
            and re.search(rf"(?:^|&)mi_01&col{collection:02x}(?:#|$)", path, re.I) is not None)


def supports_io_report(handle, expected_id: int, length_bytes: int) -> bool:
    """Check both HID report directions when the backend provides a descriptor."""
    get_descriptor = getattr(handle, "get_report_descriptor", None)
    if get_descriptor is None:
        return True
    descriptor = bytes(get_descriptor() or b"")
    report_id = size = count = depth = 0
    stack = []
    bits = {0x80: 0, 0x90: 0}  # Input, Output (including padding fields)
    pos = 0
    while pos < len(descriptor):
        prefix = descriptor[pos]
        pos += 1
        length = (0, 1, 2, 4)[prefix & 3]
        if prefix == 0xFE or pos + length > len(descriptor):
            return False  # unsupported long item or truncated short item
        value = int.from_bytes(descriptor[pos:pos + length], "little")
        pos += length
        tag = prefix & 0xFC
        if tag == 0xA0:  # Collection
            depth += 1
        elif tag == 0xC0:  # End Collection
            if not depth:
                return False
            depth -= 1
        elif tag == 0x84:  # Report ID
            report_id = value
        elif tag == 0x74:  # Report Size, in bits
            size = value
        elif tag == 0x94:  # Report Count
            count = value
        elif tag == 0xA4:  # Push global state
            stack.append((report_id, size, count))
        elif tag == 0xB4:  # Pop global state
            if not stack:
                return False
            report_id, size, count = stack.pop()
        elif report_id == expected_id and tag in bits:
            bits[tag] += size * count
    return not depth and not stack and bits[0x80] == bits[0x90] == (length_bytes - 1) * 8
