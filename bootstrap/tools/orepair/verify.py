"""Run real seed reports through orepair, then check and execute private copies."""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

TOOL, SEED, *RUNNER = sys.argv[1:]
STRICT = ("--must-use", "--strict-borrows")
LIB = b"fn limit(n:u64,flag:bool)->u64{if flag {n} else {0}}\n"
MAIN = 'fn main()->unit needs {stdout}{let tag="😀é"; print('.encode()


def run(*args, data=b"", status=0):
    p = subprocess.run([*RUNNER, *args], input=data, capture_output=True, timeout=15)
    assert p.returncode == status and not p.stderr, (p, data[:1000])
    return p.stdout


def check(paths, ok=False, detail=True, flags=()):
    mode = ["--json", "--detail"] if detail else ["--json"]
    raw = run(SEED, "check", *mode, *flags, *paths, status=0 if ok else 2)
    report = json.loads(raw)
    assert report["schema"] == "oil.check.v1" and report["ok"] is ok, report
    return raw


def snapshot(paths):
    framed = b"".join(os.fsencode(p) + b"\0" + p.read_bytes() + b"\0" for p in paths)
    digest = hashlib.sha256(framed).hexdigest()
    assert run(TOOL, "snapshot", *paths) == digest.encode() + b"\n"
    return digest


def propose(paths, digest, report, status="proposed", reason=None):
    before = [p.read_bytes() for p in paths]
    if not isinstance(report, bytes):
        report = json.dumps(report).encode()
    raw = run(TOOL, "propose", digest, *paths, data=report, status=2 if status == "rejected" else 0)
    assert [p.read_bytes() for p in paths] == before
    assert raw.count(b"\n") == 1, raw
    result = json.loads(raw)
    assert result["schema"] == "oil.repair.v1" and result["status"] == status, (result, report[:1000])
    if reason:
        assert result["reason"] == reason, result
    if status != "proposed":
        assert result["edits"] == [], result
    return result


def candidate_bytes(paths, value, kind, flags=()):
    digest = snapshot(paths)
    report = check(paths, flags=flags)
    issue, = json.loads(report)["diagnostics"]
    assert issue["expectedType"] == kind and issue["actualType"] == "bytes"
    result = propose(paths, digest, report)
    assert result["snapshot"] == digest and result["code"] == "call.type"
    assert result["rule"] == "unquote." + kind
    edit, = result["edits"]
    path = Path(edit["file"])
    assert path in paths and edit["file"] == issue["file"]
    src = path.read_bytes()
    start, end = edit["byte"], edit["endByte"]
    assert (start, end) == (issue["byte"], issue["endByte"])
    assert edit["sha256"] == hashlib.sha256(src).hexdigest()
    assert src[start:end] == edit["expected"].encode() == f'"{value}"'.encode()
    assert edit["replacement"] == value
    return path, src[:start] + edit["replacement"].encode() + src[end:]


def repaired(paths, value, kind, output, flags=()):
    path, new_source = candidate_bytes(paths, value, kind, flags)
    with tempfile.TemporaryDirectory() as tmp:
        candidate = Path(tmp) / "candidate.oil"
        candidate.write_bytes(new_source)
        copies = [candidate if p == path else p for p in paths]
        clean = check(copies, ok=True, flags=flags)
        propose(copies, snapshot(copies), clean, "clean", "no_diagnostics")
        image = Path(tmp) / "image"
        assert not run(SEED, "build", *flags, *copies, "-o", image)
        assert run(image) == output


def positive(folder):
    lib = folder / "lib.oil"
    lib.write_bytes(LIB)
    src = folder / 'call "λ" \\ file.oil'
    prefix = folder / "prefix.oil"
    prefix.write_bytes(b"// no final newline")
    # A forward declaration, UTF-8 byte columns and a nonzero combined base.
    src.write_bytes(b"// header\r\n" + MAIN + b'limit(5,"true"))}')
    repaired([prefix, src, lib], "true", "bool", b"5\n")
    # Preserve side effects in another argument, commas in a nested call and
    # a decoy literal in a comment. Keep the trailing comma and CRLF intact.
    side = b'fn side(x:u64)->u64 needs {stdout}{print("side"); x}\n'
    src.write_bytes(LIB + side + MAIN + b'limit(side(len(",)")), // "true"\r\n "false",))}')
    repaired([src], "false", "bool", b"side\n0\n")
    for value in ("0", "42", "18446744073709551615"):
        src.write_bytes(MAIN + f'limit("{value}",true))}}'.encode())
        repaired([lib, src], value, "u64", (value + "\n").encode())
    src.write_bytes(MAIN + b'wrap_add(7,"35"))}')
    repaired([src], "35", "u64", b"42\n")

    # Three mismatches in a two-file program. Each pass uses a fresh
    # snapshot and the seed's next diagnostic, with different byte offsets.
    src.write_bytes(MAIN + b'wrap_add(limit("42","true"),"1"))}')
    for value, kind in [("true", "bool"), ("42", "u64")]:
        path, new_source = candidate_bytes([lib, src], value, kind)
        assert path == src
        src = folder / f"pass-{kind}.oil"
        src.write_bytes(new_source)
    repaired([lib, src], "1", "u64", b"43\n")


