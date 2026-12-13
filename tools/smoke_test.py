"""Starts a built executable and checks that it really comes up.

    python tools/smoke_test.py release/BatteryTray-2.1.8.exe [--kill]

A PyInstaller build can fail before the app itself runs: the runtime
hooks that PyInstaller puts in front of it import modules of their own,
and when one of them is missing the program dies with "Failed to execute
script 'pyi_rth_...'" and never draws a window. 2.1.7 did exactly that
after zipfile was dropped from the build, and the check at the time
mistook the windows of an already running copy for the new one's.

This script therefore looks at the process it started: it fails when the
program prints a traceback, when it exits early, or when no window of
its own appears within the timeout. Pass --kill to close other running
copies first (the app allows only one instance at a time).
"""

import argparse
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import win32con
import win32gui
import win32process


def windows_of(pids):
    """Windows whose process is one of pids, as (class, title) pairs.

    The bootloader opens a hidden window of its own before the app runs,
    so the caller filters on the class: only TkTopLevel means the app
    itself got as far as creating its window.
    """
    found = []

    def visit(hwnd, _param):
        _thread, pid = win32process.GetWindowThreadProcessId(hwnd)
        if pid in pids:
            found.append((win32gui.GetClassName(hwnd),
                          win32gui.GetWindowText(hwnd)))
        return True

    win32gui.EnumWindows(visit, None)
    return found


def pids_of(pid):
    """The given process and everything it started (the app runs below
    the bootloader, so the window belongs to a child)."""
    import psutil

    pids = {pid}
    try:
        for child in psutil.Process(pid).children(recursive=True):
            pids.add(child.pid)
    except psutil.Error:
        pass
    return pids


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("exe")
    parser.add_argument("--kill", action="store_true",
                        help="close other running copies first")
    parser.add_argument("--timeout", type=float, default=25.0)
    args = parser.parse_args()

    exe = Path(args.exe).resolve()
    if not exe.is_file():
        sys.exit(f"not a file: {exe}")

    if args.kill:
        subprocess.run(["taskkill", "/F", "/IM", exe.name],
                       capture_output=True)

    with tempfile.TemporaryDirectory() as temp:
        out = Path(temp) / "stdout.txt"
        err = Path(temp) / "stderr.txt"
        with out.open("wb") as out_file, err.open("wb") as err_file:
            process = subprocess.Popen([str(exe)], cwd=str(exe.parent),
                                       stdout=out_file, stderr=err_file,
                                       creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            started = time.monotonic()
            seen = []
            while time.monotonic() - started < args.timeout:
                text = err.read_text(errors="replace")
                if "Traceback" in text or "ModuleNotFoundError" in text:
                    sys.exit("the program failed before it started:\n" + text)
                if process.poll() is not None:
                    sys.exit(f"the program exited early "
                             f"(code {process.returncode}):\n"
                             + err.read_text(errors="replace"))
                seen = [pair for pair in windows_of(pids_of(process.pid))
                        if pair[0] == "TkTopLevel"]
                if seen:
                    break
                time.sleep(0.3)
            if not seen:
                sys.exit("no window of the program appeared in "
                         f"{args.timeout:.0f}s:\n"
                         + err.read_text(errors="replace"))
            print(f"ok: window {seen[0]} after "
                  f"{time.monotonic() - started:.1f}s")
        finally:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(process.pid)],
                           capture_output=True)


if __name__ == "__main__":
    main()
