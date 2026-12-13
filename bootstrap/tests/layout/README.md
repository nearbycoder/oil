# Native compiler workspace checks

Run from the repository root with Python 3. The checker only reads source.
The test runner makes its builds and source mutations in temporary directories.

```sh
python3 -IB bootstrap/tests/layout/check.py --list
bootstrap/tests/layout/verify.sh -v
```

Each listed interval is `[first byte, first byte past the end)` in the same
33,554,432-byte workspace. One cell occupies eight bytes. Two intervals
may touch. They may share bytes only if their modeled lifetimes are disjoint.
The checker exits nonzero for missing source anchors, inconsistent bounds,
out-of-workspace regions and unexpected simultaneous overlaps.

Both Darwin drivers restrict each code write to the first 1 MiB of
the packed image. [Source preparation](../../targets/macos/prepare.oil)
specializes all four Linux output guards before either driver is built.
The [probe](darwin.oil) checks exact fit and one byte over for single
bytes, halfwords, words and instruction templates. A 40,000-loop input
must stop during emission, before literal relocation. The ARM64 driver
also checks the combined size of code and constants at relocation.

## Scoped calls and interpolation

The five layouts reserve two cleanup counters and 64 nine-cell
registrations at cells 547200–547777. A cleanup without arguments
still occupies a registration. Saved argument origins and region keys use
two 64-cell tables immediately afterwards. Each capture shares the local
slot budget of its body. New bodies clear both counters, including after
a forward-call restart. The lexer keeps its interpolation cursor and
512 opening positions at 4193600–4194112. Generic enum instances reuse
the nominal descriptor and width tables. The mutation tests independently
change allocation guards, strides, reset sites and readers.

## What the regions cover

- [layout.py](layout.py) reads selected allocation expressions, guards,
  strides and consumer addresses from [oil.oil](../../oil.oil). It also
  checks the largest literal hex template and builtin name storage. The
  source allocation includes the extra byte read to detect overflow.
  Statement map rows occupy the remaining token slots after EOF.
- Loading imports, ordering functions and emitting templates share 70,000
  cells. During ordering, chain bits, pending and callback receiver initials,
  callback masks, callback bits and five 513-cell stacks coexist. The Linux
  image holds temporary import tokens after the runtime prefix and is reused
  for map output after writing.
- The native drivers use all 70,000 cells for ordinary template decoding.
  With `--strict-borrows`, the decoder uses the first 12,000 cells. The
  `strict` ranges in the listing must fit within the ordinary decoder area
  and remain disjoint from one another. The first nonempty loan summary
  triggers ordering before publication so the [loan tables](../borrow-conflicts/)
  can reuse the graph storage.
  For models the compiler retires those summaries before ordering the
  generated driver. Only scalar model hooks cross that boundary.
- [check.py](check.py) checks both Mac literal tables and pools, packed
  code, flat output, page padding, export and signature sizes, SHA scratch
  and UUID storage. ARM64 map builds save source and tokens across signing
  in two pieces on either side of live code. Intel copies code before its
  larger flat output can overwrite the packed copy.
- The single-file adapters omit the import loader. The ocheck model includes
  the 65,536-byte request, preserved retry state, cached text, tokens and
  rows, saved header, response buffer, zero source and reset spans. It also reserves
  olsp's peer and progress cells. The listener reuses image storage outside
  emission. Its entire reply must fit after the cycle coordinates, including
  space for the EOF checkpoint. The oarray model checks discovery edits,
  template and output bounds, and reuse of the token table on recheck.

## Local facts and exact loans

All five layouts reserve these cells during compilation. The local facts,
field pairs and active loans can all be live at once.

| Cells, inclusive | Contents |
| --- | --- |
| 549536–549663 | 64 pairs of field origins and facts, immediately after the field bounds |
| 1718794 | Current span, position, transfer interval, byte length plus one, tagged fact or record row |
| 1718795 | Number of active loan stack entries |
| 1718796 | Most recent decoded literal length in strict mode |
| 1718797 | Checked profile flag, which enables strict borrows and must-use checking |
| 1718798–1718799 | Published and tentative lower bounds of the nested slice windows |
| 1718812 | First staged capture header, or zero |
| 1719744–1719807 | One fact per local descriptor, immediately after the boolean exclusions |
| 1719808–1719871 | Stack of live loan spans |
| 1719880–1719943 | Symbolic aliases indexed by local slot |
| 1719944–1719946 | Current alias, published cursor and tentative cursor |
| 1729220–1729999 | Alias nodes and saved record arguments between parser frames and plans |

