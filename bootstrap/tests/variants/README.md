# Checked enum payloads

The [import example](pass/imports/main.oil) matches a setting and uses
the selected record's bounded field as a divisor. A record must be declared
before the enum that uses it. A variant can also carry `u64`, `bool`, `bytes`
or an ordinary `slice`. A borrowed slice cannot escape through a variant.

The largest payload determines the space reserved for every variant.
A [seven-field record](pass/wide.oil) and its tag fill eight words.
Inside a [typed result](pass/typed.oil), the result tag takes another
word, leaving room for a record of up to six fields and the enum tag.

Run `bootstrap/tests/variants/verify.sh [SEEDS_DIRECTORY]` on Linux x64,
Linux ARM64 or Apple silicon. The default is `bootstrap/seeds`. Linux
compilers build both targets. Set `QEMU_AARCH64` or `QEMU_X86_64` to
the other architecture's emulator to execute both suites and compare
the images each compiler produces. Apple silicon runs the macOS seed.

The runner compares stdout with the checked-in examples, generates an
eight-variant program covering every record width, and checks rejection
messages in both `check --json` and `build`.
