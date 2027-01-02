# BatteryTray

[English](README.en.md) · [下载 3.1.4](https://github.com/HaonanBian/BatteryTray/releases/tag/v3.1.4) · [经典版 2.3.2](https://github.com/HaonanBian/BatteryTray/releases/tag/v2.3.2) · [支持的设备](#支持的设备) · [报告问题](https://github.com/HaonanBian/BatteryTray/issues)

在 Windows 任务栏点一下，就能看到无线鼠标、键盘、蓝牙耳机和手柄的电量。BatteryTray 会根据每台设备的使用记录估算还能用多久、充电还需多久，默认在电量降至 20% 时提醒你。

![托盘弹窗展示四台设备的电量、连接方式和预计充满或剩余时间，使用示例数据](assets/beta-panel.png)

## 下载与更新

**[3.1.4](https://github.com/HaonanBian/BatteryTray/releases/tag/v3.1.4)** 面向 Windows x64。使用 2.x、3.0.x 或 3.1.0 至 3.1.3 的用户可以右键托盘图标，选择「检查更新」。如需保留经典界面，可下载 [2.3.2](https://github.com/HaonanBian/BatteryTray/releases/tag/v2.3.2)。

拖动「我的设备」「设置」或「检查更新」窗口的任意一条边或一个角，即可调整大小。刷新电量或切换设置页时，窗口会保持你调整的尺寸。界面进程退出后，重新打开的窗口恢复默认大小。

3.1.4 修复了蓝牙鼠标断开后仍显示旧电量的问题。Windows 报告断开后，托盘会移除该鼠标的图标。主窗口为各种显示样式统一使用设备图标，电量百分比靠右显示。检查更新遇到 GitHub API 限流时，程序会尝试从发布页获取新版。

点击在线鼠标旁的齿轮打开「鼠标设置」。点击「DPI 挡位」旁的「重置」可预填默认值，点「应用」才会写入。月刃 Wireless AimPoint 的四挡默认值为 400、800、1600 和 3200 DPI，当前挡位保持不变。

安装向导复用主程序，卸载程序只占 12 KiB。通过「检查更新」升级时，程序会自动替换能确认为旧版官方安装包副本的卸载程序。

「检查更新」窗口跟随主窗口的主题和明暗模式。下载时可选择「在后台继续」，再从托盘菜单查看进度。主窗口标题不再显示版本号，当前版本可在设置中查看。

收起最后一个窗口约 10 秒后，BatteryTray 会释放 WebView2 界面进程。电量轮询和低电量提醒继续运行，下次打开窗口时会重新加载界面。

| 使用方式 | 下载 | 适用场景 |
| --- | --- | --- |
| 安装版 | [BatteryTray-Setup-3.1.4.exe](https://github.com/HaonanBian/BatteryTray/releases/download/v3.1.4/BatteryTray-Setup-3.1.4.exe) | 首次安装，带开始菜单快捷方式和卸载程序 |
| 单文件版 | [BatteryTray-3.1.4.exe](https://github.com/HaonanBian/BatteryTray/releases/download/v3.1.4/BatteryTray-3.1.4.exe) | 双击运行，也是旧版在线更新使用的文件 |
| 便携版 | [BatteryTray-3.1.4-portable.zip](https://github.com/HaonanBian/BatteryTray/releases/download/v3.1.4/BatteryTray-3.1.4-portable.zip) | 解压后运行 BatteryTray.exe，附说明和诊断脚本 |

新版沿用原有的设备昵称、提醒设置和续航记录。新界面使用 Microsoft Edge WebView2 运行时，无法启动时会切回经典界面。需要回退时，先退出托盘程序，再用 [2.3.2](https://github.com/HaonanBian/BatteryTray/releases/tag/v2.3.2) 的对应安装包或单文件程序替换。

**未经著作权人事先书面授权，禁止商用。** 新版的新增及修改内容可供非商业使用、学习、修改和分享。详见[非商业使用许可](LICENSE)。此前按 [MIT 许可](LICENSE-MIT-legacy.txt)提供的内容及第三方组件仍适用各自的条款。

## 新版界面

- **托盘弹窗**在首行右侧提供主窗口和设置快捷入口。可在「设置 → 托盘」中分别关闭，也可只保留电量最低设备的托盘图标。
- **我的设备**标出最低电量。点击设备名称展开连接方式等详情，点击铅笔图标改名。支持的鼠标还可以通过齿轮调整 DPI、回报率和按键。
- **外观设置**提供六套配色、浅色和深色模式，也可跟随系统或自定义颜色。设备图标可选数字电池、经典环形或纤细圆环。

![我的设备主窗口，使用示例数据](assets/beta-home.png)

![外观设置中的主题颜色、图标样式和任务栏预览](assets/beta-settings.png)

## 电量和时间估算

设备开始放电后，程序会收集电量变化，逐步给出剩余时间。设备同时上报充电状态和电量时，弹窗会改为显示预计充满时间。接近满电时充电速度可能降低，估算也会随之调整。

部分耳机和手柄只按档位上报电量，首次估算需要更长时间，结果也会比较粗略。程序只在本机保存充放电记录。更多细节见[功能说明](FEATURES.md)和[支持的设备](#支持的设备)。

## 快速开始

1. 运行安装向导，或将便携版解压到固定目录，双击其中的 `BatteryTray.exe`。单文件版可直接双击运行。
2. 在任务栏右下角找到设备图标，左键查看电量。如果图标被折叠，先点通知区域的向上箭头。
3. 右键选择「设置」可调整设备类型和提醒阈值。想要开机自启，勾选 **Start with Windows**。

快捷方式放在：

```
%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\BatteryTray.lnk
```

托盘右键菜单里的 **「打开启动文件夹」** 可以直接打开这个目录。开机自启失败时，多半是快捷方式指向的 exe 被移动或改名了 —— 重新勾选一次即可。

## 从源码运行

使用 Windows x64、Python 3.13 和 .NET Framework 4.8。首次构建会下载并校验指定版本的 WebView2 SDK，后续可复用本地缓存。

```bash
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python build_trial.py --host-only
.venv\Scripts\python run.py --show
```

## 打包

```bash
.venv\Scripts\python -m PyInstaller --noconfirm --clean BatteryTray.spec
```

单文件产物在 `dist\BatteryTray.exe`。运行 `python build_installer.py` 可生成全部三个包。

## 工作原理

### 雷蛇鼠标：HID Feature Report

雷蛇设备的电量通过 HID feature report 查询，协议沿用 OpenRazer 的 `struct razer_report`：

| 偏移 | 字段 |
|------|------|
| 0 | 状态（`0x01` busy，`0x02` 成功） |
| 1 | transaction id |
| 5 | data size |
| 6 | command class |
| 7 | command id |
| 8–87 | 参数 |
| 88 | CRC（字节 2..87 的异或） |

电量查询命令为 `command class 0x07`（power）+ `command id 0x80`（battery level），返回值是 0..255 的原始刻度，换算成百分比即 `raw * 100 / 255`。充电状态用 `command id 0x84`。

线路上 feature report 前面多一个 HID report id，所以整包是 **91 字节**，上表所有偏移都要 +1。

**关键实现细节**：Windows 的 `mouclass` 驱动在鼠标使用期间会持有独占锁，用读写方式打开设备会得到 `ERROR_ACCESS_DENIED`。必须用 `desired_access = 0` 打开句柄才能发送 feature report —— 这是 `damianyoko/viper-tray` 和 `nuxencs/razertray` 都采用的绕过方式。

毒蝰 V3 Pro 的设备 ID：USB 有线 `PID 0x00C0`，无线接收器 `PID 0x00C1`，transaction id 为 `0x1F`。

### ROG 鼠标：HID 报文

ROG 月刃无线 AimPoint 在 USB 和接收器模式下使用另一套 HID 协议。命令包是 64 字节负载，直连时前面再加 1 字节 report id（共 65 字节），Omni 接收器则是 64 字节含 report id：

| 偏移 | 字段 |
|------|------|
| 0 | report id（有线/2.4G `0x00`，Omni 接收器 `0x03`） |
| 1 | 命令族：`0x12` 读、`0x51` 写、`0x50` 配置/保存 |
| 2 | 子命令 |
| 3–64 | 参数，补零（Omni 到 63） |

几个容易踩的坑：

- 每次写入后必须再发 `0x50 0x03` 保存，否则鼠标只回显、断电就丢
- 命令回包可能混着按键/配置切换事件；必须校验 `report id + 命令族 + 子命令`，不能拿到第一个包就当答案
- 回报率编码为 `125→0, 250→1, 500→2, 1000→3`；月刃 AimPoint 本体最高 1000 Hz，2000 Hz 以上是别的接收器才支持，不能显示给用户
- DPI 按 `(dpi - 50) / 50` 编码，小端；读取时每档 4 字节（X/Y 各 2 字节）
- 按键是「源按键码 → 目标动作码」两个小端 16 位值，默认动作码等于源按键码

设备 ID：有线 `0x1A66`、2.4G `0x1A68`、蓝牙 `0x1A6A`、Omni 接收器 `0x1ACE`。控制接口在 `MI_00`；Omni 接收器在 `MI_02&Col03`。

### 蓝牙耳机：未公开的 PnP 属性

Windows 蓝牙协议栈在收到耳机通过 HFP 上报的电量后，会把它写入一个未公开的设备属性：

```
DEVPKEY_Bluetooth_BatteryLevel
{104EA319-6EE2-4701-BD47-8DDBF425BBE5}, pid = 2
DEVPROP_TYPE_BYTE，值为 0..100
```

**注意**：这个属性挂在设备的 **Hands-Free / 免提节点**上，不在设备主节点上。属性由驱动在收到上报时写入，耳机没连接或不上报电量时该属性不存在。

读取路径：`SetupDiGetClassDevsW` → `SetupDiEnumDeviceInfo` → `SetupDiGetDevicePropertyW`。

#### 离线设备的假电量（已修复）

Windows 把电量写进设备节点后**不会清除**。耳机关机、超出范围之后，这个属性依然保留最后一次的读数，程序每轮轮询都会读到它 —— 表现就是耳机明明没连，却一直显示 100%。

驱动因此额外读取连接信号来判断设备是否真的可达：

| 来源 | 字段 | 含义 |
|------|------|------|
| PnP 属性 | `{83DA6326-97A6-4088-9453-A1923F573B29} 15` | `IsConnected`，蓝牙协议栈维护的连接标志 |
| 注册表 | `BTHPORT\Parameters\Devices\<地址>\LastSeen` | 协议栈最后一次听到该设备的时间 |

判定规则：

- 标志为**已连接** → 可达，直接显示电量
- 标志为**未连接**，但 `LastSeen` 在 **5 分钟内** → 设备刚刚还在，判定为可达
- 其余情况 → 判定为离线，界面显示「未连接」和 `--`，不显示电量条

> **踩过的坑**：最初用的是「电量上报时间戳」来判断可达性，结果断开的耳机照样显示 100%。原因是 **Windows 在设备断开的瞬间会再写一次电量属性**，把上报时间戳刷新到断开时刻（实测：注册表 `LastSeen` 是 `20:52:57`，而电量上报时间戳是 `20:53:01`，晚了 4 秒）。所以上报时间戳完全不能用来判断在线状态，只有协议栈的 `LastSeen` 才行。

注意属性存储的类型标记和 SDK 头文件里的 `DEVPROP_TYPE_*` 不一致：布尔是 `0x11`、字符串是 `0x12`，读错类型会拿到原始 blob 而不是值。

#### 未连接设备的显示位置

离线设备只在**主窗口**出现，托盘弹出面板、托盘图标和悬停提示里都看不到它们。

| 位置 | 显示内容 |
|------|---------|
| 托盘弹出面板 | 仅已连接设备 |
| 托盘图标 | 仅已连接设备（每台设备一个） |
| 托盘悬停提示 | 仅已连接设备 |
| 主窗口 | 全部设备，离线的显示「未连接」 |

## 支持的设备

| 类型 | 说明 |
|------|------|
| 雷蛇无线鼠标 | 设备表共 65 个型号，transaction id 取自 OpenRazer 设备库 |
| ROG 月刃无线 AimPoint | 有线、2.4G 接收器、Omni 接收器和蓝牙连接；支持 USB、2.4G 和兼容蓝牙固件下的鼠标设置 |
| 罗技无线鼠标 / 键盘 | HID++ 2.0，支持 Unifying/Bolt 接收器下多设备；只读电量 |
| ATK / VXE / VGN 无线鼠标 | 两种 Nordic 方案，只读电量 |
| VXE V75 Pro 无线键盘 | 从厂商状态通知读取电量，只读 |
| 前行者 EWEADN 8K 鼠标 | 试验性支持 `3554:F517`，同时核对产品名和接口，以区分共用编号的其他鼠标。实机电量仍待核对 |
| 迈从 MCHOSE 2.4G 键盘 | 试验性支持 `41E4:2001`，先识别键盘型号，再查询电量。实机电量和充电状态仍待核对 |
| AJAZZ AK980 MAX 键盘 | 2.3.1 起试验性支持 USB 设备 `0C45:8043`，仅读取设备信息。电量和充电状态仍待实机核对 |
| Endgame Gear / VAXEE / ZYGEN | 2.4G 接收器，只读电量 |
| Nordic nRF 方案无线设备 | 通用 2.4G 接收器，只读电量 |
| AULA / LEOBOG / 狼蛛 / 凌豹 | 20 字节帧协议，键盘和鼠标都支持，只读电量 |
| MCHOSE 无线鼠标 / 耳机 | 厂商控制集合，载荷逐位取反，只读电量 |
| Keychron 无线鼠标 / 键盘 | 厂商集合 `0xFFC1`，只读电量 |
| Pulsar 无线鼠标 | XS-1 的 65 字节 feature 帧，只读电量 |
| Attack Shark / 雷柏 | 接收器主动推送状态包，只读电量 |
| Lamzu / Ninjutso / Bloody | 厂商 feature 报告，只读电量 |
| HyperX 无线耳机 | 20 字节 `21 FF 05` 帧，只读电量 |
| SteelSeries 耳机 | Arctis / Nova / GameBuds 家族，只读电量 |
| Lofree Hyzen 键盘 | 2.4G 接收器上的三段式事务，只读电量 |
| NZXT Lift Elite 无线鼠标 | 2.4G 接收器与 USB 线，两种连接同一个图标，只读电量 |
| ASUS ROG 键盘 | Falchion / Azoth / Strix Scope / Claymore II 等家族，只读电量 |
| 蓝牙耳机 | 通过 HFP 上报电量的设备（Sony、WH-CH720N 等） |
| 蓝牙手柄 / 键鼠 | 读取 Windows 提供的电量信息 |
| Xbox 手柄 | 蓝牙连接时可读取 Windows 提供的电量。XInput 只提供空、低、中、满四档，程序分别按 0%、20%、50%、100% 估算 |

新安装时默认显示鼠标、耳机、手柄和键盘，可在设置里逐项关闭。具体支持情况取决于型号和连接方式。DPI、回报率和改键仅对部分雷蛇鼠标和 ROG 月刃开放。

完整的品牌与协议清单见 **[FEATURES.md](FEATURES.md)** 的「支持的品牌与协议」一节。

### 罗技 HID++ 2.0

罗技无线设备通过厂商 HID 接口上的 HID++ 2.0 功能表查询电量。程序会先找 `0x1000`（电量状态），再找 `0x1004`（统一电量），最后用 `0x1001`（电压）按锂电曲线估算百分比。接收器上的每台设备用 1–6 号设备索引区分，名字从 `0x0005` 读取。

### 其他 2.4G 品牌

ATK/VXE/VGN、Endgame Gear、VAXEE/ZYGEN 和 Nordic nRF 方案的协议定义集中在 `batterytray/drivers/hidvendor.py`，按「VID + usage page」精确匹配，不会误开其他厂商的接口。只发读电量命令，不写任何设置。

VXE V75 Pro 键盘例外：它使用 `320F:5088` 的 `0xFF1C` 厂商集合，请求报文是 64 字节的 `04 .. .. 1A 06`；回复里第 8 字节是电量、第 9 字节是充电状态。键盘休眠时会短暂不响应，按一下键盘再刷新即可。

### 二十多个厂商协议

`batterytray/drivers/vendor2.py` 收录了另外二十来种厂商协议的只读实现，同样只发读电量命令：

| 协议族 | 覆盖的品牌 | 报文特征 |
|--------|-----------|---------|
| Compx 17 字节 | ATK / VXE / VGN / Pulsar / Scyrox / 达尔优 / G-Wolves / Zaopin | `08 04` 开头，17 字节求和等于 `0x55` |
| AULA 20 字节 | AULA / LEOBOG / 狼蛛 / 凌豹 / 迈从 / Incott | `13` 开头，末字节是前面字节的低位和 |
| Keychron | Keychron M5 / M6 / M7 | 厂商页 `0xFFC1`，`B3 06` 查询，第 20 字节是电量 |
| Pulsar XS-1 | Pulsar | 65 字节 feature 帧，双字节校验和 |
| MCHOSE | MCHOSE 鼠标 / 耳机 | 载荷逐位取反，`0x06` 设备信息命令 |
| Lamzu | Lamzu | 65 字节 feature 报告 |
| Ninjutso | Ninjutso / NINX | 32 字节 Nordic feature 报告 |
| Bloody | A4Tech Bloody | `80 FF 00` 命令，回复 `06 56` |
| HyperX | Cloud Alpha / III 无线耳机 | `21 FF 05` 输出报告 |
| SteelSeries | Arctis / Nova / GameBuds | `00 20`（Nova）与各家命令表 |
| Rapoo | 雷柏 | 接收器主动推送 `07` 状态包 |
| Attack Shark | Attack Shark | 接收器主动推送，电量按 10% 步进 |
| Lofree | Lofree Hyzen 键盘 | `0xFF1C:0x92` 上的三段式事务 |
| NZXT | NZXT Lift Elite 无线鼠标 | `0xFFCA:0x0001`，`4E` 开头的 64 字节帧 |
| ASUS ROG | Falchion / Azoth / Strix Scope / Claymore II 等 | `12 01` 电量查询，第 6 字节是电量 |
| HID 标准电池页 | 通用 | usage page `0x06` / usage `0x20` 兜底 |

协议的具体报文格式和来源项目都写在 `vendor2.py` 里每个协议块的注释中，可以对着源码核对。

### 设备类型是怎么判断的

设备的**友好名称**往往说不清它是什么（`ROG KERIS WIRELESS AIMPOINT` 是鼠标，`Xbox Wireless Controller` 是手柄），所以分类以**蓝牙协议栈记录的 Class of Device** 为准：

| 来源 | 字段 | 判据 |
|------|------|------|
| HID 设备 | `LEAppearance` | 低 6 位是 HID 子类：`0x02` 鼠标、`0x01` 键盘、`0x03/0x04` 手柄 |
| 经典设备 | `COD` | 高 5 位大类 + 次 3 位小类：`0x04` 音频、`0x05` 外设 |

这些值存在注册表 `HKLM\SYSTEM\CurrentControlSet\Services\BTHPORT\Parameters\Devices\<地址>` 下。名称只作为兜底。

## 设置窗口

点击主窗口右上角的齿轮或右键托盘图标，选择「设置」。

| 选项 | 说明 |
|------|------|
| 显示的设备类型 | 鼠标 / 耳机 / 游戏手柄 / 键盘，逐项勾选 |
| 低电量提醒阈值（%） | 电量低于或等于该值时弹通知，范围 1–100 |
| 启用低电量通知 | 关闭后不再弹系统通知 |
| 轮询间隔（秒） | 范围 15–3600 |
| 显示所有设备 | 关闭则只画电量最低的那台 |
| 显示续航与预计充满时间 | 默认开启。在「托盘」下取消勾选并保存，会隐藏两种估算和采集提示，暂停学习并保留已有记录。v2.2.0 中此项名为「显示设备剩余续航」。 |
| 显示「主窗口」入口 | 控制单击托盘弹窗首行右侧的主窗口入口 |
| 显示「设置」入口 | 控制单击托盘弹窗首行右侧的设置入口 |

保存后立即生效并写入配置文件。

## 诊断

换了台电脑之后什么都读不到的时候，用**诊断**按钮把情况报告出来。

在设置窗口左下角点「诊断」，查看设备和驱动的读取情况。

- 每个驱动分别读到了什么设备
- HID 子系统能不能访问，接口有多少
- 蓝牙无线电回答了什么，设备节点上的时间戳是多少
- 程序最后到底显示了哪些设备
- 哪个驱动失败了，失败的原因是什么

从 2.3.1 起，先看报告开头的「结论」。遇到 HID 设备读不到电量时，可以按设备编号和接口排查。

| 提示 | 含义和下一步 |
| --- | --- |
| 协议未适配 | 没有匹配到电量接口。若设备确实有电池，反馈时请附上设备型号、连接方式和这一行。无电池的有线设备可以忽略。 |
| 请求超时 | 在规定时间内没有收到响应，或接收器报告超时。唤醒设备并确认连接，再点「诊断」。 |
| 读取失败 | 接口无法访问、查询出错或回复无效。先看行末原因，关闭可能占用接口的软件后重试。 |

蓝牙设备离线时，Windows 可能仍保留上次的电量。报告会列出连接状态，托盘不会把旧电量当成当前读数。

报告可以**复制到剪贴板**、**保存为文件**，或者点「打开问题反馈」直接在 GitHub 上开一个
issue（内容已经填好了，粘贴给我就行）。

## 鼠标设置

在**主窗口**的鼠标卡片上点右侧的 **⚙ 齿轮**，打开鼠标设置窗口。

| 项目 | 说明 |
|------|------|
| **DPI** | 100–35000，另有 400/800/1600/3200/6400/12800/25600 快捷按钮 |
| **回报率** | 125 / 250 / 500 / 1000 / 2000 / 4000 / 8000 Hz，只显示硬件支持的值 |
| **DPI 挡位** | 最多 5 档，可选鼠标上的 DPI 键默认停在哪一档 |
| **按键映射** | 每个按键一个下拉菜单，可选**默认值**、无操作、其它鼠标按键、DPI 切换、配置文件切换、双击、连发、滚轮模式 |

可用设置取决于型号和连接方式。更改 DPI 挡位后，程序会重新读取并核对数值。连接中断后，请重新打开设置确认结果。

### 按键恢复默认

鼠标没有「重置键位」命令，出厂默认是按 **函数 id 1 + 按键 id** 写进去的 —— 固件看到这个组合就知道「用这个键自己的原生行为」。

- **单个恢复**：在按键的下拉菜单里选**默认值**
- **全部恢复**：点按键列表下面的**全部恢复默认**

> **和 Synapse 的关系**：Synapse 里的「Default」选项也是这个写法，两边效果一致，可以互相覆盖。

> **回报率上限取决于连接方式**：有线最高 1000 Hz，8000 Hz 必须用随鼠标附带的 **HyperPolling 接收器**。软件会自动识别并只显示支持的值。
>
> **无线鼠标休眠**：鼠标几秒不动就会休眠，所有命令返回超时。这是鼠标的正常行为 —— 移动一下鼠标再点「应用」即可。

## 配置

配置文件：`%APPDATA%\BatteryTray\config.json`

| 字段 | 默认值 | 说明 |
|------|--------|------|
| `poll_interval` | 180 | 轮询间隔（秒），范围 15–3600 |
| `enabled_kinds` | `null` | `null` 默认显示鼠标、耳机、手柄和键盘，空数组表示全部关闭 |
| `include_other_peripherals` | false | 旧开关，与 `enabled_kinds` 保持同步 |
| `show_every_device` | true | 每台在线设备显示一个托盘图标，关闭后只显示电量最低的设备 |
| `show_mouse_runtime` | true | 在托盘弹窗里显示剩余续航或预计充满时间，字段名为兼容旧配置保留 |
| `show_main_window_button` | true | 是否显示托盘弹窗首行右侧的「主窗口」入口 |
| `show_settings_button` | true | 是否显示托盘弹窗首行右侧的「设置」入口 |
| `low_battery_threshold` | 20 | 低电量提醒阈值（%） |
| `notify_low_battery` | true | 是否弹出系统通知 |
| `devices` | `[]` | 设备名白名单，空表示自动检测 |
| `custom_names` | `{}` | 自定义设备名称，键是设备原始名，值是显示名 |

最新一次读数同时写到 `%APPDATA%\BatteryTray\status.txt`，方便排查。

程序只使用已有的轮询读数，按设备分别记录充电和耗电速度，保存在 `%APPDATA%\BatteryTray\mouse-runtime.json`。重启后可继续使用，断开连接和长时间休眠的间隔不参与计算。充满时间按当前还差的电量和近期充电速度估算。更换充电器或接近满电时，速度可能变化，估算会随新读数调整。

## 自定义设备名称

在**主窗口**里点击设备卡片右侧的 ✎ 图标即可改名，按回车保存，按 Esc 取消。

名称保存在 `custom_names` 里，重启后依然生效。要恢复默认名称，在改名框里清空内容即可。

```json
{
  "custom_names": {
    "Razer Viper V3 Pro Wired": "我的毒蝰 V3",
    "WH-CH720N Hands-Free AG": "降噪耳机"
  }
}
```

## 项目结构

```
batterytray/
├── app.py            # 托盘主程序、菜单、轮询循环
├── icon.py           # 托盘环形电量图标（设备轮廓 + 外圈进度）
├── trial/            # 3.0 桌面界面、WebView2 宿主、主题与设置
├── window.py         # 经典界面与通用更新窗口
├── card.py           # 紧凑电量行（电池内百分比、名称、状态）
├── art.py            # 玻璃电池与线框图标的 Pillow 绘制
├── quickpanel.py     # 托盘竖向电量列表（含全局鼠标钩子自动收起）
├── runtime.py        # 按设备估算剩余续航和充满时间
├── settingsdialog.py # 设置窗口（设备类型、阈值、轮询间隔）
├── mousesettingsdialog.py # 鼠标设置窗口（DPI、回报率、挡位、改键）
├── diagnostics.py    # 诊断报告（每个驱动读到了什么）
├── diagnosticdialog.py # 诊断窗口（复制 / 保存 / 反馈）
├── widgets.py        # 深色主题的画布控件与配色
├── dpi.py            # Per-Monitor DPI 感知与缩放
├── config.py         # 配置读写
├── autostart.py      # 开机自启（启动文件夹快捷方式）
├── singleton.py      # 单实例互斥量
└── drivers/
    ├── razer.py      # 雷蛇 HID feature report（读电量）
    ├── mouseconfig.py # 雷蛇鼠标参数（DPI、回报率、挡位、按键映射）
    ├── kerisble.py   # 月刃 P709 蓝牙设置
    ├── asusmouse.py  # ROG 鼠标 HID 协议（电量、DPI、回报率、按键）
    ├── mouseadapter.py # 把不同厂商驱动包成同一套接口
    ├── logitech.py   # 罗技 HID++ 2.0 电量（鼠标 / 键盘）
    ├── hidvendor.py  # ATK/VXE、Endgame、VAXEE、Nordic 电量协议
    ├── vendor2.py    # 另外二十来种厂商协议（只读电量）
    ├── devices.py    # 型号名称库（VID/PID → 友好名称）
    └── bluetooth.py  # 蓝牙 PnP 电量属性
```

## 测试

```bash
.venv\Scripts\python -m pytest verify_all.py tools/verify_beta.py -q
```

测试覆盖协议编解码、CRC、图标渲染、配置读写、设备筛选与去重、Class of Device 分类、离线设备的电量屏蔽、离线设备的显示位置、设置窗口、重命名、单实例、开机自启和轮询循环。其中几个用例会直接读取你机器上真实连接的设备。

## 已知限制

- 雷蛇无线设备必须保持接收器插着；鼠标休眠时读不到，此时保留上一次读数并显示离线
- 蓝牙耳机的电量由耳机主动上报，Windows 无法查询未上报的设备
- 蓝牙设备离线时不会显示电量（显示「未连接」）；重新开机后需要等耳机上报一次电量才会恢复
- 电量显示的是原始刻度换算值，实际可能有 ±2% 误差
- 雷蛇耳机（Kraken / BlackShark）使用独立的厂商协议，未纳入本版本
- 月刃 Wireless AimPoint（P709）在蓝牙模式下需要匹配的 FFF0 服务。蓝牙模式保留左键，不提供整机恢复和全键重置。蓝牙回报率按设备配置推算，支持情况取决于固件
- ROG 月刃 AimPoint 本体最高 1000 Hz；2000 Hz 以上只属于其他带 booster 接收器的型号
- 回报率上限取决于连接方式：有线 1000 Hz，2000 Hz 以上需要 HyperPolling 接收器

## 参考项目

- [openrazer/openrazer](https://github.com/openrazer/openrazer) —— 设备库与协议定义的事实标准，回报率上限也以它为准
- [damianyoko/viper-tray](https://github.com/damianyoko/viper-tray) —— Rust 写的毒蝰 V3 Pro 托盘工具，本项目的 `desired_access=0` 绕过方案来自这里
- [nuxencs/razertray](https://github.com/nuxencs/razertray) —— 报告结构与 CRC 的实现参考，设备表也由此提取
- [Fan4Metal/mouse_tray](https://github.com/Fan4Metal/mouse_tray) —— 多厂商驱动的架构参考
- [fastfetch-cli/fastfetch](https://github.com/fastfetch-cli/fastfetch) —— 蓝牙电量属性读取的参考实现
- [yszyszysz233/2.4G-battery-viewer](https://github.com/yszyszysz233/2.4G-battery-viewer) —— Hands-Free 节点属性的关键说明
- [1972863663/Viper-Control-Lite](https://github.com/1972863663/Viper-Control-Lite) —— MIT 协议的毒蝰 V3 Pro 参数工具，DPI 与回报率命令的参考实现
- [MatthewSaintBull/freenapse](https://github.com/MatthewSaintBull/freenapse) —— 专门针对毒蝰 V3 Pro 的开源工具，鼠标休眠问题的踩坑记录很有价值
- [seerge/g-helper](https://github.com/seerge/g-helper) —— ROG 鼠标与键盘 HID 协议的主要参考，覆盖 30 多款华硕设备，已在真机验证
- [HeyOkay/HaloBattery](https://github.com/HeyOkay/HaloBattery) —— 二十多种厂商协议的实现与逐字节的验证记录，AULA / MCHOSE / Lofree / NZXT / ASUS 等协议的来源
- [435311382/Volt](https://github.com/435311382/Volt) —— Compx 帧族与型号表
- [fisher44123/volt-battery-monitor](https://github.com/fisher44123/volt-battery-monitor) —— Compx 与狼蛛帧格式
- [mammadow/keychron-battery-tray](https://github.com/mammadow/keychron-battery-tray) —— Keychron 厂商集合协议
- [incconutwo/mouse-battery-tray](https://github.com/incconutwo/mouse-battery-tray) —— WLmouse 与 Pulsar 帧
- [ryanlewis/mousebatt](https://github.com/ryanlewis/mousebatt) —— Pulsar XS-1 帧与校验和
- [LORQAQ/mchose-tray](https://github.com/LORQAQ/mchose-tray) —— MCHOSE 控制集合与取反载荷
- [VoltWalt/scyrox-v6-kde-battery](https://github.com/VoltWalt/scyrox-v6-kde-battery) —— Compx 帧与校验和
- [pwr-Solaar/Solaar](https://github.com/pwr-Solaar/Solaar) —— 罗技 HID++ 2.0 电量、充电状态和设备名称的协议来源
- [yszyszysz233/2.4G-battery-viewer](https://github.com/yszyszysz233/2.4G-battery-viewer) —— ATK/VXE、Endgame、VAXEE、Nordic 等 2.4G 电量协议
- [CalcProgrammer1/OpenRGB](https://gitlab.com/CalcProgrammer1/OpenRGB/-/merge_requests/2316) —— 月刃 AimPoint 的 VID/PID 与灯效命令参考
- [kyokenn/hid-asus-mouse](https://github.com/kyokenn/hid-asus-mouse) —— Linux 下的华硕鼠标按键驱动，用于交叉验证按键码
- [uncoil 协议笔记](https://uncoil.justinthevoid.com/docs/protocol/) —— 最完整的 Razer 命令目录，含按键映射与 DPI 挡位；按键的 `fnIdEnum` 和「恢复默认 = 函数 id 1 + 按键 id」这个写法都出自这里
- [emilkowalski/skills](https://github.com/emilkowalski/skills) —— 界面与动效的设计规范，`apple-design` 一节讲了苹果界面的材质分层
- [Apple Human Interface Guidelines · Materials](https://developer.apple.com/design/human-interface-guidelines/materials) —— Liquid Glass 的层级、清晰度和适度使用原则
- [Na2H2P2O7/liquid-glass-skill](https://github.com/Na2H2P2O7/liquid-glass-skill) 与 [stormaref/LiquidGlassSkill](https://github.com/stormaref/LiquidGlassSkill) —— Liquid Glass 的 WebGL、CSS 和按压反馈参考。本项目按 Tkinter 能力采用分层高光和按压形变，没有引入 WebGL 运行时
- [nya-owo/cloudy](https://github.com/nya-owo/cloudy) —— 液态玻璃着色器的参考实现；本项目最终没有采用，电池图标改用了简洁的平面样式
