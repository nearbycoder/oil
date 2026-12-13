"""Generate boundary programs from the language profile and run its argument arrays."""

from itertools import chain, product
import json
import os
from pathlib import Path
import platform
import re
import runpy
import shutil
from string import ascii_uppercase
import subprocess
import sys


BOOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BOOT / "tests/route-cross"))
import routes


MAIN = "fn main()->unit{}"
MAX = 2**64 - 1
OPTION_SAMPLES = {
    "u64": ("42", "print(x)"),
    "bool": ("true", "if x{print(42)}"),
    "bytes": ('"42"', "print(x)"),
}


def run(command, cwd, status=0, *, data=b"", error=False, env=None, wasm_message=None):
    result = subprocess.run(command, cwd=cwd, capture_output=True, input=data, timeout=30, env=env)
    if result.returncode != status or bool(result.stderr) != error:
        raise AssertionError((command, status, result.returncode, result.stdout[:500], result.stderr[:500]))
    if wasm_message is not None:  # Wasm --locations, one input file
        pattern = rb"input 1:\d+:\d+: " + re.escape(wasm_message.encode()) + rb" \d+\n"
        if not re.fullmatch(pattern, result.stderr):
            raise AssertionError((command, wasm_message, result.stderr))
    return result.stdout


def substitutions(records, optional):
    """Infer in field order, annotate in reverse order and read back every field."""
    # Value, expression for print, expected line.
    samples = {
        "u64": ("42", "{}", "42"),
        "bool": ("false", "if {}{{1}}else{{0}}", "0"),
        "bytes": ('"text"', "{}", "text"),
        "slice": ("packed_slice(0,3)", "slice_len({})", "3"),
    }
    types = records["optionFields"]["payloadTypes"] if optional else records["plainFields"]["concreteTypes"]
    params = ascii_uppercase[:records["maxTypeParameters"]]
    fields = ",".join(f"{p.lower()}:option<{p}>" if optional else f"{p.lower()}:{p}" for p in params)
    lines = [f"record Row<{','.join(reversed(params))}>({fields});", "fn main()->unit needs{stdout}{"]
    output = []
    for kinds in product(types, repeat=len(params)):
        values = ",".join(f"some({samples[t][0]})" if optional else samples[t][0] for t in kinds)
        annotation = ",".join(reversed(kinds))
        lines.append(f"if true{{let r=Row({values});let c:Row<{annotation}>=r;")
        for field, kind in zip(params.lower(), kinds):
            _, render, expected = samples[kind]
            if optional:
                lines.append(f'match c.{field}{{some(x){{print({render.format("x")})}}none{{print("-")}}}};')
            else:
                lines.append(f'print({render.format("c." + field)});')
            output.append(expected)
        lines.append("};")
    return "\n".join(lines + ["}"]), ("\n".join(output) + "\n").encode()


def record_limits(records):
    options = records["optionFields"]
    count = records["maxRecordWords"] // options["words"]
    fields = ",".join(f"x{i}:{options['syntax']}" for i in range(count))
    wide = f"record Wide<T>({fields});"
    arguments = records["maxArgumentWords"] // records["maxRecordWords"]
    params = ",".join(f"a{i}:Wide<bool>" for i in range(arguments))
    copies = records["maxLocalSlots"] // records["maxRecordWords"] - arguments
    body = "".join(f"let b{i}=a0;" for i in range(copies))
    full = wide + f"fn take({params})->unit{{{body}}}" + MAIN
    yield "generic-full", full, b""
    yield "generic-word", f"record Wide<T>({fields},extra:T);" + MAIN, "too many record words"
    yield "generic-argument", full.replace(")->unit", ",extra:u64)->unit", 1), "too many argument slots"
    yield "generic-local", full.replace(body, body + "let extra=1;"), "too many local slots (limit 64)"
    names = ascii_uppercase[:records["maxTypeParameters"] + 1]
    fields = ",".join(f"{p.lower()}:{p}" for p in names)
    yield "generic-fifth", f"record R<{','.join(names)}>({fields});" + MAIN, "too many type parameters"


def examples(prefix, entries):
    for label, example in entries.items():
        expected = example["stdout"].encode() if "stdout" in example else example["diagnostic"]
        yield prefix + label, example["source"], expected


