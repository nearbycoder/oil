"""End-to-end stdio tests with independent headless and native oracles."""

from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys

HERE = Path(__file__).resolve().parent
BOOT = HERE.parents[1]
sys.path.insert(0, str(HERE.parent / "ocontext03"))
from context03 import Context, read_pages


WORK = Path(sys.argv[1]).absolute()
HOST, OTHER, EMULATOR = sys.argv[2:]
SEED = BOOT / "seeds" / ("oil-" + HOST)
CLI = HERE / "oprojls"
FLAGS = ["--must-use", "--strict-borrows"]
PUBLISH = "textDocument/publishDiagnostics"
EXAMPLES = BOOT / "examples"


def run(*args, cwd=None):
    return subprocess.check_output(args, cwd=cwd, stdin=subprocess.DEVNULL)


def relock(root):
    lock = run(WORK / "pack", "lock", root)
    (root / "Oil.lock").write_bytes(lock)
    return [line.split("  ")[1] for line in lock.decode().splitlines()[1:]]


def check(root, paths, flags=FLAGS):
    cmd = ["check", "--json", "--all", *flags, *paths]
    result = subprocess.run([SEED, *cmd], cwd=root, capture_output=True)
    report = json.loads(result.stdout)
    assert result.returncode == (0 if report["ok"] else 2) and not result.stderr
    if EMULATOR:
        peer = BOOT / "seeds" / ("oil-" + OTHER)
        other = subprocess.run([EMULATOR, peer, *cmd], cwd=root, capture_output=True)
        assert result.returncode == other.returncode and not other.stderr
        # Image sizes differ by target. Diagnostic rows are target-independent.
        assert json.loads(other.stdout)["diagnostics"] == report["diagnostics"]
    return report


def frame(body):
    return b"Content-Type: application/vscode-jsonrpc; charset=utf-8\r\ncontent-Length: %d\r\n\r\n" % len(body) + body


class Client:
    def __init__(self, proc, root, encoding):
        self.proc, self.root, self.encoding = proc, root, encoding
        self.seq = 0
        self.events = []

    def send(self, method, params, **fields):
        msg = dict(jsonrpc="2.0", method=method, params=params, **fields)
        self.proc.stdin.write(frame(json.dumps(msg, ensure_ascii=False).encode()))
        self.proc.stdin.flush()

    def read(self):
        stream = self.proc.stdout
        header = stream.readline()
        assert header.startswith(b"Content-Length: ") and stream.readline() == b"\r\n", header
        msg = json.loads(stream.read(int(header.split()[1])))
        assert msg["jsonrpc"] == "2.0"
        return msg

    def request(self, method, params=None, *, error=None):
        self.seq += 1
        self.send(method, {} if params is None else params, id=self.seq)
        self.events = []
        msg = self.read()
        while "method" in msg:
            self.events.append(msg)
            msg = self.read()
        assert msg["id"] == self.seq
        if error is None:
            assert "result" in msg, (method, msg)
            return msg["result"]
        assert msg["error"]["code"] == error, (method, msg)
        return msg["error"]["message"]

    def uri(self, path):
        return (self.root / path).as_uri()

    def edit(self, path, version, text=None, *, changes=None, method="didChange", refused=False):
        doc = dict(uri=self.uri(path))
        if version is not None:
            doc["version"] = version
        params = dict(textDocument=doc)
        if method == "didOpen":
            doc.update(languageId="oil", text=text)
        elif method == "didChange":
            params["contentChanges"] = changes if changes is not None else [dict(text=text)]
        self.send("textDocument/" + method, params)
        # Require a push before sending any subsequent request.
        if refused:
            msg = self.read()
            assert msg["method"] == "window/logMessage", msg
            return msg["params"]["message"]
        published = {}
        while True:
            msg = self.read()
            assert msg["method"] == PUBLISH, msg
            event = msg["params"]
            uri = event["uri"]
            assert uri not in published
            published[uri] = event["diagnostics"]
            if uri == doc["uri"]:
                assert event.get("version") == version
                return published


