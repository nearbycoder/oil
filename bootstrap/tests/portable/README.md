# One Oil corpus across targets

From the repository root on Linux x64 or ARM64, run

```sh
bootstrap/tests/portable/verify.py
bootstrap/tests/portable/verify.py --mac my-mac
```

The Python 3.9+ runner uses the checked-in Oil seeds and builds the standalone
Wasm and Windows generators from Oil. Every backend checks the following
nine programs against fixed stdout bytes and a successful exit. The 29
shared negative cases must exit 2 with the expected diagnostic on stderr,
empty stdout and no output file.

* [numbers.oil](numbers.oil) exercises full-width unsigned arithmetic,
  forward calls, a nonzero divisor guard and range narrowing in both arms.
* [flow.oil](flow.oil) checks that `try` calls its input once and skips
  the next effect on error.
* [wide.oil](wide.oil) sends the highest bit and the largest u64 through
  both result tags, calls, `try` and `match`. Use `--no-wide` to skip
  just this case on Windows and both Wasm modes.
* [narrow.oil](narrow.oil) combines `u8`, `u16` and `u32` fields to compute
  an end offset above the largest `u32`. A `u8[1..=255]` stride proves
  that division is safe. Ten shared rejections cover out-of-range bindings,
  calls, returns and record updates, invalid bounds and narrow result
  payloads. Use `--no-narrow` to skip all narrow checks on every target.
* [records.oil](records.oil) uses a fold to swap two readings in an
  immutable record while preserving the original. A bounded field proves
  the divisor is nonzero. The checker rejects an unknown field, an
  out-of-range constructor argument and a different record type with
  the same layout.
* [labeled.oil](labeled.oil) builds a record in a different field order.
  The trace checks that arguments run once in written order, even during
  projection. Duplicate, missing and unknown labels must fail.
* [updates.oil](updates.oil) copies a point and replaces some or all of
  its fields while keeping the original intact. The trace checks that
  overrides run once in written order and the base runs once at the end,
  even when every field is replaced. Rejections cover a different record
  with the same layout, a field after the base and a positional override.
* [typed.oil](typed.oil) propagates a `bytes` error through `try` as the
  success type changes from `bool` to `slice` to `u64`.
  Successful views observe writes made after selection. Rejections cover
  a wrong payload, a mismatched error type at a call and incompatible
  error types across `try`.
* [band.oil](band.oil) passes a `Band` record and a `result<u64, bytes>`
  reading to one helper. It returns `result<bool, bytes>` for readings
  at each endpoint and just outside the band. A missing reading passes
  through `try` with its original error message.

The Linux and Apple silicon seeds also reject a narrow enum payload and
run three additional programs. Each has three related rejection checks.

* [readings.oil](readings.oil) recovers a cached reading from a record
  inside an error variant. A generic function forwards the result. Missing
  readings skip an iteration and end-of-stream stops the loop. Rejections
  cover jumps outside a loop, an unknown error type and a recovery handler
  taking the wrong record.
* [generics.oil](generics.oil) infers types across nested calls with
  booleans, bytes, full-width integers and slices. Rejections cover
  conflicting arguments for one type parameter, a borrowed slice as a
  type argument and an unused type parameter.
* [packet.oil](packet.oil) decodes a read-only borrowed slice into a typed
  `result<Header, DecodeError>` and exercises both a truncated input and
  an invalid kind. The checker rejects returning a loan inside a result,
  writing through a borrowed subslice and propagating a numeric error
  into a bytes error.

Linux uses QEMU for the other CPU when available. Set `QEMU_AARCH64`
or `QEMU_X86_64` to an emulator path if it is outside PATH. Node runs
both Wasm modes. Wine runs Windows x64 images in a temporary prefix.
Set `WINE` to the Wine executable if needed. Without a runner, that
target still builds and checks rejections, and prints `SKIP execution`.
Wine results do not establish compatibility on Windows hardware.

`--mac HOST` sends only the Apple silicon seed, the runner and the Oil
fixtures to a trusted Mac over noninteractive SSH. The Mac compiles and
runs the tests in a temporary directory with Python 3. Running the same
command locally on an Apple silicon Mac tests only the native Mac target.

Each Linux or macOS target runs 12 programs and checks 39 rejections.
Windows and each Wasm mode run nine programs and check 29 rejections each.
With QEMU, Node and Wine available, the default Linux run totals 51
executions and 165 rejections. Adding `--mac` brings the totals to 63
executions and 204 rejections.
