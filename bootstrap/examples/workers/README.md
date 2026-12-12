# Cooperative UTF-8 workers

[workers](main.oil) reads LF-separated lines from stdin and prints the
length of the longest line in Unicode scalar values. Each line can hold
up to 1,024 bytes before the LF. Empty lines, NUL bytes and a final line
without LF are valid. Empty input prints zero.

## Run

From the repository root in Bash on Linux x64 or ARM64, run

```bash
cd bootstrap/examples/workers
case "$(uname -m)" in
    x86_64) oil=../../seeds/oil-linux-x64 ;;
    aarch64) oil=../../seeds/oil-linux-arm64 ;;
esac
d=$(mktemp -d)
"$oil" build ../../lib/streams/{page,input,records}.oil \
    ../../lib/utf8/{codec,validate,packed,packed_scan}.oil \
    ../../lib/tasks/tasks.oil ../../lib/channel/channel.oil main.oil -o "$d/workers"
printf 'a\n☃🌻\n\nhi\n3\nlatte' | "$d/workers" --trace
```

The last line is `5`, the length of `latte`. Omit `--trace` for just the
answer. With tracing enabled, stdout also shows the reader pausing twice,
the workers alternating and all three tasks being joined.

## Follow a failure

```bash
printf 'Ö\xff\none\ntwo\nthree\n' | "$d/workers" --trace
```

The reader (task 0) fills a [channel](../../lib/channel/) bounded by three
messages and 2,048 payload bytes. It parks with the fourth line still in
the [input page](../../lib/streams/). Normally a worker wakes the reader
after validating one line. Here worker 1 rejects the byte after `Ö`.
The supervisor discards the two queued lines, cancels worker 2 and the
parked reader, and joins every [task](../../lib/tasks/). The program
reports the zero-based byte offset `2` on stderr and exits 2.

The dispatcher runs one task at a time. Input reads are synchronous
and can stall the group. On clean EOF the reader closes
the channel so workers can finish the backlog before returning their
individual maxima.

## Verify

Run `bootstrap/examples/workers/verify.sh` from the repository root.
It builds both Linux targets and checks the host executable. Set
`QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to the emulator path
to run both targets and compare the images built by both seeds.
