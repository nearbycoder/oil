"""Run labelled examples and check diagnostics against original source bytes."""
import json
import os
import subprocess
import sys
from itertools import permutations
from pathlib import Path

from catalogue import synchronize


def check(source, expected, args=()):
    records = []
    for command in COMMANDS:
        result = subprocess.run([*command, *args], input=source, capture_output=True, timeout=10)
        assert (result.returncode, result.stderr) == (int(bool(expected)), b""), result
        records.append(result.stdout)
    assert records[0] == records[-1]
    doc = json.loads(records[0])
    assert (doc["ok"], doc["schema"], doc["count"]) == (True, "oil.lint.v1", len(expected)), doc
    sources = [source] if doc["files"][0]["path"] is None else [
        Path(row["path"]).read_bytes() for row in doc["files"]]
    found = []
    for diag in doc["diagnostics"]:
        for span in (diag, diag.get("owner"), diag.get("related")):
            if span is None:
                continue
            file, pos = span["file"], span["byte"]
            data = sources[file]
            assert 0 <= pos < span["endByte"] <= len(data)
            assert span["combinedByte"] == doc["files"][file]["start"] + pos
            assert span["line"] == data.count(b"\n", 0, pos) + 1
            assert span["column"] == pos - data.rfind(b"\n", 0, pos)
        found.append((diag["code"], sources[diag["file"]][diag["byte"]:diag["endByte"]]))
    assert found == expected, (found, expected, source[:300])
    return doc


def options():
    for cmd in COMMANDS:
        info = json.loads(subprocess.check_output([*cmd, "--help"], timeout=10))
        codes = {rule["code"] for rule in info["rules"]}
        assert "empty-range" in codes and len(codes) == len(info["rules"])
        defaults = {rule["code"] for rule in info["rules"] if rule["default"]}
        assert "--must-use" in info["usage"] and "--require-labels" in info["usage"]
        assert {"discarded-result", "swallowed-error", "positional-record"} <= codes - defaults
        assert {"discarded-option", "redundant-option-match"} <= codes - defaults
        assert "redundant-enum-arm" in codes - defaults
        assert {"invalid-wildcard", "unreachable-wildcard", "match-arm-type", "invalid-cleanup"} <= defaults
        assert {"option-payload", "option-arms", "callback-arguments", "callback-mismatch"} <= defaults
        assert {"record-arity", "record-field-type", "record-update", "record-update-base",
                "mixed-record-arguments"} <= defaults
        assert {"constant-order", "constant-arithmetic", "constant-range"} <= defaults
        assert {"unknown-variant", "unqualified-variant", "variant-arity", "variant-payload",
                "missing-arm", "duplicate-arm", "wrong-enum"} <= defaults
        for args, code in [(("--only",), "missing_rule"), (("--only", "maybe"), "unknown_rule"),
                           (("--only", "unused-result", "--only", "typo"), "unknown_rule"),
                           (("--exclude", "empty-range", "--exclude"), "missing_rule"),
                           (("--strict", "--exclude", "maybe"), "unknown_rule"),
                           (("--only", "unused-binding", "--exclude", "unused-result"), "unknown_option"),
                           (("--must-use", "--only", "swallowed-error"), "unknown_option"),
                           (("--require-labels", "--only", "positional-record"), "unknown_option"),
                           (("--require-labels", "--require-labels"), "unknown_option"),
                           (("--strict", "--only", "empty-range"), "unknown_option")]:
            r = subprocess.run([*cmd, *args], input=b"", capture_output=True, timeout=10)
            assert r.returncode == 2 and not r.stderr and json.loads(r.stdout)["error"]["code"] == code
    check(b"fn run0()->unit{for j in range(0){}}", [("empty-range", b"0")],
          ("--json", "--only", "empty-range"))


def selections():
    source = b"fn f(x:u64)->unit{let a=2;let b=err(1);for i in range(0){}}"
    selected = [("unused-parameter", b"x"), ("empty-range", b"0")]
    check(source, selected, ("--only", "empty-range", "--only", "unused-parameter", "--only", "empty-range"))
    check(source, selected, ("--json", "--strict", "--exclude", "unused-binding", "--exclude", "unused-result"))
    check(source, [("unused-result", b"b")], ("--exclude", "empty-range", "--exclude", "empty-range"))
    check(source, [], ("--exclude", "unused-result", "--exclude", "empty-range"))
    info = json.loads(subprocess.check_output([*COMMANDS[0], "--help"], timeout=10))
    # Excluding every catalogue entry also exercises strict-only high bits.
    exclude = [word for rule in info["rules"] for word in ("--exclude", rule["code"])]
    check(source, [], ("--strict", *exclude))


def context(work):
    a, b = work / "decl.oil", work / "body.oil"
    a.write_bytes(b"fn unused()->unit{}\nfn target()->unit needs{stdout}{print(2)}\nfn owner(x:u64)->unit{")
    b.write_bytes(b"// \xce\xb1\nlet x=2;if true{let x=3;};target();print(0)}")
    expected = [("shadowed-binding", b"x")] * 2 + [("missing-effect", b"target"), ("missing-effect", b"print")]
    plain = check(b"", expected, (a, b))
    detailed = check(b"", expected, ("--json", "--context", a, b))
    rows = detailed["diagnostics"]

    def span(file, word):
        data = (a, b)[file].read_bytes()
        pos = data.index(word)
        return {"file": file, "byte": pos, "endByte": pos + len(word),
                "combinedByte": detailed["files"][file]["start"] + pos,
                "line": data.count(b"\n", 0, pos) + 1, "column": pos - data.rfind(b"\n", 0, pos)}

    assert [row.pop("owner") for row in rows] == [span(0, b"owner")] * 4
    assert rows[0].pop("related") == span(0, b"x")
    assert rows[1].pop("related") == span(1, b"x")
    assert rows[2].pop("related") == span(0, b"target")
    assert detailed == plain  # Builtins have no declaration in the input.
    source = b"fn one(a:u64)->unit{}fn two()->unit needs{fs}{}"
    obj = check(source, [("unused-parameter", b"a"), ("unused-effect", b"fs")],
                ("--context", "--strict"))
    assert [x["owner"]["byte"] for x in obj["diagnostics"]] == [source.index(b"one"), source.index(b"two")]


def fixtures(work):
    check(b"", [])
    check(b'fn f()->unit{// for i in range(0) {}\nlet x="range(0)";for n in range(1){}}', [])
    check(b'fn f()->unit{ for row in range(00){} }', [("empty-range", b"00")])
    a, b = work / "q α.oil", work / 'test".oil'
    a.write_bytes(b"// header\nfn f()->unit{}")
    b.write_bytes(b'// \xff\nfn sum()->u64{fold i in range(0) with n=0{n}}')
    doc = check(b"", [("empty-range", b"0")], ("--", a, b))
    assert doc["files"][1]["start"] == a.stat().st_size + 1
    assert doc["diagnostics"][0]["file"] == 1


def comparisons():
    for op in (b"==", b"!=", b"<", b">", b">=", b"<="):
        source = b"fn f(value:u64)->bool{if value" + op + b"value{true}else{false}}"
        check(source, [("self-comparison", op)])
        check(source, [], ("--only", "empty-range"))
    check(b"fn f(a:bool)->bool{!a == a}", [])
    check(b"fn f(x:u64)->bool{x==x&3}", [])
    check(b"fn f(x:u64)->bool{x&3==x}", [])
    check(b"fn f(a:bool)->bool{a==a||a!=a}", [("self-comparison", b"=="), ("self-comparison", b"!=")])
    check(b'fn f()->unit needs{stdout}{print("x==x") // if b!=b\n}', [])


def masks():
    for mask, value in [(b"7", b"8"), (b"12", b"6"), (b"9223372036854775807", b"9223372036854775808")]:
        for expr in (b"x&" + mask, mask + b"&x", b"(x&" + mask + b")"):
            for op in (b"==", b"!="):
                for left, right in ((expr, value), (value, expr)):
                    check(b"fn f(x:u64)->bool{" + left + op + right + b"}", [("impossible-mask", op)])
    check(b"fn f(x:u64)->bool{(x|7)==1}", [("impossible-mask", b"==")])
    for expr in (b"(x&7)==6", b"x|7==15", b"1==x&7", b"(x&18446744073709551616)==4",
                 b"x&7==8+1", b"3+8==x&7", b"1==x&7|1", b"x&7==x&7"):
        check(b"fn f(x:u64)->bool{" + expr + b"}", [])


def bounds():
    maximum = b"18446744073709551615"
    for expr in (b"x<0", b"x>=00", b"0>x", b"0<=x", b"x>"+maximum, b"x<="+maximum,
                 maximum+b"<x", maximum+b">=x"):
        op = expr.strip(b"0123456789x")
        check(b"fn f(x:u64)->bool{" + expr + b"}", [("unsigned-bound", op)])
    for expr in (b"x<=0", b"x>0", b"0>=x", b"0<x", b"x>="+maximum, b"x<"+maximum,
                 maximum+b"<=x", maximum+b">x", b"x<18446744073709551616", b"x<0+1"):
        check(b"fn f(x:u64)->bool{" + expr + b"}", [])


def apply_fixes(source, doc):
    for diag in reversed(doc["diagnostics"]):
        fix = diag["fix"]
        source = source[:fix["byte"]] + fix["replacement"].encode() + source[fix["endByte"]:]
    return source


def edits():
    source = b"fn f(x:u64)->bool{x <= x && x<0 || x !=x}"
    doc = check(source, [("self-comparison", b"<="), ("unsigned-bound", b"<"), ("self-comparison", b"!=")])
    revised = apply_fixes(source, doc)
    assert revised == b"fn f(x:u64)->bool{true && false || false}"
    check(revised, [])
    subprocess.run([folder / "compiler"], input=revised + b"fn main()->unit{}", capture_output=True, check=True, timeout=10)
    with_note = check(b"fn f(x:u64)->bool{x// pending\n==x}", [("self-comparison", b"==")])
    assert "fix" not in with_note["diagnostics"][0]
    a, b = folder / "a.oil", folder / "b.oil"
    a.write_bytes(b"fn f(x:u64)->bool{x")
    b.write_bytes(b"==x}")
    split = check(b"", [("self-comparison", b"==")], (a, b))
    assert "fix" not in split["diagnostics"][0]


def exits():
    head = b"fn f(x:bool)->unit needs{native,stdout}{"
    check(head+b'process_exit(1); print("oops")}', [("after-exit", b"print")])
    check(head+b'print(0);process_exit(wrap_add(0,1)); // stop\nlet y=3;}', [("after-exit", b"let")])
    for body in (b'if x{process_exit(1)};print(4)', b'process_exit(1);',
                 b'while x{process_exit(2);};print(0)', b'print("process_exit(0);")'):
        check(head+body+b"}", [])
    check(b"fn process_exit(x:u64)->unit{}fn f()->unit needs{stdout}{process_exit(1);print(0)}", [])

    # A loop transfer kills the rest of the iteration, never the statement
    # following the loop. One exiting branch still permits fall-through.
    loop = b"fn f(x:bool)->unit needs{stdout}{while x{"
    for jump in (b"break;", b"continue;"):
        source = loop + jump + b"print(1)};print(2)}"
        row, = check(source, [("after-exit", b"print")])["diagnostics"]
        assert row["byte"] == source.index(b"print")
        check(loop + b"if x{" + jump + b"};print(1)};print(2)}", [])
    check(head + b"for i in range(3){if x{break;}else{continue;};print(i)};print(2)}",
          [("after-exit", b"print")])
    check(loop + b"if x{break}else{continue};print(1)};print(2)}", [("after-exit", b"print")])
    check(b"fn f(break:u64,continue:u64)->unit needs{stdout}{"
          b"while true{break;continue;print(1)}}", [], ("--strict",))
    check(b"fn break(x:u64)->unit{}fn continue(x:u64)->unit{}"
          b"fn main()->unit needs{stdout}{for i in range(2){break(i);continue(i);print(i)}}", [])


def paths():
    head = b"fn f(x:bool)->unit needs{native,stdout}{"
    nested = b"if x{process_exit(0)}else{process_exit(1);}"
    check(head + nested + b";print(0)}", [("after-exit", b"print")])
    check(head + b"if x{"+nested+b"}else{"+nested+b"};print(0)}", [("after-exit", b"print")])
    check(head + b"if x{"+nested+b"}else{};print(0)}", [])
    check(head + b"while x{"+nested+b"};print(0)}", [])
    match = b"match ok(1){ok(v){process_exit(v)}err(e){process_exit(e)}}"
    check(head + match + b";print(0)}", [("after-exit", b"print")])
    check(head + match.replace(b"process_exit(e)", b"print(e)") + b";print(0)}", [])


def bindings():
    strict = ("--strict",)
    check(b"fn f(x:u64)->unit{let x=2;}", [("shadowed-binding", b"x")])
    check(b"fn f(x:bool)->unit{if x{let q=1;}else{let q=2;}}", [])
    check(b"fn f(x:bool)->unit{let q=1;if x{let q=2;}}", [("shadowed-binding", b"q")])
    check(b"fn f()->unit{let q=1;}", [])
    check(b"fn f()->unit{let q=1;let _skip=3;}", [("unused-binding", b"q")], strict)
    check(b"fn f()->unit{let q:u64=1;let r=2;}", [("unused-binding", b"q"), ("unused-binding", b"r")], strict)
    check(b"fn f()->u64{let q=1;let r=q;r}", [], strict)
    check(b"fn f(b:bool)->u64{let n=if b{let n=1;n}else{2};n}", [], strict)
    check(b"fn f()->unit needs{native}{let q=put_cell(1,2);}", [], strict)


def outcomes():
    prefix = b"fn read()->result{ok(1)}fn main()->unit{"
    for expr in (b"ok(1)", b"err(2)", b"(read())", b"run(p,true)", b"file_read(a,0,1)",
                 b"local_accept(fd)", b"monotonic_ms()", b"packed_write(1,0)"):
        check(prefix+b"let r="+expr+b";}", [("unused-result", b"r")], ("--only", "unused-result"))
    check(prefix+b"let r:result=if true{ok(1)}else{err(1)};}", [("unused-result", b"r")])
    check(prefix+b"let r=read();let s=r;}", [("unused-result", b"s")])
    check(prefix+b"let r=read();match r{ok(n){}err(e){}}}", [])
    check(prefix+b"let ignored=read();let _r=read();let n=unknown();}", [])
    check(b"fn read()->u64{3}fn main()->unit{let r=read();}", [])


def must_use():
    mode = ("--must-use",)
    drop = "discarded-result"
    swallow = ("swallowed-error", b"err")
    head = b"fn main()->unit needs{native,stdout}{"
    write = b"slice_put(packed_slice(0,1),0,256)"
    receipt = b'print("saved")'
    # Both failure probes in docs/agent-review.md pass the type checker.
    source = head + b"let failed=" + write + b";" + receipt + b"}"
    compiler_check(source)
    check(source, [("unused-result", b"failed")])
    row, = check(source, [(drop, b"failed")], ("--json", "--context", *mode))["diagnostics"]
    assert row["owner"]["byte"] == source.index(b"main")
    for name in (b"_", b"_w", b"ignored", b"_discard_"):
        probe = source.replace(b"failed", name)
        check(probe, [], ("--strict",))
        check(probe, [(drop, name)], mode)
    check(source.replace(b"failed", b"_discard_best_effort"), [], mode)

    source = head + b"match " + write + b"{ok(n){}err(e){// empty\n}};" + receipt + b"}"
    compiler_check(source)
    check(source, [], ("--strict",))
    check(source, [swallow], mode)
    check(source, [], (*mode, "--exclude", "swallowed-error"))
    # Issue the receipt only on success. Exercise both outcomes on each CPU.
    for value, output in [(b"256", b"failed\n"), (b"255", b"saved\n")]:
        probe = folder / "save.oil"
        probe.write_bytes(head + b"match " + write.replace(b"256", value)
                          + b'{ok(n){print("saved")}err(e){print("failed")}}}')
        check(probe.read_bytes(), [], mode)
        for command in COMMANDS:
            cpu = Path(command[-1]).name
            exe = folder / f"save-{cpu}-{value.decode()}"
            subprocess.run([folder / "compiler", "build", probe, "-o", exe, "--target", f"linux-{cpu}"],
                           check=True, timeout=10)
            assert subprocess.check_output([*command[:-1], exe], timeout=10) == output

    src = (b'fn f(p:result,unused:u64)->unit needs{stderr}{let ignored=write_error("log");'
           b'let _copy=p;let named=err(1);match read(){err(e){}ok(n){}}}')
    expected = [(drop, b"ignored"), (drop, b"_copy"), (drop, b"named"), swallow]
    check(src, expected, mode)
    for args in [("--strict", *mode), (*mode, "--strict")]:
        check(src, [("unused-parameter", b"unused"), *expected], args)
    check(src, expected[:-1], ("--only", drop))
    check(src, [swallow], ("--only", "swallowed-error"))
    check(src, [("unused-result", b"named"), swallow], (*mode, "--exclude", drop))

    # Known result types survive aliases, typed locals and control expressions.
    src = (b"fn f(input:result<bool,u64>,_r:result)->unit{let a=input;let _b=(a);"
           b"let _c:result<bool,u64>=external();let _d=unknown();"
           b"let _e=if true{let _=try err(1);ok(2)}else{later()};"
           b"let _f=run(p,true);let _g=fold i in range(2) with acc=later(){acc};"
           b"let _h=match later(){err(e){err(e)}ok(n){ok(n)}};}"
           b"fn later()->result{err(1)}")
    check(src, [(drop, name) for name in (b"_r", b"_b", b"_c", b"_e", b"_f", b"_g", b"_h")], mode)
    # Partial sources can contain a bare non-unit statement. Its inner
    # calls, block tails and the final return are not additional discards.
    check(b"fn f(r:result)->result{(r);(read());if true{ok(0)}else{err(1)};read()}"
          b"fn read()->result{ok(1)}", [(drop, b"r"), (drop, b"read"), (drop, b"if")], mode)
    check(b"fn f(r:result)->result{fold i in range(2)with acc=r{ok(i)}}", [(drop, b"acc")], mode)
    check(Path("tests/try/bindings.oil").read_bytes(), [], mode)
    check(b"fn f(r:result)->result{let a=r;let _v=try (a);ok(1)}", [], mode)
    check(b"fn f(r:result)->result{let a=if true{let _v=try r;ok(1)}else{err(1)};a}", [], mode)
    check(b"fn f(r:result)->unit{consume(if true{r}else{err(1)})}", [], mode)


def error_arms():
    mode = ("--must-use",)
    swallow = ("swallowed-error", b"err")
    for ty, left, right in [
            (b"unit", b"", b""), (b"unit", b"", b"let ignored=(e);"),
            (b"bool", b"(true)", b"true"), (b"result", b"ok(n)", b"(ok((0)))")]:
        ok, err = b"ok(n){" + left + b"}", b"err(e){" + right + b"}"
        for arms in [ok + err, err + ok]:
            source = b"fn f(r:result)->" + ty + b"{match r{" + arms + b"}}"
            compiler_check(source + b"fn main()->unit{}")
            check(source, [swallow], mode)

    # Only the offending inner arm should be reported, even when its
    # enclosing match is itself a call argument.
    src = (b"fn f(r:result,s:result)->unit{consume(match r{err(e){err(e)}"
           b"ok(v){match s{err(code){ok(0)}ok(n){ok(n)}}}})}")
    row, = check(src, [swallow], mode)["diagnostics"]
    assert row["byte"] == src.index(b"err(code)")
    for arms in [b"ok(n){n}err(e){0}", b"ok(n){true}err(e){false}",
                 b"ok(n){ok(n)}err(e){err(7)}", b"ok(n){err(n)}err(e){ok(e)}",
                 b"ok(n){ok(n)}err(e){ok(fallback)}", b"ok(n){}err(e){log(e)}",
                 b"err(e){process_exit(1);ok(0)}ok(n){ok(n)}", b"err(e){}ok(n){process_exit(n)}",
                 b"err(e){break;}ok(n){}", b"ok(n){continue}err(e){}", b"err(e){}"]:
        check(b"fn f(r:result)->unit needs{native}{match r{" + arms + b"}}", [],
              ("--only", "swallowed-error"))

    # A dead read does not consume r. Suppress secondary findings in
    # unreachable statements, then restore reachability outside the loop.
    src = (b"fn f(r:result)->unit{while true{if true{break}else{continue};"
           b"match r{ok(n){}err(e){}};let _dead=err(0);};let _live=err(1);}")
    check(src, [("after-exit", b"match")], ("--strict",))
    check(src, [("discarded-result", b"r"), ("after-exit", b"match"),
                ("discarded-result", b"_live")], mode)


def headers():
    check(b"fn f(x:u64)->unit{for x in range(1){}}", [("shadowed-binding", b"x")])
    check(b"fn f()->unit{for x in range(1){let x=0;}}", [("shadowed-binding", b"x")])
    check(b"fn f()->u64{fold i in range(2)with s=0{let i=s;s}}", [("shadowed-binding", b"i")])
    check(b"fn f(x:u64)->u64{fold i in range(2)with x=wrap_add(x,1){x}}", [("shadowed-binding", b"x")])
    check(b"fn f()->unit{for i in range(2){};let i=3;}", [])
    check(b"fn f()->u64{match ok(2){ok(k){k}err(k){k}}}", [])
    check(b"fn f(q:u64)->u64{match ok(q){ok(q){q}err(e){e}}}", [("shadowed-binding", b"q")])
    check(b"fn f()->unit{match ok(2){ok(n){}err(e){let e=1;}}}", [("shadowed-binding", b"e")])
    check(b"fn f()->u64{let n=2;fold i in range(n)with s=(if true{1}else{2}){s}}", [], ("--strict",))
    for initial in (b"if true{let i=1;i}else{2}", b"match some(1){some(s){s}none{2}}",
                    b"fold i in range(2)with s=0{wrap_add(s,i)}"):
        header = b"fn f()->u64{fold i in range(2)with s=" + initial
        check(header + b"{wrap_add(s,i)}}", [], ("--strict",))
        check(header + b"{let i=s;i}}", [("shadowed-binding", b"i")])


