# PERF-3 on Linux x64

CPU 14, 120 measured rounds per workload in each run. See [inputs, controls and method](README.md) and [exact commands and pins](plan.json).

## Build costs

One wall measurement per build in each run, excluding the preceding check. No build speed inference.

| Image | Bytes | Run 1 ms | Run 2 ms |
|---|---:|---:|---:|
| tag/first | 313,625 | 13.686 | 10.479 |
| tag/rebuilt | 313,625 | 13.067 | 10.504 |
| release/ojq | 366,950 | 38.843 | 20.775 |
| release/oawk | 191,100 | 22.006 | 11.697 |
| release/ogrep | 271,315 | 19.066 | 14.296 |
| release/ofd | 172,965 | 12.266 | 9.872 |
| current/first | 323,465 | 14.942 | 12.036 |
| current/rebuilt | 323,465 | 13.600 | 10.384 |
| scalar/ojq | 366,930 | 28.852 | 20.860 |
| scalar/oawk | 191,112 | 14.959 | 11.753 |
| scalar/ogrep | 271,327 | 17.522 | 14.167 |
| scalar/ofd | 172,977 | 11.719 | 9.657 |
| optimized/ojq | 366,950 | 25.548 | 20.171 |
| optimized/oawk | 191,100 | 14.347 | 11.874 |
| optimized/ogrep | 271,315 | 16.158 | 14.805 |
| optimized/ofd | 172,965 | 10.485 | 9.820 |

## Run 1

2026-12-13 00:22:38 to 2026-12-13 00:23:28 UTC including warmups. One-minute load ranged from 27.41 to 56.35.

Separate wall medians in ms. CPU time, peak RSS and whole-process wall ns per input byte are medians for optimized Oil. Directory listing uses ns per file visited. The small startup controls have no rate.

| Task | Optimized | Scalar | Release | Blood | Native | CPU ms | KiB | ns/unit |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| latency | 1.1305 | 14.5953 | 1.1427 | 4.1387 | 10.6402 | 1.0820 | 516 | 1.60 |
| delay | 1.6661 | 12.0005 | 1.6769 | 5.1501 | 8.9604 | 1.6125 | 516 | 3.85 |
| platform | 7.7108 | 7.7580 | 8.4169 | 2.8284 | 6.5591 | 7.6135 | 808 | 12.40 |
| label | 4.7314 | 7.0815 | 5.0177 | 1.0720 | 6.3220 | 4.6560 | 808 | 7.61 |
| start-jq | 0.1402 | 0.1366 | 0.1381 | 0.4549 | 1.0120 | 0.1020 | 516 | — |
| column4 | 0.9011 | 14.5420 | 0.9110 | 1.2891 | 4.4177 | 0.8545 | 516 | 1.57 |
| numeric | 2.7047 | 11.0321 | 2.6849 | 1.0088 | 3.2109 | 2.6430 | 516 | 8.80 |
| ragged | 3.2428 | 13.9956 | 3.2373 | 1.2984 | 3.5682 | 3.1645 | 516 | 1.90 |
| prefix | 1.7721 | 15.5434 | 1.7642 | 1.6212 | 3.4697 | 1.7205 | 516 | 1.04 |
| start-awk | 0.1635 | 0.1679 | 0.1631 | 0.3900 | 0.8867 | 0.1250 | 516 | — |
| counts | 9.3836 | 35.5896 | 9.3892 | 8.1244 | 10.8522 | 9.2550 | 524 | 0.68 |
| extension | 1.4663 | 1.4828 | 1.3954 | 1.6236 | 4.2683 | 1.3735 | 516 | 565.92 |
| start-grep | 0.1441 | 0.1431 | 0.1452 | 0.6254 | 0.9471 | 0.1050 | 516 | — |
| start-fd | 0.1267 | 0.1266 | 0.1241 | 0.4795 | 1.9895 | 0.0890 | 516 | — |

### Optimized Oil against Scalar

Wall differences in ms, optimized minus peer. The split gives median differences when optimized Oil ran earlier and later, 60 pairs each.

