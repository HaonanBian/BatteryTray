# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller build script for BatteryTray."""

block_cipher = None

a = Analysis(
    ["run.py"],
    pathex=[],
    binaries=[],
    datas=[],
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
        "batterytray.window",
        "batterytray.renamedialog",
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
    ],
    hookspath=[],
    hooksconfig={},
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
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

# The hook that collects Pillow also copies every compiled plug-in it
# finds, whatever the excludes above say. Dropping them here keeps the
# plug-ins out of the executable itself.
_DROPPED = ("pil\\_avif", "pil\\_webp", "pil\\_imagingcms", "pil\\_imagingqt")
a.binaries = [entry for entry in a.binaries
              if not entry[0].lower().startswith(_DROPPED)]

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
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
