# Local transit server

[APP-3](../../../../docs/oil-0.3.json) runs a single-writer event store on
IPv4 loopback. The [server](main.oil), [storage](storage.oil), [frame I/O](../../../lib/reactor/),
[v1 codec](../events/) and [replay](../core/) compile into one freestanding
Linux executable. The server uses no interpreter, C host or external database.

## Run

Use Bash at the repository root and the [v0.2.0 seed](../../../../docs/releases/v0.2.0.md)
for Linux x64 or ARM64. Give the process exclusive control of a private
directory. Reserve both `transit.bin` and `.oil.tmp` for this service.

```bash
set -eu
case "$(uname -sm)" in
    'Linux x86_64') oil=bootstrap/seeds/oil-linux-x64 ;;
    'Linux aarch64') oil=bootstrap/seeds/oil-linux-arm64 ;;
    *) exit 1 ;;
esac
(cd bootstrap && sha256sum -c SHA256SUMS)
t=bootstrap/examples/transit
sources=(bootstrap/lib/tasks/tasks.oil bootstrap/lib/reactor/{timers,reader,writer}.oil
         "$t"/{events/events,core/sim,core/replay,server/storage,server/main}.oil)
out=$(mktemp -d)
data=$(mktemp -d)
"$oil" check --json --all --must-use --strict-borrows "${sources[@]}"
"$oil" build --must-use --strict-borrows "${sources[@]}" -o "$out/server"
printf 'Data directory %s\n' "$data"
(cd "$data" && exec "$out/server")
```

The executable prints its decimal port and LF after recovery and listen
succeed. Stop it with Ctrl+C. Run the last command again from the same
shell to reopen the saved file. A fresh directory starts with seed 42 and
no edits. To serve an existing replay, copy a complete v1 file to
`transit.bin` before starting.

In another terminal at the repository root, replace `PORT` with the
printed number. This optional Python 3 client submits the fixture to a
fresh server. Repeating the command exercises an exact retry.

```bash
python3 - PORT <<'PY'
import socket, struct, sys
from pathlib import Path
data = Path("bootstrap/examples/transit/events/v1.bin").read_bytes()
with socket.create_connection(("127.0.0.1", int(sys.argv[1])), 5) as sock:
    reader = sock.makefile("rb")
    def call(payload):
        sock.sendall(struct.pack(">I", len(payload)) + payload)
        size, = struct.unpack(">I", reader.read(4))
        return reader.read(size)
    assert call(b"E" + data[16:]) == b"A" + struct.pack("<I", 10000)
    assert call(b"G") == data
    hashes = call(b"H")
    assert hashes[:5] == b"H" + struct.pack("<I", 9977)
    print(struct.unpack("<Q", hashes[-8:])[0])  # 6263852880224473851
PY
```

## Protocol

Prefix **each** request, reply and push with a four-byte big-endian
payload length. Payload tags are single ASCII bytes. Inside the payload
all integers are unsigned little-endian. Ordinary connections accept
successive requests. Read one complete reply before using its contents.