| Task | Wins / ties / losses | Paired median [95% interval] | Earlier / later | Verdict |
|---|---:|---:|---:|---|
| latency | 120 / 0 / 0 | -13.4765 [-13.5146, -13.4435] | -13.4451 / -13.5165 | Oil faster |
| delay | 120 / 0 / 0 | -10.3379 [-10.3560, -10.2971] | -10.3103 / -10.3444 | Oil faster |
| platform | 80 / 0 / 40 | -0.0384 [-0.0611, -0.0214] | -0.0100 / -0.0645 | Oil faster |
| label | 120 / 0 / 0 | -2.3707 [-2.3902, -2.3486] | -2.3451 / -2.4016 | Oil faster |
| start-jq | 46 / 0 / 74 | +0.0039 [+0.0008, +0.0083] | +0.0066 / +0.0014 | Oil slower |
| column4 | 120 / 0 / 0 | -13.6378 [-13.6632, -13.6144] | -13.6192 / -13.6472 | Oil faster |
| numeric | 120 / 0 / 0 | -8.3381 [-8.3693, -8.3090] | -8.3620 / -8.3257 | Oil faster |
| ragged | 120 / 0 / 0 | -10.7561 [-10.7949, -10.7356] | -10.7441 / -10.7642 | Oil faster |
| prefix | 120 / 0 / 0 | -13.7787 [-13.8090, -13.7405] | -13.7613 / -13.7925 | Oil faster |
| start-awk | 80 / 0 / 40 | -0.0073 [-0.0101, -0.0031] | -0.0036 / -0.0131 | Oil faster |
| counts | 120 / 0 / 0 | -26.3673 [-26.5100, -26.2576] | -26.2142 / -26.4709 | Oil faster |
| extension | 67 / 0 / 53 | -0.1105 [-0.2217, +0.0448] | +0.1826 / -0.3357 | inconclusive |
| start-grep | 55 / 1 / 64 | +0.0008 [-0.0019, +0.0030] | +0.0032 / -0.0025 | inconclusive |
| start-fd | 68 / 0 / 52 | -0.0016 [-0.0035, +0.0004] | -0.0010 / -0.0028 | inconclusive |

### Optimized Oil against Strict release

Wall differences in ms, optimized minus peer. The split gives median differences when optimized Oil ran earlier and later, 60 pairs each.

| Task | Wins / ties / losses | Paired median [95% interval] | Earlier / later | Verdict |
|---|---:|---:|---:|---|
| latency | 73 / 0 / 47 | -0.0087 [-0.0224, -0.0022] | +0.0076 / -0.0260 | Oil faster |
| delay | 71 / 0 / 49 | -0.0134 [-0.0206, +0.0005] | +0.0096 / -0.0312 | inconclusive |
| platform | 117 / 0 / 3 | -0.7076 [-0.7383, -0.6883] | -0.6681 / -0.7406 | Oil faster |
| label | 118 / 0 / 2 | -0.3056 [-0.3182, -0.2694] | -0.2665 / -0.3177 | Oil faster |
| start-jq | 51 / 2 / 67 | +0.0013 [-0.0009, +0.0041] | +0.0033 / -0.0008 | inconclusive |
| column4 | 55 / 0 / 65 | +0.0010 [-0.0054, +0.0093] | +0.0211 / -0.0242 | inconclusive |
| numeric | 41 / 0 / 79 | +0.0204 [+0.0106, +0.0312] | +0.0381 / +0.0054 | Oil slower |
| ragged | 50 / 0 / 70 | +0.0187 [-0.0017, +0.0363] | +0.0624 / -0.0262 | inconclusive |
| prefix | 52 / 0 / 68 | +0.0145 [-0.0082, +0.0324] | +0.0585 / -0.0376 | inconclusive |
| start-awk | 60 / 0 / 60 | -0.0001 [-0.0044, +0.0025] | +0.0016 / -0.0050 | inconclusive |
| counts | 63 / 0 / 57 | -0.0510 [-0.1722, +0.1695] | +0.2835 / -0.2823 | inconclusive |
| extension | 56 / 0 / 64 | +0.0552 [-0.1101, +0.1863] | +0.2990 / -0.3008 | inconclusive |
| start-grep | 58 / 0 / 62 | +0.0008 [-0.0024, +0.0040] | +0.0066 / -0.0043 | inconclusive |
| start-fd | 47 / 1 / 72 | +0.0018 [+0.0001, +0.0033] | +0.0031 / +0.0001 | Oil slower |

