#!/bin/bash
# Boot the gentui ISO in a real QEMU window you can click into and type at.
#   qemu-run.sh [iso] [uefi|bios] [mem-MB]
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
PROJ="$(dirname "$HERE")"
ISO="${1:-$PROJ/build/gentui-amd64.iso}"
MODE="${2:-uefi}"
MEM="${3:-2560}"
WORK="${GENTUI_VM_DIR:-$PROJ/build/vm}"

mkdir -p "$WORK"
DISK="$WORK/target.qcow2"
[[ -f "$DISK" ]] || qemu-img create -f qcow2 "$DISK" 40G >/dev/null

ARGS=(
  -enable-kvm -machine q35 -cpu host -smp 4 -m "$MEM"
  -drive "file=$ISO,media=cdrom,readonly=on"
  -drive "file=$DISK,if=virtio,format=qcow2"
  -boot d
  -netdev user,id=n0 -device virtio-net-pci,netdev=n0
  -display gtk,zoom-to-fit=on
  -name "Gentui installer test"
)

# QEMU's plain "-vga std" produces a garbled console under OVMF (this affects
# the stock Gentoo ISO too). bochs-display gives a correct linear framebuffer.
if [[ "$MODE" == "uefi" ]]; then
  ARGS+=(-vga none -device bochs-display)
else
  ARGS+=(-vga std)
fi

if [[ "$MODE" == "uefi" ]]; then
  cp -n /usr/share/edk2/x64/OVMF_VARS.4m.fd "$WORK/OVMF_VARS.fd" 2>/dev/null || true
  ARGS+=(
    -drive "if=pflash,format=raw,unit=0,readonly=on,file=/usr/share/edk2/x64/OVMF_CODE.4m.fd"
    -drive "if=pflash,format=raw,unit=1,file=$WORK/OVMF_VARS.fd"
  )
fi

echo "Booting $ISO ($MODE, ${MEM}MB)"
echo "Target disk: $DISK  (delete it to start from a clean disk)"
exec qemu-system-x86_64 "${ARGS[@]}"
