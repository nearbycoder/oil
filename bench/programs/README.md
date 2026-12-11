# Oil tools

Each source builds into a native program with the same lowercase name. These are the fixed tasks used in the [lab](../README.md).

| Oil | Blood | Native | Task |
|---|---|---|---|
| [ogrep](ogrep.oil) | bgrep | rg | Count lines containing `fn ` on stdin |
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
printf 'fn hello() {}\n' | out/ogrep
```
