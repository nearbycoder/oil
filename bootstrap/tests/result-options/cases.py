"""Compile-time boundaries and generated native result/option programs."""

MAX = 2**64 - 1
U = "result<option<u64>,u64>"
B = "result<option<bool>,u64>"
S = "result<option<bytes>,u64>"
DROP = "discarded result (use it on every path or bind with let _discard_REASON)"
FULL = "too many local slots (limit 64)"
ARGS = ",".join(f"a{i}:{[U, B, S][i % 3]}" for i in range(8))


def frame(overflow=False):
    # Eight three-word parameters, thirteen copies and one scalar. Reserve
    # slot 63 for the last inner tag, then pass that copy in the last position.
    copies = [f"let t{i}=a{i};" for i in range(8)] + [
        f"let t{i}=t{i-1};" for i in range(8, 13)]
    args = ",".join([f"t{i}" for i in range(7)] + ["t12"])
    if overflow:
        copies.append("let @extra=0;")
    lines = [f"fn copy({ARGS})->unit needs{{stdout}}{{let pad=1;", *copies,
             f"show({args})}}", f"fn show({ARGS})->unit needs{{stdout}}{{"]
    calls, output = [[], [], []], [[], [], []]
    for i in range(8):
        value, display, expected = [
            (str(MAX - i), "x", str(MAX - i)),
            ("false", 'if x{"yes"}else{"no"}', "no"),
            (f'"b{i}"', "x", f"b{i}"),
        ][i % 3]
        inner = [f"some(x){{print({display})}}", 'none{print("-")}']
        if i % 2:
            inner.reverse()
        outer = ["ok(v){let pad=77;match v{" + " ".join(inner) + "}}",
                 'err(e){write("!");print(e)}']
        if i % 4 < 2:
            outer.reverse()
        lines.append(f"match a{i}{{{' '.join(outer)}}};")
        for row in range(3):
            state = (row + i) % 3
            calls[row].append([f"ok(some({value}))", "ok(none)", f"err({MAX-i})"][state])
            output[row].append([expected, "-", f"!{MAX-i}"][state])
    lines.extend(["}", "fn main()->unit needs{stdout}{"])
    lines.extend(f"copy({','.join(args)});" for args in calls)
    return "\n".join(lines + ["}"]), ("\n".join(sum(output, [])) + "\n").encode()


def limits(pad=59):
    # The final two slots hold the extracted option, in both binding forms.
    locals_ = "".join(f"let v{i}=0;" for i in range(pad))
    yield f"fn via_try(r:{U})->{U}{{{locals_}let x=try r;ok(x)}}"
    yield (f"fn via_match(r:{U})->option<u64>{{{locals_}"
           "match r{err(e){none}ok(x){x}}}")


def capacity(used=0):
    # Fill the remaining indexed parameter entries up to 8191 with scalars.
    params = [f"x{i}:i64" for i in range(16)]
    full = ",".join(params)
    remaining = ",".join(params[:15 - used])
    return ("".join(f"fn pad{i}({full})->unit{{}}" for i in range(511)) +
            f"fn pad511({remaining})->unit{{}}"
            f"fn last(r:{U})->{U}{{r}}")


def layout(control):
    # An existing one-field record and the direct success use identical
    # registers. Projecting its only field requires no move.
    records, functions, calls, output = [], [], [], []
    for i, (kind, value, display, expected) in enumerate([
        ("u64", str(MAX), "n", str(MAX)),
        ("bool", "false", 'if n{"true"}else{"false"}', "false"),
        ("bytes", '""', "len(n)", "0"),
    ]):
        box = f"Box{i}"
        payload = box if control else f"option<{kind}>"
        ty = f"result<{payload},u64>"
        records.append(f"record {box}(item:option<{kind}>);")
        functions.append(f"""
            fn wrap{i}(x:{box})->{ty}{{ok({'x' if control else 'x.item'})}}
            fn pass{i}(r:{ty})->{ty}{{let a=try r;ok(a)}}
            fn show{i}(r:{ty})->unit needs{{stdout}}{{
                match pass{i}(r){{
                    err(e){{print(e)}}
                    ok(x){{match {'x.item' if control else 'x'}{{
                        some(n){{print({display})}} none{{print("-")}}
                    }}}}
                }}
            }}""")
        calls += [f"show{i}(wrap{i}({box}(some({value}))));",
                  f"show{i}(wrap{i}({box}(none)));", f"show{i}(err({MAX}));"]
        output += [expected, "-", str(MAX)]
    lines = records + functions + ["fn main()->unit needs{stdout}{", *calls, "}"]
    return "\n".join(lines), ("\n".join(output) + "\n").encode()


def programs():
    yield "frame", *frame()
    yield "direct", *layout(False)
    yield "record", *layout(True)
    yield "limits", "\n".join(limits()) + capacity(2) + f"""
        fn main()->unit needs{{stdout}}{{
            match via_match(via_try(last(ok(some({MAX}))))){{some(n){{print(n)}}none{{}}}};
            match via_match(via_try(last(ok(none)))){{some(n){{}}none{{print("-")}}}}
        }}""", f"{MAX}\n-\n".encode()


