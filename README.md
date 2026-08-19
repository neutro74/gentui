# Gentui — a friendly Gentoo installer ISO

Gentui is a bootable ISO that installs Gentoo from **binary packages** through a
guided text interface. It turns the usual multi-hour handbook install into a
short guided one.

It is built by remastering Gentoo's **official** minimal install CD, so the base
system, kernel and tooling are Gentoo's own — Gentui adds the installer on top.

## Screenshots

![Gentui boot menu](docs/screenshots/01-boot-menu.png)

![Gentui welcome screen](docs/screenshots/02-welcome.png)

![Window manager selection](docs/screenshots/06-window-managers.png)

![Window manager search](docs/screenshots/08-search.png)

---

## Quick start

```bash
# 1. fetch the official minimal ISO and unpack it (once)
./iso/prepare.sh

# 2. build the installer ISO
./iso/build.sh                    # -> build/gentui-amd64.iso

# 3. try it in a VM
./tools/qemu-test.sh build/gentui-amd64.iso uefi 180
```

Write it to a USB stick with:

```bash
sudo dd if=build/gentui-amd64.iso of=/dev/sdX bs=4M status=progress oflag=sync
```

The ISO boots on both UEFI and legacy BIOS systems.

---

## What it does

On boot the installer starts by itself on the first console. Two paths:

* **Quick install** — a short run of screens (disk, storage preset, desktop,
  window manager, graphics, account, locale, extras). Every one arrives with a
  sensible default already selected, so it is mostly a series of Enter presses,
  but nothing is hidden from you.
* **Custom install** — everything above plus init system, bootloader, swap
  layout, network stack and arbitrary Portage atoms.

Both finish on a review screen where `e` edits any individual item and `s`
saves the configuration as a profile.

Other consoles (Alt-F2 … Alt-F4) stay ordinary root shells, and the boot menu
has an entry that skips the installer entirely.

### Why it is fast

The install is fast because it avoids compiling, and the configuration is
deliberately chosen to keep it that way:

| Choice | Why |
|---|---|
| Official binary host | `FEATURES="getbinpkg"` against Gentoo's `23.0` binary packages |
| CPU-matched package set | detects `x86-64-v3` support and uses that binhost when available |
| `VIDEO_CARDS` matched to the binhost | so `mesa` and `xorg-drivers` are downloaded, not rebuilt |
| Profile matched to the binhost | `23.0/desktop` for graphical installs, plain `23.0` for console — see below |
| stage3 matched to the profile | graphical installs start from the *desktop* stage3, not the minimal one |
| `gentoo-kernel-bin` | a prebuilt kernel — no kernel compile |

The interface labels every choice as **`[binary]`** or **`[compiles]`** and shows
a rough time cost, so it is obvious when an option will cost you an hour. For
example Hyprland and Sway are not on Gentoo's binary host and are marked
accordingly.

**Why the desktop profile.** Gentoo's binary host is built with desktop USE
defaults. Measured against the official 23.0 package index, of the packages
that offer each flag:

| flag | enabled |
|---|---|
| `egl` | 100% |
| `introspection` | 96% |
| `policykit` | 92% |
| `X` | 90% |
| `udev` | 89% |
| `cups` | 89% |
| `gtk` | 88% |
| `vulkan` | 88% |
| `opengl` | 87% |
| `wayland` | 70% |

Installing a graphical system on the plain profile therefore mismatches most
binary packages, and fails outright on USE dependencies such as
`media-libs/libglvnd[X]`. Matching the profile to the binhost is what keeps the
install to downloads rather than builds.

Two honest caveats the installer tells you about:

* **OpenRC** is slower than systemd here, because Gentoo's binary packages are
  built with the `systemd` USE flag enabled; choosing OpenRC rebuilds a number
  of packages.
* **linux-firmware**, **microcode** and the **NVIDIA** driver are not on the
  binary host for licensing reasons. The first two only unpack files; the NVIDIA
  driver builds a kernel module (a few minutes).

---

## Features

**Storage** — btrfs by default (subvolumes + zstd compression), plus ext4, XFS
and F2FS. GPT partitioning for UEFI or BIOS,
optional LUKS2 encryption (argon2id), btrfs subvolume layout (`@`, `@home`,
`@snapshots`, `@var_log`) with zstd compression, zram or a swap partition.

**Hardware** — detects CPU vendor and ISA level, GPUs by PCI ID, disks, network
interfaces, UEFI vs BIOS, Secure Boot state, and whether it is running in a VM,
then preselects sensible defaults.

**Graphical login** — installing a standalone window manager also sets up a
display manager (SDDM by default), writes a session file to
`/usr/share/xsessions` or `/usr/share/wayland-sessions` when the package does
not ship one, and writes a `.xinitrc` for every account. You can choose between
a login screen at boot, a console login plus `startx`, or nothing at all.