@contextmanager
def session(root, encoding="utf-16", options=FLAGS):
    with subprocess.Popen([CLI, root, *options], stdin=-1, stdout=-1, stderr=-1) as proc:
        client = Client(proc, root, encoding)
        try:
            assert client.request("oil/check", error=-32002)
            capabilities = {} if encoding == "utf-16" else dict(general=dict(positionEncodings=["utf-8", "utf-16"]))
            ready = client.request("initialize", dict(capabilities=capabilities, rootUri=root.as_uri()))
            caps = ready["capabilities"]
            assert caps["positionEncoding"] == encoding and caps["textDocumentSync"]["change"] == 2
            assert caps["referencesProvider"] and caps["definitionProvider"]
            assert caps["renameProvider"]["prepareProvider"] and "." in caps["completionProvider"]["triggerCharacters"]
            client.send("initialized", {})
            yield client
            assert client.request("shutdown") is None
            client.send("exit", None)
            out, err = proc.communicate(timeout=10)
            assert proc.returncode == 0 and not out and not err, (proc.returncode, out, err)
        finally:
            if proc.poll() is None:
                proc.kill()


def position(source, offset, encoding):
    # Derive expected units independently from complete Unicode prefixes.
    prefix = source[:offset].decode().replace("\r\n", "\n").replace("\r", "\n")
    tail = prefix.split("\n")[-1]
    size = len(tail.encode()) if encoding == "utf-8" else sum(1 + (ord(c) > 65535) for c in tail)
    return dict(line=prefix.count("\n"), character=size)


def span(source, start, end, encoding):
    return dict(start=position(source, start, encoding), end=position(source, end, encoding))


def navigation(client, ctx):
    state = ctx.before
    assert client.request("oil/state") == state
    all_rows = ctx.query(dict(mode="all"))
    assert client.request("oil/context", dict(mode="all")) == all_rows
    query = dict(mode="impact", name="main", snapshot=state["snapshot"], budget=512)
    assert read_pages(lambda q: client.request("oil/page", q), query) == ctx.query(
        dict(mode="impact", name="main", snapshot=state["snapshot"]))

    def location(f, start, end):
        path = state["files"][f]["path"]
        return dict(uri=client.uri(path), range=span(ctx.sources[f], start, end, client.encoding))

    # Check declaration and call-site selection, including fields, variants
    # and all callers in other packages, with and without the declaration.
    for decl in all_rows["declarations"]:
        request = dict(mode="refs", id=decl["id"], snapshot=state["snapshot"])
        expected = ctx.query(request)
        assert client.request("oil/context", request) == expected
        site = decl["location"]
        definition = location(site["file"], site["byte"], site["endByte"])
        refs = [location(r["file"], r["start"], r["end"]) for r in expected["references"]]
        for i, ref in enumerate([definition] + refs):
            at = dict(textDocument=dict(uri=ref["uri"]), position=ref["range"]["start"])
            assert client.request("textDocument/definition", at) == definition
            include = i % 2 == 0
            args = dict(at, context=dict(includeDeclaration=include))
            assert client.request("textDocument/references", args) == ([definition] if include else []) + refs
        assert client.request("textDocument/hover", at)["contents"]["value"] == decl["signature"]


def compare_diagnostics(client, published, root, paths, flags=FLAGS):
    report = check(root, paths, flags)
    assert client.request("oil/check") == report
    expected = {}
    for d in report["diagnostics"]:
        path, at = d["file"], d["byte"]
        data = (root / path).read_bytes()
        char = data[at:].decode()[:1]
        size = 0 if char in "\r\n" else len(char.encode())
        diagnostic = dict(range=span(data, at, at + size, client.encoding),
                          code=d["code"], message=d["message"], severity=1, source="oil", data=d)
        expected.setdefault(client.uri(path), []).append(diagnostic)
    assert {uri: ds for uri, ds in published.items() if ds} == expected, (published, expected)
    return report["ok"]


