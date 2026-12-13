"""Exercise the optional listener, launcher, and versioned LSP notifications."""
from contextlib import contextmanager
from importlib import import_module
import json
import os
from pathlib import Path
import select
import socket
import struct
import subprocess
import sys
import tempfile

from verify import changed, closed, finish, init, mib, opened, parse, point, query, readings_source, rpc, span, uri
from result_options import option_result_edits

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tests"))
ownership = import_module("ownership-probes.programs")

folder, host, emulator, other = sys.argv[1:]
targets = [(host, [])] + ([(other, [emulator])] if emulator else [])
valid = "fn main()->unit{}"
edit = "fn f(x:u64)->u64{x/2}fn main()->unit{let n=f(7);}"
failure = edit.replace("/2", "/0")
unknown = 'fn main()->unit{\r\nlet s="α🌱"; missing()}'
label = "<editor>"
strict_borrows = "--strict-borrows"


@contextmanager
def listener(command, status=0, *, flags=()):
    with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
        path = os.path.join(tmp, "stream")
        with subprocess.Popen([*command, label, path, *flags], stdin=subprocess.DEVNULL,
                              stdout=-1, stderr=-1) as p:
            try:
                assert select.select([p.stdout], [], [], 5)[0]
                assert p.stdout.readline() == b"ready\n"
                yield path
                out, err = p.communicate(timeout=5)
                assert (p.returncode, out, err) == (status, b"", b""), (p.returncode, out, err)
                assert not os.path.exists(path)
            finally:
                if p.poll() is None:
                    p.kill()


def packet(text):
    data = text.encode()
    return struct.pack("<I", len(data)) + data


def fresh_report(compiler, tmp, text, reused=None, *, detail=False, flags=()):
    # Only a successful --stats reply can differ from a fresh seed check.
    Path(tmp, label).write_bytes(text.encode())
    if detail:
        flags = [*flags, "--detail"]
    p = subprocess.run([*compiler, "check", "--json", *flags, label], cwd=tmp,
                       capture_output=True, timeout=10)
    assert p.returncode == (2 if reused is None else 0) and not p.stderr, (text[:200], p)
    if reused is None:
        return p.stdout
    assert json.loads(p.stdout)["reused"] == 0
    return p.stdout.replace(b'"reused":0', f'"reused":{reused}'.encode())


def check_listener(checker, reports, *, flags=()):
    with listener(checker, flags=flags) as path, socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(5)
        sock.connect(path)
        with sock.makefile("rb") as reply:
            for i, (text, report) in enumerate(reports):
                message = packet(text)
                for chunk in (message[:1], message[1:3], message[3:7], message[7:]):
                    sock.sendall(chunk)
                actual = reply.readline()
                assert actual == report, (i, text[:80], actual[:300], report[:300])


def rejected_flags(server, checker, launcher):
    # Unsupported or duplicated flags must fail before announcing readiness.
    with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
        commands = [[*checker, label, os.path.join(tmp, "stream")]]
        if launcher:
            commands.append(["tools/olsp/checked.sh", server[-1], checker[-1]])
        for command in commands:
            for flags in [("--must-use",), ("--stats",), ("--strict-borrow",),
                          (strict_borrows, strict_borrows), ("--checked", "--checked"),
                          (strict_borrows, "--checked")]:
                p = subprocess.run([*command, *flags], input=b"", capture_output=True, timeout=5)
                assert p.returncode == 2 and not p.stdout, (command, flags, p)


def stream(checker, regular, compiler):
    # Force both body reuse and a speculative failure followed by a full
    # retry. The exact statistics and error locations must match stdio.
    signed_local = "fn f()->bool{let x:i64=-4;x/2<0}fn main()->unit{let x=f();}"
    signed_param = "fn f(n:i64[-2..=3])->bool{n<1}fn main()->unit{let x=f(-2);}"
    unicode_param = signed_param.replace("let x=", '\r\nlet s="α🌱";let x=')
    # The two user names collide with len's bucket. The success reset must
    # keep the builtin while dropping the now-absent forward declaration.
    chain = 'fn f1035()->u64{f3576()}fn f3576()->u64{len("ab")}fn main()->unit{let n=f1035();}'
    edits = [
        (edit, 0), (edit.replace("/2", "/3"), 1), (edit.replace("/2", "/3"), 2), (failure, None),
        (signed_local, 0), (signed_local, 2), (signed_local.replace("/2", "/3"), 1),
        (signed_local.replace("/2", "/0"), None),
        # Reusing f must preserve its signed bounds for an edited caller.
        # A range error clears the cache before the next valid frame.
        (signed_param, 0), (signed_param, 2), (signed_param.replace("f(-2)", "f(-3)"), None),
        (signed_param, 0),
        (chain, 0), (chain, 3), (chain[chain.index("fn f3576"):], None),
        ('fn main()->unit{let n=len("ab");}', 0),
        (unicode_param, 0), (unicode_param, 2), (unicode_param.replace("f(-2)", "f(-1)"), 1),
        (unicode_param.replace("f(-2)", "f(-3)"), None), (unicode_param, 0), (unknown, None),
    ]
    edits.extend((text, result if isinstance(result, int) else None)
                 for _, _, text, result in generic_option_edits())
    cases = [text for text, _ in edits] + [
        "", "fn", "use dep;" + valid, "model Demo{}", valid,
        "fn main()->unit{\0}", valid.ljust(65536), valid,
        # --detail would change these unrelated diagnostics.
        "fn f()->unit{}fn main()->unit{f(1)}",
        "fn main()->unit{f(false)}fn f(n:u64)->unit{}", valid,
    ]
    cases.extend(text for _, _, text, _ in array_get_edits())
    cases.extend(text for _, _, text, _ in array_set_edits())
    warm = len(cases)
    cases.extend(text for _, _, text, _ in loan_edits(strict=False))
    cases.extend(text for _, _, text, _ in ownership_edits(strict=False))
    cases.extend([edit, edit])
    messages = [packet(text) for text in cases]
    expected = subprocess.check_output([*regular, "--stats", label], input=b"".join(messages),
                                       timeout=15).splitlines(keepends=True)
    assert len(expected) == len(cases)
    # Establish actual body reuse before the record prefix arrives. Later
    # reuse counts may change, but every reply must still agree with stdio.
    assert [json.loads(line)["reused"] for line in expected[warm:warm + 3]] == [0, 2, 1]
    # A fresh ordinary body cache can warm up again after the ownership probes.
    assert [json.loads(line)["reused"] for line in expected[-2:]] == [0, 2]
    # The listener and stdio checker share reuse code. Compare each edit
    # with an independent compiler process, allowing only the exact hit count.
    with tempfile.TemporaryDirectory() as tmp:
        for i, (text, reused) in enumerate(edits):
            fresh = fresh_report(compiler, tmp, text, reused)
            assert json.loads(expected[i]).get("reused") == reused, (i, text, reused, expected[i])
            assert expected[i] == fresh, (i, text, expected[i], fresh)
    check_listener(checker, zip(cases, expected))
    for bad in [b"\x01", packet(valid)[:-1], struct.pack("<I", 65537)]:
        with listener(checker, 2) as path, socket.socket(socket.AF_UNIX) as sock:
            sock.settimeout(5)
            sock.connect(path)
            sock.sendall(bad)
            sock.shutdown(socket.SHUT_WR)
            assert sock.recv(1) == b""


