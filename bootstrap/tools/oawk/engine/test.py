"""Differential checks for the freestanding Oil AWK interpreter.

Pass the built oawk command after the script, including a QEMU runner when
cross-testing. Inputs are generated deterministically. GNU awk is a test
oracle only. The production executable runs with an empty search path.
"""
import csv
import io
import itertools
import os
from pathlib import Path
import random
import shutil
import subprocess
import sys


def rows(lines):
    return ("\n".join(lines) + "\n").encode()


def expressions(rng):
    data = rows(f"{rng.randrange(-45, 46):04} {rng.randrange(1, 45):03} word" for _ in range(90))
    for expression in [
        '2^3^2, (2^3)^2, -3^2, 2^-3, (-3)^2',
        'x=y=$1, x+=2*$2, y-=$2, x/=2, y^=2, y%=5, x, y',
        'x=$1, x++, ++x, x--, --x, x',
        '($1 == 2), ($1 == "2"), ($1 < 10), ($1 < "10")',
        '"[" $1 "]", "x" $1 + $2 "!", $1 $2 + $1',
        'i=2, x=$(i++)++, i, x, $2, $3, $0',
        '($1 ? $2/$1 : ($2 ? "undefined" : "empty"))',
        '($1 && 100/$1), ($1 || ++n), n+0',
        'a[$1,$2]++, a[$1,$2], ++a[$1,$2], length(a)',
        'int($1/$2), $1%$2, $1-int($1/$2)*$2',
        'length($1), length(), length($4), index($3,"or"), substr($3,0,2)',
        'toupper($3), tolower("ABC"), substr($3,2), index($0,"")',
    ]:
        yield ["{print " + expression + "}"], data

    for _ in range(25):
        parts = [rng.choice(["$1", "$2", "NR", "($2-3)", "int($1/3)", "-7", "2^3"]) for _ in range(4)]
        expression = parts[0] + "".join(rng.choice([" + ", " * ", " - "]) + a for a in parts[1:])
        yield ["{print " + expression + "}"], data


def edited_fields():
    data = b"alpha 7\nbravo 004\ncharlie 125\n"
    for action in [
        '$2=1/3; print $2,$0,($2==1/3),($2<0.4); $2*=3; print $2,($2==1)',
        '$0=1/3; print $0,NF,($0==1/3),($1==1/3),($0<0.4)',
        '$1=1/3; $2="007"; print ($2==7),($1==1/3); NF=1; print $1*3,$0',
        'if(NR==1) $2=1/3; print $2,$2*3,($2==1/3)',
        '$2=1/3; NF=1; NF=3; print $2,$0,$2+0',
        '$2=1/3; $0=$0; print $2,$0,($2==1/3)',
    ]:
        yield ["{" + action + "}"], data


def grouped_updates():
    # Include distinct numeric spellings, embedded NULs, missing fields,
    # numeric prefixes and cancellation beyond the exact integer range.
    data = (b"01 3\n1 -4\n1.0 5.5\n01 1e2\n\ta\0b 2kg\na\0c -3.25\n"
            b"x\n \t\nx 9007199254740992\nx 1\nx -9007199254740992\n01 +.25")
    for script in [
        '{a[$1]+=$2; n[$1]++; print $1,a[$1],n[$1],length(a)}',
        '{a[$2]-=$1; ++n[$2]; print a[$2],n[$2],length(a)}',
        '{a[$1]="12cats"; a[$1]+=$2; print typeof(a[$1]),a[$1];'
        ' delete a[$1]; print length(a); a[$2]="reused"; delete a[$2]}',
        '{a[$0]++; a[$(1)]++; print a[$0],a[$1],a[$1]++,--a[$1]}',
        '{a[$1][$2]++; a[$1][$2]+=$2; print a[$1][$2],length(a[$1])}',
        '{b[$1,$2]+=$2; i=1; b[$(i++),$i]++; print i,b[$1,$2]}',
        '{if ($1 !~ /^x/) a[$1]++; if ($2 ~ /^$/) --a[$1]; print a[$1]}',
        'BEGIN{CONVFMT="%.3g"} {$1=1/3; $2=1/7; a[$1]+=$2;'
        ' print a["0.333"],a[$1]*7,($1 ~ /^0/),NF}',
        '{$2="007"; a[$2]++; $2=7; a[$2]+=2; print a["007"],a["7"]}',
        '{x+=$2; x-=1; ++x; y--; ++y; print x,y,typeof(x)}',
    ]:
        yield [script], data
    for op in ["+=", "-=", "*=", "/=", "%=", "^="]:
        yield ['{a[$1]=3; a[$1]' + op + '$2; x=3; x' + op + '2; print a[$1],x}'], rows(["A 2", "B 3"])
    yield ['{a[$(1.9)]+=$0x2; print a[$1],$1,$2}'], rows(["x 3", "x 7", "y 1"])
    # Builtins still require the usual assignment side effects.
    yield ['{NF-=1; NR+=1; ++FNR; print NR,FNR,NF,$0}'], rows(["x 3 4", "x 7 8", "y 1 2"])
    yield ['-F,', '{a[$1]+=$2; print a[$1],length(a)}'], b",2\n01,1\n,7\n1,5\nx,\n"
    yield ['--csv', '{a[$1]+=$2; print a[$1],length(a)}'], b'"a,b",2\n"a,b",3\n"c\nd",4\n'


