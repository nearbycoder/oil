# Freestanding Oil inode accounting

[The table](inodes.oil) charges the first occurrence of each device and inode
pair. It uses Oil and the Linux seed runtime. No allocator, C library or
filesystem walker is required. The [general odu command](../../../tools/odu)
continues to handle directory traversal and command-line options.

## Using the table

Build `inodes.oil` before the calling program. Allocate a non-overlapping
range starting at `base` in the caller’s workspace. Use a separate range
for each independent total, for example when resetting per-root state.
All parameters and counters are unsigned 64-bit integers. Only
`odu_cells` is pure. Other calls need the `native` effect.

| Function | Result |
| --- | --- |
| `odu_cells(capacity)` | Required workspace words for 1 to 1,398,099 distinct entries, or 0 for an invalid capacity. |
| `odu_reset(base, capacity)` | `ok(0)` initializes or clears the range. `err(1)` rejects an invalid range before writing. |
| `odu_record(base, device, inode, amount)` | `ok(1)` charges a new pair, `ok(0)` ignores a duplicate, `err(2)` rejects an additional pair at capacity. `err(1)` indicates an invalid range or table state. |
| `odu_count(base)` | Number of distinct pairs. |
| `odu_low(base)`, `odu_high(base)` | Exact total as `high × 2^64 + low`. |
| `odu_total(base)` | Total saturated at the largest unsigned 64-bit value. |

Initialize before using a table and keep its entire range private. Lookups
use a scratch cell. Concurrent calls on one table are unsupported. Duplicate
amounts are ignored even if they differ from the first amount. Use a
consistent unit, such as apparent bytes or 512-byte allocation blocks,
throughout a run.

The table contains six header words and two words per slot. A hash chooses
the first slot, then linear probing compares both original words exactly.
No deletion takes place between resets. The pair `(0, 0)` has its own
membership flag, so every possible pair is representable. A full probe lap
terminates with an error. Adversarial collisions can still make a lookup
linear in capacity.

## Verification

Run `bootstrap/tools/odu/verify.sh` from the repository root. On x64, set
`QEMU_AARCH64` to an absolute path to run ARM64 and check both compilers'
output byte for byte. On ARM64 the corresponding variable is
`QEMU_X86_64`. The [tests](test.oil) exercise full-hash collisions,
probe wraparound, the workspace boundary, independent tables, duplicate
hard links at capacity, reset and carry across multiple words.

## Million-entry replay

[The benchmark](million.oil) initializes a table, records 62,500 inode
numbers on each of 16 devices and replays all one million keys in reverse
order. The first amounts run from 1 to 1,000,000. Every second amount is
the maximum unsigned 64-bit value. The executable checks every decision.
The harness checks the final count, total of 500,000,500,000 and workspace
size of 3,000,008 cells (24,000,064 bytes). This leaves 1,194,296 cells
for a caller. The regular verification script runs the same workload.

For the optional measurement, run from this directory on Linux with an
available CPU. The [measurement parent](../../../bench/meter.c) needs a
C compiler. The measured child is a freestanding Oil executable.

```sh
taskset -c 8 ./measure.sh
```

[Two batches](million-x64.txt) on 11 December 2026 used CPU 8 of an AMD
Ryzen AI Max+ 395 on Linux x86-64 7.2.10 and the [Oil seed at
2c1d73d](https://github.com/nearbycoder/oil/tree/2c1d73d/bootstrap).
Each batch used two warmups and eleven fresh timed processes. Across all
22 samples, median peak RSS was **24,588 KiB**, median wall time was
162.03 ms and median CPU time was 161.47 ms. The timings cover process
startup, reset, insertion, duplicate checks and final output. The machine
was shared. These synthetic measurements exclude filesystem traversal
and cannot establish the speed of a complete disk usage command.