def collection_loops():
    strict = ("--context", "--strict", "--must-use", "--require-labels")
    example = Path("tests/native-iteration/visits.oil")
    compiler_check(example.read_bytes(), args=("--checked",))
    check(b"", [], (*strict, example))
    for source in (b"data", b"(data)", b"slice(data)", b"subslice(data,0,1)",
                   b"if true{data}else{packed_slice(0,1)}"):
        src = b"fn main()->unit{let data=packed_slice(0,1);for i,b in " + source + b"{print(b)}}"
        compiler_check(src, "missing effect", ("--checked",))
        rows = check(src, [("missing-effect", b"for"), ("missing-effect", b"print")], strict)["diagnostics"]
        assert [r["missing"] for r in rows] == [["native"], ["stdout"]]
    # Names in a control expression belong to the source. The loop
    # bindings start at the next brace and end when that body closes.
    prefix = b"fn f()->unit{for i,x in if true{let i=1;[i]}else{[0]}"
    check(prefix + b"{let _sum=wrap_add(i,x);};let _v=0;for i,x in [1]{} }", [], strict)
    for name in (b"i", b"x"):
        row, = check(prefix + b"{let " + name + b"=1;}}", [("shadowed-binding", name)],
                     ("--context",))["diagnostics"]
        assert row["related"]["byte"] == prefix.index(name, prefix.index(b"for "))
    check(b"fn f()->unit{for i,i in [1]{}}", [("shadowed-binding", b"i")])
    check(b"fn f()->unit{for x in [none,some(0)]{continue}}", [("discarded-option", b"x")], strict)
    check(b"fn f()->unit{for i,x in [some(1),none]{let y:option<bool>=x;}}",
          [("option-payload", b"y")])
    check(b"fn f()->unit{for x in [1]{let r=ok(x);continue}}", [("discarded-result", b"r")], strict)


def private():
    strict = ("--strict",)
    check(b"fn f(x:u64)->u64{1}", [("unused-parameter", b"x")], strict)
    check(b"export fn f(x:u64)->u64{1}", [], strict)
    check(b"fn f(x:u64)->u64{return_value(x)}", [], strict)
    check(b"fn f(x:u64)->u64{let y=2;x}", [("unused-binding", b"y")], strict)
    check(b"fn hidden()->u64{1}fn main()->unit{}", [("unused-function", b"hidden")], strict)
    check(b"fn hidden()->u64{1}", [], strict)
    # Test functions are called by oproject's generated runner. A library
    # with tests still has external callers and is not an executable bundle.
    check(b"fn hidden()->u64{1}fn test_ok()->bool{true}fn mainly()->unit{}", [], strict)
    check(b"fn helper()->bool{true}fn test_ok()->bool{helper()}fn test_()->bool{false}"
          b"fn test()->bool{true}fn Test_case()->bool{true}fn test_arg(x:bool)->bool{x}"
          b"fn test_result()->u64{1}fn test_io()->bool needs{stdout}{print(1);true}"
          b"fn mainly()->unit{}fn main()->unit{}",
          [("unused-function", name) for name in
           (b"test", b"Test_case", b"test_arg", b"test_result", b"test_io", b"mainly")], strict)
    check(b"", [], ("--only", "unused-function", "examples/project/vendor/stock/order.oil",
                   "examples/project/src/receipt.oil", "examples/project/src/main.oil"))
    check(b"fn h(x:u64,s:bool)->result{ok(x)}fn main()->unit{let p=defer(h,1);}", [], strict)
    check(b"fn h(x:u64,s:bool)->result{ok(x)}fn main()->unit{let p=defer(h,1);let _r=h(3,true);}", [], strict)
    check(b"fn step(s:u64,action:u64,actor:u64,t:u64)->u64{s} model M{step step;}", [], strict)
    check(b"fn h(_arg:u64)->u64{0}", [], strict)


def file_local_functions():
    a, b, entry = (folder / f"local-{name}.oil" for name in ("a", "b", "entry"))
    a.write_bytes(b"private fn pick()->result needs{stdout}{print(0);ok(1)}\n"
                  b"fn left()->unit{let got=(pick());}")
    b.write_bytes(b"fn right()->unit{pick();}\n"
                  b"private fn pick()->option<bool> needs{native}{some(cell(0)==0)}")
    # An unlinked call in a third file supplies neither a return type nor
    # an effect. It also prevents an unused-effect guess about main.
    entry.write_bytes(b"fn main()->unit needs{fs}{left();right();let lost=pick();}")
    drop = {a: ("discarded-result", b"got"), b: ("discarded-option", b"pick")}
    missing = ("missing-effect", b"pick")
    for first, last in ((a, b), (b, a)):
        rows = check(b"", [drop[first], missing, drop[last], missing],
                     ("--context", "--strict", "--must-use", first, entry, last))["diagnostics"]
        for index, path in ((0, first), (2, last)):
            discarded, effect = rows[index:index + 2]
            data = path.read_bytes()
            assert effect["missing"] == (["stdout"] if path == a else ["native"])
            assert discarded["related"] == effect["related"]
            for row in (discarded, effect):
                assert row["file"] == row["owner"]["file"] == row["related"]["file"] == index
                assert row["owner"]["byte"] == data.index(b"left" if path == a else b"right")
                assert row["related"]["byte"] == data.index(b"fn pick") + 3

    # Visibility follows the call token even inside a single split body.
    # The same binding may have independent shadow and result locations.
    a.write_bytes(b"private fn pick(x:u64)->result{ok(x)} fn shared(x:u64)->unit{let x=pick(x);")
    b.write_bytes(b"let second=pick(1);} private fn pick(n:u64)->u64{n}")
    rows = check(b"", [("shadowed-binding", b"x"), ("unused-result", b"x")],
                 ("--context", a, b))["diagnostics"]
    assert [r["related"]["byte"] for r in rows] == [a.read_bytes().rindex(b"x:"), a.read_bytes().index(b"pick")]

    # Only the shared test is an entry point. A file-local helper can be
    # diagnosed even in a library, while its shared API may have other callers.
    a.write_bytes(b"private fn test_local()->bool{true} fn api()->bool{test_local()} fn test_ok()->bool{true}")
    b.write_bytes(b"private fn test_local()->bool{false} private fn _spare()->unit{}")
    entry.write_bytes(b"fn main()->unit{let _v=api();let _unknown=test_local();}")
    for paths in ((a, b), (entry, b, a)):
        row, = check(b"", [("unused-function", b"test_local")], ("--context", "--strict", *paths))["diagnostics"]
        assert row["file"] == row["owner"]["file"] == paths.index(b)

    # apply's declaration is missing in this fragment. A bare argument
    # may use a helper in the same file, unless it reads a local instead.
    check(b"", [], ("--only", "unused-function", "tests/private-functions/right.oil"))
    a.write_bytes(b"private fn pick()->bool{true} fn first()->unit{external(0,pick)}")
    b.write_bytes(b"fn second(pick:u64)->unit{external(0,pick)} private fn pick()->bool{false}")
    row, = check(b"", [("unused-function", b"pick")], ("--strict", a, b))["diagnostics"]
    assert row["file"] == 1

    a.write_bytes(b"private fn valid(x:u64)->bool{true}")
    b.write_bytes(b"private fn valid(x:u64)->bool{false} model M{invariant valid;}")
    rows = check(b"", [("unused-function", b"valid"), ("unused-parameter", b"x")],
                 ("--strict", a, b))["diagnostics"]
    assert all(row["file"] == 0 for row in rows)

    a.write_bytes(b"private fn step(n:u64,s:bool)->result needs{stdout}{print(n);ok(n)}"
                  b"fn left()->result{run(defer(step,0),true)}")
    b.write_bytes(b"fn right()->result{run(defer(step,1),true)}"
                  b"private fn step(n:u64,s:bytes)->result needs{native}{ok(cell(n))}")
    rows = check(b"", [("missing-effect", b"run")] * 2 + [("service-mismatch", b"run")],
                 ("--strict", a, b))["diagnostics"]
    assert [r["missing"] for r in rows[:2]] == [["stdout"], ["native"]]
    assert (rows[2]["file"], rows[2]["expected"], rows[2]["actual"]) == (1, "bytes", "bool")
    a.write_bytes(b"private fn loop()->unit{loop()}")
    b.write_bytes(b"private fn loop()->unit{} fn main()->unit{loop()}")
    row, = check(b"", [("recursive-call", b"loop")], ("--context", "--strict", a, b))["diagnostics"]
    assert row["file"] == row["related"]["file"] == 0


def callback_shadowing():
    apply = b"fn apply(f:fn(u64)->u64,x:u64)->u64{f(x)}"
    target = b"private fn pick(x:u64)->u64{x}"
    for body in (b"fn main()->unit{let pick=42;let _n=apply(pick,0);}",
                 b"fn relay(pick:u64)->u64{apply(pick,0)}fn main()->unit{}"):
        src = apply + target + body
        compiler_check(src, "callback type mismatch")
        row, = check(src, [("callback-mismatch", b"pick")], ("--context",))["diagnostics"]
        assert row["related"]["byte"] == len(apply + target) + body.index(b"pick")

    a, b = folder / "callback-a.oil", folder / "callback-b.oil"
    a.write_bytes(apply + b"private fn pick(x:u64)->result needs{stdout}{print(x);ok(x)}"
                  b"fn relay(pick:fn(u64)->u64)->u64{apply(pick,pick(1))}")
    b.write_bytes(target + b"fn main()->unit{let _n=relay(pick);}")
    row, = check(b"", [("unused-function", b"pick")], ("--strict", a, b))["diagnostics"]
    assert row["file"] == 0

    # A callback parameter can be invoked or forwarded, never deferred.
    src = (b"private fn h(n:u64,s:u64)->result{ok(n)}fn relay(h:fn(u64)->u64)->unit{"
           b"let _a=defer(h,1);let _b=and_then(_a,h);let _c=recover(_b,h);}fn main()->unit{}")
    compiler_check(src, "callback cannot be a deferred handler")
    rows = check(src, [("invalid-handler", b"h")] * 3, ("--context",))["diagnostics"]
    assert all(row["related"]["byte"] == src.index(b"h:fn") for row in rows)


def capabilities():
    only = ("--only", "unused-effect")
    check(b"fn f()->unit needs{native,stdout}{print(1)}", [("unused-effect", b"native")], only)
    check(b"fn f()->unit needs{stdout}{print(1)}fn g()->unit needs{stdout,fs}{f()}",
          [("unused-effect", b"fs")], only)
    check(b"fn f()->unit needs{env,stdin,fs}{let v=env(key);}",
          [("unused-effect", b"stdin"), ("unused-effect", b"fs")], only)
    check(b"fn f()->unit needs{stdout}{external()}", [], only)
    check(b"fn f()->unit needs{stdout,custom}{}", [], only)
    check(b"fn h(n:u64,s:bool)->result needs{stdout}{print(n);ok(1)}"
          b"fn f()->unit needs{stdout}{let p=defer(h,2);let _r=run(p,true);}", [], only)
    check(b"fn f()->unit needs{native,stdout}{print(cell(0))}", [], only)
    check(b"fn f()->unit needs{native,stdout,stdin}{let _r=packed_read(0,1);let _w=packed_write(0,1);}", [], only)


def deficits():
    result = check(b"fn foo()->unit{let r=file_read(x,0,5);print(1)}", [
        ("unused-result", b"r"), ("missing-effect", b"file_read"), ("missing-effect", b"print")])
    assert result["diagnostics"][1]["missing"] == ["native", "fs"]
    assert result["diagnostics"][2]["missing"] == ["stdout"]
    result = check(b"fn f()->unit needs{native}{let _r=packed_read(0,0);}", [("missing-effect", b"packed_read")])
    assert result["diagnostics"][0]["missing"] == ["stdin"]
    all_caps = list(synchronize()[0].values())
    source = "fn h()->unit needs{" + ",".join(all_caps) + "}{} fn f()->unit{h()}"
    result = check(source.encode(), [("missing-effect", b"h")])
    assert result["diagnostics"][0]["missing"] == all_caps
    check(b"fn h(n:u64,s:bool)->result needs{stdout}{print(n);ok(1)}"
          b"fn f()->unit{let p=defer(h,2);}", [])


def compiler_check(source, error=None, args=()):
    probe = folder / "lint-probe.oil"
    probe.write_bytes(source)
    for compiler in COMPILERS:
        result = subprocess.run([*compiler, "check", "--json", *args, probe],
                                capture_output=True, timeout=10)
        report = json.loads(result.stdout)
        assert report["ok"] == (error is None) and (result.returncode == 0) == report["ok"], report
        if error:
            assert report["diagnostics"][0]["message"] == error, report


def models():
    hooks = (b"private fn move(s:u64,a:u64,i:u64,t:u64)->u64{s}\n"
             b"private fn view(s:u64)->u8{0}\nprivate fn valid(s:u64)->bool{true}\n")
    model = (b"model Demo{revision 0002; initial 0; actions 1; actors 100;\n"
             b"step move; reference move; observe view; invariant valid;}")
    source = hooks + model
    for revision in (b"", b"revision 1;", b"revision 0002;", b"revision 18446744073709551615;"):
        src = source.replace(b"revision 0002;", revision)
        compiler_check(src)
        check(src, [], ("--strict",))
    # The field name is still an ordinary identifier in a hook slot.
    src = source.replace(b"move", b"revision").replace(b"observe view;", b"")
    compiler_check(src)
    check(src, [("unused-function", b"view"), ("unused-parameter", b"s")], ("--strict",))

    for field, value, error, code in [
        (b"revision 0002", b"00", "expected positive model revision", "constant-range"),
        (b"revision 0002", b"18446744073709551616", "integer overflow", "constant-arithmetic"),
        (b"initial 0", b"18446744073709551616", "integer overflow", "constant-arithmetic"),
        (b"actions 1", b"0", "expected count in 1..100", "constant-range"),
        (b"actors 100", b"101", "expected count in 1..100", "constant-range"),
    ]:
        src = source.replace(field, field.split()[0] + b" " + value)
        compiler_check(src, error)
        row, = check(src, [(code, value)], ("--context",))["diagnostics"]
        assert row["owner"]["byte"] == src.index(b"Demo")

    for old, new, name, error in [
        (b"step move", b"step view", b"view", "wrong model callback signature"),
        (b"invariant valid", b"invariant view", b"view", "wrong model callback signature"),
        (b"view(s:u64)", b"view(s:u8)", b"view", "model callback requires unrestricted parameters"),
        (b"->u8{0}", b"->u64 needs{native}{cell(s)}", b"view", "model callback must be pure"),
        (b"observe view", b"observe cell", b"cell", "model callback must be pure"),
    ]:
        src = source.replace(old, new)
        compiler_check(src, error)
        row, = check(src, [("callback-mismatch", name)], ("--context",))["diagnostics"]
        assert row["owner"]["byte"] == src.index(b"Demo")
        if name == b"cell":
            assert "related" not in row
        else:
            assert row["related"]["byte"] == src.index(b"fn " + name) + 3

    # Both transition sites bind to the local move. Its namesake in
    # another file has a different signature and no incoming references.
    foreign, entry = folder / "foreign.oil", folder / "model.oil"
    foreign.write_bytes(b"private fn move(x:u64)->bool{false}")
    entry.write_bytes(source)
    compiler_check(source, args=(foreign,))
    rows = check(b"", [("unused-function", b"move"), ("unused-parameter", b"x")],
                 ("--context", "--strict", foreign, entry))["diagnostics"]
    assert all(row["file"] == row["owner"]["file"] == 0 for row in rows)


def plan_effects():
    handlers = (b"fn a(n:u64,s:bool)->result needs{stdout}{print(n);ok(0)}"
                b"fn b(n:u64,s:bool)->result needs{native}{ok(cell(n)&1)}"
                b"fn c(n:u64,s:bool)->result needs{stderr}{write_error(\"err\")}")
    for start, expr in [
            (b"", b"recover(and_then(defer(a,1),b),c)"),
            (b"let p=(defer(a,1));let q=(p);let r=and_then(q,b);", b"(recover((r),c))")]:
        for needs, missing in [(b"", ["native", "stdout", "stderr"]), (b" needs{native,stderr}", ["stdout"]),
                               (b" needs{native,stdout,stderr}", [])]:
            src = handlers + b"fn main()->unit" + needs + b"{" + start + b"let _r=run(" + expr + b",false);}"
            compiler_check(src, "missing effect for run" if missing else None)
            doc = check(src, [("missing-effect", b"run")] if missing else [], ("--context", "--strict"))
            if missing:
                row = doc["diagnostics"][0]
                assert row["missing"] == missing and "related" not in row
    unused = handlers + b"fn main()->unit needs{stdout,native}{let _p=defer(a,cell(1));}"
    compiler_check(unused)
    check(unused, [("unused-effect", b"stdout")], ("--only", "unused-effect"))
    src = handlers + b"fn main()->unit{let p=defer(a,cell(1));let _r=run(p,true);let _s=run(p,false);}"
    doc = check(src, [("missing-effect", name) for name in (b"cell", b"run", b"run")])
    assert [r["missing"] for r in doc["diagnostics"]] == [["native"], ["stdout"], ["stdout"]]
    # Scope exit restores the original plan. An unresolved plan suppresses guesses.
    src = handlers + (b"fn main()->unit{let p=defer(a,1);if true{let p=defer(b,1);"
                      b"let _q=run(p,true);};let _r=run(p,true);}")
    doc = check(src, [("missing-effect", b"run")] * 2, ("--only", "missing-effect"))
    assert [r["missing"] for r in doc["diagnostics"]] == [["native"], ["stdout"]]
    for expr in (b"external", b"defer(unknown,0)", b"and_then(defer(a,0),unknown)",
                 b"if true{p}else{p}"):
        check(handlers + b"fn main()->unit needs{native}{let _r=run(" + expr + b",true);}", [],
              ("--only", "missing-effect", "--only", "unused-effect"))


def services():
    for args, result in [(b"", b"result{ok(1)}"), (b"x:u64", b"result{ok(1)}"),
                         (b"x:bytes,s:bool", b"result{ok(1)}"), (b"x:u64,s:slice", b"result{ok(1)}"),
                         (b"x:u64,s:u64", b"u64{1}"), (b"x:u64,s:u64,z:result", b"result{ok(1)}"),
                         (b"x:u64,s:u64,z:u64,y:bool", b"result{ok(1)}")]:
        source = b"fn bad(" + args + b")->" + result + b"fn main()->unit{let _p=defer(bad,1);}"
        compiler_check(source, "handler must accept u64 and one or two services and return result")
        row = check(source, [("invalid-handler", b"bad")], ("--context",))["diagnostics"][0]
        assert row["related"]["byte"] == source.index(b"bad") and row["byte"] == source.rindex(b"bad")

    values = {"bool": "true", "u64": "12", "bytes": '"ok"'}
    for expected in values:
        for actual, literal in values.items():
            handlers = (f"fn base(x:u64,s:{expected})->result{{ok(0)}}"
                        f"fn next(x:u64,s:{actual})->result{{ok(1)}}")
            for op in ("and_then", "recover"):
                source = (handlers + "fn main()->unit{let p=defer(base,0);"
                          f"let _r=run({op}((p),next),{values[expected]});}}").encode()
                mismatch = expected != actual
                compiler_check(source, "mismatched service" if mismatch else None)
                diagnostics = check(source, [("service-mismatch", b"next")] if mismatch else [],
                                    ("--context",))["diagnostics"]
                if mismatch:
                    row, = diagnostics
                    assert row["expected"] == expected and row["actual"] == actual
                    assert row["related"]["byte"] == source.index(b"next")
            source = (handlers + "fn main()->unit{let p=defer(base,0);let q=(p);"
                      f"let value={literal};let _r=run(q,(value));}}").encode()
            compiler_check(source, "wrong service type" if mismatch else None)
            diagnostics = check(source, [("service-mismatch", b"run")] if mismatch else [])["diagnostics"]
            if mismatch:
                row, = diagnostics
                assert row["expected"] == expected and row["actual"] == actual
    head = b"fn h(x:u64,s:bool)->result{ok(1)}fn service()->u64{1}fn f(t:u64)->unit{"
    for arg in [b"t", b"service()", b"24", b'("hi")']:
        check(head + b"let _v=run(defer(h,1)," + arg + b");}", [("service-mismatch", b"run")])
    for arg in [b"unknown()", b"(1 == 2)", b"true"]:
        check(head + b"let _v=run(defer(h,1)," + arg + b");}", [])
    check(head + b"let _r=run(and_then(defer(external,0),h),3);}", [])


def paired_services():
    values = {"u64": "2", "bool": "false", "bytes": '"test"'}
    for first in values:
        for second in values:
            head = (f"fn h(x:u64,a:{first},b:{second})->result{{ok(x&1)}}"
                    "fn main()->unit{let p=(defer(h,0));let q=p;let _r=run(q,")
            for slot in (0, 1, 2):
                types = [first, second]
                if slot:
                    wanted = types[slot - 1]
                    other = next(t for t in values if t != wanted)
                    types[slot - 1] = other
                source = (head + ",".join(values[t] for t in types) + ");}").encode()
                compiler_check(source, "wrong service type" if slot else None)
                doc = check(source, [("service-mismatch", b"run")] if slot else [], ("--strict",))
                if slot:
                    row, = doc["diagnostics"]
                    assert (row["service"], row["expected"], row["actual"]) == (slot, wanted, other)

    head = b"fn h(x:u64,a:bytes,b:bool)->result{ok(x&1)}"
    main = b"fn main()->unit{let p=defer(h,0);let _r=run(p"
    for args, count, diagnostic in [(b"", 0, "missing service"), (b",,true", 1, "missing service"),
                                    (b',"a"', 1, "missing second service"),
                                    (b',"a",', 1, "missing second service"),
                                    (b',"a",true,2', 3, "too many services")]:
        source = head + main + args + b");}"
        compiler_check(source, diagnostic)
        row, = check(source, [("service-count", b"run")])["diagnostics"]
        assert (row["expected"], row["actual"]) == (2, count)
    for op in (b"and_then", b"recover"):
        for extra, rule, want, got in [(b"", "service-count", 2, 1),
                                       (b",b:u64", "service-mismatch", "bool", "u64")]:
            source = head + b"fn next(x:u64,a:bytes" + extra + b")->result{ok(1)}"
            source += b"fn main()->unit{let p=defer(h,0);let _q=" + op + b"((p),next);}"
            compiler_check(source, "mismatched service")
            row, = check(source, [(rule, b"next")], ("--context",))["diagnostics"]
            assert (row["expected"], row["actual"]) == (want, got)
            assert row["related"]["byte"] == source.index(b"next")
            if extra:
                assert row["service"] == 2

    # An unknown first argument does not hide a known second type.
    check(head + main + b",external(1,2),false);}", [])
    check(head + main + b",external(1,2),1);}", [("service-mismatch", b"run")])
    check(head + main + b',"a",other());}', [])
    check(head + main + b",3,other());}", [("service-mismatch", b"run")])
    check(head + main + b',"a",false);}', [])
    source = head + b'fn main()->unit{let a:bool=true;let b=(a);let _r=run(defer(h,0),"ok",(b));}'
    compiler_check(source)
    check(source, [], ("--strict",))
    source = (b"fn a(n:u64,s:bytes,b:bool)->result needs{stdout}{print(s);ok(n&1)}"
              b"fn b(n:u64,s:bytes,b:bool)->result needs{native}{ok(cell(n)&1)}"
              b'fn main()->unit{let p=defer(a,0);let _r=run(recover(p,b),"m",true);}')
    compiler_check(source, "missing effect for run")
    row, = check(source, [("missing-effect", b"run")])["diagnostics"]
    assert row["missing"] == ["native", "stdout"]


