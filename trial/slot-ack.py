#!/usr/bin/env python3
"""Attended RB5009 slot-selection rehearsal. Check, re-arm and verify an explicitly enrolled dual-boot router."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import struct
import subprocess
import sys
import zlib

SIZE = 4096
SPI_OFFSET = 0xC0000
TRIAL = Path("/var/lib/rb5009/kernel-trial")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def candidate(before):
    require(len(before) == SIZE and before[:4] == b"Soft", "unexpected Soft record")
    crc_input = before[:4] + bytes(4) + before[8:]
    require(zlib.crc32(crc_input) == struct.unpack_from("<I", before, 4)[0], "invalid original CRC")
    offsets = {}
    pos = 8
    while pos + 4 <= SIZE:
        tag, length = struct.unpack_from("<HH", before, pos)
        pos += 4
        if tag == length == 0:
            break
        require(tag and length and length % 4 == 0 and pos + length <= SIZE
                and tag not in offsets, "invalid or duplicate Soft record field")
        offsets[tag] = (pos, length)
        pos += length
    else:
        raise ValueError("missing Soft record terminator")
    offset, length = offsets.get(0x17, (0, 0))
    require(length == 4 and before[offset:offset+4] == bytes(4), "expected slot field 0x17 to contain zero")
    result = bytearray(before)
    result[offset] = 1
    result[4:8] = bytes(4)
    struct.pack_into("<I", result, 4, zlib.crc32(result))
    return bytes(result)


def check_boot(boot_id):
    require(Path("/proc/sys/kernel/random/boot_id").read_text().strip() == boot_id, "boot ID changed")
    compatible = Path("/sys/firmware/devicetree/base/compatible").read_bytes().split(b"\0")
    require(b"mikrotik,rb5009" in compatible, "unexpected board")
    running = os.uname().release
    require(re.fullmatch(r"6\.12\.\d+-rb5009-\d+", running), "unexpected kernel")
    state = json.loads((TRIAL / "state.json").read_text())
    expected = dict(good=running, trial="", tries=0, launched="", token="", strikes=0)
    require(state == expected, "SSD trial state is not settled on the running kernel")
    journal = subprocess.check_output(["journalctl", "-b", "-u", "rb5009-kexec-bless.service",
                                       "--no-pager", "-o", "cat"], text=True)
    require(f"blessed {running}" in journal.splitlines(), "no successful blessing on this boot")
    root = subprocess.check_output(["findmnt", "-n", "-o", "FSTYPE,LABEL", "-T", "/"], text=True)
    require(root.split() == ["ext4", "rb5009-root"], "unexpected root filesystem")


def target():
    matches = [p for p in Path("/sys/class/mtd").iterdir()
               if re.fullmatch(r"mtd[0-9]+", p.name)
               and (p/"name").read_text().strip() == "soft_config"]
    require(len(matches) == 1, "expected exactly one soft_config partition")
    mtd = matches[0]
    require((mtd/"type").read_text().strip() == "nor", "expected SPI NOR")
    for key, expected in dict(size=SIZE, offset=SPI_OFFSET, erasesize=SIZE,
                              writesize=1, numeraseregions=0).items():
        require(int((mtd/key).read_text(), 0) == expected, f"unexpected MTD {key}")
    require(int((mtd/"flags").read_text(), 0) & 0x400, "MTD partition is read-only")
    major, minor = map(int, (mtd/"dev").read_text().split(":"))
    require(major == 90 and minor % 2 == 0, "unexpected MTD character device")
    return mtd.name, major, minor


def open_mtd(device, writable):
    name, major, minor = device
    path = "/dev/" + name + ("" if writable else "ro")
    fd = os.open(path, (os.O_RDWR if writable else os.O_RDONLY) | os.O_NOFOLLOW)
    info = os.fstat(fd)
    if not stat.S_ISCHR(info.st_mode) or info.st_rdev != os.makedev(major, minor + int(not writable)):
        os.close(fd)
        raise ValueError("MTD character device identity mismatch")
    return os.fdopen(fd, "r+b" if writable else "rb", buffering=0)


def hardware(args):
    # Hold the same lock used by the package hooks, loader and blesser.
    with (TRIAL/"lock").open("rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        check_boot(args.boot_id)
        update(args.command, args.before_sha, args.after_sha)


def update(command, before_sha, after_sha):
    device = target()
    with open_mtd(device, False) as reader:
        before = reader.read(SIZE)
    if command in ("trial-handoff", "blessed-handoff") and digest(before) == after_sha:
        print("Slot 1 already armed; verified enrolled record", flush=True)
        return
    require(digest(before) == before_sha, "live record differs from off-router backup")
    after = candidate(before)
    require(digest(after) == after_sha, "candidate differs from reviewed offline image")
    if command == "check":
        print(f"Read-only preflight passed. Slot 0; candidate SHA-256 {digest(after)}")
        return
    require(command in ("apply", "trial-handoff", "blessed-handoff"), "hardware write requires explicit apply")
    # Linux arm64 UAPI MEMERASE = _IOW('M', 2, struct erase_info_user).
    # Offset zero is relative to the verified 4 KiB child partition.
    require(os.uname().machine == "aarch64" and sys.byteorder == "little", "unexpected MTD userspace ABI")
    with open_mtd(device, True) as writer:
        require(os.pread(writer.fileno(), SIZE, 0) == before, "record changed before erase")
        print("Beginning one SPI erase/program operation. Keep power connected.", flush=True)
        fcntl.ioctl(writer.fileno(), 0x40084D02, struct.pack("=II", 0, SIZE))
        require(os.pwrite(writer.fileno(), after, 0) == SIZE, "short SPI program")
    with open_mtd(device, False) as reader:
        require(reader.read(SIZE) == after, "SPI readback differs from the reviewed image")
    print(f"Readback verified. Slot 1; SHA-256 {digest(after)}. Router remains running.")


def handoff(command, token):
    # The loader or blesser holds the trial lock throughout this operation.
    config = json.loads(Path("/etc/rb5009/trial-slot.json").read_text())
    cmdline = Path("/proc/cmdline").read_text().split()
    require("root=PARTUUID=" + config["root_partuuid"] in cmdline, "unexpected SSD")
    compatible = Path("/sys/firmware/devicetree/base/compatible").read_bytes().split(b"\0")
    require(b"mikrotik,rb5009" in compatible, "unexpected board")
    require(re.fullmatch("[a-f0-9]{32}", token), "invalid handoff token")
    state = json.loads((TRIAL / "state.json").read_text())
    if command == "trial-handoff":
        require(cmdline.count("rb5009.loader") == 1 and
                os.uname().release == config["bootstrap_release"], "unexpected bootstrap")
        require(Path("/sys/kernel/kexec_loaded").read_text().strip() == "1", "no loaded kernel")
        require(token == state["token"] and state["trial"] and
                state["launched"] == state["trial"] and state["good"] != state["trial"],
                "no charged trial launch")
    else:
        require("rb5009.loader" not in cmdline and "rb5009.trial_id=" + token in cmdline
                and "rb5009.slot_handoff=" + token in cmdline, "unexpected handoff")
        require(state["good"] == os.uname().release and not state["launched"]
                and not state["token"] and state["strikes"] == 0, "kernel not blessed")
    update(command, config["before_sha"], config["after_sha"])


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    commands = cli.add_subparsers(dest="command", required=True)
    plan = commands.add_parser("plan", help="make a new regular-file candidate on the workstation")
    plan.add_argument("backup", type=Path)
    plan.add_argument("output", type=Path)
    for name in ("check", "apply"):
        cmd = commands.add_parser(name)
        cmd.add_argument("--boot-id", required=True)
        cmd.add_argument("--before-sha", required=True)
        cmd.add_argument("--after-sha", required=True)
    for name in ("trial-handoff", "blessed-handoff"):
        commands.add_parser(name).add_argument("token")
    args = cli.parse_args()
    if args.command == "plan":
        require(args.backup.is_file(), "expected a saved regular-file backup")
        before = args.backup.read_bytes()
        after = candidate(before)
        with args.output.open("xb") as f:
            f.write(after)
        print(f"Original SHA-256  {digest(before)}\nCandidate SHA-256 {digest(after)}")
    elif args.command in ("trial-handoff", "blessed-handoff"):
        handoff(args.command, args.token)
    else:
        hardware(args)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(f"Stopped: {error}")
