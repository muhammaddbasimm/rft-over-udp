# Running a transfer in the Linux Mint VM

Run these commands from the repository root. The VM needs Python 3 and
iproute2 (`ip` and `tc`). The scripts use `sudo` to manage the two network
namespaces and the veth link inside the VM.

```bash
sudo bash experiments/setup_net.sh up
sudo ip netns exec rft-client ping -c 2 10.200.1.2
```

Start the server in one VM terminal:

```bash
sudo ip netns exec rft-server python3 server.py --host 10.200.1.2 \
  --port 9000 --out received --csv results/server.csv
```

Run the client in another VM terminal:

```bash
mkdir -p testfiles
dd if=/dev/urandom of=testfiles/smoke.bin bs=1M count=1 status=none
sudo DELAY_MS=10 LOSS=1 bash experiments/run_transfer.sh \
  testfiles/smoke.bin results/client.csv --port 9000 --mode gbn --window 16 --rto 0.3
sha256sum testfiles/smoke.bin received/smoke.bin
```

Check that the client reports verification, the SHA-256 hashes match, and
both CSVs contain a row for the run. The runner records the netem settings
as client CSV tags and clears netem on exit. Delay is applied per direction
(10 ms on each end adds about 20 ms to the round-trip time), and loss and the
other percentages apply independently to outbound traffic on each end.
Defaults are zero. Leave simulator flags off for netem experiments.

To set the impairment for manual tests, pass the full desired configuration
each time. Omitted settings revert to zero. Reordering needs a positive
delay. For concurrent uploads, configure the link once and launch the clients
directly with `ip netns exec rft-client` using distinct input basenames.

```bash
sudo bash experiments/set_netem.sh --delay-ms 10 --loss 1 \
  --duplicate 5 --reorder 25 --corrupt 1
sudo bash experiments/set_netem.sh --clear
```

Stop the server with Ctrl+C and then remove the namespaces:

```bash
sudo bash experiments/setup_net.sh down
```
