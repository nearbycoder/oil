"""Exercise a compiled Oil executable through pipes, optionally under QEMU."""
import json
import os
import subprocess
import sys

COMMAND = sys.argv[2:]
USAGE = (b"Usage: ofmt [--width N] [--crlf] [--check] [--json] [--edits] < source.oil\n"
         b"       ofmt --compact [--json] < source.oil\n")


def check(source, expected=b"", *, status=0, stderr=b"", args=()):
    run = subprocess.run([*COMMAND, *args], input=source, capture_output=True, timeout=15)
    observed = run.returncode, run.stdout, run.stderr
    if observed != (status, expected, stderr):
        raise AssertionError((source[:100], run.returncode, run.stdout[:300], run.stderr[:300]))


def streams():
    for source in [b"", b"// eof", bytes(range(1, 256)) * 31, b"/" * 2097152]:
        check(source, source)
    check(b"x" * 2097153, status=2, stderr=b"ofmt source exceeds byte limit 2097152\n")
    check(b"\n//\0\na", status=2, stderr=b"ofmt NUL at byte 3\n")


def tokens():
    check(b'\n\n\nfoo_2(00, "// {} \\"\\\\\\t\\n\\r"); // abc\r\n// end',
          b'256 2 foo_2\n40 0 (\n257 0 00\n44 0 ,\n34 0 "// {} \\"\\\\\\t\\n\\r"\n'
          b'41 0 )\n59 0 ;\n258 0 // abc\n258 1 // end\n')
    check(b'f"  {{{n}}} // {x + 1}" f""',
          b'265 0 f"\n266 0   {{\n267 0 {\n256 0 n\n268 0 }\n266 0 }}\n266 0  // \n'
          b'267 0 {\n256 0 x\n43 0 +\n257 0 1\n268 0 }\n269 0 "\n265 0 f\n266 0 "\n269 0 "\n')
    check(b' f"abc', status=2, stderr=b"ofmt unclosed interpolated string at byte 1\n")
    check(b' f"{2', status=2, stderr=b"ofmt unclosed interpolation at byte 1\n")
    check(b'f"\\x"', status=2, stderr=b"ofmt unsupported escape at byte 3\n")
    check(b'f"bad\t"', status=2, stderr=b"ofmt invalid string byte at byte 5\n")
    check(b'f"bad }"', status=2, stderr=b"ofmt unmatched interpolation brace at byte 6\n")
    check(b'f"{' * 2049, status=2, stderr=b"ofmt too deeply nested at byte 6144\n")
    pairs = b"-> != == <= >= || &&".split()
    check(b" ".join(pairs), b"".join(b"259 0 " + item + b"\n" for item in pairs))
    check(b"u64[0..=255]", b"256 0 u64\n91 0 [\n257 0 0\n260 0 ..=\n257 0 255\n93 0 ]\n")
    check(b"P(1).x", b"256 0 P\n40 0 (\n257 0 1\n41 0 )\n46 0 .\n256 0 x\n")
    check(b"P(..p).x", b"256 0 P\n40 0 (\n263 0 .\n46 0 .\n256 0 p\n41 0 )\n46 0 .\n256 0 x\n")
    for bad in (b".", b"..", b".. =", b".="):
        check(b"u64[0" + bad, status=2, stderr=b"ofmt unexpected character at byte 5\n")
    for bad in (b"p..x", b"p. // not an update\n.x", b"p.1", b"p. // no field\n"):
        check(bad, status=2, stderr=b"ofmt unexpected character at byte 1\n")
    check(b'  "unclosed\\', status=2, stderr=b"ofmt unterminated string at byte 2\n")
    check(b'"bad\n"', status=2, stderr=b"ofmt invalid string byte at byte 4\n")
    check(b'"\\z"', status=2, stderr=b"ofmt unsupported escape at byte 2\n")


def groups():
    check(b"needs // }\n{}{}", b"256 0 needs\n258 0 // }\n123e 1 {\n125e 0 }\n123 0 {\n125 0 }\n")
    check(b"model needs{}", b"256 0 model\n256 0 needs\n123 0 {\n125 0 }\n")
    check(b"}", status=2, stderr=b"ofmt unexpected closer at byte 0\n")
    check(b"{(}", status=2, stderr=b"ofmt mismatched closer at byte 2\n")
    for bad in (b"[}", b"{]", b"[)", b"(]"):
        check(bad, status=2, stderr=b"ofmt mismatched closer at byte 1\n")
    check(b"u64[0..=255", status=2, stderr=b"ofmt unclosed delimiter at byte 3\n")
    check(b"x:result<u64,bool", status=2, stderr=b"ofmt unclosed delimiter at byte 8\n")
    check(b"x:result<u64,bool]", status=2, stderr=b"ofmt mismatched closer at byte 17\n")
    check(b"fn first<T,U", status=2, stderr=b"ofmt unclosed delimiter at byte 8\n")
    check(b"fn first<T,U)", status=2, stderr=b"ofmt mismatched closer at byte 12\n")
    check(b"enum Pair<T", status=2, stderr=b"ofmt unclosed delimiter at byte 9\n")
    check(b"Pair<T>::A", b"256 0 Pair\n261 0 <\n256 0 T\n262 0 >\n58 0 :\n270 0 :\n256 0 A\n")
    check(b"record Pair<T", status=2, stderr=b"ofmt unclosed delimiter at byte 11\n")
    check(b"let p:Pair<u64]", status=2, stderr=b"ofmt mismatched closer at byte 14\n")
    check(b"{}\n(", status=2, stderr=b"ofmt unclosed delimiter at byte 3\n")
    check(b"(" * 2049, status=2, stderr=b"ofmt too deeply nested at byte 2048\n")


def canonical(source, expected, args=()):
    check(source, expected, args=args)
    check(expected, expected, args=args)
    check(source, args=("--check", *args), status=int(source != expected))
    check(expected, args=(*args, "--check"))


def report(source, status, args=(), **record):
    for option in [("--json", *args), ("--check", *args, "--json"), ("--json", "--check", *args)]:
        run = subprocess.run([*COMMAND, *option], input=source, capture_output=True, timeout=10)
        assert run.returncode == status and run.stderr == b"", run
        assert json.loads(run.stdout) == {"schema": "oil.fmt.v1", "ok": status != 2, **record}, run


def literals():
    # Quote, escape and non-ASCII runs end at every alignment modulo 64.
    rows = []
    for i in range(64):
        rows.append(b'"' + b"x" * i + b'\\"' + b"\xff" * i + b'\\\\";\n')
    block = b"".join(rows)
    check(block, block)
    for n in [7, 8, 15, 16, 63, 64, 4096, 65536]:
        for letter in (b"x", b"\xff"):
            start = b'"' + letter * n
            check(start + b'\x1f"', status=2, stderr=f"ofmt invalid string byte at byte {n+1}\n".encode())
            check(start, status=2, stderr=b"ofmt unterminated string at byte 0\n")


