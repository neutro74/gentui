"""The installation pipeline."""
from __future__ import annotations

import os
import re
import shutil
import time
import urllib.request
from dataclasses import dataclass
from typing import Callable

from . import catalog, portage_cfg
from .config import STAGE3_BASE, InstallConfig
from .disk import DiskManager
from .runner import Runner, StepError

ROOT = "/mnt/gentoo"


@dataclass
class Step:
    name: str
    fn: Callable[[], None]
    optional: bool = False


class Installer:
    def __init__(self, cfg: InstallConfig, runner: Runner,
                 progress=None, root: str = ROOT):
        self.cfg = cfg
        self.r = runner
        self.root = root
        self.progress = progress
        self.disk = DiskManager(runner, cfg)
        self._stage3_path = ""
        self.started = time.time()
        self.failed_index = -1
        self._steps_cache: list[Step] | None = None

    # ----------------------------------------------------------- plumbing --
    def detail(self, text: str, pct: float | None = None) -> None:
        if self.progress:
            self.progress.set_detail(text, pct)
        self.r.log(f"** {text}")

    def steps(self) -> list[Step]:
        s = [
            Step("Check network and mirrors", self.step_network),
            Step("Partition the disk", self.step_partition),
            Step("Create filesystems", self.step_format),
            Step("Mount target", self.step_mount),
            Step("Download stage3 tarball", self.step_fetch_stage3),
            Step("Unpack stage3", self.step_unpack_stage3),
            Step("Configure Portage for binary packages", self.step_portage_config),
            Step("Enter chroot and sync repository", self.step_sync),
            Step("Select system profile", self.step_profile),
            Step("Enable extra repositories", self.step_overlays),
            Step("Set locale, timezone and keymap", self.step_locale),
            Step("Write fstab and hostname", self.step_fstab),
            Step("Install kernel and firmware", self.step_kernel),
            Step("Install core system packages", self.step_core_packages),
            Step("Install bootloader", self.step_bootloader),
            Step("Create user accounts", self.step_users),
        ]
        if self.cfg.desktop != "none" or self.cfg.window_manager:
            s.append(Step("Install desktop environment", self.step_desktop))
        if self.cfg.wants_graphics:
            s.append(Step("Set up the graphical session", self.step_session))
        if self.cfg.gpu_driver:
            s.append(Step("Install graphics drivers", self.step_gpu))
        if self.cfg.bundles or self.cfg.extra_packages:
            s.append(Step("Install extra software", self.step_extras))
        s += [
            Step("Enable services", self.step_services),
            Step("Finish up", self.step_finalize),
        ]
        return s

    def run_all(self, start: int = 0) -> None:
        """Run the pipeline from `start`. On failure `failed_index` says where
        it stopped, so the caller can retry or skip that one step rather than
        throwing away everything that already succeeded."""
        steps = self._steps_cache or self.steps()
        self._steps_cache = steps
        if self.progress and start == 0:
            self.progress.steps = [s.name for s in steps]
            self.progress.state = ["pending"] * len(steps)
        for i in range(start, len(steps)):
            step = steps[i]
            self.failed_index = i
            if self.progress:
                self.progress.start(i)
            self.r.log(f"===== {step.name} =====")
            try:
                step.fn()
            except StepError:
                if self.progress:
                    self.progress.finish(i, ok=False)
                raise
            except Exception as exc:  # noqa: BLE001
                if self.progress:
                    self.progress.finish(i, ok=False)
                raise StepError(f"{step.name}: {exc}") from exc
            if self.progress:
                self.progress.finish(i, ok=True)
        self.failed_index = -1

    def step_name(self, index: int) -> str:
        steps = self._steps_cache or self.steps()
        return steps[index].name if 0 <= index < len(steps) else "?"

    # -------------------------------------------------------------- steps --
    def step_network(self) -> None:
        from .detect import has_network
        if self.r.dry_run:
            return
        self.detail("Checking connectivity to distfiles.gentoo.org")
        if not has_network():
            raise StepError(
                "No network connection. Connect first (the installer's "
                "Network menu can set up Wi-Fi), then try again.")

    def _check_disk_size(self) -> None:
        """Refuse obviously-too-small targets before anything is destroyed."""
        from .detect import detect_disks
        disk = next((d for d in detect_disks()
                     if d.path == self.cfg.disk.device), None)
        if disk is None:
            return
        needed = 12.0
        if self.cfg.desktop not in ("none", ""):
            needed = 25.0
        if self.cfg.window_manager:
            needed = max(needed, 20.0)
        if disk.size_gb < needed:
            raise StepError(
                f"{disk.path} is only {disk.size_gb:.0f} GB. This "
                f"configuration needs roughly {needed:.0f} GB. Choose a "
                f"bigger disk or a lighter desktop.")

    def step_partition(self) -> None:
        self._check_disk_size()
        if not self.cfg.disk.wipe:
            self.detail("Using existing partitions")
            return
        self.detail(f"Partitioning {self.cfg.disk.device}")
        self.disk.autopartition()

    def step_format(self) -> None:
        self.detail("Creating filesystems")
        self.disk.format_all()

    def step_mount(self) -> None:
        self.detail(f"Mounting target at {self.root}")
        self.disk.mount_all(self.root)

    # --- stage3
    def _latest_stage3(self) -> tuple[str, int]:
        flavor = self.cfg.stage3_flavor or f"amd64-{self.cfg.stage3_variant}"
        url = f"{STAGE3_BASE}/latest-stage3-{flavor}.txt"
        self.detail(f"Looking up latest stage3 ({flavor})")
        # Read-only lookup: performed even in dry-run so the plan is realistic.
        self.r.log(f"$ fetch {url}")
        try:
            with urllib.request.urlopen(url, timeout=30) as resp:
                out = resp.read().decode("utf-8", "replace")
        except Exception as exc:  # noqa: BLE001
            raise StepError(
                f"Could not fetch the stage3 index from {url}: {exc}") from exc
        for line in out.split("\n"):
            line = line.strip()
            if line.startswith("#") or not line:
                continue
            parts = line.split()
            if len(parts) >= 2 and parts[0].endswith(".tar.xz"):
                return parts[0], int(parts[1])
        raise StepError("Could not parse the stage3 index.")

    def step_fetch_stage3(self) -> None:
        rel_path, size = self._latest_stage3()
        url = f"{STAGE3_BASE}/{rel_path}"
        dest = os.path.join(self.root, "stage3.tar.xz")
        self._stage3_path = dest
        mb = size / (1024 * 1024)
        self.detail(f"Downloading stage3 ({mb:.0f} MB)")
        self.r.run(["curl", "-L", "--fail", "--retry", "3", "--continue-at", "-",
                    "--progress-bar", "-o", dest, url])
        self.detail("Verifying stage3 checksum")
        self._verify_stage3(url, dest)

    def _verify_stage3(self, url: str, dest: str) -> None:
        if self.r.dry_run:
            return
        code, digests = self.r.run(
            ["curl", "-sS", "--max-time", "60", url + ".DIGESTS"],
            quiet=True, check=False)
        if code != 0 or not digests:
            self.r.log("  WARNING: could not fetch DIGESTS, skipping verification")
            return
        want = ""
        lines = digests.split("\n")
        for i, line in enumerate(lines):
            if line.strip().upper().startswith("# SHA512"):
                for nxt in lines[i + 1:]:
                    if nxt.strip() and not nxt.startswith("#"):
                        parts = nxt.split()
                        if len(parts) == 2 and parts[1].endswith(".tar.xz"):
                            want = parts[0]
                            break
                if want:
                    break
        if not want:
            self.r.log("  WARNING: no SHA512 entry found, skipping verification")
            return
        _, out = self.r.run(["sha512sum", dest], quiet=True)
        got = out.split()[0] if out else ""
        if got.lower() != want.lower():
            raise StepError(
                "stage3 checksum mismatch — the download is corrupt. "
                f"expected {want[:16]}…, got {got[:16]}…")
        self.r.log("  stage3 SHA512 verified")

    def step_unpack_stage3(self) -> None:
        self.detail("Unpacking stage3 (this takes a minute)")
        self.r.run(["tar", "xpf", self._stage3_path,
                    "--xattrs-include=*.*", "--numeric-owner",
                    "-C", self.root])
        if not self.r.dry_run and os.path.exists(self._stage3_path):
            os.unlink(self._stage3_path)

    # --- portage
    def step_portage_config(self) -> None:
        cfg = self.cfg
        from .detect import detect_cpu
        cpu = detect_cpu()
        jobs = max(1, min(8, cpu.threads // 2)) or 1
        self.detail("Writing make.conf and binary host configuration")

        self.r.write_file("/etc/portage/make.conf",
                          portage_cfg.make_conf(cfg, jobs=jobs,
                                                load_average=float(cpu.threads)))
        self.r.makedirs("/etc/portage/binrepos.conf")
        if cfg.use_binpkgs:
            self.r.write_file("/etc/portage/binrepos.conf/gentoo.conf",
                              portage_cfg.binrepos_conf(cfg))
        self.r.makedirs("/etc/portage/package.use")
        for name, body in portage_cfg.package_use(cfg).items():
            self.r.write_file(f"/etc/portage/package.use/{name}", body)
        self.r.makedirs("/etc/portage/package.license")
        self.r.write_file("/etc/portage/package.license/gentui",
                          portage_cfg.package_license(cfg))
        self.r.makedirs("/etc/portage/package.accept_keywords")
        self.r.write_file("/etc/portage/package.accept_keywords/gentui",
                          portage_cfg.package_accept_keywords(cfg))

        # DNS for the chroot
        if not self.r.dry_run:
            try:
                shutil.copy2("/etc/resolv.conf",
                             os.path.join(self.root, "etc/resolv.conf"))
            except OSError as exc:
                self.r.log(f"  could not copy resolv.conf: {exc}")
        self.r.mount_pseudo()

    def step_sync(self) -> None:
        cfg = self.cfg
        if cfg.use_binpkgs:
            self.detail("Setting up binary package signature trust")
            code, _ = self.r.chroot("command -v getuto >/dev/null && getuto",
                                    check=False)
            if code != 0:
                self.r.log("  getuto unavailable — relaxing signature requirement")
                self.r.chroot(
                    "sed -i 's/ binpkg-request-signature//' /etc/portage/make.conf",
                    check=False)
        self.detail("Downloading the Portage repository snapshot")
        code, _ = self.r.chroot("emerge-webrsync", check=False)
        if code != 0:
            self.r.log("  webrsync failed, falling back to emerge --sync")
            self.r.chroot("emerge --sync --quiet")
        # mark news as read so it stops warning on every later emerge
        self.r.chroot("eselect news read --quiet >/dev/null 2>&1 || true",
                      check=False)

    def step_profile(self) -> None:
        want = self.cfg.default_profile
        self.detail(f"Selecting profile {want}")
        code, out = self.r.chroot("eselect profile list", quiet=True, check=False)
        target = ""
        if out:
            for line in out.split("\n"):
                m = re.search(r"\[(\d+)\]\s+(\S+)", line)
                if m and m.group(2).rstrip("*").strip() == want:
                    target = m.group(2)
                    break
        if not target:
            self.r.log(f"  profile {want} not found in list; setting by name anyway")
            target = want
        code, _ = self.r.chroot(f"eselect profile set {target}", check=False)
        if code != 0:
            raise StepError(f"Could not select profile {target}")

    def required_overlays(self) -> list[str]:
        """Overlays needed by the chosen desktop / window manager."""
        needed: list[str] = []
        de = catalog.desktop_by_key(self.cfg.desktop)
        wm = catalog.wm_by_key(self.cfg.window_manager) if self.cfg.window_manager else None
        for item in (de, wm):
            repo = getattr(item, "repo", "gentoo") if item else "gentoo"
            if repo and repo != "gentoo" and repo not in needed:
                needed.append(repo)
        return needed

    def step_overlays(self) -> None:
        overlays = self.required_overlays()
        if not overlays:
            self.detail("No extra repositories needed")
            return
        self.detail("Installing eselect-repository")
        self._emerge(["app-eselect/eselect-repository"],
                     label="Installing repository tool", timeout=1800)
        for name in overlays:
            self.detail(f"Enabling the {name} repository")
            code, out = self.r.chroot(f"eselect repository enable {name}",
                                      check=False)
            if code != 0:
                raise StepError(
                    f"Could not enable the '{name}' repository. "
                    f"It is required by your desktop choice.")
            code, _ = self.r.chroot(f"emerge --sync {name}", check=False,
                                    timeout=1800)
            if code != 0:
                raise StepError(f"Could not sync the '{name}' repository.")

    def step_locale(self) -> None:
        cfg = self.cfg
        self.detail("Configuring locale and timezone")
        loc = cfg.locale
        charmap = "UTF-8" if "UTF-8" in loc.upper() else "ISO-8859-1"
        base = loc.split(".")[0]
        self.r.write_file("/etc/locale.gen",
                          f"# generated by gentui\n{base}.UTF-8 {charmap}\nC.UTF-8 UTF-8\n")
        self.r.chroot("locale-gen", check=False)
        self.r.chroot(f"eselect locale set {loc} 2>/dev/null || true", check=False)

        # timezone
        tz = cfg.timezone
        self.r.chroot(f"ln -sf ../usr/share/zoneinfo/{tz} /etc/localtime", check=False)
        if cfg.init_system == "openrc":
            self.r.write_file("/etc/timezone", tz + "\n")

        # console keymap
        if cfg.init_system == "systemd":
            self.r.write_file("/etc/vconsole.conf", f"KEYMAP={cfg.keymap}\n")
            self.r.write_file("/etc/locale.conf", f"LANG={loc}\n")
        else:
            self.r.write_file("/etc/conf.d/keymaps", f'keymap="{cfg.keymap}"\n')
        self.r.chroot("env-update >/dev/null 2>&1 || true", check=False)

    def step_fstab(self) -> None:
        self.detail("Writing /etc/fstab")
        self.r.write_file("/etc/fstab", self.disk.generate_fstab())
        self.r.write_file("/etc/hostname", self.cfg.hostname + "\n")
        self.r.write_file("/etc/hosts",
                          "127.0.0.1\tlocalhost\n"
                          "::1\t\tlocalhost\n"
                          f"127.0.1.1\t{self.cfg.hostname}.localdomain "
                          f"{self.cfg.hostname}\n")
        crypttab, _ = self.disk.crypttab_and_cmdline()
        if crypttab:
            self.r.write_file("/etc/crypttab", crypttab)

    # --- packages
    def _emerge(self, packages: list[str], *, label: str = "",
                check: bool = True, oneshot: bool = False,
                timeout: int | None = None) -> int:
        if not packages:
            return 0
        self.detail(label or f"Installing {' '.join(packages[:3])}…")
        flags = "--oneshot " if oneshot else ""
        # Let Portage resolve USE-flag dependencies itself instead of stopping
        # with "no ebuilds built with USE flags to satisfy ...". Licences are
        # deliberately excluded: those stay an explicit choice.
        auto = ("--autounmask=y --autounmask-use=y --autounmask-write=y "
                "--autounmask-license=n --autounmask-continue ")
        cmd = f"emerge --verbose {auto}{flags}" + " ".join(packages)
        # /etc/portage is config-protected, which would leave the generated
        # changes in ._cfg files instead of applying them.
        code, _ = self.r.chroot(cmd, check=check, timeout=timeout,
                                env={"CONFIG_PROTECT": "-*"})
        return code

    def step_kernel(self) -> None:
        cfg = self.cfg
        pkgs: list[str] = []

        # installkernel decides how the kernel is wired into the bootloader
        ik_use = ["dracut"]
        if cfg.bootloader == "grub":
            ik_use.append("grub")
        elif cfg.bootloader == "systemd-boot":
            ik_use.append("systemd-boot")
        if cfg.init_system == "systemd":
            ik_use.append("systemd")
        self.r.write_file(
            "/etc/portage/package.use/installkernel",
            "sys-kernel/installkernel " + " ".join(ik_use) + "\n")

        _, cmdline_extra = self.disk.crypttab_and_cmdline()
        cmdline = "quiet splash"
        if cmdline_extra:
            cmdline = cmdline_extra + " " + cmdline
        self.r.write_file("/etc/kernel/cmdline", cmdline + "\n")
        if cfg.disk.encrypt:
            self.r.write_file("/etc/dracut.conf.d/gentui.conf",
                              'add_dracutmodules+=" crypt dm rootfs-block "\n'
                              'hostonly="yes"\n')

        pkgs.append("sys-kernel/installkernel")
        if cfg.install_firmware:
            pkgs.append("sys-kernel/linux-firmware")
        if cfg.install_microcode and cfg.cpu_is_intel:
            pkgs.append("sys-firmware/intel-microcode")
        pkgs.append(f"sys-kernel/{cfg.kernel}")

        self._emerge(pkgs, label="Installing kernel, firmware and initramfs",
                     timeout=3600)

    def step_core_packages(self) -> None:
        cfg = self.cfg
        pkgs = ["app-admin/sudo"]
        if cfg.network_manager == "networkmanager":
            pkgs.append("net-misc/networkmanager")
        elif cfg.network_manager == "dhcpcd":
            pkgs.append("net-misc/dhcpcd")
        fs = catalog.fs_by_key(cfg.disk.root_fs)
        if fs:
            pkgs.extend(fs.packages)
        if cfg.disk.encrypt:
            pkgs.append("sys-fs/cryptsetup")
        if cfg.timesync and cfg.init_system == "openrc":
            pkgs.append("net-misc/chrony")
        if cfg.disk.swap_mode == "zram":
            pkgs.append("sys-apps/zram-generator" if cfg.init_system == "systemd"
                        else "sys-block/zram-init")
        self._emerge(pkgs, label="Installing core system packages", timeout=3600)

    def step_bootloader(self) -> None:
        cfg = self.cfg
        if cfg.bootloader == "grub":
            self._emerge(["sys-boot/grub"], label="Installing GRUB", timeout=1800)
            if cfg.uefi:
                self._emerge(["sys-boot/efibootmgr"], check=False)
                self.r.chroot(
                    "grub-install --target=x86_64-efi --efi-directory=/efi "
                    "--bootloader-id=Gentoo --removable")
                self.r.chroot(
                    "grub-install --target=x86_64-efi --efi-directory=/efi "
                    "--bootloader-id=Gentoo", check=False)
            else:
                self.r.chroot(f"grub-install --target=i386-pc {cfg.disk.device}")
            _, cmdline_extra = self.disk.crypttab_and_cmdline()
            if cmdline_extra:
                self.r.append_file(
                    "/etc/default/grub",
                    f'\nGRUB_CMDLINE_LINUX="{cmdline_extra}"\n'
                    'GRUB_ENABLE_CRYPTODISK=y\n')
            self.r.chroot("grub-mkconfig -o /boot/grub/grub.cfg")
        else:
            self.r.chroot("bootctl install", check=False)
            self.r.chroot("installkernel --all 2>/dev/null || true", check=False)

    def step_users(self) -> None:
        cfg = self.cfg
        self.detail("Creating accounts")
        if cfg.root_password:
            self._chpasswd("root", cfg.root_password)
        else:
            self.r.chroot("passwd -l root", check=False)
        for user in cfg.users:
            groups = ",".join(user.groups)
            self.r.chroot(
                f"useradd -m -G {groups} -s {user.shell} {user.name}", check=False)
            if user.password:
                self._chpasswd(user.name, user.password)
        if any(u.sudo for u in cfg.users):
            self.r.write_file("/etc/sudoers.d/10-wheel",
                              "%wheel ALL=(ALL:ALL) ALL\n", mode=0o440)

    def _chpasswd(self, user: str, password: str) -> None:
        """Set a password without it ever appearing in a command line."""
        self.r.log(f"  setting password for {user}")
        if self.r.dry_run:
            return
        import subprocess
        proc = subprocess.Popen(
            ["chroot", self.root, "/usr/sbin/chpasswd"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True)
        out, _ = proc.communicate(f"{user}:{password}\n")
        if proc.returncode != 0:
            raise StepError(f"Failed to set password for {user}: {out}")

    def step_desktop(self) -> None:
        cfg = self.cfg
        pkgs: list[str] = []
        de = catalog.desktop_by_key(cfg.desktop)
        wm = catalog.wm_by_key(cfg.window_manager) if cfg.window_manager else None

        needs_xorg = (de and de.needs_xorg and de.key != "none") or \
                     (wm and not wm.wayland)
        if needs_xorg:
            pkgs.append("x11-base/xorg-server")
        if de and de.key != "none":
            pkgs.extend(de.packages)
        if wm:
            pkgs.extend(wm.packages)
        # A standalone window manager has no display manager of its own, so
        # without this the system boots to a bare console.
        if cfg.session_start == "displaymanager":
            dm_pkg = self._display_manager_package()
            if dm_pkg:
                pkgs.append(dm_pkg)
        if cfg.session_start == "startx":
            pkgs.append("x11-apps/xinit")
        label = "Installing desktop environment"
        if de and not de.binary:
            label += " (compiling — this is the slow part)"
        self._emerge(pkgs, label=label, timeout=14400)

    def _display_manager_package(self) -> str:
        cfg = self.cfg
        de = catalog.desktop_by_key(cfg.desktop)
        if de and de.key != "none" and de.display_manager:
            return de.display_manager
        for key, _name, pkg, _svc, _default in catalog.DISPLAY_MANAGERS:
            if key == cfg.display_manager:
                return pkg
        return "x11-misc/sddm"

    def _display_manager_service(self) -> str:
        cfg = self.cfg
        de = catalog.desktop_by_key(cfg.desktop)
        if de and de.key != "none" and de.dm_service:
            return de.dm_service
        for key, _name, _pkg, svc, _default in catalog.DISPLAY_MANAGERS:
            if key == cfg.display_manager:
                return svc
        return "sddm"

    def step_session(self) -> None:
        """Make the chosen environment actually start.

        Desktop environments ship their own session files; a standalone window
        manager usually does not, so one is written here along with a .xinitrc
        for people who would rather run startx.
        """
        cfg = self.cfg
        wm = catalog.wm_by_key(cfg.window_manager) if cfg.window_manager else None
        if not cfg.wants_graphics:
            return

        if wm:
            self.detail(f"Setting up the {wm.name} session")
            session_path = f"/usr/share/{wm.session_dir}/{wm.key}.desktop"
            # only write one if the package did not provide it
            if not self.r.exists(session_path):
                self.r.write_file(session_path,
                                  "[Desktop Entry]\n"
                                  f"Name={wm.name}\n"
                                  f"Comment={wm.desc}\n"
                                  f"Exec={wm.exec_cmd}\n"
                                  f"Type={'Application' if not wm.wayland else 'Application'}\n"
                                  f"DesktopNames={wm.name}\n")

            # a .xinitrc so `startx` works for every account we created
            if not wm.wayland:
                xinitrc = ("#!/bin/sh\n"
                           "# generated by gentui\n"
                           "[ -f /etc/xprofile ] && . /etc/xprofile\n"
                           "[ -f ~/.xprofile ] && . ~/.xprofile\n"
                           f"exec {wm.exec_cmd}\n")
                for user in cfg.users:
                    path = f"/home/{user.name}/.xinitrc"
                    self.r.write_file(path, xinitrc, mode=0o755)
                    self.r.chroot(f"chown {user.name}:{user.name} {path}",
                                  check=False)
                self.r.write_file("/root/.xinitrc", xinitrc, mode=0o755)

        if cfg.session_start == "displaymanager":
            svc = self._display_manager_service()
            if svc == "sddm":
                # SDDM needs its own account and a sane default session
                self.r.chroot("systemctl enable sddm 2>/dev/null || true",
                              check=False)
            self.r.log(f"  graphical login handled by {svc}")

    def step_gpu(self) -> None:
        drv = catalog.driver_by_key(self.cfg.gpu_driver)
        if not drv or not drv.packages:
            return
        label = f"Installing {drv.name}"
        self._emerge(drv.packages, label=label, timeout=5400)
        if drv.kernel_modules and self.cfg.gpu_driver == "nvidia":
            self.r.write_file(
                "/etc/modules-load.d/nvidia.conf",
                "\n".join(drv.kernel_modules) + "\n")

    def step_extras(self) -> None:
        cfg = self.cfg
        pkgs: list[str] = []
        for key in cfg.bundles:
            b = next((x for x in catalog.BUNDLES if x.key == key), None)
            if b:
                pkgs.extend(b.packages)
        pkgs.extend(cfg.extra_packages)
        self._emerge(pkgs, label="Installing extra software",
                     check=False, timeout=7200)

    def step_services(self) -> None:
        cfg = self.cfg
        self.detail("Enabling services")
        services: list[str] = []
        openrc: list[tuple[str, str]] = []

        if cfg.network_manager == "networkmanager":
            services.append("NetworkManager")
            openrc.append(("NetworkManager", "default"))
        elif cfg.network_manager == "dhcpcd":
            services.append("dhcpcd")
            openrc.append(("dhcpcd", "default"))

        if cfg.wants_graphics and cfg.session_start == "displaymanager":
            services.append(self._display_manager_service())
            openrc.append(("display-manager", "default"))
        if "ssh" in cfg.bundles:
            services.append("sshd")
            openrc.append(("sshd", "default"))
        if cfg.timesync:
            if cfg.init_system == "systemd":
                services.append("systemd-timesyncd")
            else:
                openrc.append(("chronyd", "default"))

        if cfg.init_system == "systemd":
            for svc in services:
                self.r.chroot(f"systemctl enable {svc} 2>/dev/null || true",
                              check=False)
        else:
            for svc, level in openrc:
                self.r.chroot(f"rc-update add {svc} {level} 2>/dev/null || true",
                              check=False)
            if cfg.wants_graphics and cfg.session_start == "displaymanager":
                self.r.write_file(
                    "/etc/conf.d/display-manager",
                    f'DISPLAYMANAGER="{self._display_manager_service()}"\n')
        if cfg.disk.swap_mode == "zram":
            if cfg.init_system == "systemd":
                self.r.write_file("/etc/systemd/zram-generator.conf",
                                  "[zram0]\nzram-size = min(ram / 2, 8192)\n"
                                  "compression-algorithm = zstd\n")
            else:
                self.r.chroot("rc-update add zram-init default 2>/dev/null || true",
                              check=False)

    def step_finalize(self) -> None:
        self.detail("Writing install record and unmounting")
        elapsed = int(time.time() - self.started)
        self.r.write_file("/etc/gentui-install.json",
                          _json_dump(self.cfg.to_dict()))
        self.r.write_file(
            "/etc/gentui-install.txt",
            f"Installed by gentui in {elapsed // 60}m {elapsed % 60}s\n"
            f"Binary host: {self.cfg.binhost_url if self.cfg.use_binpkgs else 'disabled'}\n")
        # copy the install log into the new system
        if not self.r.dry_run:
            try:
                shutil.copy2(self.r.logfile,
                             os.path.join(self.root, "var/log/gentui-install.log"))
            except OSError:
                pass
        self.r.umount_all()
        self.r.run(["umount", "-R", "-l", self.root], check=False, quiet=True)
        if self.cfg.disk.encrypt:
            self.r.run(["cryptsetup", "close", "cryptroot"], check=False, quiet=True)


def _json_dump(obj) -> str:
    import json
    return json.dumps(obj, indent=2) + "\n"
