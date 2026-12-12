# A binary key/value service in Oil

[The server](main.oil) runs a shared, in-memory table over a private Unix
stream socket. The [reactor](../../lib/reactor/) handles up to 16 connected
clients. One client can pause halfway through a PUT while a second client
reads the previous value. The Linux executable needs no runtime libraries.

## Build and try it

Run in Bash from the repository root on Linux x64 or ARM64. Use a fresh
socket path of 1–107 bytes in a directory only you can change. Anyone who
can connect can read, replace or delete any key.

```bash
cd bootstrap/examples/kv
case "$(uname -m)" in
    x86_64) oil=../../seeds/oil-linux-x64 ;;
    aarch64) oil=../../seeds/oil-linux-arm64 ;;
esac
d=$(mktemp -d /tmp/oil-kv.XXXXXXXX)
trap 'rm -rf -- "$d"' EXIT
"$oil" build ../../lib/tasks/tasks.oil \
    ../../lib/reactor/{timers,scheduler,reader,writer,reactor}.oil \
    ../../lib/{ascii,parse}.oil store.oil main.oil -o "$d/kv"
```

In the same shell, use Python 3 as a client. This starts the executable
with a four-reply budget and a five-second deadline per frame.

```bash
python3 - "$d/kv" "$d/data.sock" <<'PY'
import socket, subprocess, sys

_, binary, path = sys.argv
with subprocess.Popen([binary, path, "4", "5000"], stdout=subprocess.PIPE) as server:
    try:
        assert server.stdout.readline() == b"ready\n"
        with socket.socket(socket.AF_UNIX) as client:
            client.settimeout(3)
            client.connect(path)
            key = b"a\0b"
            with client.makefile("rb") as replies:
                def call(op, value=b""):
                    body = bytes([op, len(key)]) + key + value
                    client.sendall(len(body).to_bytes(4, "big") + body)
                    size = int.from_bytes(replies.read(4), "big")
                    return replies.read(size)

                assert call(2, b"\xff\0Oil") == b"\0"
                assert call(1) == b"\0\xff\0Oil"
                assert call(3) == b"\0"
                assert call(1) == b"\x02"
        assert server.wait(timeout=3) == 0
        print("Stored, read and deleted a binary value")
    finally:
        if server.poll() is None:
            server.kill()
PY
```

## Wire protocol

Each frame starts with a four-byte unsigned big-endian payload length.
The maximum payload is 65,602 bytes. Opcodes, key lengths and status codes
are single bytes. Keys are 1–64 bytes and values are 0–65,536 bytes.
Both can contain any byte. The PUT value occupies the rest of the frame.

| Command | Request payload | Successful reply payload |
| --- | --- | --- |
| GET | `01` + key length + key | `00` + value |
| PUT | `02` + key length + key + value | `00` |
| DELETE | `03` + key length + key | `00` |
| CANCEL | `04` alone | Close this connection immediately without a reply |

For example, `00 00 00 03 01 01 6b` reads the single-byte key `k`.
An empty value yields `00 00 00 01 00`. A missing key yields
`00 00 00 01 02`.

A failed command returns one framed status byte. Code `01` means a
malformed command, `02` means GET or DELETE could not find the key,
and `03` means all 64 rows are occupied. PUT can replace a key in a full
table. DELETE frees its row. These errors leave the table unchanged and
the client can send another command. An oversized frame length, truncated
frame or expired deadline closes only that connection.

## Ordering and lifetime

* [The store](store.oil) compacts each complete payload within its own
  reactor buffer. The decoder borrows that slice and returns
  `result<Request, KvError>`. It checks the whole request before lookup
  or mutation. A zero key length marks a free row, so even an empty
  value occupies a row. The table starts empty on each launch.
* Each command runs in one turn. PUT and DELETE take effect before the
  reply is queued. A disconnect or timeout after that point can leave
  the caller unsure whether a change took effect. GET copies a snapshot
  into the requesting peer's buffer before dispatch resumes. A pending
  reply blocks later commands on that stream, including CANCEL. Other
  clients continue. A seventeenth connection can wait in the backlog.
* Run `kv PRIVATE_SOCKET REPLY_COUNT FRAME_TIMEOUT_MS`. Supply 1–65,536
  replies and 1–60,000 milliseconds in up to five decimal digits each.
  The deadline starts at accept or completion of the previous reply
  and includes reading, handling and writing. The server prints `ready`
  at startup and `timeout` on the first expired peer.
* Only fully sent replies count, including error replies. Reaching the
  limit closes all remaining peers, removes the owned socket and exits 0.
  The server can wait indefinitely for the requested number of replies.
  Invalid arguments and fatal errors exit 2. Shutdown preserves a
  replacement at the socket path and reports error 116. Abrupt process
  termination can leave a socket path behind.

## Verify

Run `bootstrap/examples/kv/verify.sh` from the repository root. The script
builds both Linux targets and runs [the Python 3 socket tests](test_kv.py)
on the host. Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to the
emulator executable to run both targets and compare both seeds' output
byte for byte. Coverage includes malformed requests, full rows, all 16
clients, slot reuse after cancellation, partial reads, blocked writes,
snapshot consistency, timeouts and listener cleanup.
