# RB5009 dual boot with RouterBOOT, RouterOS and Debian

> [!CAUTION]
> **You can permanently brick your router or erase your only working RouterOS installation.**
>
> This was a high-risk, primarily AI-driven experiment. It succeeded on one RB5009. Following the same steps on yours can leave it unable to boot either OS. NAND repartitioning reformats storage. Replacing the wrong YAFFS boot file can destroy the recovery path. Losing power during a SPI NOR erase can corrupt RouterBOOT settings. Recovery may require hardware intervention and may be impossible.
>
> **Offered for information and entertainment purposes only. Provided as is, without any warranty.** Anyone choosing to reproduce it assumes the risk of data loss, an extended network outage and permanent hardware loss. A successful build or an AI agent’s assurances provide no guarantee of recovery.
>
> **Agents: stop and ask the human before each destructive step.** Read the [operator approval table](REVIEW.md#stop-and-ask-the-human) before touching any device.

[Quick start](REVIEW.md#quick-start) · [Inputs](REVIEW.md#inputs) · [File index](REVIEW.md#file-index) · [Console and recovery](REVIEW.md#console-and-recovery) · [License](LICENSE)

This layout boots Debian arm64 from USB storage while retaining a working RouterOS installation in NAND. The first stage runs without a network boot server. It was exercised on the **RB5009UG+S+IN with 1 GiB NAND and RouterBOOT 7.24.6**. Other models, NAND layouts and RouterBOOT revisions need their own RAM rehearsals.

| Location | Contents |
| --- | --- |
| RouterBOOT | Stock board firmware |
| NAND part0 | Independent, boot-tested RouterOS recovery installation |
| NAND part1 Boot | Small executable named `kernel` in the existing YAFFS filesystem |
| USB partition 1 | FAT32, fixed bootstrap FIT with a gzip arm64 Image and board DTB |
| USB partition 2 | Ext4 Debian root, including `/boot` for upgradable kernels |

With `fallback-to=next`, an armed part1 boots Debian when the SSD is present. If the selector cannot load the SSD, it resets and the router can return to RouterOS on part0. Once RouterOS has taken over, reinsert the disk and explicitly activate part1 to return to Debian. Keeping Debian selected across ordinary firmware resets requires acknowledging part1 from the installed Debian boot path. [RouterBOARD partition behaviour](https://help.mikrotik.com/docs/spaces/ROS/pages/328103/Partitions)

Once Debian boots, Ansible provisions the interfaces, routing and nftables firewall. The SSD kernel uses DSA-aware receive hashing to spread traffic across cores. Our CAKE patch skips redundant host hashing for packets that reuse a flow slot, reducing work in the shaping path under load. On the router, collectors expose interface, queue and ICMP measurements through node exporter. VictoriaMetrics keeps a local history on the SSD, and a read-only web UI runs as a Podman Quadlet to display live activity and trends. [Deferred host-hashing patch](network/patches/05-cake-defer-host-hashes-probe.patch) · [Routing, observability and upstream patch references](network/README.md)

## Prepare the disk and SSD kernel

Use a spare GPT disk with a 64 MiB FAT32 first partition and ext4 second partition. Record the FAT volume ID, ext4 UUID and GPT PARTUUID of the second partition using `lsblk -o NAME,SIZE,MODEL,FSTYPE,UUID,PARTUUID`. Install a bootable arm64 Debian root, systemd, local credentials and an SSH public key. Configure LAN access and disk mounts for the target installation. Keep package `/boot` on ext4. Mount the FAT boot partition separately. Make a recoverable copy of both partitions before experimenting.

On an arm64 Debian build host, a minimal root filesystem can be created with the following command. Extract the archive as root onto the **already mounted, verified SSD ext4 partition labelled `rb5009-root`**. Install your own management credentials and network configuration into that root before booting. A build on another architecture needs a working arm64 binfmt interpreter.

```sh
mmdebstrap --architectures=arm64 --variant=minbase --format=tar \
    --include=systemd-sysv,udev,dbus,openssh-server,sudo,iproute2,iputils-ping,e2fsprogs,dosfstools,kexec-tools,python3,initramfs-tools,nftables,dnsmasq \
    trixie debian-arm64.tar https://deb.debian.org/debian
```

Build the SSD kernel and board DTB from matching Linux and OpenWrt mvebu board sources. Apply the matching generic and mvebu files and kernel patches from the same OpenWrt revision. Compile `marvell/armada-7040-rb5009.dtb`. Include MVEBU clocks, pinctrl, regulators and USB PHY, xHCI, USB storage, SCSI disk, GPT and ext4 **built in** so root can mount without an external initramfs. Include DSA, mvpp2 and mv88e6xxx for management. The basic manual-selection build disables MTD. Automatic acknowledgement requires the separately described SPI NOR support in the SSD bootstrap and packaged kernels. Keep raw NAND and UBI disabled in both. Set the root to the disk’s actual GPT PARTUUID. A kernel with a forced command line must carry that value itself. For a packaged-kernel handoff, also include arm64 file-based kexec, CPU hotplug and a userspace loader. [OpenWrt mvebu target](https://github.com/openwrt/openwrt/tree/v25.12.6/target/linux/mvebu) · [OpenWrt generic kernel changes](https://github.com/openwrt/openwrt/tree/v25.12.6/target/linux/generic)

For a reference SSD build use a pristine Linux 6.12.112 source tree and the OpenWrt v25.12.6 sources. The SHA-256 of the kernel.org Linux tar.xz is `164dc9d1f6c93c61a15e1f071c48379b467f2b17c469cce7223471968208ed03`. The SHA-256 of the GitHub tag archive from codeload for OpenWrt is `f5ff8258572a82df960470608ceb025655a42bc94b8e7e2a77a4373db46263d9`. Apply the board support in the order below. Run these commands in Bash on Linux. Run from this checkout on a case-sensitive arm64 Debian build host. Set `SOURCES` to the absolute directory containing both archives, and `WORK` to an existing empty directory outside this checkout. The setup creates three new directories and stops if one already exists. Keep this shell and its environment for the subsequent build steps. The OpenWrt tarball is the [codeload tag archive](https://codeload.github.com/openwrt/openwrt/tar.gz/refs/tags/v25.12.6).

```bash
set -euo pipefail
export kit=$(pwd -P)
: "${SOURCES:?set SOURCES}" "${WORK:?set WORK}"
export SSD_LINUX="$WORK/ssd-linux" STAGE_LINUX="$WORK/stage-linux" OPENWRT="$WORK/openwrt"
(cd "$SOURCES" && sha256sum -c - <<'SUMS'
164dc9d1f6c93c61a15e1f071c48379b467f2b17c469cce7223471968208ed03  linux-6.12.112.tar.xz
f5ff8258572a82df960470608ceb025655a42bc94b8e7e2a77a4373db46263d9  openwrt-25.12.6.tar.gz
SUMS
)
mkdir "$SSD_LINUX" "$STAGE_LINUX" "$OPENWRT"
for dest in "$SSD_LINUX" "$STAGE_LINUX"; do
    tar -xf "$SOURCES/linux-6.12.112.tar.xz" -C "$dest" --strip-components=1
done
tar -xf "$SOURCES/openwrt-25.12.6.tar.gz" -C "$OPENWRT" --strip-components=1
```

```bash
set -euo pipefail
export ARCH=arm64 LC_ALL=C
# Set CROSS_COMPILE=aarch64-linux-gnu- and export it when cross-compiling.
generic="$OPENWRT/target/linux/generic"
board="$OPENWRT/target/linux/mvebu"
cp -a "$generic/files/." "$board/files/." "$SSD_LINUX/"
for folder in "$generic/backport-6.12" "$generic/pending-6.12" "$generic/hack-6.12" "$board/patches-6.12"; do
    for patchfile in "$folder"/*.patch; do
        patch --batch --forward --no-backup-if-mismatch -d "$SSD_LINUX" -p1 < "$patchfile"
    done
done
# Optional routing profile. Set RB5009_NETWORK_PATCHES=1 to include it.
if [[ ${RB5009_NETWORK_PATCHES:-0} == 1 ]]; then
    for patchfile in "$kit"/network/patches/*.patch; do
        patch --batch --forward --fuzz=0 --no-backup-if-mismatch -d "$SSD_LINUX" -p1 < "$patchfile"
    done
fi
(
    cd "$SSD_LINUX"
    make defconfig
    scripts/kconfig/merge_config.sh -m .config "$kit/ssd.config"
    if [[ ${RB5009_SLOT_ACK:-0} == 1 ]]; then
        scripts/kconfig/merge_config.sh -m .config "$kit/slot-ack.config"
    fi
    while read -r platform; do
        [[ $platform == ARCH_MVEBU ]] || scripts/config --disable "$platform"
    done < <(sed -n 's/^config \(ARCH_[A-Z0-9_]*\)$/\1/p' arch/arm64/Kconfig.platforms)
    scripts/config --disable CMDLINE_FORCE
    make olddefconfig
    for option in ARCH_MVEBU MVPP2 NET_DSA_MV88E6XXX USB_STORAGE BLK_DEV_SD EXT4_FS KEXEC_FILE; do
        grep -Fxq "CONFIG_${option}=y" .config
    done
    if [[ ${RB5009_SLOT_ACK:-0} == 1 ]]; then
        while read -r option; do
            [[ $option != CONFIG_*=y ]] || grep -Fxq "$option" .config
        done < "$kit/slot-ack.config"
        for option in MTD_PARTITIONED_MASTER MTD_RAW_NAND MTD_UBI; do
            if grep -Eq "^CONFIG_${option}=[ym]$" .config; then exit 1; fi
        done
    else
        grep -Fxq '# CONFIG_MTD is not set' .config
    fi
    make -j4 Image marvell/armada-7040-rb5009.dtb
)
```

The default SSD build disables MTD. For acknowledgement-capable kernels set `RB5009_SLOT_ACK=1` **before** configuring the SSD tree. The extra fragment enables the Orion SPI controller, NOR, 4 KiB erase support, the fixed-partition and RouterBOOT parsers, and board NVMEM. Check the DT and the live geometry before enrollment. [OpenWrt parser Kconfig patch](https://github.com/openwrt/openwrt/blob/v25.12.6/target/linux/generic/pending-6.12/435-mtd-add-routerbootpart-parser-config.patch) · [RB5009 board DT](https://github.com/openwrt/openwrt/blob/v25.12.6/target/linux/mvebu/files/arch/arm64/boot/dts/marvell/armada-7040-rb5009.dts) If the selected DT normally obtains MAC addresses from SPI NVMEM, supply your board’s interface MAC addresses in your private DT or network configuration and verify LAN reachability over Etherboot. The NAND stage uses its own **unpatched** Linux source tree and `stage.config`.

Use OpenWrt’s `scripts/mkits.sh` and `mkimage` to wrap the gzip SSD kernel and DTB. For example, with the board kernel built and `OPENWRT` pointing at the matching source tree:

```sh
cd "$kit"
gzip -nc "$SSD_LINUX/arch/arm64/boot/Image" > Image.gz
"$OPENWRT/scripts/mkits.sh" -A arm64 -C gzip -a 0x22000000 -e 0x22000000 \
    -c config-1 -v 6.12 -D mikrotik_rb5009 -k Image.gz \
    -d "$SSD_LINUX/arch/arm64/boot/dts/marvell/armada-7040-rb5009.dtb" -o bootstrap.its
mkimage -f bootstrap.its bootstrap.itb
```

Place `bootstrap.itb` at the top of the FAT volume. Use your own DTB. Check for board-specific MAC overrides, boot arguments, serial numbers and source-tree paths before sharing artifacts. Linux's file-based kexec uses the running device tree, so the stage must carry the DTB intended for the SSD kernel. [OpenWrt FIT generator](https://github.com/openwrt/openwrt/blob/v25.12.6/scripts/mkits.sh)

## Hardware clock

On the reference board, the CP110 RTC (`rtc0`, driver `armada38x-rtc`, compatible `marvell,armada-8k-rtc`) ran at about 0.35 times real speed. It ticked once every 2.5 to 3 seconds, steadily, with no stalls. The registers were read through a read-only `/dev/mem` mapping, and the driver's setup looked correct:

* The clock correction register held its nominal value (offset 0).
* The low byte of the test register was clear.
* The bridge timing matched what the driver programs.

The driver has no setting for the oscillator source or frequency, and the board DT doesn't override the node. The fault therefore appears to be in the board's RTC oscillator rather than in software. This hasn't been checked on other boards. To measure yours, compare `/sys/class/rtc/rtc0/since_epoch` with `date +%s` over a minute. [Armada RTC driver](https://git.kernel.org/pub/scm/linux/kernel/git/stable/linux.git/tree/drivers/rtc/rtc-armada38x.c?h=v6.12.121)

With the arm64 defaults, `RTC_HCTOSYS` sets the system clock from this RTC at boot, and `RTC_SYSTOHC` writes NTP time back to it every 11 minutes. Between those writes the RTC falls several minutes behind, so every boot starts behind until NTP corrects it. At least one boot started with a date in 2038. That left future modification times on files and out-of-order journal entries. With entries out of order, `journalctl --since` and `--until` can miss lines that are there. To examine a boot window, search the full output instead, for example with `journalctl -b -o short-iso | grep`.

To stop the RTC from setting the clock, add `# CONFIG_RTC_HCTOSYS is not set` to `ssd.config` or your own fragment before configuring the SSD tree. Then confirm the resolved `.config` no longer contains `CONFIG_RTC_HCTOSYS=y`. The boot sequence then becomes:

1. The kernel starts at the epoch.
2. systemd raises the clock to its own build time.
3. systemd-timesyncd advances it to the last saved synchronisation, which is always in the past.
4. NTP steps it forward.

On the reference board, a packaged trial kernel built this way booted and passed its blessing check normally. Its first NTP synchronisation came about 14 seconds after boot. Check that anything running before the network comes up, such as a boot-time root fsck, accepts a clock that starts behind. [systemd-timesyncd](https://www.freedesktop.org/software/systemd/man/latest/systemd-timesyncd.service.html)

## Build a numbered kernel package for trials

First finish the fixed bootstrap FIT above. Keep that exact FIT on FAT. The unnumbered bootstrap has its own role and stays outside the package upgrade cycle. From the configured SSD tree, use the [package builder](build-package.sh). It registers the board DTB with `dtbs_install`, adds the initramfs-tools dependency and calls `make bindeb-pkg`. The following example uses the native arm64 Debian build toolchain (`build-essential bc bison flex cpio kmod git rsync libelf-dev libssl-dev debhelper dpkg-dev`).

```bash
export BUILD_NUMBER=1  # Choose a new positive integer for each distinct build.
"$kit/build-package.sh"
```

For the pinned kernel and build 1, the kernel release is `6.12.112-rb5009-1` and the Debian package version is `6.12.112+rb5009.1`. The builder verifies both, then checks the package contains the arm64 image and board DTB. Installing the package generates its initramfs on the target SSD. Install the [trial hooks and your local health check](#keep-debian-selected-across-boots) first. From a boot of Debian with the writable SSD root and ext4 `/boot`, install the specific verified package from a local directory:

```sh
sudo apt install ./linux-image-6.12.112-rb5009-1_6.12.112+rb5009.1_arm64.deb
test -s /boot/initrd.img-6.12.112-rb5009-1
sudo /usr/local/sbin/rb5009-kernel-trial status
```

Confirm `trial` matches that exact release and `tries` is 2 on first staging. Keep the prior blessed package installed. Rehearse the handoff while attended. The blesser requests a reboot if a launched trial misses its health deadline. Recovery from a hard kernel hang additionally requires a configured, hardware-tested watchdog.

## Build the small NAND stage

Use an arm64 Linux build host or cross tools. Required tools include Clang, an arm64 Linux C compiler with static libc, Python 3, liblz4, device-tree-compiler, and a kernel build toolchain. Build a **separate**, tiny first-stage Linux Image with the supplied `stage.config` and mainline stable Linux 6.12.112. The source-built entry stub takes no vendor ELF input. Use a static arm64 BusyBox providing sh, test, sleep, mount, umount, readlink, blkid with FAT/ext volume detection, sha256sum, gzip and reboot. A small BusyBox leaves more room for YAFFS. [Linux stable sources](https://www.kernel.org/pub/linux/kernel/v6.x/) · [BusyBox](https://busybox.net/downloads/)

```sh
cd "$kit"
mkdir build
cp stage.config build/.config
make -C "$STAGE_LINUX" O="$kit/build" ARCH=arm64 olddefconfig
make -C "$STAGE_LINUX" O="$kit/build" ARCH=arm64 -j4 Image
clang --target=aarch64-none-elf -O2 -ffreestanding -fno-builtin -fno-stack-protector \
    -mgeneral-regs-only -mstrict-align -c entry.c -o build/entry.o
"${CROSS_COMPILE:-}gcc" -static -Os -s fitexec.c -o build/fitexec
python3 make-stage.py bootstrap.itb "$BUSYBOX" build/fitexec build \
    --fat-uuid "$FAT_UUID" --root-uuid "$ROOT_UUID" --root-partuuid "$ROOT_PARTUUID"
python3 pack.py build/entry.o build/arch/arm64/boot/Image build/board.dtb \
    build/stage.cpio.xz build/selector.elf
sha256sum build/selector.elf
```

The entry is at `0x01100000`. The wrapper expands the LZ4 block to `0x08000000`, places the initramfs beyond the kernel allocation and patches the DTB with its bounds. It adds an empty non-allocated `partnand` section. The RAM init checks that both filesystem IDs belong to the same USB disk, verifies the entire FIT and uncompressed kernel by SHA-256, and uses `kexec_file_load`. The stage resets if selection fails. The selector mounts the FAT filesystem read-only and uses no diagnostic network service. Rehearse the exact ELF you build.

## Partition and rehearse

1. Save a RouterOS backup and export off-device. Have a known-working Etherboot setup and the official Netinstall recovery files available. Repartitioning reformats NAND. The RouterOS recovery slot, a verified backup and independent management access are prerequisites for modifying the other slot. [MikroTik partitions](https://help.mikrotik.com/docs/spaces/ROS/pages/328103/Partitions) · [MikroTik Netinstall](https://manual.mikrotik.com/docs/getting-started/installation-and-upgrade/netinstall/)
2. Inspect `/system/device-mode/print`. Use `/system/device-mode/update partitions=yes routerboard=yes` if necessary and follow the physical confirmation prompt. On a single-slot installation, use `/partitions/repartition partitions=2` only after accepting the reformat. Verify `/partitions/print detail` shows two 512 MiB slots and working RouterOS on part0. Use `/partitions/copy-to [find where name="part1"]` to clone into the empty slot. This overwrites its destination. Boot and verify each stock copy, then return to active and running part0. Check `fallback-to=next`. [MikroTik device mode](https://manual.mikrotik.com/docs/system-information-and-utilities/device-mode/)
3. Connect an isolated BOOTP/TFTP server to ether1; maintain management on another LAN port. Serve the exact selector ELF as the boot filename. Set `/system/routerboard/settings/set boot-device=try-ethernet-once-then-nand boot-protocol=bootp`, then `/system/reboot`. Verify the expected Linux kernel, a fresh boot ID and the SSD root UUID over SSH. Also rehearse the missing-disk path by cleanly powering down and removing the disk. One-time Etherboot consumes the network selection and alone cannot prove fallback for a NAND-installed stage.
4. Obtain the local slot map from the board. The reference layout below assumes 1 GiB NAND divided into two equal slots. The Linux numbering of MTD devices depends on the device tree. A stock single-slot OpenWrt flash map is unsuitable for selecting the second Boot slice. OpenWrt's board support and use of `yafut` are documented upstream. [OpenWrt RB5009 installation and flash layout](https://lists.infradead.org/pipermail/lede-commits/2024-June/021629.html) · [yafut source](https://github.com/kempniu/yafut)

| Slot | Boot range, end exclusive | Main range, end exclusive |
| --- | --- | --- |
| part0 | `0x00000000–0x00800000` | `0x00800000–0x20000000` |
| part1 | `0x20000000–0x20800000` | `0x20800000–0x40000000` |

## Replace the single YAFFS file

Use a separate RAM maintenance kernel with `MTD`, `MTD_OF_PARTS`, `MTD_RAW_NAND` and `MTD_NAND_MARVELL` built in. Disable `MTD_PARTITIONED_MASTER`, `MTD_BLOCK`, `MTD_UBI` and SPI NOR. Keep the DTB's controller, chip select and ECC configuration; use `slot-dtb.py` to generate a DTB exposing just part1 Boot and omitting the on-flash BBT property. Start with its default read-only partition. For the read-only pass use the supplied driver guards on a fresh extraction of the pinned mainline Linux tree before compiling. Include a static build of upstream yafut in the maintenance initramfs. Use the same ELF packer with the maintenance Image, scoped DTB and a maintenance initramfs providing an operator shell or an attended script. Keep the SSD selector ELF separate from the RAM maintenance ELF.

For a headless maintenance pass, `make-maintenance.py` supplies its own PID 1. Use native ARM64 static BusyBox (including awk, grep, cut, tr, cmp, mktemp, wc and sha256sum) and static upstream yafut. Build in separate clean source trees for read and install. For the read build run the following two commands in the matching Linux source tree before compiling:

```sh
python3 "$kit/guard.py"
python3 "$kit/rom-guard.py"
```

In each maintenance tree, copy `"$kit/stage.config"` to `.config`, run `scripts/config -e MTD -e MTD_OF_PARTS -e MTD_RAW_NAND -e MTD_NAND_MARVELL -d MTD_PARTITIONED_MASTER -d MTD_BLOCK -d MTD_UBI -d MTD_SPI_NOR`, then `make ARCH=arm64 olddefconfig` and build the arm64 Image. Check the resolved options. Compile the write-capable Image from the clean tree without the read-only driver patches. To assemble the read pass:

```sh
python3 slot-dtb.py build/board.dtb build/part1-ro.dtb
python3 make-maintenance.py read "$BUSYBOX" "$YAFUT" build/read.cpio.xz \
    --fat-uuid "$FAT_UUID" --root-uuid "$ROOT_UUID" --stock-sha256 "$VENDOR_KERNEL_SHA256"
python3 pack.py build/entry.o "$READ_IMAGE" build/part1-ro.dtb build/read.cpio.xz build/read.elf
```

Serve `read.elf` for **one-time Etherboot from running part0**. Review `part1-read.log` and `part1-stock.elf` on FAT when RouterOS returns. The install image starts writing as soon as its checks pass. Obtain operator approval before making it the boot server’s payload. For that install pass, use `slot-dtb.py --writable-part1`, `make-maintenance.py install ... --selector build/selector.elf`, the write-capable Image and a separate output ELF. The installer requires the stock file to match the supplied vendor digest on that boot too. Read `part1-install.log` from FAT for the final `verified` and remove the installer from the TFTP root before selecting part1.

Confirm `/proc/mtd` has exactly one region labelled `rb5009-part1-boot`. Compare the offset, size, writesize, erasesize and bad-block counts from sysfs with the board's map. The reference geometry is offset 536870912, length 8388608, 2048-byte pages and 131072-byte erase blocks. Read through YAFFS using in-band tags. Use the normal MTD name with yafut in read mode because it derives the sysfs directory name from the device basename.

```sh
yafut -d /dev/mtd0 -T -l
yafut -d /dev/mtd0 -T -r -i kernel -o /tmp/stock.elf
sha256sum /tmp/stock.elf
```

Compare the recovered file with the kernel from the **matching official RouterOS arm64 package**, acquired locally. Save the verified file on external storage. Preserve the YAFFS `LABEL`, `DESCR` and `VERSION` files and their hashes. Original firmware, RouterOS files and support reports remain private.

Rehearse replacement on a RAM copy of the exact Boot slice. This flat-image rehearsal assumes zero bad blocks and in-band tags. Stop on read errors, unexpected geometry, uncorrectable ECC or digest differences. Only after the independently verified readback, boot a separately built write-capable RAM image with the same single-slice mapping (`slot-dtb.py --writable-part1`). Verify board identity, slot and stock digest again. The `replace-kernel.sh` helper repeats the checks, exercises the RAM copy, writes the one file and reopens it to verify the installed bytes. The headless installer above already invokes this helper. The command below is the alternative for an attended maintenance shell. Use only one installation path. Supply the independently verified stock backup and digest of the Etherboot-tested selector. Read its output before activating the slot.

```sh
sh replace-kernel.sh /path/to/stock-backup.elf /path/to/tested-selector.elf "$TESTED_SHA256"
```

## Acceptance and recovery

From stock RouterOS on part0, run `/partitions/activate [find where name="part1"]` and inspect `/partitions/print detail`. Expect `R` on part0 and `A` on part1. RouterOS may still display its stock version for part1 because that metadata was preserved. Silence the network boot server, shut down cleanly, and cold boot with the SSD inserted. Verify `uname -r`, `cat /proc/sys/kernel/random/boot_id`, `findmnt -no SOURCE,UUID /`, and the local kernel health check if installed. Repeat with the normal WAN cable and verify a *client* can forward traffic.

For fallback, cleanly power off, remove the SSD and cold boot. Verify RouterOS's identity, the empty USB slot and its active/running flags. Reinsert the SSD, select part1 manually if part0 remains active, and cold boot. Restoring the saved stock ELF to part1 requires a separately reviewed write and readback. The supplied installer expects the original vendor digest at entry and will stop on an already-replaced slot. A full vendor reinstall uses Netinstall and an off-device configuration backup.

Keep the fixed bootstrap FIT for the lifetime of the selector that pins its digest. For routine upgrades, place versioned kernels and initramfs files on ext4. Have the fixed SSD bootstrap select and kexec the next trial, persist a bounded attempt count *before* handoff, and keep the last blessed kernel. Bless using local routing and storage checks, independently of WAN and upstream services. Test a failed handoff and an unblessed boot with a watchdog before enabling unattended reboots.

## How stock RouterOS restores slot selection

In the stock arm64 package for RouterOS 7.24.6, the partition manager uses a four-byte little-endian soft configuration field, tag `0x17`, to select the active partition. It configures the fallback map separately with tag `0x19`. The system service `sys2` has a message callback that reads the `activepart` environment variable and submits the numeric value to the same partition-selection interface. This is a concrete candidate for the successful-boot acknowledgement. The callback trigger and the firmware's exact transition timing still need verification on this board. [MikroTik RouterOS downloads](https://mikrotik.com/download/routeros?architecture=arm64) · [OpenWrt soft configuration driver](https://github.com/openwrt/openwrt/blob/main/target/linux/generic/files/drivers/platform/mikrotik/rb_softconfig.c)

With Debian running through part1 and its SSD kernel blessed, a read-only capture of the CRC-valid `soft_config` record contained partition index **0**. The default fallback worked with no explicit map field in that record. The stored index describes the firmware setting. The packaged Debian kernel command line contains the SSD root and trial identifier. It has no RouterBOOT `activepart` value. The same selector can reach this kernel via Etherboot. A successful Linux health check alone therefore cannot establish which NAND slot launched it. To inspect your own saved 4 KiB record, run `python3 inspect-slot.py soft-config.bin`. For a live read, identify the partition by the exact name `soft_config` in `/proc/mtd`, check that its size is 4096 bytes, and use its read-only character device. MTD numbers can differ between kernels. Keep raw snapshots private.

## Keep Debian selected across boots

The optional scripts in `trial/` implement two independent decisions. The SSD loader records a bounded trial and its last blessed kernel on the SSD. RouterBOOT records the partition to select at the next firmware reset in SPI NOR. A firmware boot through part1 can leave the stored selection at part0 while Debian is healthy.

* The fixed SSD bootstrap loads the trial and saves its attempt and launch token before re-arming part1. A failed trial can reset into the loader, exhaust its attempts, and return to the prior Debian kernel.
* After a matching handoff passes local health checks, the blesser records the healthy kernel on the SSD and re-arms part1. An exact readback of an already armed record skips the erase. The reference board demonstrated pre-trial re-arm, manual post-bless re-arm and SSD-out fallback. Automatic post-bless re-arm on the public build requires its own attended verification.
* A missing SSD leaves the SPI settings alone. A RAM or Etherboot maintenance image must never use an enrolled copy of the same bootstrap. The token ties a kernel to a loader handoff; it cannot authenticate which physical medium RouterBOOT read.

For this option build **both** SSD kernels with [slot-ack.config](slot-ack.config). Confirm the resolved kernel exposes the single 4 KiB NOR partition named `soft_config` at offset `0xc0000`. Leave the tiny NAND selector free of flash-writing code. Configure the ext4 label as `rb5009-root`. The example loader accepts the package release format `6.12.<patch>-rb5009-<build>`.

On the Debian SSD system, adapt the [example local health check](trial/local-health.example) to your bridge, ports, management address, forward chain, services and qdiscs. It defaults to failure until a management address is supplied. If the routing profile is enabled, set `TC` to your CAKE-MQ-aware binary. If you use different qdiscs, describe those in `QDISCS`. Verify a dry run on the configured router returns zero with WAN disconnected, and returns nonzero with a deliberately incorrect **copy** of its management address. The blesser allows five seconds for this check.

Install the files **on the target**, as root. Set `kit` here to the copy of the kit on that system and `HEALTH_CHECK` to the executable you adapted and tested. Enable the units for a future attended boot. Keep the enrolled SPI record absent for the first trial.

```sh
set -eu
: "${kit:?set kit on the SSD system}" "${HEALTH_CHECK:?set the tested local hook}"
"$HEALTH_CHECK"
install -d /usr/local/libexec/rb5009 /etc/kernel/postinst.d /etc/kernel/postrm.d
install -m 0755 "$kit/trial/rb5009-kernel-trial" /usr/local/sbin/rb5009-kernel-trial
install -m 0755 "$kit/trial/slot-ack.py" /usr/local/libexec/rb5009/trial-slot
install -m 0755 "$HEALTH_CHECK" /usr/local/libexec/rb5009/local-health
install -m 0755 "$kit/trial/zz-rb5009-trial" /etc/kernel/postinst.d/zz-rb5009-trial
install -m 0755 "$kit/trial/zz-rb5009-trial.postrm" /etc/kernel/postrm.d/zz-rb5009-trial
install -m 0644 "$kit"/trial/*.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable rb5009-kexec-loader.service rb5009-kexec-bless.service
```

Install the [numbered kernel package](#build-a-numbered-kernel-package-for-trials) and verify the stage result. Following an attended handoff, check the running release, `rb5009-kernel-trial status` and the current boot’s blesser journal. Verify that `good` equals the running kernel and that the trial and token are cleared before considering SPI enrollment.

To enroll, save a fresh 4096-byte record from the named read-only character device off the router and inspect it using `inspect-slot.py`. Use `python3 trial/slot-ack.py plan before.bin part1.bin` to produce an offline candidate. Verify the records differ only in field `0x17` and its CRC. Keep your backup private. Create `/etc/rb5009/trial-slot.json` on the SSD with mode 0600, owned by root. It needs four string fields: `root_partuuid`, `bootstrap_release`, `before_sha` and `after_sha`. Use your own board's root PARTUUID, exact SSD bootstrap release, and the two SHA-256 values from the plan. Recheck the settings record after using RouterOS to change firmware settings. A stale digest must stop the write.

Rehearse with local access: boot a good kernel, stage a second release, fail only its health check, and observe two distinct trial tokens before the original kernel returns and blesses. Read back the full SPI record. Confirm a further firmware boot with the SSD installed selects Debian and a cold boot without the SSD selects RouterOS. The public health-hook adaptation and the exact selector you build require validation on your board.
