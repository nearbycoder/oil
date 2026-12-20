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
call runs in the caller's process.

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
for every number and result. Check that frame numbers are integers in
`0..=18446744073709551615` before conversion. An unsigned conversion can
wrap a negative or oversized input before Oil sees it.

For a Python `bytes` value, pass `name` and `len(name)` as
`ctypes.c_char_p` and `ctypes.c_size_t`. The byte count includes embedded
zeroes. In the example, `b"wheel"` selects camera 2 and `b"wheel\0"` selects
no camera. The caller also tests the non-UTF-8 byte `b"\xff"`.

## The oil.c.v1 contract

| Oil source | C interface |
| --- | --- |
| `export fn NAME` or `export native fn NAME` | Global symbol `oil_NAME` with C linkage |
| Unrestricted `u64` parameter | `uint64_t` |
| `bytes` parameter in `export native fn` | `const uint8_t *` followed by `size_t` |
| Unsigned return, including a checked subrange | `uint64_t` |
| `bool` return | `uint64_t`, 0 for false and 1 for true |

Both targets check the whole module and require at least one pure export.
An ordinary `export fn` keeps the [Wasm signature rules](language.md#entry-points-and-execution).
Use `export native fn` for functions that take byte inputs or should
stay out of the Wasm export table. An export must accept every possible
unsigned argument. Validate a narrower application range inside Oil
before calling a helper. Returning bytes, exposing records and declaring
effects are each forbidden.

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
For this reason a function that takes bytes must return `bool` or a
numeric range that includes zero. The guard cannot verify that a non-null
pointer names a live allocation of sufficient size. Passing valid storage
remains the host's responsibility.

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
