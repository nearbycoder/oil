# Freestanding Oil

[oil.oil](oil.oil) compiles itself and other programs directly
to ELF64. The checked-in Linux seeds contain only machine code and literals.
They have no interpreter, linker, C runtime or dynamic library dependency.
Pick the seed for the CPU running the compiler. Builds default to that
CPU, including when piping source to stdin. Use `--target linux-x64` or
`--target linux-arm64` to cross-compile. For example, on Linux x64 run

```sh
cd bootstrap
sha256sum -c SHA256SUMS
./seeds/oil-linux-x64 build oil.oil -o ./oil
./oil build oil.oil -o ./second
cmp ./oil ./second
./second check smoke.oil
./second build smoke.oil -o ./demo
./demo test
```

Pass one or more source files in declaration order, for example
`./oil build ui.oil counter.oil -o counter`. The compiler inserts a newline
between inputs and shares one namespace. Locations are byte offsets in
that combined input. The output file must be new. Command-line builds use exclusive creation,
mode 0755 subject to umask. With no arguments the compiler reads stdin and
writes a binary to stdout. Invalid programs exit 2 before output creation.
An I/O error while writing can leave a partial file.

## Deterministic simulation and model-based testing

`oil model` compiles a [model declaration](models/README.md) into a standalone
test executable. It generates actor schedules, advances a virtual clock, and
checks each transition against an invariant and a reference implementation.
Failures include a shortened replay token and a JSON trace.

From the bootstrap directory on Linux x64, try a counter with a lost update.

```sh
./seeds/oil-linux-x64 model models/bug.oil models/counter.oil -o ./counter-test
./counter-test --seed 42
```

That example deliberately exits 1. The [walkthrough](models/README.md)
replays the four actions against the repair and shows how to test a lease
deadline with a simulated clock.

## Verification and provenance

[verify.sh](verify.sh) checks checksums, ELF segments, three generations,
both target images, invalid programs and a source mutation. To execute
the ARM64 tests on x64 set `QEMU_AARCH64` to the absolute path of the
user-mode emulator. These verification utilities are optional.

The initial binary is a trust decision. A checksum identifies an artifact.
Reproducing it with an independent implementation adds a stronger check.
The [reference bridge](reference/) is for this separate path only.
With the older Rust/Clang Oil toolchain already built, run from the repo root.

```sh
bootstrap/reference/rebuild.sh
out/reference build bootstrap/oil.oil -o out/compare
cmp out/compare bootstrap/seeds/oil-linux-x64
```

The bridge supplies eight primitives to the reference compiler. All lexing,
checking, layout, instruction selection, branching and executable generation
live in Oil. Each generated compiler emits its own syscall routines.
The self-build requires only a seed, Oil source and a Linux kernel.

## Implementation boundaries

* Supports earlier function declarations, immutable bindings, u64, bool,
  NUL-free byte strings, if/else, range loops, folds, capabilities and a
  parameterless unit main. Calls are checked for arity, types and effects.
  [Integer bounds](bounds.oil) propagate through immutable locals, both
  arms of `if` and `match`, and the exclusive limit of a range. A fold's
  changing accumulator has no implied bound from its initial value. Use
  explicit wrap or saturating operations where range proofs are unavailable.
* [Guarded division](divisors.oil) works with a direct unsigned comparison
  such as `if step != 0 { value / step } else { 0 }`. The same proof
  applies to `%`, to `step > 0`, and to the else arm of `step == 0` or
  `step <= 0`. Reversed operands work too. The proof belongs to the
  binding inside that branch. Compound conditions are conservative.
* Supports 256 KiB of source, fewer than 65,000 tokens including builtins,
  16 parameters, 64 live slots per function, 512 parser frames, and a bounded
  zeroed workspace of 4,194,304 words. Invalid workspace accesses terminate.
  Capability checks are not an OS sandbox. Keep native effects in trusted code.
