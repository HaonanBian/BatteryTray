# BatteryTray

[中文说明](README.md) · [Download 3.1.4](https://github.com/HaonanBian/BatteryTray/releases/tag/v3.1.4) · [Classic 2.3.2](https://github.com/HaonanBian/BatteryTray/releases/tag/v2.3.2) · [Report a device issue](https://github.com/HaonanBian/BatteryTray/issues)

Click a Windows tray icon to check your wireless mouse, keyboard, Bluetooth headset and controller batteries. BatteryTray estimates time left and time to full from each device’s history. It alerts you at 20% by default.

![Tray popup with sample readings and time estimates for four devices](assets/beta-panel.png)

## Get started

**[3.1.4](https://github.com/HaonanBian/BatteryTray/releases/tag/v3.1.4) is available for Windows x64.** To upgrade from 2.x, 3.0.x or 3.1.0 through 3.1.3, right-click the tray icon and choose **检查更新** (Check for updates). Your device names, preferences and battery history carry over.

Drag any edge or corner to resize the main window, Settings or Check for updates. Refreshing battery levels or switching tabs keeps the size you chose. Windows return to their default size after the interface process exits.

Version 3.1.4 clears stale battery readings when Windows reports a Bluetooth mouse disconnect. The main window keeps device icons on the left and percentages on the right. If the GitHub API is rate limited, BatteryTray checks the release page.

Open the gear next to a connected mouse. Choose **重置** (Reset) beside the DPI stages to preview the defaults, then **应用** (Apply) to save. The ROG Keris Wireless AimPoint P709 supports Bluetooth settings on compatible firmware. Bluetooth mode preserves the primary button and disables factory and full button resets.

The installer shares the app’s runtime. The uninstaller takes just 12 KiB. In-app updates also replace older uninstallers that exactly match an official installer in a registered installation.

The update window follows the main window’s theme and light or dark mode. You can keep a download running in the background and check its progress from the tray. The version number now appears in Settings and no longer appears in the main window title.

About 10 seconds after the last window closes, BatteryTray releases its WebView2 processes. Battery polling and low battery alerts continue. Reopening a window loads the interface again.

1. Choose the [installer](https://github.com/HaonanBian/BatteryTray/releases/download/v3.1.4/BatteryTray-Setup-3.1.4.exe), [standalone EXE](https://github.com/HaonanBian/BatteryTray/releases/download/v3.1.4/BatteryTray-3.1.4.exe) or [portable ZIP](https://github.com/HaonanBian/BatteryTray/releases/download/v3.1.4/BatteryTray-3.1.4-portable.zip).
2. Click the battery icon near the clock. The first row has shortcuts to the main window and settings. Expand the tray if the icon is hidden.
3. Choose a theme under **设置 → 外观**. Switch between a numeric battery and two ring styles. The new interface uses Microsoft Edge WebView2 and falls back to the classic window if the runtime cannot start.

![Appearance settings with six palettes and three icon styles](assets/beta-settings.png)

**Commercial use requires prior written permission.** See the [non-commercial license](LICENSE) for the new and modified material. Previously published MIT material and third-party components retain their respective licenses.

| Menu item | What it does |
| --- | --- |
| 查看电量 | Show the battery list |
| 打开主窗口 | Open the main window to see details or rename a device |
| 立即刷新 | Check battery levels now |
| 设置 | Choose device types and set the low-battery threshold |
| 检查更新 | Check for updates |
| Start with Windows | Launch automatically when you sign in |
| 退出 | Quit BatteryTray |

Under **设置 → 托盘**, choose whether the tray popup shows **主窗口** (Main window) and **设置** (Settings). Both shortcuts are on by default. Turning both off removes the shortcuts from the first row. The right-click menu still opens either window.

## Will my device work?

BatteryTray reads supported USB receivers directly and uses battery information reported to Windows over Bluetooth. Support varies by model and connection.

| Device | Examples and limitations |
| --- | --- |
| Wireless mice | Razer Viper V3 Pro, ASUS ROG Keris Wireless AimPoint, Logitech HID++ 2.0, ATK, VXE and VGN |
| Wireless keyboards | Selected Logitech, ASUS ROG, Keychron and AULA models |
| EWEADN 8K mouse | Experimental support for `3554:F517`. The product name and interface must also match. Hardware verification is pending. |
| MCHOSE 2.4G keyboards | Experimental support for `41E4:2001`. Battery queries run only for recognized keyboard models. Hardware verification is pending. |
| AJAZZ AK980 MAX | Experimental USB support in 2.3.1 for `0C45:8043`. Battery level and charging state still need hardware verification. |
| Headsets | Bluetooth models that report charge to Windows, including Sony WH-CH720N |
| Game controllers | Wireless Xbox controllers report charge in steps through XInput |

Selected Razer mice and the ROG Keris Wireless AimPoint also support DPI, polling rate and button settings. See the [device list in Chinese](README.md#支持的设备) for more models. If your device is missing, open **设置 → 诊断** and review the diagnostic report before sharing it in an [issue](https://github.com/HaonanBian/BatteryTray/issues).

Check **结论** first. **协议未适配** means no battery protocol matched. You can ignore this for devices without a battery. **请求超时** means the request timed out. Wake the device and try again. **读取失败** means the interface could not be accessed, the query failed or the reply was invalid. Include the device ID, interface and reason when reporting a problem.

## How long will the battery last, and when will it be full?

Click a tray icon to see the estimated hours left for each device. [Version 2.2.0](https://github.com/HaonanBian/BatteryTray/releases/tag/v2.2.0) extends battery life estimates from wireless mice to keyboards, headsets and controllers. Each device has its own history.

**[Version 2.3.0](https://github.com/HaonanBian/BatteryTray/releases/tag/v2.3.0) adds an estimate of how long it will take to fully charge each device.** When a device reports both a battery level and an active charge, the same spot shows **正在收集充电数据…** while BatteryTray learns its charging speed, then an estimate such as **约 45 分钟充满** (about 45 minutes to full). At 100% the status changes to **已充满** (fully charged). Charging and discharging rates are saved separately. Charging can slow down near full, so the estimate may change.

When you see **正在收集电量数据…**, BatteryTray is waiting for enough discharge data. Some devices report only a few battery levels. For example, XInput controllers report empty, low, medium or full. The first estimate can take longer to appear and will be less precise. To hide both estimates, turn off **设置 → 托盘 → 显示续航与预计充满时间** (called **显示设备剩余续航** in v2.2.0).

![Simulated estimates of 24 hours for a mouse, 16 for a headset, 6 for a controller and 80 for a keyboard](assets/preview-device-runtime.png)

## Run from source

Open PowerShell in the project folder on Windows with Python 3.13 installed.

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe build_trial.py --host-only
.\.venv\Scripts\python.exe run.py --show
```

Building the UI uses the .NET Framework x64 compiler. The first build downloads and verifies the WebView2 SDK.