def lookup_collisions():
    # These equal-length suffixes have the same polynomial hash mod 8192
    # for any owner and common prefix. Exercise every chain position, a
    # miss, removal from the middle, and reuse under a different owner.
    keys = [b"oqf", b"pko", b"qex", b"xzz"]
    for prefix in [b"", b"A" * 128 + b"\x00\xff"]:
        data = b"".join(prefix + k + b"\n" for k in keys + keys[::-1] + keys)
        yield ['BEGIN{IGNORECASE=1} {'
               'print ($1 in a),($1 in b); a[$1]+=NR; b[toupper($1)]++; '
               'print a[$1],b[toupper($1)],(toupper($1) in a),length(a); '
               'if (NR==6 || NR==7) {delete a[$1]; b[$1]=NR} '
               'print ($1 in a),($1 in b),length(a),length(b)}'], data


def partial_fields():
    data = b" \talpha  1\t2  3  \n\tbeta  4 5 6\n\n  \t\nlast\t7 8 9"
    for script in [
        '{print $1,$3,$2,NF,$NF,$8,$0}',
        '{k=$1; FS=","; print k,$2,NF,$NF; FS=" "}',
        '{k=$1; FPAT="[0-9]+"; print k,$2,NF; $0=$0; print $1,NF; FS=" "}',
        '{k=$1; $2=42; print k,$0,NF,$NF}',
        '{k=$1; NF=3; print k,$0,NF,$NF}',
        '{k=$1; sub(/missing/,"x",$7); print k,$2,$4,$7,NF,$0}',
        '{k=$1; $0="new 12 23"; a[$1]+=$2; print k,$1,a[$1],$3,NF}',
        '{a[$1]++} END {print $2,$1,NF,$NF,$0}',
        '{if ($1 ~ /^a/) $2=7; if ($2 !~ /^7$/) print $1,$2,NF}',
    ]:
        yield [script], data
    # Keep the final row available across compaction, page breaks and EOF.
    for n in [4095, 4096, 8193]:
        yield ['{a[$1]++} END{print NR,a["key"],$2,$3,NF,$NF}'], (
            b"skip 1 2\n" * 600 + b"key" + b" " * n + b"value third last\n"
        )


def types():
    for script in [
        'BEGIN{print typeof(x),isarray(x),typeof(x);v=x; print typeof(v),typeof(x)}',
        'BEGIN{print isarray(a[1]),typeof(a[1]),typeof(a),isarray(a),length(a)}',
        'BEGIN{print typeof(1),typeof("3"),typeof(1<2),typeof(123 ""),typeof(++n),n}',
        'BEGIN{print PROCINFO["FS"],typeof(ARGV),typeof(ARGC),OFMT,CONVFMT,RLENGTH,RSTART}',
        '{print typeof($0),typeof($1),typeof($2),typeof($3),($3==0),($3=="")}',
        '{$1=1/3; $2="123";print typeof($1),typeof($2),typeof($0),typeof(NF)}',
        '{split($0,a);print typeof(a),typeof(a[1]),typeof(a[2]),length(a)}',
    ]:
        yield [script], b"0007 x\n2\n\nfoo 1.5\n"


def numbers(rng):
    data = rows(f"{rng.randrange(10**8)} {rng.randrange(1, 25)} {rng.randrange(2**29)}" for _ in range(120))
    yield ["{print and($1,$3),or($1,$2,$3),xor($1,$3,$2,$1)}"], data
    yield ["{print lshift($1,$2),rshift($3,$2),compl($1)}"], data
    yield ["BEGIN{print 010,0077,0xFa,0Xb,08,010e2,000.25}"], b""
    yield ['BEGIN{print strtonum("0x13"),strtonum("010"),strtonum("0x1.8p2"),strtonum("4.23")}'], b""
    yield ['{print strtonum($1),strtonum($1 "")}'], b"0123\n045\n08\n0xff\n1.2e3\n"