def cross_file(encoding):
    root = shutil.copytree(EXAMPLES / "project", WORK / ("counter ✨ " + encoding))
    copy = shutil.copytree(root, WORK / ("expected-" + encoding))
    ctx = Context(root)
    initial = ctx.before
    main, stock = "src/main.oil", "vendor/stock/order.oil"
    original = (root / main).read_bytes()
    with session(root, encoding) as client:
        navigation(client, ctx)
        assert client.edit(main, 1, original.decode(), method="didOpen") == {client.uri(main): []}
        guard = dict(mode="refs", id=1, snapshot=initial["snapshot"])
        page = client.request("oil/page", dict(mode="all", budget=512))
        assert page["next"]
        # Shift the call on its own line across a tab and a non-BMP scalar.
        draft = original.replace(b"    let bill", '\twrite("á🌱"); let bill'.encode(), 1).replace(b"\n", b"\r\n")
        (copy / main).write_bytes(draft)
        published = client.edit(main, 2, draft.decode())
        assert compare_diagnostics(client, published, copy, relock(copy))
        after = Context(copy)
        assert after.before["snapshot"] != initial["snapshot"]
        assert client.request("oil/context", guard, error=-32801) == "stale_snapshot"
        assert client.request("oil/page", dict(mode="all", cursor=page["next"]), error=-32602) == "invalid_cursor"
        navigation(client, after)
        at = draft.index(b"order(")
        pos = position(draft, at, encoding)
        cursor = dict(textDocument=dict(uri=client.uri(main), version=2), position=pos)
        assert client.request("textDocument/definition", dict(cursor, snapshot=initial["snapshot"]),
                              error=-32801) == "stale_snapshot"
        assert client.request("textDocument/definition", dict(cursor, position=dict(line=0, character=0))) is None

        # Reject a split scalar in change two without applying change one.
        split = position(draft, draft.index("🌱".encode()), encoding)
        split["character"] += 1
        assert client.request("textDocument/definition", dict(cursor, position=split), error=-32602)
        before = [dict(range=dict(start=pos, end=pos), text="oops"),
                  dict(range=dict(start=split, end=split), text="x")]
        assert client.edit(main, 3, changes=before, refused=True)
        assert "stale_version" in client.edit(main, 1, "bad", refused=True)
        assert "already_open" in client.edit(main, 7, "bad", method="didOpen", refused=True)
        assert client.request("oil/state") == after.before

        # The second range is relative to the changed line, not the old one.
        moved = draft[:at] + b"  " + draft[at:]
        changes = [dict(range=dict(start=pos, end=pos), text="  ", rangeLength=0),
                   dict(range=span(moved, at + 2, at + 7, encoding), text="typo", rangeLength=5)]
        (copy / main).write_bytes(moved.replace(b"order(", b"typo(", 1))
        published = client.edit(main, 3, changes=changes)
        assert not compare_diagnostics(client, published, copy, relock(copy))
        assert client.request("oil/state", error=-32803) == "check_failed"
        assert client.request("textDocument/definition", cursor, error=-32801) == "stale_version"
        assert client.request("textDocument/references", dict(cursor, textDocument=dict(uri=client.uri(main))),
                              error=-32803) == "check_failed"
        (copy / main).write_bytes(draft)
        assert client.edit(main, 4, draft.decode()) == {client.uri(main): []}

        # An unsaved dependency edit invalidates callers in both open and
        # unopened files. Compare the whole native report and every push.
        source = (root / stock).read_text()
        client.edit(stock, 1, source, method="didOpen")
        broken = source.replace("fn order(", "fn supply(")
        (copy / stock).write_text(broken)
        published = client.edit(stock, 2, broken)
        assert len(published) == 3
        assert not compare_diagnostics(client, published, copy, relock(copy))
        (copy / stock).write_text(source)
        cleared = client.edit(stock, None, method="didClose")
        assert cleared == {uri: [] for uri in published}
        assert client.request("oil/state") == after.before
        assert client.edit(main, None, method="didClose") == {client.uri(main): []}
        assert client.request("oil/state") == initial
        assert client.request("oil/context", guard) == ctx.query(guard)
    assert Context(root).before == initial
    print(encoding, "cross-file diagnostics, context, incremental edits and rollback passed")


