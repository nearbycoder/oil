"""Require exact capture commits after direct and deferred stdout helpers."""
import argparse
from dataclasses import replace
from pathlib import Path
import sys
import tempfile

HERE = Path(__file__).resolve().parent
BOOT = HERE.parents[1]
# Reuse the capture-edge memory model and the ordinary/strict build checks.
sys.path.insert(0, str(HERE.parent / "capture-edge"))
from verify import OVERLAP, STRICT, build, check, hosts, verify_cases
from programs import CELLS, END, HIGH_WINDOW, Case, cases, make_program, std_case

SAY = 'fn say()->unit needs{stdout}{write("!")}'
HANDLER = 'fn send(n:u64,s:u64)->result needs{stdout}{say();ok(n)}' + SAY
RUN = 'let n=value(run(defer(send,0),1));'


def outputs():
    yield "empty", 'fn empty()->unit needs{stdout}{write("")}', "empty();", b""
    yield "literal", r'fn say()->unit needs{stdout}{let s="λ\n";let x=s;print(x)}', "say();", "λ\n\n".encode()
    yield "decimal", """
fn numbers()->unit needs{stdout}{let s:i64=-10;write(s);print(18446744073709551615)}
""", "numbers();", b"-1018446744073709551615\n"
    yield "relay", """
fn relay()->unit needs{stdout}{say();other()}
fn other()->unit needs{stdout}{say();print(42)}
""" + SAY, "relay();", b"!!42\n"
    yield "argument", """
fn echo(x:u64)->unit needs{native,stdout}{let b=emit_byte(x);}
fn prefix()->u64 needs{stdout}{say();33}
""" + SAY, "echo(prefix());", b"!!"
    yield "packed", """
fn data()->unit needs{native,stdout}{
    expect_err(packed_write(33554432,1),22);
    let a=value(packed_write(0,2));let b=write_cells(0,2);
}
""", "data();", b"ABAI"
    yield "run", HANDLER, RUN, b"!"
    yield "reuse", HANDLER, """
let plan=defer(send,0);let a=value(run(plan,1));let b=value(run(plan,2));
""", b"!!"
    yield "services", """
fn send(n:u64,x:u64,y:u64)->result needs{native,stdout}{ok(emit_byte(n))}
fn service_value()->u64 needs{stdout}{say();33}
""" + SAY, "let n=value(run(defer(send,service_value()),service_value(),service_value()));", b"!!!!"
    yield "nested", HANDLER, "let n=value(run(defer(send,0),value(run(defer(send,0),2))));", b"!!"
    yield "error", """
fn report(x:u64,s:u64)->result needs{stdout}{print(7);err(x)}
""", "expect_err(run(defer(report,3),0),3);", b"7\n"
    yield "wrapper", "fn wrapper()->unit needs{native,stdout}{" + RUN + "}" + HANDLER, "wrapper();", b"!"
    params = ",".join(f"p{i}:u64" for i in range(16))
    args = ",".join(["0"] * 15 + ["33"])
    yield "wide", f"""
fn forward()->unit needs{{native,stdout}}{{say();wide({args})}}
fn wide({params})->unit needs{{native,stdout}}{{let b=emit_byte(p15);}}
""" + SAY, "forward();", b"!!"


def boundaries():
    # Each helper must preserve both the earlier and the later caller byte.
    for name, helpers, call, output in outputs():
        payload = b"<" + output + b">"
        n = len(payload)
        end = (2 + n) * 8
        body = 'write("<");' + call + 'write(">");'
        for mode, pos, cap in [("last", end - 1, n), ("next", end, n + 1), ("overflow", 16, n - 1)]:
            yield std_case(f"{name}-{mode}", pos, 1, 2, cap, body, payload, window=(0, end + 8), helpers=helpers,
                           overflow=cap < n, mark_end=pos == end - 1)


def lifecycle():
    yield std_case("unrun", 16, 1, 2, 1, "let p=defer(send,0);", b"", helpers=HANDLER, mark_end=False)
    yield std_case("saved", 16, 1, 2, 1, "let a=value(run(p,1));", b"!", helpers=HANDLER,
                   setup="let p=defer(send,0);")
    # A length of one in the loan row cannot represent a store to cell one.
    yield std_case("not-store", 8, 1, 2, 1, RUN, b"!", helpers=HANDLER, mark_end=False)
    early = std_case("early", 16, 1, 2, 1, "", b"", helpers=HANDLER, extra_stdout=b"!", mark_end=False)
    yield replace(early, marked=early.marked.replace("let begin =", RUN + "let begin ="))
    yield std_case("reset", 16, 1, 2, 1, "say();", b"!", helpers=SAY,
                   setup="let a=value(capture_begin(2,0));say();expect_err(capture_end(),27);")
    yield std_case("expired", 24, 1, 2, 1, "say();if true {borrow v=packed_slice(16,1);};", b"!",
                   helpers=SAY, mark_end=False)
    # A forwarding helper can append to the incoming prefix before closing it.
    for label, helpers, call in [("direct", SAY, "say();"), ("deferred", HANDLER, RUN)]:
        close = "fn close()->result needs{native,stdout}{" + call + "capture_end()}"
        case = std_case(f"finish-{label}", 31, 1, 2, 2, 'write("?");', b"?!", helpers=close + helpers)
        yield replace(case, marked=case.marked.replace("@capture_end()", "@close()"))
    # Ignoring an uncertain suffix would make the first byte look committed.
    for name, helpers, call in [
        ("unknown", "fn other(s:bytes)->unit needs{stdout}{write(s)}", 'other("x");'),
        ("branch", 'fn other(b:bool)->unit needs{stdout}{if b {write("x")}}', "other(true);"),
        ("loop", SAY, "for i in range(2){say();};"),
        ("conditional", HANDLER, "if true {" + RUN + "};"),
    ]:
        yield std_case(name, 16, 1, 2, 1, 'write("?");' + call, b"", helpers=helpers, overflow=True)
    # Both steps execute. Counting only the first would miss the overflow.
    fail = "fn fail(i:u64,s:u64)->result needs{stdout}{say();err(i)}"
    for kind, first in [("and_then", "send"), ("recover", "fail")]:
        chain = f"let r=value(run({kind}(defer({first},1),send),2));"
        yield std_case(kind, 16, 1, 2, 1, chain, b"", helpers=HANDLER + fail, overflow=True)
    for name, helpers, call in [("skip-call", SAY, "say();"), ("skip-run", HANDLER, RUN)]:
        yield std_case(name, 16, 1, 2, 1, "if false {" + call + "};", b"", helpers=helpers, mark_end=False)
    later = "fn later(r:result)->result needs{stdout}{let n=try r;say();ok(n)}"
    yield std_case("skip-try", 16, 1, 2, 1, "expect_err(later(err(7)),7);", b"",
                   helpers=later + SAY, mark_end=False)