def generics(profile, dialect, driver):
    # Concrete option fields also work in the reference compiler. Test function
    # syntax independently so a record parse error cannot mask the distinction.
    for kind in profile["concreteRecordOptionPayloads"]:
        yield "concrete-" + kind, f"""
            record Box(item:option<{kind}>);
            fn main()->unit needs{{stdout}}{{
                match Box(none).item{{some(x){{print(0)}}none{{print(42)}}}}
            }}
        """, b"42\n"
    records = dialect["genericRecords"]
    identity = "fn id<T>(x:T)->T{x}fn main()->unit needs{stdout}{print(id(42))}"
    parse_error = "expected '(', found '<'"
    unsupported = "generic functions are unsupported" if records else parse_error
    yield "generic-function", identity, b"42\n" if driver["genericFunctions"] else unsupported
    box = "record Box<T>(item:option<T>);"
    if records is None:
        yield "generic-record", "record Pair<T>(a:T,b:T);" + MAIN, parse_error
        yield "generic-option", box + MAIN, parse_error
        yield "generic-array", routes.ROUTE + MAIN, parse_error
        return

    yield from examples("example-", records["optionFields"]["examples"])
    yield "plain-substitutions", *substitutions(records, False)
    yield "option-substitutions", *substitutions(records, True)
    yield from record_limits(records)

    # Share the successful programs and their single-edit failures with the
    # cross-target suite. A rejection must give the intended diagnostic.
    cases = runpy.run_path(str(BOOT / "tests/generic-cross/cases.py"))
    for label, source, _, expected in cases["programs"]():
        yield "generic-" + label, source, expected
        for name, bad, (_, _, message) in cases["rejections"](label, source):
            yield "bad-" + name, bad, message

    yield "independent-slice", """
        record Entry<K,V>(key:K,item:option<V>);
        fn main()->unit needs{stdout}{
            let a:Entry<slice,bool>=Entry(packed_slice(0,42),none);
            let b=Entry(item:some(false),..a);
            print(slice_len(b.key))
        }
    """, b"42\n"
    for label, source, message in [
        ("shared-slice", "record Pair<T>(x:T,y:option<T>);fn f(s:slice)->unit{let p=Pair(s,none);}",
         "invalid option payload type"),
        ("nested", "record Bad<T>(x:option<option<T>>);", "invalid option payload type"),
        ("enum", "enum Event{Item(Box<bool>)}", "invalid variant payload type"),
        ("empty", "record R<>(x:u64);", "invalid type parameter"),
        ("lowercase", "record R<t>(x:t);", "invalid type parameter"),
        ("unused", "record R<T,U>(x:option<T>);", "unused type parameter"),
        ("duplicate", "record R<T,T>(x:option<T>);", "duplicate type parameter"),
        ("missing", "fn f(x:Box)->unit{}", "expected record type arguments"),
        ("arity", "record R<T,U>(x:option<T>,y:U);fn f(x:R<u64>)->unit{}", "wrong record type argument count"),
    ]:
        yield "generic-" + label, box + source + MAIN, message
    for label, kind in [("signed", "i64"), ("narrow", "u8"), ("range", "u64[0..=1]")]:
        yield "generic-" + label, box + f"fn f(x:Box<{kind}>)->unit{{}}" + MAIN, "invalid type argument"
    if driver["genericFunctions"]:
        path = BOOT / "tests/generic-options/pass/updates.oil"
        yield "generic-helper", path.read_text(), path.with_suffix(".out").read_bytes()
        for label, signature in [("abstract", "Box<T>"), ("standalone", "option<T>")]:
            yield label, box + f"fn f<T>(x:{signature})->unit{{}}" + MAIN, "invalid option payload type"