def private_and_stale():
    root = shutil.copytree(EXAMPLES / "tiles", WORK / "tiles")
    ctx = Context(root)
    name = "src/right.oil"
    path = root / name
    old, lock = path.read_bytes(), (root / "Oil.lock").read_bytes()
    with session(root) as client:
        navigation(client, ctx)
        right = dict(textDocument=dict(uri=client.uri(name)), position=dict(line=1, character=12))
        doc, = client.request("textDocument/rename", dict(right, newName="right_edge"))["documentChanges"]
        assert doc["textDocument"] == dict(uri=client.uri(name), version=None)
        assert len(doc["edits"]) == 2
        for file, count in ((name, 1), ("src/main.oil", 0)):
            items = client.request("textDocument/completion", dict(textDocument=dict(uri=client.uri(file)),
                                                                    position=dict(line=0, character=0)))["items"]
            assert sum(row["label"] == "edge" for row in items) == count
        assert client.request("oil/context", dict(mode="refs", name="edge"), error=-32602) == "ambiguous_name"
        assert client.request("oil/context", dict(mode="refs", id=0), error=-32602) == "missing_snapshot"
        assert "unknown_file" in client.edit("unlisted.oil", 1, "", method="didOpen", refused=True)
        assert "unknown_file" in client.edit("../other.oil", 1, "", method="didOpen", refused=True)
        # Turning both private declarations public really is a conflict.
        copy = shutil.copytree(root, WORK / "public")
        for side in ("left", "right"):
            side_path = f"src/{side}.oil"
            source = (root / side_path).read_text().replace("private fn", "fn")
            (copy / side_path).write_text(source)
            published = client.edit(side_path, 1, source, method="didOpen")
        assert not compare_diagnostics(client, published, copy, relock(copy))
        assert client.request("oil/context", dict(mode="all"), error=-32803) == "check_failed"
        for side in ("left", "right"):
            client.edit(f"src/{side}.oil", None, method="didClose")
        assert client.request("oil/state") == ctx.before
        # Change equal-length bytes without advancing timestamps. A new
        # internally consistent lock must still fail against the pinned state.
        stat = path.stat()
        path.write_bytes(old.replace(b"right", b"RIGHT", 1))
        os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        assert client.request("oil/state", error=-32801) == "stale_snapshot"
        for method in ("rename", "prepareRename", "completion"):
            assert client.request("textDocument/" + method, dict(right, newName="right_edge"),
                                  error=-32801) == "stale_snapshot"
        stale = subprocess.run([CLI, root], input=b"", capture_output=True)
        assert stale.returncode == 2 and not stale.stdout and b"lock" in stale.stderr
        relock(root)
        assert client.request("oil/check", error=-32801) == "stale_snapshot"
        path.write_bytes(old)
        (root / "Oil.lock").write_bytes(lock)
        assert client.request("oil/state") == ctx.before
        manifest = root / "Oil.pack"
        manifest.write_bytes(manifest.read_bytes() + b"# changed\n")
        relock(root)
        assert client.request("oil/context", dict(mode="all"), error=-32801) == "stale_snapshot"
    print("qualified private helpers, name conflicts, stale locks, sources and manifests passed")