### Optimized Oil against Blood

Wall differences in ms, optimized minus peer. The split gives median differences when optimized Oil ran earlier and later, 60 pairs each.

| Task | Wins / ties / losses | Paired median [95% interval] | Earlier / later | Verdict |
|---|---:|---:|---:|---|
| latency | 120 / 0 / 0 | -3.0136 [-3.0303, -2.9891] | -2.9942 / -3.0280 | Oil faster |
| delay | 120 / 0 / 0 | -3.4802 [-3.5071, -3.4574] | -3.4758 / -3.4912 | Oil faster |
| platform | 0 / 0 / 120 | +4.8971 [+4.8718, +4.9117] | +4.9027 / +4.8864 | Oil slower |
| label | 0 / 0 / 120 | +3.6615 [+3.6340, +3.7076] | +3.7182 / +3.6307 | Oil slower |
| start-jq | 118 / 0 / 2 | -0.3120 [-0.3193, -0.3037] | -0.3112 / -0.3170 | Oil faster |
| column4 | 116 / 0 / 4 | -0.3784 [-0.3918, -0.3613] | -0.3614 / -0.3977 | Oil faster |
| numeric | 0 / 0 / 120 | +1.7068 [+1.6985, +1.7234] | +1.7066 / +1.7079 | Oil slower |
| ragged | 0 / 0 / 120 | +1.9592 [+1.9381, +1.9872] | +2.0183 / +1.9092 | Oil slower |
| prefix | 7 / 0 / 113 | +0.1592 [+0.1346, +0.1842] | +0.2028 / +0.1197 | Oil slower |
| start-awk | 117 / 0 / 3 | -0.2250 [-0.2343, -0.2108] | -0.2344 / -0.2140 | Oil faster |
| counts | 6 / 0 / 114 | +1.3866 [+1.1226, +1.5090] | +1.7096 / +0.9641 | Oil slower |
| extension | 82 / 0 / 38 | -0.1832 [-0.3282, -0.0777] | +0.1026 / -0.5044 | Oil faster |
| start-grep | 116 / 0 / 4 | -0.4789 [-0.4876, -0.4730] | -0.4874 / -0.4730 | Oil faster |
| start-fd | 119 / 0 / 1 | -0.3522 [-0.3608, -0.3456] | -0.3519 / -0.3522 | Oil faster |

### Optimized Oil against Native

Wall differences in ms, optimized minus peer. The split gives median differences when optimized Oil ran earlier and later, 60 pairs each.

| Task | Wins / ties / losses | Paired median [95% interval] | Earlier / later | Verdict |
|---|---:|---:|---:|---|
| latency | 120 / 0 / 0 | -9.5168 [-9.5486, -9.4824] | -9.4949 / -9.5200 | Oil faster |
| delay | 120 / 0 / 0 | -7.2956 [-7.3268, -7.2570] | -7.2951 / -7.2989 | Oil faster |
| platform | 4 / 0 / 116 | +1.1583 [+1.1383, +1.1839] | +1.1597 / +1.1583 | Oil slower |
| label | 119 / 0 / 1 | -1.5960 [-1.6122, -1.5803] | -1.6014 / -1.5936 | Oil faster |
| start-jq | 120 / 0 / 0 | -0.8744 [-0.8843, -0.8603] | -0.8961 / -0.8557 | Oil faster |
| column4 | 120 / 0 / 0 | -3.5137 [-3.5360, -3.4951] | -3.5018 / -3.5212 | Oil faster |
| numeric | 119 / 0 / 1 | -0.5017 [-0.5190, -0.4836] | -0.4832 / -0.5162 | Oil faster |
| ragged | 114 / 0 / 6 | -0.3052 [-0.3248, -0.2697] | -0.2628 / -0.3321 | Oil faster |
| prefix | 120 / 0 / 0 | -1.6862 [-1.7085, -1.6640] | -1.6711 / -1.7012 | Oil faster |
| start-awk | 118 / 0 / 2 | -0.7147 [-0.7357, -0.6988] | -0.7324 / -0.7033 | Oil faster |
| counts | 117 / 0 / 3 | -1.5145 [-1.6345, -1.4050] | -1.2686 / -1.7565 | Oil faster |
| extension | 120 / 0 / 0 | -2.8248 [-2.9267, -2.6876] | -2.5088 / -3.1370 | Oil faster |
| start-grep | 117 / 0 / 3 | -0.8018 [-0.8146, -0.7920] | -0.8064 / -0.7998 | Oil faster |
| start-fd | 120 / 0 / 0 | -1.8562 [-1.8837, -1.8248] | -1.8550 / -1.8700 | Oil faster |

