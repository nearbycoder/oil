# Hosted command results

[Run 3](../previous-41df415-3.json) against the [prior build](../previous-885cfcf-3.json).
See [run 1](../previous-41df415-1.json), [run 2](../previous-41df415-2.json),
[the previous comparison](885cfcf-gaps.md) and the
[comparison method](../../README.md#track-performance-during-changes).

Median wall times. Positive gaps mean Oil was slower than Blood.

| Task | Oil (ms) | Blood (ms) | Gap (ms) | Oil vs baseline | Winner | Regression |
|---|---:|---:|---:|---:|---|---|
| find | 1.4482 | 1.7506 | -0.3024 | +1.10% | Oil | no |
| allfiles | 1.4696 | 1.8918 | -0.4222 | -2.53% | Oil | no |
| count | 2.5103 | 3.0294 | -0.5191 | -13.98% | Oil | no |
| numbered | 3.2661 | 3.8139 | -0.5478 | +5.17% | Oil | yes |
| apparent | 12.0427 | 13.0021 | -0.9594 | +99.96% | Oil | yes |
| usage | 12.1317 | 13.7583 | -1.6266 | -10.45% | Oil | no |
| tsv | 1.8622 | 3.6889 | -1.8267 | -14.84% | Oil | no |
| paths | 12.7266 | 14.5775 | -1.8509 | +9.76% | Oil | yes |
| names | 12.4511 | 14.4456 | -1.9945 | +5.85% | Oil | yes |
| dense | 2.5718 | 5.6955 | -3.1237 | -3.76% | Oil | no |
| sum | 8.3811 | 18.8241 | -10.4430 | -2.64% | Oil | no |

Oil minus Blood within each shuffled round. Negative differences favor Oil.

| Task | Wins / ties / losses | Median difference (ms) | 95% interval (ms) |
|---|---:|---:|---:|
| find | 28 / 0 / 3 | -0.3006 | -0.3313 to -0.2616 |
| allfiles | 30 / 0 / 1 | -0.4173 | -0.4337 to -0.3823 |
| count | 31 / 0 / 0 | -0.5137 | -0.5548 to -0.4769 |
| numbered | 28 / 0 / 3 | -0.5474 | -0.5957 to -0.4759 |
| apparent | 24 / 0 / 7 | -0.6922 | -1.5943 to -0.1561 |
| usage | 26 / 0 / 5 | -1.3828 | -1.8128 to -0.7397 |
| tsv | 29 / 0 / 2 | -1.7717 | -1.8838 to -1.5809 |
| paths | 29 / 0 / 2 | -2.0464 | -2.1778 to -1.7971 |
| names | 31 / 0 / 0 | -2.2522 | -2.5895 to -2.1294 |
| dense | 31 / 0 / 0 | -3.1021 | -3.1563 to -3.0296 |
| sum | 31 / 0 / 0 | -10.3657 | -11.1129 to -10.1806 |

Oil minus native within each shuffled round. Negative differences favor Oil.

| Task | Wins / ties / losses | Median difference (ms) | 95% interval (ms) |
|---|---:|---:|---:|
| find | 31 / 0 / 0 | -4.9024 | -5.0750 to -4.7780 |
| allfiles | 31 / 0 / 0 | -4.9152 | -5.0162 to -4.7110 |
| count | 31 / 0 / 0 | -1.0147 | -1.0601 to -0.9760 |
| numbered | 31 / 0 / 0 | -4.1131 | -4.2318 to -3.8026 |
| apparent | 20 / 0 / 11 | -0.5109 | -1.0663 to +0.0322 |
| usage | 23 / 0 / 8 | -0.4930 | -1.0162 to -0.0860 |
| tsv | 31 / 0 / 0 | -17.1850 | -17.5977 to -16.5024 |
| paths | 31 / 0 / 0 | -157.5764 | -160.2171 to -154.4266 |
| names | 31 / 0 / 0 | -168.3031 | -170.2636 to -163.9371 |
| dense | 31 / 0 / 0 | -4.7117 | -4.8176 to -4.5946 |
| sum | 31 / 0 / 0 | -76.8044 | -79.5021 to -74.5724 |

These tasks flagged a regression with an unchanged Oil executable (SHA-256) — numbered, apparent, paths, names. Check the inputs and host load before attributing a cause.

Median CPU time (ms)

| Task | Oil | Oil baseline | Blood | Native |
|---|---:|---:|---:|---:|
| find | 1.381 | 1.341 | 1.687 | 6.208 |
| allfiles | 1.421 | 1.411 | 1.827 | 6.221 |
| count | 2.426 | 2.82 | 2.955 | 3.459 |
| numbered | 3.167 | 3.041 | 3.719 | 7.205 |
| apparent | 11.811 | 5.94 | 12.887 | 12.148 |
| usage | 11.812 | 13.403 | 13.631 | 13.255 |
| tsv | 1.809 | 1.946 | 3.609 | 18.902 |
| paths | 12.498 | 11.455 | 14.424 | 169.418 |
| names | 12.252 | 11.608 | 14.303 | 180.421 |
| dense | 2.47 | 2.535 | 5.572 | 7.167 |
| sum | 8.211 | 8.429 | 18.661 | 84.035 |

Median peak RSS (KiB)

| Task | Oil | Oil baseline | Blood | Native |
|---|---:|---:|---:|---:|
| find | 2204 | 2204 | 3544 | 14356 |
| allfiles | 1916 | 1912 | 3552 | 14188 |
| count | 2508 | 2504 | 5056 | 7796 |
| numbered | 2772 | 2768 | 5020 | 7796 |
| apparent | 1892 | 1908 | 3440 | 1604 |
| usage | 1908 | 1900 | 3452 | 1604 |
| tsv | 2164 | 2172 | 3176 | 4064 |
| paths | 3280 | 3252 | 4128 | 3316 |
| names | 3272 | 3252 | 4136 | 3316 |
| dense | 2512 | 2512 | 5028 | 7792 |
| sum | 2160 | 2152 | 3192 | 4080 |
