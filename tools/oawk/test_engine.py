"""Exercise the oawk interpreter directly with GNU awk as the output oracle."""

import csv
import io
import os
import random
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

# Paragraphs can start in the middle of the reader's block. Change RS again
# on the following action to make any consumed lookahead byte observable.
def paragraph_cases():
    inspect = ('BEGIN{RS=""; RT="prior"} {print NR,NF,"["$0"]",length(RT)} '
               'END {print NR,NF,length(RT)}')
    for data in ["", "\n", "\n\n", "\n\na", "\na\n", "a\n\n", "a\n\n\n",
                 "a\n b\n\nc", "a\n\nb\n", "a\r\n\r\nb", "a\n\n\nb\n\n\n\n"]:
        yield [inspect], data
    for width in [4095, 4096, 65533, 65534, 65535, 65536, 65537, 150000]:
        for delimiter in [";", "[;]+"]:
            yield [
                '{print NR,NF,length($0),length(RT),substr($0,1,6);'
                ' if (NR==1) RS=""; if (NR==2) RS="' + delimiter + '"}'
            ], "a\n" + "b" * width + "\n\n\nkeep;last"
    yield [inspect], "\n" * 65536 + "a\nq" + "\n" * 70000 + "tail\n"
    yield [inspect], "a\nb\n\nc\n\n\n" * 1000


# CSV parsing keeps a quoted $0, decodes each field and treats multiline
# fields as a single record, even when the CSV ends with an open quote.
def csv_cases():
    inspect = ('{print NR,NF,length(RT),"["$0"]"; for(i=1;i<=NF;i++) print i,"["$i"]"} '
               'END {print NR,NF,length(RT)}')
    for data in [
        "", "\n\n", "\r\n", ",", ",,\n", '"",\n', ',"",a,\r\n',
        '"a,b",c,"quote ""quoted""",\n', '"a,b","c\r\nd",e\r\nz\r',
        'word"one,two",q\n', ' "a,b",b\n', '"a,b" ,b\n',
        '"a" "x",b\n', '"a""b", c\n', '"a\rb",x\n', 'a\r\r\n',
        'a,"unterminated\nnext,line\n', 'a,"x\r\nend\r\n', '"', '"\n',
        'a,"b"""', 'a,"b""', 'one\n\r',
    ]:
        yield ["--csv", inspect], data
    for quote in [csv.QUOTE_ALL, csv.QUOTE_MINIMAL]:
        rng = random.Random(230)
        cells = ["", " ", "a", "7", "000", "b,bb", "8.20", "\r", "\n", "a\nb",
                 "\n\n", "\r\n", '""', 'x"y', '"', "abc\r\ndef", "a\rb", " xx ", "é"]
        stream = io.StringIO(newline="")
        csv.writer(stream, quoting=quote).writerows(
            rng.choices(cells, k=rng.randrange(10)) for _ in range(300)
        )
        yield ["-k", inspect], stream.getvalue()
    data = '"001",w\r\n"abc,def","ghi\njkl",9\n'
    for options in [["--csv"], ["-F", ":", "-k"], ["-k", "-F", ":"],
                    ["-v", "RS=[[", "--csv"], ["--csv", "-k"]]:
        yield [*options, 'BEGIN{print FS,length(RS),("CSV" in PROCINFO),PROCINFO["CSV"],'
               'PROCINFO["FS"]} {print NF,$1,$2,$3; n=split($0,a); k=split($0,b,",");'
               'print n,a[1],a[2],a[3]; print k,b[1],b[2],b[3]}'], data
    yield ["-k", '{print ($1==1),($1=="1");$1=$1;print NF,$0;$0=$0;print NF,$0}'], data
    yield ["--csv", 'BEGIN{FS=":";RS="--"}{print NR,length(RS),FS,NF,$1,$2}'], data
    yield ["-k", '{total+=$3} END{print NR,NF,total,$1,$2,$3}'], (
        'a,"b,b","007"\r\n"abc,def","ghi\njkl",9\n' * 2000
    )
    for width in [4094, 65534, 65535, 65536, 65537, 150000]:
        yield ["-k", '{print NR,NF,length($1),length($0),$2,length(RT)}'], (
            '"' + "a" * width + '""b\r\nc",tail\r\nz,1'
        )


