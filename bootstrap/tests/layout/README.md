# Native compiler workspace checks

Run from the repository root with Python 3. The checker only reads source.
The test runner makes its builds and source mutations in temporary directories.

```sh
python3 -IB bootstrap/tests/layout/check.py --list
bootstrap/tests/layout/verify.sh -v
```

Each listed interval is `[first byte, first byte past the end)` in the same
33,554,432-byte workspace. One cell occupies eight bytes. Two intervals
may touch. They may share bytes only if their modeled lifetimes are disjoint.
The checker exits nonzero for missing source anchors, inconsistent bounds,
out-of-workspace regions and unexpected simultaneous overlaps.

Both Darwin drivers restrict each code write to the first 1 MiB of
the packed image. [Source preparation](../../targets/macos/prepare.oil)
specializes all four Linux output guards before either driver is built.
The [probe](darwin.oil) checks exact fit and one byte over for single
bytes, halfwords, words and instruction templates. A 40,000-loop input
must stop during emission, before literal relocation. The ARM64 driver
also checks the combined size of code and constants at relocation.

## What the regions cover

- [layout.py](layout.py) reads selected allocation expressions, guards,
  strides and consumer addresses from [oil.oil](../../oil.oil). It also
  checks the largest literal hex template and builtin name storage. The
  source allocation includes the extra byte read to detect overflow.
  Statement map rows occupy the remaining token slots after EOF.
- Loading imports, ordering functions and emitting templates share 70,000
  cells. During ordering, chain bits, pending and callback receiver initials,
  callback masks, callback bits and five 513-cell stacks coexist. The Linux
  image holds temporary import tokens after the runtime prefix and is reused
  for map output after writing.
- The native drivers use all 70,000 cells for ordinary template decoding.
  With `--strict-borrows`, the decoder uses the first 12,000 cells. The
  `strict` ranges in the listing must fit within the ordinary decoder area
  and remain disjoint from one another. Argument origins use 16 cells per
  parser frame and loan pairs use three cells per function. The first
  nonempty pair summary triggers ordering before publication so the
  [loan tables](../borrow-conflicts/) can reuse the graph storage.
  For models the compiler retires those summaries before ordering the
  generated driver. Only scalar model hooks cross that boundary.
- [check.py](check.py) checks both Mac literal tables and pools, packed
  code, flat output, page padding, export and signature sizes, SHA scratch
  and UUID storage. ARM64 map builds save source and tokens across signing
  in two pieces on either side of live code. Intel copies code before its
  larger flat output can overwrite the packed copy.
- The single-file adapters omit the import loader. The ocheck model includes
  the 65,536-byte request, preserved retry state, cached text, tokens and
  rows, saved header, response buffer, zero source and reset spans. It also reserves
  olsp's peer and progress cells. The listener reuses image storage outside
  emission. Its entire reply must fit after the cycle coordinates, including
  space for the EOF checkpoint. The oarray model checks discovery edits,
  template and output bounds, and reuse of the token table on recheck.

## Evidence and limits

[verify.py](verify.py) changes actual source copies, including one-byte
overruns and a legal move to adjacent storage. On Linux x64 or ARM64 it
builds a fresh stage with the host seed and links probes with the real
ocheck and Mac selectors. [linux.oil](linux.oil) checks exact fit and one
byte over for both decoder capacities. It also measures both Linux runtime
prefixes against the 32 KiB pre-import reservation. The host can generate
either instruction set. No emulator or native Mac execution is required.
Other hosts skip the emitter probes.

This is a consistency test for reviewed expressions. Equivalent refactors
may require updating anchors. New accesses, computed offsets and paths
outside those expressions need manual review. Lifetimes and bounds such
as eight leading argument IDs, one token per source byte and one copy per
imported token are modeled assumptions. Reset checks cover selected spans
and instruction prefixes, without proving complete initialization or
machine-code behavior. The 32 KiB pre-import reservation is measured for
Linux and ARM64 Mac only. Independent Windows, Wasm and reference compilers,
private mappings and application workspaces are outside this check.
