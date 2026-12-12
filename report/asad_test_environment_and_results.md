# Test environment, results and analysis (Asad Naeem, 541495)

Draft for the final report. Text in **[brackets]** is filled in from
`results/graphs/tables.md` once the matrix has run
(`python3 experiments/plot.py`).

## 6. Test environment

### 6.1 Machine and software

All netem tests, captures and experiments ran in one Linux Mint virtual machine
under VirtualBox on a student laptop. Development and quick tests ran on
Windows 11 on localhost, with the `--sim-loss` option standing in for netem.

| Item | Value |
|---|---|
| Host | **[laptop CPU, RAM]** |
| Virtual machine | VirtualBox **[version]**, Linux Mint **[version]**, **[n]** vCPUs, **[n]** GB RAM |
| Kernel | **[uname -r]** |
| Python | **[python3 --version]** in the VM, 3.14 on Windows |
| Tools | iproute2 (`ip`, `tc` with netem), tshark **[version]**, matplotlib **[version]** |

Commands to fill the table: `uname -r`, `python3 --version`, `tc -V`,
`tshark --version | head -1`, `python3 -c "import matplotlib; print(matplotlib.__version__)"`.

### 6.2 Topology

Client and server run in two network namespaces, `rft-client` and `rft-server`,
joined by a veth pair (Figure 1). `experiments/setup_net.sh up` creates them:

| Namespace | Interface | Address |
|---|---|---|
| rft-client | rft-c | 10.200.1.1/30 |
| rft-server | rft-s | 10.200.1.2/30 |

Traffic between the two namespaces crosses a real interface, so netem and tshark
both see every packet, which loopback does not give cleanly. netem only shapes
packets leaving an interface, so `experiments/set_netem.sh` installs a netem
root qdisc on **both** ends. DATA packets are impaired on `rft-c` and ACKs on
`rft-s`, independently. As a result:

- a delay of *d* ms is applied in each direction, so the round-trip time is about 2*d*;
- a loss of *p*% applies to each direction separately, so a DATA packet and its
  ACK both have to survive, and a round fails with probability 1 − (1 − *p*)²;
- reordering needs a positive delay, so every S8 case also has 10 ms of delay.

### 6.3 Protocol settings used in every run

| Setting | Value |
|---|---|
| Payload per DATA packet | 1024 bytes (20-byte header, 1072 bytes on the wire with UDP and IP) |
| Retransmission timeout | 0.3 s fixed (above the largest tested RTT of 200 ms) |
| Abort | 20 consecutive timeouts with no new ACK, or 9 s with no progress |
| Window | 1 for stop-and-wait, 16 for Go-Back-N unless S4 varies it |
| Socket receive buffer | 4 MB on both ends, so a window of 64 packets fits in one burst |
| Test files | 1 MB and 10 MB of random bytes (`os.urandom`), a second 10 MB file for S5 |

### 6.4 Automation

| Script | What it does |
|---|---|
| `experiments/setup_net.sh` | Creates or removes the namespaces and the veth link |
| `experiments/set_netem.sh` | Sets delay, loss, duplicate, reorder and corrupt on both ends, or clears them |
| `experiments/run_transfer.sh` | One client run: sets netem, runs `client.py`, records the netem settings as CSV columns, clears netem on exit |
| `experiments/run_matrix.py` | Runs a whole scenario 5 times per configuration with one server per scenario. Checks the received file's SHA-256 itself, logs every run, and skips runs already done so an interrupted matrix can restart |
| `experiments/check_capture.py` | Decodes a tshark capture, prints header offsets (C1), compares packet counts with the client CSV (C11) and writes sequence number against time (Graph 5) |
| `experiments/plot.py` | Mean and standard deviation per configuration, Graphs 1 to 5, Tables 1 to 3, objective checks |

One command reproduces a scenario and its graph (C12):

```bash
sudo python3 experiments/run_matrix.py S2 && python3 experiments/plot.py
```

