# Multipart file uploads in Oil

[The decoder](multipart.oil) indexes a complete `multipart/form-data`
request from the [HTTP parser](../../http/). It keeps file bytes, ordinary
fields and metadata in the original request buffer. A separate
[Linux file helper](save.oil) creates a new file at a path chosen by
the application. Both the library and the [example server](server.oil)
are Oil source.

## Upload a binary file

From the repository root on Linux, run this in Bash with curl installed.
The server accepts one connection on a private Unix socket and exits.
The last command compares the uploaded bytes with the original.

```bash
(
  set -eu
  case "$(uname -m)" in
    x86_64) oil=bootstrap/seeds/oil-linux-x64 ;;
    aarch64) oil=bootstrap/seeds/oil-linux-arm64 ;;
    *) exit 1 ;;
  esac
  (cd bootstrap && sha256sum --check SHA256SUMS)
  work=$(mktemp -d /tmp/oil-upload.XXXXXXXX)
  trap 'rm -rf "$work"' EXIT
  src=(bootstrap/lib/http/{core,request,headers,trailers,framing,chunks,parser}.oil
       bootstrap/lib/web/uploads/{multipart,save}.oil
       bootstrap/lib/http/{response,emit,local}.oil
       bootstrap/lib/web/uploads/server.oil)
  "$oil" check --json --checked "${src[@]}"
  "$oil" build --checked "${src[@]}" -o "$work/upload"
  printf 'Oil\000\377\r\n' > "$work/source"
  "$work/upload" "$work/socket" "$work/received" &
  pid=$!
  while [ ! -S "$work/socket" ] && kill -0 "$pid" 2>/dev/null; do sleep 0.01; done
  curl --disable --noproxy '*' --unix-socket "$work/socket" -fsSi -H 'Expect:' \
    -F caption=demo -F "file=@$work/source" http://local/upload
  wait "$pid"
  cmp "$work/source" "$work/received"
)
```

Expect `201 Created` and a silent comparison. The example takes exactly
one file part named `file`. It validates and ignores other ordinary fields.
An empty file succeeds. It caps the request at 32 HTTP fields, 8192 bytes
of HTTP metadata and 1,081,344 decoded body bytes including multipart
framing. Up to eight parts fit, with 1 MiB for the file and 4096 bytes
per ordinary field. These limits apply together.

The server returns 400 for malformed input, 404 for other paths, 405 for
other methods, 409 for an existing destination, 413 for body or part limits,
431 for HTTP header limits and 500 for other file errors. It waits up to
ten seconds for a client and five seconds per socket read. Use a trusted
private directory and a controlled peer. There is no authentication, TLS
or total upload deadline. The HTTP parser rejects `Expect` headers.

## Decode a form

Use the HTTP request sources and `multipart.oil` for parsing alone.
After `http_feed` or `http_receive` completes a request, select your route,
then call the following functions. Workspace access requires `native`.

1. Reserve `try upload_space(parts)` **cells** at `base`, separate from
   the entire request allocation. Each part costs four cells. Choose
   1–256 parts and independent byte limits from 0 through 33,554,432 for
   files and ordinary fields. Keep the total HTTP body limit in
   `http_request_init` small enough for the available workspace.
2. Call `try upload_parse(req, base, limits)` with a record such as
   `UploadLimits(parts: 8, file_bytes: 1048576, field_bytes: 4096)`.
   Success returns an `UploadForm` after validating the complete form.
   On any error, discard the index. Both fixed-length and chunked HTTP
   bodies work. The HTTP parser buffers the complete decoded body before
   multipart parsing begins.
3. Use `try upload_part(form, i)` for each zero-based index below
   `form.count`, in wire order. Repeated names are preserved.
   `try upload_find(form, "file")` requires exactly one matching name
   with the same case. Both return an `UploadPart`.
4. Read `part.name` and `part.data` as packed HTTP spans.
   `part.filename` and `part.media` are optional spans. A present
   filename, including `filename=""`, selects the file size limit.
   The media span holds the trimmed Content-Type value. Treat these as
   untrusted metadata. Use `http_size(part.data)` and
   `http_start(part.data)` for binary content, including NUL and
   non-UTF-8 bytes. Keep the index and request unchanged while in use.

The decoder requires one Content-Type with a single boundary parameter
of 1–70 MIME boundary characters. It accepts tokens and double-quoted
values, including a quoted boundary with internal spaces. Delimiters
match case exactly. Use CRLF throughout the framing, with optional final
CRLF after the closing delimiter. Boundary prefixes with a different
suffix stay in the payload.

Each part requires `Content-Disposition: form-data` with a nonempty
`name` and an optional `filename`, in either order. One optional
Content-Type can precede or follow it. The decoder checks the media
type and subtype and leaves parameters opaque. Header lines allow 1024
bytes each before CRLF. Other part headers, extra disposition parameters,
backslash escapes, tabs inside quoted parameters, nested multipart,
HTTP Content-Encoding, preambles and epilogues are outside this subset.
No filename or field undergoes percent decoding.

| Decoder error | Meaning |
| --- | --- |
| 1, 2 | Invalid storage, limits or request state, or an invalid part index |
| 5, 10, 15 | Malformed, unsupported or truncated input |
| 6, 9, 11 | Too many parts, oversized payload or long part header |
| 12, 13 | Missing or duplicate name in a unique lookup |

## Save a file

Add `save.oil` for `upload_save_new(path, part, start, capacity)` with
`native, fs`. Supply a trusted application path as Oil `bytes` and
reserve `capacity` scratch **cells** at `start`, separate from all live
buffers. The helper expands one packed byte per cell and calls
[`file_write_new`](../../../README.md#exclusive-file-output). It never uses
client metadata to construct a path. Success returns the byte count.

Error 22 covers a non-file part, invalid span, invalid scratch range or
overlap with file data. Insufficient capacity gives 27. Linux errors pass
through, including 17 for an existing file or final symlink. Creation
uses mode 0600 subject to umask. Keep the parent directory under trusted
control. A write or close failure can leave a partial new file. A lost
HTTP response can follow a successful write.

## Verify

Run `bootstrap/lib/web/uploads/verify.sh` with Bash, Python 3 and curl.
It verifies seed hashes and builds both Linux targets with `--checked`.
Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to run the other
seed and target and compare executables across compilers. The tests
exercise the index and file helpers, curl, fragmented chunked requests,
all byte values, empty and exact-capacity files, malformed and truncated
forms, conflicting destinations and limits on fields, parts and headers.
