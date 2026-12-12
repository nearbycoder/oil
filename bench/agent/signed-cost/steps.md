# Focused x64 repeat

Generated from [steps.json](steps.json) with [check.py](check.py). See the [study](README.md) for methods and limits.

| Revision | Source bytes | x64 seed bytes | ARM64 seed bytes |
|---|---:|---:|---:|
| `1462112ec78cf6fb10185046fe16157f439fb0ae` | 301,972 | 233,433 | 254,912 |
| `ae9e60eeb83e491c99ada9e3b7bfbe1fd7188bc2` | 304,160 | 234,337 | 256,008 |
| `8d822e80b956ea03289a95ef103cd54b53533f49` | 314,296 | 240,337 | 262,716 |
| `7347f6fdde4f48d005ed5e07fb222b2306ba893b` | 318,988 | 243,169 | 266,028 |
| `15cafea740fef3fc42b397a493d69f8c0f9204c0` | 320,235 | 243,961 | 266,888 |

## Unmodified seeds

Each comparison has 201 pairs. Wins, ties and losses count individual pairs for the second compiler. The remaining counts refer to comparisons. The last two columns may overlap other categories.

| Suite | Comparisons | Wins | Ties | Losses | Faster | Inconclusive | 0 < lower ≤ 5% | Lower > 5% | Includes 5% | Median > 5% |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| steps | 15 | 892 | 1 | 2,122 | 4 | 2 | 7 | 2 | 1 | 2 |

Build times are separate medians. Changes are paired medians with 95% intervals. Bold marks an unrounded lower bound above +5%. The order columns split percentage changes by which compiler ran first. ELF sizes are shared by both compilers in each pair.

The repeat compares the endpoints directly. Subsequent sections compare consecutive seeds in the same shuffled rounds. Each pair used two fresh builds.

### Repeat (`1462112e` → `15cafea7`)

| Job | ELF bytes | Build ms | Change % | Change µs | W/T/L | Older first % | Newer first % |
|---|---:|---:|---:|---:|---:|---:|---:|
| `deep_chain-forward/linux-x64` | 74,988 | 4.045 → 4.338 | **+7.21 [6.80, 7.51]** | +285.9 [272.8, 310.0] | 9/0/192 | +7.41 | +6.82 |
| `deep_chain/linux-x64` | 74,988 | 3.730 → 3.904 | +4.83 [4.52, 5.11] | +178.2 [165.1, 192.5] | 6/0/195 | +5.02 | +4.57 |
| `fanout-forward/linux-x64` | 107,610 | 4.716 → 4.964 | **+5.64 [5.21, 5.85]** | +258.1 [240.6, 270.3] | 4/0/197 | +5.90 | +5.21 |

### Seed change (`1462112e` → `ae9e60ee`)

| Job | ELF bytes | Build ms | Change % | Change µs | W/T/L | Older first % | Newer first % |
|---|---:|---:|---:|---:|---:|---:|---:|
| `deep_chain-forward/linux-x64` | 74,988 | 4.021 → 4.028 | +0.23 [-0.02, 0.41] | +9.0 [-0.6, 16.3] | 87/0/114 | +0.05 | +0.33 |
| `deep_chain/linux-x64` | 74,988 | 3.758 → 3.727 | -0.50 [-0.92, -0.25] | -18.8 [-34.5, -9.8] | 125/1/75 | -0.76 | -0.44 |
| `fanout-forward/linux-x64` | 107,610 | 4.711 → 4.737 | +0.17 [-0.15, 0.52] | +8.1 [-6.9, 25.0] | 95/0/106 | +0.19 | +0.15 |

### Seed change (`ae9e60ee` → `8d822e80`)

| Job | ELF bytes | Build ms | Change % | Change µs | W/T/L | Older first % | Newer first % |
|---|---:|---:|---:|---:|---:|---:|---:|
| `deep_chain-forward/linux-x64` | 74,988 | 4.056 → 4.199 | +3.55 [3.24, 3.91] | +145.5 [136.2, 153.6] | 13/0/188 | +3.75 | +3.30 |
| `deep_chain/linux-x64` | 74,988 | 3.728 → 3.869 | +4.07 [3.56, 4.40] | +150.9 [134.8, 160.8] | 12/0/189 | +4.45 | +3.59 |
| `fanout-forward/linux-x64` | 107,610 | 4.719 → 4.889 | +3.65 [3.25, 4.07] | +171.1 [153.5, 189.4] | 11/0/190 | +4.06 | +3.12 |

### Seed change (`8d822e80` → `7347f6fd`)

| Job | ELF bytes | Build ms | Change % | Change µs | W/T/L | Older first % | Newer first % |
|---|---:|---:|---:|---:|---:|---:|---:|
| `deep_chain-forward/linux-x64` | 74,988 | 4.213 → 4.414 | +4.48 [4.19, 4.68] | +188.3 [174.6, 198.9] | 7/0/194 | +4.69 | +3.99 |
| `deep_chain/linux-x64` | 74,988 | 3.857 → 3.968 | +2.63 [2.46, 3.10] | +104.6 [95.6, 118.5] | 19/0/182 | +3.01 | +2.50 |
| `fanout-forward/linux-x64` | 107,610 | 4.888 → 5.038 | +3.60 [3.32, 3.76] | +171.7 [159.1, 183.1] | 18/0/183 | +3.69 | +3.37 |

### Seed change (`7347f6fd` → `15cafea7`)

| Job | ELF bytes | Build ms | Change % | Change µs | W/T/L | Older first % | Newer first % |
|---|---:|---:|---:|---:|---:|---:|---:|
| `deep_chain-forward/linux-x64` | 74,988 | 4.357 → 4.326 | -1.35 [-1.52, -1.16] | -58.5 [-67.2, -51.6] | 157/0/44 | -1.53 | -0.75 |
| `deep_chain/linux-x64` | 74,988 | 3.940 → 3.889 | -1.11 [-1.56, -0.79] | -44.9 [-61.5, -31.7] | 153/0/48 | -1.88 | -0.56 |
| `fanout-forward/linux-x64` | 107,610 | 5.111 → 4.981 | -1.86 [-2.16, -1.60] | -96.4 [-111.6, -77.9] | 176/0/25 | -2.30 | -1.62 |