def prior_parameters(folder):
    src = folder / "bounds.oil"
    paths = [src]
    limit = b"const LIMIT:u64=3;\n"
    src.write_bytes(limit + b'fn show(n:u8[0..=(LIMIT+1)], verbose:bool)->unit{}\n'
                    b'fn main()->unit{show(1,"true")}')
    repaired(paths, "true", "bool", b"")
    # Both endpoints can contain groups. Type arguments and comments also
    # contain punctuation that must not change the reported argument index.
    src.write_bytes(limit + b"""record Pair<A,B>(first:A,second:B);
fn show(borrow data:slice,p:Pair<u64,bool>,prior:result<u64,bytes>,
        x:u8[(LIMIT-3)..=((LIMIT+1)*2)],y:u16[(1+2)..=(8|1)], // (,):
        verbose:bool)->u64{if verbose{x}else{y}}
fn main()->unit needs{stdout}{print(show(packed_slice(0,1),Pair(2,true),ok(9),6,4,"false"))}
""")
    repaired(paths, "false", "bool", b"4\n")
    src.write_bytes(limit + b'fn show(n:u8[0..=(LIMIT+1)],verbose:bool)->unit{}\n'
                    b'fn main()->unit{show("1",true)}')
    propose(paths, snapshot(paths), check(paths), "unsupported", "bounded_parameter")

    # Keep all reported spans and line/column coordinates exact while
    # spoofing the declaration prefix and supplying its fresh snapshot.
    suffix = b'verbose:bool)->unit{}\nfn main()->unit{show(1,"true")}'
    original = limit + b"fn show(n:u8[0..=(LIMIT+1)],".ljust(64) + suffix
    src.write_bytes(original)
    report = json.loads(check(paths))
    propose(paths, snapshot(paths), report)
    for prefix in [
        b"fn fake(n:u8[0..=(LIMIT+1)],", b"fn show(n:u8[0..=(LIMIT+1)],extra:u8,",
        b"fn show(n:u8[0..=(LIMIT+1)]", b"fn show(n:u8,,", b"fn show(n:u8,junk,",
        b"fn show(n u8,", b"fn show(n::u8,", b"fn show(1:u8,", b"fn show(borrow n:u8,",
        b"fn show(n:u8[0..=LIMIT+1)],", b"fn show(n:u8[0..=(LIMIT+1],",
        b"fn show(n:u8[0..=(LIMIT,1)],", b"fn show(n:u8[0..=(LIMIT+)],",
        b"fn show(n:u8[0. .=(LIMIT+1)],", b"fn show(n:u8[0..=(LIMIT+1)),",
        b"fn show(n:u8),", b"fn show(n:u8() ,", b"fn show(n:result<u64,>,",
        b"fn show(n:result<u64,bytes,", b"fn show(n:u8[0..=(LIMIT+1)]); other(",
    ]:
        src.write_bytes(limit + prefix.ljust(64) + suffix)
        propose(paths, snapshot(paths), report, "rejected", "declaration_mismatch")
    # A forged first-argument report agrees with the call but not its header.
    src.write_bytes(original.replace(b"show(1,", b"show(  "))
    report["diagnostics"][0]["argumentIndex"] = 0
    propose(paths, snapshot(paths), report, "rejected", "declaration_mismatch")


