"""Exercise the oawk interpreter directly with GNU awk as the output oracle."""

import os
import subprocess
import tempfile
from pathlib import Path

BASE = Path(__file__).resolve().parent
CASES = [
    (["{print}"], "one\ntwo\n\nthree"),
    (
        ['BEGIN {print length(RS),length(RT)} {print NR,length(RT),$0} END {print $0,length(RT)}'],
        "one\n\ntwo",
    ),
    (["-v", "RS=.", '{print NR,NF,"["$0"]","["RT"]"} END {print NR,RT}'], ".a..b\nc."),
    (['BEGIN {RS=";"; ORS="--"; OFS=":"} {print NR,NF,$1,$2,RT}'], "first item;;two\nwords;last"),
    (['BEGIN {RS="[0-9]+"} {print NR,"["$0"]","["RT"]"}'], "12apple3plum456pear"),
    (['BEGIN {RS="^a|x+"} {print NR,$0,RT} END {print NR,RT}'], "aabxxax"),
    (['BEGIN {RS="a*"} {print NR,$0,RT}'], "aaaxyz"),
    (['BEGIN {RS="^|$"} {print NR,$0,length(RT)}'], "abc\n"),
    (['BEGIN {RS="[["; print "unreachable"}'], ""),
    (
        ['BEGIN {RS=""; FS=":"} {print NR,NF,$1,$2,$3,$NF,"["$0"]",length(RT)}'],
        "\n\nid:17\nname:Ada\n\n\nid:23\nname:Lin\n",
    ),
    (['BEGIN {RS=""; FS="[:]"} {print NR,NF,$1,$2,$NF,length(RT)}'], "x:y\nz:w\n\nlast"),
    (['BEGIN {RS=""} {print NR,$0,length(RT)} END {print NR,length(RT)}'], "\n\n\n"),
    (['BEGIN {RS=""} {print NR,$0,length(RT)} END {print NR,length(RT)}'], "\na\n \nb\n\n\n"),
    (['{RS=""} END {print NR,$0,length(RT)}'], "first\n\n\n"),
    (['{print $0,length(RT); RT="changed"} END {print NR,RT}'], "first\nsecond\n"),
    (
        [
            '{print NR,"["$0"]","["RT"]"; if (NR==1) RS=";"; if (NR==2) RS="[0-9]+"; '
            'if (NR==3) RS=""; if (NR==4) RS="\\n"; if (NR==5) RS=":+"}'
        ],
        "first\nsecond;third012\n\nfour\nlines\n\n\nfifth\nsixth:::last",
    ),
    (['BEGIN {RS=":+"} {print length($0),length(RT)}'], "a" * 65535 + ":" * 8193 + "b"),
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
    (['{ a[$1]+=$2 } END { print a["red"],a["blue"],length(a) }'], "red 4\nblue 2\nred 3\n"),
    (["{ a[$1]++ } END { for(k in a) total+=a[k]; print total }"], "a\nb\na\nb\n"),
    (['{print length($1),toupper($1),tolower($2),substr($1,2,2),index($1,"c")}'], "abc Hi\n"),
    (["length > 3 {print length()}"], "abc\nabcdef\n"),
    (['{ printf "%s %04d %.2f%%\\n", $1, NR, $2/3 }'], "joe 7\nada 8\n"),
    (['BEGIN {printf("%d %g %s\\n",int(3.2),sqrt(16),"done")}'], ""),
    (["{sum=0; for(i=1; i<=NF; i++) sum+=$i; print sum}"], "1 2 3\n4 -2\n\n"),
    (["BEGIN {i=0; while(i<4) print ++i; print i}"], ""),
    (["BEGIN {i=4; while(i--); print i; for(i=0;i<2;i++); print i}"], ""),
    (["BEGIN {for(i=0;\ni<3;\ni++)\n print i}"], ""),
    (["BEGIN {i=2; for(;i;){print i--} print i}"], ""),
    (['{for (i=1;i<=NF;++i) {j=0; while(j++<2) s=s $i} print s,$0}'], "ab c\nd\n"),
    (['BEGIN {for(i=1;i<=2000;i++) a[i]="key-"i; print a[1],a[2000]}'], ""),
    (["{for(i=0;i<5;i++){if(NR==1) next; print i; exit 7}} END {print i,NR}"], "a\nb\nc\n"),
    (["BEGIN {for(;;i++) {if(i==6) break; if(i%2) continue; print i} print i}"], ""),
    (["BEGIN {while(++i<7) {if(i==4) break; if(i==1) continue; print i} print i}"], ""),
    (["BEGIN {do {i++; if(i<3)continue; print i} while(i<4); do j++; while(0); print j}"], ""),
    (
        ["BEGIN {for(i=0;i<3;i++){for(j=0;j<5;j++){if(j==2)break; n++} print i,j,n}}"],
        "",
    ),
    (
        ['{a[$1]++} END {for(k in a){if(k=="x")continue; n+=a[k]} print n}'],
        "x\na\na\nb\n",
    ),
    (["{for(i=0;i<4;++i){while(1){next} print i}} END{print NR,i}"], "a\nb\n"),
    (["BEGIN {break}"], ""),
    (["BEGIN {if(0)continue}"], ""),
    (["BEGIN {while() print 2}"], ""),
    (["BEGIN {for(i=0;) print 1}"], ""),
    (["BEGIN {do print 1}"], ""),
    (["BEGIN {nextfile}"], ""),
    (["END {if (0) nextfile}"], ""),
    (["BEGINFILE {next}"], ""),
    (["ENDFILE {nextfile}"], ""),
    (["BEGINFILE {print FILENAME,ARGIND,NR,FNR,NF} ENDFILE {print NR,FNR}"], "a\nb\n"),
    (["{print $0;nextfile} ENDFILE {print ARGIND,FNR}", "-", "-"], "a\nb\n"),
    (["BEGINFILE {if (ARGIND==1) nextfile} {print $0}", "-", "-"], "a\nb\n"),
    (["BEGIN {delete ARGV} {print ARGIND,FILENAME,$0}", "ignored"], "stdin\n"),
    (['BEGIN {ARGV[ARGC++]="-"} {print ARGC,ARGIND,FILENAME,$0}'], "stdin\n"),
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
        script = Path(tmp) / "select.awk"
        left, right = Path(tmp) / "left", Path(tmp) / "right"
        script.write_text("{print FILENAME,FNR,NR,key,$1}")
        left.write_text("one\ntwo\n")
        right.write_text("three\n")
        empty, missing = Path(tmp) / "empty", Path(tmp) / "missing"
        empty.touch()
        files = [str(left), str(empty), str(right)]
        extra = [
            (["-f", str(script), str(left), "key=42", str(right)], ""),
            ([
                'BEGINFILE {print "open",ARGIND,FILENAME,NR,FNR,NF,$0} '
                'ENDFILE {print "close",ARGIND,FILENAME,NR,FNR,NF,$0} END {print NR,$0}',
                *files,
            ], ""),
            (["ENDFILE {print NR,FNR,NF,$0} END {print $0}", *files[:2]], ""),
            ([
                'BEGINFILE {if (ARGIND==1) nextfile} BEGINFILE {print "again",ARGIND} '
                'ENDFILE {print ARGIND,FNR} END {print NR}', *files,
            ], ""),
            ([
                '{while(1) {print ARGIND,FNR,$0; nextfile}} {print "ignored"} '
                'ENDFILE {print "close",FNR} END {print NR}', *files,
            ], ""),
            ([
                'BEGINFILE {print ARGIND,ERRNO; if (ERRNO) nextfile} '
                'ENDFILE {print "close",ARGIND} END {print NR}',
                str(missing), str(left), tmp, str(right),
            ], ""),
            ([
                'BEGINFILE {print ARGIND,ERRNO} ENDFILE {print "close"} END {print NR}',
                str(left), str(missing),
            ], ""),
            ([
                'BEGIN {delete ARGV[2]} {print ARGIND,ARGV[ARGIND],$0; ARGV[3]=ARGV[1]} '
                'END {print ARGC,length(ARGV),(2 in ARGV)}', *files,
            ], ""),
        ]
        for action in ("BEGINFILE", "", "ENDFILE"):
            extra.append(([
                action + ' {print "exit",ARGIND,FNR; exit 7} '
                'ENDFILE {print "close"} END {print "end",NR}', *files,
            ], ""))
        extra += [
            (
                ['{print FNR,NR,"["$0"]","["RT"]"}', "RS=^o", str(left), "RS=e+", str(right)],
                "",
            ),
        ]
        for args, data in CASES + extra:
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
    print(f"oawk host matches gawk in {len(CASES) + len(extra)} cases")


if __name__ == "__main__":
    check()
