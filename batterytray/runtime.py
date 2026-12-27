"""Estimate device usage hours from the existing battery polls.

Inspired by BrimDeck's DeviceBatteryPace (Apache-2.0):
https://github.com/MoFeng2223/BrimDeck/blob/3c2494d965315427f25feaa84560073f6a4c19d6/src/BrimDeck.Core/DeviceBatteryPace.cs
Only discharge speeds survive a restart. An interval is timed only while
the polling thread keeps seeing the device.
"""

from __future__ import annotations

import json
from collections.abc import Set
from dataclasses import dataclass
from pathlib import Path


@dataclass
class _Session:
    lowest: int
    last_seen: float
    since: float
    saw_drop: bool = False


class RuntimeEstimator:
    """One independent discharge history per device, owned by the poll loop."""

    def __init__(self, path: Path):
        self._path = path
        self._sessions: dict[str, _Session] = {}
        self._learned: dict[str, float] = {}
        self._initial: dict[str, float] = {}
        self._load()

    def observe(self, levels: dict[str, int], now: float,
                poll_interval: int, *,
                stepped: Set[str] = frozenset()) -> dict[str, float]:
        """Return hours left for devices with a usable rate. Times are in seconds."""
        # Allow for slow polls. A fixed two-minute timeout would discard
        # every interval with BatteryTray's default three-minute poll.
        max_gap = max(120, 1.5 * poll_interval)
        sessions = {}
        estimates = {}
        changed = False
        for key, level in levels.items():
            session = self._sessions.get(key)
            # Some peripherals only report a few levels (e.g. XInput
            # full -> medium). Require five minutes of continuous observation
            # before trusting such a step, even after the first interval.
            large_step = (key in stepped and session is not None
                          and now - session.since >= 300)
            max_drop = 50 if large_step else 10
            if (session is None or not 0 <= now - session.last_seen <= max_gap
                    or level > session.lowest + 1 or session.lowest - level > max_drop):
                # A missed poll, a recharge or a battery swap.
                session = _Session(level, now, now)
            elif level < session.lowest:
                elapsed = now - session.since
                seconds = elapsed / (session.lowest - level)
                if session.saw_drop and elapsed >= 60:
                    # Average time per point, so a single short interval
                    # cannot suddenly multiply the apparent discharge rate.
                    old = self._learned.get(key, seconds)
                    self._learned[key] = old + 0.25 * (seconds - old)
                    self._initial.pop(key, None)
                    changed = True
                elif not session.saw_drop and elapsed >= 300 and key not in self._learned:
                    # We may have started partway through the first point.
                    # Replace this approximation after the first full interval.
                    self._initial[key] = seconds
                    changed = True
                session = _Session(level, now, now, saw_drop=True)
            # A one-point rebound and its return do not count as another drop.
            session.last_seen = now
            sessions[key] = session
            pace = self._learned.get(key, self._initial.get(key))
            if pace is not None and 0 < pace <= 20 * 3600:
                hours = level * pace / 3600
                if 0 < hours <= 60 * 24:
                    estimates[key] = hours

        # Missing, charging and disconnected devices end their current interval.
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
