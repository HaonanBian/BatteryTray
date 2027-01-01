"""Builds a report of what BatteryTray can see on this machine.

A user whose devices do not show up cannot tell what went wrong. The
report answers that question: it asks every driver on its own, asks the
HID subsystem and the Bluetooth radio, and writes down what came back
together with the reason for every failure.

The report is plain text, so that it can be pasted into a chat, put into
an issue or saved next to the program.
"""

from __future__ import annotations

import datetime
import platform
import re
import sys
import traceback

from . import __version__
from .config import Config
from .drivers import asusmouse, bluetooth, devices, hidsupport, hidvendor, logitech, razer
from .drivers import vendor2, xbox

# The drivers that are asked, in the order they are asked.
DRIVERS = (
    ("razer", razer),
    ("asus", asusmouse),
    ("logitech", logitech),
    ("hidvendor", hidvendor),
    ("vendor2", vendor2),
    ("xbox", xbox),
    ("bluetooth", bluetooth),
)


def _section(number: str, title: str, purpose: str) -> list[str]:
    """The heading of a part of the report.

    Every part says what it is for, so that a reader who did not write
    the program can tell what a line means without guessing.

    The rule of ``=`` around the heading is what :func:`_shorten` of the
    dialog cuts the report into its parts with, so it has to stay.
    """
    return ["", "=" * 60,
            f"{number}. {title}",
            f"   用途: {purpose}",
            "=" * 60]


def _collect_driver_readings() -> dict[str, list]:
    """Asks every driver on its own what it can see, keeping the answers.

    The report asks the drivers once in its first section and again through
    the app in its last one, and the Bluetooth section asks a third time.
    Keeping the first answers lets the later sections reuse them instead of
    paying for two more rounds of HID and Bluetooth work.
    """
    readings: dict[str, list] = {}
    for name, driver in DRIVERS:
        try:
            readings[name] = list(driver.read_devices())
        except Exception as error:  # noqa: BLE001 - report must survive
            readings[name] = [error]  # type: ignore[list-item]
    return readings


def _driver_lines(readings: dict[str, list] | None = None) -> list[str]:
    """Asks every driver on its own what it can see."""
    if readings is None:
        readings = _collect_driver_readings()
    lines: list[str] = []
    for name, _read in DRIVERS:
        found = readings.get(name, [])
        failure = next((item for item in found
                        if isinstance(item, Exception)), None)
        if failure is not None:
            lines.append(f"  {name:<12} 失败:")
            lines.append("    " + "".join(traceback.format_exception(failure)).replace(
                "\n", "\n    ").rstrip())
            continue
        lines.append(f"  {name:<12} {len(found)} 个设备")
        for device in found:
            percent = getattr(device, "percent", None)
            connected = getattr(device, "connected", None)
            lines.append(f"      {device.name}  电量={percent}  "
                         f"连接={connected}")
    return lines


def _hid_lines() -> list[str]:
    """Shows what the HID subsystem answers.

    The usage page, the usage and the collection of an interface are what
    tell a 2.4 GHz dongle apart from the device behind it. A report that
    only says "Dongle 2.4G" cannot be acted on: there is no way to tell
    which protocol the dongle speaks.
    """
    lines: list[str] = []
    before = hidsupport.failure_count()
    devices = hidsupport.enumerate_interfaces()
    lines.append(f"  HID 接口数: {len(devices)}")
    if not devices:
        lines.append("      （没有接口。HID 子系统可能拒绝了访问，"
                     "或者没有接任何 HID 设备）")
    if hidsupport.failure_count() > before or (
            hidsupport.diagnosing() and hidsupport.failure_count()):
        lines.append(f"      HID 子系统报错: {hidsupport.last_error()}")
    relevant = _relevant_vendor_ids()
    shown = 0
    for device in devices:
        vendor_id = device.get('vendor_id', 0) or 0
        usage_page = device.get('usage_page', 0) or 0
        if vendor_id not in relevant and usage_page < 0xFF00:
            continue
        shown += 1
        lines.append(
            f"      vid=0x{vendor_id:04X} "
            f"pid=0x{device.get('product_id') or 0:04X} "
            f"usage_page=0x{usage_page:04X} "
            f"usage=0x{device.get('usage') or 0:04X} "
            f"{device.get('product_string')!r}")
        collection = _collection_text(device.get("path", ""))
        if collection:
            lines.append(f"          接口={collection}")
    if shown:
        lines.insert(1, f"      与本程序相关的接口: {shown} 个"
                        "（其余键盘/鼠标系统接口已略去）")
    return lines


