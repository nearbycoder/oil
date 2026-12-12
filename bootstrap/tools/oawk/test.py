"""Freestanding oawk behavior checked against the installed GNU awk."""
import os
import random
import select
import subprocess
import sys
import tempfile
from pathlib import Path


def run(command, data):
    return subprocess.run(command, input=data, capture_output=True, timeout=25,
                          env={**os.environ, "LC_ALL": "C"})


def reference(args, data, expression):
    expected = run(["gawk", *expression], data)
    actual = run([*sys.argv[1:], *args], data)
    assert expected.returncode == 0 and not expected.stderr, (expression, expected.stderr)
    assert actual.returncode == 0 and not actual.stderr, (args, actual.stderr)
    assert actual.stdout == expected.stdout, (
        args, expression, data[:100], actual.stdout[:200], expected.stdout[:200]
    )


def reject(args, text, data=b"", prefix=b""):
    result = run([*sys.argv[1:], *args], data)
    assert result.returncode == 2 and result.stdout == prefix, (args, result.returncode)
    assert text in result.stderr, (args, result.stderr)


def option_cases():
    for flags in [
        ["--field-separator=,", "--assign=OFS=|"],
        ["--field-separator", ",", "--assign", "ORS=;"],
        ["-b", "-F,", "--assign=ORS=:", "--assign=OFS="],
        ["--characters-as-bytes", "-F.", "--field-separator=", "--"],
        ["--assign=FS=,", "--field-separator=:", "-vOFS=|"],
    ]:
        args = [*flags, "{print NF, $1, $2, $NF}"]
        yield args, b"a,b:c\n\xc3\xa9,2\none:two,", args
    for flag in ["--version", "-V"]:
        version = run([*sys.argv[1:], flag], b"")
        assert version.returncode == 0 and version.stdout.startswith(b"oawk ")
    reject(["--field-separator"], b"missing option value")
    reject(["--field-separatorXXX", ","], b"unknown option")
    reject(["--assign="], b"assignment")
    reject(["--characters-as-bytes=1"], b"unknown option")


def source_cases():
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "input script.awk"
        path.write_bytes(b"{print NR, $2}\n")
        values = Path(folder) / "data"
        values.write_bytes(b"x,5\ny,6")
        program = "{print NR, $2}"
        for flags in [
            ["-e", program], ["-e" + program], ["--source=" + program],
            ["--source", program], ["--file", str(path)], ["--file=" + str(path)],
            ["-f" + str(path)], ["-f", str(path)],
        ]:
            for files in ([], ["--", "-", str(values)]):
                args = ["-F,", *flags, *files]
                yield args, b"x,1\ny,2", args
        path.write_bytes(b"{s+=$2}")
        args = ["-f", str(path), "-e", "END {print s}", "-F,"]
        yield args, b"x,11\ny,9", args
        args = ["-f", str(path)]
        path.write_bytes(b"{print}\n".ljust(4096))
        yield args, b"preserve stdin", args
        reject([*args, "-e", "{print}"], b"program exceeds")
        path.write_bytes(b" " * 4097)
        reject(args, b"program exceeds")
        path.write_bytes(b"{print}\x00")
        reject(args, b"NUL in program")
        path.write_bytes(b"{print NR, $1}")
        for flag in (["-E", str(path)], ["--exec=" + str(path)]):
            args = [*flag, str(values)]
            yield args, b"", args
        for option in (["-f", "-"], ["--file=-"], ["-f-"]):
            args = [*option, str(values)]
            yield args, b"{print FILENAME, NR, $1}", args
            yield args, b"{print}".ljust(4096), args
        reject(["-f-"], b"program exceeds", b" "*4097)
        reject(["-f-"], b"NUL in program", b"{print}" + bytes(1))
        path.unlink()
        reject(["-f", str(path)], b"cannot load program, errno 2")


def separator_cases():
    for ofs, ors in [
        (" -> ", r"\r\n"), (r"\x41\x42", r"\000!"), (r"\a\b\t\n\v\f\r", r"\\"),
        (r"\001\10\011", r"\x0d\x0A"), (" · ", " ◇ "), ("x"*256, r"\n"),
        (r"\x3A\0\x20", r"\\n"), ("", ""),
    ]:
        flags = ["-F\\054", "-v", "OFS=" + ofs, "-v", "ORS=" + ors]
        data = b"a,1,2\nabc,3,4\n" * 130
        args = [*flags, "{print NR, $2, $3, $0}"]
        yield args, data, args
        yield [*flags, "sum", "2", "3"], data, [
            *flags, "{a+=$2; b+=$3}END{print a,b}"
        ]
        args = [*flags, "{s+=$1}END{print s}"]
        yield args, b"", args
    args = ["-vRS=\\x00", "-F\\x2c", "{print NF,$2}"]
    yield args, b"a,x\0b,c\0", args
    reject(["-vOFS=" + "y"*257, "print"], b"exceeds 256")
    reject(["-vOFS=\\x", "print"], b"empty hex escape")
    reject(["-vORS=\\q", "print"], b"unknown escape")


def paragraph_cases():
    args = ['BEGIN {RS=""; RT="start"} END {print NR,NF,length(RT),"[" $0 "]"}']
    for data in (b"", b"\n", b"\n\n\n", b"foo\n\n", b"\n\nx\n\n\ny"):
        yield args, data, args
    args = ['BEGIN {RS=""} NR==1 {exit} END {print NR,NF,$0}']
    yield args, b"first\n\ndifferent", args
    args = ['BEGIN {RS=""} {print NR,$0,length(RT); if(NR==1)RS=";"; if(NR==2)RS=""}']
    yield args, b"one\n\n;two\n\nthree", args
    for fs in (" ", ":", "", r"\t"):
        for data in (b"", b"\n" * 4097, b"\n\nabc\n\ndef\nghi\n",
                     b"a::b\n:c\n\nd\ne\n\n\n\nz:", b"1\t2\n3\t4\n\n5\t6\n\n",
                     b"x" * 4095 + b"\n\ny" + b"\n" * 4097 + b"z\n",
                     b"x" * 4096 + b"\n" + b"y" * 4095 + b"\n\nz"):
            args = ["-vRS=", "-F", fs, "{print NR,NF,$1,$2,$3,$NF,$0}"]
            yield args, data, args
    args = ["-vRS=", "-F:", "{s+=$2}END{print s}"]
    yield args, b"a:11\nb:21\n\nc:12\n\n\nlast:13", args
    yield ["-vRS=", "print"], b"x" * 1048576 + b"\n\n", ["-vRS=", "{print}"]
    reject(["-vRS=", "print"], b"exceeds 1 MiB", b"x" * 1048576 + b"\na")
    reject(["-vRS=", "print"], b"RT exceeds", b"a" + b"\n"*393217)


