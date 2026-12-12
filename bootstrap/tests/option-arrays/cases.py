"""Independent expected values for native arrays of inline options."""

MAX = 2**64 - 1
DROP = "discarded result (use it on every path or bind with let _discard_REASON)"
FULL = "too many local slots (limit 64)"
KINDS = [
    ("u64", ["0", None, str(MAX), "42"], "n"),
    ("bool", [None, "false", "true", None], 'if n{"true"}else{"false"}'),
    ("bytes", ['""', '"text"', None, '"!"'], "n"),
]


def option(x):
    return "none" if x is None else f"some({x})"


def shown(x):
    return "-" if x is None else "<" + x.strip('"') + ">"


def source(lines, output):
    return "\n".join(lines), "".join(f"{x}\n" for x in output).encode()


def matrix():
    # Check every slot after every write, then read the original alias.
    declarations = ["const N:u64[1..=4]=4;",
                    'fn miss(i:u64)->unit needs{stdout}{write("!");print(i)}']
    calls, output = [], []
    for kind, values, display in KINDS:
        item = f"option<{kind}>"
        show = f"show_{kind}"
        declarations.append(f"""fn {show}(v:{item})->unit needs{{stdout}}{{
            match v{{none{{print("-")}}some(n){{write("<");write({display});print(">")}}}}
        }}""")
        for size in range(1, 5):
            tag = f"{kind}{size}"
            ty = f"[{item};(N*2+{size})-8]"
            base = values[:size]
            reads = "".join(f"{show}(a[(N+{k})%N]);" for k in range(size))
            declarations.append(f"fn dump{tag}(a:{ty})->unit needs{{stdout}}{{{reads}}}")
            body = [f"fn run{tag}()->unit needs{{stdout}}{{",
                    f"let a:{ty}=[{','.join(map(option, base))},];let saved=a;"]
            fill = values[1] if values[0] is None else values[0]
            for k, value in enumerate(base):
                new = fill if value is None else None
                body.append(f"dump{tag}(array_with(a,(N*3+{k})%N,{option(new)}));")
                output.extend(map(shown, [*base[:k], new, *base[k + 1:]]))
            # The highest indices would alias a hit if scaled before comparison.
            for index in ("i", 2**32, 2**63 + size - 1, MAX):
                loop = index == "i"
                if loop:
                    body.append(f"for i in range({size + 1}){{")
                body.append(f"match array_get(a,{index}){{ok(v){{{show}(v)}}err(e){{miss(e)}}}};")
                if size < 4:
                    replacement = f"if {index}=={values.index(None)}{{{option(fill)}}}else{{none}}"
                    body.append(f"match array_set(a,{index},{replacement}){{"
                                f"err(e){{miss(e)}}ok(b){{let pad=0;dump{tag}(b)}}}};")
                if loop:
                    body.append("};")
                for i in range(size + 1) if loop else [index]:
                    output.append(shown(base[i]) if i < size else f"!{i}")
                    if size < 4:
                        if i < size:
                            row = base.copy()
                            row[i] = fill if base[i] is None else None
                            output.extend(map(shown, row))
                        else:
                            output.append(f"!{i}")
            body.append(f"dump{tag}(saved)}}")
            output.extend(map(shown, base))
            declarations.extend(body)
            calls.append(f"run{tag}();")
    return source([*declarations, "fn main()->unit needs{stdout}{", *calls, "}"], output)


def layout(record):
    # Pass the same product in both directions. Record and array versions
    # must generate identical instructions, including option tag moves.
    declarations, functions, calls, output = [], [], [], []
    for kind, values, display in KINDS:
        for n in range(1, 5):
            name = f"Row{kind}{n}"
            item = f"option<{kind}>"
            fields = ",".join(f"v{k}:{item}" for k in range(n))
            declarations.append(f"record {name}({fields});")
            ty = name if record else f"[{item};{n}]"
            left, right = (name + "(", ")") if record else ("[", "]")
            slots = [f".v{k}" if record else f"[{k}]" for k in range(n)]
            reverse = ",".join("a" + k for k in reversed(slots))
            functions.append(f"fn rev{name}(a:{ty})->{ty}{{{left}{reverse}{right}}}")
            literal = ",".join(map(option, values[:n]))
            calls.append(f"if true{{let b=rev{name}({left}{literal}{right});")
            for k in slots:
                calls.append(f'match b{k}{{some(n){{write("<");write({display});print(">")}}none{{print("-")}}}};')
            calls.append("};")
            output.extend(map(shown, reversed(values[:n])))
    return source([*declarations, *functions, "fn main()->unit needs{stdout}{", *calls, "}"], output)


