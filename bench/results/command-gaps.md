# Hosted command results

[Run 3](commands.json) against the [prior build](previous-41df415-3.json).
See [run 1](previous-run1.json), [run 2](previous-run2.json),
[the previous comparison](history/41df415-gaps.md) and the
[comparison method](../README.md#track-performance-during-changes).

Median wall times. Positive gaps mean Oil was slower than Blood.

| Task | Oil (ms) | Blood (ms) | Gap (ms) | Oil vs baseline | Winner | Regression |
|---|---:|---:|---:|---:|---|---|
| usage | 10.6308 | 10.7186 | -0.0878 | -12.37% | Oil | no |
| find | 5.3122 | 5.7933 | -0.4811 | +266.81% | Oil | yes |
| apparent | 9.7028 | 10.3439 | -0.6411 | -19.43% | Oil | no |
| allfiles | 4.1658 | 4.8411 | -0.6753 | +183.46% | Oil | yes |
| count | 4.3612 | 5.0509 | -0.6897 | +73.73% | Oil | yes |
| numbered | 5.2865 | 5.9880 | -0.7015 | +61.86% | Oil | yes |
| tsv | 2.3310 | 4.3604 | -2.0294 | +25.17% | Oil | yes |
| paths | 14.7437 | 17.1674 | -2.4237 | +15.85% | Oil | yes |
| names | 15.2133 | 17.8414 | -2.6281 | +22.18% | Oil | yes |
| dense | 4.3976 | 7.7901 | -3.3925 | +70.99% | Oil | yes |
| sum | 11.1681 | 23.4550 | -12.2869 | +33.25% | Oil | yes |

Oil minus Blood within each shuffled round. Negative differences favor Oil.

| Task | Wins / ties / losses | Median difference (ms) | 95% interval (ms) |
|---|---:|---:|---:|
| usage | 23 / 0 / 8 | -1.1659 | -1.6700 to -0.0572 |
| find | 24 / 0 / 7 | -0.6025 | -0.8216 to -0.3390 |
| apparent | 20 / 0 / 11 | -0.6558 | -1.4548 to +0.5074 |
| allfiles | 19 / 0 / 12 | -0.6513 | -1.2294 to +0.1406 |
| count | 30 / 0 / 1 | -0.7179 | -0.7755 to -0.6201 |
| numbered | 21 / 0 / 10 | -0.6803 | -0.7946 to +0.2303 |
| tsv | 31 / 0 / 0 | -2.0127 | -2.1081 to -1.9472 |
| paths | 30 / 0 / 1 | -2.4595 | -2.7059 to -2.3374 |
| names | 29 / 0 / 2 | -2.5918 | -2.9851 to -2.1684 |
| dense | 29 / 0 / 2 | -3.3104 | -3.3996 to -2.7365 |
| sum | 31 / 0 / 0 | -12.3303 | -12.7931 to -11.7105 |

Oil minus native within each shuffled round. Negative differences favor Oil.

| Task | Wins / ties / losses | Median difference (ms) | 95% interval (ms) |
|---|---:|---:|---:|
| usage | 18 / 0 / 13 | -0.1465 | -1.0139 to +0.4194 |
| find | 30 / 0 / 1 | -6.2012 | -7.2203 to -5.8059 |
| apparent | 21 / 0 / 10 | -0.7865 | -1.5330 to +0.0891 |
| allfiles | 31 / 0 / 0 | -6.1816 | -6.6498 to -5.6496 |
| count | 29 / 0 / 2 | -1.0720 | -1.1907 to -0.9914 |
| numbered | 30 / 0 / 1 | -4.2530 | -4.5815 to -3.8674 |
| tsv | 31 / 0 / 0 | -18.4439 | -18.9046 to -18.2202 |
| paths | 31 / 0 / 0 | -174.2279 | -177.9843 to -172.5608 |
| names | 31 / 0 / 0 | -185.9380 | -188.9073 to -183.0798 |
| dense | 30 / 0 / 1 | -4.8623 | -5.1861 to -4.3089 |
| sum | 31 / 0 / 0 | -83.4877 | -84.6272 to -82.4430 |

Median CPU time (ms)

| Task | Oil | Oil baseline | Blood | Native |
|---|---:|---:|---:|---:|
| usage | 10.283 | 11.812 | 10.33 | 10.428 |
| find | 4.928 | 1.381 | 5.529 | 11.485 |
| apparent | 9.399 | 11.811 | 10.239 | 10.408 |
| allfiles | 3.309 | 1.421 | 4.066 | 9.598 |
| count | 4.185 | 2.426 | 4.893 | 5.299 |
| numbered | 5.141 | 3.167 | 5.88 | 9.419 |
| tsv | 2.221 | 1.809 | 4.271 | 20.714 |
| paths | 14.56 | 12.498 | 16.926 | 187.418 |
| names | 14.943 | 12.252 | 17.658 | 200.578 |
| dense | 4.259 | 2.47 | 7.616 | 9.164 |
| sum | 11 | 8.211 | 23.206 | 94.641 |

Median peak RSS (KiB)

| Task | Oil | Oil baseline | Blood | Native |
|---|---:|---:|---:|---:|
| usage | 1928 | 1908 | 3196 | 1404 |
| find | 2196 | 2204 | 3432 | 14264 |
| apparent | 1876 | 1892 | 3216 | 1404 |
| allfiles | 1908 | 1916 | 3428 | 14216 |
| count | 2396 | 2508 | 4300 | 7788 |
| numbered | 2484 | 2772 | 4284 | 7784 |
| tsv | 1944 | 2164 | 2980 | 4036 |
| paths | 3260 | 3280 | 3488 | 3284 |
| names | 3260 | 3272 | 3480 | 3292 |
| dense | 2228 | 2512 | 4284 | 7784 |
| sum | 1952 | 2160 | 2976 | 4084 |
