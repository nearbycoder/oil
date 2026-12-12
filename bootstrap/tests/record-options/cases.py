"""Small programs paired with controls available before option fields."""

STRICT = "--strict-borrows"
MUST = "--must-use"
MAIN = "\nfn main()->unit{}"


def wide(options):
    if options:
        return ("record Wide(a:option<u64>,b:option<bool>,c:option<bytes>,d:option<u64>);",
                'Wide(some(7),some(false),some("tag"),none)')
    return ("record Wide(a:u64,b:u64,c:u64,d:u64,e:u64,f:u64,g:u64,h:u64);",
            "Wide(7,2,3,4,5,6,7,8)")


def slots(options, overflow=False):
    decl, value = wide(options)
    # Two arguments and six locals of eight words each fill all live slots.
    copies = "".join(f"let x{i}=a;" for i in range(6))
    if overflow:
        copies += "let extra=0;"
    read = 'match row.a{some(n){print(n)}none{print("-")}}' if options else "print(row.a)"
    return (decl + f"fn full(a:Wide,b:Wide)->Wide{{{copies}x5}}"
            f"fn main()->unit needs{{stdout}}{{let row=full({value},{value});{read}}}")


def type_errors(options):
    decl, _ = wide(options)
    for name, source, message in [
        ("arguments", "fn f(a:Wide,b:Wide,n:u64)->unit{}", "too many argument slots"),
        ("variant", "enum Event{Value(Wide)}", "invalid variant payload type"),
        ("success", "fn f(a:result<Wide,bool>)->unit{}", "invalid result payload type"),
        ("failure", "fn f(a:result<bool,Wide>)->unit{}", "invalid result payload type"),
    ]:
        yield name, decl + source + MAIN, message
    yield "slots", slots(options, True), "too many local slots (limit 64)"

    field = "option<u64>" if options else "u64"
    row = f"record Row(a:{field},size:u8);"
    for name, body, message in [
        ("wrong-field", "Row(true,1)", "record field type mismatch"),
        ("wrong-update", "Row(a:false,..old)", "record field type mismatch"),
        ("wrong-base", "Row(a:old.a,..5)", "record update base type mismatch"),
        ("duplicate", "Row(a:old.a,a:old.a,..old)", "duplicate record field"),
        ("range", "Row(size:256,..old)", "field outside declared range"),
    ]:
        yield name, row + "fn f(old:Row)->Row{" + body + "}" + MAIN, message
    # A refinement on old.size cannot prove the divisor safe on another copy.
    yield ("stale-proof", row + "fn f(old:Row)->u64{if old.size>0{"
           "let next=Row(size:0,..old);8/next.size}else{0}}" + MAIN, "possible division by zero")
    yield ("wrong-alias-type", row + "fn f(old:Row)->unit{let alias=old.a;let wrong:option<bool>=alias;}" + MAIN,
           "binding type mismatch")
    empty = "none" if options else "0"
    yield ("borrow-escape", f"record Box<T>(a:{field},data:T);"
           "fn f(borrow s:slice)->unit{let alias=s;let box=Box(" + empty + ",alias);}" + MAIN, "invalid type argument")


def replaced_field(options, offset):
    field = "option<u64>" if options else "u64"
    initial = "none" if options else "0"
    return (f"record Box<T>(a:{field},data:T);"
            "fn main()->unit needs{native,stdout}{let _discard_init=packed_set(0,7);"
            f"let s=packed_slice(0,1);let t=packed_slice({offset},1);"
            f"let old=Box({initial},s);let alias=Box(data:t,..old);borrow view=s;"
            "let _discard_write=@slice_put(alias.data,0,1);print(packed_get(0));print(packed_get(8));}")


