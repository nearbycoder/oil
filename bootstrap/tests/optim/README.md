# Scalar code generation

From the repository root, run `bootstrap/tests/optim/verify.sh` on Linux
with Python 3. Both targets build. Set `QEMU_AARCH64` on x64 or
`QEMU_X86_64` on ARM64 to run the second target and compare each program
byte for byte across both compilers. Use `--seeds DIR` to test another
pair of `oil-linux-x64` and `oil-linux-arm64` executables.

For an unsigned comparison against one literal or a verified local,
the compiler keeps the left operand in its register. Direct `if` and
`while` conditions can branch on the comparison flags. Other contexts
still produce a boolean. On ARM64, a short conditional jump skips a
full-range branch so a large body stays reachable. Only a literal index
can turn `cell(index)` into a fixed-address load. A block returning a
constant can still perform work before the load.

[The generator](verify.py) checks 7,560 results against Python integer
operations. It covers all six comparisons, wrapping arithmetic, bitwise
operations, signed immediate boundaries on x64, shifted ARM64 immediates
and short and long frame displacements. [The branch tests](branches.oil)
trace operand order, short-circuit behavior and folds. Additional cases
cover a branch over 1 MiB, invalid arithmetic, missing effects and the
first invalid cell. The size checks subtract an otherwise identical
function returning its parameter, excluding shared runtime costs.

## Comparing two builds

With a trusted copy of the earlier host compiler, add
`--before PATH` to compare executable sizes and time [one loop](loop.oil).
For example, on Linux x64 with the baseline in local Git history, run

```sh
d=$(mktemp -d)
git show 77dbeced14d787101510725139bdbab8c230981d:bootstrap/seeds/oil-linux-x64 > "$d/before"
chmod +x "$d/before"
taskset -c 25 bootstrap/tests/optim/verify.sh --before "$d/before"
```

Choose an available CPU. One run on an AMD Ryzen AI Max+ 395, CPU 25,
gave these whole executable sizes in bytes.

| Program | x64 before | x64 after | ARM64 before | ARM64 after |
|---|---:|---:|---:|---:|
| Generated properties | 100,476 | 84,299 | 110,532 | 97,116 |
| Branch and effect checks | 19,162 | 18,922 | 17,136 | 16,900 |
| Counting loop | 17,654 | 17,630 | 15,556 | 15,540 |

The native x64 loop took 5.791 ms before and 4.384 ms after, including
process launch. Each median covers 31 runs after two warmups, alternating
launch order and checking the result 17,367,040 each time. This is a
sanity check for one branch pattern on a shared machine. Timing does
not determine pass or fail. ARM64 execution under QEMU checks correctness
only.
