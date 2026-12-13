# ocheck

Check a stream of independent, single-file Oil programs in one Linux process.
Each complete request gets one line of JSON, including after a syntax,
type, name or effect error. A client can keep the process running between
edits. The checker never executes the submitted program or writes an image.

## Build and run

From the repository root on Linux x64 or ARM64, choose a new output path.

```sh
tmp=$(mktemp -d)
bootstrap/tools/ocheck/build.sh "$tmp/ocheck"
python3 - "$tmp/ocheck" <<'PY'
import json, struct, subprocess, sys

with subprocess.Popen([sys.argv[1], "edit.oil"], stdin=subprocess.PIPE,
                      stdout=subprocess.PIPE) as checker:
    for source in [b"fn main()->unit{unknown()}", b"fn main()->unit{}"]:
        checker.stdin.write(struct.pack("<I", len(source)) + source)
        checker.stdin.flush()
        report = json.loads(checker.stdout.readline())
        print(report["ok"], report["diagnostics"])
    checker.stdin.close()
    assert checker.wait() == 0
PY
```

The example prints a name diagnostic followed by a successful check.
Pass `linux-arm64` or `linux-x64` as the second argument to `build.sh` to
cross-compile. The output is a freestanding ELF executable. Copying that
one file is sufficient to run it on the target. Python is only an example
client and a test dependency.

## Protocol

Run `ocheck [--stats] [--checked] [LABEL]`. The label appears in diagnostics and defaults to
`<stdin>`. It is constant for the session and is never opened as a path.

Use `ocheck --stats --checked edit.oil` for the compiler's
[`--checked` policy](../../tests/helper-lifetimes/). It checks discarded
results and conflicting borrows and rejects tracked writes whose destination
cannot be proven disjoint. Every frame starts fresh, even after a successful
check. A successful checked frame always reports `"reused":0`.

- Send a four-byte unsigned little-endian length followed by exactly that
  many source bytes. The limit is **65,536 bytes**. No trailing delimiter
  is required. A zero-length frame checks an empty source.
- Read one newline-terminated `oil.check.v1` object from stdout per frame,
  in order. Flush the input after writing a frame. Clients that pipeline
  requests should drain stdout concurrently to avoid blocking on full pipes.
- The result follows [`oil check --json`](../../README.md). A source
  error sets `ok` to `false` and reports the first diagnostic. A NUL byte is
  a source error. Invalid input does not close the session.
- Close stdin between frames to exit with status 0, even if some checks
  failed. A truncated header or body or an oversized length produces a
  stderr diagnostic and exits with status 2. A framing error has no JSON
  response. Treat premature EOF or a failed process as a broken session.

Each frame must contain a complete program. Imports, models, multiple
source files, `--detail` and `--all` are outside this protocol. Use the
regular compiler for those workflows.

Each frame is one source file for [private functions](../../tests/private-functions/).
A `private fn` can be called or passed as a callback in that frame, including
before its declaration. Removing it in the next frame makes the name
unavailable. A duplicate in the same frame and a private `main` both
produce the compiler's usual JSON diagnostic.

## Reusing checked bodies

Without `--checked`, the process keeps the previous program only if it was
eligible and passed. By default every response matches a fresh `check --json`,
including `"reused":0`. Pass `--stats` before the label to set `reused` on
success to the number of function bodies actually skipped in this frame.
The remaining `count - reused` bodies were checked. Error responses stay
identical in both modes.

For example, send these frames in order to `ocheck --stats`.

| Source | Result |
|---|---|
| `fn f(x:u64)->u64{x/2}fn main()->unit{let n=f(7);}` | 0 reused |
| `fn f(x:u64)->u64{x/3}fn main()->unit{let n=f(7);}` | 1 reused |
| `fn f(x:u64)->u64{x/3+1}fn main()->unit{let n=f(7);}` | 1 reused |
| `fn f(x:u64)->u64{x/3}fn main()->unit{let n=f(7);}` | 1 reused |
| `fn f(x:u64)->u64{x/3}fn main()->unit{let n=f(7);}` | 2 reused |
| `fn f(x:u64)->u64{x/0}fn main()->unit{let n=f(7);}` | Division by zero |
| `fn f(x:u64)->u64{x/3}fn main()->unit{let n=f(7);}` | 0 reused |

