# Freestanding commands

Build from the repository root with a Linux seed for your machine.
Each tool uses only Oil source and system calls in the resulting executable.
On Linux ARM64 change the compiler path to `bootstrap/seeds/oil-linux-arm64`.
The five destination paths must be new.

```sh
compiler=bootstrap/seeds/oil-linux-x64
mkdir -p out/freestanding
"$compiler" build bootstrap/lib/utf8/{codec,packed}.oil bootstrap/lib/utf8/unicode/{fold_data,classify,category}.oil bootstrap/tools/ogrep/{options,regex,search,decode,multiline,main,paths,entry}.oil -o out/freestanding/ogrep
"$compiler" build bootstrap/lib/time/{calendar,arithmetic,parse}.oil bootstrap/lib/utf8/codec.oil bootstrap/lib/utf8/unicode/{fold_data,classify}.oil bootstrap/tools/ofd/{options,filter,walk,main}.oil -o out/freestanding/ofd
"$compiler" build bootstrap/lib/time/calendar.oil bootstrap/tools/odu/{inodes,zone,walk}.oil -o out/freestanding/odu
"$compiler" build bootstrap/lib/ascii.oil bootstrap/lib/utf8/unicode/{category,classify,fold_data}.oil bootstrap/tools/oawk/number.oil bootstrap/tools/ojq/{scan,read,output,query,contracts,builtins,regex,stream,expression,main}.oil -o out/freestanding/ojq
"$compiler" build bootstrap/tools/oawk/{number,regex,records,engine,main}.oil -o out/freestanding/oawk
```

The commands above use shell brace expansion. Try them from the same directory.

```sh
out/freestanding/ogrep -F -n 'fn main' bootstrap/smoke.oil
out/freestanding/ofd -j 1 -H -I -t f -e oil '' bootstrap/lib
out/freestanding/odu -sbl bootstrap/lib
printf '%s\n' '{"user":{"name":"Ada"}}' | out/freestanding/ojq -r .user.name
printf '1,3\n2,4\n' | out/freestanding/oawk -F, '{ s += $2 } END { print s }'
```

| Command | Current scope |
|---|---|
| [ogrep](ogrep/README.md) | Directory traversal, literal and regex search, multiline matching, context and output selection |
| [ofd](ofd/README.md) | Directory traversal, ignore rules, glob, type, extension and path filters |
| [odu](odu/README.md) | Apparent and allocated sizes, links, thresholds and exclusions |
| [ojq](ojq/README.md) | JSON streams, projections, filter definitions, updates, sorting and formatting |
| [oawk](oawk/README.md) | Records, regexes, associative arrays, control flow and numeric reductions |

Each directory includes its own `verify.sh` and documents limitations.
For a cross-check on x64 set `QEMU_AARCH64` to the path of a user-mode
emulator. The [benchmark harness](../../bench/freestanding.py) rebuilds
the compiler, compares images and checks outputs against the same fixtures
as the [general hosted tools](../../tools/README.md) before timing.

The [x64](../../bench/results/standalone-x64.json) and
[emulated ARM64](../../bench/results/standalone-arm64.json) reports each
cover 735 selected cases. To check a new build against the installed native
commands, run `python3 bench/standalone_parity.py --gaps`. These tests check
stdout and exit status. Each tool guide describes remaining differences.

## Developer tools

Use [ofmt](ofmt/) to format a source stream, [oindex](oindex/) to find
declarations and call sites, [olint](olint/) to check likely mistakes and
[odoc](odoc/) to generate documentation or compare two releases. They all
read Oil source without running the program.