def record_arrays(dialect, family):
    """Replay the shared route, layout and rejection cases with the profile's driver arguments."""
    records, fixed, result = (dialect[key] for key in ("genericRecords", "fixedArrays", "result"))
    payload = result["genericRecord"]
    if records is None:
        if payload is not None:
            raise AssertionError(payload)
        return

    fields = records["arrayFields"]
    options = fixed["optionElements"]
    if (not fixed["recordField"] or not options["recordField"]
            or fields["syntax"] != [fixed["operations"]["array_with"]["returns"], options["syntax"]]
            or fields["payloadTypes"] != options["payloadTypes"]
            or not fields["restrictsAllUsesOfParameter"] or fields["unboundNone"] != "compileError"):
        raise AssertionError(fields)
    if (not records["resultPayload"] or records["enumPayload"] or payload["export"]
            or payload["arms"] != ["ok", "err"] or payload["typeArguments"] != list(OPTION_SAMPLES)):
        raise AssertionError(payload)

    # The shared layouts fill both slot budgets at each width. A ninth
    # field is illegal even when the layout would otherwise fit.
    if (records["maxFields"], records["maxRecordWords"], fields["maxRecordWords"],
            result["maxPayloadWords"], result["maxArrayRecordPayloadWords"],
            records["maxArgumentWords"], records["maxLocalSlots"]) != (8, 8, 16, 7, 15, 16, 64):
        raise AssertionError((records, result))
    yield from examples("record-array-example-", fields["examples"])
    yield from examples("record-result-example-", payload["examples"])
    for label, source, _, expected in routes.programs():
        yield "route-" + label, source, expected
    for label, marked, message in routes.rejections(family):
        before, after = marked.split("@")
        yield "bad-route-" + label, before + after + "\n" + MAIN, message


def option_results(result, family, driver):
    """Check direct option successes independently of record fields and oarray."""
    cases = runpy.run_path(str(BOOT / "tests/result-option-cross/cases.py"))
    spec = result["optionSuccess"]
    if result["optionError"] is not False:
        raise AssertionError(result)
    if spec is None:
        # The reference parser stops at the first '<' of the return type.
        for kind, control, _ in cases["lookups"]():
            yield "result-option-" + kind, cases["unwrap"](control), "expected '{', found '<'"
        return

    yield from examples("result-example-", spec["examples"])
    direct = {}
    for label, control, expected in cases["programs"]():
        direct[label] = cases["unwrap"](control)
        yield "result-option-" + label, direct[label], expected

    # Match the advertised pairs to the independent lookup programs.
    if set(spec["payloadTypes"]) != {kind for kind, *_ in cases["PAYLOADS"]}:
        raise AssertionError(spec["payloadTypes"])
    if spec["syntax"] != f'result<{spec["tryBinds"]}, {spec["requiresError"]}>':
        raise AssertionError(spec)
    for kind in spec["payloadTypes"]:
        pair = spec["syntax"].replace("T", kind)
        if pair not in direct[kind]:
            raise AssertionError((kind, pair))

    # The slots case takes eight parameters, then adds 13 copies and a scalar.
    if (spec["localSlots"] != spec["argumentWords"] + 1
            or 8 * spec["argumentWords"] != spec["maxArgumentWords"]
            or (8 + 13) * spec["localSlots"] + 1 != spec["maxLocalSlots"]):
        raise AssertionError(spec)
    for key in ("functionTypeParameter", "nestedOptions", "nestedResults", "export"):
        if spec[key] is not False:
            raise AssertionError(key)

    for label, marked, message in cases["rejections"](family, direct):
        before, after = marked.split("@")
        yield "bad-result-option-" + label, before + after, message
    for label, inner in [("signed", "i64"), ("unit", "unit"), ("record", "Row")]:
        pair = spec["syntax"].replace("T", inner)
        source = f"record Row(n:u64);fn f()->{pair}{{err(0)}}"
        yield "bad-result-option-" + label, source + MAIN, "invalid option payload type"
    for error in ("i64", "bytes", "slice"):
        source = f"fn f()->result<option<bytes>,{error}>{{ok(none)}}"
        yield "bad-result-error-" + error, source + MAIN, "invalid result payload type"
    if driver["genericFunctions"]:
        source = f'fn f<T>(x:T)->{spec["syntax"]}{{err(0)}}'
        yield "result-option-abstract", source + MAIN, "invalid option payload type"
        source = "fn f<T>(x:T)->result<option<bool>,T>{ok(none)}"
        yield "result-error-abstract", source + MAIN, "invalid result payload type"


