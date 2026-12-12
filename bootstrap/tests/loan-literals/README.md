# Literal writes under a live workspace loan

With `--strict-borrows`, both `bytes_to_cells("B", 2, 1)` and
`bytes_to_cells(("B"), 2, 1)` overlap a live `packed_slice(14, 4)`.
Cell 2 covers bytes `[16, 24)`. The ordinary program reads byte 16
through the same loan before and after the write and prints 65, the
transfer count 1, then 66.

The [checker](../../oil.oil) keeps the decoded byte length through
grouping, direct `let` bindings, copies and branches with a common
length. The two arms of `if flag { "λ" } else { "AB" }` each use two
bytes even though they contain different numbers of characters.
Each decoded byte occupies
one cell. For example, `(("λ\n"))` takes three cells. An empty string
writes nothing, and a transfer that exceeds capacity fails before
writing any cells.

[The cases](verify.py) include a helper call with a literal at its exact
token midpoint. That literal says nothing about the returned bytes.
An unknown condition with different arm lengths can leave the length
unknown. The `dynamic-start` and `dynamic-capacity` cases pass their
bounds as parameters and still show accepted mutations
under strict checking. See the [span limits](../strict-spans/README.md)
for writes through helpers and other gaps.

## Run

From the repository root, run the native suite on Linux or Apple silicon.

```sh
python3 -IB bootstrap/tests/loan-literals/verify.py
```

On Linux, set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to exercise
both Linux hosts. Require both and the [Darwin adapter](../darwin-spans/)
with the following command.

```sh
QEMU_AARCH64=/path/to/qemu-aarch64 python3 -IB bootstrap/tests/loan-literals/verify.py --require-all
```

The runner rebuilds compilers in temporary storage. It checks the
diagnostic location in the second input file and the combined source,
exit status 2 and absence of an executable on rejection. Each rejected
case runs in ordinary mode. Each control runs with strict checking.
