# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller build script for BatteryTray."""

import sys
import tkinter
from PIL import _plugins

sys.path.insert(0, SPECPATH)
from build_installer import build_uninstaller
from build_trial import HOST, UI_FILES, compile_host, assemble_page, license_data

# Ensure the legacy dialogs and fallback UI will be collected by PyInstaller.
tkinter.Tcl().eval("info library")
compile_host()
assemble_page()
block_cipher = None

a = Analysis(
    ["run.py"],
    pathex=[],
    binaries=[],
    datas=([(str(HOST / name), "trial") for name in UI_FILES] + license_data()
           + [(str(build_uninstaller()), "installer")]),
    hiddenimports=[
        "batterytray.app",
        "batterytray.art",
        "batterytray.autostart",
        "batterytray.card",
        "batterytray.config",
        "batterytray.dialog",
        "batterytray.dpi",
        "batterytray.dwm",
        "batterytray.icon",
        "batterytray.singleton",
        "batterytray.quickpanel",
        "batterytray.runtime",
        "batterytray.window",
        "batterytray.settingsdialog",
        "batterytray.mousesettingsdialog",
        "batterytray.update",
        "batterytray.updatedialog",
        "batterytray.widgets",
        "batterytray.diagnostics",
        "batterytray.diagnosticdialog",
        "batterytray.drivers.razer",
        "batterytray.drivers.mouseconfig",
        "batterytray.drivers.asusmouse",
        "batterytray.drivers.mouseadapter",
        "batterytray.drivers.bluetooth",
        "batterytray.drivers.logitech",
        "batterytray.drivers.hidvendor",
        "batterytray.drivers.vendor2",
        "batterytray.drivers.devices",
        "batterytray.drivers.hidsupport",
        "batterytray.drivers.xbox",
        "batterytray.toast",
        # pystray hands the tray image to Pillow as an .ico stream
        # (pystray._util.serialized_image). Without this plug-in the
        # frozen app dies with KeyError: 'ICO' inside the tray thread:
        # the process stays alive but no tray icon is ever created.
        # Keep it here explicitly - the excludes below prune Pillow
        # plug-ins, and nothing in our own code imports this one.
        "PIL.IcoImagePlugin",
        "PIL.BmpImagePlugin",
        "PIL.PngImagePlugin",
    ],
    hookspath=[],
    hooksconfig={},
    # The frozen tray never uses Python docstrings. Keep its bytecode and
    # embedded interpreter at the same optimization level (-OO).
    optimize=2,
    runtime_hooks=[],
    excludes=[
        "matplotlib",
        "numpy",
        "psutil",
        "pytest",
        "yaml",
        # Pillow ships a plug-in for every format it knows. The app draws
        # its icons with the core library and loads no picture files, so
        # the codecs for AVIF, WebP and colour management are dead weight:
        # the AVIF one alone is 4 MB of the 19 MB executable.
        "PIL.AvifImagePlugin",
        "PIL.WebPImagePlugin",
        "PIL.ImageCms",
        # Pillow's preinit also tries these on the first ICO save. Our
        # Windows icons need only ICO, PNG and BMP, including in the Tk UI.
        "PIL.GifImagePlugin",
        "PIL.JpegImagePlugin",
        "PIL.PpmImagePlugin",
        # The update check talks to GitHub through wininet.dll, so the
        # whole OpenSSL stack that urllib would pull in (libssl plus
        # libcrypto are two megabytes) is dead weight. Dropping the
        # stdlib packages that only urllib reaches keeps them out too.
        "ssl",
        "hashlib",
        "_ssl",
        "_hashlib",
        "urllib",
        "http",
        "email",
        "ftplib",
        # Nothing in the app reads or writes XML.
        "xml",
        # The drivers name characters directly, never through unicodedata,
        # and the URLs are ASCII, so the IDNA tables are not needed.
        "unicodedata",
        # No configuration is stored as a decimal, fraction or CSV, and no
        # archive is ever unpacked by the app. zipfile is not on this
        # list: PyInstaller's own pyi_rth_inspect runtime hook imports it
        # at startup, so dropping it makes every build die with
        # "No module named 'zipfile'" before the app runs.
        # decimal/fractions/numbers are not on this list either:
        # PIL.PngImagePlugin imports fractions (and numbers),
        # PIL.IcoImagePlugin imports PngImagePlugin, and Pillow swallows
        # the ImportError inside Image.init(), so the ICO encoder never
        # registers and pystray dies with KeyError: 'ICO' while the
        # process stays alive with no tray icon at all.
        "statistics",
        "tarfile",
        "gzip",
        "bz2",
        "lzma",
        "csv",
        "argparse",
        "pickle",
        "stringprep",
        "idna",
    ] + ["PIL." + name for name in _plugins
         if name not in {"BmpImagePlugin", "IcoImagePlugin", "PngImagePlugin"}],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

# The hook that collects Pillow also copies every compiled plug-in it
# finds, whatever the excludes above say. Dropping them here keeps the
# plug-ins out of the executable itself.
_DROPPED = ("pil\\_avif", "pil\\_webp", "pil\\_imagingcms", "pil\\_imagingqt")
# The Windows build host can have other applications' private UCRT copies
# on PATH. Use the Windows runtime, never ship DLLs from those applications.
a.binaries = [entry for entry in a.binaries
              if not entry[0].lower().startswith(_DROPPED)
              and not (entry[0].lower().startswith(("api-ms-win-crt-", "ucrtbase.dll"))
                       and "\\windowsapps\\" in entry[1].lower())]

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [("O", None, "OPTION"), ("O", None, "OPTION")],
    name="BatteryTray",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon="assets/batterytray.ico",
)