Each client run appends one row to `results/<scenario>_client.csv` (mode, N, RTO,
netem settings, file size, completion time, goodput, packets sent,
retransmissions, timeouts, duplicate ACKs, CRC failures, largest number in flight,
overhead ratio and result). The server appends one row per finished transfer to
`results/<scenario>_server.csv` (DATA packets received, duplicates and
out-of-order packets discarded, CRC failures, ACKs sent and the SHA-256 result).

### 6.5 Test matrix

| Scenario | Settings | Configurations | Runs |
|---|---|---|---|
| S1 normal | no netem, 1 MB and 10 MB, both modes | 4 | 20 |
| S2 delay | 10, 50, 100 ms one way, 0% loss, 1 MB, both modes | 6 | 30 |
| S3 loss | 0, 1, 5, 10% each way, 50 ms delay, 1 MB, both modes | 8 | 40 |
| S4 window | N = 1 to 64, 50 ms delay, 0% and 5% loss, 1 MB | 14 | 70 |
| S5 concurrency | 2 clients, 10 MB each, 10 ms, 1% loss, N = 16 | 1 | 5 (10 transfers) |
| S6 outage | 100% loss for 3 s mid-transfer, 10 MB, N = 16 | 1 | **[n]** |
| S7 receiver failure | server killed mid-transfer, both modes | 2 | **[n]** |
| S8 impairments | duplicate 5%, reorder 25%, corrupt 1%, each with 10 ms, both modes | 6 | 30 |

**[If repetitions were cut from 5 to 3 to finish in time, say so here.]**

### 6.6 Correctness checks applied to every run

- The server's SHA-256 of the written file matches the hash sent in START, and the
  runner compares the received file with the original again on its own.
- The received file has the original size, so no duplicate payload was written.
- The client exits 0 after a verified transfer and non-zero after an abort.
- In stop-and-wait the largest number of packets in flight is 1, and in
  Go-Back-N it never exceeds N (`max_in_flight` column).
- The automated unit and integration tests (80 tests, `python -m unittest`) pass on
  Windows and in the VM.

### 6.7 Limits of the setup

- Python timers overshoot inside the VM (the feasibility check measured about
  110 ms for a 50 ms timeout), so delays below 10 ms are not tested, every
  configuration is repeated, and the RTO stays well above the RTT.
- The client and server share one virtual machine and its CPUs, so at no delay
  the result measures Python's processing speed more than the network.
- netem drops packets before the capture point on the sending side, so packet
  counts are compared with the capture only on runs without client-side loss.
- The server CSV carries no scenario tags. `plot.py` matches server rows to
  client runs in order, which is exact because runs within a scenario are
  sequential (S5's two clients use different file names).

## 7. Results and analysis

Every graph shows the mean of the verified runs, and the error bars are one
sample standard deviation.

### 7.1 Correctness (O1)

**[x of y]** matrix runs finished with a matching SHA-256 and the runner's own
hash check agreed on **[x of y]** files. **[No run / These runs]** failed:
**[list]**. This covers loss from 0 to 10%, one-way delay from 0 to 100 ms,
and netem duplication, reordering and corruption, which is the range O1 asks for.

### 7.2 Normal operation (Table 1, S1)

**[Table 1]**

With no netem the ACK returns almost at once, so the window helps little and the
difference between the modes comes from Python's per-packet cost. **[Go-Back-N
was x times faster for 10 MB]**. No retransmissions were expected and
**[none / n]** happened.

### 7.3 Delay (Graph 1, S2)

Stop-and-wait waits a full round trip for every packet. With 1024 packets and a
round trip of 2*d* the prediction is about 1024 × 2*d*: 20.5 s at 10 ms,
102 s at 50 ms and 205 s at 100 ms. Go-Back-N with N = 16 sends 16 packets per
round trip and should take about a sixteenth of that: 1.3 s, 6.4 s and 12.8 s.

