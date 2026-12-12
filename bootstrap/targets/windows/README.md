# Windows x64 console target

This standalone experiment builds a Windows PE32+ console program from a
small Oil source file. The generator itself runs on Linux x64 or ARM64.
The normal bootstrap compiler still accepts Linux targets only.

From the Oil repository root, use a fresh directory for the output.

```sh
d=$(mktemp -d)
p=bootstrap/targets/windows
bootstrap/seeds/oil-linux-x64 build "$p/source.oil" "$p/expressions.oil" "$p/statements.oil" "$p/pe.oil" "$p/x64.oil" "$p/main.oil" -o "$d/oil-pe"
"$d/oil-pe" check "$p/hello.oil"
"$d/oil-pe" build "$p/hello.oil" -o "$d/hello.exe"
"$d/oil-pe" build "$p/args.oil" -o "$d/args.exe"
```

On an ARM64 Linux host use `oil-linux-arm64` to build the same generator.
Copy `hello.exe` to Windows x64 or run it under Wine. The expected stdout
is `Oil on Windows 42` followed by LF, with exit status 7.
For the [argument example](args.oil), run `args.exe "two words" café`.
It prints `count=2`, `first=two words` and `second=café`, each on a
separate line, then returns status 2.

## Supported input

The [example](hello.oil) uses a parameterless `fn main() -> unit`.
Declare `stdout` to use `write` and `print` with unsigned decimal u64
expressions and NUL-free strings. Supported escapes are newline, carriage
return, tab, quote and backslash. With the `args` effect, both operations
also accept `argc()` and `arg(n)` for a u64 index. The program name
is excluded. Missing arguments yield an empty string. Use `len(s)`,
`equal(a,b)` and `byte_or(s,index,fallback)` on strings. All lengths
and indices count UTF-8 bytes.

Up to 256 [helper functions](functions.oil) may precede main. Each
accepts zero to three typed parameters, optional local declarations and
a final expression. A call can only refer to a completed declaration.
Parameters use Win64 registers and each call gets its own stack frame.
A helper may declare effects. The caller must declare all of them as well.
A helper returning `unit` accepts statements and is called as a statement.

Immutable `let` bindings accept `u64`, `bool`, `bytes`, `slice` and `result`,
either inferred or declared. A function has 64 local slots. Binding a
name twice, using an undeclared name or printing a boolean is a
compile-time error.

The [expression checker](expressions.oil) accepts nested parentheses and
the integer operators `+`, `-`, `*`, `/`, `%`, `&`, `^` and `|`. It tracks
unsigned bounds through immutable locals, rejects possible overflow or a
zero divisor, and offers explicit `wrap_add`, `wrap_sub`, `wrap_mul`,
`sat_add` and `sat_sub` calls. Use a direct comparison with zero to prove
a variable divisor safe, e.g. `if step > 0 { n / step } else { 0 }`.
The proof applies only to the relevant arm. Compound conditions do not
establish a proof. Expressions use at most 64 parser frames.

Bounds include full-width products that fit in u64, quotients, remainders
and the highest possible bit of OR and XOR. The pure `count_ones`,
`leading_zeros` and `trailing_zeros` functions use baseline x64 instructions.
For zero they return 0, 64 and 64 respectively.

Compare unsigned integers with the six relational operators. Booleans
support `==`, `!=`, prefix `!` and short-circuit `&&` and `||`. Use
a boolean `if` condition with optional `else` to select a statement
block. Locals belong to the block that declares them. Up to 64 blocks
can nest, and a `process_exit` can terminate a branch. A value-producing
`if` requires a final expression of the same type on both paths. The
checker combines their numeric bounds.

Each arm of a value-producing `if` or `match` and the body of a `fold`
may start with `let` declarations. A binding is visible after its initializer
and expires at the end of that block. Sibling arms can reuse names and
local slots. As in the [guarded division example](../../divisors.oil),
copying a positive divisor preserves the proof within the arm.

```oil
fn ticks(n: u64, step: u64) -> u64 {
    if step > 0 {
        let divisor: u64 = step;
        n / divisor
    } else {
        0
    }
}
```

A `result` carries an `ok(n)` or `err(n)` tag and an unsigned payload
proven to fit 63 bits. A `match` evaluates its input once and requires
both arms, success first. The bound payload is local to its arm. Use
statement blocks or value blocks with matching result types.
The [result fold](../../result-fold.oil) preserves the first error.

The `read_byte()` expression requires `native` and `stdin`. It returns
one byte or 256 on EOF or closed input pipe. All functions share a
4 KiB ReadFile buffer. Other I/O errors exit with status 2.
The `emit_byte(n)` expression writes the low byte, including zero, and
returns 0. It requires both `native` and `stdout`.

The [binary copy example](echo.oil) uses `while` to read until EOF.
Each loop re-evaluates its boolean condition without growing the stack.
A `for i in range(n)` loop evaluates its exclusive upper bound once and
uses two local slots. The checked index can access arguments by number.
The [checksum example](checksum.oil) uses a `fold` expression. A fold
uses three slots during evaluation. Its `u64`, `slice`, `result` or `bool`
accumulator starts at the initializer and takes the body value after each
step. An empty range returns the initializer.

The [byte histogram](histogram.oil) shares state through `cell(i)` and
`put_cell(i,value)`. Programs using these native operations reserve
4,194,304 zero-filled u64 cells in their own writable range. An index
outside the workspace terminates with status 2 before access.