def callback_parameters(folder):
    lib, src = folder / "callbacks.oil", folder / "caller.oil"
    # Callback commas, a trailing comma, misleading comments and a grouped
    # range must leave the last ordinary parameter at index five.
    lib.write_bytes(b"""fn dispatch(finish:fn()->unit, label:fn()->bytes, view:fn(slice)->slice,
            keep:fn(bytes, // ), fake:u64) -> bool
                    slice,u64,bool,)->bool, size:u8[0..=(2+2)], flag:bool)->bool{
    finish(); keep(label(),view(packed_slice(0,3)),size,flag)
}
""")
    src.write_bytes(b"""fn done()->unit{}
fn name()->bytes{"oil"}
fn pass(s:slice)->slice{s}
fn valid(text:bytes,s:slice,n:u64,b:bool)->bool{b && len(text)==n && slice_len(s)==n}
fn main()->unit needs{stdout}{print(if dispatch(done,name,pass,valid,3,"true"){42}else{0})}
""")
    repaired([src, lib], "true", "bool", b"42\n")

    # A forwarded callback stays bound to the receiver's parameter.
    src.write_bytes(b'fn apply(f:fn(u64)->u64,n:u16)->u64{f(n)}\n'
                    b'fn relay(g:fn(u64)->u64)->u64{apply(g,"300")}\n'
                    b'fn inc(n:u64)->u64{wrap_add(n,1)}\n'
                    b'fn main()->unit needs{stdout}{print(relay(inc))}')
    repaired([src], "300", "u16", b"301\n")

    # The maximum callback arity still consumes just one receiver slot.
    params = ",".join(f"x{i}:u64" for i in range(16))
    src.write_text(f"fn last({params})->u64{{x15}}\n"
                   f"fn call(f:fn({'u64,' * 16})->u64,n:u8)->u64{{f({'0,' * 15}n)}}\n"
                   'fn main()->unit needs{stdout}{print(call(last,"255"))}')
    repaired([src], "255", "u8", b"255\n")

    # Keep a genuine diagnostic's coordinates, but substitute invalid
    # signatures in a fresh snapshot. A balanced pair of parens isn't enough.
    suffix = b'n:u8)->u64{f(n)} fn inc(x:u64)->u64{x} fn main()->unit{let r=call(inc,"7");}'
    src.write_bytes(b"fn call(f:fn(u64)->u64,".ljust(112) + suffix)
    report = check([src])
    propose([src], snapshot([src]), report)
    for prior in [
        "f:fn(u64) - > u64", "f:fn(u64)>u64", "f:fn(u64)->", "f:(u64)->u64",
        "f:fn(,)->u64", "f:fn(,u64)->u64", "f:fn(u64,,)->u64", "f:fn(u64 bool)->u64",
        "f:fn((u64))->u64", "f:fn(fn()->u64)->u64", "f:fn(u64)->u64 needs{stdout}",
        "f:fn(u8)->u64", "f:fn(unit)->u64", "f:fn(u64[0..=1])->u64", "f:fn(T)->u64",
        "f:fn(u64)->u8", "f:fn()->result", "f:fn()->T", "f:fn(u64)->u64,extra:u8",
        "borrow f:fn(u64)->slice", "f:fn(" + "u64," * 16 + "u64)->u64",
    ]:
        src.write_bytes(f"fn call({prior},".encode().ljust(112) + suffix)
        propose([src], snapshot([src]), report, "rejected", "declaration_mismatch")


