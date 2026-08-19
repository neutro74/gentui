#!/bin/bash
# Build the gentui ISO from the tree prepared by prepare.sh.
# No root required: fakeroot records ownership, xorriso writes the image.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
PROJ="$(dirname "$HERE")"
BUILD="$PROJ/build"
TOOLS="$PROJ/tools/bin"
INSTALLER="$PROJ/installer"
export PATH="$TOOLS:$PATH"

SRC_ISO="$BUILD/$(cat "$BUILD/iso-name.txt")"
ROOTFS="$BUILD/isoroot/squashfs-root"
ISOTREE="$BUILD/isotree"
BASE_STATE="$BUILD/fakeroot.base"
STATE="$BUILD/fakeroot.build"
OUT="${1:-$BUILD/gentui-amd64.iso}"
JOBS="${MKSQUASHFS_JOBS:-$(nproc)}"
VOLID="Gentoo-amd64-20260816"

for p in "$SRC_ISO:source ISO" "$ROOTFS:unpacked rootfs" "$ISOTREE:ISO tree"; do
    [[ -e "${p%%:*}" ]] || { echo "missing ${p#*:} (${p%%:*}) — run prepare.sh first"; exit 1; }
done

echo "=== 1/3  injecting the installer (fakeroot) ==="
# load the pristine map, write to a separate file — loading and saving the
# same fakeroot state truncates it and silently loses every uid/gid
[[ -f "$BASE_STATE" ]] || { echo "missing $BASE_STATE — run prepare.sh first"; exit 1; }
rm -f "$STATE"
fakeroot -i "$BASE_STATE" -s "$STATE" -- "$HERE/inject.sh" "$ROOTFS" "$INSTALLER"

echo "=== 2/3  repacking the live filesystem ==="
rm -f "$ISOTREE/image.squashfs"
fakeroot -i "$STATE" -- \
    mksquashfs "$ROOTFS" "$ISOTREE/image.squashfs" \
        -comp xz -Xbcj x86 -b 131072 \
        -always-use-fragments -no-xattrs -noappend \
        -processors "$JOBS" -mem 1500M -quiet -no-progress
echo "    $(du -h "$ISOTREE/image.squashfs" | cut -f1) squashfs"

echo "=== 3/3  writing the ISO ==="
cp -f "$HERE/grub.cfg" "$ISOTREE/boot/grub/grub.cfg"
rm -f "$ISOTREE/boot.catalog" "$OUT"
# A plain BIOS + UEFI hybrid image. The upstream Apple (HFS+/APM) hybrid layout
# is deliberately not reproduced; it is only needed by PowerPC-era Macs.
xorriso -as mkisofs \
  -iso-level 3 -rational-rock -joliet -joliet-long \
  -volid "$VOLID" -appid "Gentui Gentoo Installer" \
  --grub2-mbr "--interval:local_fs:0s-15s:zero_mbrpt,zero_gpt,zero_apm:$SRC_ISO" \
  -partition_offset 16 \
  -b boot/grub/i386-pc/eltorito.img -c boot.catalog \
    -no-emul-boot -boot-load-size 4 -boot-info-table --grub2-boot-info \
  -eltorito-alt-boot -e efi.img -no-emul-boot \
  -append_partition 2 0xef "$ISOTREE/efi.img" \
  -appended_part_as_gpt \
  -o "$OUT" "$ISOTREE" 2>&1 | grep -viE 'UPDATE :|^xorriso : NOTE' | tail -6

echo
echo "=== done ==="
ls -lh "$OUT"
