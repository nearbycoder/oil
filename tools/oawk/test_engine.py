"""Exercise the oawk interpreter directly with GNU awk as the output oracle."""

import os
import subprocess
import tempfile
from pathlib import Path

BASE = Path(__file__).resolve().parent
CASES = [
    (["{print}"], "one\ntwo\n\nthree"),
    (["{print NR,NF,$NF,$1,$0}"], "  foo  bar\n\n1\t2\t3\n"),
    (["-F", ",", "-v", "OFS=|", "{print $2,$1,$3}"], "a,b,c\n1,2,\n"),
    (["-F", "::", "{print $1,$NF}"], "hello::there::world\n"),
    (["-F", "", "{print NF,$1,$2}"], "xyz\n"),
    (["-v", "label=yes", '{ print label, "=", $0 }'], "1\n2\n"),
    (["-F", ",", "{ s += $3 } END { print s }"], "x,y,3\nz,y,-1.25\n"),
    (["BEGIN { x=4; print -2^2,2+3*4,x++,++x; x*=2; print x }"], ""),
    (
        ['BEGIN {FS=":"; OFS="|"} {n++; last=$1; sum += $2} END {print n, last, sum/NR, $NF}'],
        "a:3\nb:2",
    ),
    (["{print $(NF-1), $1%3, $1+0}"], "13 hi bye\n2.5 foo bar\n"),
    (["-v", "x=4", "BEGIN { print x+3 } END {print NR}"], "\n\n"),
    (["BEGIN {print 1/0}"], ""),
    (["/foo/"], "foo\nbar\nfood\n"),
    (['$1 ~ /^[A-Z]/ && $2 > 3 {print $1 ":" $2}'], "Amy 20\nBob 2\njoe 22\n"),
    (
        ['NR==1 {next} $1!="bad" {print NR, ($2 > 2) ? "large" : "small"}'],
        "header\nok 1\nbad 3\nok 8\n",
    ),
    (["/start/,/end/"], "no\nstart\nmiddle\nend\nnone\nstart\n"),
    (["{ if (NF==1) print $1; else {print $2} }"], "one\na b\n"),
    (['$1 !~ "z" && $1 > "a" { n++ } END {print n}'], "a\nb\nz\n"),
    (["NR==2 {exit 7} END {print NR}"], "a\nb\nc\n"),
    (["!/^#/ && NF"], "# red\ncode\n\n"),
]


def check():
    with tempfile.TemporaryDirectory() as tmp:
        exe = Path(tmp) / "engine"
        subprocess.run(
            [
                "clang",
                "-std=gnu11",
                "-O1",
                "-g",
                "-fsanitize=address,undefined",
                "-fno-sanitize-recover=all",
                BASE / "test_engine.c",
                "-lm",
                "-o",
                exe,
            ],
            check=True,
        )
        for args, data in CASES:
            replies = []
            for command in ("gawk", exe):
                result = subprocess.run(
                    [command, *args],
                    input=data.encode(),
                    capture_output=True,
                    timeout=5,
                    check=False,
                    env=dict(os.environ, LC_ALL="C"),
                )
                if b"Sanitizer" in result.stderr or b"runtime error:" in result.stderr:
                    raise AssertionError(result.stderr.decode())
                replies.append((result.returncode, result.stdout))
            if replies[0] != replies[1]:
                raise AssertionError((args, replies, result.stderr))
    print(f"oawk host matches gawk in {len(CASES)} cases")


if __name__ == "__main__":
    check()
