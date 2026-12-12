# Generational owners and packed vectors

Use this library when a collection's storage may be reused while old copies of
its handle still exist. Moving an owner invalidates the old handle. Releasing
an owner or resetting its table invalidates every copy, even if the next
vector gets the same slot, address, capacity and field width. Ending a loan
also invalidates its copies.

[table.oil](table.oil), [owner.oil](owner.oil) and [vector.oil](vector.oil)
compile together with the [freestanding Linux seeds](../../README.md).
Add [scope.oil](scope.oil) for cleanup of up to four loans per scope.
They use only the caller's workspace. The existing
[collections](../collections/) API is unchanged. To get lifetime checks,
create a new table and use `ovec_*` throughout. Handles from the two
libraries are separate.

## Try it on a stream

From the repository root on Linux x64, run the following in Bash. On ARM64
use `oil-linux-arm64`.

```bash
cd bootstrap/lib/owned
d=$(mktemp -d)
../../seeds/oil-linux-x64 build --strict-borrows --must-use \
    table.oil owner.oil vector.oil examples/unique.oil -o "$d/unique"
printf 'red\nred\nblue\nred' | "$d/unique"
```

The [line filter](examples/unique.oil) prints `red`, `blue` and `red` on
separate lines. It collapses adjacent duplicates, preserves NUL and CR, and
adds a missing final LF. A record longer than 65,535 bytes before LF exits
with status 1. Earlier complete output remains written.

Two byte vectors alternate as the current and previous line. Comparison
uses shared loans. Each vector starts with eight bytes and doubles on
demand. The table uses 24,604 cells for four slots and three 8,192-word
spans, leaving room for relocation. Two loans per line and two initial owners
allow up to 1,073,741,822 lines before generation exhaustion.

## Plan the table

1. Count the owners, concurrent loans and open scopes you will need. Each
   takes one descriptor. The limit is 1,023 slots per table.
2. Add the needed payload words. `ovec_cells(capacity, bits)` returns
   `ceil(capacity × bits / 64)` words. A raw allocation uses one word per
   value. Allow for growth and fragmentation.
3. `own_size(slots, words)` returns the total cell count, including
   `4 + 6 × slots` metadata cells. Both inputs must be positive. For example,
   one 100-byte vector and two simultaneous loans require 13 payload words,
   three descriptors and a four-cell header, or 35 cells in total.
4. Call `own_new(start, cells, slots)` once and keep its successful table
   handle `t`. The span must fit in workspace cells `[0, 4194304)`. The first
   cell must be zero. Reset the table with `own_reset(t)` for reuse.

**Reserve the entire span exclusively for the table's lifetime.** Keep
different tables, scratch buffers and packed I/O disjoint. Initialization
rejects an occupied first cell. With no global directory it cannot detect
an overlapping region supplied at a different start. There is no close or
reinitialization step. Direct writes to the region, including clearing its
header, can invalidate the guarantees.

## Work with owners and loans

[Public signatures](api.txt) return `result`. Match both arms or propagate
errors with `try`. The two size planners are pure. All other calls require
`needs { native }`. Indices start at zero. Treat each `u64` handle as opaque
and keep underscore helpers private. These are runtime checks for one
caller at a time. A copied live handle shares the same rights, and crafted
numbers can impersonate a live handle.

| Call | Success |
| --- | --- |
| `own_alloc(t, words)` | New owner of a positive number of zero-initialized words |
| `own_len(t, h)` | Fixed raw word count |
| `own_get(t, h, i)`, `own_set(t, h, i, value)` | Raw value read or stored, from 0 through 2⁶³ − 1 |
| `own_borrow(t, owner)` | New shared loan. Readers, including the owner, may coexist |
| `own_borrow_mut(t, owner)` | New exclusive loan. Only this loan may read or write until it ends |
| `own_end(t, loan)` | Zero after ending exactly this loan |
| `own_finish(t, loan, outcome)` | Ends exactly this loan and returns the supplied `result`, including an error |
| `own_move(t, owner)` | Fresh owner handle for the same contents, length and capacity |
| `own_release(t, owner)` | Zero after freeing this allocation and its slot, in any order |
| `own_reset(t)` | Zero after freeing all allocations. The table handle and generation counter survive |

