# Native and Windows generator JSON diagnostics

From the repository root on Linux x64 or ARM64, run with Python 3.9 or later.

```sh
bootstrap/tests/pe-json/verify.sh
QEMU_AARCH64=/usr/bin/qemu-aarch64 bootstrap/tests/pe-json/verify.sh --both --no-wine
QEMU_AARCH64=/usr/bin/qemu-aarch64 WINE=/usr/bin/wine bootstrap/tests/pe-json/verify.sh --both --require-wine
```

The runner looks for QEMU and Wine on PATH and reports skipped hosts.
Use `QEMU_X86_64` on ARM64. Each Linux host runs its seed to build
[the current native compiler](../../oil.oil), then uses that compiler to
build the [Windows generator](../../targets/windows/). Both tools run
`check --json` as subprocesses. All inputs and builds live in a temporary
directory. Each generator builds a Windows x64 copy of itself. The runner
compares those executables, the successful PE builds and all PE JSON
output byte for byte across hosts.

Wine runs the generated Windows compiler in a fresh prefix, rebuilds it
once and runs the rebuilt executable on 57 cases. The remaining case
uses a Unix filename containing quotes, a backslash and control bytes.
Wine coverage does not establish behavior on Windows hardware.

## Replay on Windows x64

From Linux, use the [Windows SSH runner](../../targets/windows/README.md#native-windows-verification-over-ssh)
with a configured host alias.

```sh
python3 -IB bootstrap/targets/windows/verify-ssh.py WINDOWS_HOST
```

The runner adds [the 57 portable JSON cases](windows.py) to the Windows
and portable suites. Before upload, the Linux PE generator must reproduce
the bundled compiler. Its reports must pass the same checks against
the marked sources and expected messages as the local verifier.

On Windows, each case runs from its own directory with the same relative
paths, including spaces and Unicode. The replay checks exit status, empty
stderr and byte-for-byte agreement with the Linux PE reports. It also
rebuilds the six accepted inputs and compares the executable bytes.
The SSH runner requires all three suites to exit successfully and print
their completion lines.

To prepare just the Windows bundle and JSON replay for manual testing,
choose a fresh directory on Linux.

```sh
bootstrap/targets/windows/verify.sh --bundle oil-windows-tests
python3 -IB bootstrap/tests/pe-json/windows.py oil-windows-tests
```

Copy the directory to Windows and run `pe-json\verify-json.cmd` from
its root in Command Prompt. Expect `PE JSON: 6 successes, 51 rejections`.
On failure, inspect `pe-json\actual` and remove that directory before
retrying.

## What the comparison checks

The [58 cases](cases.py) have independent expectations. The runner removes
`@` and `~` before writing the sources. A single `@` marks the expected
diagnostic for both tools. File order in each case specifies discovery
order, with one LF between files. Only the first `roots` paths are passed
explicitly when a case includes imports.

* Six successes pin function count, source byte count, zero reuse and empty
  diagnostics. Each reported image size must match a fresh build for that
  compiler. Cases include a shared import also supplied explicitly, private
  helpers, a split function and exactly 524,288 source bytes.
* 35 rejections require equal `file`, `byte`, `combinedByte`, `line` and
  `column`. The runner computes all five from the marked UTF-8 inputs.
  Positions include CRLF, tabs, empty files, dependency traversal, byte
  zero of a later file and a NUL at combined byte 524,287.
* 17 rejections have distinct locations. Each has both an `@` for native
  and a `~` for PE. Changing either position fails the test. When a
  discrepancy is resolved, remove the extra marker and update any changed
  message to require agreement.

Each command must exit 0 or 2 as specified and write one LF-terminated
UTF-8 `oil.check.v1` object to stdout. The runner rejects duplicate keys,
wrong JSON types and unexpected stderr, allowing Wine's synchronization
driver banner. PE includes numeric `status` and uses `check` for non-I/O
errors. Native reports token counts on success and distinguishes codes
such as `name`, `range` and `effect`. The cases pin both messages when
wording differs, including missing inputs and imports with `errno` 2.

## Reduced location differences

All cases agree on acceptance. These are observed choices of diagnostic,
including which error comes first when there are two. Byte offsets below
are local to the indicated file and start at zero.

| Case | Native | PE |
| --- | --- | --- |
| `stdout`, `args` | Start of `print` or `argc` | End of the name |
| `callee` | Helper name | Closing parenthesis |
| `shadow` | Second binding name | Semicolon after its initializer |
| `arity`, `wrong-type` | Callee | Extra argument or closing parenthesis |
| `duplicate` | End of duplicate name | Start of duplicate name |
| `literal` | Byte after 18446744073709551616 | First digit |
| `escape`, `newline` | After closing quote | Escaped letter or LF |
| `open-string` | Opening quote | End of file |
| `split-string` | b.oil byte 1 | a.oil byte 23 |
| `open-import` | b.oil byte 12, opening brace | b.oil byte 13, end of file |
| `missing-main` | a.oil byte 6, importer | b.oil byte 14, dependency |
| `explicit-empty` | b.oil byte 0, empty explicit dependency | a.oil byte 6, importer |
| `body-order` | Unknown call in main, a.oil byte 16 | Unknown call in helper, b.oil byte 13 |
| `entry-order` | Unknown call at byte 13 | Missing main at byte 17 |

For example, `split-string` passes two files in order. The first contains
`fn main()->unit{let x="` and the second contains `";}`, with no final
newlines. Native reports combined byte 25 at line 1, column 2 of the
second file. PE reports the inserted separator at combined byte 23,
line 1, column 24 of the first file.
