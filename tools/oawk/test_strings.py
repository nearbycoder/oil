"""Differential tests for oawk's string functions using the host ABI probe."""

import os
import subprocess
import tempfile
from pathlib import Path

BASE = Path(__file__).resolve().parent
SUBSTITUTIONS = [
    (['{print sub(/cat/,"dog"), $0; print gsub(/cat/,"!"), $0}'], "cat cat cat\nnope\n\n"),
    (
        ['-F', ',', '{print gsub(/,+/,":"), NF, $1, $2; print sub(/:/,",",$0), NF, $NF}'],
        "a,,,b,c\n1\n,,\n",
    ),
    (
        ['BEGIN {OFS="|"} {print sub(/foo/,"<&>",$2),NF,$0; gsub(/[0-9]/,"",$NF); print}'],
        "  alpha   foo   12foo3  \n  a  bar  z\n\n",
    ),
    (['{FS=":"; gsub(/a/,"A"); print $0,NF,$1,$NF}'], "a b:c\nab:a\n"),
    (['{print sub(/x/,"&",$1), $0; print sub(/z/,"!",$4), NF, $0}'], "x   5\n  a  b \n"),
    (['{i=2; print sub(/^/,"new",$(i++)), i, NF, $0}'], "x\nx y\n\n"),
    (['BEGIN {print gsub(/$/,"a b"), NF, $NF; sub(/a/,"A",$1); print}'], ""),
    (['{print sub(/2/,"3",NF),NF,$0; print sub(/3/,"1",NF),NF,$0}'], "a b\nx y z\n"),
    (['{x=$0; print gsub(/[a-z]{2,}/,"(&:&)",x), x, $0}'], "abc 2 def\n1xy\n"),
    (
        ['{i=1; a[1]=$0; print gsub($1,$2,a[i++]),i,a[1],$0; print length(a)}'],
        "a+ X aaaa\n[0-9]+ num 3\n_ ++ foo_bar\n",
    ),
    (['{print sub(/^.*[/]/,"",$1), $1; print gsub(/=+/," ",$2), $0}'], "/usr/bin/id a==b=c\n"),
    ([r'{print gsub(/\/|[[:space:]/]+/,"-"),$0; print gsub(/\./,"OO"),$0}'], "a/b/ c.d...\n"),
    ([r'{print gsub(/[ \t]+/,"_"), $0; print sub(/\r$/,""), $0}'], "tab\t value t\r\n"),
    ([r'{print gsub(/\ycat\y/,"dog"), $0; print gsub("\\t","!"), $0}'], "cat copycat\tcat\n"),
    ([r'{x="123"; print gsub(/2/,"\\&:&:&&",x),x}'], "replace\n"),
    (
        ['{x="abc"; sub(/b/,$0,x); print x}'],
        "".join("\\" * count + suffix + "\n" for count in range(9) for suffix in ("&", "x", "")),
    ),
    (['{print gsub(/a*/,"<&>"),$0}'], "\na\nab\nba\nabb\nbbbaaabbb\n"),
    (['{print gsub(//,"|"),$0; print gsub(/^|$/,"#"),$0}'], "x\nxyz\n\n"),
    (['{print gsub(/.*/,"[&]"), $0; print gsub(/a|$/,"+"), $0}'], "a\nb\n\n"),
    (['{print gsub(/^a|^b/,"B"),$0; print gsub(/a|aa/,"<&>"),$0}'], "abbaaa\naaaa\n"),
    (['{print sub(/a/,"0",$1), ($1 ? 1 : 0); print sub(/0/,"0"),($0 ? 1 : 0),($1 ? 1 : 0)}'], "a\n"),
    (['BEGIN {x=123; print sub("2",0,x),x; print sub(/x/,"X","xx"), gsub(/1/,"",11)}'], ""),
    (['gsub(/[0-9]+/,"#") {print $0,NF} END {print $0,$NF}'], "a 123 42\nskip\n7\n"),
    (['{n=gsub(/x/,"&&&&&&&&"); print n,length(),substr($0,1,4)}'], "x" * 20000 + "\n"),
]
ERRORS = [
    'BEGIN {x="["; print gsub(x,"x")}',
    'BEGIN {print sub(/[/,"x")}',
    'BEGIN {print sub(/x/)}',
    'BEGIN {print gsub(/x/,"",x+1)}',
    'BEGIN {print sub(/x/,"",$(0-1))}',
    'BEGIN {a[1]="x"; print gsub(/x/,"",a)}',
    'BEGIN {print sub(/0/,"-1",NF)}',
]


def run(command, args, data):
    result = subprocess.run(
        [command, *args],
        input=data.encode(),
        capture_output=True,
        timeout=5,
        env=dict(os.environ, LC_ALL="C"),
    )
    if result.returncode < 0 or b"Sanitizer" in result.stderr or b"runtime error:" in result.stderr:
        raise AssertionError((args, result.returncode, result.stderr))
    return result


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
        for args, data in SUBSTITUTIONS:
            expected = run("gawk", args, data)
            actual = run(exe, args, data)
            if expected.returncode or actual.returncode or actual.stdout != expected.stdout:
                raise AssertionError((args, expected, actual))
        # GNU awk uses different statuses for parse and runtime failures.
        for script in ERRORS:
            for command in ("gawk", exe):
                result = run(command, [script], "")
                if result.returncode not in (1, 2) or not result.stderr or result.stdout:
                    raise AssertionError((script, result))
        # Avoid asking gawk to allocate storage for an enormous field.
        if run(exe, ['BEGIN {sub(/^/,"x",$(1e100))}'], "").returncode != 2:
            raise AssertionError("accepted an oversized field index")
    print(f"oawk passed {len(SUBSTITUTIONS)} string cases and {len(ERRORS) + 1} error cases")


if __name__ == "__main__":
    check()