Several functions can change in one frame. For example, take a program
with functions `left`, `right`, a helper and `main`. The last two stay
byte-identical and have no string literals.

| Body of `left` | Body of `right` | Reused bodies |
|---|---|---:|
| `x/2` | `x/9` | 0 |
| `x/2+1` | `x/9+2` | 2 |
| `x/2+1` | `x/9+2` | 4 |
| `x/2` | `x/9+2` | 3 |
| `x/2+1` | `x/9` | 2 |

[reuse.oil](reuse.oil) uses these conservative limits.

- Parameters and return types can be signed or unsigned integers, booleans,
  byte strings or [fixed arrays](../../tests/native-arrays/) of one to
  eight `u64` words. The [array update result](../../tests/array-set/)
  `result<[u64;N],u64>` also qualifies for lengths 1 through 7.
  [Arrays of options](#arrays-of-options) qualify with a literal length
  of 1 through 4, or 1 through 3 inside an update result. Other `result`
  signatures prevent caching. A unit return is eligible.
  All four signed widths (`i8`, `i16`, `i32` and `i64`) support ranges, declared
  effects and forward calls. Changing a parameter or result width or
  range, or editing an array length in a signature, forces a full check
  even if the edit preserves token positions.
- A prefix of [generic records](#generic-record-prefixes) can precede
  scalar functions. Constants, ordinary records, enums, generic functions,
  deferred effect plans, callback parameters and pixel loads or stores
  prevent caching. Any identifier spelled `some`, `none` or `packed_slice`
  in a function triggers a full check, even a local name.
- Every frame is lexed. Declaration order, headers (including visibility
  and effects), text between declarations, identifiers and call targets
  must match.
  With the same source length and token positions, kinds and lengths,
  edits can change literals, single-byte arithmetic or bitwise operators,
  whitespace or comments in several bodies. With a generic record prefix
  only decimal literals and those operators can change.
- When tokens move, each changed function can resize one contiguous run
  of decimal literals and single-byte arithmetic or bitwise operators.
  The run must change its token count or the width of its first changed
  decimal literal. A single function still needs a token-count change.
  For example, changing `x/3` to `x/12` alone gets a full check. That edit
  can now accompany a second resized run in another function. Mixing a
  resize with a fixed-width edit in another function, adding parentheses,
  changing range annotations or resizing two separate runs in one function
  triggers a full check.
- A resized numeric run ending at `]` can qualify when the whole run
  starts after `[` or `,`. For example, changing `a[0]` to `a[0+1]` or
  `[x,3]` to `[x,3+4]` rechecks that body and can skip unchanged bodies.
  The compiler still evaluates each changed index and checks the bounds.
  Resizing a direct length in `[u64;2]`, adding an element or changing
  a delimiter triggers a full check. Module constants still prevent caching.
- A body can reuse a check when it handles the result of `array_get(a, i)`
  or `array_set(a, i, x)` locally. Reads accept up to eight words. Checked
  updates accept one through seven because the result tag takes one word.
  Any `u64` index is legal. A miss returns `err(i)` at runtime. A helper
  can pass the exact update result to another function, propagate a miss
  with `try` or handle both outcomes with `match`. A visible function
  with either name takes precedence even if declared after its caller.
  Adding, removing or renaming that declaration forces a full check.
- Each skipped declaration matches the stored source byte for byte. The
  compiler still checks its header and registers the current address, bounds,
  effects and any arithmetic forwarding tag. An unchanged caller can reuse
  its check when a callee changes within that contract. The checker advances
  the image size by the saved length without copying or executing code.
  If a new address could change string padding, it checks that body again.
- The checker matches declarations in source order, even when forward
  calls caused a different registration order. It verifies each header,
  the lexical boundaries around each changed run and the remaining source
  before moving any cached bounds. It adjusts each function's indices,
  including any forwarded arithmetic token, and refreshes the packed
  tokens even if opposite edits leave the total counts unchanged. Every
  edited body must end at the expected token with the same forwarding
  status. A mismatch or speculative diagnostic triggers a full check
  before any output.
- The first frame, the frame after any error and the frame after any
  ineligible program get full checks. A successful full check of an eligible
  program establishes a new baseline.

The compiler uses signature digit 7 for several indexed parameter types.
The checker inspects the actual parameter bindings after a successful
body check. Among indexed types it accepts signed integers, fixed arrays
and results with a fixed array success payload and a `u64` error. Each
uses one indexed entry per parameter. Even a one-word array retains its
array type. Each skipped body's header rebuilds the indexed types and
range pairs in registration order. The checker verifies the parameter
count and extra argument words before reusing the body. A result tag
counts toward the 64 live slots but is exempt from the 16 argument words.
Each narrow or otherwise constrained integer parameter or result also
uses one range pair. Both tables retain their independent 8,192-entry limits.

### Arrays of options

The checker accepts [`[option<T>;N]`](../../tests/option-arrays/) in
parameters and returns when `T` is `u64`, `bool` or `bytes` and `N` is one
decimal literal from 1 through 4. Each element takes two words. The tag in
`result<[option<T>;N],u64>` leaves room for at most three elements.
The compiler checks the type and length before the checker examines the
header tokens. Writing `1+1` or `(2)` for the length in either signature
keeps the whole program on the full-check path, even on an exact repeat.

```oil
fn copy(a:[option<bool>;2])->[option<bool>;2]{
    let saved=a;
    array_with(a,0,saved[1])
}
fn main()->unit{}
```

Send this program twice with `--stats` to see zero then two reused
bodies. Changing `saved[1]` to `saved[0]` rechecks `copy` and skips `main`.
`saved[2]` fails the bounds check. The next valid frame starts cold.

An element read or a local `array_get` result can supply an option.
The identifiers `some` and `none` still prevent caching anywhere in a
function, including in an array literal or a match arm. A scalar
`option<T>` or `result<option<T>,u64>` parameter or return also prevents
caching. Module constants and record prefixes still exclude array signatures.

### Results with optional successes

Using [`result<option<T>,u64>`](../../tests/result-options/) as a parameter
or return type forces a full check of every function. This applies to all
three supported payload types, `u64`, `bool` and `bytes`. Even
an identical repeat reports `"reused":0` with `--stats`. This holds when
the function only returns `err(42)`. The value occupies three words, as
does the eligible `result<[u64;2],u64>`, but the payload types differ.

A local annotation alone can still allow reuse. Send this frame twice.

```oil
fn read()->u64{let r:result<option<u64>,u64>=err(8/2);match r{ok(v){1}err(e){e}}}
fn main()->unit{let n=read();}
```

With `--stats`, the repeat reports two reused bodies. Changing `8/2` to
`8/3` rechecks only `read`. Replacing `err(8/3)` with `ok(none)` or
`ok(some(4))` introduces an excluded identifier. That frame, its repeat
and the first undo to the previous `err` version all report zero reuse.

### Generic record prefixes

The checker parses and validates the prefix on every frame. If it consists
entirely of generic records, each function must take and return only
integers, booleans or bytes. A unit return also qualifies. The functions
can construct, project and update records locally.

```oil
record Row<T>(value:T,scale:u8[1..=9]);
fn main()->unit{let a=read(7);}
fn read(n:u64)->u64{let r=Row(n,2);r.value/r.scale}
```

Changing `Row(n,2)` to `Row(n,3)` rechecks `read` and skips `main`.
Repeating the frame skips both bodies. Changing the lower bound from
`1` to `0` makes the unchanged division unsafe. Raising it to `4`
rejects the constructor. Both edits get full checks, as does the first
valid frame after either error.

The first function must start at the saved token index and byte offset.
The checker compares every byte before that point, including declaration
order, field types, bounds, comments and whitespace. It uses this source
position to relocate rows even when forward calls put another function
first in the cache. A resized numeric run must touch its neighboring
tokens on both sides in both frames, with no gaps inside the run.
Changing a string, comment or whitespace anywhere forces a full check.

An unused `record Slot<T>(v:option<T>);` can precede scalar functions.
Record, option, array and result signatures prevent reuse with this
prefix. The local `some`, `none` and `packed_slice` exclusions still apply.
For example, changing `8/2` inside `Slot(some(8/2))` gets a full check.

## How it resets

[prepare.oil](prepare.oil) selects complete declarations from
[the compiler](../../oil.oil), omitting the import loader, model generator
and command line. It renames the diagnostic and body routines so the
checker can wrap both. [single.oil](single.oil) registers one source ID
at the diagnostic origin before running the shared lexer, record and
function checkers, and code generator. This keeps the host application's
arguments out of the compiler's private input count. Both [build.sh](build.sh)
and the [olsp listener build](../olsp/build-checker.sh) rename `code`
when compiling the stream checker. Its replacement counts
the bytes in each instruction template, preserving the template and image
limits. The compiler still chooses instructions, checks string escapes
and validates patch sites. The image is write-only scratch. Only its
length appears in the response. The builder and `oarray` still use the
original emitter.

[checker.oil](checker.oil) uses cell 117 to mark a complete request.
Cells 124–127 retain the compiler's callback state. A frame ends before
byte 75,536. Cell 16,383 holds the retry length in the final eight bytes
of the preserved region. Cells 16,384 and 16,385 hold the reuse count
and cache eligibility. Cell 20,006 stores the first function token index.
Unused input space above it holds the prior text, packed function tokens
through EOF and body rows.
Cells 225,000 through 299,999 hold a temporary index from old declaration
starts to cache rows. Each entry then holds the proposed new token bounds
until the entire source matches. The unused import area holds the
original header, a 256-cell buffer for writing
each complete success line at once and a block of zeroes for clearing tables.
Diagnostics still use the compiler's JSON writer directly.

On success the checker unlinks user functions in reverse registration
order before clearing their names and descriptors. This restores bucket
counts and links even when a name shares a bucket with a builtin. It
clears the live user tables and restores the initial header. It skips
recording further body rows once it knows a signature or declaration
prefix rules out caching. On a diagnostic it discards the tables, cache and
private arena with Linux `MADV_DONTNEED`, restores the initial stack and
re-enters the checker. The first 128 KiB survive the syscall so a failed
reuse attempt can be retried from the original frame before any JSON is
written. On retry the checker clears the header, consumes the pending
length and runs a full check.
After reporting a source error it clears the entire preserved region and
reads the next frame. A failed reset exits with status 2. This path
requires the Linux kernel to allow the memory advice call. The temporary
[builder](builder.oil) registers the reset routine only for compiling the
trusted checker. Submitted programs have the regular compiler's builtins.
The checker has no build command.

Keep the cell map, packed token layout, bucket links and template size
calculation in sync with `bootstrap/oil.oil`. The
[paired timings](../../../bench/agent/reuse-followup/) cover the earlier
checker before support for token-count changes.

## Verify

```sh
bootstrap/tools/ocheck/verify.sh
QEMU_AARCH64=/path/to/qemu-aarch64 bootstrap/tools/ocheck/verify.sh
```

The first command builds both targets and tests the host. On x64, the
second also runs the ARM64 compiler and checker under user-mode QEMU.
On ARM64 set `QEMU_X86_64` to the x64 emulator instead. The verifier builds
temporary Linux compilers from [the same source](../../oil.oil) as the
checker. The host seed and rebuilt host compiler must produce identical
checkers for each target. With an emulator, the other seed must also
produce both checkers byte for byte.

The verifier compares responses byte for byte with fresh checks by the
rebuilt target compiler. In statistics mode it adjusts only the expected
`reused` count. Edits change instruction sizes, effects, declaration order,
dependencies, constants and generic record updates.
It grows and shrinks arithmetic expressions across forward calls, moved
arithmetic wrappers and constrained signatures. It covers multiple edits
whose byte and token counts cancel, failures after earlier matches and
changes across 1,000 functions at the 65,536-byte frame limit.
It checks both endpoints of every signed width, edits to mixed signed
and unsigned calls, and changes to parameter and return ranges. One
sequence fills both signature tables, edits the last argument after 512
skipped bodies and checks recovery from each table's overflow.
It checks all 36 valid array positions, edits to literals and constant
indices, mixed signed and array signatures and rejected length changes.
For `array_get` it checks indices at the array length and the maximum
`u64`, changes to both arguments and match arms, and switches between
the native operation and a user function among colliding names.
For `array_set` it checks all 28 valid positions, misses, edits to each
argument, local `try` and `match`, and changes to a shadowing helper.
The array result tests combine two update indices with every valid read
position in both declaration orders. These 2,184 programs cover every
hit and the first miss for each update. Separate edits change one side
of a call, swap two payload widths without changing the total slots,
switch between colliding names and fill the last indexed parameter entry.
The verifier checks the first diagnostic and byte offset for eight-word
receivers and result payloads. The rebuilt target compiler also builds the
[update trace](tests/array-set.oil). Running it checks argument order,
the original array and its alias, and propagation of the full miss index.
It fills 16 argument words and 64 live slots, then grows an index
expression to reach the frame limit.
It checks that callbacks, options, slices and field guards get fresh
results across retries and edits to otherwise eligible programs.

The option array edits exercise all three payload types, every fixed
position and both declaration orders. They edit the original and its
alias, propagate updates with `try`, and exercise the last indexed
parameter and the 64th live slot. Two equal-length declarations with
the same 32-bit FNV-1a hash disagree on the length accepted by a caller.
The verifier also changes computed lengths, constants and effects and
checks the first error when a speculative check visits a later body first.

The optional result tests swap the four-byte literals `1234`, `true`
and `"ab"`. They change the producer and consumer independently on either
side of a `try` binding in both declaration orders. They also replay
[lookup.oil](../../tests/result-options/lookup.oil), where a change to
the type or effects of `label` can invalidate an unchanged caller. The
verifier checks each rejection against the fresh diagnostic and checks
reuse again after recovery.

The [generic prefix edits](verify.py) cover reordered declarations,
swapped type parameters and two equal-length prefixes with the same
32-bit FNV-1a hash but different field bounds. At the 65,536-byte limit
they edit one divisor among 501 functions after 256 generic records.
The generic option edits cover all nine ordered pairs of `u64`, `bool`
and `bytes` in both function orders. They change declarations, producers
and consumers independently, move a record between the first and last
descriptor slots, and alternate errors with reusable scalar programs.
The verifier checks the [reading cache](../../examples/reading-cache/)
and its library sources in a single frame, with edits to each of the
four optional fields and to the client alone.

The verifier switches between ordinary, private and exported helpers, reuses
unchanged private signatures and checks the first error after a retry.
An [embedded client](tests/embedded.oil) checks one source with 2,049
host arguments and compares the failing helper's diagnostic with the
rebuilt compiler.
It requires fresh diagnostics after removing colliding names, changing
guard conditions or breaking a previously successful ineligible program.
It verifies error recovery, reuse counts and private builtin isolation,
and tests fragmented, oversized and truncated frames.