def native_syntax():
    canonical(b'print(f"  {{{if y{"}"}else{"x"}}}} {n}if{n}  ")',
              b'print(f"  {{{if y {\n    "}"\n} else {\n    "x"\n}}}} {n}if{n}  ")\n')
    canonical(b'write(f"  {if y{write(f" {n} ");7}else{0}} ")',
              b'write(f"  {if y {\n    write(f" {n} ");\n    7\n} else {\n    0\n}} ")\n')
    canonical(b'print(f" { // } comment\n1+2  // trailing\n}  ok ")',
              b'print(f" { // } comment\n    1 + 2 // trailing\n}  ok ")\n')
    canonical(b'format(0,4,f"{try  (value)}")', b'format(0, 4, f"{try (value)}")\n')
    canonical(b'f "regular";name f"ignored"; E: :X', b'f "regular";\nname f"ignored";\nE: : X\n')
    canonical(b'on_exit done(a,b);let x=Choice < u64 ,bytes > :: Right("x");on_exit(x)',
              b'on_exit done(a, b);\nlet x = Choice<u64, bytes>::Right("x");\non_exit(x)\n')
    canonical(b'enum Choice <L,R> {Left(L), Right(R),Missing}',
              b'enum Choice<L, R> {\n    Left(L), Right(R), Missing\n}\n')
    canonical(b'match m{Choice <u64,bytes> :: Right(v)if v<len(s) {v} '
              b'Choice<u64,bytes>.Left(x){x}Choice::Missing {0}}',
              b'match m {\n    Choice<u64, bytes>::Right(v) if v < len(s) {\n        v\n    }\n'
              b'    Choice<u64, bytes>.Left(x) {\n        x\n    }\n    Choice::Missing {\n'
              b'        0\n    }\n}\n')


def widths():
    for n in (40, 80, 96, 120, 240):
        args = ("--width", str(n))
        for over in (0, 1):
            word = b"x" * (n - 6 + over)
            flat = b"f(" + word + b", b)\n"
            multiline = b"f(\n    " + word + b",\n    b\n)\n"
            canonical(flat, multiline if over else flat, args)
    args = ("--width", "40")
    flat = b"if is_valid(user) && user_has_permission() {}\n"
    wrapped = b"if is_valid(user) &&\n    user_has_permission() {}\n"
    canonical(flat, wrapped, args)
    report(flat, 1, args, changed=True, inputBytes=len(flat), outputBytes=len(wrapped),
           byte=20, line=1, column=21)
    canonical(b"fn f(p:bytes)->unit needs{stdout}{}",
              b"fn f(\n    p: bytes\n) -> unit needs { stdout } {}\n", args)
    canonical(b'print("' + b"x" * 50 + b'")', b'print("' + b"x" * 50 + b'")\n', args)
    for bad in ["", "0", "39", "241", "040", "+42", "-40", "40 ", "4a", "9" * 64, "--json"]:
        check(b"(", args=("--width", bad), status=2, stderr=USAGE)
    for options in [("--width",), (*args, *args), ("--json", "--json"), ("--check", "--check")]:
        check(b"(", args=options, status=2, stderr=USAGE)


def crlf():
    args = ("--crlf",)
    source = b'// \xff\r\r\nfn f()->unit{print("\\r\\n")// end  \n}\n\nfn g()->unit{}'
    lf = b'// \xff\nfn f() -> unit {\n    print("\\r\\n") // end  \n}\n\nfn g() -> unit {}\n'
    windows = lf.replace(b"\n", b"\r\n")
    canonical(source, windows, args)
    canonical(windows, lf)
    canonical(b" \r\n\t", b"", args)
    canonical(b"// embedded\rdata", b"// embedded\rdata\r\n", args)
    canonical(b"f(" + b"x" * 35 + b",y)",
              b"f(\r\n    " + b"x" * 35 + b",\r\n    y\r\n)\r\n", (*args, "--width", "40"))
    report(b"// a\r\nx\n", 1, args, changed=True, inputBytes=8, outputBytes=9, byte=7, line=2, column=2)
    report(windows, 0, args, changed=False, inputBytes=len(windows), outputBytes=len(windows))
    check(b"x", args=(*args, *args), status=2, stderr=USAGE)


def modules_and_bindings():
    # Import order and repetition are significant to source tools. Do not
    # sort, deduplicate or try to open siblings while formatting stdin.
    canonical(b"use price ;use math;use price;// repeat\nfn total()->u64{42}",
              b"use price;\nuse math;\nuse price; // repeat\nfn total() -> u64 {\n    42\n}\n")
    canonical(b"fn half(cents:u64 [0 ..= 250])->u64 [0..=125]{let value:u64 [0..=125] =cents/2;value}",
              b"fn half(\n    cents: u64[0..=250]\n) -> u64[0..=125] {\n"
              b"    let value: u64[0..=125] = cents / 2;\n    value\n}\n", ("--width", "40"))
    canonical(b"fn value(n:u64[0..=// range\n255])->u64[0..=255]{n}",
              b"fn value(n: u64[\n    0..= // range\n    255\n]) -> u64[0..=255] {\n    n\n}\n")
    canonical(b"fn buy()->result{let amount=try run(plan,first(),second());ok(amount)}",
              b"fn buy() -> result {\n    let amount = try run(\n        plan,\n        first(),\n"
              b"        second()\n    );\n    ok(amount)\n}\n", ("--width", "40"))
    canonical(b"let value=try// first error\nrun(plan,first,second);ok(value)",
              b"let value = try // first error\n    run(plan, first, second);\nok(value)\n")
    canonical(b"fn try(x:u64)->result{ok(x)}fn f()->result{let v=// get\ntry(ok(1));try(v)}",
              b"fn try(x: u64) -> result {\n    ok(x)\n}\n\nfn f() -> result {\n"
              b"    let v = // get\n        try (ok(1));\n    try(v)\n}\n")
    canonical(b"for i in range(6){if i==3{break;};if i==1{continue;};}",
              b"for i in range(6) {\n    if i == 3 {\n        break;\n    };\n"
              b"    if i == 1 {\n        continue;\n    };\n}\n")
    report(b"// bounds\nu64[0..=255}", 2, code="groups", message="ofmt mismatched closer at byte",
           byte=21, line=2, column=12)


def private_functions():
    canonical(b"fn private(private:u64)->u64{private}private fn pick<T,U,>(a:T,b:U)->T{a}"
              b"private fn next()->u64{let private=private(3);pick(private,true)}",
              b"fn private(private: u64) -> u64 {\n    private\n}\n\n"
              b"private fn pick<T, U,>(\n    a: T,\n    b: U\n) -> T {\n    a\n}\n\n"
              b"private fn next() -> u64 {\n    let private = private(3);\n    pick(private, true)\n}\n",
              ("--width", "40"))
    canonical(b"fn a()->unit{}private// file\n// helper\nfn// name\npick < T,// first\nU, > "
              b"(a:T,b:U)->T{a}// done\nprivate fn end()->unit{}",
              b"fn a() -> unit {}\n\nprivate // file\n// helper\nfn // name\n"
              b"pick<\n    T, // first\n    U,\n>(a: T, b: U) -> T {\n    a\n} // done\n\n"
              b"private fn end() -> unit {}\n")
    # A fragment after a block only gets a declaration break for private fn.
    canonical(b"{}private(x){}private// word\n(x){}private// fn",
              b"{} private(x) {} private // word\n(x) {} private // fn\n")


