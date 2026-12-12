Apple M6, macOS 27.3, 31 measured pairs per case, shuffle seed 44578. Negative changes favor Oil.

| Case | Oil / system | Oil ms | System ms | Paired change % [95% interval] | Oil W/T/L | Oil |
|---|---|---:|---:|---:|---:|---|
| first_lines | `ohead` / `/usr/bin/head` | 1.5620 | 1.9574 | -19.21 [-22.102, -17.169] | 29/0/2 | faster |
| first_bytes | `ohead` / `/usr/bin/head` | 1.5772 | 2.0973 | -24.20 [-25.332, -21.921] | 30/0/1 | faster |
| last_lines | `otail` / `/usr/bin/tail` | 1.6815 | 1.5015 | +13.69 [+8.997, +14.516] | 3/0/28 | slower |
| last_bytes | `otail` / `/usr/bin/tail` | 1.6156 | 2.6864 | -39.08 [-41.460, -36.474] | 31/0/0 | faster |
| cut_field | `ocut` / `/usr/bin/cut` | 4.6430 | 16.5597 | -71.84 [-72.162, -71.629] | 31/0/0 | faster |
| cut_bytes | `ocut` / `/usr/bin/cut` | 3.3395 | 33.7180 | -89.97 [-90.159, -89.699] | 31/0/0 | faster |
| duplicates | `ouniq` / `/usr/bin/uniq` | 4.9488 | 5.6086 | -12.22 [-12.912, -11.110] | 30/0/1 | faster |
| paste_pairs | `opaste` / `/usr/bin/paste` | 2.8141 | 61.0423 | -95.36 [-95.489, -95.236] | 31/0/0 | faster |
| paste_serial | `opaste` / `/usr/bin/paste` | 2.9184 | 62.4288 | -95.27 [-95.390, -95.117] | 31/0/0 | faster |
| upper | `otr` / `/usr/bin/tr` | 2.7644 | 60.6148 | -95.38 [-95.477, -95.278] | 31/0/0 | faster |
| delete_digits | `otr` / `/usr/bin/tr` | 2.3799 | 55.9053 | -95.76 [-95.837, -95.583] | 31/0/0 | faster |
| singletons | `ouniq` / `/usr/bin/uniq` | 4.6597 | 5.0542 | -6.85 [-8.447, -5.582] | 29/0/2 | faster |
| sum | `oawk` / `/usr/bin/awk` | 3.7563 | 24.0195 | -84.05 [-84.605, -83.942] | 31/0/0 | faster |
| filter | `oawk` / `/usr/bin/awk` | 25.3525 | 23.7541 | +6.74 [+4.224, +7.903] | 1/0/30 | slower |
| paths | `ojq` / `/usr/bin/jq` | 3.0635 | 14.8699 | -79.33 [-79.572, -79.124] | 31/0/0 | faster |
| names | `ojq` / `/usr/bin/jq` | 3.1214 | 15.0860 | -79.40 [-79.719, -78.959] | 31/0/0 | faster |
| accepted | `ojq` / `/usr/bin/jq` | 35.3010 | 16.1532 | +119.64 [+117.778, +121.116] | 0/0/31 | slower |
