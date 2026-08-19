#!/usr/bin/env python3
"""Drive the real installer in QEMU and capture screenshots for the docs."""
import os, subprocess, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from qemu_drive import Qemu, to_png

OUT = sys.argv[2] if len(sys.argv) > 2 else "/tmp/shots"
ISO = sys.argv[1]

q = Qemu(ISO, OUT, mode="uefi", mem=2560, vga="bochs")
shots = []

def shot(name):
    p = q.screenshot(name)
    png = to_png(p)
    os.unlink(p)
    shots.append(png)
    print("  captured", os.path.basename(png), flush=True)

def keys(*seq, pause=0.5):
    for k in seq:
        q.sendkey(k)
        time.sleep(pause)

try:
    print("waiting for the boot menu ...", flush=True)
    time.sleep(7)
    shot("01-boot-menu")

    print("waiting for the installer ...", flush=True)
    time.sleep(80)
    shot("02-welcome")

    keys("ret");            time.sleep(1.5); shot("03-disk")
    keys("ret");            time.sleep(1.5); shot("04-storage")
    keys("ret");            time.sleep(1.5); shot("05-desktop")
    # pick "No desktop" so the window manager list is the interesting one
    keys("ret");            time.sleep(2.0); shot("06-window-managers")
    # scroll into the overlay section
    keys(*(["down"] * 26));  time.sleep(1.0); shot("07-wm-overlays")
    # search for hyprland
    keys("slash", "h", "y", "p", "r"); time.sleep(1.0); shot("08-search")
    keys("ret"); time.sleep(1.0)
    keys("ret"); time.sleep(2.0); shot("09-overlay-warning")
    keys("left", "ret"); time.sleep(2.0)          # pick another instead
finally:
    q.close()

print("\n".join(shots))