def constants():
    canonical(b"use protocol;const WORD:u64=4;const HEADER:u64=2*WORD;enum Kind{A(u64)}"
              b"const BODY:u64[WORD ..= (HEADER+2)*WORD]=WORD+HEADER;record Row(WORD:u64[0..=BODY-1]);",
              b"use protocol;\nconst WORD: u64 = 4;\nconst HEADER: u64 = 2 * WORD;\n"
              b"enum Kind {\n    A(u64)\n}\n\nconst BODY: u64[WORD..=(HEADER + 2) * WORD] = WORD + HEADER;\n"
              b"record Row(WORD: u64[0..=BODY - 1]);\n")
    canonical(b"const MASK:u64=((256*256)-1)&(A|B^C);const LEFT:u64=(MASK%4+8)/2;",
              b"const MASK: u64 = ((256 * 256) - 1) & (A | B ^ C);\nconst LEFT: u64 = (MASK % 4 + 8) / 2;\n")
    narrow = ("--width", "40")
    canonical(b"const MAX_BODY:u64[WORD..=CAPACITY-HEADER]=CAPACITY-(HEADER+WORD);",
              b"const MAX_BODY: u64[\n    WORD..=CAPACITY - HEADER\n] = CAPACITY - (HEADER + WORD);\n", narrow)
    canonical(b"const Z:u64=FIRST_TERM+SECOND_TERM+THIRD_TERM+FOURTH_TERM;const B:u64=Z;",
              b"const Z: u64 =\n    FIRST_TERM + SECOND_TERM +\n    THIRD_TERM + FOURTH_TERM;\n"
              b"const B: u64 = Z;\n", narrow)
    canonical(b"const B:u64[WORD..=// high\nHEADER+WORD]=HEADER+// extra\nWORD;",
              b"const B: u64[\n    WORD..= // high\n    HEADER + WORD\n] = HEADER + // extra\n    WORD;\n", narrow)
    # Include the semicolon when measuring an initializer.
    for size in (40, 41):
        name = b"X" * (size - len(b"const N: u64 = ( + 1);"))
        flat = b"const N: u64 = (" + name + b" + 1);\n"
        canonical(flat, flat.replace(b"= ", b"=\n    ") if size > 40 else flat, narrow)


def native_arrays():
    narrow = ("--width", "40")
    canonical(b"fn rotate(a:[u64;\n\nN])->[u64;N]{[a[N-1],a[0],a[1],]}",
              b"fn rotate(a: [u64; N]) -> [u64; N] {\n    [a[N - 1], a[0], a[1],]\n}\n", narrow)
    canonical(b"fn pick(a:[u64;2])->u64{[[1,2] [0],flip(a) [1],(a) [0]] [(2-1)]}",
              b"fn pick(a: [u64; 2]) -> u64 {\n    [\n        [1, 2][0],\n"
              b"        flip(a)[1],\n        (a)[0]\n    ][(2 - 1)]\n}\n", narrow)
    canonical(b"if[1][0]>0{[1]}else{[2]} [0];while[0][0]>1{break;};match[1][0]{_ {0}}",
              b"if [1][0] > 0 {\n    [1]\n} else {\n    [2]\n}[0];\n"
              b"while [0][0] > 1 {\n    break;\n};\nmatch [1][0] {\n    _ {\n        0\n    }\n}\n")
    # A semicolon nested in an element block still terminates a statement.
    # The initializer uses ordinary call wrapping, even inside a literal.
    canonical(b"[if ok{let x=make(first_value,second_value);x}else{0},1]",
              b"[\n    if ok {\n        let x = make(\n            first_value,\n"
              b"            second_value\n        );\n        x\n    } else {\n"
              b"        0\n    },\n    1\n]\n", narrow)
    canonical(b"let a:[u64 // word\n;\n\nWIDTH]=// values\n[1,// first\n2,]// index\n"
              b"[WIDTH -// last\n1];next()",
              b"let a: [\n    u64 // word\n    ; WIDTH\n] = // values\n    [\n"
              b"        1, // first\n        2,\n    ] // index\n    [\n"
              b"        WIDTH - // last\n            1\n    ];\nnext()\n", narrow)
    canonical(b"let a:[u64;// length\n2]=[one(1,2),[3,4] // row\n[0],];"
              b"print(a // index\n[// first\n0]);",
              b"let a: [\n    u64; // length\n    2\n] = [\n    one(1, 2),\n"
              b"    [3, 4] // row\n        [0],\n];\nprint(\n    a // index\n"
              b"        [ // first\n            0\n        ]\n);\n", narrow)
    terms = b"FIRST_TERM+SECOND_TERM+THIRD_TERM+FOURTH_TERM"
    wrapped = b"    FIRST_TERM + SECOND_TERM +\n        THIRD_TERM + FOURTH_TERM\n"
    canonical(b"let a:[u64;" + terms + b"]=[0];print(a[" + terms + b"])",
              b"let a: [\n    u64;\n" + wrapped + b"] = [0];\nprint(a[\n" + wrapped + b"])\n", narrow)
    # Count the full suffix at the exact fit and one byte past it.
    for size in (40, 41):
        for left, right in ((b"[", b"]"), (b"f(", b")")):
            name = b"x" * (size - len(left + b", b" + right + b"[N - 1]"))
            flat = left + name + b", b" + right + b"[N - 1]\n"
            split = left + b"\n    " + name + b",\n    b\n" + right + b"[N - 1]\n"
            canonical(flat, split if size > 40 else flat, narrow)
    for size in (48, 49):
        tail = b") -> [u64; N] needs { stdout } {"
        param = b"x" * (size - len(b"fn f(: u64" + tail)) + b": u64"
        header = b"fn f(" + param + tail
        split = b"fn f(\n    " + param + b"\n" + tail
        body = b"\n    [1]\n}\n"
        canonical(header + body, (split if size > 48 else header) + body, ("--width", "48"))


