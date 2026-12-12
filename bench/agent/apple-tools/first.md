Apple M6, macOS 27.3, 31 measured pairs per case, shuffle seed 44577. Negative changes favor Oil.

| Case | Oil / system | Oil ms | System ms | Paired change % [95% interval] | Oil W/T/L | Oil |
|---|---|---:|---:|---:|---:|---|
| first_lines | `ohead` / `/usr/bin/head` | 1.6133 | 1.9656 | -17.67 [-20.626, -15.246] | 31/0/0 | faster |
| first_bytes | `ohead` / `/usr/bin/head` | 1.6583 | 2.0771 | -22.07 [-26.021, -19.518] | 30/0/1 | faster |
| last_lines | `otail` / `/usr/bin/tail` | 1.6995 | 1.4956 | +12.42 [+9.419, +18.000] | 2/0/29 | slower |
| last_bytes | `otail` / `/usr/bin/tail` | 1.6213 | 2.6217 | -38.15 [-39.467, -36.268] | 31/0/0 | faster |
| cut_field | `ocut` / `/usr/bin/cut` | 4.5742 | 16.3615 | -71.88 [-72.340, -71.569] | 31/0/0 | faster |
| cut_bytes | `ocut` / `/usr/bin/cut` | 3.3733 | 33.0053 | -89.71 [-90.025, -89.604] | 31/0/0 | faster |
| duplicates | `ouniq` / `/usr/bin/uniq` | 4.9295 | 5.5731 | -11.08 [-12.401, -9.380] | 29/0/2 | faster |
| paste_pairs | `opaste` / `/usr/bin/paste` | 2.8693 | 60.4491 | -95.25 [-95.324, -95.135] | 31/0/0 | faster |
| paste_serial | `opaste` / `/usr/bin/paste` | 2.8830 | 59.8588 | -95.22 [-95.319, -95.106] | 31/0/0 | faster |
| upper | `otr` / `/usr/bin/tr` | 2.7640 | 59.7050 | -95.29 [-95.484, -95.122] | 31/0/0 | faster |
| delete_digits | `otr` / `/usr/bin/tr` | 2.3656 | 54.5487 | -95.68 [-95.791, -95.545] | 31/0/0 | faster |
| singletons | `ouniq` / `/usr/bin/uniq` | 4.6325 | 4.9766 | -6.77 [-8.125, -4.667] | 29/0/2 | faster |
| sum | `oawk` / `/usr/bin/awk` | 3.7711 | 23.6497 | -83.93 [-84.180, -83.803] | 31/0/0 | faster |
| filter | `oawk` / `/usr/bin/awk` | 25.1438 | 23.5904 | +6.68 [+4.909, +8.673] | 0/0/31 | slower |
| paths | `ojq` / `/usr/bin/jq` | 3.0476 | 14.6855 | -79.12 [-79.755, -78.675] | 31/0/0 | faster |
| names | `ojq` / `/usr/bin/jq` | 3.0925 | 14.9653 | -79.35 [-79.595, -79.048] | 31/0/0 | faster |
| accepted | `ojq` / `/usr/bin/jq` | 35.1133 | 15.9804 | +121.61 [+118.756, +122.865] | 0/0/31 | slower |