The same workspace exposes 33,554,432 little-endian bytes through
`packed_get(i)`, `packed_set(i,byte)`, `packed_word(i)` and
`packed_put_word(i,value)`. Stores return their input. Unaligned words
are legal when all eight bytes fit. `packed_copy(dest,start,count)` handles
overlapping spans and returns the count. Empty spans may start one past
the end. All five operations require `native`. Invalid ranges or bytes
above 255 exit with status 2 before the operation touches memory.

The scalar scans `packed_find`, `packed_find2`, `packed_find_special`,
`packed_find_pair`, `packed_count`, `packed_mask` and `packed_pair_mask`
take a byte offset, a candidate count and a byte or 16-bit pair. All
require `native`. Find returns the absolute offset or start plus count.
`find2` accepts either byte, and `find_special` also stops below 32 or
above 127. Adjacent pairs match low byte first and require one extra
readable byte for a nonempty scan. Masks accept at most 64 candidates
and set bit i for a match at start plus i. Out-of-range arguments exit 2.

[Checked slices](../../slices.oil) alias that same byte storage.
`packed_slice(start,length)` and `subslice(parent,offset,length)` create
views. A provably impossible workspace range is a compile error. Invalid
dynamic ranges yield an invalid view of length zero, distinct from an
empty valid view. Construction, narrowing, `slice_valid` and `slice_len`
are pure. The native operations `slice_get(view,index)` and
`slice_put(view,index,byte)` return `ok(byte)`, `err(22)` for invalid
views or `err(34)` for invalid indices or byte values. Errors leave
storage untouched.

The [block copy example](block-copy.oil) uses `packed_read(start,count)`
and `packed_write(start,count)` on byte spans. Both require `native` plus
`stdin` or `stdout` respectively. Reads require a positive count and
return `ok(n)` for a possibly short read or `ok(0)` at EOF. They drain
any unread bytes in the shared input page before requesting more. Writes
retry partial transfers and return `ok(count)`. Invalid ranges return
`err(22)` before I/O. Other Win32 transfer errors become `err(5)`, even
when part of the output has already been written.

`read_cells(start,count)` follows the same read contract for 1 to 4,096
cells. Each byte replaces a full cell and unused cells stay unchanged.
`write_cells(start,count)` sends the low bytes of 0 to 4,096 cells through
a separate output page. It returns 0 or exits with status 2 on any error.
Both require `native` and the corresponding stream effect.

A final `process_exit` accepts a u64 expression and requires
`native`. It uses the low eight bits. Ordinary return exits with zero.
The generator accepts line comments. It rejects other
syntax and missing effects before creating the executable. Both source
and destination paths are Linux paths at build time. Existing output
paths are refused.

The `check` command also checks the complete generated layout and writes no
executable. Source errors identify the filename, one-based line and byte
column, and zero-based byte offset.

Source size is bounded to 262,144 bytes. The emitter allows 32,768
intermediate operations, a 300,000-byte literal pool and a 3,394,304-byte
staged image. It writes in 4 KiB pages after checking the program. A
write failure may leave a partial file.

## Implementation and verification

[The parser](source.oil) builds an ordered list of statements. The
[instruction emitter](x64.oil) measures code, then resolves addresses
after [PE layout](pe.oil). Oil writes all headers, sections, imports and
unwind records directly. Generated code uses the
[Win64 calling convention](https://learn.microsoft.com/en-us/cpp/build/x64-calling-convention?view=msvc-170)
and Windows system APIs. The generator requires no linker or Windows SDK.
The executable requires no C runtime. Output uses WriteFile on the standard
output handle, retrying partial writes. Only `packed_write` reports a
recoverable write error. Other output errors exit with status 2. Output is
raw bytes, including when redirected. Terminal display depends on the
console encoding.

Plain images import only GetStdHandle, WriteFile and ExitProcess from
KERNEL32. Input programs also use ReadFile and GetLastError. Programs
that access arguments additionally use GetCommandLineW,
[CommandLineToArgvW](https://learn.microsoft.com/en-us/windows/win32/api/shellapi/nf-shellapi-commandlinetoargvw)
from SHELL32, [WideCharToMultiByte](https://learn.microsoft.com/en-us/windows/win32/api/stringapiset/nf-stringapiset-widechartomultibyte)
for UTF-8 conversion and LocalFree. They reserve 128 KiB of zero-filled
memory in the writable section for stable UTF-8 copies of all arguments.
Command-line quoting follows Windows conventions.

Run `bootstrap/targets/windows/verify.sh` with Python 3 and Linux Oil.
The independent verifier checks [PE32+](https://learn.microsoft.com/en-us/windows/win32/debug/pe-format)
sections, file and page alignment, directory bounds, import names,
unwind records, permissions, deterministic output and source rejection.
It deliberately damages and truncates temporary copies to verify that
invalid images fail inspection without execution.
It also runs each valid source with the normal Linux bootstrap toolchain
to check the expected output and exit status independently, including
the [while loop stress test](../../while.oil). It compares both checkers
on direct divisor guards and local copies in both branches. Python
models bit counts, overlapping copies, scan results and slice mutations.
When `/dev/full` is available, the suite forces output failures and
checks the platform-specific error codes as well.
When available, llvm-readobj also parses each image. Set `QEMU_AARCH64`
to a user-mode emulator on x64 for byte identity across both Linux seeds.
With `wine` on PATH or `WINE` set to the executable, the verifier runs
the images in a temporary prefix and checks output and status. Native
Windows execution and a compiler hosted on Windows remain unverified.