def signed_and_option_parameters(folder):
    lib, src = folder / "params.oil", folder / "caller.oil"
    lib.write_bytes(b"""fn take(a:i8,b:i16,c:i32,d:i64,e:option<u64>,f:option<bool>,
        g:option< // misleading >, extra:u64
            bytes>,n:u8)->u64{match e{some(k){wrap_add(n,k)} none{0}}}
""")
    src.write_bytes(MAIN + b'take(-1,-2,-3,-4,some(2),none,some(",)"),"40"))}')
    repaired([src, lib], "40", "u8", b"42\n", STRICT)

    # Both signs of zero compare equal. The minimum i64 has a magnitude
    # one larger than the maximum positive value.
    src.write_bytes(b"""fn show(a:i8[-128..=-1],b:i16[0..=-0],c:i32[1..=2147483647],
        d:i64[-9223372036854775808..=9223372036854775807],flag:bool)->i64{
    if flag {d} else {0}
}
fn main()->unit needs{stdout}{print(show(-128,0,7,-9223372036854775808,"true"))}
""")
    repaired([src], "true", "bool", b"-9223372036854775808\n", STRICT)

    # These types never become unquote targets, even for positive digits.
    for ty in ("i8", "i16", "i32", "i64", "option<u64>", "option<bool>", "option<bytes>"):
        src.write_text(f'fn take(x:{ty})->unit{{}} fn main()->unit{{take("1")}}')
        propose([src], snapshot([src]), check([src], flags=STRICT), "unsupported", "type_pair")

    # A fresh hash and unchanged diagnostic coordinates cannot authorize
    # a different parameter count or an invalid type in the same position.
    suffix = b'n:u8)->unit{} fn main()->unit{take(none,"7")}'
    src.write_bytes(b"fn take(x:option<u64>,".ljust(64) + suffix)
    report = check([src], flags=STRICT)
    propose([src], snapshot([src]), report)
    for prior in [
        "x:option", "x:option<>", "x:option<u64", "x:option<u64,>", "x:option<u64,bool>",
        "x:option<slice>", "x:option<u8>", "x:option<i64>", "x:option<T>", "x:option<unit>",
        "x:option<option<bool>>", "x:option<u64[0..=7]>", "x:option<bool>,y:i8",
        "borrow x:option<bytes>", "borrow x:i64", "x:i24", "x:i8[-129..=0]", "x:i8[0..=128]",
        "x:i64[-9223372036854775809..=1]", "x:i64[0..=9223372036854775808]", "x:i16[-1..=-2]",
        "x:i8[0. .=1]", "x:i16[+1..=2]", "x:i32[--1..=0]", "x:i8[0..=]", "x:i8[0..=1x]",
        "x:i64[0..=(1)]", "x:i8[0..=A]", "x:i8[0..=1+2]", "x:u8[-1..=2]",
        "x:Box<i32>", "x:result<i64,bytes>", "x:fn(i64)->bool", "x:fn()->i8", "x:fn(option<u64>)->u64",
    ]:
        src.write_bytes(f"fn take({prior},".encode().ljust(64) + suffix)
        propose([src], snapshot([src]), report, "rejected", "declaration_mismatch")


def result_option_parameters(folder):
    lib, src = folder / "result-options.oil", folder / "caller.oil"
    paths = [src, lib]
    for payload, literal, kind, value in [
        ("u64", "2", "u8", "x"), ("bool", "false", "u16", "if x{0}else{2}"),
        ("bytes", '",)"', "u32", "len(x)"),
    ]:
        lib.write_text(f"""fn take(r:result<option< // >,bad:u8
            {payload}>,u64>,n:{kind})->u64{{
    match r{{ok(v){{match v{{some(x){{wrap_add(n,{value})}} none{{n}}}}}} err(e){{e}}}}
}}""")
        src.write_bytes(MAIN + f'take(ok(some({literal})),"40"))}}'.encode())
        repaired(paths, "40", kind, b"42\n", STRICT)
        # Quoting the result itself never enables a scalar rule.
        src.write_bytes(MAIN + b'take("42",40))}')
        propose(paths, snapshot(paths), check(paths, flags=STRICT), "unsupported", "type_pair")

    lib.write_bytes(b"""fn take(a:result<option<bool>,u64>,b:result<option<bytes>,u64>,flag:bool)->u64{
    let empty=match a{ok(v){match v{some(x){false} none{true}}} err(e){false}};
    match b{ok(v){0} err(e){if empty && flag{e}else{0}}}
}""")
    src.write_bytes(MAIN + b'take(ok(none),err(wrap_add(40,2)),"true"))}')
    repaired(paths, "true", "bool", b"42\n", STRICT)

    # Keep the diagnostic's coordinates and change only the annotation.
    # Bare none supplies no payload type, so the whole grammar must match.
    src.write_bytes(MAIN + b'take(ok(none),"7"))}')
    suffix = b'n:u64)->u64{match r{ok(v){n} err(e){e}}}'

    def header(prior):
        return f"fn take({prior},".encode().ljust(80) + suffix

    lib.write_bytes(header("r:result<option<u64>,u64>"))
    report = check(paths, flags=STRICT)
    propose(paths, snapshot(paths), report)
    repaired(paths, "7", "u64", b"7\n", STRICT)
    for bad in (
        "r:result<option<u64>,bool>", "r:result<option<u64>,u8>", "r:result<option<u64>,u64[0..=9]>",
        "r:result<u64,option<u64>>", "r:result<option<u64>,option<bool>>",
        "r:result<option<u64>>", "r:result<option<u64>,u64,u64>", "r:result<option<u64> u64>",
        "r:result<option<u64,u64>", "r:result<option<u64>,u64", "r:result<option<u64>>,u64>",
        "r:result<option<>,u64>", "r:result<option<u64,bool>,u64>", "r:result<option<option<u64>>,u64>",
        "r:result<option<slice>,u64>", "r:result<option<T>,u64>", "r:result<option<u8>,u64>",
        "r:result<option<u64[0..=9]>,u64>", "r:result<Box<u64>,u64>", "r:Box<option<u64>,u64>",
        "r:option<option<u64>,u64>", "borrow r:result<option<u64>,u64>", "r:result<option<u64>,u64>,x:u8",
    ):
        lib.write_bytes(header(bad))
        propose(paths, snapshot(paths), report, "rejected", "declaration_mismatch")

    # Even a well-formed substitute can conflict with a direct literal.
    src.write_bytes(MAIN + b'take(ok(some(42)),"7"))}')
    lib.write_bytes(header("r:result<option<u64>,u64>"))
    report = check(paths, flags=STRICT)
    propose(paths, snapshot(paths), report)
    for bad in ("r:result<option<bool>,u64>", "r:result<option<bytes>,u64>", "r:result<u64,u64>",
                "r:option<u64>", "r:u64"):
        lib.write_bytes(header(bad))
        propose(paths, snapshot(paths), report, "rejected", "declaration_mismatch")


