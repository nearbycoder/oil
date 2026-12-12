Apple M6, macOS 27.3, 31 measured pairs per case, shuffle seed 44577. Negative changes favor Oil.

| Case | Oil / system | Oil ms | System ms | Paired change % [95% interval] | Oil W/T/L | Oil |
|---|---|---:|---:|---:|---:|---|
| first_lines | `ohead` / `/usr/bin/head` | 1.5245 | 1.9416 | -19.78 [-21.610, -17.190] | 30/0/1 | faster |
| first_bytes | `ohead` / `/usr/bin/head` | 1.6121 | 2.0526 | -22.10 [-23.870, -19.400] | 31/0/0 | faster |
| last_lines | `otail` / `/usr/bin/tail` | 1.5077 | 1.5130 | +1.11 [-1.988, +5.980] | 14/0/17 | inconclusive |
| last_bytes | `otail` / `/usr/bin/tail` | 1.6427 | 2.6402 | -37.23 [-37.902, -35.656] | 31/0/0 | faster |
| cut_field | `ocut` / `/usr/bin/cut` | 4.5587 | 16.2613 | -71.93 [-72.225, -71.674] | 31/0/0 | faster |
| cut_bytes | `ocut` / `/usr/bin/cut` | 3.3471 | 33.2610 | -89.97 [-90.164, -89.636] | 31/0/0 | faster |
| duplicates | `ouniq` / `/usr/bin/uniq` | 4.9027 | 5.4980 | -11.76 [-12.757, -10.065] | 31/0/0 | faster |
| paste_pairs | `opaste` / `/usr/bin/paste` | 2.8463 | 60.5300 | -95.23 [-95.395, -95.096] | 31/0/0 | faster |
| paste_serial | `opaste` / `/usr/bin/paste` | 2.9004 | 60.1098 | -95.17 [-95.343, -95.083] | 31/0/0 | faster |
| upper | `otr` / `/usr/bin/tr` | 2.7795 | 59.9344 | -95.28 [-95.405, -95.186] | 31/0/0 | faster |
| delete_digits | `otr` / `/usr/bin/tr` | 2.3856 | 54.2320 | -95.53 [-95.682, -95.459] | 31/0/0 | faster |
| singletons | `ouniq` / `/usr/bin/uniq` | 4.5643 | 4.9077 | -7.70 [-10.430, -5.370] | 31/0/0 | faster |
| sum | `oawk` / `/usr/bin/awk` | 3.7389 | 23.4542 | -84.05 [-84.325, -83.889] | 31/0/0 | faster |
| filter | `oawk` / `/usr/bin/awk` | 5.1226 | 23.6129 | -78.22 [-78.572, -78.086] | 31/0/0 | faster |
| paths | `ojq` / `/usr/bin/jq` | 3.0387 | 14.6594 | -79.20 [-79.517, -78.469] | 31/0/0 | faster |
| names | `ojq` / `/usr/bin/jq` | 3.0513 | 14.8705 | -79.49 [-79.697, -78.896] | 31/0/0 | faster |
| accepted | `ojq` / `/usr/bin/jq` | 3.0608 | 15.7581 | -80.55 [-81.001, -80.345] | 31/0/0 | faster |
