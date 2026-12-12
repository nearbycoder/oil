"""Independent fixed-array programs, output bytes and marked diagnostic sites."""
from pathlib import Path

HERE = Path(__file__).resolve().parent
MAX = 2**64 - 1
WORDS = (0, MAX, 2**63 - 1, 2**63, 1, MAX - 1, 2**32, 2**32 - 1)


def full(extra=""):
    # All 64 slots are live. The first argument must survive the
    # immediate projection in the second argument.
    return ("fn full(a:[u64;8],b:[u64;8])->u64{"
            "let q0=b;let q1=a;let q2=b;let q3=a;let q4=b;let q5=a;"
            f"{extra}"
            "wrap_sub(q4[7],[q5[7],q5[6],q5[5],q5[4],q5[3],q5[2],q5[1],q5[0]][5])}")


def matrix(form, direct):
    """Select every word from a literal or call, either immediately or via a local."""
    declarations = ["const LIMIT:u64=2*4;"]
    functions, calls, expected = [], [], []
    if direct:
        functions.append("fn tap(x:u64)->u64 needs{stdout}{print(x);x}")
    for n in range(1, 9):
        slots = range(n)
        if form == "records":
            ty = f"Row{n}"
            fields = ",".join(f"v{i}:u64" for i in slots)
            declarations.append(f"record {ty}({fields});")
            begin, end = ty + "(", ")"
            reads = [f".v{i}" for i in slots]
        else:
            begin, end = "[", "]"
            if form == "constants":
                ty = f"[u64;LIMIT-{8-n}]"
                reads = [f"[(LIMIT+{i})%LIMIT]" for i in slots]
            else:
                ty = f"[u64;{n}]"
                reads = [f"[{i}]" for i in slots]

        def literal(items):
            return begin + ",".join(map(str, items)) + "," + end

        # Width eight puts sixteen words across the call. Reversing only
        # the left operand makes argument order and slot order observable.
        left = WORDS[:n]
        right = [100 * n + i for i in slots]
        mix = literal(f"wrap_sub(a{reads[n-1-i]},b{reads[i]})" for i in slots)
        functions.append(f"fn mix{n}(a:{ty},b:{ty})->{ty}{{{mix}}}")
        mixed = [(x - y) & MAX for x, y in zip(reversed(left), right)]
        functions.append(f"fn run{n}()->unit needs{{stdout}}{{")
        functions.append(f"let x:{ty}={literal(left)};let y={literal(right)};")
        if direct:
            source = literal(f"tap({v})" for v in left)
            result = f"mix{n}(x,y)"
        else:
            functions.append(f"let first=mix{n}(x,y);")
            functions.append(f"let last=fold i in range(2) with row=x{{mix{n}(row,y)}};")
            twice = [(x - y) & MAX for x, y in zip(reversed(mixed), right)]
            source, result = "x", "first"
        for i, read in enumerate(reads):
            functions.append(f"print({source}{read});print({result}{read});")
            if direct:
                expected.extend(left)  # including both discarded ends of the literal
            expected.extend((left[i], mixed[i]))
            if not direct:
                functions.append(f"print(last{read});")
                expected.append(twice[i])
        functions.append("}")
        calls.append(f"run{n}();")
    main = "fn main()->unit needs{stdout}{" + "".join(calls) + "}"
    return "\n".join([*declarations, *functions, main]), "".join(f"{v}\n" for v in expected).encode()


def updates(form):
    """Update every position of both a binding and an effectful call result."""
    functions = ["const LIMIT:u64=2*4;", "fn tap(x:u64)->u64 needs{stdout}{print(x);x}"]
    calls, expected = [], []
    for n in range(1, 9):
        slots = range(n)
        ty = f"[u64;{n}]"
        original = WORDS[:n]
        traced = tuple((x + 10) & MAX for x in original)
        elements = ",".join(f"tap(wrap_add(a[{j}],10))" for j in slots)
        functions.append(f"fn trace{n}(a:{ty})->{ty} needs{{stdout}}{{[{elements}]}}")
        prints = "".join(f"print({arg}[{j}]);" for arg in ("a", "b") for j in slots)
        functions.append(f"fn show{n}(a:{ty},b:{ty})->unit needs{{stdout}}{{{prints}}}")
        body = [f"fn run{n}(a:{ty})->unit needs{{stdout}}{{let alias=a;"]
        for i in slots:
            delta = 100 * n + i
            add = f"tap(wrap_add(a[{i}],{delta}))"
            sub = f"tap(wrap_sub(a[{i}],{delta}))"
            if form == "control":
                # Pass both arguments once, then reconstruct the entire row
                # with ordinary reads. No update operation in this program.
                name = f"copy{n}_{i}"
                row = ",".join("v" if j == i else f"r[{j}]" for j in slots)
                functions.append(f"fn {name}(r:{ty},v:u64)->{ty}{{[{row}]}}")
                bound = f"{name}(alias,{add})"
                computed = f"{name}(trace{n}(alias),{sub})"
            else:
                index = f"(LIMIT+{i})%LIMIT" if form == "constants" else str(i)
                bound = f"array_with(alias,{index},{add})"
                computed = f"array_with(trace{n}(alias),{index},{sub})"

            # Read the alias after the first update. Keep the whole original
            # live across the second update (16 argument words at width 8).
            body.append(f"show{n}({bound},alias);")
            body.append(f"show{n}(a,{computed});")
            added = (original[i] + delta) & MAX
            subtracted = (original[i] - delta) & MAX
            expected.extend((added, *original[:i], added, *original[i + 1:], *original))
            expected.extend((*traced, subtracted, *original, *traced[:i], subtracted, *traced[i + 1:]))
        functions.extend([*body, "}"])
        calls.append(f"run{n}({list(original)});")
    main = "fn main()->unit needs{stdout}{" + "".join(calls) + "}"
    return "\n".join([*functions, main]), "".join(f"{v}\n" for v in expected).encode()


