# Reliable File Transfer over UDP

EE-347 Computer Networks, NUST, BSDS 3A, Group 1

Muhammad Basim (547333) and Asad Naeem (541495)    /    Dr. Raabia Mumtaz

## 1. Introduction

If a server writes a block of a file and the acknowledgement gets lost, the client may send the same block again. Writing it twice would corrupt the file. Ignoring it without replying would leave the client waiting. Our receiver solves both problems by writing each block once and acknowledging the next block it needs.

We built a Python application that uploads a file over UDP and checks the copy on disk. We compared stop-and-wait, which permits one outstanding packet, with Go-Back-N, which permits several. We measured completion time, retransmissions and goodput, the rate at which the receiver obtains useful file data. With 50 ms of delay in each direction and no added loss, Go-Back-N with a window of 16 delivered 16.4 times the mean goodput of stop-and-wait. Section 7 presents the measurements.

## 2. Background

### 2.1 Reliable delivery over UDP

The User Datagram Protocol (UDP) preserves message boundaries but offers no guarantee of delivery, ordering or duplicate suppression [1]. We therefore gave each DATA packet a sequence number and used acknowledgements (ACKs) and a retransmission timer to recover missing data [2].

The original Trivial File Transfer Protocol (TFTP) uses a similar exchange in which the sender waits for an ACK before sending the next block [3]. A later TFTP extension allows several blocks per window [4]. Our protocol uses its own packet format, cumulative ACKs and a final SHA-256 check of the uploaded file.

### 2.2 The cost of waiting for an ACK

We use binary file sizes throughout. The 1 MB and 10 MB labels in the experiment logs denote 1 MiB and 10 MiB respectively. A 1 MiB file contains 1,024 blocks of 1,024 bytes. With 50 ms of one-way delay, each round trip takes about 100 ms. If we ignore processing, transmission time, setup and teardown, stop-and-wait spends about 1,024 × 0.1 = 102.4 s waiting for acknowledgements. With 16 packets in flight, the same estimate falls to 64 × 0.1 = 6.4 s.

This estimate assumes that every packet arrives in order. A larger window also increases the number of packets that may need to be sent again after a single loss. We tested that trade-off by varying the window at both 0% and 5% loss.

## 3. System architecture and objectives

### 3.1 Upload path

The client reads a local file and sends it as a sequence of UDP datagrams. The server listens on one IPv4 port and maintains separate state for each upload. Figure 1 shows the test setup. During the concurrency experiment, two client processes shared the client namespace and used different source ports and file names.

| Client namespace | Virtual Ethernet link | Server namespace |
|---|---|---|
| rft-client / 10.200.1.1 | START, DATA, FIN → | rft-server / 10.200.1.2 |
| rft-c | ← START_ACK, ACK, FIN_ACK | rft-s / UDP port 9000 |

*Figure 1. Linux netem applies impairments independently to traffic leaving each end of the link.*

### 3.2 Acceptance criteria

We defined six objectives before testing. The scenario numbers refer to the experiments described in Section 6.5.

| Objective | Acceptance criterion | Evidence |
|---|---|---|
| O1   Delivery | The received size and SHA-256 match for every completed test upload, including impaired links. | S1–S5, S8 |
| O2   Goodput | At 50 ms one way and 0% loss, a window of 16 achieves at least 5× the goodput of stop-and-wait for 1 MiB. | S2 |
| O3   Concurrency | Both clients finish simultaneous 10 MiB uploads and both files verify. | S5 |
| O4   Recovery | The transfer resumes after 3 s of complete loss and the file verifies. | S6 |
| O5   Failure | After the server stops mid-transfer, the client reports an error and exits within 10 s of the shutdown. | S7 |
| O6   Measurement | The client displays progress and records elapsed time, goodput, packet counts and retries in a CSV file. | Client log and capture |

### 3.3 Scope

We designed the application for single-file uploads between trusted hosts in a controlled network. The client accepts non-empty files. Both modes use a fixed timeout and a fixed window for each transfer. We excluded Selective Repeat, adaptive timeouts, congestion control, encryption and resumption after a process restart. A short link outage is recoverable while both processes retain their state.

## 4. Protocol design

### 4.1 Packet format

Each UDP datagram carries one Reliable File Transfer (RFT) packet. We use a 20-byte header in network byte order and up to 1,024 bytes of payload. A full DATA packet therefore occupies 1,044 bytes in UDP’s payload and 1,072 bytes including the 8-byte UDP and 20-byte IPv4 headers without options. This fits within the test link’s 1,500-byte MTU.

