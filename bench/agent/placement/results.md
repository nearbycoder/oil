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
| Baseline, upper middle cycles | bs-065 | 21,192,807 → 21,250,546 | 66,435,079 → 66,435,079 | 157,155 → 157,255 |
| Candidate, minimum cycles | cs-588 | 20,319,529 → 20,433,401 | 64,078,228 → 64,078,227 | 189,272 → 191,498 |
| Candidate, upper middle cycles | cs-391 | 20,689,169 → 20,534,122 | 64,078,229 → 64,078,227 | 194,123 → 191,616 |
| Candidate, maximum cycles | cs-141 | 36,701,770 → 20,450,840 | 64,078,240 → 64,078,228 | 347,601 → 191,079 |
| Candidate, maximum L1I read misses | cs-298 | 22,183,202 → 20,511,352 | 64,078,230 → 64,078,227 | 433,640 → 190,800 |

| Left | Right | Job | Pass | Left ms | Right ms | Paired change % [95%] | Left first % | Right first % | Right W/T/L |
|---|---|---|---|---:|---:|---:|---:|---:|---:|
| bs-065 | cs-588 | ofd | Initial | 4.921 | 4.776 | -2.77 [-3.16, -2.49] | -2.91 | -2.64 | 59/0/2 |
| bs-065 | cs-588 | ofd | Reload | 5.007 | 4.897 | -2.79 [-3.02, -2.43] | -2.85 | -2.67 | 61/0/0 |
| bs-065 | cs-588 | ojq | Initial | 10.321 | 9.971 | -3.44 [-3.82, -3.17] | -3.46 | -3.38 | 53/0/8 |
| bs-065 | cs-588 | ojq | Reload | 10.522 | 10.119 | -3.73 [-4.11, -3.36] | -3.62 | -4.01 | 60/0/1 |
| bs-065 | cs-588 | records | Initial | 3.413 | 3.124 | -8.68 [-9.06, -8.38] | -9.15 | -8.20 | 60/0/1 |
| bs-065 | cs-588 | records | Reload | 3.505 | 3.199 | -8.71 [-8.98, -8.57] | -9.16 | -8.57 | 61/0/0 |
| bs-065 | cs-391 | ofd | Initial | 4.898 | 4.829 | -2.15 [-2.31, -1.56] | -2.19 | -1.93 | 57/0/4 |
| bs-065 | cs-391 | ofd | Reload | 5.053 | 4.908 | -2.51 [-2.59, -2.17] | -2.52 | -2.21 | 59/0/2 |
| bs-065 | cs-391 | ojq | Initial | 10.210 | 9.941 | -2.75 [-3.02, -2.44] | -2.85 | -2.55 | 60/0/1 |
| bs-065 | cs-391 | ojq | Reload | 10.531 | 10.169 | -3.55 [-4.04, -3.24] | -3.74 | -3.33 | 59/0/2 |
| bs-065 | cs-391 | records | Initial | 3.407 | 3.144 | -7.17 [-7.69, -6.94] | -7.28 | -7.02 | 56/0/5 |
| bs-065 | cs-391 | records | Reload | 3.513 | 3.203 | -8.70 [-8.83, -8.43] | -8.70 | -8.62 | 61/0/0 |
| bs-065 | cs-141 | ofd | Initial | 4.861 | 4.782 | -2.10 [-2.41, -1.81] | -2.22 | -2.02 | 54/0/7 |
| bs-065 | cs-141 | ofd | Reload | 5.050 | 4.927 | -3.08 [-3.29, -2.82] | -3.07 | -3.16 | 60/0/1 |
| bs-065 | cs-141 | ojq | Initial | 10.260 | 9.974 | -3.08 [-3.24, -2.75] | -3.20 | -2.87 | 54/0/7 |
| bs-065 | cs-141 | ojq | Reload | 10.513 | 10.105 | -3.57 [-3.98, -3.27] | -3.54 | -3.60 | 61/0/0 |
| bs-065 | cs-141 | records | Initial | 3.398 | 3.181 | -6.80 [-7.34, -6.35] | -7.19 | -6.46 | 59/0/2 |
| bs-065 | cs-141 | records | Reload | 3.498 | 3.203 | -8.99 [-9.34, -8.71] | -9.40 | -8.71 | 61/0/0 |
| bs-065 | cs-298 | ofd | Initial | 4.923 | 5.150 | +4.23 [+4.02, +4.62] | +4.44 | +4.06 | 2/0/59 |
| bs-065 | cs-298 | ofd | Reload | 5.024 | 4.860 | -2.71 [-3.02, -2.48] | -2.57 | -2.77 | 59/0/2 |
| bs-065 | cs-298 | ojq | Initial | 10.282 | 10.616 | +3.07 [+2.76, +3.30] | +2.98 | +3.20 | 4/0/57 |
| bs-065 | cs-298 | ojq | Reload | 10.488 | 10.094 | -3.71 [-3.91, -3.41] | -3.76 | -3.61 | 61/0/0 |
| bs-065 | cs-298 | records | Initial | 3.383 | 3.299 | -3.91 [-4.25, -3.44] | -3.98 | -3.76 | 59/0/2 |
| bs-065 | cs-298 | records | Reload | 3.521 | 3.212 | -8.82 [-9.00, -8.34] | -9.09 | -8.58 | 61/0/0 |

