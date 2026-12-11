# General CLI results

[Current samples](commands.json) compared with the [first general run](previous-commands.json).
See [method and interval assumptions](../README.md#track-performance-during-changes).

Median wall times. Positive gaps mean Oil was slower than Blood.

| Task | Oil (ms) | Blood (ms) | Gap (ms) | Oil vs baseline | Winner | Regression |
|---|---:|---:|---:|---:|---|---|
| sum | 28.5369 | 18.0597 | +10.4772 | -77.63% | Blood | no |
| tsv | 4.4914 | 3.1763 | +1.3151 | -85.17% | Blood | no |
| allfiles | 2.4048 | 1.5688 | +0.8360 | -85.34% | Blood | no |
| find | 1.6736 | 1.4847 | +0.1889 | -89.95% | Blood | no |
| count | 2.4039 | 2.7193 | -0.3154 | -7.24% | Oil | no |
| numbered | 2.7344 | 3.2508 | -0.5164 | -19.44% | Oil | no |
| dense | 4.1768 | 5.0227 | -0.8459 | -1.58% | Oil | no |
| apparent | 6.7175 | 7.7982 | -1.0807 | -34.25% | Oil | no |
| usage | 5.9164 | 7.0035 | -1.0871 | -25.14% | Oil | no |
| paths | 12.1148 | 13.4486 | -1.3338 | -92.24% | Oil | no |
| names | 11.7266 | 13.2363 | -1.5097 | -92.79% | Oil | no |

Oil minus Blood within each shuffled round. Negative differences favor Oil.

| Task | Wins / ties / losses | Median difference (ms) | 95% interval (ms) |
|---|---:|---:|---:|
| sum | 0 / 0 / 31 | +10.2723 | +10.0877 to +10.7931 |
| tsv | 0 / 0 / 31 | +1.3104 | +1.2775 to +1.3432 |
| allfiles | 0 / 0 / 31 | +0.8499 | +0.8343 to +0.8580 |
| find | 1 / 0 / 30 | +0.2023 | +0.1782 to +0.2141 |
| count | 31 / 0 / 0 | -0.3425 | -0.4013 to -0.3025 |
| numbered | 31 / 0 / 0 | -0.5220 | -0.5533 to -0.5030 |
| dense | 31 / 0 / 0 | -0.8326 | -0.8998 to -0.7931 |
| apparent | 28 / 0 / 3 | -0.7793 | -1.0807 to -0.5664 |
| usage | 28 / 0 / 3 | -0.8922 | -1.1066 to -0.7618 |
| paths | 30 / 0 / 1 | -1.3280 | -1.4447 to -1.1870 |
| names | 31 / 0 / 0 | -1.5587 | -1.6154 to -1.4163 |

Median CPU time (ms)

| Task | Oil | Oil baseline | Blood | Native |
|---|---:|---:|---:|---:|
| sum | 28.295 | 126.968 | 17.962 | 79.895 |
| tsv | 4.437 | 30.182 | 3.126 | 16.94 |
| allfiles | 2.361 | 16.245 | 1.527 | 5.081 |
| find | 1.621 | 16.383 | 1.435 | 5.236 |
| count | 2.324 | 2.533 | 2.654 | 3.204 |
| numbered | 2.678 | 3.31 | 3.17 | 6.155 |
| dense | 4.107 | 4.158 | 4.933 | 6.607 |
| apparent | 6.647 | 9.97 | 7.657 | 7.662 |
| usage | 5.865 | 7.787 | 6.934 | 6.482 |
| paths | 11.974 | 155.623 | 13.33 | 157.938 |
| names | 11.632 | 162.434 | 13.146 | 160.648 |

Median peak RSS (KiB)

| Task | Oil | Oil baseline | Blood | Native |
|---|---:|---:|---:|---:|
| sum | 1952 | 1936 | 3168 | 4084 |
| tsv | 1952 | 1948 | 3204 | 4048 |
| allfiles | 2484 | 2516 | 3528 | 14240 |
| find | 2504 | 2484 | 3512 | 14216 |
| count | 2268 | 2324 | 5036 | 7792 |
| numbered | 2588 | 2588 | 5056 | 7792 |
| dense | 2304 | 2304 | 5044 | 7796 |
| apparent | 1900 | 1908 | 3464 | 1604 |
| usage | 1904 | 1904 | 3456 | 1604 |
| paths | 3264 | 3276 | 4160 | 3308 |
| names | 3268 | 3280 | 4108 | 3320 |