| One-way delay | Stop-and-wait predicted | measured | Go-Back-N predicted | measured |
|---|---|---|---|---|
| 10 ms | 20.5 s | **[ ]** | 1.3 s | **[ ]** |
| 50 ms | 102 s | **[ ]** | 6.4 s | **[ ]** |
| 100 ms | 205 s | **[ ]** | 12.8 s | **[ ]** |

**[Comment on how close the lines are to straight lines through the origin, and
on the extra time per packet from timer overshoot.]**

**O2:** at 50 ms and 0% loss Go-Back-N gave **[ ]** kbps against **[ ]** kbps,
**[r]** times stop-and-wait. The target was at least 5, so O2 is **[met]**.

### 7.4 Loss (Graphs 2 and 3, S3)

A stop-and-wait round fails if the packet or its ACK is lost, with probability
q = 1 − (1 − p)². The expected number of retransmissions for 1024 packets is
1024 × q / (1 − q):

| Loss each way | q | Stop-and-wait retransmissions predicted | measured | Go-Back-N measured |
|---|---|---|---|---|
| 0% | 0 | 0 | **[ ]** | **[ ]** |
| 1% | 1.99% | 21 | **[ ]** | **[ ]** |
| 5% | 9.75% | 111 | **[ ]** | **[ ]** |
| 10% | 19.0% | 240 | **[ ]** | **[ ]** |

Every timeout costs stop-and-wait 0.3 s on top of its 100 ms round trip, so at
10% loss it should take about 102 s + 240 × 0.3 s ≈ 174 s. Go-Back-N resends
the whole window after a timeout, so its retransmission count is several times
higher (Graph 3), but it keeps up to 16 packets moving, so its goodput stays
ahead (Graph 2). **[Measured: Go-Back-N's lead falls from x times at 0% to y
times at 10%.]**

### 7.5 Window size (Graph 4, S4)

At 0% loss, goodput should grow close to linearly with N while N × 1 KB is below
the bandwidth-delay product, then level off once Python or the link becomes the
limit. At 5% loss each timeout throws away up to N packets, so goodput should
peak at a moderate N. **[Measured: goodput grew from x kbps at N = 1 to y kbps
at N = 64 at 0% loss; at 5% loss it peaked at N = z.]**

### 7.6 Concurrent clients (Table 2, S5, O3)

**[Table 2]**

Both clients verified in **[5 of 5]** runs. Each client took **[x]** s against
**[y]** s for a single 10 MB transfer under the same conditions, since the two
share one server loop and one link. O3 is **[met]**.

### 7.7 Outage and failure (Graph 5, Table 3, S6 and S7, O4 and O5)

Graph 5 shows the sequence numbers of a 10 MB Go-Back-N transfer with the link at
100% loss for 3 s. The capture shows no new DATA sequence numbers for 3.4 s,
starting 7.9 s into the transfer. When the link returns, the retransmission
after the next timeout gets through and the transfer finishes with a matching
hash, which meets O4. The 0.4 s beyond the 3 s outage is the remaining RTO.

**[S7: with the server killed, the client printed an error and exited after x s
in stop-and-wait and y s in Go-Back-N, under the 10 s limit of O5.]**

### 7.8 Duplication, reordering and corruption (Table 3, S8)

**[Table 3 S8 rows]**

All **[30]** S8 runs verified. The receiver discarded **[x]** packets on average
under 5% duplication and **[y]** under 25% reordering, and counted **[z]** CRC
failures under 1% corruption, all of them dropped without an ACK. Every case
was recovered by retransmission, so the file was never written wrong. This
shows that C6 and C7 work on real impaired traffic and not only in unit tests.

### 7.9 Summary against the objectives

| Objective | Result |
|---|---|
| O1 correct delivery | **[x of y runs verified]** |
| O2 window 5× faster at 50 ms | **[r×]** |
| O3 concurrent transfers | **[5 of 5 runs, both verified]** |
| O4 3 s outage recovery | verified, 3.4 s without progress (Graph 5) |
| O5 clean failure | **[aborted after x s]** |
| O6 measurement output | one CSV row per transfer on both sides, progress line every second |