def csv_cases():
    import csv
    import io

    samples = [
        b"", b"\n\n", b'a,b,\r\n"x,y","a""b","q\nz"\r\n\n"",""\n',
        b'x,"",blue\r\n"x\r\ny",23,"red,blue"', b'"foo""",42\n',
        b'a,"one\rpart",b\n,,""\nraw,\x00a,123\n',
        b'"unclosed\n', b',"1,2","name"\r\n,,\n',
        b'"q"stuff,"xx"x\n', b' , , "",hello\n',
        b'x'*4095 + b'\r\n"y","123"\n',
        b'x'*4094 + b',"\nq""z"\r\n\n',
        b'x'*4093 + b',"""\n"\n"last",2',
    ]
    rng = random.Random(918)
    for term in ("\r\n", "\n"):
        stream = io.StringIO()
        writer = csv.writer(stream, lineterminator=term)
        for _ in range(80):
            writer.writerow(["".join(rng.choices('abc,,"\n 01', k=rng.randrange(28)))
                             for _ in range(rng.randrange(7))])
        samples.append(stream.getvalue().encode())
    for i, data in enumerate(samples):
        args = [["-k", "--csv", "-bk", "-kb"][i % 4], "{print NR,NF,$1,$2,$3,$NF,$0}"]
        yield args, data, args
    for script in ["{s+=$2}END{print s}", "{print $0}"]:
        args = ["-k", script]
        yield args, b'"east,1","12"\r\n"west",3\r\n"q\nz","-2.5"', args
    yield ["--csv", "print", "NF"], b"," * 1048576, ["-k", "{print NF}"]
    for data in [b"\r", b"\n\r", b"one\n\r", b"one\r", b"foo\n\r\r", b"foo\r\n", b"\r\r"]:
        args = ["-k", '{print NR,NF,length(RT),$0} END{print NR,length(RT)}']
        yield args, data, args
    # GNU awk warns that CSV overrides FS and RS. Both commands must
    # still accept the invocation and return the same output.
    for opts in [["-vRS=[[", "-k"], ["--csv", "-F[["], ["-F[[", "--csv"]]:
        args = [*opts, "{print $1, $2}"]
        actual = run([*sys.argv[1:], *args], b"a,b\n")
        expected = run(["gawk", *args], b"a,b\n")
        assert actual.returncode == expected.returncode == 0
        assert actual.stdout == expected.stdout
    reject(["-vRS=[[", "-vRS=:", "print"], b"invalid RS regex at argument 1")
    reject(["--csv", "print"], b"exceeds 1 MiB", b'"'+b"x"*1048576)


def metadata_cases():
    for options, data in [
        ([], b"a\nb\n\nc"), (["-k"], b'"a\nb",123\r\nx,y\r\nz'),
        (["-vRS="], b"\nfoo\n\n\nz\n"), (["-vRS=\\0"], b"a\x00b\nc"),
    ]:
        args = [*options, "{print FILENAME,ARGIND,NR,FNR,$0,RT}"]
        yield args, data, args
        yield [*options, "print", "FILENAME", "ARGIND", "NR", "FNR", "0", "RT"], data, args
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "space file"
        path.write_bytes(b"abc\nlast")
        for script in ("{print FILENAME,ARGIND,NR,FNR,$1,RT}", "{n+=ARGIND}END{print n}"):
            args = [script, str(path), "-", str(path)]
            yield args, b"d\ne", args


def regex_field_cases():
    for pattern in [r"[,;:]+", r"[^a-zA-Z_]+", r"[[:space:]]+", r"(,|;|:)+", r"(1|2|3)+", "xx", "..", "^x+", "a*",
                    r"a|ab+", r"(a+):", r" +", r"(,|;)(,|;)?", r"(-|_|/)+"]:
        args = ["-F", pattern, "{print NF,$0,$1,$2,$3,$4,$NF}"]
        data = b"aa;:abbb,x:xy\n\nxx12dog3cat,0\nxax?__b\n ,,,\n__-///foo_bar---\n"
        yield args, data, args
    args = ["-F", "(,|;|:)+", "{s+=$2}END{print s}"]
    yield args, b"q,,,12\nabc;:;5\nz:8", args
    args = ["-F", ":+", "-vRS=", "{print NR,NF,$1,$2,$3}"]
    yield args, b"a::b\nc:d\n\nx::y\nz", args


def assignment_cases():
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "key=value"
        path.write_bytes(b"a:b,c\nx:3,7")
        for order in [
            ["FS=,", str(path), "FS=:", "OFS=|", str(path)],
            ["FS=:", "-", "FS=,", str(path), "ORS=!"],
            ["FS=,", "OFS=/"], ["OFS=", "ORS=:", "FS=:"],
        ]:
            for script in ("{print ARGIND,FILENAME,NR,$1,$2}", "{s+=$2}END{print s}"):
                args = [script, *order]
                yield args, b"z:9,1\nw:10,2", args


def regex_record_cases():
    for pattern, data in [
        ("[0-9]+", b"123ab4cd56z010"),
        ("ab|abc+", b"oneabtwoabcccthreeab"),
        (r"\n--+\n", b"one\n--\ntwo\nthree\n-----\nfour"),
        (r"\r?\n", b"one\r\n\ntwo\nthree\r\nfour\r"),
        ("a*", b"no hits"),
        ("a|ab+z", b"aby=aoabbbz"),
        ("(foo)+", b"fooalphafoofoobetafoo"),
        ("^BEGIN", b"BEGINgoodBEGINbad"),
        ("xx$", b"firstxxlastxx"),
        ("[[:space:]]+", b"   one\ttwo\t  \nthree\n"),
        ("(ab)+", b""),
    ]:
        args = ["-v", "RS=" + pattern, "{print FNR,NF,$0,RT}"]
        yield args, data, args
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "rows"
        for pad in [4093, 4094, 4095, 4096, 8190, 12287]:
            for pattern, sep in [("ab|abc+", b"abcc"), ("a|ab+z", b"abbbz"), ("END", b"END")]:
                path.write_bytes(b"*" * pad + sep + b"abc,2" + sep + b"x" * 9000 + sep)
                args = ["-v", "RS=" + pattern, "{print NR,$0,RT}", str(path)]
                yield args, b"", args
        path.write_bytes((b"abc--def---gh" * 4000) + b"---")
        args = ["-vRS=--+", "{print NF,$0,RT}", str(path)]
        yield args, b"", args
    args = ["-F,", "-vRS=;+", "{s+=$2}END{print s}"]
    yield args, b"a,12;;b,3;z,-4", args
    reject(["-vRS=(*", "print"], b"invalid RS regex")
    # GNU awk 5.4.1 can duplicate separators after zero-width matches.
    # Our scanner must always preserve unrelated bytes and advance once.
    nullable = run([*sys.argv[1:], "-vRS=a*", "print"], b"bcaaaada")
    assert (nullable.returncode, nullable.stdout) == (0, b"bc\nd\n")


