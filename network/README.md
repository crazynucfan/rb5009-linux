# Routing kernel and loaded latency

The objective is to keep interactive packets moving during large uploads and downloads on the RB5009’s four Cortex-A72 cores. CAKE controls the queue at the WAN bottleneck. Hardware receive-side scaling (RSS) spreads receive processing across cores. These changes belong in the Debian routing kernel on the SSD. The NAND selector needs neither traffic shaping nor switch acceleration.

## Kernel patches

Set `RB5009_NETWORK_PATCHES=1` when following the [SSD kernel build](../README.md#prepare-the-disk-and-ssd-kernel). The five patches apply in filename order after the pinned OpenWrt generic and mvebu changes. OpenWrt supplies the CAKE-MQ implementation and the base board support. The first two files adapt upstream Linux changes to that tree. Patch 05 is the project’s own CAKE experiment. It ships here in full and defaults to the original hashing behaviour until enabled. [OpenWrt CAKE-MQ backports](https://github.com/openwrt/openwrt/tree/v25.12.6/target/linux/generic/backport-6.12)

| Patch | What it changes and why |
| --- | --- |
| [01 · CAKE-MQ rate adjustment](patches/01-cake-mq-rate-adjustment.patch) | Skip clearing unused Diffserv tins during periodic rate adjustment. Clearing them in the dequeue path also disturbed the active dequeue indices. [Upstream fix](https://git.kernel.org/netdev/net/c/a3729e0df005) |
| [02 · CAKE-MQ unchanged rates](patches/02-cake-mq-skip-unchanged-rates.patch) | Continue sampling which queues are active, but skip recalculating tin parameters when the effective rate is unchanged. This saves work while preserving the configured aggregate rate. [Upstream change](https://git.kernel.org/netdev/net-next/c/eb7b07439cd6) |
| [03 · Copper SFP rate matching](patches/03-sfp-rate-probe.patch) | Advertise asymmetric pause capability to phylink on mv88e6xxx port 10 for the RB5009. This allowed the tested copper SFP and 2.5 Gb/s peer to negotiate. The change only advertises a capability. Verify the link partner’s negotiated speed and pause counters for the actual module. |
| [04 · DSA-aware hardware RSS](patches/04-mvpp2-dsa-rss-probe.patch) | Teach the CPU-facing mvpp2 parser about the switch’s four-byte DSA tag so it can find the inner headers and hash flows across RX rings. The RB5009 adaptation selects this mode when the conduit uses the DSA tag protocol. [Original netdev proposal](https://lists.openwall.net/netdev/2025/01/21/32) |
| [05 · Deferred CAKE host hashing](patches/05-cake-defer-host-hashes-probe.patch) | For flow-plus-host isolation, reuse host indexes already assigned to a flow slot. When assigning a slot, compute the host hashes needed for the configured isolation mode. The switch `/sys/module/sch_cake/parameters/defer_host_hashes` defaults to `N`. Write `Y` to enable or `N` to restore eager hashing for a same-boot comparison. |

## Reference queue configuration

| Direction | Attachment | Rate and queue options |
| --- | --- | --- |
| Upload | Root qdisc on the physical WAN user port | Single `cake`, 900 Mbit/s, `diffserv4 nat dual-srchost split-gso` |
| Download | WAN ingress redirected to an IFB created with four TX queues | Root `cake_mq`, 900 Mbit/s shared across the active queues, `ingress diffserv4 nat dual-dsthost no-split-gso` |

Both directions used fixed rates, `rtt 30ms overhead 48 mpu 84 noatm nowash no-ack-filter`. The rate and framing values are examples for one access link. Set the rates below the sustainable bottleneck in each direction and account for the framing on your link. Use a `tc` build that understands `cake_mq` and the matching kernel attributes. [OpenWrt iproute2 patches](https://github.com/openwrt/openwrt/tree/v25.12.6/package/network/utils/iproute2/patches)

On kernels with this patch set, the switchable host-hash experiment starts in eager mode. As root, use `echo Y > /sys/module/sch_cake/parameters/defer_host_hashes` to reproduce the deferred setting.

The reference profile enabled hardware RSS and deferred host hashing and left software receive packet steering (RPS) disabled. Both upload and download packets arrive at the CPU through the DSA conduit. An upload can therefore use multiple cores on receive even though it leaves through one WAN shaper. RSS hashes flows and can assign several busy flows to one ring.

Use the actual interface names on the running system. `WAN` is the routed switch port, `CONDUIT` is the CPU-facing mvpp2 device, and `IFB` receives the redirected WAN ingress traffic. These commands inspect the running configuration.

```sh
tc -s qdisc show dev "$WAN"
tc -s filter show dev "$WAN" ingress
tc -s qdisc show dev "$IFB"
ethtool -k "$CONDUIT" | grep receive-hashing
ethtool -x "$CONDUIT"
ethtool -S "$CONDUIT" | grep -E 'rxq_.*(enqueue|drops)'
cat "/sys/class/net/$CONDUIT"/queues/rx-*/rps_cpus
cat /sys/module/sch_cake/parameters/defer_host_hashes
```

Compare idle and loaded latency from a wired client with the same destination, stream count and traffic class. Record throughput, RTT percentiles, packet loss, per-core softirq time and RX-ring drop deltas. Repeat with a single flow and several flows to expose hash imbalance. A short-lived RTT spike can disappear in a sampled CAKE average. The patch set was exercised together on hardware; an end-to-end speed test alone cannot attribute a latency gain to one patch.

## Observability on the SSD

The reference system runs a native collector under systemd. Every ten seconds it reads kernel or switch counters and atomically publishes a Prometheus textfile in RAM. Node exporter serves that file alongside CPU and memory metrics. Switch port counters include hardware-switched traffic that never goes through the Linux forwarding path. CAKE exports per-direction bytes, drops, backlog and tin delay estimates; the collector also records CAKE-MQ child packet counts and mvpp2 RX-ring drops. Use rates or increases of cumulative counters over the measurement window. Backlog and sampled queue delay are gauges. [Node exporter textfile collector](https://github.com/prometheus/node_exporter#textfile-collector)

A small Netwatch process sends independent ICMP probes to operator-selected targets every 250 ms and exposes cumulative send, loss, RTT and jitter statistics through the same textfile collector. Compare the LAN, the ISP next hop and a public destination. A local VictoriaMetrics instance scrapes node exporter over loopback every ten seconds and stores bounded history on the SSD. Netwatch, VictoriaMetrics and the read-only router UI run as systemd-managed Podman Quadlets. The UI reads sampled state and history. Journald records service and kernel messages; inspect the current boot with `journalctl -b -k` and the blessing decision with `journalctl -b -u rb5009-kexec-bless.service`. [VictoriaMetrics single-node storage](https://docs.victoriametrics.com/victoriametrics/single-server/) · [Podman Quadlet](https://docs.podman.io/en/latest/markdown/podman-systemd.unit.5.html)

For a dashboard, graph `rate(rb5009_queue_bytes_total[1m]) * 8` by direction for bit/s, and `increase(rb5009_rx_ring_full_drops_total[5m])` by ring for lost packets. For Netwatch p99 RTT in milliseconds, the reference exporter uses this query:

```promql
1000 * histogram_quantile(0.99,
  sum by (target, le) (rate(rb5009_netwatch_rtt_fine_seconds_bucket[5m]))
)
```

This kit documents the monitoring layout. The boot path and the [example blessing check](../trial/local-health.example) operate with local storage and networking alone.
