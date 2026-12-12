# Streaming CRC-32 with deferred effects

Build from the repository root on Linux x64. Use `linux-arm64` for an ARM64
executable and choose a fresh output path for each build.

```sh
d=$(mktemp -d)
bootstrap/lib/effect/examples/stream-crc/build.sh "$d/stream-crc" linux-x64
printf 123456789 | "$d/stream-crc"
printf sample | "$d/stream-crc" README.md - LICENSE
```

`stream-crc [PATH ...]` prints one line per argument, in order. A dash
uses the current stdin position. Omitting all paths reads stdin once.
Each success prints eight lowercase hexadecimal digits. The first pipeline
above prints `cbf43926`. Each failed input prints `error N` with the
numeric error, such as 2 for a missing path. The program proceeds to
the next source. Its exit status is 0 after all successes and 1 after
any input failure. Runtime faults can exit with status 2.

## How the example composes plans

[main.oil](main.oil) builds the reporting plan once and supplies one
path at a time. `and_then` prints only successful digests. `recover`
turns an error into one output record and a nonzero status flag.

A file uses `fx_input_open` and `fx_input_close` around the whole body.
The input plan runs once per block. Only a temporary read error (Linux
EAGAIN, 11) gets the retryable kind. A separate retry job permits up to
three immediate attempts for each block. The checksum stage runs only
after a successful read, so it never hashes a stale buffer after failure.

This single-threaded example uses one scope without a deadline. It does
not wait for a nonblocking source to become readable. Blocking reads
and opens can still block indefinitely. The input buffer holds 65,536
bytes, and the [CRC table](../../../codec/checksum.oil) uses another
2,048 bytes. The application reserves cells 0 through 16 for state and
packed bytes 1024 through 68607 for the buffer and table. File size is
independent of buffer size.

Run `bootstrap/lib/effect/examples/stream-crc/verify.sh` to compare the
output with Python's `zlib.crc32`, including binary inputs, exact block
boundaries, missing paths, directories and a nonblocking pipe. See the
[library guide](../../README.md) for cross-target execution.