def _relevant_vendor_ids(drivers=None) -> set[int]:
    """A failed driver leaves only its own vendors' support uncertain."""
    vendors = {
        "razer": {razer.RAZER_VID},
        "asus": {0x0B05},
        "logitech": {0x046D},
        "hidvendor": {p.vendor_id for p in hidvendor.PROTOCOLS}
                     | {hidvendor.VXE_KEYBOARD_VID},
        "vendor2": {vid for p in vendor2.PROTOCOLS for vid in p.vendor_ids},
    }
    return {vid for name, ids in vendors.items()
            if drivers is None or name in drivers for vid in ids}


# The part of a HID path that names the interface and the collection.
_COLLECTION = re.compile(r"mi_[0-9a-f]+(?:&col[0-9a-f]+)?", re.IGNORECASE)


def _collection_text(path: bytes | str) -> str:
    """The interface and collection a HID path points at, e.g. ``mi_02&col03``.

    A receiver with two collections looks the same in the vendor and
    product id; only this part tells which one carries the answers.
    """
    if isinstance(path, bytes):
        path = path.decode("utf-8", errors="replace")
    match = _COLLECTION.search(path)
    return match.group(0) if match else ""


def _receiver_key(dev: dict) -> tuple[int, int, str]:
    # A serial, when supplied, is useful for grouping but must stay local.
    return (dev.get("vendor_id") or 0, dev.get("product_id") or 0,
            dev.get("serial_number") or "")


def _interface_label(dev: dict) -> str:
    collection = _collection_text(dev.get("path") or "")
    return f"{collection} 0x{dev.get('usage_page') or 0:04X}/0x{dev.get('usage') or 0:04X}".strip()


def _probe_lines(probes: list[hidsupport.Probe], interfaces: list[dict],
                 uncertain_vendors: set[int]) -> list[str]:
    """Group alternate collections, keeping one actionable result per failure."""
    attempted = {_receiver_key(p.interface) for p in probes}
    succeeded = [p.interface for p in probes if p.status == "成功"]
    lines = []
    seen = set()
    for probe in probes:
        dev = probe.interface
        key = _receiver_key(dev)
        vid, pid, _ = key
        # Alternate collections may fail before a working one is found.
        # The same collection on a *different path* is another receiver,
        # even if both have a missing or factory-default serial.
        label = _interface_label(dev)
        if probe.status == "成功" or any(
                _receiver_key(ok) == key and
                (_interface_label(ok) != label or ok.get("path") == dev.get("path"))
                for ok in succeeded):
            continue
        name = dev.get("product_string") or probe.protocol
        detail = " ".join(probe.detail.split())[:140]
        line = (f"  [{probe.status}] {name} {vid:04X}:{pid:04X} "
                f"{label} （{probe.protocol}）{detail}")
        item = (key, dev.get("path"), line)
        if item not in seen:
            seen.add(item)
            lines.append(line)

    if hidsupport.failure_count():
        return lines
    # A receiver can expose keyboard, mouse and several unrelated vendor pages.
    # Do not report unmatched pages of a receiver we already tried, or internal
    # devices (e.g. the unnamed Intel sensor hub and the I2C touchpad).
    candidates: dict[tuple[int, int, str], list[dict]] = {}
    peripherals = {_receiver_key(dev) for dev in interfaces
                   if dev.get("usage_page") == 1 and dev.get("usage") in (2, 4, 5, 6)}
    for dev in interfaces:
        key = _receiver_key(dev)
        vid, pid, _ = key
        if (key in attempted or not vid or not pid or vid in uncertain_vendors
                or (dev.get("usage_page") or 0) < 0xFF00):
            continue
        name = (dev.get("product_string") or "").strip()
        model = devices.lookup(vid, pid)
        if not model and (not name or name.lower().startswith(("hidi2c", "i2c hid"))):
            continue
        if (not model and key not in peripherals and
                not re.search(r"mouse|keyboard|dongle|receiver|headset|gamepad|"
                              r"wireless|2\.4g|鼠标|键盘|耳机|手柄|接收器", name, re.I)):
            continue
        candidates.setdefault(key, []).append(dev)
    for (vid, pid, _), group in candidates.items():
        model = devices.lookup(vid, pid)
        name = group[0].get("product_string") or model.name
        pages = "、".join(dict.fromkeys(_interface_label(dev) for dev in group))
        lines.append(f"  [协议未适配] {name} {vid:04X}:{pid:04X} {pages} "
                     "未匹配当前接口的电量协议，未发送查询")
    return lines


