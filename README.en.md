# BatteryTray

[中文说明](README.md) · [Download 2.3.2](https://github.com/HaonanBian/BatteryTray/releases/tag/v2.3.2) · [Report a device issue](https://github.com/HaonanBian/BatteryTray/issues)

Check your wireless mouse, keyboard, Bluetooth headset and game controller batteries in the Windows system tray. Keep one icon per device or just the one with the lowest charge. BatteryTray alerts you at 20% by default.

![The tray popup shows a mouse at 85%, a keyboard at 52% and a headset at 74%](assets/preview-tray.png)

## Get started

[Version 2.3.2](https://github.com/HaonanBian/BatteryTray/releases/tag/v2.3.2) keeps the classic interface and adds experimental battery readings for EWEADN 8K mice and selected MCHOSE 2.4G keyboards. To stay on 2.x, use the downloads below. **检查更新** (Check for updates) offers [3.0.1](https://github.com/HaonanBian/BatteryTray/releases/tag/v3.0.1).

1. Open the [2.3.2 release](https://github.com/HaonanBian/BatteryTray/releases/tag/v2.3.2). Choose the **Setup** executable for an installer, the **portable ZIP** for a folder you can move, or the standalone **BatteryTray** executable to run it directly.
2. Look for a ring icon near the Windows clock. If it is hidden, expand the system tray. Click any BatteryTray icon to see all connected devices.
3. Right-click an icon to change settings. The interface is in Chinese. These menu labels will help you get started.

| Menu item | What it does |
| --- | --- |
| 查看电量 | Show the battery list |
| 打开主窗口 | Open the main window to see details or rename a device |
| 立即刷新 | Check battery levels now |
| 设置 | Choose device types and set the low-battery threshold |
| 检查更新 | Check for updates |
| Start with Windows | Launch automatically when you sign in |
| 退出 | Quit BatteryTray |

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

In 2.3.1 and later, check **结论** first. **协议未适配** means no battery protocol matched. You can ignore this for devices without a battery. **请求超时** means the request timed out. Wake the device and try again. **读取失败** means the interface could not be accessed, the query failed or the reply was invalid. Include the device ID, interface and reason when reporting a problem.

## How long will the battery last, and when will it be full?

Click a tray icon to see the estimated hours left for each device. [Version 2.2.0](https://github.com/HaonanBian/BatteryTray/releases/tag/v2.2.0) extends battery life estimates from wireless mice to keyboards, headsets and controllers. Each device has its own history.

**[Version 2.3.0](https://github.com/HaonanBian/BatteryTray/releases/tag/v2.3.0) adds an estimate of how long it will take to fully charge each device.** When a device reports both a battery level and an active charge, the same spot shows **正在收集充电数据…** while BatteryTray learns its charging speed, then an estimate such as **约 45 分钟充满** (about 45 minutes to full). At 100% the status changes to **已充满** (fully charged). Charging and discharging rates are saved separately. Charging can slow down near full, so the estimate may change.

When you see **正在收集电量数据…**, BatteryTray is waiting for enough discharge data. Some devices report only a few battery levels. For example, XInput controllers report empty, low, medium or full. The first estimate can take longer to appear and will be less precise. To hide both estimates, turn off **设置 → 托盘图标 → 显示剩余续航和预计充满时间** (called **显示设备剩余续航** in v2.2.0).

![Simulated estimates of 24 hours for a mouse, 16 for a headset, 6 for a controller and 80 for a keyboard](assets/preview-device-runtime.png)

## Run from source

Open PowerShell in the project folder on Windows with Python 3.13 installed.

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe run.py
```

BatteryTray is available under the [MIT License](LICENSE).
