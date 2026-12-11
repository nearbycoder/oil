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