| Byte offset | Field | Bytes | Meaning |
|---|---|---|---|
| 0 | Type | 1 | Identifies one of the seven packet types. |
| 1 | Flags | 1 | Bit 0 marks the last DATA packet. |
| 2–3 | Transfer ID | 2 | Identifies an upload together with the client address and port. |
| 4–7 | Sequence | 4 | Zero-based DATA packet number. |
| 8–11 | ACK | 4 | Next sequence number the receiver expects. |
| 12–13 | Window | 2 | ACKs echo the window size requested at setup. |
| 14–15 | Length | 2 | Number of payload bytes after the header. |
| 16–19 | CRC32 | 4 | Checksum of the header and payload, computed with this field set to zero. |

*Header layout in packet.py. Offsets start at the first byte of the UDP payload.*

### 4.2 Setup, data and completion

**Setup.** The client chooses a random non-zero 16-bit transfer ID. START (1) carries the mode (1 byte), window (2 bytes), file size (8 bytes), SHA-256 digest (32 bytes) and UTF-8 file name. The server opens the output file and returns START_ACK (2). If that reply is lost, a repeated START receives another reply without reopening the file.

**Data.** DATA (3) carries file bytes. ACK (4) confirms every packet below the ACK number. The client waits until the receiver has acknowledged the entire file before sending FIN (5). The last-packet flag alone never establishes success.

**Completion.** On FIN, the receiver closes the file and checks its length. If the length matches, it reads the file back and compares its SHA-256 digest with the value in START. FIN_ACK (6) carries one status byte, 0 for verified or 1 for integrity failure.

**Errors.** The server sends ERROR (7) if it cannot open the file, rejects the START metadata or receives a valid non-START packet for an unknown transfer. A packet that fails the CRC check is discarded without a reply.

### 4.3 Sliding window and cumulative ACKs

The sender tracks the oldest unacknowledged packet, `base`, and the next unsent packet, `nextseq`. Their difference is the number of outstanding packets. For a window of size N, the sender maintains the following condition.

**0 ≤ nextseq − base ≤ N**

The sender fills the window and keeps each encoded packet for possible retransmission. An ACK with value a advances the window only when `base < a ≤ nextseq`. The sender then releases all buffered packets below a. A duplicate ACK leaves the timer and the window unchanged.

Stop-and-wait sets N to 1. Go-Back-N permits N from 1 to 64.

The receiver uses the same rule in either mode. It writes a block only when its sequence number equals `expected` and the payload fits within the declared file size. Older blocks are duplicates. Later blocks leave a gap. In both cases the receiver discards the block and repeats its current ACK.

### 4.4 What happens when DATA 2 is lost

Consider a four-packet file with N = 4. The sender transmits packets 0 through 3. DATA 2 is lost, but DATA 3 reaches the server. The example assumes that all ACKs arrive.

| Event | Receiver action | Sender state or action |
|---|---|---|
| DATA 0 and 1 arrive | Writes both blocks. Sends ACK 1 and then ACK 2. | base = 2. Packets 2 and 3 remain outstanding. |
| DATA 3 arrives | Discards 3 and repeats ACK 2. | The duplicate ACK leaves base at 2. |
| Timer expires | Still expects DATA 2. | Resends both 2 and 3 from the buffer. |
| DATA 2 and 3 arrive | Writes them in order. Sends ACK 3 and ACK 4. | base = 4. The buffer is empty and FIN can be sent. |

*Figure 2. One lost packet causes two retransmissions. The receiver writes each block once.*

If only ACK 3 were lost during recovery, ACK 4 would still acknowledge both packets. This is why an ACK loss sometimes costs nothing in Go-Back-N. In stop-and-wait there is no later ACK to cover the loss. The sender waits for the timer and sends the same packet again.

### 4.5 Why we chose Go-Back-N

Selective Repeat could retain packet 3 so that only packet 2 would need retransmission. That would reduce retransmissions, but the receiver would need to buffer later packets and track which ones had arrived [2]. Go-Back-N lets the receiver write directly to disk in sequence. This choice also gives us a simple baseline for comparison. Setting the window to one reproduces stop-and-wait with the same packet format and receiver.

## 5. Implementation

### 5.1 Packet encoding and the client

We implemented the protocol in Python using IPv4 datagram sockets. The application handles acknowledgements, buffering, retries and verification. The source files discussed here correspond to commit `5b900b9` [5].

In `packet.py`, the format `!BBHIIHHI` packs the eight header fields. The encoder writes a zero checksum, computes `zlib.crc32` over the header and payload, then repacks the header with the result. The decoder checks the header size, declared payload length, checksum and packet type before returning a packet.

