# AppKit calls from Oil

Start with the [Mac app guide](../../../../docs/mac-apps.md).
`omac api --appkit` prints `oil.mac.api.v1` with the exact Oil types,
callback and event numbers supported by the running driver.
`omac runtime --appkit` emits the matching SDK source. Compile and check
the UI with `--appkit --checked`. All `mac_*` calls require `native`.

## Lifetime and events

Call `mac_window(title, width, height)` once in `main`. Specify 200×120
through 8192×8192 points. After `main` finishes, AppKit starts its event
loop. Create views on launch. Give each one a unique positive `u64`
ID. Zero is the main content view. The host owns up to 1,024 additional
views for the app's lifetime. A bad ID, control type, UTF-8 string or
frame is a runtime contract error with exit status 2.

Declare this public callback with the exact parameter types and include
its effects on `main`. The names of the parameters can vary.

```oil
fn mac_event(kind: u64, control: u64, x: i64, y: i64, now: u64) -> unit needs { native } {
    // Handle events here.
}
```

The host serializes callbacks on the main thread. Events generated
during a callback are queued. Do short work here. `now` is an absolute
reading of the monotonic millisecond clock including sleep. Use differences
for elapsed time. System time changes do not set the timer.

| Kind | Event | Data |
| --- | --- | --- |
| 1 | Launch | `x`, `y` give the initial content width and height. |
| 2 | Button | `control` identifies the pressed button. |
| 3 | Timer | Read `now` to account for delayed delivery. |
| 4 | Resize | `x`, `y` give the new content width and height. |
| 5, 6 | Active, inactive | Application activation changed. |
| 7 | Quit | The application will terminate. |
| 8 | Canvas press | `control` identifies the canvas. `x`, `y` are source bitmap pixels. |
| 9 | Submit | Read the text field named by `control`. |
| 10 | Slider | `control` identifies the slider. `x` is the rounded value. |
| 11, 12 | Sleep, wake | Workspace notifications. Refresh the model against `now` on wake. |

## Controls

* `mac_label(id, text, points, bold)` uses 6–256 point text.
  `mac_button(id, text, shortcut)` accepts an empty shortcut, a plain
  space or return, or a single Command-key equivalent such as `"r"`.
  Use `mac_text(id, text)`, `mac_clock(id, seconds)`,
  `mac_enable(id, enabled)` and `mac_focus(id)` to update controls.
  The focus call returns a boolean.
* `mac_place(id, x, y, width, height)` uses signed whole points from the
  parent’s top left. The coordinates can be negative up to magnitude
  1,048,576. Sizes are 0–32,768. Query `mac_x(id)`, `mac_y(id)`,
  `mac_width(id)` or `mac_height(id)` for rounded point values.
  `mac_scale_16()` returns the main window's backing scale in sixteenths.
* `mac_field(id, placeholder)` creates an editable field.
  `mac_input_size(id)` returns the UTF-8 length. Check
  `mac_input_size(id) < bytes_remaining()` before `mac_input(id)`.
  Each immutable snapshot consumes its bytes plus a NUL terminator in
  the shared 8 MiB append-only byte arena. Read on submit and avoid
  polling the field. Embedded NULs are unsupported.
* `mac_slider(id, label, min, max, initial)` takes an increasing unsigned
  32-bit range and an in-range initial value. Read `mac_value(id)` or
  update it using `mac_set_value(id, value)`.
* `mac_timer(ms)` replaces the single repeating timer. Use 10–86,400,000
  milliseconds or pass zero to stop it. `mac_close()` schedules app exit.
* `mac_status(id, text, width, height)` creates one menu bar item with a
  popover. `mac_panel(id, title, width, height)` creates one floating
  panel. Each content area can be 96×40 to 2048×2048 points.
  Move a control into a content area with `mac_attach(id, parent)`.
  Use `mac_show(parent, visible)` and `mac_visible(parent)` on the roots.
  After creating the status item, `mac_keep_alive(true)` hides the main
  window on close. Provide a way to reopen and quit from the menu.
* `mac_canvas(id, label)` creates a bitmap view. Pass `mac_pixels(id,
  start, width, height)` a row-major array of `0xRRGGBB` values, one
  workspace cell per pixel. It returns false for invalid extents. Each
  dimension is 1–4096 and the range must fit in 4,194,304 cells. The
  host copies the frame and reuses its bitmap for same-sized updates.
  See the [Crude example](../../../tools/omac/mac-app/crude/progress.oil).

## ABI and verification

The [object writer](../object.oil) emits `MH_OBJECT` with local code,
a zero-fill workspace, PAGE21 and PAGEOFF12 references to that workspace
and BRANCH26 relocations to versioned host symbols. Oil's normal stack
calling convention stays private to the object. The exported callback
restores workspace and argument state, keeps the stack aligned and saves
Darwin callee-saved registers. A private prefix holds process arguments
outside the Oil cell range.

[bindings.py](bindings.py) emits both the Oil signature table and the SDK
prototypes. [Apple's arm64 ABI](https://developer.apple.com/documentation/xcode/writing-arm64-code-for-apple-platforms)
uses independent integer and floating-point argument registers. Signed
geometry converts to `CGFloat`. A homogeneous `NSRect` crosses the boundary
in `d0` through `d3`. The [ARC host](runtime.m) uses declared Objective-C
classes and SDK selectors checked by Clang. Apps receive IDs and copied
values. Arbitrary message sends, framework imports and raw object pointers
are outside this interface.

[Driver tests](../../../tools/omac/app_tests.py) inspect the object before
linking, check invalid types, effects and callbacks, and compare Linux
and Mac output. The [ABI fixture](tests/abi.m) links against the actual
Oil [probe](tests/abi.oil). The [window fixture](tests/window.m) exercises
controls on Apple silicon. Run the [native checks](../../../../docs/mac-apps.md#verification)
after changing either side.