A loan covers one whole allocation. Shared loans block all writes to it.
Only owners may lend. An owner with any loan cannot move, release or reserve.
Any outstanding loan or open scope blocks reset of the entire table. A
failed access or allocation leaves the state unchanged. Earlier successful
writes persist if a later operation fails.

### End a loan on success and failure

Pass the operation's result directly to `own_finish`. For example, use
`own_finish(t, loan, ovec_push(t, loan, value))` for a single push. Keep
fallible `try` bindings inside a separate function so an early return
delivers the error to `own_finish`.

```oil
fn write_word(t: u64, loan: u64, i: u64) -> result needs { native } {
    let written = try own_set(t, loan, i, 42);
    ok(written)
}

fn update(t: u64, owner: u64, i: u64) -> result needs { native } {
    let loan = try own_borrow_mut(t, owner);
    own_finish(t, loan, write_word(t, loan, i))
}
```

For a one-word allocation, `update(t, owner, 0)` returns `ok(42)` and
`update(t, owner, 1)` returns `err(5)`. Both end the loan, so
`own_release(t, owner)` can immediately succeed.

Both `own_finish` and `own_scope_finish` preserve the operation's tag and
all 64 bits of its success value or error code when cleanup succeeds.
The 63-bit limit on raw words applies only to the storage API. If cleanup
fails, its error takes precedence over either outcome. For example, using
a different table to finish a live loan returns `err(4)` even if the
operation returned `err(5)`. The original loan stays live. To inspect both
results, save the operation's result and call `own_end` separately.

Cleanup is explicit. A failing `try` in `update` between acquisition and
`own_finish` would skip the call. Finish before `break` or `continue` and
return cooperative cancellation as an error from the inner operation.
Process exit and traps can bypass cleanup.

### End several loans together

Build with `table.oil owner.oil scope.oil` and add `vector.oil` for packed
vectors. Open a scope in the wrapper and acquire all its loans inside the
operation. The scope records each successful borrow before returning its
handle. If a later borrow fails, the wrapper still ends the earlier loans.

```oil
fn copy_body(t: u64, scope: u64, src: u64, dst: u64, i: u64) -> result needs { native } {
    let reader = try own_scope_borrow(t, scope, src);
    let writer = try own_scope_borrow_mut(t, scope, dst);
    let value = try own_get(t, reader, i);
    own_set(t, writer, 0, value)
}

fn copy_word(t: u64, src: u64, dst: u64, i: u64) -> result needs { native } {
    let scope = try own_scope_new(t);
    own_scope_finish(t, scope, copy_body(t, scope, src, dst, i))
}
```

Two one-word owners, two loans and one scope fit in `own_new(0, 36, 5)`.
Passing the same owner twice returns error 6 on the second borrow. An
out-of-range read returns error 5 after both borrows. Either way, the
owners are available again when `copy_word` returns.

| Call | Success |
| --- | --- |
| `own_scope_new(t)` | Empty scope in one descriptor, with no payload words |
| `own_scope_borrow(t, scope, owner)` | New shared loan registered in this scope |
| `own_scope_borrow_mut(t, scope, owner)` | New exclusive loan registered in this scope |
| `own_scope_finish(t, scope, outcome)` | Ends the registered loans, consumes the scope and returns the supplied result |

A scope holds four full loan IDs. A fifth borrow fails with error 3 before
locking the owner. Ordinary loans and other scopes remain independent.
Finish even an empty scope. A stale, foreign or wrong-kind scope fails with
error 4 before cleanup. A valid scope tries every registered loan in reverse
order and returns the first cleanup error in preference to the operation's
result. It consumes the scope even on cleanup error. Calling `own_end`
separately leaves a stale entry, so finish reports error 4 and skips any
replacement loan in that slot. Successful writes persist.

As with `own_finish`, cleanup is explicit at runtime. Keep `try`, including
the first borrow, inside the operation after opening a scope. A return or
loop transfer that skips `own_scope_finish` leaves the scope live.

## Use packed vectors

`ovec_new(t, capacity, bits)` returns an owner of an empty vector with a
positive capacity and unsigned fields of 1, 2, 4, 8, 16, 32 or 64 bits.
Fields fill each word from low bits to high bits. Access is limited to
initialized elements. Raw word access rejects vector handles.

