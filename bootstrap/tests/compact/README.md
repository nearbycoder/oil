# Independent checks for compact Oil

Run from the repository root on Linux x64 or ARM64 with Python 3.11+
and an executable temporary directory.

```sh
python3 -IB bootstrap/tests/compact/verify.py
QEMU_AARCH64=/path/to/qemu-aarch64 python3 -IB bootstrap/tests/compact/verify.py --both --corpus
```

On ARM64 set `QEMU_X86_64` instead. The [driver](verify.py) uses the other
Linux seed and formatter when the emulator is available. `--both` requires
it. Only the manifest-checked seeds and formatters built from repository
sources run. The driver compiles fixtures into temporary files, compares
their bytes and never runs the resulting programs.

The [oracle](oracle.py) scans source and compact bytes independently of
[ofmt](../../tools/ofmt/). It skips input comments and keeps every token
in compact output so accidentally joining two slashes fails the check.
It checks the spelling, ordinal and both half-open spans for each token
in `oil.compact.v1`. Ranges contribute three native punctuation tokens.
Each formatter must be idempotent. When testing both architectures,
formatter binaries built by either compiler must agree per target, and
both formatters must emit the same compact bytes and JSON maps.

* [Boundary cases](fixtures.py) cover operators and comment removal,
  signed bounds, unary minus, generic closers, escaped quotes, arbitrary
  byte strings, record updates and the formatter's size limits. Malformed
  inputs must fail without partial compact output or map rows.
* Fifteen valid programs must preserve compiler token counts and the exact
  x64 and ARM64 images. A control deliberately joins two `> =` boundaries
  in `interleave.oil`. The compiler accepts the result and emits identical
  images, but both the oracle and compiler count two fewer tokens.
* Twelve invalid programs must preserve the diagnostic after translation
  through the emitted map. These include an unsupported capturing closure,
  a borrowed-slice violation and failures in imported code. Named callbacks
  are covered by a successful build. Rejected builds with `--map` must
  report the layout's combined byte and leave no image or source map.
* `--corpus` also checks spans, spelling, architecture agreement and
  idempotence for every `.oil` file under `bootstrap/`. Some are fragments
  or rejection fixtures, so this pass only invokes the formatter.

For the imported `x.missing` error, the row `[44,101,108,89,96]` in
`boxes.oil` maps compact byte 89 back to original byte 101. The combined
offset changes from 447 to 531 after including the original root file
and its LF separator. A second case adds another occurrence of `missing`
and a non-UTF-8 comment. The oracle translates the reported token within
its own file and recomputes the line, byte column and combined byte.
It does not guess locations inside deleted comments, whitespace or EOF.
