#include <stddef.h>
#include <stdint.h>

static int decode_lz4(const uint8_t *src, size_t input_size,
                      uint8_t *dest, size_t output_size);

#ifndef LOADER_TEST
struct boot_data {
    uint32_t magic;
    uint32_t compressed_size;
    uint32_t image_size;
    uint32_t ramdisk_offset;
    uint32_t ramdisk_size;
    uint32_t dtb_offset;
    uint32_t dtb_size;
};

__attribute__((naked, used)) void _start(void)
{
    __asm__("msr daifset, #15\n"
            "adr x1, .Lprobe_vectors\n"
            "mrs x2, CurrentEL\n"
            "cmp x2, #8\n"
            "b.eq 1f\n"
            "cmp x2, #4\n"
            "b.ne 2f\n"
            "msr vbar_el1, x1\n"
            "b 2f\n"
            "1: msr vbar_el2, x1\n"
            "2: isb\n"
            "adr x1, 3f\n"
            "3: and x1, x1, #-4096\n"
            "add x1, x1, #65536\n"
            "mov sp, x1\n"
            "mov x0, x1\n"
            "b boot\n"
            ".balign 2048\n"
            ".Lprobe_vectors:\n"
            ".rept 16\n"
            "b .Lprobe_exception\n"
            ".space 124\n"
            ".endr\n"
            ".Lprobe_exception:\n"
            "mrs x10, cntfrq_el0\n"
            "mov x11, #7\n"
            "mul x10, x10, x11\n"
            "isb\n"
            "mrs x11, cntpct_el0\n"
            "4: isb\n"
            "mrs x12, cntpct_el0\n"
            "sub x12, x12, x11\n"
            "cmp x12, x10\n"
            "b.lo 4b\n"
            "mov w0, #9\n"
            "movk w0, #0x8400, lsl #16\n"
            "dsb sy\n"
            "smc #0\n"
            "5: wfi\n"
            "b 5b\n");
}

__attribute__((noreturn)) static void reset(void)
{
    __asm__ volatile("mov w0, #9\n"
                     "movk w0, #0x8400, lsl #16\n"
                     "dsb sy\n"
                     "smc #0\n"
                     "1: wfi\n"
                     "b 1b\n" ::: "x0", "memory");
    __builtin_unreachable();
}

static void clean_range(uintptr_t address, size_t length)
{
    uintptr_t ctr;
    __asm__("mrs %0, ctr_el0" : "=r"(ctr));
    const size_t line = 4U << ((ctr >> 16) & 15);
    const uintptr_t limit = address + length;
    for (uintptr_t pos = address & ~(line - 1); pos < limit; pos += line)
        __asm__ volatile("dc cvac, %0" :: "r"(pos) : "memory");
}

#ifdef LOAD_CHECKPOINT
static void wait_seconds(unsigned seconds)
{
    uintptr_t hz, start, now;
    __asm__ volatile("mrs %0, cntfrq_el0" : "=r"(hz));
    __asm__ volatile("isb; mrs %0, cntpct_el0" : "=r"(start));
    do {
        __asm__ volatile("isb; mrs %0, cntpct_el0" : "=r"(now));
    } while (now - start < hz * seconds);
}
#endif

__attribute__((used, noreturn)) static void boot(const struct boot_data *data)
{
    const uint8_t *payload = (const uint8_t *)data;
    uint8_t *const kernel = (uint8_t *)0x08000000;
    if (data->magic != 0x42353039 || data->compressed_size > 32 * 1024 * 1024 ||
        data->image_size < 64 || data->image_size > 64 * 1024 * 1024 ||
        data->dtb_size > 2 * 1024 * 1024 ||
        !decode_lz4(payload + sizeof(*data), data->compressed_size, kernel, data->image_size) ||
        *(const uint32_t *)(kernel + 0x38) != 0x644d5241)
        reset();

    const uintptr_t dtb = (uintptr_t)(payload + data->dtb_offset);
    clean_range((uintptr_t)kernel, data->image_size);
    clean_range(dtb, data->dtb_size);
    clean_range((uintptr_t)(payload + data->ramdisk_offset), data->ramdisk_size);
#ifdef LOAD_CHECKPOINT
    wait_seconds(20);
    reset();
#endif
    __asm__ volatile("dsb sy\n"
                     "ic iallu\n"
                     "dsb sy\n"
                     "isb\n"
                     "mrs x4, CurrentEL\n"
                     "cmp x4, #8\n"
                     "b.eq 2f\n"
                     "cmp x4, #4\n"
                     "b.ne 3f\n"
                     "mrs x4, sctlr_el1\n"
                     "bic x4, x4, #1\n"
                     "bic x4, x4, #4\n"
                     "bic x4, x4, #4096\n"
                     "msr sctlr_el1, x4\n"
                     "b 4f\n"
                     "2: mrs x4, sctlr_el2\n"
                     "bic x4, x4, #1\n"
                     "bic x4, x4, #4\n"
                     "bic x4, x4, #4096\n"
                     "msr sctlr_el2, x4\n"
                     "b 4f\n"
                     "3: mov w0, #9\n"
                     "movk w0, #0x8400, lsl #16\n"
                     "smc #0\n"
                     "b 3b\n"
                     "4: isb\n"
                     "mov x0, %x[dtb]\n"
                     "mov x1, xzr\n"
                     "mov x2, xzr\n"
                     "mov x3, xzr\n"
                     "br %x[kernel]\n"
                     :: [dtb] "r"(dtb), [kernel] "r"((uintptr_t)kernel)
                     : "x0", "x1", "x2", "x3", "x4", "cc", "memory");
    __builtin_unreachable();
}
#endif

static int decode_lz4(const uint8_t *src, size_t input_size,
                      uint8_t *dest, size_t output_size)
{
    const uint8_t *end = src + input_size;
    uint8_t *const out_end = dest + output_size;
    uint8_t *out = dest;
    while (src < end) {
        unsigned token = *src++;
        size_t literals = token >> 4;
        if (literals == 15) {
            unsigned octet;
            do {
                if (src == end)
                    return 0;
                octet = *src++;
                literals += octet;
            } while (octet == 255);
        }
        if (literals > (size_t)(end - src) || literals > (size_t)(out_end - out))
            return 0;
        while (literals--)
            *out++ = *src++;
        if (src == end)
            return out == out_end;
        if (end - src < 2)
            return 0;
        unsigned distance = src[0] | (src[1] << 8);
        src += 2;
        if (!distance || distance > (size_t)(out - dest))
            return 0;
        size_t match = 4 + (token & 15);
        if (match == 19) {
            unsigned octet;
            do {
                if (src == end)
                    return 0;
                octet = *src++;
                match += octet;
            } while (octet == 255);
        }
        if (match > (size_t)(out_end - out))
            return 0;
        const uint8_t *prev = out - distance;
        while (match--)
            *out++ = *prev++;
    }
    return 0;
}

#ifdef LOADER_TEST
int decode_for_test(const uint8_t *src, size_t input_size,
                    uint8_t *dest, size_t output_size)
{
    return decode_lz4(src, input_size, dest, output_size);
}
#endif
