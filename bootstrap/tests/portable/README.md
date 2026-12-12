# One Oil corpus across targets

From the repository root on Linux x64 or ARM64, run

```sh
bootstrap/tests/portable/verify.py
bootstrap/tests/portable/verify.py --mac my-mac
```

The Python 3.9+ runner uses the checked-in Oil seeds and builds the standalone
Wasm and Windows generators from Oil. Every backend checks the following
three programs against fixed stdout bytes and a successful exit. Seven
shared negative cases must exit 2 with the expected diagnostic on stderr,
empty stdout and no output file.

* [numbers.oil](numbers.oil) exercises full-width unsigned arithmetic,
  forward calls, a nonzero divisor guard and range narrowing in both arms.
* [flow.oil](flow.oil) checks that `try` calls its input once and skips
  the next effect on error.
* [wide.oil](wide.oil) sends the highest bit and the largest u64 through
  both result tags, calls, `try` and `match`. Use `--no-wide` to skip
  just this case on Windows and both Wasm modes.

The Linux and Apple silicon seeds run all four additional programs. Each
has three related rejection checks.

* Both Wasm modes also run [records.oil](records.oil). A fold swaps two
  readings in an immutable record while preserving the original. A bounded
  field proves the divisor is nonzero. The checker rejects an unknown field,
  an out-of-range constructor argument and a different record type with
  the same layout.
* Windows x64 also runs [typed.oil](typed.oil). A `bytes` error propagates
  through `try` as the success type changes from `bool` to `slice` to `u64`.
  Successful views observe writes made after selection. Rejections cover
  a wrong payload, a mismatched error type at a call and incompatible
  error types across `try`.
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

With all runners and `--mac`, expect seven executions and 19 rejections
per Linux or macOS target and four executions and ten rejections each
for Windows and both Wasm modes. This totals 33 executions and 87 rejections.
