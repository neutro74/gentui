#!/bin/bash
# Boot the gentui ISO in QEMU and capture the console as images.
#   qemu-test.sh <iso> [uefi|bios] [seconds-to-run] [outdir]
set -euo pipefail

ISO="${1:?usage: qemu-test.sh <iso> [uefi|bios] [seconds] [outdir]}"
MODE="${2:-uefi}"
RUNTIME="${3:-120}"
OUT="${4:-/tmp/gentui-qemu}"

mkdir -p "$OUT"
MON="$OUT/monitor.sock"
rm -f "$MON"

ARGS=(
  -enable-kvm -machine q35 -cpu host -smp 4 -m 3072
  -drive "file=$ISO,media=cdrom,readonly=on"
  -drive "file=$OUT/target.qcow2,if=virtio,format=qcow2"
  -boot d
  -netdev user,id=n0 -device virtio-net-pci,netdev=n0
  -vga std -display none
  -monitor "unix:$MON,server,nowait"
  -serial "file:$OUT/serial.log"
)

if [[ "$MODE" == "uefi" ]]; then
  cp -f /usr/share/edk2/x64/OVMF_VARS.4m.fd "$OUT/OVMF_VARS.fd"
  ARGS+=(
    -drive "if=pflash,format=raw,unit=0,readonly=on,file=/usr/share/edk2/x64/OVMF_CODE.4m.fd"
    -drive "if=pflash,format=raw,unit=1,file=$OUT/OVMF_VARS.fd"
  )
fi

qemu-img create -f qcow2 "$OUT/target.qcow2" 40G >/dev/null

echo "booting ($MODE) for ${RUNTIME}s ..."
qemu-system-x86_64 "${ARGS[@]}" &
QPID=$!
trap 'kill $QPID 2>/dev/null || true' EXIT

# helper to talk to the QEMU monitor
mon() { printf '%s\n' "$1" | timeout 10 socat - "UNIX-CONNECT:$MON" >/dev/null 2>&1 || true; }

sleep 5
elapsed=5
shot=0
while (( elapsed < RUNTIME )); do
  sleep 10; elapsed=$((elapsed+10)); shot=$((shot+1))
  mon "screendump $OUT/shot-$(printf %02d $shot).ppm"
done

mon "quit"
sleep 1
kill $QPID 2>/dev/null || true
wait $QPID 2>/dev/null || true
echo "captures in $OUT:"
ls -1 "$OUT"/*.ppm 2>/dev/null | tail -20