def editing(encoding):
    root = shutil.copytree(EXAMPLES / "project", WORK / ("rename " + encoding))
    initial = Context(root).before
    main = "src/main.oil"
    raw = (root / main).read_bytes()
    draft = raw.replace(b"    let bill", '    write("🌱"); let bill'.encode(), 1).replace(b"\n", b"\r\n")
    before = WORK / ("before-" + encoding + ".json")
    runner = HERE.parent / "oproject/oproject"
    before.write_bytes(run(runner, "test", root, "--checked"))
    with session(root, encoding, ["--checked"]) as client:
        client.edit(main, 1, draft.decode(), method="didOpen")
        state = client.request("oil/state")
        def cursor(needle):
            return dict(textDocument=dict(uri=client.uri(main), version=1),
                        position=position(draft, draft.index(needle), encoding), snapshot=state["snapshot"])
        def rename(needle, new, error=None):
            return client.request("textDocument/rename", dict(cursor(needle), newName=new), error=error)
        start = draft.index(b"order(")
        assert client.request("textDocument/prepareRename", cursor(b"rder(")) == dict(
            range=span(draft, start, start+5, encoding), placeholder="order")
        assert client.request("textDocument/prepareRename", cursor(b"main")) is None
        assert client.request("textDocument/prepareRename", cursor("🌱".encode())) is None
        assert rename(b"test_remaining", "test_changed", -32602) == "test_identity"
        assert rename(b"order(", "receipt", -32602) == "rename_conflict"
        assert rename(b"order(", "with space", -32602) == "invalid_identifier"
        assert rename(b"filled", "quantity", -32602) == "rename_conflict"
        field = rename(b"filled", "complete")["documentChanges"]
        assert [len(doc["edits"]) for doc in field] == [2, 2]
        local, = rename(b"bill", "invoice")["documentChanges"]
        assert len(local["edits"]) == 3
        assert all(e["range"]["start"]["line"] < 7 for e in local["edits"])
        guarded = dict(cursor(b"order("), newName="purchase", snapshot=initial["snapshot"])
        assert client.request("textDocument/rename", guarded, error=-32801) == "stale_snapshot"
        changes = rename(b"order(", "purchase")["documentChanges"]
        assert [len(doc["edits"]) for doc in changes] == [2, 1, 2]
        candidate = shutil.copytree(root, WORK / ("candidate-" + encoding))
        for doc, file in zip(changes, state["files"]):
            name = file["path"]
            assert doc["textDocument"] == dict(uri=client.uri(name), version=1 if name == main else None)
            original = draft if name == main else (root / name).read_bytes()
            sites = [i for i in range(len(original)) if original.startswith(b"order(", i)]
            assert doc["edits"] == [dict(range=span(original, i, i+5, encoding), newText="purchase") for i in sites]
            (candidate / name).write_bytes(original.replace(b"order(", b"purchase("))
        assert client.request("oil/state") == state
        relock(candidate)
        run(runner, "test", candidate, "--checked", "--baseline", before)

        # A rejected prefix can reuse names for hints only. No former
        # positions or previous draft versions can be reused for edits.
        version = 1
        def hints(text):
            nonlocal version
            version += 1
            client.edit(main, version, text)
            args = dict(textDocument=dict(uri=client.uri(main), version=version),
                        position=position(text.encode(), len(text.encode()), encoding))
            result = client.request("textDocument/completion", args)
            return {row["label"]: row for row in result["items"]}
        assert set(hints("use ")) == {"receipt"}
        assert "Receipt" in hints("fn main() -> ") and "order" not in hints("fn main() -> ")
        capabilities = hints("fn main() -> unit needs { stdout, ")
        assert {"native", "stdin"} <= capabilities.keys() and not {"stdout", "order"} & capabilities.keys()
        body = 'fn main() -> unit needs { stdout } { write("🌱"); let bill = receipt(order(1, 2)); '
        assert set(hints(body + "bill.")) == {"quantity", "filled"}
        assert hints(body + "bill.qu")["quantity"]["detail"] == "quantity: u64"
        assert set(hints(body + "Order.")) == {"Filled", "Short"}
        assert hints(body + "Receipt(filled: true, ")["quantity"]["insertText"] == "quantity: "
        assert hints(body + "bi")["bill"]["kind"] == 6
        assert not hints(body + "// bi") and not hints(body + 'write("bi')
        assert set(hints(body + 'write(f"{{literal}} {bill.')) == {"quantity", "filled"}
        assert client.request("textDocument/rename", dict(cursor(b"order("), newName="buy"),
                              error=-32801) == "stale_version"
        args = dict(textDocument=dict(uri=client.uri(main), version=version),
                    position=dict(line=0, character=3), newName="buy")
        assert client.request("textDocument/rename", args, error=-32803) == "check_failed"
    assert Context(root).before == initial
    print(encoding, "contextual hints, scoped edits, checked cross-package rename and project test baseline passed")


