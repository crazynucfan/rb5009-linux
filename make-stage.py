#!/usr/bin/env python3
"""Generate the selector initramfs and extract the selected board tree from an inline-data FIT."""
import argparse
import gzip
import hashlib
import lzma
from pathlib import Path
import re
import stat
import struct
from uuid import UUID


def fit_properties(blob):
    magic, size, start, strings, _, _, _, _, names_size, struct_size = struct.unpack_from(">10I", blob)
    if magic != 0xd00dfeed or size != len(blob) or strings+names_size > size or start+struct_size > size:
        raise ValueError("invalid FIT header")
    names = blob[strings:strings+names_size]
    pos, end, path, result = start, start+struct_size, [], {}
    while pos < end:
        token, = struct.unpack_from(">I", blob, pos)
        pos += 4
        if token == 1:
            stop = blob.index(0, pos, end)
            path.append(blob[pos:stop].decode())
            pos = (stop + 4) & ~3
        elif token == 2:
            path.pop()
        elif token == 3:
            length, key = struct.unpack_from(">II", blob, pos)
            pos += 8
            if pos + length > end:
                raise ValueError("property exceeds FIT structure")
            name = names[key:names.index(0, key)].decode()
            result["/".join(path), name] = (pos, length)
            pos = (pos + length + 3) & ~3
        elif token == 9 and not path:
            return result
        elif token != 4:
            raise ValueError("invalid FIT token")
    raise ValueError("unterminated FIT")


def archive(entries):
    data = bytearray()
    for ino, (path, mode, body) in enumerate(entries, 1):
        name = path.encode() + b"\0"
        fields = (ino, mode, 0, 0, 1, 0, len(body), 0, 0, 0, 0, len(name), 0)
        data.extend(b"070701" + b"".join(f"{v:08x}".encode() for v in fields) + name)
        data.extend(bytes(-len(data) % 4))
        data.extend(body)
        data.extend(bytes(-len(data) % 4))
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("fit", "busybox", "fitexec", "out"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--fat-uuid", required=True)
    parser.add_argument("--root-uuid", required=True, type=UUID)
    parser.add_argument("--root-partuuid", required=True, type=UUID)
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Fa-f0-9]{4}-[A-Fa-f0-9]{4}", args.fat_uuid):
        parser.error("expected FAT volume ID XXXX-XXXX")
    if not re.fullmatch(r"[a-zA-Z0-9_.-]+", args.fit.name):
        parser.error("use a plain FIT filename")
    blob = args.fit.read_bytes()
    props = fit_properties(blob)
    def value(node, key):
        start, length = props[node, key]
        return blob[start:start+length]
    def ref(node, key):
        return value(node, key).rstrip(b"\0").decode()
    conf = "/configurations/" + ref("/configurations", "default")
    kernel = "/images/" + ref(conf, "kernel")
    board = "/images/" + ref(conf, "fdt")
    if (conf, "ramdisk") in props or value(kernel, "compression") != b"gzip\0":
        parser.error("expected a gzip arm64 kernel with built-in early drivers and no separate FIT ramdisk")
    offset, length = props[kernel, "data"]
    image = gzip.decompress(value(kernel, "data"))
    if image[56:60] != b"ARMd":
        parser.error("not an arm64 Image")
    config = (f"fit_name={args.fit.name}\nfit_hash={hashlib.sha256(blob).hexdigest()}\n"
              f"offset={offset}\nlength={length}\nimage_sha={hashlib.sha256(image).hexdigest()}\n"
              f"boot_uuid={args.fat_uuid.upper()}\nroot_uuid={args.root_uuid}\nroot_partuuid={args.root_partuuid}\n")
    dirs = [(n, stat.S_IFDIR | 0o755, b"") for n in ("bin","dev","proc","sys","boot")]
    files = [("bin/busybox",args.busybox),("bin/fitexec",args.fitexec),("init",Path(__file__).with_name("init"))]
    entries = dirs + [(n,stat.S_IFREG | 0o755,p.read_bytes()) for n,p in files]
    for cmd in "sh mount umount readlink blkid sha256sum sleep reboot gzip".split():
        entries.append(("bin/"+cmd,stat.S_IFLNK | 0o777,b"busybox"))
    entries.extend([("stage.conf",stat.S_IFREG | 0o444,config.encode()),("TRAILER!!!",0,b"")])
    args.out.mkdir(parents=True,exist_ok=True)
    (args.out/"stage.cpio.xz").write_bytes(lzma.compress(archive(entries), check=lzma.CHECK_CRC32,
        filters=[{"id":lzma.FILTER_LZMA2,"dict_size":1<<20}]))
    (args.out/"board.dtb").write_bytes(value(board, "data"))


if __name__ == "__main__":
    main()