# Exercise numeric and string reads of the same inputs, including the field
# immediately before a separator that could itself continue a number.
FIELD_CASES = [
    (['BEGIN{OFS="/"} {i=2; x=$(i++)++; print i,x,$2,$3,$0}'], "x 004 z\ny -5\n"),
    (['{$2=1/3; print $2,$0,($2==1/3),($2<0.4); $2*=3; print $2,($2==1)}'], "a 003\n"),
    (['{$0=1/3; print $0,NF,($0==1/3),($1==1/3),($0<0.4)}'], "data\n"),
    (['{$3=$2;print ($3==4),$0,$3}'], "a 003\nb -1\nc 004\n"),
    (['{$2=123; print sub(/2/,"4",$2),$2,$0}'], "a 003\n"),
    (['BEGIN{$1++; print NF,$1,$0}'], ""),
    *[
        (['BEGIN{OFS="/"} {i=2; x=' + expr + '; print i,x,$1,$2,$3,NF,$0,($2<10),($2?1:0)}'],
         "x 004 z\ny -5\nxy -1\nabc\n\n")
        for expr in ["$1++", "++$1", "$0++", "--$0", "$(i++)++", "++$(i++)", "$i++",
                     "++$i", "$10++", "--$10", "$2--", "--$2", "$(++i)++"]
    ],
    (
        ["-F", ",", '{a+=$2; b-=$1; c+=($1+$2)*$3; print a,b,c,$1,$2,$3,NF} '
         'END {print a,b,c,$0,$NF}'],
        "1,0042,2\n-3,+.5e2,0.3\n,  -2.75kg,5e+\n4,1e-2,-.2\n0,,\n\n"
        "7,word,6\n2,  +7  ,2.5\n-0,00,-0.0\n+12junk,-9.1e+2ms",
    ),
    (
        ["-F", "|", '{amount += $2; printf "%.17g %s %.17g\\n",amount,$2,$2+0}'],
        "a|999999999999999|x\nb|1000000000000000|x\nc|9007199254740993|x\n"
        "d|-9007199254740992|x\ne|18446744073709551616|x\nf|1.7976931348623157e308|x\n"
        "g|2.2250738585072014e-308|x\nh|4.94e-324|x\ni|1e-400|x\nj|" + "0" * 5000 + "07|x",
    ),
    (
        ["-F", ".", '{n+=$1; t+=$2; print n,t,NF,"["$1"]","["$2"]",$0}'],
        "12.34.5\n.75\n-7.22\n5..\n...\n\n8",
    ),
    (["-F", "e", "{s+=$1; t+=$2; print s,t,NF,$0}"], "1e3e2\n-2.5e+2e3\n e42\n3ee4\ne"),
    (["-F", "1", "{a+=$1; b+=$2; print a,b,NF,$NF}"], "2314510\n1191\n-0123\n5.6123\n1\n"),
    (
        ["-F", ":", "-v", "sum=0002", '{i=2; sum+=$(i++); grp[$1]+=$i; '
         'print sum,i,grp[$1],$2,($2==2),($2=="2"),($2?1:0),$0}'],
        "a:002:4\na:00:6\nb:2x:03\nb::7\nc\n",
    ),
    (
        ["-F", ",", 'BEGIN {OFS="|"} {before=$1; n+=$2; $2+=3; $5=$1; print NF,$0,before; '
         'NF=2; print NF,$0,$3; NF+=2; $NF="new"; print NF,$0,n} END {print NF,$0}'],
        "A,007,unused,tail\nB,2\nC\n\n",
    ),
    (
        ["-F", ",", 'BEGIN {OFS=":"} {s+=$2; for(i=1;i<=NF;i++) {x=$i; $i="[" x "]"} '
         'print NF,$0,$1,$NF; sub(/a/,"A",$1); print $0} END {print s,$0}'],
        "a,2,c,d\nb,3,,\n,,a\n",
    ),
    (
        ["-F", ",", '{a+=$2; FS=":"; print $1,$3,NF,$0; $0=$0; print NF,$1,$2; '
         'FS=","; sub(/:/,","); print NF,$1,$2,$3,$0} END {print a}'],
        "x,4,y:z\nx,-7,a:b:c\n",
    ),
    (
        ["-F", ",", 'NR==1 {FS="::"} NR==2 {FS=" "} NR==3 {FS=""} NR==4 {FS=","} '
         '{sum+=$2; print NR,NF,$1,$2,$NF,$0} END {print sum}'],
        "a,2,c\na::3::c\n  a\t 4   c   \na5c\na,6,c\n",
    ),
    (
        ["-F", ",", 'NR==1 {RS=";"} NR==2 {RS="[0-9]+"} NR==3 {RS=""} NR==4 {RS="\\n"} '
         '{s+=$2; print NR,NF,"["RT"]",$1,$2,$NF,$0} END {print s}'],
        "a,2,x\nb,3,y;c,4,z123\nd,5\nx,y\n\nlast,6\n",
    ),
    (
        ["-F", ",", '{s+=$2; if(NR==1) {prev=$0; key=$1; saved=$2; next} '
         'print prev,key,saved,s,$NF,NF; exit 7} END {print s,NR,FNR,$0,$1,$NF}'],
        "old,0007,x\nnew,4,y,z\nignored,9\n",
    ),
    (
        ["-F", ",", 'BEGIN {x=9} {x+=$2; x-=2; x*=3; x/=2; x%=11; x^=2; '
         'print NR,FNR,length(RT),x,(y+=$2),y; x=$1; NR="10"; FNR="20"; RT="changed"} '
         'END {print NR,FNR,RT}'],
        "2,3,a\n7,4,b\n5,8\n",
    ),
    (
        ["-F", ",", 'BEGIN {OFS=":"} {s+=$2; NF++; print NF,$0; NF--; print NF,$0,s; '
         'for(i=1;i<=3;i++) {$0="r," i "," $1; t+=$2} print t,$0,NF,$3}'],
        "abc,2,x\nother,7\n\n",
    ),
    (
        ["-F", ",", 'NR%2 {s+=$3; next} {s-=$2; print s,$1,$3,$1,$0} '
         'END {print NR,NF,$1,$NF,$2,s,length($0)}'],
        "a,1,3," + "x," * 10000 + "last\nb,4,5\nc,6,7,last",
    ),
]


