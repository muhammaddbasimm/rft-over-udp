# Results tables

Generated with experiments/plot.py and annotated for S7 and S8. Values are mean ± sample standard deviation over verified runs.

### Table 1. S1, normal operation (no netem)

| Mode | File | Verified | Completion (s) | Goodput (kbps) | Retransmissions |
|---|---|---|---|---|---|
| Stop-and-wait | 1 MB | 5/5 | 0.16 ± 0.06 | 61684 ± 29780 | 0.0 ± 0.0 |
| Stop-and-wait | 10 MB | 5/5 | 0.70 ± 0.34 | 146683 ± 72046 | 0.0 ± 0.0 |
| Go-Back-N (N = 16) | 1 MB | 5/5 | 0.03 ± 0.02 | 305269 ± 124637 | 0.0 ± 0.0 |
| Go-Back-N (N = 16) | 10 MB | 5/5 | 0.30 ± 0.15 | 368181 ± 219050 | 0.0 ± 0.0 |

### Table 2. S5, two clients at once (10 MB each, 10 ms delay, 1% loss)

| Run | Client | Result | Completion (s) | Goodput (kbps) | Retransmissions |
|---|---|---|---|---|---|
| 1 | 1 | verified | 50.33 | 1667 | 1776 |
| 1 | 2 | verified | 51.00 | 1645 | 1776 |
| 2 | 1 | verified | 43.16 | 1944 | 1371 |
| 2 | 2 | verified | 50.27 | 1669 | 1744 |
| 3 | 1 | verified | 46.71 | 1796 | 1568 |
| 3 | 2 | verified | 45.32 | 1851 | 1520 |
| 4 | 1 | verified | 50.67 | 1655 | 1712 |
| 4 | 2 | verified | 52.96 | 1584 | 1772 |
| 5 | 1 | verified | 50.41 | 1664 | 1616 |
| 5 | 2 | verified | 55.33 | 1516 | 1792 |
| mean | 1 | 5/5 verified | 48.26 ± 3.28 | 1745 ± 125 | 1608.6 ± 155.6 |
| mean | 2 | 5/5 verified | 50.97 ± 3.72 | 1653 ± 126 | 1720.8 ± 113.6 |

### Table 3. S7 and S8, pass or fail with counters

| Scenario | Configuration | Pass | Retransmissions | Receiver discarded (dup + out of order) | Receiver CRC failures | Notes |
|---|---|---|---|---|---|---|
| S7 | Stop-and-wait, server killed | Yes (reported) | 19 | – | – | Aborted after 20 timeouts. The handover reports 7 s from server shutdown to client exit. Total runtime was 19.597 s. |
| S7 | Go-Back-N (N = 16), server killed | Yes (reported) | 304 | – | – | Aborted after 20 timeouts. The handover reports 6 s from server shutdown to client exit. Total runtime was 12.019 s. |
| S8 | gbn_corrupt1 | 5/5 | 119.0 ± 60.7 | 110.2 ± 56.6 | 0.0 ± 0.0 | |
| S8 | gbn_duplicate5 | 5/5 | 0.0 ± 0.0 | 50.2 ± 11.3 | 0.0 ± 0.0 | |
| S8 | gbn_reorder25 | 5/5 | 3762.2 ± 82.0 | 3762.2 ± 82.0 | 0.0 ± 0.0 | |
| S8 | sw_corrupt1 | 5/5 | 19.4 ± 3.5 | 8.2 ± 4.1 | 0.0 ± 0.0 | |
| S8 | sw_duplicate5 | 5/5 | 0.0 ± 0.0 | 51.4 ± 6.4 | 0.0 ± 0.0 | |
| S8 | sw_reorder25 | 5/5 | 0.0 ± 0.0 | 0.0 ± 0.0 | 0.0 ± 0.0 | |