def record_parameters(folder):
    lib, src = folder / "records.oil", folder / "caller.oil"
    paths = [src, lib]
    records = b"record Box<T>(item:option<T>);\nrecord Entry<K,V>(key:K,item:option<V>);\n"
    lib.write_bytes(records + b"fn take(b:Box<bool>,n:u8)->u64{match b.item{some(v){n} none{0}}}")
    src.write_bytes(MAIN + b'take(Box(some(false)),"42"))}')
    issue, = json.loads(check(paths, flags=STRICT))["diagnostics"]
    assert (issue["argumentIndex"], issue["parameter"]) == (1, "n")
    repaired(paths, "42", "u8", b"42\n", STRICT)

    # Keep both overrides and the base, in source order, exactly once.
    # Neither the record's commas nor its payload and tag add arguments.
    lib.write_bytes(records + b"""fn take<Key,>(e:Entry<Key, // >, bogus:i8
        bool>, x:Box<bytes>, n:u8)->u64{
    match x.item {some(s){wrap_add(n,len(s))} none{0}}
}
""")
    src.write_bytes(b"""fn key()->u64 needs{stdout}{write("K"); 7}
fn flag()->bool needs{stdout}{write("F"); false}
fn base()->Entry<u64,bool> needs{stdout}{write("B"); Entry(0,none)}
fn main()->unit needs{stdout}{
    print(take(Entry(item:some(flag()),key:key(),..base()),Box(some(",)")),"40"))
}
""")
    report = json.loads(check(paths, flags=STRICT))
    issue, = report["diagnostics"]
    assert (issue["argumentIndex"], issue["parameter"]) == (2, "n")
    repaired(paths, "40", "u8", b"FKB42\n", STRICT)
    for index in (1, 3):
        bad = dict(report, diagnostics=[dict(issue, argumentIndex=index)])
        propose(paths, snapshot(paths), bad, "rejected", "argument_mismatch")

    # All four variables, reordered and repeated, across two prior records.
    src.write_bytes(b"""record Row<A,B,C,D>(i:A,j:B,k:C,l:option<D>);
fn take<Alpha,Beta,Gamma,Delta>(a:Row<Delta,Alpha,Beta,u64>,b:Row<Beta,Beta,Gamma,bool>,flag:bool)->u64{
    if flag {42} else {0}
}
fn main()->unit needs{stdout}{
    print(take(Row(1,true,"t",some(3)),Row("b","a",9,none),"true"))
}
""")
    repaired([src], "true", "bool", b"42\n", STRICT)

    # An inferred scalar is never a target. The seed still decides
    # record identity, optional payload legality and conflicting bindings.
    for header, args, reason in [
        ("<K>(a:Entry<K,bool>,n:K)", 'Entry(2,none),"42"', "generic_parameter"),
        ("<K,V>(a:Entry<K,bool>,n:u8,b:V)", 'Entry(2,none),"42",true', "generic_parameter"),
        ("<K>(a:Box<bool>,key:K,n:u8)", 'Box(none),2,"42"', "generic_parameter"),
        ("<K>(a:Box<K>,n:u8)", 'Box(some(false)),"42"', "diagnostic"),
        ("(a:Box<slice>,n:u8)", 'Box(none),"42"', "diagnostic"),
        ("(a:Box<bool>,n:u8)", 'Box(some("true")),"42"', "type_pair"),
        ("<K>(a:Entry<K,bool>,n:i8)", 'Entry(2,none),"42"', "type_pair"),
        ("<K>(a:Entry<K,bool>,n:u8)", '"42","42"', "type_pair"),
        ("<K>(a:Entry<K,bool>,b:Entry<K,bool>,n:u8)", 'Entry(2,none),Entry(true,none),"42"', "type_pair"),
    ]:
        src.write_bytes(records + f"fn take{header}->unit{{}} fn main()->unit{{take({args})}}".encode())
        propose([src], snapshot([src]), check([src], flags=STRICT), "unsupported", reason)


