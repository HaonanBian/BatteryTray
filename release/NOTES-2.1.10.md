# BatteryTray 2.1.10

- 修复托盘图标不出现：瘦身时排除的 `fractions` / `numbers` / `decimal` 被
  `PIL.PngImagePlugin` 依赖，ICO 插件经它注册时导入失败被 Pillow 静默吞掉，
  托盘线程抛 `KeyError: 'ICO'`，进程活着但图标建不出来，看起来像程序没了。
  把这三个小模块放回打包，并在 spec 中显式保留 `PIL.IcoImagePlugin`。
- 其余行为与 2.1.9 相同：再次启动程序会调出已运行实例的主窗口。
