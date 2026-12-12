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
  and remain disjoint from one another. Loan pairs use three cells per
  function. The first nonempty pair summary triggers ordering before
  publication so the [loan tables](../borrow-conflicts/) can reuse the
  graph storage.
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

## Exact slice spans

All five layouts reserve these cells during compilation. The two tables
can be live together and must stay clear of the boolean exclusions below
them and the local descriptors above them.

| Cells, inclusive | Contents |
| --- | --- |
| 1718794 | Current slice span, zero for an unknown or empty view |
| 1718795 | Number of active exact loans |
| 1718796 | Most recent decoded literal length in strict mode |
| 1719744–1719807 | Slice span or decoded byte length plus one, by descriptor type |
| 1719808–1719871 | Stack of live loan spans |

Every slice or bytes binding clears its descriptor's entry. For bytes,
zero means unknown and one means a known empty value. A literal can
initialize a local before a loan begins. After a successful bind,
the checker can push at most one loan for that local. The 64-slot local
limit therefore bounds both tables. A block saves the loan count in frame
word 13 alongside the local count in word 1. It restores both on exit,
so sibling arms can reuse the same storage. Each function header starts
the loan count at zero, including after a forward-call restart.

The strict `argument origins` region has 512 rows of 16 cells. Calls to
user functions with published pairs store origins. Builtins use the same
rows for operands, and branches save the prior arm's span in word zero.
These uses occupy distinct parser continuations. Nested expressions
advance to a new row. A request for ordering abandons the active frames
before graph traversal can overwrite those rows. The next body starts
at the root again.

The [ocheck reset](../../tools/ocheck/checker.oil) stops just before
1718794 and 1719744. The stream and listener run in ordinary mode.
Even a [reused body](../../tools/ocheck/reuse.oil) runs the header.
Fresh bodies clear each slice or bytes slot on binding. Only strict
checking records exact spans and byte lengths. With zero live loans
the loan stack is unused. The checker flags direct attempts to enable strict
mode in these adapters for review.

## Evidence and limits

[verify.py](verify.py) changes actual source copies, including one-byte
overruns and a legal move to adjacent storage. On Linux x64 or ARM64 it
builds a fresh stage with the host seed and links probes with the real
ocheck and Mac selectors. [linux.oil](linux.oil) checks exact fit and one
byte over for both decoder capacities. It also measures both Linux runtime
prefixes against the 32 KiB pre-import reservation. The host can generate
either instruction set. No emulator or native Mac execution is required.
Other hosts skip the emitter probes.

The Linux probe fills both span tables and their neighbors with a marker,
then checks all 64 bindings in ordinary and strict mode. The Linux and
Darwin ARM64 drivers check the 65th binding, the 512-frame nesting limit,
sibling scopes and nested calls. An escaped two-byte literal exercises
both decoders with a loan in the second or third destination cell.

This is a consistency test for reviewed expressions. Equivalent refactors
may require updating anchors. New accesses, computed offsets and paths
outside those expressions need manual review. Lifetimes and bounds such
as eight leading argument IDs, one token per source byte and one copy per
imported token are modeled assumptions. Reset checks cover selected spans
and instruction prefixes, without proving complete initialization or
machine-code behavior. The 32 KiB pre-import reservation is measured for
Linux and ARM64 Mac only. Independent Windows, Wasm and reference compilers,
private mappings and application workspaces are outside this check.