def propagation():
    strict = ("--strict",)
    main = b"fn main()->unit{}"
    for operand in (b"r", b"(r)", b"if true{r}else{err(2)}", b"read()"):
        source = b"fn read()->result{ok(1)}fn f(r:result)->result{let x=try " + operand + b";ok(x)}"
        compiler_check(source + main)
        check(source, [])
    check(b"fn f(r:result)->result{let x=try(r);ok(0)}", [("unused-binding", b"x")], strict)
    check(b"fn f()->result needs{stderr}{let _x=try(write_error(\"a\"));ok(0)}", [], strict)
    check(b"fn f()->result needs{stdout}{let x=try(ok(1));ok(x)}", [("unused-effect", b"stdout")], strict)
    check(b"fn f()->result{let x=try external();ok(x)}", [])
    check(b"fn f()->result{let x=try monotonic_ns();ok(x)}", [("missing-effect", b"monotonic_ns")])
    check(b"fn f(fd:u64)->result needs{local}{let _x=try (local_close(fd));local_wait(fd,0)}",
          [("stale-handle", b"fd")], strict)
    check(b"fn h(n:u64,s:bool)->result{ok(n&1)}fn f(r:result)->result{let x=try r;run(defer(h,1),x)}",
          [("service-mismatch", b"run")])
    check(b"fn f(r:result)->unit{let y=if true{let x=try r;ok(x)}else{r};}",
          [("unused-result", b"y")])
    check(b"fn try(r:result)->result{let x=try(r);ok(x)}", [], strict)
    check(b"fn f(try:result)->result{let x=try ok(1);ok(x)}", [("unused-parameter", b"try")], strict)
    # The failure belongs to the arm. A later block at the same depth
    # can yield a plain integer, even in a non-result function.
    source = (b"fn f(r:result)->u64{let y=if true{let x=try r;ok(x)}else{r};"
              b"match y{ok(z){z}err(e){e}}}")
    compiler_check(source + main)
    check(source, [], strict)
    for body, code, message in [
            (b"let x=try 1;ok(x)", "invalid-try", "try expects result"),
            (b"let x=try true;ok(1)", "invalid-try", "try expects result"),
            (b"let x=try ok(1);let y=try x;ok(y)", "invalid-try", "try expects result"),
            (b"let x:u64=try ok(1);ok(x)", "invalid-try", "try binding cannot have a type annotation"),
            (b"let x=try ok(1);x", "try-block", "block containing try must return result"),
            (b"if true{let x=try ok(1);};ok(1)", "try-block", "block containing try must return result")]:
        source = b"fn f()->result{" + body + b"}"
        compiler_check(source + main, message)
        check(source, [(code, b"try" if code == "invalid-try" else b"}")])


def forward_calls():
    caller = b"fn main()->unit{let x=later();}"
    callee = b"fn later()->result needs{stdout}{print(0);ok(1)}"
    a, b = folder / "caller.oil", folder / "later.oil"
    a.write_bytes(caller)
    b.write_bytes(callee)
    doc = check(b"", [("unused-result", b"x"), ("missing-effect", b"later")], ("--context", "--strict", a, b))
    row = doc["diagnostics"][1]
    assert row["owner"]["file"] == 0 and row["related"]["file"] == 1 and row["missing"] == ["stdout"]
    source = caller.replace(b"unit", b"unit needs{stdout}").replace(b"x=", b"_x=") + callee
    compiler_check(source)
    check(source, [], ("--strict",))
    check(b"fn a()->unit{b();c()}fn b()->unit{c()}fn c()->unit{}", [])
    # The two contextual keywords remain callable outside their special uses.
    source = (b"fn main()->unit needs{stdout}{let r=fold i in range(1)with s=try(range()){s};}"
              b"fn range()->u64{1}fn try(n:u64)->result{ok(n&1)}")
    compiler_check(source)
    check(source, [("unused-effect", b"stdout"), ("unused-result", b"r")], ("--strict",))
    source = b"fn main()->unit{let _r=run(defer(h,1),true);}fn h(n:u64,s:bool)->result{ok(n&1)}"
    compiler_check(source)
    check(source, [], ("--strict",))
    for source in [b"fn a()->unit{a()}", b"fn a()->unit{b()}fn b()->unit{c()}fn c()->unit{a()}",
                   b"fn a(n:u64,s:bool)->result{let p=defer(a,n);ok(n&1)}"]:
        compiler_check(source + b"fn main()->unit{}", "recursive call cycle")
        row, = check(source, [("recursive-call", b"a")], ("--context",))["diagnostics"]
        assert row["related"]["byte"] == source.index(b"a") and row["byte"] == source.rindex(b"a")


def ranged_parameters():
    for args in (b"n:u64[0..=10],s:bool", b"n:u64,s:u64[1..=255]", b"n:u64,s:bool,t:u64[0..=3]"):
        source = b"fn h(" + args + b")->result{ok(0)}fn main()->unit{let _p=defer(h,0);}"
        compiler_check(source, "handler requires unrestricted parameters")
        check(source, [("invalid-handler", b"h")])
    source = (b"fn h(n:u64[0..=18446744073709551615],s:bool)->result{ok(0)}"
              b"fn main()->unit{let _p=defer(h,0);}")
    compiler_check(source)
    check(source, [], ("--strict",))
    check(b"fn f(x:u64[0..=4],r:result)->unit{let y=r;}", [("unused-parameter", b"x"),
          ("unused-result", b"y")], ("--strict",))
    check(b"fn f()->unit{let n:u64[1..=2]=1;}", [("unused-binding", b"n")], ("--strict",))


def narrow_unsigned():
    # Values have the same scalar type through parameters, refined locals,
    # projections, aliases, function returns and generic specialization.
    source = (b"record Packet(kind:u8,count:u16[1..=127],length:u32);"
              b"enum Tag{Number(u64),Flag(bool)}"
              b"fn id<T>(x:T)->T{x}"
              b"fn read(p:Packet)->u8{p.kind}"
              b"fn h(n:u64,s:u64)->result{ok(n)}"
              b"fn test(p:Packet,n:u32[1..=127])->result{"
              b"let k:u8=read(p);let count:u16[1..=127]=p.count;let alias=n;"
              b"let _a=Tag.Number(k);let _b=Tag.Number(count);let _c=Tag.Number(p.length);"
              b"let _d=Tag.Number(alias);run(defer(h,0),id(read(p)))}")
    main = b"fn main()->unit{}"
    compiler_check(source + main)
    check(source, [], ("--strict",))
    compiler_check(source.replace(b"Tag.Number", b"Tag.Flag") + main, "variant payload type mismatch")
    compiler_check(source.replace(b"s:u64", b"s:bool") + main, "wrong service type")
    bad = source.replace(b"Tag.Number", b"Tag.Flag").replace(b"s:u64", b"s:bool")
    rows = check(bad, [("variant-payload", b"Flag")] * 4 + [("service-mismatch", b"run")],
                 ("--context", "--strict"))["diagnostics"]
    assert all((row["expected"], row["actual"]) == ("bool", "u64") for row in rows)

    # A width constrains a handler parameter even without brackets. The
    # first input and either service must accept the entire scalar range.
    for args in (b"n:u8,s:bool", b"n:u64,s:u16", b"n:u64,s:bool,t:u32", b"n:u64,s:u8[1..=127]"):
        src = b"fn h(" + args + b")->result{ok(0)}fn main()->unit{let _p=defer(h,0);}"
        compiler_check(src, "handler requires unrestricted parameters")
        check(src, [("invalid-handler", b"h")])
    for result in (b"result<u8,u64>", b"result<u64,u16>"):
        src = b"fn h(n:u64,s:bool)->" + result + b"{ok(0)}fn main()->unit{let _p=defer(h,0);}"
        compiler_check(src, "invalid result payload type")
        check(src, [("invalid-handler", b"h")])
    check(b"record Bad(valid:u8[1..=127],unsupported:u24);", [("record-field-type", b"u24")])
    check(b"fn f(n:u8)->result{let x=try n;ok(x)}", [("invalid-try", b"try")])
    check(b"fn f()->unit{let x:u32[0..=10]=1;}", [("unused-binding", b"x")], ("--strict",))


def signed_integers():
    main = b"fn main()->unit{}"
    check(Path("tests/signed-native/temperature.oil").read_bytes(), [], ("--strict",))
    for src in (
        b"fn f(x:i64)->bool{x<0 || 0>x || x>=0 || 0<=x || x%7<0 || 0<=(x%7)}",
        b"fn f(x:i64[-10..=10])->bool{let y=x;let z:i64=0;y<0 || z>=0}",
        b"fn f()->bool{let x= -1;let y= -0;x<0 || 0<=y}",
        b"fn f()->i64{fold i in range(2) with n=0{if n<0{-1}else{1}}}",
        b"fn f(x:i64)->i64{fold i in range(2) with n=x{if n<0{-1}else{1}}}",
        b"enum E{A(u64),B(bool)}fn f(e:E,x:i64)->i64{match e{E.A(n){x}_{0}}}",
        b"record R(x:i64);enum E{A(R)}fn f(e:E)->bool{match e{E.A(r) if r.x<0{true}_{false}}}",
    ):
        compiler_check(src + main)
        check(src, [])
    check(b"fn f()->bool{let x=external();x<0 || x%3<0}", [])
    src = (b"record R(x:i64,u:u16);fn f(p:R)->bool{let q=p;"
           b"q.x<0 || 0>q.u || q.x % 7<0 || q.u % 7>=7}")
    compiler_check(src + main)
    doc = check(src, [("unsigned-bound", b">"), ("remainder-bound", b">=")])
    edit = doc["diagnostics"][0]["fix"]
    assert src[edit["byte"]:edit["endByte"]] == b"0>q.u" and edit["replacement"] == "false"
    for value in (b"x", b"row.signed", b"-1"):
        bad = b"record Row(signed:i64);enum E{A(u64)}fn f(x:i64,row:Row)->E{E.A(" + value + b")}"
        compiler_check(bad + main, "variant payload type mismatch")
        row, = check(bad, [("variant-payload", b"A")])["diagnostics"]
        assert (row["expected"], row["actual"]) == ("u64", "i64")
    check(b"fn f(x:i64)->result{let y=try x;ok(y)}", [("invalid-try", b"try")])


def signed_widths():
    main = b"fn main()->unit{}"
    check(Path("tests/signed-narrow/samples.oil").read_bytes(), [], ("--strict",))
    # Keep the signed type through an update, a return and an alias.
    record = b"record Row(note:option<bytes>,delta:i8[-128..=-1],raw:i16,flag:option<bool>,seq:i32);"
    read = b"fn read(r:Row)->i8[-128..=-1]{r.delta}"
    src = record + read + (b"fn test(r:Row)->bool{let q=Row(raw:-32768,seq:-2147483648,..r);"
                           b"let delta=read(q);let alias:i32[-128..=-1]=delta;"
                           b"alias<0 || 0>q.raw || q.seq%7<0 || q.delta<0}")
    compiler_check(src + main)
    check(src, [], ("--strict",))
    for value in (b"read(r)", b"r.raw", b"r.seq"):
        bad = record + b"enum E{N(u64)}" + read + b"fn f(r:Row)->E{E.N(" + value + b")}"
        compiler_check(bad + main, "variant payload type mismatch")
        row, = check(bad, [("variant-payload", b"N")])["diagnostics"]
        assert (row["expected"], row["actual"]) == ("u64", "i64")
    check(b"record R(x:i08,y:i32x);", [("record-field-type", b"i08"), ("record-field-type", b"i32x")])

    for bits in (8, 16, 32):
        ty = f"i{bits}"
        limit = 1 << (bits - 1)
        good = (f"fn low()->{ty}[-{limit}..=-1]{{-{limit}}}"
                f"fn high()->{ty}{{{limit-1}}}fn zero()->{ty}[-0..=0]{{-0}}").encode()
        compiler_check(good + main)
        check(good, [])
        for source, token, reason in [
            (f"fn f(x:{ty}[-{limit+1}..=0])->unit{{}}", "-", "integer bound exceeds type"),
            (f"fn f()->{ty}[0..={limit}]{{0}}", str(limit), "integer bound exceeds type"),
            (f"record R(x:{ty}[-1..=-2]);", "-", "empty integer range"),
            (f"fn f()->unit{{let n:{ty}[-2..=-1]=-0;}}", "n", "binding outside declared range"),
            (f"fn f()->{ty}{{(-{limit+1})}}", "f", "return outside declared range"),
            (f"fn f()->{ty}[-1..=0]{{1}}", "f", "return outside declared range"),
            (f"fn f()->unit{{g({limit})}}fn g(x:{ty})->unit{{}}", str(limit), "argument outside declared range"),
            (f"record R(note:option<bytes>,x:{ty}[-2..=-1]);fn f(r:R)->R{{R(x:-3,..r)}}",
             "-", "field outside declared range"),
        ]:
            compiler_check(source.encode() + main, reason)
            check(source.encode(), [("constant-range", token.encode())])
    check(b"fn min()->i64{-9223372036854775808}fn max()->i64{9223372036854775807}", [])
    check(b"fn f()->i8{-18446744073709551617}", [("constant-range", b"f")])


def constants():
    main = b"fn main()->unit{}"
    head = (b"const ZERO:u64=1-1;const MAX:u64=6148914691236517205*3;"
            b"const SIZE:u64[ZERO..=MAX]=2*(1+3);const MASK:u64=SIZE-1;")
    # The exact initializer wins over a broader declared range.
    src = head + (b"fn f(x:u64)->bool{for i in range(ZERO){};for j in range(SIZE-(MASK+1)){};"
                  b"x<ZERO || MAX<x || ZERO<=x || x<=MAX || x & MASK == SIZE || x % SIZE >= SIZE}")
    compiler_check(src + main)
    rows = check(src, [("empty-range", b"ZERO"), ("empty-range", b"SIZE"),
                       ("unsigned-bound", b"<"), ("unsigned-bound", b"<"),
                       ("unsigned-bound", b"<="), ("unsigned-bound", b"<="),
                       ("impossible-mask", b"=="), ("remainder-bound", b">=")])["diagnostics"]
    assert [r["fix"]["replacement"] for r in rows[2:6]] == ["false", "false", "true", "true"]
    check(head + b"fn f(x:u64)->bool{x>ZERO || MAX>x || x>=SIZE || (x & MASK)==MASK}", [])
    check(head + b"fn f()->result{let n=try SIZE;ok(n)}", [("invalid-try", b"try")])

    # Constants flow through generic constructors and aliases as u64.
    source = head + (b"record Box<T>(item:T);enum Tag{Flag(bool),Number(u64)}"
                     b"fn h(n:u64[ZERO..=MAX],s:u64[SIZE-SIZE..=MAX-0])->result{ok(n)}"
                     b"fn f()->result{let b=Box(SIZE);let _t=Tag.Number(b.item);run(defer(h,ZERO),MASK)}")
    compiler_check(source + main)
    check(source, [], ("--strict",))
    for a, b, code, word, reason in [
        (b"Tag.Number", b"Tag.Flag", "variant-payload", b"Flag", "variant payload type mismatch"),
        (b"s:u64[SIZE-SIZE..=MAX-0]", b"s:bool", "service-mismatch", b"run", "wrong service type"),
        (b"MAX-0", b"MAX-1", "invalid-handler", b"h", "handler requires unrestricted parameters"),
    ]:
        bad = source.replace(a, b)
        compiler_check(bad + main, reason)
        row, = check(bad, [(code, word)])["diagnostics"]
        if code != "invalid-handler":
            assert (row["expected"], row["actual"]) == ("bool", "u64")

    for expr, token, reason in [
        (b"18446744073709551616", b"18446744073709551616", "integer overflow"),
        (b"(MAX+1)*ZERO", b"+", "possible addition overflow"),
        (b"ZERO-1+SIZE", b"-", "possible underflow"),
        (b"MAX*2", b"*", "possible multiplication overflow"),
        (b"SIZE/(MASK+1-SIZE)", b"/", "possible division by zero"),
        (b"SIZE%ZERO", b"%", "possible division by zero"),
    ]:
        bad = head + b"const BAD:u64=" + expr + b";"
        compiler_check(bad + main, reason)
        row, = check(bad, [("constant-arithmetic", token)], ("--context",))["diagnostics"]
        assert row["owner"]["byte"] == bad.index(b"BAD")
        # A failed initializer never contributes a wrapped zero.
        check(bad + b"fn f()->unit{for i in range(BAD){}}", [], ("--exclude", "constant-arithmetic"))

    for decl, code, token, reason in [
        (b"const BAD:u64[ZERO..=MASK]=SIZE;", "constant-range", b"BAD", "constant outside declared range"),
        (b"record R(n:u64[SIZE..=MASK]);", "constant-range", b"MASK", "empty integer range"),
        (b"fn f(n:u8[0..=SIZE*32])->u64{n}", "constant-range", b"SIZE", "integer bound exceeds type"),
        (b"fn f()->u64[0..=1/ZERO]{0}", "constant-arithmetic", b"/", "possible division by zero"),
        (b"fn f()->unit{let n:u64[SIZE..=MAX]=MASK;}", "constant-range", b"n", "binding outside declared range"),
        (b"fn f()->u64[SIZE..=MAX]{MASK}", "constant-range", b"f", "return outside declared range"),
        (b"record R(n:u64[0..=MASK]);fn f()->R{R(n:SIZE)}", "constant-range", b"SIZE", "field outside declared range"),
        (b"fn f(n:u8[0..=MASK])->u64{n}fn g()->u64{f(SIZE)}", "constant-range", b"SIZE", "argument outside declared range"),
        (b"const N:u64=N;", "constant-order", b"N", "unknown constant"),
        (b"const F:u64=N;const N:u64=3;", "constant-order", b"N", "unknown constant"),
    ]:
        bad = head + decl
        compiler_check(bad + main, reason)
        row, = check(bad, [(code, token)], ("--context",))["diagnostics"]
        if code == "constant-order":
            assert row["related"]["byte"] == bad.index(b"const N") + 6

    for decl in [b"fn f(ZERO:u64)->unit{for i in range(ZERO){}}",
                 b"fn f()->unit{let ZERO=2;for i in range(ZERO){}}",
                 b"fn f()->unit{for ZERO in range(SIZE){}}",
                 b"fn f<ZERO>(x:ZERO)->ZERO{x}", b"record R<ZERO>(n:ZERO);"]:
        bad = head + decl
        compiler_check(bad + main, "invalid type parameter" if b"<" in decl else "shadowed binding")
        row, = check(bad, [("shadowed-binding", b"ZERO")], ("--context",))["diagnostics"]
        assert row["related"]["byte"] == head.index(b"ZERO")
    # Type parameters cannot shadow a global declared in either order.
    for global_decl in [b"const SIZE:u64=3;", b"record SIZE(n:u64);", b"enum SIZE{A(u64)}"]:
        generic = b"record Box<SIZE>(n:SIZE);"
        for before in (True, False):
            bad = generic + global_decl if before else global_decl + generic
            compiler_check(bad + main, "invalid type parameter")
            row, = check(bad, [("shadowed-binding", b"SIZE")], ("--context",))["diagnostics"]
            assert row["byte"] == bad.index(b"<SIZE") + 1
            assert row["related"]["byte"] == bad.index(global_decl) + global_decl.index(b"SIZE")
    ok = (b"record Box<T>(n:T);" + head + b"record R(SIZE:u8[ZERO..=SIZE]);enum E{SIZE(R)}"
          b"fn f()->E{E.SIZE(R(SIZE:MASK))}")
    compiler_check(ok + main)
    check(ok, [])
    # Partial bundles can omit imported values. A missing endpoint
    # cannot prove an invalid callback or a zero-length loop.
    check(b"const UNKNOWN:u64=IMPORTED-1;fn h(n:u64[0..=LIMIT],s:u64)->result{ok(n)}"
          b"fn f()->unit{for i in range(UNKNOWN){};let _p=defer(h,UNKNOWN);}", [])
    a, b = folder / "constants.oil", folder / "users.oil"
    a.write_bytes(head)
    b.write_bytes(b"fn f()->unit{for i in range(ZERO){};let SIZE=2;}")
    hits = check(b"", [("empty-range", b"ZERO"), ("shadowed-binding", b"SIZE")],
                 ("--context", a, b))["diagnostics"]
    assert hits[0]["file"] == hits[1]["file"] == 1 and hits[1]["related"]["file"] == 0


def option_values():
    for file in sorted(Path("tests/option/pass").glob("*.oil")):
        check(file.read_bytes(), [], ("--must-use",))
    failures = Path("tests/option/fail")
    errors = dict(line.split("\t") for line in (failures / "expected.tsv").read_text().splitlines())
    for case, word in [
        ("binding", b"value"), ("call", b"some"), ("return", b"bad"), ("from-result", b"ok"),
        ("slice", b"slice"), ("narrow", b"u8"), ("type-variable", b"T"), ("record", b"Point"),
        ("result-payload", b"some"), ("none-call", b"none"), ("none-pattern", b"none"),
        ("borrow", b"some"), ("unit", b"unit"),
    ]:
        file = failures / f"{case}.oil"
        compiler_check(file.read_bytes(), errors[file.name])
        check(file.read_bytes(), [("option-payload", word)])
    for case, word in [("missing-none", b"}"), ("missing-some", b"}"), ("mixed-arms", b"err"),
                       ("duplicate-some", b"some"), ("duplicate-none", b"none")]:
        file = failures / f"{case}.oil"
        compiler_check(file.read_bytes(), errors[file.name])
        check(file.read_bytes(), [("option-arms", word)])
    check((failures / "try.oil").read_bytes(), [("invalid-try", b"try")])
    check((failures / "try-block.oil").read_bytes(), [("try-block", b"}")])
    check(b"fn f()->result{let x=some(false);let y=x;let z=try y;ok(z)}", [("invalid-try", b"try")])
    check(b"fn f(n:option<bool>)->unit{match n{none{}some(x){let x=1;}}}", [("shadowed-binding", b"x")])
    check(b"fn f(some:u64,none:u64)->unit{match some(0){some(n){}none{}}}",
          [("unused-parameter", b"some"), ("unused-parameter", b"none")], ("--strict",))
    check(b"fn f(some:u64,none:u64)->u64{match some(some){some(n){n}none{none}}}", [], ("--strict",))
    for arms in (b"some(n){Tag.Flag(n)}none{Tag.Flag(false)}", b"none{Tag.Flag(false)}some(n){Tag.Flag(n)}"):
        src = b"enum Tag{Flag(bool)}fn f(v:option<u64>)->Tag{let alias=v;match alias{" + arms + b"}}"
        row, = check(src, [("variant-payload", b"Flag")])["diagnostics"]
        assert (row["expected"], row["actual"]) == ("bool", "u64")
    check(b"fn f()->unit needs{stdout}{match read(){some(n){print(n)}none{}}}", [])
    check(b"fn f(v:option<u64>)->unit needs{args}{match v{some(n){process_exit(n)}none{process_exit(0)}};f2()}",
          [("after-exit", b"f2")], ("--only", "after-exit"))
    check(b"fn f()->option<bool>{unknown()}", [])

    mode = ("--must-use",)
    drop = "discarded-option"
    prefix = b"fn read()->option<u64>{some(7)}"
    src = prefix + (b"fn main()->unit{let a=read();let ignored=a;let x:option<bool>=none;"
                    b"let _copy=if true{some(false)}else{some(true)};"
                    b"let _discard_missing=read();}")
    compiler_check(src)
    check(src, [])
    check(src, [("unused-binding", b"x")], ("--strict",))
    hits = [(drop, b"ignored"), (drop, b"x"), (drop, b"_copy")]
    check(src, hits, mode)
    check(src, hits, ("--strict", *mode))
    check(src, [], (*mode, "--exclude", drop))
    check(src, [], ("--only", "discarded-result"))
    check(prefix + b"fn f(p:option<u64>)->unit{read();}", [(drop, b"p"), (drop, b"read")], mode)
    check(prefix + b"fn f()->unit{let x=fold i in range(2) with a=read(){a};}", [(drop, b"x")], mode)
    check(prefix + b"fn f()->unit{let x=match read(){none{some(1)}some(n){some(n)}};}", [(drop, b"x")], mode)
    check(prefix + b"fn f()->unit{let x=match read(){none{err(1)}some(n){ok(n)}};}",
          [("discarded-result", b"x")], mode)
    check(prefix + b"fn f()->unit{let x=if true{read()}else{unknown()};}", [], mode)
    for arms, second in [(b"some(n){(1)}none{1}", b"none"), (b'none{"x"}some(n){"x"}', b"some")]:
        src = prefix + b'fn main()->unit needs{stdout}{print(match read(){' + arms + b'})}'
        compiler_check(src)
        check(src, [])
        row, = check(src, [("redundant-option-match", second)], mode)["diagnostics"]
        assert "fix" not in row
    for arms in (b"some(n){n}none{1}", b"none{1}some(n){2}", b"none{1}some(n){let x=work();1}"):
        check(prefix + b"fn f()->u64{match read(){" + arms + b"}}", [], mode)