def _asus_lines() -> list[str]:
    """Shows what the ASUS mouse driver did with every control interface.

    The driver shows no device when the mouse does not answer, which looks
    exactly like a mouse that is not there. The receiver of a mouse that
    is paired over 2.4 GHz stays on the bus while the mouse is off, or
    while it is still connected over Bluetooth, so the reason for every
    interface has to be written down: it is the only clue.

    The report id and the length of the packet belong to the collection
    and not to the product id, so they are shown as well: a mouse that
    does not answer is often a mouse that was asked in the wrong shape.
    """
    lines: list[str] = []
    interfaces = asusmouse._candidate_interfaces()
    lines.append(f"  ASUS 控制接口数: {len(interfaces)}")
    for device in interfaces:
        path_text = _collection_text(device.get("path", ""))
        product_id = device.get("product_id", 0)
        report_id = asusmouse._report_id_for(product_id, path_text.lower())
        packet = asusmouse._packet_size_for(product_id, path_text.lower())
        lines.append(f"      0x{product_id:04X} "
                     f"{device.get('product_string')!r} "
                     f"接口={path_text or 'MI_00'} "
                     f"报告id=0x{report_id:02X} 包长={packet}")
    attempts = asusmouse.last_attempts()
    if attempts:
        lines.append("  驱动器这次读到的结果:")
        for attempt in attempts:
            lines.append(f"      {attempt}")
    elif interfaces:
        lines.append("      （还没有记录。驱动可能没有被问过）")
    return lines


def _local_time(stamp: datetime.datetime | None) -> str:
    """Shows a stamp in the local time of the machine.

    The Bluetooth stamps are read in UTC, which is right for comparing
    them but unreadable in a report: a report taken at nine in the
    evening showed "13:18" and looked hours old.
    """
    if stamp is None:
        return ""
    return stamp.replace(tzinfo=datetime.UTC).astimezone().strftime(
        "%Y-%m-%d %H:%M:%S")


def _bluetooth_lines(nodes: list | None = None) -> list[str]:
    """Shows what the Bluetooth stack knows."""
    lines: list[str] = []
    lines.append("  蓝牙无线电回答的设备:")
    try:
        radio = bluetooth._radio_connected_addresses()
    except Exception as error:
        radio = {}
        lines.append(f"      查询失败: {error}")
    if radio:
        for number, (connected, name) in radio.items():
            lines.append(f"      0x{number:08X} connected={connected} {name}")
    else:
        lines.append("      （没有设备。蓝牙无线电可能没有开，"
                     "或者设备没有连上）")

    lines.append("")
    lines.append("  蓝牙设备节点:")
    if nodes is None:
        try:
            nodes = bluetooth.read_devices()
        except Exception as error:
            nodes = []
            lines.append(f"      查询失败: {error}")
    for device in nodes:
        lines.append(f"      {device.name}")
        lines.append(f"          类型={device.kind} "
                     f"电量={device.percent} 连接={device.connected}")
        if device.last_report:
            lines.append(f"          电池上报={_local_time(device.last_report)}")
        if device.last_seen:
            lines.append(f"          最后活动={_local_time(device.last_seen)}")
        # The stamps of the registry only change when the link is set up,
        # so they are shown as evidence and not as the truth.
        if device.registry_connected:
            lines.append(f"          注册表连接="
                         f"{_local_time(device.registry_connected)}")
        if device.registry_seen:
            lines.append(f"          注册表见过="
                         f"{_local_time(device.registry_seen)}")
    return lines


