"""Exercise every physical width around the old and new record limits."""
MAX = 2**64 - 1


def shape(width):
    if width < 7:
        return f"record Car{width}(words: [u64; {width}]);", f"Car{width}", width, 0
    stops = 2 if width < 10 else 3 if width < 14 else 4
    words = width - 2 * stops - 1
    decl = f"record Car{width}<T>(words: [u64; {words}], stops: [option<T>; {stops}], active: bool);"
    return decl, f"Car{width}<u64>", words, stops


def saturated(width, extra=""):
    """One parameter and guards use 16 words. Copy until all 64 slots are live."""
    _, t, _, _ = shape(width)
    tag = int(width < 16)
    if tag:
        t = f"result<{t}, {t}>"
    params = [f"g{i}: u64" for i in range(16 - width)]
    params.insert(len(params) // 2, f"x: {t}")
    if extra == "argument" and width == 1:
        # Keep all 16 parameter names so the word limit fails first.
        params[0] = "g0: [u64; 2]"
    elif extra == "argument":
        params.append("more: u64")
    copies, remainder = divmod(64 - 16 - tag, width + tag)
    lets = ["let c1 = x;"] + [f"let c{i+1} = c{i};" for i in range(1, copies)]
    lets += [f"let pad{i} = {i};" for i in range(remainder)]
    if extra == "local":
        lets.append("let @extra = 0;")
    start = "@" if extra == "argument" else ""
    guards = " ".join(f"write(g{i});" for i in range(16 - width))
    if extra == "argument" and width == 1:
        guards = guards.replace("write(g0)", "write(g0[0])")
    return f"""
fn full{width}({', '.join(params)}) -> unit needs {{ stdout }} {start}{{
    {' '.join(lets)}
    {guards} report{width}(c{copies})
}}
"""


def slot_failures():
    for width in range(1, 17):
        decl, ty, _, _ = shape(width)
        arg = f"result<{ty}, {ty}>" if width < 16 else ty
        body = "match r{ok(a){}err(b){}}" if width < 16 else ""
        report = f"fn report{width}(r:{arg})->unit{{{body}}}"
        for extra, message in (("argument", "too many argument slots"), ("local", "too many local slots (limit 64)")):
            yield f"{extra}-{width}", decl + report + saturated(width, extra), message


def layouts():
    records, functions, controls, main, baseline, expected = [], [], [], [], [], []
    show = """
fn show(x: option<u64>) -> unit needs { stdout } {
    match x { some(n) { write("<"); write(n); write(">") } none { write("-") } }
}
"""

    def render(nums, options, active):
        return ("".join(f"{x}/" for x in nums) +
                "".join("-" if x is None else f"<{x}>" for x in options) + active)

    for w in range(1, 17):
        decl, ty, n, m = shape(w)
        records.append(decl)
        pair = f"result<{ty}, {ty}>"
        show_words = " ".join(f'write(words[{i}]); write("/");' for i in range(n))
        show_stops = " ".join(f"show(stops[{i}]);" for i in range(m))
        extra = f", stops: [option<u64>; {m}], active: bool" if m else ""
        status = 'if active { "T" } else { "F" }' if m else '""'
        dump = f"""
fn dump{w}(words: [u64; {n}]{extra}) -> unit needs {{ stdout }} {{
    {show_words}
    {show_stops} print({status})
}}
"""
        controls.append(dump)
        project = ", x.stops, x.active" if m else ""
        override = "stops: array_with(x.stops, 1, some(42)), active: false, " if m else ""
        functions.append(dump + f"""
fn read{w}(x: {ty}) -> unit needs {{ stdout }} {{
    dump{w}(x.words{project})
}}

fn change{w}(x: {ty}) -> {ty} {{
    Car{w}({override}words: array_with(x.words, {n - 1}, {MAX}), ..x)
}}
""")
        if w < 16:
            functions.append(f"""
fn revise{w}(x: {pair}) -> {pair} {{
    let a = try x;
    ok(change{w}(a))
}}
fn report{w}(x: {pair}) -> unit needs {{ stdout }} {{
    match revise{w}(x) {{
        err(r) {{ write("!"); read{w}(r) }}
        ok(r) {{ write("+"); read{w}(r) }}
    }}
}}
""")
        else:
            functions.append("""
fn report16(x: Car16<u64>) -> unit needs { stdout } {
    write("+"); read16(change16(x))
}
""")
        functions.append(saturated(w))
        words = [2**63 + w * 100 + i for i in range(n)]
        stops = [0, None, MAX, 2**63][:m]
        items = ", ".join("none" if v is None else f"some({v})" for v in stops)
        fields = f"active: true, stops: [{items}], " if m else ""
        main.append(f"if true {{ let original = Car{w}({fields}words: {words});")
        baseline.append(f"if true {{ let words = {words};")
        if m:
            baseline.append(f"    let stops = [{items}];")
        changed = ", array_with(stops, 1, some(42)), false" if m else ""
        saved = ", stops, true" if m else ""
        guards = [str(50 + i) for i in range(16 - w)]
        prefix = "".join(guards)
        for arm in (["ok", "err"] if w < 16 else ["ok"]):
            args = guards.copy()
            args.insert(len(args) // 2, f"{arm}(original)" if w < 16 else "original")
            main.append(f"    full{w}({', '.join(args)});")
            if arm == "ok":
                baseline.append(f'    write("{prefix}+"); dump{w}(array_with(words, {n-1}, {MAX}){changed});')
            else:
                baseline.append(f'    write("{prefix}!"); dump{w}(words{saved});')
        main.append(f"    read{w}(original)\n    }};")
        baseline.append(f"    dump{w}(words{saved})\n    }};")

        original = render(words, stops, "T" if m else "")
        words[-1] = MAX
        if m:
            stops[1] = 42
        expected.append(prefix + "+" + render(words, stops, "F" if m else ""))
        if w < 16:
            expected.append(prefix + "!" + original)
        expected.append(original)

    def program(defs, body):
        return ("\n".join(defs) + "\nfn main() -> unit needs { stdout } {\n    " +
                "\n    ".join(body) + "\n}\n")

    return ("layouts", program(records + [show] + functions, main), program([show] + controls, baseline),
            ("\n".join(expected) + "\n").encode())
