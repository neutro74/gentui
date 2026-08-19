"""The installer wizard: screens, flow and orchestration."""
from __future__ import annotations

import curses
import os
import subprocess
import time

from . import catalog, detect, portage_cfg, tui
from .config import (InstallConfig, UserAccount, validate_hostname,
                     validate_username)
from .install import Installer
from .runner import Runner, StepError
from .tui import (UI, Abort, Item, QuitInstaller, confirm, header_item, message,
                  multiselect, password_input, select, text_input)

PROFILE_DIR = "/etc/gentui/profiles"
COMMON_TIMEZONES = [
    "UTC", "America/New_York", "America/Chicago", "America/Denver",
    "America/Los_Angeles", "America/Sao_Paulo", "Europe/London",
    "Europe/Dublin", "Europe/Paris", "Europe/Berlin", "Europe/Madrid",
    "Europe/Rome", "Europe/Warsaw", "Europe/Moscow", "Africa/Cairo",
    "Africa/Lagos", "Africa/Johannesburg", "Asia/Dubai", "Asia/Kolkata",
    "Asia/Bangkok", "Asia/Shanghai", "Asia/Tokyo", "Asia/Seoul",
    "Australia/Sydney", "Pacific/Auckland",
]
COMMON_LOCALES = [
    "en_US.UTF-8", "en_GB.UTF-8", "de_DE.UTF-8", "fr_FR.UTF-8",
    "es_ES.UTF-8", "it_IT.UTF-8", "pt_BR.UTF-8", "nl_NL.UTF-8",
    "pl_PL.UTF-8", "ru_RU.UTF-8", "ja_JP.UTF-8", "zh_CN.UTF-8",
    "ko_KR.UTF-8", "sv_SE.UTF-8", "tr_TR.UTF-8",
]
COMMON_KEYMAPS = [
    "us", "uk", "de", "fr", "es", "it", "pt-latin1", "br-abnt2",
    "dvorak", "colemak", "ru", "jp106", "se-latin1", "pl", "tr-q",
]


def all_timezones() -> list[str]:
    base = "/usr/share/zoneinfo"
    found: list[str] = []
    if os.path.isdir(base):
        skip = {"posix", "right", "SystemV", "Etc"}
        for root, dirs, files in os.walk(base):
            dirs[:] = [d for d in dirs if d not in skip]
            rel_root = os.path.relpath(root, base)
            if rel_root == ".":
                continue
            for fn in files:
                if fn.endswith((".tab", ".list")) or fn[0].islower():
                    continue
                found.append(os.path.join(rel_root, fn))
    return sorted(set(found)) or COMMON_TIMEZONES


