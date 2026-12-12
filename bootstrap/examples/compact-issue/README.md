# Locate a field error in a compact import

[main.oil](original/main.oil) calls `label_weight` in
[parcels.oil](original/parcels.oil). A scale has a `grams` field, but a
parcel stores its weight in `mass`. The compiler rejects `parcel.grams`.
The same spelling occurs in the scale declaration, a valid field access
and a comment. Searching for the first `grams` would point to valid code.

## Run the example

From the repository root on Linux x64 or ARM64, use Bash, Python 3 and
an executable temporary filesystem.

```bash
set -euo pipefail
example=bootstrap/examples/compact-issue
tmp=$(mktemp -d)
"$example/verify.sh" "$tmp/run" | tee "$tmp/result.json"
cmp "$example/expected.json" "$tmp/result.json"
```

The argument must name a **new directory** outside `original/`. Omit it
for a disposable run. Neither invocation edits the example. The verifier
builds [ofmt](../../tools/ofmt/) and [ounmap](../../tools/ounmap/) with
the native seed. Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to
an absolute user-mode emulator path to repeat the builds and checks with
the other seed. Both runs must agree byte for byte on compact files, maps
and reports.

Both compiler checks must **fail** with status 2. A successful verifier
exits 0 and prints the [observed evidence](expected.json) for the error
and the two refusal cases. It never builds or runs the broken program.

## Follow the diagnostic

In the retained run, inspect `$tmp/run/linux-x64` or `$tmp/run/linux-arm64`.
[localize.py](localize.py) uses a separate tree for each target.

1. Copy the two files to `original/` and record their SHA-256 digests
   in `reports/pins.json`. Feed each file's bytes to `ofmt --compact`
   and `ofmt --compact --json`. Save the outputs in `compact/` and `maps/`
   with the map's wire format intact.
2. Run `oil check --json main.oil` inside `compact/`. In
   `reports/compact.json`, the diagnostic's `file` selects `parcels.oil`.
   Use its file-relative `byte` of 141. The combined offset of 224 includes
   the 82-byte compact main module and a one-byte LF separator.
3. Call `ounmap` with the saved digest, the corresponding three files and
   byte 141. In `reports/mapped.json`, ordinal 45 covers compact bytes
   `[141,146)` and original bytes `[211,216)`. Both spans spell `grams`.
4. Keep the diagnostic's file, code and message. Replace the location with
   original byte **211**, line **10**, byte column **12**. Recompute
   `combinedByte` as `141 + 1 + 211 = 353` using the original main module's
   length. Check every field against a fresh compiler run in `original/`,
   saved in `reports/original.json`.

To replay the lookup in the native target's directory, run

```bash
pin=$(python3 -c 'import json; print(json.load(open("reports/pins.json"))["parcels.oil"])')
./ounmap --expect-input "$pin" original/parcels.oil compact/parcels.oil maps/parcels.oil.json 141
```

## When to withhold a location

- **Stale source.** In a separate `changed.oil`, replace the comment line
  including its LF with the same number of spaces. The verifier regenerates
  and compares both formatter outputs. They are identical even though the
  field moved up one line. The saved digest makes `ounmap` exit 2 with
  `input_digest` and no results in `reports/stale.json`.
- **Separator gap.** A separate query targets byte 6, the space between
  `record` and `Scale`. In `reports/gap.json`, the files validated but
  `mapped` is false for that byte. The tool exits 1 and supplies no original
  coordinates. Never substitute a neighboring token.

This example uses a fixed two-module import order and fresh compiler
reports from the saved snapshots. For another project, retain the file
order and pins for that run and regenerate the reports after source edits.
