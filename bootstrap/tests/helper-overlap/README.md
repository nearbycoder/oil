# Direct helper calls during a live workspace loan

In `word-9`, a helper writes eight bytes at offset 9 while the caller
borrows `[16, 24)`. The final byte of the word changes the first byte
of the loan. The same view reads `QRSTUVWX`, then `!RSTUVWX`. In
`word-8` the write ends exactly at 16 and both samples read `QRSTUVWX`.

Run from the repository root on Linux with Bash and Python 3.

```sh
suite=bootstrap/tests/helper-overlap/verify.sh
"$suite" --verbose
"$suite" --emit word-9
QEMU_AARCH64=/path/to/qemu-aarch64 "$suite" --both --exact
```

The [runner](verify.py) builds fresh compilers using the native seed.
Pass a directory containing `oil-linux-x64` and `oil-linux-arm64` to use
staged compilers. Each compiler builds and runs its own target programs.
On ARM64, use `QEMU_X86_64` for the second host.

The 22 programs check both edges of byte, word, cell and slice writes,
including a loan in local slot 63. Two failed slice writes must return
error 34 and leave the bytes unchanged. A 16-argument helper places
the observed borrow first or last, with a second, disjoint borrow at
the other end and the address and value in the middle.

The [byte oracle](../loan-records/programs.py) predicts both reads and
all 48 final bytes independently of the compiler. The [shared verifier](../loan-records/verify.py)
executes every ordinary build and every accepted strict build. Stable
controls must pass. When a sample changes, only a borrow-related
diagnostic at the marked helper call counts as protection. The default
reports any remaining accepted mutations. `--exact` fails on any of them.

Native Linux x64 and QEMU ARM64 agreed. At `3225f800` strict checking
accepted 10 mutations and 12 stable controls. Replacing only
`bootstrap/oil.oil` with the version from `f6a59d38` rejected all 10 at
the helper calls and kept all 12 controls. These cases cover direct
calls with one fixed-width write. See [ownership probes](../ownership-probes/)
for other ways to change a borrowed slice.