def traffic():
    alt = "untitled:other"
    return (init + changed(unknown, 1) + opened(unknown, version=-3)
            + changed(valid, -3) + changed(valid, -4)
            + changed([{"text": valid}, {"range": {}, "text": "bad"}], -2)
            + query(1) + opened(valid, alt) + changed(edit, -2)
            + changed(failure, 0) + changed("fn main(", 1) + query(2)
            + changed([{"text": "bad"}, {"text": valid}], 2)
            + changed(valid.ljust(65536), 3) + changed(valid.ljust(65537), 4)
            + query(3) + changed(" " * (2 * mib + 1), 5) + changed(valid, 4) + query(4)
            + changed(valid, 6) + closed() + closed()
            + rpc("textDocument/didOpen", params={"textDocument": {"uri": uri, "text": ""}})
            + closed(alt) + finish)


def verify_wire(wire):
    rows = parse(wire, diagnostics=True)
    replies = [row for row in rows if "id" in row]
    assert [r["id"] for r in replies] == [0, 1, 2, 3, 4, 99]
    assert [r["result"] and r["result"][0]["name"] for r in replies[1:-1]] == [
        "main", None, "main", None]
    notes = [row["params"] for row in rows if "method" in row]
    assert [m.get("version") for m in notes] == [-3, 1, -2, 0, 1, 2, 3, 4, 5, 6, None, None, None]
    assert [i for i, m in enumerate(notes) if m["uri"] != uri] == [1, 12]
    assert all(len(m["diagnostics"]) <= 1 for m in notes)
    issues = {i: m["diagnostics"][0] for i, m in enumerate(notes) if m["diagnostics"]}
    assert set(issues) == {0, 3, 4, 7, 8, 11}, issues
    assert all(issue["source"] == "ocheck" for issue in issues.values())
    assert [i for i, issue in issues.items() if issue["severity"] == 2] == [7, 8]
    assert issues[7]["code"] == issues[8]["code"] == "source_limit"
    start = unknown.index("missing")
    assert issues[0] == {"range": {"start": point(unknown, start), "end": point(unknown, start + 1)},
                         "message": "unknown function", "code": "name", "severity": 1, "source": "ocheck"}
    assert issues[3]["code"] == "range" and "zero" in issues[3]["message"]
    assert issues[11]["message"] == "missing main"
    assert issues[11]["range"]["start"] == issues[11]["range"]["end"] == point("", 0)


def ring(count):
    names = ["main"] + [f"loop_{i}" for i in range(1, count)]
    return "".join(f"fn {name}()->unit{{{target}()}}\n"
                   for name, target in zip(names, names[1:] + names[:1]))


def cycle_reports(compiler):
    # Force a checkpoint inside a scalar, non-monotonic positions, an
    # entry path outside the cycle, and a repeated call to the same name.
    prefix = 'fn main()->unit{entry()}\r\nfn entry()->unit{first()}\rfn first()->unit{let label="'
    mixed = (prefix.ljust(255) + '🌱α";finish();finish()}\n' + " " * 300
             + 'fn middle()->unit{let k="🍋α";first()}\r' + " " * 300
             + 'fn finish()->unit{let s="😀";middle()}')
    callback = ("fn apply(x:u64,f:fn(u64)->u64)->u64{f(x)}fn main()->unit{}"
                "fn left(x:u64)->u64{right(x)}fn right(x:u64)->u64{apply(wrap_add(1,x),left)}")
    handlers = (valid + "fn a(n:u64,s:bool)->result{let p=defer(b,n);ok(n)}"
                "fn b(n:u64,s:bool)->result{let p=and_then(defer(okay,n),c);ok(n)}"
                "fn c(n:u64,s:bool)->result{let p=recover(defer(okay,n),a);ok(n)}"
                "fn okay(n:u64,s:bool)->result{ok(n)}")
    name = "x" * 32740
    long = (valid + f"fn {name}()->unit{{{name}()}}").ljust(65536)
    reports = {}
    with tempfile.TemporaryDirectory() as tmp:
        for text in [mixed, ring(1), callback, handlers, long, ring(64)]:
            report = fresh_report(compiler, tmp, text, detail=True)
            issue, = json.loads(report)["diagnostics"]
            assert issue["code"] == "call.cycle"
            reports[text] = report
    return reports


def expected_diagnostic(text, issue, encoding, path, related):
    data = text.encode()

    def site(edge):
        start = len(data[:edge["byte"]].decode())
        if "endByte" in edge:
            end = len(data[:edge["endByte"]].decode())
        else:
            # Ordinary diagnostics select one scalar, even at a surrogate pair.
            end = start if start == len(text) or text[start] in "\r\n" else start + 1
        return dict(start=point(text, start, encoding), end=point(text, end, encoding))

    expected = dict(code=issue["code"], message=issue["message"], source="ocheck",
                    severity=1, range=site(issue))
    if related and issue["code"] == "call.cycle":
        expected["relatedInformation"] = [
            dict(location=dict(uri=path, range=site(edge)),
                 message=f"{edge['caller']} -> {edge['callee']} ({edge['kind']})")
            for edge in issue["cycle"]]
    return expected