## Run 2

2026-12-13 00:23:30 to 2026-12-13 00:24:35 UTC including warmups. One-minute load ranged from 19.06 to 25.78.

Separate wall medians in ms. CPU time, peak RSS and whole-process wall ns per input byte are medians for optimized Oil. Directory listing uses ns per file visited. The small startup controls have no rate.

| Task | Optimized | Scalar | Release | Blood | Native | CPU ms | KiB | ns/unit |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| latency | 1.5233 | 19.7506 | 1.5447 | 5.5477 | 14.1062 | 1.4380 | 516 | 2.15 |
| delay | 2.2515 | 16.7689 | 2.2810 | 6.8700 | 11.9197 | 2.1265 | 516 | 5.20 |
| platform | 10.3996 | 10.4877 | 10.5561 | 3.8319 | 8.6168 | 10.2410 | 808 | 16.72 |
| label | 6.4107 | 9.2881 | 6.5686 | 1.5444 | 8.3331 | 6.2635 | 808 | 10.31 |
| start-jq | 0.2042 | 0.1990 | 0.2057 | 0.6621 | 1.3954 | 0.1360 | 516 | — |
| column4 | 1.2482 | 19.5981 | 1.2283 | 1.7948 | 5.7870 | 1.1525 | 516 | 2.17 |
| numeric | 3.6376 | 14.1914 | 3.5621 | 1.4470 | 4.2081 | 3.4970 | 516 | 11.83 |
| ragged | 4.3890 | 17.9447 | 4.3938 | 1.8080 | 4.6795 | 4.1875 | 516 | 2.57 |
| prefix | 2.3710 | 20.2820 | 2.3842 | 2.2393 | 4.6261 | 2.2730 | 516 | 1.39 |
| start-awk | 0.2477 | 0.2446 | 0.2430 | 0.5796 | 1.1542 | 0.1685 | 516 | — |
| counts | 12.2994 | 47.4449 | 12.2346 | 10.3595 | 14.0419 | 12.0880 | 524 | 0.89 |
| extension | 2.2851 | 2.4437 | 2.3457 | 2.6269 | 5.8424 | 2.1750 | 516 | 881.94 |
| start-grep | 0.2099 | 0.2182 | 0.2214 | 0.8806 | 1.2301 | 0.1385 | 516 | — |
| start-fd | 0.1863 | 0.1923 | 0.1807 | 0.6649 | 2.5703 | 0.1210 | 516 | — |

### Optimized Oil against Scalar

Wall differences in ms, optimized minus peer. The split gives median differences when optimized Oil ran earlier and later, 60 pairs each.

