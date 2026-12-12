# Nested helper chains and remapping controls during a live workspace loan

In `offset.byte-14`, a three-level reverse-declared helper chain
(`relay -> middle -> store -> packed_set`) remaps its destination
parameter across positions and composes `wrap_add` offsets (`+2`, `+1`,
`+3`) while an overlapping decoy (`16`) sits in argument zero. Under
ordinary compilation the live view `[14, 18)` reads `OPQR` and then
`!PQR`. In `offset.byte-18`, the intermediate `base + 2` equals `14`
inside the loan while the final write lands on `18` outside it, so both
samples remain `OPQR`.

## Reproduce

Run from the repository root on Linux with Bash and Python 3. On ARM64,
set `QEMU_X86_64` for the second host.

```sh
suite=bootstrap/tests/helper-chains/verify.sh
"$suite" --verbose
"$suite" --emit offset.byte-14
QEMU_AARCH64=/path/to/qemu-aarch64 "$suite" --both
"$suite" /path/to/staged-compilers --both --exact
```

The [runner](verify.py) builds fresh Linux compilers from
[oil.oil](../../oil.oil) using the native seed unless a directory of
staged `oil-linux-x64` and `oil-linux-arm64` binaries is passed. Each
compiler checks, builds and executes its own target programs. `--exact`
fails if any strict build still accepts a mutation of a live loan.

To inspect the emitted `offset.byte-14` samples on Linux x64:

```sh
(
  set -eu
  out=$(mktemp -d)
  oil=bootstrap/seeds/oil-linux-x64
  bootstrap/tests/helper-chains/verify.sh --emit offset.byte-14 > "$out/test.oil"
  "$oil" check --json --must-use "$out/test.oil"
  "$oil" build "$out/test.oil" -o "$out/test"
  "$out/test" | od -An -tx1 -N8
)
```

Expect `4f 50 51 52 21 50 51 52` (`OPQR` then `!PQR`).

## Evidence per host

The [integrated verifier](../../../scripts/verify.sh) requires `--exact`.
At `08aa53d3` Linux x64, QEMU ARM64 and Apple silicon rejected all 34
mutations and three required conflicts. All 41 stable controls passed.
The [second store](../helper-stores/) in `multi.13` now triggers the
diagnostic at byte 824. The [immutable destination](../helper-alias/)
in `local-alias.14` triggers it at byte 749. The ordinary samples still
change from `OPQR` to `#PQR` and `!PQR`, respectively.

### Earlier measurements

At `ee4b705d`, the [copy checks](../helper-copies/) rejected both
overlapping copies and the [parameter checks](../pair-spans/) rejected
`pair.fresh`. Both hosts rejected 32 of 34 mutation probes and all
three required conflicts. The last two were `multi.13` and `local-alias.14`.

Native Linux x64 and emulated QEMU ARM64 agreed byte for byte on all 78
ordinary executions, strict diagnostics, and executable traces.

| Case family (2+ nested helpers) | Cases | Stable controls | Required aliases | `3225f800` gaps | `f6a59d38` protected | `f6a59d38` gaps |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Reverse-order 3-level byte, word and cell chains (`chain.*`) | 16 | 8 | 0 | 8 | 8 | 0 |
| Composed `wrap_add` offsets, fixed-outer and sentinel-wrap control (`offset.*`) | 15 | 8 | 0 | 7 | 7 | 0 |
| 3-level `slice_put` chains, narrowed slices and no-ops (`slice.*`, `noop.*`) | 15 | 11 | 0 | 4 | 4 | 0 |
| 16-arg remapping, argument sites, `private fn` and scope/narrowed loans (`wide.*`, `arguments.*`, `private.*`, `scope.*`) | 16 | 8 | 0 | 8 | 8 | 0 |
| Tracked alias preservation and callee/borrow-param chains (`tracked.*`, `pair.*`, `borrow.*`) | 7 | 2 | 3 | 2 | 1 | 1 |
| Multi-write, `packed_copy` and local-alias chains (`multi.*`, `copy.*`, `local-alias.*`) | 9 | 4 | 0 | 5 | 1 | 4 |
| **Total** | **78** | **41** | **3** | **34** | **29** | **5** |

## Oracle and regression rules

Every program initializes 48 distinct bytes, samples the live view
before and after the outer helper call, checks the call return value,
and emits all 48 final bytes. The [shared byte oracle](../loan-records/programs.py)
and [verifier](../loan-records/verify.py) check ordinary and strict
builds with and without `--must-use`:

* Every non-no-op case must write real changed bytes into the 48-byte
  frame; overlapping cases must change the sampled loan bytes.
* All 41 disjoint controls, ended loans, sentinel-wrap controls and
  no-ops (out-of-bounds index, empty slice, byte `256`, zero-length
  copy, read-only chain, empty loan) must pass `--strict-borrows` with
  identical traces.
* All 3 tracked alias cases (`tracked.mutable`, `pair.same`,
  `borrow.same`) must preserve their exact existing diagnostic messages
  and byte offsets at the outer helper call.
* Any other overlapping mutation may be accepted as a `gap` (without
  `--exact`) or rejected as `protected` with a borrow/loan/overlap/alias
  diagnostic at the marked outer call site.

## Limitations

* These programs cover straight-line, unconditional Linux helper chains
  on small workspace slices. They do not cover conditional branches,
  loops, callbacks, `defer`/`run`, recursion, or arena resets.
* The compiler can summarize up to two eligible fixed-width stores.
  Later stores, unknown operands and addresses forwarded through
  changing fold accumulators can still escape the check.
* Single-hop direct helper boundaries live in
  [helper-overlap](../helper-overlap/); broader indirect mutations live
  in [ownership-probes](../ownership-probes/).
