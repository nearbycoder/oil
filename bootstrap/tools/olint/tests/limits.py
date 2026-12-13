"""Reject malformed input before any lint output and exercise all bounded tables."""
import json
from pathlib import Path
import subprocess
import sys


def verify(temp, command, emulator, other):
    runners = [[command]]
    if emulator:
        runners.append([emulator, other])

    def invoke(source, status, args=()):
        seen = []
        for runner in runners:
            result = subprocess.run([*runner, *args], input=source, timeout=25, capture_output=True)
            assert result.returncode == status and not result.stderr, (status, result.returncode, result.stderr)
            seen.append(result.stdout)
        assert seen[0] == seen[-1]
        return json.loads(seen[0])

    wide = b"record Wide(a:option<bool>,b:option<u64>,c:option<bytes>,d:option<bool>);"
    assert not invoke(wide, 0)["diagnostics"]
    full = b"record Full<T>(a:[u64;8],b:[option<T>;4]);"
    payload = b"record Payload<T>(a:[u64;7],b:[option<T>;4]);"
    assert not invoke(full + b"fn pass(x:Full<bool>)->Full<bool>{x}", 0)["diagnostics"]
    assert not invoke(b"fn pass(x:result<Payload<u64>,Payload<bytes>>)->unit{}" + payload, 0)["diagnostics"]
    for src, code in [
        (b"const N:bool=1;", "expected_constant_type"),
        (b"const N:u64=(1+);", "expected_constant_expression"),
        (b"fn f()->unit{/*", "unclosed_body"),
        (b'fn f()->bytes{"\\q"}', "unsupported_escape"),
        (b"// bad\0comment", "nul"),
        (b"fn f(x:u64,x:u64)->unit{}", "duplicate_parameter"),
        (b"fn f<T,T>(x:T)->T{x}", "duplicate_type_parameter"),
        (b"record point(x:u64);", "invalid_record_name"),
        (b"record Point();", "expected_field"),
        (b"record Point(x:u64,x:bool);", "duplicate_field"),
        (b"record Item<T>(key:T,x:option<U>);", "expected_option_payload"),
        (b"record Item(x:option<u8>);", "expected_option_payload"),
        (b"record Item(x:option<i64>);", "unsupported_signed_payload"),
        (b"record Item(n:i16,x:option<i8>);", "unsupported_signed_payload"),
        (b"fn f()->i32[-2..=MAX]{0}", "expected_signed_range"),
        (b"export fn f(x:i16)->unit{}", "unsupported_signed_export"),
        (b"record Item(x:option<option<bool>>);", "expected_option_type"),
        (b"fn f()->result<option<bool>,bool>{err(true)}", "unsupported_option_payload"),
        (b"fn f()->result<u64,option<u64>>{ok(0)}", "unsupported_option_payload"),
        (b"fn f<T>(x:T)->result<option<T>,u64>{err(0)}", "unsupported_option_payload"),
        (b"fn f()->unit{let r:result<option<u8>,u64>=err(0);}", "unsupported_option_payload"),
        (b"fn f(a:[option<bytes>;0])->unit{}", "array_width"),
        (b"fn f()->unit{let a:[option<bool>;5]=[none];}", "array_width"),
        (b"fn f()->result<[option<u64>;4],u64>{err(0)}", "array_result_width"),
        (b"fn f<T>(a:[option<T>;1])->unit{}", "expected_array_type"),
        (b"fn f(a:[option<option<bytes>>;1])->unit{}", "expected_array_type"),
        (b"fn f(a:[option<slice>;1])->unit{}", "expected_array_type"),
        (b"fn f()->result<[option<bytes>;1],option<u64>>{ok([none])}", "unsupported_array_payload"),
        (wide.replace(b");", b",n:u64);"), "record_word_limit"),
        (full.replace(b");", b",n:u64);"), "record_word_limit"),
        (wide + b"fn f()->result<Wide,u64>{err(0)}", "result_payload_limit"),
        (full + b"fn f()->result<Full<bool>,u64>{err(0)}", "result_payload_limit"),
        (b"fn f()->result<u64,Full<bytes>>{ok(0)}" + full, "result_payload_limit"),
        (payload + b"fn f()->result<Payload<slice>,u64>{err(0)}", "invalid_type_argument"),
        (payload + b"fn f()->result<u64,Payload<bool,u64>>{ok(0)}", "type_argument_count"),
        (b"record Bad<T>(a:[option<T>;5]);", "array_field_width"),
        (b"record Bad(a:[u64;9]);", "array_field_width"),
        (b"record Bad(a:[option<Bad>;1]);", "recursive_record_layout"),
        (wide + b"enum Entry{Item(Wide)}", "expected_variant_type"),
        (b"fn f()->bool{x==x}enum E{}", "expected_variant"),
        (b"enum E{A(u64),A(bool)}", "duplicate_variant"),
        (b"enum E{A(result)}", "expected_variant_type"),
        (b"enum E<T>{A,B}", "unused_type_parameter"),
        (b"enum E<T>{A(T),B}fn f(e:E)->unit{}", "type_argument_count"),
        (b"enum E<T>{A(T),B}fn f()->E<u8>{E.B}", "invalid_type_argument"),
        (b"fn f()->unit{on_exit finish;}", "expected_exit_call"),
        (b"fn f()->unit{on_exit finish()}", "expected_semicolon"),
        (b'fn f()->unit{print(f"{}")}', "empty_interpolation"),
        (b'fn f()->unit{print(f"{try x}")}', "unsupported_interpolation_try"),
        (b'fn f()->unit{let t=format(0,f"x");}', "expected_format_arguments"),
        (b"enum E{A(u64[0..=2])}", "expected_close"),
        (b"enum E{A(bool)}record E(x:u64);", "duplicate_declaration"),
        (b"enum E{" + b",".join(f"V{i}(bool)".encode() for i in range(9)) + b"}", "variant_limit"),
        (b"fn f()->unit needs{native,native}{}", "duplicate_effect"),
        (b"fn f()->bool{x==x}fn f()->unit{}", "duplicate_declaration"),
        (b"private fn main()->unit{}", "private_main"),
        (b"private fn f()->unit{}private fn f()->unit{}", "duplicate_declaration"),
        (b"private fn move()->u64{1} model M{revision move;}", "expected_model_integer"),
        (b"fn f()->unit{(}", "mismatched_delimiter"),
        (b"fn f()->unit{" + b"(" * 8192, "nesting_limit"),
        (b" " * (2**21 + 1), "source_limit"),
        (b";" * (2**19 + 1), "token_limit"),
    ]:
        obj = invoke(src, 2)
        assert obj["schema"] == "oil.index.v1" and not obj["ok"]
        assert obj["error"]["code"] == code and "diagnostics" not in obj, obj
    head, tail = Path(temp) / "head.oil", Path(temp) / "tail.oil"
    head.write_bytes(b"private fn f()->unit{")
    tail.write_bytes(b"}")
    error = invoke(b"", 2, ["--context", "--strict", head, tail])
    assert error["error"]["code"] == "split_private_function" and "diagnostics" not in error
    missing = Path(temp) / "absent.oil"
    error = invoke(b"", 2, [missing])["error"]
    assert error["code"] == "open" and error["file"] == str(missing) and error["errno"] == 2

    # Exact nested limit and high token indices in the final function.
    # Referencing a previous declaration never consumes an operator frame.
    chain = b"const C0:u64=1;" + b"".join(
        f"const C{i}:u64=C{i-1}+1;".encode() for i in range(1, 2048))
    bound = b"(" * 512 + b"C2047" + b")" * 512
    src = chain + b"fn f()->u64[0..=" + bound + b"]{2049}"
    row, = invoke(src, 1)["diagnostics"]
    assert row["code"] == "constant-range" and row["byte"] == src.index(b"f()")
    assert not invoke(src.replace(b"{2049}", b"{2048}"), 0)["diagnostics"]
    nested = b"fn f()->u64{" + b"(" * 8191 + b"1" + b")" * 8191 + b"}"
    assert not invoke(nested, 0)["diagnostics"]
    # Each copy reads the completed receiver's summary. The final
    # projection retains the option type at maximum delimiter depth.
    nested = b"array_with(" * 8189 + b"[some(false)]" + b",0,none)" * 8189
    src = b"fn f()->option<u64>{" + nested + b"[0]}"
    row, = invoke(src, 1)["diagnostics"]
    assert row["code"] == "option-payload" and row["byte"] == src.index(b"f()")
    # Indirect calls use the declared return type. Only the innermost
    # application has an incompatible operand, even at full depth.
    nested = b"g(" * 8191 + b"false" + b")" * 8191
    src = b"fn f(g:fn(u64)->u64)->u64{" + nested + b"}"
    row, = invoke(src, 1)["diagnostics"]
    assert row["code"] == "callback-arguments" and row["byte"] == src.index(b"g(false")
    # Nested generic return inference also works at the delimiter limit.
    nested = b"id(" * 8190 + b"false" + b")" * 8190
    src = b"enum Tag{N(u64)}fn id<T>(x:T)->T{x}fn f()->Tag{Tag.N(" + nested + b")}"
    row, = invoke(src, 1)["diagnostics"]
    assert row["code"] == "variant-payload" and row["actual"] == "bool"
    # Each nested result has two requested type parameters. Following the
    # two sides together keeps the work linear even at the nesting limit.
    nested = b"echo(" * 8189 + b"r" + b")" * 8189
    src = (b"enum Tag{N(u64)}fn echo<T,E>(r:result<T,E>)->result<T,E>{r}"
           b"fn both<T>(r:result<T,T>)->T{match r{ok(v){v}err(e){e}}}"
           b"fn f(r:result<bool,bool>)->Tag{Tag.N(both(" + nested + b"))}")
    row, = invoke(src, 1)["diagnostics"]
    assert row["code"] == "variant-payload" and row["actual"] == "bool"
    assert not invoke(src.replace(b"bool,bool", b"bool,u64"), 0)["diagnostics"]
    # Four slots can jointly constrain one scalar. Queue each intermediate
    # call once, even when it permutes all four parameters on every step.
    nested = b"flip(" * 8189 + b"p" + b")" * 8189
    src = (b"record Row<A,B,C,D>(a:A,b:B,c:C,d:D);enum Tag{N(u64)}"
           b"fn flip<A,B,C,D>(p:Row<A,B,C,D>)->Row<D,C,B,A>{Row(p.d,p.c,p.b,p.a)}"
           b"fn first<T>(p:Row<T,T,T,T>)->T{p.a}"
           b"fn f(p:Row<bool,bool,bool,bool>)->Tag{Tag.N(first(" + nested + b"))}")
    row, = invoke(src, 1)["diagnostics"]
    assert row["code"] == "variant-payload" and row["actual"] == "bool"
    assert not invoke(src.replace(b"bool,bool,bool,bool", b"bool,bool,u64,bool"), 0)["diagnostics"]
    # Each enclosing field takes its payload from the projection just
    # completed. Do not recursively restart inference on the inner call.
    nested = b"Box(" * 8190 + b"some(false)" + b").v" * 8190
    src = (b"record Box<T>(v:option<T>);enum Tag{N(u64)}fn f()->Tag{match " + nested +
           b"{some(x){Tag.N(x)}none{Tag.N(0)}}}")
    row, = invoke(src, 1)["diagnostics"]
    assert row["code"] == "variant-payload" and row["actual"] == "bool"
    # The innermost constructor reaches the delimiter limit. Result
    # summaries propagate out through every arm without recursive calls.
    chain = b"if true{ok(0)}else{" * 8190 + b"err(1)" + b"}" * 8190
    deep = b"fn f()->unit{let dropped=" + chain + b";}"
    row, = invoke(deep, 1)["diagnostics"]
    assert row["code"] == "unused-result" and row["byte"] == deep.index(b"dropped")
    row, = invoke(deep, 1, ["--must-use"])["diagnostics"]
    assert row["code"] == "discarded-result" and row["byte"] == deep.index(b"dropped")
    options = deep.replace(b"ok(0)", b"some(0)").replace(b"err(1)", b"some(1)")
    row, = invoke(options, 1, ["--must-use"])["diagnostics"]
    assert row["code"] == "discarded-option" and row["byte"] == options.index(b"dropped")
    late = b"fn f()->unit{" + b";" * 520000 + b"if x==x{}}"
    hit = invoke(late, 1)["diagnostics"]
    assert len(hit) == 1 and hit[0]["byte"] == late.index(b"==")
    late = b"fn f()->unit{" + b";" * 520000 + b"let q=1;let q=2;}"
    hit = invoke(late, 1, ["--context"])["diagnostics"]
    assert len(hit) == 1 and hit[0]["related"]["byte"] == late.index(b"q")
    assert hit[0]["column"] == late.rindex(b"q") + 1
    late = b"enum E{A(u64),B(bool)}fn f(x:E)->unit{" + b";" * 520000 + b"match x{E.A(a){}E.A(b){}}}"
    hit, = invoke(late, 1, ["--context"])["diagnostics"]
    assert hit["code"] == "duplicate-arm" and hit["related"]["byte"] == late.index(b"A(a)")
    assert hit["column"] == late.rindex(b"A(b)") + 1
    # Generic enum instance tokens need all 19 bits after crossing a
    # typed result. A nullary arm must leave the other arm's payload live.
    late = (b"fn pad()->unit{" + b";" * 520000 + b"}enum E<T>{A(T),B}enum Flag{Yes(bool)}"
            b"fn f(r:result<E<bytes>,u64>)->result<Flag,u64>{let e=try r;"
            b"ok(match e{E.B{Flag.Yes(true)} E.A(a){Flag.Yes(a)}})}")
    hit, = invoke(late, 1, ["--context"])["diagnostics"]
    assert hit["code"] == "variant-payload" and hit["actual"] == "bytes"
    assert hit["related"]["byte"] == late.index(b"Yes(")
    source = b"fn f()->bool{x==x}"
    exact = b"\n" * (2**21 - len(source)) + source
    row = invoke(exact, 1)["diagnostics"][0]
    assert row["line"] == 2**21 - len(source) + 1 and row["column"] == source.index(b"==") + 1

    # The call walk uses declaration records, independent of delimiter
    # depth. The last reference closes a cycle through every function.
    calls = b"".join(f"fn f{i}()->unit{{f{i+1}()}}".encode() for i in range(16383))
    assert not invoke(calls + b"fn f16383()->unit{}", 0)["diagnostics"]
    cycle = calls + b"fn f16383()->unit{f0()}"
    row, = invoke(cycle, 1, ["--context"])["diagnostics"]
    assert row["code"] == "recursive-call" and row["byte"] == cycle.rindex(b"f0")
    assert row["owner"]["byte"] == cycle.rindex(b"f16383")
    assert row["related"]["byte"] == cycle.index(b"f0")

    # Stress buffered reports with many individual suggestions.
    many = b"fn f(x:u64)->bool{" + b"&&".join([b"x!=x"] * 2048) + b"}"
    rows = invoke(many, 1)["diagnostics"]
    assert len(rows) == 2048
    for i, item in enumerate(rows):
        assert item["fix"]["replacement"] == "false"
        assert item["byte"] == many.index(b"!=") + i * 6
    print("Verified olint input limits, high token indices, malformed sources and large JSON reports")


if __name__ == "__main__":
    verify(*sys.argv[1:])
