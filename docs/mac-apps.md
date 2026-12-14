# Build a native Mac app in Oil

The [omac driver](../bootstrap/tools/omac/) turns a locked Oil project into
a clickable AppKit app on Apple silicon. Start with a timer, replace its
model and keep the same build commands. A developer account is optional
for local builds.

Use the **[Oil v0.4.2](releases/v0.4.2.md) project driver** for this
feature. It includes the compiler, templates and SDK host. The older
v0.4.1 driver predates `mac-app`.

## First window

Use a native arm64 shell on macOS with Apple Command Line
Tools or Xcode. The SDK commands use Apple's `/usr/bin/python3` (3.9+)
and the macOS SDK. If developer tools are missing, run
`xcode-select --install` and finish setup first. Apps target macOS 13+
on Apple silicon.

From a new working directory, run the following commands in one shell.
They verify the [Apple silicon driver](https://nearbycoder.github.io/oil/drivers.json)
before making it executable. The PATH change lasts for this shell.

```sh
mkdir oil-tools &&
curl -fsSL 'https://nearbycoder.github.io/oil/omac-macos-arm64?v=bc44316b9b9b' -o oil-tools/omac &&
echo 'bc44316b9b9bae64bd208be59368839231a052f6ccc79a6a60a20c6008099687  oil-tools/omac' | shasum -a 256 -c - &&
chmod +x oil-tools/omac &&
export PATH="$PWD/oil-tools:$PATH" &&
omac doctor
```

`doctor` checks architecture, Rosetta, developer tools and SDK paths.
It creates a disposable project, tests its portable model and links an
AppKit program. Use `omac doctor --json` for the selected paths, tool
availability and timings. Switch SDKs with `DEVELOPER_DIR`. Use
`omac doctor --fresh` to repeat discovery.

```sh
omac new Focus --template mac-app --menu-bar --crude
omac dev Focus --checked
```

Click **Start**, resize the window, then press Space to pause. Use
Command-R to reset. Click the countdown in the menu bar, choose a duration,
enter a task and press Return. The mini timer and the main window use the
same clock. Close the window and reopen it with **Window** in the popover.
Command-Q quits the process and returns to the shell.

Both flags are optional. Omit `--menu-bar` for just the window and omit
`--crude` to use only native controls. The [Crude variant](../bootstrap/tools/omac/mac-app/crude/progress.oil)
includes a software progress bar and a pinned copy of the
[Crude surface](https://github.com/nearbycoder/crude/tree/0e61360fae4a4cb845b005137bd0601c4970cc6f).
The driver verifies the source and license at build time and carries the
license into the app. Generating a project never clones a UI repository.

### Build the driver from source

For a pinned checkout instead of a download, use Git and Bash. The
launcher checks the compiler inputs against the tag's commit, builds
the driver on first use and caches it outside the checkout. Keep your
app outside the Oil tree. Continue with `omac new` above.

```sh
git clone --branch v0.4.2 https://github.com/nearbycoder/oil.git
export OMAC_REVISION="$(git -C oil rev-parse 'v0.4.2^{commit}')"
(cd oil/bootstrap && shasum -a 256 -c SHA256SUMS)
export PATH="$PWD/oil/bootstrap/tools/omac:$PATH"
omac doctor
```

## What to edit

| Files in Focus | Purpose |
| --- | --- |
| `src/timer.oil` | The [portable model](../bootstrap/tools/omac/mac-app/src/timer.oil) and three deterministic tests. Actions receive monotonic milliseconds. |
| `src/main.oil`, `Oil.pack`, `Oil.lock` | Headless entry point, source order and hashes. Running this program prints `1498`. |
| `mac/window.oil`, `App.pack`, `App.lock` | [Mac entry point](../bootstrap/tools/omac/mac-app/mac/window.oil), event handler, layout and separate UI target. |
| `mac/accessories.oil`, `mac/progress.oil` | The [menu, field, slider and panel](../bootstrap/tools/omac/mac-app/menu.oil) and the optional canvas. The plain starter has empty hooks. |
| `Info.plist`, `AppIcon.icon/`, optional `Resources/` | Product identity, versions, icon and bundle resources. Review these separately from the source locks. |
| `START.md`, `.gitignore`, `.gitattributes` | Local instructions, generated output exclusions and [GitHub highlighting](../editors/vscode/#highlighting-on-github). |

Check the portable core and the UI separately. Build to a fresh path.

```sh
out=$(mktemp -d)
omac check Focus --checked
omac test Focus --checked
omac build Focus --checked -o "$out/countdown"
"$out/countdown"
omac check Focus --appkit --checked
omac api --appkit
```

The model receives a timestamp at each action. It subtracts elapsed time
and saturates at zero, so a late timer event still yields the right
answer. The tests inject pause, resume, clock regression and completion
without opening a window or sleeping. Keep OS effects in the entry point.
For a new platform add a thin adapter to the same model.

After changing a source, inspect the lock candidates. A UI-only change
should leave `Oil.lock` unchanged. Editing the model changes both locks.

```sh
out=$(mktemp -d)
omac lock Focus > "$out/Oil.lock"
omac lock Focus --appkit > "$out/App.lock"
diff -u Focus/Oil.lock "$out/Oil.lock" || test "$?" -eq 1
diff -u Focus/App.lock "$out/App.lock" || test "$?" -eq 1
```

Review the changed paths, hashes and source diff. After accepting them,
copy the candidates into the project, run the tests and try the app.

```sh
cp "$out/Oil.lock" Focus/Oil.lock
cp "$out/App.lock" Focus/App.lock
omac test Focus --checked
omac dev Focus --checked
```

## Keep the model portable

Linux [odriver](../bootstrap/tools/odriver/) and the
[Windows project driver](../bootstrap/targets/windows/#locked-projects)
can open the same `Oil.pack`. On Linux, `odriver test Focus --checked`
runs the model tests. On Windows, use
`oil.exe project test Focus -o tests.exe` and run `tests.exe`. For
[Wasm](../bootstrap/targets/wasm/) pass `src/timer.oil` then
`src/main.oil` to the generator. Both modes print the same number.
These paths use the headless program. The AppKit controls run on macOS.

On x64 or ARM64 Linux the checkout launcher automatically builds a Linux
driver targeting Apple silicon. It can generate all four variants, check
both locks and produce the Mac object and runtime without an Apple SDK.
Use `omac test Focus --checked -o NEW` to emit a Mac test runner for later
execution. Run `doctor`, `dev`, `profile` and `bundle` on the Mac.

## How AppKit connects to Oil

Write Oil code against the [typed AppKit interface](../bootstrap/targets/macos/appkit/).
The driver supplies the Objective-C delegate, event loop and link inputs.
Project code needs no compiler patches, assembly or selector strings.
For example, this is a complete alternative `mac/window.oil` for the plain
starter. Review and refresh `App.lock` after replacing it.

```oil
fn mac_event(kind: u64, control: u64, x: i64, y: i64, now: u64) -> unit needs { native } {
    if kind == 1 {
        mac_button(2, "Click me", " ");
        mac_place(2, 40, 40, 160, 36)
    };
    if kind == 2 && control == 2 { mac_text(2, "It works") }
}

fn main() -> unit needs { native } {
    mac_window("Hello", 240, 140)
}
```

`omac object` emits an ARM64 Mach-O `MH_OBJECT` instead of a complete
executable. The default uses `Oil.pack` and exports `_main`. With
`--appkit` the driver switches to `App.pack`, checks the callback and
imports versioned functions from the host. For a manual link on the Mac,
use the *same driver* for the object and host.

```sh
out=$(mktemp -d)
omac object Focus --appkit --checked -o "$out/Focus.o"
omac runtime --appkit > "$out/AppKit.m"
xcrun --sdk macosx clang -arch arm64 -mmacosx-version-min=13.0 \
  -fobjc-arc -Wall -Werror -Wundeclared-selector -O2 \
  "$out/Focus.o" "$out/AppKit.m" -framework AppKit -o "$out/Focus"
```

This produces a standalone executable for inspection. Use `omac bundle`
for the application structure, metadata, resources and signing.

## Builds and performance

```sh
omac profile Focus --press 2 --seconds 2 --json
omac bundle Focus --release --json
omac bundle Focus --release --dmg
```

The SDK commands always run the model tests, check the Mac target and
emit a fresh `--checked` object. Build trusted, stable sources. Use an
existing parent and a new `-o /path/to/Focus.app` or take the unique
path printed under `Focus/.build/`. The adjacent disk image contains
the app and an Applications link. `--release` optimizes the SDK host.
The default signature is local and ad hoc.

`profile` creates a separate instrumented app in a graphical login
session. It measures process launch through the first hidden AppKit
display, samples the initial state, presses a button by ID (2 is Start)
and takes another sample. Omit `--press` to leave the app alone. Reports
include CPU time, resident memory, physical footprint, timer events,
frame copies and bitmap allocations. These are process measurements.
Test the visible window and interactions separately.

The [Apple silicon measurements](../bench/agent/mac-app/) include the
first build with an empty driver data cache, 15 repeated builds per
starter and separate disk image and runtime samples. Compare the same
driver and lock hashes. The JSON separates compilation, SDK lookup,
resource preparation, host compilation, link, signing and packaging.

* The checkout launcher verifies the host seed against `bootstrap/SHA256SUMS`.
  With `OMAC_REVISION`, it also checks HEAD and each driver input against
  the exact Git tree. Set this value to a trusted full revision. Unset it
  while developing the compiler itself. The installed executable only
  needs the SDK for host commands and can run outside the checkout.
* Driver and SDK caches are private to the user. The defaults are
  `~/Library/Caches/org.oillang.omac` and, for the Linux cross driver,
  `~/.cache/oil/omac`. Use `OMAC_CACHE_DIR` to isolate a build. Keep this
  directory trusted. Matching files are rehashed on reuse.
* `--fresh` bypasses cached SDK discovery, the compiled host and generated
  icon. A changed SDK, host, compilation mode or icon invalidates the
  corresponding entry. Source locks and tests are always checked.
* The default icon uses the starter's SVG and gradient to generate an
  `.icns` with Command Line Tools. Supply `AppIcon.icns` for a replacement
  or use `--composer` with a compatible Xcode `actool` and `AppIcon.icon`.
  A `Resources/` directory holds extra regular files.

## Distribution

Choose your own bundle identifier, product name, version and increasing
build number in `Info.plist`. Check all resources and the licenses.
A locally signed build is suitable for testing. For direct distribution,
use an existing Developer ID Application identity and a Keychain profile
set up for [Apple notarization](https://developer.apple.com/documentation/security/notarizing-macos-software-before-distribution).
Keep private keys and credentials out of source, logs and command arguments.

**The following command submits the app and DMG to Apple.** Set
`DEVELOPER_ID` to the full identity name starting with
`Developer ID Application: ` and `NOTARY_PROFILE` to the profile name.

```sh
omac bundle Focus --release --dmg --json \
  --identity "$DEVELOPER_ID" --notary-profile "$NOTARY_PROFILE"
```

The driver signs nested helpers before their enclosing framework and
app, verifies with `codesign`, waits for acceptance, staples and validates
the app, then creates the image and repeats signing and notarization for
the DMG. It checks both with `spctl`. The report separates `sign`,
`appAppleWait`, `appStaple`, `diskImage`, `diskSign`, `dmgAppleWait` and
`dmgStaple`. With just `--identity` it signs without submitting.
Verify the final artifacts on a separate Mac before distribution.

### Optional Sparkle updates

1. Obtain and verify a [Sparkle 2 distribution](https://sparkle-project.org/documentation/).
   Keep its license beside `Sparkle.framework` as `LICENSE` or supply
   `Resources/Sparkle-LICENSE.txt`. Pin the framework version and hash
   separately from Oil.
2. Set `SUFeedURL` to your HTTPS appcast and `SUPublicEDKey` to your
   base64-encoded 32-byte Ed25519 public key. Use the same bundle ID and
   key across upgrades. Keep the private key with the publisher.
3. Add `--sparkle /path/to/Sparkle.framework` to the bundle command.
   The driver verifies and embeds the framework and adds **Check for
   Updates**. `dev` and `profile` omit the feed in their generated plists.
4. [Sign the update and prepare the appcast](https://sparkle-project.org/documentation/publishing/)
   separately. Test the exact archive against a disposable older installation.
   Verify the new executable and version before publishing the feed.

The driver never fetches a framework or publishes an update. The
[Pomodora case study](https://github.com/nearbycoder/Pomodoro/blob/main/Docs/MacApp.md)
uses an earlier project-local adapter and documents the work that motivated
this driver. Its [timings](https://github.com/nearbycoder/Pomodoro/blob/main/Docs/Performance.md)
apply to that app and toolchain.

## Verification

Run from the Oil root. The first command verifies the affected driver.
For native interaction and disk packaging add the environment flags in
the second command on a Mac with a logged-in desktop. Set
`OMAC_TEST_SPARKLE` to the extracted Sparkle distribution directory to
exercise a local upgrade too. That optional test uses `swiftc`, a temporary
key, a loopback feed and two disposable apps.

```sh
bootstrap/tools/omac/verify.sh
OMAC_TEST_UI=1 OMAC_TEST_PACKAGE=1 bootstrap/targets/macos/verify.sh
```

At [the driver revision](https://github.com/nearbycoder/oil/commit/81fd199a47bacfc1f0299d2e4f506ea45b1c25fa)
an Apple M6 running macOS 27.3 and Command Line Tools with SDK 27.2
reproduced the driver, linked the objects, ran the core and exercised
the controls, keys, resize, callbacks, lifecycle notifications, menu,
panel, field, slider and canvas. Probes use real AppKit controls in a
hidden window and inject events, including sleep and wake notifications.
The suite mounted the DMG read-only, checked the app and upgraded a local
build from 1 to 2 with Sparkle 2.11.0. The [portable checks](../bootstrap/tests/portable-03/)
and [installation replay](../bootstrap/tests/install-03/) cover the
headless project across targets.

Full Xcode icon compilation, an actual sleep cycle, accessibility tools,
Developer ID signing and real notarization remain unverified. The signing
order and accepted and rejected notarization responses have simulated
tests. The macOS 13 minimum is a deployment target. The native runs above
used macOS 27.3.
