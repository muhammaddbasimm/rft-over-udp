# Reliable File Transfer over UDP: test environment, results and analysis

EE-347 Computer Networks, NUST, BSDS 3A, Group 1

Sections 6 and 7, written by Asad Naeem (541495). Sections 1 to 5 are in
`basim_background_design_implementation.md`. As there, 1 MB and 10 MB in the
logs mean 1 MiB and 10 MiB.

## 6. Test environment

### 6.1 Machines

We wrote the code on Windows 11 and tested it there on localhost, using the
`--sim-loss` and `--sim-corrupt` options in place of netem. Every netem
measurement in Section 7 ran in one Linux Mint virtual machine under VirtualBox.
The full matrix took 167.9 minutes in that VM.

| Item | Value |
|---|---|
| Host | Laptop with an Intel Core i5-13420H (13th Gen) |
| Hypervisor | VirtualBox 7.2.18 r175117 |
| Guest OS | Linux Mint 22.3 (Zena), 4 virtual CPUs, 5.6 GiB usable RAM |
| Kernel | 7.0.0-34-generic |
| Python | 3.12.3 in the VM; 3.14 on Windows |
| Tools | iproute2 6.1.0 (`ip`, `tc` with netem, libbpf 1.3.0), TShark 4.2.2, Matplotlib 3.6.3 |

### 6.2 Topology

The client and server run in two Linux network namespaces, `rft-client` and
`rft-server`, joined by a veth pair. `experiments/setup_net.sh up` creates them.

| Namespace | Interface | Address |
|---|---|---|
| rft-client | rft-c | 10.200.1.1/30 |
| rft-server | rft-s | 10.200.1.2/30 |

Traffic between the namespaces crosses a real interface, so both netem and
TShark see every packet, which loopback does not give cleanly. netem only
shapes packets that leave an interface, so `experiments/set_netem.sh` puts a
netem qdisc on both ends of the pair. DATA packets are impaired on `rft-c` and
ACKs on `rft-s`, independently. This has three consequences for reading the
results:

- A delay of *d* ms is applied in each direction, so the round-trip time is about 2*d*.
- A loss of *p* applies to each direction separately. A stop-and-wait round
  fails if either the DATA packet or its ACK is lost, with probability
  q = 1 − (1 − *p*)².
- netem reordering needs a delay to reorder against, so every S8 case also has
  10 ms of delay.

### 6.3 Settings used in every run

| Setting | Value |
|---|---|
| Payload per DATA packet | 1,024 bytes, plus the 20-byte header |
| Retransmission timeout (RTO) | 0.3 s, fixed |
| Abort rule | 20 consecutive timeouts with no new ACK, or 9 s with no progress |
| Window | 1 for stop-and-wait; 16 for Go-Back-N except in S4 |
| Socket receive buffer | 4 MB at both ends, so a burst of 64 packets fits |
| Test files | 1 MiB and 10 MiB of random bytes, and a second 10 MiB file for S5 |

### 6.4 Automation

| Script | Purpose |
|---|---|
| `experiments/setup_net.sh` | Creates or removes the namespaces and the veth pair |
| `experiments/set_netem.sh` | Sets delay, loss, duplication, reordering and corruption on both ends, or clears them |
| `experiments/run_transfer.sh` | One client run: sets netem, runs `client.py`, adds the netem settings to the CSV row and clears netem on exit |
| `experiments/run_matrix.py` | Runs whole scenarios, five runs per configuration, with one server per scenario. Checks every received file's SHA-256 itself and resumes an interrupted matrix |
| `experiments/check_capture.py` | Decodes a TShark capture, prints header offsets and compares counts with the client CSV |
| `experiments/plot.py` | Means and sample standard deviations, Graphs 1 to 5, Tables 1 to 3 and the objective checks |

One command reproduces a scenario and its graph:

```bash
sudo python3 experiments/run_matrix.py S2 --results received/matrix && python3 experiments/plot.py --results received/matrix
```

The client adds one row per run to `results/<scenario>_client.csv` (mode,
window, RTO, netem settings, file size, completion time, goodput, packets sent,
retransmissions, timeouts, duplicate ACKs, CRC failures, the largest number of
packets in flight and the result). The server adds one row per finished
transfer to `results/<scenario>_server.csv` (DATA packets received, duplicates
and out-of-order packets discarded, CRC failures, ACKs sent and the SHA-256
result).

### 6.5 Test matrix

