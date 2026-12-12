"""Ordered inputs for the native and PE check --json commands."""
from dataclasses import dataclass
from typing import Optional

SOURCE_LIMIT = 524288


@dataclass
class Case:
    name: str
    # Discovery order, including implicit imports. Only the first 'roots'
    # files appear on the command line. None as file contents means missing.
    files: dict
    message: str = ""
    code: str = "check"
    pe_message: str = ""
    roots: Optional[int] = None
    count: int = 0
    unix_only: bool = False


def cases():
    yield Case("minimal", {"a.oil": "fn main()->unit{}"}, count=1)
    yield Case("split", {
        "a.oil": "fn main()->unit needs{stdout}{print( // no final LF",
        "empty.oil": "",
        "b.oil": 'f("λ"))}\r\nfn f(s:bytes)->u64{len(s)}',
    }, count=2)
    yield Case("strict", {
        "gap.oil": "fn f(a:u64,b:u64)->u64{if a>b{1/(a-b)}else{b-a}}fn main()->unit{}"
    }, count=2)
    main = "fn main()->unit{}"
    yield Case("exact-fit", {"pad.oil": " " * (SOURCE_LIMIT - len(main) - 1), "main.oil": main}, count=1)

    directory = "units λ 🏁/"
    root, left, right, leaf = (directory + name + ".oil" for name in ("root", "left", "right", "leaf"))
    diamond = {
        root: "use left;use right;fn main()->unit{let n=wrap_add(l(),r());}",
        left: "use leaf;private fn get()->u64{N}fn l()->u64{get()}",
        leaf: "// café\r\nconst N:u64=42;",
        right: "use leaf;private fn get()->u64{N}fn r()->u64{get()}",
    }
    yield Case("diamond", diamond, roots=1, count=5)
    yield Case("explicit-leaf", {root: diamond[root], leaf: diamond[leaf], **diamond}, roots=2, count=5)
    yield Case("nested-constant", {**diamond, leaf: "// café\r\nconst N:u64=4@/0;"},
               "possible division by zero", "range", roots=1)
    yield Case("after-shared-leaf", {**diamond, right: 'use leaf;\r\nfn r()->u64{let s="三";\t@x}'},
               "unknown binding", "name", roots=1)
    yield Case("back-to-root", {**diamond, root: "use left;use right;\nfn main()->unit{@gone()}"},
               "unknown function", "name", roots=1)
    yield Case("cycle", {root: "use left;", left: "use leaf;", leaf: "// α\r\nuse @left;"},
               "cyclic import", roots=1)
    yield Case("bad-use", {root: "use left;", left: "\n @use ;"}, "expected use name;", roots=1)
    yield Case("missing-import", {root: "use left;", "empty.oil": "", left: "use leaf;", leaf: None},
               "cannot open import", "io", "source read error", roots=2)
    yield Case("missing-input", {"a.oil": "// λ", "empty.oil": "", leaf: None},
               "cannot open input", "io", "source read error")
    yield Case("import-nul", {root: "use leaf;", leaf: "//\r\n// 🏁@\0"},
               "invalid or oversized source", pe_message="NUL in source", roots=1)

    yield Case("empty", {"a.oil": "@"}, "missing main")
    yield Case("double-main", {"a.oil": "fn main()->unit{}fn main@()->unit{}"},
               "duplicate function", pe_message="duplicate main")
    yield Case("eof", {"a.oil": "fn main()->unit{", "b.oil": "@"},
               "expected expression", pe_message="unterminated function body")
    yield Case("start", {"a.oil": "fn main()->unit{let n=1", "b.oil": "@/0;}"},
               "possible division by zero", "range")
    yield Case("unix-path", {'tab\tquote"slash\\line\n\x03.oil': "fn main()->unit{@f()}"},
               "unknown function", "name", unix_only=True)
    yield Case("last-byte", {"a.oil": " " * (SOURCE_LIMIT - 4099), "b.oil": "\n" + " " * 4096 + "@\0"},
               "invalid or oversized source", pe_message="NUL in source")

    # Force file-local, combined and column offsets to differ, even for a
    # single-token diagnostic. Count UTF-8 bytes, CR, LF and tab separately.
    prefix = {"first.oil": "// no final LF", "blank.oil": "", "also blank.oil": ""}
    head = '// héllo\r\nfn main()->unit{\r\n\tlet text="λ三🏁"; '
    for name, body, code, message in [
        ("name", "let x=@y;", "name", "unknown binding"),
        ("call", "let x=@g();", "name", "unknown function"),
        ("type", "let x:u64=true@;", "check", "binding type mismatch"),
        ("break", "@break", "check", "loop control outside loop"),
        ("binding", "let @x:u8=256;", "range", "binding outside declared range"),
        ("add", "let x=18446744073709551615@+1;", "range", "possible addition overflow"),
        ("multiply", "let x=18446744073709551615@*2;", "range", "possible multiplication overflow"),
        ("subtract", "let x=0@-1;", "range", "possible underflow"),
        ("divide", "let x=1@/0;", "range", "possible division by zero"),
        ("remainder", "let x=1@%0;", "range", "possible division by zero"),
        ("first-error", "let x=@y;let z=1/0;", "name", "unknown binding"),
    ]:
        yield Case(name, {**prefix, directory + "bad input.oil": head + body + "\n}"}, message, code)

    for name, source, message, code in [
        ("private", "private fn @main()->unit{}", "private main", "check"),
        ("recursion", "fn f()->unit{@f()}fn main()->unit{}", "recursive call cycle", "name"),
        ("constant", "const N:u64=@X;fn main()->unit{}", "unknown constant", "name"),
        ("signed", "fn f(x:i64)->i64{x@+1}fn main()->unit{}", "possible i64 overflow", "range"),
        ("return", "fn @f()->u8{256}fn main()->unit{}", "return outside declared range", "range"),
        ("argument", "fn f(x:u8)->unit{}fn main()->unit{f(@256)}", "argument outside declared range", "range"),
        ("field", "record R(x:u8);fn main()->unit{let v=R(x:@256);}", "field outside declared range", "range"),
        ("projection", "record R(x:u8);fn main()->unit{let v=R(x:0).@y;}", "unknown field", "check"),
        ("variant", "enum E{A(u64)}fn main()->unit{let x=E.@B(1);}", "unknown variant", "check"),
        ("guard", "fn f(a:u64,b:u64)->u64{if a>b{b@-a}else{0}}fn main()->unit{}", "possible underflow", "range"),
    ]:
        yield Case(name, {"a.oil": source}, message, code)

    yield from differences()


