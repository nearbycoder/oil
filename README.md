<img src="assets/wordmark.svg" width="194" alt="Oil">

# Oil 0.4

**Oil is a self-hosting systems programming language designed for coding agents.**
It powers its own [compiler](bootstrap/oil.oil), [command-line tools](bootstrap/tools/),
a [persistent HTTP service](bootstrap/examples/notes/) and the
[Crude UI framework](https://github.com/nearbycoder/crude).

Oil checks integer ranges and requires functions to declare effects such as
file access. When a check fails, agents can use structured diagnostics to
locate the problem, edit the source and rerun the affected tests. Oil is
experimental. The [platform matrix](docs/platform-bootstrap.md) shows what
works on Linux, macOS, Windows and WebAssembly.

[Release notes](docs/releases/v0.4.2.md) · [Live playground](https://nearbycoder.github.io/oil/) · [Language reference](docs/language.md) · [Agent guide](AGENTS.md) · [Benchmark lab](bench/README.md) · [Language gaps](docs/language-gaps.md) · [Roadmap](docs/roadmap.md)

**[Oil 0.4.2](docs/releases/v0.4.2.md)** · [Build a native Mac app](docs/mac-apps.md)
with a resizable window, menu bar controls and an optional Crude canvas.
The [countdown model](bootstrap/tools/omac/mac-app/src/timer.oil) also
runs on Linux, Windows and WebAssembly.

**From source** · [Call Oil from C, C++ or Python](docs/native-objects.md).
[Ease a camera move](https://nearbycoder.github.io/oil/?example=easing#playground)
with [binary32 arithmetic](docs/native-objects.md#ease-a-camera-move).
[Look up a material](https://nearbycoder.github.io/oil/?example=surface#playground)
and get its color, roughness and metallic flag in one call.
[Move a film cut](https://nearbycoder.github.io/oil/?example=cut#playground)
or [match a camera name](https://nearbycoder.github.io/oil/?example=camera#playground).
The reference compiler can generate a C header and a position-independent
object from the same Oil functions.

[Rotate a point](https://nearbycoder.github.io/oil/lab/?example=turn)
through negative coordinates in the browser. The [signed workspace calls](bootstrap/README.md#signed-workspace-cells)
read and write `i64` values in the same cells as `cell` and `put_cell`.

[Try stop readings](https://nearbycoder.github.io/oil/lab/?example=readings)
in the browser. Run the [same locked project](bootstrap/examples/readings/)
on Linux, Apple silicon or Windows x64. It uses generic enums,
collection loops and interpolated output.
[Download Relay for Linux](https://nearbycoder.github.io/oil/#relay) to move
cards and share comments between a browser and a Crude desktop window.
The [quick start](bootstrap/examples/relay/START.md) uses a local WebSocket.
The [deployment guide](bootstrap/examples/relay/deploy/) adds HTTPS and WSS
through Caddy.
For earlier work, use the hashes for [v0.4.0](docs/releases/v0.4.0.md)
or [v0.3.0](docs/releases/v0.3.0.md).

**Browser demo** · [Try Crossing](https://nearbycoder.github.io/oil/crossing/).
Pick a shuttle route, set its speed to zero and clear the field to reopen
it. [One reversible change](bootstrap/examples/transit/migration/) added
this option to the CLI, Linux service and Crude editor. The original
10,000-event recording still reproduces every tick. The updated editor
also [saves and replays maps](bootstrap/examples/transit/persistence/).
To edit together on one machine, [start a room](bootstrap/examples/transit/sync/).

[![Crossing route editor with five routes and seven stops](site/crossing/map.png)](https://nearbycoder.github.io/oil/crossing/)

[Walk through a checked edit](bootstrap/tools/ochange/) to ask about
one symbol, inspect its callers, review a patch, test a private copy and
roll back the change. The [release notes](docs/releases/v0.4.2.md) list
hashes and limits for four compilers and three project drivers.

```oil
fn average(total: u64, requests: u64) -> u64 {
    if requests == 0 {
        0
    } else {
        total / requests
    }
}

fn main() -> unit needs { stdout } {
    print(average(512, 4))
}
```

This prints `128`. The function returns zero when there are no requests.
If you remove the guard, the native compilers report `possible division by zero`
at the division. The Rust reference compiler reports `E041`.

## Install a native compiler

Choose [Linux](https://nearbycoder.github.io/oil/#start),
[Apple silicon](https://nearbycoder.github.io/oil/?platform=macos#start)
or [Windows x64](https://nearbycoder.github.io/oil/?platform=windows#start).
The commands verify the download and build a local program that prints
`42`. The Windows compiler builds the [PE console subset](bootstrap/targets/windows/).
[AGENTS.md](AGENTS.md) covers compiler selection, checked edits and project tests.

## Compile Oil with Oil

Oil rebuilds itself on [Linux x64 and ARM64](bootstrap/) and
[Apple silicon](bootstrap/targets/macos/). The parser, type checker, code
generators and executable writers are written in Oil. Check the [seed provenance](bootstrap/README.md#verification-and-provenance)
before running binaries. From this checkout on Linux x64, try the following.

```sh
./bootstrap/seeds/oil-linux-x64 build bootstrap/oil.oil -o ./oil
./oil build bootstrap/oil.oil -o ./second
cmp ./oil ./second
./second build bootstrap/effects.oil -o ./effects
./effects
```

The effect example describes actions, supplies a service and handles
successes and errors. [Crude](https://github.com/nearbycoder/crude)
uses the same primitives for headless rendering, PNG output and X11 windows. These
builds only require a seed and the Linux kernel. The self-hosting subset
and the reference toolchain currently support different features.

The [project command](bootstrap/tools/oproject/) checks, builds and tests
[a locked two-package project](bootstrap/examples/project/) offline.
Pass [`--cache-dir DIR`](bootstrap/tools/oproject/#reuse-previous-compilations)
to reuse verified compilations. Tests still execute on each invocation.
Run a [binary frame decoder](bootstrap/examples/frames/) on Linux or Apple
silicon from the repository root.

```bash
project=bootstrap/examples/frames
out=$(mktemp -d)
bootstrap/tools/oproject/oproject test "$project"
bootstrap/tools/oproject/oproject build "$project" -o "$out/frames"
printf '\003\003A\000B' | "$out/frames"  # channel 3 bytes 3
```

Try [typed results](bootstrap/tests/typed/) for a decoder that returns
a point or a named error, [borrowed slices](bootstrap/tests/borrows/)
for read-only packet inspection, or the [multi-client server](bootstrap/examples/multiplex/)
for handling simultaneous local requests.

The [streaming telemetry example](bootstrap/examples/telemetry/) turns
request logs into latency summaries. It uses record payloads for readings,
generic results for validation and a heartbeat to flush each interval.

Try [checked configuration](bootstrap/examples/checked-config/) for range proofs,
two typed services and early error returns. The [workers example](bootstrap/examples/workers/)
moves UTF-8 lines through a bounded channel. [opack](bootstrap/tools/opack/)
resolves local dependencies and verifies locked source hashes offline.

The [Oil WebAssembly compiler](bootstrap/targets/wasm/) builds a module
directly from Oil source. Use its default mode for statically bounded
programs, or pass `--runtime` for event-driven applications. The
[gallery test](bootstrap/targets/wasm/verify-gallery.mjs) compiles each
Crude scene separately and compares its rendered pixels and accessibility
tree with native Oil after keyboard, pointer and timer events. Runtime
checks can trap, and the host must enforce any time limit.

[Persistent Notes](bootstrap/examples/notes/) is a complete example of
effectful request handling, file storage and recovery across restarts on
Linux. The [HTTP parser](bootstrap/lib/http/), storage and server are
written in Oil. It listens on loopback for local testing. For a smaller
example using the reference toolchain, see [HTTP effects](examples/http-effects.oil).

The [web libraries](bootstrap/lib/web/) include
a route matcher, an [eight-client loopback server](bootstrap/lib/web/#serve-eight-loopback-clients),
an in-process cache with a private RESP2 endpoint, and
[PostgreSQL and MySQL sessions](bootstrap/lib/web/#reuse-a-session).
The servers and SQL clients run on Linux. Use a checkout for these sources.
The [embedded store](bootstrap/lib/store/) runs entirely in Oil. It
supports transactions, read snapshots, ordered indexes and optional
synchronized commits on Linux. See [its Linux tests](bootstrap/tests/durable/)
for the difference between a rejected write and a visible commit with a
sync warning.

The [library index](bootstrap/lib/) and [developer tools](bootstrap/tools/)
include build commands and limitations.

## Try the reference compiler

Use a recent stable Rust toolchain with Cargo. Checking, formatting and pure evaluation need only the compiler. Native builds use Clang and Linux glibc headers. Wasm builds require Clang's wasm32 target and wasm-ld. The full tests also use Node.js 20+ and yyjson development files. Only JSON programs link yyjson.

```sh
cargo build --release --locked
oil=./target/release/oil
"$oil" check examples/server.oil --json
"$oil" eval examples/server.oil average 512 4
"$oil" run examples/flight.oil
"$oil" test examples/tests.oil --json
"$oil" run examples/modules/main.oil
"$oil" run examples/file.oil -- README.md 1048576

mkdir -p out
"$oil" build examples/flight.oil -o out/flight
"$oil" build examples/flight.oil --target wasm -o out/flight.wasm
"$oil" build examples/server.oil --target wasm -o out/server.wasm
node tests/hosts.mjs out/flight.wasm out/server.wasm

printf 'a,b,29\nc,d,13\n' | "$oil" run bench/programs/oawk.oil
cargo test --locked
```

The pure call prints `128`. The native simulation prints `96`. The host assertions finish silently and the column sum prints `42`. Use a different output path for each build. A successful build replaces that file.

| Start here | What it demonstrates |
|---|---|
| [Camera easing](lib/camera.oil) | Use the [binary32 library](lib/float32.oil) to smooth a camera move. [Pass the same bits](docs/native-objects.md#ease-a-camera-move) through [C or C++](examples/float32.c), [Python](examples/float32.py) and Wasm. |
| [Material lookup](examples/surface.oil) | [Return a record](docs/native-objects.md#return-a-material-record) to a [C or C++](examples/surface.c) or [Python](examples/surface.py) caller. Check `targets.object.recordResults` in the reference CLI's `describe` output. |
| [Timeline cut](examples/cut.oil) | [Generate a header and link an object](docs/native-objects.md) to share three pure functions between [C or C++](examples/cut.c) and [Python](examples/cut.py). Use a checkout whose reference compiler reports `targets.object.abi` as `oil.c.v1` and `targets.object.borrowedBytes` as `true`. |
| [Game update](examples/flight.oil) | Refined coordinates, bounded speed, modular arithmetic and a 60-frame simulation |
| [Native HTTP server](examples/http.oil) | Run `target/release/oil run examples/http.oil` and open [localhost](http://127.0.0.1:3000/). See the [HTTP guide](docs/http.md). |
| [Server policy](examples/server.oil) | A guarded average and a concurrency limit |
| [Browser and worker host](examples/host.mjs) | Loading Wasm, updating state and returning a Fetch response |
| [Byte hashing](examples/bytes.oil) | FNV-1a with an index proof and explicit wrapping multiplication |
| [Failure handling](examples/invoice.oil) and [tests](examples/tests.oil) | Propagating numeric errors and checking the edge cases |
| [Telemetry](examples/telemetry.oil) | Aggregating multiple fields in one pass |
| [Project imports](examples/modules/main.oil) | Sharing a helper between files |
| [File input](examples/file.oil) | Reading a file within a size limit and handling host failures |
| [Five command-line programs](bench/programs) | Filtering, file traversal, block accounting, NDJSON projection and field aggregation |

## Working with an agent

For the self-hosted Linux compiler, start with the [seed guide](llms.txt) and
[machine-readable signatures](bootstrap/agent/builtins.json). Run
`bootstrap/seeds/oil-linux-x64 check --json bootstrap/smoke.oil` on x64. Read the
[agent review](docs/agent-review.md) for the current limitations and experiments.

For a locked application, start with a read-only query. This example
uses a disposable copy and stores its reports outside the project.

```sh
c=bootstrap/tools/ochange/ochange
work=$(mktemp -d)
export OCHANGE_DIR="$work/reports"
cp -R bootstrap/tools/omigrate/route "$work/app"
"$c" inspect "$work/app" > "$work/context.json"
before=$(python3 -c 'import json, sys; print(json.load(sys.stdin)["snapshot"])' < "$work/context.json")
"$c" page "$work/app" "$before" refs routes::Route
```

The [rest of this walkthrough](bootstrap/tools/ochange/) binds each plan
to a snapshot, records inverse edits and verifies rollback. Use trusted
projects because validation runs tests on the host. This workflow uses
Bash and Python. For the standalone Linux build, test and format commands
see [odriver](bootstrap/tools/odriver/).

For an existing `oagent` project, run
`bootstrap/tools/oagent/oagent context bootstrap/examples/project order`.
[The edit guide](bootstrap/tools/oagent/) shows how to turn the snapshot
into a tested rename or record migration patch. The tool checks the test
identities and application bytes before writing a diff.

For the **reference compiler**, `target/release/oil describe` returns its own
[guide](llms-reference.txt) and vocabulary. Use `target/release/oil check - --json`
for signatures, effects, calls and dependency hashes. These two reference
requests should report 0 then 1 reused definitions.

```sh
./target/release/oil serve <<'EOF'
{"id":1,"source":"fn double(x:u64[0..=10])->u64{x*2}","summary":true}
{"id":2,"source":"fn double(x: u64[0..=10]) -> u64 { x * 2 }","summary":true}
EOF
```

A useful first agent task is to add a pure function that caps an incoming value, check both sides of its boundary with `eval`, format the source and rerun the checks. The compiler diagnoses ambiguous arithmetic. Choose the desired overflow policy explicitly.

## Evidence and limits

The [blind agent study](bench/agent/edit-study/) remains deferred.
There is no measured agent-efficiency claim. [Editor feedback](bench/agent/edit-latency/)
met the 50 ms target at the 95th percentile on both projects.
A [running build session](bench/agent/build-native03/) delivered a 1.25×
speedup on the large project with ordered files. A fresh locked snapshot
took longer than a clean build. The 2× target remains open.
[Checked ownership](bootstrap/tests/ownership-model/) covers
a finite set of operations. The older strict policy still accepts some
dynamic writes.

For the [v0.3.0 command runs](bench/agent/commands-passes/v0.3.0/),
five strictly checked commands ran against Blood and native tools on
shared Linux x64. Compare the paired results and launch order, especially
for disk usage. The interactive graphs below cover earlier builds.

The [interactive benchmark graphs](https://nearbycoder.github.io/oil/?suite=pure#benchmarks)
compare five [self-hosted Oil commands](bootstrap/tools/). Across three
31-round runs on Linux x64, Oil recorded lower median wall time in
all 33 comparisons with Blood and all 33 with native commands. Oil
finished sooner in 942 of 1,023 paired rounds against Blood and 979
against native commands. These measurements cover 11 fixed workloads on
one shared machine. The [paired comparison](bench/README.md#self-hosted-tools-on-linux-x64)
with GNU du on apparent size was inconclusive in run 3.
**Behind Blood** and **Behind native** filter the graphs and CSV.

A [second suite](https://nearbycoder.github.io/oil/?suite=streams#benchmarks)
compares seven more self-hosted commands with GNU coreutils. Oil led on
42 of 42 task medians with a shared CPU for writer and reader. The
[delivery study](bench/optimization.md#input-delivery) found smaller gains
with separate CPUs and a slower allocated-space median on Btrfs. Try the
[seven-command pipeline](bootstrap/examples/streams/run.sh) on Linux.

The separate [hosted tools](tools/) use C
engines and external libraries. See the [lab report](bench/README.md) for
inputs, sample spread, output checks and hardware.

The [compiler scaling study](bench/language/) measured 33.9% to 49.2%
shorter median build times with dependencies first and 33.1% to 46.9%
shorter times with callers first. Linux x64 builds of `56cc08d` and
`42c141f` produced byte-identical executables for all 16 combinations
of program, declaration order and target. The x64 compiler grew 1.1%.

The [application builds](bench/compile-apps/) used the same two compilers.
In the repeat run, the x64 self-build fell from 10.88 ms to 7.55 ms and the
77-scene Crude gallery from 187.37 ms to 130.29 ms. Both raw runs are
available, including seven slower pairs on the busier host.

The self-hosted build matched stdout and status on all 735 selected native
cases on [x64](bench/results/standalone-x64.json) and
[emulated ARM64](bench/results/standalone-arm64.json). Coverage is selective.
The [Levenshtein study](bench/levenshtein/README.md) separates locally
measured programs from the reported Blood chart.

Both the reference and self-hosted Linux compilers support sibling imports, forward calls and checked integer ranges. The Rust frontend checks integer ranges, branches, calls, effects and byte access. A Rust interpreter runs pure functions. Clang compiles generated GNU C for native or freestanding Wasm. The native runtime handles I/O and traversal. The [safety boundary](docs/language.md#safety-boundary) includes that runtime and the toolchain. Bad input, I/O failures, resource exhaustion and logic mistakes remain possible.

Oil supports numeric results, scoped file reads and a native loopback HTTP listener. Both compilers support [records](bootstrap/examples/records/) and [enums with exhaustive matches](examples/variants.oil).
The [same sensor program](bootstrap/tests/portable/generic-option.oil)
uses a generic record to distinguish a missing reading from `false` on
Linux, Apple silicon, Windows x64 and WebAssembly.
On those targets, [a lookup](bootstrap/tests/result-options/lookup.oil)
can return `result<option<u64>, u64>` to separate absence, zero and an
error. The [gauge log](bootstrap/examples/gauge-log/) uses this type to
keep reading after a malformed line on Linux.
The Linux and Apple silicon seeds support [inferred generic functions](bootstrap/tests/generics/),
[generic results](bootstrap/tests/parametric/), [enums carrying records](bootstrap/tests/variants/)
and [read-only slice borrows](bootstrap/tests/borrows/).
The native compiler checks [signed 64-bit arithmetic](bootstrap/tests/signed-native/)
on parameters, returns, local bindings and concrete record fields. For
example, `let n: i64 = 1 - 2;` gives `-1`. Without the annotation both
literals default to unsigned and the compiler rejects the subtraction.
Use [strict borrowing](bootstrap/tests/exclusive/) and [result-use checks](bootstrap/tests/must-use/)
to catch conflicting writes through tracked aliases and unread results.
Resource lifetimes still need runtime checks.

Try the [checked edit workflow](bootstrap/examples/agent-cycle/),
[binary key map](bootstrap/lib/keymap/), [software binary32 arithmetic](bootstrap/lib/float32/)
or [16-client Linux service](bootstrap/examples/kv/). Rendering, browser
APIs and Wasm networking belong to the host.

## Development

See the [0.4 release checks](docs/oil-0.4.md) for the current verification procedure.
The [Oil 0.3 ledger](docs/oil-0.3.md) records the application migration, verification and open work.
See the [language roadmap](docs/language-gaps.md) for differences between compilers.
The [100-item roadmap](docs/roadmap.md) records earlier compiler,
library, CLI and website work. The [paired trial report](bench/results/command-gaps.md)
compares general commands and includes CPU time and peak memory.

## Verify a checkout

Install the [lab dependencies](bench/README.md#reproduce), the Rust wasm32-unknown-unknown target, rustfmt and Clippy. Run [scripts/verify.sh](scripts/verify.sh) to check the compiler, every example, the native command comparisons and the deployable site. Verification uses the recorded benchmark results. Rerunning the timed lab downloads the pinned Blood releases only with `--fetch-blood`.

[scripts/pages.sh](scripts/pages.sh) builds the static site under `out/`. To include the two [Relay downloads](bootstrap/examples/relay/#download-both-clients-and-the-server),
set `OIL_RELAY_DOWNLOADS=1`, `CRUDE_ROOT` and the other CPU's QEMU path.
Maintainers can publish a committed revision with the same environment
and `scripts/pages.sh --publish`.

## License

Oil is available under the [MIT license](LICENSE).

## GitHub Pages

Install the browser build target with `rustup target add wasm32-unknown-unknown`. Run `scripts/pages.sh` to build the site under `out/`. Maintainers can add `--publish` to update the dedicated `gh-pages` branch. The playground runs Oil’s Rust checker and pure evaluator in a local worker. Native tools require the CLI.