def array_parameters(folder):
    lib, src = folder / "arrays.oil", folder / "caller.oil"
    paths = [src, lib]
    # All literal widths, including both register limits. An array counts
    # as one argument even with nested commas and a trailing comma.
    for size in range(1, 9):
        values = "0," * (size - 1) + "wrap_add(1,1),"
        kind = ("u8", "u16", "u32", "u64")[(size - 1) % 4]
        lib.write_text(f"fn take(a:[u64; {size}],n:{kind})->u64{{wrap_add(a[{size-1}],n)}}")
        src.write_bytes(MAIN + f'take([{values}], "40"))}}'.encode())
        repaired(paths, "40", kind, b"42\n", STRICT)
        if size < 8:
            lib.write_text(f"fn take(r:result<[u64; {size}],u64>,flag:bool)->u64{{"
                           "match r{ok(a){if flag{a[0]}else{0}} err(i){i}}}")
            src.write_bytes(MAIN + f'take(array_set([{values}],0,42),"true"))}}'.encode())
            repaired(paths, "true", "bool", b"42\n", STRICT)

    header = b"""fn take(a:[u64;3],r:result<[u64; // ],>,extra:bool
        2], u64>,tag:option<bytes>,f:fn(u64)->u64,n:u16)->u64{
    match r{ok(v){match tag{some(t){wrap_add(v[0],f(n))} none{0}}} err(i){i}}
}
"""
    body = (b'fn inc(x:u64)->u64{wrap_add(x,1)}\n' + MAIN +
            b'take([9,wrap_add(1,2),0,],array_set([1,2],0,1),some("],)"),inc,"40"))}')
    lib.write_bytes(header)
    src.write_bytes(body)
    repaired(paths, "40", "u16", b"42\n", STRICT)
    src.write_bytes(body.replace(b'array_set([1,2],0,1)', b'err(99)'))
    repaired(paths, "40", "u16", b"99\n", STRICT)
    lib.write_bytes(b'fn take(x:u64,n:u8)->u64{wrap_add(x,n)}')
    src.write_bytes(MAIN + b'take([2,3][0],"40"))}')
    repaired(paths, "40", "u8", b"42\n", STRICT)

    # The compiler reports an earlier wrong argument before the scalar.
    # Quoting an array, checked result or option never enables a new rule.
    lib.write_bytes(header)
    for index, old, new in [
        (0, b'[9,wrap_add(1,2),0,]', b'[1]'), (0, b'[9,wrap_add(1,2),0,]', b'"1"'),
        (1, b'array_set([1,2]', b'array_set([1]'), (1, b'array_set([1,2],0,1)', b'"1"'),
        (2, b'some("],)")', b'some(true)'), (2, b'some("],)")', b'"1"'),
    ]:
        src.write_bytes(body.replace(old, new))
        report = check(paths, flags=STRICT)
        assert json.loads(report)["diagnostics"][0]["argumentIndex"] == index
        propose(paths, snapshot(paths), report, "unsupported", "type_pair")

    # Keep every reported coordinate intact, including the declaration.
    # A new digest alone must not authorize a malformed or widened prefix.
    src.write_bytes(MAIN + b'take([1,2],ok([3,4]),"42"))}')
    suffix = b'n:u8)->u64{match r{ok(v){n} err(i){i}}}'

    def declaration(prior):
        return f"fn take({prior},".encode().ljust(96) + suffix

    plain, checked = "a:[u64;2]", "r:result<[u64;2],u64>"
    lib.write_bytes(declaration(plain + "," + checked))
    report = check(paths, flags=STRICT)
    propose(paths, snapshot(paths), report)
    for bad in (
        "a:[u64;0]", "a:[u64;9]", "a:[u64;3]", "a:[u64;02]", "a:[u64;2x]",
        "a:[u64;1+1]", "a:[u64;N]", "a:[u64;]", "a:[u64,2]", "a:[u64;2",
        "a:[u8;2]", "a:[[u64;1];2]", "a:option<[u64;2]>", "borrow a:[u64;2]",
    ):
        lib.write_bytes(declaration(bad + "," + checked))
        propose(paths, snapshot(paths), report, "rejected", "declaration_mismatch")
    for bad in (
        "r:result<[u64;0],u64>", "r:result<[u64;8],u64>", "r:result<[u64;1],u64>",
        "r:result<u64,[u64;2]>", "r:result<[u64;2],u8>", "r:result<[u64;2],bool>",
        "r:result<[u64;2]>", "r:result<[u64;2],u64,u64>", "r:Box<[u64;2],u64>",
        "r:option<[u64;2],u64>", "borrow r:result<[u64;2],u64>",
    ):
        lib.write_bytes(declaration(plain + "," + bad))
        propose(paths, snapshot(paths), report, "rejected", "declaration_mismatch")
    lib.write_bytes(declaration(plain + "," + checked))
    for bad in (b'[1,2}', b'[1,,]', b'{1,2]', b'1,2  ', b'[1  ]'):
        src.write_bytes(MAIN + b'take(' + bad + b',ok([3,4]),"42"))}')
        propose(paths, snapshot(paths), report, "rejected",
                "declaration_mismatch" if bad == b'[1  ]' else "argument_mismatch")