def array_results():
    narrow = ("--width", "40")
    canonical(b"fn put(r:result<[u64;N],u64>,i:u64)->result<[u64;N],u64>{"
              b"let a=try r;array_set(a,i,a[N-1],)}",
              b"fn put(\n    r: result<[u64; N], u64>,\n    i: u64\n) -> result<[u64; N], u64> {\n"
              b"    let a = try r;\n    array_set(a, i, a[N - 1],)\n}\n", narrow)
    # The joined spelling puts '(' in column 40. The separate '=' costs
    # one more byte, so the whole call moves to a continuation.
    canonical(b"let r:result<[u64;N],u64>=array_set(a,i,42);",
              b"let r: result<[u64; N], u64>= array_set(\n    a,\n    i,\n    42\n);\n", narrow)
    canonical(b"let r:result<[u64;N],u64> =array_set(a,i,42);",
              b"let r: result<[u64; N], u64> =\n    array_set(a, i, 42);\n", narrow)
    canonical(b"let r:result<[u64;N],u64>=match array_set(a,i,v){ok(x){ok(x)}err(i){err(i)}};use_r(r)",
              b"let r: result<[u64; N], u64>=\n    match array_set(a, i, v) {\n"
              b"        ok(x) {\n            ok(x)\n        }\n        err(i) {\n"
              b"            err(i)\n        }\n    };\nuse_r(r)\n", narrow)
    # The match stays on the continuation through a wrapped subject call.
    # Its closing brace releases the indent before the next statement.
    for prefix, expected in [(b"let r:result<[u64;N],u64>=", b"let r: result<[u64; N], u64>="),
                             (b"let r:result<[u64;N],u64> =", b"let r: result<[u64; N], u64> ="),
                             (b"let r=try", b"let r = try")]:
        canonical(prefix + b"// copy\nmatch array_set([10,20],i,wrap_add(1,2)){"
                  b"ok(a){array_set(a,0,a[1])}err(i){retry(i)}};consume(r)",
                  expected + b" // copy\n    match array_set(\n        [10, 20],\n"
                  b"        i,\n        wrap_add(1, 2)\n    ) {\n"
                  b"        ok(a) {\n            array_set(a, 0, a[1])\n        }\n"
                  b"        err(i) {\n            retry(i)\n        }\n    };\nconsume(r)\n", narrow)
    canonical(b"fold i in range(2)with r=// seed\nok([1,2]){let a=try r;array_set(a,i,42)}",
              b"fold i in range(2) with r = // seed\n    ok([1, 2]) {\n"
              b"    let a = try r;\n    array_set(a, i, 42)\n}\n")


def integer_bounds():
    # The same spelling can be a type, parameter, function, field or local.
    canonical(b"record Packet(u8:u8 [ 1 ..= 127 ],count:u16,length:u32 [ 0 ..=65535 ]);"
              b"let u32:u32=65535;let q=Packet(u8:127,length:u32,..p);u16(q.u8)<u32",
              b"record Packet(u8: u8[1..=127], count: u16, length: u32[0..=65535]);\n"
              b"let u32: u32 = 65535;\nlet q = Packet(u8: 127, length: u32, ..p);\nu16(q.u8) < u32\n")
    canonical(b"fn u16(u8:u8 [1 ..=127])->u16 [1 ..=127]{u8}",
              b"fn u16(\n    u8: u8[1..=127]\n) -> u16[1..=127] {\n    u8\n}\n",
              ("--width", "40"))
    canonical(b"let n:u8 [1 ..=// high\n127]=p.u8;",
              b"let n: u8[\n    1..= // high\n    127\n] = p.u8;\n")
    canonical(b"record Reading(note:option<bytes>,i8:i8 [ - 128 ..= - 1],raw:i16,seq:i32 [ - 2147483648 ..= 2147483647 ]);"
              b"fn i16(i8:i8 [- 128..= - 1])->i16 [ - 128..= - 1]{let i32:i32 [- 128..= - 1]=i8;i32}",
              b"record Reading(\n    note: option<bytes>,\n    i8: i8[-128..=-1],\n    raw: i16,\n"
              b"    seq: i32[-2147483648..=2147483647]\n);\n"
              b"fn i16(\n    i8: i8[-128..=-1]\n) -> i16[-128..=-1] {\n    let i32: i32[-128..=-1] = i8;\n    i32\n}\n",
              ("--width", "40"))


def records():
    source = (b"record Point(x:u64,y:u64 [0 ..= 10],on:bool);"
              b"fn shift(p:Point)->Point{Point(wrap_add(p . x,1),p.y,!p.on)}"
              b"fn test_fold()->bool{let q:Point=Point(2,5,true);"
              b"let t=fold i in range(2)with s=q{shift(s)} . x;"
              b"t==4&&shift(q) . y==5&&Point(0,0,true).on&&(q).x==2&&if q.on{q}else{shift(q)}.on}")
    expected = b"""record Point(x: u64, y: u64[0..=10], on: bool);
fn shift(p: Point) -> Point {
    Point(wrap_add(p.x, 1), p.y, !p.on)
}

fn test_fold() -> bool {
    let q: Point = Point(2, 5, true);
    let t = fold i in range(2) with s = q {
        shift(s)
    }.x;
    t == 4 && shift(q).y == 5 && Point(0, 0, true).on && (q).x == 2 && if q.on {
        q
    } else {
        shift(q)
    }.on
}
"""
    canonical(source, expected)
    report(source, 1, changed=True, inputBytes=len(source), outputBytes=len(expected),
           byte=15, line=1, column=16)
    reference = os.environ.get("OIL_REFERENCE")
    if reference:
        for program in (source, expected):
            result = subprocess.run([reference, "test", "-", "--json"], input=program,
                                    capture_output=True, timeout=15)
            assert result.returncode == 0 and json.loads(result.stdout)["passed"] == 1, result
    if seed := os.environ.get("OIL_SEED"):
        main = b"\nfn main()->unit needs{stdout}{print(if test_fold(){1}else{0})}"
        images = [subprocess.check_output([seed], input=program + main, timeout=15)
                  for program in (source, expected)]
        assert images[0] == images[1]
    canonical(b"p // base\n . x+p.// field\ny", b"p // base\n    .x + p. // field\n    y\n")

    # Account for the semicolon and projected field at the soft width.
    args = ("--width", "40")
    for size in (40, 41):
        name = b"x" * (size - len(b"record P(: u64);"))
        flat = b"record P(" + name + b": u64);\n"
        split = b"record P(\n    " + name + b": u64\n);\n"
        canonical(flat, split if size > 40 else flat, args)
        name = b"x" * (size - len(b"P(, 2).value"))
        flat = b"P(" + name + b", 2).value\n"
        split = b"P(\n    " + name + b",\n    2\n).value\n"
        canonical(flat, split if size > 40 else flat, args)


def labeled_records():
    canonical(b"record Point(x:u64,y:u64);fn shift(p:Point)->Point{"
              b"Point( y : p . y,x:wrap_add(p.x,1),)}",
              b"record Point(x: u64, y: u64);\nfn shift(p: Point) -> Point {\n"
              b"    Point(y: p.y, x: wrap_add(p.x, 1),)\n}\n")
    # A later '>' must not turn 'result < limit' into a type annotation.
    canonical(b"fn flags(result:u64,limit:u64)->Flags{Flags(low:result<limit,high:result>limit)}",
              b"fn flags(result: u64, limit: u64) -> Flags {\n"
              b"    Flags(low: result < limit, high: result > limit)\n}\n")
    canonical(b"Flags(low:result<limit,high:false)",
              b"Flags(low: result < limit, high: false)\n")
    canonical(b"Point(y:Point(x:2,y:3,).y,x:wrap_add(a,b),).x",
              b"Point(\n    y: Point(x: 2, y: 3,).y,\n    x: wrap_add(a, b),\n).x\n",
              ("--width", "40"))
    canonical(b"Point(y:// source\nPoint(x:2,// offset\ny:3).y,x:1,)",
              b"Point(\n    y: // source\n        Point(\n            x: 2, // offset\n"
              b"            y: 3\n        ).y,\n    x: 1,\n)\n")


