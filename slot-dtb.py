#!/usr/bin/env python3
"""Expose one verified Boot slice for an attended RAM maintenance image."""
import argparse
from pathlib import Path
import subprocess
import tempfile

p = argparse.ArgumentParser(description=__doc__)
p.add_argument("board", type=Path)
p.add_argument("output", type=Path)
p.add_argument("--writable-part1", action="store_true")
args = p.parse_args()
if args.board.resolve() == args.output.resolve():
    p.error("use a separate output DTB")
chip = "/cp0/config-space@f2000000/nand-controller@720000/nand@0"
parts = chip + "/partitions"
with tempfile.TemporaryDirectory() as tmp:
    work = Path(tmp)/"board.dtb"
    work.write_bytes(args.board.read_bytes())
    def get(*a):
        return subprocess.check_output(["fdtget", *a],text=True).strip()
    def put(*a):
        subprocess.run(["fdtput", *a],check=True)
    if "mikrotik,rb5009" not in get(work, "/", "compatible").lower():
        p.error("board DTB is not an RB5009")
    if "nand-on-flash-bbt" in get("-p",work,chip).splitlines():
        put("-d",work,chip,"nand-on-flash-bbt")
    if get(work,parts,"compatible") != "fixed-partitions":
        p.error("unexpected NAND partition binding")
    for child in get("-l",work,parts).splitlines():
        put("-r",work,parts+"/"+child)
    slot=parts+"/partition@20000000"
    put("-c",work,slot)
    put("-t","s",work,slot,"label","rb5009-part1-boot")
    put("-t","x",work,slot,"reg","20000000","800000")
    if not args.writable_part1:
        put(work,slot,"read-only")
    args.output.write_bytes(work.read_bytes())
