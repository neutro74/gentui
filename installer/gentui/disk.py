"""Partitioning, filesystem creation and mounting."""
from __future__ import annotations

import os
import time
from dataclasses import dataclass

from .catalog import fs_by_key
from .config import InstallConfig
from .runner import Runner, StepError

# GPT partition type codes used with sgdisk
TYPE_ESP = "ef00"
TYPE_BIOS_BOOT = "ef02"
TYPE_SWAP = "8200"
TYPE_LINUX = "8300"
TYPE_ROOT_X8664 = "8304"
TYPE_HOME = "8302"
TYPE_LUKS = "8309"

BTRFS_SUBVOLS = [
    ("@", "/"),
    ("@home", "/home"),
    ("@snapshots", "/.snapshots"),
    ("@var_log", "/var/log"),
]
BTRFS_MOUNT_OPTS = "compress=zstd:3,noatime"


def partition_path(device: str, number: int) -> str:
    """/dev/sda + 1 -> /dev/sda1 ; /dev/nvme0n1 + 1 -> /dev/nvme0n1p1"""
    base = os.path.basename(device)
    if base and (base[-1].isdigit()):
        return f"{device}p{number}"
    return f"{device}{number}"


@dataclass
class Layout:
    """The result of planning/creating a partition layout."""
    esp: str = ""
    bios_boot: str = ""
    swap: str = ""
    root: str = ""
    home: str = ""
    root_mapper: str = ""     # set when LUKS is in use

    @property
    def root_device(self) -> str:
        return self.root_mapper or self.root