The descriptor type determines how to read a local fact. Binding a slice
clears the entry in both modes. Strict checking also clears it for bytes,
unsigned words, booleans, options, results, enums and records before
storing a fact.

- An absolute slice span packs the byte start above its length. Zero means
  unknown. Bit 31 without a parameter marks an empty or invalid view,
  cleared on borrowing. In `--checked` mode a borrow of unknown extent
  without a formal origin uses 33,554,433. This sentinel exceeds the
  workspace by one byte. Only the uncertainty check uses it as evidence
  against a write. For bytes, `simple` saves the decoded length
  plus one, so a known empty literal is distinct from an unknown length.
  Immutable aliases and selected branches preserve this fact.
- A selected unsigned position uses the value plus one through the
  one-past-end position. Larger values, including the largest unsigned
  word, use 33,554,434. Zero means unknown. A branch can keep a selected
  position even when the ordinary integer bounds cover both arms.
- For a tagged value, the high six bits hold a one-based tag or zero
  for unknown. A result uses the low two of those bits and can carry
  an enum or option tag above them. The low 58 bits can hold the exact
  span of a selected slice or the position of an unsigned enum payload.
  A nonempty span's start fits in 25 bits.
- An immutable record stores a row address, or zero
  for an opaque value. For a binding at slot `s`, logical field `i` uses
  cells `549536 + 2 * (s + i)` and the next cell. An unsigned field
  holds zero origins and a position. Other non-slice fields clear both
  words. The whole record must fit before binding, and each
  field consumes at least one slot. An option consumes two slots and an
  array can consume eight. Each advances the logical field index by one.
  Anonymous slots have no name.

Fixed array IDs 21–28 hold one through eight unsigned words. IDs 29–40
hold one through four options of a single scalar type. An option uses two
slots even when absent. The local and argument limits count both words.
A checked update reserves a result tag as well, leaving space for at most
three options. Only unsigned arrays can use the single-word frame lookup.

### Array records and frames

IDs 46–61 encode four lengths of `[option<T>; N]` for each of four type
parameters. An array record can use 16 words across at most eight fields.
The nominal width table stores the word count multiplied by 16, up to
256. A record without an array still has an eight-word limit. A result
reserves one lane for its tag, leaving 15 for an array record or seven
for an ordinary record. Its frame uses the larger of the two payload
widths plus one. A specialized result keeps both nine-bit type IDs, four
substitution nibbles per arm in bits 21–36 and 37–52, and bit 53 as a marker.

When the parser defers inference for an all-`none` array, the temporary
field ID records the observed length. The checker follows that length
through the stack pops and constructor width check. The probe fills a
16-word record using a later scalar to establish the payload type, then
checks a matching update and rejects one missing element.

The last word occupies lane zero. Projection counts the words of all
following fields and moves the selected lanes in ascending order. The
result tag goes in lane one. On x64, lane eight uses r11 and lanes 9–15
use the low words of xmm0–xmm6. On ARM64, lanes 0–8 use x0–x8 and lanes
9–15 use x10–x16. This leaves x9 free for far frame addresses and the
unsigned array update path. Calls allow 16 argument words plus one extra
word per outer option or result tag. Every word counts toward the
64-slot local limit.

Word 6 of a local descriptor can forward a parameter through immutable
unsigned or slice bindings. Strict binding clears this word before reuse.
The checker requires eager evaluation below the body block because a
changing slice accumulator can use the same word for an origin mask.

An origin mask can use all 64 bits. A temporary field's separate span
word uses its low 57 bits for the span. Its high seven bits identify
earlier fields that share an expired origin. An update drops links to
replaced fields. Binding preserves surviving origins and adds a bit for
the field itself and each linked earlier field. Both binding and projection
strip the links before the span can become a loan.