| Scenario | Conditions | Configurations | Runs |
|---|---|---|---|
| S1 normal | No netem; 1 and 10 MiB; both modes | 4 | 20 |
| S2 delay | 10, 50 and 100 ms each way; 0% loss; 1 MiB; both modes | 6 | 30 |
| S3 loss | 0, 1, 5 and 10% each way; 50 ms; 1 MiB; both modes | 8 | 40 |
| S4 window | N = 1, 2, 4, 8, 16, 32 and 64; 50 ms; 0% and 5% loss; 1 MiB | 14 | 70 |
| S5 concurrency | Two clients, 10 MiB each; 10 ms; 1% loss; N = 16 | 1 | 5 (10 uploads) |
| S6 outage | 100% loss for 3 s during a 10 MiB upload; N = 16 | 1 | 1, captured |
| S7 failure | Server stopped during a 10 MiB upload; both modes | 2 | 1 each |
| S8 impairments | Duplication 5%, reordering 25% and corruption 1%, each with 10 ms; both modes | 6 | 30 |

S1 to S5 and S8 ran automatically, 195 runs and 200 uploads in all. S6 and S7
need an action in the middle of a transfer, so we ran them by hand.

### 6.6 Correctness checks

- The server compares the SHA-256 of the file it wrote with the hash from START
  and reports the result in FIN-ACK. The runner then hashes the received file
  and the original again on its own (`results/matrix_log.csv`).
- The received file has the original size, so no duplicate payload was written.
- The client exits with 0 after a verified upload, 1 after an integrity failure
  and 2 after an abort.
- The `max_in_flight` column never exceeds 1 in stop-and-wait or the window
  size in Go-Back-N.
- The 80 unit and integration tests pass on Windows and in the VM.

### 6.7 Limits of the setup

- Python timers and netem delays overshoot inside the VM. The feasibility check
  measured about 110 ms for a 50 ms timeout, and Section 7.3 shows round trips
  about 20 to 30% longer than the configured delay. We therefore test delays of
  10 ms and above, repeat every configuration five times and keep the RTO above
  the round trip.
- The client and server share one VM, so with no added delay the results
  measure Python's per-packet cost more than the network.
- netem drops packets before the capture point on the sending side, so we
  compare capture counts with the CSV only for runs without loss on that side.
- The server CSV has no scenario columns. `plot.py` matches server rows to client
  runs in order and by file name, which is exact because the runs in a scenario
  run one at a time and the two S5 clients upload files with different names.
- S6 and S7 were run once each, by hand, not five times.

## 7. Results and analysis

Each value is the mean over the verified runs of one configuration, written
as mean ± sample standard deviation. The error bars in the graphs show one
standard deviation. Every table and graph comes from `experiments/plot.py`
run on the CSVs in `results/` [6].

### 7.1 Correctness (O1)

All 200 uploads in the automated matrix verified. The server's SHA-256 check
passed for each one, and the runner's own comparison of the received file with
the original agreed in 200 of 200 cases. These runs covered loss from 0 to 10%
in each direction, one-way delay from 0 to 100 ms, and netem duplication,
reordering and corruption. This meets O1. No file was ever written incorrectly,
even in the runs with heavy retransmission.

### 7.2 Normal operation (Table 1, S1)

**Table 1. S1, no added impairment**

| Mode | File | Verified | Completion (s) | Goodput (kbps) | Retransmissions |
|---|---|---|---|---|---|
| Stop-and-wait | 1 MiB | 5/5 | 0.16 ± 0.06 | 61,684 ± 29,780 | 0 |
| Stop-and-wait | 10 MiB | 5/5 | 0.70 ± 0.34 | 146,683 ± 72,046 | 0 |
| Go-Back-N (N = 16) | 1 MiB | 5/5 | 0.03 ± 0.02 | 305,269 ± 124,637 | 0 |
| Go-Back-N (N = 16) | 10 MiB | 5/5 | 0.30 ± 0.15 | 368,181 ± 219,050 | 0 |

Without netem, an ACK returns within a fraction of a millisecond, so the time
is set by how fast Python can encode, send, receive and write packets. Go-Back-N
was about 2.3 times faster for 10 MiB because it does not stop after every
packet. No transfer needed a retransmission. The standard deviations are
around half the mean because sub-second runs depend on how the VM schedules the
two processes. For this reason, the comparisons below use netem delay.

### 7.3 Delay (Graph 1, S2)

![Graph 1](../results/graphs/graph1_delay_completion.png)

**Graph 1.** Completion time against one-way delay for 1 MiB at 0% loss.