class Wizard:
    def __init__(self, ui: UI, *, dry_run: bool = False):
        self.ui = ui
        self.cfg = InstallConfig()
        self.dry_run = dry_run
        self.hw = detect.detect_all()
        self._apply_hardware_defaults()

    # ------------------------------------------------------- smart defaults --
    def _apply_hardware_defaults(self) -> None:
        cfg, hw = self.cfg, self.hw
        cfg.uefi = hw.uefi
        cfg.bootloader = "grub"
        cfg.gpu_driver = hw.suggested_driver
        cfg.binhost_variant = detect.binhost_variant(hw.cpu)
        cfg.makeopts = hw.cpu.makeopts
        cfg.install_microcode = True
        if hw.disks:
            # prefer the largest non-removable disk
            fixed = [d for d in hw.disks if not d.removable] or hw.disks
            cfg.disk.device = max(fixed, key=lambda d: d.size_bytes).path
        cfg.disk.swap_mode = "zram" if hw.ram_gb >= 8 else "partition"
        cfg.bundles = [b.key for b in catalog.BUNDLES if b.default]

    # ------------------------------------------------------------ helpers --
    def hw_summary(self) -> str:
        hw = self.hw
        gpus = ", ".join(f"{g.vendor}" for g in hw.gpus) or "none detected"
        return (f"CPU: {hw.cpu.model.strip()} ({hw.cpu.threads} threads, "
                f"{hw.cpu.isa_level})\n"
                f"RAM: {hw.ram_gb:.1f} GB    "
                f"Firmware: {'UEFI' if hw.uefi else 'BIOS'}"
                f"{'  (Secure Boot on)' if hw.secure_boot else ''}\n"
                f"GPU: {gpus}\n"
                f"Disks: {len(hw.disks)} found"
                + (f"    Virtualised: {hw.virt}" if hw.virt else ""))

    # ------------------------------------------------------------ screens --
    def screen_welcome(self) -> str:
        items = [
            Item("quick", "Quick install",
                 "Guided, with sensible defaults preselected",
                 badge="recommended"),
            Item("custom", "Custom install",
                 "Full control over every option"),
            Item("profile", "Install from a saved profile",
                 "Reuse a configuration file"),
            Item("network", "Set up networking",
                 "Wi-Fi or wired, needed before installing"),
            Item("shell", "Drop to a shell", "Advanced users"),
            Item("reboot", "Reboot", ""),
        ]
        choice = select(
            self.ui, "Welcome to Gentui",
            items,
            help_text="Gentoo, installed from binary packages in minutes.\n\n"
                      + self.hw_summary(),
            allow_back=False)
        return choice.key

    def screen_disk(self) -> None:
        disks = self.hw.disks
        if not disks:
            message(self.ui, "No disks found",
                    "The installer could not see any suitable disk (2 GB or "
                    "larger). If your storage needs a driver, drop to a shell "
                    "and load it, then restart the installer.",
                    color=tui.C_ERR)
            raise Abort()
        items = []
        for d in disks:
            badge = "removable" if d.removable else ""
            items.append(Item(d.path, d.pretty, "", badge=badge, value=d))
        initial = next((i for i, it in enumerate(items)
                        if it.key == self.cfg.disk.device), 0)
        chosen = select(self.ui, "Which disk should Gentoo be installed on?",
                        items,
                        help_text="Everything on the selected disk will be "
                                  "erased.",
                        initial=initial)
        self.cfg.disk.device = chosen.key

    def screen_disk_advanced(self) -> None:
        cfg = self.cfg
        fs_items = [Item(f.key, f.name, f.desc) for f in catalog.FILESYSTEMS]
        initial = next((i for i, f in enumerate(catalog.FILESYSTEMS)
                        if f.key == cfg.disk.root_fs), 0)
        fs = select(self.ui, "Root filesystem", fs_items, initial=initial,
                    help_text="ext4 is the safe choice. btrfs adds snapshots "
                              "and transparent compression.")
        cfg.disk.root_fs = fs.key

        if fs.key == "btrfs":
            cfg.disk.btrfs_subvolumes = confirm(
                self.ui, "Use btrfs subvolumes?",
                "Creates @, @home, @snapshots and @var_log so you can snapshot "
                "and roll back the system without touching /home.",
                default_yes=True, yes_label="Yes", no_label="No")

        swap_items = [
            Item("zram", "zram (compressed RAM)",
                 "No disk space used, best for most systems"),
            Item("partition", "Swap partition", "Traditional, supports hibernation"),
            Item("none", "No swap", "Only if you have plenty of RAM"),
        ]
        si = next((i for i, it in enumerate(swap_items)
                   if it.key == cfg.disk.swap_mode), 0)
        sw = select(self.ui, "Swap", swap_items, initial=si)
        cfg.disk.swap_mode = sw.key
        if sw.key == "partition":
            default_mib = str(min(8192, max(2048, int(self.hw.ram_gb * 1024))))
            size = text_input(
                self.ui, "Swap size in MiB", default=default_mib,
                help_text="For hibernation this should be at least your RAM size.",
                validate=lambda s: None if s.isdigit() and int(s) >= 256
                else "Enter a number of MiB (256 or more).")
            cfg.disk.swap_size_mib = int(size)

        cfg.disk.encrypt = confirm(
            self.ui, "Encrypt the disk?",
            "Uses LUKS2. You will be asked for the passphrase at every boot.\n"
            "The /efi partition stays unencrypted, which is normal.",
            default_yes=False)
        if cfg.disk.encrypt:
            cfg.disk.encrypt_password = password_input(
                self.ui, "Disk encryption passphrase",
                help_text="If you forget this, the data is gone. There is no "
                          "recovery.", min_len=6)

    def screen_storage_preset(self) -> None:
        """A single, fast storage question with an escape hatch to full control."""
        ram = self.hw.ram_gb
        items = [
            Item("btrfs", "btrfs with snapshots (recommended)",
                 "Subvolumes, zstd compression, zram swap"),
            Item("btrfs-enc", "btrfs, encrypted",
                 "Same, plus LUKS2 full disk encryption"),
            Item("ext4", "ext4, plain and simple",
                 "No snapshots, maximum compatibility"),
            Item("custom", "Choose everything myself",
                 "Filesystem, swap layout, encryption"),
        ]
        chosen = select(self.ui, "How should the disk be set up?", items,
                        help_text=f"This machine has {ram:.1f} GB of RAM, so "
                                  f"swap defaults to zram (compressed RAM).")
        cfg = self.cfg
        if chosen.key == "custom":
            self.screen_disk_advanced()
            return
        cfg.disk.root_fs = "ext4" if chosen.key == "ext4" else "btrfs"
        cfg.disk.btrfs_subvolumes = cfg.disk.root_fs == "btrfs"
        cfg.disk.swap_mode = "zram" if ram >= 4 else "partition"
        cfg.disk.encrypt = chosen.key == "btrfs-enc"
        if cfg.disk.encrypt:
            cfg.disk.encrypt_password = password_input(
                self.ui, "Disk encryption passphrase",
                help_text="Required at every boot. If you forget it the data "
                          "is unrecoverable.", min_len=6)

    def screen_desktop(self) -> None:
        items: list[Item] = [header_item("Desktop environments")]
        for d in catalog.DESKTOPS:
            desc = d.desc
            if d.key != "none":
                desc = f"{d.desc} · ~{d.est_minutes} min"
            items.append(Item(d.key, d.name, desc,
                              badge=d.badge if d.key != "none" else ""))
        n_wm = len(catalog.WINDOW_MANAGERS)
        chosen = select(
            self.ui, "Choose a desktop", items,
            help_text=f"* {n_wm} window managers and Wayland compositors "
                      f"(i3, Sway, Hyprland, dwm, Niri and more) are on the "
                      f"NEXT screen — pick \"No desktop\" here if you only "
                      f"want one of those.\n"
                      "[binary] installs without compiling. [compiles] means "
                      "Portage builds it from source, which takes much longer.")
        self.cfg.desktop = chosen.key

    def screen_wm(self) -> None:
        items = [Item("", "None", "Just the desktop environment, "
                      "or a plain console")]

        def add_group(title: str, members: list) -> None:
            if not members:
                return
            items.append(header_item(title))
            for w in members:
                desc = f"{w.desc} · ~{w.est_minutes} min"
                items.append(Item(w.key, w.name, desc, badge=w.badge))

        wms = catalog.WINDOW_MANAGERS
        add_group("X11 — ready built, install in minutes",
                  [w for w in wms if not w.wayland and w.binary])
        add_group("Wayland — ready built",
                  [w for w in wms if w.wayland and w.binary])
        add_group("Wayland — compiled from source",
                  [w for w in wms if w.wayland and not w.binary
                   and w.repo == "gentoo"])
        add_group("X11 — compiled from source",
                  [w for w in wms if not w.wayland and not w.binary
                   and w.repo == "gentoo"])
        add_group("From extra repositories (overlays)",
                  [w for w in wms if w.repo != "gentoo"])

        initial = next((i for i, it in enumerate(items)
                        if it.key == self.cfg.window_manager), 0)
        chosen = select(
            self.ui, "Window manager or Wayland compositor", items,
            initial=initial,
            help_text="Optional — you can add one alongside a desktop "
                      "environment or run it on its own. Press / to search.")
        self.cfg.window_manager = chosen.key
        wm = catalog.wm_by_key(chosen.key) if chosen.key else None
        if wm and (wm.repo != "gentoo" or wm.est_minutes >= 20):
            body = ""
            if wm.repo != "gentoo":
                info = catalog.OVERLAYS.get(wm.repo, {})
                body += (f"{wm.name} is not in the official Gentoo "
                         f"repository. The installer will enable the "
                         f"'{wm.repo}' overlay.\n\n"
                         f"{info.get('desc', '')}\n\n")
            if wm.note:
                body += wm.note + "\n\n"
            body += (f"Expect roughly {wm.est_minutes} minutes of compiling "
                     f"on top of the rest of the install.")
            if not confirm(self.ui, f"Continue with {wm.name}?", body,
                           default_yes=True, yes_label="Keep it",
                           no_label="Pick another"):
                self.screen_wm()

    def screen_gpu(self) -> None:
        detected = self.hw.suggested_driver
        items = []
        for g in catalog.GPU_DRIVERS:
            desc = g.desc
            if g.key == detected:
                desc = "detected on this machine · " + desc
            items.append(Item(g.key, g.name, desc, badge=g.badge))
        initial = next((i for i, it in enumerate(items)
                        if it.key == self.cfg.gpu_driver), 0)
        found = ", ".join(f"{g.vendor} ({g.description})" for g in self.hw.gpus)
        chosen = select(
            self.ui, "Graphics driver", items, initial=initial,
            help_text=f"Detected: {found or 'nothing'}\n"
                      "The open drivers install as binaries. The NVIDIA "
                      "proprietary driver has to build a kernel module.")
        self.cfg.gpu_driver = chosen.key

    def screen_init(self) -> None:
        items = [Item(k, n, d) for k, n, d in catalog.INIT_SYSTEMS]
        initial = 0 if self.cfg.init_system == "systemd" else 1
        chosen = select(
            self.ui, "Init system", items, initial=initial,
            help_text="Gentoo's binary packages are built with systemd support "
                      "enabled. Choosing OpenRC means some packages get rebuilt "
                      "from source, so the install takes longer.")
        self.cfg.init_system = chosen.key
        if chosen.key == "openrc" and self.cfg.bootloader == "systemd-boot":
            self.cfg.bootloader = "grub"

    def screen_bootloader(self) -> None:
        items = []
        for k, n, d in catalog.BOOTLOADERS:
            enabled = True
            if k == "systemd-boot" and (not self.cfg.uefi
                                        or self.cfg.init_system != "systemd"):
                enabled = False
                d += "  (needs UEFI + systemd)"
            items.append(Item(k, n, d, enabled=enabled))
        initial = next((i for i, it in enumerate(items)
                        if it.key == self.cfg.bootloader and it.enabled), 0)
        chosen = select(self.ui, "Bootloader", items, initial=initial,
                        help_text=f"This machine booted in "
                                  f"{'UEFI' if self.cfg.uefi else 'BIOS'} mode.")
        self.cfg.bootloader = chosen.key

    def screen_identity(self) -> None:
        cfg = self.cfg
        cfg.hostname = text_input(
            self.ui, "Hostname", default=cfg.hostname,
            help_text="The name this machine has on the network.",
            validate=validate_hostname)

        username = text_input(
            self.ui, "Your username",
            help_text="A regular account with sudo access will be created.",
            default=cfg.users[0].name if cfg.users else "",
            validate=validate_username)
        pw = password_input(self.ui, "Password for " + username, min_len=4,
                            help_text="Used to log in and for sudo.")
        cfg.users = [UserAccount(name=username, password=pw)]

        same = confirm(
            self.ui, "Use the same password for root?",
            "Choosing No lets you set a separate root password, or disable "
            "the root login entirely.", default_yes=True)
        if same:
            cfg.root_password = pw
        else:
            if confirm(self.ui, "Set a root password?",
                       "If you decline, the root account is locked and you use "
                       "sudo instead.", default_yes=False):
                cfg.root_password = password_input(
                    self.ui, "Root password", min_len=4)
            else:
                cfg.root_password = ""

    def screen_localisation(self) -> None:
        cfg = self.cfg
        tzs = all_timezones()
        common = [t for t in COMMON_TIMEZONES if t in tzs] or COMMON_TIMEZONES
        items = [header_item("Common")]
        items += [Item(t, t) for t in common]
        items.append(header_item("All time zones"))
        items += [Item(t, t) for t in tzs if t not in common]
        chosen = select(self.ui, "Time zone", items,
                        help_text="Press / to search, for example 'Berlin'.")
        cfg.timezone = chosen.key

        loc_items = [Item(l, l) for l in COMMON_LOCALES]
        li = next((i for i, it in enumerate(loc_items) if it.key == cfg.locale), 0)
        cfg.locale = select(self.ui, "Language / locale", loc_items,
                            initial=li).key
        km_items = [Item(k, k) for k in COMMON_KEYMAPS]
        ki = next((i for i, it in enumerate(km_items) if it.key == cfg.keymap), 0)
        cfg.keymap = select(self.ui, "Console keyboard layout", km_items,
                            initial=ki,
                            help_text="This sets the text console layout; your "
                                      "desktop keeps its own setting.").key
        # apply it right away, so passwords typed next use the same layout
        subprocess.run(["loadkeys", cfg.keymap], check=False,
                       capture_output=True)

    def screen_extras(self) -> None:
        items: list[Item] = []
        for group in catalog.BUNDLE_GROUPS:
            members = [b for b in catalog.BUNDLES if b.group == group]
            if not members:
                continue
            items.append(header_item(group))
            for b in members:
                it = Item(b.key, b.name, b.desc, badge=b.badge)
                it.selected = b.key in self.cfg.bundles
                items.append(it)
        n_on = sum(1 for i in items if i.selected)
        chosen = multiselect(
            self.ui, "Extra software", items,
            help_text=f"Space toggles, Enter confirms. {n_on} preselected. "
                      "Press / to search. [binary] downloads, [compiles] "
                      "builds from source.")
        self.cfg.bundles = [c.key for c in chosen]

        extra = text_input(
            self.ui, "Additional packages (optional)",
            help_text="Space separated Portage atoms, e.g. "
                      "app-editors/emacs media-video/vlc. Leave blank to skip.",
            default=" ".join(self.cfg.extra_packages), allow_empty=True)
        self.cfg.extra_packages = extra.split()

    def screen_session(self) -> None:
        """How the graphical environment should start."""
        cfg = self.cfg
        if not cfg.wants_graphics:
            return
        wm = catalog.wm_by_key(cfg.window_manager) if cfg.window_manager else None
        items = [
            Item("displaymanager", "Start automatically at boot",
                 "A graphical login screen (recommended)"),
            # startx only makes sense for an X11 window manager: desktop
            # environments expect a display manager, and Wayland has no startx.
            Item("startx", "Log in on the console, then run startx",
                 "A .xinitrc is written for you"
                 if (wm and not wm.wayland)
                 else "Only available for an X11 window manager",
                 enabled=bool(wm) and not wm.wayland),
            Item("none", "Do not set anything up",
                 "Configure the session yourself later"),
        ]
        initial = next((i for i, it in enumerate(items)
                        if it.key == cfg.session_start and it.enabled), 0)
        help_text = ("Without this a window manager installs fine but nothing "
                     "starts it, and you land on a text console.")
        if wm and wm.wayland:
            help_text += ("\n\nstartx is X11 only, so it is unavailable for "
                          f"{wm.name}.")
        elif not wm:
            help_text += ("\n\nA desktop environment expects a display "
                          "manager, so startx is not offered here.")
        chosen = select(self.ui, "How should the desktop start?", items,
                        initial=initial, help_text=help_text)
        cfg.session_start = chosen.key

        if chosen.key == "displaymanager" and not (
                catalog.desktop_by_key(cfg.desktop)
                and cfg.desktop != "none"):
            blurbs = {"sddm": "Qt based, works with X11 and Wayland",
                      "lightdm": "GTK based, lighter"}
            dm_items = [
                Item(key, name, blurbs.get(key, ""),
                     badge="binary" if prebuilt else "compiles")
                for key, name, _pkg, _svc, prebuilt in catalog.DISPLAY_MANAGERS
            ]
            di = next((i for i, it in enumerate(dm_items)
                       if it.key == cfg.display_manager), 0)
            cfg.display_manager = select(
                self.ui, "Which login screen?", dm_items, initial=di).key

    def screen_network_choice(self) -> None:
        items = [
            Item("networkmanager", "NetworkManager",
                 "Handles Wi-Fi and wired, works with every desktop",
                 badge="binary"),
            Item("dhcpcd", "dhcpcd only", "Minimal wired DHCP client",
                 badge="binary"),
            Item("none", "Nothing", "Configure networking yourself later"),
        ]
        initial = next((i for i, it in enumerate(items)
                        if it.key == self.cfg.network_manager), 0)
        self.cfg.network_manager = select(
            self.ui, "Network management", items, initial=initial).key

    # -------------------------------------------------------------- review --
    def screen_review(self) -> bool:
        cfg = self.cfg
        warnings = portage_cfg.binary_hit_warning(cfg)
        while True:
            self.ui.ensure_size()
            top, left, height, width = self.ui.draw_frame(
                "enter install  •  e edit  •  d practice run  •  "
                "s save profile  •  esc back")
            y = top
            est = cfg.estimated_minutes()
            self.ui._addstr(y, left, "Review your choices",
                            tui.cp(tui.C_TITLE) | curses.A_BOLD)
            self.ui._addstr(y, left + 22,
                            f"estimated {est} minutes on a normal connection",
                            tui.cp(tui.C_ACCENT))
            y += 2
            rows = cfg.summary_rows()
            col2 = left + 20
            for label, value in rows:
                if y >= top + height - len(warnings) - 3:
                    break
                self.ui._addstr(y, left, label, tui.cp(tui.C_DIM))
                self.ui._addstr(y, col2, str(value), tui.cp(tui.C_NORMAL))
                y += 1
            if warnings:
                y += 1
                self.ui._addstr(y, left, "Heads up:", tui.cp(tui.C_WARN))
                y += 1
                for w in warnings:
                    for ln in self.ui.wrap("• " + w, width - 2)[:2]:
                        if y < top + height:
                            self.ui._addstr(y, left, ln, tui.cp(tui.C_WARN))
                            y += 1
            self.ui.refresh()
            ch = self.ui.getch()
            if ch in (10, 13):
                return True
            if ch == 27:
                return False
            if ch in (ord("e"), ord("E")):
                self.screen_edit_menu()
            if ch in (ord("s"), ord("S")):
                self.save_profile()
            if ch in (ord("d"), ord("D")):
                self.practice_run()

    def practice_run(self) -> None:
        """Walk the whole install without touching the disk."""
        if not confirm(self.ui, "Practice run?",
                       "Every step runs in simulation and nothing is written "
                       "to disk. Useful for checking a configuration before "
                       "committing to it.", default_yes=True,
                       yes_label="Run it", no_label="Cancel"):
            return
        progress = tui.Progress(self.ui, ["preparing"])
        runner = Runner(dry_run=True, on_output=progress.write,
                        logfile="/tmp/gentui-practice.log")
        try:
            Installer(self.cfg, runner, progress=progress).run_all()
            message(self.ui, "Practice run finished",
                    "Every step completed in simulation. The commands that "
                    "would have run are logged at /tmp/gentui-practice.log.",
                    color=tui.C_OK)
        except StepError as exc:
            message(self.ui, "Practice run stopped", str(exc), color=tui.C_ERR)
        finally:
            runner.close()

    def screen_edit_menu(self) -> None:
        actions = [
            ("disk", "Target disk", self.screen_disk),
            ("storage", "Filesystem, swap and encryption", self.screen_disk_advanced),
            ("desktop", "Desktop environment", self.screen_desktop),
            ("wm", "Window manager / compositor", self.screen_wm),
            ("gpu", "Graphics driver", self.screen_gpu),
            ("init", "Init system", self.screen_init),
            ("boot", "Bootloader", self.screen_bootloader),
            ("identity", "Hostname and accounts", self.screen_identity),
            ("l10n", "Time zone, locale, keyboard", self.screen_localisation),
            ("session", "How the desktop starts", self.screen_session),
            ("net", "Network management", self.screen_network_choice),
            ("extras", "Extra software", self.screen_extras),
            ("binpkg", "Binary packages", self.screen_binpkg),
            ("mirror", "Download mirror", self.screen_mirror),
        ]
        items = [Item(k, n, "") for k, n, _ in actions]
        try:
            chosen = select(self.ui, "What would you like to change?", items)
        except Abort:
            return
        for key, _, fn in actions:
            if key == chosen.key:
                try:
                    fn()
                except Abort:
                    pass
                return

    def screen_mirror(self) -> None:
        """Measure a few mirrors and let the user pick the fastest."""
        if not confirm(self.ui, "Test download mirrors?",
                       "Fetches a few megabytes from each of "
                       f"{len(catalog.MIRRORS)} mirrors and reports the speed. "
                       "Takes about a minute, and can make the rest of the "
                       "install noticeably faster.",
                       default_yes=True, yes_label="Test them",
                       no_label="Use the default"):
            self.cfg.mirror = ""
            return

        results: list[tuple[str, str, float]] = []
        prog = tui.Progress(self.ui, [n for _, n in catalog.MIRRORS])
        for i, (url, name) in enumerate(catalog.MIRRORS):
            prog.start(i)
            prog.set_detail(f"Testing {name}…")
            speed = detect.measure_mirror(url)
            results.append((url, name, speed))
            prog.write(f"{name}: "
                       + (f"{speed:.2f} MB/s" if speed else "unreachable"))
            prog.finish(i, ok=speed > 0)

        results.sort(key=lambda r: r[2], reverse=True)
        items = []
        for url, name, speed in results:
            label = name
            desc = f"{speed:.2f} MB/s" if speed > 0 else "did not respond"
            items.append(Item(url, label, desc,
                              badge="fastest" if (results and url == results[0][0]
                                                  and speed > 0) else "",
                              enabled=speed > 0 or url == catalog.MIRRORS[0][0]))
        chosen = select(self.ui, "Which mirror should be used?", items,
                        help_text="The fastest is preselected. Portage falls "
                                  "back to the others if one is unavailable.")
        self.cfg.mirror = "" if chosen.key == catalog.MIRRORS[0][0] else chosen.key

    def screen_binpkg(self) -> None:
        cfg = self.cfg
        items = [
            Item("on", "Use binary packages (recommended)",
                 f"Downloads prebuilt packages from Gentoo's {cfg.binhost_variant} host"),
            Item("off", "Compile everything from source",
                 "The traditional Gentoo experience. Hours, not minutes."),
        ]
        chosen = select(self.ui, "Binary packages", items,
                        initial=0 if cfg.use_binpkgs else 1,
                        help_text="Your CPU supports "
                                  f"{self.hw.cpu.isa_level}, so the "
                                  f"{cfg.binhost_variant} package set applies.")
        cfg.use_binpkgs = chosen.key == "on"

    # ------------------------------------------------------------ profiles --
    def save_profile(self) -> None:
        try:
            name = text_input(self.ui, "Save profile as",
                              default=f"{self.cfg.hostname}",
                              help_text=f"Saved under {PROFILE_DIR}. Passwords "
                                        "are never written to disk.")
        except Abort:
            return
        os.makedirs(PROFILE_DIR, exist_ok=True)
        path = os.path.join(PROFILE_DIR, f"{name}.json")
        try:
            self.cfg.save(path, redact=True)
            message(self.ui, "Profile saved", f"Written to {path}")
        except OSError as exc:
            message(self.ui, "Could not save profile", str(exc), color=tui.C_ERR)

    def load_profile(self) -> bool:
        paths: list[str] = []
        for d in (PROFILE_DIR, "/mnt/profiles", os.getcwd()):
            if os.path.isdir(d):
                paths += [os.path.join(d, f) for f in sorted(os.listdir(d))
                          if f.endswith(".json")]
        if not paths:
            message(self.ui, "No profiles found",
                    f"Put a .json profile in {PROFILE_DIR} or the current "
                    "directory, then try again.")
            return False
        items = [Item(p, os.path.basename(p), os.path.dirname(p)) for p in paths]
        try:
            chosen = select(self.ui, "Load which profile?", items)
        except Abort:
            return False
        try:
            self.cfg = InstallConfig.load(chosen.key)
        except Exception as exc:  # noqa: BLE001
            message(self.ui, "Could not load profile", str(exc), color=tui.C_ERR)
            return False
        # profiles never store secrets, so collect them now
        message(self.ui, "Profile loaded",
                "Passwords are not stored in profiles, so you will be asked "
                "for them now.")
        self.screen_identity()
        return True

    # -------------------------------------------------------------- flows --
    def flow_quick(self) -> bool:
        """Short but not restrictive: every screen has a sensible default
        already selected, so it is mostly a series of Enter presses."""
        self.screen_disk()
        self.screen_storage_preset()
        self.screen_desktop()
        self.screen_wm()
        self.screen_gpu()
        self.screen_session()
        self.screen_identity()
        self.screen_localisation()
        self.screen_extras()
        return self.screen_review()

    def flow_custom(self) -> bool:
        self.screen_disk()
        self.screen_disk_advanced()
        self.screen_init()
        self.screen_bootloader()
        self.screen_desktop()
        self.screen_wm()
        self.screen_gpu()
        self.screen_session()
        self.screen_network_choice()
        self.screen_mirror()
        self.screen_identity()
        self.screen_localisation()
        self.screen_extras()
        return self.screen_review()

    # ------------------------------------------------------------- install --
    def run_install(self) -> None:
        cfg = self.cfg
        errs = cfg.validate()
        if errs:
            message(self.ui, "Configuration problem", "\n".join("• " + e for e in errs),
                    color=tui.C_ERR)
            return

        disk_desc = cfg.disk.device
        if not confirm(
                self.ui, "Erase and install?",
                f"Everything on {disk_desc} will be destroyed and replaced "
                f"with Gentoo.\n\nThis is the point of no return.",
                danger=True, default_yes=False,
                yes_label="Erase and install", no_label="Cancel"):
            return

        progress = tui.Progress(self.ui, ["preparing"], auto_draw=False)
        runner = Runner(dry_run=self.dry_run, on_output=progress.write)
        installer = Installer(cfg, runner, progress=progress)
        started = time.time()
        resume_from = 0
        try:
            while True:
                outcome = self._run_pipeline(installer, progress, resume_from)
                if outcome is None:
                    break
                action = self._failure_menu(installer, outcome, runner)
                if action == "retry":
                    resume_from = installer.failed_index
                    continue
                if action == "skip":
                    resume_from = installer.failed_index + 1
                    continue
                try:
                    runner.umount_all()
                except Exception:  # noqa: BLE001
                    pass
                return
        finally:
            runner.close()

        mins = int(time.time() - started) // 60
        secs = int(time.time() - started) % 60
        message(
            self.ui, "Gentoo is installed",
            f"Finished in {mins} minutes {secs} seconds.\n\n"
            f"Remove the installation media and reboot.\n"
            f"A copy of the install log is at /var/log/gentui-install.log "
            f"inside the new system.")
        if confirm(self.ui, "Open a shell in the new system first?",
                   "Drops you into the installed system so you can change "
                   "anything before rebooting. Type 'exit' to come back.",
                   default_yes=False):
            import curses as _c
            _c.endwin()
            subprocess.run(["chroot", "/mnt/gentoo", "/bin/bash", "-l"],
                           check=False)
            self.ui.s.clear()
        if confirm(self.ui, "Reboot now?", "", default_yes=True):
            subprocess.run(["reboot"], check=False)

    def _run_pipeline(self, installer, progress, resume_from: int):
        """Run the install on a worker thread while this thread owns the UI.

        Keeping every curses call on one thread is what makes it safe to drop
        into a shell mid-install: the worker just keeps mutating state.
        Returns None on success, or the StepError that stopped it.
        """
        import threading

        box: dict[str, StepError] = {}

        def worker() -> None:
            try:
                installer.run_all(start=resume_from)
            except StepError as exc:
                box["err"] = exc
            except Exception as exc:  # noqa: BLE001
                box["err"] = StepError(str(exc))

        thread = threading.Thread(target=worker, daemon=True)
        thread.start()

        self.ui.s.nodelay(True)
        try:
            while thread.is_alive():
                progress.render_if_dirty()
                ch = self.ui.s.getch()
                if ch in (curses.KEY_F2, 20):        # F2 or Ctrl-T
                    self._shell_during_install(progress)
                elif ch == curses.KEY_RESIZE:
                    try:
                        curses.update_lines_cols()
                    except (curses.error, AttributeError):
                        pass
                    self.ui.s.clear()
                    progress.dirty = True
                else:
                    time.sleep(0.05)
            thread.join(timeout=5)
            progress.render_if_dirty()
        finally:
            self.ui.s.nodelay(False)
        return box.get("err")

    def _shell_during_install(self, progress) -> None:
        """Suspend the interface and hand over the terminal; the install keeps
        running in the background."""
        self.ui.s.nodelay(False)
        curses.endwin()
        print("\n" + "=" * 68)
        print("  The installation is still running in the background.")
        print("  Its log is being written to /tmp/gentui-install.log")
        print("      tail -f /tmp/gentui-install.log")
        print("  The target system is mounted at /mnt/gentoo")
        print("\n  Type 'exit' to return to the installer.")
        print("=" * 68 + "\n")
        try:
            subprocess.run([os.environ.get("SHELL", "/bin/bash")], check=False)
        except OSError:
            pass
        self.ui.s.clear()
        curses.doupdate()
        progress.dirty = True
        progress.render_if_dirty()
        self.ui.s.nodelay(True)

    def _failure_menu(self, installer, exc: StepError, runner: Runner) -> str:
        """Offer a way out that does not throw away a half finished install."""
        name = installer.step_name(installer.failed_index)
        body = str(exc)
        if getattr(exc, "tail", ""):
            body += "\n\nLast output:\n" + exc.tail
        body += f"\n\nFull log: {runner.logfile}"
        message(self.ui, f"Step failed: {name}", body, color=tui.C_ERR)

        items = [
            Item("retry", "Try this step again",
                 "Fix something in a shell first if you need to"),
            Item("shell", "Open a shell, then come back",
                 "The target is still mounted at /mnt/gentoo"),
            Item("skip", "Skip this step and carry on",
                 "Only if you know it is safe to leave out"),
            Item("abort", "Give up and unmount", ""),
        ]
        while True:
            chosen = select(self.ui, "What would you like to do?", items,
                            allow_back=False,
                            help_text="Everything up to this point is done and "
                                      "will not be repeated.")
            if chosen.key == "shell":
                return_to_shell(self.ui)
                continue
            return chosen.key

    # --------------------------------------------------------------- main --
    def main_loop(self) -> None:
        while True:
            try:
                choice = self.screen_welcome()
            except QuitInstaller:
                return
            try:
                if choice == "quick":
                    if self.flow_quick():
                        self.run_install()
                elif choice == "custom":
                    if self.flow_custom():
                        self.run_install()
                elif choice == "profile":
                    if self.load_profile() and self.screen_review():
                        self.run_install()
                elif choice == "network":
                    network_menu(self.ui)
                elif choice == "shell":
                    return_to_shell(self.ui)
                elif choice == "reboot":
                    if confirm(self.ui, "Reboot now?", "", default_yes=False):
                        subprocess.run(["reboot"], check=False)
            except Abort:
                continue


