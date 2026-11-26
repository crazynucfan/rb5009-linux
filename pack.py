#!/usr/bin/env python3
"""Encode a source-built entry stub, arm64 Image, device tree and initramfs."""

import argparse
import ctypes
from ctypes.util import find_library
from pathlib import Path
import struct
import subprocess
import tempfile


ELF = struct.Struct('<16sHHIQQQIHHHHHH')
PROGRAM = struct.Struct('<IIQQQQQQ')
SECTION = struct.Struct('<IIQQQQIIQQ')
PAYLOAD = struct.Struct('<7I')
LOAD_ADDRESS = 0x01100000
KERNEL_ADDRESS = 0x08000000
LOADER_OFFSET = 0x10000
PAYLOAD_OFFSET = 0x20000
PAYLOAD_MAGIC = 0x42353039
ETHERBOOT_LIMIT = 16 * 1024 * 1024


def align8(value):
    return (value + 7) & ~7


def compress_kernel(kernel):
    liblz4 = find_library('lz4')
    if not liblz4:
        raise ValueError('liblz4 is required')
    lz4 = ctypes.CDLL(liblz4)
    lz4.LZ4_compressBound.argtypes = [ctypes.c_int]
    lz4.LZ4_compress_HC.argtypes = [
        ctypes.c_char_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    ]
    capacity = lz4.LZ4_compressBound(len(kernel))
    buffer = ctypes.create_string_buffer(capacity)
    size = lz4.LZ4_compress_HC(kernel, buffer, len(kernel), capacity, 12)
    if size <= 0:
        raise ValueError('LZ4 compression failed')
    return buffer.raw[:size]


def pack(obj, kernel, dtb, ramdisk):
    ident, kind, machine, _, _, _, shoff, _, _, _, _, shsize, shnum, shstr = ELF.unpack_from(obj)
    if (ident[:7], kind, machine, shsize) != (b"\x7fELF\x02\x01\x01", 1, 183, SECTION.size):
        raise ValueError("expected a little-endian AArch64 relocatable object")
    sections = [SECTION.unpack_from(obj, shoff + i * shsize) for i in range(shnum)]
    if any(row[1] in (4, 9) for row in sections):
        raise ValueError("entry object has unresolved relocations")
    table = sections[shstr]
    strings = obj[table[4]:table[4] + table[5]]
    code_section, = [row for row in sections if strings[row[0]:].split(b"\0", 1)[0] == b".text"]
    code = obj[code_section[4]:code_section[4] + code_section[5]]
    if not code.startswith(bytes.fromhex("df4f03d5")) or len(code) >= PAYLOAD_OFFSET - LOADER_OFFSET:
        raise ValueError("unexpected entry instruction or loader size")

    text_offset, image_size = struct.unpack_from('<QQ', kernel, 8)
    if kernel[56:60] != b'ARMd' or text_offset != 0 or not 64 <= len(kernel) <= image_size <= 64 * 1024**2:
        raise ValueError('unexpected arm64 kernel Image')
    if not 40 <= len(dtb) <= 2 * 1024**2 or struct.unpack_from('>II', dtb) != (0xd00dfeed, len(dtb)):
        raise ValueError('unexpected flattened device tree')

    if ramdisk:
        # RouterBOOT can relocate the incoming ELF. The entry code expands
        # its LZ4 block to KERNEL_ADDRESS. Place the initrd beyond the full
        # kernel allocation (including BSS) in that same output buffer.
        initrd_offset = (image_size + 4095) & ~4095
        if initrd_offset + len(ramdisk) > 64 * 1024**2:
            raise ValueError('kernel and initrd exceed the RAM loader output limit')
        start = KERNEL_ADDRESS + initrd_offset
        kernel = kernel.ljust(initrd_offset, b'\0') + ramdisk
        with tempfile.TemporaryDirectory() as scratch:
            tree = Path(scratch) / 'board.dtb'
            tree.write_bytes(dtb)
            for key, address in [('start', start), ('end', start + len(ramdisk))]:
                subprocess.run(['fdtput', '-t', 'x', str(tree), '/chosen',
                                'linux,initrd-' + key, '0', f'{address:x}'], check=True)
            dtb = tree.read_bytes()
    names = b"\x00.text\x00.rodata\x00.shstrtab\x00"
    compressed = compress_kernel(kernel)
    dtb_offset = align8(PAYLOAD.size + len(compressed))
    data_end = PAYLOAD_OFFSET + dtb_offset + len(dtb)
    shoff = align8(data_end + len(names))
    size = shoff + 4 * SECTION.size
    if size >= ETHERBOOT_LIMIT:
        raise ValueError("image exceeds the tested Etherboot limit")
    image = bytearray(size)
    ELF.pack_into(image, 0, ident, 2, 183, 1, LOAD_ADDRESS, ELF.size, shoff,
                  0, ELF.size, PROGRAM.size, 1, SECTION.size, 4, 3)
    PROGRAM.pack_into(image, ELF.size, 1, 7, LOADER_OFFSET, LOAD_ADDRESS, LOAD_ADDRESS,
                      data_end - LOADER_OFFSET, data_end - LOADER_OFFSET, LOADER_OFFSET)
    image[LOADER_OFFSET:LOADER_OFFSET+len(code)] = code
    PAYLOAD.pack_into(image, PAYLOAD_OFFSET, PAYLOAD_MAGIC, len(compressed), len(kernel),
                      dtb_offset, 0, dtb_offset, len(dtb))
    pos = PAYLOAD_OFFSET + PAYLOAD.size
    image[pos:pos+len(compressed)] = compressed
    image[PAYLOAD_OFFSET+dtb_offset:data_end] = dtb
    image[data_end:data_end+len(names)] = names
    for index, row in enumerate([
        (1, 1, 6, LOAD_ADDRESS, LOADER_OFFSET, len(code), 0, 0, 4, 0),
        (7, 1, 2, LOAD_ADDRESS + PAYLOAD_OFFSET-LOADER_OFFSET, PAYLOAD_OFFSET,
         data_end-PAYLOAD_OFFSET, 0, 0, 8, 0),
        (15, 3, 0, 0, data_end, len(names), 0, 0, 1, 0)], 1):
        SECTION.pack_into(image, shoff + index*SECTION.size, *row)
    return image


if __name__ == "__main__":
    import runpy
    cli = argparse.ArgumentParser(description="Pack an AArch64 RB5009 stage from source-built inputs")
    for name in ("object", "image", "dtb", "initramfs", "output"):
        cli.add_argument(name, type=Path)
    args = cli.parse_args()
    inputs = [args.object, args.image, args.dtb, args.initramfs]
    if args.output.resolve() in {path.resolve() for path in inputs}:
        cli.error("output must be separate from the inputs")
    elf = pack(*(path.read_bytes() for path in inputs))
    mark = runpy.run_path(str(Path(__file__).with_name("partition-marker.py")))["add_marker"]
    args.output.write_bytes(mark(elf))