def option_arrays(dialect, family):
    fixed = dialect["fixedArrays"]
    if fixed is None:
        # Rust rejects both annotations and inferred literals at the opening bracket.
        for kind, (value, _) in OPTION_SAMPLES.items():
            yield "option-type-" + kind, f"fn f(a:[option<{kind}>;1])->unit{{}}" + MAIN, "unknown type '['"
            source = f"fn main()->unit{{let a=[some({value})];}}"
            yield "option-literal-" + kind, source, "expected an expression"
        return

    spec = fixed["optionElements"]
    result = dialect["result"]
    if (set(spec["payloadTypes"]) != OPTION_SAMPLES.keys()
            or spec["payloadTypes"] != result["optionSuccess"]["payloadTypes"]
            or spec["syntax"] != "[option<T>; N]" or spec["minLength"] != 1
            or spec["literalInference"] != "firstElement" or spec["unboundNone"] != "compileError"):
        raise AssertionError(spec)
    for key in ("functionTypeParameter", "nestedOptions", "enumPayload", "optionPayload", "export"):
        if spec[key] is not False:
            raise AssertionError(key)

    # slots.oil fills both budgets, then the shared rejections add one word.
    # Eight four-element arrays are live in full. In pair there are eight
    # three-element results, a four-word tail and a copy of the tail.
    words, tag = spec["wordsPerElement"], fixed["resultTag"]
    full, payload = 4 * words, 3 * words
    if (fixed["maxLength"] * fixed["wordsPerElement"] != fixed["maxArrayWords"]
            or full != fixed["maxArrayWords"] or spec["maxLength"] != 4
            or spec["maxResultLength"] != result["maxPayloadWords"] // words
            or 2 * full != fixed["maxArgumentWords"] or 8 * full != fixed["maxLocalSlots"]
            or 2 * (payload + tag["argumentWords"]) + 4 != fixed["maxArgumentWords"]
            or 8 * (payload + tag["localSlots"]) + 8 != fixed["maxLocalSlots"]):
        raise AssertionError(fixed)

    # Only the element type and checked update limit change from u64 arrays.
    returns = {
        "a[K]": result["optionSuccess"]["tryBinds"],
        "array_with": spec["syntax"],
        "array_get": result["optionSuccess"]["syntax"],
        "array_set": f'result<{spec["syntax"]}, {result["arraySuccessRequiresError"]}>',
    }
    for op, ty in returns.items():
        expected = dict(fixed["operations"][op], returns=ty)
        if op == "array_set":
            expected["maxLength"] = spec["maxResultLength"]
        if spec["operations"][op] != expected:
            raise AssertionError((op, spec["operations"][op], expected))

    yield from examples("option-array-example-", spec["examples"])
    cases = runpy.run_path(str(BOOT / "tests/option-array-cross/cases.py"))
    for label, source, expected in chain(cases["programs"](), cases["direct"](family == "native")):
        yield "option-array-" + label, source, expected
    for label, marked, message in cases["rejections"](family):
        before, after = marked.split("@")
        yield "bad-option-array-" + label, before + after + "\n" + MAIN, message

    yield "option-array-field", """
        record Row(a:[option<bool>;1]);
        fn main()->unit needs{stdout}{
            let row=Row([none]);
            match row.a[0]{none{print(42)}some(x){print(0)}}
        }
    """, b"42\n"
    for inner in ("unit", "Row"):
        source = f"record Row(n:u64);fn f(a:[option<{inner}>;1])->unit{{}}"
        yield "option-array-inner-" + inner, source + MAIN, "invalid option payload type"
    source = f"fn f(r:result<[option<bool>;1],u64[0..={MAX}]>)->unit{{}}"
    yield "option-array-ranged-error", source + MAIN, "invalid result payload type"