def record_updates():
    canonical(b"Point( .\t. (p) , ) . x", b"Point(..(p),).x\n")
    canonical(b"Point(y:mark(2),x:mark(1),. . base(p),)",
              b"Point(y: mark(2), x: mark(1), ..base(p),)\n")
    canonical(b"Point(y:Point(x:2,..p).x,..shift(p),).x",
              b"Point(\n    y: Point(x: 2, ..p).x,\n    ..shift(p),\n).x\n",
              ("--width", "40"))
    canonical(b"Point(y:p.y,..if keep{p}else{q}).x",
              b"Point(\n    y: p.y,\n    ..if keep {\n        p\n    } else {\n        q\n    }\n).x\n")
    canonical(b"Point(y:1,// override\n// base\n.// split\n// more\n.// fallback\n(Point(x:2,// delta\n..p)),).y",
              b"Point(\n    y: 1, // override\n    // base\n    . // split\n        // more\n        . // fallback\n"
              b"        (Point(\n            x: 2, // delta\n            ..p\n        )),\n).y\n")
    canonical(b"Point(. . // first\n// second\np)",
              b"Point(\n    .. // first\n        // second\n        p\n)\n")
    # Formatting a fragment must never turn two dots and '=' into a bound.
    canonical(b"P( . . = x)", b"P(.. = x)\n")


def enum_payloads():
    canonical(b"record Point(x:u64,y:u64);enum Event{Move(Point),Data(bytes),Region(slice),"
              b"Count(u64),Flag(bool),}enum State{On(bool)}record Key(n:u64);",
              b"record Point(x: u64, y: u64);\nenum Event {\n    Move(Point),\n    Data(bytes),\n"
              b"    Region(slice),\n    Count(u64),\n    Flag(bool),\n}\n\n"
              b"enum State {\n    On(bool)\n}\n\nrecord Key(n: u64);\n", ("--width", "40"))
    canonical(b"enum Message{Data(bytes),// raw\nRegion(slice),Done(bool)}",
              b"enum Message {\n    Data(bytes), // raw\n    Region(slice),\n    Done(bool)\n}\n")
    # Measure the variant line with indentation, independently of the header.
    for size in (40, 41):
        name = b"A" * (size - len(b"    (bytes), Data(slice)"))
        flat = b"enum Event {\n    " + name + b"(bytes), Data(slice)\n}\n"
        split = flat.replace(b", ", b",\n    ")
        canonical(flat, split if size > 40 else flat, ("--width", "40"))


def typed_results():
    canonical(b"(x:result<u64,bool>)", b"(x: result<u64, bool>)\n")
    canonical(b"fn f(borrow b:slice,h:result<u64,bytes>)->result<bool,bytes>{ok(true)}",
              b"fn f(\n    borrow b: slice,\n    h: result<u64, bytes>\n"
              b") -> result<bool, bytes> {\n    ok(true)\n}\n", ("--width", "40"))
    canonical(b"borrow x:slice=input;let a:result < u64 , bytes > = ok(1);"
              b"let b:result<bool,bytes>=ok(true);",
              b"borrow x: slice = input;\nlet a: result<u64, bytes> = ok(1);\n"
              b"let b: result<bool, bytes>= ok(true);\n")
    canonical(b"let z:result<VeryLengthyTypeName,AnotherLongType>=// assign\nok(x);",
              b"let z: result<\n    VeryLengthyTypeName,\n    AnotherLongType\n"
              b">= // assign\n    ok(x);\n", ("--width", "40"))
    canonical(b"fn f(a:result<u64,// one\nbool>)->result<bool,bytes>{ok(true)}",
              b"fn f(\n    a: result<\n        u64, // one\n        bool\n    >\n"
              b") -> result<bool, bytes> {\n    ok(true)\n}\n", ("--width", "40"))
    canonical(b"fn f(result:u64,borrow:u64)->bool{result<borrow&&borrow>=result}",
              b"fn f(result: u64, borrow: u64) -> bool {\n    result < borrow && borrow >= result\n}\n")
    canonical(b"match r{err(e){1}ok(x){n}};match c{C.No(x){0}C.Yes(y){1}}",
              b"match r {\n    err(e) {\n        1\n    }\n    ok(x) {\n        n\n    }\n};\n"
              b"match c {\n    C.No(x) {\n        0\n    }\n    C.Yes(y) {\n        1\n    }\n}\n")


def option_results():
    # The semicolon fits at byte 44 only with a joined assignment.
    for gap in (b"", b" "):
        prefix = b"let r: result<option<bytes>, u64>" + gap + b"="
        source = b"let r:result<option<bytes>,u64>" + gap + b"=ok(none);"
        canonical(source, prefix + (b"\n    " if gap else b" ") + b"ok(none);\n", ("--width", "44"))
        # Preserve all closing parentheses when measuring a single argument.
        for call in (b'ok(some("sample"))', b"ok((none))", b"lookup(0)"):
            canonical(prefix + call + b";", prefix + b"\n    " + call + b";\n", ("--width", "40"))
    # The first real break opportunity is inside the innermost call.
    canonical(b"let r:result<option<u64>,u64>=ok(some(f(x,y)));",
              b"let r: result<option<u64>, u64>= ok(some(f(\n    x,\n    y\n)));\n", ("--width", "43"))
    canonical(b"let r:result<option<u64>,u64> =ok(some(f(x,y)));",
              b"let r: result<option<u64>, u64> =\n    ok(some(f(x, y)));\n", ("--width", "43"))
    narrow = ("--width", "40")
    canonical(b"let r:result<option<bytes>,u64>=if valid(a)&&valid(b)&&valid(long_name){"
              b'ok(some("yes"))}// no\nelse{ok(none)};next()',
              b"let r: result<option<bytes>, u64>=\n    if valid(a) && valid(b) &&\n"
              b'        valid(long_name) {\n        ok(some("yes"))\n    } // no\n'
              b"    else {\n        ok(none)\n    };\nnext()\n", narrow)
    canonical(b"let r:result<option<bool>,u64> =match read(first,second)// subject\n"
              b"{ok(x){ok(x)}err(i){err(i)}};next()",
              b"let r: result<option<bool>, u64> =\n    match read(first, second) // subject\n"
              b"    {\n        ok(x) {\n            ok(x)\n        }\n"
              b"        err(i) {\n            err(i)\n        }\n    };\nnext()\n", narrow)
    canonical(b"let r:result<option<bool>,u64>=// c\nif check{let s:result<option<u64>,u64>=// i\n"
              b"if flag{ok(none)}else{ok(some(0))};use(s)}else{ok(none)};next()",
              b"let r: result<option<bool>, u64>= // c\n    if check {\n"
              b"        let s: result<option<u64>, u64>= // i\n            if flag {\n"
              b"                ok(none)\n            } else {\n                ok(some(0))\n"
              b"            };\n        use(s)\n    } else {\n        ok(none)\n    };\nnext()\n", narrow)