def document_edits():
    # These URIs differ only in the low surrogate. Both files have private
    # callbacks named step, with different signatures.
    other_uri = uri.replace("🌱", "🌲")
    callback = ('fn main()->unit{let y=choose(1);}\r\n'
                'private fn choose(n:u64)->u64{let s="α🌱";apply(step)}\n'
                'private fn apply(f:fn()->u64)->u64{f()}\rprivate fn step()->u64{2}')
    peer = callback.replace("step()->u64{2}", "step()->bool{true}").replace(
        "f:fn()->u64)->u64{f()}", "f:fn()->bool)->u64{if f(){1}else{0}}")
    missing = callback.split("private fn step")[0]
    cycle = callback.replace("{2}", "{choose(1)}")
    shadow = cycle.replace("apply(step)", "let step=n;apply(step)")
    scalar = callback.replace("apply(step)", "apply(🍋)")
    bounded = ('fn main()->unit{let s="α🌱";let x=4-4;let n=gap(4,9);}\r\n'
               'private fn gap(a:u8[4..=10],b:u8[6..=13])->u8[0..=9]{'
               'let s="α🌱";if b>=a{b-a-0}else{a-b}}')
    underflow = bounded.replace("b-a-0", "b-a-1")
    both = underflow.replace("4-4", "4-5")
    outside = bounded.replace("gap(4,9)", "gap(3,9)")

    # Each final snapshot must yield the given reuse count or first error.
    # Exercise both directions of full replacement in one change list.
    return [
        (uri, 1, callback, 0), (other_uri, 1, peer, 0),
        (uri, 2, missing, "unknown function"), (other_uri, 2, peer, 0),
        # A local step hides the private target and breaks the callback cycle.
        (uri, 3, cycle, "recursive call cycle"), (uri, 4, shadow, "callback type mismatch"),
        (uri, 5, scalar, "expected callback name"), (uri, 6, scalar, "expected callback name"),
        (uri, 7, [{"text": missing}, {"text": bounded}], 0),
        (uri, 8, bounded, 2), (uri, 9, bounded.replace("gap(4,9)", "gap(5,9)"), 1),
        (uri, 10, outside, "argument outside declared range"),
        (uri, 11, outside, "argument outside declared range"),
        # The first failure follows a warm edit. Its repeat starts cold.
        (uri, 12, bounded, 0), (uri, 13, bounded, 2),
        (uri, 14, [{"text": valid}, {"text": underflow}], "possible underflow"),
        (uri, 15, underflow, "possible underflow"),
        # Cached dependency order reaches gap first. The retry must instead
        # publish the earlier subtraction in main, just like the cold repeat.
        (uri, 16, bounded, 0), (uri, 17, bounded, 2),
        (uri, 18, both, "possible underflow"), (uri, 19, both, "possible underflow"),
        (uri, 20, bounded, 0), (uri, 21, bounded.replace("b>=a", "b<=a"), "possible underflow"),
        (other_uri, 3, missing, "unknown function"), (uri, 22, callback, 0),
        (other_uri, 4, peer, 0),
    ]


def array_edits():
    # Run without --stats, like checked.sh. A successful wire report always
    # has reused:0 in this mode, regardless of which bodies ocheck skipped.
    success = 0
    other_uri = uri.replace("🌱", "🌲")
    pair = ('fn main()->unit{\r\nlet s="α🌱";let a:[u64;2]=[4,5,];let x=pick(a);}\r'
            'private fn pick(a:[u64;2])->u64{let s="α🌱";a[1]}')
    single = ('fn main()->unit{let x=pick();}\n'
              'private fn pick()->u64{let s="λ🍋";[7][0]}')
    outside = single.replace("[7][0]", "[7][1]")
    negative = pair.replace("[u64;2]", "[u64;-1]", 1)
    bad_element = pair.replace("[4,5,]", "[4,true]")

    # Index 1 is valid only in the first document. Repeat faults as both
    # raw and escaped Unicode, then clear each URI with a valid replacement.
    return [
        (uri, 1, pair, success), (other_uri, 1, single, success),
        (other_uri, 2, single, success),
        (other_uri, 3, outside, "array index out of bounds"),
        (other_uri, 4, outside, "array index out of bounds"),
        (uri, 2, pair, success), (other_uri, 5, single, success),
        (uri, 3, pair.replace("a[1]", "a[1+1]"), "array index out of bounds"),
        (other_uri, 6, single.replace("[7][0]", "[7][-1]"), "expected constant expression"),
        (uri, 4, negative, "expected constant expression"),
        (uri, 5, negative, "expected constant expression"),
        (other_uri, 7, single.replace("[7][0]", "let i=0;[7][i]"), "unknown constant"),
        (uri, 6, pair.replace("[u64;2]", "[u64;0]", 1), "array length must be 1..8"),
        (uri, 7, pair.replace("[u64;2]", "[u64;9]", 1), "array length must be 1..8"),
        (uri, 8, pair.replace("[u64;2]", "[u64;0-1]", 1), "possible underflow"),
        (other_uri, 8, single, success),
        (uri, 9, [{"text": pair}, {"text": bad_element}], "array element must be u64"),
        (uri, 10, bad_element, "array element must be u64"),
        (other_uri, 9, single.replace("[7]", "[]"), "empty array literal"),
        (uri, 11, pair.replace("[4,5,]", "[4,🍋]"), "expected expression"),
        (other_uri, 10, single.replace("[7]", "[1,2,3,4,5,6,7,8,9]"),
         "array literal exceeds 8 elements"),
        (uri, 12, pair.replace("pick(a)", "pick([7])"), "array argument mismatch"),
        (uri, 13, [{"text": negative}, {"text": pair}], success),
        (other_uri, 11, single.replace("[7][0]", "[1,2,3,4,5,6,7,8,][7]"), success),
    ]


