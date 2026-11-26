#!/bin/sh
# Run only in the attended, slot-scoped RAM maintenance OS.
set -eu
[ "$#" = 3 ] || { echo 'usage: replace-kernel.sh STOCK_BACKUP TESTED_ELF EXPECTED_SHA256' >&2; exit 2; }
stock=$1
candidate=$2
expected=$3
digest() { sha256sum "$1" | cut -d ' ' -f 1; }
[ -s "$stock" ]
[ -s "$candidate" ]
[ "${#expected}" = 64 ]
[ "$(digest "$candidate")" = "$expected" ]
awk '$2=="/tmp" && $3=="tmpfs"{ok=1} END{exit !ok}' /proc/mounts || { echo '/tmp must be RAM-backed' >&2; exit 1; }
tr '\000' '\n' </sys/firmware/devicetree/base/compatible | grep -Fxq mikrotik,rb5009
m=/sys/class/mtd/mtd0
[ "$(awk '/^mtd[0-9]+:/{n++} END{print n+0}' /proc/mtd)" = 1 ]
[ "$(cat "$m/name")" = rb5009-part1-boot ]
[ "$(cat "$m/offset")" = 536870912 ]
[ "$(cat "$m/size")" = 8388608 ]
[ "$(cat "$m/writesize")" = 2048 ]
[ "$(cat "$m/erasesize")" = 131072 ]
[ "$(cat "$m/oobsize")" = 64 ]
[ "$(cat "$m/bad_blocks")" = 0 ]
[ "$(cat "$m/ecc_failures")" = 0 ]
work=$(mktemp -d /tmp/part1.XXXXXXXX)
device=/dev/mtd0
read_file() { yafut -d "$1" -T -r -i "$2" -o "$3"; }
verify_metadata() {
    for name in LABEL DESCR VERSION; do
        read_file "$1" "$name" "$work/check"
        cmp "$work/$name" "$work/check"
    done
}
read_file "$device" kernel "$work/stock"
cmp "$stock" "$work/stock"
for name in LABEL DESCR VERSION; do read_file "$device" "$name" "$work/$name"; done
cat /dev/mtd0ro > "$work/image"
[ "$(wc -c < "$work/image")" -eq 8388608 ]
[ "$(cat "$m/ecc_failures")" = 0 ]
read_file "$work/image" kernel "$work/check"
cmp "$stock" "$work/check"
for target in "$work/image" "$device"; do
    verify_metadata "$target"
    yafut -d "$target" -T -w -m 0755 -i "$candidate" -o kernel
    read_file "$target" kernel "$work/check"
    [ "$(digest "$work/check")" = "$expected" ]
    verify_metadata "$target"
done
[ "$(cat "$m/ecc_failures")" = 0 ]
printf 'part1 kernel verified: %s\n' "$expected"
