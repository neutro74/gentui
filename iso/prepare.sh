#!/bin/bash
# One-time setup: fetch Gentoo's official minimal ISO, verify it, unpack it,
# and build the squashfs tools needed to repack it. Needs no root.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
PROJ="$(dirname "$HERE")"
BUILD="$PROJ/build"
TOOLS="$PROJ/tools"
MIRROR="${GENTOO_MIRROR:-https://distfiles.gentoo.org}"
BASE="$MIRROR/releases/amd64/autobuilds"

mkdir -p "$BUILD" "$TOOLS/bin"
export PATH="$TOOLS/bin:$PATH"

# --- squashfs-tools (not always packaged on the build host) ----------------
if ! command -v mksquashfs >/dev/null; then
    echo "==> building squashfs-tools"
    ver=4.6.1
    cd "$TOOLS"
    [[ -f sq.tar.gz ]] || curl -sSL -o sq.tar.gz \
        "https://github.com/plougher/squashfs-tools/archive/refs/tags/$ver.tar.gz"
    tar xzf sq.tar.gz
    make -C "squashfs-tools-$ver/squashfs-tools" -j"$(nproc)" \
        GZIP_SUPPORT=1 XZ_SUPPORT=1 ZSTD_SUPPORT=1 LZO_SUPPORT=1 LZ4_SUPPORT=0 \
        >/dev/null
    cp "squashfs-tools-$ver/squashfs-tools/mksquashfs" \
       "squashfs-tools-$ver/squashfs-tools/unsquashfs" "$TOOLS/bin/"
fi

for t in xorriso fakeroot curl mksquashfs unsquashfs; do
    command -v "$t" >/dev/null || { echo "missing required tool: $t"; exit 1; }
done

# --- find and fetch the current minimal ISO --------------------------------
cd "$BUILD"
echo "==> looking up the current minimal install CD"
line=$(curl -sS --max-time 60 "$BASE/latest-install-amd64-minimal.txt" \
       | grep -E '^[0-9]{8}T[0-9]+Z/.*\.iso ' | head -1)
[[ -n "$line" ]] || { echo "could not parse the release index"; exit 1; }
rel_path=${line%% *}
want_size=${line##* }
iso=$(basename "$rel_path")
echo "$iso" > iso-name.txt
echo "    $iso ($((want_size/1024/1024)) MB)"

if [[ ! -f "$iso" || "$(stat -c%s "$iso")" != "$want_size" ]]; then
    echo "==> downloading"
    for attempt in 1 2 3 4 5; do
        # --no-progress-meter keeps build logs readable; errors still show
        curl --no-progress-meter -L -C - --retry 5 --retry-delay 2 \
             -o "$iso" "$BASE/$rel_path" || true
        [[ "$(stat -c%s "$iso" 2>/dev/null || echo 0)" == "$want_size" ]] && break
        echo "    incomplete, retrying ($attempt)"
    done
fi
[[ "$(stat -c%s "$iso")" == "$want_size" ]] || { echo "download incomplete"; exit 1; }

echo "==> verifying SHA512"
curl -sS --max-time 60 -o DIGESTS "$BASE/$rel_path.DIGESTS"
want=$(grep -A1 '^# SHA512 HASH$' DIGESTS | grep "  $iso\$" | head -1 | awk '{print $1}')
got=$(sha512sum "$iso" | awk '{print $1}')
[[ -n "$want" && "$want" == "$got" ]] || { echo "SHA512 MISMATCH — refusing to continue"; exit 1; }
echo "    verified"

# --- unpack ----------------------------------------------------------------
echo "==> extracting the ISO tree"
rm -rf isotree && mkdir -p isotree
xorriso -osirrox on:auto_chmod_on -indev "$iso" -extract / isotree >/dev/null 2>&1
chmod -R u+w isotree
rm -f isotree/boot.catalog

echo "==> unpacking the live filesystem (fakeroot)"
rm -rf isoroot/squashfs-root
mkdir -p isoroot
# fakeroot.base is the pristine ownership map and is never written again;
# build.sh derives a separate state from it so rebuilds stay reproducible.
fakeroot -s fakeroot.base -- \
    unsquashfs -d isoroot/squashfs-root -processors "$(nproc)" isotree/image.squashfs \
    >/dev/null

echo
echo "==> ready. now run: $HERE/build.sh"
