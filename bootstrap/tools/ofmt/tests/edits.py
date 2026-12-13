"""Independently derive and apply whitespace edits to the original bytes."""
import json
import subprocess
import sys

from oil_tokens import code, lex, tokens


def native_code(data):
    # The formatter's ..= token can hide a change from '= =' to '=='.
    return [m[0] for m in code(data)]


def gaps(data):
    cursor = 0
    for token in lex(data):
        yield cursor, token.start(), data[cursor:token.start()]
        raw = token.group()
        if token.lastgroup == "comment":
            raw = raw.rstrip(b"\r")
        cursor = token.start() + len(raw)
    yield cursor, len(data), data[cursor:]


def verify(command):
    def report(source, status, *args):
        run = subprocess.run([*command, *args], input=source, capture_output=True, timeout=20)
        assert run.returncode == status and run.stderr == b"", (run.returncode, run.stderr)
        assert run.stdout.count(b"\n") == 1 and run.stdout.isascii()
        return json.loads(run.stdout)

    def case(source, *options):
        formatted = subprocess.check_output([*command, *options], input=source, timeout=20)
        assert tokens(source) == tokens(formatted)
        assert native_code(source) == native_code(formatted)
        expected = [
            {"start": start, "end": end, "text": new.decode("ascii")}
            for (start, end, old), (_, _, new) in zip(gaps(source), gaps(formatted))
            if old != new
        ]
        status = int(formatted != source)
        full = report(source, status, "--edits", *options)
        assert full == report(source, status, "--json", *options, "--check", "--edits")
        actual = full.pop("edits")
        assert full == report(source, status, "--json", *options)
        assert actual == expected and full["changed"] == bool(actual)

        result = bytearray()
        cursor = 0
        for edit in actual:
            start, end = edit["start"], edit["end"]
            assert cursor <= start <= end <= len(source)
            assert not source[start:end].strip(b" \r\t\n")
            result.extend(source[cursor:start])
            result.extend(edit["text"].encode("ascii"))
            cursor = end
        result.extend(source[cursor:])
        assert result == formatted
        assert report(result, 0, *options, "--edits")["edits"] == []

    for source in (b"", b"\n\t ", b"x\n", b"x", b" +\t = ", b"x/ // //\n3;",
                   b'// \xff   \r\r\n  f("\xfe\\n", // \xfc \t\nb)\t', "// π\nx=y".encode()):
        case(source)
        case(source, "--crlf")
    case(b"fn f(a:bytes,b:u64)->unit needs{stdout,native}{print(a);print(b)}", "--width", "40")
    case(b"fn first < T,// kept\nU, > (a:T,b:U)->T{a}fn test()->bool{first(1,true)<2}",
         "--width", "40", "--crlf")
    case(b"fn test()->bool{let private=private(1);private<2}private// local\n"
         b"fn private < T, > (private:T)->T{private}", "--width", "40", "--crlf")
    case(b"fn partial< =T>")  # The gap prevents < and = from merging.
    case(b"fn f(borrow x:slice)->result<Header,Problem>{let x:result<bool,bytes>=ok(true);"
         b"let y:result<bool,bytes> =err(\"bad\");}", "--width", "40", "--crlf")
    case(b"let p:option<bytes>=none;match p{none{0}some(s){// value\nlen(s)}}", "--width", "40", "--crlf")
    case(('write("🌱");let t:result<option<bytes>,u64>=ok(some("π"));'
          'let r:result<option<// item\r\nbool>,u64> // bind\n =ok(some(i>=2));'
          'let q:result<option<u64>,u64>==lookup(0);').encode(), "--width", "40", "--crlf")
    case(b"record Row<T>(note:option<// field\nbytes>,item:T,offset:i64[- 10 ..= - 1]);"
         b'Row(note:some(".. // keep"),offset:- 2,. // keep\n. Row(note:none,..old)).note',
         "--width", "40", "--crlf")
    case(b"let sign=- >;")  # A space prevents an arrow in partial input.
    case(b"..= =; ..= ==; ..====")
    case(b"fn f< - >; let x:T<A - >=x; u64[" + b"0" * 36 + b"..==1]",
         "--width", "40", "--crlf")
    case(b"match e{E.A(v)if v>0{v}_// fallback\n{borrow _=s;apply(f,slice_len(_))}}",
         "--width", "40", "--crlf")
    case(b"fn call(f:fn(u64,// right\nu64)->u64,n:u8 [1 ..=127])->u64{f(n,n)}", "--width", "40", "--crlf")
    case(b"use math ;fn f(x:u64 [ 0 ..= 255 ])->result{let n=try run(plan,x,enabled);ok(n)}",
         "--width", "40", "--crlf")
    case(b"const WORD:u64=4;const HEADER:u64[WORD ..= (WORD+2)*3]=// bytes\n"
         b"WORD+ // next\n(3*WORD);enum Size{N(u64)}const LAST:u64=HEADER-1;",
         "--width", "40", "--crlf")
    case(b"fn flip(a:[u64 // type \xff  \r\n;WIDTH])->[u64;// size\nWIDTH]{"
         b"[a[WIDTH-// last\n1],a[0],]}fn f()->u64{[flip([1,2]) [0], // row\n"
         b"[3,4] // keep ] ;\r\n[1],] [0]}", "--width", "40", "--crlf")
    case(b"let r:result<[u64;// count\r\nN],u64>=// write\n"
         b"match array_set(a,i,wrap_add(a[0],1)){ok(b){ok(b)}err(i){err(i)}};"
         b"let b=try(r);ok(b)", "--width", "40", "--crlf")
    case(b"use math;record Point(x:u64,y:u64 [0 ..= 10],on:bool);record Flag(on:bool);"
         b"fn keep(p:Point)->Flag{let q:Point=Point(p .x,p.y,p.on);Flag(q .// enabled\non)}",
         "--width", "40", "--crlf")
    case(b"Point(y:mark(1),x:Point(x:mark(2),y:mark(3),on:false,).y,on:// check\nresult<limit,)",
         "--width", "40", "--crlf")
    case(b"Point(y:Point(. .p).y, // base\n. // keep\n. (q),).x", "--width", "40", "--crlf")
    case(b"record Packet(u8:u8 [1 ..=127],count:u16,length:u32);Packet(u8:p .u8,. .p).count",
         "--width", "40", "--crlf")
    case(b"record Pair < T >(x:T,y:T);let p:Pair<u64>=Pair(1,2);"
         b"match e{E.V(n)if n<p.y{Pair(x:n,. .p)}E// fallback\n.V(n){p}}",
         "--width", "40", "--crlf")
    case(b"P(.. = x)")
    case(('enum Line < T > {Data(T),End}on_exit done(n);let t=Line < u64 > ::Data(n);'
          'print(f"  🌻 {if y{write(f"{{ {n} }}"); "h"}else{"}"}}  // {1 + // α\r\n 2}   ");'
          'format(1, 8, f" {try (x)}  {{  }}  ");f""').encode(), "--width", "40", "--crlf")
    case(b"x" * (2**21 - 1))  # Seven-digit offset, exact-fit formatted result.
    case(b"f(a,b); " * 4000, "--crlf")  # Several 64 KiB output buffers.
    for bad in (b"(}", b"//\0", b'"\n"', b"{" * 800 + b"}" * 800):
        failure = report(bad, 2, "--edits")
        assert failure == report(bad, 2, "--json") and "edits" not in failure
    print("Verified JSON edits against independent token gaps and reconstructed formatter output")


if __name__ == "__main__":
    verify(sys.argv[1:])