def interpreter_cases():
    # GNU awk 5.4.1 aborts on unary plus in a case label. Check the
    # positive literal directly, without invoking that oracle path.
    signed = run([*sys.argv[1:], '{switch($1){case +2:print "hit";break;default:print "miss"}}'],
                 b"2\n-2\n02\n")
    assert (signed.returncode, signed.stdout, signed.stderr) == (0, b"hit\nmiss\nhit\n", b"")
    for script in [
        'BEGIN { print 2^3^2, (2^3)^2, -3^2, (-3)^2, 2^-3 }',
        '{print $1+2}', '{print $1,$1 $2, "[" $3 "]"}',
        'NR > 1 { s += $1 } END { print s+0, NR }',
        'BEGIN { OFS=":" } { total[$2] += $1 } END { print total["a"], total["b"] }',
        'BEGIN {print "begin"} {print NR, $0} END { print "end", NR, $1 }',
        'NR == 2 { next } $1 > 2 { print NR, $0 }',
        '{ $2 = $1+1; print NF, $0, $2 }',
        '{ for(i=1; i<=NF; i++) print NR,i,$i }',
        'BEGIN { OFS="::" } { $(NF+1)=NR; print $0 }',
        'BEGIN {RS=""; FS=":"} { print NR,NF,$1,$2,RT }',
    ]:
        yield [script], b"1 a\n2 b\n\n3 a\n4 a", [script]
    with tempfile.TemporaryDirectory() as folder:
        files = []
        for i, data in enumerate([b"x\ny\n", b"", b"abc\nxyz\n"]):
            path = Path(folder) / str(i)
            path.write_bytes(data)
            files.append(str(path))
        for script in [
            'BEGINFILE { print "start", ARGIND, FNR } { print FNR,$0 } ENDFILE { print "end", FNR }',
            'FNR==2 {nextfile} {print FILENAME,$0} ENDFILE { print FNR,NR } END{print NR}',
            'BEGIN { print ARGC,ARGV[1],ARGV[2] } { print ARGIND,FILENAME,$1 }',
        ]:
            args = [script, *files]
            yield args, b"", args
        args = ['BEGINFILE {if (ERRNO) {print "skip", FILENAME; nextfile}} {print $1}', str(path)+"missing", *files]
        yield args, b"", args
    for script, code in [
        ('BEGIN {print "start"; exit 3} {print "row"} END{print "end";exit 9}', 9),
        ('NR == 2 {exit 7} END {print NR, $0}', 7),
    ]:
        actual = run([*sys.argv[1:], script], b"one\ntwo\nthree\n")
        expected = run(["gawk", script], b"one\ntwo\nthree\n")
        assert actual.returncode == expected.returncode == code and actual.stdout == expected.stdout


def variable_cases():
    for args in [
        ["-v", "n=03", "-vtag=unit price", 'BEGIN {print n,tag} {print tag,$1*n}'],
        ["--assign=tag=part=one", "--assign", "ORS=;", "BEGIN { print tag } {print tag,$1}"],
        ["-vtag=alpha\\tbeta", 'BEGIN {print "["tag"]"}'],
        ["-vempty=", 'BEGIN {print "[" empty "]"}'],
        ["-vtag=a\\0b", 'BEGIN {print tag}'],
        ["-v", "seed=5", "BEGIN {print seed; z=seed} {z+=seed*$1} END{print seed,z}", "seed=2"],
        ["{s+=$1}END{print s}", "s=17"],
        ["-vs=17", "{s+=$1}END{print s}"],
        ["BEGIN {ARGV[1]=\"\"} {print ARGIND,$0}", "unused"],
        ["BEGIN {ARGV[2]=\"\"} {print ARGIND,$0}", "x=3", "unused"],
    ]:
        yield args, b"3 a\n-1 b", args
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "records"
        path.write_bytes(b"5\n8")
        args = ['BEGIN {ARGV[2]="rate=3"} {print ARGIND,rate*$1}', "rate=2", "unused", str(path)]
        yield args, b"", args
        args = ["-vtag=initial", 'BEGIN{print tag} {print tag,$1} END{print tag,NR}',
                "tag=first", str(path), "tag=second", str(path), "tag=end"]
        yield args, b"", args
    reject(["-v", "=1", "BEGIN{print 1}"], b"assignment")
    reject(["-v", "7x=1", "BEGIN{print 1}"], b"assignment")


def regex_edit_cases():
    for script in [
        'BEGIN { RS="-+" } { $1="longer"; print NR,$0,RT }',
        'BEGIN { RS="-+" } { $0="some text"; $3="even longer"; print NR,$0,RT }',
        'BEGIN { RS="-+" } { $0="x"; NF=18; print NR,$0,RT }',
        'BEGIN { RS="-+" } END { print NR,NF,$1,length($0) }',
    ]:
        for data in (b"a--b---c--d", b"q"*4096+b"--tail--", b"z"*8193+b"--"):
            yield [script], data, [script]


def changing_rs_cases():
    for first, second, third, data in [
        ("-+", "|", ":+", b"one--two|three:::four"),
        ("|", "-+", "", b"one|two---three\nfour\n\nfive\n"),
        ("", "-+", "!", b"one\n\ntwo---three!four!five"),
        ("-+", "", ":+", b"one---two\n\nthree::four"),
        ("-+", "", ":+", b"one---\n\n\ntwo\n\n\nthree::four"),
        ("", "|", ":+", b"one\n\ntwo|three:::four"),
    ]:
        script = (f'BEGIN{{RS="{first}"}} {{print NR,length($0),RT; '
                  f'if(NR==1) RS="{second}"; if(NR==2) RS="{third}"}}')
        for n in (0, 4093, 4095, 8190):
            yield [script], b"x"*n + data, [script]


def file_hook_cases():
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "notes"
        path.write_bytes(b"first\nsecond\n")
        for order in [["-", "-"], ["-", str(path), "-"], [str(path), "-", str(path)],
                      [str(path) + ".missing", str(path), "-"]]:
            for guard in ["ARGIND==1", "FILENAME==\"-\"", "0"]:
                script = ('BEGINFILE{print "open",ARGIND,FILENAME,FNR; if(ERRNO || ' +
                          guard + ') nextfile} {print NR,$0} ENDFILE{print "close", ARGIND,FNR} END{print NR}')
                args = [script, *order]
                yield args, b"one\ntwo\n", args
    args = ["BEGINFILE{if(ARGIND==1)nextfile} {print $0}", "-", "-"]
    yield args, b"skipped\n"*4096, args