class DiskManager:
    def __init__(self, runner: Runner, cfg: InstallConfig):
        self.r = runner
        self.cfg = cfg
        self.layout = Layout()

    # ------------------------------------------------------------- helpers --
    def settle(self) -> None:
        self.r.run(["udevadm", "settle"], check=False, quiet=True)
        if not self.r.dry_run:
            time.sleep(1)

    def blkid_uuid(self, device: str) -> str:
        out = self.r.capture(["blkid", "-s", "UUID", "-o", "value", device])
        return out.strip().split("\n")[0] if out.strip() else ""

    def _mounted_under(self, device: str) -> list[str]:
        """Mount points currently backed by this device (so we refuse to eat it)."""
        hits = []
        try:
            with open("/proc/mounts") as fh:
                for line in fh:
                    parts = line.split()
                    if len(parts) >= 2 and parts[0].startswith(device):
                        hits.append(parts[1])
        except OSError:
            pass
        return hits

    def preflight(self) -> None:
        dev = self.cfg.disk.device
        if not dev:
            raise StepError("No target device selected.")
        if not self.r.dry_run and not os.path.exists(dev):
            raise StepError(f"Target device {dev} does not exist.")
        busy = [m for m in self._mounted_under(dev) if m not in ("", "/mnt/gentoo")]
        live = [m for m in busy if m in ("/", "/boot", "/home", "/mnt/livecd")]
        if live:
            raise StepError(
                f"{dev} is in use by the running system ({', '.join(live)}). "
                "Refusing to partition it.")

    # ------------------------------------------------------------ teardown --
    def unmount_target(self, device: str) -> None:
        """Free anything already mounted from the target disk."""
        for mp in sorted(self._mounted_under(device), key=len, reverse=True):
            self.r.run(["umount", "-R", "-l", mp], check=False, quiet=True)
        self.r.run(["swapoff", "-a"], check=False, quiet=True)
        # close any stale device-mapper nodes sitting on the disk
        self.r.run("for m in /dev/mapper/cryptroot /dev/mapper/gentui-root; do "
                   "[ -e \"$m\" ] && cryptsetup close \"$m\" 2>/dev/null; done; true",
                   check=False, quiet=True)

    # ---------------------------------------------------------- partition ---
    def autopartition(self) -> Layout:
        cfg = self.cfg
        dev = cfg.disk.device
        self.preflight()
        self.unmount_target(dev)

        self.r.log(f"Partitioning {dev} (GPT)")
        self.r.run(["wipefs", "-a", dev], check=False)
        self.r.run(["sgdisk", "--zap-all", dev])
        self.settle()

        num = 1
        layout = Layout()
        parts: list[tuple[int, str, str, str]] = []   # (num, size, type, label)

        if cfg.uefi:
            parts.append((num, f"+{cfg.disk.esp_size_mib}M", TYPE_ESP, "EFI"))
            layout.esp = partition_path(dev, num)
            num += 1
        else:
            parts.append((num, "+2M", TYPE_BIOS_BOOT, "BIOSBOOT"))
            layout.bios_boot = partition_path(dev, num)
            num += 1

        if cfg.disk.swap_mode == "partition":
            size = cfg.disk.swap_size_mib or self._auto_swap_mib()
            parts.append((num, f"+{size}M", TYPE_SWAP, "swap"))
            layout.swap = partition_path(dev, num)
            num += 1

        if cfg.disk.separate_home and cfg.disk.home_size_mib:
            parts.append((num, f"+{cfg.disk.home_size_mib}M", TYPE_HOME, "home"))
            layout.home = partition_path(dev, num)
            num += 1

        root_type = TYPE_LUKS if cfg.disk.encrypt else TYPE_ROOT_X8664
        parts.append((num, "0", root_type, "gentoo"))
        layout.root = partition_path(dev, num)

        args = ["sgdisk"]
        for n, size, code, label in parts:
            args += [f"--new={n}:0:{size}", f"--typecode={n}:{code}",
                     f"--change-name={n}:{label}"]
        args.append(dev)
        self.r.run(args)
        self.r.run(["partprobe", dev], check=False)
        self.settle()

        self.layout = layout
        return layout

    def _auto_swap_mib(self) -> int:
        from .detect import total_ram_bytes
        ram_mib = total_ram_bytes() // (1024 * 1024)
        if ram_mib <= 2048:
            return max(2048, ram_mib * 2)
        if ram_mib <= 8192:
            return ram_mib
        return 8192

    # ------------------------------------------------------------- format ---
    def format_all(self) -> None:
        cfg = self.cfg
        lay = self.layout

        if lay.esp:
            self.r.log(f"Formatting ESP {lay.esp} as FAT32")
            self.r.run(["mkfs.vfat", "-F", "32", "-n", "EFI", lay.esp])

        if lay.swap:
            self.r.log(f"Formatting swap {lay.swap}")
            self.r.run(["mkswap", "-L", "swap", lay.swap])
            self.r.run(["swapon", lay.swap], check=False)

        root_dev = lay.root
        if cfg.disk.encrypt:
            root_dev = self._setup_luks(lay.root)
            lay.root_mapper = root_dev

        fs = fs_by_key(cfg.disk.root_fs)
        if fs is None:
            raise StepError(f"Unknown filesystem {cfg.disk.root_fs!r}")
        cmd = [c.format(dev=root_dev, label="gentoo") for c in fs.mkfs]
        self.r.log(f"Formatting root {root_dev} as {fs.name}")
        self.r.run(cmd)

        if lay.home:
            cmd = [c.format(dev=lay.home, label="home") for c in fs.mkfs]
            self.r.run(cmd)

    def _setup_luks(self, part: str) -> str:
        cfg = self.cfg
        self.r.log(f"Setting up LUKS2 on {part}")
        pw = cfg.disk.encrypt_password
        self.r.run(
            ["cryptsetup", "luksFormat", "--type", "luks2",
             "--pbkdf", "argon2id", "--batch-mode", "--key-file", "-", part],
            input_text=pw)
        self.r.run(
            ["cryptsetup", "open", "--key-file", "-", part, "cryptroot"],
            input_text=pw)
        self.settle()
        return "/dev/mapper/cryptroot"

    # -------------------------------------------------------------- mount ---
    def mount_all(self, root: str = "/mnt/gentoo") -> None:
        cfg = self.cfg
        lay = self.layout
        rootdev = lay.root_device

        self.r.makedirs(root, in_root=False)

        if cfg.disk.root_fs == "btrfs" and cfg.disk.btrfs_subvolumes:
            self.r.log("Creating btrfs subvolumes")
            self.r.run(["mount", rootdev, root])
            for sub, _ in BTRFS_SUBVOLS:
                self.r.run(["btrfs", "subvolume", "create", f"{root}/{sub}"])
            self.r.run(["umount", root])
            self.r.run(["mount", "-o", f"{BTRFS_MOUNT_OPTS},subvol=@", rootdev, root])
            for sub, mp in BTRFS_SUBVOLS[1:]:
                target = os.path.join(root, mp.lstrip("/"))
                self.r.makedirs(target, in_root=False)
                self.r.run(["mount", "-o", f"{BTRFS_MOUNT_OPTS},subvol={sub}",
                            rootdev, target])
        else:
            self.r.run(["mount", rootdev, root])

        if lay.home:
            target = os.path.join(root, "home")
            self.r.makedirs(target, in_root=False)
            self.r.run(["mount", lay.home, target])

        if lay.esp:
            target = os.path.join(root, "efi")
            self.r.makedirs(target, in_root=False)
            self.r.run(["mount", lay.esp, target])

    # -------------------------------------------------------------- fstab ---
    def generate_fstab(self) -> str:
        cfg = self.cfg
        lay = self.layout
        lines = [
            "# /etc/fstab generated by gentui",
            "# <fs>\t<mountpoint>\t<type>\t<opts>\t<dump/pass>",
            "",
        ]
        rootdev = lay.root_device
        root_uuid = self.blkid_uuid(rootdev) or "ROOT-UUID"
        fs = cfg.disk.root_fs

        if fs == "btrfs" and cfg.disk.btrfs_subvolumes:
            for sub, mp in BTRFS_SUBVOLS:
                lines.append(
                    f"UUID={root_uuid}\t{mp}\tbtrfs\t{BTRFS_MOUNT_OPTS},subvol={sub}\t0 0")
        else:
            passno = "1"
            lines.append(f"UUID={root_uuid}\t/\t{fs}\tnoatime\t0 {passno}")

        if lay.home:
            home_uuid = self.blkid_uuid(lay.home) or "HOME-UUID"
            lines.append(f"UUID={home_uuid}\t/home\t{fs}\tnoatime\t0 2")

        if lay.esp:
            esp_uuid = self.blkid_uuid(lay.esp) or "ESP-UUID"
            lines.append(
                f"UUID={esp_uuid}\t/efi\tvfat\tdefaults,noatime,"
                f"fmask=0077,dmask=0077\t0 2")

        if lay.swap:
            swap_uuid = self.blkid_uuid(lay.swap) or "SWAP-UUID"
            lines.append(f"UUID={swap_uuid}\tnone\tswap\tsw\t0 0")

        lines.append("")
        return "\n".join(lines)

    def crypttab_and_cmdline(self) -> tuple[str, str]:
        """Return (crypttab contents, extra kernel cmdline) for LUKS setups."""
        if not self.cfg.disk.encrypt:
            return "", ""
        luks_uuid = self.blkid_uuid(self.layout.root) or "LUKS-UUID"
        crypttab = f"cryptroot\tUUID={luks_uuid}\tnone\tluks\n"
        cmdline = f"rd.luks.uuid={luks_uuid} root=/dev/mapper/cryptroot"
        return crypttab, cmdline