def arrays(spec):
    """One program exercises each supported length, including the last hit and a full-width miss."""
    ops = spec["operations"]
    constants = [f"const TOP:u64={MAX};"]
    functions = ["fn replacement()->u64 needs{stdout}{print(99);42}"]
    calls, output = [], []
    for n in range(spec["minLength"], spec["maxLength"] + 1):
        width = f"W{n}"
        constants.append(f"const {width}:u64=1+{n-1};")
        literal = ",".join(["0"] * (n - 1) + ["TOP"])
        fixed = ops["array_with"]["returns"].replace("N", width)
        changes = ""
        if n <= ops["array_set"]["maxLength"]:
            updated = ops["array_set"]["returns"].replace("N", width)
            changes = f"""
                let update:{updated}=array_set(a,i,replacement());
                match update {{ok(c){{print(c[{width}-1])}}err(e){{print(0);print(e)}}}};
            """
        functions.append(f"""
            fn probe{n}(i:u64)->unit needs{{stdout}}{{
                let a:[{spec["element"]};{width}]=[{literal}];
                let b:{fixed}=array_with(a,{width}-1,13);
                let last:{ops["a[K]"]["returns"]}=b[{width}-1];
                print(last);
                let read:{ops["array_get"]["returns"]}=array_get(a,i);
                match read {{ok(v){{print(v)}}err(e){{print(0);print(e)}}}};
                {changes}
                print(a[{width}-1])
            }}
        """)
        for index in (n - 1, n, MAX):
            calls.append(f"probe{n}({index});")
            output.extend([13, MAX] if index < n else [13, 0, index])
            if changes:
                if index < n or ops["array_set"]["evaluatesReplacementOnMiss"]:
                    output.append(99)
                output.extend([42] if index < n else [0, index])
            output.append(MAX)
    source = "\n".join(constants + functions + ["fn main()->unit needs{stdout}{", *calls, "}"])
    return source, "".join(f"{value}\n" for value in output).encode()


def programs(constants, dialect, strict):
    # A None output denotes a rejection. Keep each invalid feature isolated.
    count, depth = constants["maxDeclarations"], constants["maxDepth"]
    table = "".join(f"const C{i}:u64={i};" for i in range(1, count))
    nested = "(" * depth + "1" + ")" * depth
    full = table + f"const LAST:u64={nested};"
    yield "capacity", full + MAIN, b""
    yield "constant-count", full + "const EXTRA:u64=0;" + MAIN, None
    yield "constant-depth", f"const DEEP:u64=({nested});" + MAIN, None
    yield "constants", f"""
        const A:u64=5;
        const B:u64[1..=A+4]=A*2/2+3-2&7^3|8%4;
        fn number()->result{{ok({MAX})}}
        fn main()->unit needs{{stdout}}{{
            print(B);
            match number(){{ok(n){{print(n)}}err(e){{print(0)}}}}
        }}
    """, f"5\n{MAX}\n".encode()
    for name, source in [
        ("forward", "const X:u64=Y;const Y:u64=1;"),
        ("late", "fn f()->unit{}const X:u64=1;"),
        ("range", "const X:u64[1..=2]=3;"),
        ("overflow", f"const X:u64=({MAX}+1)*0;"),
        ("division", "const X:u64=1/0;"),
        ("call", "const X:u64=wrap_add(1,2);"),
    ]:
        yield name, source + MAIN, None

    result = dialect["result"]
    yield "typed", "fn f()->result<u64,u64>{ok(42)}" + MAIN, b"" if result["typed"] else None
    spec = dialect["fixedArrays"]
    yield "literal", "fn main()->unit{let a=[42];}", b"" if spec else None
    if not spec:
        return
    yield "arrays", *arrays(spec)
    yield "precedence", """
        fn main()->unit needs{stdout}{print(array_get(array_with(array_set(42))))}
        fn array_get(n:u64)->u64{n}
        fn array_with(n:u64)->u64{n}
        fn array_set(n:u64)->u64{n}
    """, b"42\n"
    yield "unread", "fn main()->unit{let r=array_get([42],0);}", None if strict else b""
    limit = result["maxPayloadWords"]
    for n in (limit, limit + 1):
        fields = ",".join(f"x{i}:u64" for i in range(n))
        source = f"record R({fields});fn pass(x:result<R,R>)->result<R,R>{{x}}"
        yield f"record-{n}", source + MAIN, b"" if n == limit else None
    for name, pair in [
        ("wide-payload", f"[u64;{limit+1}],u64"),
        ("error-array", "u64,[u64;1]"),
        ("wrong-error", "[u64;1],bool"),
    ]:
        yield name, f"fn pass(x:result<{pair}>)->result<{pair}>{{x}}" + MAIN, None
    for n in (spec["minLength"] - 1, spec["maxLength"] + 1):
        yield f"length-{n}", f"fn pass(a:[u64;{n}])->[u64;{n}]{{a}}" + MAIN, None
    wide = spec["operations"]["array_set"]["maxLength"] + 1
    bad = f"fn f(a:[u64;{wide}])->unit{{" + "match array_set(a,0,42){ok(b){}err(e){}}}"
    yield "wide-update", bad + MAIN, None
    for name, expr in [
        ("read-past", "a[1]"), ("with-past", "array_with(a,1,2)"),
        ("read-local", "a[i]"), ("with-local", "array_with(a,i,2)"),
        ("get-index", "array_get(a,true)"), ("set-index", "array_set(a,true,0)"),
    ]:
        yield name, f"fn main()->unit{{let a=[1];let i=0;let _discard_test={expr};}}", None


