# Replay volume button clicks

[The mixer](src/mixer.oil) represents a callback as a named action with a
payload. For example, clicking volume up at level 2 produces
`Action.SetLevel(Level(3))`. Dispatch that action twice and the level
stays at 3. Click the button twice and the second click binds a new
action that sets the level to 4.

`on_click` returns `result<Action, ClickError>`. The `try` binding passes
through a missing control or a disabled endpoint with its original ID.
`dispatch` matches the result, applies the action or keeps the previous
state. Both functions are pure. Adding a new kind of action requires
updating the exhaustive matches in the dispatcher and the JSON writer.
The example uses no function pointers, closures or native workspace.

## Run it

From the repository root on Linux x64, Linux ARM64 or Apple silicon, run

```sh
project=bootstrap/examples/events
oil=bootstrap/tools/oproject/oproject
out=$(mktemp -d)
"$oil" test "$project"
"$oil" build "$project" -o "$out/events"
"$out/events" 231931 11 ""
```

[The CLI](src/main.oil) reads one click per ASCII digit. Every argument
starts a separate replay at level 2 with mute off. An empty argument
preserves the initial state. With no arguments it runs `231931`.

| ID | Control | Disabled when |
| --- | --- | --- |
| 1 | Volume down | Muted or already at 0 |
| 2 | Volume up | Muted or already at 5 |
| 3 | Toggle mute, preserving the level | Never |

The default replay raises the level to 3 and mutes. The down button is
disabled and button 9 is missing. Both clicks leave the mixer muted at
level 3. The last two clicks unmute and lower the volume to 2.

Each output line is a JSON object with the ordered `events` and the
`final` state. For example, `"$out/events" 2` prints

```json
{"events":[{"id":2,"action":{"setLevel":3},"state":{"level":3,"muted":false}}],"final":{"level":3,"muted":false}}
```

Successful events carry `setLevel` or `setMuted`. For a rejected click,
`error` replaces `action` and reports `disabled` or `missing`. Every digit
outside 1 through 3 is missing. A non-digit produces `"error":"invalid"`
and its numeric `byte` in place of `id`. Errors preserve the current state,
allow later clicks to run and leave the process exit status at zero.

## Verify

Run `python3 bootstrap/examples/events/verify.py` for four pure Oil tests
and 125 exact JSON comparisons. These include all ten IDs at each of the
12 mixer states. The Linux runner also builds for the other CPU. Set
`QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to the emulator path to
run the same replay checks there.