# ------------------------------------------------------------- utilities ---
def return_to_shell(ui: UI) -> None:
    import curses
    curses.endwin()
    print("\nType 'exit' to return to the installer.\n")
    subprocess.run([os.environ.get("SHELL", "/bin/bash")], check=False)
    ui.s.clear()
    curses.doupdate()


def network_menu(ui: UI) -> None:
    """Minimal Wi-Fi / connectivity helper."""
    while True:
        online = detect.has_network()
        nics = detect.detect_nics()
        wifi = [n for n in nics if n.wireless]
        items = [
            Item("test", "Test the connection", ""),
            Item("wifi", "Connect to Wi-Fi",
                 "Uses wpa_supplicant" if wifi else "No wireless adapter found",
                 enabled=bool(wifi)),
            Item("dhcp", "Request DHCP on a wired interface", ""),
        ]
        detail = "Connected" if online else "Not connected"
        try:
            chosen = select(
                ui, "Networking", items,
                help_text=f"Status: {detail}\nInterfaces: " +
                          ", ".join(f"{n.name}{'(wifi)' if n.wireless else ''}"
                                    for n in nics))
        except Abort:
            return
        if chosen.key == "test":
            message(ui, "Connection test",
                    "Reached the Gentoo mirror." if detect.has_network()
                    else "Could not reach distfiles.gentoo.org.",
                    color=tui.C_OK if detect.has_network() else tui.C_ERR)
        elif chosen.key == "wifi":
            _wifi_connect(ui, wifi[0].name if wifi else "")
        elif chosen.key == "dhcp":
            wired = [n for n in nics if not n.wireless]
            if not wired:
                message(ui, "No wired interface found", "")
                continue
            iface = wired[0].name
            subprocess.run(["dhcpcd", iface], check=False, timeout=30)
            message(ui, "DHCP requested", f"Asked for a lease on {iface}.")


def _wifi_connect(ui: UI, iface: str) -> None:
    try:
        ssid = text_input(ui, "Wi-Fi network name (SSID)")
        psk = text_input(ui, "Wi-Fi password", password=True, allow_empty=True)
    except Abort:
        return
    conf = "/tmp/gentui-wpa.conf"
    try:
        out = subprocess.run(["wpa_passphrase", ssid, psk],
                             capture_output=True, text=True, timeout=15)
        with open(conf, "w") as fh:
            fh.write(out.stdout)
        subprocess.run(["killall", "wpa_supplicant"], check=False,
                       capture_output=True)
        subprocess.run(["wpa_supplicant", "-B", "-i", iface, "-c", conf],
                       check=False, timeout=20)
        subprocess.run(["dhcpcd", iface], check=False, timeout=40)
    except (OSError, subprocess.SubprocessError) as exc:
        message(ui, "Wi-Fi setup failed", str(exc), color=tui.C_ERR)
        return
    message(ui, "Wi-Fi",
            "Connected." if detect.has_network() else
            "Could not confirm a connection. Check the password and try again.",
            color=tui.C_OK if detect.has_network() else tui.C_WARN)
