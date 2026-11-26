#define _GNU_SOURCE
#include <fcntl.h>
#include <linux/kexec.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/reboot.h>
#include <sys/syscall.h>
#include <unistd.h>

static void fail(const char *where) { perror(where); exit(1); }
int main(int argc, char **argv)
{
    if (argc == 5 && strcmp(argv[1], "extract") == 0) {
        int fd = open(argv[2], O_RDONLY);
        size_t left = strtoul(argv[4], NULL, 10);
        if (fd < 0 || lseek(fd, strtol(argv[3], NULL, 10), SEEK_SET) < 0) fail("open FIT");
        char buf[65536];
        while (left) {
            ssize_t n = read(fd, buf, left < sizeof(buf) ? left : sizeof(buf));
            if (n <= 0) fail("short FIT");
            for (ssize_t done = 0; done < n;) {
                ssize_t out = write(STDOUT_FILENO, buf + done, n - done);
                if (out <= 0) fail("write");
                done += out;
            }
            left -= n;
        }
        return 0;
    }
    if (argc == 3 && strcmp(argv[1], "load") == 0) {
        int fd = open("/Image", O_RDONLY);
        if (fd < 0 || syscall(SYS_kexec_file_load, fd, -1, strlen(argv[2]) + 1, argv[2], KEXEC_FILE_NO_INITRAMFS) != 0) fail("kexec_file_load");
        return 0;
    }
    if (argc == 2 && strcmp(argv[1], "boot") == 0) {
        if (reboot(RB_KEXEC) != 0) fail("kexec reboot");
        return 0;
    }
    return 2;
}