def projection_cases():
    samples = [
        ([], b""),
        ([], b"\n\n"),
        ([], b"\t  a   b c\t\t\n \t \n \t d \n\te\t\t\tfff"),
        ([], b"a\r\nb\vc\fd\r \t z\x00y"),
        (["-F,"], b"a,,b\n,\n\nend,"),
        (["-F", "|"], b"|one|two|\n||\nlast|"),
        (["-F\\t"], b"a\t\tb\t\n\t\tend"),
        (["-v", "FS=:"], b"left:right\nbackwards::"),
        (["-vFS= ", "-v", "OFS=|"], b"hello   world\na b c d"),
        (["-vRS=|", "-vORS=;"], b"a b||c\n d|e f"),
        (["-F", "", "-vOFS=", "-vORS="], b"\x00y\xf0\x9f\x90\x88\nfoo"),
        (["-F\\0", "-vORS=\\0"], b"a\x00b\n\x00\x00end"),
        (["-vRS=\\0", "-F,"], b"a,1\x00b,\x00c\x00"),
        (["-F.", "--"], b"abc.123.4\nno dot"),
    ]
    for opts, data in samples:
        yield [*opts, "print"], data, [*opts, "{print}"]
        yield [*opts, "print", "NR", "NF", "$NF", "2", "$1", "0", "2"], data, [
            *opts, "{print NR, NF, $NF, $2, $1, $0, $2}"
        ]
    for n in [1, 4095, 4096, 4097, 8191, 8192, 8193, 1048576]:
        data = b"Z" * n + b"\ntrailer"
        yield ["print", "1"], data, ["{print $1}"]
    # Exercise both direct writes and combined output larger than a page.
    # 64 x 63 bytes plus OFS and ORS is exactly 4096 bytes.
    for n in [0, 1, 62, 63, 64, 127, 128, 255, 256, 257, 4095, 4096, 4097]:
        fields = ["1"] * 64
        data = (b"x" * n + b",extra\n") * 2 + b"final"
        yield ["-F,", "print", *fields], data, ["-F,", "{print " + ",".join(["$1"] * 64) + "}"]
    yield ["print", "NR", "FNR", "NF", "1"], b"x\n" * 10001, ["{print NR,FNR,NF,$1}"]
    yield ["-F,", "print", "NF", "$NF"], b"," * 1048576, ["-F,", "{print NF,$NF}"]
    yield ["-F,", "print", "NF", "1048577"], b"," * 1048575 + b"Q", ["-F,", "{print NF,$1048577}"]
    for delimiter in [b"\n", b"|", b"\0"]:
        value = delimiter.decode() if delimiter != b"\0" else r"\0"
        flags = ["-v", "RS=" + value, "-v", "ORS=" + value]
        for n in [0, 1, 4094, 4095, 4096, 4097, 8193, 1048576]:
            data = delimiter.join([b"first", b"p" * n, b"", b"other", b"last"])
            yield [*flags, "print"], data, [*flags, "{print}"]
    rng = random.Random(42)
    for delim in [b" ", b"\t", b",", b"|", b"*", b":", b"-", b"."]:
        for _ in range(3):
            options = ["-F", delim.decode(), "-v", "OFS=:"]
            data = b"\n".join(
                bytes(rng.choices(b"ABCDE\t  \0\r" + 5 * delim, k=rng.randrange(96)))
                for _ in range(64)
            )
            fields = [str(rng.randrange(20)) for _ in range(12)]
            script = "{ print " + ",".join("$" + f for f in fields) + " }"
            yield [*options, "print", *fields], data, [*options, script]


def packed_projections():
    for fs, rs in [(b" ", b"\n"), (b" ", b"\0"), (b" ", b"|"),
                   (b",", b"\n"), (b"\0", b"|"), (b"\t", b"\n")]:
        def delimiter(value):
            return value.decode() if value != b"\0" else r"\0"

        opts = ["-F", delimiter(fs), "-vRS=" + delimiter(rs), "-vOFS=:", r"-vORS=\0"]
        args = [*opts, "{print $3,$2,$1,$3,$31,$32,$33,$64,$65,$66,$130}"]
        rows = [b"", fs, b"x\ty\nz", b"ab\r\v\f\xff", b"text" + fs]
        for n in range(132):
            rows.extend([
                b"x" * n + fs + b"foo" + fs + b"bar",
                b"a" + fs * n + b"b" + fs + b"c",
                fs.join(str(i).encode() for i in range(n)),
            ])
        yield args, rs.join(rows), args
    # Repeated selectors expand output past the 4 MiB buffer in one
    # record. Flush at an exact boundary, then partway through the row.
    args = ["-F,", "{print $1,$1,$1,$1,$1,$2}"]
    for n in (1048575, 1048576):
        yield args, b"x" * n + b"\na,b", args
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "fields"
        for n in (65535, 65536, 65537):
            path.write_bytes(b"a" * n + b"\tsecond\tthird\n\nlast\trow")
            args = ["{print $3,$2,$2}", str(path)]
            yield args, b"", args
    reject(["print", "1"], b"exceeds 1 MiB at record 2",
           b"ok row\nx " + b"x" * 1048575, b"ok\n")


