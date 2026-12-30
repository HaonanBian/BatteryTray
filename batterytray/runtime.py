"""Estimate time left on battery or until full from existing polls.

Inspired by BrimDeck's DeviceBatteryPace (Apache-2.0):
https://github.com/MoFeng2223/BrimDeck/blob/3c2494d965315427f25feaa84560073f6a4c19d6/src/BrimDeck.Core/DeviceBatteryPace.cs
Only speeds survive a restart. An interval is timed only while the polling
thread keeps seeing the device.
"""

from __future__ import annotations

import json
from collections.abc import Set
from dataclasses import dataclass
from pathlib import Path


def runtime_text(device) -> str:
    if device.can_track_charge:
        if device.percent == 100:
            return ""
        if device.hours_to_full is None:
            return "正在收集充电数据…"
        hours, minutes = divmod(max(1, round(device.hours_to_full * 60)), 60)
        if not hours:
            return f"约 {minutes} 分钟充满"
        if not minutes:
            return f"约 {hours} 小时充满"
        return f"约 {hours} 小时 {minutes} 分钟充满"
    if not device.can_estimate_runtime:
        return ""
    hours = device.remaining_hours
    if hours is None:
        return "正在收集电量数据…"
    if hours < 1:
        return "剩余不足 1 小时"
    value = f"{hours:.1f}".removesuffix(".0") if hours < 10 else f"{hours:.0f}"
    return f"约剩 {value} 小时"


@dataclass
class _Session:
    lowest: int
    last_seen: float
    since: float
    saw_drop: bool = False
    pending_points: int = 0


class RuntimeEstimator:
    """Independent charge and discharge histories, owned by the poll loop."""

    def __init__(self, path: Path):
        self._path = path
        self._sessions: dict[str, _Session] = {}
        self._learned: dict[str, float] = {}
        self._initial: dict[str, float] = {}
        self._load()

    def observe(self, levels: dict[str, int], now: float,
                poll_interval: int, *,
                charging: Set[str] = frozenset(),
                stepped: Set[str] = frozenset()) -> dict[str, float]:
        """Return hours to full or empty. Poll timestamps and intervals are seconds."""
        # Allow for slow polls. A fixed two-minute timeout would discard
        # every interval with BatteryTray's default three-minute poll.
        max_gap = max(120, 1.5 * poll_interval)
        sessions = {}
        estimates = {}
        changed = False
        for device_id, level in levels.items():
            # Both modes count down. Keep the original tray IDs for discharge
            # so older profiles keep their estimates after upgrading.
            filling = device_id in charging
            key = f"charge:{device_id}" if filling else device_id
            if filling:
                level = 100 - level
            session = self._sessions.get(key)
            # Some peripherals only report a few levels (e.g. XInput
            # full -> medium). Require five minutes of continuous observation
            # before trusting such a step, even after the first interval.
            large_step = ((filling or device_id in stepped) and session is not None
                          and now - session.since >= 300)
            max_drop = 50 if large_step else 10
            if (session is None or not 0 <= now - session.last_seen <= max_gap
                    or level > session.lowest + 1 or session.lowest - level > max_drop):
                # A missed poll, a reversal or a battery swap.
                session = _Session(level, now, now)
            elif level < session.lowest:
                elapsed = now - session.since
                moved = session.pending_points + session.lowest - level
                seconds = elapsed / moved
                if session.saw_drop and elapsed >= 60:
                    # Average time per point, so a single short interval
                    # cannot suddenly multiply the apparent rate.
                    old = self._learned.get(key, seconds)
                    self._learned[key] = old + 0.25 * (seconds - old)
                    self._initial.pop(key, None)
                    changed = True
                elif (not session.saw_drop and elapsed >= (120 if filling else 300)
                      and key not in self._learned):
                    # We may have started partway through the first point.
                    # Replace this approximation after the first full interval.
                    self._initial[key] = seconds
                    changed = True
                # Group rapid rises until we see a new high after a minute.
                # An unchanged reading must never finish a timed interval.
                if filling and session.saw_drop and elapsed < 60:
                    session.pending_points = moved
                    session.lowest = level
                else:
                    session = _Session(level, now, now, saw_drop=True)
            # A one-point rebound and its return do not count as another drop.
            session.last_seen = now
            sessions[key] = session
            pace = self._learned.get(key, self._initial.get(key))
            if pace is not None and 0 < pace <= (2 if filling else 20) * 3600:
                hours = level * pace / 3600
                if 0 < hours <= 60 * 24:
                    estimates[device_id] = hours

        # Missing devices and changes of mode end the previous interval.
        self._sessions = sessions
        if changed:
            self._save()
        return estimates

    def _load(self) -> None:
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError, RecursionError):
            return
        if not isinstance(data, dict):
            return
        for name, rates in (("learned", self._learned), ("initial", self._initial)):
            entries = data.get(name)
            if isinstance(entries, dict):
                for key, seconds in entries.items():
                    if type(seconds) in (int, float) and 0 < seconds <= 20 * 3600:
                        rates[key] = seconds

    def _save(self) -> None:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self._path.with_suffix(".tmp")
            temporary.write_text(json.dumps({
                "learned": self._learned, "initial": self._initial,
            }), encoding="utf-8")
            temporary.replace(self._path)
        except OSError:
            # A read-only profile can still use the in-memory estimates.
            pass