def update_cases():
    # The same actions run record by record on pipes and in blocks on files.
    # Include short tails, empty records, repeated writes and changing signs.
    yield (
        ["-F", "|", "-v", "debt=009.5", "{debt-=$4; ++n; debt+=$2} {debt=debt+$6; credit+=$1; k--} "
         'END {print debt,credit,n,k,NR,FNR,NF,$1,$4,$NF,$0,length(RT)}'],
        ("3|+4|a|.125kg|b|7\n-2||x|-1.25e1||005\n1|0|x\n\n" * 3000) + "8|4|z|2||",
    )
    yield (
        ["-F", ",", 'BEGIN {x=9} {x*=$1; x/=$2; x^=$3; x%=17; x+=0.125; --n} '
         'END {printf "%.17g %d %s\\n", x,n,$0}'],
        "1,2,1\n2,3,2\n4,1,1\n" * 10,
    )
    yield (
        ["-F", ",", '{a+=$1; b+=$2; c+=$99} END {printf "%.17g %.17g %g\\n",a,b,c; print NF,$0}'],
        ("9007199254740992,1.23456e7\n1,2e-10\n-9007199254740992,-1.23456e7\n" * 53)
        + "999999999999999,000000000000000023\n-9007199254740993,1e-320\n",
    )
    yield (
        ["-F", ":", "-v", "RS=;", '{a+=$0; b-=$2; c+=$5} '
         'ENDFILE {print a,b,c,NR,FNR,NF,"["RT"]",$NF,$0} END {$2="changed"; print NF,$0}'],
        "1:2:3:4:5;;.1:-.7:8;4:5;1.2e3:4:5:6:7;" * 23,
    )
    yield (
        ["-F", ":", "-v", "RS=:", '{a+=$1; b+=$2} END {print a,b,NR,NF,$0,RT}'],
        "12::34:1e3:56:0:" * 32,
    )
    yield (
        ["-F", ",", '{n+=$2} {n/=$1} END {print "unreachable"}'],
        "1,4\n" * 27 + "0,7\n" + "5,6\n" * 19,
    )
    # The first record establishes scalar types. Cover failures before a
    # block starts and a nonnumeric seed restored between files separately.
    yield (["-F", ",", 'BEGIN {a[1]=2} {a+=$2} END {print 9}'], "1,2\n" * 50)
    yield (["-F", ",", 'END {print NR,FNR,NF,$1,$NF,$0,length(RT)}'], "a,,z\n" * 512)
    # A single unsupported statement, pattern or special variable write
    # anywhere in the phase must keep the ordinary interpreter semantics.
    yield (["-F", ",", '{s+=$2} NR%3 {s-=$1} END {print s,NR,$0}'], "4,5\n" * 83)
    yield (["-F", ",", '{s+=$2; $1=s; t+=$1} END {print s,t,$0}'], "1,2\n" * 52)
    yield (["-F", ",", '{s+=$2; NR+=2; FNR++} END {print s,NR,FNR,$0}'], "7,3\n" * 77)
    yield (["-F", ",", '{s+=$2; NF-=1; RT+=1} END {print s,NF,RT,$0}'], "7,3,z\n" * 40)
    yield (["-F", ",", '{s+=$2; FS+=1} END {print s,FS,NF,$0}'], "7,3\n" * 43)
    yield (["-F", ",", '{s+=$2; RS+=1} END {print s,RS,NR,$0}'], "7,3\n" + "7,31" * 50)

    # Make the record terminator land at every bit position in a 64-byte
    # window, then cross one or more input block boundaries.
    for width in (*range(1, 66), 90, 65535, 65536, 65537):
        yield (
            ["-F", ",", '{total+=$2; first+=$1} END {print first,total,NR,NF,$0,length(RT)}'],
            "head,1\n" + "x" * (width - 1) + "\n" + "2,07,4\n" * 93 + "3,001.5,tail\n",
        )
    rng = random.Random(137)
    numbers = ["", "0", "007", "+.5", "000000000000000012", "-03", " 7 ", "23kg", "5e+", "1e-4"]
    for fs in [".", "1", "e", "+", "-", "/", ",", "\t", " ", "::", ""]:
        data = "\n".join(fs.join(rng.choices(numbers, k=rng.randrange(10))) for _ in range(200))
        yield (
            ["-F", fs, '{x+=$3; y-=$7; z=z+$2; w+=$1} END {printf "%.17g %.17g %.17g %.17g\\n",x,y,z,w; '
             'print NR,NF,$1,$NF,$0}'],
            data,
        )