def filtered_projections():
    # A numeric prefix alone does not make the field numeric. Preserve the
    # original spelling in print, even for the field used in the comparison.
    values = [b"0", b"1", b"2", b"002", b"10", b"95", b"099", b"99", b"00000000",
              b"00000002", b"99999999", b"100000000", b"9007199254740992",
              b"+2", b"-2", b"-0", b" 2 ", b"2.", b".25", b"2e+1", b"2.5",
              b"", b" ", b"1e", b"0x2", b"12kg", b"99x", b"a", b"2\0x", b"\xff"]
    data = b"\n".join([b"%d,tag,%s,tail" % (i, v) for i, v in enumerate(values)]
                      + [b"short", b"", b"last,only"])
    for op in ("<", "<=", "==", "!=", ">=", ">"):
        # Arithmetic forces the decimal prefix (or zero) even for text.
        # Printing the same field must still use its original spelling.
        for left, right in [("$3", "2"), ("2.5", "$3"), ("$3", "-2"), ("-0", "$3"),
                            ("$3+0", "2"), ("2.5", "0+$3"), ("$3-0", "-2"), ("-0", "+$3")]:
            args = ["-F,", "-vOFS=:", f"({left} {op} {right}) {{print ($4,$2,$3,$1,$3,$7)}}"]
            yield args, data, args
    for limit in ("+2", "0x10", "010", "1e-9", "1e30", "99999999.5", "9007199254740992"):
        args = ["-F,", f"$3 >= {limit} {{print $2,$1}}"]
        yield args, data, args

    # Empty, missing and previously present columns across mask boundaries.
    rows = [b""] * 64 + [b":" * n + b"5" for n in range(67)]
    for n in range(130):
        rows.extend([b"1:" + b"x" * n + b":09kg", b"::", b"6:7:8", b"0", b""])
    for key in (1, 2, 3, 4, 9, 32, 63, 64, 65, 1048577):
        args = ["-F:", r"-vRS=\0", "-vORS=|", f"${key}+0 <= 5 {{print $64,$1,$3,$2,$1}}"]
        yield args, b"\0".join(rows), args
    for fs in (b",", b" "):
        args = ["-F", fs.decode(), r"-vRS=\0", "-vORS=|", "$65 < 5 {print $66,$1,$65,$64}"]
        rows = [fs.join([b"x" * n] + [b"a"] * 63 + [str(n % 10).encode(), b"end"])
                for n in range(134)]
        rows.extend([fs * 64 + b"9", b"a", b"", fs.join([b"a"] * 64), b"end"])
        yield args, b"\0".join(rows), args
        args = [*args[:-1], "5 > $65+0 {print $66,$1,$65,$64}"]
        yield args, b"\0".join(rows), args
    for n in (64, 65):
        args = ["-F,", "$3 > 0 {print " + ",".join(["$1", "$2"] * 32 + ["$3"] * (n - 64)) + "}"]
        yield args, data, args
    args = ["-F,", "$1 >= 1 {print $2,$2,$2,$2,$2,$1}"]
    yield args, b"1," + b"x" * 1048574 + b"\n2,ok", args
    # The first short field ends less than one word from the buffer limit.
    args = ["-F,", "$2+0 >= 1 {print $1,$1,$1,$1,$2,$2,$2}"]
    yield args, b"x" * 1048574 + b",1\nnext,2", args
    args = ["-F,", "$1 > 0 {print $2,$1}"]
    yield args, b"1,start\n" + b"z" * 1048576 + b"\n2,last", args
    reject(args, b"exceeds 1 MiB at record 3", b"0,no\n1,ok\n" + b"0" * 1048577, b"ok 1\n")
    if Path("/dev/full").is_char_device():
        with open("/dev/full", "wb") as full:
            failed = subprocess.run([*sys.argv[1:], *args], input=b"1,ok\n", stdout=full,
                                    stderr=subprocess.PIPE, timeout=5)
            assert (failed.returncode, failed.stderr) == (2, b""), failed

    # Near misses must keep the full program, including other phases,
    # computed print expressions, ranges and changes to the field mode.
    for script in [
        '$3 >= "2" {print $2,$1}', '$3+1 >= 2 {print $2,$1}',
        '0-$3 >= 2 {print $2,$1}', '$3+0 >= 2 {print $2,$1+1}',
        '$3 >= 2 {print $2,$1+1}', '$3 >= 2 {print $2,$1; print NR}',
        '$3 >= 2 {print $2,$1} {print NR}', '$3 >= 2, $3 < 2 {print $2,$1}',
        'BEGIN {OFS="!"} $3 >= 2 {print $2,$1}', '$3 >= 2 {print $2,$1} END {print NR}',
        'BEGINFILE {print "begin"} $3 >= 2 {print $2,$1} ENDFILE {print "end"}',
    ]:
        args = ["-F,", script]
        yield args, data, args
    for options in (["-F[,;]"], ["-F,", "-vOFS=->"], ["-F,", "-vORS="],
                    ["-vFPAT=[0-9]+"], ["--csv"]):
        args = [*options, "$3 >= 2 {print $2,$1}"]
        yield args, b'1,ok,3\n2,"a,b",1\n3;tag;4\n4,one,9', args
    args = ["-F,", "-vRS=,", "$1+0 >= 2 {print $2,$1}"]
    yield args, b"1,2kg,3,,100", args
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "boundary"
        path.write_bytes(b"a" * 65534 + b",95\nb,94\nc,101")
        args = ["-F,", "$2 >= 95 {print $2,$1}", str(path), "-", str(path)]
        yield args, b"mid,98", args
        args = [*args[:-1], "FS=:", str(path)]
        yield args, b"mid,98", args


def sum_cases():
    samples = [
        ([], ["1", "2"], b""),
        ([], ["1", "2"], b"\n\n"),
        ([], ["0", "1", "NR", "NF"], b"123\n\n-23\n+007\n hello 19"),
        (["-F,"], ["1", "2", "3", "$NF", "2"], b"12,11,4\n,-5,\n9,+2,-8"),
        (["-F\t", "-vOFS=|", "-vORS=;"], ["$2", "1"], b"foo\t17\n-52\t3"),
        (["-F,"], ["1", "2", "3"], b"   -2.5kg,,.125\n+2.375,  2,4.00"),
        (["-F:"], ["1", "2", "3"], b"1e3:1.25E-3:00.00014\n-411:2e-5:12e-04"),
        ([], ["1"], b"0.25\n.5\n-0.75\n"),
        ([], ["1"], b"2e+\n.\nNaN\nabc\n-\n"),
        ([], ["1"], b"1.2e-17\n0.333e-4"),
        ([], ["1"], b"9223372036854775807\n-9223372036854775807\n"),
        (["-F,"], ["1", "2"], b"x" * 4094 + b",-0.000022\n2,1e-5"),
        (["-F,"], ["1", "2"], b"123.456789,9.9999999\n0.000003,0.000001"),
        (["-F,"], ["1", "2"], b"123456.9,-1234567.89"),
        ([], ["1"], b"123456789012345\n1\n"),
        ([], ["1"], b"-1e-18\n"),
    ]
    rng = random.Random(615)
    for delimiter in [",", ":", "\t", " "]:
        for digits in (0, 1, 2, 4):
            # Signed fixed-point inputs keep a nontrivial number of columns
            # active. Avoid platform-dependent ties in binary rounding.
            values = [
                delimiter.join(str(rng.randrange(-1_000_000, 1_000_000) / 2 ** digits)
                               for _ in range(5))
                for _ in range(41)
            ]
            samples.append((["-F", delimiter], ["4", "5", "1", "3", "2"],
                            "\n".join(values).encode()))
    for options, fields, data in samples:
        terms = [f if f in ("NR", "NF") or f.startswith("$") else "$" + f for f in fields]
        adds = "; ".join(f"s{i} += {f}" for i, f in enumerate(terms))
        totals = ", ".join(f"s{i}+0" for i in range(len(fields)))
        yield [*options, "sum", *fields], data, [*options, f"{{{adds}}} END {{print {totals}}}"]


def script_cases():
    scripts = [
        "{print}", "{print;}", "{print $0}", "{print$2,$1}",
        "{print($1,$3)}", "{print NR, NF, $NF, $1, $0}",
        "{ s += $1 } END { print s }", "{ s += $3 } END { print s }",
        "{price2+=$3;}\nEND{print price2+0;}", "{total+=$NF}END{print(total)}",
        "{ total += NF } END {print total}", "{ rows += NR } END {print rows}",
    ]
    for options, data in [
        (["-F\t"], b"0\ta\t0\n132\tb\t2\n-12\tok\t42"),
        (["-F,"], b"item-0,region-1,50,ok\nitem-1,region-2,42,ok\n"),
        (["-F", ",", "-vOFS=|"], b",1,,,,\n\n,3.75,5.25"),
        ([], b"55   6\t7\n\t\n777   9"),
        ([], b""),
    ]:
        for script in scripts:
            args = [*options, script]
            yield args, data, args


