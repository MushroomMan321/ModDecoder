"""Seconds since the last keyboard/mouse input on this PC (Win32 GetLastInputInfo). Exit code 0 if idle for at
least --min seconds, else 1. Used before injecting key presses in end-to-end tests, so a person at the PC is
never interrupted.

  python tools/idle.py --min 600
"""

import argparse
import ctypes
import sys
from ctypes import wintypes


class LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]


def idle_seconds():
    info = LASTINPUTINFO(cbSize=ctypes.sizeof(LASTINPUTINFO))
    if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):
        raise OSError("GetLastInputInfo failed")
    now = ctypes.windll.kernel32.GetTickCount() & 0xFFFFFFFF
    return ((now - info.dwTime) & 0xFFFFFFFF) / 1000.0


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--min", type=float, default=600)
    a = ap.parse_args()
    s = idle_seconds()
    print(f"idle {s:.0f}s (need {a.min:.0f}s): {'IDLE' if s >= a.min else 'ACTIVE'}")
    sys.exit(0 if s >= a.min else 1)