def maximum():
    # The first 4 MiB are zero. Model only the four destination cells
    # visible in the high window, including the final byte of the workspace.
    for n in [CELLS - 1, CELLS]:
        helpers = f"fn bulk(i:u64,s:u64)->result needs{{native,stdout}}{{packed_write(0,{n})}}"
        marker = "@" if n == CELLS else ""
        body = f"""
let a=value(capture_begin(0,{CELLS}));
let count=value(run(defer(bulk,0),1));
let committed=value({marker}capture_end());
if count!={n} || committed!={n} {{process_exit(4)}};"""
        source = make_program(HIGH_WINDOW, f"packed_slice({END-1},1)", body, helpers=helpers)
        start = HIGH_WINDOW[0] // 8
        yield Case(f"capacity-{n}", source, range(END - 1, END), HIGH_WINDOW, ((start, bytes(n - start)),))


def recovery(compiler, tmp):
    # A rejected helper must not publish a length or leak one into a retry.
    source = """
fn broken()->bool needs{stdout}{write("bad");0}
fn quiet()->unit needs{stdout}{write("")}
fn arity()->unit needs{stdout}{say(0)}
fn missing()->unit{say()}
fn idle()->unit needs{native,stdout}{
    borrow v=packed_slice(0,1);let _discard_b=capture_begin(0,4);quiet();let _discard_e=capture_end();
}
fn store()->unit needs{native,stdout}{say();let x=packed_set(0,33);}
fn copy()->unit needs{native,stdout}{say();let x=packed_copy(0,8,1);}
fn compare(borrow v:slice,s:slice)->unit{}
fn pair(x:slice,y:slice)->unit needs{stdout}{say();compare(x,y)}
fn first()->unit needs{native,stdout}{borrow v=packed_slice(0,1);store()}
fn second()->unit needs{native,stdout}{borrow v=packed_slice(0,1);copy()}
fn both()->unit needs{native,stdout}{let s=packed_slice(0,1);pair(s,s)}
fn main()->unit needs{native,stdout}{
    borrow v=packed_slice(0,1);let _discard_b=capture_begin(0,1);say();let _discard_e=capture_end();
}
""" + SAY
    path = tmp / "recovery.oil"
    path.write_text(source)
    expected = [("check", "return type mismatch", source.index("broken(")),
                ("check", "invalid arguments", source.index("say(0)")),
                ("effect", "missing effect", source.index("say()", source.index("fn missing")))]
    for strict in [(), (STRICT,)]:
        if strict:
            expected += [("check", OVERLAP, source.rindex("store()")),
                         ("check", OVERLAP, source.rindex("copy()")),
                         ("check", "arguments alias during a borrow", source.index("pair(s,s)")),
                         ("check", OVERLAP, source.rindex("capture_end()"))]
        for flags in [(), ("--must-use",)]:
            actual = check(compiler, path, strict + flags, with_codes=True)
            assert actual == expected, (actual, expected)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("compilers", nargs="?", type=Path, help="directory of staged Linux compilers")
    parser.add_argument("--both", action="store_true", help="require both Linux hosts")
    args = parser.parse_args()
    if not __debug__ or not sys.platform.startswith("linux"):
        parser.error("requires Linux with Python assertions enabled")
    runners, _ = hosts()
    if args.both and len(runners) != 2:
        parser.error("--both requires QEMU_AARCH64 on x64 or QEMU_X86_64 on ARM64")
    native = next(host for host, runner in runners.items() if not runner)
    wanted = {"limit.helper-write", "limit.deferred-write"}
    suite = [replace(c, limit=False) for c in cases() if c.name in wanted]
    assert {c.name for c in suite} == wanted
    suite.extend([*boundaries(), *lifecycle(), *maximum()])
    assert len({c.name for c in suite}) == len(suite)
    for host, runner in runners.items():
        with tempfile.TemporaryDirectory() as folder:
            tmp = Path(folder)
            stage = (args.compilers or tmp).resolve() / f"oil-{host}"
            if not args.compilers:
                build([BOOT / "seeds" / f"oil-{native}"], BOOT / "oil.oil", stage, host)
            compiler = [*runner, stage]
            _, counts = verify_cases(compiler, host, tmp, suite, False)
            recovery(compiler, tmp)
            print(f"{host} verified {len(suite)} ordinary traces, {counts['stable']} strict controls, "
                  f"{counts['rejected']} exact rejections and recovery", flush=True)


if __name__ == "__main__":
    main()
