"""Entry point: python3 -m gentui"""
from __future__ import annotations

import argparse
import curses
import os
import sys


def main() -> int:
    ap = argparse.ArgumentParser(
        prog="gentui", description="Friendly Gentoo installer")
    ap.add_argument("--dry-run", action="store_true",
                    help="walk the whole install without touching the disk")
    ap.add_argument("--config", metavar="FILE",
                    help="install non-interactively from a profile")
    ap.add_argument("--detect", action="store_true",
                    help="print detected hardware and exit")
    args = ap.parse_args()

    if args.detect:
        from .detect import detect_all, binhost_variant
        hw = detect_all()
        print(f"CPU        : {hw.cpu.model} ({hw.cpu.threads} threads)")
        print(f"ISA level  : {hw.cpu.isa_level} -> binhost {binhost_variant(hw.cpu)}")
        print(f"RAM        : {hw.ram_gb:.1f} GB")
        print(f"Firmware   : {'UEFI' if hw.uefi else 'BIOS'}"
              f"{' (Secure Boot)' if hw.secure_boot else ''}")
        print(f"Virtualised: {hw.virt or 'no'}")
        for g in hw.gpus:
            print(f"GPU        : {g.vendor} {g.device_id:#06x} -> {g.driver_key}")
        for d in hw.disks:
            print(f"Disk       : {d.pretty}")
        for n in hw.nics:
            print(f"Network    : {n.name} "
                  f"{'wireless' if n.wireless else 'wired'} "
                  f"{'up' if n.up else 'down'}")
        print(f"Suggested driver: {hw.suggested_driver}")
        return 0

    if args.config:
        return run_headless(args.config, dry_run=args.dry_run)

    if os.geteuid() != 0 and not args.dry_run:
        print("gentui must be run as root (or use --dry-run).", file=sys.stderr)
        return 1

    from .app import Wizard
    from .tui import UI, QuitInstaller

    def _run(stdscr):
        ui = UI(stdscr)
        Wizard(ui, dry_run=args.dry_run).main_loop()

    try:
        curses.wrapper(_run)
    except QuitInstaller:
        pass
    except KeyboardInterrupt:
        print("\nInterrupted.")
        return 130
    return 0


def run_headless(path: str, *, dry_run: bool) -> int:
    """Install from a profile with no UI — useful for scripted installs."""
    from .config import InstallConfig
    from .install import Installer
    from .runner import Runner, StepError

    cfg = InstallConfig.load(path)
    errs = cfg.validate()
    if errs:
        for e in errs:
            print(f"config error: {e}", file=sys.stderr)
        return 2
    runner = Runner(dry_run=dry_run, on_output=lambda s: print(s, flush=True))
    try:
        Installer(cfg, runner).run_all()
    except StepError as exc:
        print(f"\nInstall failed: {exc}", file=sys.stderr)
        if exc.tail:
            print(exc.tail, file=sys.stderr)
        return 1
    finally:
        runner.close()
    print("\nInstallation complete.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
