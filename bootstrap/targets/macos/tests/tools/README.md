# Native Oil tool checks

The Linux verifier stages the actual Oil sources for [ofmt](../../../../tools/ofmt/),
[oindex](../../../../tools/oindex/), [olint](../../../../tools/olint/) and
[odoc](../../../../tools/odoc/). It also stages their cross-compiled Mach-O
images and captures Linux stdout and stderr from seven cases per tool.
The test fixes expected exit codes independently of both platforms.

On Apple silicon, the self-hosted compiler rebuilds all four programs with
an empty environment. The test checks each ad hoc signature and compares
the executable byte for byte with the Linux cross-build before running it.
The tests cover formatting, CRLF, edits, multi-file renames, record
references, lint locations, API changes, UTF-8 and deliberately invalid
input. They exercise a subset of the individual tools' test suites.

The package manager [opack](../../../../tools/opack/) also checks paths
stored in workspace cells. Its [manifest reader](../../../../tools/opack/manifest.oil)
calls `file_info_at`, which the current macOS backend lacks.

## Run these checks separately

From the repository root on Linux x64, choose a fresh directory and run
the following commands. Use `oil-linux-arm64` on Linux ARM64.

```sh
dir=$(mktemp -d)
bootstrap/targets/macos/rebuild.sh "$dir/compiler"
python3 -IB bootstrap/targets/macos/tests/tools/verify.py --stage \
  "$dir/tools" bootstrap/seeds/oil-linux-x64 "$dir/compiler/oil-cross"
```

Copy the resulting `tools` directory and trusted `compiler/oil-macos`
executable to the Mac. In the directory containing both, run
`python3 -IB tools/verify.py --native ./oil-macos`. Python drives the
checks. The compiler and the four programs run directly on the Mac.