| Task | Wins / ties / losses | Paired median [95% interval] | Earlier / later | Verdict |
|---|---:|---:|---:|---|
| latency | 120 / 0 / 0 | -18.1283 [-18.3903, -17.2565] | -18.2798 / -17.6230 | Oil faster |
| delay | 120 / 0 / 0 | -14.3791 [-14.7938, -13.5985] | -14.5858 / -14.1691 | Oil faster |
| platform | 69 / 0 / 51 | -0.0576 [-0.1110, +0.0282] | -0.0121 / -0.1003 | inconclusive |
| label | 119 / 0 / 1 | -2.7043 [-2.8298, -2.6028] | -2.6492 / -2.8184 | Oil faster |
| start-jq | 46 / 0 / 74 | +0.0048 [+0.0006, +0.0112] | +0.0069 / +0.0033 | Oil slower |
| column4 | 120 / 0 / 0 | -18.2154 [-18.6771, -16.8970] | -18.9162 / -16.7946 | Oil faster |
| numeric | 120 / 0 / 0 | -10.1308 [-10.5990, -9.8293] | -10.1517 / -10.1308 | Oil faster |
| ragged | 120 / 0 / 0 | -13.0507 [-13.6949, -12.4511] | -13.1433 / -12.6677 | Oil faster |
| prefix | 120 / 0 / 0 | -17.5581 [-18.3785, -16.6364] | -17.5876 / -17.5581 | Oil faster |
| start-awk | 71 / 0 / 49 | -0.0084 [-0.0177, +0.0006] | -0.0031 / -0.0170 | inconclusive |
| counts | 120 / 0 / 0 | -34.0089 [-35.3315, -32.5299] | -34.0966 / -33.6690 | Oil faster |
| extension | 76 / 0 / 44 | -0.1466 [-0.2247, -0.0291] | +0.0508 / -0.3043 | Oil faster |
| start-grep | 66 / 0 / 54 | -0.0042 [-0.0112, +0.0043] | +0.0010 / -0.0067 | inconclusive |
| start-fd | 63 / 0 / 57 | -0.0033 [-0.0090, +0.0065] | +0.0030 / -0.0053 | inconclusive |

### Optimized Oil against Strict release

Wall differences in ms, optimized minus peer. The split gives median differences when optimized Oil ran earlier and later, 60 pairs each.

| Task | Wins / ties / losses | Paired median [95% interval] | Earlier / later | Verdict |
|---|---:|---:|---:|---|
| latency | 56 / 0 / 64 | +0.0053 [-0.0183, +0.0158] | +0.0107 / -0.0246 | inconclusive |
| delay | 64 / 0 / 56 | -0.0046 [-0.0274, +0.0055] | +0.0032 / -0.0350 | inconclusive |
| platform | 93 / 0 / 27 | -0.2596 [-0.3613, -0.1908] | -0.2447 / -0.2856 | Oil faster |
| label | 90 / 0 / 30 | -0.1217 [-0.1760, -0.0865] | -0.0913 / -0.1663 | Oil faster |
| start-jq | 64 / 1 / 55 | -0.0004 [-0.0090, +0.0034] | +0.0009 / -0.0063 | inconclusive |
| column4 | 55 / 0 / 65 | +0.0103 [-0.0037, +0.0254] | +0.0181 / -0.0039 | inconclusive |
| numeric | 50 / 0 / 70 | +0.0455 [-0.0063, +0.0747] | +0.0218 / +0.0651 | inconclusive |
| ragged | 58 / 0 / 62 | +0.0027 [-0.0642, +0.0410] | +0.0429 / -0.0427 | inconclusive |
| prefix | 67 / 0 / 53 | -0.0204 [-0.0592, +0.0059] | +0.0324 / -0.0623 | inconclusive |
| start-awk | 58 / 0 / 62 | +0.0015 [-0.0079, +0.0107] | +0.0100 / -0.0083 | inconclusive |
| counts | 66 / 0 / 54 | -0.0670 [-0.2160, +0.0579] | -0.0346 / -0.1384 | inconclusive |
| extension | 66 / 0 / 54 | -0.0375 [-0.1110, +0.0238] | +0.1514 / -0.1842 | inconclusive |
| start-grep | 69 / 0 / 51 | -0.0053 [-0.0104, +0.0015] | +0.0010 / -0.0067 | inconclusive |
| start-fd | 54 / 0 / 66 | +0.0017 [-0.0027, +0.0048] | +0.0034 / +0.0014 | inconclusive |

### Optimized Oil against Blood

Wall differences in ms, optimized minus peer. The split gives median differences when optimized Oil ran earlier and later, 60 pairs each.

