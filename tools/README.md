# General Oil commands

Build with `scripts/tools.sh` on Linux with stable Rust, Clang, PCRE2 10.49,
libjq 1.8 and development headers. Binaries land in `out/bin`.
Each front end is Oil. Trusted C headers currently implement the engines.
The tools do not shell out to the reference executables.

| Front end | Engine | Native reference | Known boundaries |
|---|---|---|---|
| [ogrep](ogrep/main.oil) | PCRE2 and FTS | rg | Opt into up to eight workers with `-j` for eligible directory searches. Multiline supports JSON and context. Some ignore, encoding and regex rules differ from rg. |
| [ofd](ofd/main.oil) | PCRE2 and directory traversal | fd | Serial by default. Use `-j2` through `-j8` for [parallel discovery](ofd/README.md#directory-workers). Sorts up to 1,000 results and streams larger listings. Includes long listings and serial command execution via `-x` or `-X`. |
| [odu](odu/main.oil) | File metadata and inode tracking | GNU du | C locale, limited time format extensions, bounded directory handles with buffering of unread siblings. |
| [ojq](ojq/main.oil) | libjq | jq | Shares the filter library with jq. Formatting and errors can vary with library version. |
| [oawk](oawk/main.oil) | Interpreter with POSIX regex and batched scalar arithmetic | GNU awk | Supports UTF-8, CSV and streaming paragraphs. Regex separators can buffer a file. No general extensions or pipes. |

Run the [three pipelines](../examples/pipelines) or try these examples.

```sh
out/bin/ogrep -n -t rust 'fn main' src
out/bin/ofd -e oil . examples
out/bin/odu -sh tools
printf '%s\n' '{"name":"Ada"}' | out/bin/ojq -r .name
printf '1,2\n3,4\n' | out/bin/oawk -F, '{ n += $2 } END { print n }'
```

## Freestanding commands

The [self-hosted tools](../bootstrap/tools/README.md) have their own
implementations and test suites. Their executable images require only the
Linux kernel. Each supports part of the corresponding command language.
The following conformance results apply to the hosted commands above.

## Compatibility

`python3 bench/conformance.py` reproduces [735 cases](../tests/cases) with
real native references, temporary trees, piped I/O, UTC and LC_ALL=C. It compares
stdout and exit codes. Some unordered lists are sorted before comparison.
It does not compare diagnostic text, interactive colors or every combination.
See the [recorded report](../bench/results/conformance.json) and
`python3 bench/options.py` for local help spellings. Option presence alone
does not establish behavior. Run fixtures only from sources you trust.
The [focused programs](../bench/programs) are separate implementations.