def composite_keys():
    data = rows(["red 003", "red 3", "blue 003", "red 003", "blue 003"])
    for script in [
        '{if (($1,$2) in seen) print NR, seen[$1,$2]; seen[$1,$2]=NR} END{print length(seen)}',
        '{a[$1,$2,NR]=1; print ($1,$2,NR) in a, ($1,$2,NR-1) in a, length(a)}',
        'BEGIN{a[0,1]="ok"; print ((i++,i++) in a),i; delete a[0,1]; print ((0,1) in a),length(a)}',
        'BEGIN{SUBSEP="::"; a["a::b"]=7; print (("a","b") in a); SUBSEP=""; print (("a","b") in a)}',
        'BEGIN{a["bc",6]=1; print ((substr("abcd",2,2),2*3) in a), ((1+2) in a)}',
        'BEGIN{print ((1,2) in a),length(a),isarray(a); print (0 && ((i++,i++) in a)),i+0}',
    ]:
        yield [script], data


def nested_arrays():
    data = rows(["west apple 2", "east plum 5", "west pear 7", "west apple 3"])
    yield ['{sum[$1][$2]+=$3} END{PROCINFO["sorted_in"]="@ind_str_asc";'
           'for(r in sum)for(c in sum[r])print r,c,sum[r][c]}'], data
    yield ['{if($2 in seen[$1]) print $1,$2,seen[$1][$2]; seen[$1][$2]=NR}'
           'END{print length(seen),length(seen["west"]);exit 9}'], data
    yield ['{n=split($0,fields[NR]);print n,fields[NR][2],typeof(fields[NR][3])}'
           'END{print fields[1][1],fields[NR][3]}'], data
    for body in [
        'a["x",2][3,4]=7; print ((3,4) in a["x",2]),a["x",2][3,4],length(a)',
        'SUBSEP="";a["a"]["bc"]=1;a["ab"]["c"]=2;a["a","bc"]=3;'
        'print a["a"]["bc"],a["ab"]["c"],a["ab","c"],length(a)',
        'a[i++][i++]=i++; print i,a[1][2],a[1][2]++,++a[1][2],a[1][2] "!"',
        'a[1][2][3]="yes";k[1][2]=3;print a[1][2][k[1][2]],length(a[1][2])',
        'print ("x" in a["m"]),length(a),isarray(a["m"]),length(a["m"])',
        'print length(x),typeof(x),length(a[1]),typeof(a[1]);'
        'a[1][2]=3;print length(a[1]),typeof(a[1])',
        'delete a[i++][j++][k++];print length(a),i,j,k',
        'a[0][1]=3;a[0][2]=4;for(k in a[i++]){s+=a[0][k];delete a[0][k]}'
        'print i,s,length(a),length(a[0]);delete a[0];print length(a)',
        'a[1][2][3]="x";a[1][4]=7;a[2]="keep";delete a[1];'
        'print length(a),a[2],(2 in a[1]);delete a;print length(a)',
        'a["s"]="a string";delete a["s"];a["b"]["k"]="new";'
        'print length(a["b"]),a["b"]["k"];delete a; a[2]="reuse";print a[2]',
        # A flat free list must also recycle grandchildren when a whole
        # branch is deleted. These entries exceed the arena without reuse.
        'for(i=0;i<14000;i++){a[i]["x"][1]=i;delete a[i]}print length(a)',
        'split("x y z",a[1]," ",a[2]);print a[1][2],length(a[2]),a[2][1]',
        'print patsplit("a42:b13",a[1],/[0-9]+/,a[2]),a[1][2],a[2][1]',
        'print match("x42",/([0-9]+)/,a[1]),a[1][1],a[1][1,"start"]',
        'a[1]["k"]="one two";gsub(/o/,"O",a[1]["k"]);print a[1]["k"]',
        'a[1]["k"]=7;a[1]["x"]=3;print asort(a[1],b[1]),b[1][1],b[1][2]',
        'a["z"][1][2]=7;a["a"][2]="a";a["b"]=22;print asort(a,b);'
        'a["z"][1][2]=99;print b[1],b[2][2],b[3][1][2],length(a["z"])',
        'a["z"][1][2]=7;a["a"][2]="a";a["b"]=22;print asort(a);'
        'print a[1],a[2][2],a[3][1][2],length(a)',
        'a["x"][1]=7;a["a"][3]=8;print asorti(a,keys),keys[1],keys[2]',
        'a["b"][1]=3;a["a"][1]=2;a["z"]=5;PROCINFO["sorted_in"]="@val_num_asc";'
        'for(k in a)print k,typeof(a[k])',
    ]:
        yield ["BEGIN{" + body + "}"], b""


