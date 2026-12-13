# Oil for VS Code

Open a locked Oil application on Linux x64 or ARM64. This extension starts
[oprojls](../../bootstrap/tools/oprojls/) with `--checked` for each workspace
folder containing `Oil.lock`. Before launch it verifies the host compiler
against `bootstrap/SHA256SUMS`. It reads the matching checkout's
[builtin signatures](../../bootstrap/agent/) and uses the native compiler
for diagnostics. It never runs the application or changes project files.

## Try it

Use a trusted checkout with its seeds, Python 3.8+, Bash and an executable
temporary directory. With VS Code 1.85+ on Linux and the `code` command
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
ln -sT "$PWD/editors/vscode" "$HOME/.vscode/extensions/nearbycoder.oil-0.3.1-dev"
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
   builtin signatures and their required effects.
2. In `vendor/stock/order.oil`, temporarily rename the function to
   `supply` without saving. Look for inline errors and entries in
   **Problems** for callers in other files. Undo to clear them.
3. For a real edit, keep Auto Save off while drafting. Saving changed
   bytes invalidates the server's pinned inputs. After saving, review and
   update the lock using the [project workflow](../../bootstrap/tools/oproject/#commands-and-locks),
   then run **Oil: Restart Language Server**. Restoring the exact original
   files also permits a restart. The command resends all open buffers.

The server checks each draft with `check --json --all --checked`. Navigation
requires a passing application with `main` and at most 2 MiB of combined
source. While a draft fails, completion can still suggest names from the
last successful index. Private helpers appear only in their own file.
Navigation never falls back to a previous index.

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
The test runs a checked native tiles build and exercises the registered
providers against real stdio servers for disposable counter and tiles
projects. It supplies a small stand-in for the VS Code host API.