def differences():
    # Both reject. @ is the native location and ~ is the PE location.
    for name, source, message, code, pe_message in [
        ("stdout", "fn main()->unit{@print~(0)}", "missing effect", "effect", "missing stdout effect"),
        ("args", "fn main()->unit{let x=@argc~();}", "missing effect", "effect", "missing args effect"),
        ("callee", "fn f()->unit needs{stdout}{}fn main()->unit{@f(~)}",
         "missing effect", "effect", "missing effect for helper call"),
        ("shadow", "fn main()->unit{let x=0;let @x=1~;}", "shadowed binding", "name", "duplicate or shadowed local"),
        ("arity", "fn f()->unit{}fn main()->unit{@f(~0)}", "invalid arguments", "check", ")"),
        ("wrong-type", "fn f(x:u64)->unit{}fn main()->unit{@f(true~)}",
         "invalid arguments", "check", "function argument type mismatch"),
        ("duplicate", "fn f()->unit{}fn ~f@()->unit{}fn main()->unit{}", "duplicate function", "check", ""),
        ("literal", "fn main()->unit{let x=~18446744073709551616@;}", "integer overflow", "range", ""),
        ("escape", r'fn main()->unit{let x="\~q"@;}', "unsupported escape", "check", ""),
        ("open-string", 'fn main()->unit{let x=@"~', "unterminated string", "check", "invalid or unterminated string"),
        ("newline", 'fn main()->unit{let x="~\n"@;}', "invalid string byte", "check", "invalid or unterminated string"),
    ]:
        yield Case(name, {"a.oil": source}, message, code, pe_message)
    yield Case("split-string", {"a.oil": 'fn main()->unit{let x="~', "b.oil": '"@;}'},
               "invalid string byte", pe_message="invalid or unterminated string")
    yield Case("open-import", {"a.oil": "use b;fn main()->unit{}", "b.oil": "fn f()->unit@{~"},
               "unclosed {", pe_message="unterminated function body", roots=1)
    yield Case("missing-main", {"a.oil": "use b;@", "b.oil": "fn f()->unit{}~"}, "missing main", roots=1)
    yield Case("explicit-empty", {"a.oil": "use b;~", "b.oil": "@"}, "missing main")
    yield Case("body-order", {"a.oil": "fn main()->unit{@x()}", "b.oil": "fn f()->unit{~y()}"},
               "unknown function", "name")
    yield Case("entry-order", {"a.oil": "fn f()->unit{@x()}~"}, "unknown function", "name", "missing main")