**Desktops** — KDE Plasma, GNOME (full or minimal), Xfce, LXQt, MATE,
Cinnamon, LXDE.

**Window managers and compositors** — 30 of them, grouped by how long they take
to install:

* *X11, prebuilt:* i3, bspwm, awesome, dwm, spectrwm, Fluxbox, IceWM, JWM,
  Enlightenment
* *Wayland, prebuilt:* Wayfire
* *Wayland, from source:* Sway, labwc, dwl
* *X11, from source:* herbstluftwm, Openbox, Qtile, pekwm, cwm, ratpoison,
  Notion, Window Maker, evilwm, twm, xmonad
* *From overlays:* Hyprland (`hyproverlay`), River, Niri, Cage, miracle-wm,
  LeftWM (`guru`)

### Overlays

Hyprland, River, Niri, Cage, miracle-wm and LeftWM are **not in the official
Gentoo repository**. Where a choice needs one, the installer enables the
relevant overlay with `eselect repository`, syncs it, and adds the `~amd64`
keywords those packages need.

Both overlays used are listed in Gentoo's official overlay index, but neither is
officially supported, and the installer says so before you commit to one. GURU
is Gentoo's reviewed user repository; `hyproverlay` is third-party.

**Profiles** — save any configuration to JSON and reuse it. Passwords are never
written to a profile. Unattended installs:

```bash
gentui --config /path/to/profile.json
```

---

## While it installs

The install runs on a background thread, so the interface stays responsive:

| Key | What it does |
|---|---|
| `F2` or `Ctrl-T` | Drop to a shell **without pausing the install** — poke around, `tail -f /tmp/gentui-install.log`, inspect `/mnt/gentoo`. Type `exit` to come back. |
| `Alt-F2` … `Alt-F4` | Real Linux TTYs, the same as any live system |

The progress screen shows the step list, elapsed time, and the package Portage
is currently working on (`Emerging 12/42: kde-plasma/plasma-meta`).

## Before you commit

The review screen shows an estimated install time and takes:

* `e` — edit any single item
* `s` — save the configuration as a profile
* `d` — **practice run**: walk the entire install in simulation, touching
  nothing, to check a configuration before running it for real

There is also a mirror speed test (custom install, or `e` → *Download mirror*)
that fetches a few megabytes from seven Gentoo mirrors and lets you pick the
fastest. On the machine this was developed on it found a mirror 2.7x faster
than the default.

## When something goes wrong

A failed step does not throw away the install. The installer stops, shows the
error and the last output, and offers to:

* **retry the step** — after fixing whatever caused it,
* **open a shell** — the target stays mounted at `/mnt/gentoo`,
* **skip the step**, or
* **give up and unmount** cleanly.

Everything that already succeeded is kept, so a failure 20 minutes in costs you
the failed step, not the whole run.

Portage is also run with `--autounmask-use --autounmask-continue`, so USE-flag
dependency conflicts (the "there are no ebuilds built with USE flags to
satisfy ..." class of error) resolve themselves instead of stopping the
install. Licence changes are deliberately *not* automatic — those stay an
explicit choice.

## Safety

* It refuses to partition a disk that is currently mounted by the running
  system.
* The stage3 tarball is verified against Gentoo's published SHA512 before it is
  unpacked.
* Nothing is written to disk until you confirm the final, explicit prompt.
* `gentui --dry-run` walks the entire install and only logs what it *would*
  run — useful for checking a configuration.

---

## Command line

```
gentui                     start the interface
gentui --detect            print detected hardware and exit
gentui --dry-run           practice run, touches nothing
gentui --config FILE       unattended install from a profile
```

A full transcript is written to `/tmp/gentui-install.log` during the install and
copied into the installed system as `/var/log/gentui-install.log`.

---

## Layout

```
installer/gentui/     the installer (pure Python, standard library only)
  tui.py              curses widgets
  app.py              wizard screens and flow
  detect.py           hardware detection
  disk.py             partitioning, filesystems, mounting
  install.py          the install pipeline
  portage_cfg.py      make.conf / binhost configuration
  catalog.py          desktops, WMs, drivers, package sets
  config.py           configuration model and profiles
iso/                  ISO build scripts and boot menu
tools/                QEMU test harness, TUI test harness
profiles/             example profiles
```

The installer depends only on the Python standard library and tools already
present on Gentoo's minimal ISO (`sgdisk`, `cryptsetup`, `mkfs.*`, `curl`,
`chroot`).

---

## Notes and limits

* Rebuilt as a standard BIOS + UEFI hybrid ISO. The Apple (HFS+/APM) hybrid
  layout of the upstream image is not reproduced, so this ISO does not boot on
  PowerPC-era Macs.
* Secure Boot is detected and reported but not supported for the installed
  system; turn it off, or sign the kernel yourself afterwards.
* `x86-64-v2` is detected but Gentoo publishes no v2 binary host, so those CPUs
  use the baseline set.
