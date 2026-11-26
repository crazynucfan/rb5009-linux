#!/usr/bin/env python3
"""Read an RB5009 little-endian RouterBOOT Soft record captured from the named soft_config partition."""

import argparse
import struct
import zlib


def decode(data):
    if len(data) != 4096 or data[:4] != b"Soft":
        raise ValueError("expected one 4096-byte RB5009 Soft record")
    expected, = struct.unpack_from("<I", data, 4)
    if zlib.crc32(data[:4] + bytes(4) + data[8:]) != expected:
        raise ValueError("invalid settings CRC32")
    fields = {}
    pos = 8
    while pos + 4 <= len(data):
        tag, length = struct.unpack_from("<HH", data, pos)
        pos += 4
        if (tag, length) == (0, 0):
            return fields
        if not tag or not length or length % 4 or pos + length > len(data) or tag in fields:
            raise ValueError("malformed or duplicate settings field")
        fields[tag] = data[pos:pos + length]
        pos += length
    raise ValueError("missing record terminator")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=argparse.FileType("rb"), help="saved record or - for standard input")
    args = parser.parse_args()
    try:
        fields = decode(args.snapshot.read(4097))
        slot = fields.get(0x17, b"")
        if len(slot) != 4:
            raise ValueError("missing four-byte active partition field")
    except ValueError as error:
        parser.exit(1, f"{error}\n")
    print(f"Stored partition index (0x17): {int.from_bytes(slot, 'little')}")
    print(f"Explicit fallback map field (0x19): {'present' if 0x19 in fields else 'absent'}")