def option_types():
    # Payloads, bindings and labels use ordinary names in expressions.
    canonical(b"let x:option < bytes >=none;let some=7;let none=8;Flags(check:option<limit,on:some>none)",
              b"let x: option<bytes>= none;\nlet some = 7;\nlet none = 8;\n"
              b"Flags(check: option < limit, on: some > none)\n")
    narrow = ("--width", "40")
    canonical(b"fn f(x:option < // payload\nbytes>)->option<bool>{"
              b"match x{none{none}some(s){some(len(s)>0)}}}",
              b"fn f(\n    x: option< // payload\n        bytes\n    >\n) -> option<bool> {\n"
              b"    match x {\n        none {\n            none\n        }\n"
              b"        some(s) {\n            some(len(s) > 0)\n        }\n    }\n}\n", narrow)
    canonical(b"fn f(p:option<bool>,some:u8 [1 ..=127])->option<u64>{"
              b"match p{some(b){some(some)}none{none}}}",
              b"fn f(\n    p: option<bool>,\n    some: u8[1..=127]\n) -> option<u64> {\n"
              b"    match p {\n        some(b) {\n            some(some)\n        }\n"
              b"        none {\n            none\n        }\n    }\n}\n", narrow)
    canonical(b"let really_long_binding_name:option<bytes> = none;",
              b"let really_long_binding_name: option<\n    bytes\n> = none;\n", narrow)


def option_fields():
    # Spelling a field some or none must not turn a label into a match arm.
    canonical(b"record R(some:option<bool>,none:option<bytes>);"
              b"fn clear(r:R)->R{R(some:some(true),none:none,..r)}",
              b"record R(some: option<bool>, none: option<bytes>);\n"
              b"fn clear(r: R) -> R {\n    R(some: some(true), none: none, ..r)\n}\n")
    narrow = ("--width", "40")
    canonical(b"record Row<T>(caption:option<// note\nbytes>,data:T,delta:i64[- 10..= -1],count:option<u64>);",
              b"record Row<T>(\n    caption: option< // note\n        bytes\n    >,\n"
              b"    data: T,\n    delta: i64[-10..=-1],\n    count: option<u64>\n);\n", narrow)
    canonical(b'Row(count:some(0),caption:none,delta:- 2,..Row(caption:some("new"),..old)).caption',
              b"Row(\n    count: some(0),\n    caption: none,\n    delta: -2,\n"
              b'    ..Row(caption: some("new"), ..old)\n).caption\n', narrow)
    canonical(b"Row(delta:old .delta- - 1,..old);if - a< - 2{-(x-y)}else{-z}",
              b"Row(delta: old.delta - -1, ..old);\nif -a < -2 {\n    -(x - y)\n} else {\n    -z\n}\n")
    canonical(b"Row(delta:-// sign\n10,..old);let n=delta-// offset\n1;",
              b"Row(\n    delta: - // sign\n        10,\n    ..old\n);\nlet n = delta - // offset\n    1;\n")
    canonical(b"let x=- >;", b"let x = - >;\n")


def callbacks():
    narrow = ("--width", "40")
    canonical(b"fn call(f:fn (u64,u64)->u64,v:u8 [1 ..= 127])->u64{f(v,v)}",
              b"fn call(\n    f: fn(u64, u64) -> u64,\n    v: u8[1..=127]\n) -> u64 {\n"
              b"    f(v, v)\n}\n", narrow)
    canonical(b"fn dispatch<T>(map:fn(u64,// high\nu64)->bytes,x:T,end:fn()->unit)->T{end();x}",
              b"fn dispatch<T>(\n    map: fn(\n        u64, // high\n        u64\n    ) -> bytes,\n"
              b"    x: T,\n    end: fn() -> unit\n) -> T {\n    end();\n    x\n}\n", narrow)
    # The comma after the callback's return type belongs to the outer list.
    for size in (40, 41):
        name = b"f" * (size - len(b"    : fn(u64, bool) -> bytes,"))
        flat = (b"fn apply(\n    " + name + b": fn(u64, bool) -> bytes,\n    x: u64\n) -> bytes {\n"
                b"    " + name + b"(x, true)\n}\n")
        split = flat.replace(b"(u64, bool)", b"(\n        u64,\n        bool\n    )")
        canonical(flat, split if size > 40 else flat, narrow)


def type_parameters():
    canonical(b"fn choose < T > (flag:bool,a:T,b:T)->T{if flag{a}else{b}}",
              b"fn choose<T>(flag: bool, a: T, b: T) -> T {\n"
              b"    if flag {\n        a\n    } else {\n        b\n    }\n}\n")
    canonical(b"fn first<T,U,>(a:T,b:U)->T{a}fn test()->bool{first(1,true)<2&&3>(1)}",
              b"fn first<T, U,>(a: T, b: U) -> T {\n    a\n}\n\n"
              b"fn test() -> bool {\n    first(1, true) < 2 && 3 > (1)\n}\n")
    canonical(b"fn first<Val,// note\nU_2,>(a:Val,b:U_2)->Val{a}",
              b"fn first<\n    Val, // note\n    U_2,\n>(a: Val, b: U_2) -> Val {\n    a\n}\n")
    canonical(b"let r:result<u64,bytes>=(ok(1));", b"let r: result<u64, bytes>= (ok(1));\n")
    args = ("--width", "40")
    canonical(b"fn pass<T,E>(r:result<T,E>)->result<T,E>{let v:result<T,E>=r;v}",
              b"fn pass<T, E>(\n    r: result<T, E>\n) -> result<T, E> {\n"
              b"    let v: result<T, E>= r;\n    v\n}\n", args)
    canonical(b"fn pick<A,B,C,D>(a:A,b:B,c:C,d:D)->A{a}",
              b"fn pick<A, B, C, D>(\n    a: A,\n    b: B,\n    c: C,\n    d: D\n) -> A {\n    a\n}\n", args)
    # The parameter list's opening parenthesis must still fit after '>'.
    for size in (40, 41):
        head = b"fn " + b"f" * (size - len(b"fn <T>("))
        compact = head + b"<T>(\n    a: T\n) -> T {\n    a\n}\n"
        split = head + b"<\n    T\n>(a: T) -> T {\n    a\n}\n"
        canonical(compact, split if size > 40 else compact, args)


def generic_records():
    canonical(b"record Pair < T > (first:T,second:T);fn reverse<T>(p:Pair<T>)->Pair<T>{Pair(p.second,p.first)}",
              b"record Pair<T>(first: T, second: T);\nfn reverse<T>(p: Pair<T>) -> Pair<T> {\n"
              b"    Pair(p.second, p.first)\n}\n")
    # Preserve the lexer's >= token. A field label does not introduce a type.
    canonical(b"let p:Pair<u64>=Pair(1,2);let q:Pair<bool> = Pair(first:a<limit,second:b>limit);"
              b"Pair(first:pair<limit,..q)",
              b"let p: Pair<u64>= Pair(1, 2);\nlet q: Pair<bool> = Pair(first: a < limit, second: b > limit);\n"
              b"Pair(first: pair < limit, ..q)\n")
    narrow = ("--width", "40")
    canonical(b"record Entry<Key,// key\nValue>(key:Key,value:Value);"
              b"fn change<A,B>(old:Entry<B,A>,value:A)->Entry<B,A>{Entry(value:value,..old)}",
              b"record Entry<\n    Key, // key\n    Value\n>(key: Key, value: Value);\n"
              b"fn change<A, B>(\n    old: Entry<B, A>,\n    value: A\n) -> Entry<B, A> {\n"
              b"    Entry(value: value, ..old)\n}\n", narrow)
    canonical(b"fn f(p:Pair<First,// keep\nSecond>,x:T)->Pair<First,Second>{Pair(second:x,. .p)}",
              b"fn f(\n    p: Pair<\n        First, // keep\n        Second\n    >,\n    x: T\n"
              b") -> Pair<First, Second> {\n    Pair(second: x, ..p)\n}\n", narrow)


