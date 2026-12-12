# Native game and frame verification

Run the same test on a Linux build host and an Apple silicon Mac. From
the repository root, select the compiler that runs natively on each host.

```sh
sh bootstrap/targets/macos/tests/game/run.sh bootstrap/seeds/oil-linux-x64
sh bootstrap/targets/macos/tests/game/run.sh bootstrap/seeds/oil-macos-arm64
```

On ARM64 Linux, use `oil-linux-arm64`. To test a new compiler generation,
pass its path instead. The runner accepts an optional second argument
pointing to [the library directory](../../../../lib/). A copied bundle
only needs `game/*.oil`, `game/tests/oracle.py` and `raster/*.oil` there.
Python 3 runs the checks and macOS verifies each executable with `codesign`.

[Firefly Ferry](../../../../lib/game/example.oil) simulates and replays
the trip before reporting its outcome. The [independent model](../../../../lib/game/tests/oracle.py)
checks the boat, dock, lantern and replay counts for nine game seeds,
including 128-frame inputs. It also checks invalid arguments.

[Dusk Relay and Solstice](../../../../lib/raster/) emit 480 × 270 and
640 × 360 binary PPM frames. The test checks their headers, byte counts
and complete SHA-256 digests against the [Linux references](../../../../lib/raster/verify.sh).
If a rendering change intentionally modifies pixels, inspect both frames
and rerun the Linux raster tests before updating the two sets of hashes.
