# Checking a binary packet

[packet.oil](packet.oil) reads a one-byte length, a one-byte XOR checksum
and the indicated number of payload bytes. The example builds the frame
`04 d9 4f 00 69 ff` in the packed workspace. It needs no arguments or stdin.

`inspect` borrows the frame and gives it a second name with `let alias: slice`.
Both names carry the same borrowing restrictions. The second call to
`decode` exposes only five bytes. Even though the last byte is still in
storage, the payload no longer fits and `slice_valid` fails.

For a complete frame, `decode` borrows the payload inside the successful
branch and passes it to `checksum`. Only a numeric result leaves that
branch. After `inspect` returns, `main` changes the last byte and checks
the frame again.

```text
payload bytes 4
truncated
bad checksum
```
