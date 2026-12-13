# Crossing route migration

[APP-5](../../../../docs/oil-0.3.json) upgrades the real [OTRP codec](../events/),
[simulation](../core/), [server](../server/) and [Crude editor](../editor/) together.
The checkout keeps its v1 clients and fixture. The [policy](policy.json) authorizes
one public API change. Review the [source and lock diff](speed-limit.diff) before
running it. The [recorded run](report-linux-x64.json) identifies the tested files,
programs, targets and results.

## Build offline

Run from an Oil checkout containing APP-3 and APP-4 on Linux x64 or ARM64.
Use Bash, Python 3.8+, Git, GNU patch, tar, sha256sum, an executable temporary
directory and a local [Crude](https://github.com/nearbycoder/crude) Git checkout.
The build reads Crude commit `860a1c642f2572e2612486e943a921f7d059d0f7`
with lazy fetching disabled and checks its Oil v0.2.0 pin. It verifies the
checkout's [compiler hashes](../../../SHA256SUMS). Use trusted sources and
a private output directory on a filesystem with rename, hard links, locking
and directory sync. Validation runs project tests.

```bash
set -eu
export CRUDE_ROOT=/path/to/crude
t=bootstrap/examples/transit
m=$t/migration
work=$(mktemp -d)
out=$work/upgraded
python3 -IB "$m/migrate.py" "$out"
"$out/transit" record "$work/new.bin"
"$out/transit" replay "$t/events/v1.bin" > "$work/original.txt"
"$out/transit" replay "$work/new.bin" > "$work/replayed.txt"
cmp "$work/original.txt" "$work/replayed.txt"
sha256sum "$work/replayed.txt"
```

The new recording differs from the frozen 10,000 edits only in its header
version. Both produce 9,977 lines with SHA-256
`74c258a618dbafbda442b25612db3e107529a44a20d117eeb7379a89539c0b5b`.

- Open **`app/index.html`** directly. It includes the runtime Wasm bytes.
  For Pages, copy it with **`app/crude-LICENSE.txt`** and **`app/hd-LICENSE.txt`**.
  No server or registry is needed to play.
- Run **`app/crossing`** on a local X11 display using the
  [window instructions](../editor/README.md#build-offline). Select a route.
  Press **L** or choose **Speed** and type 0 to close it, or 1–16 to reopen
  it at that speed. Backspace to **Auto** removes the limit. Enter or Apply
  replaces the route and resets its trip and dwell. Escape cancels the draft.
  Press **D** to change dwell. Period advances one tick.
- Run **`server`** from a separate data directory. See the
  [loopback protocol](../server/README.md#protocol). Start with a copy of
  a valid v1 or v2 file named `transit.bin`, or let the service create an
  empty v2 file. Keep the originals for downgrade. Opening a v1 file and
  retrying an identical ID preserve its bytes. The first successful new
  batch writes a complete v2 file. A failed batch preserves both header words.
  The GUI is a local live editor. It starts in memory and does not connect
  to the service or import a saved file.

## Contract

Records retain their [16-byte layout](../events/README.md#wire-format).
The version is the little-endian u16 at header offset 4. The u16 at record
offset 14 must be zero for every v1 edit and every v2 stop or dwell edit.
Only a v2 kind-2 route can carry a limit.

| Route word | `TransitRoute.speed_limit` | Movement per tick |
| --- | --- | --- |
| 0 | `none` | Legacy 16 |
| 1 | `some(0)` | Closed at the departure stop |
| 2–17 | `some(word - 1)` | 1–16 units of a 256-unit leg |
| 18–65,535 | Rejected with reason 11 | Unchanged |

The live command `transit_connect(route, a, b, limit)` checks the original
u64 before adding one. It returns `err(RouteError.InvalidSpeed(value))`
above 16. Other rejections carry `RouteError.Rejected(reason)`. No failed
edit consumes an ID. In the CLI, the diagnostic number is the failing
slot times 256 plus the reason. The service returns the reason directly.
Edits submitted to the service use raw v2 records including their IDs.

The optional field takes two words. The nine-word route groups the two stop
IDs as `endpoints: [u64; 2]` to use the portable wide array-record layout.
The saved route state retains the original seven dense bytes. Cell 1,500,020
holds eight wire codes, one byte per slot. When any code is nonzero, append
all eight bytes in slot order to the [v1 hash input](../core/README.md#canonical-state).
This distinguishes a stored 16 from Auto. Clearing the last limit restores
the legacy hash rule. The live editor uses cells 211–213 for speed mode,
absence and invalid text. Its route JSON adds a seventh item, null or 0–16.

## Transaction, interruption and rollback

[Oil.pack](Oil.pack) and [Oil.lock](Oil.lock) describe the **materialized**
v1 project in `$out/project`. [migrate.py](migrate.py) copies the checked-in
sources, pinned Crude painter and semantics, [live command](route.oil) and
[unchanged tests](tests.oil). The project entry point is the actual CLI.
It includes the service storage and the Oil controller, view and snapshot
used by both editor hosts. Platform entry points and unrelated runtime
dependencies stay outside this single-main project. The build records the
ordered sources and hashes for each client in `app/build.json`.

The driver indexes a private proposal and maps each changed declaration to
its original ID and byte span. [otransaction](../../../tools/otransaction/)
checks one request, both locked suites, effects, inverse, locks and host
images. The complete reply is `transaction.json`. Its SHA-256 covers the
saved bytes including the final LF. [oinvalidate](../../../tools/oinvalidate/)
writes the declaration impact comparison to `invalidation.json`.
Publication revalidates the request, checks the reviewed diff and uses the
[omigrate journal](../../../tools/omigrate/README.md#locking-and-recovery)
with the lock last. Keep this workspace and compiler together. Exclude other
writers and readers during updates.

```bash
# After an interrupted apply or rollback, undo the pending publication first.
bootstrap/tools/omigrate/omigrate recover "$out/project"
python3 -IB "$m/migrate.py" --rollback "$out"
cmp "$m/Oil.lock" "$out/project/Oil.lock"
python3 -IB "$m/migrate.py" --apply "$out"
```

Recovery returns to the beginning of the interrupted command. Inspect
`project/Oil.lock` before choosing a direction. Run `--rollback` only from
v2 and `--apply` only from v1. These commands change the locked source tree.
The built images and external service data keep their versions. To deploy
v1 again use the original clients and the saved v1 data. Keep v2 data with
v2 readers.

## Reproduce the evidence

Use the same environment plus Node, Chromium and Xvfb. Set `CHROME` for
a browser outside PATH or `XSERVER=Xwayland` on a Wayland desktop. For the
full run set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 and `WINE` to
the appropriate local executables. Omitting `--require-all` allows unavailable
emulators to be reported as build-only. Use a new directory for each run.

```bash
proof=$work/proof
python3 -IB "$m/verify.py" "$proof" --require-all
cmp "$out/transaction.json" "$proof/transaction.json"
cmp "$out/app/build.json" "$proof/app/build.json"
"$proof/transit" replay "$proof/cases/session.bin" > "$work/actual.txt"
cmp "$proof/cases/session.txt" "$work/actual.txt"
```

The [verifier](verify.py) interrupts apply with SIGKILL after two source
replacements, checks idempotent recovery, applies the proposal, validates
and publishes its inverse and reapplies the same transaction. It compares
every project path, mode and byte and regenerates the frozen v1 file after
rollback. [obuild](../../../tools/obuild/) uses one private cache across the
change, repeat and rollback. Clean and cached images and maps must agree.

[traces.py](traces.py) writes valid and invalid files and exact expected
traces in `cases/`. It computes arrival times independently for all speeds,
including legs that take a fractional number of steps before rounding up.
The [observer](observe.oil) checks a failed load between two valid steps,
the typed errors for 17 and the largest u64, and all 128 live cells after
each rejection. Both Wasm modes run in Node. The CLI reopens each valid file
twice. Invalid loads exit 2 with no hashes. Speed 17 at slot 16 reports
`invalid transit file 4107`.

[clients.py](clients.py) interrupts a v1 upgrade with one byte missing from
the temporary file, cancels an incomplete request, retries acknowledged IDs
after restart, checks a 13-byte trailing fragment and reconnects a slow
subscriber. The service's synchronous save has no mid-call cancellation
API. These checks cover process failures on a functioning filesystem.

The [recorded actions](session.json) use the same setup and accepted edits
as `cases/session.bin`. Each fresh browser and X11 process replays the
actions from startup. Both scales must match software RGB, state and Crude
accessibility trees at every checkpoint over two launches. See `editor.json`
for the full evidence and `report.json` for hashes and execution modes.

| Completed tick | Edit on route 1 | Last ID | Progress | Post-step hash |
| --- | --- | --- | --- | --- |
| 6 | Setup, Auto | 14 | 112 | 13209118330397864343 |
| 7 | Close | 15 | 0 | 1025722705946417146 |
| 7 | Reject 17 before the next step | 15 | 0 | 1025722705946417146 |
| 8 | Speed 5 | 16 | 5 | 4352715979593577556 |
| 9 | Explicit 16 | 17 | 16 | 15565804102282232330 |
| 10 | Clear to Auto | 18 | 16 | 1373394179209910267 |

The recorded run used Oil `30b8e76928e721397e0a2051e360228cbec38d50`
with APP-3 `26d7c00156f14748f57467b76c34957f7c2e7c8b` and this directory.
Linux x64 ran natively. ARM64 Linux ran under QEMU, ARM64 Mach-O through
the Linux syscall adapter under QEMU, and Windows x64 PE under Wine.
Linux and Darwin use `check --json --all --must-use --strict-borrows`
and `build --must-use --strict-borrows`. PE uses `check --json` and
`build`. Wasm uses `--locations` with and without `--runtime`.
Toolchain revisions can change transaction and image hashes.