def nested_errors():
    for body in [
        'a[1]=3;print a[1][2]',
        'a[1][2]=3;print a[1]',
        'a[1][2]=3;a[1]=4',
        'a[1]=3;delete a[1][2]',
        'a[1]=3;split("x y",a[1])',
        'a[1]=3;match("abc",/b/,a[1])',
        'split("x y",a," ",a[1])',
        'split("x y",a[1]," ",a)',
        'a[1][2]=7;asorti(a,a[1])',
        'a[1][2]=7;asort(a[1],a)',
    ]:
        yield ['BEGIN{print "before";' + body + ';print "after"}'], b""


def flow():
    for body in [
        'a[1]=2; a[2]=3; for(k in a){delete a; a["xyz"]=1; total+=k} print total,length(a)',
        'a["x"]=1; a["y"]=2; for(k in a){for(j in a){n++}} print n',
        'a[1]=2; a[2]=3; a[3]=4; for(k in a){if(k==2)continue;s+=k} print s',
        'for(i=0;i<40000;i++){a[i]=i;delete a[i]} print length(a)',
        'for(i=0;i<3000;i++) a[i]=1; for(k in a) if(k%3) delete a[k]; print length(a)',
        'for(i=0;i<20;++i) {j=0; do {++j; if(j==2) continue; if(j>i) break; s+=j} while(j<6)} print s',
        'while (i++<3); print i; for(i=0;i<4;i++); print i',
        'if(0); else print "selected"',
        'for(i=0;\ni<3;\ni++)\n print i',
        'do ;while (n++ < 4); print n',
        'print 1,\n 2,\n (1 &&\n 1)',
        'print "before"; exit 3} END {print "after"; exit 9',
    ]:
        yield ["BEGIN{" + body + "}"], b""
    data = rows(["mark", "a 2", "stop", "b 5", "mark", "stop", "tail"])
    yield ['/^mark/,/^stop/ {print NR} /^a/,/^b/ {print $0}'], data
    yield ['{if ($1=="stop") next; s+=$2} END{print s,NR}'], data


def switches():
    data = rows(["1 a", "01 b", "2", "-1", "a", "abc", "b", "c", "ABc", "x", ""])
    for body in [
        'case 1:print "one";break;case -1: print "minus"; break;default:print "else",$1',
        'case "a":print 1;case "b":print 2;default:print 3',
        'case 1:case 2:print "number";break;case /[a-z]+/: print $1;break',
        'default:print "miss";case "x":print "last";break;case "b":print "b"',
        'case "a":{print "block"; if(NF)break} case 1:print 1;break',
        'case /ab/:print "abc";break;case /^a/:print "a";break;case /c$/:print "c"',
        'case 1: switch($2){case "a": print "inner"; break; default:print $2} print "outer";break',
        'case 1:for(i=0;i<4;i++){if(i==2)break; print i} print "after";break',
        'case "b":next;case "c":break;default:print NR',
        'case "":print "empty";break;case 2:default:',
        '',
    ]:
        yield ['{switch($1){' + body + '} print "done",NR}'], data
    yield ['{switch($1)\n{\ncase "ABc":\n print "hit"\n break\ndefault: print "miss"\n}}'], data
    yield ['BEGIN{IGNORECASE=1}{switch($1){case "ABC":print 1;break;case /B/:print 2}}'], data
    yield ['BEGIN{for(i=0;i<6;i++){switch(i){case 1:continue;case 2:break;default:print "other"} print i}}'], data
    yield ['BEGIN{for(j=0;j<6;j++){switch(i++){case 0:break;case 3:print "three"} print i}}'], data
    yield ['BEGIN{a[1]=a[2]=a[3]=1;for(k in a){switch(k){case 2:continue;default:break} print k}}'], data


def sorting(rng):
    data = rows(f"key{i} {rng.choice(['x', '07', '99', '-12', '1.00', 'word'])}" for i in range(243))
    for by in ["ind_num", "ind_str", "val_num", "val_str", "val_type"]:
        for direction in ["asc", "desc"]:
            order = f"@{by}_{direction}"
            yield ['{a[$1]=$2} END{PROCINFO["sorted_in"]="' + order + '";'
                   'for(k in a){print k,a[k];delete a[k]}print length(a)}'], data
            yield ['{a[$1]=$2} END{n=asorti(a,b,"' + order + '");'
                   'asort(a,a,"' + order + '");for(i=1;i<=n;i++)print b[i],a[i]}'], data
    yield ['BEGIN{a["b"]=7;a["a"]=2;print asorti(a,b,""),b[1],b[2]}'], b""
    yield ['BEGIN{a[10]=7;a[2]=3;a[1]=9;for(i in a) print i,a[i]}'], b""