def array_get_edits():
    def read(args):
        return ('fn main()->unit{let x=pick(1);}\r\n'
                'private fn pick(i:u64)->u64{let s="α🌱";let a=[4,5];'
                f'let r:result=array_get({args});'
                'match r{ok(v){v}err(e){e/1}}}')

    hit = read("a,i")
    miss = hit.replace("pick(1)", "pick(2)")
    one = read("a")
    extra = read("a,i,🍋")
    other_uri = uri.replace("🌱", "🌲")
    shadow = "\nprivate fn array_get(a:[u64;2])->result{ok(a[0])}"
    return [
        # A miss is a valid result. Reuse pick, then edit its error arm.
        (uri, 1, hit, 0), (uri, 2, hit, 2), (uri, 3, miss, 1),
        (uri, 4, miss.replace("e/1", "e/0"), "possible division by zero"),
        (uri, 5, miss, 0), (uri, 6, read("a,18446744073709551615,"), 0),
        (uri, 7, hit.replace("r:result", "r:u64"), "binding type mismatch"),
        (uri, 8, read(""), "expected an array argument"),
        # A forward declaration reverses which arity is valid in the peer.
        (other_uri, 1, one + shadow, 0),
        (uri, 9, one, "expected array index argument"),
        (uri, 10, one, "expected array index argument"),
        (other_uri, 2, hit + shadow, "invalid arguments"),
        (uri, 11, hit, 0), (other_uri, 3, one + shadow, 0),
        (other_uri, 4, one, "expected array index argument"),
        (other_uri, 5, hit, 0),
        (uri, 12, read("a,"), "expected expression"),
        (uri, 13, read("a,true"), "array index must be u64"),
        (uri, 14, read("a,i,1"), "expected ) after array operation"),
        (uri, 15, hit, 0), (uri, 16, hit, 2),
        # The extra argument spans two UTF-16 units, raw and escaped.
        (uri, 17, extra, "expected ) after array operation"),
        (uri, 18, extra, "expected ) after array operation"),
        (uri, 19, hit, 0), (uri, 20, hit, 2),
    ]


def marked_edits(edits):
    # Pin the seed's first error byte independently of the LSP conversion.
    for path, version, text, result in edits:
        if isinstance(result, str):
            before, after = text.split("@")
            text, result = before + after, (result, len(before.encode()))
        yield path, version, text, result


def array_set_edits():
    def update(args):
        return ('fn main()->unit{\r\nlet s="α🌱";let a=[4/2,5];'
                f'let r:result<[u64;2],u64>=array_set({args});'
                'let y=match r{ok(b){b[1]}err(e){e/1}};}\r'
                'private fn value(x:u8)->u64{let s="λ🍋";x/2}')

    hit = update("a,1,value(8/2)")
    miss = update("a,2,value(8/2)")
    grown = update("a,2,value(8/2+1)")
    both = grown.replace("4/2", "4@/0").replace("x/2", "x/0")
    extra = update("a,2,8,@🍋")
    single = update("[4],0,9").replace("u64;2", "u64;1").replace("b[1]", "b[0]")
    scalar = single.replace("result<[u64;1],u64>", "result").replace("9);", "9)@;")
    wide = update("[0,1,2,3,4,5,6],6,9").replace("u64;2", "u64;7").replace("b[1]", "b[6]")
    other_uri = uri.replace("🌱", "🌲")
    shadow = '\nprivate fn array_set(a:[u64;2],i:u8[0..=1],x:u64)->result<[u64;2],u64>{ok(a)}'
    peer = ('fn main()->unit{\r\nlet s="α🌱";let y=save(array_set([4,5],1,9));}\r'
            'private fn save(r:result<[u64;2],u64>)->result<[u64;2],u64>{'
            'let s="λ🍋";let b=try r;let c=try array_set(b,1,9);ok(c)}')
    wrong_try = peer.replace("->result<[u64;2],u64>", "->result<u64,bool>").replace(
        "try r", "@try r").replace("ok(c)", "ok(c[0])")

    return marked_edits([
        # A local result permits reuse. A miss still checks the replacement.
        (uri, 1, hit, 0), (uri, 2, hit, 2), (uri, 3, miss, 1), (uri, 4, grown, 1),
        (uri, 5, grown.replace("8/2", "8@/0"), "possible division by zero"),
        (uri, 6, grown, 0), (uri, 7, grown, 2),
        # A speculative check reaches value first. Retry must report main's
        # earlier division, just like a cold check of the same source.
        (uri, 8, both, "possible division by zero"), (uri, 9, both, "possible division by zero"),
        (uri, 10, update("a,18446744073709551615,9,"), 0),
        # Only the private forward declaration constrains the index to 0..=1.
        (other_uri, 1, hit + shadow, 0), (other_uri, 2, hit + shadow, 3),
        (uri, 11, miss, 0), (uri, 12, miss, 2),
        (other_uri, 3, update("a,@2,value(8/2)") + shadow, "argument outside declared range"),
        (uri, 13, miss, 0), (other_uri, 4, miss, 2),
        (uri, 14, miss.replace("b[1]", "b[@2]"), "array index out of bounds"),
        (other_uri, 5, peer, 0), (other_uri, 6, peer, 2),
        (uri, 15, hit, 0), (uri, 16, hit, 2),
        (uri, 17, hit.replace("e/1", "e@/0"), "possible division by zero"),
        # Preserve the exact payload through parameters, try and returns.
        (other_uri, 7, peer.replace("save(array_set([4,5]", "@save(array_set([4]"),
         "result argument mismatch"),
        (other_uri, 8, peer.replace("ok(c)", "ok(@[1])"), "result payload type mismatch"),
        (other_uri, 9, peer.replace("ok(c)", "err(@c)"), "result payload type mismatch"),
        (other_uri, 10, wrong_try, "try error type mismatch"),
        (other_uri, 11, peer.replace("[u64;2],u64>", "@[u64;2],bool>", 1),
         "invalid result payload type"),
        (other_uri, 12, peer, 0),
        (uri, 18, wide, 0), (uri, 19, wide, 2),
        (uri, 20, wide.replace("[u64;7]", "@[u64;8]"), "invalid result payload type"),
        (uri, 21, wide.replace("[0,1,2,3,4,5,6]", "@[0,1,2,3,4,5,6,7]"),
         "array_set result supports at most 7 elements"),
        # Even a one-word success payload retains its array type.
        (other_uri, 13, single, 0), (other_uri, 14, single, 2),
        (other_uri, 15, scalar, "binding type mismatch"),
        (uri, 22, update("@true,1,9"), "expected an array"),
        (uri, 23, update("a,@true,9"), "array index must be u64"),
        (uri, 24, update("a,2,@false"), "array replacement type mismatch"),
        (uri, 25, update("a,2@"), "expected replacement element"),
        (uri, 26, update("a,2,@"), "expected expression"),
        (uri, 27, extra, "expected ) after array operation"),
        (uri, 28, extra, "expected ) after array operation"),
        (other_uri, 16, hit + shadow, 0), (uri, 29, miss, 0), (uri, 30, miss, 2),
    ])


