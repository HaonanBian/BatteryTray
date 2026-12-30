"""Upgrade and desktop checks. Run with pytest alongside verify_all.py."""

import json
from unittest.mock import Mock

import pytest

from batterytray import update
from batterytray.app import Device, TrayApp
from batterytray.trial import app as desktop
from batterytray.trial.settings import DesktopConfig


@pytest.mark.parametrize("latest,current,expected", [
    ("v3.0.0-beta.1", "2.3.1", True),
    ("v3.0.0-beta.1", "3.0.0-beta.1", False),
    ("v3.0.0-beta.10", "3.0.0-beta.2", True),
    ("v3.0.0-beta.3", "3.0.0-beta.10", False),
    ("v3.0.0", "3.0.0-beta.1", True),
    ("v3.0.0-beta.1", "3.0.0", False),
    ("v2.3.2", "3.0.0-beta.1", False),
])
def test_beta_update_order(latest, current, expected):
    assert update.is_newer(latest, current) is expected


@pytest.mark.parametrize("poll,threshold", [(45, 17), (15, 1), (3600, 100), (180, 20)])
def test_upgrade_preserves_legacy_settings(monkeypatch, tmp_path, poll, threshold):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    folder = tmp_path / "BatteryTray"
    folder.mkdir()
    path = folder / "config.json"
    old = dict(poll_interval=poll, low_battery_threshold=threshold,
               devices=["Mouse"], enabled_kinds=["mouse"], custom_names={"Mouse": "鼠标"},
               autostart=True, show_every_device=False, show_mouse_runtime=False,
               notify_low_battery=False, skipped_version="2.3.0", tray_theme="dark")
    original = json.dumps(old)
    path.write_text(original, encoding="utf8")
    cfg = DesktopConfig.load()
    assert path.read_text(encoding="utf8") == original
    draft = dict(cfg.controls(), theme=3, mainLink=False, settingsLink=True)
    cfg.changed(draft).save()
    saved = DesktopConfig.load()
    assert saved.controls() == draft
    assert all(getattr(saved, k) == v for k, v in old.items())
    assert not (tmp_path / "BatteryTrayTrial").exists()
    device = Device("Mouse", 65, kind="mouse")
    beta = desktop.DesktopApp(saved)
    assert beta._icon_name(device) == TrayApp._icon_name(device)
    assert desktop.device_row(device)["id"] == beta._icon_name(device)
    assert beta._icon_name(device) != desktop.TrialApp._icon_name(device)
    assert "测试版" in beta._tray_art(device)[1]


def test_bad_color_does_not_reset_legacy_settings(monkeypatch, tmp_path):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    DesktopConfig(poll_interval=45, night=["invalid"], style=50,
                  custom_names={"Mouse": "鼠标"}, notify_low_battery=False).save()
    cfg = DesktopConfig.load()
    assert cfg.poll_interval == 45 and not cfg.notify_low_battery
    assert cfg.custom_names == {"Mouse": "鼠标"}
    assert cfg.night == [None, None, None] and cfg.style == 2


@pytest.mark.parametrize("key,value", [("poll", 14), ("poll", 3601),
                                       ("threshold", True), ("threshold", 101)])
def test_invalid_draft_rejected(key, value):
    cfg = DesktopConfig()
    draft = cfg.controls()
    draft[key] = value
    with pytest.raises(ValueError):
        cfg.changed(draft)


def test_beta_keeps_update_and_startup_menu(monkeypatch, tmp_path):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    app = desktop.DesktopApp(DesktopConfig())
    app._window = Mock()
    menu = {item.text: item for item in app._tray_menu(Mock())}
    assert {"Start with Windows", "打开启动文件夹", "检查更新"} <= menu.keys()
    menu["检查更新"]._action(None, None)
    app._window.post.assert_called_once_with(app._window.open_update_check)
    preview = desktop.TrialApp(DesktopConfig())
    assert "检查更新" not in [item.text for item in preview._tray_menu(Mock())]


def test_missing_host_releases_mutex_before_fallback(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    guard = Mock()
    monkeypatch.setattr(desktop.singleton, "acquire", lambda: guard)
    monkeypatch.setattr(update, "remove_helper_folder", Mock())
    monkeypatch.setattr(desktop, "DesktopWindow", Mock(side_effect=FileNotFoundError))
    classic = []

    def run(app):
        guard.release.assert_called_once_with()
        classic.append(app)

    monkeypatch.setattr(TrayApp, "run", run)
    cfg = DesktopConfig(theme=3)
    desktop.DesktopApp(cfg).run()
    assert len(classic) == 1 and classic[0].config is cfg
    assert classic[0].show_window_on_start