Each successful binding pushes at most one loan. The 64-slot local limit
therefore bounds the loan stack. A block saves the loan count in frame
word 13 alongside the local count in word 1. It restores both on exit,
so sibling arms can reuse the same storage. Each function header starts
the loan count at zero, including after a forward-call restart.

## Strict helper summaries

The `loan pairs` area at cells 1950800–1999951 holds one three-cell row
per function descriptor, including space for the builtin prefix. Descriptor
`d` uses row `(d - fnbase(0)) / 7`. Cell 1718788 holds the address of the
first descriptor with a published summary. Zero means none. Earlier rows
may still contain graph data. From that descriptor onward, each successful
body overwrites all three cells, even for an empty summary.

The low byte of the first word selects the interpretation.

- Zero marks a row of parameter pairs. Each parameter can pair only with
  earlier parameters, leaving the byte for parameter zero free. Eight
  8-bit masks and eight 16-bit masks cover all 120 possible pairs.
  The unused bits above those masks, excluding the low byte, hold 64
  more bits. For a paired `slice_put`, these encode a marker, a 25-bit
  index, a five-bit optional parameter, an uncertainty bit and two
  16-bit masks naming readers and writers. Checked calls use bit 31 of
  the unpacked facts when a pair row cannot retain a simultaneous write.
  The marker occupies bit 9 of the first word. Writer 15 occupies bit
  63 of the third word.
- A [straight-line store](../helper-overlap/) uses kinds 1–4 for
  `packed_set`, `packed_put_word`, `put_cell` and `slice_put`. The first
  word can also hold a one-based byte value parameter above the kind.
  The other words hold the destination and the slice view. A symbolic
  destination packs a one-based parameter above a 32-bit addend.
- Kinds 5, 7, 8 and 9 represent `packed_copy`, `packed_read`,
  `packed_remove` and `bytes_to_cells`. The count sits above the low
  byte, with bit 63 reserved for conditional execution. The other
  words hold the destination and auxiliary operand (source, zero,
  removal table or cell capacity). Each can hold an exact value, a
  parameter with an addend or two inclusive 26-bit bounds marked by
  bit 52. Values above the workspace clamp to 33,554,433.
- Kind 6 holds the start and exclusive end of an ordered sequence of
  three-cell writes. Bit 8 marks missing information, giving 262 for an
  incomplete row. Bit 9 marks capture events so the caller does not
  repeat output after replay. See [helper lifetimes](../helper-lifetimes/).
- Kind 10 holds a capture event. Bits 8–33 and 34–59 encode the local and
  incoming output counts. The mode starting at bit 60 selects a close
  (0), a pending capture (1) or a possible close (2). The remaining
  words hold the destination and capacity as separate transfer operands.
- Kinds 65–68 combine two fixed-width stores. Bit 6 marks the first
  kind. Words 0 and 2 each hold a kind byte, five bits for the value
  parameter, 26 bits for the slice length and 25 bits for its start.
  A zero length can identify a symbolic slice, with the parameter number
  in the start field. Word 1 packs the two destinations into 32-bit
  halves, each with a 25-bit addend below the parameter number.
- Kind 128 marks a pure function returning a known enum slice. Word 1
  holds the tagged fact and word 2 is zero. The length fits in 26 bits,
  leaving bits 26–30 for a one-based slice parameter. With a parameter,
  zero length means the entire argument. Otherwise the caller checks
  the relative view against the actual span. Relative spans cannot
  enter the local loan stack.
- Kind 130 holds the encoded output count in word 1. A direct call or
  a single-handler `run` can append that count to an active capture.
  A possible capture begin prevents this summary.
- Kind 132 returns a slice view in word 1. A caller can substitute a
  parameter, resolve a saved alias node or use a concrete span directly.

Root words 9–11 collect pairs and word 12 masks the formals. Words 13–15
stage the first fixed-width store. A terminating primitive can set the
next free store kind to 255 to suppress later stores. A second store
and the first eligible transfer have separate storage in the root operand
row. When the body ends, parameter pairs
take priority over an extended sequence, followed by compact stores or a transfer.
Capture, output and returned slice summaries require an otherwise empty row.
The compiler publishes only words 9–11 of a successful body.

### Shared store and window arena

In strict mode cells 1950192 and 1950799 separate the extended storage
from the last argument row and the first function summary, respectively.
Ordering may reuse these cells and the arena before publication.