def flag_errors(options):
    field = "option<u64>" if options else "u64"
    replaced = "none" if options else "0"
    record = f"record Box<T>(a:{field},data:T);"
    for name, setup in [
        ("base-loan", f"let alias=Box(a:{replaced},..old);borrow view=s;"),
        ("override-loan", "let alias=Box(data:t,..old);borrow view=t;"),
    ]:
        yield (name, record + "fn main()->unit needs{native}{let s=packed_slice(0,1);"
               f"let t=packed_slice(8,1);let old=Box({replaced},s);" + setup +
               "let _discard_write=@slice_put(alias.data,0,1);}", STRICT, "cannot write to slice while borrowed")
    row = f"record Row(item:{field});"
    yield ("discard-outer", row + "fn f(@input:result<Row,bool>)->unit{}" + MAIN, MUST, "_discard_REASON")
    yield ("discard-copy", row + "fn f(input:result<Row,bool>)->unit{let @copy=input;}" + MAIN,
           MUST, "_discard_REASON")
    if options:
        yield ("discard-none", row + "fn f(@r:result,row:Row)->unit{let alias=row;"
               "match alias.item{some(n){let _discard_ok=r;}none{}}}" + MAIN, MUST, "_discard_REASON")
        # An update changes the tag. A stale tag from the base would hide
        # the only reachable path, which leaves the result unread.
        for before, after, arms in [
            ("some(1)", "none", "some(n){let _discard_ok=r;}none{}"),
            ("none", "some(1)", "none{let _discard_ok=r;}some(n){}"),
        ]:
            yield ("stale-" + after, row + "fn f(@r:result)->unit{let first=Row(" + before +
                   ");let alias=first;let next=Row(item:" + after + ",..alias);match next.item{" +
                   arms + "}}" + MAIN, MUST, "_discard_REASON")
        yield ("guard-fallback", row + "enum Event{Data(Row)}fn f(@r:result,e:Event)->unit{match e{"
               "Event.Data(row) if match row.item{some(n){n>0}none{false}}{let _discard_ok=r;}_ {}}}" + MAIN,
               MUST, "_discard_REASON")


def invalid_payloads(options):
    for kind in ("slice", "unit", "i64", "u8", "u64[0..=1]", "option<bool>", "result<u64,bool>", "T"):
        # Record parameters may fill an option field directly. Neither an
        # embedded result nor an unconstrained function parameter can.
        payload = "result<T,bool>" if options and kind == "T" else kind
        params = ("<T>(x:T," if kind == "T" else "(") + f"item:option<{payload}>)"
        decl = "record Row" + params + ";" if options else "fn f" + params + "->unit{}"
        yield kind, decl + MAIN, "invalid option payload type"


def field_errors():
    row = "record Row(x:option<u64>,y:option<bool>,z:option<bytes>);"
    for name, expr in [
        ("wrong-number", "Row(some(false),none,none)"),
        ("wrong-bool", 'Row(none,some("true"),none)'),
        ("wrong-bytes", "Row(none,none,some(1))"),
        ("wrong-alias", "Row(x:old.y,..old)"),
        ("wrong-label", 'Row(y:some("bad"),x:none,z:none)'),
        ("result", "Row(ok(1),none,none)"),
    ]:
        yield name, row + "fn f(old:Row)->Row{" + expr + "}" + MAIN, "record field type mismatch"
    yield ("wrong-projection", row + "fn f(old:Row)->option<bool>{old.x}" + MAIN, "return type mismatch")
    yield ("missing-arm", row + "fn f(old:Row)->u64{match old.x{some(n){n}}}" + MAIN, "missing match arm")
    yield ("try", row + "fn f(old:Row)->result{let n=try old.x;ok(n)}" + MAIN, "try expects result")
    yield ("borrow-payload", row + "fn f(borrow s:slice)->Row{Row(none,none,some(s))}" + MAIN,
           "invalid option payload type")
    yield ("overflow", row + "fn f(old:Row)->u64{match old.x{some(n){n+1}none{0}}}" + MAIN,
           "possible addition overflow")
    yield ("ninth-word", row.replace(");", ",a:u64,b:u64,c:bool);") + MAIN, "too many record words")
    yield ("fifth-option", wide(True)[0].replace(");", ",e:option<bool>);") + MAIN, "too many record words")
    yield ("nested-payload", "record R(x:option<u64>,y:option<bool>,z:option<bytes>,n:u64);"
           "enum Event{Data(R)} fn f(a:result<Event,bool>)->unit{}" + MAIN, "invalid result payload type")