def _result_lines(nodes: list | None = None, collected=None) -> list[str]:
    """Shows what the app finally puts on the screen.

    A device whose level is ``None`` was not read badly: it was read and
    then thrown away because it was judged to be disconnected. The level
    that was read is shown next to the one that is displayed, so that
    the two can be told apart at a glance.
    """
    from .app import collect_devices

    lines: list[str] = []
    if collected is None:
        try:
            devices, failures = collect_devices(Config())
        except Exception:
            lines.append("  收集设备时出错:")
            lines.append("    " + traceback.format_exc().replace("\n", "\n    "))
            return lines
    else:
        devices, failures = collected

    if not devices:
        lines.append("  没有设备。")

    # The levels already read above, so that a device that
    # was read but hidden can be recognised. ``build_report`` passes them in;
    # a direct call asks the stack itself.
    if nodes is None:
        try:
            nodes = bluetooth.read_devices()
        except Exception:
            nodes = []
    read_levels = {(node.name, node.address): node.percent for node in nodes
                   if not isinstance(node, Exception)}

    for device in devices:
        shown = device.percent
        read = read_levels.get((device.original_name, device.address))
        note = ""
        if not device.connected and shown is None and read is not None:
            note = f"  （蓝牙栈读到了 {read}%，但被判为未连接而隐藏）"
        lines.append(f"  {device.name}  电量={shown} "
                     f"连接={device.connected} 类型={device.kind}{note}")
    if failures:
        lines.append("")
        lines.append("  失败的驱动:")
        for failure in failures:
            lines.append(f"      {failure}")
    return lines


def _load_config() -> Config:
    try:
        return Config.load()
    except Exception:  # noqa: BLE001 - defaults are enough for the report
        return Config()


def _system_lines(config: Config | None = None) -> list[str]:
    """Says what machine, build and saved settings the report comes from."""
    config = config or _load_config()
    lines = [
        f"  程序版本: {__version__}",
        f"  Python:   {sys.version.split()[0]}",
        f"  系统:     {platform.system()} {platform.release()}",
        f"  机器:     {platform.machine()}",
        f"  时区:     {_timezone_name()}",
        f"  程序路径: {sys.executable}",
        f"  打包方式: {'exe' if getattr(sys, 'frozen', False) else '源码'}",
        "  当前配置:",
        f"    轮询间隔: {config.poll_interval_seconds} 秒",
        f"    显示类型: {', '.join(config.kinds) or '无'}",
        f"    托盘图标: {'每个设备一个' if config.show_every_device else '只显示最低电量'}",
        f"    弹窗入口: 主窗口={config.show_main_window_button}, "
        f"设置={config.show_settings_button}",
        f"    隐藏未连接: {config.hide_disconnected}",
        f"    低电量提醒: {config.notify_low_battery}"
        f"（阈值 {config.low_battery_threshold}%，重复={config.low_battery_repeat}）",
        f"    开机启动: {config.autostart}",
        f"    指定设备: {', '.join(config.devices) or '自动检测'}",
        f"    自定义名称: {config.custom_names or '无'}",
        f"    跳过版本: {config.skipped_version or '无'}",
    ]
    return lines


