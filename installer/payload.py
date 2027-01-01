"""Installation helpers for BatteryTray.

The installer is written from scratch so that it needs no external tool and
runs without administrator rights. It copies the application into the chosen
folder, creates the shortcuts and registers the uninstaller with Windows, so
the app shows up in "Apps and features" and can be removed from there.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

APP_NAME = "BatteryTray"
APP_VERSION = "3.1.3"
PUBLISHER = "BatteryTray"

# The per-user uninstall entry. It lives under HKEY_CURRENT_USER, so no
# administrator rights are needed to install or to remove the app.
UNINSTALL_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\BatteryTray"


def payload_dir() -> Path:
    """Setup extracts the standalone app and its companion files together."""
    return Path(sys.executable).resolve().parent


def uninstaller_source() -> Path:
    return Path(sys._MEIPASS) / "installer" / "uninstall.exe"


def default_install_dir() -> Path:
    """The folder the app is installed into by default.

    The per-user programs folder is used on purpose: it needs no
    administrator rights, and the app keeps working when it is moved to
    another machine.
    """
    base = os.environ.get("LOCALAPPDATA") or str(Path.home())
    return Path(base) / "Programs" / APP_NAME


def startup_dir() -> Path:
    """The Startup folder, where the autostart shortcut goes."""
    base = os.environ.get("APPDATA") or str(Path.home())
    return Path(base) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"


def start_menu_dir() -> Path:
    """The Start Menu programs folder."""
    base = os.environ.get("APPDATA") or str(Path.home())
    return Path(base) / "Microsoft" / "Windows" / "Start Menu" / "Programs"


def desktop_dir() -> Path:
    """The desktop folder."""
    base = os.environ.get("USERPROFILE") or str(Path.home())
    return Path(base) / "Desktop"


# --------------------------------------------------------------------------
# Shortcuts
# --------------------------------------------------------------------------


def create_shortcut(shortcut: Path, target: str, arguments: str = "",
                    working_dir: str = "", description: str = "",
                    icon: str = "") -> bool:
    """Writes a .lnk file.

    The values are handed to PowerShell through the environment, so a path
    with spaces or quotes cannot break the script. The target must not be
    quoted; Windows stores it as a plain path and drops a quoted one.
    """
    try:
        shortcut.parent.mkdir(parents=True, exist_ok=True)
    except OSError:
        return False

    env = dict(os.environ)
    env["LNK_PATH"] = str(shortcut)
    env["LNK_TARGET"] = target
    env["LNK_ARGS"] = arguments
    env["LNK_WORKDIR"] = working_dir or str(shortcut.parent)
    env["LNK_DESC"] = description
    env["LNK_ICON"] = icon

    script = (
        "$s = (New-Object -ComObject WScript.Shell)"
        ".CreateShortcut($env:LNK_PATH);"
        "$s.TargetPath = $env:LNK_TARGET;"
        "$s.Arguments = $env:LNK_ARGS;"
        "$s.WorkingDirectory = $env:LNK_WORKDIR;"
        "$s.Description = $env:LNK_DESC;"
        "if ($env:LNK_ICON -ne '') { $s.IconLocation = $env:LNK_ICON };"
        "$s.Save()"
    )
    try:
        result = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True, timeout=30, env=env)
    except (subprocess.SubprocessError, OSError):
        return False
    return result.returncode == 0 and shortcut.exists()


# --------------------------------------------------------------------------
# The registry
# --------------------------------------------------------------------------


def register_uninstall(install_dir: Path, exe_name: str = "BatteryTray.exe") -> None:
    """Adds the app to "Apps and features"."""
    import winreg

    uninstaller = install_dir / "uninstall.exe"
    key = winreg.CreateKeyEx(
        winreg.HKEY_CURRENT_USER, UNINSTALL_KEY, 0, winreg.KEY_WRITE)
    try:
        icon = install_dir / exe_name
        winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ, APP_NAME)
        winreg.SetValueEx(key, "DisplayVersion", 0, winreg.REG_SZ, APP_VERSION)
        winreg.SetValueEx(key, "Publisher", 0, winreg.REG_SZ, PUBLISHER)
        winreg.SetValueEx(key, "DisplayIcon", 0, winreg.REG_SZ, str(icon))
        winreg.SetValueEx(key, "InstallLocation", 0, winreg.REG_SZ, str(install_dir))
        winreg.SetValueEx(key, "UninstallString", 0, winreg.REG_SZ,
                          f'"{uninstaller}"')
        winreg.SetValueEx(key, "QuietUninstallString", 0, winreg.REG_SZ,
                          f'"{uninstaller}" /quiet')
        winreg.SetValueEx(key, "InstallDate", 0, winreg.REG_SZ,
                          __import__("datetime").datetime.now().strftime("%Y%m%d"))
        # The app has no settings of its own in the installer, so Windows
        # should not offer a repair or a modify button.
        winreg.SetValueEx(key, "NoModify", 0, winreg.REG_DWORD, 1)
        winreg.SetValueEx(key, "NoRepair", 0, winreg.REG_DWORD, 1)
    finally:
        key.Close()


def installed_location() -> Path | None:
    """The folder the app was installed into."""
    import winreg

    try:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY)
    except OSError:
        return None
    try:
        value, _type = winreg.QueryValueEx(key, "InstallLocation")
    except OSError:
        return None
    finally:
        key.Close()
    if not isinstance(value, str) or not Path(value).is_absolute():
        return None
    return Path(value)


def registered_uninstaller() -> Path | None:
    """Only trust the exact per-user registration that Setup created."""
    import winreg

    folder = installed_location()
    if not folder or folder == Path(folder.anchor) or folder.is_symlink() or folder.is_junction():
        return None
    target = folder / "uninstall.exe"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY) as key:
            if winreg.QueryValueEx(key, "DisplayName")[0] != APP_NAME:
                return None
            command = winreg.QueryValueEx(key, "UninstallString")[0]
    except OSError:
        return None
    if not isinstance(command, str) or command.casefold() != f'"{target}"'.casefold():
        return None
    return target if target.is_file() and not target.is_symlink() else None


# --------------------------------------------------------------------------
# Installing and removing
# --------------------------------------------------------------------------


def stop_running_app(target: Path) -> None:
    """Only close the specific installed copy being upgraded."""
    if not target.is_file():
        return
    script = (
        "Get-Process -Name BatteryTray -ErrorAction SilentlyContinue | "
        "Where-Object { $_.Path -eq $env:BT_TARGET } | Stop-Process -Force"
    )
    subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True, timeout=15, env={**os.environ, "BT_TARGET": str(target)})


def _copy_with_retry(source: Path, target: Path, attempts: int = 10) -> None:
    """Stage next to the destination so a failed upgrade keeps the old file."""
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as tmp:
        staged = Path(tmp.name)
    try:
        shutil.copy2(source, staged)
        for attempt in range(attempts):
            try:
                staged.replace(target)
                return
            except PermissionError:
                if attempt == attempts - 1:
                    raise
                time.sleep(0.5)
    finally:
        staged.unlink(missing_ok=True)


def install(install_dir: Path, desktop_shortcut: bool = True,
            autostart: bool = False, progress=None) -> list[str]:
    """Copies the app into place and wires everything up.

    Returns the list of actions that were carried out.
    """
    actions: list[str] = []
    source = payload_dir()
    install_dir = Path(install_dir).resolve()

    def report(message: str) -> None:
        actions.append(message)
        if progress is not None:
            progress(message)

    files = [source / "BatteryTray.exe", uninstaller_source(), source / "README.md",
             source / "check_batterytray.py", source / "LICENSE", source / "LICENSE-MIT-legacy.txt",
             source / "assets/batterytray.ico", source / "assets/batterytray.png"]
    for item in files:
        if not item.is_file():
            raise FileNotFoundError(f"安装包缺少 {item.name}")
    if (install_dir == Path(install_dir.anchor) or install_dir.is_relative_to(source)
            or (install_dir != installed_location() and install_dir.exists()
                and any(install_dir.iterdir()))):
        raise ValueError("请选择空文件夹或现有的 BatteryTray 安装目录。")

    report("正在创建安装目录…")
    install_dir.mkdir(parents=True, exist_ok=True)

    report("正在复制程序文件…")
    assets = install_dir / "assets"
    assets.mkdir(exist_ok=True)
    if assets.is_symlink() or assets.is_junction():
        raise ValueError("安装目录中的 assets 不能是链接。")
    stop_running_app(install_dir / "BatteryTray.exe")
    for item in files:
        destination = assets if item.parent == source / "assets" else install_dir
        _copy_with_retry(item, destination / item.name)

    exe = install_dir / "BatteryTray.exe"
    icon = str(install_dir / "assets" / "batterytray.ico")
    if not Path(icon).exists():
        icon = str(exe)

    report("正在创建开始菜单快捷方式…")
    create_shortcut(
        start_menu_dir() / APP_NAME / f"{APP_NAME}.lnk",
        target=str(exe), working_dir=str(install_dir),
        description=f"{APP_NAME} - 鼠标、键盘与耳机电量", icon=icon)

    if desktop_shortcut:
        report("正在创建桌面快捷方式…")
        create_shortcut(
            desktop_dir() / f"{APP_NAME}.lnk",
            target=str(exe), working_dir=str(install_dir),
            description=f"{APP_NAME} - 鼠标、键盘与耳机电量", icon=icon)

    if autostart:
        report("正在设置开机自启…")
        create_shortcut(
            startup_dir() / f"{APP_NAME}.lnk",
            target=str(exe), working_dir=str(install_dir),
            description=f"{APP_NAME} - 开机自启", icon=icon)

    report("正在写入注册表…")
    register_uninstall(install_dir)

    return actions


def run_uninstaller(quiet: bool) -> int:
    """Use the same registered remover for Setup and Windows Settings."""
    exe = registered_uninstaller()
    if not exe:
        return 1
    return subprocess.call([str(exe), "/quiet"] if quiet else [str(exe)])
