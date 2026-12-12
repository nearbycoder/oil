# Checked updates on Linux

L is lowered and N is native. Times are separate wall medians. Positive changes
mean native took longer. Both build targets used the x64 compiler. Only the
full build includes translation on L. See the [method and limits](README.md).

## 64 pairs per job, shuffle 73559

One-minute load went from 4.53 to 6.02. Round boundary readings ranged from 4.53 to 6.10.

| Job | L ms | N ms | Paired % [95%] | L first / N first % | N wins/ties/losses |
|---|---:|---:|---:|---:|---:|
| `run/pulses/spread` | 12.210 | 13.834 | +13.48 [+12.74, +14.12] | +13.44 / +13.55 | 2/0/62 |
| `run/pulses/hot` | 12.807 | 13.899 | +8.12 [+7.74, +8.87] | +7.96 / +8.45 | 0/0/64 |
| `run/pulses/mixed` | 11.892 | 13.162 | +11.14 [+10.09, +11.63] | +10.95 / +11.31 | 1/0/63 |
| `run/pulses/miss` | 13.098 | 13.057 | -1.28 [-1.95, -0.71] | -1.64 / -0.97 | 49/0/15 |
| `build/pulses/linux-x64` | 0.369 | 0.335 | -6.40 [-9.39, -3.37] | -12.40 / -1.29 | 50/0/14 |
| `build/pulses/linux-arm64` | 0.366 | 0.327 | -9.30 [-11.45, -5.32] | -19.21 / -3.34 | 53/0/11 |
| `full/pulses/linux-x64` | 6.939 | 0.340 | -94.89 [-95.12, -94.60] | -95.10 / -94.65 | 64/0/0 |
| `full/pulses/linux-arm64` | 7.198 | 0.345 | -94.97 [-95.10, -94.78] | -95.08 / -94.76 | 64/0/0 |
| `run/roster/spread` | 42.504 | 40.962 | -3.33 [-4.05, -2.49] | -3.33 / -3.37 | 57/0/7 |
| `run/roster/mixed` | 40.407 | 41.864 | +3.28 [+2.72, +4.15] | +3.56 / +3.02 | 5/0/59 |
| `run/roster/first` | 37.032 | 37.109 | -0.11 [-0.56, +0.54] | -0.27 / +0.36 | 33/0/31 |
| `run/roster/second` | 41.324 | 41.017 | -1.60 [-2.14, -1.42] | -1.90 / -1.47 | 54/0/10 |
| `build/roster/linux-x64` | 0.391 | 0.365 | -7.00 [-10.91, -2.83] | -18.58 / +3.33 | 46/0/18 |
| `build/roster/linux-arm64` | 0.377 | 0.348 | -8.64 [-10.69, -2.45] | -14.42 / +5.82 | 43/0/21 |
| `full/roster/linux-x64` | 7.178 | 0.357 | -94.83 [-95.03, -94.45] | -95.03 / -94.39 | 64/0/0 |
| `full/roster/linux-arm64` | 7.130 | 0.357 | -94.66 [-94.93, -94.54] | -95.08 / -94.54 | 64/0/0 |

## 32 pairs per job, shuffle 73560

One-minute load went from 6.18 to 6.05. Round boundary readings ranged from 6.05 to 6.25.

| Job | L ms | N ms | Paired % [95%] | L first / N first % | N wins/ties/losses |
|---|---:|---:|---:|---:|---:|
| `run/pulses/spread` | 11.661 | 13.202 | +13.23 [+12.39, +14.75] | +14.52 / +12.55 | 0/0/32 |
| `run/pulses/hot` | 12.300 | 13.309 | +7.99 [+7.50, +8.74] | +8.16 / +7.64 | 1/0/31 |
| `run/pulses/mixed` | 11.386 | 12.733 | +11.25 [+10.39, +12.44] | +10.92 / +11.38 | 0/0/32 |
| `run/pulses/miss` | 12.604 | 12.493 | -0.85 [-2.03, -0.48] | -0.73 / -1.11 | 26/0/6 |
| `build/pulses/linux-x64` | 0.353 | 0.324 | -9.41 [-13.70, -2.73] | -15.51 / -2.32 | 24/0/8 |
| `build/pulses/linux-arm64` | 0.326 | 0.311 | -7.93 [-11.80, -3.08] | -12.29 / -1.40 | 25/0/7 |
| `full/pulses/linux-x64` | 6.732 | 0.321 | -94.83 [-95.28, -94.73] | -95.27 / -94.78 | 32/0/0 |
| `full/pulses/linux-arm64` | 7.105 | 0.317 | -95.38 [-95.59, -94.96] | -95.39 / -95.30 | 32/0/0 |
| `run/roster/spread` | 40.236 | 39.158 | -2.54 [-3.38, -2.10] | -2.60 / -2.24 | 30/0/2 |
| `run/roster/mixed` | 38.204 | 39.975 | +4.41 [+3.48, +5.87] | +4.27 / +4.41 | 0/0/32 |
| `run/roster/first` | 35.055 | 34.947 | -0.47 [-1.09, +0.16] | -0.69 / -0.43 | 21/0/11 |
| `run/roster/second` | 39.469 | 38.586 | -2.07 [-3.64, -1.23] | -1.80 / -2.59 | 28/0/4 |
| `build/roster/linux-x64` | 0.377 | 0.353 | -9.59 [-14.02, +1.96] | -16.12 / +4.40 | 21/0/11 |
| `build/roster/linux-arm64` | 0.363 | 0.329 | -9.75 [-16.42, -2.36] | -17.80 / -1.05 | 23/0/9 |
| `full/roster/linux-x64` | 6.937 | 0.342 | -94.88 [-95.12, -94.39] | -95.10 / -94.48 | 32/0/0 |
| `full/roster/linux-arm64` | 7.187 | 0.346 | -94.91 [-95.29, -94.49] | -95.29 / -94.38 | 32/0/0 |

## Code and file sizes in bytes

Function ranges include generated helpers and exclude the shared runtime and ELF headers.

| Program | Target | L functions | N functions | L ELF | N ELF | N − L ELF |
|---|---|---:|---:|---:|---:|---:|
| pulses | linux-x64 | 1102 | 864 | 18982 | 18744 | -238 |
| pulses | linux-arm64 | 1572 | 1220 | 17348 | 16996 | -352 |
| roster | linux-x64 | 2439 | 1849 | 20319 | 19729 | -590 |
| roster | linux-arm64 | 3624 | 2728 | 19400 | 18504 | -896 |