* The compiler uses a separate read/execute segment and a read/write workspace.
  Both backends share the parser, checker and code layout. They use distinct
  calling conventions, branch encodings and Linux syscall numbers. Windows
  needs PE/COFF and Win32 I/O. macOS needs Mach-O, Darwin I/O and signing.
  Neither platform is a tested target. Adding another CPU requires its own
  instruction encoding and ABI tests.
* This is the self-hosting subset of Oil. The original toolchain still
  supplies the full range checker, module loader, records, native extensions,
  web playground, evaluator, agent server and Wasm target. The general CLI
  programs under [tools](../tools) still depend on C and third-party libraries.
## Deferred effects

[The executable example](effects.oil) separates a description of work from
the point that supplies its service. The shape draws on the success, error
and requirement channels in [Effect](https://effect.website/docs/v3/getting-started/the-effect-type).
No JavaScript runtime or Effect library is involved.

* `defer(handler, input)` captures a u64 input. A handler accepts that input
  and one service (bool, bytes or u64), returns a result and declares its
  capabilities. Evaluating the input itself is eager.
* `and_then(plan, next)` feeds successes to another handler.
  `recover(plan, fallback)` handles errors. Other outcomes pass through.
  Plans are immutable, local, statically resolved sequences of up to 32 steps.
* `run(plan, service)` checks the service type and requires the union of all
  handler capabilities. It runs synchronously and returns a result.
  Match both `ok(value)` and `err(code)` with equal branch types. The
  bootstrap representation reserves one tag bit. Payloads must be proven
  to fit 63 bits. Apply an explicit mask only if truncation is intended.

The initial implementation has one service per plan, numeric errors,
and no scheduler, asynchronous cancellation or background fibers.
Use the self-hosted compiler for these operators. The older playground
does not implement them.
## Byte I/O

`read_byte()` returns values 0 through 255 or 256 at EOF. `emit_byte(n)`
writes the low byte of a number. `cell(i)` reads slot i and `put_cell(i,n)`
writes a value and returns it. `write_cells(start,count)` packs the low
bytes from at most 4096 consecutive slots into one output buffer and
handles short writes. It requires both native and stdout. The compiler
uses it for executable files and [Crude](https://github.com/nearbycoder/crude)
uses it for PNG output. These primitives are synchronous. Invalid ranges
or I/O failures exit with status 2.

## Additional checks

* [Freestanding libraries](lib/README.md) include ASCII classification,
  case-insensitive comparison, decimal and hex parsing, and hex formatting.
  Run `bootstrap/tests/lib/verify.sh` from the project root.
* [The queue and timeout models](models/examples/README.md) include failing
  schedules and repairs. Run `bootstrap/models/examples/verify.sh`.
* [Target verification](tests/targets/README.md) checks malformed ELF images,
  repeats the compiler build in a minimal filesystem and tests binary output.
  Run `bootstrap/tests/targets/verify.sh` on Linux with Bubblewrap.

## Crude integration

The [Crude examples](https://github.com/nearbycoder/crude/tree/main/examples)
exercise the freestanding subset. The list replays keyboard input, keeps
focus separate from selection and renders both a JSON control tree and a
pixel buffer. The slider needs variable step sizes. [The divisor checks](divisors.oil)
cover that arithmetic on both CPU targets.

| Application need | Current compiler support | Remaining boundary |
|---|---|---|
| Input events and time | Scripted argument streams, model driver with virtual time | Window events, a monotonic clock and cancellable waits |
| Widget state and handlers | Numbered cells and statically bound effect handlers | Typed records and safe callback values in the self-hosted subset |
| Coordinates | Unsigned integer arithmetic and checked nonzero divisors | Signed offsets and fractional layout |
| Rendering | Bounded workspace shared by nodes, output buffers and pixels | Checked larger surfaces and multiple independent buffers |
| Desktop targets | Direct Linux x64 and ARM64 ELF generation | Windows and macOS executables and native I/O, tracked in [the roadmap](../docs/roadmap.md#targets-and-portability) |
