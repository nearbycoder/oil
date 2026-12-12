Apple M6, macOS 27.3, 31 measured pairs per case, shuffle seed 44578. Negative changes favor Oil.

| Case | Oil / system | Oil ms | System ms | Paired change % [95% interval] | Oil W/T/L | Oil |
|---|---|---:|---:|---:|---:|---|
| first_lines | `ohead` / `/usr/bin/head` | 1.5515 | 1.8953 | -17.99 [-21.622, -16.223] | 30/0/1 | faster |
| first_bytes | `ohead` / `/usr/bin/head` | 1.5619 | 2.0189 | -22.64 [-24.621, -19.172] | 31/0/0 | faster |
| last_lines | `otail` / `/usr/bin/tail` | 1.4908 | 1.4728 | +1.67 [-2.921, +4.563] | 13/0/18 | inconclusive |
| last_bytes | `otail` / `/usr/bin/tail` | 1.6071 | 2.5704 | -37.88 [-39.377, -35.374] | 30/0/1 | faster |
| cut_field | `ocut` / `/usr/bin/cut` | 4.5892 | 16.3323 | -71.69 [-72.122, -71.212] | 31/0/0 | faster |
| cut_bytes | `ocut` / `/usr/bin/cut` | 3.3831 | 33.1407 | -89.96 [-90.202, -89.504] | 31/0/0 | faster |
| duplicates | `ouniq` / `/usr/bin/uniq` | 4.9052 | 5.5806 | -12.09 [-12.373, -10.697] | 31/0/0 | faster |
| paste_pairs | `opaste` / `/usr/bin/paste` | 2.8327 | 60.2945 | -95.31 [-95.395, -95.220] | 31/0/0 | faster |
| paste_serial | `opaste` / `/usr/bin/paste` | 2.8566 | 59.9445 | -95.24 [-95.370, -95.078] | 31/0/0 | faster |
| upper | `otr` / `/usr/bin/tr` | 2.7753 | 59.3541 | -95.36 [-95.475, -95.214] | 31/0/0 | faster |
| delete_digits | `otr` / `/usr/bin/tr` | 2.3965 | 54.1524 | -95.61 [-95.769, -95.436] | 31/0/0 | faster |
| singletons | `ouniq` / `/usr/bin/uniq` | 4.6255 | 4.9684 | -6.74 [-7.726, -4.767] | 30/0/1 | faster |
| sum | `oawk` / `/usr/bin/awk` | 3.7428 | 23.5850 | -84.18 [-84.296, -83.791] | 31/0/0 | faster |
| filter | `oawk` / `/usr/bin/awk` | 5.1675 | 23.5953 | -78.24 [-78.469, -77.702] | 31/0/0 | faster |
| paths | `ojq` / `/usr/bin/jq` | 3.0483 | 14.6951 | -79.01 [-79.730, -78.405] | 31/0/0 | faster |
| names | `ojq` / `/usr/bin/jq` | 3.0869 | 14.9491 | -79.51 [-79.927, -78.778] | 31/0/0 | faster |
| accepted | `ojq` / `/usr/bin/jq` | 3.0905 | 15.9275 | -80.61 [-81.059, -80.501] | 31/0/0 | faster |