ROW = "[option<u64>;3]"
RESULT = f"result<{ROW},u64>"
WIDE = "[option<u64>;4]"
# 16 argument words and 48 local words. The last access reaches slot 63.
FRAME = (f"fn full(a:{WIDE},b:{WIDE})->{WIDE}{{" +
         "".join(f"let c{k}=array_with({'a' if k == 0 else f'c{k-1}'},{k%4},b[{3-k%4}]);"
                 for k in range(6)) + "c5}")


def limits(extra=False):
    # Two outer tags are exempt from the 16 payload word budget. The 18
    # argument slots plus 34 scalars and two extracted arrays fill the frame.
    params = f"left:{RESULT},right:{RESULT},a:[option<u64>;2]"
    locals_ = "".join(f"let v{k}=0;" for k in range(34 + extra))
    return f"""fn pick({params})->{RESULT}{{
        {locals_}
        let x=match left{{ok(row){{row}}err(e){{[some(e),none,none]}}}};
        let y=try right;
        array_set(y,1,array_with(x,0,a[0])[0])
    }}"""


def capacity():
    # Fill all nominal slots first. Eight one-element arrays fit a
    # signature, so the final formal is indexed parameter 8192.
    records = (f"record R{i}(x:bool);" for i in range(256))
    params = ",".join(f"a{i}:[option<bool>;1]" for i in range(8))
    functions = (f"fn take{i}({params})->option<bool>{{a7[0]}}" for i in range(1024))
    return "\n".join([*records, *functions])


def programs():
    yield "matrix", *matrix()
    yield "direct", *layout(False)
    yield "records", *layout(True)
    yield "capacity", capacity() + """
        fn main()->unit needs{stdout}{
            let a=[some(true)];
            match take1023(a,a,a,a,a,a,a,[some(false)]){
                some(b){print(if b{1}else{0})}none{print("-")}
            }
        }""", b"0\n"
    yield "contexts", """
        fn display(v:option<bool>)->unit needs{stdout}{
            match v{some(b){print(if b{"on"}else{"off"})}none{print("-")}}
        }
        fn flags(n:u64)->result<[option<bool>;2],u64>{
            fold i in range(n) with r=ok([none,none]){
                let a=try r;
                array_set(a,i,if i==0{some(false)}else{some(true)})
            }
        }
        fn change()->[option<bool>;2]{array_with([none,none],1,none)}
        fn read(a:[option<bool>;2])->result<option<bool>,u64>{array_get(a,1)}
        fn show(r:result<option<bool>,u64>)->unit needs{stdout}{
            match r{ok(x){display(x)}err(e){print(e)}}
        }
        fn main()->unit needs{stdout}{
            for i in range(4){match flags(i){ok(a){display(a[0]);display(a[1])}err(e){print(e)}}};
            show(read([none,some(false)]));
            show(array_get(array_with([none,none],0,none),0));
            display([none][0]);
            display(array_with([none],0,none)[0]);
            let r:result<[option<bool>;2],u64>=array_set([none,none],0,some(true));
            match r{ok(a){display(a[0])}err(e){print(e)}};
            let a=if true{change()}else{[some(false),none]};
            let some=some(true);let none=some(false);
            let b=[none,some,a[1]];show(array_get(b,0));display(b[1]);display(b[2])
        }""", b"-\n-\noff\n-\noff\non\n2\noff\n-\n-\n-\non\noff\non\n-\n"
    yield "slots", FRAME + limits() + """
        fn show(v:option<u64>)->unit needs{stdout}{match v{some(n){print(n)}none{print("-")}}}
        fn main()->unit needs{stdout}{
            let a=full([none,none,none,none],[some(8),none,some(0),some(42)]);
            show(a[0]);show(a[1]);show(a[2]);show(a[3]);
            match pick(err(1),ok([none,none,some(7)]),[a[0],none]){
                ok(row){show(row[0]);show(row[1]);show(row[2])}err(e){print(e)}
            }
        }""", b"42\n0\n-\n8\n-\n42\n7\n"
    yield "stack", """
        fn main()->unit needs{stdout}{
            for i in range(3){
                let a=array_with(if i==0{continue;[some(0)]}else{[some(i)]},0,
                                 if i==2{break;none}else{some(i)});
                match a[0]{some(n){print(n)}none{}}
            };
            let total=fold i in range(1200000) with sum=0{
                let k=(i%2)*3;
                match array_set([some(0),none,none],k,some(7)){
                    ok(a){match array_get(a,k){
                        ok(v){match v{some(n){wrap_add(sum,n)}none{sum}}}err(e){sum}
                    }}
                    err(e){match array_get([some(e)],k){ok(x){sum}err(j){wrap_add(sum,j)}}}
                }
            };print(total)
        }""", b"1\n6000000\n"
    yield "helpers", """
        fn array_with(a:[option<u64>;1],i:u64,v:option<u64>)->u64{i}
        fn plus(n:u64)->u64{wrap_add(n,1)}
        fn via(array_set:fn(u64)->u64)->u64{array_set(41)}
        fn main()->unit needs{stdout}{
            print(array_with([none],via(plus),none));
            print(array_get([none],10));
            print(array_set([none],20,none))
        }
        fn array_get(a:[option<bool>;1],i:u64)->u64{wrap_add(i,1)}
        fn array_set(a:[option<bytes>;1],i:u64,v:option<bytes>)->u64{wrap_add(i,2)}
        """, b"42\n11\n22\n"