def extensions(lowering):
    yield "oarray", "local", """
        fn main()->unit needs{stdout}{
            let a=[10,20];let last=1;let b=array_with(a,last,42);print(b[last])
        }
    """, b"42\n"
    elements = {
        "i64": ("-42", "print(a[0])"),
        "bool": ("true", "if a[0]{print(42)}"),
        "record": ("R(42)", "print(a[0].n)"),
    }
    for i, kind in enumerate(lowering["oarray"]["additionalElements"]):
        value, body = elements[kind]
        element = "R" if kind == "record" else kind
        source = "record R(n:u64);fn main()->unit needs{stdout}{" + f"let a:[{element};1]=[{value}];{body}}}"
        yield "oarray", f"element-{i}", source, b"-42\n" if kind == "i64" else b"42\n"
    # Option elements are native. A local constant index still needs lowering.
    for kind, (value, body) in OPTION_SAMPLES.items():
        yield "oarray", "local-" + kind, f"""
            fn main()->unit needs{{stdout}}{{
                let a:[option<{kind}>;1]=[some({value})];let i=0;
                match a[i]{{some(x){{{body}}}none{{}}}}
            }}
        """, b"42\n"
    ranking = (BOOT / "tools/oprotocol/ranking.oprotocol").read_text()
    yield "oprotocol", "ranking", ranking, b"High bid 42\nOpen route in minutes 9\n"


def lowering_programs(driver, work, runner, target):
    for tool in ("oarray", "oprotocol"):
        run([BOOT / "tools" / tool / "build.sh", work / tool, target], work)
    for tool, label, source, expected in extensions(driver["lowering"]):
        # Every example must fail before lowering and run successfully afterwards.
        yield label, source, None
        lowered = run([*runner, work / tool], work, data=source.encode())
        yield "lowered-" + label, lowered.decode(), expected


def check(command, work, status, diagnostic=None):
    report = json.loads(run(command, work, status))
    if (report["schema"] != "oil.check.v1" or report["ok"] is not (status == 0)
            or len(report["diagnostics"]) != int(status != 0)
            or (status and report["diagnostics"][0]["code"] == "io")
            or (diagnostic and report["diagnostics"][0]["message"] != diagnostic)):
        raise AssertionError((command, diagnostic, report))


def checked_flags(command, work, driver, target):
    checked = driver["checked"]
    flag, implied = checked["flag"], checked["implies"]
    if (flag != "--checked" or implied != ["--must-use", "--strict-borrows"]
            or not checked["rejectsUnprovedTrackedWrites"]):
        raise AssertionError(checked)
    query = [*command, "check", "--json"]
    status = driver["checkErrorExit"]
    check([*query, flag, flag, "constants.oil"], work, status, "duplicate --checked")
    check([*query, flag, "unread.oil"], work, status,
          "discarded result (use it on every path or bind with let _discard_REASON)")

    # Only the opt-in mode refuses an unresolved destination during this loan.
    helper = "fn edit(p:u64)->u64 needs{native}{packed_set(p,35)}"
    for label, call, diagnostic in [
        ("clear", "edit(15)", None),
        ("overlap", "edit(14)", "write overlaps borrowed slice"),
        ("direct", "packed_set(cell(99),35)", "cannot prove write disjoint from borrowed slice"),
        ("helper", "edit(cell(99))", "cannot prove helper write disjoint from borrowed slice"),
    ]:
        source = f"checked-{label}.oil"
        program = helper + "fn main()->unit needs{native}{borrow v=packed_slice(14,1);let n=" + call + ";}"
        (work / source).write_text(program)
        strict = diagnostic if label == "overlap" else None
        check([*query, *implied, source], work, status if strict else 0, strict)
        check([*query, flag, source], work, status if diagnostic else 0, diagnostic)
        output = work / f"checked-{label}"
        build = [*command, "build", flag, source, "-o", output]
        if target:
            build.extend(["--target", target])
        if run(build, work, status if diagnostic else 0, error=bool(diagnostic)):
            raise AssertionError(build)
        if output.exists() != (diagnostic is None):
            raise AssertionError(output)


