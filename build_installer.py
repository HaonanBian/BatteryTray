"""Builds the BatteryTray installer.

The result is a single ``BatteryTray-Setup-<version>.exe`` that the user can
run to install the app. It needs no extra runtime and no administrator
rights.

The installer carries the application plus a small, independent .NET
Framework uninstaller. The same compiler builds the WebView2 host.

Run with::

    python build_installer.py
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BUILD = ROOT / "build_installer"
DIST = ROOT / "release"
VERSION = "3.1.2"

APP_NAME = "BatteryTray"
APP_EXE = "BatteryTray.exe"
UNINSTALL_EXE = "uninstall.exe"


def run(command: list[str], cwd: Path | None = None) -> None:
    """Runs a command and stops when it fails."""
    print("$", " ".join(command))
    result = subprocess.run(command, cwd=cwd)
    if result.returncode != 0:
        raise SystemExit(f"命令失败：{' '.join(command)}")


def build_app() -> Path:
    """Compiles the application into a one file executable."""
    print("==> 编译主程序…")
    run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
         "BatteryTray.spec"], cwd=ROOT)
    exe = ROOT / "dist" / APP_EXE
    if not exe.exists():
        raise SystemExit("主程序编译失败")
    return exe


def compile_helper(source: str, output: Path, *options: str) -> Path:
    """Use the same system .NET Framework compiler as the WebView2 host."""
    compiler = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    output.parent.mkdir(parents=True, exist_ok=True)
    run([str(compiler), "/nologo", "/target:winexe", "/platform:x64",
         "/optimize+", "/codepage:65001", f"/out:{output}", *options,
         str(ROOT / "installer" / source)], cwd=ROOT)
    return output


def build_uninstaller() -> Path:
    """Include the same small remover in Setup and in-app upgrades."""
    path = compile_helper("Uninstall.cs", BUILD / "dist" / UNINSTALL_EXE)
    if path.stat().st_size > 64 * 1024:
        raise ValueError("卸载程序超过 64 KiB，请检查是否重复打包了运行库")
    return path


def build_installer_exe(app_exe: Path) -> Path:
    """Embed the exact standalone executable once. It also runs the wizard."""
    from PyInstaller.archive.readers import CArchiveReader

    print("==> 编译安装向导…")
    # Leave room for routine updates, but catch a return to the pre-slim
    # 11.35 MiB standalone binary before publishing any packages.
    if app_exe.stat().st_size > 11 * 1024 * 1024:
        raise ValueError("主程序超过 11 MiB，请核对新增依赖")
    package = CArchiveReader(str(app_exe))
    remover = package.extract(r"installer\uninstall.exe")
    if not remover.startswith(b"MZ") or len(remover) > 64 * 1024:
        raise ValueError("缺少有效的独立卸载程序")
    contents = package.open_embedded_archive("PYZ.pyz").toc
    if not {"installer.wizard", "installer.payload", "installer.legacy", "tkinter"} <= contents.keys():
        raise ValueError("主程序缺少安装向导或 Tk")
    files = [f"/resource:{app_exe},{APP_EXE}"]
    for name in ("LICENSE", "LICENSE-MIT-legacy.txt", "README.md", "check_batterytray.py",
                 "assets/batterytray.ico", "assets/batterytray.png"):
        files.append(f"/resource:{ROOT / name},{Path(name).name}")
    setup = compile_helper("Setup.cs", BUILD / "dist" / "BatteryTray-Setup.exe",
                           f"/win32icon:{ROOT / 'assets/batterytray.ico'}", *files)
    if setup.stat().st_size - app_exe.stat().st_size > 256 * 1024:
        raise ValueError("安装包额外开销超过 256 KiB，请核对打包内容")
    return setup


def make_portable(app_exe: Path) -> Path:
    """Packs the application into a zip as well.

    Some people prefer a portable copy over an installed one.
    """
    print("==> 生成便携版压缩包…")
    stage = BUILD / "portable"
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir(parents=True)

    shutil.copy2(app_exe, stage / APP_EXE)
    for name in ("LICENSE", "LICENSE-MIT-legacy.txt"):
        shutil.copy2(ROOT / name, stage / name)
    # Keep the app icons, not the screenshots used by the repository README.
    (stage / "assets").mkdir()
    for name in ("batterytray.ico", "batterytray.png"):
        shutil.copy2(ROOT / "assets" / name, stage / "assets" / name)
    readme = ROOT / "README.md"
    if readme.exists():
        shutil.copy2(readme, stage / "README.md")
    # The check script travels with the application, so that a user whose
    # devices are not shown can find out why.
    check_script = ROOT / "check_batterytray.py"
    if check_script.exists():
        shutil.copy2(check_script, stage / "check_batterytray.py")

    DIST.mkdir(parents=True, exist_ok=True)
    archive = DIST / f"{APP_NAME}-{VERSION}-portable.zip"
    if archive.exists():
        archive.unlink()
    shutil.make_archive(
        str(archive.with_suffix("")), "zip", root_dir=stage, base_dir=".")
    shutil.rmtree(stage, ignore_errors=True)
    return archive


def main() -> None:
    BUILD.mkdir(exist_ok=True)
    app_exe = build_app()

    # The single file installer: the application travels inside it, so the
    # user only receives one file.
    print("==> 编译单文件安装包…")
    installer_exe = build_installer_exe(app_exe)
    DIST.mkdir(parents=True, exist_ok=True)
    setup = DIST / f"{APP_NAME}-Setup-{VERSION}.exe"
    if setup.exists():
        setup.unlink()
    shutil.copy2(installer_exe, setup)

    # The standalone copy is the simplest download: one exe, no installer.
    standalone = DIST / f"{APP_NAME}-{VERSION}.exe"
    if standalone.exists():
        standalone.unlink()
    shutil.copy2(app_exe, standalone)

    archive = make_portable(app_exe)

    clean_old_versions()

    print()
    print("打包完成：")
    print(f"  安装程序（单文件，可直接发送）  {setup}")
    print(f"  便携版                        {archive}")
    print(f"  单文件版                      {standalone}")


def clean_old_versions() -> None:
    """Removes the files of the versions that are no longer current.

    The release folder is committed to the repository, so every build
    would leave the files of the previous versions behind and the folder
    would grow with every release. Only the files of the current version
    are kept.

    A file that is still in use cannot be deleted. That is not a reason
    to stop the build, so such a file is only reported.
    """
    current = VERSION
    patterns = [
        f"{APP_NAME}-*-portable.zip",
        f"{APP_NAME}-Setup-*.exe",
        f"{APP_NAME}-*.exe",
        f"NOTES-*.md",
    ]
    removed = []
    kept = []
    for pattern in patterns:
        for path in DIST.glob(pattern):
            if current in path.name:
                continue
            try:
                path.unlink()
            except OSError:
                # The file is in use, so it stays for now.
                kept.append(path.name)
                continue
            removed.append(path.name)
    if removed:
        print("==> 清理旧版本：")
        for name in sorted(removed):
            print(f"    {name}")
    if kept:
        print("==> 这些旧文件还在使用中，没能删掉：")
        for name in sorted(kept):
            print(f"    {name}")


if __name__ == "__main__":
    main()
