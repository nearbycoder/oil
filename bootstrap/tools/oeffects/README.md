# oeffects

`oeffects` infers the smallest `needs` set for each function in a closed
bundle of freestanding Oil source. It proposes edits, shows which calls
account for each capability and exits without changing files or running
the input. The compiler still checks explicit effects. Removing excess
permissions is optional, and adding permissions deserves review.

## Try it

Run in Bash from the repository root on Linux x64 or ARM64. The build
destination must be new.

```bash
work=$(mktemp -d)
bootstrap/tools/oeffects/build.sh "$work/oeffects"
printf '%s\n' 'fn main()->unit{greet()}' \
    'fn greet()->unit needs{fs}{write("hello")}' > "$work/example.oil"
"$work/oeffects" --explain main "$work/example.oil" || test "$?" = 1
"$work/oeffects" --all bootstrap/effects.oil
```

The first report proposes adding `stdout` to `main` and replacing `fs`
with `stdout` on `greet`. These fields from the two rows explain the
edits. The chain ends at the builtin that requires permission.

```json
[
  {
    "name": "main",
    "chains": {"stdout": ["main", "greet", "write"]},
    "fix": {"byte": 15, "endByte": 15, "expected": "", "replacement": " needs { stdout } "}
  },
  {
    "name": "greet",
    "missing": ["stdout"],
    "excess": ["fs"],
    "via": [{"effects": ["stdout"], "byte": 52, "builtin": "write"}],
    "fix": {"byte": 42, "endByte": 51, "expected": "needs{fs}", "replacement": "needs { stdout } "}
  }
]
```

## Reading the result

```text
oeffects [--json] [--all | --explain NAME] [--] [FILE ...]
oeffects --help
```

JSON is the default. Supply files in compiler order, or omit all paths to
read one bundle on stdin. Use `--` before a leading dash in a path. Pass a
complete bundle without `use` directives. The tool never follows imports.

| Exit | Meaning |
| --- | --- |
| 0 | No changes suggested, or help requested |
| 1 | At least one proposed change, including excess permissions alone |
| 2 | Usage, input or analysis error. Discard any incomplete output |

A completed analysis returns one `oil.effects.v1` object with `ok: true`.
`total` counts all functions and `changes` counts edits. The default
`functions` array includes changed functions and the functions needed to
explain their inferred sets. A clean bundle gives an empty array.
`--all` includes every function, including pure and unused ones.
`--explain NAME` adds the named function, its supporting rows and a
`chains` object on that row. Both options retain the entire edit plan.

* Each row has a unique `name`, a `file` index into `files`, a file-local
  `byte` at the name, and `declared` and `inferred` arrays in compiler bit
  order. An empty set means pure. Rows follow source order.
* Each inferred capability has one witness in `via`. Follow the same
  capability through the row named by `call` until reaching `builtin`.
  Multiple capabilities can share one site. `byte` points to the call or
  handler name in the row's file. A handler also has `runByte` at the
  first `run` that activates it. The first contributing site in source
  order wins. The tool shares common path suffixes even on long chains.
* A changed row also has `missing`, `excess` and one `fix`. Excess means
  no contributing site needs that permission after the other edits.
  An unchanged function can be necessary evidence for a changed caller.
* Each file has a `path` (null for stdin), combined `start` and length in
  `bytes`. As in [oindex](../oindex/), one LF separates adjacent inputs.
  Offsets count bytes from zero. `endByte` is exclusive.

Treat all fixes as **one proposal** against the exact original inputs.
Keep a stable snapshot, check each row's file and verify that the bytes
in `[byte, endByte)` equal `expected`. An insertion has an empty span,
so matching `expected` alone cannot detect stale input. Apply replacements
in descending byte order within each file on private copies. Run
`oil check --json` on the complete edited bundle and run its tests before
accepting any edit. Review effects on callers outside the bundle, public
contracts and `test_*` eligibility.

## How inference works