def paged_sums():
    # Move the field delimiter, sign, decimal point, exponent and record
    # terminator across page boundaries. Check both exact and partial pages.
    script = "{ s += $2 } END { print s }"
    for end in (4096, 8192):
        for offset in range(-12, 3):
            prefix = b"x" * (end + offset)
            data = prefix + b",-1.5e+2,42\n,50\nmissing\n,\n,,\n,123"
            args = ["-F,", script]
            yield args, data, args
    for data in [
        b"," + b"0" * 12288 + b"99",
        b"," + b" " * 8300 + b"-3.5,ignore\n,4.75",
        b"pad," + b"9" * 18 + b"\n,-999999999999999999",
        b"123,2147483648\n,0.25\n,-3\n,+6",
        b"1,2," + b"z" * 8192 + b"\n3,4\n",
        b"short\n\n,abc\n,32px\n,x12\n",
        b"a,5.125\n" * 512 + b"none\n,6.5",
        b"x" * (1048576 - 3) + b",21\n,21",
    ]:
        args = ["-F,", script]
        yield args, data, args
    rng = random.Random(51)
    for column in (1, 2, 3, 5, 12, 31):
        for fs, rs in [(b",", b"\n"), (b"\t", b"|"), (b"\0", b"\n"), (b";", b"\0")]:
            records = []
            for _ in range(80):
                row = [b"z" * rng.randrange(256), b"", b"3", b"+4", b"-1", b"05"]
                rng.shuffle(row)
                records.append(fs.join(row[:rng.randrange(7)]))
            def delim(b):
                return b.decode() if b != b"\0" else r"\0"

            args = ["-F", delim(fs), "-v", "RS=" + delim(rs),
                    "{ s += $" + str(column) + " } END { print s }"]
            yield args, rs.join(records), args


def packed_sums():
    # All offsets of a delimiter within a 64-byte mask, including a top
    # bit or a missing column. Increasing row lengths also exercise the
    # long-row path before a new group of short rows.
    for k in (1, 2, 3, 7, 31, 63, 64, 65, 257):
        rows = [
            b"1,2,3," + b"," * i + b"7,8,9" for i in range(66)
        ] + [
            b"," * (k - 1) + b"19",
            b"," * (k - 1) + b"-7.5",
            b"1,2,3", b"", b",,", b"1,2,3,4", b"8" * 6 + b"x"
        ]
        args = ["-F,", "{ s += $" + str(k) + " } END { print s }"]
        yield args, b"\n".join(rows), args
        yield args, b"\n" * 100 + b"\n".join(rows) + b"\n", args

    # Use regular files to force full reads. Pipe writes may be much smaller.
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "boundary"
        for extra in (-2, -1, 0, 1, 2, 62, 63, 64, 65):
            prefix = b"1,2,3\n" + b"p" * (65536 - 12 + extra)
            path.write_bytes(prefix + b",4,56\n,7,8\n" + b"x" * 131072 + b",9,10")
            args = ["-F,", "{ s += $3 } END { print s }", str(path)]
            yield args, b"", args
        path.write_bytes(b"0" * 1048575 + b"7")
        args = ["-F,", "{ s += $1 } END { print s }", str(path)]
        yield args, b"", args
        path.write_bytes(b"23,0\n" + b"x" * 1048577 + b"\n")
        reject(["-F,", "sum", "1", "--", str(path)], b"exceeds 1 MiB at record 2")


def whitespace_sums():
    # Move the first digit and the preceding run of blanks across each
    # mask boundary. A nonblank crossing the boundary is still one word.
    rows = [b"", b" \t ", b"7", b"  8 \t 9   -10", b"2\r3\t4\v5  6\f7"]
    for n in range(132):
        rows.extend([
            b"\t" * n + b"12 \t3 4.5kg",
            b"x" * n + b" \t -2.5\t\t3",
            b"1 " + b"0" * n + b"13  \t 4",
        ])
    rows.extend([b"2 " * 260 + b"9", b"1" + b" " * 200 + b"23", b"\t 42"])
    for column in (1, 2, 3, 31, 32, 33, 65, 261, 1048577):
        args = ["{s+=$" + str(column) + "} END {print s}"]
        yield args, b"\n".join(rows), args

    # An embedded LF separates words for a custom byte RS, whereas CR,
    # VT and FF remain in the field. RS itself can also be a tab.
    for rs in (b"|", b"\0", b"\t"):
        records = [b"", b"1 \n2 \n3", b" \n  ", b"7\r8 9\v2 6\f4",
                   b"1\n" * 35 + b"\n3", b"\n4 " + b"0" * 140 + b"15\n6"]
        for column in (1, 2, 3, 35):
            args = ["-v", "RS=" + (rs.decode() if rs != b"\0" else r"\0"),
                    "{s+=$" + str(column) + "} END {print s}"]
            yield args, rs.join(records), args

    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "words"
        for shift in (-2, -1, 0, 1, 2):
            path.write_bytes(b"z" * (65536 + shift) + b" \t-2.5\nx 1\n\ny 4")
            args = ["{s+=$2} END {print s}", str(path)]
            yield args, b"", args
    reject(["sum", "2"], b"sum overflow at record 5",
           b"\n \t\nx 9223372036854775807\n" + b"x" * 192 + b"\ny \t1")
    reject(["sum", "1"], b"exceeds 1 MiB at record 2", b"1\n2" + b" " * 1048576)


def digit_lanes():
    # Sweep byte values through all eight positions, excluding separators
    # and decimal/exponent markers covered by sum_cases. Earlier bytes of
    # the machine word may belong to another field or row. Non-digits
    # must fall back to ordinary numeric-prefix coercion.
    args = ["-F,", "{ total += $2 } END { print total }"]
    for lane in range(8):
        rows = [
            b"prefix\xff," + b"12345678"[:lane] + bytes([c]) + b"12345678"[lane + 1:] + b",9"
            for c in range(256) if c not in (10, 44, 46, 69, 101)
        ]
        yield args, b"\n".join(rows), args
    rng = random.Random(67)
    for width in range(1, 10):
        rows = [b"," + b"9" * width, b"," + b"0" * width, b"abc,00000001"]
        rows.extend(b"\x81" * (i % 10) + b"," +
                    bytes(rng.choices(b"0123456789", k=width)) for i in range(1000))
        yield args, b"\n".join(rows), args
    # Exercise both short inline lanes with every byte, then switch
    # between unsigned totals and the signed decimal accumulator.
    for column in (2, 3, 8):
        args = ["-F,", "{s+=$" + str(column) + "}END{print s}"]
        prefix = b"\xff," * (column - 1)
        for base in (b"", b"7", b"8"):
            rows = [prefix + (base + bytes([c]) if base != b"8" else bytes([c]) + base) + b",end"
                    for c in range(256) if c not in (10, 44)]
            yield args, b"\n".join(rows), args
        yield args, b"\n".join(prefix + token for token in [
            b"", b"1", b"23", b"+5", b"-9", b"-99", b"2", b"53",
            b".5", b"34", b"-.5", b"12", b" 5", b".", b"1x", b""
        ]), args
    reject(["-F,", "sum", "2"], b"sum overflow at record 2", b",9223372036854775807\n,01")
    reject(["-F,", "sum", "3"], b"sum overflow at record 3", b",,9223372036854775707\n,,99\n,,02")
    # Make every possible prefix of a numeric field the start of a file.
    for width in range(1, 9):
        first = ["-F,", "{ s += $1 } END { print s }"]
        yield first, b"12345678"[:width], first