def ignorecase():
    data = rows(["AXxB", "zoo", "A", "a", "AXb", "[abc]", "word", "Zoo", "APPLE"])
    for script in [
        '{print ($1=="a"),($1<"["),($1>"Z"),index($1,"Xb"),($1~/xb/)}',
        '{m[$1]++} END{print length(m),m["A"],m["a"],("Apple" in m)}',
        '{print split($0,a,"x"),split($0,a,/x/),split($0,a,"[x]")}',
        '{a[$0]=$0} END{n=asort(a,b);asorti(a,c);for(i=1;i<=n;i++)print b[i],c[i]}',
        '{a[$0]=1} END{PROCINFO["sorted_in"]="@ind_str_desc";for(k in a)print k}',
        'BEGIN{IGNORECASE="0"; print ("A"=="a"); IGNORECASE=0; print ("A"=="a")}',
    ]:
        yield ["-v", "IGNORECASE=1", script], data
    for sep in ["x", "[x]"]:
        yield ["-v", "IGNORECASE=1", "-F", sep, "{print NF,$1,$2,$3}"], data
        yield ["-v", "RS=" + sep, "BEGIN{IGNORECASE=1} {print NR,$0,RT}"], b"aXbxCxD"
    yield ['BEGIN{FS="[x]"} {print NF,$1,$2; IGNORECASE=!IGNORECASE}'], b"oneXtwo\n" * 6


def patsplit():
    data = rows("".join(t) for n in range(5) for t in itertools.product("a1,", repeat=n))
    data += b"abc  12   3\nAAaaa\n4\0,abc\n,,abc,,,XYZ,\n"
    for pattern in ['/[0-9]+/', '/[^,]*/', '/a?/', '/^a/', '/a|$/', '/$/', '"."', '"[a-z]+"']:
        yield ['{a[99]=s[99]="old";n=patsplit($0,a,' + pattern + ',s);'
               'print n,length(a),length(s);for(i=0;i<=n;i++)'
               'print (i in a),(i in s),typeof(a[i]),typeof(s[i]),"[" a[i] "]","(" s[i] ")"}'], data
    yield ['{print FPAT,patsplit($0,a),a[1],a[2]}'], data
    yield ['BEGIN{FPAT="[A-Z]+";IGNORECASE=1} {print patsplit($0,a),a[1],a[2]}'], data
    yield ['{print patsplit($0,a,/[0-9]+/),a[1],a[2],$0}'], b"001..234\n" * 1000


def fpat():
    data = rows(["", "abc", "123.45", ",,a,b,cc,,", 'a,"b,c",d', "abABC", "1-2-3", "a a a", "aaa"])
    show = '{print PROCINFO["FS"],NF,$0;for(i=1;i<=NF;i++)print "[" $i "]",typeof($i)}'
    for pattern in ["[a-z]+", "[0-9]+", "[^,]*", "^a", ".", "", '([^,]+)|("[^"]+")']:
        yield ["-v", "FPAT=" + pattern, show], data
    for flags in [["-F,", "-v", "FPAT=[a-z]+"], ["-v", "FPAT=[a-z]+", "-F,"]]:
        yield [*flags, show], data
    yield ['BEGIN{FPAT="[0-9]+"} {print NF,$1,$2; FS=","; print NF,$1; $0=$0; print NF,$1,$2; FPAT=FPAT}'], data
    yield ['BEGIN{FPAT="[A-Z]+";IGNORECASE=1} {if(NF)$1=toupper($1);print NF,$0}'], data
    yield ['BEGIN{IGNORECASE=1;FPAT="[A-Z]+";IGNORECASE=0} {print NF,$1,patsplit($0,a),a[1]}'], data
    yield ['BEGIN{FS=",";FPAT="[0-9]+"} {print NF,split($0,a),a[1],patsplit($0,b),b[1]}'], data
    yield ["--csv", "-v", "FPAT=[0-9]+", show], b'a,"x,y",z\n'
    yield [show, "FPAT=[a-z]+"], data


