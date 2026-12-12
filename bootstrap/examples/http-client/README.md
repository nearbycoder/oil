# Conditional HTTP downloads in freestanding Oil

The [client](client.oil) downloads one binary object from a controlled
local service. It checks the version across three HTTP/1.1 requests
and releases the cached bytes only after revalidation. The executable
runs on Linux x64 or ARM64 without a C runtime.

## Run it

From the repository root, the default verification runs the entire
exchange in-process with Oil's [HTTP retrieval library](../../lib/http/).
It opens no sockets. Pass `--loopback` to also run the TCP tests.

```bash
bootstrap/examples/http-client/verify.sh
bootstrap/examples/http-client/verify.sh --loopback
```

For one download, run these commands in Bash. The Python service starts
the Oil executable, checks every request and compares every returned byte
with its 65,536-byte fixture.

```bash
cd bootstrap/examples/http-client
case "$(uname -m)" in
    x86_64) oil=../../seeds/oil-linux-x64 ;;
    aarch64) oil=../../seeds/oil-linux-arm64 ;;
esac
d=$(mktemp -d)
lib=(../../lib/http/{core,request,headers,trailers,framing,chunks,parser,etag,errors}.oil)
"$oil" build "${lib[@]}" client.oil local.oil main.oil -o "$d/client"
python3 -B service.py --loopback "$d/client"
```

## Connection and wire protocol

The [Linux runtime](../../README.md#local-streams-and-time) supports
loopback TCP listeners and outbound Unix sockets. To use a nonblocking
TCP stream, Oil accepts one connection and the [service](service.py)
initiates it. **Oil sends the first HTTP request.** The executable requires
exactly `--loopback`, binds only `127.0.0.1` on an OS-assigned port,
prints the decimal port and a newline on stdout, then closes the listener
after accepting one peer. The service connects only to that loopback port.
There is no external connect operation, DNS, proxy, redirect or URL option.

| Request for `/blob` | Required final reply |
| --- | --- |
| HEAD | 200, Content-Length and one strong ETag |
| GET with `If-Match` from HEAD | 200, same strong ETag, exactly the advertised bytes after length or chunk framing |
| GET with `If-None-Match` from GET and `Connection: close` | 304, same strong ETag, matching length if supplied, then EOF |

The first two replies must allow connection reuse. The [transport](local.oil)
polls a nonblocking stream, resumes short writes and passes each input page
to the incremental HTTP reader. It preserves unread bytes after an interim
reply and rejects extra bytes after a final reply in the same page. A
separate reader keeps the GET body and validator live while handling the
304. The service closes its write side before waiting for the result.

After a successful close, stdout contains the raw body following the port
line. A protocol or transport failure exits 1 with a diagnostic on stderr
and no body. Invalid arguments exit 2 before listening. Use disposable
data on a trusted machine. Another local process could connect first.
There is no authentication, encryption or content digest check.

## Bounds and checks

* One two-second accept budget and a separate two-second budget for the
  entire HTTP exchange, including the final EOF. Partial progress and
  interim replies never restart the monotonic clock budget.
* Three requests, each at most 256 bytes. ETags must be strong and at most
  64 bytes including quotes. Only a validated tag enters a request.
* At most four informational replies per request. Each message allows 32
  fields including trailers, 8,192 metadata bytes including chunk framing,
  and at most 65,536 decoded body bytes. Socket pages hold 4,096 bytes.
* [In-process tests](tests.oil) check the full-size binary body, a version
  change producing 412, every split of four interim messages followed by
  a final HEAD response, invalid validators and malformed framing.
* The opt-in service checks exact request bytes, empty, fixed-length and
  chunked bodies, error status handling, truncated and oversized input,
  mismatched versions and lengths, a stalled accept and a trickling peer.
  Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to the emulator path
  to execute both targets and compare each binary from both Linux seeds.
