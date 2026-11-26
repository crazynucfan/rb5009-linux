#!/usr/bin/env python3
"""Build an attended USB-backed readback or installation initramfs for Etherboot."""
import argparse
import hashlib
import lzma
from pathlib import Path
import runpy
import stat
from uuid import UUID
import re

here = Path(__file__).resolve().parent
p = argparse.ArgumentParser(description=__doc__)
for name in ("mode",):
    p.add_argument(name, choices=["read", "install"])
for name in ("busybox","yafut","output"):
    p.add_argument(name,type=Path)
p.add_argument("--fat-uuid", required=True)
p.add_argument("--root-uuid", required=True, type=UUID)
p.add_argument("--stock-sha256", required=True)
p.add_argument("--selector", type=Path)
args=p.parse_args()
if not re.fullmatch(r"[A-Fa-f0-9]{4}-[A-Fa-f0-9]{4}",args.fat_uuid) or not re.fullmatch(r"[a-f0-9]{64}",args.stock_sha256):
    p.error("invalid filesystem ID or stock digest")
if (args.mode == "install") != bool(args.selector):
    p.error("provide the exact tested selector only for the install pass")
entries=[(name,stat.S_IFDIR|0o755,b"") for name in ("bin","dev","sys","proc","tmp","boot")]
for name,path in [("init",here/"maintenance-init"),("bin/busybox",args.busybox),("bin/yafut",args.yafut),("bin/replace-kernel",here/"replace-kernel.sh")]:
    entries.append((name,stat.S_IFREG|0o755,path.read_bytes()))
for cmd in "sh sleep reboot mount umount readlink blkid sha256sum cat cut tr grep awk wc mktemp cmp".split():
    entries.append(("bin/"+cmd,stat.S_IFLNK|0o777,b"busybox"))
settings=f"mode={args.mode}\nfat_uuid={args.fat_uuid.upper()}\nroot_uuid={args.root_uuid}\nstock_hash={args.stock_sha256}\n"
if args.selector:
    image=args.selector.read_bytes()
    entries.append(("selector",stat.S_IFREG|0o555,image))
    settings+=f"candidate_hash={hashlib.sha256(image).hexdigest()}\n"
entries.extend([("maintenance.conf",stat.S_IFREG|0o444,settings.encode()),("TRAILER!!!",0,b"")])
archive=runpy.run_path(str(here/"make-stage.py"))["archive"]
args.output.write_bytes(lzma.compress(archive(entries),check=lzma.CHECK_CRC32,
    filters=[{"id":lzma.FILTER_LZMA2,"dict_size":1<<20}]))