## Identical candidate files

Pearson correlations compare per-file medians from nine and eleven ofd builds.

| Group | Files | User cycles | L1I read misses |
|---|---:|---:|---:|
| Untouched | 56 | 0.9541 | 0.9893 |
| Advised and warmed | 56 | 0.0835 | 0.1060 |

These pairs compare the three lowest and three highest cycle medians. Among these six files, `inst-015`, `inst-026`, `inst-025` received cache advice.

| Left | Right | Job | Pass | Left ms | Right ms | Paired change % [95%] | Left first % | Right first % | Right W/T/L |
|---|---|---|---|---:|---:|---:|---:|---:|---:|
| inst-015 | inst-078 | ofd | Initial | 4.864 | 5.040 | +3.34 [+3.13, +3.67] | +3.26 | +3.45 | 0/0/61 |
| inst-015 | inst-078 | ofd | Reload | 5.166 | 5.246 | +2.72 [+2.38, +3.04] | +2.53 | +2.92 | 1/0/60 |
| inst-015 | inst-078 | ojq | Initial | 10.204 | 10.649 | +3.27 [+3.01, +3.69] | +3.12 | +3.59 | 0/0/61 |
| inst-015 | inst-078 | ojq | Reload | 10.588 | 10.850 | +2.92 [+2.55, +3.32] | +2.83 | +3.32 | 0/0/61 |
| inst-010 | inst-026 | ofd | Initial | 4.878 | 5.095 | +3.43 [+3.21, +3.73] | +3.21 | +3.81 | 0/0/61 |
| inst-010 | inst-026 | ofd | Reload | 5.110 | 5.115 | +0.10 [-0.15, +0.30] | -0.20 | +0.37 | 29/0/32 |
| inst-010 | inst-026 | ojq | Initial | 10.200 | 10.597 | +3.48 [+3.16, +3.77] | +3.17 | +3.65 | 4/0/57 |
| inst-010 | inst-026 | ojq | Reload | 10.590 | 10.642 | +0.24 [-0.05, +0.71] | -0.19 | +0.72 | 23/0/38 |
| inst-025 | inst-018 | ofd | Initial | 4.913 | 5.053 | +2.85 [+2.54, +3.33] | +2.57 | +3.18 | 0/0/61 |
| inst-025 | inst-018 | ofd | Reload | 5.140 | 5.250 | +2.38 [+2.07, +2.50] | +2.18 | +2.50 | 4/0/57 |
| inst-025 | inst-018 | ojq | Initial | 10.209 | 10.554 | +3.31 [+2.86, +3.57] | +3.16 | +3.43 | 3/0/58 |
| inst-025 | inst-018 | ojq | Reload | 10.639 | 10.777 | +2.59 [+2.12, +2.90] | +2.47 | +2.69 | 2/0/59 |
