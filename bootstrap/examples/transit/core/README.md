# Headless transit replay

The [live simulation](sim.oil) and [replay loop](replay.oil) use the
[OTRP v1 codec](../events/README.md). The CLI and both Wasm modes run
the same Oil logic. Python and Node are only used for verification.

## Record and replay

From the repository root on Linux x64, use Bash and the
[verified v0.2.0 seed](../../../../docs/releases/v0.2.0.md). On Linux
ARM64 or Apple silicon, select the matching seed.

```bash
set -eu
out=$(mktemp -d)
oil=bootstrap/seeds/oil-linux-x64
t=bootstrap/examples/transit
sources=("$t"/events/{events,fixture}.oil "$t"/core/{sim,replay,cli}.oil)
"$oil" check --json --all --must-use --strict-borrows "${sources[@]}"
"$oil" build --must-use --strict-borrows "${sources[@]}" -o "$out/transit"
"$out/transit" record "$out/run.bin"
cmp "$out/run.bin" "$t/events/v1.bin"
"$out/transit" replay "$out/run.bin" > "$out/first.txt"
"$out/transit" replay "$out/run.bin" > "$out/second.txt"
cmp "$out/first.txt" "$out/second.txt"
sha256sum "$out/first.txt"
```

On macOS, use `shasum -a 256` for the last command. For Windows x64,
give the [PE compiler](../../../targets/windows/README.md) the same
sources in order with `check --json` and `build`. Omit the strict flags.

* `record NEW [SEED COUNT]` creates an exclusive data file. Defaults
  are seed 42 and 10,000 events. Supply both optional decimal arguments
  together, using up to ten digits each. Seeds range from 1 to 2,147,483,646 and counts from
  0 to 65,535. A failed write can leave a partial file.
* `replay FILE` opens the file afresh, validates the entire input, then
  prints one unsigned decimal hash and LF per tick. Tick 0 is the first
  line. An empty file is invalid. A valid header with zero events
  produces no output.
* Errors exit 2. Invalid inputs produce no hashes. For a reported
  `invalid transit file N`, divide N by 256 to get the failing slot
  (0 for the header). The remainder is the [codec reason](../events/README.md).
  A file over 1,048,576 bytes fails at the native file reader.

The default run has 9,977 lines. The final hash is `6263852880224473851`.
The SHA-256 of the complete transcript is
`74c258a618dbafbda442b25612db3e107529a44a20d117eeb7379a89539c0b5b`.

## Use the simulation from Oil

Compile `events/events.oil` then `core/sim.oil`. These calls require
`native`. Reserve workspace cells 1,500,000 through 1,500,127 for one
simulation. Live edits need no input buffer.

1. Call `transit_reset()`. Read the next tick with `transit_tick()` and
   the last applied ID with `transit_applied()`. Both start at zero.
2. Submit each `TransitEvent` with `transit_apply(event)`. The ID must
   be next in sequence and the tick must equal the current tick. Success
   returns `ok(id)`. A rejected edit returns `err(reason)` without changing
   the simulation. Use v1 IDs and ticks within the codec limits.
3. Call `transit_step()` once per tick, including ticks without edits.
   It advances each active route in ascending ID order, returns the
   post-step hash as a u64 and advances the clock. The client schedules
   20 steps per second for real-time play.
4. Read `transit_stop(id)` and `transit_route(id)` for drawing. Field
   names and order appear below. Missing or out-of-range IDs have a
   false presence flag and zero fields. With `reverse` false the shuttle
   travels from A to B. Progress is measured in 256ths of the leg.

For a saved run, add `core/replay.oil` and place the candidate file at
packed byte 0. Reserve cells 1,500,128 through 1,631,199 for the committed
copy. `transit_load(size)` validates the whole candidate before resetting
the simulation. An error preserves the world, cursor and previous copy.
On `ok(ticks)`, call `transit_next()` exactly that many times. Each call
applies the edits for one tick and steps once. Keep live edits and manual
steps separate from playback. `transit_next_checked()` returns `ok(hash)`
or `err(18)` at end of playback. The simple wrapper returns zero on error,
so use the tick count to detect completion.

## Canonical state

Start a fresh FNV-1a 64-bit hash each tick. Begin at 14695981039346656037.
For each of these 112 bytes, XOR the byte into the hash, multiply by
1099511628211 and keep the low 64 bits.

| Bytes | Contents in order |
| --- | --- |
| 0–7 | Just-stepped tick and last applied ID, each little-endian u32 |
| 8–55 | Stops 0–15, one byte each for `placed`, `x`, `y` |
| 56–111 | Routes 0–7, one byte each for `active`, `a`, `b`, `reverse`, `progress`, `wait`, `dwell` |

Booleans use 0 and 1. Absent slots are all zero. The seed selects edits
during generation. Hashing excludes the seed, header, validation masks,
workspace padding and any client drawing state.

## Wasm and verification

Pass `events/events.oil`, `core/sim.oil`, `core/replay.oil` and
`core/wasm.oil` in that order to the [Wasm generator](../../../targets/wasm/README.md)
with or without `--runtime`. The replay module has no imports. Its host
writes at most 1,048,576 file bytes starting at workspace byte 0 (linear
memory byte 131,072), sets cell 1,500,127 to the length and calls `main()`.
Read all cells as little-endian u64. Cell 1,500,126 holds the status.
On success it is zero, cell 1,500,127 gives the tick count and cells
starting at 1,631,200 hold that many hashes. On error the count is zero.
See the [Node example](check-wasm.mjs).

```sh
python3 -IB bootstrap/examples/transit/core/verify.py
```

The [oracle](oracle.py) computes progress and waiting time from absolute
departure times. The verifier compares every hash, reopens the same
recording twice, checks malformed files and exercises both a maximum
event count and a maximum tick. [Direct Oil tests](test.oil) check state
after rejected edits and continue playback after failed loads.

On Linux the suite requires Node. It cross-builds other native targets
and reports which programs ran. Set `QEMU_AARCH64` (or `QEMU_X86_64` on
ARM64) and `WINE` to use emulators outside PATH. The Linux ARM64 harness
runs Mach-O entry code with adapted system calls. Use the same verifier
on Apple silicon for native macOS CLI and API tests.