def fieldwidths():
    data = rows(["0123456789"[:i] for i in range(11)]) + b"a,b c\nxyz\0xyz\n"
    show = '{print PROCINFO["FS"],NF,$0;for(i=1;i<=NF;i++)print "[" $i "]",typeof($i)}'
    for widths in ["", "   ", "*", "1", "2 3", "  2\t3  *", "2 1:3 *", "001:2 1:*", "+2 1:+3",
                   "2:2 2:2", "4294967295", "999999:1"]:
        yield ["-v", "FIELDWIDTHS=" + widths, show], data
    yield [show, "FIELDWIDTHS=2 3 *"], data
    yield ['BEGIN{w=sprintf("%4096s","");gsub(/ /,"1 ",w);FIELDWIDTHS=w} {print NF,$NF}'], b"abc" * 1400
    yield ['BEGIN{print typeof(FIELDWIDTHS); FIELDWIDTHS="2 3 *"; OFS=":"}'
           '{if(NF)$1="X"; print NF,$0; $0=$0; print NF,$1,$2,$3}'], data
    yield ['BEGIN{FS=","; FIELDWIDTHS="3 *"} {print NF,split($0,a),a[1];'
           'FPAT="[a-z]+"; $0=$0; print NF,$1; FS=FS; $0=$0; print NF,$1; FIELDWIDTHS=FIELDWIDTHS}'], data
    yield ["--csv", "-v", "FIELDWIDTHS=2 2", show], b'x,"y,z"\n'


def patterns(rng):
    data = rows("".join(t) for n in range(5) for t in itertools.product("ab1", repeat=n))
    for pattern in ["a*", "^", "a+", "a?b*", "([ab]+)([0-9]?)", "[[:digit:]]+",
                    "^a*", "b|a+", "^$", ".$", "b*", "a|b|1"]:
        for action in [
            r'n=gsub(/PAT/,"[&]");print n,$0',
            r'n=sub(/PAT/,"&&"); print n,$0',
            r'print gensub(/PAT/,"\\2/\\1","g")',
            r'print gensub(/PAT/,"\\1-\\0",2)',
            r'print match($0,/PAT/,m),RSTART,RLENGTH,m[0],m[1],m[2],m[1,"start"]',
        ]:
            yield ["{" + action.replace("PAT", pattern) + "}"], data
    data = rows("".join(rng.choices("aA ,;:#\t.1", k=rng.randrange(21))) for _ in range(100))
    for sep in ['" "', '""', '","', '/ /', '/,/', '/./', '/a*/', '/[:;]+/', '//',
                '"[[:digit:]]+"', '/^a+/', '"a*"', '"[ ,]+"']:
        yield ['{n=split($0,a,' + sep + ',b);print n,length(b);'
               'for(i=0;i<=n;i++)print "[" a[i] "]","(" b[i] ")"}'], data
    source = io.StringIO(newline="")
    writer = csv.writer(source)
    for _ in range(600):
        writer.writerow(rng.choices(["a", "b,b", "7", '"q"', " x\ny ", "", "a,b,", '""""'],
                                    k=rng.randrange(8)))
    yield ["--csv", '{n=split($0,a);print NF,n,$1;for(i=1;i<=n;i++)print i,a[i],$i}'], source.getvalue().encode()


def anchored_patterns():
    data = rows(["INFO west 13 timeout", "ERROR west 7 retry", "WARN east 4 drop",
                 "INFO west 2 ^ERROR", "error east 3 timeout", "ERROR east 5",
                 "INFO west 11 " + "x" * 4096 + " ERROR", ""])
    for script in [
        '/^ERROR / {s+=$3} END {print s}',
        '$1 ~ /^(ERROR|WARN)$/ {s[$2]+=$3} END {print s["west"],s["east"]}',
        'BEGIN{IGNORECASE=1} {print match($0,/^(error|warn) ([a-z]+)/,m),m[1],m[2]}',
        # The unanchored branch can match well after byte zero.
        '/^ERROR|timeout/ {print NR,$3}',
        r'/\^ERROR/ {print NR,$2}',
        '{p=(NR%2 ? "^ERROR" : " ERROR");print match($0,p),RLENGTH}',
        '{print gsub(/^E|OR/,"X",$1),$1}',
        '{print gsub(/^./,"_",$1),$1}',
    ]:
        yield [script], data


