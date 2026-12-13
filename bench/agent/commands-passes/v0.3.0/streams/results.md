# Linux x64 command comparisons at `807ad1d8c5f2393c7de0ade050782b5aa334d116`

Wall times in ms, with 36 pairs per comparison and 18 in each relative launch order. Differences are Oil minus peer. Oil is faster when the entire paired 95% sign interval falls below zero, slower when it lies above zero and inconclusive otherwise.

## Run 1

2026-12-13 00:39:29 to 2026-12-13 00:39:52 UTC including warmups. One-minute load ranged from 19.71 to 23.62.

### Blood

| Task | Peer | Oil median | Peer median | Oil wins / ties / losses | Paired median [95% interval] | Oil earlier / later | Block 95% interval | Verdict |
|---|---|---:|---:|---:|---:|---:|---:|---|
| dense | bgrep | 4.5548 | 7.1067 | 36 / 0 / 0 | -2.6683 [-2.8044, -2.4487] | -2.4029 / -2.8270 | [-2.7406, -2.5373] | Oil faster |
| numbered | bgrep | 4.6178 | 5.3587 | 36 / 0 / 0 | -0.9226 [-0.9730, -0.7086] | -0.6807 / -1.0503 | [-0.9990, -0.6780] | Oil faster |
| paths | bjq | 9.5053 | 14.7812 | 36 / 0 / 0 | -5.3898 [-5.5213, -5.2714] | -5.2637 / -5.4865 | [-6.2438, -5.2290] | Oil faster |
| names | bjq | 9.6123 | 14.9503 | 36 / 0 / 0 | -5.3672 [-5.5386, -5.2615] | -5.3003 / -5.4089 | [-6.0910, -5.2988] | Oil faster |
| tsv | bawk | 2.1073 | 3.8815 | 36 / 0 / 0 | -1.8118 [-1.9013, -1.7660] | -1.7199 / -1.9004 | [-1.9403, -1.7217] | Oil faster |
| sum | bawk | 10.6323 | 20.1754 | 36 / 0 / 0 | -9.7079 [-9.9515, -9.4585] | -9.4543 / -9.8263 | [-11.5663, -9.4379] | Oil faster |

### Native

| Task | Peer | Oil median | Peer median | Oil wins / ties / losses | Paired median [95% interval] | Oil earlier / later | Block 95% interval | Verdict |
|---|---|---:|---:|---:|---:|---:|---:|---|
| dense | rg | 4.5548 | 8.5280 | 36 / 0 / 0 | -3.9583 [-4.0281, -3.8171] | -3.7948 / -4.0130 | [-3.9842, -3.8786] | Oil faster |
| numbered | rg | 4.6178 | 8.4725 | 36 / 0 / 0 | -4.0145 [-4.1235, -3.7959] | -3.6122 / -4.1064 | [-4.3891, -3.7202] | Oil faster |
| paths | jq | 9.5053 | 162.1344 | 36 / 0 / 0 | -152.2931 [-156.2543, -151.1239] | -151.3344 / -153.6036 | [-158.8483, -150.7953] | Oil faster |
| names | jq | 9.6123 | 168.7470 | 36 / 0 / 0 | -159.3999 [-161.3317, -157.6252] | -158.4820 / -160.8414 | [-172.6579, -156.3521] | Oil faster |
| tsv | awk | 2.1073 | 18.1648 | 36 / 0 / 0 | -16.1471 [-16.4432, -15.9693] | -16.1016 / -16.1688 | [-18.2350, -15.8026] | Oil faster |
| sum | awk | 10.6323 | 80.4487 | 36 / 0 / 0 | -69.8050 [-71.6479, -69.3625] | -69.5245 / -69.8684 | [-77.7282, -69.2669] | Oil faster |

## Run 2

2026-12-13 00:39:56 to 2026-12-13 00:40:29 UTC including warmups. One-minute load ranged from 18.81 to 21.34.

### Blood

| Task | Peer | Oil median | Peer median | Oil wins / ties / losses | Paired median [95% interval] | Oil earlier / later | Block 95% interval | Verdict |
|---|---|---:|---:|---:|---:|---:|---:|---|
| dense | bgrep | 5.3377 | 8.5335 | 36 / 0 / 0 | -3.0251 [-3.1900, -2.8099] | -2.7944 / -3.1517 | [-3.2037, -2.5495] | Oil faster |
| numbered | bgrep | 5.6720 | 6.6860 | 31 / 0 / 5 | -0.8830 [-1.3196, -0.7179] | -0.7790 / -1.0581 | [-1.7329, -0.1746] | Oil faster |
| paths | bjq | 12.4360 | 19.7275 | 35 / 0 / 1 | -6.4322 [-7.5428, -5.7605] | -6.2703 / -6.5950 | [-11.4130, -5.6446] | Oil faster |
| names | bjq | 12.5477 | 19.3056 | 35 / 0 / 1 | -6.9919 [-9.0461, -6.1803] | -6.9539 / -7.2369 | [-15.9007, -5.9087] | Oil faster |
| tsv | bawk | 2.6246 | 4.8477 | 36 / 0 / 0 | -2.2437 [-2.4130, -2.1043] | -2.2170 / -2.2889 | [-5.0786, -1.8096] | Oil faster |
| sum | bawk | 12.9051 | 25.2498 | 36 / 0 / 0 | -11.7349 [-13.1561, -11.0009] | -11.0971 / -12.0400 | [-16.9162, -10.8869] | Oil faster |

### Native

| Task | Peer | Oil median | Peer median | Oil wins / ties / losses | Paired median [95% interval] | Oil earlier / later | Block 95% interval | Verdict |
|---|---|---:|---:|---:|---:|---:|---:|---|
| dense | rg | 5.3377 | 10.1774 | 36 / 0 / 0 | -4.7547 [-5.1487, -4.4302] | -4.8568 / -4.6287 | [-7.5696, -4.1338] | Oil faster |
| numbered | rg | 5.6720 | 10.5096 | 35 / 0 / 1 | -4.5732 [-5.6488, -4.0875] | -4.5278 / -4.9439 | [-6.8446, -3.9535] | Oil faster |
| paths | jq | 12.4360 | 228.4822 | 36 / 0 / 0 | -211.3500 [-227.7985, -185.1501] | -223.3793 / -207.7199 | [-337.4552, -172.5423] | Oil faster |
| names | jq | 12.5477 | 235.0941 | 36 / 0 / 0 | -222.1551 [-251.7991, -199.2856] | -221.7327 / -222.1551 | [-326.5729, -175.8707] | Oil faster |
| tsv | awk | 2.6246 | 29.1623 | 36 / 0 / 0 | -26.4484 [-30.2622, -24.2672] | -26.0378 / -27.4981 | [-52.1506, -22.2540] | Oil faster |
| sum | awk | 12.9051 | 125.0208 | 36 / 0 / 0 | -110.3125 [-126.0905, -102.0297] | -115.2942 / -104.1958 | [-174.7106, -96.7198] | Oil faster |

**PASS** — 24 of 24 intervals favor Oil for dense, numbered, paths, names, tsv, sum across both peers and both runs.
