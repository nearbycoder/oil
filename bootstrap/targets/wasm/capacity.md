# Sizing an Oil WebAssembly build

The default compiler targets small statically checked modules. For a larger
interactive scene, place `--runtime` before the first path. The compiler
still checks types and effects. This mode permits additional operations
with runtime checks, so the caller must handle traps.

| Per module | Default | `--runtime` |
| --- | ---: | ---: |
| Combined source bytes | 65,536 | 262,144 |
| Source functions, including exports | 256 | 1,024 |
| Decoded literal bytes | 65,536 | 65,536 |
| Function body buffer, bytes | 524,288 | 524,288 |

Each boundary between input files adds one line feed to the source count.
For example, three inputs totaling 262,142 bytes use the full runtime
allowance. These limits are independent. A small source can still exhaust
the code buffer. Host memory, cell storage and runtime snapshots do not
consume the literal pool.

Each source function has room for inclusive bounds on all 16 parameters
and its return type. A range annotation uses no additional Wasm local.
Each `let name = try expression;` uses one payload slot within the normal
64-slot limit. Bindings in the same block share one error exit.

Build one module per scene. Pass the dependencies and a small `main`
that calls setup and paint to the compiler in any file order. The
[Button integration check](verify-crude.sh) shows the full build and compares
the frame with the native program.

[verify-capacity.mjs](verify-capacity.mjs) checks exact fits and overflows,
including combined files, a chain spanning every function slot in each
mode, and a token-dense invalid input. The chain also checks that a call
back to the first function is rejected. The lexer reserves space for one
token per byte plus EOF. The final invalid example must reach the parser
and report its first byte. When a second compiler is available, the tests
compare both module bytes and rejection diagnostics.