def number_cases():
    data = "\n".join([
        "0123", "08", "0129", "078", "018abc", "012abc", "00", "0008", "0x", "0x0",
        "0x10", "0x1.1p5", "+0x10", "-0x2", "-010", "+010", " 010", " 010 ", "0x2  ",
        "0xffZ", "0Xabc", "010.5", "010e2", "007.9", "0116junk", "012e", "0x12p4",
        "-0x0A", "NaN", "+Infinity", "+Inf", "+NaN", "-NaN", "-0", "0e10", "09999",
        "+nan(x)", "012080", "012\txyz", " 0x10", " 0Xfe", " 012abc", "+INF", "-iNf",
        "-Infinity", "  +Infinity  ", "0x100", "099", "010", "0x01", "12.0kg", "-90e2",
        "0e999", "1e999", "-1e999", "-0x2", "-3e", "+.2", "  +nan  ", "+nan(0)",
    ])
    for options in [[], ["-n"], ["--non-decimal-data"]]:
        yield [*options, '{print $0+0,strtonum($0),strtonum($0 ""),($0<10),($0>10),'
               '($0==0),($0?1:0)}'], data
        yield [*options, r'{printf "%g / %f / %s / %d / %X\n",$0+0,$0+0,$0+0,$0+0,$0+0}'], data
        yield [*options, "-F", ",", '{s+=$2} END{print NR,s,$2}'], (
            "a,0x10\nb,010\nc,-0x10\nd,023\ne,0x12p4\nf,0XfF\ng,08\n" * 1000
        )
    yield ['BEGIN{print 010,0x20,0Xf,0707,08,0.2,010e2,strtonum("0011")}'], ""
    yield ['BEGIN{a["0x10"]=9;a["10"]=3;a["1"]=0; PROCINFO["sorted_in"]="@ind_num_desc";'
           'for(k in a)print k}'], ""
    yield [r'{printf "[%d][%i][%u][%x][%o][%010d]\n",$1,$1,$1,$1,$1,$1}'], "\n".join([
        "0", "-1", "2147483647", "2147483648", "4294967296", "999999999999",
        "9223372036854774784", "9223372036854775808", "-9223372036854775808",
        "18446744073709551616", "-18446744073709551616", "1e30", "-1e30",
        "1.99", "-1.99", "+inf", "-nan",
    ])


