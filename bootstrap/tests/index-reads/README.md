# Reads at a guaranteed loop index

`--must-use` accepts this read on the second visit.

```oil
fn handle(ticket:result)->unit {
    for i in range(2) {
        if i==1 { match ticket { ok(x){} err(e){} } }
    }
}
fn main()->unit {}
```

The proof applies to an `if` statement directly in a `for` body. It
compares that loop's own index for equality with a literal or named
constant in either order. The constant must be strictly below the
proven lower bound of the limit. For example, a limit of type
`u8[2..=3]` guarantees visit 1. A limit of type `u8[1..=3]` can stop
after visit 0.

An outer result that has been read stays read. On a full traversal
without jumps, an unread result must therefore still be pending at
the end of every guaranteed arm. The checker intersects these masks
only after checking the body's own locals. A new binding on each
iteration still needs its own read.

Empty ranges, `break` and `continue` keep their separate obligations.
Exiting calls check the outstanding reads at the call. An earlier
iteration can exit even when the call follows the guard in the source.
The checker can still reject safe programs with compound guards, index
aliases or jumps that skip only unrelated visits. For example, it
doesn't prove that `if i==0 { continue }` leaves visit 1 intact.

## Verification

Run `bootstrap/tests/index-reads/verify.sh` from the repository root on
Linux x64 or ARM64. It builds a temporary compiler, or accepts a directory
of staged `oil-linux-x64` and `oil-linux-arm64` binaries. Set
`QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to exercise both hosts.

The runner executes all 58 programs without the flag, including the
39 negative controls. It checks the read traces and exit statuses,
then verifies the decisions and exact declaration locations in both
borrow modes. Checked builds of the 19 accepted programs must match
the ordinary executable bytes. Rejections must leave no output file.
