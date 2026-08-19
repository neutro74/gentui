"""Hardware detection.

Everything here reads /sys and /proc directly so it works on the minimal ISO
without extra tooling, and is safe to run on the build host for testing.
"""
from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass, field

SYS_BLOCK = "/sys/block"
PCI_DEVICES = "/sys/bus/pci/devices"

PCI_VENDORS = {
    0x10DE: "NVIDIA",
    0x1002: "AMD/ATI",
    0x1022: "AMD",
    0x8086: "Intel",
    0x1234: "QEMU",
    0x1AF4: "virtio",
    0x15AD: "VMware",
    0x80EE: "VirtualBox",
    0x1B36: "QEMU/Red Hat",
    0x1013: "Cirrus",
}


def _read(path: str, default: str = "") -> str:
    try:
        with open(path) as fh:
            return fh.read().strip()
    except OSError:
        return default


def _read_int(path: str, default: int = 0) -> int:
    raw = _read(path)
    try:
        return int(raw, 0)
    except ValueError:
        return default


# ------------------------------------------------------------------ cpu ----
@dataclass
class Cpu:
    vendor: str = "unknown"
    model: str = "unknown"
    cores: int = 1
    threads: int = 1
    flags: set[str] = field(default_factory=set)
    isa_level: str = "x86-64"          # x86-64 | x86-64-v2 | x86-64-v3 | x86-64-v4
    microcode_pkg: str = ""

    @property
    def makeopts(self) -> str:
        return f"-j{max(1, self.threads)}"


V2_FLAGS = {"sse4_2", "popcnt", "ssse3", "sse4_1", "cx16"}
V3_FLAGS = {"avx", "avx2", "bmi1", "bmi2", "f16c", "fma", "movbe", "xsave"}
V4_FLAGS = {"avx512f", "avx512bw", "avx512cd", "avx512dq", "avx512vl"}


def detect_cpu() -> Cpu:
    cpu = Cpu()
    text = _read("/proc/cpuinfo")
    threads = 0
    physical_ids: set[str] = set()
    cores_per_socket = 0
    for block in text.split("\n\n"):
        if not block.strip():
            continue
        threads += 1
        for line in block.split("\n"):
            if ":" not in line:
                continue
            k, v = (x.strip() for x in line.split(":", 1))
            if k == "vendor_id":
                cpu.vendor = v
            elif k == "model name":
                cpu.model = v
            elif k == "flags" and not cpu.flags:
                cpu.flags = set(v.split())
            elif k == "physical id":
                physical_ids.add(v)
            elif k == "cpu cores":
                try:
                    cores_per_socket = int(v)
                except ValueError:
                    pass
    cpu.threads = max(1, threads)
    sockets = max(1, len(physical_ids))
    cpu.cores = cores_per_socket * sockets if cores_per_socket else cpu.threads

    f = cpu.flags
    if V4_FLAGS <= f:
        cpu.isa_level = "x86-64-v4"
    elif V3_FLAGS <= f:
        cpu.isa_level = "x86-64-v3"
    elif V2_FLAGS <= f:
        cpu.isa_level = "x86-64-v2"
    else:
        cpu.isa_level = "x86-64"

    if "Intel" in cpu.vendor or "GenuineIntel" == cpu.vendor:
        cpu.microcode_pkg = "sys-firmware/intel-microcode"
    elif "AMD" in cpu.vendor or "AuthenticAMD" == cpu.vendor:
        cpu.microcode_pkg = "sys-kernel/linux-firmware"
    return cpu


def binhost_variant(cpu: Cpu) -> str:
    """Gentoo publishes x86-64 and x86-64-v3 binary hosts only."""
    return "x86-64-v3" if cpu.isa_level in ("x86-64-v3", "x86-64-v4") else "x86-64"


# ------------------------------------------------------------------ gpu ----
@dataclass
class Gpu:
    vendor_id: int
    device_id: int
    vendor: str
    slot: str
    driver_key: str
    description: str


