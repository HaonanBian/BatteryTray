这一版修一个大问题：2.1.7 一启动就报错，窗口都出不来。

- 2.1.7 为了省体积，把 zipfile 这个标准库模块也剔掉了。PyInstaller 自己生成的
  启动脚本 `pyi_rth_inspect` 在程序运行之前就要导入它，于是每个 2.1.7 都会弹出
  “Failed to execute script 'pyi_rth_inspect' … No module named 'zipfile'”，
  应用根本没起来。
- 2.1.8 把 zipfile 放回构建里（只多约 90 KB），并加了一条测试：构建剔除的模块
  不能包含 PyInstaller 启动脚本要用的东西，以后不会再犯同样的错。
- 其余改动和 2.1.7 完全一样：检查更新和下载改走 WinINet，不再打包 OpenSSL，
  单文件版仍在 11 MB 左右。主界面、托盘图标、低电量提醒、设置窗口都不受影响。