def regex_starts():
    data = (b"ERROR42 retry timeout\nWARN retry\nlate ERROR17\n"
            b"timeout time tx t\nRETRY tIMEout\nmiss\n\n" + b"x" * 4095 + b"time")
    for script in [
        # Anchors remain branch-local. Equal starts still need the longest match.
        '{print match($0,/^ERROR([0-9]+)|time|timeout|retry/,m),RLENGTH,m[0],m[1]}',
        '{print gsub(/tx|time|timeout/,"<&>"),$0}',
        '{print gsub(/t|time|timeout/,"<&>"),$0}',
        '{print match($0,/^WARN|retry|timeout$/),RLENGTH}',
        # Empty matches must remain possible alongside filtered starts.
        '{print match($0,/^ERROR|[rt]ime|t?x/),RLENGTH,match($0,/time|$/),RLENGTH}',
        '{IGNORECASE=NR%2; print match($0,/^ERROR|retry|timeout/),RLENGTH}',
        '{p=NR%2 ? "time|tx" : "WARN|re"; print match($0,p),RLENGTH}',
    ]:
        yield [script], data
    # A failed earlier path can leave another viable start inside it.
    yield ['{print match($0,/aabc|abd/),RLENGTH}'], b"xxaabd\nxxaabc\n"
    yield ['/^ERROR|timeout/ {s[$2]+=$3} END{print s["west"],s["east"]}'], rows([
        "ERROR west 7", "INFO east 4 timeout", "INFO west 3 ERROR", "WARN east 1",
    ])
    yield [r'{print match($0,/a\x00|\x00b|\xffc/),RLENGTH}'], b"xxa\0\nxx\0b\nxx\xffc\n"
    # Let a partial separator straddle an input page, including a longer
    # alternative that supersedes a complete shorter match.
    for width in (4095, 4096, 8191):
        yield ['BEGIN{RS="AB|ABCD|XY"} {print NR,length($0),RT}'], b"x" * width + b"ABCDzXY"
        yield ['BEGIN{RS="(AB|ABCD)|[XY]Z"} {print NR,length($0),RT}'], b"x" * width + b"ABCDzYZ"

    # A capture, optional prefix or class can lead to a later alternative.
    # Verify the chosen span as well as the totals and control flow.
    for script in [
        '/^(ERROR|WARN)|timeout/ {s[$2]+=$3} END{print s["A"],s["B"]}',
        '/ERROR|time|t?x/ {s+=$3} END{print s+0}',
        '{print match($0,/^(ERROR|WARN)|([tu]ime(out)?)/,m),RLENGTH,m[0],m[1],m[2],m[3]}',
        'BEGIN{IGNORECASE=1} {print gsub(/([et]ime|timeout)|error/,"<&>"),$0}',
        '{p=NR%3 ? "(ERROR|WARN)" : "[tu]ime"; print match($0,p),RLENGTH}',
        '/(WARN|ERROR)/ {print NR;exit 9} END {print "done"}',
    ]:
        yield [script], rows(["INFO B 2 late ERROR", "WARN A 4", "ERROR B 7 timeout",
                              "INFO A 8 x", "warn B 10 TIMEout", "INFO B 5 timeout"])


def literal_alternatives():
    lines = rows(["ab", "abcd", "bc", "zabcd", "zzab", "abcabc", "x", "", "ababab"])
    for script in [
        '{print match($0,/a|abc|abcd|ab/),RLENGTH}',
        '{print match($0,/^abc|ab|bc/),RLENGTH}',
        '{print match($0,/ab{1}|a{2}|bc/),RLENGTH}',
        '{print gsub(/^ab|abc|bc/,"[&]"),$0}',
        '{print gsub(/^ab/,"[&]"),$0}',
        '{p=NR%2 ? "^ab|bc" : "^(ab)|bc"; print match($0,p),RLENGTH}',
        '{IGNORECASE=NR%2; print match($0,/^AB|abc|BC/),RLENGTH}',
    ]:
        yield [script], lines


def update_prefixes():
    lines = rows(["a 2", "b 4", "a -3", "c", "b 6", ""])
    for script in [
        '{s[$1]+=$2; n[$1]++; rows++} END{print s["a"],n["b"],rows}',
        '{n++; if(NR%2) next; s[$1]+=$2} END{print n,s["b"]}',
        '{++n; x-=2; for(i=1;i<3;i++) s+=$2; print n,x,s}',
        'NR==2,NR==4 {s[$1]+=$2; n++} {k++} END{print n,k,s["a"]}',
        '{$2+=1} {s[$1]+=$2; print s[$1]}',
        'BEGIN{a++; b-=1} {k++} END{a+=2; b++; print a,b,k}',
    ]:
        yield [script], lines