def detect_gpus() -> list[Gpu]:
    gpus: list[Gpu] = []
    if not os.path.isdir(PCI_DEVICES):
        return gpus
    for slot in sorted(os.listdir(PCI_DEVICES)):
        base = os.path.join(PCI_DEVICES, slot)
        cls = _read_int(os.path.join(base, "class"))
        # 0x03xxxx == display controller
        if (cls >> 16) != 0x03:
            continue
        vid = _read_int(os.path.join(base, "vendor"))
        did = _read_int(os.path.join(base, "device"))
        vendor = PCI_VENDORS.get(vid, f"0x{vid:04x}")
        if vid == 0x10DE:
            key, desc = "nvidia", "NVIDIA GPU"
        elif vid in (0x1002, 0x1022):
            key, desc = "amd", "AMD GPU"
        elif vid == 0x8086:
            key, desc = "intel", "Intel graphics"
        elif vid in (0x1234, 0x1AF4, 0x15AD, 0x80EE, 0x1B36, 0x1013):
            key, desc = "vm", "Virtual GPU"
        else:
            key, desc = "vm", "Unknown GPU"
        gpus.append(Gpu(vid, did, vendor, slot, key, desc))
    return gpus


# ----------------------------------------------------------------- disk ----
@dataclass
class Disk:
    name: str
    path: str
    size_bytes: int
    model: str
    rotational: bool
    removable: bool
    transport: str = ""

    @property
    def size_gb(self) -> float:
        return self.size_bytes / (1000 ** 3)

    @property
    def pretty(self) -> str:
        kind = "HDD" if self.rotational else "SSD"
        return f"{self.path}  {self.size_gb:.0f} GB  {kind}  {self.model}".strip()


SKIP_PREFIXES = ("loop", "ram", "sr", "zram", "dm-", "md")


def detect_disks(include_removable: bool = True) -> list[Disk]:
    disks: list[Disk] = []
    if not os.path.isdir(SYS_BLOCK):
        return disks
    for name in sorted(os.listdir(SYS_BLOCK)):
        if name.startswith(SKIP_PREFIXES):
            continue
        base = os.path.join(SYS_BLOCK, name)
        sectors = _read_int(os.path.join(base, "size"))
        if sectors <= 0:
            continue
        size = sectors * 512
        if size < 2 * 1024 ** 3:      # ignore anything under 2 GB
            continue
        removable = _read(os.path.join(base, "removable")) == "1"
        if removable and not include_removable:
            continue
        model = _read(os.path.join(base, "device", "model")) or "unknown"
        rotational = _read(os.path.join(base, "queue", "rotational")) == "1"
        disks.append(Disk(name, f"/dev/{name}", size, model, rotational, removable))
    return disks


# ------------------------------------------------------------- firmware ----
def is_uefi() -> bool:
    return os.path.isdir("/sys/firmware/efi")


def efi_bitness() -> int:
    raw = _read("/sys/firmware/efi/fw_platform_size", "64")
    try:
        return int(raw)
    except ValueError:
        return 64


def secure_boot_enabled() -> bool:
    try:
        for fn in os.listdir("/sys/firmware/efi/efivars"):
            if fn.startswith("SecureBoot-"):
                with open(f"/sys/firmware/efi/efivars/{fn}", "rb") as fh:
                    data = fh.read()
                return len(data) >= 5 and data[4] == 1
    except OSError:
        pass
    return False


# -------------------------------------------------------------- memory -----
def total_ram_bytes() -> int:
    for line in _read("/proc/meminfo").split("\n"):
        if line.startswith("MemTotal:"):
            parts = line.split()
            if len(parts) >= 2:
                return int(parts[1]) * 1024
    return 0


# --------------------------------------------------------------- virt ------
def detect_virt() -> str:
    """Return a hypervisor name or '' for bare metal."""
    try:
        out = subprocess.run(["systemd-detect-virt"], capture_output=True,
                             text=True, timeout=5)
        val = out.stdout.strip()
        if out.returncode == 0 and val and val != "none":
            return val
    except (OSError, subprocess.SubprocessError):
        pass
    vendor = _read("/sys/class/dmi/id/sys_vendor").lower()
    product = _read("/sys/class/dmi/id/product_name").lower()
    for needle, name in (("qemu", "qemu"), ("kvm", "kvm"), ("vmware", "vmware"),
                         ("virtualbox", "oracle"), ("innotek", "oracle"),
                         ("microsoft corporation", "microsoft"), ("xen", "xen")):
        if needle in vendor or needle in product:
            return name
    if "hypervisor" in _read("/proc/cpuinfo"):
        return "unknown"
    return ""


