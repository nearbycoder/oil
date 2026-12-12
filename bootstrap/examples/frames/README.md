# Read a binary frame

A frame starts with a channel from 1 to 15, followed by a one-byte
payload length and exactly that many bytes. Read one frame per invocation.
The payload may contain zeros.

[The decoder](src/protocol.oil) borrows the input and returns
`result<Header, FrameError>`. It uses `try` to propagate a missing byte,
then proves both field ranges before constructing the header. The
[CLI](src/main.oil) reads through EOF or one byte past the maximum frame.
Its buffer fits 258 bytes. On oversized input the reported length stops
at 256. Exit codes are 0 for a valid frame, 1 for malformed input and
2 for an input error.

From the repository root on Linux x64, Linux ARM64 or Apple silicon, run

```bash
project=bootstrap/examples/frames
oil=bootstrap/tools/oproject/oproject
out=$(mktemp -d)
"$oil" test "$project"
"$oil" build "$project" -o "$out/frames"
printf '\003\003A\000B' | "$out/frames"
```

The three pure tests should pass and the executable should print
`channel 3 bytes 3`. Run `python3 bootstrap/examples/frames/verify.py`
to check ten binary inputs, exact output and exit status. On Linux the
same tests also run on the other architecture when `QEMU_AARCH64` or
`QEMU_X86_64` points to the appropriate emulator.
