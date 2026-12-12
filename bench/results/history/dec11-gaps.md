# General CLI results

[Run 3](../previous-dec11-3.json) compared with the [prior CLI build](../previous-cli.json).
See [the other runs and performance investigation](../../optimization.md)
and [interval assumptions](../../README.md#track-performance-during-changes).

Median wall times. Positive gaps mean Oil was slower than Blood.

| Task | Oil (ms) | Blood (ms) | Gap (ms) | Oil vs baseline | Winner | Regression |
|---|---:|---:|---:|---:|---|---|
| find | 1.3644 | 1.6115 | -0.2471 | -18.48% | Oil | no |
| allfiles | 1.4673 | 1.8195 | -0.3522 | -38.98% | Oil | no |
| count | 2.4477 | 2.8235 | -0.3758 | +1.82% | Oil | no |
| usage | 11.9181 | 12.3115 | -0.3934 | +101.44% | Oil | yes |
| numbered | 2.9132 | 3.4561 | -0.5429 | +6.54% | Oil | yes |
| dense | 4.2809 | 5.2021 | -0.9212 | +2.49% | Oil | no |
| apparent | 11.1583 | 12.2651 | -1.1068 | +66.11% | Oil | yes |
| paths | 11.8453 | 13.1928 | -1.3475 | -2.22% | Oil | no |
| names | 12.5307 | 14.1861 | -1.6554 | +6.86% | Oil | yes |
| tsv | 1.7265 | 3.4023 | -1.6758 | -61.56% | Oil | no |
| sum | 8.6327 | 18.8263 | -10.1936 | -69.75% | Oil | no |

Oil minus Blood within each shuffled round. Negative differences favor Oil.

| Task | Wins / ties / losses | Median difference (ms) | 95% interval (ms) |
|---|---:|---:|---:|
| find | 31 / 0 / 0 | -0.2453 | -0.2703 to -0.2243 |
| allfiles | 29 / 0 / 2 | -0.3442 | -0.3672 to -0.3168 |
| count | 30 / 0 / 1 | -0.3593 | -0.3943 to -0.3282 |
| usage | 20 / 0 / 11 | -0.4951 | -1.1891 to +0.1465 |
| numbered | 30 / 0 / 1 | -0.5230 | -0.5582 to -0.4645 |
| dense | 31 / 0 / 0 | -0.8888 | -0.9327 to -0.8411 |
| apparent | 29 / 0 / 2 | -0.9891 | -1.2028 to -0.4150 |
| paths | 31 / 0 / 0 | -1.3425 | -1.4501 to -1.2693 |
| names | 30 / 0 / 1 | -1.6471 | -1.8569 to -1.4181 |
| tsv | 30 / 0 / 1 | -1.6824 | -1.7781 to -1.6023 |
| sum | 31 / 0 / 0 | -10.2543 | -11.0412 to -9.9672 |

Oil minus native within each shuffled round. Negative differences favor Oil.

| Task | Wins / ties / losses | Median difference (ms) | 95% interval (ms) |
|---|---:|---:|---:|
| find | 31 / 0 / 0 | -4.3995 | -4.5295 to -4.3264 |
| allfiles | 31 / 0 / 0 | -4.4815 | -4.6323 to -4.3915 |
| count | 30 / 0 / 1 | -0.8470 | -0.9181 to -0.8128 |
| usage | 18 / 0 / 13 | -0.3459 | -0.7672 to +0.5847 |
| numbered | 31 / 0 / 0 | -3.5952 | -3.7110 to -3.5286 |
| dense | 31 / 0 / 0 | -2.4254 | -2.5118 to -2.3503 |
| apparent | 26 / 0 / 5 | -0.6909 | -0.9143 to -0.2196 |
| paths | 31 / 0 / 0 | -144.0402 | -144.9956 to -142.3371 |
| names | 31 / 0 / 0 | -156.8322 | -158.9037 to -153.8455 |
| tsv | 31 / 0 / 0 | -16.4651 | -16.5805 to -16.1080 |
| sum | 31 / 0 / 0 | -74.7794 | -75.7479 to -72.9672 |

These tasks flagged a regression with an unchanged Oil executable (SHA-256) — usage, numbered, apparent, names. Check the inputs and host load before attributing a cause.

Median CPU time (ms)

| Task | Oil | Oil baseline | Blood | Native |
|---|---:|---:|---:|---:|
| find | 1.312 | 1.621 | 1.559 | 5.659 |
| allfiles | 1.403 | 2.361 | 1.76 | 5.843 |
| count | 2.367 | 2.324 | 2.761 | 3.25 |
| usage | 11.674 | 5.865 | 12.125 | 11.918 |
| numbered | 2.815 | 2.678 | 3.349 | 6.285 |
| dense | 4.196 | 4.107 | 5.094 | 6.606 |
| apparent | 11.048 | 6.647 | 12.115 | 12.12 |
| paths | 11.742 | 11.974 | 13.08 | 155.157 |
| names | 12.284 | 11.632 | 14.025 | 169.392 |
| tsv | 1.682 | 4.437 | 3.334 | 18.07 |
| sum | 8.465 | 28.295 | 18.548 | 83.178 |

Median peak RSS (KiB)

| Task | Oil | Oil baseline | Blood | Native |
|---|---:|---:|---:|---:|
| find | 2224 | 2504 | 3532 | 14252 |
| allfiles | 2224 | 2484 | 3512 | 14256 |
| count | 2268 | 2268 | 5076 | 7792 |
| usage | 1888 | 1904 | 3460 | 1604 |
| numbered | 2588 | 2588 | 5024 | 7796 |
| dense | 2332 | 2304 | 5060 | 7792 |
| apparent | 1904 | 1900 | 3464 | 1604 |
| paths | 3284 | 3264 | 4164 | 3320 |
| names | 3284 | 3268 | 4124 | 3316 |
| tsv | 1952 | 1952 | 3192 | 4060 |
| sum | 1956 | 1952 | 3200 | 4104 |
