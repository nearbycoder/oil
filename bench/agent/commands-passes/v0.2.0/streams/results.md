# Linux x64 command comparisons at `3e9796e37955422a35ff152e64a4d6b8193d4d08`

Wall times in ms, with 36 pairs per comparison and 18 in each relative launch order. Differences are Oil minus peer. Oil is faster when the entire paired 95% sign interval falls below zero, slower when it lies above zero and inconclusive otherwise.

## Run 1

2026-12-12 23:22:08 to 2026-12-12 23:22:29 UTC including warmups. One-minute load ranged from 2.75 to 3.05.

### Blood

| Task | Peer | Oil median | Peer median | Oil wins / ties / losses | Paired median [95% interval] | Oil earlier / later | Block 95% interval | Verdict |
|---|---|---:|---:|---:|---:|---:|---:|---|
| dense | bgrep | 4.2745 | 6.9492 | 36 / 0 / 0 | -2.6432 [-2.7998, -2.5198] | -2.4310 / -2.8649 | [-2.6709, -2.6143] | Oil faster |
| numbered | bgrep | 4.3598 | 5.1857 | 36 / 0 / 0 | -0.8133 [-1.0938, -0.6931] | -0.6438 / -1.1181 | [-0.9355, -0.8368] | Oil faster |
| paths | bjq | 9.2233 | 14.3745 | 36 / 0 / 0 | -5.1535 [-5.2608, -5.0722] | -5.0523 / -5.3134 | [-5.2790, -4.9793] | Oil faster |
| names | bjq | 9.3593 | 14.5079 | 36 / 0 / 0 | -5.1435 [-5.3616, -5.0726] | -5.0643 / -5.4104 | [-5.2632, -5.1491] | Oil faster |
| tsv | bawk | 1.9630 | 3.6619 | 36 / 0 / 0 | -1.7367 [-1.8489, -1.5734] | -1.5539 / -1.8717 | [-1.7713, -1.6762] | Oil faster |
| sum | bawk | 10.1745 | 19.7492 | 36 / 0 / 0 | -9.5490 [-9.7399, -9.4121] | -9.4166 / -9.8240 | [-9.7429, -9.4996] | Oil faster |

### Native

| Task | Peer | Oil median | Peer median | Oil wins / ties / losses | Paired median [95% interval] | Oil earlier / later | Block 95% interval | Verdict |
|---|---|---:|---:|---:|---:|---:|---:|---|
| dense | rg | 4.2745 | 8.3837 | 36 / 0 / 0 | -4.0397 [-4.2519, -3.9448] | -3.9306 / -4.2984 | [-4.2199, -3.9459] | Oil faster |
| numbered | rg | 4.3598 | 8.3350 | 36 / 0 / 0 | -4.0471 [-4.1684, -3.8908] | -3.8472 / -4.1931 | [-4.0409, -3.9154] | Oil faster |
| paths | jq | 9.2233 | 157.5728 | 36 / 0 / 0 | -148.5217 [-149.2552, -148.0679] | -148.1422 / -148.9417 | [-150.2134, -147.7418] | Oil faster |
| names | jq | 9.3593 | 164.1047 | 36 / 0 / 0 | -154.7000 [-155.3683, -154.1631] | -154.5329 / -154.9649 | [-155.9650, -153.5836] | Oil faster |
| tsv | awk | 1.9630 | 17.4989 | 36 / 0 / 0 | -15.5630 [-15.6714, -15.4450] | -15.3714 / -15.7166 | [-15.6758, -15.4873] | Oil faster |
| sum | awk | 10.1745 | 78.4407 | 36 / 0 / 0 | -68.1960 [-68.7787, -67.9601] | -68.0409 / -68.5250 | [-68.8110, -67.7939] | Oil faster |

## Run 2

2026-12-12 23:22:33 to 2026-12-12 23:22:54 UTC including warmups. One-minute load ranged from 2.59 to 2.70.

### Blood

| Task | Peer | Oil median | Peer median | Oil wins / ties / losses | Paired median [95% interval] | Oil earlier / later | Block 95% interval | Verdict |
|---|---|---:|---:|---:|---:|---:|---:|---|
| dense | bgrep | 4.3156 | 6.9569 | 36 / 0 / 0 | -2.6834 [-2.8551, -2.5223] | -2.4840 / -2.9181 | [-2.7652, -2.4941] | Oil faster |
| numbered | bgrep | 4.2878 | 5.1327 | 36 / 0 / 0 | -0.8226 [-0.9857, -0.7025] | -0.6938 / -1.0272 | [-1.0493, -0.7643] | Oil faster |
| paths | bjq | 9.3425 | 14.3320 | 36 / 0 / 0 | -5.0125 [-5.1753, -4.9356] | -4.8999 / -5.2111 | [-5.1584, -4.9626] | Oil faster |
| names | bjq | 9.3025 | 14.3672 | 36 / 0 / 0 | -5.1681 [-5.2728, -4.9490] | -4.9193 / -5.2721 | [-5.1786, -4.9002] | Oil faster |
| tsv | bawk | 1.9795 | 3.6347 | 36 / 0 / 0 | -1.6236 [-1.7223, -1.5343] | -1.5054 / -1.8105 | [-1.7463, -1.6078] | Oil faster |
| sum | bawk | 10.0734 | 19.6405 | 36 / 0 / 0 | -9.5754 [-9.8039, -9.4051] | -9.3651 / -9.7712 | [-9.7616, -9.1293] | Oil faster |

### Native

| Task | Peer | Oil median | Peer median | Oil wins / ties / losses | Paired median [95% interval] | Oil earlier / later | Block 95% interval | Verdict |
|---|---|---:|---:|---:|---:|---:|---:|---|
| dense | rg | 4.3156 | 8.3414 | 36 / 0 / 0 | -4.0953 [-4.1876, -3.8059] | -3.7243 / -4.2969 | [-4.0962, -3.8154] | Oil faster |
| numbered | rg | 4.2878 | 8.3491 | 36 / 0 / 0 | -3.9636 [-4.2273, -3.7898] | -3.6881 / -4.2497 | [-4.1124, -3.8890] | Oil faster |
| paths | jq | 9.3425 | 157.5136 | 36 / 0 / 0 | -148.1596 [-148.7393, -147.8814] | -148.0421 / -148.7628 | [-149.9136, -147.5493] | Oil faster |
| names | jq | 9.3025 | 164.0414 | 36 / 0 / 0 | -154.8952 [-155.3025, -154.1256] | -154.5235 / -155.0013 | [-155.4045, -154.2115] | Oil faster |
| tsv | awk | 1.9795 | 17.5280 | 36 / 0 / 0 | -15.4924 [-15.7148, -15.2477] | -15.2322 / -15.7172 | [-15.5848, -15.2633] | Oil faster |
| sum | awk | 10.0734 | 78.9155 | 36 / 0 / 0 | -68.7822 [-69.2044, -68.6424] | -68.6744 / -69.0110 | [-69.1265, -68.3225] | Oil faster |

**PASS** — 24 of 24 intervals favor Oil for dense, numbered, paths, names, tsv, sum across both peers and both runs.
