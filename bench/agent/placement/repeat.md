# Linux x64 compiler file measurements

Paired changes are percentages of left-hand time. Negative values favor the right. Brackets show individual 95% sign intervals. Each placement pass has 61 pairs per job.

## Original recovery runs against `1462112e`

The first 63 schedule rows agree, including both warmups.

| Job | First 61 | Repeat, first 61 | Repeat, all 201 |
|---|---:|---:|---:|
| ofd | +3.78 [+3.29, +4.36] | -2.38 [-3.04, -1.73] | -2.66 [-3.03, -2.28] |
| ojq | +3.60 [+3.03, +4.30] | -2.66 [-3.65, -2.16] | -3.14 [-3.47, -2.66] |
| records | -4.46 [-5.06, -3.87] | -7.97 [-8.68, -7.71] | -8.30 [-8.67, -8.01] |

## Selected compiler files

The counters are medians of three ofd builds in the screen and 21 after the second timing pass. Only the candidate files received cache advice.

| Selection | File | Cycles, initial → after | Instructions, initial → after | L1I read misses, initial → after |
|---|---|---:|---:|---:|
| Baseline, upper middle cycles | bs-006 | 21,141,790 → 21,120,397 | 66,435,079 → 66,435,078 | 158,559 → 159,216 |
| Candidate, minimum cycles | cs-387 | 20,309,602 → 20,378,711 | 64,078,226 → 64,078,227 | 189,145 → 190,274 |
| Candidate, upper middle cycles | cs-244 | 20,633,258 → 20,387,012 | 64,078,228 → 64,078,226 | 191,217 → 196,159 |
| Candidate, maximum cycles | cs-511 | 21,908,347 → 20,495,902 | 64,078,229 → 64,078,227 | 333,404 → 190,741 |
| Candidate, maximum L1I read misses | cs-245 | 21,888,424 → 20,537,082 | 64,078,229 → 64,078,227 | 418,812 → 191,473 |

| Left | Right | Job | Pass | Left ms | Right ms | Paired change % [95%] | Left first % | Right first % | Right W/T/L |
|---|---|---|---|---:|---:|---:|---:|---:|---:|
| bs-006 | cs-387 | ofd | Initial | 4.962 | 4.837 | -2.79 [-3.05, -2.47] | -2.82 | -2.76 | 61/0/0 |
| bs-006 | cs-387 | ofd | Reload | 4.911 | 4.781 | -2.64 [-2.86, -2.42] | -2.64 | -2.64 | 60/0/1 |
| bs-006 | cs-387 | ojq | Initial | 10.398 | 10.053 | -3.28 [-3.35, -2.91] | -3.29 | -3.10 | 61/0/0 |
| bs-006 | cs-387 | ojq | Reload | 10.225 | 9.930 | -3.20 [-3.49, -3.07] | -3.35 | -3.19 | 61/0/0 |
| bs-006 | cs-387 | records | Initial | 3.518 | 3.149 | -10.20 [-10.61, -9.92] | -10.77 | -9.78 | 61/0/0 |
| bs-006 | cs-387 | records | Reload | 3.504 | 3.132 | -10.28 [-10.50, -9.90] | -10.48 | -9.80 | 60/0/1 |
| bs-006 | cs-244 | ofd | Initial | 4.978 | 4.875 | -1.77 [-2.05, -1.48] | -1.58 | -2.05 | 59/0/2 |
| bs-006 | cs-244 | ofd | Reload | 4.953 | 4.833 | -2.42 [-2.72, -2.16] | -2.49 | -2.42 | 61/0/0 |
| bs-006 | cs-244 | ojq | Initial | 10.404 | 10.131 | -2.64 [-2.95, -2.42] | -2.74 | -2.60 | 61/0/0 |
| bs-006 | cs-244 | ojq | Reload | 10.304 | 9.953 | -3.10 [-3.43, -2.92] | -3.22 | -3.01 | 61/0/0 |
| bs-006 | cs-244 | records | Initial | 3.534 | 3.195 | -9.45 [-9.71, -9.09] | -10.00 | -9.11 | 61/0/0 |
| bs-006 | cs-244 | records | Reload | 3.471 | 3.139 | -9.13 [-9.40, -8.95] | -9.34 | -8.81 | 61/0/0 |
| bs-006 | cs-511 | ofd | Initial | 4.977 | 5.164 | +3.73 [+3.58, +3.84] | +3.67 | +3.80 | 0/0/61 |
| bs-006 | cs-511 | ofd | Reload | 4.929 | 4.803 | -2.34 [-2.68, -2.13] | -2.30 | -2.48 | 59/0/2 |
| bs-006 | cs-511 | ojq | Initial | 10.410 | 10.724 | +3.21 [+2.72, +3.38] | +3.12 | +3.25 | 0/0/61 |
| bs-006 | cs-511 | ojq | Reload | 10.263 | 9.953 | -3.14 [-3.38, -2.77] | -3.19 | -3.10 | 61/0/0 |
| bs-006 | cs-511 | records | Initial | 3.517 | 3.276 | -6.54 [-6.86, -6.26] | -7.07 | -6.45 | 60/0/1 |
| bs-006 | cs-511 | records | Reload | 3.495 | 3.149 | -10.28 [-10.55, -9.65] | -10.92 | -9.65 | 61/0/0 |
| bs-006 | cs-245 | ofd | Initial | 4.974 | 5.137 | +3.30 [+2.88, +3.71] | +3.38 | +3.11 | 0/0/61 |
| bs-006 | cs-245 | ofd | Reload | 4.919 | 4.850 | -2.07 [-2.28, -1.91] | -2.16 | -1.97 | 60/0/1 |
| bs-006 | cs-245 | ojq | Initial | 10.394 | 10.638 | +3.07 [+2.73, +3.23] | +3.08 | +2.97 | 1/0/60 |
| bs-006 | cs-245 | ojq | Reload | 10.303 | 10.020 | -2.59 [-3.17, -2.51] | -2.59 | -3.00 | 59/0/2 |
| bs-006 | cs-245 | records | Initial | 3.540 | 3.422 | -3.09 [-3.30, -2.78] | -3.30 | -3.02 | 61/0/0 |
| bs-006 | cs-245 | records | Reload | 3.477 | 3.168 | -9.32 [-9.55, -9.14] | -9.19 | -9.34 | 61/0/0 |

