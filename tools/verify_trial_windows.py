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

from batterytray import __version__
from batterytray.app import Device
from batterytray.trial.app import device_row
from batterytray.trial.settings import DesktopConfig


def views(pid):
    result = {}

    def visit(hwnd, _):
        if (win32process.GetWindowThreadProcessId(hwnd)[1] == pid
                and win32gui.IsWindowVisible(hwnd)):
            title = win32gui.GetWindowText(hwnd)
            if title.startswith("BatteryTray · "):
                result[title.split(" · ")[1]] = hwnd
        return True

    win32gui.EnumWindows(visit, None)
    return result


def interact(hwnd, actions):
    # WebView2's UI Automation activation differs from a DOM click. Only
    # operate on descendants of this test process's window.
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
    $invoke = [System.Windows.Automation.InvokePattern]::Pattern
    """
    subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                    script.replace("HANDLE", str(hwnd)) + actions], check=True, timeout=25,
                   creationflags=subprocess.CREATE_NO_WINDOW)


def choose_appearance(hwnd):
    interact(hwnd, r"""
    $toggle = [System.Windows.Automation.TogglePattern]::Pattern
    foreach ($name in '紫藤', '浅色', '纤细圆环', '设备') {
        (Find-TrialControl $name).GetCurrentPattern($toggle).Toggle()
        for ($i = 0; $i -lt 20; $i++) {
            Start-Sleep -Milliseconds 100
            if ((Find-TrialControl $name).GetCurrentPattern($toggle).Current.ToggleState -eq 'On') { break }
        }
        if ($i -eq 20) { throw "Selection did not change for $name" }
    }
    (Find-TrialControl '保存').GetCurrentPattern($invoke).Invoke()
    """)


def verify():
    host = ROOT / "build/trial/host"
    profile = ROOT / "build/trial" / ("check-" + uuid.uuid4().hex[:8])
    program = subprocess.Popen(
        [str(host / "BatteryTray.UI.exe"), str(profile), "BatteryTray"], cwd=host,
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8",
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    devices = [device_row(Device("设备 " + kind, level, kind=kind)) for kind, level in
               zip(("mouse", "keyboard", "headset", "controller"), (48, 72, 100, 16))]
    cfg = DesktopConfig()
    open_id = 0

    def step(cmd, titles, **fields):
        nonlocal open_id
        if cmd in ("home", "settings", "panel", "update"):
            open_id += 1
        message = dict(cmd=cmd, openId=open_id, settings=cfg.controls(), devices=devices, taskDark=True,
                       refreshed="12:00:00", failed=False, version=__version__, **fields)
        program.stdin.write(json.dumps(message) + "\n")
        program.stdin.flush()
        if titles is None:
            return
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
        # A cold WinForms Show used to select the first device like a Tab key.
        # Check before opening any other window or sending a device refresh.
        panel = step("panel", ["电量"])["电量"]
        interact(panel, r"""
        $null = Find-TrialControl '设置'
        $buttons = $window.FindAll([System.Windows.Automation.TreeScope]::Descendants,
            [System.Windows.Automation.PropertyCondition]::new(
                [System.Windows.Automation.AutomationElement]::ControlTypeProperty,
                [System.Windows.Automation.ControlType]::Button))
        if ($buttons.Count -lt 6) { throw "Missing device or shortcut buttons" }
        foreach ($button in $buttons) {
            if ($button.Current.HasKeyboardFocus) { throw "Panel opened with a focused button" }
        }
        """)
        step("panel", [])
        windows = step("home", ["我的设备"])
        interact(windows["我的设备"], "(Find-TrialControl '检查更新').GetCurrentPattern($invoke).Invoke()")
        # Simulate a result and a poll racing the initial WebView navigation.
        step("update", None, updateState=dict(phase="checking"))
        step("updateState", None, updateState=dict(phase="current"))
        both = ["我的设备", "检查更新"]
        windows = step("snapshot", both)
        dialog = windows["检查更新"]
        interact(dialog, "(Find-TrialControl '重新检查').GetCurrentPattern($invoke).Invoke()")
        offer = dict(phase="available", version="3.0.3", notes="测试更新内容", automatic=True)
        step("updateState", both, updateState=offer)
        assert step("update", both, updateState=offer)["检查更新"] == dialog
        first_update = open_id
        interact(dialog, "(Find-TrialControl '跳过此版本').GetCurrentPattern($invoke).Invoke()")
        step("dismissUpdate", ["我的设备"])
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
        step("update", ["我的设备", "设置", "检查更新"],
             updateState=dict(phase="downloading", version="3.0.3", percent=42))
        second_update = open_id
        for handle in windows.values():
            win32gui.PostMessage(handle, win32con.WM_CLOSE, 0, 0)
        dialog = step("snapshot", ["检查更新"])["检查更新"]
        interact(dialog, "(Find-TrialControl '在后台继续').GetCurrentPattern($invoke).Invoke()")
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
    assert messages == [dict(op="update"), dict(op="updateAction", action="check"),
                        dict(op="updateAction", action="skip"), dict(op="updateClosed", openId=first_update),
                        dict(op="save", settings=cfg.controls()), dict(op="updateClosed", openId=second_update),
                        dict(op="idle", openId=open_id)], messages
    print("Update check, retry, skip, background download, settings, panel, idle and shutdown OK.")


if __name__ == "__main__":
    verify()
