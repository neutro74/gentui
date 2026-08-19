#!/usr/bin/env python3
"""Boot an ISO in QEMU, capture the console, and drive it with keystrokes.

Uses a persistent connection to the QEMU monitor so screendumps are not
truncated, and waits for each dump to finish writing.
"""
from __future__ import annotations

import argparse
import os
import shutil
import socket
import subprocess
import sys
import time

OVMF_CODE = "/usr/share/edk2/x64/OVMF_CODE.4m.fd"
OVMF_VARS = "/usr/share/edk2/x64/OVMF_VARS.4m.fd"

# characters that need a QEMU sendkey name
KEYMAP = {
    " ": "spc", "-": "minus", "=": "equal", "/": "slash", ".": "dot",
    ",": "comma", ";": "semicolon", "'": "apostrophe", "\n": "ret",
    "\t": "tab", "_": "shift-minus", ":": "shift-semicolon",
}


class Qemu:
    def __init__(self, iso: str, outdir: str, *, mode: str = "uefi",
                 mem: int = 3072, cpus: int = 4, disk_gb: int = 40,
                 vga: str = "std"):
        self.outdir = outdir
        os.makedirs(outdir, exist_ok=True)
        self.mon_path = os.path.join(outdir, "mon.sock")
        for p in (self.mon_path,):
            if os.path.exists(p):
                os.unlink(p)
        self.disk = os.path.join(outdir, "target.qcow2")
        subprocess.run(["qemu-img", "create", "-f", "qcow2", self.disk,
                        f"{disk_gb}G"], check=True, capture_output=True)

        args = [
            "qemu-system-x86_64", "-enable-kvm", "-machine", "q35",
            "-cpu", "host", "-smp", str(cpus), "-m", str(mem),
            "-drive", f"file={iso},media=cdrom,readonly=on",
            "-drive", f"file={self.disk},if=virtio,format=qcow2",
            "-boot", "d",
            "-netdev", "user,id=n0", "-device", "virtio-net-pci,netdev=n0",
            "-display", "none",
            "-monitor", f"unix:{self.mon_path},server,nowait",
            "-serial", f"file:{os.path.join(outdir, 'serial.log')}",
        ]
        if vga == "bochs":
            args += ["-vga", "none", "-device", "bochs-display"]
        else:
            args += ["-vga", vga]
        if mode == "uefi":
            vars_copy = os.path.join(outdir, "OVMF_VARS.fd")
            shutil.copyfile(OVMF_VARS, vars_copy)
            args += [
                "-drive", f"if=pflash,format=raw,unit=0,readonly=on,file={OVMF_CODE}",
                "-drive", f"if=pflash,format=raw,unit=1,file={vars_copy}",
            ]
        self.err_path = os.path.join(outdir, "qemu-stderr.log")
        self._errfh = open(self.err_path, "wb")
        self.proc = subprocess.Popen(args, stdout=subprocess.DEVNULL,
                                     stderr=self._errfh)
        self.sock = self._connect()
        self.shot_n = 0

    def _connect(self, timeout: float = 15.0):
        end = time.time() + timeout
        while time.time() < end:
            if os.path.exists(self.mon_path):
                try:
                    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                    s.connect(self.mon_path)
                    s.settimeout(5)
                    time.sleep(0.3)
                    try:
                        s.recv(65536)     # banner
                    except socket.timeout:
                        pass
                    return s
                except OSError:
                    pass
            if self.proc.poll() is not None:
                err = ""
                try:
                    err = open(self.err_path).read()[-2000:]
                except OSError:
                    pass
                raise RuntimeError(
                    f"QEMU exited early (code {self.proc.returncode}).\n{err}")
            time.sleep(0.3)
        raise RuntimeError("could not connect to the QEMU monitor")

    def cmd(self, line: str, settle: float = 0.25) -> str:
        self.sock.sendall((line + "\n").encode())
        time.sleep(settle)
        out = b""
        try:
            while True:
                chunk = self.sock.recv(65536)
                if not chunk:
                    break
                out += chunk
                if out.rstrip().endswith(b"(qemu)"):
                    break
        except socket.timeout:
            pass
        return out.decode("utf-8", "replace")

    def screenshot(self, name: str = "") -> str:
        self.shot_n += 1
        name = name or f"shot-{self.shot_n:02d}"
        path = os.path.join(self.outdir, name + ".ppm")
        if os.path.exists(path):
            os.unlink(path)
        self.cmd(f"screendump {path}")
        # wait for the dump to be fully written
        last, stable = -1, 0
        for _ in range(60):
            time.sleep(0.15)
            try:
                size = os.path.getsize(path)
            except OSError:
                continue
            if size == last and size > 0:
                stable += 1
                if stable >= 3:
                    break
            else:
                stable = 0
            last = size
        return path

    def sendkey(self, key: str, hold: float = 0.06) -> None:
        self.cmd(f"sendkey {key}", settle=0.02)
        time.sleep(hold)

    def type(self, text: str, delay: float = 0.05) -> None:
        for ch in text:
            if ch in KEYMAP:
                self.sendkey(KEYMAP[ch])
            elif ch.isupper():
                self.sendkey(f"shift-{ch.lower()}")
            elif ch.isdigit():
                self.sendkey(ch)
            else:
                self.sendkey(ch)
            time.sleep(delay)

    def close(self) -> None:
        try:
            self.cmd("quit", settle=0.2)
        except OSError:
            pass
        try:
            self.proc.wait(timeout=8)
        except subprocess.TimeoutExpired:
            self.proc.kill()
        try:
            self.sock.close()
        except OSError:
            pass


def to_png(ppm: str) -> str:
    png = ppm[:-4] + ".png"
    subprocess.run(["pnmtopng", ppm], stdout=open(png, "wb"),
                   stderr=subprocess.DEVNULL, check=False)
    return png


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("iso")
    ap.add_argument("--mode", default="uefi", choices=["uefi", "bios"])
    ap.add_argument("--outdir", default="/tmp/gentui-qemu")
    ap.add_argument("--boot-wait", type=float, default=75,
                    help="seconds to wait before the first screenshot")
    ap.add_argument("--shots", type=int, default=4)
    ap.add_argument("--mem", type=int, default=2560)
    ap.add_argument("--vga", default="std")
    ap.add_argument("--interval", type=float, default=15)
    args = ap.parse_args()

    q = Qemu(args.iso, args.outdir, mode=args.mode, mem=args.mem, vga=args.vga)
    try:
        print(f"booting, waiting {args.boot_wait}s ...", flush=True)
        time.sleep(args.boot_wait)
        for i in range(args.shots):
            p = q.screenshot()
            print("captured", to_png(p), flush=True)
            if i < args.shots - 1:
                time.sleep(args.interval)
    finally:
        q.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