def generic_option_edits():
    # The peer's second field binds T directly. Identical constructor text
    # can be valid in one document and invalid in the other.
    other_uri = uri.replace("🌱", "🌲")
    pair = 'record Slot<T>(a:option<T>,b:option<T>);\r\nfn main()->unit{\rlet s="α🌱";'
    peer = pair.replace("b:option<T>", "b:T")

    def numeric(expr):
        return pair + f'let row=Slot({expr},none);let x:option<u64>=row.a;}}'

    number = numeric("if true{none}else{some(7)}")
    absent = 'let row=Slot(a:if true{none}else{none},b:some(s));let x:option<bytes>=row.a;}'
    plain = absent.replace("some(s)", "s")
    flag = pair + 'let row:Slot<bool>=Slot(none,none);let x:option<bool>=row.a;}'
    update = flag.replace("row.a", "Slot(a:if true{none}else{none},..row).a")
    matched = numeric("match some(7){some(n){some(n)}none{none}}")
    variant = "enum E{A(u64),B(u64),C(u64)}\n" + numeric(
        "match E.A(7){E.A(n){none}E.B(n){some(n)}E.C(n){none}}")
    unknown_payload = pair + 'let row=@Slot(if true{none}else{none},none);}'
    inferred_slice = peer.replace("->unit", "->unit needs{native}") + plain.replace(
        "b:s", "b:@packed_slice(0,1)")
    unresolved = flag + '\nprivate fn keep<T>(v:T)->unit{let s="λ🍋";let row:Slot<@T>=Slot(none,none);}'
    scalar = number.replace("some(7)", "@🍋")

    return marked_edits([
        # Prime the body cache. Generic records force full checks even on repeats.
        (uri, 1, edit, 0), (uri, 2, edit, 2), (uri, 3, number, 0), (uri, 4, number, 0),
        (other_uri, 1, peer + plain, 0),
        # A later field, an annotation or the update base can resolve absent arms.
        (uri, 5, pair + absent, 0),
        (other_uri, 2, peer + absent.replace("some(s)", "@some(s)"), "invalid type argument"),
        (uri, 6, pair + plain.replace("b:s", "b:@s"), "record field type mismatch"),
        (other_uri, 3, peer + plain, 0), (uri, 7, flag, 0), (uri, 8, update, 0),
        (uri, 9, update.replace("else{none},..row", "else{some(s)},..@row"),
         "record update base type mismatch"),
        (uri, 10, unknown_payload, "cannot infer option payload"),
        (uri, 11, unknown_payload, "cannot infer option payload"),
        (uri, 12, numeric("if true{some(7)}else{none}"), 0),
        (uri, 13, numeric("if true{some(s)}else{some(7)}@"), "branches have different types"),
        (uri, 14, matched, 0), (uri, 15, variant, 0),
        # After a leading none the middle arm still constrains the final arm.
        (uri, 16, variant.replace("C(n){none}", "C(n){some(false)}@"),
         "match branches have different types"),
        (uri, 17, pair + absent.replace("option<bytes>=row.a", "option<u64>=row.a@"),
         "binding type mismatch"),
        (uri, 18, flag.replace("Slot<bool>", "Slot<@slice>"), "invalid option payload type"),
        (other_uri, 4, inferred_slice, "invalid option payload type"),
        (uri, 19, flag.replace("Slot<bool>", "Slot<@u8>"), "invalid type argument"),
        (uri, 20, flag.replace("none,none", "none,@some(7)"), "type argument mismatch"),
        (uri, 21, unresolved, "invalid option payload type"), (other_uri, 5, peer + plain, 0),
        (uri, 22, scalar, "expected expression"), (uri, 23, scalar, "expected expression"),
        (uri, 24, number, 0), (uri, 25, edit, 0), (uri, 26, edit, 2),
    ])


