# A first portable Oil 0.4 project

[Try this program in your browser](https://nearbycoder.github.io/oil/lab/?example=readings).
Each stop can report a passenger count or be closed. Replace `none` with
`some(9)` in [the loop](src/main.oil) and run it again. A count of zero
still means the stop is open.

```text
Stop 0: 42 waiting
Stop 1: closed
Stop 2: 0 waiting
```

The input array holds optional counts. The `reading` function maps each
one to a [generic enum](../../tests/native-enums/). The loop binds a
zero-based index and the value. The two `match` arms use
[interpolated output](../../tests/native-interpolation/). Both tests
exercise the same function as the application.

## Check and build

Download the [project driver](https://nearbycoder.github.io/oil/#start)
for your CPU and verify its SHA-256. In a matching checkout, run these
commands from this directory with `odriver` on your PATH. On Apple silicon
replace `odriver` with `omac`. Each output path must be new.

```sh
odriver check . --checked
odriver test . --checked -o tests
./tests
odriver build . --checked -o stops
./stops
```

On Windows x64, the compiler includes the project commands. Use PowerShell
with `oil.exe` on PATH. Stop on a failed check or test.

```powershell
oil.exe project check .
oil.exe project test . -o tests.exe
.\tests.exe
oil.exe project build . -o stops.exe
.\stops.exe
```

The [installation replay](../../tests/install-03/) runs both tests on
each native project path and compares each app to a direct compilation
of the source file. It also runs the same file through both Wasm modes
in Node and Chromium. The web lab uses the runtime mode.
