# Transit replay v1

[APP-1](../../../../docs/oil-0.3.md) freezes the **input** to the transit
simulation. [v1.bin](v1.bin) contains 10,000 edits generated from seed 42.
The file is 160,016 bytes with SHA-256
`836aa908e87032d5a9645c4b5ed67cad2f978c74b0d4a12818ef6b95ea90c38a`.
Its 6,006 stop edits, 1,038 route edits and 2,956 timetable edits occupy
6,652 distinct ticks. Replay all 9,977 ticks from 0 through 9,976.

## Generate and check

Run from the repository root on Linux x64. For Linux ARM64 or Apple
silicon, select `oil-linux-arm64` or `oil-macos-arm64` in the same directory.

```bash
set -eu
oil=bootstrap/seeds/oil-linux-x64
p=bootstrap/examples/transit/events
out=$(mktemp -d)
src=("$p/events.oil" "$p/fixture.oil" "$p/main.oil")
"$oil" check --json --all --must-use --strict-borrows "${src[@]}"
"$oil" build --must-use --strict-borrows "${src[@]}" -o "$out/events"
"$out/events" generate 42 10000 > "$out/replay.bin"
cmp "$p/v1.bin" "$out/replay.bin"
"$out/events" check < "$out/replay.bin"
```

The [native command](main.oil) accepts `generate SEED COUNT` with one to
ten unsigned decimal digits per argument. It writes only binary bytes to
stdout. `check` reads one entire replay from stdin and prints `ok 10000`
for the fixture. Invalid data prints `err SLOT REASON` and exits 1.
Bad arguments exit 2. Reported transfer failures exit 3. The checker reads
at most 1,048,577 bytes, including a probe for trailing data.

## Wire format

All integers are unsigned and little-endian. There is no padding. A file
is one 16-byte header followed by exactly `count` 16-byte records.
The maximum size is 1,048,576 bytes. Unknown versions and incomplete or
extra records fail validation. A header with count zero is a complete replay.

| Header offset | Type | Value |
|---|---|---|
| 0 | 4 bytes | ASCII `OTRP` |
| 4 | u16 | Version 1 |
| 6 | u16 | Record width 16 |
| 8 | u32 | Seed 1 through 2,147,483,646 |
| 12 | u32 | Count 0 through 65,535 |

| Record offset | Type | Value |
|---|---|---|
| 0 | u32 | Event ID, beginning at 1 |
| 4 | u32 | Tick 0 through 65,535 |
| 8 | u8 | Kind |
| 9 | u8 | Stop or route ID |
| 10 | u16 | Argument A |
| 12 | u16 | Argument B |
| 14 | u16 | Reserved, always zero |

| Kind | Subject | A | B | Effect |
|---|---|---|---|---|
| 1 | Stop 0–15 | X 0–31 | Y 0–23 | Place or move the stop |
| 2 | Route 0–7 | Stop 0–15 | Stop 0–15 | Create or replace a shuttle route |
| 3 | Route 0–7 | Dwell 0–255 | Zero | Change the wait at future arrivals, in ticks |

The grid starts at the upper left. X increases to the right and Y down.
Stops may share a cell. A route needs two **distinct IDs** already placed.
A timetable needs an existing route. All stops and routes start absent.
An earlier record in the same tick can satisfy a reference. A later one
cannot. The reserved word must stay zero in v1. Giving a route a speed
limit requires a new version that interprets legacy routes as having
no limit and distinguishes an explicit zero.

## Ordering and ticks

Event IDs are scoped to one replay. Slot `i` is at byte **16 × i** and
must carry ID `i`. There are no gaps, duplicates or implicit sorting.
Ticks never decrease. Use the next contiguous ID when accepting a live edit.
For a retry of a known ID, compare the saved record with the request before
acknowledging it. A different payload for the same ID is a conflict.
Persistence and retry handling belong to the service.

The simulation clock runs at 20 integer steps per second. Start at tick 0,
apply all edits for the tick in increasing ID order, step each active route
in increasing route ID order, then hash the resulting state. Step through
empty ticks and stop after the last recorded tick. An empty replay has no
steps. Wall time, frame rate and input arrival order play no part in replay.

A route edit puts one shuttle at A heading for B with progress, wait and
dwell zero. Moving a stop preserves the route's progress. On each step,
decrement a positive wait by one. Otherwise advance 16 of 256 units toward
the destination. On arrival, reverse direction, reset progress to zero
and copy dwell to wait. A timetable edit leaves any current wait intact.
Drawing between the current endpoints is a client operation.

## Validation and embedding

Use [events.oil](events.oil) alone for live or saved edits. All workspace
access requires `native`. The replay begins at packed byte 0 and fits in
cells 0 through 131,071. No other cells are used by the codec or generator.

