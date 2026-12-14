# Your Mac app

Use the same Apple silicon `omac` that created this directory. Check
`omac --help` for `mac-app`. The 0.4.1 driver predates this template.
From here run `omac doctor`, then `omac dev . --checked`. Click Start
or press Space. Press Command-R to reset or Command-Q to quit.

With `--menu-bar`, click the countdown in the menu bar and choose
**Mini timer**. Move the slider to set a duration from 1 to 60 minutes.
Enter a task name and press Return. All three views share the same clock.
Closing the main window keeps the menu bar item. Use **Window** to reopen
or **Quit** to exit. With `--crude`, the progress bar uses the
vendored software surface and the app includes its license.

The portable `src/timer.oil` model receives a clock from `mac/window.oil`.
`omac test . --checked` runs headlessly. `omac run . --checked` prints 1498.
`omac api --appkit` describes the types and events for the window.

After editing, review the lock candidates. A shared model edit affects
both. A changed hash makes `diff` exit 1.

```sh
out=$(mktemp -d)
omac lock . > "$out/Oil.lock"
omac lock . --appkit > "$out/App.lock"
diff -u Oil.lock "$out/Oil.lock" || test "$?" -eq 1
diff -u App.lock "$out/App.lock" || test "$?" -eq 1
```

After approving the changes, install the candidates and check both targets.

```sh
cp "$out/Oil.lock" Oil.lock
cp "$out/App.lock" App.lock
omac check . --checked
omac check . --appkit --checked
omac test . --checked
```

Use `omac profile . --press 2` to exercise the Start button.
`omac bundle . --release --dmg` tests and builds a local ad hoc signed app
and a disk image under `.build`. Change the example identifier and version
in Info.plist before distribution. See the
[Oil Mac app guide](https://github.com/nearbycoder/oil/blob/main/docs/mac-apps.md)
for signing, notarization and updates.
