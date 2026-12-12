# Optional successes on Linux

R uses a record. D returns the option directly. [Method and limits](README.md)

| Program | Target | R functions | D functions | R ELF | D ELF | D − R bytes |
|---|---|---:|---:|---:|---:|---:|
| gauge | linux-x64 | 1081 | 1077 | 18961 | 18957 | -4 |
| gauge | linux-arm64 | 1320 | 1304 | 17096 | 17080 | -16 |
| alerts | linux-x64 | 1553 | 1545 | 19433 | 19425 | -8 |
| alerts | linux-arm64 | 2160 | 2120 | 17936 | 17896 | -40 |
| first | linux-x64 | 1553 | 1545 | 19433 | 19425 | -8 |
| first | linux-arm64 | 2160 | 2120 | 17936 | 17896 | -40 |
| swap | linux-x64 | 1553 | 1545 | 19433 | 19425 | -8 |
| swap | linux-arm64 | 2160 | 2120 | 17936 | 17896 | -40 |

## Linux x64 elapsed time

Positive changes mean D took longer. RD launches the record first.

| Run | Trace | Pairs | R ms | D ms | Paired % [95%] | RD / DR % | D wins/ties/losses |
|---|---|---:|---:|---:|---:|---:|---:|
| base | gauge/mixed | 64 | 30.163 | 29.928 | +0.06 [-0.89, +0.90] | +0.17 / -0.45 | 32/0/32 |
| base | alerts/on | 64 | 6.757 | 7.078 | +4.56 [+3.75, +5.24] | +3.93 / +4.86 | 4/0/60 |
| base | alerts/off | 64 | 6.203 | 6.514 | +4.72 [+4.20, +5.28] | +4.30 / +5.18 | 2/0/62 |
| base | gauge/mixed | 32 | 31.653 | 30.933 | -0.65 [-2.03, +1.78] | -1.67 / +0.61 | 19/0/13 |
| base | alerts/on | 32 | 7.123 | 7.378 | +4.32 [+2.96, +5.20] | +3.58 / +4.61 | 2/0/30 |
| base | alerts/off | 32 | 6.468 | 6.776 | +4.37 [+3.25, +5.11] | +4.03 / +4.56 | 1/0/31 |
| first | alerts/on | 64 | 5.893 | 6.168 | +4.55 [+4.16, +5.25] | +4.55 / +4.55 | 0/0/64 |
| first | alerts/off | 64 | 5.421 | 5.701 | +4.78 [+4.56, +5.76] | +5.27 / +4.61 | 0/0/64 |
| first | first/on | 64 | 5.871 | 6.171 | +4.97 [+4.53, +5.48] | +4.31 / +5.47 | 0/0/64 |
| first | first/off | 64 | 5.437 | 5.708 | +5.14 [+4.67, +6.05] | +5.16 / +5.09 | 0/0/64 |
| swap | alerts/on | 64 | 5.963 | 6.256 | +4.96 [+4.13, +5.43] | +4.45 / +5.27 | 0/0/64 |
| swap | alerts/off | 64 | 5.507 | 5.766 | +5.10 [+4.51, +5.50] | +5.10 / +5.08 | 0/0/64 |
| swap | swap/on | 64 | 5.980 | 6.142 | +2.90 [+2.36, +3.66] | +2.41 / +3.56 | 4/0/60 |
| swap | swap/off | 64 | 5.491 | 5.688 | +3.32 [+2.62, +3.96] | +3.99 / +2.33 | 2/0/62 |
