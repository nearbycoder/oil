# Sizing an Oil WebAssembly build

The default compiler targets small statically checked modules. For a larger
interactive scene, place `--runtime` before the first path. The compiler
still checks types and effects. This mode permits additional operations
with runtime checks, so the caller must handle traps.

| Per module | Default | `--runtime` |
| --- | ---: | ---: |
| Combined source bytes | 65,536 | 262,144 |
| Source functions, including exports | 256 | 1,024 |
| Record declarations | 256 | 256 |
| Fields per record | 1–8 | 1–8 |
| Decoded literal bytes | 65,536 | 65,536 |
| Function body buffer, bytes | 524,288 | 524,288 |

Each boundary between input files adds one line feed to the source count.
For example, three inputs totaling 262,142 bytes use the full runtime
allowance. These limits are independent. A small source can still exhaust
the code buffer. Host memory, cell storage and runtime snapshots do not
consume the literal pool.

Each source function has room for inclusive bounds on all 16 parameters
and its return type. A range annotation uses no additional Wasm local.
All 16 [typed result pairs](README.md#typed-results) count as one Oil
parameter each and use two of the 64 Wasm slots, one i32 tag and one i64
payload. A result-valued `let` or fold accumulator also uses two slots.
A `match` saves the payload in an i64 temporary and binds the selected
arm's value in its scalar type. Each `let name = try expression;` keeps
one scalar slot. A boolean success also needs a temporary i64 until the
error check finishes. Subsequent bindings can reuse it. Bindings in the
same block share one error exit.

Each record counts as one Oil parameter and uses one physical slot per
field, including in a local binding or fold accumulator. Eight parameters
of eight fields each fill the 64-slot budget. Accessing a field directly
on a binding needs no extra slot. Selecting a field after the first on a
computed record can use one temporary slot, released immediately after
the read. Positional constructors and labels in declaration order need
no slots for reordering. After evaluating all arguments, an out-of-order
constructor uses one temporary slot per field from the first misplaced
argument to the end. An update keeps the initial overrides that match
declaration order on the stack and uses one temporary slot per remaining
field, including inherited fields. A copy with no overrides needs no
temporary slots. These slots are released before the record is used.
Constructors do not count against the function limit.

Only the numeric pair can appear in an exported signature.
By default, exports with result parameters or returns get a generated
adapter for the [packed host interface](README.md#result-abi). Adapters
and output writers use the function body buffer and have their own slots
outside the source function count. `--wide-results` omits the adapters.
[Encoding tests](verify-encoding.mjs) fill the runtime function table
with distinct signatures alongside both writers and the output import.

Build one module per scene. Pass the dependencies and a small `main`
that calls setup and paint to the compiler in any file order. The
[Button integration check](verify-crude.sh) shows the full build and compares
the frame with the native program.

[verify-capacity.mjs](verify-capacity.mjs) checks exact fits and overflows,
including combined files, a chain spanning every function slot in each
mode, and a token-dense invalid input. The chain also checks that a call
back to the first function is rejected. The lexer reserves space for one
token per byte plus EOF. The final invalid example must reach the parser
and report its first byte. When a second compiler is available, the tests
compare both module bytes and rejection diagnostics.