**S7 timing.** O5 allows 10 seconds from server shutdown to client exit. The CSV records the entire transfer duration and has no shutdown timestamp. The two post-shutdown intervals above come from the project handover. The separate Go-Back-N attempt that received no START_ACK never entered the data phase and is excluded.

**S8 corruption.** All 10 transfers with 1% corruption verified. The receiver recorded zero CRC failures, so these runs alone do not demonstrate application-level CRC rejection.

### Objective checks

- O1: 200 of 200 transfers verified across 195 matrix runs (SHA-256 match reported by the server).
- O1 (runner's own hash check): 200 of 200 received files match the original.
- O2: at 50 ms delay and 0% loss, Go-Back-N N = 16 gives 1023 kbps against 62 kbps for stop-and-wait, 16.4 times. Target at least 5: met.
- O3: two concurrent clients verified in every S5 run: yes.

### All configurations (mean ± std over verified runs)

| Scenario | Config | Verified | Completion (s) | Goodput (kbps) | Retx | Timeouts |
|---|---|---|---|---|---|---|
| S1 | gbn_10mb | 5/5 | 0.30 ± 0.15 | 368181 ± 219050 | 0.0 ± 0.0 | 0.0 ± 0.0 |
| S1 | gbn_1mb | 5/5 | 0.03 ± 0.02 | 305269 ± 124637 | 0.0 ± 0.0 | 0.0 ± 0.0 |
| S1 | sw_10mb | 5/5 | 0.70 ± 0.34 | 146683 ± 72046 | 0.0 ± 0.0 | 0.0 ± 0.0 |
| S1 | sw_1mb | 5/5 | 0.16 ± 0.06 | 61684 ± 29780 | 0.0 ± 0.0 | 0.0 ± 0.0 |
| S2 | gbn_d10 | 5/5 | 1.66 ± 0.12 | 5062 ± 361 | 0.0 ± 0.0 | 0.0 ± 0.0 |
| S2 | gbn_d100 | 5/5 | 15.17 ± 1.14 | 555 ± 39 | 19.2 ± 28.6 | 1.2 ± 1.8 |
| S2 | gbn_d50 | 5/5 | 8.34 ± 1.23 | 1023 ± 152 | 0.0 ± 0.0 | 0.0 ± 0.0 |
| S2 | sw_d10 | 5/5 | 25.81 ± 0.76 | 325 ± 10 | 0.0 ± 0.0 | 0.0 ± 0.0 |
| S2 | sw_d100 | 5/5 | 244.53 ± 9.13 | 34 ± 1 | 35.8 ± 9.6 | 35.8 ± 9.6 |
| S2 | sw_d50 | 5/5 | 134.50 ± 6.62 | 62 ± 3 | 0.2 ± 0.4 | 0.2 ± 0.4 |
| S3 | gbn_l0 | 5/5 | 8.55 ± 0.21 | 982 ± 25 | 0.0 ± 0.0 | 0.0 ± 0.0 |
| S3 | gbn_l1 | 5/5 | 11.04 ± 1.10 | 767 ± 82 | 158.2 ± 53.0 | 10.0 ± 3.1 |
| S3 | gbn_l10 | 5/5 | 52.61 ± 3.79 | 160 ± 12 | 1930.0 ± 159.5 | 121.6 ± 10.5 |
| S3 | gbn_l5 | 5/5 | 26.96 ± 1.48 | 312 ± 18 | 824.0 ± 52.0 | 52.0 ± 3.5 |
| S3 | sw_l0 | 5/5 | 122.74 ± 8.13 | 69 ± 5 | 0.2 ± 0.4 | 0.2 ± 0.4 |
| S3 | sw_l1 | 5/5 | 128.98 ± 4.08 | 65 ± 2 | 25.2 ± 4.8 | 25.2 ± 4.8 |
| S3 | sw_l10 | 5/5 | 186.72 ± 12.18 | 45 ± 3 | 229.2 ± 30.2 | 229.2 ± 30.2 |
| S3 | sw_l5 | 5/5 | 149.95 ± 8.92 | 56 ± 3 | 118.4 ± 10.0 | 118.4 ± 10.0 |
| S4 | gbn_n16_l0 | 5/5 | 7.18 ± 0.12 | 1169 ± 20 | 0.0 ± 0.0 | 0.0 ± 0.0 |
| S4 | gbn_n16_l5 | 5/5 | 27.70 ± 2.42 | 305 ± 25 | 840.8 ± 92.5 | 54.0 ± 5.3 |
| S4 | gbn_n1_l0 | 5/5 | 116.04 ± 7.63 | 73 ± 4 | 0.0 ± 0.0 | 0.0 ± 0.0 |
| S4 | gbn_n1_l5 | 5/5 | 150.56 ± 5.89 | 56 ± 2 | 112.8 ± 13.3 | 112.8 ± 13.3 |
| S4 | gbn_n2_l0 | 5/5 | 61.36 ± 4.22 | 137 ± 10 | 0.4 ± 0.9 | 0.2 ± 0.4 |
| S4 | gbn_n2_l5 | 5/5 | 75.97 ± 1.82 | 110 ± 3 | 112.4 ± 5.2 | 56.2 ± 2.6 |
| S4 | gbn_n32_l0 | 5/5 | 3.76 ± 0.07 | 2234 ± 44 | 0.0 ± 0.0 | 0.0 ± 0.0 |
| S4 | gbn_n32_l5 | 5/5 | 22.47 ± 1.07 | 374 ± 19 | 1568.4 ± 99.4 | 50.2 ± 3.0 |
| S4 | gbn_n4_l0 | 5/5 | 28.31 ± 0.24 | 296 ± 2 | 0.0 ± 0.0 | 0.0 ± 0.0 |
| S4 | gbn_n4_l5 | 5/5 | 46.65 ± 2.45 | 180 ± 9 | 204.4 ± 32.3 | 51.4 ± 8.0 |
| S4 | gbn_n64_l0 | 5/5 | 2.01 ± 0.10 | 4179 ± 191 | 0.0 ± 0.0 | 0.0 ± 0.0 |
| S4 | gbn_n64_l5 | 5/5 | 23.86 ± 2.88 | 355 ± 41 | 3479.0 ± 389.0 | 56.4 ± 6.3 |
| S4 | gbn_n8_l0 | 5/5 | 14.17 ± 0.31 | 592 ± 13 | 0.0 ± 0.0 | 0.0 ± 0.0 |
| S4 | gbn_n8_l5 | 5/5 | 34.90 ± 2.93 | 242 ± 20 | 439.6 ± 44.5 | 55.4 ± 5.6 |
| S5 | gbn_2clients | 10/10 | 49.62 ± 3.61 | 1699 ± 128 | 1664.7 ± 141.4 | 104.1 ± 8.8 |
| S8 | gbn_corrupt1 | 5/5 | 4.14 ± 1.05 | 2142 ± 578 | 119.0 ± 60.7 | 7.6 ± 3.6 |
| S8 | gbn_duplicate5 | 5/5 | 1.62 ± 0.05 | 5192 ± 166 | 0.0 ± 0.0 | 0.0 ± 0.0 |
| S8 | gbn_reorder25 | 5/5 | 78.43 ± 1.51 | 107 ± 2 | 3762.2 ± 82.0 | 236.4 ± 4.7 |
| S8 | sw_corrupt1 | 5/5 | 31.67 ± 0.98 | 265 ± 8 | 19.4 ± 3.5 | 19.4 ± 3.5 |
| S8 | sw_duplicate5 | 5/5 | 25.08 ± 0.97 | 335 ± 13 | 0.0 ± 0.0 | 0.0 ± 0.0 |
| S8 | sw_reorder25 | 5/5 | 18.85 ± 0.56 | 445 ± 13 | 0.0 ± 0.0 | 0.0 ± 0.0 |