| Cells, inclusive | Contents |
| --- | --- |
| 1950193–1950195 | Reusable triple for the third and later fixed stores |
| 1950196–1950197 | Published and tentative next store addresses |
| 1950198 | Attempt count above three flags for a required sequence, missing information and a wide operand |
| 1950199 | Uncertainty for the current call |
| 1950200–1950798 | 599 cells shared by ascending store triples and descending nested window pairs |

Each triple contains the header, destination and auxiliary operand.
Three fixed stores require an extended sequence. Two writes also need
one if either is a transfer, a capture event or a store with an alias
node or relative slice window. A nested view
whose end shrinks still requires the whole earlier request to fit.
Its pair stores the composed span and the minimum parent length. The
view encodes the pair address in its high word, the one-based parameter
in bits 26–30 and the pointer marker in bit 31.

The cursors may meet. A complete arena can hold 199 triples and one
window pair. Each strict header restores the tentative cursors from the
published ones, initializing both ends when no row has been published.
Kind 6 commits both cursors. Kinds 4 and 132 commit only the window cursor.
Unpublished triples can be overwritten by the next body. A checked call
can report an unresolved write when a sequence is truncated. A known
overlap takes priority. The legacy strict profile can miss an omitted write.

### Forwarded aliases and region keys

The 780-cell alias pool fits 156 five-cell nodes. Each stores an operation,
formal reference, two operands and an optional window. Bits 61 and 31
mark a pointer, with the cell address in bits 32–60. The last valid
node starts at 1729995. Record arguments share the pool and reserve one
cell per field. A strict header restores the tentative cursor from the
published cursor. A transcript, a returned slice or a fixed write can
retain nodes across headers.

The compiler recognizes the [region library](../../lib/regions/regions.oil)
before ordering user functions. Its tables fit between the token and
function tables.

| Cells, inclusive | Contents |
| --- | --- |
| 1598600–1598607 | Library token, published and tentative ends, expression start, end and key, conflict kind and scan cursor |
| 1598620–1598683 | One key origin per local slot |
| 1598700–1599211 | Sixteen arguments for each of the first 32 frames |
| 1599212–1599979 | 256 triples shared by summary headers and effects |

Frame 32 and deeper use unknown arguments. A region header stores the
function descriptor, exclusive end and returned key. Each effect stores
a key, relative offset and count. Key zero identifies the directory.
The body reserves its header first. Only successful bodies can advance
the published end, and a header that would exceed the pool stays unpublished.

## Caller scratch

Each of the 512 parser frames has a three-cell `call loans` row at
1927200–1928735 and a 16-cell `argument origins` row at 1942000–1950191
in strict mode. User calls with published pairs save argument origins.
For paired writes, frame word 5 marks arguments with a single root
or no root and an exact span. Their operand words use the low 57 bits
for the span and the high seven for a one-based root or zero. Other
origin masks retain all 64 bits. Frame word 8 holds the decoded write.
For two fixed stores, words 8 and 5 keep their writer origins separately.
Store helpers and tracked builtins save operands. A constructor, update or
branch can use all 16 cells for eight field pairs in declaration order.
A branch returning a scalar or tagged fact uses word zero. Its selector
and match input use the first two cells of the separate three-cell row.
An enum match saves its original subject in the third cell. A failed
guard leaves that fact available to a later arm for the same tag.
Guard frame word 9 points to the saved subject so a successful guard
can clear it. On a skipped path the checker withholds scalar positions.

Each 68-cell effect plan holds up to 32 descriptor and selector pairs in
words 3–66. The first handler always runs, so word 4 can hold its input.
Extending a plan copies this word. At `run`, operand zero receives that
input and operands one and two receive the services in order. Only the
first handler can supply a store summary. Word 67 still holds the extra
stack space for recovery.

The root continuation never evaluates arguments. Nested calls can use all
16 of its operand cells by absolute address.

| Cells, inclusive | Contents |
| --- | --- |
| 1942000–1942002 | Pending transfer kind and count, destination, auxiliary operand |
| 1942003–1942005 | Second fixed store kind, destination, slice view |
| 1942006–1942007 | Candidate loop length and current expression |
| 1942008–1942009 | Initialized byte interval and its value expression |
| 1942010–1942012 | Three recent byte stores, newest first |
| 1942013–1942014 | First capture destination and capacity |
| 1942015 | Incoming capture prefix |

