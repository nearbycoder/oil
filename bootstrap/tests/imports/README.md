# Sibling imports

Start a file with `use math;` to load `math.oil` from the same directory.
In [main.oil](../../../examples/modules/main.oil), this makes the
[`clamp` function](../../../examples/modules/math.oil) available by name.
Run the example from the repository root on Linux x64. On ARM64 use
`bootstrap/seeds/oil-linux-arm64`.

```sh
oil=bootstrap/seeds/oil-linux-x64
d=$(mktemp -d)
"$oil" check --json examples/modules/main.oil
"$oil" build examples/modules/main.oil -o "$d/app"
"$d/app"
```

The program prints `100`. The same import rules apply to `check`, `build`
and `model` in file mode. Standard input has no import resolver.

* Put all imports before declarations. Whitespace and `//` comments are
  allowed between tokens. A name begins with an ASCII letter or underscore
  and continues with letters, digits or underscores. The semicolon is required.
* Ordinary declarations share a namespace. Each [`private fn`](../private-functions/)
  is visible only within its source file. Keep private functions in
  separate files when invoking the compiler. A private helper cannot
  reuse the name of a shared function or serve as `main`.
* The compiler visits each dependency
  before its importer, following imports in source order. Repeated imports
  of the same path contribute declarations once, even when more than one
  input file uses a shared dependency. An identical command-line path also
  satisfies an import. Paths are compared byte for byte.
* Cycles, missing files, non-regular files and symlink imports are rejected.
  Use trusted source directories. File type checks and opens are separate
  operations.
* Projects using imports can contain up to 2,048 files, including explicit
  inputs. An imported path can occupy up to 4,095 bytes. All sources share
  the compiler's existing byte and token limits.
* Imports must balance braces, parentheses and square brackets in each
  file. The compiler points to the unmatched opening delimiter in that
  file. A closing delimiter in its caller cannot finish the expression.
  An imported function also needs its own body. An effects list ending
  in `}` alone leaves the declaration incomplete. The diagnostic points
  to the `fn` or `export` in the original file. Command-line fragments
  can still share a function. If another file imports a fragment, it
  must stand on its own in either input order.
* Generic record parameters cannot shadow global constants, records or
  enums. The diagnostic points to the parameter in either file order.
  Unrelated generic records may still reuse local parameter names.
* JSON diagnostics preserve each file's original byte, line and column.
  For `combinedByte` and `sourceBytes`, explicit files come first, followed
  by dependencies in discovery order. Each separator costs one byte. The
  token counts include import directives.

Run [verify.sh](verify.sh) with Bash and Python 3. Set `QEMU_AARCH64` on
x64 or `QEMU_X86_64` on ARM64 to exercise the other compiler and compare
its generated Linux x64 executable byte for byte.
