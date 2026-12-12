# Paired records repeat

Generated from [records.json](records.json) with [check.py](check.py). See the [study](README.md) for the timing boundaries and limitations.

| Revision | Compiler source bytes | x64 seed bytes | ARM64 seed bytes |
|---|---:|---:|---:|
| `048f3c538ccd790daed0a18ab886b20e1542025e` | 248,368 | 200,356 | 216,152 |
| `1e0e2619b1093ef319f6d583dfc8a45e1d6bacad` | 265,718 | 211,102 | 228,616 |
| `1462112ec78cf6fb10185046fe16157f439fb0ae` | 301,972 | 233,433 | 254,912 |

## Default builds

Counts refer to 2 jobs per comparison. Wins, ties and losses count individual pairs from the perspective of the second compiler. The first row uses the original 61 pairs per job. The other rows use 201 pairs per job.

| Comparison | Wins | Ties | Losses | Faster | Inconclusive | 0 < lower bound ≤ 5% | Lower bound >5% | Contains 5% | Median >5% |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Original 048f3c5 → 1e0e261 | 0 | 0 | 122 | 0 | 0 | 0 | 2 | 0 | 2 |
| 048f3c5 → 1e0e261 | 9 | 0 | 393 | 0 | 0 | 0 | 2 | 0 | 2 |
| 048f3c5 → 1462112 | 69 | 0 | 333 | 0 | 0 | 2 | 0 | 0 | 0 |
| 1e0e261 → 1462112 | 384 | 0 | 18 | 2 | 0 | 0 | 0 | 0 | 0 |

The last two columns can overlap the preceding categories.

Times in ms are separate medians. Changes are paired medians with 95% intervals. Bold marks an unrounded lower bound above 5%. The order columns give the median percentage change when the older or newer compiler went first. Image sizes are common to all three compilers.

### 048f3c5 → 1e0e261

| Job | ELF bytes | Build ms | Change % | Change µs | Older first % | Newer first % |
|---|---:|---:|---:|---:|---:|---:|
| `records/linux-x64` | 108,111 | 4.072 → 4.336 | **+6.40 [6.09, 6.72]** | +259.9 [250.0, 272.6] | +6.27 | +6.56 |
| `records/linux-arm64` | 151,128 | 3.998 → 4.275 | **+6.79 [6.52, 7.08]** | +270.0 [262.1, 279.5] | +7.04 | +6.48 |

### 048f3c5 → 1462112

| Job | ELF bytes | Build ms | Change % | Change µs | Older first % | Newer first % |
|---|---:|---:|---:|---:|---:|---:|
| `records/linux-x64` | 108,111 | 4.053 → 4.164 | +2.16 [1.89, 2.43] | +87.1 [74.4, 97.1] | +2.20 | +2.14 |
| `records/linux-arm64` | 151,128 | 3.985 → 4.057 | +1.34 [1.05, 1.63] | +51.8 [41.4, 63.8] | +1.61 | +1.02 |

### 1e0e261 → 1462112

| Job | ELF bytes | Build ms | Change % | Change µs | Older first % | Newer first % |
|---|---:|---:|---:|---:|---:|---:|
| `records/linux-x64` | 108,111 | 4.359 → 4.177 | -4.01 [-4.17, -3.78] | -172.6 [-181.4, -161.9] | -3.79 | -4.13 |
| `records/linux-arm64` | 151,128 | 4.262 → 4.045 | -4.90 [-5.13, -4.73] | -212.5 [-222.8, -197.3] | -4.67 | -5.08 |

## Separate instrumented builds

The first five measurements are paired median differences in µs with 95% intervals. Declarations includes dependency ordering, checking, code generation and linking. Finish includes probe output. The last two columns give paired percentage changes for declarations and the full instrumented process. Compare the latter with the unmodified seeds above to assess how well the probe timings transfer.

### Probes for 048f3c5 → 1e0e261

| Job | Startup | Driver and input | Setup and lexing | Declarations | Finish | Declarations % | Probe total % |
|---|---:|---:|---:|---:|---:|---:|---:|
| `records/linux-x64` | -0.4 [-3.8, 0.6] | +35.7 [34.6, 36.8] | +5.5 [1.0, 9.5] | +189.0 [183.5, 196.3] | +0.7 [-0.6, 1.7] | +7.05 [6.88, 7.25] | +6.10 [5.91, 6.38] |
| `records/linux-arm64` | -2.6 [-4.8, -1.2] | +35.8 [34.5, 36.5] | +8.3 [5.6, 12.6] | +166.4 [160.5, 171.2] | +1.2 [0.1, 2.7] | +6.33 [6.10, 6.64] | +5.65 [5.48, 5.91] |

### Probes for 048f3c5 → 1462112

| Job | Startup | Driver and input | Setup and lexing | Declarations | Finish | Declarations % | Probe total % |
|---|---:|---:|---:|---:|---:|---:|---:|
| `records/linux-x64` | +1.6 [-0.2, 5.0] | -232.3 [-234.0, -230.6] | -12.3 [-17.1, -8.6] | +238.6 [235.1, 247.7] | -0.1 [-1.0, 1.3] | +8.93 [8.69, 9.14] | +0.06 [-0.20, 0.22] |
| `records/linux-arm64` | +1.8 [-1.0, 7.3] | -231.5 [-232.3, -227.8] | -6.2 [-11.6, -3.2] | +220.1 [211.7, 227.8] | +0.4 [-0.8, 1.2] | +8.47 [8.23, 8.66] | -0.45 [-0.66, -0.33] |

### Probes for 1e0e261 → 1462112

| Job | Startup | Driver and input | Setup and lexing | Declarations | Finish | Declarations % | Probe total % |
|---|---:|---:|---:|---:|---:|---:|---:|
| `records/linux-x64` | -0.2 [-2.8, 1.4] | -267.6 [-270.5, -266.6] | -14.7 [-20.4, -10.8] | +39.9 [31.8, 48.5] | +0.2 [-1.2, 1.4] | +1.42 [1.06, 1.63] | -5.90 [-6.02, -5.72] |
| `records/linux-arm64` | +1.7 [-0.4, 4.7] | -267.7 [-269.4, -266.1] | -17.5 [-22.0, -14.8] | +48.4 [43.2, 55.7] | +0.1 [-1.2, 1.1] | +1.76 [1.55, 1.98] | -5.88 [-6.04, -5.72] |
