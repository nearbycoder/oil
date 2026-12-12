# Freestanding AWK interpreter

The [interpreter](../engine.oil) evaluates pattern and action programs in
Oil. The Linux executable uses the Oil seed's kernel primitives. GNU awk
and Python are used only to test the implementation.

Build from the repository root in Bash. Choose an unused output path.
On Linux ARM64, substitute the ARM64 seed in the first line.

```sh
./bootstrap/seeds/oil-linux-x64 build --must-use --strict-borrows \
  bootstrap/tools/oawk/{number,regex,records,engine,main}.oil -o ./oawk
printf 'west 2\neast 3\nwest 7\n' | ./oawk '
  { total[$1] += $2 }
  END {
    PROCINFO["sorted_in"] = "@ind_str_asc"
    for (region in total) printf "%s %04d\n", region, total[region]
  }'
```

The two output lines are `east 0003` and `west 0009`.
The [CLI guide](../README.md) describes field separators, CSV and the
specialized projection and column-total paths.

## Supported programs

* Independent `BEGIN`, `BEGINFILE`, record, `ENDFILE` and `END` rules.
  A pattern alone prints each matching record. A range includes both
  endpoints and can remain active across files.
* Conditional and counted loops, `do … while`, array iteration, `if`,
  `else`, `break`, `continue`, `next`, `nextfile` and `exit`.
* `switch (expr)` evaluates its selector once and selects the first matching
  `case` or the optional `default`. Numeric and string constants use AWK
  comparison rules. Regex literals match the selector text. Cases fall
  through until a `break`, which leaves the nearest switch or loop.
  `continue` always targets the enclosing loop.
* Variable and field assignment, including indirect fields, compound
  arithmetic, prefix and postfix updates, implicit concatenation,
  comparisons, regular-expression matching, short-circuit Boolean
  operations and conditional expressions. A field assigned a number retains
  the original binary64 value after rebuilding the printable record.
* `IGNORECASE` folds ASCII letters for string comparisons, `index`, regular
  expressions (including regex field and record separators) and sorting.
  Array keys and one-byte string delimiters remain case sensitive.
* Associative arrays, subarrays, `in`, `delete`, composite keys joined with
  `SUBSEP`, `length`, `isarray`, `typeof`, `asort` and `asorti`. Test a
  composite key with `if ((region, month) in sales)`. Missing keys stay
  absent and each component is evaluated once in source order. Iteration
  snapshots keys so the body can delete or replace the original array.
  Use a built-in `PROCINFO["sorted_in"]` order for predictable traversal.
  All ten combinations of index string or numeric order and value string,
  numeric or type order with ascending or descending direction are accepted.
* Byte-oriented `length`, `substr`, `index`, `toupper`, `tolower`, `split`,
  `match`, `sub`, `gsub` and `gensub`. Captured groups include start and
  length metadata. Two-argument `split` respects CSV mode. The optional
  fourth array holds separators for explicit delimiters.
* `patsplit(text, fields, pattern, gaps)` extracts regex matches and stores
  the intervening bytes in `gaps[0]` through `gaps[n]` for nonempty input.
  Both arrays are cleared first. Omit `gaps` when only fields are needed.
  Omit the pattern too to use `FPAT`, initially `[^[:space:]]+`. A pattern
  such as `/[^,]*/` preserves empty fields. An empty pattern is an error.
* `print`, `printf` and `sprintf` with width, dynamic width and precision,
  padding, signs and alternate forms. Format conversions include
  `s c d i u x X o f F e E g G a A` and `%%`. Out-of-range unsigned
  conversions use general floating-point formatting. Ordinary print and
  concatenation respect separate `OFMT` and `CONVFMT` settings.
* [Finite binary64 math](../number/README.md), including `int`, `sqrt`,
  `log`, `exp`, `sin`, `cos`, `atan2`, `strtonum`, bit operations,
  octal and hexadecimal integer constants.

## Grouped updates

For `{ total[$1] += $2 }`, the parser resolves the two field numbers
once. Each time the statement runs, the interpreter reads the amount,
looks up the current key and updates the array with the same binary64
arithmetic as other expressions. Input keys keep their spelling, so
`01` and `1` can name different entries. After a field edit, the
interpreter uses the stored field type and value for both conversions.

This shortcut applies to standalone compound arithmetic and increment
or decrement statements on ordinary variables and single field keys.
Compound assignments require a numeric literal or a fixed field on the
right. Builtin variables, computed indices, nested targets and updates
whose result is used in an expression follow the general evaluation rules.

With the default whitespace separator the interpreter locates fields
on demand. Reading `NF` or rebuilding a record finishes the split.
Changing `FS` preserves the original split for the rest of the current
record. Assigning to `$0` starts a new split with the current settings.
The [grouping measurements](../../../../bench/updates/oawk-groups/)
include filtered totals, wide records and the separate packed sum path.

## Implementation boundaries

Each invocation parses one program of at most 4,096 source bytes. The
scanner pairs delimiters. An iterative work list builds expression trees,
and explicit execution frames handle conditions, loops and assignments.
Expression depth is bounded at 128 nested operations. Statement parsing
allows 128 active frames. These limits bound stack use without limiting
the number of iterations in a program.

Interpreter storage occupies workspace cells 2,300,000 through 3,399,999.
The persistent variable arena has 530,000 cells for names, array entries,
values and their buffers. A separate 400,000-cell arena holds temporary
values, traversal snapshots, sort tuples and formatted output. Deleted
array slots are reusable. Growing string buffers can consume additional
permanent storage. Long records that fit the reader can exceed these
limits during transformation. Numeric precision is bounded at 18 places
and format width at 131,072 bytes. The sparse table of typed field writes
has room for 7,333 entries, including the rebuilt record.

This implementation uses byte offsets and ASCII case conversion. It
does not implement arbitrary locales, user-defined functions,
custom comparison callbacks, external commands or redirected output.
Unspecified iteration order and ties between mixed sparse keys can differ
from GNU awk. Nonfinite arithmetic and some GNU format extensions are
outside the supported subset. See the [regex notes](../regex/README.md)
for pattern and capture limits. A syntax failure exits with status 1
if the parser can write its diagnostic. A failed diagnostic write or
a runtime failure such as division by zero exits with status 2.

## Verification

Pass a built command to the [generated tests](test.py). The programs
compare stdout bytes and exit status against GNU awk in the C locale.
They include deterministic random expressions, nested control flow,
replacement over short strings, formatting, array mutation and sorting.
The tested executable receives an empty command search path.

```sh
python3 bootstrap/tools/oawk/engine/test.py ./oawk
```

The [tool verification script](../verify.sh) also checks the build and
record reader. Set the matching QEMU environment variable there to test
the other CPU target.