def numeric_delimiters():
    # A delimiter can itself be a digit. A different, larger digit must
    # not truncate the number or mask a following separator in the word.
    program = "{s+=$1} END {print s}"
    for value in b"0123456789":
        sep = bytes([value])
        digits = b"9876543210".replace(sep, b"")
        args = ["-F", sep.decode(), program]
        yield args, b"\n".join(digits[:i] + sep + b"tail" for i in range(10)), args
        args = ["-F,", "-v", "RS=" + sep.decode(), program]
        yield args, sep.join(digits[:i] for i in range(10)), args
    for column in (1, 2, 4):
        args = ["-F,", "{s+=$" + str(column) + "} END {print s}"]
        for width in range(9, 17):
            # Both words contribute. Keep the total exactly representable
            # by GNU awk so differences in rounding cannot hide lost digits.
            prefix = b"x," * (column - 1)
            token = b"1436872590713524"[:width]
            rows = [prefix + token, prefix + b"009", prefix + b"6"]
            yield args, b"\n".join(rows), args


def packed_numeric_equivalence():
    # Repeating a selector forces the scalar multi-column parser. Use it
    # as the exact decimal and diagnostic oracle, including past 2**53.
    cases = [
        [b"-2", b"3.25", b"9", b"-.25", b"11", b"+1e3ms", b"7"],
        [b".12", b"-1e-2", b"7.2.3", b"3e-", b"1.e2", b"6e-1x", b"1.25"],
        [b" -8", b"00123", b".", b"1.2E+3", b"2.0000000000000000"],
        [b"45600000000000000", b"1234567890123456", b"0000000000123456"],
        [b"999999999999999999", b"-999999999999999999", b"-0", b"7"],
        [b"9223372036854775807", b"1"],
        [b"9223372036854775807", b"9999999999999999"],
        [b"9e18", b"0.125"], [b"1e-18", b"123"], [b"1", b"0.1e-18"],
        [b"-nan"], [b"+Inf"], [b"1.2e19"], [b"0.0000000000000000001"],
    ]
    for column in (1, 2, 3, 7):
        command = [*sys.argv[1:], "-F,", "sum", str(column)]
        prefix = b"x," * (column - 1)
        for tokens in cases:
            data = b"\n".join(prefix + token + b",other" for token in tokens)
            actual = run(command, data)
            expected = run([*command, str(column)], data)
            assert expected.returncode in (0, 2), (column, tokens, expected)
            assert (actual.returncode, actual.stderr) == (
                expected.returncode, expected.stderr), (column, tokens, actual, expected)
            if actual.returncode == 0:
                assert actual.stdout.endswith(b"\n") and (
                    actual.stdout[:-1] + b" " + actual.stdout == expected.stdout
                ), (column, tokens, actual, expected)
            else:
                assert not actual.stdout and not expected.stdout and actual.stderr


def file_cases():
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        files = []
        for name, contents in [
            ("spaces in name", b"a,1\nb,2"), ("empty", b""), ("other", b",3\n,4\n"),
            ("long", b"x" * 4095 + b",12"), ("tail", b"\nfoo,-5"),
        ]:
            path = root / name
            path.write_bytes(contents)
            files.append(str(path))
        for order in [files, files[::-1], ["-", *files], [files[1]], files * 2,
                      [files[0], "-", files[-1]], [*files, "-"], ["-", files[0], "-"]]:
            for script in ["{print NR, FNR, $2}", "{s+=$2}END{print s}",
                           "{s+=FNR}END{print s+0}", "{print $0}"]:
                args = ["-F,", script, *order]
                yield args, b"x,15", args
            yield ["-F,", "sum", "2", "--", *order], b"x,15", [
                "-F,", "{ s += $2 } END { print s+0 }", *order
            ]
            yield ["-F,", "print", "FNR", "2", "--", *order], b"x,15", [
                "-F,", "{ print FNR,$2 }", *order
            ]
        reject(["{print}", str(root / "missing")], b"cannot open input, errno 2")
        reject(["{print}", folder], b"input error, errno 21")
        reject(["print", "--"], b"missing input file")


def streaming():
    # Finish fields at 4095, 4096 and 4097. Keep stdin open while waiting
    # for output to ensure a short read neither terminates nor blocks.
    for key in ("NR", "3", "filter"):
        stream_field(key)


def stream_field(key):
    args = ["$1 > 0 {print $3,$2}"] if key == "filter" else ["print", key, "2"]
    with subprocess.Popen([*sys.argv[1:], "-F,", *args],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE) as child:
        try:
            for i in range(1, 4):
                child.stdin.write(b"x" * (4093 + i) + b",")
                child.stdin.flush()
                child.stdin.write(b"ab")
                child.stdin.flush()
                child.stdin.write(b"c\n")
                child.stdin.flush()
                expected = f"{i} abc\n".encode() if key == "NR" else b" abc\n"
                got = b""
                while len(got) < len(expected):
                    assert select.select([child.stdout], [], [], 5)[0], "no record before EOF"
                    chunk = os.read(child.stdout.fileno(), 128)
                    assert chunk, "premature EOF"
                    got += chunk
                assert got == expected, got
            out, err = child.communicate(b"end,ok", timeout=5)
            expected = b"4 ok\n" if key == "NR" else b" ok\n"
            assert (out, err, child.returncode) == (expected, b"", 0)
        finally:
            if child.poll() is None:
                child.kill()
                child.wait()