def narrow(folder):
    src, lib = folder / "app.oil", folder / "lib.oil"
    paths = [src, lib]
    for width in (8, 16, 32):
        kind = f"u{width}"
        maximum = (1 << width) - 1
        declaration = f"fn value(enabled:bool,n:{kind})->u64{{if enabled{{n}}else{{0}}}}"
        lib.write_text(declaration)
        for n in (0, 42, maximum):
            src.write_bytes(MAIN + f'value(true,"{n}"))}}'.encode())
            repaired(paths, str(n), kind, f"{n}\n".encode())

        # Changing only the declared width invalidates the snapshot and
        # the old report, even if the literal also fits the wider type.
        digest = snapshot(paths)
        report = check(paths)
        lib.write_text(declaration.replace(kind, "u64"))
        propose(paths, digest, report, "rejected", "stale_snapshot")
        propose(paths, snapshot(paths), report, "rejected", "declaration_mismatch")

        # Bracketed refinements share expectedType with the plain width.
        lib.write_text(declaration.replace(kind, f"{kind}[0..={maximum}]"))
        propose(paths, snapshot(paths), check(paths), "unsupported", "bounded_parameter")
        lib.write_text(declaration)
        for argument, reason in [
            ('"01"', "noncanonical_decimal"), ('"-1"', "invalid_decimal"),
            ('"1.0"', "invalid_decimal"), ('("1")', "not_literal"), ("true", "type_pair"),
        ]:
            src.write_bytes(MAIN + f"value(true,{argument}))}}".encode())
            propose(paths, snapshot(paths), check(paths), "unsupported", reason)

        # A forged wider type cannot authorize the one-past-maximum value.
        src.write_bytes(MAIN + f'value(true,"{maximum + 1}"))}}'.encode())
        digest = snapshot(paths)
        report = json.loads(check(paths))
        propose(paths, digest, report, "unsupported", "decimal_out_of_range")
        report["diagnostics"][0]["expectedType"] = "u64"
        propose(paths, digest, report, "rejected", "declaration_mismatch")

    src.write_bytes(MAIN + b'wrap_add(7,"35"))}')
    report = json.loads(check([src]))
    report["diagnostics"][0]["expectedType"] = "u8"
    propose([src], snapshot([src]), report, "rejected", "declaration_mismatch")
    report["diagnostics"][0]["expectedType"] = "u24"
    propose([src], snapshot([src]), report, "unsupported", "type_pair")