def option_fields():
    main = b"fn main()->unit{}"
    mode = ("--must-use",)
    fields = b"record R(n:u8[1..=4],v:option<bool>,note:option<bytes>,count:option<u64>);"
    read = b'fn read()->R{R(1,some(true),some("a"),none)}'
    valid = fields + b"record Box<T>(value:T,v:option<bool>);" + read + (
        b"fn reset(r:R)->R{R(count:some(r.n),v:none,n:3,note:r.note,..r)}"
        b"fn copy(r:R)->R{R(v:r.v,note:none,count:r.count,n:r.n)}"
        b"fn label(r:R)->option<bytes>{reset(r).note}"
        b"fn clear(b:Box<bool>)->Box<bool>{Box(v:none,..b)}"
    )
    compiler_check(valid + main)
    check(valid, [], ("--strict", *mode))
    row, = check(fields + b"fn f()->R{R(1,none)}", [("record-arity", b"R")])["diagnostics"]
    assert (row["expected"], row["actual"]) == (4, 2)
    check(fields + read, [("positional-record", b"R")], ("--require-labels",))
    # A failed bound check must leave the reader's cached close bracket
    # distinct from the linter's checked range endpoints.
    check(fields.replace(b"1..=4", b"3..=2") + read, [("constant-range", b"2")])
    for body, message, code, word in [
        (b"R{R(1,some(1),none,none)}", "record field type mismatch", "option-payload", b"some"),
        (b"R{R(v:r.note,..r)}", "record field type mismatch", "option-payload", b"r"),
        (b"R{R(v:match r.v{some(n){some(2)}none{some(1)}},..r)}",
         "record field type mismatch", "option-payload", b"match"),
        (b"R{R(v:err(1),..r)}", "record field type mismatch", "option-payload", b"err"),
        (b"R{R(n:r.count,..r)}", "record field type mismatch", "option-payload", b"r"),
        (b"R{R(v:none,..r.v)}", "record update base type mismatch", "record-update-base", b"R"),
        (b"R{R(v:none,n:7,..r)}", "field outside declared range", "constant-range", b"7"),
        (b"option<u64>{r.v}", "return type mismatch", "option-payload", b"f"),
        (b"bool{let a=r.v;a}", "return type mismatch", "option-payload", b"f"),
        (b"unit{let x:u64=r.count;}", "binding type mismatch", "option-payload", b"x"),
        (b"unit{match r.v{ok(n){}err(k){}}}", "expected some or none", "option-arms", b"ok"),
        (b"unit{match r.n{some(n){}none{}}}", "expected result or option", "option-arms", b"some"),
        (b"result{let x=try r.v;ok(1)}", "try expects result", "invalid-try", b"try"),
    ]:
        src = fields + b"fn f(r:R)->" + body
        compiler_check(src + main, message)
        row, = check(src, [(code, word)])["diagnostics"]
        if code == "record-update-base":
            assert row["actual"] == "option"

    tags = fields + b"enum E{N(u64),F(bool),Row(R)}" + read
    src = tags + b"fn f(r:R)->unit{match r.v{E.N(n){}_{}}}"
    compiler_check(src + main, "expected some or none")
    check(src, [("option-arms", b"E")])
    for body, actual in [
        (b"E.F(r.v)", "option"),
        (b"E.N(match r.v{some(u){u}none{false}})", "bool"),
        (b"match r.v{some(n){E.N(n)}none{E.N(0)}}", "bool"),
        (b"match (r).note{none{E.N(0)}some(n){E.N(n)}}", "bytes"),
        (b"match R(v:none,..r).v{some(n){E.N(n)}none{E.N(0)}}", "bool"),
        (b"match read().count{none{E.N(0)}some(n){E.F(n)}}", "u64"),
        (b"let a=r.v;let x=match a{none{false}some(n){n}};E.N(x)", "bool"),
    ]:
        src = tags + b"fn f(r:R)->E{" + body + b"}"
        compiler_check(src + main, "variant payload type mismatch")
        row, = check(src, [("variant-payload", b"F" if actual in ("option", "u64") else b"N")])["diagnostics"]
        assert row["actual"] == actual
    check(b"enum E{N(u64)}fn f(r:Imported)->E{match r.v{some(n){E.N(n)}none{E.N(0)}}}", [])
    fetch = b"fn fetch()->result<R,bytes>{ok(read())}"
    src = tags + fetch + (b"fn f(r:R)->result<R,bytes>{let row=try match r.v{some(a){fetch()}none{fetch()}};"
                          b"match row.v{some(n){let e=E.N(n);ok(row)}none{ok(row)}}}")
    compiler_check(src + main, "variant payload type mismatch")
    row, = check(src, [("variant-payload", b"N")])["diagnostics"]
    assert row["actual"] == "bool"

    src = fields + read + fetch + (b"fn f(r:R)->unit{let v=r.v;let alias=v;let _discard_note=r.note;"
                                   b"let lost=match r.count{some(n){ok(n)}none{err(1)}};let missing=fetch();}")
    compiler_check(src + main)
    check(src, [("unused-result", b"lost"), ("unused-result", b"missing")])
    check(src, [("discarded-option", b"alias"), ("discarded-result", b"lost"), ("discarded-result", b"missing")], mode)
    for body, dropped in [
        (b"match r.v{some(flag){x}none{ok(0)}}", True),
        (b"match r.v{none{x}some(flag){ok(0)}}", True),
        (b"match r.v{none{x}some(flag){x}}", False),
        (b"let q=try x;match r.v{some(flag){x}none{ok(q)}}", False),
        (b"let q=try match r.v{some(flag){x}none{ok(0)}};x", False),
    ]:
        src = fields + b"fn f(r:R,x:result)->result{" + body + b"}"
        message = "discarded result (use it on every path or bind with let _discard_REASON)"
        compiler_check(src + main, message if dropped else None, mode)
        check(src, [("discarded-result", b"x")] if dropped else [], mode)


def generic_option_fields():
    box = b"record Box<T>(v:option<T>);"
    pair = b"record Pair<K,V>(key:K,other:option<V>,v:option<V>);"
    types = box + pair + b"enum Tag{N(u64),F(bool)}"
    producers = (b"fn flag()->Box<bool>{Box(v:some(true))}"
                 b'fn label()->option<bytes>{some("a")}'
                 b"fn id<T>(x:T)->T{x}")
    main = b"fn main()->unit{}"
    mode = ("--must-use",)
    valid = types + producers + (
        b"fn replace<K>(p:Pair<K,bytes>)->Pair<K,bytes>{Pair(other:p.v,v:label(),..p)}"
        b"fn init(view:slice)->Pair<slice,bytes>{Pair(v:none,key:view,other:label())}"
        b"fn clear()->Box<u64>{Box(none)}"
        b"fn f()->option<bool>{let p:Box<bool>=Box(none);Box(v:flag().v,..p).v}")
    compiler_check(valid + main, args=mode)
    check(valid, [], ("--strict", *mode))

    # Positional and labeled fields, producer calls and updates all
    # retain the same specialization when projected or aliased.
    head = (types + producers + b"fn f(p:Box<bool>)->Tag{let q=Box(v:none,..p);let a=q.v;"
            b"let r=Pair(other:none,v:label(),key:true);let alias=r;match ")
    for expr, actual in [
        (b"a", "bool"), (b"(p).v", "bool"), (b"flag().v", "bool"),
        (b"Box(some(id(false))).v", "bool"), (b"Box(v:Box(label()).v).v", "bytes"),
        (b"Box(v:none,..flag()).v", "bool"), (b"alias.other", "bytes"),
        (b"Pair(v:none,..alias).other", "bytes"), (b"Pair(false,some(1),none).v", "u64"),
        (b"Box(if true{none}else{some(false)}).v", "bool"),
        (b"Box(match p.v{some(n){some(n)}none{none}}).v", "bool"),
    ]:
        tag = b"F" if actual == "u64" else b"N"
        src = head + expr + b"{none{Tag.N(0)}some(v){Tag." + tag + b"(v)}}}"
        compiler_check(src + main, "variant payload type mismatch")
        row, = check(src, [("variant-payload", tag)])["diagnostics"]
        assert row["actual"] == actual

    # A conflict, missing producer, or unresolved payload must not
    # accidentally infer a scalar from a sibling or an update base.
    for expr in (b"Box(v:some(1),..p).v", b"Box(v:unknown(),..p).v",
                 b"Box(v:some(unknown()),..p).v", b"Box(v:none,..missing()).v",
                 b"Pair(0,some(true),some(1)).other", b"Pair(0,unknown(),some(true)).v"):
        check(head + expr + b"{some(v){Tag.N(v)}none{Tag.N(0)}}}", [])
    check(box + b"fn f()->unit{let lost=Box(unknown()).v;}", [("discarded-option", b"lost")], mode)
    shared = b"record Cell<T>(owner:T,v:option<T>);"
    check(shared + b"fn f(s:slice)->unit{let c=Cell(v:none,owner:s);}", [("option-payload", b"s")])
    check(shared + b"fn f()->option<bytes>{Cell(v:none,owner:false).v}", [("option-payload", b"f")])
    check(b"record T(x:bool);" + box, [("shadowed-binding", b"T")])
    for body, code, word in [
        (b"fn f(p:Box<slice>)->unit{}", "option-payload", b"slice"),
        (b"fn f<T>(x:T)->Box<T>{Box(some(x))}", "option-payload", b"T"),
        (b"fn f()->unit{let p:Box<slice>=Box(none);}", "option-payload", b"slice"),
        (b"fn f()->option<u64>{flag().v}", "option-payload", b"f"),
        (b"fn f()->Box<bool>{Box(v:ok(0),..flag())}", "option-payload", b"ok"),
        (b"fn f()->unit{match flag().v{ok(n){}err(e){}}}", "option-arms", b"ok"),
        (b"fn f()->result{let n=try Box(v:none,..flag()).v;ok(0)}", "invalid-try", b"try"),
    ]:
        check(box + producers + body, [(code, word)])

    # The label does not read the parameter. The pattern shadows that
    # parameter only inside its own arm, and the related span points back.
    body = b"fn f(v:u64)->Tag{match Box(v:none,..flag()).v{some(v){Tag.N(v)}none{Tag.N(v)}}}"
    src = types + producers + body
    shadow, wrong = check(src, [("shadowed-binding", b"v"), ("variant-payload", b"N")],
                          ("--context",))["diagnostics"]
    assert shadow["related"]["byte"] == src.index(b"v:u64")
    assert wrong["actual"] == "bool" and wrong["byte"] == src.index(b"N(v)")
    check(box + producers + b"fn f(v:u64)->Box<bool>{Box(v:none,..flag())}",
          [("unused-parameter", b"v")], ("--strict",))
    effects = (box + b"fn produce()->option<u64> needs{args}{some(argc())}"
               b"fn base()->Box<u64> needs{native,stdin}{Box(some(read_byte()))}"
               b"fn f()->Box<u64>{Box(v:produce(),..base())}")
    rows = check(effects, [("missing-effect", b"produce"), ("missing-effect", b"base")])["diagnostics"]
    assert [r["missing"] for r in rows] == [["args"], ["native", "stdin"]]
    # Consumers must see completed argument and match summaries.
    arg = b"match Box(some(false)).v{some(v){v}none{false}}"
    check(box + b"fn f(h:fn(u64)->u64)->u64{h(" + arg + b")}", [("callback-arguments", b"h")])
    handler = b"fn h(n:u64,s:u64)->result{ok(n)}"
    check(box + handler + b"fn f()->result{run(defer(h,1)," + arg + b")}", [("service-mismatch", b"run")])

    # The some arm counts as just one path through a complete match.
    head = box + producers + b"fn f(r:result)->result{let x=Box(v:none,..flag()).v;match x{"
    bad = head + b"some(v){r}none{ok(0)}}}"
    compiler_check(bad + main, "discarded result (use it on every path or bind with let _discard_REASON)", mode)
    check(bad, [("discarded-result", b"r")], mode)
    good = head + b"none{r}some(v){r}}}"
    compiler_check(good + main, args=mode)
    check(good, [], mode)


def option_results():
    flags = ("--must-use", "--strict-borrows")
    strict = ("--strict", "--must-use")
    main = b"fn main()->unit{}"
    box = b"record Box<T>(item:option<T>);"
    tags = b"enum Tag{N(u64),B(bool)}"
    for scalar, literal in (("u64", "42"), ("bool", "false"), ("bytes", '"ok"')):
        ty = f"result<option<{scalar}>,u64>"
        src = box + f"""fn lift(x:Box<{scalar}>)->{ty}{{ok(x.item)}}
fn relay(r:{ty})->{ty}{{
    let named:{ty}=r;
    let alias=(named);
    let value=try alias;
    ok(Box(item:value).item)
}}
fn absent()->{ty}{{relay(ok(none))}}
fn fetch()->{ty}{{relay(lift(Box(some({literal}))))}}""".encode()
        compiler_check(src + main, args=flags)
        check(src, [], strict)

        # The two arms may reuse a name. Only some unwraps the scalar,
        # including after projecting an inferred generic field.
        tag = "B" if scalar == "u64" else "N"
        for expr in ("fetch()", "p", "alias"):
            bad = tags + src + f"""fn test(p:{ty})->Tag{{
    let copy:{ty} = fetch();
    let alias=copy;
    match {expr}{{err(x){{Tag.N(x)}}ok(x){{
        let b=Box(item:x);
        match b.item{{none{{Tag.N(0)}}some(n){{Tag.{tag}(n)}}}}
    }}}}
}}""".encode()
            compiler_check(bad + main, "variant payload type mismatch")
            row, = check(bad, [("variant-payload", tag.encode())],
                         ("--only", "variant-payload"))["diagnostics"]
            assert row["actual"] == scalar

    ty = b"result<option<bool>,u64>"
    producer = b"fn read()->" + ty + b"{ok(some(true))}"
    head = producer + b"fn test()->result{"
    # Preserve the pair only when all declarations agree, after the
    # statements and bindings that produced it have gone out of scope.
    for expr in (b"if true{let x=read();x}else{read()}",
                 b"fold i in range(2) with a=read(){a}",
                 b"match read(){ok(v){let _discard_copy=v;read()}err(e){read()}}",
                 b"match some(1){some(n){read()}none{read()}}",
                 b"match Tag.N(1){Tag.N(n){read()} _{read()}}"):
        src = tags + head + b"let v=try (" + expr + b");let alias=v;ok(0)}"
        compiler_check(src + main, args=flags)
        check(src, [("discarded-option", b"alias")], strict)
    check(head + b"let v=try if true{read()}else{unknown()};ok(0)}", [], ("--must-use",))
    check(head + b"let v=try read();v;ok(0)}", [("discarded-option", b"v")], strict)
    check(head + b"let _discard_absence=try read();ok(0)}", [], strict)
    check(head + b"match read(){ok(_discard_name){ok(0)}err(e){err(e)}}}",
          [("discarded-option", b"_discard_name")], strict)
    src = head + b"let dropped=read();ok(0)}"
    dropped = "discarded result (use it on every path or bind with let _discard_REASON)"
    compiler_check(src + main, dropped, flags)
    check(src, [("unused-result", b"dropped")])
    row, = check(src, [("discarded-result", b"dropped")], ("--context", *strict))["diagnostics"]
    assert row["related"]["byte"] == src.index(b"read")
    path = b"fn f(v:option<bool>,r:" + ty + b")->" + ty + b"{match v{some(b){r}none{ok(none)}}}"
    compiler_check(path + main, dropped, flags)
    check(path, [("discarded-result", b"r")], strict)
    both = path.replace(b"ok(none)", b"r")
    compiler_check(both + main, args=flags)
    check(both, [], strict)

    # The two bindings expose different values even with identical names.
    src = tags + b"fn f(r:" + ty + b")->Tag{match r{ok(x){Tag.N(x)}err(x){Tag.B(x)}}}"
    compiler_check(src + main, "variant payload type mismatch")
    rows = check(src, [("variant-payload", b"N"), ("variant-payload", b"B")])["diagnostics"]
    assert [row["actual"] for row in rows] == ["option", "u64"]

    param = b"fn f(r:" + ty + b")->result{"
    service = b"fn step(n:u64,s:u64)->result{ok(wrap_add(n,s))}"
    for src, error, code, word in [
        (param + b"let v=try r;let x=try v;ok(x)}", "try expects result", "invalid-try", b"try"),
        (param + b"let v=try r;let x:option<u64>=v;ok(0)}", "binding type mismatch", "option-payload", b"x"),
        (param + b"match r{some(v){ok(1)}none{err(0)}}}", "expected ok or err", "option-arms", b"some"),
        (param + b"let v=try r;match v{ok(x){ok(1)}err(e){err(e)}}}",
         "expected some or none", "option-arms", b"ok"),
        (param + b"match r{err(e){err(e)}ok(v){match v{some(v){ok(1)}none{ok(0)}}}}}",
         "shadowed binding", "shadowed-binding", b"v"),
        (b"fn f()->" + ty + b"{ok(some(1))}", "result payload type mismatch", "option-payload", b"some"),
        (box + b"fn f(b:Box<u64>)->" + ty + b"{ok(b.item)}", "result payload type mismatch", "option-payload", b"b"),
        (b"fn f()->" + ty + b"{err(some(true))}", "result payload type mismatch", "option-payload", b"some"),
        (producer + b"fn f()->result<option<u64>,u64>{read()}", "return type mismatch", "option-payload", b"f"),
        (producer + b"fn take(x:result<option<u64>,u64>)->unit{}fn f()->unit{take(read())}",
         "result argument mismatch", "option-payload", b"read"),
        (service + param + b"let v=try r;match v{some(b){run(defer(step,0),b)}none{ok(0)}}}",
         "wrong service type", "service-mismatch", b"run"),
        (b"fn f(r:" + ty + b",read:fn(u64)->u64)->result{let v=try r;match v{some(b){ok(read(b))}none{ok(0)}}}",
         "invalid callback arguments", "callback-arguments", b"read"),
    ]:
        compiler_check(src + main, error)
        row, = check(src, [(code, word)], ("--context",))["diagnostics"]
        if code == "shadowed-binding":
            assert row["related"]["byte"] == src.index(b"v){match")
        if code == "service-mismatch":
            assert (row["expected"], row["actual"]) == ("u64", "bool")

    for bad in (b"result<option<u8>,u64>", b"result<option<slice>,u64>", b"result<option<option<bool>>,u64>"):
        compiler_check(b"fn f()->" + bad + b"{err(0)}" + main, "invalid option payload type")
    for bad in (b"result<option<bool>,bool>", b"result<u64,option<u64>>"):
        compiler_check(b"fn f()->" + bad + b"{ok(0)}" + main, "invalid result payload type")

    # Inner annotation tokens are not reads. Only the outer >= can
    # include the assignment. A match scrutinee is still eager.
    src = b"fn f(option:u64,bool:u64,u64:u64)->unit{let _discard_probe:" + ty + b"=ok(none);}"
    compiler_check(src + main, args=flags)
    check(src, [("unused-parameter", word) for word in (b"option", b"bool", b"u64")], strict)
    for assignment in (b"=", b" = "):
        src = (b"fn close(fd:u64)->result needs{local}{let _discard_done:" + ty + assignment +
               b"match local_close(fd){ok(n){ok(some(n==0))}err(e){err(e)}};local_wait(fd,0)}")
        compiler_check(src + main, args=flags)
        check(src, [("stale-handle", b"fd")], strict)

    # A callback hides the file-local producer. A different file's
    # private function has an independent success payload and effects.
    left, right = folder / "option-left.oil", folder / "option-right.oil"
    left.write_bytes(b"private fn get()->" + ty + b" needs{args}{ok(some(argc()==0))}"
                     b"fn left()->result{let ignored=try get();ok(0)}"
                     b"fn via(get:fn(u64)->u64)->u64{get(1)}")
    right.write_bytes(b'private fn get()->result<option<bytes>,u64> needs{stdout}{print(1);ok(none)}'
                      b'fn right()->unit{let ignored=get();}')
    rows = check(b"", [("discarded-option", b"ignored"), ("missing-effect", b"get"),
                       ("discarded-result", b"ignored"), ("missing-effect", b"get")],
                 ("--context", *strict, left, right))["diagnostics"]
    assert [row["missing"] for row in rows[1::2]] == [["args"], ["stdout"]]
    assert [row["related"]["file"] for row in rows[1::2]] == [0, 1]


