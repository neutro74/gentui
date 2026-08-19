"""Catalog of desktops, window managers, drivers and package bundles.

`binary=True` means the package set is available from Gentoo's official
binary host (verified against the 23.0/x86-64 Packages index), so it installs
without compiling. `binary=False` means portage will build it from source and
the TUI warns the user about the time cost.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Desktop:
    key: str
    name: str
    desc: str
    packages: list[str]
    display_manager: str = ""          # package providing the DM
    dm_service: str = ""               # service name to enable
    use_flags: list[str] = field(default_factory=list)   # global USE additions
    package_use: dict[str, str] = field(default_factory=dict)
    binary: bool = True
    est_minutes: int = 6
    wayland: bool = False
    needs_xorg: bool = True
    repo: str = "gentoo"

    @property
    def badge(self) -> str:
        if self.repo != "gentoo":
            return self.repo
        return "binary" if self.binary else "compiles"


DESKTOPS: list[Desktop] = [
    Desktop(
        key="none",
        name="No desktop (console only)",
        desc="Minimal text-mode system",
        packages=[],
        binary=True,
        est_minutes=0,
        needs_xorg=False,
    ),
    Desktop(
        key="kde",
        name="KDE Plasma",
        desc="Full featured, Wayland ready",
        packages=["kde-plasma/plasma-meta", "kde-apps/konsole", "kde-apps/dolphin"],
        display_manager="x11-misc/sddm",
        dm_service="sddm",
        use_flags=["plasma", "qt6", "wayland", "X"],
        binary=True,
        est_minutes=9,
        wayland=True,
    ),
    Desktop(
        key="gnome",
        name="GNOME",
        desc="Modern, Wayland by default",
        packages=["gnome-base/gnome"],
        display_manager="gnome-base/gdm",
        dm_service="gdm",
        use_flags=["gnome", "gtk", "wayland", "X", "introspection"],
        binary=True,
        est_minutes=11,
        wayland=True,
    ),
    Desktop(
        key="gnome-light",
        name="GNOME (minimal)",
        desc="Core GNOME shell without the app suite",
        packages=["gnome-base/gnome-light"],
        display_manager="gnome-base/gdm",
        dm_service="gdm",
        use_flags=["gnome", "gtk", "wayland", "X", "introspection"],
        binary=True,
        est_minutes=8,
        wayland=True,
    ),
    Desktop(
        key="xfce",
        name="Xfce",
        desc="Lightweight and fast",
        packages=["xfce-base/xfce4-meta", "xfce-extra/xfce4-notifyd",
                  "x11-terms/xterm"],
        display_manager="x11-misc/sddm",
        dm_service="sddm",
        use_flags=["gtk", "X"],
        binary=True,
        est_minutes=6,
    ),
    Desktop(
        key="lxqt",
        name="LXQt",
        desc="Very light Qt desktop",
        packages=["lxqt-base/lxqt-meta", "x11-terms/xterm"],
        display_manager="x11-misc/sddm",
        dm_service="sddm",
        use_flags=["qt6", "X"],
        binary=True,
        est_minutes=6,
    ),
    Desktop(
        key="cinnamon",
        name="Cinnamon",
        desc="Traditional layout, GTK based",
        packages=["gnome-extra/cinnamon", "x11-terms/xterm"],
        display_manager="x11-misc/sddm",
        dm_service="sddm",
        binary=False,
        est_minutes=22,
    ),
    Desktop(
        key="lxde",
        name="LXDE",
        desc="Very light GTK desktop",
        packages=["lxde-base/lxde-meta", "x11-terms/xterm"],
        display_manager="x11-misc/sddm",
        dm_service="sddm",
        binary=False,
        est_minutes=14,
    ),
    Desktop(
        key="mate",
        name="MATE",
        desc="Traditional GNOME 2 style desktop",
        packages=["mate-base/mate", "x11-terms/xterm"],
        display_manager="x11-misc/sddm",
        dm_service="sddm",
        use_flags=["gtk", "X"],
        binary=True,
        est_minutes=7,
    ),
]


@dataclass
class WindowManager:
    key: str
    name: str
    desc: str
    packages: list[str]
    binary: bool = True
    wayland: bool = False
    est_minutes: int = 3
    use_flags: list[str] = field(default_factory=list)
    repo: str = "gentoo"
    note: str = ""
    exec_cmd: str = ""          # what a session file / .xinitrc should exec

    @property
    def badge(self) -> str:
        if self.repo != "gentoo":
            return self.repo
        return "binary" if self.binary else "compiles"

    @property
    def session_dir(self) -> str:
        return "wayland-sessions" if self.wayland else "xsessions"


WINDOW_MANAGERS: list[WindowManager] = [
    # ---- X11, available prebuilt from Gentoo's binary host ----
    WindowManager("i3", "i3", "Tiling, X11, rock solid",
                  ["x11-wm/i3", "x11-misc/dmenu", "x11-terms/xterm"],
                  binary=True, est_minutes=3),
    WindowManager("bspwm", "bspwm", "Tiling, scripted through bspc",
                  ["x11-wm/bspwm", "x11-misc/dmenu", "x11-terms/xterm"],
                  binary=True, est_minutes=3),
    WindowManager("awesome", "awesome", "Tiling, configured in Lua",
                  ["x11-wm/awesome", "x11-terms/xterm"],
                  binary=True, est_minutes=3),
    WindowManager("dwm", "dwm", "Suckless minimal tiling",
                  ["x11-wm/dwm", "x11-misc/dmenu", "x11-terms/xterm"],
                  binary=True, est_minutes=2),
    WindowManager("spectrwm", "spectrwm", "Tiling, small and dwm-like",
                  ["x11-wm/spectrwm", "x11-terms/xterm"],
                  binary=True, est_minutes=3),
    WindowManager("fluxbox", "Fluxbox", "Light stacking WM",
                  ["x11-wm/fluxbox", "x11-terms/xterm"],
                  binary=True, est_minutes=3),
    WindowManager("icewm", "IceWM", "Light, classic desktop feel",
                  ["x11-wm/icewm", "x11-terms/xterm"],
                  binary=True, est_minutes=3),
    WindowManager("jwm", "JWM", "Very small stacking WM",
                  ["x11-wm/jwm", "x11-terms/xterm"],
                  binary=True, est_minutes=2),
    WindowManager("enlightenment", "Enlightenment", "Compositing WM and desktop",
                  ["x11-wm/enlightenment", "x11-terms/xterm"],
                  binary=True, est_minutes=6),

    # ---- X11, in the main repo but built from source ----
    WindowManager("herbstluftwm", "herbstluftwm", "Manual tiling, controlled by herbstclient",
                  ["x11-wm/herbstluftwm", "x11-misc/dmenu", "x11-terms/xterm"],
                  binary=False, est_minutes=5),
    WindowManager("openbox", "Openbox", "Light stacking WM",
                  ["x11-wm/openbox", "x11-terms/xterm"],
                  binary=False, est_minutes=6),
    WindowManager("qtile", "Qtile", "Tiling, configured in Python",
                  ["x11-wm/qtile", "x11-terms/xterm"],
                  binary=False, est_minutes=8),
    WindowManager("pekwm", "pekwm", "Light stacking WM with grouping",
                  ["x11-wm/pekwm", "x11-terms/xterm"],
                  binary=False, est_minutes=5),
    WindowManager("cwm", "cwm", "Minimal OpenBSD-style WM",
                  ["x11-wm/cwm", "x11-terms/xterm"],
                  binary=False, est_minutes=3),
    WindowManager("ratpoison", "ratpoison", "Keyboard-only, no mouse",
                  ["x11-wm/ratpoison", "x11-terms/xterm"],
                  binary=False, est_minutes=3),
    WindowManager("notion", "Notion", "Tiling, tabbed frames",
                  ["x11-wm/notion", "x11-terms/xterm"],
                  binary=False, est_minutes=5),
    WindowManager("windowmaker", "Window Maker", "NeXTSTEP style desktop",
                  ["x11-wm/windowmaker", "x11-terms/xterm"],
                  binary=False, est_minutes=6),
    WindowManager("evilwm", "evilwm", "Extremely small, keyboard driven",
                  ["x11-wm/evilwm", "x11-terms/xterm"],
                  binary=False, est_minutes=2),
    WindowManager("twm", "twm", "The classic X11 window manager",
                  ["x11-wm/twm", "x11-terms/xterm"],
                  binary=False, est_minutes=2),
    WindowManager("xmonad", "xmonad", "Tiling, configured in Haskell",
                  ["x11-wm/xmonad", "x11-wm/xmonad-contrib", "x11-terms/xterm"],
                  binary=False, est_minutes=45,
                  note="Pulls in the Haskell toolchain (GHC) — by far the "
                       "longest build on this list."),

    # ---- Wayland, main repo ----
    WindowManager("wayfire", "Wayfire", "3D compositing, Wayland",
                  ["gui-wm/wayfire", "gui-apps/foot", "gui-apps/wofi"],
                  binary=True, wayland=True, est_minutes=6,
                  use_flags=["wayland"]),
    WindowManager("sway", "Sway", "Wayland i3 clone, very popular",
                  ["gui-wm/sway", "gui-apps/foot", "gui-apps/wofi",
                   "gui-apps/swayidle", "gui-apps/wl-clipboard"],
                  binary=False, wayland=True, est_minutes=14,
                  use_flags=["wayland"]),
    WindowManager("labwc", "labwc", "Wayland stacking, Openbox-like",
                  ["gui-wm/labwc", "gui-apps/foot"],
                  binary=False, wayland=True, est_minutes=10,
                  use_flags=["wayland"]),
    WindowManager("dwl", "dwl", "dwm for Wayland, tiny",
                  ["gui-wm/dwl", "gui-apps/foot"],
                  binary=False, wayland=True, est_minutes=8,
                  use_flags=["wayland"]),

    # ---- Wayland, GURU (Gentoo's user overlay) ----
    WindowManager("river", "River", "Wayland dynamic tiling, Zig",
                  ["gui-wm/river", "gui-apps/foot", "gui-apps/wofi"],
                  binary=False, wayland=True, est_minutes=12,
                  use_flags=["wayland"], repo="guru"),
    WindowManager("niri", "Niri", "Scrollable tiling Wayland compositor",
                  ["gui-wm/niri", "gui-apps/foot", "gui-apps/wofi"],
                  binary=False, wayland=True, est_minutes=25,
                  use_flags=["wayland"], repo="guru",
                  note="Written in Rust; the build pulls in a Rust toolchain."),
    WindowManager("cage", "Cage", "Single-application Wayland kiosk",
                  ["gui-wm/cage", "gui-apps/foot"],
                  binary=False, wayland=True, est_minutes=6,
                  use_flags=["wayland"], repo="guru"),
    WindowManager("miracle-wm", "miracle-wm", "Mir-based Wayland tiling",
                  ["gui-wm/miracle-wm", "gui-apps/foot"],
                  binary=False, wayland=True, est_minutes=20,
                  use_flags=["wayland"], repo="guru"),
    WindowManager("leftwm", "LeftWM", "Tiling WM written in Rust (X11)",
                  ["x11-wm/leftwm", "x11-terms/xterm", "x11-misc/dmenu"],
                  binary=False, wayland=False, est_minutes=18, repo="guru"),

    # ---- Wayland, hyproverlay ----
    WindowManager("hyprland", "Hyprland", "Animated Wayland tiling compositor",
                  ["gui-wm/hyprland", "gui-apps/foot", "gui-apps/wofi",
                   "gui-apps/waybar", "gui-apps/wl-clipboard"],
                  binary=False, wayland=True, est_minutes=35,
                  use_flags=["wayland"], repo="hyproverlay",
                  note="Pulls in wlroots and a large C++ dependency tree."),
]

# How each window manager is actually launched. Without this a WM-only
# install has no session file and no .xinitrc, so nothing starts X at boot.
_EXEC_COMMANDS = {
    "i3": "i3", "bspwm": "bspwm", "awesome": "awesome", "dwm": "dwm",
    "spectrwm": "spectrwm", "fluxbox": "startfluxbox", "icewm": "icewm-session",
    "jwm": "jwm", "enlightenment": "enlightenment_start",
    "herbstluftwm": "herbstluftwm", "openbox": "openbox-session",
    "qtile": "qtile start", "pekwm": "pekwm", "cwm": "cwm",
    "ratpoison": "ratpoison", "notion": "notion", "windowmaker": "wmaker",
    "evilwm": "evilwm", "twm": "twm", "xmonad": "xmonad",
    "wayfire": "wayfire", "sway": "sway", "labwc": "labwc", "dwl": "dwl",
    "river": "river", "niri": "niri --session", "cage": "cage",
    "miracle-wm": "miracle-wm", "leftwm": "leftwm", "hyprland": "Hyprland",
}
for _wm in WINDOW_MANAGERS:
    _wm.exec_cmd = _EXEC_COMMANDS.get(_wm.key, _wm.key)


# Display managers that can be used with a standalone window manager.
DISPLAY_MANAGERS = [
    ("sddm", "SDDM", "x11-misc/sddm", "sddm", True),
    ("lightdm", "LightDM", "x11-misc/lightdm", "lightdm", False),
]


# Overlays that some of the choices above need. Each one is listed in Gentoo's
# official overlay index, so 'eselect repository enable <name>' finds it.
OVERLAYS: dict[str, dict] = {
    "guru": {
        "name": "GURU",
        "desc": "Gentoo's user-contributed repository. Reviewed by Gentoo "
                "developers but not officially supported.",
    },
    "hyproverlay": {
        "name": "hyproverlay",
        "desc": "Third-party overlay carrying Hyprland and related packages. "
                "Not maintained by Gentoo.",
    },
}



@dataclass
class GpuDriver:
    key: str
    name: str
    desc: str
    video_cards: str                    # VIDEO_CARDS value
    packages: list[str] = field(default_factory=list)
    accept_license: list[str] = field(default_factory=list)
    binary: bool = True
    kernel_modules: list[str] = field(default_factory=list)
    note: str = ""

    @property
    def badge(self) -> str:
        return "binary" if self.binary else "compiles"


GPU_DRIVERS: list[GpuDriver] = [
    GpuDriver("amd", "AMD (amdgpu / RadeonSI)",
              "Open source, recommended for all modern AMD",
              "amdgpu radeonsi",
              ["x11-drivers/xf86-video-amdgpu", "media-libs/mesa",
               "media-libs/vulkan-loader"],
              binary=True, kernel_modules=["amdgpu"]),
    GpuDriver("amd-legacy", "AMD legacy (radeon)",
              "Pre-GCN Radeon cards",
              "radeon r600",
              ["media-libs/mesa"], binary=True, kernel_modules=["radeon"]),
    GpuDriver("intel", "Intel (i965 / iris)",
              "Open source, all Intel integrated graphics",
              "intel",
              ["media-libs/mesa", "media-libs/vulkan-loader"],
              binary=True, kernel_modules=["i915"]),
    GpuDriver("nvidia", "NVIDIA proprietary",
              "Best performance, builds a kernel module",
              "nvidia",
              ["x11-drivers/nvidia-drivers"],
              accept_license=["NVIDIA-r2"], binary=False,
              kernel_modules=["nvidia", "nvidia_modeset", "nvidia_uvm", "nvidia_drm"],
              note="Requires kernel module build (~2-4 min)."),
    GpuDriver("nouveau", "NVIDIA open (nouveau)",
              "Open source NVIDIA, weaker 3D performance",
              "nouveau",
              ["x11-drivers/xf86-video-nouveau", "media-libs/mesa"],
              binary=True, kernel_modules=["nouveau"]),
    GpuDriver("vm", "Virtual machine / generic",
              "QEMU, VirtualBox, VMware, or unknown GPU",
              "virgl vmware",
              ["media-libs/mesa"], binary=True),
]


@dataclass
class Bundle:
    key: str
    name: str
    desc: str
    packages: list[str]
    binary: bool = True
    default: bool = False
    group: str = "Extras"

    @property
    def badge(self) -> str:
        return "binary" if self.binary else "compiles"


BUNDLES: list[Bundle] = [
    # ---------------------------------------------------------- essentials --
    Bundle("fonts", "Common fonts", "Noto, DejaVu and emoji",
           ["media-fonts/noto", "media-fonts/noto-emoji", "media-fonts/dejavu"],
           binary=True, default=True, group="Essentials"),
    Bundle("audio", "PipeWire audio", "Modern audio stack with WirePlumber",
           ["media-video/pipewire", "media-video/wireplumber"],
           binary=True, default=True, group="Essentials"),
    Bundle("archive", "Archive tools", "unzip, zip, 7z, xz",
           ["app-arch/unzip", "app-arch/zip", "app-arch/p7zip",
            "app-arch/xz-utils"],
           binary=True, default=True, group="Essentials"),
    Bundle("gentoolkit", "Gentoo tools", "gentoolkit, eix, equery",
           ["app-portage/gentoolkit", "app-portage/eix"],
           binary=True, default=True, group="Essentials"),
    Bundle("gnupg", "GnuPG", "Encryption and signing",
           ["app-crypt/gnupg"], binary=True, group="Essentials"),

    # ------------------------------------------------------ terminal tools --
    Bundle("btop", "btop", "Good looking resource monitor",
           ["sys-process/btop"], binary=True, default=True,
           group="Terminal tools"),
    Bundle("htop", "htop", "The classic process viewer",
           ["sys-process/htop"], binary=False, group="Terminal tools"),
    Bundle("tmux", "tmux", "Terminal multiplexer",
           ["app-misc/tmux"], binary=True, group="Terminal tools"),
    Bundle("modern-cli", "Modern CLI replacements",
           "bat, eza, ripgrep, tree",
           ["sys-apps/bat", "sys-apps/eza", "sys-apps/ripgrep",
            "app-text/tree"],
           binary=True, group="Terminal tools"),
    Bundle("ncdu", "ncdu", "Find what is eating your disk",
           ["sys-fs/ncdu"], binary=True, group="Terminal tools"),
    Bundle("mc", "Midnight Commander", "Two pane file manager",
           ["app-misc/mc"], binary=True, group="Terminal tools"),
    Bundle("editors", "Editors", "neovim and vim",
           ["app-editors/neovim", "app-editors/vim"],
           binary=True, default=True, group="Terminal tools"),
    Bundle("emacs", "Emacs", "The other editor",
           ["app-editors/emacs"], binary=True, group="Terminal tools"),
    Bundle("shells", "Extra shells", "zsh",
           ["app-shells/zsh"], binary=True, group="Terminal tools"),
    Bundle("fish", "fish shell", "Friendly interactive shell",
           ["app-shells/fish"], binary=False, group="Terminal tools"),

    # -------------------------------------------------------- development --
    Bundle("git", "Git", "Version control",
           ["dev-vcs/git"], binary=True, default=True, group="Development"),
    Bundle("buildtools", "Build tools", "cmake, ccache, strace",
           ["dev-build/cmake", "dev-util/ccache", "dev-debug/strace"],
           binary=True, group="Development"),

    # ------------------------------------------------------- desktop apps --
    Bundle("firefox", "Firefox", "Web browser",
           ["www-client/firefox"], binary=True, default=True,
           group="Desktop apps"),
    Bundle("media", "Media players", "mpv and VLC",
           ["media-video/mpv", "media-video/vlc"], binary=True,
           group="Desktop apps"),
    Bundle("documents", "Document viewers", "zathura and Evince",
           ["app-text/zathura", "app-text/evince"], binary=True,
           group="Desktop apps"),
    Bundle("office", "LibreOffice", "Full office suite (large download)",
           ["app-office/libreoffice"], binary=True, group="Desktop apps"),
    Bundle("gimp", "GIMP", "Image editor",
           ["media-gfx/gimp"], binary=True, group="Desktop apps"),
    Bundle("keepassxc", "KeePassXC", "Password manager",
           ["app-admin/keepassxc"], binary=False, group="Desktop apps"),
    Bundle("flatpak", "Flatpak", "Sandboxed third party apps",
           ["sys-apps/flatpak"], binary=True, group="Desktop apps"),

    # ---------------------------------------------------------- terminals --
    Bundle("foot", "foot", "Fast Wayland terminal",
           ["gui-apps/foot"], binary=True, group="Terminal emulators"),
    Bundle("urxvt", "rxvt-unicode", "Light X11 terminal",
           ["x11-terms/rxvt-unicode"], binary=True, group="Terminal emulators"),
    Bundle("alacritty", "Alacritty", "GPU accelerated terminal",
           ["x11-terms/alacritty"], binary=False, group="Terminal emulators"),
    Bundle("kitty", "kitty", "GPU accelerated terminal",
           ["x11-terms/kitty"], binary=False, group="Terminal emulators"),

    # --------------------------------------------------------- networking --
    Bundle("ssh", "OpenSSH", "Remote login server and client",
           ["net-misc/openssh"], binary=True, group="Networking"),
    Bundle("netutils", "Network tools", "rsync, tcpdump, curl, wget",
           ["net-misc/rsync", "net-analyzer/tcpdump", "net-misc/curl",
            "net-misc/wget"],
           binary=True, default=True, group="Networking"),
    Bundle("nmap", "nmap", "Network scanner",
           ["net-analyzer/nmap"], binary=False, group="Networking"),
    Bundle("wireguard", "WireGuard", "VPN tooling",
           ["net-vpn/wireguard-tools"], binary=False, group="Networking"),

    # ------------------------------------------------------------ hardware --
    Bundle("bluetooth", "Bluetooth", "bluez and the blueman applet",
           ["net-wireless/bluez", "net-wireless/blueman"], binary=True,
           group="Hardware"),
    Bundle("printing", "Printing", "CUPS print server",
           ["net-print/cups"], binary=True, group="Hardware"),
    Bundle("sensors", "Sensors and SMART", "lm-sensors, smartmontools",
           ["sys-apps/lm-sensors", "sys-apps/smartmontools"], binary=True,
           group="Hardware"),
    Bundle("hwinfo", "Hardware info", "pciutils and hdparm",
           ["sys-apps/pciutils", "sys-apps/hdparm"], binary=True,
           group="Hardware"),
    Bundle("gparted", "GParted", "Graphical partition editor",
           ["sys-block/gparted"], binary=True, group="Hardware"),
    Bundle("vulkan", "Vulkan tools", "vulkaninfo and loader",
           ["media-libs/vulkan-loader", "dev-util/vulkan-tools"],
           binary=True, group="Hardware"),

    # ------------------------------------------------------- clipboard etc --
    Bundle("clipboard", "Clipboard tools", "xclip and wl-clipboard",
           ["x11-misc/xclip", "gui-apps/wl-clipboard"], binary=True,
           group="Desktop apps"),
]

BUNDLE_GROUPS = ["Essentials", "Terminal tools", "Terminal emulators",
                 "Development", "Desktop apps", "Networking", "Hardware"]




# ------------------------------------------------------------ filesystems --
@dataclass
class Filesystem:
    key: str
    name: str
    desc: str
    mkfs: list[str]                 # command template, {dev} substituted
    packages: list[str] = field(default_factory=list)
    supports_subvols: bool = False


FILESYSTEMS: list[Filesystem] = [
    Filesystem("btrfs", "btrfs", "Snapshots and compression (default)",
               ["mkfs.btrfs", "-f", "-L", "{label}", "{dev}"],
               ["sys-fs/btrfs-progs"], supports_subvols=True),
    Filesystem("ext4", "ext4", "Simple and universal",
               ["mkfs.ext4", "-F", "-L", "{label}", "{dev}"],
               ["sys-fs/e2fsprogs"]),
    Filesystem("xfs", "XFS", "High performance for large files",
               ["mkfs.xfs", "-f", "-L", "{label}", "{dev}"],
               ["sys-fs/xfsprogs"]),
    Filesystem("f2fs", "F2FS", "Tuned for flash / SSD",
               ["mkfs.f2fs", "-f", "-l", "{label}", "{dev}"],
               ["sys-fs/f2fs-tools"]),
]

INIT_SYSTEMS = [
    ("systemd", "systemd", "Recommended; most desktops assume it"),
    ("openrc", "OpenRC", "Traditional Gentoo init, lighter"),
]

BOOTLOADERS = [
    ("grub", "GRUB", "Works on UEFI and BIOS, dual boot friendly"),
    ("systemd-boot", "systemd-boot", "UEFI only, minimal and fast"),
]


def desktop_by_key(key: str) -> Desktop | None:
    return next((d for d in DESKTOPS if d.key == key), None)


def wm_by_key(key: str) -> WindowManager | None:
    return next((w for w in WINDOW_MANAGERS if w.key == key), None)


def driver_by_key(key: str) -> GpuDriver | None:
    return next((g for g in GPU_DRIVERS if g.key == key), None)


def fs_by_key(key: str) -> Filesystem | None:
    return next((f for f in FILESYSTEMS if f.key == key), None)


# Well known Gentoo distribution mirrors, used by the mirror speed test.
MIRRORS: list[tuple[str, str]] = [
    ("https://distfiles.gentoo.org", "Gentoo default (geo-routed)"),
    ("https://gentoo.osuosl.org", "Oregon State University, US"),
    ("https://mirrors.mit.edu/gentoo-distfiles", "MIT, US east"),
    ("https://ftp.halifax.rwth-aachen.de/gentoo", "RWTH Aachen, Germany"),
    ("https://mirror.leaseweb.com/gentoo", "LeaseWeb, Netherlands"),
    ("https://gentoo.mirrors.tera-byte.com", "Tera-byte, Canada"),
    ("https://mirror.aarnet.edu.au/pub/gentoo", "AARNet, Australia"),
]
