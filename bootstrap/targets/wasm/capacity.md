# Sizing an Oil WebAssembly build

The default compiler targets small statically checked modules. For a larger
interactive scene, place `--runtime` before the first path. The compiler
still checks types and effects. This mode permits additional operations
with runtime checks, so the caller must handle traps.

| Per module | Default | `--runtime` |
| --- | ---: | ---: |
| Combined source bytes | 65,536 | 262,144 |
| Source functions, including exports | 256 | 1,024 |
| Record declarations, enum declarations and distinct enum instances combined | 256 | 256 |
| Type parameters per generic record or enum | 1–4 | 1–4 |
| Unsigned constants | 2,048 | 2,048 |
| Pending operators and opening parentheses per constant expression | 512 | 512 |
| Fields per record | 1–8 | 1–8 |
| Words per record with an array field | 1–16 | 1–16 |
| Words per other record | 1–8 | 1–8 |
| `u64` elements per fixed array | 1–8 | 1–8 |
| Scalar options per fixed array | 1–4 | 1–4 |
| Variants per enum | 1–8 | 1–8 |
| Words per result arm carrying a record with an array field | 1–15 | 1–15 |
| Words per enum variant or other result arm | 1–7 | 1–7 |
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

An [enum instance](README.md#generic-enums) has the width of its widest
variant plus the tag. Even an enum with only bare tags reserves one
payload slot. Each distinct ordered substitution uses a separate
nominal table entry. For example, one generic enum declaration and
255 different instances fill the table.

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
`bool` and two per option. Array fields use the same slots as a standalone
array. Wasm counts each record as one of the 16 Oil parameters and charges
all its words against the 64-slot budget. Eight concrete records of eight
words each can fill those slots when none has an array field. A parameter
containing a [generic record](README.md#generic-records) or a record with
an array field, including in either result arm, enforces a 16-word limit
across all arguments. Only top-level result and option tags are free.
All substitutions of a record share one nominal descriptor.

The layout is a sequence of Wasm values. Fields follow declaration order
and each array follows index order. There is no linear-memory address,
alignment gap or extra indirection at the eight-word boundary. For a
record with `id: u64` and `stops: [option<u64>; 3]`, the sequence is one
i64 followed by three (i32, i64) pairs. Adding a fourth stop makes nine
slots. In a result with a `u64` error, the two sizes become eight and ten
slots respectively. The result starts with an i32 tag and widens all
inner tags to i64. A sixteen-word record fits by itself. Putting it
inside a result would require a seventeenth slot.

A [fixed array](README.md#fixed-arrays) uses one i64 slot per `u64` or
an i32 tag and an i64 payload per option. It needs no record or enum
descriptors. Functions with an array parameter,
including an array inside a result, enforce the native limit of 16
argument words across all parameters, excluding only top-level result
and option tags. With `a[K]` or `r.items[K]`, a binding read loads just
the selected element. A computed array read drops the suffix and needs no temporary
locals. For an option after the first, a private helper keeps the last
tag and payload of the remaining prefix. Three helpers cover all positions.

`array_get` passes all elements followed by the index to a private Wasm
function shared by reads of the same length and element width. At most
eight functions handle unsigned arrays and four handle option arrays.
They use i64 comparisons and selections. An option read returns the
result tag, the option tag widened to i64 and the full payload. On a
miss, the last two words hold the index and zero.

`array_set` also passes the replacement after the index. One private
function per length and element width returns the result tag and one
i64 per array word, including each widened option tag.
A miss puts the full index in the first payload word and zeros in the
rest. The seven-word payload limit permits seven unsigned elements or
three options. Neither checked operation needs caller temporaries.

An `array_with` update needs no temporary locals in the caller and
emits no runtime index. For a binding, the compiler loads the unchanged
slots around the replacement. For a computed array, it can drop the
last element directly when replacing it. Earlier positions use a private
Wasm function to return the replacement followed by the unchanged tail.
Updates with the same tail length and element width share one function,
at most seven for unsigned arrays and three for option arrays.
None of these operations require linear memory for array storage.

A [collection loop](README.md#collection-loops) holds the saved source,
the current item, a counter and a limit. An array of eight integers
uses eleven slots in the loop. Four options use twelve. Byte strings
and slices use four, whether or not an index name is present. The
compiler releases all these slots at the end of the loop body.

[Interpolated output](README.md#interpolated-output) uses one slot per
field and none for literal text. [`format`](README.md#format-a-snapshot)
also keeps the destination and capacity, so at most 62 fields fit in
an otherwise empty function. A field's own temporary slots count while
it runs. The text shares the 65,536-byte decoded literal pool with
ordinary strings. Double braces count as one decoded byte each.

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
array helpers, format helpers and output writers use the function body buffer and have
their own slots outside the source function count. `--wide-results` omits
the adapters.
[Encoding tests](verify-encoding.mjs) fill the runtime function table
with distinct signatures alongside all 22 unsigned array helpers,
13 option array helpers, the byte, signed and unsigned writers, four
format helpers and the output import.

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
