# Run from a fresh build directory. Only launch the invoice fixture.
set startup-with-shell off
set disable-randomization off
set logging redirect on
file ./invoice

# After the Oil prologue, each frame holds the previous frame pointer
# followed by the saved return. Stop at main, before the startup code.
define callers
    if $arm64
        set $frame = (void **)$x29
    else
        set $frame = (void **)$rbp
    end
    printf "return %p\n", $frame[1]
    set $frame = (void **)$frame[0]
    printf "return %p\n", $frame[1]
end

catch syscall sched_yield
run
set $arm64 = $_isvoid($rbp)

# At syscall entry, yield_cpu has no frame of its own.
set logging file yield.stack
set logging enabled on
printf "pc %p\n", $pc
if $arm64
    printf "return %p\n", $x30
else
    printf "return %p\n", *(void **)$rsp
end
callers
set logging enabled off

# Let the syscall finish, then step the builtin's return instruction.
continue
stepi
set logging file resume.stack
set logging enabled on
printf "pc %p\n", $pc
callers
set logging enabled off
continue
printf "invoice exit %d\n", $_exitcode