Stop-and-wait waits one round trip for each of the 1,024 packets, so we
expected about 1,024 × 2*d*. Go-Back-N with N = 16 should need about one
sixteenth of that.

| One-way delay | Stop-and-wait predicted | Measured | Go-Back-N predicted | Measured | Ratio |
|---|---|---|---|---|---|
| 10 ms | 20.5 s | 25.8 ± 0.8 s | 1.3 s | 1.66 ± 0.12 s | 15.5 |
| 50 ms | 102 s | 134.5 ± 6.6 s | 6.4 s | 8.34 ± 1.23 s | 16.1 |
| 100 ms | 205 s | 244.5 ± 9.1 s | 12.8 s | 15.17 ± 1.14 s | 16.1 |

Both lines are straight, as the model predicts, and Go-Back-N is consistently
about 16 times faster, which is the window size. The measured times are 19 to
31% above the prediction. Dividing stop-and-wait's time by 1,024 gives the real
round trip per packet: 25 ms, 131 ms and 239 ms against configured values of 20,
100 and 200 ms. The extra time comes from timer and netem overshoot in the VM,
which the feasibility check also found. Go-Back-N is inflated by the same factor,
so the ratio is unaffected.

At 100 ms the measured round trip of about 239 ms comes close to the 300 ms RTO.
Stop-and-wait had 35.8 ± 9.6 timeouts per run there, against 0.2 at 50 ms. These
are spurious: the ACK was late, not lost. This is the risk Section 6.2 of the
scope report anticipated. It argues for the adaptive RTO (E2), which we did not
implement.

**O2.** At 50 ms delay and 0% loss, Go-Back-N with N = 16 reached 1,023 kbps
against 62 kbps for stop-and-wait, 16.4 times higher. The target was at least
5 times, so O2 is met.

### 7.4 Loss (Graphs 2 and 3, S3)

![Graph 2](../results/graphs/graph2_loss_goodput.png)

**Graph 2.** Goodput against loss in each direction, 1 MiB, 50 ms delay.

![Graph 3](../results/graphs/graph3_loss_retransmissions.png)

**Graph 3.** DATA retransmissions against loss, 1 MiB, 50 ms delay.

For stop-and-wait, each failed round costs one retransmission, so 1,024 packets
should need about 1,024 × q / (1 − q) retransmissions:

| Loss each way | q | Stop-and-wait predicted | Measured | Go-Back-N measured | Go-Back-N ÷ stop-and-wait |
|---|---|---|---|---|---|
| 0% | 0 | 0 | 0.2 ± 0.4 | 0 | – |
| 1% | 1.99% | 21 | 25.2 ± 4.8 | 158 ± 53 | 6.3 |
| 5% | 9.75% | 111 | 118.4 ± 10.0 | 824 ± 52 | 7.0 |
| 10% | 19.0% | 240 | 229.2 ± 30.2 | 1,930 ± 160 | 8.4 |

The stop-and-wait counts match the model within one standard deviation. Each
failed round costs an RTO (0.3 s) instead of a round trip, so the predicted time
at 10% loss is 122.7 s (the measured 0% time) + 229 × 0.3 s ≈ 191 s. We measured
186.7 ± 12.2 s.

Go-Back-N resends the whole outstanding window after a timeout, so it
retransmitted 6 to 8 times as much data as stop-and-wait (Graph 3). It still
stays ahead on goodput (Graph 2), but its lead shrinks as loss rises:

| Loss each way | Stop-and-wait (kbps) | Go-Back-N (kbps) | Lead |
|---|---|---|---|
| 0% | 69 ± 5 | 982 ± 25 | 14.2× |
| 1% | 65 ± 2 | 767 ± 82 | 11.8× |
| 5% | 56 ± 3 | 312 ± 18 | 5.6× |
| 10% | 45 ± 3 | 160 ± 12 | 3.6× |

Stop-and-wait loses only 35% of its goodput between 0 and 10% loss, because it
was already idle for most of each round trip. Go-Back-N loses 84%: each timeout
stalls a full window for 0.3 s and then resends it.

### 7.5 Window size (Graph 4, S4)

![Graph 4](../results/graphs/graph4_window_goodput.png)

**Graph 4.** Goodput against window size at 50 ms delay, at 0% and 5% loss.