def flags(command, work, name, driver, target):
    # Invoke each mutually exclusive JSON mode separately. On PE an extra
    # flag is actually a file name. Rust accepts exactly SOURCE --json.
    source = "constants.oil"
    if name not in ("linux", "macos-arm64") and driver["checked"] is not None:
        raise AssertionError(driver["checked"])
    if not driver["checkArgs"]:
        # Like PE, the Wasm generator interprets the unsupported flag as a path.
        paths = dict(source=source, output="checked")
        args = [arg.format(**paths) for arg in driver["buildArgs"]]
        args.insert(args.index(source), "--checked")
        run([*command, *args], work, 2, error=True, wasm_message="cannot open source")
        return
    modes = driver["checkModes"]
    if name in ("linux", "macos-arm64"):
        if modes != ["--all", "--detail"]:
            raise AssertionError(modes)
        for mode in modes:
            check([*command, "check", "--json", mode, source], work, 0)
        checked_flags(command, work, driver, target)
    else:
        if modes:
            raise AssertionError(modes)
        if name == "windows-x64":
            run([*command, "check", source, "--json"], work, 2, error=True)
        elif name == "rust":
            run([*command, "check", "--json", source], work, 2, error=True)
        for flag in ("--all", "--detail", "--must-use", "--strict-borrows", "--checked"):
            if name == "windows-x64":
                report = json.loads(run([*command, "check", "--json", flag, source], work, 2))
                issue, = report["diagnostics"]
                if issue["code"] != "io" or issue["file"] != flag:
                    raise AssertionError(report)
            else:
                run([*command, "check", source, "--json", flag], work, 1, error=True)


def additions(dialect, driver):
    cells = dialect["signedCells"]
    if cells:
        yield from examples("signed-cell-04-", cells["examples"])
        yield "signed-cell-bounds-04", f"""
            fn main()->unit needs{{native,stdout}}{{
                let i={cells['count'] - 1};
                print({cells['write']}(i,-9223372036854775808));
                print({cells['read']}(i));
                print(cell(i))
            }}
        """, b"-9223372036854775808\n-9223372036854775808\n9223372036854775808\n"
    enums = dialect["genericEnums"]
    if enums:
        yield from examples("enum-04-", enums["examples"])
        yield "enum-instance-04", """
            enum Item<T> { Empty, Value(T) }
            fn main()->unit needs{stdout}{
                let n=Item<bool>::Value(true);
                match n{Item.Empty{print(0)} Item.Value(v){if v{print(42)}}}
            }
        """, b"42\n"
    if driver["collectionLoops"]:
        yield "collection-04", """
            fn main()->unit needs{stdout}{
                let ids=[40,1];
                for i,id in ids { write(wrap_add(i,id)) };
                for c in "A" { print(c) }
            }
        """, b"40265\n"
    if dialect["interpolation"]:
        yield "interpolation-04", """
            fn main()->unit needs{stdout}{
                let n=42; print(f"{{answer}} {n}")
            }
        """, b"{answer} 42\n"
        if driver["formatInterpolation"]:
            yield "format-04", """
                fn main()->unit needs{stdout,native}{
                    match format(0,10,f"item {42}"){ok(s){print(s)} err(code){print(code)}}
                }
            """, b"item 42\n"
    cleanup = driver["blockCleanup"]
    if cleanup:
        assert cleanup["order"] == "lifo" and cleanup["argumentEvaluation"] == "registration"
        yield "cleanup-04", """
            fn mark(x:u64)->unit needs{stdout}{print(x)}
            fn early()->result needs{stdout}{
                on_exit mark(3); on_exit mark(2); mark(1); err(4)
            }
            fn main()->unit needs{stdout}{
                match early(){ok(n){print(n)}err(code){print(code)}}
            }
        """, b"1\n2\n3\n4\n"
        yield "cleanup-limit-04", ("fn finish()->unit{} fn main()->unit{" +
                                  "on_exit finish();" * (cleanup["maxActive"] + 1) + "}"), \
            f"too many active cleanups (limit {cleanup['maxActive']})"