| Task | Wins / ties / losses | Paired median [95% interval] | Earlier / later | Verdict |
|---|---:|---:|---:|---|
| latency | 120 / 0 / 0 | -3.8292 [-3.9948, -3.6286] | -3.9442 / -3.6713 | Oil faster |
| delay | 120 / 0 / 0 | -4.4576 [-4.6407, -4.3112] | -4.6222 / -4.4031 | Oil faster |
| platform | 0 / 0 / 120 | +6.3698 [+6.0564, +6.6152] | +6.4582 / +6.3453 | Oil slower |
| label | 0 / 0 / 120 | +4.7683 [+4.6197, +4.9117] | +4.6790 / +4.8219 | Oil slower |
| start-jq | 116 / 0 / 4 | -0.4288 [-0.4575, -0.3961] | -0.4112 / -0.4395 | Oil faster |
| column4 | 115 / 0 / 5 | -0.5063 [-0.5344, -0.4785] | -0.4983 / -0.5225 | Oil faster |
| numeric | 0 / 0 / 120 | +2.1236 [+2.0432, +2.1879] | +2.0465 / +2.1397 | Oil slower |
| ragged | 0 / 0 / 120 | +2.3807 [+2.3015, +2.5366] | +2.4162 / +2.3082 | Oil slower |
| prefix | 24 / 0 / 96 | +0.1457 [+0.1151, +0.1731] | +0.1587 / +0.1354 | Oil slower |
| start-awk | 115 / 0 / 5 | -0.3301 [-0.3554, -0.2891] | -0.3301 / -0.3301 | Oil faster |
| counts | 3 / 0 / 117 | +1.8377 [+1.7226, +1.9384] | +1.9709 / +1.5484 | Oil slower |
| extension | 101 / 0 / 19 | -0.3406 [-0.4158, -0.2450] | -0.1111 / -0.4830 | Oil faster |
| start-grep | 118 / 0 / 2 | -0.6364 [-0.7106, -0.6047] | -0.6004 / -0.6794 | Oil faster |
| start-fd | 116 / 0 / 4 | -0.4632 [-0.4752, -0.4360] | -0.4734 / -0.4263 | Oil faster |

### Optimized Oil against Native

Wall differences in ms, optimized minus peer. The split gives median differences when optimized Oil ran earlier and later, 60 pairs each.

| Task | Wins / ties / losses | Paired median [95% interval] | Earlier / later | Verdict |
|---|---:|---:|---:|---|
| latency | 120 / 0 / 0 | -12.3071 [-12.6746, -11.9622] | -12.4996 / -12.1501 | Oil faster |
| delay | 120 / 0 / 0 | -9.4839 [-9.9045, -9.0311] | -9.7911 / -9.3399 | Oil faster |
| platform | 8 / 0 / 112 | +1.5862 [+1.4871, +1.6510] | +1.5958 / +1.5862 | Oil slower |
| label | 116 / 0 / 4 | -1.9262 [-2.0315, -1.8198] | -1.9243 / -1.9262 | Oil faster |
| start-jq | 119 / 0 / 1 | -1.1449 [-1.2582, -1.0903] | -1.1147 / -1.2051 | Oil faster |
| column4 | 120 / 0 / 0 | -4.4581 [-4.5830, -4.1687] | -4.5240 / -4.3073 | Oil faster |
| numeric | 105 / 0 / 15 | -0.6017 [-0.6570, -0.5475] | -0.5956 / -0.6017 | Oil faster |
| ragged | 104 / 0 / 16 | -0.3309 [-0.3852, -0.2903] | -0.3618 / -0.3185 | Oil faster |
| prefix | 120 / 0 / 0 | -2.1269 [-2.2184, -2.0197] | -2.0621 / -2.1786 | Oil faster |
| start-awk | 119 / 0 / 1 | -0.9157 [-0.9755, -0.8606] | -0.9012 / -0.9404 | Oil faster |
| counts | 112 / 0 / 8 | -1.7404 [-1.8074, -1.5420] | -1.5316 / -1.7651 | Oil faster |
| extension | 120 / 0 / 0 | -3.5579 [-3.6737, -3.3416] | -3.3373 / -3.6372 | Oil faster |
| start-grep | 118 / 0 / 2 | -1.0021 [-1.0571, -0.9678] | -0.9753 / -1.0293 | Oil faster |
| start-fd | 120 / 0 / 0 | -2.3544 [-2.4506, -2.2522] | -2.3862 / -2.3504 | Oil faster |
