## Run one

Apple M6, macOS 27.3, 60 measured pairs per case, shuffle seed 30301. Negative changes favor Oil.

| Case | Oil / system | Oil ms | System ms | Paired change % [95% interval] | Oil W/T/L | Oil |
|---|---|---:|---:|---:|---:|---|
| line_count | `owc` / `/usr/bin/wc` | 1.6400 | 3.2735 | -50.01 [-51.447, -48.588] | 60/0/0 | faster |
| byte_count | `owc` / `/usr/bin/wc` | 1.4851 | 1.4118 | +5.78 [+3.501, +8.247] | 14/0/46 | slower |
| first_lines | `ohead` / `/usr/bin/head` | 1.5483 | 1.8939 | -17.67 [-19.932, -16.237] | 58/0/2 | faster |
| first_bytes | `ohead` / `/usr/bin/head` | 1.5817 | 2.0583 | -22.83 [-24.042, -20.900] | 59/0/1 | faster |
| last_lines | `otail` / `/usr/bin/tail` | 1.5021 | 1.4949 | +2.34 [-0.095, +4.579] | 22/0/38 | inconclusive |
| last_bytes | `otail` / `/usr/bin/tail` | 1.6001 | 2.5469 | -38.03 [-39.502, -34.633] | 60/0/0 | faster |
| cut_field | `ocut` / `/usr/bin/cut` | 4.5466 | 16.0867 | -71.77 [-72.146, -71.424] | 60/0/0 | faster |
| cut_bytes | `ocut` / `/usr/bin/cut` | 3.3092 | 31.7723 | -89.45 [-89.689, -89.338] | 60/0/0 | faster |
| duplicates | `ouniq` / `/usr/bin/uniq` | 4.8891 | 5.4515 | -10.10 [-10.531, -9.551] | 60/0/0 | faster |
| paste_pairs | `opaste` / `/usr/bin/paste` | 2.8470 | 58.3889 | -95.09 [-95.158, -94.991] | 60/0/0 | faster |
| paste_serial | `opaste` / `/usr/bin/paste` | 2.8554 | 58.8967 | -95.13 [-95.195, -95.062] | 60/0/0 | faster |
| upper | `otr` / `/usr/bin/tr` | 2.7637 | 57.4733 | -95.24 [-95.298, -95.134] | 60/0/0 | faster |
| delete_digits | `otr` / `/usr/bin/tr` | 2.3568 | 52.9244 | -95.56 [-95.616, -95.445] | 60/0/0 | faster |
| singletons | `ouniq` / `/usr/bin/uniq` | 4.6077 | 4.8591 | -5.48 [-6.170, -4.187] | 57/0/3 | faster |
| sum | `oawk` / `/usr/bin/awk` | 3.7234 | 23.0077 | -83.86 [-84.015, -83.696] | 60/0/0 | faster |
| filter | `oawk` / `/usr/bin/awk` | 4.0716 | 23.0954 | -82.32 [-82.632, -82.128] | 60/0/0 | faster |
| paths | `ojq` / `/usr/bin/jq` | 3.0472 | 14.5229 | -79.13 [-79.404, -78.642] | 60/0/0 | faster |
| names | `ojq` / `/usr/bin/jq` | 3.0905 | 14.7835 | -79.18 [-79.355, -78.924] | 60/0/0 | faster |
| accepted | `ojq` / `/usr/bin/jq` | 3.0093 | 15.7253 | -80.79 [-81.063, -80.645] | 60/0/0 | faster |

Paired median percentage change [95% interval] in each 30-pair group.

| Workload | Oil first | Oil second |
|---|---:|---:|
| line_count | -49.60 [-51.02, -48.07] faster | -50.41 [-52.29, -48.56] faster |
| byte_count | +7.84 [+5.01, +12.91] slower | +3.65 [+0.66, +6.37] slower |
| first_lines | -16.30 [-19.34, -11.87] faster | -19.12 [-23.20, -16.98] faster |
| first_bytes | -21.56 [-23.46, -19.83] faster | -23.69 [-25.50, -20.48] faster |
| last_lines | +2.92 [+0.96, +6.74] slower | +0.54 [-2.88, +6.20] inconclusive |
| last_bytes | -36.74 [-40.14, -32.83] faster | -38.43 [-39.78, -34.88] faster |
| cut_field | -71.75 [-72.18, -71.20] faster | -71.77 [-72.15, -71.47] faster |
| cut_bytes | -89.59 [-89.76, -89.31] faster | -89.41 [-89.63, -89.25] faster |
| duplicates | -10.17 [-10.61, -9.72] faster | -9.89 [-11.50, -8.80] faster |
| paste_pairs | -95.13 [-95.21, -94.95] faster | -95.08 [-95.15, -94.97] faster |
| paste_serial | -95.16 [-95.22, -95.11] faster | -95.07 [-95.19, -95.00] faster |
| upper | -95.30 [-95.46, -95.23] faster | -95.11 [-95.26, -95.03] faster |
| delete_digits | -95.54 [-95.65, -95.43] faster | -95.56 [-95.62, -95.44] faster |
| singletons | -5.61 [-6.25, -3.96] faster | -5.03 [-6.64, -3.71] faster |
| sum | -84.01 [-84.18, -83.74] faster | -83.75 [-83.95, -83.45] faster |
| filter | -82.39 [-82.77, -82.16] faster | -82.25 [-82.63, -82.03] faster |
| paths | -79.17 [-79.46, -78.64] faster | -79.09 [-79.40, -78.45] faster |
| names | -79.12 [-79.26, -78.69] faster | -79.28 [-79.62, -78.85] faster |
| accepted | -80.75 [-81.09, -80.28] faster | -80.84 [-81.13, -80.63] faster |