In `client.py`, the client hashes the input in 64 KiB blocks before starting the transfer timer. It uses one UDP socket for all three phases. During setup and completion, the client accepts a reply only from the selected server and for the current transfer ID. Each control exchange allows up to 20 attempts by default.

### 5.2 Retransmission and failure handling

In `sender.py`, the sender stores outstanding packets in a dictionary indexed by sequence number. It starts a single timer when the first packet enters an empty window. An advancing ACK restarts the timer if packets remain, or stops it if the window is empty. We use a monotonic clock so that wall-clock changes do not affect elapsed time.

The default retransmission timeout is 300 ms. On expiry, the sender resends every outstanding packet unless it has reached 20 consecutive timeouts. An advancing ACK resets this count. A separate 9 s limit guards against prolonged silence. With N = 16, one timeout can therefore account for as many as 16 DATA retransmissions.

The client returns exit code 0 after verification, 1 for an integrity failure and 2 for an aborted transfer. An abort means the client could not confirm delivery. For example, the server may have completed the file before the last reply was lost.

### 5.3 Concurrent uploads and cleanup

In `server.py`, one non-blocking socket and a selector serve all clients. The server uses the client IP address, source port and transfer ID to find the corresponding `Receiver` in `receiver.py`. Each receiver keeps its own file handle, expected sequence number and counters. Since output paths use the base file name, simultaneous uploads need distinct names.

The server retains a finished receiver for 5 s so it can answer a repeated FIN with the same result. It closes an unfinished receiver after 30 s of inactivity. The server continues listening for other clients after either event.

### 5.4 Progress and performance measurements

During data transfer, the client updates its progress line once per second and once more when the sender stops. It counts acknowledged bytes, capped at the file size, so sending the same packet twice cannot inflate progress. The matrix runner disables this display for batch runs.

The CSV timer covers setup, data transfer and completion. It excludes the client’s initial file hash but includes the server’s final check. For a verified file of B bytes and elapsed time T in seconds, we calculate goodput as follows.

**Goodput (kbps) = 8B / (1,000 × T)**

For example, the first S2 Go-Back-N run at 50 ms delivered 1,048,576 bytes in 7.101 s. The resulting goodput was about 1,181 kbps. Header bytes and retransmissions consume time without increasing the numerator.

The client counts retries of START and FIN separately from DATA retransmissions. The overhead ratio divides all DATA transmissions by the number of original blocks. In S6 the sender made 10,416 transmissions for 10,240 blocks. The extra 176 transmissions give a ratio of 1.017. The shared CSV writer in `stats.py` locks each file during updates so both clients can log their results in S5.

### 5.5 Checks against captured traffic

We used `experiments/check_capture.py` to compare a loss-free transfer with its client log. The capture contained 1,024 DATA packets, 1,024 ACKs and four setup and completion packets. The final DATA sequence was 1,023 and the last ACK was 1,024. Both the capture and the client reported zero DATA retransmissions [5].

The S6 capture illustrates a limit of this comparison. It contains 10,240 distinct DATA packets and no repeats. The client counted an additional 176 attempts during the outage. Packets dropped before the capture point can appear in the sender’s counters without appearing in the trace.

We also tested corruption directly. In `tests/test_server.py`, we flipped a payload bit after encoding a DATA packet. The receiver counted one CRC failure, kept its expected sequence at zero and sent no reply. This isolates the decoder’s behaviour from the network impairments evaluated in Sections 6 and 7.

## References

[1] J. Postel, “User Datagram Protocol,” [RFC 768](https://www.rfc-editor.org/rfc/rfc768.html), August 1980.

[2] J. F. Kurose and K. W. Ross, Computer Networking: A Top-Down Approach, 8th ed., Pearson, 2021, ch. 3, §3.4.

[3] K. Sollins, “The TFTP Protocol (Revision 2),” [RFC 1350](https://www.rfc-editor.org/rfc/rfc1350.html), July 1992.

[4] P. Masotta, “TFTP Windowsize Option,” [RFC 7440](https://www.rfc-editor.org/rfc/rfc7440.html), January 2015.

[5] M. Basim and A. Naeem, Reliable File Transfer over UDP, [commit 5b900b9](https://github.com/muhammaddbasimm/rft-over-udp/tree/5b900b9e57a28f43cf1d88f576cc79eba507e04d), 2026. See results/c1_c11_check.txt, results/s2_client.csv and results/s6_check.txt.
