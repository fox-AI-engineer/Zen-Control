#!/usr/bin/env bash
# Build a patched acer-wmi.ko for this exact running Kali kernel.
# This stages output under build/acer-wmi-anv15-52 and does not install it.
set -euo pipefail

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
OUT="$ROOT/build/acer-wmi-anv15-52"
CACHE="$ROOT/build/cache"
PATCH="$ROOT/kernel/acer-wmi-anv15-52-pwm.patch"
KREL=$(uname -r)
BASE_KREL=${KREL%%+*}
LOCALVERSION=${KREL#"$BASE_KREL"}
SRC_PKG=${SRC_PKG:-linux-source-7.1}

mkdir -p "$OUT" "$CACHE"

for tool in bison flex make patch tar xz; do
  if ! command -v "$tool" >/dev/null 2>&1; then
    echo "missing build tool: $tool"
    echo "install build deps: apt-get install bison flex libelf-dev"
    exit 1
  fi
done

if [ ! -e /usr/include/gelf.h ]; then
  echo "missing /usr/include/gelf.h"
  echo "install build deps: apt-get install libelf-dev"
  exit 1
fi

if [ ! -e "/boot/config-$KREL" ]; then
  echo "missing /boot/config-$KREL"
  exit 1
fi

if [ ! -d "/usr/src/linux-headers-$KREL" ]; then
  echo "missing headers: /usr/src/linux-headers-$KREL"
  exit 1
fi

TMP=$(mktemp -d /tmp/zen-acer-wmi-build.XXXXXX)
cleanup() {
  rm -rf "$TMP"
}
trap cleanup EXIT

cd "$TMP"
if ! compgen -G "$CACHE/${SRC_PKG}_*.deb" >/dev/null; then
  (cd "$CACHE" && apt download "$SRC_PKG")
fi
dpkg-deb -x "$CACHE"/${SRC_PKG}_*.deb pkg
tar -xJf pkg/usr/src/linux-source-7.1.tar.xz
cd linux-source-7.1
cp "/boot/config-$KREL" .config
patch -p1 < "$PATCH"
make LOCALVERSION="$LOCALVERSION" olddefconfig
make LOCALVERSION="$LOCALVERSION" modules_prepare
cp "/usr/src/linux-headers-$KREL/Module.symvers" Module.symvers
KBUILD_MODPOST_WARN=1 make LOCALVERSION="$LOCALVERSION" -j"$(nproc)" M=drivers/platform/x86 modules

cp drivers/platform/x86/acer-wmi.ko "$OUT/acer-wmi.ko"
cp drivers/platform/x86/acer-wmi.c "$OUT/acer-wmi.c"
echo "built: $OUT/acer-wmi.ko"
echo "not installed. review before replacing /lib/modules/$KREL/kernel/drivers/platform/x86/acer-wmi.ko.xz"