def loan_edits(strict):
    other = uri.replace("🌱", "🌲")
    overlap = "write overlaps borrowed slice"
    origin = "cannot write to slice while borrowed"
    conflict = "arguments alias during a borrow"
    prefix = "record Pair<L,R>(a:L,b:R);\r\n"
    body = ('fn main()->unit needs{native}{\r\n'
            'let old=Pair(packed_slice(14,4),packed_slice(30,4));'
            'let row=Pair(b:packed_slice(22,4),..old);\r')
    store = 'let s="α🌱";let n=packed_set(31,1);}'
    retained = prefix + body + 'borrow v=row.a;' + store
    replaced = retained.replace("row.a", "row.b")
    original = replaced.replace("row.b", "old.b")
    reordered = retained.replace("a:L,b:R", "b:R,a:L")
    typed = (prefix + valid + '\rprivate fn read(row:Pair<slice,u64>)->unit needs{native}{'
             'let s="α🌱";borrow v=row.a;}')
    swapped = typed.replace("a:L,b:R", "a:R,b:L").replace("borrow v", "borrow @v")

    def write_error(text):
        return text.replace("packed_set", "@packed_set")

    # Only err(B) selects the updated field. A different result arm or
    # enum variant selects the retained field at the same write site.
    tagged = (prefix + 'enum Packet{A(slice),B(slice)}\n' + body
              + 'let r:result<Packet,Packet>=err(Packet.B(row.b));'
              'let e=match r{ok(p){Packet.A(row.a)}err(q){q}};'
              'let x=match e{Packet.A(a){row.a}Packet.B(b){b}};'
              'borrow v=x;' + store.replace("31", "23"))
    via_try = (prefix + body.replace("main()->unit", "work()->result<u64,slice>")
               + 'let r:result<slice,slice>=ok(row.b);let x=try r;borrow v=x;'
               'let s="λ🍋";ok(packed_set(23,1))}\n' + valid)

    # The locals expire at the end of each arm. The two groups of aliases
    # remain independent, and replacing g breaks its connection to h.
    arm = "{let x=packed_slice(i,1);let y=packed_slice(19,1);Wide(x,x,s,s,s,s,y,y)}"
    group = f"if i==0{arm}else{arm}"
    wide = ('record Wide<T>(a:T,b:T,c:T,d:T,e:T,f:T,g:T,h:T);\r\n'
            'fn main()->unit needs{native}{let i=cell(0);let s=packed_slice(1,1);'
            f'let row={group};\rborrow v=row.g;let m="λ🍋";let n=slice_put(row.h,i,1);}}')
    split = wide.replace(group, f"Wide(g:s,..{group})")
    helper = (prefix + 'private fn protect(a:slice,b:slice)->result needs{native}{'
              'borrow v=a;slice_put(b,0,1)}\n' + body + 'let m="λ🍋";let n=protect(row.a,row.b);}')

    edits = [
        (uri, 1, edit, 0), (uri, 2, edit, 0), (uri, 3, edit.replace("/2", "/3"), 0),
        # Equal-width prefix edits change the projection without touching the body.
        (uri, 4, typed, 0), (uri, 5, typed, 0),
        (uri, 6, swapped, "borrow requires slice"), (uri, 7, swapped, "borrow requires slice"),
        (uri, 8, typed, 0), (other, 1, retained, 0), (other, 2, retained, 0),
        (uri, 9, write_error(reordered), overlap), (other, 3, retained, 0),
        (uri, 10, retained, 0), (other, 4, replaced, 0),
        (other, 5, write_error(replaced.replace("31", "23")), overlap),
        (other, 6, write_error(original), overlap), (other, 7, replaced, 0),
        (uri, 11, tagged.replace("err(Packet.B", "ok(Packet.B"), 0),
        (uri, 12, write_error(tagged), overlap), (uri, 13, write_error(tagged), overlap),
        (uri, 14, tagged.replace("err(Packet.B", "err(Packet.A"), 0),
        (other, 8, via_try.replace("ok(row.b)", "err(row.b)"), 0),
        (other, 9, write_error(via_try), overlap), (other, 10, via_try.replace("23", "26"), 0),
        (uri, 15, wide.replace("row.g", "row.a"), 0),
        (uri, 16, wide.replace("slice_put", "@slice_put"), origin),
        (uri, 17, split, 0),
        (uri, 18, split.replace("slice_put(row.h", "@slice_put(v"), "cannot write through borrowed slice"),
        (uri, 19, split, 0), (other, 11, helper, 0),
        (other, 12, helper.replace("=protect(row.a,row.b)", "=@protect(row.a,row.a)"), conflict),
        (other, 13, helper, 0), (uri, 20, edit, 0), (uri, 21, edit, 0),
    ]
    for path, version, text, result in marked_edits(edits):
        if not strict and isinstance(result, tuple) and result[0] in (overlap, origin, conflict):
            result = 0
        yield path, version, text, result


def ownership_edits(strict):
    # Use the same live-loan mutations and disjoint repairs as the runtime probes.
    programs = {case.name: case.program() for case in ownership.cases()}
    pairs = [
        ("transfer.capture-1", "transfer.capture-3", "capture_end"),
        ("transfer.capture-2", "transfer.capture-3", "capture_end"),
        ("indirect.deferred-15", "indirect.deferred-18", "run"),
        ("payload.record-15", "payload.record-18", "poke"),
        ("payload.enum-15", "payload.enum-18", "poke"),
        ("payload.guard-15", "payload.guard-18", "poke"),
        ("slice.result-overlap", "slice.result-disjoint", "edit"),
    ]
    assert len({conflict for conflict, _, _ in pairs}) == 7
    peer = uri.replace("🌱", "🌲")
    versions = {uri: 0, peer: 0}
    for conflict, repair, call in pairs:
        # Leave one error open while its peer succeeds and fails twice
        # (escaped and literal Unicode), then repair each URI independently.
        for path, name in [(uri, conflict), (peer, repair), (peer, conflict),
                           (peer, conflict), (uri, repair), (peer, repair)]:
            # The final marker selects capture_end or the call in main.
            before, after = programs[name].rsplit("@", 1)
            assert after.startswith(call + "("), (name, after)
            before = before.replace("@", "")
            if path == peer:
                lines, line = before.rsplit("\n", 1)
                before = lines + '\r\n    let label = "α🌱";' + line
            result = 0
            if strict and name == conflict:
                result = ("write overlaps borrowed slice", len(before.encode()))
            versions[path] += 1
            yield path, versions[path], before + after, result


def checked_edits():
    direct = 'fn main()->unit needs{native}{borrow v=packed_slice(14,1);let n=@packed_set(cell(1),0);}'
    helper = ('fn edit(p:u64)->u64 needs{native}{packed_set(p,0)}'
              + direct.replace('packed_set(cell(1),0)', 'edit(cell(1))'))
    return marked_edits([
        (uri, 1, edit, 0), (uri, 2, edit, 0),
        (uri, 3, direct, "cannot prove write disjoint from borrowed slice"),
        (uri, 4, direct.replace("@", "").replace("cell(1)", "15"), 0),
        (uri, 5, helper, "cannot prove helper write disjoint from borrowed slice"),
        (uri, 6, helper.replace("@", "").replace("cell(1)", "15"), 0),
        (uri, 7, direct.replace("cell(1)", "14"), "write overlaps borrowed slice"),
        (uri, 8, "fn main()->unit{let @lost=ok(1);}",
         "discarded result (use it on every path or bind with let _discard_REASON)"),
        (uri, 9, edit, 0), (uri, 10, edit, 0),
    ])