| N | 0% loss (kbps) | 5% loss (kbps) | Retransmissions at 5% |
|---|---|---|---|
| 1 | 73 ± 4 | 56 ± 2 | 113 |
| 2 | 137 ± 10 | 110 ± 3 | 112 |
| 4 | 296 ± 2 | 180 ± 9 | 204 |
| 8 | 592 ± 13 | 242 ± 20 | 440 |
| 16 | 1,169 ± 20 | 305 ± 25 | 841 |
| 32 | 2,234 ± 44 | 374 ± 19 | 1,568 |
| 64 | 4,179 ± 191 | 355 ± 41 | 3,479 |

At 0% loss, goodput almost doubles every time N doubles: N = 64 gives 57 times
N = 1. The window is the only limit here. The measured round trip was about
0.113 s (116 s for 1,024 packets at N = 1). Sending 64 packets of 8.2 kbit per round
trip then allows about 4.6 Mbps, and we measured 4.2 Mbps. The curve has not yet levelled off at N = 64, so neither the
link nor Python was the bottleneck in this range.

At 5% loss the picture changes. Goodput rises up to N = 32 and then stops
improving: N = 64 is 355 ± 41 kbps, against 374 ± 19 at N = 32, within one
standard deviation. Every N from 2 upwards had a similar number of timeouts
per run (50 to 56), set by the number of loss events. But the data resent after
each timeout grows with N, from 113 retransmissions at N = 1 to 3,479 at
N = 64, more than three times the file. Beyond N = 32 the extra parallelism
is used up resending data that had already arrived. This matches the
prediction in the scope report.

Separate runs of the same Go-Back-N configuration (N = 16, 50 ms, 0% loss)
gave 1,023 kbps in S2, 982 kbps in S3 and 1,169 kbps in S4. Within one
scenario the standard deviation is 2 to 15%, but between sessions the VM's
speed varied by up to 19%. We therefore compare configurations only within
one scenario.

### 7.6 Concurrent clients (Table 2, S5)

**Table 2. S5, two clients uploading 10 MiB each at the same time, 10 ms delay, 1% loss, N = 16**

| Client | Verified | Completion (s) | Goodput (kbps) | Retransmissions |
|---|---|---|---|---|
| 1 | 5/5 | 48.3 ± 3.3 | 1,745 ± 125 | 1,609 ± 156 |
| 2 | 5/5 | 51.0 ± 3.7 | 1,653 ± 126 | 1,721 ± 114 |

Both uploads verified in all five runs, so O3 is met. The server kept the two
transfers apart by client address and transfer ID, in one socket and one event
loop. On average the two clients finished within 6% of each other (48.3 s against
51.0 s), and the largest gap in a single run was 16%, so neither was starved. Together they delivered about 3.4 Mbps. We did not run a single
10 MiB upload under exactly these conditions, so we cannot state how much
slower each client was than one alone.

### 7.7 Outage and receiver failure (Graph 5, Table 3, S6 and S7)

![Graph 5](../results/graphs/graph5_s6_outage_seq.png)

**Graph 5.** Sequence numbers against time for a 10 MiB Go-Back-N upload with
100% loss for 3 s (S6).

The capture shows no new DATA sequence number for 3.37 s, starting 7.90 s
into the upload. When the link came back, the retransmission after the next
timeout got through and the upload finished with a matching hash after
19.8 s, which meets O4. The extra 0.37 s beyond the outage is the remainder of
the RTO that was running when the link returned. The client logged 176 DATA
transmissions during the outage (10,416 in total for 10,240 blocks). None of
them appear in the capture, because netem drops them before the capture point.

For S7 the server was stopped during a 10 MiB upload. In both modes the client
aborted with "20 timeouts in a row, receiver not responding" and exit code 2.

| Mode | Timeouts | Shutdown to exit (from counters) | Measured by hand | Whole run |
|---|---|---|---|---|
| Stop-and-wait | 20 | 6.0 to 6.3 s | about 7 s | 19.6 s |
| Go-Back-N (N = 16) | 20 | 6.0 to 6.3 s | about 6 s | 12.0 s |

The CSV has no timestamp for the shutdown, and the whole-run time includes
the data sent before it, so neither measures O5 directly. Every timeout in
these runs came after the shutdown, and the sender gives up after 20 in a row.
The client therefore exits 20 × 0.3 s = 6.0 s after the first missed ACK, and at
most one RTO later than that. Timing by hand gave about 7 and 6 s. Both are
under the 10 s limit, so O5 is met. The sender's 9 s no-progress limit
guarantees the bound even with a longer RTO.

### 7.8 Duplication, reordering and corruption (Table 3, S8)

**Table 3. S8, each impairment with 10 ms delay, 1 MiB, five runs each**

