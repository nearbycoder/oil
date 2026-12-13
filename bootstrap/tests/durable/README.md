# Synchronized replacement on Linux

Use `file_replace_sync_at(name, start, count)` for an **existing regular
file** in a private working directory. Hold [the directory lock](../../README.md#private-data-files)
from before reading the old file until after handling the result. This
builtin needs `native, fs`. Supply the name as one zero-terminated filename
component, one byte per cell. Data uses the low byte of each input cell.

| Result | What happened | Caller action |
| --- | --- | --- |
| `err(code)` | The rename did not succeed. The old path remains authoritative on the supported local filesystems. | Report the error. The store transaction can be rolled back. |
| `ok(0)` | The kernel acknowledged both syncs. | Publish the new revision to clients. |
| `ok(code)` with nonzero code | The new path is visible. The directory sync returned this Linux errno. | Keep the new revision and report uncertain persistence. Replaying the operation can duplicate a change. |

The runtime creates an exclusive mode-0600 temporary in the locked
directory, writes the data, calls `fsync` on that descriptor and checks
`close`. It then calls [renameat](https://man7.org/linux/man-pages/man2/rename.2.html)
and [syncs the directory](https://man7.org/linux/man-pages/man2/fsync.2.html)
to request persistence of the new directory entry. Temporary names are
`.oil.tmp`, or `.oil.tm2` when replacing `.oil.tmp` itself. Reserve both
names. The runtime attempts cleanup after a failed write. A process
interruption can leave a temporary for the application to recover.

The lock is advisory. Use cooperative writers on a local filesystem with
working rename and sync support. No guarantee covers a storage device
that loses acknowledged writes. This operation does not sync initial
directory creation or provide a transaction across several files.

## Verification

From the repository root on Linux run

```sh
python3 -IB bootstrap/tests/durable/verify.py
```

To require both compiler hosts and exact assembly reproduction use
`--both --assembly` with Clang, LLVM objcopy and the other host's
`QEMU_AARCH64` or `QEMU_X86_64`. Setting both emulator paths also checks
the guest syscall trace on both CPUs. The x64 and ARM64 templates in
this directory sit between the compiler's argument loads and final
return. Each must match its byte sequence in [oil.oil](../../oil.oil).

The verifier checks `--checked` effects and result use, component and
workspace boundaries, unlocked calls and byte-identical builds by both
compilers. For each [store format](../../lib/store/) it forces an I/O
error at each sync separately in temporary test binaries and reopens the
file to check the visible revision. These cases test syscall order and
failure handling. A physical power cut is outside the test.
