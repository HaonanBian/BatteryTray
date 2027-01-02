"""Build the shared WebView2 host, or freeze the isolated preview."""

import argparse
import base64
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parent
UI = ROOT / "batterytray" / "trial"
WORK = ROOT / "build" / "trial"
HOST = WORK / "host"
SDK = WORK / "sdk" / "WebView2.nupkg"
VERSION = "1.0.3537.50"
DIGEST = "5ea526bbd728adda0da4d31219267e96460494a427e4894c4e09d9f320f4b9aa"
DLLS = ["Microsoft.Web.WebView2.Core.dll", "Microsoft.Web.WebView2.WinForms.dll"]

UI_FILES = ["BatteryTray.UI.exe", *DLLS, "WebView2Loader.dll", "WebView2-LICENSE.txt", "ui.html"]


def license_data():
    """Keep the project and dependency notices accessible in the one-file app."""
    from importlib.metadata import distribution

    files = [(str(ROOT / name), "licenses") for name in ("LICENSE", "LICENSE-MIT-legacy.txt")]
    files.append((str(HOST / "WebView2-LICENSE.txt"), "licenses"))
    for name in ("pystray", "six", "hidapi", "pillow", "pyinstaller"):
        package = distribution(name)
        for item in package.files or ():
            if item.name.upper().startswith(("LICENSE", "COPYING")):
                files.append((str(package.locate_file(item)), "licenses/" + name))
    return files


def compile_host():
    if not SDK.is_file():
        SDK.parent.mkdir(parents=True, exist_ok=True)
        url = ("https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/"
               f"{VERSION}/microsoft.web.webview2.{VERSION}.nupkg")
        with urllib.request.urlopen(url, timeout=60) as response:
            data = response.read()
        if hashlib.sha256(data).hexdigest() != DIGEST:
            raise ValueError("WebView2 SDK checksum mismatch")
        SDK.write_bytes(data)
    if hashlib.sha256(SDK.read_bytes()).hexdigest() != DIGEST:
        raise ValueError(f"WebView2 SDK checksum mismatch: {SDK}")
    HOST.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(SDK) as package:
        for name in DLLS:
            (HOST / name).write_bytes(package.read("lib/net462/" + name))
        (HOST / "WebView2Loader.dll").write_bytes(
            package.read("runtimes/win-x64/native/WebView2Loader.dll"))
        (HOST / "WebView2-LICENSE.txt").write_bytes(package.read("LICENSE.txt"))
    compiler = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    subprocess.run([
        str(compiler), "/nologo", "/target:winexe", "/platform:x64",
        "/optimize+", "/codepage:65001", "/out:BatteryTray.UI.exe",
        "/win32icon:" + str(ROOT / "assets/batterytray.ico"),
        "/r:System.Web.Extensions.dll", *["/r:" + name for name in DLLS],
        str(UI / "Host.cs"),
    ], cwd=HOST, check=True)


def assemble_page():
    HOST.mkdir(parents=True, exist_ok=True)
    icon = base64.b64encode((ROOT / "assets/batterytray.png").read_bytes()).decode()
    page = (UI / "index.html").read_text("utf-8")
    for filename in ("ui.css", "settings.js", "motion.js", "mouse.js", "desktop.js"):
        page = page.replace("{{" + filename + "}}", (UI / filename).read_text("utf-8"))
    page = page.replace("{{icon}}", "data:image/png;base64," + icon)
    if len(page.encode("utf-8")) >= 2_000_000:
        raise ValueError("The WebView2 document is too large")
    (HOST / "ui.html").write_text(page, encoding="utf-8")


def freeze():
    import tkinter
    from PyInstaller.archive.readers import CArchiveReader

    # PyInstaller silently excludes Tk if the build account cannot read
    # init.tcl. Fail before overwriting an otherwise usable executable.
    tkinter.Tcl().eval("info library")
    args = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--onefile",
            "--windowed", "--noupx", "--name", "BatteryTrayTrial",
            "--icon", str(ROOT / "assets/batterytray.ico"),
            "--workpath", str(WORK / "freeze-tk"), "--specpath", str(WORK),
            "--distpath", str(ROOT / "dist"), "--hidden-import=PIL.IcoImagePlugin"]
    for path in UI_FILES:
        args += ["--add-data", f"{HOST / path};trial"]
    for mod in ("pytest", "numpy", "matplotlib", "PIL.AvifImagePlugin", "PIL.WebPImagePlugin", "PIL.ImageCms"):
        args += ["--exclude-module", mod]
    subprocess.run([*args, str(ROOT / "run_trial.py")], cwd=ROOT, check=True)
    archive = CArchiveReader(str(ROOT / "dist/BatteryTrayTrial.exe"))
    contents = {name.replace(chr(92), "/") for name in archive.toc}
    for name in ("_tcl_data/init.tcl", "_tk_data/tk.tcl", "_tkinter.pyd",
                 "trial/ui.html", "trial/BatteryTray.UI.exe", "trial/WebView2Loader.dll"):
        if name not in contents:
            raise RuntimeError("Missing trial dependency: " + name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host-only", action="store_true")
    parser.add_argument("--page-only", action="store_true")
    options = parser.parse_args()
    if not options.page_only:
        compile_host()
    assemble_page()
    if not options.host_only and not options.page_only:
        freeze()
