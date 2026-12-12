# Unsigned build cost against 15cafea7

The revised checker built all 34 original jobs and all four signed jobs
faster in this run. Every paired 95% interval ended below zero. All 38
ELF images matched the [signed-cost study](../signed-cost/) byte for byte.
The [full results](results.md) include both targets and both pair orders.

## Three previously slow x64 builds

| Input | Baseline ms | Revised ms | Paired change % [95%] | Paired change µs [95%] |
|---|---:|---:|---:|---:|
| `deep_chain-forward` | 4.055 | 3.909 | −3.68 [−3.96, −3.42] | −146.4 [−165.8, −134.1] |
| `deep_chain` | 3.723 | 3.515 | −5.65 [−5.85, −5.34] | −207.4 [−217.8, −197.3] |
| `fanout-forward` | 4.662 | 4.385 | −5.72 [−5.97, −5.51] | −269.2 [−280.3, −257.2] |

The [seed comparisons](../signed-cost/steps.md) showed slowdowns at the
signed integer and result obligation steps on these three programs. None
uses signed syntax. They contain many `u64` annotations, calls and decimal
operands. The patch reduces checking work shared by both integer types.

- The checker reads the type token once to dispatch on the first byte and
  checks the exact suffix length and digits for each unsigned width.
  Parameter bindings keep their default bounds unless the signature
  supplies a narrower interval.
- Unrestricted scalar arguments can contribute their type digit directly.
  The full signature comparison still runs. An indexed `i64` has no product
  fields to infer or push. Argument range errors compute the source offset
  only on failure.
- Decimal expressions consult the expected type before taking the ordinary
  unsigned path. A bare left operand still defers its type until the right
  operand or expression boundary. Decimal accumulation checks the final
  digit against the limit only when the prefix reaches MAX / 10.

The checker source grew by 1,408 bytes. The staged Linux compilers grew by
416 bytes on x64 and 444 bytes on ARM64. The lexer, dependency traversal,
emitter primitives and checked-in seeds are unchanged.

## Controls and limits

The original jobs improved by 1.40% to 7.78%, with 6,465 wins and 369
losses. The pinned Oil input improved by 2.93% for x64 and 3.22% for
ARM64. The two signed programs improved by 4.05% to 6.75%, with 774 wins
and 30 losses. Neither set had ties. All order splits favored the candidate,
though the magnitude varied. For example, ARM64 `ofmt` improved by 5.01%
with the baseline first and 1.52% with the candidate first.

The [runner](run.py) pins the x64 parent and its children to logical
CPU 7. It reads the Linux seed at `15cafea7` and candidate source blob
`6d73db0e6233b3da11ece4a16357ca183b5b182c` from local Git objects.
The baseline builds the candidate. Both staged compilers reproduce both
stages exactly. The inputs, argument order and reference images come
from the pinned signed-cost corpus, including the original Oil and seven
tool bundles from `1e0e261`. Preflight checks ELF layout, compares the
Oil images to the pinned seeds and smoke-tests the other images on x64 or
QEMU AArch64 11.1.4. Every subsequent build must match the reference.

The [raw report](raw.json) includes two warmup pairs and 201 measured
pairs for every job. Seed 73550 shuffles the 38 jobs each round and the
order within each adjacent pair. The [timer](../../language/run.py)
covers a fresh Linux x64 process running
`build FILES... -o image --target TARGET` in an empty environment through
exit. Image reads, validation, emulation and cleanup are outside the
timer. The ARM64 rows measure cross-compilation. All samples were kept.

The [checker](check.py) uses separate build medians, the median of
`100 × (after − before) / before` and the median paired time difference.
Sign-test limits use ranks 87 and 115 of 201. They assume independent
rounds with a common median and apply per job without adjustment for
multiple comparisons. The shared AMD Ryzen AI Max+ 395 machine used
Btrfs, warm caches and the powersave governor. CPU 7 shares a core with
23. One-minute load rose from 2.83 to 6.06. CPU frequency and competing
work were uncontrolled.

Short exploratory runs on a subset of this corpus informed patch
selection. The table uses fresh pairs. Results cover the whole binaries,
including code layout. They cannot isolate individual edits, establish
program runtime, or determine the remaining gap to `1462112` by combining
percentages from separate runs. Merging other compiler changes or
refreshing seeds warrants a new comparison.

## Reproduce offline

From the repository root with Python 3.11+ and the local Git history
required by signed-cost, regenerate the table and check the measurements.

```sh
b=bench/agent/unsigned-cost
python3 -B -m unittest bench.agent.unsigned-cost.test_cost
python3 -B -m bench.agent.unsigned-cost.check
python3 -B -m bench.agent.unsigned-cost.check --markdown | diff -u "$b/results.md" -
```

Replay and collection require Linux x64, an executable temporary directory
and `qemu-aarch64` on PATH or via `QEMU_AARCH64`. Replay also compares
[154 numeric and call cases](edges.py) per host against the baseline,
including complete `check --json --detail` responses for 21 accepted
programs and 133 rejections. Collection requires CPU 7 and GNU stat.

```sh
python3 -B -m bench.agent.unsigned-cost.check --replay --markdown | diff -u "$b/results.md" -
d=$(mktemp -d)
python3 -B -m bench.agent.unsigned-cost.run "$d/raw.json"
python3 -B -m bench.agent.unsigned-cost.check --markdown "$d/raw.json"
```

The staged compilers also passed the signed-native, narrow, ranges,
call-diagnostics, constants, generics, generic records, records, callbacks,
options, field and match guards, record updates, borrows, strict borrows,
must-use, cycle trace, lexer, optimization, code generation and capacity
suites on Linux x64 and ARM64. To repeat the main numeric and call checks
on this source revision, build both stages into a fresh directory.

```sh
d=$(mktemp -d)
for target in linux-x64 linux-arm64; do
  bootstrap/seeds/oil-linux-x64 build bootstrap/oil.oil -o "$d/oil-$target" --target "$target"
done
for group in signed-native narrow call-diagnostics const; do
  python3 -IB "bootstrap/tests/$group/verify.py" "$d"
done
```
