# Operator guide

Read this before running commands from the [build and recovery guide](README.md). All host-side builds can be done with the router powered off.

## Quick start

1. Establish the exact model, firmware, slot state, flash geometry and SSD identity. Save the RouterOS backup and text export off-device. Have an independent management path and a recovery host that can see the board in Etherboot.
2. Build the SSD bootstrap from the OpenWrt-patched tree and the NAND selector from a separate pristine Linux tree. Set up the Debian SSD. Run the host tests and boot the selector from RAM over isolated ether1.
3. Rehearse SSD-present and SSD-absent behaviour. Verify each stock RouterOS slot boots before proposing a change to part1. A successful RAM boot alone proves nothing about the contents of either NAND slot.
4. Obtain operator approval at each boundary below. Read and independently identify the stock part1 boot file, rehearse on its RAM copy, and verify the installed file by reading it back before activation.
5. Validate the installed selector with the boot server stopped. Test with and without the SSD. Enable kernel trials and, optionally, SPI acknowledgement only after a known-good Debian boot and a local health check. Retain the known-good package and its initramfs.

## Stop and ask the human

| Before this operation | What the operator must establish or do |
| --- | --- |
| Partition, format or extract a root onto the SSD | Identify the physical disk by capacity, model and serial, and the mounted target by device and UUID. Confirm its contents may be overwritten. |
| Change device mode | Have the operator perform the physical confirmation requested by RouterOS. Follow the model-specific prompt for Reset or power. |
| Swap ether1, reboot, cold-start or remove the SSD | Agree the outage, independent management path and cabling. Power down cleanly, disconnect **all** power sources, including PoE, before removing the root disk. |
| Repartition NAND | Confirm a usable off-device backup, tested Etherboot access and acceptance of the reformat. Repartitioning can destroy the installed system. |
| Clone using RouterOS `copy-to` | Read back the running source and named destination from RouterOS. Obtain approval to overwrite the destination. Boot-test the recovery slot. |
| Serve the write-capable maintenance ELF | It starts the part1 YAFFS write automatically on boot. Obtain approval **before serving it**. Show the board map, stock backup, geometry, read-only pass and exact rehearsed selector digest. Keep power stable through readback. |
| Activate a slot or change fallback | Show active/running flags, target and fallback policy. Check them again after activation and after the next boot. |
| Enroll automatic SPI acknowledgement or run a manual apply | Show the saved 4 KiB NOR record, offline candidate, field and CRC differences, and both digests. Enrollment permits future erases on trial and blessed handoffs. A power failure during erase/program can corrupt firmware settings. |
| Roll back via a flash rewrite or Netinstall | Agree the target, backup, and configuration to restore. Netinstall reformats the system drive. |

Stop on a missing prerequisite, unexpected digest, changed board map, read or ECC error, or unavailable operator. Treat an unanswered prompt as a stop. A tool or agent reporting success cannot substitute for the readback.

## Inputs

| Input | Source or meaning |
| --- | --- |
| `kit`, `WORK`, `SOURCES` | Absolute path to this checkout, separate empty Linux work directory, and directory containing the two verified source archives. Use a case-sensitive Linux filesystem for building. |
| `SSD_LINUX`, `STAGE_LINUX`, `OPENWRT` | Separate extracted trees created by the README. Only the SSD tree receives OpenWrt and optional routing patches. |
| `ARCH`, `CROSS_COMPILE` | arm64. The examples assume native arm64 Debian. A cross toolchain for the selector needs a static arm64 libc. |
| `BUSYBOX`, `YAFUT` | Absolute paths to static **arm64 Linux** executables. Check with `file` and `readelf -l`. Check the required BusyBox applets listed in the build guide. |
| `FAT_UUID`, `ROOT_UUID`, `ROOT_PARTUUID` | FAT volume ID, ext4 filesystem UUID and GPT partition UUID of that same disk’s second partition. The ext4 volume label for the trial loader is `rb5009-root`. |
| `VENDOR_KERNEL_SHA256` | SHA-256 of the stock boot file from the independent, matching official RouterOS arm64 package. A digest calculated solely from the NAND readback cannot identify the vendor file independently. |
| `READ_IMAGE`, `TESTED_SHA256` | Absolute path to the guarded read-only maintenance kernel Image, and digest of the exact selector ELF tested via Etherboot. Record these separately from the write-capable maintenance ELF. |
| `RB5009_SLOT_ACK`, `RB5009_NETWORK_PATCHES` | Set to 1 to build SPI acknowledgement support or optional routing patches respectively. Both default to 0. SPI writes additionally require separate enrollment. |
| `BUILD_NUMBER`, `JOBS` | New positive integer for each distinct kernel build from a source version, and optional build parallelism. Preserve release uniqueness across upgrades. |
| Enrollment JSON | Use the installed bootstrap’s exact `uname -r`, the root PARTUUID and before/after SHA-256 values from **this** board’s offline plan. Keep each board’s record private. |