def native_syntax():
    root = WORK / "readings"
    root.mkdir()
    (root / "Oil.pack").write_text("root sensor\npackage sensor\nsource app.oil\n")
    source = (HERE / "fixtures/readings.oil").read_text()
    (root / "app.oil").write_text(source)
    assert check(root, relock(root), ["--checked"])["ok"]
    with session(root, options=["--checked"]) as client:
        def cursor(data, offset, version):
            return dict(textDocument=dict(uri=client.uri("app.oil"), version=version),
                        position=position(data.encode(), offset, "utf-16"))
        # No navigation request has primed an index before this partial draft.
        partial = source + "fn guess()->Reading<u64>{Reading<u64>::"
        client.edit("app.oil", 1, partial, method="didOpen")
        variants = client.request("textDocument/completion", cursor(partial, len(partial), 1))
        assert [it["detail"] for it in variants["items"]] == ["Reading.Value(T)", "Reading.Missing"]
        client.edit("app.oil", 2, source)
        options = client.request("textDocument/completion", cursor(source, source.index("finish(7)"), 2))
        names = {it["label"] for it in options["items"]}
        assert {"finish", "print"} <= names and not {"read", "process_exit", "main"} & names
        for old, new, count in (("Reading.Value", "Sample", 6), ("Value(n)", "Fetched", 3),
                                ('n}")', "total", 2), ("finish(7)", "cleanup", 2)):
            args = dict(cursor(source, source.index(old), 2), newName=new)
            document, = client.request("textDocument/rename", args)["documentChanges"]
            assert len(document["edits"]) == count
    print("Generic enum, interpolation binding, cleanup rename and first-draft completions passed")


def check_flags():
    root = WORK / "flags"
    root.mkdir()
    (root / "Oil.pack").write_text("root app\npackage app\nsource app.oil\n")
    app = root / "app.oil"
    bad = subprocess.run([CLI, root, "--checked", "--checked"], input=b"", capture_output=True)
    assert bad.returncode == 2 and b"duplicate --checked" in bad.stderr
    for path, flag in [("tools/oguard/examples/conditional.oil", "--must-use"),
                       ("tests/strict-spans/overlap.oil", "--strict-borrows")]:
        app.write_bytes((BOOT / path).read_bytes())
        paths = relock(root)
        for flags in ([], [flag], ["--checked"]):
            with session(root, options=flags) as client:
                published = client.edit(app.name, 1, app.read_text(), method="didOpen")
                assert compare_diagnostics(client, published, root, paths, flags) == (not flags)
    app.write_text("fn main()->unit needs{native}{borrow v=packed_slice(14,1);let n=packed_set(cell(1),0);}")
    paths = relock(root)
    for flags in (FLAGS, ["--checked"]):
        with session(root, options=flags) as client:
            published = client.edit(app.name, 1, app.read_text(), method="didOpen")
            assert compare_diagnostics(client, published, root, paths, flags) == (flags == FLAGS)
            if flags != FLAGS:
                assert client.request("oil/state", error=-32803) == "check_failed"
                fixed = client.edit(app.name, 2, app.read_text().replace("cell(1)", "15"))
                assert fixed == {client.uri(app.name): []} and client.request("oil/check")["ok"]
    print("ordinary and opt-in native diagnostic flags passed")