Each strict header clears the compact and temporary store kinds, the
transfer kind, all seven byte fact cells and the capture header.
Inactive payloads may remain.
Even ordinary headers clear 1942006 because ordering can leave a stale
loop length. A complete, unconditional fill can establish a byte interval
if every value fits. A single overwrite inside the interval invalidates
it. A recent store packs the address plus one above its eight-bit value.

The root call-loan row at 1927200–1927202 tracks a local stdout capture.
Its first cell holds zero for idle, one for uncertain state, two after
an unconditional exit or the output length plus three. Exact counts
saturate at 4,194,308. Bits 23 and 24 mark a possible upper bound and
an unknown count. Bit 25 marks a linear count with a five-bit parameter,
ten-bit step and ten-bit prefix. The next two cells hold the destination
and capacity in cells. Each strict header resets the first cell, including
after reordering or a rejected body. An eager `capture_end` checks the
committed length against the loans live then. An `if` frame uses call-loan
words 1 and 2 to save the entry and then-arm lengths. A counted loop uses
words 0–2 for its lower bound and both entry lengths. The upper bound is
in frame word 9. In the separate argument row, slot 0 identifies a formal
loop count for output. A fold uses slots 1 and 2 for its initializer and
body cursor.

The last root operand, 1942015, counts output assuming the caller already
has a capture open. A strict header starts at three for functions with
the stdout effect and zero otherwise. An eager end saves both counts in
the event header and clears both active prefixes. A relay adds its prefix
to the callee's count and checks the result against the caller's capacity.

In a function descriptor, bits 0–7 of word 5 hold the argument count
and bits 8–12 hold the extra stack words. Strict mode uses bit 13 for a
possible workspace write and bit 14 for a possible capture begin. Bit 15
marks a callback dependency. All three flags propagate through callers.
Direct calls and deferred recovery mask the extra word count with 31.

These uses occupy distinct parser continuations. Nested expressions
advance to a new row. An immutable binding copies temporary field pairs
to the local table before the next expression can overwrite them.
A request for ordering abandons active frames before graph traversal
can overwrite the rows. The next body starts at the root again.

The [ocheck reset](../../tools/ocheck/checker.oil) stops just before
549536, 1718788, 1718794 and 1719744. Ordinary stream and editor sessions
use this selective reset. Even a [reused body](../../tools/ocheck/reuse.oil)
runs the header. Fresh bodies clear each slice slot on binding.
With zero live loans the loan stack is unused. Cell 20006 (`OLD_FIRST`)
keeps the first function token after a generic record prefix. Reuse checks
the rebuilt prefix against the saved boundary and source bytes before
examining cached rows.

The stream and [editor listener](../../tools/olsp/listener.oil) both
accept `--checked` for a whole session. The listener also supports
`--strict-borrows`. In these modes the checker skips body reuse and
restarts after each success or diagnostic. The editor connection and
reply survive. The restart discards helper summaries, field pairs, tags,
exact spans, byte lengths and cached bodies. The layout tests cover the
strict tables, option handling and restart order, including a pending retry.

## Evidence and limits

[verify.py](verify.py) changes actual source copies, including one-byte
overruns and a legal move to adjacent storage. On Linux x64 or ARM64 it
builds a fresh stage with the host seed and links probes with the real
ocheck and Mac selectors. [linux.oil](linux.oil) checks exact fit and one
byte over for both decoder capacities. It also measures both Linux runtime
prefixes against the 32 KiB pre-import reservation. Set `QEMU_AARCH64`
on x64 or `QEMU_X86_64` on ARM64 to run the other Linux seed, stage and
probes under emulation as well. Other hosts skip the emitter probes.
The Darwin driver runs on Linux and emits ARM64 code without executing it.