def formatting(rng):
    for body in [
        r'printf "[%*.*f] %s %3c\n",-8,2,123.456,"test",65',
        'print sprintf("%.3s|%-4s|%%", "abcdef",sprintf("%03d",7))',
        'printf "%c%c%c",65,0,66',
        'OFMT="%.2f"; CONVFMT="%.5g"; print 1/3, "[" 1/3 "]", 4.0',
    ]:
        yield ["BEGIN{" + body + "}"], b""
    yield [r'{printf "[%u][%x][%o][%#x][%#018X][%.3u][%+u]\n",$1,$1,$1,$1,$1,$1,$1}'], (
        b"-18446744073709551616\n1e26\n-1e26\n"
    )
    floats = rows(["-3.25", "0", "0.1", "1e55", "2.75", "1e-300", "-14", "3.14159"])
    for fmt in ["%a", "%+019.3A", "%-15.0a", "%#20.0a", "%A", "% 025.9A"]:
        yield ['{printf "' + fmt + r'\n",$1}'], floats
    for _ in range(32):
        value = rng.choice([0, 1, 4.7, 2.51, -3.5, 32, 223, -42, 1000, 1.24e-6])
        kinds = "dfegGiouxX"
        fmt = "".join("%" + rng.choice(["+", "#", "-", "0", " ", "+0", "#0", "-#"])
                      + rng.choice(["", "8", "5", "3"]) + rng.choice(["", ".0", ".1", ".4"])
                      + kind + "|" for kind in kinds)
        yield ['BEGIN{printf "' + fmt + '",' + ",".join([str(value)] * len(kinds)) + "}"], b""


def numbered_formats():
    for body in [
        r'printf "%2$s: %1$+05d (%1$#x) %%\n",42,"answer"',
        'print sprintf("%2$s|%1$s|%2$s",i++,i++),i',
        'print sprintf("%2$s %1$s",sprintf("%02d",7),sprintf("%2$s%1$s","b","a"))',
        'printf "%12$s %1$d %10$d %12$s",1,2,3,4,5,6,7,8,9,10,11,"end"',
        'printf "[%1$*1$d][%2$.*1$s][%1$c]",4,"abcdef"',
        'printf "[%*2$d][%d][%.*2$s]",7,4,"abcdef"',
        'printf "%1$03d",7; printf "%03d",9; printf "%2$d",1,2',
        'printf "%1$\'09d %1$\'.2f",12345.67',
        'printf "%+2$04d|%01$5d",3,7',
    ]:
        yield ["BEGIN{" + body + "}"], b""
    data = b"9 2 3.125\n-10 4 -21\n8 -1 37.125\n0 0 0\n"
    for positions in itertools.permutations([1, 2, 3]):
        args = ",".join("$" + str(i) for i in positions)
        w, p, v = [positions.index(i) + 1 for i in (1, 2, 3)]
        fmt = f"[%{v}$*{w}$.*{p}$f][%{v}$*{w}$.*{p}$s]"
        yield ['{print sprintf("' + fmt + '",' + args + ')}'], data
    # Repeated late positions in a runtime-supplied format, interleaved
    # with a sequential one, exercise both argument cursors across rows.
    yield ['{print sprintf($0,1,2,3,4,5,6,7,8,9,"x")}'], (
        b"%10$s" * 4096 + b"\n%d %d\n%10$s %1$d %10$s\n"
    )


def check(command):
    if not command:
        raise SystemExit("Pass the oawk executable, optionally preceded by QEMU")
    command = [shutil.which(command[0]) or command[0], *command[1:]]
    rng = random.Random(6533)
    env = dict(os.environ, LC_ALL="C")

    def compare(args, data, statuses):
        expected = subprocess.run(["gawk", *args], input=data, capture_output=True, timeout=15, env=env)
        actual = subprocess.run([*command, *args], input=data, capture_output=True, timeout=20,
                                env=dict(env, PATH=""))
        if expected.returncode not in statuses or (expected.returncode, expected.stdout) != (actual.returncode, actual.stdout):
            raise AssertionError((args, data[:80], expected.returncode, actual.returncode,
                                  expected.stdout[:150], actual.stdout[:150], expected.stderr[:100], actual.stderr[:100]))
        if expected.returncode == 2:
            assert actual.stderr, args

    count = 0
    for args, data in itertools.chain(
        expressions(rng), edited_fields(), grouped_updates(), lookup_collisions(), partial_fields(),
        types(), numbers(rng), composite_keys(), nested_arrays(), flow(),
        switches(), ignorecase(), patsplit(), fpat(), fieldwidths(), patterns(rng), anchored_patterns(),
        regex_starts(), literal_alternatives(), update_prefixes(),
        formatting(rng), numbered_formats(), sorting(rng),
    ):
        compare(args, data, (0, 9))
        count += 1
    for args, data in nested_errors():
        compare(args, data, (2,))
        count += 1
    print(f"{Path(command[-1]).name} passed {count} generated interpreter comparisons")


if __name__ == "__main__":
    check(sys.argv[1:])