def sort_cases():
    build = (
        'a["z"]=7; a["y"]=7; a["a"]="10"; a["5"]=2; a["02"]=0; a["2"]="3";'
        'a["4"]="abc"; a["q"]="def"; a["8"]="003"; a["-1"]="3"; a["0"]="01";'
        'a["003foo"]=7; a["y4"]="2e+2"; a["12"]=u;'
    )
    for field in ["ind_str", "ind_num", "val_str", "val_num", "val_type"]:
        for direction in ["asc", "desc"]:
            order = f"@{field}_{direction}"
            yield ['BEGIN{' + build + 'PROCINFO["sorted_in"]="' + order + '";'
                   'for(i in a) print i,a[i]}'], ""
            yield ['{a[$1]=$2} END{PROCINFO["sorted_in"]="' + order + '";'
                   'for(i in a) print i,a[i]}'], "z 03\na 3\nb 3.0\n8 3\n9 0003\ny +3\n"
            for fn in ["asort", "asorti"]:
                for dest in ["a", "d"]:
                    yield ['BEGIN{' + build + 'd["old"]=1; n=' + fn + '(a,' + dest + ',"'
                           + order + '");print n,length(' + dest + '),length(a);'
                           'for(i=1;i<=n;i++) print i,' + dest + '[i]}'], ""
    for fn in ["asort", "asorti"]:
        yield ['BEGIN{' + build + 'n=' + fn + '(a);for(i=1;i<=n;i++)print a[i]}'], ""
        yield ['BEGIN{d[1]=3;print ' + fn + '(a,d),length(d)}'], ""
        yield ['BEGIN{print ' + fn + '(a,d,"@missing")}'], ""
        yield ['BEGIN{a="scalar";print ' + fn + '(a)}'], ""
    for statement in [
        'delete a', 'delete a[k]', 'split("a:b:c",a,":")', 'a["extra"]=7', 'a[k]++',
        'asort(a)', 'PROCINFO["sorted_in"]="@val_type_asc"',
    ]:
        yield ['BEGIN{' + build + 'PROCINFO["sorted_in"]="@ind_str_desc";'
               'for(k in a){print k;' + statement + '}}'], ""
    yield ['BEGIN{PROCINFO["sorted_in"]="@missing";a[1]=1;for(k in a)print k}'], ""
    yield ['BEGIN{PROCINFO["sorted_in"]="@missing";for(k in a)print k}'], ""
    yield ['BEGIN{for(i=1;i<=2000;i++) a[i]=i%173; PROCINFO["sorted_in"]="@val_num_desc";'
           'for(k in a) print k,a[k]}'], ""


