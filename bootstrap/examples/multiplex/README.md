# Multiplexed echo server

[main.oil](main.oil) serves eight clients through one private Unix
socket. Each client can send multiple frames. A frame starts with a
four-byte big-endian payload length followed by up to 262,144 bytes.
The [reactor](../../lib/reactor/) keeps each client's partial reads,
pending reply and frame deadline separate.

## Build and verify

Run in Bash from the repository root on Linux. Building a temporary
compiler from [oil.oil](../../oil.oil) makes the new `local_poll`
primitive available even before the checked-in seeds are refreshed.

```bash
cd bootstrap/lib/reactor
case "$(uname -m)" in
    x86_64) target=linux-x64 ;;
    aarch64) target=linux-arm64 ;;
esac
d=$(mktemp -d /tmp/oil-multiplex.XXXXXXXX)
trap 'rm -rf -- "$d"' EXIT
"../../seeds/oil-$target" build ../../oil.oil -o "$d/oil"
"$d/oil" build ../tasks/tasks.oil timers.oil scheduler.oil reader.oil \
    writer.oil reactor.oil ../ascii.oil ../parse.oil \
    ../../examples/multiplex/main.oil -o "$d/multiplex"
python3 -B ../../tests/local/multiplex.py "$d/multiplex"
```

The [integration tests](../../tests/local/multiplex.py) hold back a
header and delay reading a large reply while other requests complete.
They also exercise timeouts, malformed frames and reuse of a full pool.

## Watch two clients progress

In the same shell, start the server with a fresh socket path, the total
number of replies to send across all clients, and a per-frame timeout
in milliseconds. The first client pauses halfway through its header.
The second receives a complete reply before the first resumes.

```bash
"$d/multiplex" "$d/echo.sock" 2 5000 &
server=$!
python3 - "$d/echo.sock" <<'PY'
import socket, sys, time

path = sys.argv[1]
def frame(data):
    return len(data).to_bytes(4, 'big') + data

with socket.socket(socket.AF_UNIX) as slow, socket.socket(socket.AF_UNIX) as fast:
    slow.settimeout(3)
    fast.settimeout(3)
    for attempt in range(100):
        try:
            slow.connect(path)
            break
        except (FileNotFoundError, ConnectionRefusedError):
            time.sleep(0.01)
    else:
        raise TimeoutError('server did not start')
    request = frame(b'slow')
    slow.sendall(request[:2])
    fast.connect(path)
    fast.sendall(frame(b'fast'))
    with fast.makefile('rb') as replies:
        assert replies.read(8) == frame(b'fast')
        print('fast finished first')
    slow.sendall(request[2:])
    with slow.makefile('rb') as replies:
        assert replies.read(8) == request
        print('slow finished second')
PY
wait "$server"
```

Use a pathname of 1–107 bytes in a directory only you can change.
The server accepts 1–65,536 replies and 1–60,000 ms. It prints `ready`
on startup and `timeout` on the first expired frame. The service timer
limits the entire run to 15 seconds. Success exits 0, and invalid
arguments, service expiry or a fatal error exit 2. Shutdown closes all
remaining peers and removes the socket if it still belongs to the listener.