def pure_callbacks():
    for file in sorted(Path("tests/callbacks").glob("*.oil")):
        check(file.read_bytes(), [], ("--strict", "--must-use"))
    apply = b"fn apply(f:fn(u64)->u64,x:u64)->u64{f(x)}"
    main = b"fn main()->unit{let _x=apply(target,2);}"
    target = b"fn target(x:u64)->u8{x&255}"
    compiler_check(main + apply + target)
    check(main + apply + target, [], ("--strict",))
    for impl, error in [
        (b"fn target(x:bool)->u64{0}", "callback type mismatch"),
        (b"fn target()->u64{0}", "callback type mismatch"),
        (b"fn target(x:u64)->bool{true}", "callback type mismatch"),
        (b"fn target<T>(x:T)->T{x}", "callback type mismatch"),
        (b"fn target(x:u8)->u64{x}", "callback requires unrestricted parameters"),
        (b"fn target(x:u64[1..=2])->u64{x}", "callback requires unrestricted parameters"),
        (b"fn target(x:u64)->u64 needs{stdout}{print(x);x}", "callback must be pure"),
    ]:
        src = main + apply + impl
        compiler_check(src, error)
        row, = check(src, [("callback-mismatch", b"target")], ("--context",))["diagnostics"]
        assert row["related"]["byte"] == src.rindex(b"target")
    for args in (b"", b"1,2", b"false", b'some(1)'):
        src = b"fn f(g:fn(u64)->u64)->u64{g(" + args + b")}"
        compiler_check(src + b"fn main()->unit{}", "option argument mismatch" if args == b"some(1)"
                       else "invalid callback arguments")
        row, = check(src, [("callback-arguments", b"g")], ("--context",))["diagnostics"]
        assert row["related"]["byte"] == src.index(b"g:")
    forward = b"fn forward(g:fn(bool)->u64)->u64{apply(g,1)}"
    compiler_check(apply + forward + b"fn main()->unit{}", "callback type mismatch")
    check(apply + forward, [("callback-mismatch", b"g")])
    check(apply + forward.replace(b"bool", b"u64"), [], ("--strict",))
    check(apply + b"fn loop(x:u64)->u64{apply(loop,x)}", [("recursive-call", b"loop")])
    check(apply + b"fn f()->u64{apply(imported,0)}", [], ("--strict",))
    check(b"fn f(cb:fn(u64)->u64)->u64{cb(mark())}fn mark()->u64 needs{stdout}{print(1);1}",
          [("missing-effect", b"mark")])
    # A callback shadows a builtin even in a labeled field initializer.
    check(b"record R(x:u64);fn f(write_error:fn(u64)->u64)->R needs{stdout}{R(x:write_error(1))}",
          [("unused-effect", b"stdout")], ("--strict", "--must-use"))
    check(b"enum E{Flag(bool)}fn f(g:fn()->u64)->E{E.Flag(g())}", [("variant-payload", b"Flag")])
    check(b"fn f(g:fn()->u64)->result{let n=try g();ok(n)}", [("invalid-try", b"try")])


def native_arrays():
    strict = ("--strict", "--must-use")
    for path in ("tests/native-arrays/window.oil", "tests/array-with/copy.oil"):
        check(Path(path).read_bytes(), [], strict)

    source = b'''const LAST:u64=1;
record R(value:u64);
fn apply(pair:[u64;2],f:fn(u64)->u64)->[u64;LAST+1]{
    [f([pair[0],pair[LAST],][0]),pair[0]]
}
fn keep(x:u64)->u64{x}
fn main()->unit needs{native,stdout,args}{
    let row:[u64;2]=apply([[cell(0),argc()][LAST],1,],keep);
    let v=R(value:[row[1],row[0]][0]);
    print(array_with(row,LAST,cell(v.value))[0])
}'''
    compiler_check(source, args=("--must-use", "--strict-borrows"))
    check(source, [], strict)
    # A literal is one argument. The callback that follows still gets checked.
    bad = source.replace(b"keep(x:u64)->u64{x}", b"keep(x:bool)->u64{0}")
    compiler_check(bad, "callback type mismatch")
    check(bad, [("callback-mismatch", b"keep")], strict)
    missing = source.replace(b"native,stdout,args", b"stdout,fs")
    rows = check(missing, [("unused-effect", b"fs"), ("missing-effect", b"cell"),
                           ("missing-effect", b"argc"), ("missing-effect", b"cell")], strict)["diagnostics"]
    assert [row["missing"] for row in rows[1:]] == [["native"], ["args"], ["native"]]

    # The element type is not a read. A same-named function retains its effects.
    check(b"fn get(u64:u64)->u64{let a:[u64;2]=[1,2];a[0]}", [("unused-parameter", b"u64")], strict)
    check(b"fn f()->u64{array_with(1)}fn array_with(n:u64)->u64 needs{args}{wrap_add(n,argc())}",
          [("missing-effect", b"array_with")], strict)
    check(b"fn f()->result{let v=try array_with([1,2],1,3);ok(v[0])}", [("invalid-try", b"try")])

    # Checked operations produce results even for constant indices.
    flags = ("--must-use", "--strict-borrows")
    for statement, token in [
        (b"let lost=array_get([1,2],0);", b"lost"),
        (b"let ignored=array_get([1,2],2);", b"ignored"),
        (b"let r=array_get([1,2],0);let _copy=(r);", b"_copy"),
        (b"array_get([1,2],0);", b"array_get"),
        (b"let ignored=array_set([1],18446744073709551615,0);", b"ignored"),
        (b"let r=array_set([1,2],0,42);let _copy=(r);", b"_copy"),
        (b"array_set([1,2],0,42);", b"array_set"),
    ]:
        src = b"fn main()->unit{" + statement + b"}"
        compiler_check(src, "discarded result (use it on every path or bind with let _discard_REASON)", flags)
        row, = check(src, [("discarded-result", token)], ("--context", "--must-use"))["diagnostics"]
        assert "related" not in row
    check(b"fn main()->unit{let lost=array_get([1,2],0);}", [("unused-result", b"lost")])
    check(b"fn main()->unit{let _discard_probe=array_get([1,2],0);}", [], strict)
    source = (b"enum Tag{Flag(bool)}fn f(i:u64)->Tag{match array_get([1,2],i){"
              b"ok(n){Tag.Flag(n)}err(e){Tag.Flag(e)}}}")
    rows = check(source, [("variant-payload", b"Flag")] * 2)["diagnostics"]
    assert all((row["expected"], row["actual"]) == ("bool", "u64") for row in rows)

    # The result occupies one argument between the array and the callback.
    source = b'''fn pick(a:[u64;2],i:u64)->result{let n=try array_get(a,i);array_get([n,3],0)}
fn apply(a:[u64;2],r:result,array_get:fn(u64)->u64)->u64{
    match r{ok(n){array_get(n)}err(e){a[0]}}
}
fn keep(n:u64)->u64{n}
fn main()->unit needs{native,stdin,stdout,args}{
    let _discard_probe=pick([0,1],0);
    print(apply([1,2],array_get([read_byte(),4],argc(),),keep))
}'''
    compiler_check(source, args=flags)
    check(source, [], strict)
    missing = source.replace(b"native,stdin,stdout,args", b"stdout,fs")
    rows = check(missing, [("unused-effect", b"fs"), ("missing-effect", b"read_byte"),
                           ("missing-effect", b"argc")], strict)["diagnostics"]
    assert [row["missing"] for row in rows[1:]] == [["native", "stdin"], ["args"]]

    # A forward declaration supplies its own return type and effects.
    check(b"fn main()->unit{let ignored=array_get(1);}fn array_get(n:u64)->u64 needs{args}{wrap_add(n,argc())}",
          [("missing-effect", b"array_get")], strict)
    check(b"fn f(array_get:fn(u64)->u64)->unit{let ignored=array_get(1);}", [], strict)


def checked_updates():
    strict = ("--strict", "--must-use")
    flags = ("--must-use", "--strict-borrows")
    check(b"fn main()->unit{let lost=array_set([1],0,2);}", [("unused-result", b"lost")])
    check(b"fn main()->unit{let _discard_probe=array_set([1],0,2);}", [], strict)

    # Count every operand in source order, including the replacement on a miss.
    source = b'''const WIDTH:u64=1+1;
fn emit(n:u64)->u64 needs{stdout}{print(n);n}
fn update()->result<[u64;(WIDTH)],u64> needs{native,stdin,stdout,args}{
    let r:result<[u64;WIDTH],u64>=array_set([0,read_byte()],argc(),emit(42),);
    let a=try r;
    array_set(a,18446744073709551615,emit(a[0]))
}
fn main()->unit needs{native,stdin,stdout,args}{
    match update(){ok(a){print(a[0])}err(e){print(e)}}
}'''
    compiler_check(source, args=flags)
    check(source, [], strict)
    missing = source.split(b"fn main", 1)[0].replace(b"native,stdin,stdout,args", b"fs")
    rows = check(missing, [("unused-effect", b"fs"), ("missing-effect", b"read_byte"),
                           ("missing-effect", b"argc"), ("missing-effect", b"emit"),
                           ("missing-effect", b"emit")], strict)["diagnostics"]
    assert [row["missing"] for row in rows[1:]] == [["native", "stdin"], ["args"], ["stdout"], ["stdout"]]

    # Even one word is an array. An alias, parameter or called function
    # must keep it distinct from the u64 error, in either arm order.
    head = (b"enum Tag{Flag(bool)}const N:u64=1;"
            b"fn change()->result<[u64;N],u64>{array_set([1],0,42)}")
    for subject in (b"array_set([1],0,42)", b"change()", b"r", b"alias", b"joined"):
        src = (head + b"fn probe(r:result<[u64;1],u64>)->Tag{let alias=change();"
               b"let joined=match Tag.Flag(true){Tag.Flag(b) if b{r} _{array_set([1],0,42)}};"
               b"match " + subject + b"{err(i){Tag.Flag(i)}ok(a){Tag.Flag(a)}}}")
        rows = check(src, [("variant-payload", b"Flag")] * 2, ("--only", "variant-payload"))["diagnostics"]
        assert [r["actual"] for r in rows] == ["u64", "array"]
    src = head + b"fn f()->result{let a=try change();let b=try a;ok(b)}"
    compiler_check(src + b"fn main()->unit{}", "try expects result", flags)
    check(src, [("invalid-try", b"try")])
    check(b"fn f(u64:u64)->unit{let _discard_test:result<[u64;1],u64>=array_set([1],0,2);}",
          [("unused-parameter", b"u64")], strict)

    # An eight-word argument is legal. The result tag needs a word too.
    upper = b"const N:u64=8;fn f(a:[u64;N])->result<[u64;N],u64>{array_set(a,0,1)}"
    compiler_check(upper + b"fn main()->unit{}", "invalid result payload type", flags)
    row, = check(upper, [("constant-range", b"N")])["diagnostics"]
    assert row["byte"] == upper.rindex(b"N")
    check(b"fn f()->unit{let _r:result<[u64;1-1],u64>=err(1);}", [("constant-range", b"1")])
    check(b"fn f(a:[u64;N])->result<[u64;N],u64>{array_set(a,0,1)}", [])
    # Sixteen argument words plus the separately accounted result tag.
    full = b'''fn replace(a:[u64;8],r:result<[u64;7],u64>,i:u64)->result<[u64;7],u64>{
    let b=try r;
    array_set(b,i,a[7])
}
fn main()->unit needs{stdout}{
    let a=[0,1,2,3,4,5,6,42];
    match replace(a,array_set([0,1,2,3,4,5,6],6,40),0){ok(b){print(b[0])}err(i){print(i)}}
}'''
    compiler_check(full, args=flags)
    check(full, [], strict)
    compiler_check(full.replace(b",i:u64)", b",i:u64,extra:u64)"), "too many argument slots", flags)
    for src, error in [
        (b"fn f(a:[u64;8])->unit{let r=array_set(a,0,1);}", "array_set result supports at most 7 elements"),
        (b"fn f()->result<[u64;1],u64>{array_set([1,2],0,1)}", "return type mismatch"),
        (b"fn f()->result<[u64;1],u64>{array_set([false],0,1)}", "array element must be u64"),
        (b"fn f()->result<[u64;1],u64>{array_set([1],false,1)}", "array index must be u64"),
        (b"fn f()->result<[u64;1],u64>{array_set([1],0,false)}", "array replacement type mismatch"),
    ]:
        compiler_check(src + b"fn main()->unit{}", error, flags)

    # A forward declaration wins even with exactly the builtin's arguments.
    helper = (b"fn main()->unit needs{args}{let ignored=array_set([1],0,2);}"
              b"fn array_set(a:[u64;1],i:u64,x:u64)->u64 needs{args}{if i==argc(){x}else{a[0]}}")
    compiler_check(helper, args=flags)
    check(helper, [], strict)

    # A private helper is visible only in the first file. The callback
    # shadows it, and only the builtin in the second file is a result.
    left, right = folder / "set-helper.oil", folder / "set-native.oil"
    left.write_bytes(b'''fn main()->unit{let ignored=array_set(1);let _v=via(keep);}
private fn array_set(n:u64)->u64 needs{args}{wrap_add(n,argc())}
fn via(array_set:fn(u64)->u64)->u64{array_set(0)}
fn keep(n:u64)->u64{n}''')
    right.write_bytes(b"fn update()->unit{let ignored=array_set([10],0,42);}")
    rows = check(b"", [("missing-effect", b"array_set"), ("discarded-result", b"ignored")],
                 ("--context", "--must-use", left, right))["diagnostics"]
    assert rows[0]["related"]["byte"] == left.read_bytes().index(b"array_set(n:")
    assert rows[1]["file"] == 1 and "related" not in rows[1]
    check(b"fn f(array_set:fn(u64)->u64)->unit{let ignored=array_set(1);}", [], strict)
    check(b"fn f(array_set:fn(u64)->u64)->unit{let ignored=array_set(1,2,3);}",
          [("callback-arguments", b"array_set")], strict)


def option_arrays():
    flags = ("--must-use", "--strict-borrows")
    strict = ("--strict", "--must-use")
    main = b"fn main()->unit{}"
    for scalar, literal in (("u64", "0"), ("bool", "false"), ("bytes", '""')):
        item = f"option<{scalar}>"
        for n in range(1, 5):
            a = f"[{item};N]"
            src = f"""const LAST:u64={n}-1;
const N:u64=LAST+1;
fn read(a:{a})->result<{item},u64>{{array_get(a,LAST)}}
fn pick()->{item}{{
    let a=[some({literal}),{"none," * (n - 1)}];
    let alias=(a);
    let b:{a}=array_with(alias,LAST,none,);
    b[LAST]
}}
fn empty()->result<{item},u64>{{array_get([none],0)}}""".encode()
            if n <= 3:
                src += f"""fn change(i:u64)->result<{a},u64>{{
    let a:{a}=[{"none," * n}];
    let r:result<[{item};(LAST+1)],u64>=array_set(a,i,pick());
    let copy=try r;
    ok(array_with(copy,LAST,a[0]))
}}
fn blank()->result<{a},u64>{{ok([{"none," * n}])}}""".encode()
            compiler_check(src + main, args=flags)
            check(src, [], strict)

        # Only some exposes the scalar. Check an inferred literal, a
        # projection, a checked read and its alias with a wrong variant.
        tag = "B" if scalar == "u64" else "N"
        for expr in (f"[some({literal}),none][0]", "a[0]", "array_with(a,0,none)[0]", "array_get(a,0)", "r"):
            read = expr in ("array_get(a,0)", "r")
            match = f"match {'x' if read else expr}{{none{{Tag.N(1)}}some(v){{Tag.{tag}(v)}}}}"
            if read:
                match = "match " + expr + "{err(k){Tag.N(k)}ok(x){" + match + "}}"
            if expr == "r":
                match = "let r=array_get(a,1);" + match
            src = f"""enum Tag{{N(u64),B(bool)}}
fn from()->[{item};2]{{[some({literal}),none]}}
fn f()->Tag{{let a=from();{match}}}""".encode()
            compiler_check(src + main, "variant payload type mismatch")
            row, = check(src, [("variant-payload", tag.encode())])["diagnostics"]
            assert row["actual"] == scalar

    head = b"fn f(a:[option<bool>;2])->result{"
    for call in (b"array_get(a,0)", b"array_set(a,0,none)"):
        src = head + b"let lost=" + call + b";ok(0)}"
        compiler_check(src + main, "discarded result (use it on every path or bind with let _discard_REASON)", flags)
        check(src, [("unused-result", b"lost")])
        check(src.replace(b"ok(0)", b"let alias=(lost);ok(0)"), [("discarded-result", b"alias")], strict)
        check(head + call + b";ok(0)}", [("discarded-result", call.split(b"(")[0])], strict)
    for expr in (b"a", b"array_with(a,1,none)", b"[a[0],none]", b"if true{a}else{a}",
                 b"match a[0]{some(x){a}none{a}}", b"fold i in range(1) with row=a{row}"):
        src = head + b"let b=" + expr + b";let r=array_get(b,0);let x=try r;let lost=x;ok(0)}"
        compiler_check(src + main, args=flags)
        check(src, [("discarded-option", b"lost")], strict)
    check(head + b"let b=try array_set(a,0,none);let lost=b[1];ok(0)}",
          [("discarded-option", b"lost")], strict)
    check(head + b"match array_set(a,0,none){ok(b){b[0];ok(0)}err(e){err(e)}}}",
          [("discarded-option", b"b")], strict)
    check(head + b"match array_get(a,0){err(e){err(e)}ok(v){ok(0)}}}",
          [("discarded-option", b"v")], strict)

    # Annotation names do not read a parameter, even around an inner
    # semicolon and a compact assignment. A local named none can be read.
    src = (b"fn f(option:u64,bytes:u64,u64:u64)->unit{let a:[option<bytes>;2]=[none,none];"
           b"let _discard_probe:result<[option<bytes>;2],u64>=array_set(a,0,none);}")
    compiler_check(src + main, args=flags)
    check(src, [("unused-parameter", name) for name in (b"option", b"bytes", b"u64")], strict)
    check(b"fn f(none:option<bool>)->option<bool>{[none][0]}", [], strict)
    check(b"fn f(a:[option<bytes>;MISSING])->result<option<bytes>,u64>{array_get(a,0)}", [], strict)
    # A contextual none in one arm agrees with the concrete payload in
    # the other. It cannot prove a mismatch in a partial bundle.
    src = (b"enum E{A(bool),B(u64)}fn f(e:E)->[option<bool>;1]{"
           b"match e{E.A(v){[some(v)]} _{[none]}}}")
    compiler_check(src + main, args=flags)
    check(src, [], strict)
    # Builtin and projected unsigned elements retain their original type.
    for value in (b"argc()", b"a[0]"):
        src = (b"enum Tag{B(bool)}fn f(a:[u64;1])->Tag needs{args}{match array_get([" + value +
               b"],0){ok(n){Tag.B(n)}err(i){Tag.B(false)}}}")
        row, = check(src, [("variant-payload", b"B")])["diagnostics"]
        assert row["actual"] == "u64"

    # The private helper returns a bare option. Its callback namesake is
    # pure, while the other file gets the checked native result.
    left, right = folder / "array-helper.oil", folder / "array-native.oil"
    left.write_bytes(b"private fn array_get()->option<bool> needs{args}{some(argc()==0)}"
                     b"fn f()->unit{let lost=array_get();}"
                     b"fn via(array_get:fn(u64)->u64)->u64{array_get(0)}")
    right.write_bytes(b"fn g(a:[option<bool>;1])->unit{let lost=array_get(a,0);}")
    rows = check(b"", [("discarded-option", b"lost"), ("missing-effect", b"array_get"),
                       ("discarded-result", b"lost")], ("--context", *strict, left, right))["diagnostics"]
    assert rows[0]["related"]["byte"] == left.read_bytes().index(b"array_get")
    assert rows[1]["missing"] == ["args"] and rows[2]["file"] == 1 and "related" not in rows[2]

    src = (b"fn emit()->u64 needs{stdout}{print(1);1}"
           b"fn f()->result<[option<u64>;2],u64>{array_set([some(read_byte()),none],argc(),some(emit()))}")
    rows = check(src, [("missing-effect", name) for name in (b"read_byte", b"argc", b"emit")], strict)["diagnostics"]
    assert [row["missing"] for row in rows] == [["native", "stdin"], ["args"], ["stdout"]]
    for src, error, code, word in [
        (b"fn f(a:[option<bytes>;2])->result<option<bool>,u64>{array_get(a,0)}",
         "return type mismatch", "option-payload", b"f"),
        (b"fn f()->result<[option<bool>;1],u64>{array_set([none],0,some(1))}",
         "array replacement type mismatch", "option-payload", b"f"),
        (b"fn f(a:[option<bool>;2])->result<[option<bool>;1],u64>{array_set(a,0,none)}",
         "return type mismatch", "option-payload", b"f"),
        (b"fn f()->option<u64>{[some(false),none][1]}", "return type mismatch", "option-payload", b"f"),
        (b"fn f()->[option<bool>;2]{[some(false),some(0)]}", "mixed array element types", "option-payload", b"some"),
        (head + b"let b=try array_set(a,0,none);let v:option<u64>=b[0];ok(0)}",
         "binding type mismatch", "option-payload", b"v"),
        (head + b"let v=try array_get(a,0);let x=try v;ok(x)}", "try expects result", "invalid-try", b"try"),
        (head + b"match a[0]{ok(v){ok(0)}err(i){err(i)}}}", "expected some or none", "option-arms", b"ok"),
        (head + b"match a[0]{some(a){ok(0)}none{ok(1)}}}", "shadowed binding", "shadowed-binding", b"a"),
        (b"const N:u64=5;fn f(a:[option<u64>;N])->unit{}",
         "option array length must be 1..4", "constant-range", b"N"),
        (b"fn f()->unit{let a:[option<bool>;1-1]=[none];}",
         "option array length must be 1..4", "constant-range", b"1"),
        (b"const N:u64=4;fn f()->result<[option<bytes>;N],u64>{err(0)}",
         "invalid result payload type", "constant-range", b"N"),
        (b"fn f(a:[option<u64>;4])->unit{let b=a;let _discard_probe=array_set(b,0,none);}",
         "array_set result supports at most 3 option elements", "constant-range", b"array_set"),
        (b"fn f(a:[option<bool>;2])->option<bool>{a[1+1]}", "array index out of bounds", "constant-range", b"["),
        (b"fn f(a:[option<u64>;1])->[option<u64>;1]{array_with(a,1,none)}",
         "array index out of bounds", "constant-range", b"array_with"),
    ]:
        compiler_check(src + main, error)
        check(src, [(code, word)])


