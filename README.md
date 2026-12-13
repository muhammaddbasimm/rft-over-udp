# Reliable File Transfer over UDP

**EE-347 Computer Networks, NUST, BSDS 3A, Group 1**  
Muhammad Basim (547333) and Asad Naeem (541495)

This Python client uploads one non-empty file to a UDP server. It can send one packet at a time (stop-and-wait) or keep up to 64 packets in flight (Go-Back-N). The receiver checks the CRC32 of each packet, writes blocks in order and verifies the size and SHA-256 of the completed file.

[Results and tables](results/graphs/tables.md) · [Report sections 1–5](report/basim_background_design_implementation.md) · [Linux experiment setup](experiments/README.md)

## Run a local demo

Use Python 3.10 or newer. The client, server and tests use the standard library. Run the commands from the repository root. On Windows, replace `python3` with `py -3`. Use a trusted network and a dedicated output directory. A new upload can overwrite an existing file with the same name.

**Terminal 1** starts the server on localhost. Leave it running while you use the second terminal.

```bash
python3 server.py --host 127.0.0.1 --port 9000 --out received/demo --csv received/demo-server.csv
```

**Terminal 2** creates two identical 1 MiB files with distinct names, uploads one in each mode and compares the saved files with the originals. Run the commands in order.

```bash
python3 -c "from pathlib import Path; import os; p=Path('testfiles'); p.mkdir(exist_ok=True); data=os.urandom(1048576); (p/'sw.bin').write_bytes(data); (p/'gbn.bin').write_bytes(data)"
python3 client.py testfiles/sw.bin --mode sw --csv received/demo-client.csv
python3 client.py testfiles/gbn.bin --mode gbn --window 16 --csv received/demo-client.csv
python3 -c "from pathlib import Path; assert all((Path('testfiles')/n).read_bytes()==(Path('received/demo')/n).read_bytes() for n in ('sw.bin','gbn.bin')); print('Both files match')"
```

Both client commands should print `verified` and the final command should print `Both files match`. The server stays up until you press Ctrl+C. The client defaults to 127.0.0.1 on port 9000.

To see retransmissions, leave the server running and repeat the Go-Back-N upload with 2% simulated loss on the client’s outgoing packets.

```bash
python3 client.py testfiles/gbn.bin --mode gbn --window 16 --sim-loss 0.02 --csv received/demo-client.csv
```

The client displays progress, packets sent, retransmissions, elapsed time and goodput. A verified transfer exits with code 0, an integrity failure with 1 and an abort with 2. The default retransmission timeout is 0.3 s. During DATA transfer, the sender aborts after 20 consecutive timeouts or 9 s without a new ACK.

## Run the tests

```bash
python3 -m unittest discover -v
```

The default suite skips two longer tests. To include the 10 MiB loss test and the pair of concurrent 10 MiB uploads, run the following in Bash.

```bash
RFT_LONG=1 python3 -m unittest discover -v
```

The integration tests open local UDP sockets and use temporary files. They start their own servers.

## Read or regenerate the results

All 200 uploads across 195 automated runs passed both the server and runner hash checks. Five runs used two clients each. At 50 ms one-way delay and 0% loss, Go-Back-N with a window of 16 achieved 16.4 times the mean goodput of stop-and-wait.

| Scenario | Conditions | Output |
|---|---|---|
| S1 | No added impairment, 1 and 10 MiB | [Table 1](results/graphs/tables.md) |
| S2 | 10, 50 and 100 ms one-way delay | [Completion time](results/graphs/graph1_delay_completion.png) |
| S3 | 0%, 1%, 5% and 10% loss each way | [Goodput](results/graphs/graph2_loss_goodput.png) and [retransmissions](results/graphs/graph3_loss_retransmissions.png) |
| S4 | Windows 1, 2, 4, 8, 16, 32 and 64 | [Window sweep](results/graphs/graph4_window_goodput.png) |
| S5 | Two simultaneous 10 MiB uploads | [Table 2](results/graphs/tables.md) |
| S6 | Three-second outage during a 10 MiB upload | [Sequence trace](results/graphs/graph5_s6_outage_seq.png) |
| S7 | Server stopped during an upload | [Client rows](results/s7_client.csv) |
| S8 | Duplication, reordering and corruption tested separately | [Table 3](results/graphs/tables.md) |

To regenerate the five plots from the committed data, install Matplotlib and write the output to a separate directory.

