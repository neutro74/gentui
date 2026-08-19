#!/bin/bash
# Inject the gentui installer into the unpacked live filesystem.
# Runs under fakeroot so ownership/modes are recorded correctly.
set -euo pipefail

ROOTFS="$1"          # path to squashfs-root
SRC="$2"             # path to installer/ (contains gentui/)

echo "==> installing gentui into $ROOTFS"

# 1. the installer package itself
install -d "$ROOTFS/usr/lib/gentui"
rm -rf "$ROOTFS/usr/lib/gentui/gentui"
cp -a "$SRC/gentui" "$ROOTFS/usr/lib/gentui/gentui"
find "$ROOTFS/usr/lib/gentui" -name '__pycache__' -type d -prune -exec rm -rf {} +
chown -R 0:0 "$ROOTFS/usr/lib/gentui"

# 2. launcher
install -d "$ROOTFS/usr/bin"
cat > "$ROOTFS/usr/bin/gentui" <<'EOF'
#!/bin/bash
# gentui launcher
export PYTHONPATH=/usr/lib/gentui${PYTHONPATH:+:$PYTHONPATH}
export PYTHONDONTWRITEBYTECODE=1
exec /usr/bin/python3 -m gentui "$@"
EOF
chmod 0755 "$ROOTFS/usr/bin/gentui"
chown 0:0 "$ROOTFS/usr/bin/gentui"

# 3. auto-login root on tty1 so the installer can start by itself
sed -i 's|^c1:12345:respawn:/sbin/agetty --noclear 38400 tty1 linux$|c1:12345:respawn:/sbin/agetty --noclear --autologin root 38400 tty1 linux|' \
    "$ROOTFS/etc/inittab"
grep -q -- '--autologin root' "$ROOTFS/etc/inittab" || {
    echo "!! failed to patch inittab for autologin"; exit 1; }

# 4. start the installer on tty1 only; other ttys stay plain shells
cat > "$ROOTFS/root/.bash_profile" <<'EOF'
#!/bin/bash
[[ -f ~/.bashrc ]] && source ~/.bashrc

# Start the installer automatically on the first console only.
if [[ "$(tty)" == "/dev/tty1" ]] && ! grep -qw gentui.noautostart /proc/cmdline; then
    if [[ -z "${GENTUI_STARTED:-}" ]]; then
        export GENTUI_STARTED=1
        echo
        echo "  Starting the Gentoo installer..."
        echo "  (press Ctrl-C for a shell, or switch to tty2 with Alt-F2)"
        echo
        sleep 1
        gentui || {
            echo
            echo "  The installer exited. Type 'gentui' to start it again."
            echo
        }
    fi
fi
EOF
chown 0:0 "$ROOTFS/root/.bash_profile"
chmod 0644 "$ROOTFS/root/.bash_profile"

# 5. profile directory + ready made examples
install -d -m 0755 "$ROOTFS/etc/gentui/profiles"
if [[ -d "$SRC/../profiles" ]]; then
    for p in "$SRC/../profiles"/*.json; do
        [[ -e "$p" ]] || continue
        install -m 0644 -o 0 -g 0 "$p" "$ROOTFS/etc/gentui/profiles/"
    done
fi

# 6. friendly console banner
cat > "$ROOTFS/etc/motd" <<'EOF'

  Gentui — Gentoo made easy

  The installer starts automatically on this console.
  Run it again at any time with:   gentui
  Hardware summary:                gentui --detect
  Practice run (changes nothing):  gentui --dry-run

EOF
chown 0:0 "$ROOTFS/etc/motd"

# 7. issue shown at the login prompt on other ttys
cat > "$ROOTFS/etc/issue" <<'EOF'
Gentui live environment \n \l

EOF
chown 0:0 "$ROOTFS/etc/issue"

echo "==> gentui installed"