def nested_cases():
    yield ['{a[$1][$2]+=$3} END {PROCINFO["sorted_in"]="@ind_str_asc";'
           'for (i in a) for (j in a[i]) print i,j,a[i][j]}'], (
        "b new 4\na old 7\nb old 5\na old 11\nb new -1\n"
    )
    yield ['{print typeof($1),typeof($2),typeof($1+0),typeof($1 ""),typeof(NF)}'], (
        "002 x\n+3.5 2e+7\n-34.0 seven\nwrong 2foo\n\n123\n"
    )
    yield ['BEGIN{print typeof($0),typeof($1)} {x=$2;print typeof(x),(x==0),(x=="");'
           '$4=7;print typeof($2),($2==0),($2==""),typeof($4),typeof($0)}'], "first\n"
    for stmt in [
        'print typeof(a),isarray(a),length(a),typeof(a)',
        'print isarray(a[1]),typeof(a[1]),(1 in a),length(a)',
        'print typeof(a[1]),length(a[1]),typeof(a[1]); a[1][3]=3; print typeof(a[1])',
        'print typeof(x),typeof(3),typeof("3"),typeof(1==2),typeof(++x)',
        'a[1]=x; print typeof(a[1]),typeof(x),typeof(y),(y==0),typeof(y)',
        'print isarray(++i),isarray(""),typeof(++i),i',
        'i=1; a[i++][i++]=3;print i,a[1][2]',
        'a[1,2][3,4][5]="ok";print a[1 SUBSEP 2][3 SUBSEP 4][5],length(a)',
        'a[2][2]=4;a[2][3]=5;a[3][2]=6;print a[2][2]++,++a[2][3],a[3][2]',
        'delete a[1][2];print length(a),(1 in a)',
        'print (2 in a[1]),length(a),(1 in a),isarray(a[1])',
        'a[1][2]=3;delete a[1][2];print length(a),length(a[1]),isarray(a[1])',
        'a[1][2][3]="abc";delete a[1][2][3];delete a[1];a[1]=7;print a[1]',
        'a[1][2][3]="abc";delete a;print length(a);a[1][2]=12;print a[1][2]',
        'a[1][2]=3;delete a[1][3];print length(a[1])',
        'a[1][2]=3;a[1][3]=4;for(k in a[1]){delete a[1];print k}',
        'a[1][2]=3;a[1][3]=4;for(k in a[1]){delete a;print k}',
        'print split("a,b",a[1],",",a[2]);print length(a),a[1][1],a[1][2],a[2][1]',
        'a[1][2]="abc";print split(a[1][2],a[1],"");print a[1][2]',
        'a[1][2]="abc";print a[1][2] split("a,b",a,",")',
        'a[1][2]="a1";print match(a[1][2],/([0-9])/,a[1]);print a[1][1]',
        'a[1][2]="abc";print gsub(/[ab]/,"-",a[1][2]),a[1][2]',
        'print match("a1",/([0-9])/,a[1]);print a[1][1],a[1][1,"start"]',
        'a[1][2]=3;asort(a,b);b[1][2]=4;print a[1][2],b[1][2]',
        'a[1][2][3]="abc";asort(a);print a[1][2][3]',
        'a[1][2]="z";a[1][3]="a";print asort(a[1],a[2]),a[2][1],a[2][2]',
        'a[1][2]="z";a[1][3]="a";print asorti(a[1],a[2]),a[2][1],a[2][2]',
        'a[1][2]=3;delete a[1][2];print asort(a),isarray(a[1]),length(a[1])',
        'a[1]=7;a[1][2]=3', 'a[1][2]=3;print a[1]', 'a[1][2]=3;a[1]=7',
        'a[1][2]=3;print asort(a,a[1])', 'a[1][2]=3;print asorti(a[1],a)',
        'print split("a,b",a[1],",",a)', 'print split("a,b",a,",",a[1])',
    ]:
        yield ['BEGIN{' + stmt + '}'], ""
    build = 'a["foo"][1]=8;a["bar"][1]=3;a["z"]=0;a["w"]="A";'
    for field in ["ind_str", "val_str", "val_num", "val_type"]:
        for direction in ["asc", "desc"]:
            order = f"@{field}_{direction}"
            yield ['BEGIN{' + build + 'PROCINFO["sorted_in"]="' + order + '";'
                   'for(k in a) print k,typeof(a[k])}'], ""
            for dest in ["a", "b"]:
                yield ['BEGIN{' + build + 'n=asort(a,' + dest + ',"' + order + '");'
                       'for(i=1;i<=n;i++)print isarray(' + dest + '[i])?'
                       + dest + '[i][1]:' + dest + '[i]}'], ""


