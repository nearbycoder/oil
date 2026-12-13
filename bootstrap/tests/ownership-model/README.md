# SAFE-1 ownership model: writes, dynamic lengths, forwarded aliases and resets

This directory implements **SAFE-1** from the [Oil 0.3 backlog](../../../docs/oil-0.3.json)
and [release ledger](../../../docs/oil-0.3.md). It replays all **277** legacy 0.2
strict-borrow cases (`ownership-probes`, `helper-chains`, `capture-edge`) as
an `--exact` regression floor and verifies **100** new executable Oil witnesses
and **7** minimal standalone repros against an independent Python byte-level
and region-directory operational model.

## Experimental 0.3 results

On Linux x64 and emulated ARM64, `--checked` rejects all 54 changed
witnesses and all seven standalone reproductions. All 46 stable controls
retain identical executable and map bytes. The same policy passes all 277
legacy cases including 133 controls. The release gate uses `--checked --exact`.

The compatibility flag `--strict-borrows` alone rejects 42 of the 54 changed
witnesses and six of seven reproductions. It still accepts 12 dynamic
cases and the variable-length copy reproduction. Checked mode rejects
unresolved tracked writes conservatively and implies both strict borrows
and mandatory result use. These finite probes exercise bounded summaries,
including the [audited region implementation](../region-loans/). An
untracked operation or changed implementation may lose its proof.

## Files

| Path | Role |
| --- | --- |
| [model.py](model.py) | Independent byte-level packed workspace, stdout capture, live-loan observer and `regions.oil` generation/slot/reset oracle (`WorkspaceModel`). |
| [programs.py](programs.py) | 100 executable Oil witnesses across four explicit families (`three.*`, `dynamic.*`, `alias.*`, `reset.*`) plus 20 deterministic generated traces (`gen.*`, seed `20260301`). |
| [verify.py](verify.py), [verify.sh](verify.sh) | Runner that checks `model.self_check()`, replays all 277 legacy 0.2 cases with `--exact`, compares every SAFE-1 witness and minimal repro across ordinary and `--strict-borrows` modes (with and without `--must-use`), and cross-checks Linux x64 and ARM64 agreement. |
| [repros/](repros/) | Seven minimal standalone `.oil` reproductions of real v0.2.0 `--strict-borrows` gaps for SAFE-2 / SAFE-3 / SAFE-4 compiler work. |

## Usage

Run from the repository root with Bash and Python 3:

```sh
suite=bootstrap/tests/ownership-model/verify.sh

# Build fresh compilers from bootstrap/oil.oil, replay all 277 legacy 0.2 cases
# with --exact, and verify all 100 SAFE-1 witnesses and 7 minimal repros:
"$suite"

# Require both Linux x64 and emulated Linux ARM64 (or QEMU_X86_64 on ARM64):
QEMU_AARCH64=/path/to/qemu-aarch64 "$suite" --both

# Run against staged compilers (e.g. bootstrap/seeds):
"$suite" bootstrap/seeds --both

# Exact mode: fail if any SAFE-1 witness or repro still accepts a live-loan mutation:
"$suite" bootstrap/seeds --checked --exact

# Inspect every case, print one standalone program, or emit JSON (oil.safe1.v1):
"$suite" bootstrap/seeds --skip-legacy --verbose
"$suite" --emit three.flat-set-14
"$suite" bootstrap/seeds --skip-legacy --json
```

## Coverage and baseline results on v0.2.0 (`7f8c078f`)

On both native Linux x64 (`oil-linux-x64`) and emulated Linux ARM64
(`oil-linux-arm64` via `QEMU_AARCH64`), both fresh compilers built from
`bootstrap/oil.oil` and `bootstrap/seeds` agreed identically on every
diagnostic, binary trace and repro:

* **277 legacy 0.2 cases (`--exact`)**: 87 `ownership-probes` + 78
  `helper-chains` + 112 `capture-edge` = **133** stable controls, **144**
  strict rejections, **0** gaps.
* **100 SAFE-1 differential witnesses**: **46** valid controls (all accepted
  with byte-identical ordinary/strict images and `.map` files), **2** tracked
  0.2 regression baselines (`three.pos1-hit`, `three.pos2-hit`), **0** newly
  protected, and **52** confirmed v0.2.0 gaps where `--strict-borrows` accepts
  a program that mutates a live loan at runtime:

| Family | Total | Tracked 0.2 | Stable controls | v0.2.0 gaps | What is covered |
| --- | ---: | ---: | ---: | ---: | --- |
| `three.*` | 25 | 2 | 12 | 11 | 3rd/4th stores (`packed_set`, `packed_put_word`, `put_cell`, `slice_put`, `packed_copy`), nested `pair` chains, composed `wrap_add` offsets, no-ops, ended loans, and 2nd helper-owned stdout capture. |
| `dynamic.*` | 18 | 0 | 6 | 12 | `stdin`-driven lengths and destinations in `packed_copy`, `packed_read`, `packed_remove`, `bytes_to_cells`, `capture_begin`/`capture_end` loops, branch lengths, and provably disjoint / range-guarded controls. |
| `alias.*` | 22 | 0 | 10 | 12 | Forwarded `subslice` (1- and 2-hop), branch-selected addresses/slices, record and generic-record carriers, enum payloads, fold-accumulated addresses, returned subslices, and deferred subslice handlers. |
| `reset.*` | 15 | 0 | 9 | 6 | `region_reset`, `region_finish`+`region_open` reuse, `region_put`, `region_copy` under live raw loans, plus 6 `regions.oil` lifecycle controls (stale keys after reset/transfer, borrow locks, slot reuse, dynamic range split and overlap error `err(16)`). |
| `gen.*` (seed `20260301`) | 20 | 0 | 9 | 11 | Deterministic differential traces across multi-write (3–5 stores), dynamic copy, branch+subslice alias, and region reset/refill schedules. |
| **Total** | **100** | **2** | **46** | **52** | All 100 ordinary traces match `WorkspaceModel` byte-for-byte. |

## Minimal compiler repros (`repros/`)

Each standalone repro prints the borrowed byte before and after the action
under ordinary mode (and currently also under `--strict-borrows` on v0.2.0):

| File | Extra source | Stdin | Ordinary / v0.2.0 strict stdout | Gap class |
| --- | --- | --- | --- | --- |
| [repros/third-store.oil](repros/third-store.oil) | — | — | `65` → `35` | Third store exceeds 0.2's two-slot helper summary |
| [repros/second-capture.oil](repros/second-capture.oil) | — | — | `65` → `35` | Second helper-owned stdout capture exceeds single-commit summary |
| [repros/dynamic-copy-length.oil](repros/dynamic-copy-length.oil) | — | `\x03` | `65` → `90` | Data-dependent `packed_copy` length from `stdin` |
| [repros/dynamic-capture-loop.oil](repros/dynamic-capture-loop.oil) | — | `\x02` | `65` → `33` | Data-dependent capture output loop count |
| [repros/forwarded-subslice.oil](repros/forwarded-subslice.oil) | — | — | `65` → `35` | `subslice` alias derived inside a forwarded helper |
| [repros/forwarded-branch-addr.oil](repros/forwarded-branch-addr.oil) | — | — | `65` → `35` | Branch-selected address alias forwarded across helpers |
| [repros/region-reset-helper.oil](repros/region-reset-helper.oil) | `bootstrap/lib/regions/regions.oil` | — | `65` → `0` | `region_reset` through a helper zeroes a live raw `packed_slice` loan |

## Verification rules and limits

* **No false rejections of valid controls.** Every `stable` control (including
  provably disjoint masked dynamic ranges, explicit range-guarded copies,
  disjoint region resets, `region_transfer`, scoped reuse after loan end, and
  all `regions.oil` lifecycle/split cases) must pass `--strict-borrows` with
  identical traces, binaries and `.map` files.
* **No silent no-op probes.** Every mutation probe is checked by `model.py` to
  both overlap the live loan range and visibly change at least one borrowed
  byte in ordinary mode (`before != after`).
* **Diagnostic matching for future fixes.** When SAFE-2/SAFE-3/SAFE-4 close a
  gap, `verify.py` accepts a borrow/loan/overlap/alias/region/reset/stale/unknown/dynamic/write
  diagnostic at any `@`-marked call or write site (and checks that JSON `check`
  and plain `build` agree, exit 2, and emit no binary or `.map`).
* **Known limits.** This baseline models Linux/Darwin native packed workspace
  operations, stdout captures and `regions.oil` on bounded 64-byte windows
  (plus 256-byte remove tables). It does not cover Windows PE, Wasm,
  unbounded heap/arena lifetimes, concurrency, or static typestate rejection
  of raw `u64` region keys without a checked region type (SAFE-3).
