"""Run test_label.py LABEL [EMULATOR] against the private snapshot helper."""

from test_rewrite import check


def main():
    # A bounded field, a shared prefix, comments before values and an
    # unrelated variant with the same spelling as the selected record.
    types = (b"record Pair(xx: u64[0..=9], x: u64,);\r\n"
             b"record Other(xx: u64, x: u64);\r\nenum Event { Pair(u64) }")
    nested = (b"fn make(x:u64)->Pair {\r\n"
              b"    Pair( // Pair(8,9)\r\n\t3, // x: - preserve\r\n"
              b"        wrap_add(Pair(4, 5).x, Other(6, x).x),\r\n    )\r\n}\r\n"
              b"fn mixed()->Pair { Pair(x:Pair(7,8).x, xx : 2,) }")
    loop = b"fold n in range(8) with acc=0 {wrap_add(acc,n)}"
    body = ('use make;\nfn main() -> unit needs {stdout} {\n'
            '    print("é Pair(1, 2)"); let event = Event.Pair(8);\n'
            '    print(Pair(2,(wrap_add(3,4))).x)\n}\n'.encode()
            + b"fn read()->Pair{Pair(1, " + loop + b")}")
    files = {"vendor/types.oil": types, "empty.oil": b"", "src/make.oil": nested,
             "src/main.oil": body, "last.oil": b"// Pair(1,2)"}
    expected = dict(files)
    expected["src/make.oil"] = (
        nested.replace(b"\t3,", b"\txx: 3,")
        .replace(b"wrap_add(Pair(4, 5)", b"x: wrap_add(Pair(xx: 4, x: 5)")
        .replace(b"Pair(7,8)", b"Pair(xx: 7,x: 8)"))
    expected["src/main.oil"] = (
        body.replace(b"Pair(2,(", b"Pair(xx: 2,x: (")
        .replace(b"Pair(1, " + loop, b"Pair(xx: 1, x: " + loop))
    check(files, "--name", "Pair", expected=expected)
    check(expected, "--name", "Pair", expected=expected)
    check(files, "--name", "Event", error="not_record")
    check(files, "--name", "read", error="not_record")
    check(files, "--name", "Missing", error="record_not_found")
    check(files, "--name", "bad-name", error="usage")
    check({}, "--name", "Pair", error="usage")
    check(files, "--help", error="usage")

    # Updates retain their labels and base. Positional calls in either
    # expression still need labels, even immediately after the two dots.
    updates = (b"fn adjust(p:Pair)->Pair{\n"
               b"    let copy = Pair(..p);\n"
               b"    let both = Pair(x:p.x, xx:copy.xx, ..Pair(1,2),);\n"
               b"    let next = Pair(x : Pair(3,4).x, // preserve\n"
               b"        ..if p.x==0 {Pair(5,6)} else {Pair(..both)});\n"
               b"    Pair(..fold n in range(3) with acc=next {Pair(acc.xx,n)},)\n}")
    labeled = (updates.replace(b"Pair(1,2)", b"Pair(xx: 1,x: 2)")
               .replace(b"Pair(3,4)", b"Pair(xx: 3,x: 4)")
               .replace(b"Pair(5,6)", b"Pair(xx: 5,x: 6)")
               .replace(b"Pair(acc.xx,n)", b"Pair(xx: acc.xx,x: n)"))
    migrated = {"a": types, "b": labeled}
    check({"a": types, "b": updates}, "--name", "Pair", expected=migrated)
    check(migrated, "--name", "Pair", expected=migrated)

    # The compiler accepts a call continued in another source file. Keep
    # each insertion with the value, even across an intervening empty file.
    split = {"a": types + b"\nfn f()->Pair{Pair(", "b": b"", "c": b"\t7, // x", "d": b"8)}"}
    check(split, "--name", "Pair", expected=dict(split, c=b"\txx: 7, // x", d=b"x: 8)}"))

    # Reach the indexer's nesting limit, including the enclosing function.
    head = b"record R(x:u64);fn f()->u64{"
    tail = b"1" + b").x" * 8191 + b"}"
    check({"a": head + b"R(" * 8191 + tail}, "--name", "R",
          expected={"a": head + b"R(x: " * 8191 + tail})

    # An invalid call in a later module must prevent any snapshot output.
    for args in [b"", b"1", b"1,2,3", b",2", b"1,,2", b"1,x:2", b"xx:1,2",
                 b"x:1,x:2", b"y:1,x:2", b"xx:,x:2", b"xx:1,x:", b"1:2,3",
                 b"1,..p", b"1,2,..p", b"x:1,x:2,..p", b"y:1,..p", b"xx:,..p",
                 b"..", b"..,", b"x:1,..", b"..p,x:1", b"..p,..q", b"..p,,",
                 b".p", b"...p", b"x:..p,xx:1", b"xx:1,x:2..p", b"..Pair(1)"]:
        bad = dict(files, bad=b"fn bad()->Pair{Pair(" + args + b")}")
        check(bad, "--name", "Pair", error="invalid_record_arguments")
    check(dict(files, bad=b"// \0"), "--name", "Pair", error="nul")
    check(dict(files, bad=b"fn bad()->Pair{Pair(1,2}"), "--name", "Pair",
          error="mismatched_delimiter")

    # Count the two inserted tokens per field and the synthetic LF between
    # files. Exact fits are permitted even across the output buffer boundary.
    prefix = b"record R(x:u64);fn f()->R{R(1)}//"
    full = prefix.ljust(2097152 - 1 - len(b"x: "))
    check({"a": full, "b": b""}, "--name", "R",
          expected={"a": full.replace(b"R(1)", b"R(x: 1)"), "b": b""})
    check({"a": full, "b": b" "}, "--name", "R", error="source_limit")
    check({"a": prefix.ljust(2097153)}, "--name", "R", error="source_limit")
    many = b"record R(x:u64);fn f()->unit{" + b"R(1);" * 75000 + b"}"
    check({"a": many}, "--name", "R", error="token_limit")
    print("Verified record label snapshots, nested calls, idempotence and size limits")


if __name__ == "__main__":
    main()