def unsupported(folder):
    src = folder / "app.oil"
    side = b'fn side()->bytes needs {stdout}{print("side"); "true"}\n'
    for call, reason in [
        ('limit(5)', "missing_argument"), ('limit(5,true,side())', "excess_argument"),
        ('limit(5,true,42)', "excess_argument"), ('limit(5,side())', "not_literal"),
        ('limit(5,("true"))', "not_literal"), ('limit(5,"yes")', "ambiguous_boolean"),
        ('limit(5,"TRUE")', "ambiguous_boolean"), ('limit(5,"1")', "ambiguous_boolean"),
        ('limit(5,1)', "type_pair"), ('limit(5,"true\\n")', "ambiguous_boolean"),
        ('limit(5,if true {"true"} else {side()})', "not_literal"),
        ('limit("007",true)', "noncanonical_decimal"), ('limit("-1",true)', "invalid_decimal"),
        ('limit("18446744073709551616",true)', "invalid_decimal"),
        ('limit("1.0",true)', "invalid_decimal"), ('missing()', "diagnostic"),
    ]:
        src.write_bytes(LIB + side + MAIN + call.encode() + b")}")
        propose([src], snapshot([src]), check([src]), "unsupported", reason)
    src.write_bytes(b'fn f(x:u64[0..=9])->unit{} fn main()->unit{f("10")}')
    propose([src], snapshot([src]), check([src]), "unsupported", "bounded_parameter")
    src.write_bytes(b'fn f<T>(a:T,b:T)->unit{} fn main()->unit{f(1,"2")}')
    propose([src], snapshot([src]), check([src]), "unsupported", "generic_parameter")
    src.write_bytes(LIB + MAIN + b'limit(1,if true {"true"}')
    tail = folder / "tail.oil"
    tail.write_bytes(b'else {"false"}))}')
    paths = [src, tail]
    propose(paths, snapshot(paths), check(paths), "unsupported", "cross_file")


def guards(folder):
    lib = folder / "lib.oil"
    lib.write_bytes(LIB)
    src = folder / "app.oil"
    source = b'// limit(7,"42")\n' + MAIN + b'limit("42",true))}'
    src.write_bytes(source)
    paths = [lib, src]
    digest = snapshot(paths)
    raw = check(paths)
    report = json.loads(raw)
    issue, = report["diagnostics"]
    propose(paths, digest, report)
    propose(paths, digest, check(paths, detail=False), "unsupported", "diagnostic")
    src.write_bytes(source.replace(b'"42"', b'"43"'))
    propose(paths, digest, raw, "rejected", "stale_snapshot")
    src.write_bytes(source)
    lib.write_bytes(LIB.replace(b"flag", b"gate"))
    propose(paths, digest, raw, "rejected", "stale_snapshot")
    lib.write_bytes(LIB)
    propose(paths[::-1], digest, raw, "rejected", "stale_snapshot")
    for bad in [
        b"", b"{}", raw + raw, raw[:40], b" " * 65537,
        raw.replace(b'"byte":', b'"b\\u0079te":0,"byte":', 1),
        dict(report, ok=True), dict(report, schema="other"), dict(report, diagnostics=[]),
        dict(report, diagnostics=[issue, issue]),
    ]:
        propose(paths, digest, bad, "rejected")
    for change in [
        dict(file=str(folder / "unlisted.oil")), dict(byte=-1), dict(endByte=9999),
        dict(endByte=issue["byte"]), dict(byte=True), dict(column=1), dict(line=1),
        dict(combinedByte=issue["byte"]), dict(combinedEndByte=42), dict(callee="other"),
        dict(argumentIndex=1), dict(parameter="flag"), dict(declaration=dict(issue["declaration"], byte=0)),
        dict(file="nul\0"), dict(message="forged"),
        # A valid-looking range inside a comment, with correct coordinates.
        dict(byte=11, endByte=15, combinedByte=len(LIB)+1+11, line=1, column=12),
    ]:
        propose(paths, digest, dict(report, diagnostics=[dict(issue, **change)]), "rejected")
    # Do not let a shortened span turn a nested literal into a bare argument.
    src.write_bytes(MAIN + b'limit(("42"),true))}')
    report = json.loads(check(paths))
    issue, = report["diagnostics"]
    for key in ("byte", "combinedByte", "column"):
        issue[key] += 1
    issue["endByte"] -= 1
    propose(paths, snapshot(paths), report, "rejected", "argument_mismatch")
    src.write_bytes(b"\0")
    assert json.loads(run(TOOL, "snapshot", src, status=2))["reason"] == "nul_in_source"


with tempfile.TemporaryDirectory() as temp:
    root = Path(temp)
    positive(root)
    prior_parameters(root)
    callback_parameters(root)
    signed_and_option_parameters(root)
    result_option_parameters(root)
    record_parameters(root)
    array_parameters(root)
    narrow(root)
    unsupported(root)
    guards(root)
    print(f"Verified guarded proposals, candidate checks and executions, and refusals with {SEED}")
