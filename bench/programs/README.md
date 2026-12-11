# Oil tools

Each source builds into a native program with the same lowercase name. These are the default tasks used in the [lab](../README.md).

| Oil | Blood | Native | Task |
|---|---|---|---|
| [ogrep](ogrep.oil) | bgrep | rg | Search stdin for a literal pattern, optionally counting, numbering or inverting matches |
| [ofd](ofd.oil) | bfd | fd | List regular files ending in `.rs` under the working directory |
| [odu](odu.oil) | bdu | du | Sum allocated KiB under the working directory, counting every link |
| [ojq](ojq.oil) | bjq | jq | Print the string at `.user.name` for each JSON line |
| [oawk](oawk.oil) | bawk | gawk | Sum the third unsigned column of unquoted comma-separated input |

```sh
cargo build --release --locked
mkdir -p out
for tool in ogrep ofd odu ojq oawk; do
    target/release/oil build "bench/programs/$tool.oil" -o "out/$tool"
done
printf 'fn hello() {}\n' | out/ogrep -F -c "fn "
```
Run `ogrep [-F] [-c|-n|-v] [--] PATTERN`. Matching is literal, case sensitive and byte oriented. Pass `--` before a pattern beginning with a dash. Output is LF-terminated. Status 0 indicates a match, 1 no matches and 2 invalid usage or a host failure. Patterns containing LF are unsupported.
The other commands accept a small set of positional arguments. Invalid usage returns status 2.

```sh
out/ofd .txt                    # suffix, including the dot (empty matches all files)
out/odu --blocks512             # or --kib or --bytes (apparent size)
printf '{"app":{"label":"Oil"}}\n' | out/ojq app label
printf 'a|11\nb|31\n' | out/oawk '|' 2
```

`ojq` accepts one or two literal keys and prints strings or a null fallback. `oawk` accepts a nonempty literal separator and a one-based column. It uses unsigned integers, substitutes zero on bad input and saturates the sum. Run `python3 bench/parity.py` after building the release compiler for 49 independent checks against native tools.
