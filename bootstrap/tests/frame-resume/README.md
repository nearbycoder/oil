# Retry a Linux stdin frame reader

Run from the checkout root with Bash, Python 3.8+, Linux `/proc/self/fd`
and an executable temporary directory.

```sh
bootstrap/tests/frame-resume/verify.sh
QEMU_AARCH64=/path/to/qemu-aarch64 bootstrap/tests/frame-resume/verify.sh --both
bootstrap/tests/frame-resume/verify.sh --trace
```

The [verifier](verify.py) checks the host seed hash, runs
`check --json --all --must-use --strict-borrows`, builds and checks both
Linux ELFs with both policies and executes the host image. Set
`QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to run the other seed
and image and compare both seeds' output byte for byte per target.
`--both` requires both executions.

## One call per command

The [probe](probe.oil) runs the library's [frame_next](../../lib/frames/input.oil)
on real pipes. Python writes a fragment or closes a writer, then sends
the reader selection, capacity and limit through a separate control pipe.
Oil replies with the result and both readers' storage before waiting for
the next command. No frame data travels in the commands.

* Reader 0 uses the original nonblocking stdin. An open, drained pipe
  yields EAGAIN. Closing the writer yields EOF after queued bytes drain.
  Keeping the read end open lets Python reopen the writer through
  `/proc/self/fd` and supply the missing bytes to the same reader.
* Reader 1 uses a separate pipe via `redirect_input`. This opens a
  blocking descriptor, so its writer closes before each call. The
  interleaved script holds partial frames in both readers at once and
  alternates calls using `stdin_save` and `stdin_restore`.
* The [scripts](cases.py) specify the expected outcome and exact retained
  or delivered bytes. After each call Python checks the result, counts,
  scratch cells, two 264-byte buffers including untouched tails, and
  three guard cells. Scratch values are observations of this implementation.
  Callers should rely only on the [public contract](../../lib/frames/README.md).
* Python checks the unread byte count on **both** pipes with `FIONREAD`
  after every reply. Later calls must return the queued frames intact.
  At exit Python reads and compares any unconsumed tail directly.

## Coverage and traces

Each target runs six scripts with 4,365 calls. A 260-byte frame gets
bytewise retries, direct delivery from each split and recovery from
truncated EOF at all 259 interior positions. The payload rotates between
split cases to expose stale bytes. Corrections shrink capacity below the
retained count, test the length limit before capacity, then supply exact
room with a following empty frame already queued.

With `--trace`, each line shows the script and call index, pipe, expected
outcome, wire length, new bytes in hex, writer state, capacity and limit.
`result` holds tag and value. Tags 0, 1 and 2 mean EOF, delivery and error.
`cells` lists each reader's count and scratch value. `queued` gives both
unread counts and `bytes` shows the verified wire bytes in hex.

For example, `interruptions[8]` delivers five bytes after two partial
EOFs and several retries. Eight bytes remain in the pipe. The next two
calls each return `(1, 0)`, leaving four and then zero bytes. The last
call returns `(0, 0)`.

Each script has a 15-second guard and must exit zero with empty stderr
and no extra stdout. Compiler invocations get 30 seconds. The tests
observe bytes consumed and state between calls. They do not count
syscalls, inject signals or run concurrent calls on the same reader.
