# Slice views and live loans on Linux

The [strict borrow rules](../exclusive/) check both descriptor origins
and direct writes to known workspace spans. These examples separate
the two checks and show when a live view can still observe a change.

## Run

From the repository root on Linux x64 or ARM64, run

```sh
bootstrap/tests/loan-views/verify.sh
```

The [runner](verify.py) uses the native seed to build fresh compilers from
[oil.oil](../../oil.oil) in a temporary directory. To reuse staged compilers,
pass their directory as the sole argument. It should contain `oil-linux-x64`
or `oil-linux-arm64` for each host being tested.

Each compiler builds the passing examples for both Linux targets and runs
the binaries for its own architecture. Set `QEMU_AARCH64` on x64 or
`QEMU_X86_64` on ARM64 to run both compiler hosts and their programs.

```sh
QEMU_AARCH64=/path/to/qemu-aarch64 bootstrap/tests/loan-views/verify.sh
```

## Four independent writes

Each program borrows bytes `[0, 8)` and reads the first byte through
the same view before and after one write. In ordinary mode the executable
prints both values. With `--strict-borrows`, each write reports
`write overlaps borrowed slice` at the start of the call.

| Direct write | Before | After |
| --- | ---: | ---: |
| [`slice_put` through a second `packed_slice`](fail/overlap_slice_put.oil) | 10 | 20 |
| [`packed_set` at byte 0](fail/overlap_packed_set.oil) | 20 | 30 |
| [`packed_put_word` at byte 0](fail/overlap_packed_put_word.oil) | 30 | 40 |
| [`put_cell` at cell 0](fail/overlap_put_cell.oil) | 40 | 50 |

[The dynamic example](pass/documented_limits.oil) keeps the same loan
and selects the destination at runtime. Both ordinary and strict builds
run twice. With no arguments, all four writes start at byte 0 and the
view reads [10, 20, 30, 40 and 50](pass/documented_limits.out). With
an argument, they start at byte 8 (cell 1) and the view reads 10 five
times. The compiler has no single exact destination for these writes.
Finish the borrowing block before reusing storage if the bytes must stay
stable.

## Aliases and scope

[Views and scopes](pass/views_and_scopes.oil) exercises copies, subslices,
returned views and alternatives selected by a boolean. It checks nested
loans, reads through borrowed parameters, writes to distinct buffers,
writes in a loan initializer and writes after a block or call ends.
The runner compares [its output](pass/views_and_scopes.out) in both modes
and requires identical target images for each passing program across modes
and compiler hosts.

The [rejection list](fail/expected.tsv) pairs each diagnostic with a unique
source snippet. Its first byte gives the expected offset. The runner checks
the exact message and offset in JSON and in failed builds for both targets.
A rejected build must exit 2 and leave no executable.

* All 19 `strict-only` cases check, build and run in ordinary mode.
  The runner compares stdout with the adjacent `.out` file, or expects
  silence if there is none. Alongside the four writes above, the suite
  covers writes through aliases, disjoint siblings with a common origin,
  returned and selected views, and borrow and mutable arguments in either
  order. [Passing one slice to two ordinary parameters](fail/aliased_params.oil)
  prints [55 and 60](fail/aliased_params.out). Strict checking reports
  `arguments alias during a borrow` at the call.
* Two `both` cases fail identically with or without strict checking.
  They [write through a borrowed view](fail/write_through_borrow.oil) or
  [pass it to an ordinary slice parameter](fail/pass_borrow_to_plain_param.oil).
