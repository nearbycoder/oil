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

**One known overlap remains in the ARM64 Mac compiler.** By default the
checker prints a warning. Run `python3 -IB bootstrap/tests/layout/check.py --strict`
to fail on it too. The normal image fits the combined 1 MiB limit in
[resolve_literals](../../targets/macos/literals.oil). The shared emitter
can write up to 16 MiB **before** that check. At byte 1,600,000 relative
to the packed image it reaches the live relocation sites at cell 2,200,000.
The [probe](darwin.oil) observes the first site before and after generating
40,000 empty loops. On the current sources it changes before the compiler
rejects the 2,245,760-byte emission. This demonstrates an internal overwrite
on a rejected input. It does not establish corruption of a published image.
Intel Mac already specializes all four emission guards. When ARM64 acquires
early guards, update the model and replace the reproducer with an early
rejection check.

## What the regions cover

- [layout.py](layout.py) reads selected allocation expressions, guards,
  strides and consumer addresses from [oil.oil](../../oil.oil). It also
  checks the largest literal hex template and builtin name storage. The
  source allocation includes the extra byte read to detect overflow.
  Statement map rows occupy the remaining token slots after EOF.
- Loading imports, ordering functions and emitting templates share 70,000
  cells. During ordering, chain bits, pending initials, callback masks,
  callback bits and the 513-cell delimiter stack coexist. Each must fit
  inside that same scratch area. The Linux image holds temporary import
  tokens after the runtime prefix and is reused for map output after writing.
- [check.py](check.py) checks both Mac literal tables and pools, packed
  code, flat output, page padding, export and signature sizes, SHA scratch
  and UUID storage. ARM64 map builds save source and tokens across signing
  in two pieces on either side of live code. Intel copies code before its
  larger flat output can overwrite the packed copy.
- The single-file adapters omit the import loader. The ocheck model includes
  the 65,536-byte request, preserved retry state, cached text, tokens and
  rows, pristine snapshots, zero source and reset spans. It also reserves
  olsp's peer and transfer cells. The oarray model checks discovery edits,
  template and output bounds, and reuse of the token table on recheck.

## Evidence and limits

[verify.py](verify.py) changes actual source copies, including one-byte
overruns and a legal move to adjacent storage. On Linux x64 or ARM64 it
builds a fresh stage with the host seed and links probes with the real
ocheck and Mac selectors. [linux.oil](linux.oil) measures both Linux
runtime prefixes against ocheck's 32 KiB snapshot. The host can generate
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