## File index

| Files | Role |
| --- | --- |
| [ssd.config](ssd.config), [slot-ack.config](slot-ack.config), [build-package.sh](build-package.sh) | SSD bootstrap, optional NOR support, and versioned Debian package build |
| [stage.config](stage.config), [entry.c](entry.c), [pack.py](pack.py), [partition-marker.py](partition-marker.py) | Small NAND-stage configuration, entry code and ELF packaging |
| [init](init), [fitexec.c](fitexec.c), [make-stage.py](make-stage.py) | USB identity and FIT verification, kernel extraction and handoff |
| [slot-dtb.py](slot-dtb.py), [guard.py](guard.py), [rom-guard.py](rom-guard.py) | Scope the maintenance DTB to part1 Boot and constrain the read-only kernel |
| [make-maintenance.py](make-maintenance.py), [maintenance-init](maintenance-init), [replace-kernel.sh](replace-kernel.sh) | Headless NAND readback, in-memory replacement rehearsal and attended installation |
| [inspect-slot.py](inspect-slot.py), [trial/slot-ack.py](trial/slot-ack.py) | Decode a local RouterBOOT settings record, plan and verify slot acknowledgement |
| [trial](trial/), [local-health.example](trial/local-health.example) | Package hooks, systemd loader and blesser, and configurable local acceptance check |
| [Network notes and patches](network/README.md) | CAKE, DSA-aware RSS, SFP and observability |
| [tests](tests/), [LICENSE](LICENSE) | Offline regression checks and license scope |

## Console and recovery

The RB5009UG+S+IN has no external serial console listed in its specifications. The kernel command line uses `ttyS0,115200`. For a board with a documented and accessible UART, capture serial output from power-on to distinguish RouterBOOT, the selector, the bootstrap and the trial. Verify the exact PCB pinout and logic voltage before attaching a voltage-compatible UART adapter. Leave its power lead disconnected. Guessing pad assignments or using an RS-232 cable can damage the board. [MikroTik hardware specifications](https://mikrotik.com/product/rb5009ug_s_in)

Without serial, use independent LAN management, an isolated Etherboot capture, the readback log on FAT and the fresh Linux boot ID or RouterOS slot flags. LEDs alone cannot identify a successful handoff. Netinstall requires a functioning Etherboot path. Establish that the recovery host can detect the board before modifying NAND. Netinstall cannot repair every firmware or hardware failure. [MikroTik Netinstall recovery](https://manual.mikrotik.com/docs/getting-started/installation-and-upgrade/netinstall/)

## Offline checks

From the checkout on a build host, run the following. The C test exercises the decoder used in the entry stub. The Python tests exercise package staging, rollback and local health decisions with hardware operations mocked. Neither requires root or access to a router.

```sh
testdir=$(mktemp -d)
cc -DLOADER_TEST entry.c tests/entry-lz4.c -o "$testdir/entry-lz4"
"$testdir/entry-lz4"
python3 -B -m unittest discover -s tests -p 'test_*.py'
```
