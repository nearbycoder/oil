"""Differential tests for oawk's string functions using the host ABI probe."""

import os
import subprocess
import tempfile
from itertools import product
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
SPLITS = [
    (
        ['{n=split($0, a); print n,length(a),a[1],a[n],NF,$1,$0}'],
        "  first   two\tlast  \none\n  \n\nend\n",
    ),
    (
        ["-F", "::", '{n=split($0,a); print n,length(a),a[1],a[2],a[n],$0}'],
        "::a::::b::\na::b\nlast\n\n",
    ),
    (
        ['{FS=","; print split($2,a), a[1],a[2],$1,$2,NF,$0}'],
        "key one,two\n",
    ),
    (
        ['{a["old"]=42; n=split($0,a,","); print n,length(a),a["old"],a[1],a[3]}'],
        ",a,,b,\nx,y,z\nq\n,,\n\n",
    ),
    (
        ['{n=split($0,a,/[,:;]+/); print n,length(a),a[1],a[2],a[n]}'],
        "x,y:z;w\n:,x,;y,,\nabc\n\n",
    ),
    (
        ['{n=split($0,a,/x*/); print n,length(a),a[1],a[2],a[n]}'],
        "xxabcxxdxx\nx\nxyx\nno-match\n\n",
    ),
    (['{print split($0,a,/^ab/),a[1],a[2]}'], "abab\nxab\nab\n"),
    (['{print split($0,a,/^|ab/),a[1],a[2]; print split($0,b,/^/),b[1]}'], "abc\nxyz\nxab\n"),
    (
        [r'{n=split($0,a,/\y[a-z]/); print n,a[1],a[n]; print gsub(/a|\y/,"(&)"),$0}'],
        "ax x\na b\nxx abc  \n",
    ),
    (['{print split($0,a,"."),a[1],a[2]; print split($0,b,/./),length(b)}'], "a.b.\n...\nx\n"),
    (['{print split($0,a," "),a[1],a[2]; print split($0,b,/ /),b[1],b[2]}'], "  a b\nx  y\n \n"),
    (['{print split($0,a,""),a[1],a[3]; print split($0,b,//),b[1],b[3]}'], "012\nx\n\n"),
    (
        ['{print split($2,a,$1),length(a),a[1],a[2],a[3]}'],
        "| a|b|c\n:+ a::b:::c\n[,:]+ a:b,,c\n= k=v\n",
    ),
    (
        ['BEGIN {split("a/b:c",a,":"); a[3]="/"; print split(a[1],a,a[3]),length(a),a[1],a[2]}'],
        "",
    ),
    (
        ['{n=split($0,a,/,/); print a[1]+a[2], (a[1]==1), (a[2]?1:0), a[1], a[2]}'],
        "001,00\n1,02\n7,3\n",
    ),
    (
        ['{n=split($0,a,"="); gsub(/[^0-9]/,"",a[2]); total[a[1]]+=a[2]} '
         'END {print length(total),total["x"],total["y"],a[1],a[2]}'],
        "x=42ms\ny=5s\nx=10s\n",
    ),
    (
        ['BEGIN {split("1,2,3",a,","); split("4,5,6",b,","); split("7",a,","); '
         'for(k in b) sum+=b[k]; print sum,length(a),length(b),a[1],b[1]}'],
        "",
    ),
    (
        ['BEGIN {split("a b c",a); for(k in a) {sum+=k; split("one",a)} '
         'print sum,length(a),a[1]}'],
        "",
    ),
    (
        ['{n=split($0,a," ",s); print n,length(a),length(s),"["s[0]"]","["s[1]"]","["s[n]"]"}'],
        "  a   b\t \nword\n\t\n\n",
    ),
    (
        ['{n=split($0,a,/[,;]+/,s); print n,length(s),a[1],s[1],a[2],s[2],a[n]}'],
        "a,,b;c\n,;foo;;\none\n\n",
    ),
    (['{n=split($0,a,"",s); print n,length(a),length(s),s[1],a[n]}'], "abc\n1\n\n"),
    (
        ['{n=split($0,a,","); total+=n; last=a[n]} END {print total,last,length(a)}'],
        ("x," * 1500 + "end\nshort\n") * 20,
    ),
]
ERRORS = [
    'BEGIN {x="["; print gsub(x,"x")}',
    'BEGIN {print sub(/[/,"x")}',
    'BEGIN {print sub(/x/)}',
    'BEGIN {print gsub(/x/,"",x+1)}',
    'BEGIN {print sub(/x/,"",$(0-1))}',
    'BEGIN {a[1]="x"; print gsub(/x/,"",a)}',
    'BEGIN {print sub(/0/,"-1",NF)}',
    'BEGIN {print split("x")}',
    'BEGIN {print split("x",$1)}',
    'BEGIN {print split("x",FS)}',
    'BEGIN {a=0; print split("x",a)}',
    'BEGIN {split("",a); print a}',
    'BEGIN {split("x",a); a=2}',
    'BEGIN {split("",a); print sub(/./,"",a)}',
    'BEGIN {print split("x",a,",",a)}',
    'BEGIN {print split("x",a,",",1)}',
    'BEGIN {sep="a["; print split("x",a,sep)}',
    'BEGIN {print split("x",a,/[/)}',
]


def regex_cases():
    # Exercise empty matches at every position, both before and after a
    # nonempty match, without needing loops in the interpreted program.
    data = "".join("".join(word) + "\n" for n in range(6) for word in product("ax ", repeat=n))
    for pattern in (
        "", "x*", "ax*", "a?", "[ax]*", "a|x*", "a|$", "a.*|^", "^|a*", ".*", "..", "^|$",
        "^a?|x*", "a*|$", "^aa|a*", "(a|ax*)", "(a?|x?)", "^a*|x|$", "a|x*|c", "a*|x+",
        "x+|a*", "(a*|x)+", "[[:space:]]+", "[a/]+", "[/ax]", "a{1,2}", "a{0,2}", r"\w+",
        r"\s", r"\y", r"\<", r"\>", r"\B", "^", "$", "^|x", "(^)", r"\<[ax]", r"\y[ax]",
        r"[ax]\>", r"\B[ax]", "^a", "a|^x", r"\y|a", "^x*", "[0-9]*", "()", "[a-z]*",
        r"a|\B", r"a|\y|$", r"a|\<|\>", r"^|a|\y", r"a|\B|^x*", r"\y|a|x*", r"\B|ax", r"a|\w?|\B",
    ):
        script = (
            "{n=split($0,a,/" + pattern + "/,z); "
            'print n,length(a),length(z),"["a[1]"]",z[1],"["a[2]"]",z[2],"["a[n]"]"; '
            'print gsub(/' + pattern + '/,"(&)"),$0}'
        )
        yield [script], data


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
        cases = SUBSTITUTIONS + SPLITS + list(regex_cases())
        for args, data in cases:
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
    print(f"oawk passed {len(cases)} string cases and {len(ERRORS) + 1} error cases")


if __name__ == "__main__":
    check()
