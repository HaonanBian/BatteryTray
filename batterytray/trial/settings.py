"""Translate the appearance controls and the existing BatteryTray settings."""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field, replace

from ..config import Config, config_dir

# Display order differs from the poll priority.
KINDS = ("mouse", "keyboard", "headset", "controller")
THEMES = ("system", "light", "dark")
FLAGS = {
    "low": "notify_low_battery", "repeat": "low_battery_repeat",
    "every": "show_every_device", "hide": "hide_disconnected",
    "runtime": "show_mouse_runtime", "mainLink": "show_main_window_button",
    "settingsLink": "show_settings_button",
}


def _default_colors():
    return [None, None, None]


def _index(value, choices):
    if type(value) is not int or not 0 <= value < len(choices):
        raise ValueError("无效的设置选项")
    return choices[value]


def _number(value, low, high):
    if type(value) is not int or not low <= value <= high:
        raise ValueError("请检查刷新间隔和低电量阈值")
    return value


def _colors(values):
    if (not isinstance(values, list) or len(values) != 3
            or any(c is not None and not (isinstance(c, str)
                   and re.fullmatch(r"#[0-9a-fA-F]{6}", c)) for c in values)):
        raise ValueError("请检查自定义颜色")
    return values.copy()


@dataclass
class DesktopConfig(Config):
    theme: int = 0
    seed: int = 0
    mode: int = 2
    style: int = 2
    custom: bool = False
    day: list[str | None] = field(default_factory=_default_colors)
    night: list[str | None] = field(default_factory=_default_colors)

    @classmethod
    def load(cls):
        # Validate fields independently. A bad colour must never reset a
        # 2.x user's aliases, disabled notifications or update preferences.
        try:
            obj = super().load()
        except (ValueError, AttributeError):
            return cls()
        defaults = cls()
        if not isinstance(obj.custom_names, dict):
            obj.custom_names = {}
        obj.custom_names = {k: v for k, v in obj.custom_names.items() if isinstance(v, str)}
        if not isinstance(obj.devices, list) or not all(isinstance(d, str) for d in obj.devices):
            obj.devices = []
        if obj.enabled_kinds is not None and not isinstance(obj.enabled_kinds, list):
            obj.enabled_kinds = None
        if obj.tray_theme not in THEMES:
            obj.tray_theme = defaults.tray_theme
        for key in (*FLAGS.values(), "autostart", "include_other_peripherals", "custom",
                    "skipped_version", "day", "night"):
            value = getattr(obj, key)
            default = getattr(defaults, key)
            if type(value) is not type(default):
                setattr(obj, key, default)
            elif key in ("day", "night"):
                try:
                    _colors(value)
                except ValueError:
                    setattr(obj, key, default)
        for key, low, high in (("poll_interval", 15, 3600), ("low_battery_threshold", 1, 100),
                               ("mode", 0, 2), ("style", 0, 2), ("theme", 0, 5), ("seed", 0, 5)):
            try:
                _number(getattr(obj, key), low, high)
            except ValueError:
                setattr(obj, key, getattr(defaults, key))
        return obj

    def save(self):
        directory = config_dir()
        directory.mkdir(parents=True, exist_ok=True)
        temp = directory / "config.tmp"
        temp.write_text(json.dumps(asdict(self), ensure_ascii=False, indent=2),
                        encoding="utf-8")
        temp.replace(directory / "config.json")

    def controls(self):
        return {
            **{key: getattr(self, field_name) for key, field_name in FLAGS.items()},
            "on": [k in self.kinds for k in KINDS],
            "task": THEMES.index(self.tray_theme),
            "poll": self.poll_interval,
            "threshold": self.low_battery_threshold,
            "mode": self.mode, "style": self.style,
            "theme": self.theme, "seed": self.seed, "custom": self.custom,
            "day": self.day.copy(), "night": self.night.copy(),
        }

    def changed(self, values):
        """Validate a complete draft, never letting UI data replace other fields."""
        if not isinstance(values, dict):
            raise ValueError("请检查设置")
        enabled = values.get("on")
        if (not isinstance(enabled, list) or len(enabled) != len(KINDS)
                or any(type(v) is not bool for v in enabled)
                or any(type(values.get(k)) is not bool for k in (*FLAGS, "custom"))):
            raise ValueError("请检查开关设置")
        new = replace(
            self,
            **{field_name: values[key] for key, field_name in FLAGS.items()},
            tray_theme=_index(values.get("task"), THEMES),
            poll_interval=_number(values.get("poll"), 15, 3600),
            low_battery_threshold=_number(values.get("threshold"), 1, 100),
            mode=_index(values.get("mode"), range(3)),
            style=_index(values.get("style"), range(3)),
            theme=_index(values.get("theme"), range(6)),
            seed=_index(values.get("seed"), range(6)),
            custom=values["custom"],
            day=_colors(values.get("day")), night=_colors(values.get("night")),
        )
        new.set_enabled_kinds([k for k, on in zip(KINDS, enabled) if on])
        return new
