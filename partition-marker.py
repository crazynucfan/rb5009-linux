#!/usr/bin/env python3
"""Add an empty, non-allocated partnand ELF section to a bench control image."""
import argparse
from pathlib import Path
import struct

header = struct.Struct('<16sHHIQQQIHHHHHH')
section = struct.Struct('<IIQQQQIIQQ')
program = struct.Struct('<IIQQQQQQ')


def add_marker(original):
    h = list(header.unpack_from(original))
    if (h[0][:7], h[1], h[2], h[4], h[9], h[10], h[11]) != (
            b'\x7fELF\x02\x01\x01', 2, 183, 0x1100000, program.size, 1, section.size):
        raise ValueError('unsupported RAM-loader ELF')
    if h[6] + h[12] * section.size != len(original):
        raise ValueError('expected section table at the end')
    rows = [list(section.unpack_from(original, h[6] + i * section.size)) for i in range(h[12])]
    names = rows[h[13]]
    old = original[names[4]:names[4] + names[5]]
    layouts = (b'\0.text\0.rodata\0.shstrtab\0', b'\0.symtab\0.strtab\0.shstrtab\0.data\0')
    if old not in layouts or names[1] != 3:
        raise ValueError('unexpected section names')
    load = program.unpack_from(original, h[5])
    if load[0] != 1 or load[2] + load[5] > names[4] or names[4] + names[5] > h[6]:
        raise ValueError('section names overlap loadable bytes or section table')
    label = b'partnand\0'
    data = bytearray(original[:names[4]] + old + label)
    names[5] += len(label)
    rows.append([len(old), 1, 0, 0, names[4], 0, 0, 0, 1, 0])
    data.extend(bytes(-len(data) % 8))
    h[6], h[12] = len(data), len(rows)
    data.extend(b''.join(section.pack(*row) for row in rows))
    header.pack_into(data, 0, *h)
    start, end = load[2], load[2] + load[5]
    assert data[start:end] == original[start:end]
    return data


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('control', type=Path)
    p.add_argument('output', type=Path)
    a = p.parse_args()
    if a.control.resolve() == a.output.resolve():
        p.error('use a separate output')
    a.output.write_bytes(add_marker(a.control.read_bytes()))