def utf8_cases():
    rng = random.Random(81)
    chars = "aéÀİßKıΔΦки猫字हिन्दी🌏🪐⚡️"
    rows = ["abéc😀d", "", "𐍈AAKıİ 汉字喵 éßцफ世界αβγ", "hello", "Cafe\u0301"]
    rows += ["".join(rng.choices(chars, k=n)) for n in range(1, 32)]
    data = "\n".join(rows) + "\n"
    for options in [[], ["-b"], ["--characters-as-bytes"]]:
        for script in [
            '{print length(),length($1),index($0,"d"),index($0,"字"),substr($0,4,2)}',
            '{print toupper($0),tolower($0),toupper(tolower($0))}',
            '{for(i=-2; i<=length()+1; i++) print substr($0,i),substr($0,i,3),substr($0,i,-1)}',
            '{print match($0,/(é).(😀)/,a),RSTART,RLENGTH,a[1,"start"],a[1,"length"],'
            'a[2,"start"],a[2,"length"]}',
            '{print match($0,/(.)(.+)$/,a),a[0],a[0,"start"],a[2,"start"],a[2,"length"]}',
            '{print split($0,b,"",s),b[3],b[5],length(s)}',
            'BEGIN{FS=""}{print NF,$1,$2,$NF}',
            '{print gsub(/./,"&"),$0}',
            '{s=$0;print gsub(//,".",s),s;print gensub(//,"!","g",$0)}',
            '{print match($0,/[[:alpha:]]+/),RSTART,RLENGTH}',
            '{printf "[%6.3s][%-4.2s][%c][%3c]\\n",$0,$0,$0,233}',
            '{print sprintf("[%4s][%.1s][%-4c]",$1,$0,128511)}',
            'BEGIN{printf "%cafter %c %c %04d\\n",0,"",-1,8}',
        ]:
            yield [*options, script], data
        yield [*options, "-k", '{print length($1),toupper($1),substr($2,2)}'], (
            '"Café,旅","𝄞🌏"\r\n"one\r\ntwo",aé\n'
        )
        yield [*options, "-F", "猫", '{print NF,$1,$2,$3}'], "a猫b猫c\n猫猫d\n"
        yield [*options, 'BEGIN{RS="猫+"}{print length($0),length(RT),$0}'], "α猫β猫猫γ"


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
        rows = Path(tmp) / "rows"
        rows.write_text("a,02:5\nb,3:4\n")
        grouped = Path(tmp) / "grouped"
        grouped.write_text("x,2:5\ny,3:4\n" * 127)
        files = [str(left), str(empty), str(right)]
        extra = [
            (["-f", str(script), str(left), "key=42", str(right)], ""),
            (["-e", 'BEGIN{print "start"}', "-f", str(script), "-e", "END{print NR}",
              str(left), "key=42", str(right)], ""),
            (["-e", "BEGIN{n=2}", "-e", "{n+=$1}", "-e", "END{print n}"], "3\n5\n"),
            (["-e", "{print", "-e", "}"], "invalid\n"),
            (["-e", 'BEGIN{print ARGC,ARGV[1],ARGV[2],ARGV[3];exit}', "-E", str(script),
              "--", "-v", "key=42"], ""),
            (["-v", "key=1", "-E", str(script), str(right), "key=42"], ""),
            (["-E", str(script), str(left), str(right)], ""),
            (["-E", str(script)], "stdin\n"),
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
            (
                ["-F", ",", '{balance+=$2; print balance,NR,FNR} '
                 'END {print NR,FNR,NF,balance,$1,$2,$NF,$0}',
                 "balance=12", str(rows), "FS=:", "balance=003", str(rows), "FS=,", str(empty)],
                "",
            ),
            (
                ["-F", ",", '{balance+=$2; seen++} '
                 'ENDFILE {print ARGIND,FNR,NR,NF,balance,seen,$0,$1,$2,length(RT)} '
                 'END {print balance,seen,$1,$2,$0}', "balance=003", str(grouped), "FS=:",
                 "balance=12kg", str(grouped), "FS=,", str(empty)],
                "",
            ),
            (
                ["-F", ",", '{total+=$2} ENDFILE {FS=":"; print NR,NF,total,$1,$2,$0; '
                 '$0=$0; print NF,$1,$2} END {print NR,FNR,NF,total,$0}', str(grouped)],
                "",
            ),
        ]
        # Test both redirected streams and real files. The latter exercise
        # the block reader, including separator changes with pending bytes.
        records = FIELD_CASES + list(update_cases()) + list(csv_cases()) + list(paragraph_cases())
        records.extend(number_cases())
        for index, (args, data) in enumerate(records):
            path = Path(tmp) / f"fields-{index}"
            path.write_text(data)
            extra.append(([*args, str(path)], ""))
        for width in (65535, 65536, 65537, 150000):
            path = Path(tmp) / f"width-{width}"
            path.write_text("a,3," + "x" * (width - 5) + "\nb,4,y\nc,5," + "z" * width)
            extra.append((["-F", ",", '{s+=$2; print NR,NF,$1,length($3),length(RT)} '
                           'END {print s,length($0),$1,$2,length($NF)}', str(path), str(empty)], ""))
        cases = [("C", args, data) for args, data in CASES + records + extra]
        cases.extend(("C", args, data) for args, data in sort_cases())
        cases.extend(("C", args, data) for args, data in nested_cases())
        cases.extend(("C.utf8", args, data) for args, data in utf8_cases())
        for locale, args, data in cases:
            replies = []
            for command in ("gawk", exe):
                result = subprocess.run(
                    [command, *args],
                    input=data.encode(),
                    capture_output=True,
                    timeout=5,
                    check=False,
                    env=dict(os.environ, LC_ALL=locale),
                )
                if b"Sanitizer" in result.stderr or b"runtime error:" in result.stderr:
                    raise AssertionError(result.stderr.decode())
                replies.append((result.returncode, result.stdout))
            if replies[0] != replies[1]:
                raise AssertionError((locale, args, replies, result.stderr))
    print(f"oawk host matches gawk in {len(cases)} cases")


if __name__ == "__main__":
    check()
