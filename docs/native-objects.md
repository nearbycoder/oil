# Call Oil from C, C++ or Python

Move an edit from frame 186 to 201. At 30 fps, the chase shot gains half
a second and the following close-up loses the same amount. The two shots
still span frames 96 through 227. Can both stay nonempty? How much of the
camera animation needs a new evaluation?

[Try the shot cut in the browser](https://nearbycoder.github.io/oil/?example=cut#playground).
Drag the cut to each end to see what happens when a shot has no frames
left. [Try matching a camera name](https://nearbycoder.github.io/oil/?example=camera#playground)
to see how an editor can turn text into a checked camera ID. Then
compile the [Oil functions](../examples/cut.oil) locally and
call the same machine code in a native editor and a Python tool. Each
call runs in the caller's process. You can also [return a material
record](#return-a-material-record) or [ease a camera move](#ease-a-camera-move).

## Build the example on Linux

Use a checkout containing this guide, a recent stable Rust toolchain,
Clang and a C compiler. The object and header targets are additions to
the **Rust reference CLI** after the v0.4.2 release. The downloadable
self-hosted compilers use different targets. Check the exact compiler
in the checkout and record its revision.

From the repository root, run these commands in one shell.

```sh
set -eu
git rev-parse HEAD
cargo build --release --locked
oil=./target/release/oil
"$oil" describe
```

Look for `"profile":"reference"`, `targets.object.abi` equal to
`oil.c.v1` and `targets.object.borrowedBytes` equal to `true`.
The package version alone cannot identify these features.

```sh
src=examples/cut.oil
out=$(mktemp -d)
"$oil" check "$src" --json
"$oil" test "$src" --json
"$oil" eval "$src" valid_cut 96 201 228
"$oil" eval "$src" dirty_frames 96 228
"$oil" eval "$src" camera_id chase
"$oil" build "$src" -o "$out/cut.h" --target header
"$oil" build "$src" -o "$out/cut.o" --target object
```

The pure calls print `true`, `132` and `1`. The first frame belongs to the range
and the end frame is excluded. A cut at 96 or 228 would remove a shot.
The camera move in each shot depends on its duration, so all 132 frames
need new camera poses even though only 15 frames changed shots.

## Link the object

The [C caller](../examples/cut.c) includes the generated header. It
passes five bytes to `oil_camera_id` and checks `oil_valid_cut` before
calling `oil_dirty_frames`.

```sh
cc -std=c11 -Wall -Wextra -Werror -I"$out" examples/cut.c "$out/cut.o" -o "$out/demo"
"$out/demo"
```

The program prints `132`. C++ can use the same header and object. For a
C++17 check, copy the example with a C++ suffix and compile it unchanged.

```sh
cp examples/cut.c "$out/cut.cpp"
c++ -std=c++17 -Wall -Wextra -Werror "$out/cut.cpp" "$out/cut.o" -o "$out/demo-cpp"
"$out/demo-cpp"
```

## Load it from Python

The object is position independent, so a linker can put it in a shared
library. The [Python caller](../examples/cut.py) uses the standard library
and prints the same `132`.

```sh
cc -shared "$out/cut.o" -o "$out/libcut.so"
python3 -B examples/cut.py "$out/libcut.so"
```

Set both `argtypes` and `restype` explicitly. Use `ctypes.c_uint64`
for Oil's numeric parameters and scalar results. Check that frame
numbers are integers in
`0..=18446744073709551615` before conversion. An unsigned conversion can
wrap a negative or oversized input before Oil sees it.

For a Python `bytes` value, pass `name` and `len(name)` as
`ctypes.c_char_p` and `ctypes.c_size_t`. The byte count includes embedded
zeroes. In the example, `b"wheel"` selects camera 2 and `b"wheel\0"` selects
no camera. The caller also tests the non-UTF-8 byte `b"\xff"`.

## Return a material record

[Try the material picker](https://nearbycoder.github.io/oil/?example=surface#playground).
One lookup gives a renderer all five fields of a [surface](../examples/surface.oil).
The three color channels are in the range 0 to 255. A roughness of 260
means 0.260. An unknown name selects neutral gray.

```oil
record Surface(red: u8, green: u8, blue: u8, roughness: u16[0..=1000], metallic: bool);
```

The declaration `export native fn surface(name: bytes) -> Surface`
produces a C function named `oil_surface` and a type named
`oilc_result_surface`. The [C and C++ example](../examples/surface.c)
allocates that type and passes its address and size. For example, to
read the blue material, use the generated `surface.h` and call

```c
const uint8_t name[] = {'b', 'l', 'u', 'e'};
oilc_result_surface rec;
uint64_t ok = oil_surface(name, sizeof name, &rec, sizeof rec);
```

When `ok == 1`, `rec.field_red` is 24 and `rec.field_metallic` is 1.
Every field occupies one `uint64_t` in declaration order. The [Python
example](../examples/surface.py) mirrors the header with `ctypes.Structure`
and passes `ctypes.byref(rec)` and `ctypes.sizeof(rec)`.

Use the [reference CLI from this checkout](#build-the-example-on-linux).
Check that `targets.object.recordResults` and `targets.object.borrowedBytes`
are both `true` in its `describe` output. From the repository root, run
the following commands with C11, C++17 and Python 3 installed.

```sh
set -eu
oil=./target/release/oil
src=examples/surface.oil
out=$(mktemp -d)
"$oil" check "$src" --json
"$oil" test "$src" --json
"$oil" eval "$src" surface blue
"$oil" build "$src" -o "$out/surface.h" --target header
"$oil" build "$src" -o "$out/surface.o" --target object
cc -std=c11 -Wall -Wextra -Werror -I"$out" examples/surface.c "$out/surface.o" -o "$out/demo"
"$out/demo"
cp examples/surface.c "$out/surface.cpp"
c++ -std=c++17 -Wall -Wextra -Werror "$out/surface.cpp" "$out/surface.o" -o "$out/demo-cpp"
"$out/demo-cpp"
cc -shared "$out/surface.o" -o "$out/libsurface.so"
python3 -B examples/surface.py "$out/libsurface.so"
```

The evaluator prints the record as JSON. Each caller prints
`24 80 143 260 1`. The examples also check that
`blue` followed by a zero byte selects gray and that a rejected call
leaves the previous result intact.

## Ease a camera move

[Move the camera in the playground](https://nearbycoder.github.io/oil/?example=easing#playground).
At one quarter of the shot's duration, the camera has covered 15.625%
of its path. The [Oil function](../lib/camera.oil) uses the smoothstep
curve `u * u * (3 - 2 * u)` to start and finish at rest. It clamps finite
progress to the interval [0, 1]. NaNs, infinities and arguments wider
than 32 bits return the starting position.

The [binary32 library](language.md#binary32-arithmetic) represents
single-precision values as `u32` bit patterns. The [C and C++ caller](../examples/float32.c)
copies the bits with `memcpy`. The [Python caller](../examples/float32.py)
uses `struct.pack` and `struct.unpack`. Both pass the encoded number
through the ordinary `uint64_t` interface. A floating-point value of
0.25 travels as 1048576000 and 0.15625 returns as 1042284544.

Use the [reference CLI from this checkout](#build-the-example-on-linux).
In `oil describe`, check that `targets.object.binary32.module` names
`lib/float32.oil` and `representation` is `u32`. The example imports
[float32.oil](../lib/float32.oil) from the same directory. From the
repository root, run these commands.

```sh
set -eu
oil=./target/release/oil
src=lib/camera.oil
out=$(mktemp -d)
"$oil" check "$src" --json
"$oil" test "$src" --json
"$oil" eval "$src" camera_ease 1048576000
"$oil" build "$src" -o "$out/camera.h" --target header
"$oil" build "$src" -o "$out/camera.o" --target object
cc -std=c11 -Wall -Wextra -Werror -I"$out" examples/float32.c "$out/camera.o" -o "$out/demo"
"$out/demo"
cp examples/float32.c "$out/camera.cpp"
c++ -std=c++17 -Wall -Wextra -Werror "$out/camera.cpp" "$out/camera.o" -o "$out/demo-cpp"
"$out/demo-cpp"
cc -shared "$out/camera.o" -o "$out/libcamera.so"
python3 -B examples/float32.py "$out/libcamera.so"
```

The evaluator prints `1042284544` and all three callers print `0.15625`.
To check the same export with Node.js, Clang's wasm32 target and
`wasm-ld`, continue in the same shell. The Wasm call returns
`1042284544n`.

```sh
"$oil" build "$src" -o "$out/camera.wasm" --target wasm
node -e '
  const bytes = require("node:fs").readFileSync(process.argv[1]);
  const { exports: camera } = new WebAssembly.Instance(new WebAssembly.Module(bytes));
  console.log(camera.camera_ease(1048576000n));
' "$out/camera.wasm"
```

### When objects use hardware

In `targets.object.binary32`, the `hardware` field names the supported
path `clang-linux-x86_64-sse2`. The `fallback` field names the portable
implementation `integer`. These fields describe compiler capabilities.

On Linux x86-64 with Clang and SSE2, the object compiler recognizes
`f32_native_add`, `f32_native_sub`, `f32_native_mul` and `f32_native_div`
when the checked functions and their dependencies match the shipped
definitions. Changing the implementation makes that operation follow
the edited Oil code. A matching name alone is insufficient.

The hardware path requires round-to-nearest with ties to even, gradual
underflow and masked floating-point traps. It restores the caller's
sticky exception flags. NaN results go through the integer implementation
to retain the library's payload rules. Other environments, the evaluator
and Wasm use integer arithmetic. The C interface stays the same.

## The oil.c.v1 contract

| Oil source | C interface |
| --- | --- |
| `export fn NAME` or `export native fn NAME` | Global symbol `oil_NAME` with C linkage |
| Unrestricted `u64` parameter | `uint64_t` |
| `bytes` parameter in `export native fn` | `const uint8_t *` followed by `size_t` |
| Unsigned return, including a checked subrange | `uint64_t` |
| `bool` return | `uint64_t`, 0 for false and 1 for true |
| Flat record return in `export native fn NAME` | Two final arguments, `oilc_result_NAME *result` and `size_t result_size`. The `uint64_t` return indicates success. |

Both targets check the whole module and require at least one pure export.
An ordinary `export fn` keeps the [Wasm signature rules](language.md#entry-points-and-execution).
Use `export native fn` for byte inputs, record results or functions that
should stay out of the Wasm export table. An export must accept every possible
unsigned argument. Validate a narrower application range inside Oil
before calling a helper. Neither form accepts records as arguments,
returns bytes or declares effects.

### Borrowed bytes

Each byte parameter expands in place to a pointer and its length in bytes.
For example, the generated header contains this declaration.

```c
uint64_t oil_camera_id(const uint8_t *arg_name, size_t len_name);
```

The host owns the buffer. Keep it readable and unchanged until the call
returns. Oil can read and slice the supplied span and retains no pointer.
The buffer needs neither UTF-8 encoding nor
a terminating zero. `(NULL, 0)` is an empty span.

A null pointer with nonzero length, a length above `PTRDIFF_MAX` or a
span whose end would wrap the address space returns zero before Oil runs.
For this reason a scalar result from a function that takes bytes must be
`bool` or a numeric range that includes zero. The guard cannot verify that a non-null
pointer names a live allocation of sufficient size. Passing valid storage
remains the host's responsibility.

### Record storage

An exported record can contain unsigned numbers and booleans. The
generated type belongs to the exporting function. A field named `red`
becomes `field_red`. Boolean fields use 0 or 1. The status is separate,
so a numeric field can have a lower bound above zero.

Supply a dedicated, writable object of the generated type for the whole
call. Pass its exact size in bytes. The wrapper returns 1 after writing
the record. It returns 0 and leaves storage untouched on these errors.

- An input span fails a check.
- The output pointer is null or misaligned, or the size is incorrect.
- The output range would wrap the address space or overlap a nonempty
  input span.

The caller remains responsible for the allocation's actual capacity,
lifetime and writability.

### Linking

An unrelated `main` can stay in the source. The host owns the entry point.
Keep `--host` and `--lib` for [native executables that call trusted
extensions](language.md#native-extensions). Object and header builds reject
these flags. Use a distinct exported name per function when linking
multiple Oil modules into one program.

Generate both files from the same source revision and compiler. Rebuild
the pair when a signature or imported module changes. Link the object on
a compatible architecture and operating system. Run the actual host as a
final check, since Oil cannot verify a hand-written foreign declaration.

### Linux section cleanup

On Linux, the reference CLI passes `-ffunction-sections` and
`-fdata-sections` automatically for `--target object`. Check
`targets.object.separateSections` in `oil describe`. The object still
provides all exports. A C or C++ caller can add `-Wl,--gc-sections`
at the final link to discard unreachable sections. Shared libraries
retain publicly visible exports by default.

For an Oil executable, check that `targets.native.gcSections` is
`true` and `targets.native.gcSectionsFlag` is `--gc-sections`. The
following Linux build opts in to both compiler flags and the linker
option. It prints `96`.

```sh
out=$(mktemp -d)
./target/release/oil build examples/flight.oil -o "$out/flight" --gc-sections
"$out/flight"
```

Default executable linking is unchanged. Only a Linux reference CLI
executable build accepts the Oil flag. Omit it for `run`, header, object
and Wasm. If a host discovers functions by name or scans a registration
table, its linker may need explicit retention rules for those symbols or
sections. Exercise that lookup in the linked program.
