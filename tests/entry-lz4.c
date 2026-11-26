/* Exercise the same LZ4 decoder that the arm64 entry stub calls. */
#include <stdint.h>
#include <stddef.h>
#include <string.h>

int decode_for_test(const uint8_t *, size_t, uint8_t *, size_t);

int main(void)
{
    uint8_t output[16];
    const uint8_t literal[] = { 0x30, 'a', 'b', 'c' };
    const uint8_t repeat[] = { 0x10, 'x', 0x01, 0x00, 0x50, '1', '2', '3', '4', '5' };
    const uint8_t bad_distance[] = { 0x10, 'x', 0xff, 0xff };
    return !(decode_for_test(literal, sizeof(literal), output, 3) &&
             memcmp(output, "abc", 3) == 0 &&
             decode_for_test(repeat, sizeof(repeat), output, 10) &&
             memcmp(output, "xxxxx12345", 10) == 0 &&
             !decode_for_test(bad_distance, sizeof(bad_distance), output, sizeof(output)) &&
             !decode_for_test(literal, sizeof(literal), output, 2));
}
