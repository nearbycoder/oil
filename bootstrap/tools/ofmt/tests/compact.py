"""Check compact byte ranges against the native compiler's token boundaries."""
import json
import subprocess
import sys

from oil_tokens import NATIVE, code, lex


def verify(command):
    def invoke(source, *flags, status=0):
        result = subprocess.run([*command, *flags], input=source, capture_output=True, timeout=20)
        assert result.returncode == status, (result.returncode, result.stderr)
        if not status or "--json" in flags:
            assert not result.stderr, result.stderr
        else:
            assert result.stderr and not result.stdout
        return result.stdout

    def case(source, expected):
        output = invoke(source, "--compact")
        assert output == expected + b"\n", (output[:100], expected[:100])
        assert invoke(output, "--compact") == output
        raw = invoke(source, "--compact", "--json")
        assert raw == invoke(source, "--json", "--compact")
        assert raw.isascii() and raw.endswith(b"\n") and raw.count(b"\n") == 1
        before = code(source)
        after = list(lex(output, NATIVE))
        assert [m.group() for m in before] == [m.group() for m in after]
        rows = [[i, *a.span(), *b.span()] for i, (a, b) in enumerate(zip(before, after))]
        assert json.loads(raw) == {
            "schema": "oil.compact.v1", "ok": True, "inputBytes": len(source),
            "outputBytes": len(output), "tokens": rows,
        }
        return len(raw)

    for empty in (b"", b"\r\n ", b" // eof", b"// } \xff\r\n// tail"):
        case(empty, b"")
    case(b'fn // a\n _x1  ( )  ->  bytes { "a // \xff \\" b" } // \n',
         b'fn _x1()->bytes{"a // \xff \\" b"}')
    case(b"a // name\nb2 _3 007 8 1x; x/ // comment\n /y", b"a b2 _3 007 8 1 x;x/ /y")
    case(b"let n : option < u8 > // binding\n = none; x >= 0", b"let n:option<u8> =none;x>=0")
    case(b"fn f()->bool{let private=private(1); private < 2} private// local\r\n"
         b"fn // name\n private < T,// keep\n > (private:T) -> T {private}",
         b"fn f()->bool{let private=private(1);private<2}private fn private<T,>(private:T)->T{private}")
    case(b"i64[ - 20 ..= - 2 ];x - - 1 / - 2 % 3", b"i64[-20..=-2];x--1/-2%3")
    case(b"fn f(x: i8 [ - 128 ..= - // upper\n 1 ], y: i16) -> i32 [ - 0 ..= 07 ] { - 0 }",
         b"fn f(x:i8[-128..=-1],y:i16)->i32[-0..=07]{-0}")
    case(b"R(x: - 0, . // update\n . r ) . x", b"R(x:-0,..r).x")
    # Each delimiter, including the type semicolon and both sides of
    # "][", has its own native row. A slash before a comment is division.
    arrays = (b"fn pick(a:[u64 // ;]\r\n; // count\nWIDTH],n:u64[0..=1])->u64{"
              b"[[a[0],a[1],] // row\n[WIDTH / // half\n2],(a) [0],] [1]}")
    projection = b"fn pick(a:[u64;WIDTH],n:u64[0..=1])->u64{[[a[0],a[1],][WIDTH/2],(a)[0],][1]}"
    case(arrays, projection)
    case(invoke(arrays, "--width", "40", "--crlf"), projection)
    case(invoke(projection), projection)
    # A joined >= has one native row. Keep the two rows when a comment
    # separates the angle and assignment, even next to an ordinary >=.
    updates = (b"let r:result < [u64; // width\r\n N],u64 >= array_set(a,i,wrap_add(a[0],2),);"
               b"let s:result<[u64;N],u64> // bind\n =r;let b=try(s);b[0] >= i")
    projection = (b"let r:result<[u64;N],u64>=array_set(a,i,wrap_add(a[0],2),);"
                  b"let s:result<[u64;N],u64> =r;let b=try(s);b[0]>=i")
    case(updates, projection)
    case(invoke(updates, "--width", "40", "--crlf"), projection)
    case(invoke(projection), projection)
    # Within a type the inner '>' ends option. Only the outer '>' can
    # share an assignment. Even invalid edits must preserve >= = vs > ==.
    lookups = (b"let a:result<option< // kind\r\nbytes>,u64>=ok(some(label()));"
               b"let b:result<option<bool>,u64> // bind\n =ok(some(i >= 2));"
               b"let c:result<option<u64>,u64>= =lookup(1);"
               b"let d:result<option<u64>,u64> // incomplete\n ==lookup(2);")
    projection = (b"let a:result<option<bytes>,u64>=ok(some(label()));"
                  b"let b:result<option<bool>,u64> =ok(some(i>=2));"
                  b"let c:result<option<u64>,u64>==lookup(1);"
                  b"let d:result<option<u64>,u64> ==lookup(2);")
    case(lookups, projection)
    case(invoke(lookups, "--width", "40", "--crlf"), projection)
    case(invoke(projection), projection)
    # Check the native map on both sides of a pretty-print pass. Include
    # both kinds of minus before either spelling of the closing angle.
    fragments = b"..= =; ..= ==; ..== =; ..=== ==; ..====; R(. . =); ..= // gap\n ==;"
    projection = b"..= =;..= ==;..== =;..=== ==;..====;R(.. =);..= ==;"
    for minus in (b"-", b"T-"):
        for angle in (b">", b">="):
            fragment = b"fn f<" + minus + b" " + angle + b";"
            fragments += fragment
            projection += fragment
    case(fragments, projection)
    case(invoke(fragments, "--width", "40", "--crlf"), projection)
    for pair in (b"->", b"==", b"!=", b"<=", b">=", b"&&", b"||", b"//"):
        case(pair[:1] + b" // gap\n" + pair[1:], pair[:1] + b" " + pair[1:])
    case(b"! ==; = ==; < ==; > ==; - >=; & &&; | ||", b"! ==;= ==;< ==;> ==;- >=;& &&;| ||")
    # Preserve the boundaries distinguishing a template from an ordinary
    # string, an opening field from a doubled brace and two colons from ::.
    case(b'f  // keep gap\n "ordinary"; x f"{1}"; 3 f""; f"{{x}}";f"{ {1} }"',
         b'f "ordinary";x f"{1}";3 f"";f"{{x}}";f"{ {1}}"')
    case(b'enum E <T> {A(T), B} E<u64> :: A(42);E: // broken\n: B', b'enum E<T>{A(T),B}E<u64>::A(42);E: :B')
    text = (b'on_exit done(x); write(f"//  { if y { write(f" }}}} { n }"); "}" } else { "x" } }{{'
            b'{ 1 + // hidden }\r\n2 } // raw  "); format(1, 2, f"{try value}");')
    projection = (b'on_exit done(x);write(f"//  {if y{write(f" }}}} {n}");"}"}else{"x"}}{{'
                  b'{1+2} // raw  ");format(1,2,f"{try value}");')
    case(text, projection)
    case(invoke(text, "--width", "40", "--crlf"), projection)
    # Several buffer flushes and a final partial chunk.
    assert case(b"  x = 1; // skip\n" * 2500, b"x=1;" * 2500) > 3 * 65536

    limit = 2**21
    case(b"y" * (limit - 1), b"y" * (limit - 1))
    for source, category in [(b"//\n" + b"x" * limit, "input"), (b"x" * limit, "output"),
                         (b"x = 1;\n" * 5000 + b"\0", "lex"), (b"(]", "groups")]:
        invoke(source, "--compact", status=2)
        failure = json.loads(invoke(source, "--compact", "--json", status=2))
        normal = json.loads(invoke(source, "--json", status=2))
        assert failure == {**normal, "schema": "oil.compact.v1"}
        assert not failure["ok"] and failure["code"] == category and "tokens" not in failure
    print("Verified compact boundaries, byte maps, streaming and rejection before output")


if __name__ == "__main__":
    verify(sys.argv[1:])
