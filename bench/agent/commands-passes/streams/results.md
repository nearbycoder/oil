# Linux x64 command comparisons at `470162646e49f14d76dc2a54107f6e17544dfd6a`

Wall times in ms, with 36 pairs per comparison and 18 in each relative launch order. Differences are Oil minus peer. Oil is faster when the entire paired 95% sign interval falls below zero, slower when it lies above zero and inconclusive otherwise.

## Run 1

2026-12-12 23:04:32 to 2026-12-12 23:04:55 UTC including warmups. One-minute load ranged from 6.75 to 7.19.

### Blood

| Task | Peer | Oil median | Peer median | Oil wins / ties / losses | Paired median [95% interval] | Oil earlier / later | Block 95% interval | Verdict |
|---|---|---:|---:|---:|---:|---:|---:|---|
| dense | bgrep | 4.4331 | 6.9776 | 35 / 0 / 1 | -2.5737 [-2.6788, -2.4703] | -2.4697 / -2.6907 | [-2.6311, -2.5263] | Oil faster |
| numbered | bgrep | 4.4793 | 5.4360 | 36 / 0 / 0 | -0.8658 [-1.0515, -0.7682] | -0.6998 / -1.0615 | [-0.9905, -0.8217] | Oil faster |
| paths | bjq | 9.4733 | 14.8026 | 36 / 0 / 0 | -5.3334 [-5.4809, -5.1704] | -5.1697 / -5.5158 | [-8.7011, -5.2504] | Oil faster |
| names | bjq | 9.5992 | 14.9582 | 36 / 0 / 0 | -5.4669 [-5.5613, -5.2947] | -5.3377 / -5.4760 | [-5.9403, -5.3399] | Oil faster |
| tsv | bawk | 2.0608 | 3.8085 | 35 / 0 / 1 | -1.7354 [-1.8132, -1.6721] | -1.6698 / -1.8095 | [-1.7587, -1.6973] | Oil faster |
| sum | bawk | 10.4115 | 20.1383 | 36 / 0 / 0 | -9.7863 [-9.9797, -9.6020] | -9.6275 / -9.8345 | [-10.5805, -9.5251] | Oil faster |

### Native

| Task | Peer | Oil median | Peer median | Oil wins / ties / losses | Paired median [95% interval] | Oil earlier / later | Block 95% interval | Verdict |
|---|---|---:|---:|---:|---:|---:|---:|---|
| dense | rg | 4.4331 | 8.3920 | 35 / 0 / 1 | -3.9813 [-4.0983, -3.8693] | -3.8228 / -4.0243 | [-4.2133, -3.8235] | Oil faster |
| numbered | rg | 4.4793 | 8.3991 | 36 / 0 / 0 | -3.8899 [-4.0227, -3.7358] | -3.7138 / -4.0474 | [-4.1184, -3.7826] | Oil faster |
| paths | jq | 9.4733 | 163.0925 | 36 / 0 / 0 | -153.4338 [-158.1996, -149.9968] | -153.8562 / -153.0519 | [-160.4057, -149.9267] | Oil faster |
| names | jq | 9.5992 | 168.2691 | 36 / 0 / 0 | -158.8231 [-166.0759, -156.6765] | -156.8946 / -162.3979 | [-164.3131, -155.4862] | Oil faster |
| tsv | awk | 2.0608 | 17.8014 | 36 / 0 / 0 | -15.7830 [-15.9943, -15.6911] | -15.8135 / -15.7830 | [-16.5647, -15.6729] | Oil faster |
| sum | awk | 10.4115 | 80.1197 | 36 / 0 / 0 | -69.8406 [-70.9864, -69.0519] | -69.4062 / -70.4131 | [-75.9519, -69.0292] | Oil faster |

## Run 2

2026-12-12 23:04:59 to 2026-12-12 23:05:22 UTC including warmups. One-minute load ranged from 6.98 to 7.15.

### Blood

| Task | Peer | Oil median | Peer median | Oil wins / ties / losses | Paired median [95% interval] | Oil earlier / later | Block 95% interval | Verdict |
|---|---|---:|---:|---:|---:|---:|---:|---|
| dense | bgrep | 4.7265 | 7.6379 | 36 / 0 / 0 | -2.7811 [-2.9568, -2.6935] | -2.7237 / -2.9032 | [-2.9382, -2.6216] | Oil faster |
| numbered | bgrep | 4.8163 | 5.7474 | 36 / 0 / 0 | -0.9011 [-0.9970, -0.7962] | -0.7542 / -0.9919 | [-0.9946, -0.7963] | Oil faster |
| paths | bjq | 9.7558 | 15.1440 | 36 / 0 / 0 | -5.4329 [-5.8782, -5.2999] | -5.3776 / -5.4558 | [-5.9947, -5.2576] | Oil faster |
| names | bjq | 9.8850 | 15.2196 | 36 / 0 / 0 | -5.4413 [-5.6813, -5.3610] | -5.3853 / -5.4969 | [-5.6833, -5.3691] | Oil faster |
| tsv | bawk | 2.2707 | 3.9393 | 36 / 0 / 0 | -1.7478 [-1.8670, -1.7283] | -1.7288 / -1.8308 | [-1.9285, -1.7106] | Oil faster |
| sum | bawk | 10.9671 | 20.8396 | 36 / 0 / 0 | -10.0027 [-10.4056, -9.7234] | -10.0027 / -10.0702 | [-10.6775, -9.8141] | Oil faster |

### Native

| Task | Peer | Oil median | Peer median | Oil wins / ties / losses | Paired median [95% interval] | Oil earlier / later | Block 95% interval | Verdict |
|---|---|---:|---:|---:|---:|---:|---:|---|
| dense | rg | 4.7265 | 8.9493 | 36 / 0 / 0 | -4.1972 [-4.2538, -3.9887] | -3.9737 / -4.2506 | [-4.3228, -3.8984] | Oil faster |
| numbered | rg | 4.8163 | 8.7814 | 36 / 0 / 0 | -4.0364 [-4.1117, -3.8893] | -3.9451 / -4.0621 | [-4.2630, -3.8192] | Oil faster |
| paths | jq | 9.7558 | 163.7304 | 36 / 0 / 0 | -153.9810 [-159.8688, -150.4136] | -152.2066 / -157.1748 | [-168.2885, -149.6701] | Oil faster |
| names | jq | 9.8850 | 169.7188 | 36 / 0 / 0 | -159.6491 [-166.7075, -157.0643] | -158.4449 / -161.5613 | [-169.6510, -156.4824] | Oil faster |
| tsv | awk | 2.2707 | 18.3949 | 36 / 0 / 0 | -16.1270 [-16.9376, -15.7564] | -16.0078 / -16.5672 | [-17.7143, -15.7016] | Oil faster |
| sum | awk | 10.9671 | 82.1840 | 36 / 0 / 0 | -71.4034 [-73.7533, -70.0209] | -71.1769 / -71.4034 | [-73.6957, -68.9214] | Oil faster |

**PASS** — 24 of 24 intervals favor Oil for dense, numbered, paths, names, tsv, sum across both peers and both runs.
