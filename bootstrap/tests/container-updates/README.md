# Inline option updates on Linux

Run from the repository root with Python 3.11+, Bash and an executable
temporary directory. The [runner](verify.py) checks the Linux seeds against
the repository manifest. It cross-builds both targets. Use `--both` to require
both compiler hosts and both program executions.

```sh
bootstrap/tests/container-updates/verify.sh
QEMU_AARCH64=/usr/bin/qemu-aarch64 bootstrap/tests/container-updates/verify.sh --both
```

On ARM64 use `QEMU_X86_64` instead. The [compact suite](../compact/) supplies
the host setup, formatter builds, token checks and diagnostic translation.

## What reaches the executable

The [generator](cases.py) specializes the three slots in [Slots<K, V>](slots.oil.in)
for `option<u64>`, `option<bool>` and `option<bytes>`. Each record also carries
two scalar fields. Every ordered pair of `u64`, `bool`, `bytes` and `slice` sees
an override mask and its complement. Together they cover all 32 subsets of
the five fields. Each subset runs with all 64 pairs of presence patterns
for the base and donor. That gives 6,144 updates per input mode.

Python predicts each output line from the input values. It merges the named
fields, moves a present item to the next slot with wraparound, and preserves
the original page on error. Oil evaluates the labeled overrides in written
order and then evaluates the base, even for a complete replacement. The
trace includes those effects and all three rows after the moves. A missing
item prints `-`, distinct from `[0]`, `[F]` and `[]`. Slices are observed by length.

Each updated row gets five independent reads at 0, 1, 2, 3 and the maximum
u64. The indexed helper returns a typed result. A generic relay and a second
`try` propagate either failure before the `+` effect. Success carries a
six-word page after clearing and replacing slots. An error carries the
original page inside a seven-word enum. The result tag occupies the eighth
word. Across 30,720 reads this gives 9,216 moves, 9,216 empty slots and
12,288 invalid indexes.

The [program](main.oil) reads the same binary input from a pipe and an
exact-fit file. A missing file and a file one byte too large must return
status 2 and print only the error number. Each compiler checks the three
ordered sources with both strict flags together, individually and disabled.
The runner compares strict builds across hosts and compact layouts for
each target, and compares each host image with unflagged stdin compilation
of the LF-joined sources. Only the original strict host image needs execution.

## Rejections

The [12 negative cases](errors.py) cover a ninth record word, a seventeenth
parameter word, a sixty-fifth live slot, excess payload widths including an
enum tag, incompatible updates, a mismatched propagated error and escaping
loans. Two cases isolate the optional checks for mutation through a retained
alias and a result left unread after clearing an option.

The `@` marker identifies the expected token in the second file. Both
original and compact layouts must give the expected JSON coordinates,
plain error text and combined byte. Rejected builds exit 2 and leave no
image or map. Stream compilation has no flags, so only the two flag-specific
cases succeed there.

## Separate support probes

Run `bootstrap/tests/container-updates/verify.sh --both --probe` with the
same emulator settings to print current decisions for the [reduced
programs](probes.py). The runner appends an empty `main`. These observations
do not constrain future acceptance.

At `8c1557bd` the Linux x64 and emulated ARM64 seeds agreed on all nine.

| Reduced combination | Observed diagnostic |
| --- | --- |
| `option<T>` field or `option<option<bool>>` field | invalid option payload type |
| `Slot(some(0))` for `record Slot<T>(item: T);` | invalid type argument |
| `Box<u64>` as either result arm, or `option<u64>` as success | invalid result payload type |
| `Box<u64>` inside an enum | invalid variant payload type |
| A result or another record directly in a record field | expected integer, bool, option or type parameter field |

The probe's `Box<u64>` has only three words. Its result rejection therefore
occurs well below the payload capacity. The passing programs project a
nongeneric page before returning the result.
