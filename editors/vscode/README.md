# Oil for VS Code

Open a locked Oil application on Linux x64 or ARM64. This extension starts
[oprojls](../../bootstrap/tools/oprojls/) with `--checked` for each workspace
folder containing `Oil.lock`. Before launch it verifies the host compiler
against `bootstrap/SHA256SUMS`. It reads the matching checkout's
[builtin signatures](../../bootstrap/agent/) and uses the native compiler
for diagnostics. F2 prepares a checked rename for VS Code to apply.
F5 explicitly launches the application under local GDB.

## Highlighting on GitHub

VS Code loads the [Oil TextMate grammar](oil.tmLanguage.json). GitHub
uses [Linguist overrides](https://github.com/github-linguist/linguist/blob/main/docs/overrides.md)
and its own catalog of grammars. Until that catalog includes Oil, this
repository's [`.gitattributes`](../../.gitattributes) borrows the Rust
grammar for shared syntax such as `fn`, `let`, comments and strings.
GitHub can label these files Rust and leave Oil-specific words like
`needs` uncolored. The second attribute excludes the files from the
language breakdown so their bytes do not inflate Rust's share.

To use the same fallback in an Oil project, add this line to the
repository's root `.gitattributes` and commit it.

```gitattributes
*.oil linguist-language=Rust -linguist-detectable
```

## Try it

Use a trusted checkout with its seeds, Python 3.8+, Bash and an executable
temporary directory. Only live debugging requires GDB. With VS Code 1.85+
on Linux and the `code` command
available, run these commands from the checkout root.

```sh
(cd bootstrap && sha256sum -c SHA256SUMS) &&
code --extensionDevelopmentPath="$PWD/editors/vscode" "$PWD/bootstrap/examples/project"
```

To keep the extension installed locally, link the directory once and
reload VS Code. The link follows updates to this checkout. No npm
installation, marketplace or build step is required.

```sh
mkdir -p "$HOME/.vscode/extensions"
ln -sT "$PWD/editors/vscode" "$HOME/.vscode/extensions/nearbycoder.oil-0.4.2-dev"
code "$PWD/bootstrap/examples/project"
```

If you copied the extension elsewhere, set `oil.checkout` in **User
Settings** to the absolute path of a trusted checkout. Open the folder
containing `Oil.pack` and `Oil.lock` directly and grant workspace trust
only for projects you trust. An individual `.oil` file outside the lock
gets highlighting and keyword, capability and Linux builtin completions.

## Check a draft

1. Open `src/main.oil`. Put the cursor on `order` on line 4. Hover for
   its signature, press F12 to open the vendored definition and Shift+F12
   to find references. Ctrl+Space offers project declarations alongside
   builtin signatures and their required effects. Try Ctrl+Space just
   after `bill.` on line 5 for `filled` and `quantity`. In a `needs` block
   the list narrows to the remaining capabilities. Other contexts include
   sibling imports, type names, enum variants, record labels, cleanup
   functions and variables in the current block.
2. In `vendor/stock/order.oil`, temporarily rename the function to
   `supply` without saving. Look for inline errors and entries in
   **Problems** for callers in other files. Undo to clear them.
3. For a real edit, keep Auto Save off while drafting. Saving changed
   bytes invalidates the server's pinned inputs. After saving, review and
   update the lock using the [project workflow](../../bootstrap/tools/oproject/#commands),
   then run **Oil: Restart Language Server**. Restoring the exact original
   files also permits a restart. The command resends all open buffers.

The server checks each draft with `check --json --all --checked`. Navigation
requires a passing application with `main` and at most 2 MiB of combined
source. While a draft fails, completion can still suggest names from the
last successful index. Private helpers appear only in their own file.
Navigation and rename require the current checked index.

## Rename across packages

Try the counter in a disposable directory. Keep a passing baseline before
editing. Run these commands in the same shell from the checkout root.

```sh
work=$(mktemp -d)
project="$work/counter"
cp -R bootstrap/examples/project "$project"
runner=bootstrap/tools/oproject/oproject
"$runner" test "$project" --checked > "$work/before.json"
code --extensionDevelopmentPath="$PWD/editors/vscode" "$project"
```

Select `order` on line 4 of `src/main.oil`, press F2, type `purchase` and
press Shift+Enter to preview. Expect five edits across three files,
including the vendored definition. Check that you intend to edit that
dependency. Accept the complete rename and save each affected file,
including `src/receipt.oil`. The server stops when a saved file departs
from the original lock.

The [rename planner](../../bootstrap/tools/oprojls/#completion-and-rename)
checks the candidate and requires identical application images. It also
handles scoped locals, parameters, fields, variants and private helpers.
It never runs tests or updates your lock. Test and review the saved files
before adopting the candidate lock.

```sh
"$runner" test "$project" --checked --unlocked --baseline "$work/before.json" &&
"$runner" lock "$project" > "$work/Oil.lock" &&
diff -u "$project/Oil.lock" "$work/Oil.lock"
```

A changed lock gives `diff` status 1. After review, copy the candidate
into the project, run the locked baseline and choose **Oil: Restart
Language Server**.

```sh
cp "$work/Oil.lock" "$project/Oil.lock"
"$runner" test "$project" --checked --baseline "$work/before.json"
```

## Debug a locked application

Use GDB on the host CPU and open the original counter from **Try it**.
Save all inputs and confirm that the lock matches. Debugging runs the
application in the project directory with your account's permissions.
Use only a trusted checkout and project.

1. Set a gutter breakpoint on line 9 in `vendor/stock/order.oil`. With
   an Oil file active, run **Oil: Debug Locked Application** or press F5
   and choose **Oil**. The adapter checks the lock and compiler, then
   builds a fresh image and map with `--checked`. No `oil.build` setting
   is needed.
2. At the first statement of `main`, press F5. The breakpoint in `order`
   shows `stock = 20` and `requested = 8` under **Arguments**. Select
   `main` in **Call Stack** for the line 4 call. Expand **Oil build** to
   see the PC, target, flags, compiler and image hashes and build snapshot.
3. Try F10 to step over a statement, F11 to enter a call, Shift+F11 to
   step out, or F5 to continue. The **Debug Console** should display
   `Remaining stock: 12`. Use Pause or Shift+F5 to stop a running program.

To skip the initial stop, use this `.vscode/launch.json`.

```json
{
  "version": "0.2.0",
  "configurations": [
    { "type": "oil", "name": "Debug Oil", "request": "launch", "stopOnEntry": false }
  ]
}
```

Each gutter breakpoint selects the leftmost statement start on that
line. An inline breakpoint needs an exact statement column. A line
without a statement remains unverified. Editing a source, manifest or
lock stops the session to keep the displayed source aligned with the
image. Start a new session after checking the new lock.

This [local adapter](../../bootstrap/tools/oprojls/#debug-adapter) shows
integer and boolean arguments when every parameter is one of those
types. It has no expression evaluator, local-variable locations,
interactive input, launch arguments, attach mode or remote transport.
Standard output and error share the Debug Console.
Run Without Debugging still uses the local adapter and GDB, with entry
and source breakpoints suppressed.

## Resolve a program counter

**Oil: Go to Program Counter** opens the source for an address from a
specific build. It supports postmortem lookup only. For example, prepare
the tiles project in Bash from the checkout root.

```bash
set -eu
case "$(uname -m)" in
    x86_64) host=linux-x64 ;;
    aarch64) host=linux-arm64 ;;
    *) exit 1 ;;
esac
work=$(mktemp -d)
seed=$PWD/bootstrap/seeds/oil-$host
bootstrap/tools/oaddr/build.sh "$work/oaddr" "$host"
(
    cd bootstrap/examples/tiles
    sha256sum -c Oil.lock
    files=(src/left.oil src/right.oil src/main.oil)
    "$seed" check --json --all --checked "${files[@]}"
    "$seed" build --checked --map "$work/map" "${files[@]}" -o "$work/app"
    sha256sum "$work/app"
    "$work/oaddr" --image "$work/app" --snapshot --source src/left.oil \
        --source src/right.oil --source src/main.oil "$work/map"
    "$work/oaddr" --lines "$work/map"
)
echo "$work"
```

Open `bootstrap/examples/tiles` as the workspace folder. In **User Settings
(JSON)**, add the following property. Substitute the printed temporary
directory, the executable hash and the snapshot digest saved at build time.

```json
{
  "oil.build": {
    "image": "/path/to/app",
    "map": "/path/to/map",
    "imageSha256": "<sha256sum digest>",
    "buildSnapshot": "<oaddr snapshot digest>"
  }
}
```

With an Oil source active, run the command and paste an address from the
first column of the listing. Unmapped PCs report a miss. Changed images,
maps or draft bytes fail verification. Keep both files until finished,
then clear `oil.build`. See [oaddr](../../bootstrap/tools/oaddr/) for
address conventions and the build snapshot.

## Verify

Run `editors/vscode/verify.sh` from the checkout root with Node.js 18+.
The default test supplies a small stand-in for the VS Code host API.
It uses real language servers and checked builds for the counter and
tiles projects. With GDB on `PATH` it also launches tiles and verifies a
private breakpoint and four stack frames. Set `OIL_REQUIRE_GDB=1` to
fail if GDB is absent.

For a real extension-host run, use a working Linux display, GDB and the
absolute path to the desktop executable inside a VS Code installation.
Point to the Electron binary at the installation root.

```sh
OIL_VSCODE_BIN=/path/to/VSCode-linux-x64/code editors/vscode/verify.sh
```

The verifier uses a fresh profile and extensions directory. It passes
`--disable-workspace-trust` to that test instance with only its disposable
project open. It checks registered
providers and a live breakpoint, applies the rename in VS Code, saves
all three files and verifies the original test baseline. Your usual
profile and the example in this checkout stay unchanged.
