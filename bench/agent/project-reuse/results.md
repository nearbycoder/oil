# Locked project tests after one edit

Times are milliseconds. Clean and cached times are separate medians. The three differences are paired medians with individual 95% sign intervals. Negative differences favor the cached or updated command, respectively.

| Project / edit / tests | Old clean | Old cached | Old cached − clean | New clean | New cached | New cached − clean | New cached − old cached |
|---|---:|---:|---:|---:|---:|---:|---:|
| `diamond/outside/full` | 10.94 | 18.45 | +7.55 [+6.93, +8.67] | 10.86 | 14.85 | +4.03 [+3.73, +4.61] | -3.75 [-4.11, -3.31] |
| `diamond/outside/api` | 10.87 | 21.01 | +9.76 [+8.93, +10.42] | 10.84 | 14.90 | +4.08 [+3.79, +4.57] | -5.78 [-6.25, -4.83] |
| `diamond/constant/full` | 10.91 | 18.13 | +7.38 [+6.82, +8.22] | 10.87 | 15.69 | +4.98 [+4.69, +5.88] | -1.80 [-3.27, -1.68] |
| `diamond/constant/api` | 10.76 | 21.61 | +10.43 [+9.71, +11.46] | 10.93 | 15.90 | +4.85 [+4.61, +5.49] | -5.06 [-6.36, -4.60] |
| `diamond/bad-signature/full` | 9.17 | 14.53 | +5.02 [+4.80, +5.74] | 9.56 | 10.58 | +0.82 [+0.60, +1.43] | -4.16 [-4.48, -3.52] |
| `diamond/bad-signature/api` | 9.35 | 15.25 | +5.76 [+5.34, +6.49] | 9.43 | 10.45 | +0.96 [+0.81, +1.50] | -4.75 [-5.25, -4.11] |
| `protocol/outside/full` | 41.78 | 51.13 | +9.22 [+8.41, +9.91] | 34.26 | 36.77 | +2.61 [+2.07, +3.25] | -13.73 [-15.26, -13.12] |
| `protocol/outside/api` | 41.72 | 50.07 | +8.37 [+7.17, +9.05] | 34.03 | 37.01 | +2.65 [+1.90, +3.68] | -13.62 [-14.35, -11.49] |
| `protocol/constant/full` | 42.25 | 51.52 | +9.59 [+7.78, +10.19] | 34.30 | 41.25 | +6.77 [+6.38, +7.74] | -9.54 [-11.18, -9.01] |
| `protocol/constant/api` | 41.73 | 54.76 | +13.02 [+12.10, +13.97] | 34.21 | 40.92 | +6.86 [+6.43, +8.00] | -13.89 [-14.37, -12.19] |
| `protocol/bad-signature/full` | 28.54 | 34.02 | +5.09 [+4.63, +6.31] | 28.51 | 32.20 | +3.26 [+3.02, +3.90] | -1.55 [-2.58, -0.94] |
| `protocol/bad-signature/api` | 28.32 | 36.62 | +8.31 [+8.02, +8.55] | 28.51 | 32.16 | +3.46 [+3.00, +3.97] | -4.15 [-4.71, -3.51] |

## Observed commands in the separate correctness run

Counts combine Diamond and Protocol. The 22 requests per row include eight rejected edits. The last column counts executions of the test program.

| Driver | Tests | Request | opack builds | Suite builds | Project checks | Runner builds | Runs |
|---|---|---|---:|---:|---:|---:|---:|
| old | full | clean | 22 | 22 | 22 | 14 | 14 |
| old | full | changed | 22 | 22 | 22 | 14 | 14 |
| old | full | repeat | 22 | 22 | 8 | 0 | 14 |
| old | api | clean | 22 | 22 | 22 | 14 | 14 |
| old | api | changed | 22 | 22 | 22 | 8 | 14 |
| old | api | repeat | 22 | 22 | 8 | 0 | 14 |
| new | full | clean | 22 | 22 | 22 | 14 | 14 |
| new | full | changed | 0 | 0 | 22 | 10 | 14 |
| new | full | repeat | 0 | 0 | 8 | 0 | 14 |
| new | api | clean | 22 | 22 | 22 | 14 | 14 |
| new | api | changed | 0 | 0 | 22 | 8 | 14 |
| new | api | repeat | 0 | 0 | 8 | 0 | 14 |