| Call | Success |
| --- | --- |
| `ovec_len(t, h)`, `ovec_capacity(t, h)`, `ovec_bits(t, h)` | Live count, reserved count or element width |
| `ovec_at(t, h, i)` | Element at i if it fits the 63-bit single-read limit |
| `ovec_low32(t, h, i)`, `ovec_high32(t, h, i)` | Halves of the unsigned element, including full-width 64-bit values |
| `ovec_set(t, h, i, value)` | Replace an initialized element and return the unchanged length |
| `ovec_push(t, h, value)`, `ovec_pop(t, h)` | Append or remove the last element and return the new length |
| `ovec_resize(t, h, n, fill)` | Set length to n within capacity, filling newly exposed elements. Fill must fit even when shrinking |
| `ovec_reserve(t, owner, n)` | Ensure capacity of at least n and return the resulting capacity. Requests must be positive |

Push and resize never grow the reservation. Call reserve first when needed.
An exclusive loan can resize within capacity. Reserve requires an unborrowed
owner even when the current capacity is sufficient. Growth keeps the same
handle and may relocate the data. It can reuse its own old cells during
an overlap-safe copy. Release, reset, pop and shrink do not securely erase
old data.

## Limits and errors

The 63-bit ID holds the table base (22 bits), slot (10 bits) and
generation (31 bits). The table uses slot zero and generation one.
Every new allocation, loan, scope and move spends one generation. At
2,147,483,647 issuance stops permanently. Existing access, loan and scope
cleanup, release and reset continue to work. Reuse live vectors in
long-running loops.

With one slot and the entire workspace, a vector holds at most 4,194,294
64-bit values or 268,434,816 single bits. Allocation and growth search
for the first contiguous fit, skipping all other owners' full reservations.
No compaction runs. With s slots, a search costs O(s²) in the worst case.
Raw allocation also clears each reserved word. Relocation copies the live
words. Resize initializes each added element. Borrow and reset scan O(s)
slots. Opening a scope also scans O(s) slots. Lookup, push, pop, move,
release, ending a loan and finishing a scope take O(1).

| Error | Meaning |
| --- | --- |
| 1 | Invalid layout, width or size. Capacity requests must be in 1..2²² for raw words or 1..2²⁸ for vector elements. Planners also reject results larger than the workspace |
| 2 | Invalid table or header |
| 3 | No descriptor, insufficient contiguous space, length beyond capacity or full scope |
| 4 | Foreign, stale, wrong-kind or inconsistent handle |
| 5 | Invalid index, empty pop, oversized field or value above the 63-bit raw word or single-read limit |
| 6 | Outstanding loan, open scope blocking reset or incompatible access |
| 7 | Generation limit reached |
| 8 | First control cell already occupied |

## Verify

Run [`./verify.sh`](verify.sh) from this directory. It builds for Linux x64
and ARM64 and runs the host tests. Every `check` and `build` uses
`--strict-borrows --must-use` together. Set `QEMU_AARCH64` on x64 or
`QEMU_X86_64` on ARM64 to the emulator executable to run the guest suite
and compare binaries and maps from both compiler seeds byte for byte.

The compiler checks reject a write through a borrowed slice's source,
discarded finish results and a `try own_end` that can skip reading
`outcome`. The [borrow check](../../tests/exclusive/) tracks slice aliases.
The [result check](../../tests/must-use/) tracks reads on each modeled path.
The table still checks handle lifetimes and access rights at runtime.

The cleanup tests exercise both result tags, including zero and full-width
payloads, and check that failed cleanup leaves replacement loans intact.
The verifier also builds temporary copies that truncate either payload,
skip a loan end, prefer an operation error over a cleanup error or stop
scoped cleanup early. Each mutation must compile and fail the expected
runtime assertion.

The suite covers [loan cleanup](tests/finish.oil),
[scoped acquisition and cleanup](tests/scope.oil), [misuse](tests/misuse.oil),
[workspace limits](tests/limits.oil),
[16,384 allocation and loan operations](tests/owner_model.oil),
[7,168 packed vector operations](tests/vector_model.oil), the binary stream
filter, signature drift and invalid callers. Both randomized traces use fixed
seeds. The exhaustion test advances the counter directly to exercise its
last two issuances.
