# Phase 18 · Rig 2 network evidence

## Frame cadence and packet pacing

Classic Ethernet PCAP from the earlier live GTA session. Matched the same primary video RTP stream using SSRC, payload type, RTP timestamp, sequence and UDP length. The aggregate below includes frames with at least two packets whose entire captured sender set was also present at the MacBook. Results exclude frames missing packets from either point. The RTP header and UDP length are sufficient for this analysis. It does not use the media payload.

| Measure | Rig 2 software capture on eno1 | MacBook capture |
|---|---:|---:|
| Matched frames / packets | 26,885 / 683,635 | 26,885 / 683,635 |
| Within-frame span P50 / P95 / P99 | 0.719 / 0.871 / 1.009 ms | 1.304 / 3.850 / 6.647 ms |
| Within-frame adjacent packet gap P95 / P99 | 0.050 / 0.060 ms | 0.007 / 1.852 ms |
| Packets per nonempty 1 ms bin P95 / P99 / max | 27 / 29 / 37 | 41 / 83 / 177 |
| UDP payload P50 / P95 | 1,171 / 1,243 bytes | 1,171 / 1,243 bytes |

The sender releases frames in short trains. At the receiver, more packets concentrate into the same millisecond while other packets become widely spaced. A regular interval between frame completions at sender therefore coexists with bursty individual packet delivery. The earlier 668 of 675 localization is bounded by the two software capture points. Linux documents TX hardware, TX software, and queue-entry timestamps separately. eno1 advertises hardware TX capability, but the historical tcpdump runs did not use hardware TX timestamping. Their output does not establish when bytes reached the wire. The Mac capture is also a software observation. [Kernel timestamping](https://docs.kernel.org/networking/timestamping.html)

## Current host snapshot

Rig 2 uses Broadcom tg3 on eno1, MTU 1500, root mq and leaf fq_codel. UDP segmentation offload is disabled, GSO/GRO are enabled. RX coalescing is 20 µs and TX is 72 µs. Negotiated link pause was off. The idle 10-second sample had zero qdisc backlog at both endpoints, 410 cumulative qdisc drops with no increment, zero NIC RX/TX errors, and unchanged pause counters. The router answered 50/50 ICMP probes with 0.228 / 0.455 / 0.605 ms min/average/max. The snapshot had approximately 0.80 Mbps TX. Those idle observations provide no evidence of loaded router queues.

The saved independent external probe sent 3,600 frames at each setting, with complete delivery and no arrival gaps above 50 ms. Receive P99 was 19.587 ms in the burst case and 20.330 ms in the paced case. This route and synthetic data did not reproduce the MacBook failure, so the result neither validates pacing as a remedy nor rules out route-dependent queue buildup.

## GeForce NOW reference

Public measurement research describes observable flow establishment, volumetric patterns and inferences about latency and frame rate. NVIDIA documents L4S congestion feedback on supported native clients and networks. This does not establish that L4S was in use during the browser comparison or that the tested browser path uses any particular profile of pacing, FEC or recovery. [Lyu et al., PAM measurement study](https://arxiv.org/abs/2401.06366) · [NVIDIA L4S documentation](https://nvidia.custhelp.com/app/answers/detail/a_id/5522/)

## Discriminating measurement

Run one short paired observation during a reproduction. Capture the same CloudGaming UDP flow at router WAN egress, using router capture or a switch mirror, and at the MacBook. Capture frame identity, RTP sequence, direction, packet length and local timestamps. Use captures on both sides of the router or a NIC TX hardware observation if distinguishing host NIC from router. Acquire interface/queue and total WAN upload counters in the same window. Keep TCP and unrelated traffic outside captures. Compare local intervals between matched packets, avoiding one-way delay claims from unsynchronized clocks.

If gaps exist at WAN egress but not before the router, test queue management at the shared uplink bottleneck with an explicit rollback. If WAN egress remains regular, compare independent receivers or one wired-vs-Wi-Fi short observation before changing the sender. This phase has no loaded WAN observation, no comparable client-side GFN trace, and no quantified improvement claim. No live qdisc, firewall, NIC or sender configuration was changed.

## QA player

Fullscreen QA is opt-in with `?fullscreen_qa=1` on an authenticated owned QA WebRTC session. It requests fullscreen from the connect gesture, exposes the existing controls in a compact menu and returns to the dashboard after a confirmed explicit stop reaches COMPLETED. Escape and tab close use existing reconnect semantics. This candidate is available in the checkout for QA testing. It has not been rolled out as a commercial profile.

## Autonomous follow-up with the existing fleet

Rig 1, Rig 2 and Rig 3 all use IPv4 default gateway 192.168.1.1 and were observed with the same public IPv4, 86.125.131.3. Rig 1 is a useful second LAN receiver, but does not offer an independent WAN uplink. Rig 4 was excluded.

`scripts/qa-router-cadence.py` ran three 10-second steps at approximately 4, 10 and 15 Mbps per receiver. The payload size cycle was representative of the earlier capture, and 60 frame trains per second went simultaneously from Rig 2 to Rig 1 and Rig 3 over LAN and to Hostinger over public WAN. Replies were small and sampled. A bounded 70-byte snaplen transmit capture and kernel receive timestamps were joined by sequence. Each matched test peer received all 33,600 packets, 1,800 complete frames, zero reordering and zero gaps above 50 ms. tcpdump recorded zero capture drops.

| Rate per receiver | Rig 1 arrival interval P99 | Rig 3 arrival interval P99 | Hostinger arrival interval P99 | Hostinger RTT P95 |
|---|---:|---:|---:|---:|
| ~4 Mbps | 16.866 ms | 16.937 ms | 18.839 ms | 49.869 ms |
| ~10 Mbps | 16.973 ms | 16.927 ms | 18.091 ms | 50.458 ms |
| ~15 Mbps | 17.061 ms | 17.065 ms | 18.866 ms | 51.222 ms |

At the highest step the Hostinger P95 absolute departure from 16.667 ms was 1.614 ms. Matched adjacent packet interval changes were 1.746 ms absolute P99 on the WAN route, with zero positive changes exceeding 50 ms. Rig 1 and Rig 3 transmit throughput sampled by interface had P95 of 0.277 and 0.360 Mbps respectively, with isolated one-second maxima of 11.003 and 11.074 Mbps. Interface totals cannot attribute all bytes to a workload. That window did not sample persistent simultaneous WAN upload, so it cannot test bufferbloat at the common link capacity. It only shows weak RTT growth under the tested load and cannot establish a relation between the earlier MacBook gaps and other rigs.

A separate simultaneous 10-second IPv4/IPv6 comparison sent 17,400 packets per family to the same VPS at about 15 Mbps each. Both had zero drops and zero gaps above 50 ms. Frame interval P99 was 18.372 ms over IPv4 and 18.527 ms over IPv6. Reply RTT P95 was 68.381 ms over IPv4 and 28.308 ms over IPv6. IPv6 had 24 reordered packets. The IPv6 route is a candidate for lower latency on this path, with no observed cadence benefit. The comparison changes routing as well as address family and NAT behavior. It provides no evidence of a NAT fault, no client-path improvement claim and no basis for production IPv6 media deployment.

The stock EX520 support page lists a BBA router user guide with Port Mirror under System Tools. This describes a vendor firmware capability. The local management HTTP endpoint responds, but no authenticated view of the DIGI firmware feature set or WAN-side packet capture was available. No change to router settings, capture mirroring, forwarding, firmware or NIC timestamps was performed. [TP-Link EX520 downloads](https://www.tp-link.com/nordic/support/download/ex520/) · [TP-Link BBA router guide](https://static.tp-link.com/upload/manual/2024/202402/20240206/1910020935_BBA%20Router_UG_REV1.0.0.pdf)

Diagnostic output and capture are in `runtime/phase18/router`. The public website and commerce worker were healthy afterward. The active owned Pearl container counts were 4, 5 and 5 on Rig 1, Rig 2 and Rig 3. No miner was stopped.

The fullscreen candidate was exposed via an explicit QA selector checkbox, with the standard profile retained for ordinary sessions. Chromium with mocked backend covered the initial fullscreen request, exit, stop cancellation, confirmation, redirect after cleanup and tab close without a stop request. Those browser checks do not measure real audio, gamepad, pointer lock, local game frametimes or presentation latency. A single owner QA start was made available on demand without reserving a running VM.