* `transit_validate(size)` returns `ok(count)` or `err(slot * 256 + reason)`.
  `transit_prefix(size)` checks the same complete file and returns the final
  `TransitPrefix(count, tick, stops, routes)` instead of just its count.
  The last two fields are presence masks with bit 0 for ID 0. Both readers
  leave their input unchanged. Stage incoming bytes separately from a live
  snapshot and validate before replacing it.
* Read slots 1 through count with `transit_event(id)`. After copying the
  validated file, `transit_event_at(base, id)` reads the same slot relative
  to the copy's header at byte `base` in 0 through 32,505,856. Both return
  `TransitEvent(id, tick, kind, subject, a, b, reserved)`. They return a
  zero ID for an out-of-workspace base or an index outside 1 through 65,535.
  They trust the caller to stay within the validated count.
* Pure `transit_accept(prefix, event)` checks full-width fields and returns
  the updated prefix or a reason from 9 through 17. Set the minimum tick
  to the current simulation tick for live edits. A live step can additionally
  require exact equality with that tick.
* `transit_begin(seed)` writes an empty header and returns `ok(16)`. Start
  with `transit_empty()` or obtain the prefix from an existing file.
  `transit_append(prefix, event)` requires the matching prefix and intact
  file. It checks the event and header before writing, updates the count
  last and returns the new prefix. On error the bytes stay unchanged.
  Keep the returned prefix with its buffer. The header check cannot detect
  a different history with the same count. This in-memory operation provides
  no crash recovery or durable acknowledgement.
* Add [fixture.oil](fixture.oil) after the codec for
  `transit_generate(seed, count)`. It returns `ok(size)` on success.
  Only the first `size` bytes belong to the replay. A valid edited replay
  need not match the generator. The seed records the initial random state.

The complete-file checker tests the header in the following order, then
visits each slot in order and retains the first failure. Slot zero denotes
a header or size error. For a record error the slot is the expected ID,
even if the stored ID is corrupt.

| Reason | Rejection |
|---|---|
| 1 | Fewer than 16 header bytes |
| 2, 3, 4 | Wrong magic, version or width, respectively |
| 5, 6 | Seed or count outside its range |
| 7, 8 | Short or extra body, respectively |
| 9 | Wrong next ID or full replay |
| 10 | Tick decreased or exceeded 65,535 |
| 11, 12 | Nonzero reserved field or unknown kind |
| 13 | Invalid stop ID or coordinate |
| 14, 15 | Invalid route or endpoints, then missing stop |
| 16, 17 | Invalid timetable fields, then missing route |

## Reproduce the fixture independently

Use the raw [game random stream](../../../lib/game/random.oil) recurrence
`s = (48271 × s) mod 2147483647`. Start with the seed. Advance **four**
times per record, even during setup. Call the four new values C, S, X and
Y. All divisions below discard the remainder. The generator uses fixed
draw counts and direct remainders for reproducibility.

1. IDs 1–16 place stops 0–15. IDs 17–24 create routes 0–7. All use tick 0.
2. From ID 25, let `n = id - 25`. Each group of three records uses ticks
   `3 × floor(n / 3)` plus 1, 1, 2 in order. For `C mod 10` equal to 0
   choose a route edit, for 1–3 a timetable edit, and for 4–9 a stop edit.
   The subject is S modulo 16 for stops or modulo 8 for routes.
3. For every stop edit use `(X mod 32, Y mod 24)`. For a route use
   `A = X mod 16` and `B = (A + 1 + Y mod 15) mod 16`. For a timetable
   use `(X mod 32, 0)`.

## Verify

Run `bootstrap/examples/transit/events/verify.sh` from the repository root.
[The Python 3 oracle](oracle.py) computes each draw by modular exponentiation,
uses sets for references and checks the [pinned digest](SHA256SUMS).
Every executed target generates the recorded seed twice, compares the full
bytes and checks 81 valid and invalid replays. They include every partial
final record length, an invalid slot 65,535 and same-tick dependencies.

On Linux the Bash verifier runs the host binary and both Wasm modes in Node,
then reports which other binaries were only cross-built. Set
`QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to execute the guest and
compare both seeds' images. Set `WINE` to a Wine executable to run the
Windows x64 binary in a temporary prefix with its matching `wineserver`.
Run the same verifier on Apple silicon to execute the macOS program.
The Windows generator uses `check --json` and plain `build`. For direct
Windows execution, build the three native sources in the order above, then
run the oracle with a fresh case directory once and again with the directory
and the resulting executable as arguments.

The two [Wasm](../../../targets/wasm/README.md) builds use `--locations`,
adding `--runtime` for the second. Their [test adapter](wasm.oil) exchanges
data with [Node](wasm.mjs) through exported memory without imports. The
checks cover unaligned snapshots, full-width invalid live edits and
unchanged bytes on failure. Browser rendering and service durability have
separate acceptance tests.