[The indexer](../oindex/) supplies the scanner, declarations and resolved
sites. An iterative traversal visits callees before callers, including
forward references across files. Each function starts with zero supplied
capabilities for [olint's effect and scope analysis](../olint/effects.oil).
Its callees now carry their inferred masks. This gives the union required
by the body, independent of the original annotations. For example, if a
pure helper declares `fs`, removing that declaration can fix an otherwise
pure caller without granting it filesystem access.

* The [generated builtin table](../olint/builtins.oil) supplies the effect
  bits. Arithmetic, slice descriptions and ordinary constructors can be
  pure. `cell` needs `native`, `read_byte` needs both `native` and `stdin`,
  and `loopback_listen` needs both `local` and `network`. A result type
  alone implies no permission.
* All arguments, record overrides and update bases count. The checker
  inspects both branches, every match guard and arm, both sides of short
  circuits, loop headers and bodies, even for constant conditions or empty
  ranges. An enum payload is visible in its guard and its body. For
  [options](../../tests/option/), the operand of `some` and both arms of
  the match contribute their own effects. For an [option field](../../tests/record-options/),
  the checker also counts effects in each override and the base expression,
  including a base whose optional value is replaced. A final wildcard arm also
  contributes its effects. Only identifiers can witness an effect.
* [Constants](../../tests/const/) supply values for unsigned bounds.
  Signed arithmetic and concrete `i64` fields are pure. Recheck signed
  intervals with the compiler. Constants, records and enums have no
  function rows. Constructing or
  projecting a [generic record](../../tests/generic-records/) adds no
  permission beyond the expressions it evaluates.
* [Callback parameters](../../tests/callbacks/) are pure. A receiver
  such as `fn apply(f:fn(u64)->u64)->u64{f(argc())}` still needs `args`,
  and callers inherit it through `apply`. The tool follows bare function
  names and forwarded callback parameters. It checks each named target
  against its inferred effects, so a redundant `needs` clause can be
  removed from an otherwise pure target in the same proposal.
* Constructing a [deferred plan](../../README.md#deferred-effects)
  evaluates its input. A dormant handler contributes nothing to its
  owner. `run` includes service expressions and all handlers in `defer`,
  `and_then` and `recover`, including recovery that may never execute.
  Parentheses and scoped immutable aliases preserve the handler chain.
  Builtins eligible as handlers use the same effects as their direct calls.

## Limits and verification

No partial plan is emitted for unresolved calls, handlers, effects,
imports, unsupported plan expressions at `run`, recursive cycles, impure
exports or impure callbacks. A callback target that depends on another
callback receiver, even through a helper or dormant deferred handler,
also stops the plan. The compiler forbids that dependency. Unknown
callback targets and computed callback arguments are rejected. A
declaration spanning files or a changed clause containing a comment
also stops the plan. Analysis errors have `ok: false` and `error.code`.
Scanner, I/O and structural failures retain the shared `oil.index.v1`
schema. Analysis locations use file indices, while reader errors use paths.

This is a source analysis. It can reject valid programs when the shared
resolver cannot determine a field, binding or plan. For example, a field
on the error payload of a recovered plan may remain unresolved. It can
accept partial bodies with unrelated syntax, type, borrow, range,
control-flow or model errors. Always recheck the complete edited bundle.
The [indexer limits](../oindex/#scope-and-verification)
include 2 MiB combined input, 524,288 tokens, 16,384 files and
declarations, and 8,192 nested delimiters. Scope tracking allows 64 live
names. The compiler allows 2,900 plan steps in total and 32 per chain.

Run [verify.sh](verify.sh) with Bash and Python 3.10 or newer. It builds
local stages from [the compiler source](../../oil.oil), builds both
Linux targets and checks their ELF layouts. On x64 set `QEMU_AARCH64`
to a local emulator, or set `QEMU_X86_64` on ARM64, to compare builds
and output bytes across CPUs. The suite applies edits to temporary
copies, rechecks them with the compiler and requires a second analysis
to propose no changes. It checks every [published signature](../../agent/),
single-permission omissions, shared call graphs, malformed inputs and
the maximum declaration depth. It also checks edits inside nested guards
and option arms, generic record updates and forwarded callbacks, including
refusal of indirect dependencies and impure targets. No primitive probe
is executed.

After changing compiler registrations, first refresh the shared
[olint contracts](../olint/#updating-compiler-contracts) and
[builtin inventory](../../agent/#refresh-and-verify). Then run
`python3 bootstrap/tools/oeffects/generate.py --write` to update
[shapes.oil](shapes.oil), which adds arities, handler service signatures
and output labels. Running the generator without `--write` checks for
drift. Building and running the tool itself require no Python.
