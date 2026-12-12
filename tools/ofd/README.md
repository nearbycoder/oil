# Running commands with hosted ofd

Build the Linux command with `scripts/tools.sh ofd`. Ordinary searches print paths and
start no child processes. To run a program, pass its name and arguments after
`-x` or `-X`. The hosted command uses one worker. Execution follows discovery
order, which can differ from the sorted output of a small search.

```sh
# Print each Oil filename alongside its parent directory.
out/bin/ofd -t f -e oil '' examples -x printf '%s in %s\n' '{/}' '{//}'

# Pass up to 32 paths at a time. The implicit argument is {}.
out/bin/ofd -t f -e oil --batch-size 32 -X printf '%s\n'

# A quoted semicolon ends the template and resumes parsing ofd options.
out/bin/ofd -x printf '%s\n' '{}' ';' -t f -e rs
```

## Arguments and placeholders

- `-x` or `--exec` runs the command for each match. Several arguments can
  contain placeholders.
- `-X` or `--exec-batch` repeats **one argument** for every match in a batch.
  That argument can contain several placeholders. For example,
  `-X program before 'name={/},path={}' after` passes a single `before` and
  `after` around the expanded arguments.
- With no placeholder, ofd appends `{}`. A search with zero matches runs
  nothing and succeeds. Repeat a command option after a standalone `;` to
  run a chain. Use one execution mode throughout.
- A separate command name consumes all following arguments up to `;`,
  including empty strings, `--` and words beginning with a dash. Attached
  forms such as `--exec=program` consume just that word.
- `-q`, `-1`, `--max-results` and `-l` conflict with explicit execution.
  `--format`, color and hyperlinks do not decorate child arguments.

| Placeholder | For the path `./src/example.test.oil` |
| --- | --- |
| `{}` | `./src/example.test.oil` |
| `{/}` | `example.test.oil` |
| `{//}` | `./src` |
| `{.}` | `src/example.test` |
| `{/.}` | `example.test` |
| `{{` and `}}` | One literal opening or closing brace |

The executable must be **fixed** in both modes. Native fd also permits a
placeholder in the executable name with `-x`. Hosted ofd rejects that form
with status 2 so a discovered filename cannot choose which program runs.

The Linux host launches an argument vector directly using `posix_spawnp`.
It searches `PATH` for a bare program name. `-C` sets the working directory
for both the search and the child. No implicit shell interprets quotes, spaces,
wildcards or other characters. An executable text file without a shebang
fails to launch. Templates must be UTF-8. Selected names retain their original
filesystem bytes, even for invalid UTF-8 and embedded newlines.

A filename still has the meaning the **child** gives it. The default search
keeps `./` on whole paths. With `--strip-cwd-prefix`, the implicit root still
protects paths beginning with `-`. Basenames, stems and explicitly supplied
roots can begin with a dash. For programs that accept `--`, place it before
the variable argument, for example `-x program -- '{/}'`. Use a fixed format
string with `printf`, as in the examples.

## Batches, failures and cancellation

`--batch-size N` caps results per batch. Zero or an omitted size leaves the
byte budget in force. The host uses the smaller of the OS argument limit and
2 MiB, deducting the environment, fixed arguments, pointer slots and a 4 KiB
margin. Batch templates share this budget. Each argument is limited to
128 KiB including its terminating NUL. Batches split between complete results.
An expansion that cannot fit by itself fails with status 1.

Invalid command syntax returns 2 before execution. A launch error, a nonzero
child exit or a child terminated by a signal makes the overall status 1.
In per-match mode, a failed command skips the rest of that match's chain and
the next match proceeds. In batch mode a nonzero child exit allows subsequent
commands and batches, while a launch error stops the search.

The child inherits the standard streams. If ofd receives an interrupt,
termination or hangup signal while waiting, it forwards the signal to its
direct child and reaps it before propagating the signal. A second interrupt
or an expired 250 ms grace period ends the direct child immediately. This
does not manage background processes created by the child.

## Verification

```sh
python3 tools/ofd/test_cli.py
python3 tools/ofd/test_commands.py
OFD_SANITIZE=1 python3 tools/ofd/test_commands.py
OFD_SANITIZE=1 python3 tools/ofd/test_discovery.py
```

The command tests compare against fd 10.5 with a local argument-recording
fixture. They cover quoting, unusual filename bytes, working directories,
status propagation, cancellation and automatic batching. Sanitizer mode
checks the generated CLI for both AddressSanitizer and UndefinedBehaviorSanitizer
instrumentation. The standalone discovery suite aborts if an ordinary search
attempts to launch a child.
