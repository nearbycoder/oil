# Check module privacy with ovis

`ovis check [DIRECTORY]` is an opt-in gate for a locked [opack](../opack/)
project. It treats each listed source as a module. **Cross-file references
require an export.** The compiler shares ordinary function names across
files. The gate checks their exports, including references in unused helpers
and tests. Oil's `private fn` stays local to its file even without the gate.

Use `ovis check --direct-imports [DIRECTORY]` to require every reference
to a sibling file to have a direct `use` in the referring file.
Use `ovis check --public-needs pure [DIRECTORY]` to require an effect-free
public interface. A comma-separated list such as `native,stdout` gives
exported functions a [capability allowance](#check-for-new-public-capabilities).
The two options can appear together, in either order before the directory.

## Run the ticket example

Run in Bash at the repository root on Linux. Choose `linux-arm64` on ARM64.
The temporary directory provides new output paths.

```bash
set -euo pipefail
target=linux-x64
tmp=$(mktemp -d)
project=bootstrap/tools/ovis/example
bootstrap/tools/ovis/build.sh "$tmp/ovis" "$target"
bootstrap/tools/opack/build.sh "$tmp/opack" "$target"
"$tmp/ovis" check "$project"
"$tmp/opack" locked "$project" | "bootstrap/seeds/oil-$target" > "$tmp/tickets"
chmod +x "$tmp/tickets"
"$tmp/tickets"
```

The report has `"ok":true` and the program prints `Day pass: 12`.
[The fare module](example/vendor/fare.oil) exports a record and a function.
[The receipt module](example/src/receipt.oil) uses that record in its
signature. The price of a single ride stays private.

Try a violation in a copy. Refresh the copy's lock to get past the input
check and inspect the actual reference. The final check exits 1.

```bash
cp -R "$project" "$tmp/bad"
printf '\nfn extra()->u64{single_fare()}\n' >> "$tmp/bad/src/main.oil"
"$tmp/opack" lock "$tmp/bad" > "$tmp/bad/Oil.lock.new"
mv "$tmp/bad/Oil.lock.new" "$tmp/bad/Oil.lock"
"$tmp/ovis" check "$tmp/bad"
```

The diagnostic names `extra`, the call in `src/main.oil` and the private
definition in `vendor/fare.oil`. Calling `day_fare` keeps pricing decisions
inside the fare module. In a real project, review intentional changes to
both the sources and the lock before accepting them.

## Keep a function local to its file

Declare `private fn` when the compiler should enforce the boundary too.
Two files may each declare their own `private fn adjust`. Calls and named
callbacks resolve to the helper in the referring file, even when it is
declared later. A third file cannot access either helper by importing one
or both files. See the [two-callback example](../../tests/private-functions/).

In the ticket example, changing `fn single_fare` to `private fn single_fare`
keeps the call inside `day_fare` valid. A header directive
`// ovis export single_fare` would then fail with `private_export`.
Refresh the copy's lock after editing. Keep the files separate when
compiling, since [opack](../opack/#file-local-functions) refuses to flatten
multiple files containing a private function.

```bash
cp -R "$project" "$tmp/local"
sed -i 's/^fn single_fare/private fn single_fare/' "$tmp/local/vendor/fare.oil"
"$tmp/opack" lock "$tmp/local" > "$tmp/local/Oil.lock"
"$tmp/ovis" check --direct-imports "$tmp/local"
"bootstrap/seeds/oil-$target" check "$tmp/local"/{vendor/fare,src/receipt,src/main}.oil
```

The compiler command reads the files again. For a build from a verified
snapshot, use the [project driver](../oproject/).

## Require direct sibling imports

If `main.oil` imports `receipt.oil` and `receipt.oil` imports `tax.oil`,
the compiler can resolve a call in `main.oil` to an exported function in
`tax.oil`. The default visibility check also accepts that call. With
`--direct-imports`, the call gives a `missing_import` diagnostic until
`main.oil` adds its own `use tax;` and the lock is updated.

The ticket example already imports `receipt` directly. To check that
edge and cap public functions at `stdout`, run

```bash
"$tmp/ovis" check --direct-imports --public-needs stdout "$project"
```

* The policy checks each reference site, even inside an unused function
  or an `if false` branch. A repeated `use` counts once. An import in
  the reverse direction, a comment or a string literal cannot satisfy it.
* Siblings are distinct source files in the same directory, including
  files in separate packages. The target's basename must work as an
  [Oil import name](../opack/#sibling-imports). For example, rename
  `tax-rate.oil` to `tax_rate.oil` to make it importable.
* Oil has no relative import across directories. References across
  directories keep the export and package checks. In the example,
  `src/main.oil` may call `day_fare` because `vendor/fare.oil` exports
  it and the `tickets` package directly depends on `fares`.
* Export, package dependency and direct import violations are reported
  independently. A direct import alone never grants private access.

## Check for new public capabilities

An exported function can start requiring filesystem access even when the
project still builds and its lock is up to date. In CI, check the locked
bundle with the compiler and check its exported signatures against a
fixed allowance. With the tools and variables from the example, run

```bash
"$tmp/opack" locked "$project" > "$tmp/checked.oil"
"bootstrap/seeds/oil-$target" check "$tmp/checked.oil"
"$tmp/ovis" check --public-needs stdout "$project"
```

This permits `receipt` to print. Changing the allowance to `pure` produces
a `disallowed_capability` diagnostic at `stdout` in `src/receipt.oil` and
exit 1. Adding a second capability such as `fs` to the signature also
fails the original `stdout` check, even after refreshing the lock.

* `ovis check [DIRECTORY]` retains the visibility check alone.
* `ovis check --public-needs pure [DIRECTORY]` allows no declared effects
  on exported functions. `--public-needs stdout,clock` allows any subset
  of those two. Use distinct, case-sensitive names from the
  [capability catalogue](../olint/builtins.oil), without spaces. Empty,
  unknown, repeated or malformed entries give `invalid_public_needs`.
* The policy checks every declared `needs` entry on every exported
  function in the locked graph, even unused exports and capabilities.
  It applies both to `// ovis export` and to Oil's `export fn`. The
  compiler independently requires `export fn` to be pure.
* A private helper or unexported `main` may require other effects.
  The compiler checks calls and bodies for missing declarations. The
  visibility gate inspects signatures and does no runtime enforcement.

## Declare a surface

Write one directive per name in the source header, before the first
declaration. Leading `use` directives and ordinary comments may be interleaved.

```oil
// ovis export Fare
// ovis export day_fare
record Fare(price: u64, capped: bool);

fn single_fare() -> u64 { 3 }
fn day_fare(rides: u64) -> Fare {
    if rides > 4 { Fare(12, true) } else { Fare(wrap_mul(rides, single_fare()), false) }
}
```

* A line comment whose first word is `ovis` is reserved. Use the exact
  verb `export` followed by one case-sensitive identifier. Names must
  identify functions, constants, records or enums in this file. An existing Oil
  `export fn` also exports the function. Listing it again is an error.
  The header is part of the original source hash in `Oil.lock`.
* A cross-file reference requires an export, including between two
  files in one package. A cross-package reference also requires a
  **direct** `dep` from the caller's package to the owner's package.
  A `use` directive determines import order and grants no access.
  Explicit sibling imports are optional by default. The check follows references
  even when the files meet only through `Oil.pack`.
* Public signatures may mention only public nominal types and constants,
  even within their own file. This includes generic record instances,
  parameter and return types, both payloads of a typed result, field ranges,
  enum payloads and the definitions of exported constants. An exported
  type exposes its fields or variants together. An exported function
  can call private helpers in its own file.
* Calls, constructors, record updates, annotations, enum qualifiers,
  projections, options, enum guards, named callbacks, deferred handlers
  and model callbacks are checked. A bare function name supplied to
  a typed callback parameter needs the same cross-file visibility as
  a direct call. Forwarding a callback parameter or calling it locally
  does not reference a same-named global function. A named callback
  target must be a user function with no declared effects.
  Labels and variants use their owner's visibility. A local named
  `price` can coexist with a function named `price`. A bare `price`
  reads the local and `price()` still calls the function. A record
  local can shadow an enum qualifier. Match patterns name the enum.
* A [model](../../models/) can use private hooks from its own file.
  Its optional numeric `revision` contributes no references. An identifier
  in a numeric model field gives `expected_model_integer`. The gate
  reports `invalid_callback` at a model hook that declares effects,
  including an effectful builtin. Use `oil check` for hook signatures
  and the model runner to validate a replay.
* A name can repeat only for `private fn` declarations in distinct files.
  Plain `fn` names must remain unique even when unexported. A private
  function cannot be `main` or share a name with a shared declaration.
  Reusing a live local name is rejected. Package cycles, import cycles
  and recursive declaration cycles are rejected independently.

## Read the report

Each check writes one LF-terminated JSON object with `schema` equal to
`oil.vis.v1`, a boolean `ok` and an array of `diagnostics`. The directory
defaults to `.`. All paths in the report are relative to the project.

| Exit | Meaning | Representative diagnostic codes |
| --- | --- | --- |
| 0 | All checks passed | Empty array |
| 1 | Complete analysis with violations | `private_reference`, `private_signature`, `undeclared_dependency`, `missing_import`, `reference_cycle`, `unresolved_reference`, `unresolved_type`, `unresolved_member`, `invalid_callback`, `disallowed_capability` |
| 2 | No complete analysis | `usage`, `invalid_public_needs`, `project_error`, `lock_mismatch`, `dependency_cycle`, `import_cycle`, `source_limit`, `duplicate_declaration`, `private_main`, `private_export`, `invalid_export`, `unknown_export`, `duplicate_export`, `misplaced_export`, `unresolved_binding`, `shadowed_binding`, scanner and parser errors |

Complete reports include `manifestSha256` and `modules` in
[locked graph order](../opack/#inspect-a-locked-graph). Each module gives
its `path`, `package`, original `sha256` and `exports` in declaration order.
`declarations` counts all declarations. `references` counts resolved
user-declaration sites, including local calls and field projections.
A constructor label or variant shares its explicit owner's site.
An attempted call or callback to another file's `private fn` gives
`private_reference` and adds no resolved reference or cycle edge. With
one matching definition, the diagnostic points to it and the gate also
checks package and import edges. With several, `target` is null because
there is no unique owner to check.
With `--direct-imports`, complete reports include `"directImports":true`.
Each `missing_import` row identifies the reference in `file` and the
declaration in `target.file`.
With `--public-needs`, complete reports also include the selected
`publicNeeds` string. A violation has kind `capability`, the function in
`caller`, the effect in `name` and a null `target`. Named function and
constant references have kinds `callback` and `const` respectively.

The first 64 violations appear in source order. `violations` counts all of
them and `truncated` says whether any were omitted. Each row gives a
`code`, reference `kind`, `caller`, name, file and location. `target` gives
the definition's name and location or is null for an unresolved or builtin
target. Byte ranges use zero-based `byte` and exclusive `endByte`. Lines
and byte columns start at 1. LF starts a line. An exit 2 report gives the
first failure, with a source position or packager message when available,
and omits the inventory. Require exit 0 and a complete successful report.

## Implementation and bounds

The executable is freestanding Oil. It reads the project once, runs no
project code, starts no subprocesses and writes no files. [build.sh](build.sh)
uses Bash and awk to combine temporary copies of selected functions from
opack and [oindex](../oindex/) in Oil's shared namespace. It adapts
colliding helper names and error output at build time. The binary uses
opack's `graph-locked` assembly with original import tokens preserved.
[project.oil](project.oil) saves the graph metadata before reusing the
workspace for the index. Each source reaches its own EOF during parsing.
With `--direct-imports`, the checker saves sibling edges from the verified
graph before scanning. Because a dependency always precedes its importer,
one byte per unordered pair is sufficient, at most 523,776 bytes.
The checker uses the [olint builtin catalogue](../olint/builtins.oil).

Use a trusted lock and keep the tree stable during the check and subsequent
build. File metadata checks and reads are separate, and a later compiler
invocation reads its own inputs. Run the compiler as well. The gate checks
statically identifiable references. It does not validate all expressions,
types, arities, effects, model schemas or match coverage. An unresolved
receiver fails closed, so code outside the indexer's inference capabilities
may require an explicit type annotation. Only the freestanding declaration
grammar is supported.

The [opack limits](../opack/#bounds-and-verification) apply, including 256
packages and 1,024 sources. The index further limits original source to
2 MiB combined including one LF between files, 524,288 tokens, 16,384
declarations and 8,192 nested delimiters. See [oindex](../oindex/#scope-and-verification)
for signature limits. Interrupted output can leave an incomplete report.

## Verify

Run `bootstrap/tools/ovis/verify.sh` from the repository root. It builds
both Linux ELF targets, runs the example and uses Python to compare the
inventory to `opack graph-locked`, verify source coordinates and test
visibility against a generated graph with shuffled module order. It also
checks compiler-accepted negative controls, stale locks, shadowing,
signature leaks, callback forwarding, signed annotations, constant bounds,
generic records, option and guarded scopes, direct and transitive imports,
capability changes, cycles and input boundaries. It builds and runs the
private callback example with separate source paths in both graph orders. Set
`QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to the absolute path of
a user-mode emulator to compare both seeds' executable bytes and both
targets' output bytes.