The Linux probe fills the tables and neighboring cells with a marker.
It reads the capture row and both guards after an exact fill, a nested
begin, overflow, commit and header reset. A Linux executable keeps an
operand live across a call with all three dependency flags and a two-word
result argument. The test checks the sum and the last committed cell
in ordinary and strict builds. Other probes combine a copy, two stores,
a periodic fill ending at the last workspace byte, three recent stores
and a capture commit. They also check the last two parameters as symbolic
capture bounds, both counts in kind 10 and the highest slice base in a
double store.

The probes check both 26-bit transfer bounds, the conditional bit and
the first capture header across a second event. They fill the alias pool
and region tables, try one extra allocation and check adjacent guards.
The recovery cases reject a body with one allocation left, then check
that a valid replacement still distinguishes adjacent and overlapping
writes. Dynamic transfers also distinguish the two borrow profiles at
the first byte outside the guaranteed prefix.

[wide.oil](wide.oil) runs ordinary, strict and checked Linux builds.
It reads all 16 lanes after a labeled update and fills slots 48–63 with
a final copy. A live addend survives a 17-word call. Both arms unpack
15-word generic records in slots 49–63. A separate reverse-labeled
constructor puts eight logical fields totaling 16 words in frame 511,
with its last argument in frame 512. The tests reject an extra argument
word, local slot, record word, payload word or nesting level.

It checks all 64 loans, byte lengths, scalar slots and field pairs in
ordinary and strict mode. It distinguishes zero, the last byte, the end
of the workspace, an out-of-range value and an unknown position. It
checks both option tags inside a successful result in either arm order
and unpacks the eighth enum variant inside an error into the last local
slot, with the slice at the last workspace byte. A pure enum wrapper
selects that same byte through its sixteenth parameter. Repeated guards
reuse slot 63 with and without a known position. A
reverse-labeled constructor fills frame 511's operand row while its
arguments use frame 512. A 16-argument helper fills the same row after
ordering has cleared the overlapping pending name initials. A zero-argument
call uses the final call-loan row. A deferred call in frame 511 checks
the input and two services. A separate test fills all 32 plan steps.
Two independent groups of aliases in slots 56–63 exercise the highest
link bit while keeping the groups distinct.

The probe reads the entire root operand row and its two neighbors,
including the strict decoder's last cell. With 64 live loans, 507 nested
`wrap_add` calls place a copy helper in frame 511 and its arguments in
frame 512. The helper can stage a copy or preserve an earlier candidate.
Both drivers accept a destination just beyond the last loan, reject a
one-byte overlap in strict mode and reject one more nesting level.

The probe also reads back all 16,384 summary rows and both guards. It
checks the unpublished prefix, all 120 pairs in one body, all four fixed
stores, a copy with symbolic offsets, and clearing of empty rows. Separate
runs combine all pairs with a store through the last parameter and
reverse the endpoints of a forwarded write. The probe also checks
packed roots for slots 62 and 63 in the penultimate caller row. Other
runs fill the last three cells with a slice store and a copy. A pair in
the third word alone takes priority even with both candidates staged.
The Linux compiler rejects one extra function in both modes. A forward
call tests restart after staging a copy. Both drivers check that a
rejected store or copy leaves the next descriptor clean and that a later
valid writer still reports overlap at its call site.

The arena probe checks mixed writes in both orders, replay into a second
sequence, an empty incomplete row, and checked pair facts. It fills all
599 cells in both allocation orders and checks the raw payloads, guards
and cursors after one more write or nested bound. The final write uses
the sixteenth formal. The Linux and Darwin drivers check its call site
with a six-byte parent, a five-byte parent, an empty loan and a loan of
unknown extent.

Both drivers check the 65th slot, excess fields, the 512-frame nesting
limit, sibling scopes, a successful `try` payload and an update of two
views whose original local has gone out of scope. An escaped two-byte
literal exercises both decoders with a loan in the second or third
destination cell.

This is a consistency test for reviewed expressions. Equivalent refactors
may require updating anchors. New accesses, computed offsets and paths
outside those expressions need manual review. Lifetimes and bounds such
as eight leading argument IDs, one token per source byte and one copy per
imported token are modeled assumptions. Reset checks cover selected spans
and instruction prefixes, without proving complete initialization or
machine-code behavior. The 32 KiB pre-import reservation is measured for
Linux and ARM64 Mac only. Independent Windows, Wasm and reference compilers,
private mappings and application workspaces are outside this check.
