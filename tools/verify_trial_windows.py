"""Exercise the native WebView2 windows with an isolated profile and no HID I/O."""

import json
from pathlib import Path
import subprocess
import sys
import time
import uuid

import win32con
import win32gui
import win32process

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from batterytray.app import Device
from batterytray.trial.app import device_row
from batterytray.trial.settings import DesktopConfig


def views(pid):
    result = {}

    def visit(hwnd, _):
        if (win32process.GetWindowThreadProcessId(hwnd)[1] == pid
                and win32gui.IsWindowVisible(hwnd)):
            title = win32gui.GetWindowText(hwnd)
            if title.startswith("BatteryTray 试用版 · "):
                result[title.split(" · ")[1]] = hwnd
        return True

    win32gui.EnumWindows(visit, None)
    return result


def choose_appearance(hwnd):
    # WebView2's UI Automation activation differs from a DOM click. Only
    # operate on descendants of this test process's settings window.
    script = r"""
    $ErrorActionPreference = 'Stop'
    Add-Type -AssemblyName UIAutomationClient
    Add-Type -AssemblyName UIAutomationTypes
    $window = [System.Windows.Automation.AutomationElement]::FromHandle([IntPtr]HANDLE)
    function Find-TrialControl($name) {
        $condition = [System.Windows.Automation.PropertyCondition]::new(
            [System.Windows.Automation.AutomationElement]::NameProperty, $name)
        for ($i = 0; $i -lt 20; $i++) {
            $node = $window.FindFirst([System.Windows.Automation.TreeScope]::Descendants, $condition)
            if ($node) { return $node }
            Start-Sleep -Milliseconds 100
        }
        throw "Missing control $name"
    }
    $toggle = [System.Windows.Automation.TogglePattern]::Pattern
    foreach ($name in '紫藤', '浅色', '纤细圆环', '设备') {
        (Find-TrialControl $name).GetCurrentPattern($toggle).Toggle()
        for ($i = 0; $i -lt 20; $i++) {
            Start-Sleep -Milliseconds 100
            if ((Find-TrialControl $name).GetCurrentPattern($toggle).Current.ToggleState -eq 'On') { break }
        }
        if ($i -eq 20) { throw "Selection did not change for $name" }
    }
    (Find-TrialControl '保存').GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke()
    """
    subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                    script.replace("HANDLE", str(hwnd))], check=True, timeout=25,
                   creationflags=subprocess.CREATE_NO_WINDOW)


def verify():
    host = ROOT / "build/trial/host"
    profile = ROOT / "build/trial" / ("check-" + uuid.uuid4().hex[:8])
    program = subprocess.Popen(
        [str(host / "BatteryTray.UI.exe"), str(profile)], cwd=host,
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8",
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    devices = [device_row(Device("设备 " + kind, level, kind=kind)) for kind, level in
               zip(("mouse", "keyboard", "headset", "controller"), (48, 72, 100, 16))]
    cfg = DesktopConfig()
    open_id = 0

    def step(cmd, titles):
        nonlocal open_id
        if cmd in ("home", "settings", "panel"):
            open_id += 1
        message = dict(cmd=cmd, openId=open_id, settings=cfg.controls(), devices=devices, taskDark=True,
                       refreshed="12:00:00", failed=False)
        program.stdin.write(json.dumps(message) + "\n")
        program.stdin.flush()
        end = time.monotonic() + 15
        while program.poll() is None and time.monotonic() < end:
            visible = views(program.pid)
            if set(visible) == set(titles):
                print(cmd, visible, flush=True)
                for hwnd in visible.values():
                    x, y, right, bottom = win32gui.GetWindowRect(hwnd)
                    assert right > x + 280 and bottom > y + 55
                return visible
            time.sleep(0.1)
        raise AssertionError((cmd, views(program.pid), program.poll()))

    try:
        step("home", ["我的设备"])
        windows = step("settings", ["我的设备", "设置"])
        choose_appearance(windows["设置"])
        cfg.theme, cfg.mode, cfg.style = 3, 1, 1
        step("saved", ["我的设备"])
        step("panel", ["我的设备", "电量"])
        step("panel", ["我的设备"])
        devices.clear()
        step("snapshot", ["我的设备"])
        windows = step("settings", ["我的设备", "设置"])
        win32gui.PostMessage(windows["我的设备"], win32con.WM_CLOSE, 0, 0)
        step("snapshot", ["设置"])
        time.sleep(10.5)  # A still-open settings window must prevent idle.
        windows = step("home", ["我的设备", "设置"])
        for handle in windows.values():
            win32gui.PostMessage(handle, win32con.WM_CLOSE, 0, 0)
        step("snapshot", [])
        time.sleep(1)
        step("panel", ["电量"])
        step("panel", [])
        time.sleep(11)
    finally:
        program.stdin.close()
        try:
            program.wait(8)
        except subprocess.TimeoutExpired:
            program.terminate()
            program.wait(5)
            raise
        messages = [json.loads(line) for line in program.stdout]
    assert program.returncode == 0
    assert messages == [dict(op="save", settings=cfg.controls()),
                        dict(op="idle", openId=open_id)], messages
    print("Host startup, selections, save, reopen, panel toggle, idle and shutdown OK.")


if __name__ == "__main__":
    verify()