## Identical candidate files

Pearson correlations compare per-file medians from nine and eleven ofd builds.

| Group | Files | User cycles | L1I read misses |
|---|---:|---:|---:|
| Untouched | 56 | 0.9676 | 0.9998 |
| Advised and warmed | 56 | 0.0933 | -0.0598 |

These pairs compare the three lowest and three highest cycle medians. Among these six files, `inst-038`, `inst-043`, `inst-091` received cache advice.

| Left | Right | Job | Pass | Left ms | Right ms | Paired change % [95%] | Left first % | Right first % | Right W/T/L |
|---|---|---|---|---:|---:|---:|---:|---:|---:|
| inst-038 | inst-062 | ofd | Initial | 4.845 | 5.107 | +4.87 [+4.73, +5.20] | +4.48 | +5.21 | 0/0/61 |
| inst-038 | inst-062 | ofd | Reload | 5.330 | 5.610 | +4.58 [+4.14, +4.95] | +4.32 | +4.82 | 1/0/60 |
| inst-038 | inst-062 | ojq | Initial | 10.202 | 10.674 | +5.13 [+4.74, +5.56] | +5.26 | +5.04 | 0/0/61 |
| inst-038 | inst-062 | ojq | Reload | 10.930 | 11.595 | +4.73 [+4.45, +5.19] | +4.72 | +4.80 | 2/0/59 |
| inst-053 | inst-043 | ofd | Initial | 4.891 | 5.100 | +4.39 [+3.87, +4.61] | +4.01 | +4.63 | 0/0/61 |
| inst-053 | inst-043 | ofd | Reload | 5.292 | 5.328 | +0.75 [+0.27, +1.06] | +0.32 | +1.11 | 17/0/44 |
| inst-053 | inst-043 | ojq | Initial | 10.156 | 10.561 | +4.36 [+4.01, +4.71] | +4.37 | +4.30 | 0/0/61 |
| inst-053 | inst-043 | ojq | Reload | 11.092 | 11.147 | +0.76 [+0.03, +1.11] | +0.78 | +0.56 | 21/0/40 |
| inst-091 | inst-086 | ofd | Initial | 4.909 | 5.091 | +3.83 [+3.58, +4.27] | +3.47 | +4.28 | 0/0/61 |
| inst-091 | inst-086 | ofd | Reload | 5.384 | 5.546 | +3.62 [+3.34, +3.92] | +3.34 | +3.87 | 3/0/58 |
| inst-091 | inst-086 | ojq | Initial | 10.158 | 10.534 | +4.10 [+3.45, +4.94] | +3.95 | +4.39 | 1/0/60 |
| inst-091 | inst-086 | ojq | Reload | 11.018 | 11.398 | +3.78 [+3.57, +4.14] | +3.62 | +3.87 | 2/0/59 |
