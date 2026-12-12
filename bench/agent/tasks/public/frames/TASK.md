# Count complete binary frames

Implement `fn count_frames() -> unit needs { native, stdin, stdout, stderr }`.
Each frame on stdin begins with one unsigned length byte followed by exactly
that many arbitrary bytes. Zero length is valid. On clean EOF print the
decimal number of complete frames followed by LF. Empty input prints 0.
If EOF cuts off a payload, write exactly `truncated` to stderr without
a newline, exit 3 and emit nothing on stdout, even for earlier frames.

For example, the hex input `01 ff 00` contains two frames.
`read_byte()` returns 0 through 255 or 256 at EOF. `write_error(text)`
writes to stderr and returns a result. `process_exit(n)` exits immediately.