def exercise(profile, tmp, name, command, runner, target=None):
    driver = profile["drivers"][name]
    dialect = profile["dialects"][driver["dialect"]]
    work = tmp / (target or name)
    work.mkdir()
    strict = name in ("linux", "macos-arm64")
    magic = {"windows-x64": b"MZ", "macos-arm64": b"\xcf\xfa\xed\xfe"}
    accepted = rejected = 0
    family = "wasm" if name.startswith("wasm") else "pe" if name == "windows-x64" else "native"
    cases = chain(additions(dialect, driver), programs(profile["constants"], dialect, strict),
                  generics(profile, dialect, driver),
                  record_arrays(dialect, family),
                  option_results(dialect["result"], family, driver), option_arrays(dialect, family))
    if name == "linux":
        cases = chain(cases, lowering_programs(driver, work, runner, target))
    for label, text, expected in cases:
        # Bytes are exact stdout. A string requests a specific rejection, None any rejection.
        rejected_case = not isinstance(expected, bytes)
        source, output = work / f"{label}.oil", work / label
        source.write_text(text)
        paths = dict(source=source.name, output=output.name, target=target)
        if driver["checkArgs"]:
            args = [arg.format(**paths) for arg in driver["checkArgs"]]
            check([*command, *args], work, driver["checkErrorExit"] if rejected_case else 0,
                  expected if rejected_case else None)
        build = [*command, *(arg.format(**paths) for arg in driver["buildArgs"])]
        if rejected_case:
            if not driver["checkArgs"]:
                if run(build, work, 2, error=True, wasm_message=expected) or output.exists():
                    raise AssertionError(build)
            rejected += 1
            continue
        if run(build, work) or not output.stat().st_size:
            raise AssertionError(build)
        if name in magic and not output.read_bytes().startswith(magic[name]):
            raise AssertionError(f"{build} produced the wrong image format")
        if runner is not None:
            actual = run([*runner, output], work)
            if actual != expected:
                raise AssertionError((build, expected, actual))
        accepted += 1
    flags(command, work, name, driver, target)
    action = "ran" if runner is not None else "built only"
    print(f"{work.name} language probes: {accepted} {action}, {rejected} rejected")


def verify(profile, tmp, seed, guest, emulator, rust, guest_seed=None):
    if profile["schema"] != "oil.profile.language.v1" or profile["ok"] is not True:
        raise AssertionError(profile)
    host = {"x86_64": "linux-x64", "aarch64": "linux-arm64"}[platform.machine()]
    if set(profile["drivers"]["linux"]["targets"]) != {host, guest}:
        raise AssertionError(profile["drivers"]["linux"])
    exercise(profile, tmp, "linux", [seed], [], host)
    if emulator:
        compiler = guest_seed.resolve() if guest_seed else BOOT / "seeds" / f"oil-{guest}"
        exercise(profile, tmp, "linux", [emulator, compiler], [emulator], guest)

    targets = BOOT / "targets"
    pe, wasm = tmp / "pe", tmp / "wasm-generator"
    for folder, parts, output in [
        ("windows", "source expressions statements pe x64 main", pe),
        ("wasm", "source binary compile", wasm),
    ]:
        sources = [targets / folder / f"{part}.oil" for part in parts.split()]
        run([seed, "build", *sources, "-o", output], tmp)
    exercise(profile, tmp, "windows-x64", [pe], None)
    node = shutil.which("node")
    for mode in ("wasm", "wasm-runtime"):
        runner = [node, BOOT / "tests/portable/run.mjs"] if node else None
        exercise(profile, tmp, mode, [wasm], runner)
    mac = tmp / "mac"
    run([targets / "macos/rebuild.sh", mac], tmp, env=dict(os.environ, OIL_SEED=str(seed)))
    exercise(profile, tmp, "macos-arm64", [mac / "oil-cross"], None)
    reference = BOOT.parent / "target/release/oil"
    if rust or reference.is_file():
        exercise(profile, tmp, "rust", [(rust or reference).resolve()], [])
    else:
        print("Rust CLI probes skipped (provide --rust PATH)")