| Configuration | Verified | Completion (s) | Retransmissions | Receiver discarded | Receiver CRC failures |
|---|---|---|---|---|---|
| Stop-and-wait, duplicate 5% | 5/5 | 25.1 ± 1.0 | 0 | 51.4 ± 6.4 | 0 |
| Go-Back-N, duplicate 5% | 5/5 | 1.62 ± 0.05 | 0 | 50.2 ± 11.3 | 0 |
| Stop-and-wait, reorder 25% | 5/5 | 18.9 ± 0.6 | 0 | 0 | 0 |
| Go-Back-N, reorder 25% | 5/5 | 78.4 ± 1.5 | 3,762 ± 82 | 3,762 ± 82 | 0 |
| Stop-and-wait, corrupt 1% | 5/5 | 31.7 ± 1.0 | 19.4 ± 3.5 | 8.2 ± 4.1 | 0 |
| Go-Back-N, corrupt 1% | 5/5 | 4.14 ± 1.05 | 119 ± 61 | 110 ± 57 | 0 |

All 30 uploads verified.

**Duplication** cost nothing. The receiver discarded about 51 packets per run,
which is 5% of 1,024 as expected, and re-acknowledged them. Duplicated ACKs show
up as duplicate ACKs at the client (about 100 per run) and are ignored.
Completion times equal S2's 10 ms results (25.8 s and 1.66 s).

**Reordering** splits the two modes. Stop-and-wait has only one packet in flight,
so there is nothing to reorder. netem sends the 25% of "reordered" packets
without the delay, which is why it even finished faster than with plain 10 ms
delay (18.9 s against 25.8 s). Go-Back-N was 47 times slower than with delay alone.
When a packet jumps ahead of the ones before it, our receiver discards it as out
of order. The sender only notices at the next timeout and then resends the
whole window, in which a quarter of the packets are reordered again. There
were 236.4 timeouts per run × 16 packets ≈ 3,782, which matches the 3,762
retransmissions measured. Every one of those packets had been discarded by the
receiver. This is the clearest cost of Go-Back-N's design without a receive
buffer. Selective Repeat (E1) would keep the early packets and resend only the
missing one.

**Corruption** was recovered in all runs, but the receiver counted zero CRC32
failures. netem corrupts the packet after the UDP checksum has been computed,
so the receiving kernel most likely drops the damaged datagram before our code
sees it. Linux counts these as UDP `InCsumErrors`. The sender recovered each
one as a loss: stop-and-wait needed 19.4 retransmissions, close to the 1,024 × 2%
≈ 20.5 expected for 1% in each direction. To check our own CRC32 rejection on
real traffic, we repeated the test on Windows localhost with `--sim-corrupt
0.01` on both client and server. That option flips a bit before the socket
computes the UDP checksum. The receiver dropped 9 damaged DATA packets in each
mode, and the client dropped 9 and 10 damaged ACKs. Both files verified [6].
The damaged-packet test in `tests/test_server.py` checks the same path.

### 7.9 Summary against the objectives

| Objective | Result | Met |
|---|---|---|
| O1 correct delivery | 200 of 200 uploads verified by the server and by the runner's own hash check | Yes |
| O2 window at least 5× faster at 50 ms | 16.4× (1,023 against 62 kbps) | Yes |
| O3 concurrent transfers | Both clients verified in 5 of 5 runs | Yes |
| O4 recovery from a 3 s outage | Verified; 3.37 s without progress (Graph 5) | Yes |
| O5 clean failure within 10 s | Exit code 2 about 6 s after the server stopped, in both modes | Yes |
| O6 measurement output | One CSV row per transfer at both ends; progress line every second | Yes |

The window delivered the gain the theory predicts: about N times at 0% loss,
until the window was larger than the link could fill. Its two weaknesses showed
up as predicted. Under heavy loss it resends far more data than it needs to,
and with netem reordering a quarter of the packets, it slowed down 47 times
while stop-and-wait was unaffected. A fixed RTO also caused spurious
retransmissions once the real round trip approached it. Selective Repeat and an
adaptive RTO, the two optional extensions, target exactly these weaknesses.

## References

[6] M. Basim and A. Naeem, Reliable File Transfer over UDP, GitHub repository, 2026. Experiment data in results/ (commit 5b900b9); corruption check on Windows in results/c7_simcorrupt_client.csv and results/c7_simcorrupt_server.csv.

[7] Linux Foundation, "tc-netem(8): Network Emulator," Linux manual page. https://man7.org/linux/man-pages/man8/tc-netem.8.html