def reading_edits():
    source = readings_source()
    return marked_edits([
        (uri, 1, source, 0),
        (uri, 2, source.replace("::Found(s)", "::@Lost(s)"), "unknown variant"),
        (uri, 3, source.replace("::Missing {", "::Missing@(m) {"), "variant takes no payload"),
        (uri, 4, source.replace("Reading<Stop, bytes>::Found(s)", "@Reading<Stop, u64>::Found(s)"),
         "wrong enum instance"),
        (uri, 5, source, 0),
        (uri, 6, source.replace("λ {if", "λ 🌱 {@missing()} {if"), "unknown function"),
        (uri, 7, source.replace("s.count)}", "s.count)@:02}"), "format specifiers are unsupported"),
        (uri, 8, source.replace("λ {if", "λ {@try passengers(on_exit)} {if"),
         "use {try expression} only in format"),
        (uri, 9, source.replace("on_exit finish(", "on_exit @format("),
         "on_exit requires a function returning unit"),
        (uri, 10, source.replace("on_exit finish(on_exit);\n    show", "on_exit finish(on_exit)\n    @show"),
         "expected ';' after on_exit"),
        (uri, 11, source, 0),
    ])


def published_edits(server, checker, compiler, edits, encodings=("utf-16",), *,
                    flags=(), launcher=False, navigation=None):
    data = b""
    reports = []
    snapshots = []
    query_count = 0
    with tempfile.TemporaryDirectory() as tmp:
        for path, version, changes, result in edits:
            # Repeat identical edits as raw UTF-8 and JSON surrogate escapes.
            data += (opened(changes, path) if version == 1 else
                     changed(changes, version, path, ascii=version % 2 == 0))
            text = changes[-1]["text"] if isinstance(changes, list) else changes
            reused = result if isinstance(result, int) else None
            report = fresh_report(compiler, tmp, text, reused, flags=flags,
                                  detail=result == "recursive call cycle")
            reports.append((text, report))
            issues = json.loads(report)["diagnostics"]
            if reused is None:
                issue, = issues
                if isinstance(result, tuple):
                    result, byte = result
                    assert issue["byte"] == issue["combinedByte"] == byte, (path, version, byte, issue)
                assert issue["message"] == result, (path, version, issue)
            else:
                assert issues == [], (path, version, issues)
            answers = []
            if navigation:
                for doc, method, position, expected in navigation[path, version]:
                    request_id = f"nav{query_count}"
                    data += query(request_id, method, position, doc)
                    answers.append(dict(jsonrpc="2.0", id=request_id, result=expected))
                    query_count += 1
            snapshots.append((path, version, text, issues, answers))

    check_listener(checker, reports, flags=flags)
    if flags:
        # Even identical scalar programs start fresh in a strict session.
        check_listener([*checker, "--stats"], reports, flags=flags)
    wires = []
    for encoding in encodings:
        caps = {"textDocument": {"publishDiagnostics": {"relatedInformation": True}}}
        if encoding != "utf-16":
            caps["general"] = {"positionEncodings": [encoding]}
        start = rpc("initialize", 0, {"capabilities": caps})
        with listener(checker, flags=flags) as sock:
            wire = subprocess.check_output([*server, "--check", sock],
                                           input=start + data + finish, timeout=20)
        if launcher:
            launched = subprocess.check_output(["tools/olsp/checked.sh", server[-1], checker[-1], *flags],
                                               input=start + data + finish, timeout=20)
            assert launched == wire, "launcher changed published diagnostics"
        wires.append(wire)
        ready, *rows, stopped = parse(wire, diagnostics=True)
        assert ready["result"]["capabilities"]["positionEncoding"] == encoding
        assert stopped["id"] == 99 and len(rows) == len(snapshots) + query_count
        messages = iter(rows)
        for path, version, text, issues, answers in snapshots:
            note = next(messages)
            diagnostics = [expected_diagnostic(text, issue, encoding, path, True) for issue in issues]
            params = dict(uri=path, version=version, diagnostics=diagnostics)
            assert note["params"] == params, (encoding, note, params)
            for expected in answers:
                reply = next(messages)
                assert reply == expected, (path, version, reply, expected)
        if navigation:
            standalone = subprocess.check_output(server, input=start + data + finish, timeout=20)
            assert parse(standalone) == [ready] + [r for r in rows if "id" in r] + [stopped]
    return wires


def cycles(server, checker, reports):
    # The listener must use the compiler's actual edge order, spans, kinds
    # and declarations. Large replies require multiple transfer pages.
    check_listener(checker, reports.items())

    scalar = 'fn main()->unit{let value="€☀🌱";🌱}'
    wires = []
    for encoding, related in [("utf-8", True), ("utf-16", True), ("utf-32", True),
                              ("utf-16", False), ("utf-16", None)]:
        caps = {"general": {"positionEncodings": ["other", encoding]}}
        if related is not None:
            caps["textDocument"] = {"publishDiagnostics": {"relatedInformation": related}}
        # Exercise maximum URI expansion across all 64 locations once.
        path = "\x01" * 4096 if encoding == "utf-8" else uri
        data = rpc("initialize", 0, {"capabilities": caps}) + opened(valid, "other")
        cases = list(reports) if related else [next(iter(reports))]
        data += opened(cases[0], path)
        for version, text in enumerate(cases[1:], 2):
            data += changed(text, version, path)
        version = len(cases)
        # Ignore a stale correction. An over-limit cycle still has a
        # closing call, and neither it nor a later error leaks old edges.
        large = ring(65)
        data += (changed(valid, version, path) + changed(large, version + 1, path)
                 + changed(scalar, version + 2, path) + changed(valid, version + 3, path)
                 + closed(path) + finish)
        with listener(checker) as sock:
            wire = subprocess.check_output([*server, "--check", sock], input=data, timeout=20)
        wires.append(wire)
        ready, initial, *notes, over, ordinary, fixed, close, stopped = parse(wire, diagnostics=True)
        assert ready["result"]["capabilities"]["positionEncoding"] == encoding
        assert stopped["id"] == 99
        assert len(notes) == len(cases)
        for version, (note, text) in enumerate(zip(notes, cases), 1):
            issue, = json.loads(reports[text])["diagnostics"]
            expected = expected_diagnostic(text, issue, encoding, path, related)
            assert note["params"] == dict(uri=path, version=version, diagnostics=[expected])
        issue, = over["params"]["diagnostics"]
        assert issue == dict(code="call.cycle", severity=1, source="ocheck", message="recursive call cycle",
                             range=span(large, "main", large.rindex("main"), encoding))
        issue, = ordinary["params"]["diagnostics"]
        assert issue["range"] == span(scalar, "🌱", scalar.rindex("🌱"), encoding)
        assert "relatedInformation" not in issue and issue["code"] == "check"
        for note in [initial, fixed, close]:
            assert note["params"]["diagnostics"] == []
    return wires


