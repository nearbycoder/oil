# Generated result obligations

Run `bootstrap/tests/obligations/verify.sh` from the repository root with
Bash and Python 3 on Linux x64 or ARM64. It builds a temporary compiler
from [oil.oil](../../oil.oil). An optional directory argument selects
existing staged compilers named `oil-linux-x64` and `oil-linux-arm64`.
Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to the corresponding
user-mode emulator to exercise both hosts.

## What must agree

[programs.py](programs.py) generates 2,524 distinct functions.
[model.py](model.py) runs the fragments over their finite input domains.
Each execution records reads of live result bindings and checks them when
their scope exits. Copying reads the original and binds a new value.
Matching a field name, label or function name in the text has no effect.
For example, the projection `row.r` can determine the number of loop
visits without reading a result parameter named `r`.

The interpreter visits every iteration of the generated ranges, including
a fresh accumulator binding on each fold visit. A failed `try` returns
`err` from its block. Loop jumps unwind just the scopes they cross.
Generated `while` loops have immutable inputs and no writes. A back edge
repeats the same behavior forever, so only scopes already left can have
an uncovered exit. The model uses tags, booleans and small counts. It
doesn't simulate slice contents, prove alias safety or analyze callees.

[verify.py](verify.py) requires every function to pass ordinary checking
and `--strict-borrows`. With `--must-use` added to either mode, 846
functions must pass and 1,678 must report `discarded-result`. The runner
compares the exact location of the earliest unread declaration in each
body. Any disagreement fails and includes the generated function and
the model's witness inputs. Batches contain at most 32 functions to fit
the diagnostic limit of [collection mode](../multi/). The runner also
compares the executable bytes for all accepted functions built together
with both checks off and both on.

## Runtime precision probes

Four additional programs expose conservative rejections observed on
`d853660`. Each of these functions reads `r` on every execution, but
that build of `--must-use` reported `discarded-result` at its declaration.

```oil
enum Event { A(bool), B(bool) }
fn use(r:result)->unit { match r { ok(x){} err(e){} } }

fn boolean(r:result)->unit { let b=true; if b { use(r) } }
fn optionTag(r:result)->unit { let o=some(1); match o { some(x){use(r)} none{} } }
fn zero(r:result)->unit {
    match (fold i in range(0) with s=ok(1){s}) { ok(x){use(r)} err(e){} }
}
fn variant(r:result)->unit {
    match Event.A(true) { Event.A(x){use(r)} Event.B(y){} }
}
fn main()->unit {}
```

The runner instruments the read, compiles without the flag and runs each
probe with both `ok` and `err`. It verifies the observed tags and prints
every disagreement with the checked version. Only the specific rejection
at `r` is informational for these four probes. A different diagnostic,
wrong location, disagreement between borrow modes or missing runtime
read fails the suite. Use `verify.sh --exact` to make any remaining
conservative rejection fail too. The repository verification script requires
all four to pass on the current compiler.