def addresses(target):
    root = shutil.copytree(EXAMPLES / "tiles", WORK / ("source-" + target))
    app = root / "src/main.oil"
    # Put the statement after a non-ASCII literal, for byte-to-LSP mapping.
    app.write_text(app.read_text().replace("    print(", '    write("🌱"); print('))
    paths = relock(root)
    image, table = WORK / ("tiles-" + target), WORK / ("tiles-" + target + ".map")
    run(SEED, "build", *FLAGS, "--map", table, *paths, "-o", image, "--target", target, cwd=root)
    reader = [WORK / HOST]
    if target == HOST or EMULATOR:
        runner = [] if target == HOST else [EMULATOR]
        assert run(*runner, image) == "🌱3\n".encode()
        reader = [*runner, WORK / target]
    sources = [arg for path in paths for arg in ("--source", path)]
    stamp = run(*reader, "--image", image, "--snapshot", *sources, table, cwd=root).decode().strip()
    binary, map_bytes = image.read_bytes(), table.read_bytes()
    joined = b"\0".join((root / p).read_bytes() for p in paths)
    assert stamp == sha256(b"".join(sha256(b).digest() for b in (binary, map_bytes, joined))).hexdigest()
    params = dict(imageSha256=sha256(binary).hexdigest(), buildSnapshot=stamp)
    listing = run(*reader, "--lines", table, cwd=root).decode().splitlines()
    hits = [line.split("\t")[0] for line in listing if line.split("\t")[2] in ("edge", "main")]
    assert len(hits) >= 5
    with session(root, options=FLAGS + ["--image", image, "--map", table]) as client:
        for address in hits:
            params["address"] = address
            native = run(*reader, "--image", image, "--expect", stamp, *sources,
                         "--json", table, address, cwd=root)
            frame, = json.loads(native)["frames"]
            site = frame["location"]
            path = paths[site["fileIndex"]]
            start = position((root / path).read_bytes(), site["byte"], client.encoding)
            expected = dict(uri=client.uri(path), range=dict(start=start, end=start))
            assert client.request("oil/address", params) == dict(imageSha256=params["imageSha256"],
                buildSnapshot=stamp, target=target, frame=frame, location=expected)
        miss = client.request("oil/address", dict(params, address="0"))
        assert miss["location"] is None and not miss["frame"]["mapped"]
        for key in ("buildSnapshot", "imageSha256"):
            assert client.request("oil/address", dict(params, **{key: "0" * 64}), error=-32803)
        assert client.request("oil/address", dict(params, address="0x10000000000000000"), error=-32602)
        image.write_bytes(binary[:-1] + bytes([binary[-1] ^ 1]))
        assert client.request("oil/address", params, error=-32803) == "image_mismatch"
        image.write_bytes(binary)

        # Shift a declaration without changing emitted instructions. Even
        # with the correct executable hash, a substituted map must fail.
        moved = shutil.copytree(root, WORK / ("moved-" + target))
        left = "src/left.oil"
        (moved / left).write_bytes(b"\n" + (root / left).read_bytes())
        image2, table2 = WORK / (target + ".second"), WORK / (target + ".second.map")
        run(SEED, "build", *FLAGS, "--map", table2, *paths, "-o", image2, "--target", target, cwd=moved)
        assert image2.read_bytes() == binary and table2.read_bytes() != map_bytes
        table.write_bytes(table2.read_bytes())
        assert client.request("oil/address", params, error=-32803) == "build_mismatch"
        table.write_bytes(map_bytes)
        # Even an unchanged-length comment edit outside the frame matters.
        text = (root / left).read_text().replace("left", "LEFT")
        client.edit(left, 1, text, method="didOpen")
        assert client.request("oil/address", params, error=-32803) == "build_mismatch"
        client.edit(left, None, method="didClose")
        assert client.request("oil/address", params)["location"] == expected
    execution = "executed" if target == HOST or EMULATOR else "cross-built only"
    print(target, execution, "with", len(hits), "PC mappings and image/map/source mismatch checks")