def bad_replies(reports):
    for answer in (b"", b"{}\n", b"!" * 163840,
                   b'{"schema":"oil.check.v1","ok":true,"sourceBytes":0,"diagnostics":[]}\n'):
        yield valid, answer
    # Ordinary replies still have a 3 KiB / 64-token budget.
    success = dict(schema="oil.check.v1", ok=True, sourceBytes=len(valid), diagnostics=[])
    for extra in ["x" * 3072, [0] * 65]:
        yield valid, json.dumps(dict(success, extra=extra)).encode() + b"\n"
    text = next(iter(reports))
    report = json.loads(reports[text])
    issue, = report["diagnostics"]
    first, *rest = issue["cycle"]
    changes = [dict(endByte=issue["byte"]), dict(cycle=[]), dict(cycle=None),
               dict(cycleOmitted=True), dict(cycle=[first] * 65), dict(cycle=rest),
               dict(kind="defer"), dict(cycle=list(reversed(issue["cycle"])))]
    for patch in [dict(byte=-1), dict(endByte=len(text.encode()) + 1), dict(byte=255),
                  dict(file="other"), dict(kind='call"'), dict(callee="wrong"),
                  dict(caller="wrong"), dict(declaration={})]:
        changes.append(dict(cycle=[dict(first, **patch), *rest]))
    for change in changes:
        bad = dict(report, diagnostics=[dict(issue, **change)])
        yield text, json.dumps(bad).encode() + b"\n"
    yield text, reports[text].replace(b'"cycle":', b'"cycle":[],"cycle":')


def broken_peer(server, reports):
    # A broken, malformed or stale reply cannot clear diagnostics as a
    # successful check. Navigation still works and the stream stays retired.
    for text, answer in bad_replies(reports):
        with tempfile.TemporaryDirectory(dir="/tmp") as tmp, socket.socket(socket.AF_UNIX) as sock:
            path = os.path.join(tmp, "bad")
            sock.bind(path)
            sock.listen()
            sock.settimeout(5)
            with subprocess.Popen([*server, "--check", path], stdin=-1, stdout=-1, stderr=-1) as p:
                try:
                    with sock.accept()[0] as peer:
                        peer.settimeout(5)
                        p.stdin.write(init + opened(text))
                        p.stdin.flush()
                        with peer.makefile("rb") as source:
                            assert source.read(len(packet(text))) == packet(text)
                        if answer:
                            peer.sendall(answer)
                    out, err = p.communicate(changed(unknown, 2) + query(9) + finish, timeout=8)
                    assert p.returncode == 0 and not err
                    _, first, second, symbols, _ = parse(out, diagnostics=True)
                    for note in (first, second):
                        assert note["params"]["diagnostics"][0]["code"] == "checker_unavailable"
                    assert symbols["result"][0]["name"] == "main"
                finally:
                    if p.poll() is None:
                        p.kill()


data = traffic()
reference = None
edit_reference = None
cycle_reference = None
for target, runner in targets:
    server = [*runner, Path(folder, target)]
    checker = [*runner, Path(folder, "checker-" + target)]
    compiler = [*runner, Path("seeds", "oil-" + target).resolve()]
    rebuilt = [*runner, Path(folder, "oil-" + target).resolve()]
    stats_checker = [*checker, "--stats"]
    rejected_flags(server, checker, launcher=not runner)
    stream(stats_checker, [*runner, Path(folder, "ocheck-" + target)], compiler)
    with listener(stats_checker) as path:
        wire = subprocess.check_output([*server, "--check", path], input=data, timeout=30)
    verify_wire(wire)
    if reference is None:
        reference = subprocess.check_output(["tools/olsp/checked.sh", server[-1], checker[-1]],
                                            input=data, timeout=30)
    assert wire == reference, "diagnostics differ between launcher and targets"
    published = (published_edits(server, stats_checker, compiler, document_edits()),
                 published_edits(server, checker, compiler, array_edits()),
                 published_edits(server, stats_checker, compiler, generic_option_edits()),
                 published_edits(server, stats_checker, compiler, array_get_edits()),
                 published_edits(server, stats_checker, compiler, array_set_edits(),
                                 ("utf-16", "utf-8", "utf-32")),
                 published_edits(server, checker, compiler, loan_edits(strict=False), launcher=not runner),
                 published_edits(server, checker, rebuilt, checked_edits(),
                                 flags=("--checked",), launcher=not runner),
                 published_edits(server, checker, rebuilt, reading_edits(),
                                 ("utf-16", "utf-8", "utf-32"), flags=("--checked",)),
                 published_edits(server, checker, compiler, loan_edits(strict=True),
                                 flags=(strict_borrows,), launcher=not runner))
    for flags in [(), (strict_borrows,)]:
        edits, navigation = option_result_edits(strict=bool(flags))
        published += (published_edits(server, checker, compiler, marked_edits(edits),
                                      flags=flags, launcher=not runner, navigation=navigation),)
        published += (published_edits(server, checker, rebuilt, ownership_edits(strict=bool(flags)),
                                      ("utf-16", "utf-8", "utf-32"), flags=flags, launcher=not runner),)
    if edit_reference is None:
        edit_reference = published
    assert published == edit_reference, "edited diagnostics differ between targets"
    reports = cycle_reports(compiler)
    checked = cycles(server, stats_checker, reports)
    if cycle_reference is None:
        cycle_reference = checked
    assert checked == cycle_reference, "cycle diagnostics differ between targets"
    broken_peer(server, reports)
print(f"olsp persistent diagnostics and cycle traces passed on {len(targets)} target(s)")
