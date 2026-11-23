# Reliable File Transfer over UDP

EE-347 Computer Networks semester project, Group 1, BSDS 3A.
Muhammad Basim (547333) and Asad Naeem (541495).

A client-server file transfer over UDP with its own reliability layer:
sequence numbers, ACKs, retransmission timer, stop-and-wait and Go-Back-N,
CRC32 per packet and a SHA-256 check of the whole file.

## Layout
- packet.py: header format, pack/unpack, CRC32
- sender.py: stop-and-wait and Go-Back-N sender
- client.py: command line, START/FIN exchange, progress
- receiver.py: per-transfer receiver state, file writing, SHA-256 check
- server.py: socket loop, demultiplexing by transfer
- stats.py: counters, goodput, CSV logging
- simnet.py: debug packet loss for testing without netem
- experiments/: netem setup, test runner, plotting
- tests/: unit tests