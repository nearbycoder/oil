# Replay locked project cache recovery on Linux

Run from the repository root with Bash, Python 3 and an executable temporary
directory. The first command runs the native host and any configured guest.
Use the second to require both on Linux x64. On ARM64 set `QEMU_X86_64`
instead.

```sh
bootstrap/tests/project-cache-replay/verify.sh
QEMU_AARCH64=/path/to/qemu-aarch64 bootstrap/tests/project-cache-replay/verify.sh --both
```

The [verifier](verify.py) runs the unmodified [oproject](../../tools/oproject/)
driver against temporary copies of the [tiles project](../../examples/tiles/).
It compares uncached reports and images with the first cached request and
subsequent hits, checks exit statuses and runs every published application.
A compiler wrapper records checks and builds independently of the hit flags.

The replay covers four interactions in one private cache per host.

1. Move the entry module from `src/main.oil` to `src/view.oil`. All four
   tests keep their names and positions. The old baseline must report the
   four missing and four added file/name pairs even after a green cached run.
2. Change the linked packager's own ASCII library so it rejects the new
   path. Interrupt a build of the original project after installing the
   new `opack` but before replacing its stamp. Revert the library and check
   that a test repairs the shared helper before a build reuses it.
3. Introduce both a discarded result and a conflicting borrow. Copy a
   permissive check, build or focused test entry to the corresponding
   rejected keys. Each stricter request must still produce its clean
   diagnostic, including with the combined flags in reverse order.
4. Change the right edge calculation without changing file size or mtime.
   Interrupt publication of the focused runner, application entry and
   repair of a truncated entry. The revised application must print 2,
   `test_clipped` must fail, and reverting the edit must restore 3.

A temporary `mv` wrapper targets only the driver PID at the current
`oproject-v1` rename boundaries. It sends SIGTERM after a rename or SIGKILL
just before one. Retries run with abandoned staging files still present.
The enclosing temporary directory owns all leftovers. These cases cover
process interruption and recovery, without simulating a filesystem crash.

As in the [driver tests](../../tools/oproject/verify.py), the guest seed,
helpers, test runners and applications run through user-mode QEMU while
Bash and filesystem operations stay native. Guest helper and runner entries
hold launchers for temporary ELFs named by digest. Application entries
contain the actual target images.