# ------------------------------------------------------------ network ------
@dataclass
class Nic:
    name: str
    wireless: bool
    mac: str
    up: bool


def detect_nics() -> list[Nic]:
    nics: list[Nic] = []
    base = "/sys/class/net"
    if not os.path.isdir(base):
        return nics
    for name in sorted(os.listdir(base)):
        if name == "lo":
            continue
        wireless = os.path.isdir(os.path.join(base, name, "wireless")) or \
            os.path.exists(os.path.join(base, name, "phy80211"))
        mac = _read(os.path.join(base, name, "address"))
        up = _read(os.path.join(base, name, "operstate")) == "up"
        nics.append(Nic(name, wireless, mac, up))
    return nics


def has_network() -> bool:
    """Cheap connectivity probe against the Gentoo mirror."""
    try:
        r = subprocess.run(
            ["curl", "-sS", "--max-time", "8", "-o", "/dev/null",
             "-w", "%{http_code}", "https://distfiles.gentoo.org/releases/"],
            capture_output=True, text=True, timeout=15)
        return r.stdout.strip().startswith(("2", "3"))
    except (OSError, subprocess.SubprocessError):
        return False


# ------------------------------------------------------------- summary -----
@dataclass
class Hardware:
    cpu: Cpu
    gpus: list[Gpu]
    disks: list[Disk]
    nics: list[Nic]
    uefi: bool
    secure_boot: bool
    ram_bytes: int
    virt: str

    @property
    def suggested_driver(self) -> str:
        if self.virt:
            # A VM with a passed-through discrete GPU still wants the real driver.
            for g in self.gpus:
                if g.driver_key in ("nvidia", "amd", "intel"):
                    return g.driver_key
            return "vm"
        for pref in ("nvidia", "amd", "intel"):
            for g in self.gpus:
                if g.driver_key == pref:
                    return pref
        return "vm"

    @property
    def ram_gb(self) -> float:
        return self.ram_bytes / (1024 ** 3)


def detect_all() -> Hardware:
    return Hardware(
        cpu=detect_cpu(),
        gpus=detect_gpus(),
        disks=detect_disks(),
        nics=detect_nics(),
        uefi=is_uefi(),
        secure_boot=secure_boot_enabled(),
        ram_bytes=total_ram_bytes(),
        virt=detect_virt(),
    )


# ------------------------------------------------------------- mirrors -----
def measure_mirror(base: str, timeout: int = 10) -> float:
    """Return throughput in MB/s for a mirror, or 0.0 if it is unusable.

    A few megabytes of a real stage3 are fetched, because the small index
    files are far too short to say anything about bandwidth.
    """
    index = f"{base}/releases/amd64/autobuilds/latest-stage3-amd64-systemd.txt"
    try:
        r = subprocess.run(["curl", "-sS", "--max-time", "8", index],
                           capture_output=True, text=True, timeout=12)
    except (OSError, subprocess.SubprocessError):
        return 0.0
    rel = ""
    for line in r.stdout.split("\n"):
        line = line.strip()
        if line and not line.startswith("#") and line.endswith(
                tuple([".tar.xz " + p for p in ("",)])) is False:
            parts = line.split()
            if parts and parts[0].endswith(".tar.xz"):
                rel = parts[0]
                break
    if not rel:
        return 0.0
    url = f"{base}/releases/amd64/autobuilds/{rel}"
    try:
        r = subprocess.run(
            ["curl", "-sS", "--max-time", str(timeout), "-o", "/dev/null",
             "-w", "%{speed_download} %{http_code}", "-r", "0-4000000", url],
            capture_output=True, text=True, timeout=timeout + 5)
    except (OSError, subprocess.SubprocessError):
        return 0.0
    parts = r.stdout.split()
    if len(parts) != 2 or not parts[1].startswith(("2", "3")):
        return 0.0
    try:
        return float(parts[0]) / (1024 * 1024)
    except ValueError:
        return 0.0
