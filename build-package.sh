#!/bin/bash
# Build on an arm64 Debian host from the configured, board-patched SSD tree.
set -euo pipefail
export ARCH=arm64 LC_ALL=C
cd "${SSD_LINUX:?set SSD_LINUX to the configured SSD kernel source}"
build=${BUILD_NUMBER:?choose a new positive build number}
[[ $build =~ ^[1-9][0-9]*$ ]]
version=$(make -s kernelversion)
[[ $version =~ ^6\.12\.[0-9]+$ ]]
export LOCALVERSION="-$build"
release="$version-rb5009-$build"
grep -Fxq 'CONFIG_LOCALVERSION="-rb5009"' .config
grep -Fxq 'CONFIG_BLK_DEV_INITRD=y' .config
dtbs=arch/arm64/boot/dts/marvell/Makefile
if ! grep -Eq '^[[:space:]]*dtb-\$\(CONFIG_ARCH_MVEBU\).*armada-7040-rb5009\.dtb' "$dtbs"; then
    printf '\ndtb-$(CONFIG_ARCH_MVEBU) += armada-7040-rb5009.dtb\n' >> "$dtbs"
fi
# The upstream kbuild package invokes the initramfs-tools postinst hook.
# Require that tool before configuring our package on a fresh root.
python3 - <<'PY'
from pathlib import Path
p = Path("scripts/package/mkdebian")
s = p.read_text()
anchor = 'Description: Linux kernel, version $version\n'
replacement = 'Depends: initramfs-tools\n' + anchor
if s.count(anchor) != 1:
    raise SystemExit("unexpected mkdebian kernel control stanza")
if replacement not in s:
    p.write_text(s.replace(anchor, replacement))
PY
make -s prepare
actual=$(make -s kernelrelease)
if [[ $actual != "$release" ]]; then
    echo "Expected release $release, got $actual" >&2
    exit 1
fi
pkgversion="$version+rb5009.$build"
export DEB_BUILD_PROFILES='pkg.linux-upstream.nokernelheaders pkg.linux-upstream.nokerneldbg'
make -j"${JOBS:-4}" KDEB_PKGVERSION="$pkgversion" KDEB_CHANGELOG_DIST=trixie bindeb-pkg
deb="../linux-image-${release}_${pkgversion}_arm64.deb"
[[ $(dpkg-deb -f "$deb" Package) == "linux-image-$release" ]]
[[ $(dpkg-deb -f "$deb" Version) == "$pkgversion" ]]
[[ $(dpkg-deb -f "$deb" Architecture) == arm64 ]]
[[ $(dpkg-deb -f "$deb" Depends) == initramfs-tools ]]
members=$(mktemp)
trap 'rm -f "$members"' EXIT
dpkg-deb --fsys-tarfile "$deb" | tar -tf - > "$members"
grep -Fxq "./boot/vmlinuz-$release" "$members"
grep -Fxq "./usr/lib/linux-image-$release/marvell/armada-7040-rb5009.dtb" "$members"
printf 'Verified %s\n' "$(realpath "$deb")"