def main():
    streaming()
    packed_numeric_equivalence()
    count = 0
    for cases in [
        file_hook_cases, option_cases, source_cases, variable_cases, assignment_cases, file_cases,
        projection_cases, packed_projections, filtered_projections, metadata_cases,
        separator_cases, paragraph_cases, csv_cases,
        regex_field_cases, regex_record_cases, changing_rs_cases, regex_edit_cases,
        sum_cases, paged_sums, packed_sums, whitespace_sums, digit_lanes, numeric_delimiters,
        script_cases, interpreter_cases,
    ]:
        for args, data, expression in cases():
            reference(args, data, expression)
            count += 1
    help_text = run([*sys.argv[1:], "--help"], b"")
    assert help_text.returncode == 0 and b"oawk" in help_text.stdout
    # Compare exact decimal ties separately. GNU awk adds binary floats
    # and can land on the other side of an exact decimal rounding boundary.
    rounded = run([*sys.argv[1:], "sum", "1", "2", "3", "4"],
                  b"-468.9035 2.000005 2.000015 0.1\n0 0 0 0.2\n0 0 0 -0.3")
    assert (rounded.returncode, rounded.stdout) == (0, b"-468.904 2 2.00002 0\n")
    reject([], b"expected print")
    reject(['BEGIN{FPAT="["}'], b"regular expression")
    for widths in ["0", "1 0", "1:0", "0:1", "1 * 2", "1: 2", "1:", "4294967296", "2:3:4"]:
        reject(["-v", "FIELDWIDTHS=" + widths, "{print}"], b"FIELDWIDTHS")
    reject(['BEGIN{w=sprintf("%4097s",""); gsub(/ /,"1 ",w); FIELDWIDTHS=w}'], b"over 4096 FIELDWIDTHS")
    reference(["-F,", "-v", "FIELDWIDTHS=2 3", "sum", "2"], b"AA123,999\nBB222,999\n",
              ["-F,", "-v", "FIELDWIDTHS=2 3", "{s+=$2} END{print s}"])
    reference(["-F,", "-v", "FPAT=[0-9]+", "sum", "2"], b"k1=a2,b3\nl4=m5,n6\n",
              ["-F,", "-v", "FPAT=[0-9]+", "{s+=$2} END{print s}"])
    reject(['BEGIN{patsplit("abc",a,"")}'], b"empty patsplit pattern")
    reject(['BEGIN{patsplit("abc",a,/a/,a)}'], b"distinct arrays")
    # Clearing the parent while computing a key invalidates the old
    # subarray. Do not insert into a slot that is now on the free list.
    reject(['BEGIN{a[1][1]=1;a[1][split("",a)]=2}'], b"subarray changed during indexing")
    reject(['{print NR; a[$1]/=$2}'], b"arithmetic error at record 2", b"x 1\nx 0\n", b"1\n2\n")
    reject(['/(abc|xyz)/ {print NR; a[$1]/=$2}'], b"arithmetic error at record 2",
           b"abc 1\nxyz 0\n", b"1\n2\n")
    for pattern, diagnostic in [(b"[", b"malformed regular expression"),
                                (b"(a){5000}", b"regular expression exceeds capacity")]:
        reject(['{print match($1,$2)}'], diagnostic + b" at record 3",
               b"abc (ab|bc)\nabc (ab|bc)\nabc " + pattern + b"\n", b"1\n1\n")
    reject(['{a[$1][1]=7; a[$1]++}'], b"array used as scalar at record 1", b"k\n")
    reject(['{a=1; a[$1]+=$2}'], b"scalar used as array at record 1", b"k 2\n")
    reject(['{1+=$2}'], b"invalid assignment target at record 1", b"k 2\n")
    reject(['{a[$1]+=$(-1)}'], b"negative field index at record 1", b"k 2\n")
    reject(['{a[$1]+=$2}'], b"arithmetic error at record 2", b"x 1e308\nx 1e308\n")
    reject(['{a[$1]+=$2}'], b"exceeds 1 MiB at record 1", b"k 3 " + b"x" * 1048573)
    for fmt in ["%1$d %d", "%d %2$d", "%2$*d", "%1$*2$.*f"]:
        reject(['BEGIN{printf "' + fmt + '",1,2,3}'], b"mixed format argument")
    for fmt in ["%0$d", "%$d", "%1$*2d", "%*$d"]:
        reject(['BEGIN{printf "' + fmt + '",1,2,3}'], b"invalid format index")
    for fmt in ["%4$d", "%2$*4$d", "%2$.*4$f"]:
        reject(['{print sprintf("' + fmt + '",1,2,3)}'], b"missing format argument at record 1", b"x\n")
    reject(['BEGIN{printf "%99999999999999999999$d",1}'], b"excessive format width or index")
    reject(["sum"], b"missing sum selector")
    reject(["sum", "1"], b"nonfinite value at record 2", b"1\n+Inf")
    reject(["sum", "1"], b"numeric overflow at record 1", b"-9223372036854775808")
    reject(["sum", "1"], b"sum overflow at record 2", b"9223372036854775807\n1")
    reject(["sum", "1"], b"sum overflow at record 2", b"-9223372036854775807\n-1")
    reject(["sum", "1"], b"decimal scale exceeds 18", b"0.0000000000000000001")
    reject(["sum", "1"], b"exponent exceeds 18", b"1e19")
    reject(["sum", "1"], b"numeric overflow at record 2", b"9e18\n0.5")
    for invalid in [
        "{print $1,}", "{print", "BEGIN {continue}", "BEGIN { x = }",
        "$3 >= 95 {print $2,$1,}", "$3 >= 95 {print $2,$1} {",
        'BEGIN{switch(x){case 1:break; case "1":break}}',
        'BEGIN{switch(x){default:break;default:break}}',
        'BEGIN{switch(x){case 1:continue}}',
        'BEGIN{switch(x){case y:print x}}',
        'BEGIN{switch(x){print x}}',
    ]:
        result = run([*sys.argv[1:], invalid], b"one two 95\n")
        assert (result.returncode, result.stdout, result.stderr) == (
            1, b"", b"oawk: invalid program\n"), (invalid, result)
    # A read-only descriptor makes the parser's diagnostic write fail.
    with open(os.devnull, "rb") as unwritable:
        result = subprocess.run([*sys.argv[1:], "$3 >= 95 {print $2,$1,}"],
                                input=b"one two 95\n", stdout=subprocess.PIPE,
                                stderr=unwritable, timeout=5)
        assert (result.returncode, result.stdout) == (2, b""), result
    reject(["{print $1}" + " " * 4096], b"program exceeds 4096")
    reject(["-F,", "sum", "1"], b"sum overflow at record 2", b"9223372036854775807\n1")
    reject(["-F,", "sum", "2"], b"numeric overflow at record 2", b"\n," + b" " * 4090 + b"9223372036854775808")
    reject(["-F,", "sum", "2"], b"exceeds 1 MiB at record 2", b",1\n1,2," + b"x" * 1048573)
    reject(["-F,", "sum", "1"], b"exceeds 1 MiB at record 1", b"0" * 1048577)
    reject(["-F"], b"missing option value")
    reject(["-Z", "print"], b"unknown option")
    reject(["-F", "(z", "print"], b"invalid FS regex")
    reject(["-v", "bad-name=1", "print"], b"assignment")
    reject(["print", "-1"], b"invalid field number")
    reject(["print", "1048578"], b"field number too large")
    reject(["print", *["3"] * 65], b"over 64 selectors")
    reject(["print"], b"exceeds 1 MiB at record 2", b"ok\n" + b"x" * 1048577, b"ok\n")
    print(f"Freestanding oawk on {Path(sys.argv[-1]).name} passed {count} GNU awk comparisons and invalid input checks")


if __name__ == "__main__":
    main()