def match_guards():
    canonical(b"let row:Entry<bytes,u64> =Entry(value:2,..old);"
              b"match e{E.N(n)if row.value<n{Entry(value:n,..row)}E.N(v){row}}",
              b"let row: Entry<bytes, u64> = Entry(value: 2, ..old);\n"
              b"match e {\n    E.N(n) if row.value < n {\n        Entry(value: n, ..row)\n"
              b"    }\n    E.N(v) {\n        row\n    }\n}\n")
    narrow = ("--width", "40")
    canonical(b"match v{Value.N(n)if(n!=0){42/n}Value.N(v)if v<limit&&eligible(v){v}Value.N(n){0}}",
              b"match v {\n    Value.N(n) if (n != 0) {\n        42 / n\n    }\n"
              b"    Value.N(v) if v < limit &&\n        eligible(v) {\n        v\n    }\n"
              b"    Value.N(n) {\n        0\n    }\n}\n", narrow)
    canonical(b"match x{Value.A(n)if matches_range(n,lower,upper){n}"
              b"Value// tag\n.A(v)if// guard\nv>1{1}Value.A(n){0}}",
              b"match x {\n    Value.A(n) if\n        matches_range(n, lower, upper) {\n        n\n    }\n"
              b"    Value // tag\n        .A(v) if // guard\n        v > 1 {\n        1\n    }\n"
              b"    Value.A(n) {\n        0\n    }\n}\n", narrow)
    canonical(b"let _=4;match v{Value.N(n)if n>0{n}_{_}}",
              b"let _ = 4;\nmatch v {\n    Value.N(n) if n > 0 {\n        n\n    }\n"
              b"    _ {\n        _\n    }\n}\n")
    canonical(b"match e{E.A(_)if match flag{Flag.Yes(b){b}_{false}}{_}_// fallback\n{0}}",
              b"match e {\n    E.A(_) if match flag {\n        Flag.Yes(b) {\n            b\n        }\n"
              b"        _ {\n            false\n        }\n    } {\n        _\n    }\n"
              b"    _ // fallback\n    {\n        0\n    }\n}\n", narrow)
    canonical(b"match _{_{_.x}};match e{E.A(v){}_{}}",
              b"match _ {\n    _ {\n        _.x\n    }\n};\nmatch e {\n    E.A(v) {}\n    _ {}\n}\n")


def fragment_boundaries():
    # The native lexer starts pairing equals signs one byte before ofmt.
    canonical(b"..= =; ..= ==; ..== =; ..=== ==; ..====", b"..= =;\n..= ==;\n..== =;\n..=== ==;\n..====\n")
    lower = b"0" * 36
    canonical(b"u64[" + lower + b"..==1]", b"u64[\n    " + lower + b"..==\n        1\n]\n",
              ("--width", "40"))
    # A sign or subtraction can precede a closing angle, including >=.
    canonical(b"fn f< - >; let x:T<A - >=x", b"fn f<- >;\nlet x: T<A - >= x\n")


