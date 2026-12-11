# Oil 0.1 language reference

This describes the implemented subset. Each UTF-8 file is one module. Names are ASCII identifiers, line comments start with `//`, function order is immaterial and recursive cycles are rejected. Use `oil fmt FILE` to write a formatted copy to stdout. The formatter preserves comments and literal spelling.

```oil
fn quotient(n: u64, d: u64[1..=100]) -> u64 {
    n / d
}

export fn price(total: u64, units: u64) -> u64 {
    if units > 0 && units <= 100 {
        quotient(total, units)
    } else {
        0
    }
}
```

The host can supply any 64-bit argument. The true branch narrows `units` to the range expected by `quotient`. Removing either bound rejects the call.

## Grammar

```ebnf
module   = function, { function } ;
function = [ "export" ], "fn", name, "(", [ params ], ")", "->", type,
           [ "needs", "{", [ effects ], "}" ], block ;
params   = name, ":", type, { ",", name, ":", type }, [ "," ] ;
effects  = effect, { ",", effect }, [ "," ] ;
effect   = "stdin" | "stdout" | "fs" ;
type     = "u64", [ "[", number, "..=", number, "]" ]
         | "bool" | "bytes" | "unit" | "json" | "entry" ;
block    = "{", { [ "let", name, "=" ], expr, ";" }, [ expr ], "}" ;
expr     = atom | "!", expr | expr, op, expr ;
atom     = number | string | "true" | "false" | name | "(", expr, ")"
         | name, "(", [ expr, { ",", expr }, [ "," ] ], ")"
         | "if", expr, block, [ "else", block ]
         | "for", name, "in", source, block
         | "fold", name, "in", source, "with", name, "=", expr, block ;
source   = ( "lines" | "json_lines" | "walk" ), "(", ")"
         | ( "range" | "bytes" ), "(", expr, ")" ;
```

From lowest to highest precedence, binary operators group as `||`, `&&`, `== !=`, `< <= > >=`, `|`, `^`, `&`, `+ -`, `* / %`. Each group associates to the left. Prefix `!` binds tighter. Operands and call arguments evaluate left to right. Logical operators short-circuit. Only the selected branch executes. A loop evaluates its source and initial state once, in that order.

## Types and proof rules

- `u64` covers 0 through 18,446,744,073,709,551,615. Integer literals are decimal singleton intervals. A parameter or result can narrow the inclusive range. Assignment to a signature requires inclusion. Numeric branches join at the smallest interval containing both. Ordinary `let` bindings keep their inferred range.
- `+`, `-` and `*` require every result in the inferred interval to fit. `/` and `%` require a positive lower bound on the divisor. Division truncates. Bitwise operations operate on unsigned values. The explicit `wrap_*` functions reduce modulo 2⁶⁴ and `sat_add` and `sat_sub` clamp. Saturation is a semantic choice that can lose data.
- Conditions require `bool`. Numeric and boolean equality are separate. Guards refine a variable compared with a literal. Negation, true conjunctions and false disjunctions propagate these facts. The checker can reject valid code when relationships between variables exceed its model.
- `bytes` is an immutable view. A string uses JSON escapes and yields UTF-8 bytes. `len` counts bytes. `at(x, i)` requires a proven index, such as `i < len(x)`, an index from `range(len(x))`, or an in-bounds index interval on a literal. `byte_or` handles the other cases with an explicit fallback.
- `unit` is the empty result. Nonfinal expressions must be bound or return unit. Function parameters, locals, iteration variables and state cannot shadow live bindings. An omitted `else` produces unit.
- A `for` body returns unit. A `fold` body produces a new value of the accumulator type. A numerical accumulator widens to all of `u64` before the first iteration is checked, so facts about the initial value cannot leak into later iterations. The only other accumulator type is `bool`. Ranges exclude the upper limit. Byte iteration yields 0 through 255.

## Effects and borrowed data

A function without `needs` is pure. The caller's declared set must include each callee's declared effects. Unused permissions are allowed. These declarations are checked statically and give no OS isolation.

| Operation | Requires | Semantics |
|---|---|---|
| `lines()` | stdin | Split on LF, retain CR, preserve empty lines and an unterminated last record. Final LF does not create a phantom record. |
| `json_lines()` | stdin | Parse one complete JSON value per line using yyjson. Empty or invalid records terminate the CLI with status 2. |
| `walk()` | fs | Visit the current directory, including `.`, and physical descendants in directory order. Include hidden names. Do not follow symlinks. |
| `blocks512(entry)` | fs | Read allocated blocks per directory entry, including directories. Hard links count once per name. |
| `print(x)`, `write(x)` | stdout | Output decimal numbers, true/false or raw bytes. Only print appends LF. |

A line, entry, parsed value or derived view lives through its loop iteration. Reading stdin inside an active stdin iteration is rejected, including through helpers. Helpers can return views into arguments or static literals. Loops cannot carry a borrowed view into the next iteration. Oil has no user pointers, mutable globals, heap allocation syntax or garbage collector. The native host allocates storage for input, traversal and JSON. Records and traversal depth are limited by available resources.

`get` uses a byte key on a JSON object. Missing values and non-objects propagate a missing sentinel. `string_or` returns its fallback for missing or non-string data. `field` splits on a non-overlapping byte delimiter and returns empty bytes for missing fields or an empty delimiter. `decimal_or` defaults on empty, signed, fractional, overflowing or otherwise invalid input. See `oil describe` for the complete builtin list.

## Entry points and execution

- Native builds require `fn main() -> unit` with optional effects. The driver writes an executable only after Clang succeeds. Linux glibc is the tested host. The generated code uses GNU C statement expressions and a small trusted host. Literal filters with a side-effect-free nonmatch path can skip complete unmatched lines using AVX2 on compatible x86-64 machines. The ordinary scanner handles other machines and partial records.
- Wasm builds require at least one `export fn`. Exports are pure, accept unrestricted `u64` and return numbers or booleans. The name `memory` is reserved. Imports are unnecessary. JavaScript uses BigInt for i64, `BigInt.asUintN(64, value)` to recover unsigned results and numeric 0/1 for booleans. Native main can coexist in the same module.
- `oil eval` checks a pure function's inputs and interprets the tree directly. It accepts bytes from UTF-8 command arguments, booleans and decimal integers. It limits evaluation to one million expression visits and 256 nested visits. Native and Wasm code have no corresponding time budget.

## Agent protocol

`oil check FILE --json` returns `oil.check.v1`. Success includes signatures, effects, referenced calls, zero-based UTF-8 byte offsets and definition hashes. Failure reports the first diagnostic with its code, message, optional help and one-based line and Unicode-scalar column. Failed checks exit 1. Use `-` as the source for stdin.

`oil serve` accepts one JSON object per line with `source`, an optional `id` and an optional `summary` boolean. Summary mode omits the definitions. Every request reparses its input. Each function's BLAKE3 key combines its token sequence and all callee keys in sorted callee-name order. Independent definitions can move. Identifier or literal spelling changes invalidate the key. The memory cache covers the last successful module only. Failed checks do not replace it.

## Safety boundary

The language rejects specific classes of mistakes before code generation. It does not establish application correctness, resource sufficiency, host reliability or compiler correctness. I/O may fail, a host may provide malformed data, streams can be infinite and logic can be wrong. Several host failures currently end the process with a diagnostic and status 2. OS termination and signals are also possible. The compiler, C host, Clang, libc, yyjson and Wasm engine are part of the trusted implementation. No formal soundness proof or production hardening is claimed.