def record_arrays():
    route = b"const STOPS:u64=1+2;record Route<T>(id:u64,stops:[option<T>;STOPS]);"
    box = b"record Box<T>(item:T);"
    main = b"fn main()->unit{}"
    flags = ("--must-use", "--strict-borrows")
    strict = ("--strict", "--must-use", "--require-labels")
    for scalar, literal in (("u64", "0"), ("bool", "false"), ("bytes", '""')):
        src = route + f"""
fn load()->result<Route<{scalar}>,u64>{{
    ok(Route(stops:[some({literal}),none,none],id:1))
}}
fn lookup(i:u64)->result<option<{scalar}>,u64>{{
    let reply:result<Route<{scalar}>,u64>=load();
    let r=try reply;
    let next=try array_set(r.stops,i,r.stops[0]);
    let copy=Route(stops:next,..r);
    array_get(copy.stops,i)
}}""".encode()
        compiler_check(src + main, args=flags)
        check(src, [], strict)

        # Prove the scalar actually reaches the some arm, including
        # when the receiver or the checked read comes from a call.
        tag = b"B" if scalar == "u64" else b"N"
        types = src.replace(b"fn load", b"enum Tag{N(u64),B(bool)}fn load")
        for expr in (b"r.stops[0]", b"(r).stops[0]", b"Route(id:2,..r).stops[0]",
                     b"Route(stops:r.stops,id:0).stops[0]", b"array_with(r.stops,1,none)[0]",
                     b"Route(stops:[none,none,none],..r).stops[0]",
                     f"Route(1,[none,some({literal}),none]).stops[0]".encode()):
            body = (b"fn f()->Tag{match load(){err(e){Tag.N(e)}ok(r){match " + expr +
                    b"{some(v){Tag." + tag + b"(v)}none{Tag.N(0)}}}}}")
            compiler_check(types + body + main, "variant payload type mismatch", flags)
            row, = check(types + body, [("variant-payload", tag)])["diagnostics"]
            assert row["actual"] == scalar

    # A joined result retains both specializations, even when the same
    # declaration appears on both sides and the error arm comes first.
    pair = b"result<Route<bool>,Route<bytes>>"
    head = route + b"enum Tag{N(u64)}fn f(input:" + pair + b")->Tag{"
    for expr in (b"input", b"if true{input}else{input}",
                 b"match ok(0){ok(n){input}err(e){input}}",
                 b"fold i in range(1) with a=input{a}"):
        src = (head + b"let reply=" + expr + b";let alias=reply;match alias{"
               b"err(b){match b.stops[0]{some(v){Tag.N(v)}none{Tag.N(0)}}}"
               b"ok(a){match array_get(a.stops,1){err(i){Tag.N(i)}"
               b"ok(x){match x{none{Tag.N(0)}some(v){Tag.N(v)}}}}}}}")
        rows = check(src, [("variant-payload", b"N")] * 2, ("--context",))["diagnostics"]
        assert [r["actual"] for r in rows] == ["bytes", "bool"]

    # The returned record outlives its pattern binding. Exercise the
    # highest slot of the error type and a second join after extraction.
    src = b"""record Quad<A,B,C,D>(a:A,b:B,c:C,items:[option<D>;1]);
enum Tag{N(u64)}
fn f(input:result<Quad<u64,bool,bytes,bytes>,Quad<u64,bool,bytes,bytes>>)->Tag{
    let p=if true{input}else{input};
    let r=match p{err(b){b}ok(a){a}};
    let copy=fold i in range(1) with q=r{Quad(a:q.a,..q)};
    match copy.items[0]{some(v){Tag.N(v)}none{Tag.N(0)}}
}"""
    compiler_check(src + main, "variant payload type mismatch", flags)
    row, = check(src, [("variant-payload", b"N")])["diagnostics"]
    assert row["actual"] == "bytes"

    sibling = (b"record Row<T>(items:[option<T>;2],value:T);"
               b"fn f()->option<u64>{Row([none,none],false).items[0]}")
    compiler_check(sibling + main, "return type mismatch", flags)
    check(sibling, [("option-payload", b"f")])
    # An unresolved producer or conflicting base leaves the scalar unknown.
    check(sibling.replace(b"[none,none]", b"[some(missing()),none]"), [])
    check(route + b"fn f(r:Route<bool>)->option<bytes>{Route(stops:[some(1),none,none],..r).stops[0]}", [])

    # Names inside either nested argument list are types, even when the
    # enclosing result ends in a compact assignment.
    src = (route + box + b"fn f(bool:u64,bytes:u64,u64:u64)->unit{"
           b"let _discard_probe:result<Route<bool>,Box<bytes>>=missing();"
           b"let _discard_other:result<Route<bool>,u64>=missing();}")
    check(src, [("unused-parameter", name) for name in (b"bool", b"bytes", b"u64")], strict)
    fields = b"record Plain(times:[u64;8],flags:[option<bool>;4]);"
    full = fields + b"fn first(r:Plain)->u64{r.times[0]}fn last(r:Plain)->option<bool>{r.flags[3]}"
    compiler_check(full + main, args=flags)
    check(full, [], strict)
    check(fields + b"fn f(r:Plain)->option<bytes>{r.flags[2]}", [("option-payload", b"f")])
    for body, code, at in [
        (b"fn f(r:Route<slice>)->unit{}", "option-payload", b"slice"),
        (b"fn f(r:Route<bool>)->option<u64>{r.stops[0]}", "option-payload", b"f"),
        (b"fn f(r:Route<bool>)->option<bool>{r.stops[3]}", "constant-range", b"["),
        (b"fn f(r:Route<u64>)->unit{let lost=r.stops[0];}", "discarded-option", b"lost"),
        (b"fn f(r:Route<u64>)->unit{let lost=array_get(r.stops,0);}", "discarded-result", b"lost"),
        (b"fn f(r:Route<u64>)->result{let x=try r.stops[0];ok(0)}", "invalid-try", b"try"),
        (b"fn f(r:Route<u64>)->unit{match r.stops[0]{ok(v){}err(i){}}}", "option-arms", b"ok"),
        (b"fn f(r:Route<bool>)->result<option<u64>,u64>{array_get(r.stops,0)}", "option-payload", b"f"),
        (b"fn f(r:Route<bool>)->Route<bool>{Route(stops:[none],..r)}", "option-payload", b"["),
        (b"fn f(r:result<Route<bytes>,u64>)->result{let a=try r;let x=try array_get(a.stops,0);"
         b"let y:option<bool>=x;match y{some(v){ok(0)}none{ok(1)}}}", "option-payload", b"y"),
    ]:
        check(route + body, [(code, at)], ("--must-use",))
    src = (box + b"enum Tag{N(u64)}fn f(r:result<Box<bool>,Box<bytes>>)->Tag{"
           b"match r{ok(v){Tag.N(v.item)}err(e){Tag.N(e.item)}}}")
    rows = check(src, [("variant-payload", b"N")] * 2)["diagnostics"]
    assert [r["actual"] for r in rows] == ["bool", "bytes"]


def records():
    # The reference compiler can also check snippets with no native main.
    def reference(source, error=None):
        compiler = os.environ.get("OIL_REFERENCE")
        if compiler:
            result = subprocess.run([compiler, "check", "-", "--json"], input=source,
                                    capture_output=True, timeout=10)
            report = json.loads(result.stdout)
            assert report["ok"] == (error is None) == (result.returncode == 0), report
            if error:
                assert report["diagnostics"][0]["code"] == error, report

    strict = ("--strict",)
    point = b"record Point(x:u64,y:u64[0..=10],on:bool);\n"
    body = b"""fn shift(p:Point)->Point{Point(p.x,p.y,p.on)}
fn update(p:Point,n:u64)->u64[0..=10]{
    let q:Point=fold i in range(n) with s=shift(p){Point(i,s.y,s.on)};
    let r:Point=if q.on{q}else{p};
    let y:u64[0..=10]=(if Point(1,2,true).on{shift(r)}else{q}).y;
    y
}
fn active(n:u64)->bool{fold i in range(n) with p=Point(1,3,true){Point(i,p.y,!p.on)}.on}
fn choose(r:result,p:Point)->u64{(match r{ok(n){Point(n,1,p.on)}err(e){p}}).x}
"""
    reference(point + body)
    check(point + body, [], strict)
    a, b = folder / "point.oil", folder / "use-point.oil"
    a.write_bytes(point)
    b.write_bytes(body)
    check(b"", [], ("--strict", a, b))

    for kind in (b"bytes", b"result", b"Point"):
        source = point + b"record Bad(n:u64,payload:" + kind + b");fn f()->unit{}"
        reference(source, "E002")
        row, = check(source, [("record-field-type", kind)], ("--context",))["diagnostics"]
        assert row["byte"] == source.rindex(kind)
        assert row["owner"]["byte"] == source.index(b"Bad") and "related" not in row
        check(source, [], ("--exclude", "record-field-type"))

    # Count only the arguments of the resolved constructor. Nested calls,
    # two-name fold headers and trailing commas add no extra arguments.
    make = b"fn make()->Point{Point("
    source = point + make + b"Point(1,2,true).x,if true{2}else{1},true,)}"
    reference(source)
    check(source, [], strict)
    source = point + b"fn read()->Point needs{stdin}{Point(fold row,n in lines() with last=0{n},2,true)}"
    reference(source)
    check(source, [], ("--only", "record-arity"))
    for args, count in [(b"", 0), (b"1,2", 2), (b"1,2,true,3", 4)]:
        body = make + args + b")}"
        reference(point + body, "E022")
        b.write_bytes(body)
        row, = check(b"", [("record-arity", b"Point")], ("--context", a, b))["diagnostics"]
        assert (row["expected"], row["actual"]) == (3, count)
        assert row["file"] == 1 and row["byte"] == body.rindex(b"Point")
        assert row["related"]["file"] == 0 and row["related"]["byte"] == point.index(b"Point")
        check(point + body, [], ("--exclude", "record-arity"))

    # A record alone does not make this library an application. A field
    # token reads neither a same-named parameter nor an unrelated local.
    source = point + b"fn f(p:Point,x:u64)->bool{let on=false;let q:Point=Point(0,2,true);let n=p.x;p.on}"
    reference(source)
    check(source, [])
    check(source, [("unused-parameter", b"x"), ("unused-binding", b"on"),
                   ("unused-binding", b"q"), ("unused-binding", b"n")], strict)
    # A label cannot read an identically named local, but the value
    # immediately after ':' can. This holds in partial bundles as well.
    body = (b"fn f(x:result,n:u64,y:u64)->Point{let on=true;"
            b"Point(x:n,y:y,on:false)}")
    for prefix in (point, b""):
        check(prefix + body, [("unused-parameter", b"x"), ("unused-binding", b"on")], strict)
        check(prefix + body, [("discarded-result", b"x")], ("--must-use",))
    check(point + b"fn f()->Point{let x=err(1);Point(x:0,on:true,y:2)}", [("unused-result", b"x")])
    check(point + b"fn f(n:u64)->Point{Point(x:n,y:2,on:n==n)}", [("self-comparison", b"==")], strict)
    check(point + b"fn f()->Point needs{native}{process_exit(1);Point(x:1,y:2,on:true)}", [], strict)
    check(point + b"fn f()->Point{Point(x:Point(x:1).x,y:0,on:true)}", [("record-arity", b"Point")])
    source = (point + b"fn main()->unit{let _p=Point(x:read(),y:cell(0),on:true);}"
              b"fn read()->u64 needs{stdout}{print(1);1}")
    check(source, [("missing-effect", b"read"), ("missing-effect", b"cell")], strict)
    source = point + b"fn f(p:Point)->Point{fold i in range(0) with p=p{p}}"
    reference(source, "E010")
    check(source, [("empty-range", b"0"), ("shadowed-binding", b"p")])

    # Only resolved constructors are pure. Eager argument calls retain effects.
    check(point + b"fn f()->Point needs{stdout}{Point(1,2,true)}", [("unused-effect", b"stdout")], strict)
    check(point + b"fn f()->Point needs{stdout}{Point(external(),2,true)}", [], strict)
    source = point + b"fn f()->Point{Point(read(),2,true)}fn read()->u64 needs{stdout}{print(1);1}"
    row, = check(source, [("missing-effect", b"read")], ("--context",))["diagnostics"]
    assert row["missing"] == ["stdout"] and row["related"]["byte"] == source.rindex(b"read")
    check(point + b"fn f()->Point needs{native}{process_exit(1);Point(0,1,false)}", [], strict)
    check(point + b"fn f()->Point needs{native}{process_exit(1);Point(cell(0),1,false)}",
          [("after-exit", b"Point")], strict)
    legacy = b"fn record(v:u64)->u64{v}fn Read()->u64{record(2)}fn main()->unit{let value=Read();}"
    compiler_check(legacy)
    check(legacy, [], strict)

    for operand in (b"p", b"q", b"Point(0,2,true)", b"p.x"):
        source = point + b"fn f(p:Point)->result{let q:Point=p;let x=try " + operand + b";ok(x)}"
        reference(source, "E020")
        check(source, [("invalid-try", b"try")])
    source = point + b"fn f()->Point{fold i in range(2) with s=Point(0,1,true){let x=try s;s}}"
    reference(source, "E020")
    check(source, [("invalid-try", b"try")])
    handler = b"fn h(n:u64,s:u64)->result{ok(n)}"
    prefix = point + handler + b"fn f(p:Point)->result{let q=p;let value=q.on;run(defer(h,1),"
    for operand in (b"p.on", b"q.on", b"value"):
        row, = check(prefix + operand + b")}", [("service-mismatch", b"run")])["diagnostics"]
        assert (row["expected"], row["actual"]) == ("u64", "bool")
    check(prefix + b"q.y)}", [])

    head = point + b"fn f(p:Point)->bool{"
    source = head + b"p.x%4>=4 || (p.x & 7)==8 || 1!=(p.x|7)}"
    reference(source)
    check(source, [("remainder-bound", b">="), ("impossible-mask", b"=="), ("impossible-mask", b"!=")])
    check(head + b"p.x%4>=3 || (p.x & 7)==6 || 15!=(p.x|7)}", [])
    source = head + b"p . x == p.x && 0>p.y || p.x<=18446744073709551615}"
    reference(source)
    doc = check(source, [("self-comparison", b"=="), ("unsigned-bound", b">"), ("unsigned-bound", b"<=")])
    revised = apply_fixes(source, doc)
    assert revised == head + b"true && false || true}"
    reference(revised)
    check(revised, [])
    for expr in (b"p.// keep\nx==p.x", b"p.x==p// keep\n.x"):
        row, = check(head + expr + b"}", [("self-comparison", b"==")])["diagnostics"]
        assert "fix" not in row
    a.write_bytes(head + b"p.")
    b.write_bytes(b"x==p.x}")
    row, = check(b"", [("self-comparison", b"==")], (a, b))["diagnostics"]
    assert "fix" not in row
    source = (point + b"fn make()->Point{Point(0,2,true)}fn f(p:Point,q:Point,x:u64)->bool{"
              b"p.x==q.x || p.x==x || x==p.x || p.x==p.y || make().x==make().x}")
    reference(source)
    check(source, [], strict)


def record_updates():
    point = b"record Point(x:u64,y:u64[0..=10],on:bool);"
    head = b"fn f(p:Point)->Point{"
    flags = ("--strict", "--must-use", "--require-labels")
    for expr in (b"Point(..p)", b"Point(. // between dots\n . p,)", b"Point(on:true,..(p))",
                 b"Point(y:1,on:false,x:2,..p,)", b"Point(y:p.y,..Point(x:3,..p))",
                 b"Point(x:Point(..p).x,..if p.on{p}else{Point(..p)})",
                 b"Point(x:fold row,n in lines() with last=0{n},..p)"):
        check(point + head + expr + b"}", [], flags)
    # A bare base reads a binding, even if every field is overridden.
    # A label cannot consume a same-named local, including in partial bundles.
    for prefix in (point, b""):
        check(prefix + head + b"let x=0;let q=p;Point(x:1,y:2,on:true,..q)}",
              [("unused-binding", b"x")], flags)
    check(point + head + b"Point(..f(p))}", [("recursive-call", b"f")], flags)
    check(point + head + b"Point(..outside(p))}", [], flags)
    check(point + head + b"Point(..Point(x:p.x))}", [("record-arity", b"Point")], flags)
    check(point + b"enum E{N(u64)}fn g(p:Point)->E{E.N(Point(..p).on)}",
          [("variant-payload", b"N")], flags)

    # Both forward calls are eager, even when the base contributes no fields.
    a, b = folder / "update.oil", folder / "values.oil"
    a.write_bytes(point + b"fn main()->unit{let _p=Point(on:true,y:1,x:read(),..make(),);}")
    b.write_bytes(b"fn read()->u64 needs{native}{cell(0)}"
                  b"fn make()->Point needs{stdout}{print(0);Point(x:1,on:true,y:2)}")
    rows = check(b"", [("missing-effect", b"read"), ("missing-effect", b"make")],
                 ("--context", *flags, a, b))["diagnostics"]
    assert [row["missing"] for row in rows] == [["native"], ["stdout"]]
    assert [row["related"]["file"] for row in rows] == [1, 1]
    a.write_bytes(a.read_bytes().replace(b"unit{", b"unit needs{native,stdout}{"))
    check(b"", [], (*flags, a, b))

    for args, token in [(b"..", b"."), (b".., ", b"."), (b"..()", b"."),
                        (b"..p,x:1", b"."), (b"..p,..p", b"."),
                        (b"x:1,x:2,..p", b"x"), (b"z:0,..p", b"z")]:
        check(point + head + b"Point(" + args + b")}", [("record-update", token)], ("--require-labels",))
    for args, token in [(b"1,..p", b"1"), (b"x:2,3,..p", b"3"), (b"1,y:2,on:true", b"Point"),
                        (b"x:1,2,true", b"Point")]:
        check(point + head + b"Point(" + args + b")}", [("mixed-record-arguments", token)], ("--require-labels",))
    check(point + head + b"Call(..p)}fn Call(p:Point)->Point{p}", [("record-update", b".")])
    check(point + head + b"Point(..p.x)}", [("record-update-base", b"Point")])
    wrong = point + point.replace(b"Point", b"Other") + b"fn f(p:Other)->Point{let q=p;Point(..(q),)}"
    row, = check(wrong, [("record-update-base", b"Point")], ("--context",))["diagnostics"]
    assert (row["expectedRecord"], row["actualRecord"]) == ("Point", "Other")
    assert row["related"]["byte"] == point.index(b"Point")
    check(wrong, [], ("--exclude", "record-update-base"))

    positional = ("positional-record", b"Point")
    source = point + head + b"Point(on:p.on,..Point(1,2,true,))}"
    for mode in ((), flags[:1], flags[1:2], flags[:2], ("--require-labels", "--exclude", "positional-record")):
        check(source, [], mode)
    for mode in (("--require-labels",), ("--only", "positional-record")):
        row, = check(source, [positional], ("--json", "--context", *mode))["diagnostics"]
        assert row["byte"] == source.rindex(b"Point") and row["related"]["byte"] == point.index(b"Point")
    for mode in permutations(flags):
        check(point + head + b"let ignored=err(1);Point(0,1,true)}",
              [("unused-parameter", b"p"), ("discarded-result", b"ignored"), positional], mode)
    # Skip unresolved calls, ordinary uppercase functions and qualified variants.
    check(b"enum E{Point(u64)}fn Point(x:u64)->E{E.Point(x)}fn f()->E{Point(other(1))}",
          [], ("--require-labels",))
    check(head + b"Point(1,2,true)}", [], ("--require-labels",))


def enums():
    example = Path(__file__).resolve().parents[1] / "examples" / "readings.oil"
    check(example.read_bytes(), [], ("--strict",))
    for command in COMMANDS:
        cpu = Path(command[-1]).name
        exe = folder / f"readings-{cpu}"
        subprocess.run([folder / "compiler", "build", example, "-o", exe, "--target", f"linux-{cpu}"],
                       check=True, timeout=10)
        assert subprocess.check_output([*command[:-1], exe], timeout=10) == b"12\n1\n"

    types = b"enum Reading{Count(u64),Flag(bool),}\nenum Level{Count(u64)}\n"
    main = b"fn main()->unit{}"
    head = b"fn make(r:Reading)->Reading{"
    a, b = folder / "readings.oil", folder / "use-readings.oil"
    a.write_bytes(types)
    for expr, rule, token, message, related in [
            (b"Reading(1)", "unqualified-variant", b"Reading", "expected qualified variant", b"Reading"),
            (b"Reading.New(0)", "unknown-variant", b"New", "unknown variant", b"Reading"),
            (b"Reading.Count()", "variant-arity", b"Count", "expected one variant payload", b"Count"),
            (b"Reading.Count(1,2)", "variant-arity", b"Count", "expected one variant payload", b"Count"),
            (b"Reading.Flag((1))", "variant-payload", b"Flag", "variant payload type mismatch", b"Flag"),
            (b"match r{Reading.Flag(x){r}}", "missing-arm", b"}", "missing match arm", b"Count"),
            (b"match r{Level.Count(n){r}}", "wrong-enum", b"Level", "wrong enum in match", b"Reading"),
            (b"match r{Reading.New(n){r}}", "unknown-variant", b"New", "unknown variant", b"Reading")]:
        body = head + expr + b"}" + main
        compiler_check(types + body, message)
        b.write_bytes(body)
        row, = check(b"", [(rule, token)], ("--context", a, b))["diagnostics"]
        assert row["file"] == 1 and row["owner"]["byte"] == body.index(b"make")
        assert row["related"]["file"] == 0 and row["related"]["byte"] == types.index(related)
        check(types + body, [], ("--exclude", rule))
        if rule == "variant-arity":
            assert (row["expected"], row["actual"]) == (1, 0 if b"()" in expr else 2)
        if rule == "variant-payload":
            assert (row["expected"], row["actual"]) == ("bool", "u64")

    src = types + head + b"match r{Reading.Count(n){r}Reading.Count(k){r}}}" + main
    compiler_check(src, "duplicate match arm")
    row, = check(src, [("duplicate-arm", b"Count")], ("--context",))["diagnostics"]
    assert row["byte"] == src.index(b"Count(k)") and row["related"]["byte"] == src.index(b"Count(n)")
    check(types + head + b"match r{}}", [("missing-arm", b"}")])
    check(types + head + b"let s=(r);match s{Level.Count(n){r}}}", [("wrong-enum", b"Level")])
    check(types + head + b"match Reading.Count(1){Level.Count(n){r}}}", [("wrong-enum", b"Level")])
    check(types + head + b"Reading.Count(external(1,2),)}", [])
    check(types + head + b"Reading.Flag(r)}", [("variant-payload", b"Flag")])
    row, = check(types + head + b"Reading.Flag(ok(1))}", [("variant-payload", b"Flag")],
                 ("--only", "variant-payload"))["diagnostics"]
    assert (row["expected"], row["actual"]) == ("bool", "result")
    check(types + head + b"Reading.Flag(Reading.Count(2))}", [("variant-payload", b"Flag")])
    check(types + head + b"Reading.Count(1,)}", [])
    check(types + b"fn f()->Reading{Reading.Count(read())}fn read()->u64 needs{stdout}{print(0);1}",
          [("missing-effect", b"read")])
    check(types + b"fn f()->unit{let copy=Reading.Count(3);}", [("unused-binding", b"copy")], ("--strict",))
    check(types + b"fn f()->result{let x=try Reading.Count(2);ok(x)}", [("invalid-try", b"try")])
    check(types + b"fn f()->Reading needs{native}{process_exit(2);Reading.Count(0)}", [])
    check(types + b"fn f()->Reading needs{native}{process_exit(2);Reading.Count(cell(0))}",
          [("after-exit", b"Reading")])

    # Arm locals have payload types and do not leak into adjacent arms.
    src = types + b"fn f(r:Reading,n:u64)->u64{match r{Reading.Count(n){n}Reading.Flag(on){n}}}"
    compiler_check(src + main, "shadowed binding")
    check(src, [("shadowed-binding", b"n")], ("--strict",))
    check(types + b"fn f(r:Reading)->Reading{match r{Reading.Count(n){Reading.Flag(n)}Reading.Flag(n){r}}}",
          [("variant-payload", b"Flag")])
    service = b"fn h(x:u64,b:bool)->result{ok(1)}fn f(r:Reading)->result{match r{"
    check(types + service + b"Reading.Count(n){run(defer(h,1),n)}Reading.Flag(n){run(defer(h,1),n)}}}",
          [("service-mismatch", b"run")])
    # An uppercase binding can shadow a qualifier. An unresolved module
    # cannot supply enough evidence to infer payload types or coverage.
    check(types + b"record Point(Count:u64);fn f(Reading:Point)->u64{Reading.Count}", [], ("--strict",))
    check(b"fn f(r:External)->u64{match r{External.Tag(n){n}}}", [], ("--strict",))
    check(b"fn enum(n:u64)->u64{n}fn f()->u64{enum(0)}", [], ("--strict",))

    start = types + b"fn f(r:Reading)->unit{let dropped=match r{Reading.Count(n){ok(1)}"
    check(start + b"Reading.Flag(n){err(2)}};}", [("unused-result", b"dropped")])
    check(start + b"Reading.Flag(n){unknown()}};}", [])
    check(start + b"};}", [("missing-arm", b"}")])
    src = types + b"fn f(r:Reading)->unit needs{native,stdout}{match r{Reading.Count(n){process_exit(n)}"
    check(src + b"Reading.Flag(n){process_exit(0)}};print(1)}", [("after-exit", b"print")])
    check(src + b"Reading.Flag(n){print(0)}};print(1)}", [])
    check(src + b"};print(1)}", [("missing-arm", b"}")])
    # The outer summary must survive a nested exhaustive match.
    eight = b"enum E{" + b",".join(f"V{i}(u64)".encode() for i in range(8)) + b"}"
    arms = b"".join(f"E.V{i}(n){{ok(0)}}".encode() for i in reversed(range(8)))
    nested = b"match e{" + arms.replace(b"(n)", b"(m)") + b"}"
    src = eight + b"fn f(e:E)->unit{let dropped=match e{" + arms.replace(b"ok(0)", nested, 1) + b"};}"
    compiler_check(src + main)
    check(src, [("unused-result", b"dropped")])