def invalid():
    # Each @ marks the exact byte for check and rejected builds.
    for ty in ("slice", "unit", "i64", "u8", "u64[0..=1]", f"u64[0..={MAX}]", "option<bool>",
               "result", "result<bool,u64>", "[u64;1]", "Row", "T"):
        yield ("record Row(x:bool);fn f<T>(a:T)->result<option<@" + ty + ">,u64>{err(0)}",
               "invalid option payload type")
    for pair in ("@option<bool>,bool", "@option<u64>,bytes", "@option<u64>,u8", "@option<bytes>,slice",
                 "@option<u64>,option<bool>", "option<u64>,@u64[0..=1]",
                 f"option<u64>,@u64[0..={MAX}]", "u64,@option<u64>",
                 "@result<option<u64>,u64>,u64", "@option<bytes>,T"):
        yield f"fn f<T>(a:T,r:result<{pair}>)->unit{{}}", "invalid result payload type"
    for ty, message in [
        ("option@,u64>", "<"), ("option<@>,u64>", "unknown type"),
        ("option<u64@,bool>,u64>", ">"), ("option<u64@,u64>", ">"),
        ("@option<bool>>", "invalid result payload type"),
        ("option<bool>,u64@,u64>", ">"), ("option<bool>,u64@)", ">"),
    ]:
        yield f"fn f(x:result<{ty})->unit{{}}", message
    yield f"fn f({ARGS},n:u64)->unit@{{}}", "too many argument slots"
    yield capacity() + f"fn extra(x:{B}@)->{B}{{x}}", "too many indexed parameters (limit 8192)"
    for body in limits(60):
        yield body.replace("let x=", "let @x=").replace("ok(x){x}", "ok(@x){x}"), FULL
    yield frame(overflow=True)[0].split("fn main")[0], FULL
    for name in ("some", "none", "ok", "err"):
        yield f"fn {name}@(r:{U})->{U}{{r}}", "duplicate function"
        yield f"fn apply(@{name}:fn()->u64)->{U}{{ok(none)}}", "reserved callback name"
    for source, message in [
        (f"export fn f(r:{U}@)->unit{{}}", "export requires scalar parameters"),
        (f"export fn f()->{B}@{{ok(none)}}", "export requires scalar return"),
        (f"fn f()->{S}{{ok(@some(false))}}", "result payload type mismatch"),
        (f"fn f()->{B}{{err(@some(true))}}", "result payload type mismatch"),
        (f"fn f()->{U}{{ok(@1)}}", "result payload type mismatch"),
        (f"fn f()->{U}{{err(@none)}}", "cannot infer option payload"),
        (f"fn f(none:u64)->{U}{{ok(@none)}}", "result payload type mismatch"),
        (f"fn f()->{U}{{ok(@none(0))}}", "none takes no payload"),
        ("fn f()->unit{let x=ok(@none);}", "cannot infer option payload"),
        ("fn f()->unit{let x=ok(some(1))@;}", "result requires a u64 payload"),
        (f"fn f(r:{B})->{U}{{let v:{U}=r@;v}}", "binding type mismatch"),
        (f"fn @f(r:{U})->{B}{{r}}", "return type mismatch"),
        (f"fn f(r:{U})->{U}{{r}}fn g(v:{B})->{U}{{@f(v)}}", "result argument mismatch"),
        (f"fn id<T>(v:result<T,u64>)->unit{{let _discard_v=v;}}fn g(v:{U})->unit{{id(@v)}}", "invalid type argument"),
        (f"fn f(r:{U})->{B}{{if true{{r}}else{{ok(none)}}@}}", "branches have different types"),
        (f"fn f(r:{U})->result<u64,bool>{{let v=@try r;ok(0)}}", "try error type mismatch"),
        (f"fn f(r:{U})->{U}{{let v:option<u64>=@try r;ok(v)}}", "try binding cannot have a type annotation"),
        (f"fn f(r:{U})->result{{let v=try r;let x=@try v;ok(x)}}", "try expects result"),
        (f"fn f(r:{U})->{U}{{let @r=try r;ok(r)}}", "shadowed binding"),
        (f"fn f(r:{U})->unit{{match r{{ok(@r){{}}err(e){{}}}}}}", "shadowed binding"),
        (f"fn f(r:{U})->unit{{match r{{ok(v){{}}err(e){{let x=@v;}}}}}}", "unknown binding"),
        (f"fn f(r:{U})->unit{{match r{{@some(x){{}}none{{}}}}}}", "expected ok or err"),
        (f"fn f(r:{U})->result{{let v=try r;match v{{@ok(x){{ok(x)}}err(e){{err(e)}}}}}}", "expected some or none"),
        (f"fn f()->{U}{{ok(some(@cell(0)))}}", "missing effect"),
        (f"fn f(borrow v:slice)->{S}{{ok(some(@v))}}", "invalid option payload type"),
        (f"fn f(r:{U})->result{{let v=try r;ok(match v{{some(n){{n@+1}}none{{0}}}})}}", "possible addition overflow"),
    ]:
        yield source, message


def strict_errors():
    yield f"fn f(@r:{U})->unit{{}}", DROP
    yield f"fn f()->unit{{let @x:{S}=ok(none);}}", DROP
    yield f"fn f(@r:result,s:{U})->result{{let x=try s;r}}", DROP
    yield f"fn f(a:{U},@b:{U})->{U}{{let x=try a;b}}", DROP
    yield (f"fn f(@r:result,s:{B})->unit{{let v=match s{{ok(x){{x}}err(e){{some(true)}}}};"
           "match v{some(b){let _discard_used=r;}none{}}}", DROP)
    # Preserve a known inner tag when selecting between two byte spans.
    for extract in ("let v=try r;", "let v=match r{ok(x){x}err(e){some(1)}};"):
        for tag, start in [("ok(none)", 7), ("ok(some(0))", 9)]:
            yield (f"fn f()->result needs{{native}}{{let r:{U}={tag};{extract}"
                   "let s=match v{some(n){packed_slice(9,1)}none{packed_slice(7,1)}};"
                   f"borrow b=s;ok(@packed_set({start},1))}}", "write overlaps borrowed slice")