def _conclusion_lines(readings, failures, probes=()) -> list[str]:
    """States the actionable findings first, in the order to check them."""
    failures = list(failures or [])
    interfaces = hidsupport.enumerate_interfaces()
    failed_drivers = {name for name, values in readings.items()
                      if values and isinstance(values[0], Exception)}
    lines = _probe_lines(probes, interfaces, _relevant_vendor_ids(failed_drivers))
    for failure in failures:
        values = readings.get(failure.partition(":")[0]) or []
        label = "请求超时" if values and isinstance(values[0], TimeoutError) else "读取失败"
        lines.append(f"  [{label}] {failure}")
    if hidsupport.failure_count():
        lines.append(
            f"  [读取失败] HID 子系统枚举失败 {hidsupport.failure_count()} 次："
            f"{hidsupport.last_error()}")
    for name, _read in DRIVERS:
        values = readings.get(name) or []
        real = [item for item in values if not isinstance(item, Exception)]
        hidden = [item for item in real if getattr(item, "percent", None) is None]
        disconnected = [item for item in real
                        if not getattr(item, "connected", True)]
        if hidden:
            lines.append(
                f"  [{name}] 读到 {len(hidden)} 个无电量设备："
                + "、".join(str(getattr(item, "name", "?")) for item in hidden))
        if disconnected:
            lines.append(
                f"  [{name}] {len(disconnected)} 个设备判为未连接："
                + "、".join(str(getattr(item, "name", "?")) for item in disconnected))
    if any("[协议未适配]" in line for line in lines):
        lines.append("  若设备没有电池，可忽略该提示。反馈时请附上设备型号和连接方式。")
    if any("[请求超时]" in line for line in lines):
        lines.append("  请求超时可先唤醒设备，确认无线连接后重新诊断。")
    if any("[读取失败]" in line for line in lines):
        lines.append("  读取失败请检查接口访问或回复格式，关闭占用设备的程序后重试。")
    if not lines:
        lines.append("  未发现失败、隐藏或未连接项；请按第 1 节逐驱动核对设备名。")
    return lines


def _timezone_name() -> str:
    """The name of the time zone and its offset."""
    now = datetime.datetime.now().astimezone()
    offset = now.utcoffset()
    seconds = int(offset.total_seconds()) if offset else 0
    sign = "+" if seconds >= 0 else "-"
    hours, rest = divmod(abs(seconds), 3600)
    minutes = rest // 60
    name = now.tzname() or "本地时间"
    return f"{name} (UTC{sign}{hours:02d}:{minutes:02d})"


def build_report() -> str:
    """Builds the whole report as one piece of text."""
    stamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    lines: list[str] = [f"BatteryTray 诊断报告  {stamp}"]
    lines += _section("0", "这台机器",
                      "程序和系统的版本。版本对不上时，后面的结果没有可比性。")
    config = _load_config()
    lines += _system_lines(config)
    with hidsupport.capture_probes() as probes:
        readings = _collect_driver_readings()
        try:
            from .app import _collect_devices_inner
            collected = _collect_devices_inner(config, [], [], readings)
        except Exception as error:  # noqa: BLE001 - keep the raw readings
            collected = ([], [f"collect_devices: {error}"])
        conclusion = _conclusion_lines(readings, collected[1], probes)
        lines += _section("结论", "先看这里", "按设备区分协议匹配、查询响应和连接状态。")
        lines += conclusion
        lines += _section("1", "每个驱动读到了什么",
                          "驱动返回的设备数只统计有读数或连接状态的设备，查询失败原因见结论。")
        lines += _driver_lines(readings)
        lines += _section("2", "HID 子系统",
                          "列出机器上的所有 HID 接口。厂商号、产品号、usage 页和 "
                          "collection 一起决定了用哪个协议去读。")
        lines += _hid_lines()
        lines += _section("3", "ASUS 鼠标控制接口",
                          "ASUS 鼠标走哪条 collection 才能读到电量，以及每次尝试的"
                          "结果。2.4G 接收器优先查 MI_00，必要时再查备用接口。")
        lines += _asus_lines()
        lines += _section("4", "蓝牙栈",
                          "蓝牙设备节点、电量上报时间和各个时间戳。电量被清空的"
                          "原因就在这里。")
        bluetooth_nodes = readings.get("bluetooth") or []
        clean = [d for d in bluetooth_nodes if not isinstance(d, Exception)]
        lines += _bluetooth_lines(clean)
        lines += _section("5", "应用最终显示的设备",
                          "按当前配置筛选后的结果。None 表示离线或没有可用电量。")
        lines += _result_lines(clean, collected)
    lines.append("")
    return "\n".join(lines)
