# Hosted command results

[Run 3](../previous-885cfcf-3.json) against the [prior build](../previous-dec11-3.json).
See [run 1](../previous-885cfcf-1.json), [run 2](../previous-885cfcf-2.json),
[the earlier investigation](../../optimization.md), and the
[comparison method](../../README.md#track-performance-during-changes).

Median wall times. Positive gaps mean Oil was slower than Blood.

| Task | Oil (ms) | Blood (ms) | Gap (ms) | Oil vs baseline | Winner | Regression |
|---|---:|---:|---:|---:|---|---|
| find | 1.4324 | 1.7254 | -0.2930 | +4.98% | Oil | no |
| count | 2.9183 | 3.3503 | -0.4320 | +19.23% | Oil | yes |
| allfiles | 1.5077 | 1.9565 | -0.4488 | +2.75% | Oil | no |
| numbered | 3.1056 | 3.6596 | -0.5540 | +6.60% | Oil | yes |
| apparent | 6.0226 | 7.0308 | -1.0082 | -46.03% | Oil | no |
| usage | 13.5474 | 15.1125 | -1.5651 | +13.67% | Oil | yes |
| tsv | 2.1867 | 4.0319 | -1.8452 | +26.66% | Oil | yes |
| paths | 11.5952 | 13.7764 | -2.1812 | -2.11% | Oil | no |
| names | 11.7630 | 14.5583 | -2.7953 | -6.13% | Oil | no |
| dense | 2.6722 | 5.6178 | -2.9456 | -37.58% | Oil | no |
| sum | 8.6088 | 19.6379 | -11.0291 | -0.28% | Oil | no |

Oil minus Blood within each shuffled round. Negative differences favor Oil.

| Task | Wins / ties / losses | Median difference (ms) | 95% interval (ms) |
|---|---:|---:|---:|
| find | 29 / 0 / 2 | -0.3155 | -0.3373 to -0.2575 |
| count | 30 / 0 / 1 | -0.5047 | -0.5636 to -0.4519 |
| allfiles | 31 / 0 / 0 | -0.4166 | -0.4684 to -0.3074 |
| numbered | 31 / 0 / 0 | -0.5541 | -0.6198 to -0.4730 |
| apparent | 26 / 0 / 5 | -0.7562 | -1.0979 to -0.4732 |
| usage | 31 / 0 / 0 | -1.2599 | -1.9020 to -1.1047 |
| tsv | 31 / 0 / 0 | -1.8808 | -1.9811 to -1.6928 |
| paths | 31 / 0 / 0 | -2.2224 | -2.3892 to -2.0932 |
| names | 31 / 0 / 0 | -2.5515 | -2.7328 to -2.3947 |
| dense | 30 / 0 / 1 | -2.9659 | -3.0996 to -2.7936 |
| sum | 31 / 0 / 0 | -10.9833 | -12.0095 to -10.8191 |

Oil minus native within each shuffled round. Negative differences favor Oil.

| Task | Wins / ties / losses | Median difference (ms) | 95% interval (ms) |
|---|---:|---:|---:|
| find | 29 / 0 / 2 | -4.7618 | -4.8769 to -4.6436 |
| count | 30 / 0 / 1 | -1.0690 | -1.1077 to -0.9578 |
| allfiles | 31 / 0 / 0 | -5.0010 | -5.1334 to -4.8015 |
| numbered | 31 / 0 / 0 | -3.8359 | -3.9473 to -3.6699 |
| apparent | 26 / 0 / 5 | -0.4946 | -0.6370 to -0.2612 |
| usage | 25 / 0 / 6 | -0.5646 | -0.7192 to -0.4281 |
| tsv | 31 / 0 / 0 | -18.1858 | -18.6339 to -17.5289 |
| paths | 31 / 0 / 0 | -154.3024 | -157.2195 to -152.9445 |
| names | 31 / 0 / 0 | -165.4305 | -169.6652 to -162.6473 |
| dense | 30 / 0 / 1 | -4.5433 | -4.6381 to -4.3978 |
| sum | 31 / 0 / 0 | -78.8045 | -79.3776 to -78.0826 |

Median CPU time (ms)

| Task | Oil | Oil baseline | Blood | Native |
|---|---:|---:|---:|---:|
| find | 1.341 | 1.312 | 1.666 | 6.041 |
| count | 2.82 | 2.367 | 3.269 | 3.797 |
| allfiles | 1.411 | 1.403 | 1.878 | 6.325 |
| numbered | 3.041 | 2.815 | 3.573 | 6.841 |
| apparent | 5.94 | 11.048 | 6.944 | 6.5 |
| usage | 13.403 | 11.674 | 14.696 | 13.959 |
| tsv | 1.946 | 1.682 | 3.705 | 19.263 |
| paths | 11.455 | 11.742 | 13.625 | 164.93 |
| names | 11.608 | 12.284 | 13.993 | 174.433 |
| dense | 2.535 | 4.196 | 5.498 | 7.019 |
| sum | 8.429 | 8.465 | 19.186 | 86.084 |

Median peak RSS (KiB)

| Task | Oil | Oil baseline | Blood | Native |
|---|---:|---:|---:|---:|
| find | 2204 | 2224 | 3528 | 14248 |
| count | 2504 | 2268 | 5016 | 7796 |
| allfiles | 1912 | 2224 | 3536 | 14228 |
| numbered | 2768 | 2588 | 5056 | 7792 |
| apparent | 1908 | 1904 | 3476 | 1604 |
| usage | 1900 | 1888 | 3472 | 1604 |
| tsv | 2172 | 1952 | 3192 | 4068 |
| paths | 3252 | 3284 | 4096 | 3304 |
| names | 3252 | 3284 | 4108 | 3304 |
| dense | 2512 | 2332 | 5020 | 7796 |
| sum | 2152 | 1956 | 3180 | 4064 |