def formatting():
    literals()
    native_syntax()
    widths()
    crlf()
    modules_and_bindings()
    private_functions()
    constants()
    native_arrays()
    array_results()
    integer_bounds()
    records()
    labeled_records()
    record_updates()
    enum_payloads()
    typed_results()
    option_results()
    option_types()
    option_fields()
    callbacks()
    type_parameters()
    generic_records()
    match_guards()
    fragment_boundaries()
    report(b"ok(1)\n", 0, changed=False, inputBytes=6, outputBytes=6)
    report(b"x", 1, changed=True, inputBytes=1, outputBytes=2, byte=1, line=1, column=2)
    report(b" ", 1, changed=True, inputBytes=1, outputBytes=0, byte=0, line=1, column=1)
    report(b"// title\nlet x=2;\n", 1, changed=True, inputBytes=18, outputBytes=20, byte=14, line=2, column=6)
    report(b"// \xff\n{}", 1, changed=True, inputBytes=7, outputBytes=8, byte=7, line=2, column=3)
    report(b"(\n}", 2, code="groups", message="ofmt mismatched closer at byte", byte=2, line=2, column=1)
    report(b"// \xff\n\0", 2, code="lex", message="ofmt NUL at byte", byte=5, line=2, column=1)

    for options in [("--unknown",), ("--check", "-"), ("file.oil",), ("--edits", "--edits")]:
        check(b"", args=options, status=2, stderr=USAGE)
    # A read-only stderr forces EBADF even when the source is valid.
    with open(os.devnull, "rb") as readonly:
        result = subprocess.run([*COMMAND, "--json", "--width", "241"], input=b"a+b",
                                stdout=subprocess.PIPE, stderr=readonly, timeout=5)
        assert (result.returncode, result.stdout) == (2, b""), result
    for flags in [("--compact",), ("--json", "--json"), ("--check",), ("--edits",), ("--crlf",),
                  ("--width", "96"), ("--help",), ("source.oil",)]:
        for args in [("--compact", *flags), (*flags, "--compact"), ("--json", "--compact", *flags)]:
            check(b"(", args=args, status=2, stderr=USAGE)
    for option in ["-h", "--help"]:
        check(b"", USAGE + b"Write formatted Oil to stdout. --check is silent and exits 1 if changes are needed.\n"
              b"In formatting mode, --json implies --check and emits a single oil.fmt.v1 report.\n"
              b"--width N sets the soft line width in bytes (40 to 240, default 96).\n"
              b"--crlf writes and checks CRLF line endings. The default is LF.\n"
              b"--edits implies --json and includes whitespace replacements at original byte offsets.\n"
              b"--compact strips line comments and excess whitespace. Only --json may accompany it.\n"
              b"--compact --json emits an oil.compact.v1 token map instead of source.\n",
              args=(option,))
    check(b"(", status=2, stderr=b"ofmt unclosed delimiter at byte 0\n", args=("--check",))
    # Same size, different byte positions in a whole word and a partial tail.
    for n in range(16):
        prefix = b"x" * n
        canonical(prefix + b"f(1) ", prefix + b"f(1)\n")
        canonical(prefix + b"f(1 )", prefix + b"f(1)\n")

    for char in [b"@", b"\\", b"\x01", b"\xff", b".", b"$"]:
        check(b"fn ok()->unit{}\n" + char, status=2, stderr=b"ofmt unexpected character at byte 16\n")
    canonical(b" \r\n   ", b"")
    canonical(b"fn a( )->unit { } fn b()->unit needs{ stdout }{print(1);print(2)}",
              b"fn a() -> unit {}\n\nfn b() -> unit needs { stdout } {\n    print(1);\n    print(2)\n}\n")
    canonical(b"export fn f(p:bool,v:u64)->u64{if(!p||v!=1){v}else{0}}",
              b"export fn f(p: bool, v: u64) -> u64 {\n    if (!p || v != 1) {\n"
              b"        v\n    } else {\n        0\n    }\n}\n")
    canonical(b'match ok(7){ok(v){print(v)}err(e){print(" {a, b} // ")}};',
              b'match ok(7) {\n    ok(v) {\n        print(v)\n    }\n    err(e) {\n'
              b'        print(" {a, b} // ")\n    }\n};\n')
    canonical(b"for i in range(4){let n=(i+2)*3;};while !done(){tick()};",
              b"for i in range(4) {\n    let n = (i + 2) * 3;\n};\nwhile !done() {\n    tick()\n};\n")
    canonical(b"let r=fold j in range(2)with sum=ok(1){sum};",
              b"let r = fold j in range(2) with sum = ok(1) {\n    sum\n};\n")


    canonical(b"fn a()->unit{}// old\n// new\nfn b()->unit{}",
              b"fn a() -> unit {} // old\n\n// new\nfn b() -> unit {}\n")
    canonical(b"fn a()->unit{}\r\n \t // new  \r\n fn b()->unit{}\r\n",
              b"fn a() -> unit {}\n\n// new  \nfn b() -> unit {}\n")
    canonical("// π\nfn f()->unit{\n// ☕\nlet a=1;// in body  \n\n\nprint(a)}".encode(),
              "// π\nfn f() -> unit {\n    // ☕\n    let a = 1; // in body  \n\n    print(a)\n}\n".encode())
    canonical(b"x/ // slash after divide\n2;//eof", b"x / // slash after divide\n    2; //eof\n")
    canonical(b"fn f()->u64{let a= // value\n// after tax\nx+ // delta\ny;a}",
              b"fn f() -> u64 {\n    let a = // value\n        // after tax\n        x + // delta\n"
              b"        y;\n    a\n}\n")
    canonical(b"if x&&// test\nready(a,// arg\nb){go()};next()",
              b"if x && // test\n    ready(\n        a, // arg\n        b\n    ) {\n    go()\n};\nnext()\n")
    canonical(b"f(a,// +\nb); // =\ng()", b"f(\n    a, // +\n    b\n); // =\ng()\n")
    canonical(b"if x&&// why\n(((if p{a}else{b}))){ok()};end()",
              b"if x && // why\n    (((if p {\n        a\n    } else {\n        b\n    }))) {\n"
              b"    ok()\n};\nend()\n")
    canonical(b"// {} () \xff\n\n\n//x\n//y", b"// {} () \xff\n\n//x\n//y\n")


    # Exactly 96 columns stays on one line. A single extra byte expands
    # the direct comma group, leaving nested calls and strings untouched.
    for n in [89, 90, 91]:
        left = b"a" * n
        flat = b"f(" + left + b", b)\n"
        wide = b"f(\n    " + left + b",\n    b\n)\n"
        canonical(flat, wide if n > 90 else flat)
    canonical(b"outer(" + b"x" * 85 + b", f(a,b), y)",
              b"outer(\n    " + b"x" * 85 + b",\n    f(a, b),\n    y\n)\n")
    canonical(b"fn f(a:u64,//first\nb:u64)->unit needs {native,//e\nstdout}{}",
              b"fn f(\n    a: u64, //first\n    b: u64\n) -> unit needs {\n"
              b"    native, //e\n    stdout\n} {}\n")
    canonical(b"fn f()->unit{g(x, // note\nh(2,3))}",
              b"fn f() -> unit {\n    g(\n        x, // note\n        h(2, 3)\n    )\n}\n")
    canonical(b"f(a,wrap(g(1,//nested\n2)),d)",
              b"f(\n    a,\n    wrap(g(\n        1, //nested\n        2\n    )),\n    d\n)\n")
    canonical(b"f(a,if ready(){b}else{c},d)",
              b"f(\n    a,\n    if ready() {\n        b\n    } else {\n        c\n    },\n    d\n)\n")
    canonical(b'f(a,h("// {"),if ready(){})', b'f(a, h("// {"), if ready() {})\n')
    canonical(b"f(if ok{a}else{b})", b"f(if ok {\n    a\n} else {\n    b\n})\n")
    check(b"f(x,g(1,// unclosed\n2)", status=2, stderr=b"ofmt unclosed delimiter at byte 1\n")

    # A return type or capability list can overflow an otherwise short
    # parameter list. Include the closing brace of an empty body.
    for tail in (b" -> result<u64, ParseError> needs { native } {\n    ok(1)\n}",
                 b" -> unit {}", b" -> unit needs { stdout } {}", b" -> u64 {\n    1\n}",
                 b" -> u64[1..=7] {\n    1\n}", b" -> u64[1..=7] needs { native } {\n    1\n}"):
        for size in (96, 97):
            head = b"export fn render("
            name = b"x" * (size - len(head + b": bytes)" + tail.splitlines()[0]))
            param = name + b": bytes"
            flat = head + param + b")" + tail + b"\n"
            split = head + b"\n    " + param + b"\n)" + tail + b"\n"
            canonical(flat, split if size > 96 else flat)
    canonical(b"fn render(a:u64,b:u64,c:u64,d:u64,e:u64,f:u64,g:u64,h:u64)->unit needs{stdout}{}",
              b"fn render(\n" + b"".join(b"    %c: u64,\n" % n for n in b"abcdefg") +
              b"    h: u64\n) -> unit needs { stdout } {}\n")
    long_name = b"f" * 88
    canonical(b"fn " + long_name + b"()->unit{}", b"fn " + long_name + b"() -> unit {}\n")
    canonical(b"g(" + long_name + b")!=true", b"g(" + long_name + b") != true\n")


    lhs = b"a" * 75
    canonical(b"if !(" + lhs + b"&&(if p{a}else{b})){ok()}",
              b"if !(" + lhs + b" &&\n    (if p {\n        a\n    } else {\n        b\n    })) {\n"
              b"    ok()\n}\n")
    canonical(b"if " + lhs + b" && ready(1, call(x,y)) || published {}",
              b"if " + lhs + b" &&\n    ready(1, call(x, y)) || published {}\n")
    canonical(b"fn g()->bool{" + lhs + b"||!allowed(token)&&ok}",
              b"fn g() -> bool {\n    " + lhs + b" ||\n        !allowed(token) && ok\n}\n")
    canonical(b"if a&&b||c{foo()}else{bar()}",
              b"if a && b || c {\n    foo()\n} else {\n    bar()\n}\n")


    argument = b"x" * 50
    canonical(b"if a&&ready("+argument+b","+argument+b"){go()};next()",
              b"if a &&\n    ready(\n        "+argument+b",\n        "+argument+
              b"\n    ) {\n    go()\n};\nnext()\n")


if __name__ == "__main__":
    {"streams": streams, "tokens": tokens, "groups": groups, "format": formatting}[sys.argv[1]]()
