# Demo script

About 12 minutes, in the Linux VM, single-machine setup (client and server in
two namespaces joined by a veth link with netem). Each step lists the command,
what to say and what the audience should see. Fallbacks are at the end.

## Before the demo (do this 10 minutes early)

Three terminals open in the repository root, each with a large font. Call them
**SERVER**, **CLIENT** and **NET**.

```bash
git pull
sudo -v                                    # cache the sudo password
sudo bash experiments/setup_net.sh down    # ignore errors if nothing is up
sudo bash experiments/setup_net.sh up
sudo bash experiments/set_netem.sh --clear
mkdir -p testfiles received/demo
head -c 102400   /dev/urandom > testfiles/small.bin      # 100 KiB, 100 packets
head -c 10485760 /dev/urandom > testfiles/big.bin        # 10 MiB
cp testfiles/big.bin testfiles/big2.bin
sudo ip netns exec rft-client ping -c 1 10.200.1.2       # link works
```

Have `results/graphs/` open in a file browser and the report ready for step 10.

## 1. Start the server (SERVER), 30 s

```bash
sudo ip netns exec rft-server python3 server.py --host 10.200.1.2 --port 9000 \
    --out received/demo --csv received/demo-server.csv
```

**Say:** one UDP socket and one event loop. Transfers are kept apart by client
address and transfer ID, so one port serves several uploads.
**See:** `listening on 10.200.1.2:9000`.

## 2. Stop-and-wait against Go-Back-N at 50 ms (NET, CLIENT), 2 min

```bash
# NET
sudo bash experiments/set_netem.sh --delay-ms 50
# CLIENT
sudo ip netns exec rft-client python3 client.py testfiles/small.bin --server 10.200.1.2 --mode sw
sudo ip netns exec rft-client python3 client.py testfiles/small.bin --server 10.200.1.2 --mode gbn --window 16
```

**Say:** netem adds 50 ms in each direction, so a round trip is about 100 ms.
Stop-and-wait waits a round trip for every packet. Go-Back-N keeps 16 packets
in flight.
**See:** the progress line updating every second. Stop-and-wait takes about
13 s for 100 packets, and Go-Back-N about 1 s. Both print `verified`. The SERVER
log shows START, the mode and a `done: verified` line for each.
**Link to results:** Graph 1 and O2. Over the full matrix the speedup was 16.4×
at 50 ms.

## 3. Loss and retransmission (NET, CLIENT), 1.5 min

```bash
# NET
sudo bash experiments/set_netem.sh --delay-ms 50 --loss 5
# CLIENT
sudo ip netns exec rft-client python3 client.py testfiles/small.bin --server 10.200.1.2 --mode gbn --window 16
```

**Say:** 5% loss each way. A lost packet means the receiver discards everything
after it and repeats its cumulative ACK. The sender's single timer fires, and it
resends the whole window.
**See:** `retx` climbs in the progress line. The SERVER `done` line counts the
out-of-order packets it discarded. The file still verifies.
**Link to results:** Graphs 2 and 3. Go-Back-N resends 6 to 8 times as much as
stop-and-wait but stays ahead on goodput.

## 4. Integrity check (CLIENT), 30 s

```bash
sha256sum testfiles/small.bin received/demo/small.bin
echo $?
```

**Say:** the client sends the SHA-256 in START. On FIN the server hashes the file
it wrote and answers verified or integrity failure in FIN-ACK. Here we check it
by hand too.
**See:** two identical hashes. The client's exit code after an upload is 0 for
verified, 1 for an integrity failure and 2 for an abort.

## 5. Two clients at once (NET, CLIENT), 1.5 min

```bash
# NET
sudo bash experiments/set_netem.sh --delay-ms 10 --loss 1
# CLIENT (one line, both start together)
sudo ip netns exec rft-client python3 client.py testfiles/big.bin  --server 10.200.1.2 -q & \
sudo ip netns exec rft-client python3 client.py testfiles/big2.bin --server 10.200.1.2 -q; wait
```

**Say:** two 10 MiB uploads to the same port with no thread per client. The
server's dictionary is keyed by (IP, port, transfer ID).
**See:** two START lines with different ports and transfer IDs in SERVER, and
then two `verified` lines. This takes about 50 s, so explain the server loop
(`server.py`, `handle_datagram`) while it runs.
**Link to results:** Table 2, O3.

## 6. Outage and recovery (NET, CLIENT), 1 min