| Request | Successful reply |
| --- | --- |
| `E` + one or more consecutive raw 16-byte [records](../events/README.md#wire-format) | `A` + u32 last submitted ID |
| `G` | Complete OTRP file, including its 16-byte header |
| `H` | `H` + u32 tick count + one u64 post-step hash per tick starting at zero |
| `S` | `S` + 8-byte subscription token, followed by separately framed OTRP snapshots |
| `C` + 8-byte token on another connection | `C` + u32 unsent wire bytes discarded + u32 last queued snapshot size |

An application error returns `!` + u32 reason. The [codec](../events/)
defines reasons 9–17, including 9 for sequence or capacity errors and 11
for nonzero reserved data. The server uses 19 for a conflicting retry,
22 for malformed commands, 116 for a stale or unknown subscriber and
256 plus Linux errno for a failed save. A truncated or oversized frame
closes that peer. Startup errors report a code on stderr and exit 2
before printing a port.

The service accepts v1 only. Every route's reserved word must be zero.
A future v2 route could encode absence as 0 and speeds 0 through 16 as
1 through 17. The server passes all 16 record bytes to the shared codec
and compares all 16 on retries. It has no independent speed decoder.

## Commit and recovery

1. The first ID can be the next ID or an earlier retry. Every later ID
   in the same batch must follow its predecessor. An exact retry can
   overlap new records. A changed byte for an existing ID rejects the
   whole batch. All new records go through `transit_append`.
2. The event loop serializes batches. The candidate shares the committed
   prefix, changing only its header and appending beyond the published
   count. A failed validation or save restores the header before serving
   another request. Neither failure nor an all-retry batch publishes a
   snapshot. An all-retry batch still receives `A` without a file write.
3. For new events, [file_replace_at](../../../tests/components/) creates
   `.oil.tmp`, writes and closes the complete candidate, then renames it
   over `transit.bin`. Only a successful replacement advances the in-memory
   prefix and permits `A`. A subscriber may see the commit before the
   submitter receives the reply. A lost connection leaves the outcome
   uncertain. Retry the same records after reconnecting.
4. Restart validates the declared file before accepting clients. A valid
   base wins over any abandoned temporary file, even a complete one.
   The server also repairs 1–15 extra bytes after a valid declared
   replay by replacing it with that replay. Missing declared bytes, an
   extra whole record, a corrupt base or a temporary file without a base
   stop startup. Inspect those files before deciding how to recover.
   A killed first creation can leave a short header.

The acknowledgement covers process restart on the same functioning local
filesystem. The runtime does not call `fsync`. Power loss, storage failure,
external writers and edits to the data directory fall outside this guarantee.
The program takes no directory lock. A complete request can commit despite
a disconnect. Only incomplete frames can be abandoned reliably by closing
the connection. The synchronous file operation has no cancellation point.

## Subscriptions and limits

After `S`, keep that socket open for reading only. It receives an initial
snapshot and the latest committed snapshot whenever the count advances.
A slow reader holds one immutable frame. Intermediate versions can coalesce
while the frame drains. Every later snapshot contains all earlier events.
Reconnect with `S` to catch up. The server recomputes `H` using
`transit_load` and `transit_next_checked` because another edit at the
same tick can change the last hash.

`C` closes the selected subscriber even partway through a frame. Ignore
incomplete trailing frames. Bytes already accepted by the kernel can still
arrive before EOF. A stale token cannot cancel a replacement in the same
process. Discard all tokens on restart.

- Four connections share a nonblocking poll loop. Each ready peer gets
  at most 4,096 socket bytes per turn. Keep a connection available for
  control requests. Additional clients wait in the listen backlog.
- A request and its reply share a ten-second budget starting at accept
  or completion of the previous reply. Each pushed snapshot gets a fresh
  budget. Idle subscriptions wait indefinitely. Timeouts are checked
  between turns. File writes, snapshot copying and full replay are
  synchronous and can delay other clients.
- The service caps a replay at 32,767 records (524,288 bytes) and retains
  the codec's full 65,536 ticks. The largest frame payload is 524,293 bytes
  for a full hash transcript. Each commit rewrites the entire file. Batch
  large imports. Each subscription sends complete snapshots.
- No authentication or encryption. Any process able to reach the port
  can read and append edits or cancel a subscriber with its token. Use
  a trusted local environment and disposable data.

## Verify

Run `bootstrap/examples/transit/server/verify.sh` from the repository
root on Linux with Bash, coreutils and Python 3. The script verifies seed
and fixture hashes, checks with `--json --all --must-use --strict-borrows`,
builds both Linux targets with both strict flags and runs the native binary.
Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to execute both
compilers and servers and compare target images byte for byte.

The [loopback tests](test.py) force a real partial save with a 127-byte
file limit. Linux kills the process with `SIGXFSZ` after 15 bytes of
record 7. The test checks the abandoned bytes, reopens the six acknowledged
records, retries them and imports the rest. It compares all 9,977 hashes
against the [independent oracle](../core/oracle.py) before and after restart.
It also tests lost acknowledgements, all extra fragment lengths, invalid
batches, failed writes, maximum IDs and ticks, and a non-reading subscriber
while a second receives 64 commits. Cancellation must report an unsent
suffix of an older snapshot, and a replacement subscriber must receive the
next commit. A host that buffers the entire test stream will fail that
backpressure assertion.