def programs():
    for direct in (False, True):
        group = "direct" if direct else "bound"
        for form in ("arrays", "constants", "records"):
            yield f"{group}-{form}", *matrix(form, direct)
    for form in ("literal", "constants", "control"):
        yield f"update-{form}", *updates(form)
    for name in ("flow", "updates"):
        yield name, (HERE / f"{name}.oil").read_text(), (HERE / f"{name}.out").read_bytes()
    yield ("full", full() + "fn main()->unit needs{stdout}{"
           "print(full([0,1,2,3,4,5,6,7],[11,12,13,14,15,16,17,44]))}", b"42\n")


def rejections():
    # @ marks the first byte of the offending token, including inside
    # an expression that would be discarded by the outer projection.
    for n in range(1, 9):
        row = list(range(n))
        yield (f"past-{n}", f"const N:u64={n};fn f()->u64{{{row}[@N]}}",
               "array index out of bounds", "range")
        yield (f"call-past-{n}", f"fn make()->[u64;{n}]{{{row}}}fn f()->u64{{make()[@({n}*2)/2]}}",
               "array index out of bounds", "range")
        yield (f"update-past-{n}", f"fn f(a:[u64;{n}])->u64{{array_with(a,@({n}-1)+1,9)[0]}}",
               "array index out of bounds", "range")
        other = row[:-1] if n > 1 else [0, 1]
        yield (f"wrong-width-{n}", f"fn take(x:[u64;{n}])->u64{{x[0]}}fn f()->u64{{@take({other})}}",
               "array argument mismatch", "check")
    for length in ("4-4", "3*3", MAX):
        yield (f"length-{length}", f"fn f(a:[u64;@{length}])->unit{{}}",
               "array length must be 1..8", "range")
    for name, expr, reason in [
        ("decimal", f"@{MAX+1}", "integer overflow"),
        ("overflow", f"({MAX}@+1)%2", "possible addition overflow"),
        ("underflow", "(0@-1)+2", "possible underflow"),
        ("zero", "8@%0", "possible division by zero"),
    ]:
        yield f"index-{name}", f"fn f()->u64{{[5][{expr}]}}", reason, "range"
        yield f"length-{name}", f"fn f()->[u64;{expr}]{{[5]}}", reason, "range"
        yield f"update-index-{name}", f"fn f()->u64{{array_with([5],{expr},7)[0]}}", reason, "range"
    yield "maximum", f"fn f()->u64{{[0][@{MAX}]}}", "array index out of bounds", "range"
    yield "guard", "fn f(i:u64)->u64{if i<2{[1,2][@i]}else{0}}", "unknown constant", "name"
    yield "alias", "fn f()->u64{let k=0;[1][@k]}", "unknown constant", "name"
    yield "dynamic-width", "fn f(n:u64)->[u64;@n]{[7]}", "unknown constant", "name"
    yield "suffix", "fn f()->u64{[1,[2,3][@2]][0]}", "array index out of bounds", "range"
    yield "effect", "fn f()->u64{[1,@cell(0)][0]}", "missing effect", "effect"
    yield "prefix", "fn f(n:u64)->u64{[n@+1,42][1]}", "possible addition overflow", "range"
    # Reads have the full u64 range, even when the literal looks safe.
    yield "division", "fn f()->u64{42@/[1][0]}", "possible division by zero", "range"
    yield ("other-slot", "fn f(a:[u64;2])->u64{let n=a[0];if n>0{42@/a[1]}else{0}}",
           "possible division by zero", "range")
    yield ("repeated-read", "fn f(a:[u64;2])->u64{if a[0]>0{42@/a[0]}else{0}}",
           "possible division by zero", "range")
    yield "increment", "fn f()->u64{[0][0]@+1}", "possible addition overflow", "range"
    yield "narrow", "fn f()->unit{let @x:u8=[1][0];}", "binding outside declared range", "range"
    for name, source, message in [
        ("empty", "fn f()->unit{let a=[@];}", "empty array literal"),
        ("ninth", "fn f()->u64{[1,2,3,4,5,6,7,8,@9][0]}", "array literal exceeds 8 elements"),
        ("comma", "fn f()->u64{[0 @1][0]}", "expected , or ] in array literal"),
        ("bool", "fn f()->u64{[0,@true][0]}", "array element must be u64"),
        ("nested", "fn f()->u64{[0,@[1]][0]}", "array element must be u64"),
        ("element-width", "fn f(x:[@u8;2])->unit{}", "array element type must be u64"),
        ("negative", "fn f()->u64{[0][@-1]}", "expected constant expression"),
        ("call-index", "fn f()->u64{[0][@wrap_add(0,0)]}", "call in constant expression"),
        ("scalar", "fn f()->u64{1@[0]}", "expected an array"),
        ("second-index", "fn f()->u64{[1][0]@[0]}", ("}", "expected an array")),
        ("single", "fn @f()->u64{[1]}", "return type mismatch"),
        ("return-width", "fn @f()->[u64;2]{[1]}", "return type mismatch"),
        ("binding", "fn f()->unit{let a:[u64;1]=[1,2]@;}", "binding type mismatch"),
        ("branch", "fn f(b:bool)->unit{let a=if b{[1]}else{[1,2]}@;}", "branches have different types"),
        ("fold", "fn f()->unit{let a=fold i in range(2) with x=[1]{[1,2]}@;}", "fold type changed"),
        ("argument-limit", "fn f(a:[u64;8],b:[u64;8],x:u64)->unit@{}", "too many argument slots"),
        ("slot-limit", full("let @extra=[0];"), "too many local slots (limit 64)"),
        ("to-record", "record R(x:u64);fn g(r:R)->unit{}fn f()->unit{@g([1])}", "array argument mismatch"),
        ("from-record", "record R(x:u64);fn g(a:[u64;1])->unit{}fn f()->unit{@g(R(1))}",
         "array argument mismatch"),
    ]:
        yield name, source, message, "check"

    # A guard, local alias or arithmetic bound cannot turn a runtime
    # value into a constant. Mark the offending name even within an index.
    for name, source in [
        ("parameter", "fn f(a:[u64;2],i:u64)->[u64;2]{array_with(a,@i,3)}"),
        ("guard", "fn f(i:u64)->u64{if i<2{array_with([1,2],@i,3)[0]}else{0}}"),
        ("alias", "fn f()->u64{let k=1;array_with([1,2],@k,3)[1]}"),
        ("modulo", "const N:u64=2;fn f(i:u64)->u64{\n  array_with([1,2],(N+@i)%N,3)[0]}"),
    ]:
        yield f"update-{name}", source, "unknown constant", "name"
    for name, source, message in [
        ("call", "fn k()->u64{0}fn f()->u64{array_with([1],@k(),2)[0]}", "call in constant expression"),
        ("receiver", "record R(x:u64);fn f()->u64{array_with(@R(1),0,2)[0]}", "expected an array"),
        ("value", "fn f()->u64{array_with([1,2],1,@[3])[0]}", "array replacement type mismatch"),
        ("width", "fn @f()->[u64;2]{array_with([1],0,2)}", "return type mismatch"),
        ("assign", "fn f()->unit{array_with([1],0,2)[0]@=3;}", "arrays are immutable"),
        ("extra", "fn f()->u64{array_with([1],0,2,@3)[0]}", "expected ) after array operation"),
    ]:
        yield f"update-{name}", source, message, "check"
    for jump in ("break", "continue"):
        yield (f"update-{jump}", "fn f()->unit{for i in range(2){"
               f"let a=array_with([1,2],1,if i==0{{@{jump};0}}else{{1}});}}}}",
               "loop control with pending operands", "check")
    yield "update-overwritten", "fn f()->u64{array_with([1,@cell(0)],1,3)[0]}", "missing effect", "effect"
    yield "update-discarded", "fn f()->u64{array_with([1,2],1,@cell(0))[0]}", "missing effect", "effect"
    yield ("update-overflow", "fn f(n:u64)->u64{array_with([1,2],1,n@+1)[0]}",
           "possible addition overflow", "range")
    yield ("update-division", "fn f()->u64{42@/array_with([0],0,1)[0]}",
           "possible division by zero", "range")