def invalid():
    # The marker is the first byte of the expected diagnostic.
    for kind, sample, wrong in [("u64", "0", "false"), ("bool", "false", '""'), ("bytes", '""', "0")]:
        item = f"option<{kind}>"
        for n in (0, "1+4", MAX):
            yield f"fn f(a:[{item};@{n}])->unit{{}}", "option array length must be 1..4"
        row = f"[some({sample}),none,none,none]"
        yield f"fn f()->unit{{let a={row[:-1]},@none];}}", "option array literal exceeds 4 elements"
        yield f"fn f()->unit{{let r=array_set(@{row},0,none);}}", "array_set result supports at most 3 option elements"
        yield f"fn f(r:result<@[{item};4],u64>)->unit{{}}", "invalid result payload type"
        yield f"fn f()->unit{{let a=[some({sample}),@some({wrong})];}}", "mixed array element types"
        prefix = f"fn f(a:[{item};2])->unit{{let r="
        for op in ("array_with", "array_set"):
            for x in (sample, f"some({wrong})", "a", "ok(0)"):
                yield prefix + f"{op}(a,0,@{x});}}", "array replacement type mismatch"
        yield prefix + "array_get(a,@a[0]);}", "array index must be u64"
        yield prefix + "array_set(a,@a[0],none);}", "array index must be u64"
        yield (prefix + "array_set(@[a[0],a[0],a[0],a[0]],0,none);}",
               "array_set result supports at most 3 option elements")
        for pair in (f"result<{item},u64>=array_set([some({sample})],0,none)",
                     f"result<[{item};1],u64>=array_get(a,0)", f"{item}=array_get(a,0)",
                     f"[{item};2]=[some({wrong}),none]", f"[{item};1]=[none,none]"):
            yield prefix[:-1] + ":" + pair + "@;}", "binding type mismatch"
    for payload in ("u8", "u64[0..=1]", f"u64[0..={MAX}]", "i64", "slice", "unit",
                    "T", "option<u64>", "result", "[u64;2]", "R"):
        yield f"record R(x:bool);fn f<T>(x:T,a:[option<@{payload}>;1])->unit{{}}", "invalid option payload type"
    for pair in (f"@{ROW},bool", f"@{ROW},u8", f"{ROW},@u64[0..=2]", f"u64,@{ROW}",
                 "u64,@option<u64>", f"@{ROW},option<u64>"):
        yield f"fn f(r:result<{pair}>)->unit{{}}", "invalid result payload type"
    for expr, message in [(f"@{MAX+1}", "integer overflow"), (f"({MAX}@+1)%2", "possible addition overflow"),
                          (f"({MAX}@*2)&1", "possible multiplication overflow"), ("0@-1+2", "possible underflow"),
                          ("1@/0", "possible division by zero"), ("1@%0", "possible division by zero")]:
        yield f"fn f(a:[option<bool>;{expr}])->unit{{}}", message
        yield f"fn f(a:{ROW})->option<u64>{{a[{expr}]}}", message
        yield f"fn f(a:{ROW})->{ROW}{{array_with(a,{expr},none)}}", message
    for n in range(1, 5):
        ty = f"[option<u64>;{n}]"
        yield f"fn f(a:{ty})->option<u64>{{a[@({n}-1)+1]}}", "array index out of bounds"
        yield f"fn f(a:{ty})->{ty}{{array_with(a,@{n},none)}}", "array index out of bounds"
    yield f"fn f(a:{WIDE},b:{WIDE},c:u64)->unit@{{}}", "too many argument slots"
    yield f"fn f(a:{RESULT},b:{RESULT},c:[option<u64>;2],d:u64)->unit@{{}}", "too many argument slots"
    yield FRAME.replace("c5}", "let @extra=0;c5}"), FULL
    yield limits(True).replace("let y=", "let @y="), FULL
    yield capacity() + f"fn extra(a:{ROW}@)->unit{{}}", "too many indexed parameters (limit 8192)"
    for jump in ("break", "continue"):
        operand = f"if i==1{{@{jump};none}}else{{some(i)}}"
        for call in (f"[some(i),{operand}]", f"array_with(a,0,{operand})", f"array_set(a,i,{operand})",
                     f"array_get(a,if i==1{{@{jump};0}}else{{i}})"):
            yield f"fn f(a:{ROW})->unit{{for i in range(2){{let x={call};}}}}", "loop control with pending operands"
    yield from [
        ("fn f()->unit{let a=[@none,some(0)];}", "cannot infer option payload"),
        ("fn f()->unit{let r=array_get([@none],1);}", "cannot infer option payload"),
        ("fn f()->unit{let a=[some(@some(0))];}", "invalid option payload type"),
        ("fn f()->unit{let a=[some(1),@0];}", "mixed array element types"),
        ("fn f()->unit{let a=[0,@some(1)];}", "array element must be u64"),
        ("fn f<T>(a:option<@T>)->unit{}", "invalid option payload type"),
        (f"fn f(a:option<@{ROW}>)->unit{{}}", "invalid option payload type"),
        (f"enum E{{A(@{ROW})}}", "invalid variant payload type"),
        (f"record R(@x:{ROW});", "expected integer, bool, option or type parameter field"),
        (f"export fn f(a:{ROW}@)->unit{{}}", "export requires scalar parameters"),
        (f"export fn f()->{ROW}@{{[none,none,none]}}", "export requires scalar return"),
        ("fn id<T>(a:T)->T{a}fn f()->unit{let v=id(@[some(false)]);}", "invalid type argument"),
        (f"fn f(a:{ROW})->unit{{a[0]@=none;}}", "arrays are immutable"),
        (f"fn f(a:{ROW})->unit{{let i=0;let v=a[@i];}}", "unknown constant"),
        (f"fn f(a:{ROW},i:u64)->{ROW}{{array_with(a,@i,none)}}", "unknown constant"),
        (f"fn f(a:{ROW})->bool{{a==a@}}", "invalid comparison"),
        (f"fn f(a:{ROW})->unit{{let x=@try a[0];}}", "try expects result"),
        (f"fn f(a:{ROW})->unit{{let x=array_set(a,0,none)@[0];}}", "expected an array"),
        (f"fn f(a:{ROW})->unit{{let b=if true{{a}}else{{[some(false),none,none]}}@;}}", "branches have different types"),
        (f"fn f(a:{ROW})->unit{{let b=fold i in range(2) with v=a{{[some(1)]}}@;}}", "fold type changed"),
        (f"fn f(a:{ROW})->result<u64,bool>{{let x=@try array_get(a,1);ok(0)}}", "try error type mismatch"),
        (f"fn f()->{RESULT}{{ok(@[some(false),none,none])}}", "result payload type mismatch"),
        (f"fn f()->{RESULT}{{err(@[some(0)])}}", "result payload type mismatch"),
        (f"fn f(a:{ROW})->unit{{match a[0]{{some(n){{let x=n@+1;}}none{{}}}}}}", "possible addition overflow"),
        (f"fn f(a:{ROW})->unit{{let x=array_set(a,3,some(1@/0));}}", "possible division by zero"),
        (f"fn f(a:{ROW})->unit{{let r=array_set(a,3,some(@cell(0)));}}", "missing effect"),
        ("fn f()->unit{let x=array_get([some(@cell(0))],0);}", "missing effect"),
        (f"fn f(a:{ROW})->unit{{let x=array_get(a,@cell(0));}}", "missing effect"),
    ]


def strict_errors():
    yield f"fn f(a:{ROW})->unit{{let @r=array_get(a,1);}}", DROP
    yield f"fn f(a:{ROW})->unit{{let @r=array_set(a,3,none);}}", DROP
    yield f"fn f(a:{ROW})->result{{let @r=ok(1);let b=try array_set(a,0,none);r}}", DROP
    yield (f"fn f(a:{ROW},s:slice)->unit needs{{native}}{{borrow b=s;let r=array_set(a,3,"
           "some(match @slice_put(s,0,1){ok(n){n}err(e){e}}));let _discard_r=r;}",
           "cannot write to slice while borrowed")
