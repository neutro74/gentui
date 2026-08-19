"""Installation configuration model, validation and profile persistence."""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field

SCHEMA_VERSION = 1

BINHOST_BASE = "https://distfiles.gentoo.org/releases/amd64/binpackages/23.0"
STAGE3_BASE = "https://distfiles.gentoo.org/releases/amd64/autobuilds"


@dataclass
class UserAccount:
    name: str
    password: str = ""
    groups: list[str] = field(default_factory=lambda: [
        "wheel", "audio", "video", "usb", "portage"])
    shell: str = "/bin/bash"
    sudo: bool = True


@dataclass
class DiskPlan:
    device: str = ""
    wipe: bool = True
    scheme: str = "auto"            # auto | manual
    root_fs: str = "btrfs"
    esp_size_mib: int = 1024
    swap_mode: str = "zram"         # zram | partition | none
    swap_size_mib: int = 0          # for partition mode; 0 = auto
    encrypt: bool = False
    encrypt_password: str = ""
    btrfs_subvolumes: bool = True
    separate_home: bool = False
    home_size_mib: int = 0


@dataclass
class InstallConfig:
    # identity
    hostname: str = "gentoo"
    timezone: str = "UTC"
    locale: str = "en_US.UTF-8"
    keymap: str = "us"

    # accounts
    root_password: str = ""
    users: list[UserAccount] = field(default_factory=list)

    # system shape
    init_system: str = "systemd"     # systemd | openrc
    stage3_flavor: str = ""          # resolved at install time
    profile: str = ""                # portage profile override

    # storage
    disk: DiskPlan = field(default_factory=DiskPlan)

    # software
    desktop: str = "none"
    window_manager: str = ""
    gpu_driver: str = "vm"
    bundles: list[str] = field(default_factory=list)
    extra_packages: list[str] = field(default_factory=list)

    # boot / firmware
    bootloader: str = "grub"
    uefi: bool = True
    kernel: str = "gentoo-kernel-bin"   # gentoo-kernel-bin | gentoo-kernel
    install_firmware: bool = True
    install_microcode: bool = True

    # portage / binaries
    use_binpkgs: bool = True
    binhost_variant: str = "x86-64"
    makeopts: str = "-j4"
    accept_license: list[str] = field(default_factory=lambda: ["*"])
    extra_use: list[str] = field(default_factory=list)
    video_cards: str = ""

    # network
    network_manager: str = "networkmanager"   # networkmanager | dhcpcd | none

    # graphical session
    session_start: str = "displaymanager"   # displaymanager | startx | none
    display_manager: str = "sddm"

    # behaviour
    timesync: bool = True
    mirror: str = ""              # empty = Gentoo's default distribution host

    # ------------------------------------------------------------ helpers --
    def to_dict(self, *, redact: bool = True) -> dict:
        d = asdict(self)
        d["schema_version"] = SCHEMA_VERSION
        if redact:
            d["root_password"] = ""
            d["disk"]["encrypt_password"] = ""
            for u in d["users"]:
                u["password"] = ""
        return d

    def save(self, path: str, *, redact: bool = True) -> None:
        with open(path, "w") as fh:
            json.dump(self.to_dict(redact=redact), fh, indent=2)
            fh.write("\n")

    @classmethod
    def load(cls, path: str) -> "InstallConfig":
        with open(path) as fh:
            raw = json.load(fh)
        return cls.from_dict(raw)

    @classmethod
    def from_dict(cls, raw: dict) -> "InstallConfig":
        raw = dict(raw)
        raw.pop("schema_version", None)
        disk = DiskPlan(**raw.pop("disk", {}))
        users = [UserAccount(**u) for u in raw.pop("users", [])]
        known = {f for f in cls.__dataclass_fields__}
        clean = {k: v for k, v in raw.items() if k in known}
        cfg = cls(**clean)
        cfg.disk = disk
        cfg.users = users
        return cfg

    # ---------------------------------------------------------- validation --
    def validate(self) -> list[str]:
        errs: list[str] = []
        if not HOSTNAME_RE.match(self.hostname):
            errs.append("Hostname must be alphanumeric with optional dashes.")
        if not self.disk.device:
            errs.append("No target disk selected.")
        if not self.root_password and not any(u.sudo for u in self.users):
            errs.append("Set a root password or create a user with sudo access.")
        for u in self.users:
            if not USERNAME_RE.match(u.name):
                errs.append(f"Invalid username: {u.name!r}")
            if not u.password:
                errs.append(f"User {u.name} has no password.")
        if self.disk.encrypt and not self.disk.encrypt_password:
            errs.append("Disk encryption is on but no passphrase was set.")
        if self.bootloader == "systemd-boot" and not self.uefi:
            errs.append("systemd-boot requires UEFI; use GRUB for BIOS boot.")
        if self.bootloader == "systemd-boot" and self.init_system != "systemd":
            errs.append("systemd-boot requires the systemd init system.")
        return errs

    # ------------------------------------------------------------ derived --
    @property
    def binhost_url(self) -> str:
        return f"{BINHOST_BASE}/{self.binhost_variant}"

    @property
    def cpu_is_intel(self) -> bool:
        """Intel needs the separate microcode package; AMD ships it in linux-firmware."""
        from .detect import detect_cpu
        return "Intel" in detect_cpu().vendor or detect_cpu().vendor == "GenuineIntel"

    @property
    def stage3_variant(self) -> str:
        """Autobuild identifier for the chosen init system.

        Graphical installs start from the desktop stage3, which is built with
        the same desktop USE defaults as the binary host, so far fewer packages
        have to be rebuilt to satisfy USE dependencies.
        """
        init = "systemd" if self.init_system == "systemd" else "openrc"
        return f"desktop-{init}" if self.wants_graphics else init

    @property
    def wants_graphics(self) -> bool:
        return bool(self.window_manager) or self.desktop not in ("", "none")

    @property
    def default_profile(self) -> str:
        """Match the binhost's build profile to maximise binary package reuse.

        Measured against the official 23.0 binary package index, the binhost is
        built with desktop USE defaults (X on 90% of packages that offer it,
        gtk 88%, opengl 87%, policykit 92%, egl 100%). Installing a graphical
        system on the plain profile therefore mismatches nearly every binary
        package and fails on USE dependencies such as libglvnd[X].
        """
        if self.profile:
            return self.profile
        base = "default/linux/amd64/23.0"
        if self.wants_graphics:
            base += "/desktop"
        return f"{base}/systemd" if self.init_system == "systemd" else base

    def estimated_minutes(self) -> int:
        """Rough wall-clock estimate, used on the review screen."""
        from . import catalog
        total = 7          # stage3 download + unpack + base configuration
        de = catalog.desktop_by_key(self.desktop)
        if de:
            total += de.est_minutes
        if self.window_manager:
            wm = catalog.wm_by_key(self.window_manager)
            if wm:
                total += wm.est_minutes
        if self.gpu_driver == "nvidia":
            total += 3
        if not self.use_binpkgs:
            total *= 12
        elif self.init_system == "openrc":
            total += 10    # rebuilds caused by the systemd USE mismatch
        total += 2 * len(self.bundles)
        return total

    def summary_rows(self) -> list[tuple[str, str]]:
        from . import catalog
        de = catalog.desktop_by_key(self.desktop)
        wm = catalog.wm_by_key(self.window_manager) if self.window_manager else None
        drv = catalog.driver_by_key(self.gpu_driver)
        gui = de.name if de and de.key != "none" else "none"
        if wm:
            gui = f"{gui} + {wm.name}" if gui != "none" else wm.name
        swap = {"zram": "zram (compressed RAM)", "partition": "swap partition",
                "none": "none"}[self.disk.swap_mode]
        session = {"displaymanager": f"{self.display_manager} at boot",
                   "startx": "log in on the console, then startx",
                   "none": "none"}.get(self.session_start, self.session_start)
        rows = [
            ("Target disk", self.disk.device or "(none)"),
            ("Partitioning", "erase and auto-partition"
             if self.disk.wipe else "manual"),
            ("Root filesystem", self.disk.root_fs +
             (" + subvolumes" if self.disk.root_fs == "btrfs"
              and self.disk.btrfs_subvolumes else "")),
            ("Encryption", "LUKS2" if self.disk.encrypt else "off"),
            ("Swap", swap),
            ("Firmware", "UEFI" if self.uefi else "BIOS/legacy"),
            ("Bootloader", self.bootloader),
            ("Init system", self.init_system),
            ("Kernel", self.kernel),
            ("Desktop", gui),
            ("Graphics driver", drv.name if drv else self.gpu_driver),
            ("Binary packages", f"yes ({self.binhost_variant})"
             if self.use_binpkgs else "no (build from source)"),
            ("Hostname", self.hostname),
            ("Timezone", self.timezone),
            ("Locale", self.locale),
            ("Keymap", self.keymap),
            ("Users", ", ".join(u.name for u in self.users) or "(root only)"),
            ("Network", self.network_manager),
        ]
        if self.wants_graphics:
            rows.append(("Graphical login", session))
        if self.bundles:
            rows.append(("Extras", ", ".join(self.bundles)))
        if self.extra_packages:
            rows.append(("Extra packages", " ".join(self.extra_packages)))
        return rows


HOSTNAME_RE = re.compile(r"^[a-zA-Z0-9]([a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?$")
USERNAME_RE = re.compile(r"^[a-z_][a-z0-9_-]{0,31}$")


def validate_hostname(s: str) -> str | None:
    return None if HOSTNAME_RE.match(s) else \
        "Letters, digits and dashes only; must not start or end with a dash."


def validate_username(s: str) -> str | None:
    if not USERNAME_RE.match(s):
        return "Lowercase letters, digits, dash and underscore; must start with a letter."
    if s in ("root", "bin", "daemon", "adm", "nobody", "portage"):
        return f"{s!r} is a reserved system account."
    return None
