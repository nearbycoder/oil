"""Route inputs, v0.2 source equivalents and independent output predictions."""
from pathlib import Path
from string import Template
from layout import layouts, slot_failures

HERE = Path(__file__).resolve().parent
MAX = 2**64 - 1
ROUTE = "record Route<T>(id: u64, stops: [option<T>; 3]);"


def matrix(kind, values, display):
    """All presence masks. Recover the first stop from each possible index."""
    def literal(x):
        if x is None:
            return "none"
        return f'some("{x}")' if kind == "bytes" else f"some({x})"

    def dump(key, row):
        return f"{key}:" + "".join("-" if x is None else f"<{x}>" for x in row)

    calls, lines = [], []
    for mask in range(8):
        key = MAX - mask
        row = [x if mask & (1 << i) else None for i, x in enumerate(values)]
        original = dump(key, row)
        slots = ", ".join(map(literal, row))
        # A later present stop can determine T. The empty row needs context.
        annotation = "" if mask and row[0] is None else f": Route<{kind}>"
        calls.append(f"if true {{\n        let r{annotation} = Route({key}, [{slots}]);")
        for index in (0, 1, 2, 3, 2**32 + 1, 2**63 + 2, MAX):
            calls.append(f"    test(r, {index});")
            if index < len(row):
                updated = row.copy()
                updated[0] = row[index]
                text = dump((key + 1) & MAX, updated)
                answer = f"+{text}|!{text}"
            else:
                answer = f"!{index}|{index}"
            lines.append(f"{answer} {original} {original}")
        calls.append("};")
    lines.append("closed|0")
    source = Template((HERE / "route.oil.in").read_text()).substitute(
        kind=kind, display=display, cases="\n    ".join(calls))
    # v0.2 can store three option fields and carry their concrete record
    # through either arm. Reconstruct the standalone array only for lookup.
    option = f"option<{kind}>"
    fields = f"record Route(id: u64, a: {option}, b: {option}, c: {option});"
    control = source.replace(ROUTE, fields).replace(f"Route<{kind}>", "Route")
    control = control.replace("fn select_stop", f"""fn route(id: u64, row: [{option}; 3]) -> Route {{
    Route(id, row[0], row[1], row[2])
}}

fn select_stop""")
    control = control.replace("= Route(", "= route(")
    control = control.replace("array_get(r.stops,", "array_get([r.a, r.b, r.c],")
    control = control.replace("stops: array_with(r.stops, 0, value)", "a: value")
    for i, field in enumerate("abc"):
        control = control.replace(f"r.stops[{i}]", f"r.{field}")
    return kind, source, control, ("\n".join(lines) + "\n").encode()


def flow():
    source = (HERE / "flow.oil").read_text()
    control = source.replace(ROUTE, """record Route(id: u64, a: option<bytes>, b: option<bytes>, c: option<bytes>);

fn make(stops: [option<bytes>; 3], id: u64) -> Route {
    Route(id, stops[0], stops[1], stops[2])
}
fn replace(stops: [option<bytes>; 3], id: u64, original: Route) -> Route {
    Route(id: id, a: stops[0], b: stops[1], c: stops[2], ..original)
}
fn change(stops: [option<bytes>; 3], original: Route) -> Route {
    Route(a: stops[0], b: stops[1], c: stops[2], ..original)
}""").replace("Route<bytes>", "Route")
    control = control.replace("Route(stops: [", "make([").replace("id: number", "number")
    control = control.replace("Route(stops: array_with(a,", "replace(array_with(a,").replace("..base(r)", "base(r)")
    control = control.replace("Route(stops: array_with(b.stops,", "change(array_with(b.stops,").replace("..b)", "b)")
    for i, field in enumerate("abc"):
        control = control.replace(f"r.stops[{i}]", f"r.{field}")
    for name in "rb":
        control = control.replace(f"{name}.stops", f"[{name}.a, {name}.b, {name}.c]")
    return "flow", source, control, (HERE / "flow.out").read_bytes()


