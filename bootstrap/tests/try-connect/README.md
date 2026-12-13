# Nonblocking Unix clients on Linux

`local_try_connect(path: bytes) -> result needs { local }` opens a Unix
stream with `SOCK_NONBLOCK | SOCK_CLOEXEC`. Use a private pathname of
1–107 bytes. On success, pass the handle to `local_poll`, `local_wait`,
`local_read`, `local_write` and `local_close` as for a nonblocking
accepted stream. The client can connect before any Oil listener exists.

The 16 nonblocking slots are shared with `local_try_accept`. A full table
returns `err(16)` before opening a socket. The blocking stream is separate.
If the server's queue is full, `err(11)` means the attempt has ended.
Retry with a fresh call on a later turn. Every failed connect closes its
temporary descriptor and returns the original errno.

Run from the repository root with the matching Linux compiler.

```sh
python3 -B bootstrap/tests/try-connect/verify.py
```

Set `OIL_SEED_DIR` to test staged `oil-linux-x64` and `oil-linux-arm64`
compilers. The verifier checks and builds [client.oil](client.oil) with
`--must-use --strict-borrows`, builds both targets, and runs the native
one. Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to run the other
compiler and client too and compare both compilers' outputs.

The test fills a real Unix socket queue and repeats failing connects
under a 24-descriptor limit before opening all 16 outbound streams.
It then exchanges data between paired clients and accepted streams,
reuses slots in both directions and checks stale handles. A separate
four-descriptor run exercises socket exhaustion and recovery.