## Run two

Apple M6, macOS 27.3, 60 measured pairs per case, shuffle seed 30302. Negative changes favor Oil.

| Case | Oil / system | Oil ms | System ms | Paired change % [95% interval] | Oil W/T/L | Oil |
|---|---|---:|---:|---:|---:|---|
| line_count | `owc` / `/usr/bin/wc` | 1.5751 | 3.2487 | -51.02 [-52.440, -49.841] | 60/0/0 | faster |
| byte_count | `owc` / `/usr/bin/wc` | 1.4609 | 1.3987 | +4.97 [+2.729, +7.494] | 14/0/46 | slower |
| first_lines | `ohead` / `/usr/bin/head` | 1.5321 | 1.9060 | -19.63 [-21.643, -17.547] | 60/0/0 | faster |
| first_bytes | `ohead` / `/usr/bin/head` | 1.5510 | 2.0759 | -24.48 [-27.065, -23.176] | 60/0/0 | faster |
| last_lines | `otail` / `/usr/bin/tail` | 1.4860 | 1.4369 | +3.80 [-0.919, +6.655] | 23/0/37 | inconclusive |
| last_bytes | `otail` / `/usr/bin/tail` | 1.5690 | 2.5536 | -38.44 [-39.989, -37.102] | 60/0/0 | faster |
| cut_field | `ocut` / `/usr/bin/cut` | 4.5821 | 16.2938 | -71.86 [-72.140, -71.582] | 60/0/0 | faster |
| cut_bytes | `ocut` / `/usr/bin/cut` | 3.2947 | 32.1006 | -89.82 [-89.968, -89.563] | 60/0/0 | faster |
| duplicates | `ouniq` / `/usr/bin/uniq` | 4.9490 | 5.5436 | -11.06 [-11.909, -9.997] | 60/0/0 | faster |
| paste_pairs | `opaste` / `/usr/bin/paste` | 2.8021 | 59.3164 | -95.30 [-95.376, -95.233] | 60/0/0 | faster |
| paste_serial | `opaste` / `/usr/bin/paste` | 2.8462 | 58.9345 | -95.17 [-95.290, -95.037] | 60/0/0 | faster |
| upper | `otr` / `/usr/bin/tr` | 2.7229 | 58.5408 | -95.34 [-95.415, -95.249] | 60/0/0 | faster |
| delete_digits | `otr` / `/usr/bin/tr` | 2.3184 | 53.9155 | -95.70 [-95.775, -95.581] | 60/0/0 | faster |
| singletons | `ouniq` / `/usr/bin/uniq` | 4.6048 | 4.9028 | -6.51 [-7.249, -5.306] | 59/0/1 | faster |
| sum | `oawk` / `/usr/bin/awk` | 3.7418 | 23.3490 | -83.90 [-84.166, -83.649] | 60/0/0 | faster |
| filter | `oawk` / `/usr/bin/awk` | 4.1153 | 23.3111 | -82.38 [-82.617, -82.167] | 60/0/0 | faster |
| paths | `ojq` / `/usr/bin/jq` | 3.0144 | 14.7011 | -79.51 [-79.888, -79.237] | 60/0/0 | faster |
| names | `ojq` / `/usr/bin/jq` | 3.0953 | 14.9671 | -79.39 [-79.661, -79.206] | 60/0/0 | faster |
| accepted | `ojq` / `/usr/bin/jq` | 3.0229 | 15.8718 | -80.90 [-81.131, -80.766] | 60/0/0 | faster |

Paired median percentage change [95% interval] in each 30-pair group.

| Workload | Oil first | Oil second |
|---|---:|---:|
| line_count | -50.93 [-52.65, -49.66] faster | -51.19 [-52.55, -49.62] faster |
| byte_count | +5.87 [+3.38, +8.19] slower | +4.21 [-1.59, +7.49] inconclusive |
| first_lines | -19.44 [-22.71, -17.55] faster | -19.79 [-21.43, -15.77] faster |
| first_bytes | -23.56 [-26.98, -19.38] faster | -25.54 [-28.93, -23.91] faster |
| last_lines | +6.68 [+1.57, +9.51] slower | +0.62 [-2.26, +3.94] inconclusive |
| last_bytes | -37.18 [-39.77, -35.96] faster | -39.62 [-41.29, -38.38] faster |
| cut_field | -71.79 [-72.41, -71.46] faster | -71.86 [-72.11, -71.62] faster |
| cut_bytes | -89.91 [-90.02, -89.79] faster | -89.58 [-89.97, -89.35] faster |
| duplicates | -10.49 [-11.44, -9.13] faster | -11.62 [-12.50, -9.72] faster |
| paste_pairs | -95.33 [-95.39, -95.23] faster | -95.25 [-95.43, -95.18] faster |
| paste_serial | -95.30 [-95.36, -95.26] faster | -95.04 [-95.09, -94.93] faster |
| upper | -95.39 [-95.56, -95.26] faster | -95.29 [-95.41, -95.11] faster |
| delete_digits | -95.80 [-95.91, -95.70] faster | -95.58 [-95.69, -95.50] faster |
| singletons | -5.71 [-7.33, -4.79] faster | -6.62 [-7.30, -5.54] faster |
| sum | -83.85 [-84.06, -83.49] faster | -84.02 [-84.26, -83.69] faster |
| filter | -82.49 [-82.70, -82.21] faster | -82.22 [-82.65, -81.95] faster |
| paths | -79.57 [-79.83, -79.29] faster | -79.41 [-80.02, -79.11] faster |
| names | -79.62 [-80.13, -79.34] faster | -79.22 [-79.54, -78.90] faster |
| accepted | -81.03 [-81.42, -80.79] faster | -80.88 [-81.13, -80.22] faster |