def native_syntax():
    mode = ("--strict", "--must-use")
    root = Path("tools/oindex/examples/readings")
    paths = [root / "library.oil", root / "main.oil"]
    for compiler in COMPILERS:
        subprocess.run([*compiler, "check", "--checked", *paths], check=True, timeout=10)
    check(b"", [], (*mode, *paths))
    for directory in ("native-enums/pass", "native-cleanup", "native-interpolation"):
        for path in sorted((Path("tests") / directory).glob("*.oil")):
            source = path.read_bytes()
            compiler_check(source, args=("--checked",))
            # Left is an intentionally unused function sharing a tag's spelling.
            check(source, [("unused-function", b"Left")] if path.name == "graph.oil" else [], mode)

    types = (b"record Stop(n:u64);record Other(n:u64);"
             b"enum Reading<Data,Problem>{Missing,Found(Data),Fault(Problem),Closed}")
    make = types + b"fn make()->Reading<Stop,bytes>{"
    main = b"fn main()->unit{}"
    for expr, token, expected, actual in [
        (b"Reading.Missing()", b"Missing", 0, 0),
        (b"Reading<Stop,bytes>::Closed(1)", b"Closed", 0, 1),
        (b"Reading.Found", b"Found", 1, 0),
    ]:
        src = make + expr + b"}" + main
        compiler_check(src, "expected one variant payload" if expected else "variant takes no payload")
        row, = check(src, [("variant-arity", token)], ("--context",))["diagnostics"]
        assert (row["expected"], row["actual"]) == (expected, actual)
        assert row["related"]["byte"] == types.index(token)
    for expr in (b"Reading.Found(Other(2))", b"Reading<Stop,bytes>::Found(Other(2))"):
        src = make + expr + b"}" + main
        compiler_check(src, "variant payload type mismatch")
        row, = check(src, [("variant-payload", b"Found")], ("--context",))["diagnostics"]
        assert (row["expectedRecord"], row["actualRecord"]) == ("Stop", "Other")
    check(make + b"Reading<Stop,u64>.Closed}", [("wrong-enum", b"Reading")])
    check(make + b"Reading<Stop,bytes>::Unknown}", [("unknown-variant", b"Unknown")], ("--context",))
    check(make + b"let r:Reading<Stop,bytes>=Reading::Fault(9);r}", [("variant-payload", b"Fault")])
    check(types + b"fn f()->result<Reading<Stop,bytes>,u64>{ok(Reading.Fault(false))}",
          [("variant-payload", b"Fault")])
    check(types + b"fn f(r:Reading<Stop,bytes>)->unit{}fn g()->unit{f(Reading.Found(1))}",
          [("variant-payload", b"Found")])

    head = types + b"fn f(r:Reading<Stop,bytes>)->u64{match r{"
    check(head + b"Reading<Stop,u64>::Missing{2}_{1}}}", [("wrong-enum", b"Reading")])
    check(head + b"Reading.Missing if true{1}Reading.Missing{2}Reading.Closed{3}}}", [("missing-arm", b"}")])
    check(head + b"Reading.Closed{0}Reading<Stop,bytes>::Closed if true{1}_{3}}}",
          [("duplicate-arm", b"Closed")])
    check(head + b"Reading.Missing{0}_{0}}}", [("redundant-enum-arm", b"Missing")], mode)
    check(head + b"Reading.Missing if true{0}_{0}}}", [], mode)
    check(head + b"Reading.Missing{0}_{true}}}", [("match-arm-type", b"_")])
    check(head + b"Reading.Missing if argc()==0{1}_{0}}}", [("missing-effect", b"argc")])
    check(head + b"Reading.Found(r) if r.n>0{r.n}_{0}}}", [("shadowed-binding", b"r")])

    # Carry complete instances through typed results, aliases, branches,
    # and a constructor inferred from one payload.
    decl = types + b"enum Tag<T>{Value(T),Empty}enum Expected{Bool(bool)}"
    for setup in [
        b"fn use_it(r:Reading<Stop,bytes>)->Expected{let a=r;",
        b"fn use_it(r:Reading<Stop,bytes>)->Expected{let a=if true{r}else{Reading.Missing};",
        b"fn use_it(r:result<Reading<Stop,bytes>,u64>)->result<Expected,u64>{let a=try r;",
    ]:
        body = b"match a{Reading.Found(s){Expected.Bool(s)}Reading.Fault(p){Expected.Bool(p)}_{Expected.Bool(false)}}"
        src = decl + setup + (b"ok(" + body + b")" if b"try r" in setup else body) + b"}"
        rows = check(src, [("variant-payload", b"Bool")] * 2)["diagnostics"]
        assert [r["actual"] for r in rows] == ["record", "bytes"]
    check(decl + b"fn f()->Expected{let t=Tag.Value(1);match t{Tag.Value(n){Expected.Bool(n)}_{Expected.Bool(false)}}}",
          [("variant-payload", b"Bool")])
    status = (b"enum State{Busy,Free}fn take(r:result)->u64{match r{ok(n){n}err(e){e}}}"
              b"fn f(s:State,r:result)->u64{match s{State.Busy if take(r)>0{1}State.Free if take(r)>0{2}_{0}}}")
    compiler_check(status + main, args=("--checked",))
    check(status, [], mode)
    check(status.replace(b"State.Free if take(r)>0", b"State.Free if false"), [("discarded-result", b"r")], mode)

    # The same generic error can occur at separate annotation tokens.
    handlers = b'''enum Failure<T>{Bad(T),Unknown}
fn read(n:u64,s:u64)->result<u64,Failure<bytes>>{err(Failure.Bad("err"))}
fn retry(e:Failure<bytes>,s:u64)->result<u64,Failure<bytes>>{
    match e{Failure.Bad(t){ok(len(t))} Failure.Unknown{ok(0)}}
}
fn main()->unit needs{stdout}{
    match run(recover(defer(read,42),retry),1){ok(x){print(x)}err(e){print(0)}}
}'''
    compiler_check(handlers, args=("--checked",))
    check(handlers, [], mode)
    check(handlers.replace(b"e:Failure<bytes>", b"e:Failure<bool>"), [("invalid-handler", b"retry")])
    other = handlers.replace(b"Failure<bytes>", b"Failure<bool>", 1).replace(b'Bad("err")', b'Bad(true)')
    check(other, [("invalid-handler", b"retry")])

    # A registration reads its arguments, never a binding named on_exit.
    cleanup = b"fn finish(n:u64)->unit needs{stdout}{print(n)}"
    src = cleanup + b"fn f()->unit{let on_exit=0;on_exit finish(argc());}"
    rows = check(src, [("unused-binding", b"on_exit"), ("missing-effect", b"finish"),
                       ("missing-effect", b"argc")], ("--context", *mode))["diagnostics"]
    assert rows[1]["related"]["byte"] == src.index(b"finish")
    assert [row["missing"] for row in rows[1:]] == [["stdout"], ["args"]]
    check(b"fn on_exit()->u64{1}fn f()->u64{on_exit()}", [], mode)
    check(b"fn g()->u64{1}fn f()->unit{on_exit g();}", [("invalid-cleanup", b"g")])
    check(b"fn f(g:fn()->unit)->unit{on_exit g();}", [("invalid-cleanup", b"g")])
    check(b"fn f()->unit{on_exit outside();}", [])

    src = (b"fn format(n:u64)->u64 needs{args}{wrap_add(n,argc())}"
           b'fn f()->result<bytes,u64>{format(0,8,f"{{literal}} {format(2)}",)}')
    rows = check(src, [("missing-effect", b"format")] * 2, ("--context",))["diagnostics"]
    assert [row["missing"] for row in rows] == [["native", "stdout"], ["args"]]
    assert "related" not in rows[0] and rows[1]["related"]["byte"] == src.index(b"format")
    for name in (b"print", b"write"):
        shadowed = b"fn show(" + name + b":fn(u64)->unit)->unit{" + name + b"(1);" + name + b'(f"{2}")}'
        row, = check(shadowed, [("missing-effect", name)], mode)["diagnostics"]
        assert row["missing"] == ["stdout"] and row["byte"] == shadowed.rindex(name)
    fmt = b'fn f()->unit needs{native,stdout}{let x=format(0,8,f"ok");}'
    check(fmt, [("unused-result", b"x")])
    check(fmt, [("discarded-result", b"x")], mode)
    check(fmt.replace(b"ok", b"{try 42}"), [("invalid-try", b"try")], ("--only", "invalid-try"))
    text = (b'enum T{Count(u64)}fn f()->result needs{native,stdout}{let t=try format(0,8,f"ok");'
            b'let _x=T.Count(t);ok(0)}')
    row, = check(text, [("variant-payload", b"Count")])["diagnostics"]
    assert row["actual"] == "bytes"


def guarded_arms():
    # A guard can narrow the value used by its body. Coverage still
    # requires an unconditional arm, and later guards are duplicates.
    root = Path(__file__).resolve().parents[3] / "tests/match-guards"
    for path in sorted((root / "pass").glob("*.oil")):
        check(path.read_bytes(), [], ("--strict",))
    for name, rule, token in [
        ("after-coverage", "duplicate-arm", b"Flag"),
        ("after-fallback", "duplicate-arm", b"Number"),
        ("duplicate", "duplicate-arm", b"Number"),
        ("guard-only", "missing-arm", b"}"),
        ("guard-effect", "missing-effect", b"cell"),
        ("body-effect", "missing-effect", b"print"),
        ("shadow", "shadowed-binding", b"b"),
    ]:
        source = (root / f"fail/{name}.oil").read_bytes()
        row, = check(source, [(rule, token)], ("--context",))["diagnostics"]
        if name == "duplicate":
            assert row["related"]["byte"] == source.index(b"Number(n) {}")
        if name == "guard-effect":
            assert row["missing"] == ["native"]

    # Payload types are live throughout the guard and body, but end before
    # the next arm, even when a nested match appears in the guard.
    types = b"enum E{B(bool),N(u64)}fn accept(e:E)->bool{true}"
    src = (types + b"fn f(e:E)->E{match e{E.B(x) if match e{E.N(z){accept(E.N(x))}E.B(y){y}}"
           b"{E.N(x)}E.N(x){E.N(x)}E.B(x){E.B(x)}}}")
    rows = check(src, [("variant-payload", b"N")] * 2)["diagnostics"]
    assert all(row["actual"] == "bool" for row in rows)
    src = (b"record P(on:bool);enum Event{Point(P),N(u64)}"
           b"fn f(e:Event)->unit{match e{Event.Point(p) if match Event.N(p.on){"
           b"Event.N(n){true}Event.Point(other){false}}{}Event.Point(p){}Event.N(n){}}}")
    check(src, [("variant-payload", b"N")])
    flow = (b"enum E{N(u64)}fn f(e:E)->unit needs{native,stdout}{match e{"
            b"E.N(n) if n==0{print(n)}E.N(n){process_exit(n)}};print(2)}")
    check(flow, [])
    check(flow.replace(b"print(n)", b"process_exit(n)"), [("after-exit", b"print")])
    result = b"enum E{N(u64)}fn f(e:E)->unit{let lost=match e{E.N(n) if n==0{ok(n)}E.N(n){err(n)}};}"
    check(result, [("unused-result", b"lost")])
    check(result.replace(b"ok(n)", b"external(n)"), [])


def wildcard_arms():
    root = Path("tests/wildcards")
    mode = ("--must-use",)
    for path in sorted((root / "pass").glob("*.oil")):
        source = path.read_bytes()
        compiler_check(source)
        check(source, [], ("--strict", *mode))
    errors = dict(line.split("\t") for line in (root / "fail/expected.tsv").read_text().splitlines())
    for name in ("complete-result", "duplicate", "guard-after", "guarded", "misplaced", "option-only",
                 "option", "payload", "result", "typed-result", "unreachable", "type", "incomplete", "effect"):
        file = root / f"fail/{name}.oil"
        compiler_check(file.read_bytes(), errors[file.name])
        expected = {"unreachable": ("unreachable-wildcard", b"_"), "type": ("match-arm-type", b"_"),
                    "incomplete": ("missing-arm", b"}"), "effect": ("missing-effect", b"print")}
        check(file.read_bytes(), [expected.get(name, ("invalid-wildcard", b"_"))])

    enum = b"enum E{A(u64),B(bool)}"
    take = b"fn take(r:result)->u64{match r{ok(n){n}err(e){e}}}"
    main = b"fn main()->unit{}"
    message = "discarded result (use it on every path or bind with let _discard_REASON)"
    # The fallback neither reads nor shadows an outer _. Inside the
    # body the same spelling is still a normal local reference.
    unread = enum + take + b"fn f(e:E)->u64{let _=ok(1);match e{_{1}}}" + main
    compiler_check(unread, message, mode)
    check(unread, [("discarded-result", b"_")], mode)
    used = unread.replace(b"_{1}", b"_{take(_)}")
    compiler_check(used, args=mode)
    check(used, [], mode)
    check(enum + b"fn f(e:E)->E{let _=true;match e{_{E.B(_)}}}", [])
    check(enum + b"fn f(e:E)->E{match e{E.A(_){E.B(_)}_{E.B(false)}}}", [("variant-payload", b"B")])
    check(enum + b"fn f(e:E)->E{match e{E.A(n) if n>0{e}_{E.B(n)}}}", [])

    prefix = enum + b"fn f(e:E)->unit{let lost=match e{"
    check(prefix + b"_{ok(1)}};}", [("unused-result", b"lost")])
    check(prefix + b"E.A(n) if n>0{ok(n)}_{err(0)}};}", [("discarded-result", b"lost")], mode)
    check(prefix + b"E.A(n){ok(n)}_{unknown()}};}", [], mode)
    check(prefix + b"E.A(n){some(n)}_{some(0)}};}", [("discarded-option", b"lost")], mode)
    check(prefix + b"E.A(n){ok(n)}E.B(b){ok(0)}_{ok(1)}};}", [("unreachable-wildcard", b"_")], mode)
    check(b"fn f(e:External)->unit{let lost=match e{_{ok(0)}};}", [], mode)
    check(enum + b"fn f(e:E)->result{let x=try match e{_{1}};ok(x)}", [("invalid-try", b"try")])
    check(enum + b"fn f(e:E)->E{let x=match e{E.A(n){n}_{0}};E.B(x)}", [("variant-payload", b"B")])
    check(enum + b"fn f(e:E)->E{let x=match e{E.A(n){n}_{unknown()}};E.B(x)}", [])
    check(enum + b"fn f(e:E)->E{let x=match e{_{1}}==match e{_{2}};E.B(x)}", [])
    typed = (enum + b"fn fetch()->result<bool,bytes>{ok(true)}"
             b"fn f(e:E)->result{let r=match e{E.A(n){fetch()}_{match e{_{fetch()}}}};"
             b"let flag=try r;let _v=E.A(flag);ok(0)}")
    hit, = check(typed, [("variant-payload", b"A")])["diagnostics"]
    assert hit["actual"] == "bool"
    flow = enum + b"fn f(e:E)->unit needs{native,stdout}{match e{E.A(n)if n>0{process_exit(n)}"
    check(flow + b"_{process_exit(1)}};print(2)}", [("after-exit", b"print")])
    check(flow + b"_{print(1)}};print(2)}", [])

    # Compare only complete literal bodies. Removing a guard, an effect
    # or the subject evaluation would change a valid program.
    head = enum + b"fn f(e:E)->u64{match e{"
    same = head + b"E.A(n){(1)}_{1}}}" + main
    compiler_check(same)
    check(same, [])
    row, = check(same, [("redundant-enum-arm", b"A")], ("--context", *mode))["diagnostics"]
    assert "fix" not in row and row["related"]["byte"] == same.index(b"_{1}")
    for arm in (b"E.A(n){n}", b"E.A(n){0}", b"E.A(n) if n>0{1}", b"E.A(n){let x=n;1}"):
        src = head + arm + b"_{1}}}" + main
        compiler_check(src)
        check(src, [], mode)
    effect = (enum + b"fn log()->bool needs{stdout}{print(1);true}"
              b"fn f(e:E)->u64 needs{stdout}{match e{E.A(n) if log(){1}_{1}}}" + main)
    compiler_check(effect)
    check(effect, [], mode)

    # Check all 32 combinations from the compiler's wildcard path suite.
    # A skipped tag enters the fallback without running another tag's guards.
    for mask in range(32):
        arms = b""
        for tag, bit in ((b"A", 2), (b"B", 4)):
            if tag == b"B" and not mask & 1:
                continue
            guard = b"take(status)" if mask & bit else b"n"
            value = b"take(status)" if mask & 8 else b"n"
            arms += b"E." + tag + b"(n) if " + guard + b">0{" + value + b"}"
        fallback = b"take(status)" if mask & 16 else b"0"
        src = (b"enum E{A(u64),B(u64)}" + take + b"fn pick(e:E,status:result)->u64{match e{" +
               arms + b"_{" + fallback + b"}}}" + main)
        all_guards = mask & 2 and (not mask & 1 or mask & 4)
        used = (all_guards or mask & 8) and ((mask & 1 and all_guards) or mask & 16)
        compiler_check(src, None if used else message, mode)
        check(src, [] if used else [("discarded-result", b"status")], mode)


def enum_payloads():
    types = (b"record Point(x:u64);record Other(x:u64);"
             b"enum Event{Move(Point),Data(bytes),Region(slice),Count(u64),Flag(bool)}")
    arms = (b"fn f(e:Event)->Event{match e{Event.Move(p){Event.Count(p.x)}"
            b"Event.Data(s){Event.Data(s)}Event.Region(s){Event.Region(s)}"
            b"Event.Count(n){Event.Move(Point(n))}Event.Flag(b){Event.Flag(b)}}}")
    check(types + arms, [], ("--strict",))
    # Recover the field type through a pattern, and keep each arm's s local.
    bad = arms.replace(b"Count(p.x)", b"Flag(p.x)").replace(b"Region(s)}", b"Data(s)}")
    rows = check(types + bad, [("variant-payload", b"Flag"), ("variant-payload", b"Data")])["diagnostics"]
    assert [(row["expected"], row["actual"]) for row in rows] == [("bool", "u64"), ("bytes", "slice")]

    head = types + b"fn make(p:Point,s:slice)->Event{"
    for expr in (b"Move(p)", b"Move(Point(1))", b'Data("hi")', b"Region(s)"):
        check(head + b"Event." + expr + b"}", [])
    for expr, expected, actual in [(b"Move(1)", "record", "u64"), (b"Data(p)", "bytes", "record"),
                                   (b'Region("hi")', "slice", "bytes")]:
        key = expr.split(b"(")[0]
        row, = check(head + b"Event." + expr + b"}", [("variant-payload", key)], ("--context",))["diagnostics"]
        assert (row["expected"], row["actual"]) == (expected, actual)
        assert row["related"]["byte"] == types.index(key)
    # Identical record fields do not make nominal types interchangeable.
    row, = check(head + b"let q=Other(1);Event.Move(q)}", [("variant-payload", b"Move")])["diagnostics"]
    assert (row["expectedRecord"], row["actualRecord"]) == ("Point", "Other")


