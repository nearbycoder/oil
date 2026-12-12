# Sizing an Oil WebAssembly build

The default compiler targets small statically checked modules. For a larger
interactive scene, place `--runtime` before the first path. The compiler
still checks types and effects. This mode permits additional operations
with runtime checks, so the caller must handle traps.

| Per module | Default | `--runtime` |
| --- | ---: | ---: |
| Combined source bytes | 65,536 | 262,144 |
| Source functions, including exports | 256 | 1,024 |
| Record and enum declarations combined | 256 | 256 |
| Type parameters per generic record | 1–4 | 1–4 |
| Unsigned constants | 2,048 | 2,048 |
| Pending operators and opening parentheses per constant expression | 512 | 512 |
| Words per record | 1–8 | 1–8 |
| Elements per fixed array | 1–8 | 1–8 |
| Variants per enum | 1–8 | 1–8 |
| Words per variant or result payload | 1–7 | 1–7 |
| Decoded literal bytes | 65,536 | 65,536 |
| Function body buffer, bytes | 524,288 | 524,288 |

Each boundary between input files adds one line feed to the source count.
For example, three inputs totaling 262,142 bytes use the full runtime
allowance. These limits are independent. A small source can still exhaust
the code buffer. Host memory, cell storage and runtime snapshots do not
consume the literal pool.

Each source function has room for inclusive bounds on all 16 parameters
and its return type. Signed and unsigned integers each use one i64 slot.
A range annotation uses no additional Wasm local.
The [constant evaluator](README.md#unsigned-constants) uses a separate
stack for initializers, unsigned range endpoints, array lengths and the
indexes in `a[K]` and `array_with`. A reference reads a previously
evaluated value, so a chain of 2,048 declarations adds no nesting.
The [constant tests](verify-const.mjs) fill the constant, type and
function tables together in each mode.

An [option](README.md#scalar-options), [enum](README.md#enums) or
[result](README.md#typed-results) counts as one Oil parameter.
Parameters, locals and fold accumulators each use
one i32 tag and as many i64 slots as the widest payload, even when the
active variant is smaller. Every option uses two slots, including `none`.
In `result<option<T>, u64>` the inner tag widens to i64. The result uses
three slots, including on failure. A function taking this result applies
the native 16-word argument limit across its parameters. Only top-level
result and option tags are free, so eight such results fit.
An enum carrying a six-word record fits inside a result. Together the
two tags and six words use eight slots. Packing
a payload with i32 components can temporarily use one i64 slot per word
after the first i32.

A `match` with named arms saves all payload words and binds the selected
value in its own type. Enums with more than two variants also need one
i32 tag temporary, as do two-variant matches that start with a guarded arm.
Each guard shares its payload binding with its body. The compiler
releases that binding and the guard's parser frame before the next arm.
A final enum wildcard can reuse the saved tag and payload slots. A lone
wildcard drops the evaluated subject directly and needs no dispatch slots.

Each `let name = try expression;` keeps the success value's slots.
Its i64 slots can hold the raw payload
during the error check. Extra words and i32 components need temporary
i64 slots until the check finishes. Bindings in the same block share one
error exit. A deferred `run` saves one slot per service and temporarily
saves the payload between steps.

A [record](README.md#immutable-records) uses one slot per integer or
`bool` and two per option, including in a local or fold accumulator.
Four options fill a record. Wasm counts each record as one of the 16
Oil parameters and charges all its words against the 64-slot budget.
Eight concrete records of eight words each fill those slots. A function
with a [generic record](README.md#generic-records) parameter enforces the
native 16-word limit across all arguments, excluding only top-level
result and option tags. All substitutions of a record share one nominal
descriptor. A plain parameter uses one slot and an optional one uses two.

A [fixed array](README.md#fixed-arrays) uses one i64 slot per element
and no record or enum descriptors. Functions with an array parameter,
including an array inside a result, enforce the native limit of 16
argument words across all parameters, excluding only top-level result
and option tags. With `a[K]`, a binding
read loads just the selected slot. A computed read discards the other
elements on the operand stack and needs no temporary locals.

`array_get` passes all elements followed by the index to a private Wasm
function shared by reads of the same length. At most eight such functions
are needed. They use i64 comparisons and selections to return the usual
result tag and payload. The call needs no temporary locals in the caller.

`array_set` also passes the replacement after the index. One private
function per length returns the tag and one i64 per array element.
A miss puts the full index in the first payload word and zeros in the
rest. The seven-word payload limit permits up to seven such functions.
The caller needs no temporary locals for the update.

An `array_with` update needs no temporary locals in the caller and
emits no runtime index. For a binding, the compiler loads the unchanged
slots around the replacement. For a computed array, it can drop the
last element directly when replacing it. Earlier positions use a private
Wasm function to return the replacement followed by the unchanged tail.
Updates with the same tail length share one function, at most seven
per module. None of these operations require linear memory.

Projecting a field directly from a binding or selecting the first field
of a computed record needs no temporary slots. A later computed field
needs one temporary per word, released immediately after the read.
Positional constructors and labels in declaration order need no slots
for reordering. After evaluating all arguments, an out-of-order constructor
uses one temporary slot per word from the first misplaced argument to
the end. A copy with no overrides needs no temporary slots. If the base
and all overrides emit only local reads, the compiler loads the selected
slots in declaration order with no temporaries. Other updates keep the
initial overrides that match declaration order on the stack and use one
temporary slot per remaining word, including inherited fields. These
slots are released before the record is used. Constructors do not count
against the function limit.

Only the numeric pair can appear in an exported signature.
By default, exports with result parameters or returns get a generated
adapter for the [packed host interface](README.md#result-abi). Adapters,
array helpers and output writers use the function body buffer and have
their own slots outside the source function count. `--wide-results` omits
the adapters.
[Encoding tests](verify-encoding.mjs) fill the runtime function table
with distinct signatures alongside all eight read helpers, seven fixed
update helpers, seven checked update helpers, the byte, signed and
unsigned writers and the output import.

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