def protocol():
    root = EXAMPLES / "tiles"
    with session(root) as client:
        for bad in (b"{", b'{"key":1,"key":2}', b"\xff", rb'{"id":"\ud800"}'):
            client.proc.stdin.write(frame(bad))
            client.proc.stdin.flush()
            assert client.read()["error"]["code"] == -32700
        assert client.request("unknown", error=-32601)
        assert client.request("initialize", error=-32600)
        assert client.request("oil/check")["ok"]
        alias = client.uri("src/left.oil").replace("file:///", "file://localhost/")
        client.send("textDocument/didOpen", dict(textDocument=dict(uri=alias, languageId="oil",
                                                                   version=8, text="fn bad() -> unit {")))
        opened = client.read()["params"]
        assert opened["uri"] == alias and opened["version"] == 8 and opened["diagnostics"]
        client.send("textDocument/didClose", dict(textDocument=dict(uri=alias)))
        assert client.read()["params"] == dict(uri=alias, diagnostics=[])
    for bad in (b"Content-Length: 1\r\nContent-Length: 1\r\n\r\n0",
                b"Content-Length: 9\r\n\r\n0", b"Content-Length: 16777217\r\n\r\n"):
        result = subprocess.run([CLI, root], input=bad, capture_output=True)
        assert result.returncode == 2 and not result.stdout
    premature = frame(b'{"jsonrpc":"2.0","method":"exit"}')
    result = subprocess.run([CLI, root], input=premature, capture_output=True)
    assert result.returncode == 1 and not result.stdout
    print("stdio framing, lifecycle, parse error recovery and bounds passed")


def imports():
    root = shutil.copytree(EXAMPLES / "tiles", WORK / "imports")
    copy = shutil.copytree(root, WORK / "import-copy")
    path = "src/left.oil"
    original = (root / path).read_text()
    guard = Context(root).before["snapshot"]
    with session(root) as client:
        source = "use right;\n" + original
        (copy / path).write_text(source)
        paths = relock(copy)
        assert paths[:2] == ["src/right.oil", path]
        published = client.edit(path, 1, source, method="didOpen")
        assert compare_diagnostics(client, published, copy, paths)
        navigation(client, Context(copy))
        query = dict(mode="refs", file=0, byte=source.index("edge("), snapshot=guard)
        assert client.request("oil/context", query, error=-32801) == "stale_snapshot"

        # An unlisted sibling in the user's tree is never a compiler input.
        (root / "src/hidden.oil").write_text("fn hidden() -> u64 { 1 }\n")
        source = "use hidden;\n" + original
        (copy / path).write_text(source)
        published = client.edit(path, 2, source)
        report = client.request("oil/check")
        assert report == check(copy, ["src/left.oil", "src/right.oil", "src/main.oil"])
        diagnostic, = report["diagnostics"]
        assert diagnostic["file"] == "src/hidden.oil" and diagnostic["code"] == "io"
        assert published[client.uri(path)][0]["data"] == diagnostic
        lock = root / "Oil.lock"
        lock.write_bytes(lock.read_bytes() + b"\n")
        client.send("workspace/didChangeWatchedFiles", dict(changes=[dict(uri=lock.as_uri(), type=2)]))
        assert client.request("oil/check", error=-32801) == "stale_snapshot"
        clear, warning = client.events
        assert clear["method"] == PUBLISH and clear["params"]["diagnostics"] == []
        assert warning["method"] == "window/logMessage"
    print("import reordering, undeclared sibling isolation and stale diagnostic clearing passed")


def large():
    sys.path.insert(0, str(BOOT.parent / "bench/agent/edit-oracle"))
    from fixtures import materialize

    root = WORK / "large"
    materialize("large", "base", root)
    with session(root, "utf-8") as client:
        for edit, path, method in (("failed", "tickets.oil", "didOpen"),
                                   ("signature", "prices.oil", "didOpen")):
            oracle = WORK / edit
            paths = materialize("large", edit, oracle)
            published = client.edit(path, 1, (oracle / path).read_text(), method=method)
            assert compare_diagnostics(client, published, oracle, paths) == (edit == "signature")
        ctx = Context(oracle)
        assert len(ctx.before["files"]) == 23
        for name in ("prices::fare", "zone0::zone0.oil::charge", "zone15::zone15.oil::charge"):
            query = dict(mode="refs", name=name, snapshot=ctx.before["snapshot"])
            assert client.request("oil/context", query) == ctx.query(query)
    print("BUILD-1 large graph failed edit, two-buffer repair and private references passed")


signal.alarm(180)
protocol()
for encoding in ("utf-8", "utf-16"):
    cross_file(encoding)
    editing(encoding)
private_and_stale()
native_syntax()
imports()
check_flags()
large()
for target in (HOST, OTHER):
    addresses(target)