def handles():
    head = b"fn f(fd:u64,other:u64)->unit needs{native,local,network}{"
    only = ("--context", "--only", "stale-handle")
    for call in (b"local_accept(fd)", b"local_try_accept((fd))", b"local_read(fd,0,1)",
                 b"local_write(fd,0,1)", b"local_wait(fd,0)", b"loopback_port(fd)", b"local_close(fd)"):
        source = head + b"let a=fd;let b=(a);let _c:result=(local_close(b));let _d=" + call + b";}"
        check(source, [])
        row, = check(source, [("stale-handle", b"fd")], only)["diagnostics"]
        assert row["byte"] == source.rindex(b"fd")
        assert row["related"]["byte"] == source.index(b"b));")
        compiler_check(source + b"fn main()->unit{}")
    close = b"let _c=local_close(fd);"
    use = b"let _v=local_wait(fd,0);"
    source = head + close + b"let alias=fd;let _d=local_close(alias);" + use + b"}"
    rows = check(source, [("stale-handle", b"alias"), ("stale-handle", b"fd")], only)["diagnostics"]
    assert {row["related"]["byte"] for row in rows} == {source.index(b"fd);")}
    # Each arm sees the incoming close. The scrutinee is eager, even on error.
    branch = b"match local_close(fd){ok(n){" + use + b"}err(e){" + use + b"}};"
    check(head + branch + use + b"}", [("stale-handle", b"fd")] * 3, only)
    for assign in (b">=", b"> = "):
        src = (head + b"let _r:result<[u64;(1+1)],u64" + assign +
               b"match local_close(fd){ok(n){array_set([0,1],0,n)}err(e){err(e)}};" + use + b"}")
        compiler_check(src + b"fn main()->unit{}")
        check(src, [("stale-handle", b"fd")], only)
    check(head + b"if true{" + close + use + b"}else{" + use + b"};" + use + b"}",
          [("stale-handle", b"fd")], only)
    for body in [close + b"let fd=other;" + use, close + b"let _r=local_wait(other,0);",
                 b"for i in range(4){" + close + b"};" + use, b"let _r=local_close(cell(0));" + use,
                 b"if false && match local_close(fd){ok(n){true}err(e){false}}{};" + use,
                 b"if true{let q=fd;let _r=local_close(q);};let q=other;let _r=local_wait(q,0);"]:
        check(head + body + b"}", [], only)
    check(b"fn local_close(x:u64)->result{ok(0)}" + head + close + use + b"}", [], only)
    # Exercise the highest mask bit with 64 live bindings.
    slots = b"".join(f"let v{i}={i};".encode() for i in range(64))
    check(b"fn f()->unit{" + slots + b"match local_close(v63){ok(a){}err(e){}};local_wait(v63,0)}",
          [], only)  # The compiler's live-slot limit is exceeded in the arms.
    check(b"fn f()->unit{" + slots + b"local_close(v63);local_wait(v63,0)}",
          [("stale-handle", b"v63")], only)


    # Independently confirm what the second close does on a real handle.
    probe = folder / "stale.oil"
    probe.write_bytes(b"""
fn main()->unit needs{local,stdout,args}{
    match local_listen(arg(0)){
        ok(fd){
            let alias=fd;
            match local_close(fd){
                ok(n){match local_close(alias){ok(m){print("unexpected")}err(e){print(e)}}}
                err(e){print("first close failed")}
            }
        }
        err(e){print("listen failed")}
    }
}
""")
    check(probe.read_bytes(), [("stale-handle", b"alias")], only)
    for command in COMMANDS:
        cpu = Path(command[-1]).name
        exe = folder / f"stale-{cpu}"
        subprocess.run([folder / "compiler", "build", probe, "-o", exe, "--target", f"linux-{cpu}"],
                       check=True, timeout=10)
        output = subprocess.check_output([*command[:-1], exe, f"{cpu}.sock"], cwd=folder, timeout=10)
        assert output == b"9\n", output


def result_branches():
    head = b"fn read()->result{ok(1)}fn f(x:bool,r:result)->unit{let dropped="
    tail = b";}fn main()->unit{}"
    for expr in [
            b"(r)", b"if x{read()}else{r}", b"if x{let a=read();a}else{err(1)}",
            b"match r{ok(n){ok(n)}err(e){err(e)}}",
            b"if x{if x{ok(0)}else{r}}else{match read(){ok(n){r}err(e){err(e)}}}",
            b"match r{ok(n){let a=ok(n);(a)}err(e){if x{read()}else{err(e)}}}",
            b"fold i in range(3)with acc=r{acc}",
            b"fold i in range(2)with acc=(if x{r}else{ok(0)}){if x{acc}else{read()}}",
            b"fold i in range(2)with acc=read(){match acc{ok(v){acc}err(e){err(e)}}}"]:
        source = head + expr + tail
        compiler_check(source)
        check(source, [("unused-result", b"dropped")])
        check(head + expr + b";match dropped{ok(v){}err(e){}}}" + b"fn main()->unit{}", [])
    for expr in [b"if x{read()}else{unknown()}", b"if x{unknown()}else{err(1)}",
                 b"match r{ok(v){v}err(e){e}}", b"fold i in range(3)with acc=0{acc}",
                 b"fold i in range(3)with acc=read(){unknown()}",
                 b"if x{let a=read();match a{ok(n){n}err(e){e}}}else{0}",
                 b"if x{let r=1;r}else{read()}"]:
        check(head + expr + tail, [], ("--only", "unused-result"))
    for op in [b"if x{write_error(\"log\")}else{write_error(\"err\")}",
               b"match r{ok(v){write_error(\"ok\")}err(e){write_error(\"err\")}}"]:
        source = head.replace(b"->unit{", b"->unit needs{stderr}{") + op + tail
        compiler_check(source)
        check(source, [])
        check(source, [("unchecked-diagnostic", b"dropped")], ("--only", "unchecked-diagnostic"))
    check(head.replace(b"->unit{", b"->unit needs{stderr}{")
          + b'if x{write_error("log")}else{read()}' + tail, [("unused-result", b"dropped")])


def typed_bindings():
    main = b"fn main()->unit{}"
    strict = ("--strict",)
    root = Path(__file__).resolve().parents[3] / "tests"
    for source in sorted((root / "typed/pass").glob("*.oil")) + [root / "portable/packet.oil"]:
        compiler_check(source.read_bytes())
        check(source.read_bytes(), [], strict)

    head = b"fn f(input:result<bool,u64>)->unit{"
    for arms in [b"err(e){err(e)}ok(b){ok(if b{1}else{0})}", b"ok(b){ok(if b{1}else{0})}err(e){err(e)}"]:
        src = head + b"let lost=match input{" + arms + b"};}"
        compiler_check(src + main)
        check(src, [("unused-result", b"lost")], strict)
    check(head + b"match input{err(e){let e=1;}ok(b){let b=1;}}}",
          [("shadowed-binding", b"e"), ("shadowed-binding", b"b")])
    check(head.replace(b"unit", b"unit needs{native}") +
          b"match input{err(e){process_exit(e)}ok(b){process_exit(1)}};let n=1;}",
          [("after-exit", b"let")])
    # The compact closing token is >=. Type names must never become
    # comparisons, implicit reads of parameters or executable effects.
    src = b'fn f(bytes:result<u64,bytes>)->unit{let x:result<u64,bytes>=bytes;}'
    compiler_check(src + main)
    check(src, [("unused-result", b"x")], strict)
    check(b'fn f(bytes:u64)->unit{let x:result<bool,bytes>=err("no");}',
          [("unused-parameter", b"bytes"), ("unused-result", b"x")], strict)

    for separator in (b"=", b" = "):
        src = (b"fn close(fd:u64)->result needs{local}{let _c:result<u64,u64>" + separator +
               b"local_close(fd);local_wait(fd,0)}")
        compiler_check(src + main)
        check(src, [("stale-handle", b"fd")], strict)

    # The success type follows a parameter, a direct call or a local alias.
    h = b"fn h(n:u64,s:bool)->result<u64,u64>{ok(n)}"
    for operand in (b"r", b"(read(r))", b"(alias)"):
        src = h + b"fn read(value:result<bool,u64>)->result<bool,u64>{value}"
        src += b"fn trial(r:result<bool,u64>)->result{"
        if operand == b"(alias)":
            src += b"let first=read(r);let alias=first;"
        src += b"let x=try " + operand + b";run(defer(h,0),x)}"
        compiler_check(src + main)
        check(src, [], strict)
        bad = src.replace(b"s:bool", b"s:u64")
        compiler_check(bad + main, "wrong service type")
        row, = check(bad, [("service-mismatch", b"run")])["diagnostics"]
        assert (row["expected"], row["actual"]) == ("u64", "bool")
    bad = (b"fn h(n:u64,s:bool)->result<bool,u64>{ok(s)}"
           b"fn trial()->result{run(defer(h,0),true)}")
    compiler_check(bad + main, "handler must accept u64 and one or two services and return result")
    check(bad, [("invalid-handler", b"h")])
    for source in sorted((root / "typed-effects").glob("*.oil")) + [root / "portable/readings.oil"]:
        compiler_check(source.read_bytes())
        check(source.read_bytes(), [], ("--only", "invalid-handler", "--only", "service-mismatch"))
    plans = (b"record A(n:u64);record B(n:u64);"
             b"fn find(n:u64,s:bool)->result<u64,A>{err(A(n))}"
             b"fn retry(a:A,s:bool)->result<u64,A>{ok(a.n)}"
             b"fn f()->unit{let p=defer(find,1);let q=p;let _r=run(recover(q,retry),true);}")
    compiler_check(plans + main)
    check(plans, [])
    for invalid, reason in [(plans.replace(b"a:A", b"a:B"), "recovery handler input type mismatch"),
                            (plans.replace(b"u64,A>{ok", b"u64,B>{ok"), "mismatched handler result")]:
        compiler_check(invalid + main, reason)
        check(invalid, [("invalid-handler", b"retry")])
    enum = b"enum Tag { A(u64), B(bool) }"
    for expr in [b"p", b"((p))", b"defer(flag,1)"]:
        source = (enum + b"fn flag(n:u64,s:bool)->result<u64,bool>{err(s)}"
                  b"fn f()->Tag{let p=defer(flag,1);let r=run(" + expr +
                  b",true);match r{ok(n){Tag.A(n)}err(e){Tag.B(e)}}}")
        compiler_check(source + main)
        check(source, [], ("--only", "variant-payload"))
        check(source.replace(b"Tag.B(e)", b"Tag.A(e)"), [("variant-payload", b"A")],
              ("--only", "variant-payload"))
    check(enum + b"fn f(r:result<u64,bool>)->Tag{match r{err(flag){Tag.B(flag)}ok(n){Tag.A(n)}}}", [])
    check(enum + b"fn f(r:result<u64,bool>)->Tag{match r{err(flag){Tag.A(flag)}ok(n){Tag.B(n)}}}",
          [("variant-payload", b"A"), ("variant-payload", b"B")])

    src = b"fn f(borrow input:slice)->unit{borrow view=subslice(input,0,1);let lost=slice_get(view,0);}"
    compiler_check(src + main, "missing effect")
    report = check(src, [("unused-result", b"lost"), ("missing-effect", b"slice_get")], strict)
    assert report["diagnostics"][1]["missing"] == ["native"]
    check(b"fn f(input:slice)->unit{borrow view:slice=input;borrow blank=subslice(view,0,1);}",
          [("unused-binding", b"blank")], strict)
    check(b"fn f(input:slice)->unit{borrow view=input;let view=input;}",
          [("shadowed-binding", b"view")])
    check(b"fn f(input:slice)->unit{borrow view=input;let x=try view;}",
          [("invalid-try", b"try")])
    check(b"fn f(borrow:u64)->u64{borrow}", [], strict)
    check(b"fn f(borrow:u64)->unit{borrow alias=packed_slice(0,1);}",
          [("unused-parameter", b"borrow"), ("unused-binding", b"alias")], strict)


def generic_calls():
    strict = ("--strict",)
    helpers = (b"fn choose<T>(flag:bool,a:T,b:T)->T{if flag{a}else{b}}"
               b"fn first<Left,Right,>(a:Left,_b:Right)->Left{a}")
    check(helpers + b'fn main()->unit{let _n=choose(true,first(1,"a"),2);}', [], strict)
    check(helpers.replace(b"_b:", b"b:"), [("unused-parameter", b"b")], strict)
    check(b"fn again<A>(a:A)->A{again(a)}", [("recursive-call", b"again")])
    check(b"fn echo<T>(x:T)->T needs{stdout}{print(1);x}fn main()->unit{let _n=echo(2);}",
          [("missing-effect", b"echo")], strict)
    check(helpers + b"fn f()->result{let v=try first(1,true);ok(v)}", [("invalid-try", b"try")])

    # Each call infers its own return parameter. Nested siblings and a
    # local alias must agree, independently of the other argument types.
    tags = b"enum Tag{N(u64),B(bool)}"
    head = tags + helpers + b"fn f(s:slice)->Tag{let v="
    for expr, actual in [(b'choose(false,first((true),"a"),first(false,2))', "bool"),
                         (b'first("hi",true)', "bytes"), (b"first(s,1)", "slice")]:
        row, = check(head + expr + b";Tag.N(v)}", [("variant-payload", b"N")])["diagnostics"]
        assert (row["expected"], row["actual"]) == ("u64", actual)
    for expr in (b"first(2,false)", b"choose(true,1,false)", b"choose(true,false,external())",
                 b"first(true)", b"first(true,,)", b"first(true,2,3)"):
        check(head + expr + b";Tag.N(v)}", [])

    # A return parameter need not be first in either list. A local field
    # can share its name. A global nominal declaration cannot.
    check(b"record T(x:u64);" + helpers, [("shadowed-binding", b"T")])
    src = (b"record Item(T:u64);fn h(n:u64,b:bool,t:bytes)->result{ok(n)}"
           b"fn f()->result{run(defer(h,0),first(true,1),last(true,2,3,4))}"
           b"fn last<A,B,C,T,>(_a:A,_b:B,_c:C,d:T)->T{d}" + helpers)
    row, = check(src, [("service-mismatch", b"run")], strict)["diagnostics"]
    assert (row["service"], row["expected"], row["actual"]) == (2, "bytes", "u64")
    check(src.replace(b"3,4", b'3,"hi"'), [], strict)


def generic_records():
    types = (b"record Pair<T>(a:T,b:T);record Entry<V,K>(key:K,value:V);enum Tag{N(u64),B(bool)}"
             b"fn duplicate<T>(x:T)->Pair<T>{Pair(x,x)}"
             b"fn first<T>(p:Pair<T>)->T{p.a}"
             b"fn swap<A,B>(e:Entry<A,B>)->Entry<B,A>{Entry(e.value,e.key)}")
    head = (types + b"fn f(p:Pair<bool>,view:slice)->Tag{"
            b"let a=Pair(b:\"two\",a:\"one\");let b=Pair(a:\"three\",..a);let alias=b;"
            b"let flags:Pair<bool>=Pair(true,false);let row=Entry(value:false,key:\"key\");Tag.N(")
    main = b"fn main()->unit{}"
    for expr, actual in [(b"p.a", "bool"), (b"alias.b", "bytes"), (b"flags.a", "bool"),
                         (b"first(a)", "bytes"), (b"first(duplicate(view))", "slice"),
                         (b"Pair(false,false).a", "bool"), (b"swap(row).key", "bool"),
                         (b"swap(row).value", "bytes"), (b"swap(Entry(false,view)).key", "slice")]:
        src = head + expr + b")}"
        compiler_check(src + main, "variant payload type mismatch")
        row, = check(src, [("variant-payload", b"N")])["diagnostics"]
        assert (row["expected"], row["actual"]) == ("u64", actual)
    # The base supplies all the type arguments even if overrides cover
    # every field. Conflicts and unresolved values suppress inference.
    for expr in (b"Pair(false,1).a", b"Pair(a:false,b:false,..a).a",
                 b"first(Pair(false,unknown()))", b"first(unknown())", b"first(Entry(false,1))",
                 b"Pair(1,2).a", b"p.a==p.b", b"if true{a}else{b}.a"):
        check(head + expr + b")}", [])
    src = (types + b"fn h(n:u64,b:bool)->result{ok(n)}"
           b"fn run_it()->result{let p=Pair(a:1,b:2);run(defer(h,1),first(p))}")
    compiler_check(src + main, "wrong service type")
    row, = check(src, [("service-mismatch", b"run")], ("--strict",))["diagnostics"]
    assert (row["expected"], row["actual"]) == ("bool", "u64")
    check(src.replace(b"a:1,b:2", b"a:true,b:false"), [], ("--strict",))
    check(b"record Box<T>(value:T,invalid:bytes);", [("record-field-type", b"bytes")])
    check(b"record Box<T>(v:T);fn f(bool:u64)->unit{let x:Box<bool>=Box(false);}",
          [("unused-parameter", b"bool"), ("unused-binding", b"x")], ("--strict",))


def generic_results():
    helpers = (b"enum Tag{N(u64),B(bool)}"
               b"fn unwrap<T,E>(r:result<T,E>,fallback:T)->T{match r{ok(v){v}err(e){fallback}}}"
               b"fn error<T,E>(r:result<T,E>,fallback:E)->E{match r{ok(v){fallback}err(e){e}}}"
               b"fn echo<T,E>(r:result<T,E>)->result<T,E>{let copy:result<T,E>=r;copy}")
    head = helpers + b"fn f(r:result<bool,bytes>)->Tag{let a=r;"
    check(head + b"Tag.B(unwrap(a,false))}", [])
    for expr, actual in [(b"unwrap(a,true)", "bool"), (b'error(a,"")', "bytes"),
                         (b"unwrap(echo(a),false)", "bool")]:
        row, = check(head + b"Tag.N(" + expr + b")}", [("variant-payload", b"N")])["diagnostics"]
        assert (row["expected"], row["actual"]) == ("u64", actual)
    # Conflicting evidence from direct and payload arguments is inconclusive.
    check(head + b"Tag.N(unwrap(a,1))}", [])
    check(head + b"Tag.B(unwrap(a,1))}", [])
    check(head + b"let lost=echo(a);Tag.N(0)}", [("unused-result", b"lost")])

    # Specialize both result payloads at the call site, including when the
    # result is stored and matched in reverse arm order.
    src = head + b"let b=echo(a);match b{err(e){Tag.N(e)}ok(v){Tag.N(v)}}}"
    rows = check(src, [("variant-payload", b"N")] * 2)["diagnostics"]
    assert [row["actual"] for row in rows] == ["bytes", "bool"]
    src = helpers + b"fn g(r:result<slice,u64>)->result<Tag,u64>{let s=try echo(r);ok(Tag.N(s))}"
    row, = check(src, [("variant-payload", b"N")])["diagnostics"]
    assert row["actual"] == "slice"
    # A type can be inferred entirely from result slots, without a fallback.
    same = b"fn both<T>(r:result<T,T>)->T{match r{ok(v){v}err(e){e}}}"
    src = helpers + same + b"fn f(r:result<u64,u64>)->Tag{Tag.B(both(r))}"
    row, = check(src, [("variant-payload", b"B")])["diagnostics"]
    assert row["actual"] == "u64"
    check(src.replace(b"result<u64,u64>", b"result<u64,bool>"), [])


def intentional():
    diag = b'fn main()->unit needs{stderr}{let prefix=write_error("bad input");}'
    check(diag, [])
    check(diag, [("unchecked-diagnostic", b"prefix")], ("--strict",))
    check(b"fn f()->u64 needs{native}{process_exit(1);0}", [])
    check(b"fn f()->result needs{native}{process_exit(1);err(1)}", [])
    check(b"fn f()->bool needs{native}{process_exit(1);false}", [])
    check(b'fn f()->unit needs{native,stdout}{process_exit(1);print("unreachable")}',
          [("after-exit", b"print")])


def remainders():
    import operator
    ops = {"==": operator.eq, "!=": operator.ne, "<": operator.lt, "<=": operator.le,
           ">": operator.gt, ">=": operator.ge}
    functions, expected = [], []
    for divisor in [1, 2, 7]:
        for n in range(divisor + 2):
            for op, fn in ops.items():
                for reverse in [False, True]:
                    comparison = f"{n}{op}(x%{divisor})" if reverse else f"x%{divisor}{op}{n}"
                    values = {fn(n, v) if reverse else fn(v, n) for v in range(divisor)}
                    functions.append(f"fn r{len(functions)}(x:u64)->bool{{{comparison}}}")
                    if len(values) == 1:
                        expected.append(("remainder-bound", op.encode()))
    check("\n".join(functions).encode(), expected)
    for expr in (b"x%0==1", b"x%4+1==4", b"y*x%7<8", b"0==(x%7)+1", b"3<(x&2)"):
        check(b"fn f(x:u64,y:u64)->bool{" + expr + b"}", [])
    check(b"fn f(x:u64)->bool{(x%18446744073709551615)>=18446744073709551615}",
          [("remainder-bound", b">=")])


def clock_directory():
    src = b"fn f()->unit{let t=monotonic_ns();let n=packed_dir_read_at(0,1,2);}"
    doc = check(src, [("unused-result", b"t"), ("missing-effect", b"monotonic_ns"),
                      ("unused-result", b"n"), ("missing-effect", b"packed_dir_read_at")])
    assert doc["diagnostics"][1]["missing"] == ["clock"]
    assert doc["diagnostics"][3]["missing"] == ["native", "fs"]
    check(b"fn f()->unit needs{clock,native,fs}{let _t=monotonic_ns();let _n=packed_dir_read_at(0,1,2);}",
          [], ("--strict",))


def loopback_files():
    for name in (b"loopback_listen", b"loopback_port"):
        call = name + b"(1)"
        doc = check(b"fn f()->unit{let r=" + call + b";}",
                    [("unused-result", b"r"), ("missing-effect", name)])
        assert doc["diagnostics"][1]["missing"] == ["local", "network"]
        for have, need in ((b"local", "network"), (b"network", "local")):
            doc = check(b"fn f()->unit needs{" + have + b"}{let _r=" + call + b";}",
                        [("missing-effect", name)])
            assert doc["diagnostics"][0]["missing"] == [need]
        check(b"fn f()->unit needs{local,network}{let _r=" + call + b";}", [], ("--strict",))
    check(b"fn f()->unit needs{network,local}{let _r=local_connect(path);}",
          [("unused-effect", b"network")], ("--strict",))
    for name in (b"file_read_at", b"file_write_new_at", b"file_replace_at", b"file_replace_sync_at", b"file_remove_at"):
        call = name + (b"(1)" if name == b"file_remove_at" else b"(1,2,3)")
        doc = check(b"fn f()->unit{let r=" + call + b";}",
                    [("unused-result", b"r"), ("missing-effect", name)])
        assert doc["diagnostics"][1]["missing"] == ["native", "fs"]
        check(b"fn f()->unit needs{native,fs}{let _r=" + call + b";}", [], ("--strict",))


if __name__ == "__main__":
    folder = Path(sys.argv[1])
    COMMANDS = [[sys.argv[2]]]
    COMPILERS = [[folder / "compiler"]]
    if sys.argv[3]:
        COMMANDS.append(sys.argv[3:5])
        COMPILERS.append([sys.argv[3], folder / "cross-compiler"])
    options()
    selections()
    context(folder)
    comparisons()
    masks()
    bounds()
    edits()
    exits()
    paths()
    bindings()
    outcomes()
    must_use()
    error_arms()
    headers()
    collection_loops()
    private()
    file_local_functions()
    models()
    callback_shadowing()
    capabilities()
    deficits()
    plan_effects()
    services()
    paired_services()
    propagation()
    forward_calls()
    ranged_parameters()
    narrow_unsigned()
    signed_integers()
    signed_widths()
    constants()
    option_values()
    option_fields()
    generic_option_fields()
    option_results()
    pure_callbacks()
    native_arrays()
    checked_updates()
    option_arrays()
    record_arrays()
    records()
    record_updates()
    enums()
    native_syntax()
    guarded_arms()
    wildcard_arms()
    enum_payloads()
    handles()
    result_branches()
    typed_bindings()
    generic_calls()
    generic_records()
    generic_results()
    intentional()
    remainders()
    clock_directory()
    loopback_files()
    fixtures(folder)
    print("Verified olint examples and source spans using", "both targets" if len(COMMANDS) == 2 else "the host")