```bash
# NET
sudo bash experiments/set_netem.sh --delay-ms 10
# CLIENT
sudo ip netns exec rft-client python3 client.py testfiles/big.bin --server 10.200.1.2 --mode gbn
# NET, while the progress line is moving:
sudo bash experiments/set_netem.sh --delay-ms 10 --loss 100; sleep 3; sudo bash experiments/set_netem.sh --delay-ms 10
```

**Say:** for 3 s nothing gets through. The sender keeps timing out and resending
the window, but 3 s is far below its abort limit.
**See:** the percentage stops for about 3 s, `retx` jumps, then the upload
continues and verifies.
**Link to results:** Graph 5, O4.

## 7. Receiver failure (CLIENT, SERVER), 1 min

```bash
# CLIENT
sudo ip netns exec rft-client python3 client.py testfiles/big.bin --server 10.200.1.2 --mode gbn; echo "exit code $?"
# SERVER, while the upload is running: press Ctrl+C
```

**Say:** the sender gives up after 20 timeouts in a row, which is 20 × 0.3 s =
6 s. It also has a 9 s cap with no progress, so it always exits within 10 s.
**See:** `error: transfer aborted (20 timeouts in a row, receiver not
responding)` about 6 s after Ctrl+C, then `exit code 2`.
**Link to results:** Table 3 S7, O5. Restart the server (step 1) afterwards.

## 8. Corrupted packets and our CRC32 (CLIENT), 1 min

```bash
# NET
sudo bash experiments/set_netem.sh --clear
# CLIENT
sudo ip netns exec rft-client python3 client.py testfiles/big.bin --server 10.200.1.2 --mode gbn --sim-corrupt 0.01
```

**Say:** `--sim-corrupt` flips one bit in 1% of the client's packets before they
reach the socket. The receiver's CRC32 over header and payload catches them, and
it drops them without an ACK. Mention the report's S8 finding: netem corruption
is caught first by the kernel's UDP checksum, so our CRC never sees it. That is
why we show CRC rejection this way.
**See:** the SERVER `done` line reports a non-zero `CRC fail` count, and the
client prints `verified`.

## 9. Packet format on the wire (optional, 1 min)

```bash
mkdir -p captures
sudo ip netns exec rft-client tshark -i rft-c -F pcap -w /tmp/demo.pcap & sleep 2
sudo ip netns exec rft-client python3 client.py testfiles/small.bin --server 10.200.1.2 -q
sudo pkill tshark; sudo cp /tmp/demo.pcap captures/demo.pcap; sudo chown "$USER" captures/demo.pcap
python3 experiments/check_capture.py captures/demo.pcap --layout | head -30
```

**See:** the 20-byte header decoded field by field at offsets 0 to 16 (C1).

## 10. Results (report or file browser), 2 min

Show Graphs 1 to 5 and `results/graphs/tables.md`, with one sentence for each:

- **Graph 1:** both lines straight. Go-Back-N is about 16× faster at every delay.
- **Graph 2:** Go-Back-N's lead shrinks from 14× at 0% loss to 3.6× at 10%.
- **Graph 3:** Go-Back-N retransmits 6 to 8× more, because a timeout resends the whole window.
- **Graph 4:** at 0% loss goodput doubles with each doubling of N. At 5% loss it stops gaining after N = 32.
- **Graph 5:** a 3.4 s flat section during the outage, then the upload continues.
- **Table 3:** with 25% netem reordering, Go-Back-N was 47× slower, while stop-and-wait was unaffected. This is the case for Selective Repeat.
- **Summary:** 200 of 200 uploads verified, and O1 to O6 met.

## Clean up

```bash
sudo bash experiments/setup_net.sh down
```

## If something goes wrong

- **The VM or netem fails:** run the localhost demo from the README on Windows
  (`py -3 server.py ...`, `py -3 client.py ... --sim-loss 0.02`). This covers
  steps 1 to 5, 7 and 8, but without real delay, so Go-Back-N's speedup will look
  smaller.
- **`setup_net.sh up` says a namespace exists:** run `sudo bash
  experiments/setup_net.sh down` first.
- **Address already in use:** an old server is still running. Use `sudo pkill -f server.py`.
- **Anything else:** play Basim's backup screen recording and talk over it.

## Who explains what in the viva

| Module | Main speaker | Backup |
|---|---|---|
| packet.py, sender.py, client.py, simnet.py | Basim | Asad |
| receiver.py, server.py, stats.py | Asad | Basim |
| experiments/ (netem scripts, runner, plots) | Asad | Basim |
| check_capture.py and captures | Basim | Asad |