```bash
python3 experiments/plot.py --out received/plots-preview
```

**S7 timing.** Use the annotated [Table 3](results/graphs/tables.md) for the report. The current plotting script compares the entire transfer time with the 10 s threshold. The objective measures time from server shutdown to client exit. The CSV has no shutdown timestamp. Running the plotter without `--out` overwrites the annotated table.

## Reproduce the Linux experiments

Use a Linux VM with Bash, Python 3, iproute2, network namespaces and kernel support for netem. Matplotlib draws the graphs. TShark is needed only for packet capture. On Linux Mint, install the packages with the following commands.

```bash
sudo apt update
sudo apt install python3 iproute2 python3-matplotlib tshark
```

Stop any manually started experiment server first. The runner manages its own server, test files and network settings. It creates the namespaces if needed. Run from a dedicated checkout because the runner writes files under `received/` and `testfiles/`.

**Preview the plan.** The runner skips verified rows. The committed `results/` folder already contains a complete matrix, so use an empty results directory for new measurements.

```bash
mkdir -p received/matrix
python3 experiments/run_matrix.py S1 S8 S2 S3 S5 S4 --results received/matrix --dry-run
```

**Reproduce one scenario and its graph.** S2 takes 30 runs. The plotter skips graphs whose data are missing.

```bash
sudo python3 experiments/run_matrix.py S2 --results received/matrix && python3 experiments/plot.py --results received/matrix
```

**Run or resume the full automated matrix.** The same directory lets the runner reuse the completed S2 rows. The original full run took about 168 minutes in our VM. Keep the VM awake.

```bash
sudo python3 experiments/run_matrix.py S1 S8 S2 S3 S5 S4 --results received/matrix
python3 experiments/plot.py --results received/matrix
sudo bash experiments/setup_net.sh down
```

Check the summary for zero failed runs and inspect `received/matrix/matrix_log.csv`. Every successful upload should have exit code 0 and `hash_match=True`. Use a new empty directory for another independent trial. The runner appends rows to existing files.

### Manual scenarios and packet captures

Follow the [two-terminal setup](experiments/README.md) for individual transfers. Use netem percentages for these experiments and keep the client’s simulation flags off.

- **S6** starts with Go-Back-N, a 10 MiB file, a window of 16, 10 ms delay and no loss. While DATA is flowing, use a third terminal to apply 100% loss for three seconds and then restore the original delay. Check for a verified transfer and a gap in the [sequence trace](results/s6_seq.csv).
- **S7** starts each mode separately. Stop the server during DATA and record the shutdown and client exit times on the same clock. Expect client exit code 2 within 10 s. Restart the server before the next run.
- **S8** verified all ten uploads with 1% corruption. The receiver recorded zero CRC failures in those runs. The damaged-packet test in [test_server.py](tests/test_server.py) checks CRC rejection directly.

For S6, run the following commands during the transfer.

```bash
sudo bash experiments/set_netem.sh --delay-ms 10 --loss 100
sleep 3
sudo bash experiments/set_netem.sh --delay-ms 10
```

To inspect a single transfer, start a capture before starting the client. Stop TShark with Ctrl+C after the client exits. Use classic pcap and a writable temporary path.

```bash
sudo ip netns exec rft-client tshark -i rft-c -F pcap -w /tmp/rft-run.pcap
```

Decode the capture and export sequence numbers. For the loss-free check, supply the client CSV from that same run. The decoder compares its last row. Sender-side netem drops may occur before capture, so counts can differ during loss.

```bash
mkdir -p captures
sudo cp /tmp/rft-run.pcap captures/run.pcap
sudo chown "$USER" captures/run.pcap
python3 experiments/check_capture.py captures/run.pcap --layout --compare results/client.csv --seq-out captures/run_seq.csv
```

## Code layout

| File | Responsibility |
|---|---|
| [packet.py](packet.py) | 20-byte header, payload codecs and CRC32 |
| [sender.py](sender.py) | Sliding window, cumulative ACKs, timeout and retransmissions |
| [client.py](client.py) | START and FIN exchanges, progress, exit codes and client CSV |
| [receiver.py](receiver.py) | In-order writes, duplicate handling and final SHA-256 check |
| [server.py](server.py) | Single-socket event loop, transfer lookup and cleanup |
| [stats.py](stats.py) | Goodput and CSV logging |
| [simnet.py](simnet.py) | Local loss and corruption simulation |