def programs():
    yield matrix("u64", ("0", str(2**63), str(MAX)), "v")
    yield matrix("bool", ("false", "true", "true"), 'if v { "true" } else { "false" }')
    yield matrix("bytes", ("", "east", "west"), "v")
    yield flow()
    yield layouts()
    yield "types", (HERE / "types.oil").read_text(), None, (HERE / "types.out").read_bytes()
    # Seven hits, a miss on the shorter destination, then eight misses
    # on the source. All sixteen positions repeat equally often.
    total = (65536 // 16) * (sum(range(30, 37)) + sum(range(7, 16)))
    expected = f"{total}\n6\n0-OK-8yes401112131499\n0FOK-8yes41112131415\n"
    yield "words", (HERE / "words.oil").read_text(), None, expected.encode()


def rejections(family):
    """The @ in each independent input marks the primary diagnostic byte."""
    pe, wasm = family == "pe", family == "wasm"

    # Array fields do not relax the logical field count, the limits on
    # non-array records or the payload limits for direct arrays and enums.
    yield "ninth-field", "record R(a:[u64;8],b:u64,c:u64,d:u64,e:u64,f:u64,g:u64,h:u64,@i:u64);", "too many record fields"
    for name, fields in [
        ("seventeen", "a:[u64;8],b:[u64;8],@c:bool"),
        ("straddle", "a:[u64;7],b:[u64;8],@c:[option<u64>;1]"),
        ("plain-nine", "a:option<bool>,b:option<bool>,c:option<bool>,d:option<bool>,@e:u64"),
    ]:
        yield name, f"record R({fields});", "too many record words"
    for name, decl in [
        ("recursive", "record Tree(id:u64,@child:Tree);"),
        ("recursive-generic", "record List<T>(head:[option<T>;1],@tail:List<T>);"),
    ]:
        yield name, decl, "recursive record layout"

    for name, decl, ty in [
        ("sixteen", "record R(a:[u64;8],b:[u64;8]);", "R"),
        ("generic-sixteen", "record R<T>(a:[option<T>;4],b:[u64;8]);", "R<bytes>"),
        ("plain-eight", "record R(a:option<u64>,b:option<u64>,c:option<u64>,d:option<u64>);", "R"),
        ("generic-eight", "record R<T>(a:option<T>,b:option<T>,c:option<T>,d:option<T>);", "R<bool>"),
        ("slice", "record R<T>(x:T);", "R<slice>"),
        ("missing-type", ROUTE, "Route"),
    ]:
        for side, pair in [("ok", f"@{ty},u64"), ("err", f"u64,@{ty}")]:
            yield f"{name}-{side}", decl + f"fn f(x:result<{pair}>)->unit{{}}", "invalid result payload type"
    for name, pair in [
        ("option-error", "u64,@option<u64>"), ("option-record", "@option<bool>,Route<bool>"),
        ("words-eight", "@[u64;8],u64"), ("options-four", "@[option<bytes>;4],u64"),
        ("array-error", "Route<bool>,@[u64;3]"), ("array-record", "@[u64;3],Route<bool>"),
    ]:
        yield name, ROUTE + f"fn f(x:result<{pair}>)->unit{{}}", "invalid result payload type"
    yield "enum", "record R(a:[u64;8]);enum E{Row(@R)}", "invalid variant payload type"
    yield "enum-generic", ROUTE + "enum E{Row(@Route<u64>)}", "invalid variant payload type"
    yield "option-record-inner", ROUTE + "fn f(x:option<@Route<u64>>)->unit{}", "invalid option payload type"

    for n in ("0", "4+1", str(MAX)):
        yield f"stops-{n}", f"record R<T>(x:[option<T>;@{n}]);", "option array length must be 1..4"
    for n in ("0", "3*3", str(MAX)):
        yield f"words-{n}", f"record R(x:[u64;@{n}]);", "array length must be 1..8"
    for name, expr, error in [
        ("overflow", f"({MAX}@+1)%3+1", "possible addition overflow"),
        ("underflow", "(0@-1)+2", "possible underflow"),
        ("division", "3@/(2-2)", "possible division by zero"),
    ]:
        yield name, f"record R<T>(x:[option<T>;{expr}]);", error
    for i, ty in enumerate(("T", "bool", "bytes", "[u64;1]")):
        params = "<T>" if ty == "T" else ""
        yield f"element-{i}", f"record R{params}(x:[@{ty};1]);", "array element type must be u64"
    for i, ty in enumerate(("option<u64>", "slice", "u8", "u64[0..=1]", "[u64;1]")):
        yield f"inner-{i}", f"record R(x:[option<@{ty}>;2]);", "invalid option payload type"
        message = "invalid option payload type" if ty == "slice" else "invalid type argument"
        yield f"substitution-{i}", ROUTE + f"fn f(r:Route<@{ty}>)->unit{{}}", message

    for name, bad, error in [
        ("past", "let x=r.stops[@3];", "array index out of bounds"),
        ("huge", f"let x=r.stops[@{MAX}];", "array index out of bounds"),
        ("with-past", "let x=array_with(r.stops,@(2+1),none);", "array index out of bounds"),
        ("local", "let i=1;let x=r.stops[@i];", "unknown constant"),
        ("dynamic-with", "let x=array_with(r.stops,@r.id,none);", "unknown constant"),
        ("index", "let x=array_get(r.stops,@false);", "array index must be u64"),
        ("replace", "let x=array_with(r.stops,0,@some(42));", "array replacement type mismatch"),
        ("set", "let x=array_set(r.stops,0,@true);", "array replacement type mismatch"),
        ("write", "r.stops[0]@=none;", "arrays are immutable"),
        ("width", "let x=Route(1,@[some(false),none]);", "record field type mismatch"),
        ("same-words", "let x=Route(1,@[0,1,2,3,4,5]);", "record field type mismatch"),
        ("inference", "let x=@Route(1,[none,none,none]);", "cannot infer option payload"),
        ("standalone", "let x=[@none,some(false)];", "cannot infer option payload"),
        ("empty-short", "let x=Route(1,@[none]);", "record field type mismatch"),
        ("later-mixed", "let x=Route(1,[none,some(0),@some(false)]);", "mixed array element types"),
        ("later-base", "let x=Route(stops:[none,some(0),none],..@r);", "record update base type mismatch"),
        ("base", "let x=Route(stops:[some(0),none,none],..@r);", "record update base type mismatch"),
        ("projection", "let x:[option<u64>;3]=r.stops@;", "binding type mismatch"),
        ("binding", "let x:Route<bytes>=r@;", "binding type mismatch"),
        ("set-four", "let x=array_set(@[some(0),none,none,none],0,none);",
         "array_set result supports at most 3 option elements"),
    ]:
        yield name, ROUTE + "fn f(r:Route<bool>)->unit{" + bad + "}", error

    link = "record Link<T>(stops:[option<T>;2],flag:T);"
    yield "later-field", link + "fn f()->unit{let x=Link([none,some(0)],@true);}", "type argument mismatch"
    yield "later-slice", link + "fn f(s:slice)->unit{let x=Link([none,none],@s);}", "invalid option payload type"
    both = "record Pair<T>(a:[option<T>;1],b:[option<T>;2]);"
    yield "repeated", both + "fn f()->unit{let r=Pair([some(0)],@[some(false),none]);}", "type argument mismatch"
    yield "reversed", both + 'fn f()->unit{let r=Pair(b:[some(""),none],a:@[some(1)]);}', "type argument mismatch"
    yield "unrelated", ROUTE + ROUTE.replace("Route", "Twin") + (
        "fn take(r:Route<u64>)->unit{}fn f(t:Twin<u64>)->unit{@take(t)}"), "record argument mismatch"

    # The two sides share a layout. A bad substitution on an inactive
    # arm must still make two function signatures incompatible.
    good = "result<Route<u64>,Route<bool>>"
    for side, other in [("ok", good.replace("u64", "bytes")), ("err", good.replace("bool", "bytes"))]:
        call = "take(@x)" if wasm else "take(x@)" if pe else "@take(x)"
        receive = f"fn take(r:{good})->unit{{match r{{ok(a){{}}err(e){{}}}}}}"
        yield "call-" + side, ROUTE + receive + f"fn f(x:{other})->unit{{{call}}}", "result argument mismatch"
        expr = f"@{side}(r)" if wasm else f"{side}(@r)"
        yield ("payload-" + side, ROUTE + f"fn f(r:Route<bytes>)->{good}{{{expr}}}",
               "result payload type mismatch")
        yield ("pair-" + side, ROUTE + f"fn f(x:{other})->unit{{let y:{good}=x@;}}",
               "binding type mismatch")
    yield ("try-error", ROUTE + "fn f(x:result<u64,Route<bool>>)->result<u64,Route<u64>>{let a=@try x;ok(a)}",
           "try error type mismatch")
    yield ("try-array", ROUTE + "fn f(r:Route<u64>)->result<Route<u64>,bool>{let x=@try array_get(r.stops,0);ok(r)}",
           "try error type mismatch")
    yield ("branch", ROUTE + f"fn f(x:{good},y:{good.replace('bool','bytes')})->unit{{let z=if true{{x}}else{{y}}@;}}",
           "branches have different types")
    # Only the fourth type argument differs. Check the high bits on each side.
    four = "record R<A,B,C,D>(a:A,b:B,c:C,d:[option<D>;1]);"
    for side, a, b in [("ok", "R<u64,bool,bytes,bool>", "u64"), ("err", "u64", "R<u64,bool,bytes,bool>")]:
        one = f"result<{a},{b}>"
        other = one.replace("bytes,bool", "bytes,u64")
        yield "four-" + side, four + f"fn f(x:{one})->unit{{let y:{other}=x@;}}", "binding type mismatch"

    producer = ROUTE + "fn make(r:Route<u64>)->result<Route<u64>,u64>{ok(r)}"
    discard = "make(r)@;" if pe else "make(r);@" if wasm else "@make(r);"
    message = ("unused value" if pe else "unused expression" if wasm else
               "discarded result (use it on every path or bind with let _discard_REASON)")
    yield "discard", producer + "fn f(r:Route<u64>)->unit{" + discard + "}", message
    effect = "cell(0)@" if pe else "@cell(0)"
    yield ("effect", ROUTE + "fn f()->Route<u64>{Route(1,[some(0),none,some(" + effect + ")])}",
           "workspace requires native" if pe else "missing effect")
    if not pe:
        yield "export-record", ROUTE + "export fn f(x:Route<bool>@)->unit{}", "export requires scalar parameters"
    if wasm:
        message = "cannot export typed result: host ABI requires result<u64, u64>"
        yield "export-result", ROUTE + f"export fn f(x:@{good})->unit{{}}", message
    yield from slot_failures()
