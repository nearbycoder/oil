# Count visible map tiles

A game draws a row of 64-pixel tiles. The viewport starts at pixel 60
and ends just before pixel 132. It shows parts of tiles 0 and 2 and
all of tile 1, so [the program](src/main.oil) prints `3`.

[left.oil](src/left.oil) and [right.oil](src/right.oil) each define
`private fn edge`. The left edge rounds down and the right edge rounds
up. Both helpers are called through shared functions. Pass separate
files to the compiler to preserve the two scopes.

From a Linux x64 checkout, run these commands. For Linux ARM64 use
`oil-linux-arm64`, or use `oil-macos-arm64` on Apple silicon.

```sh
d=$(mktemp -d)
app=bootstrap/examples/tiles
bootstrap/seeds/oil-linux-x64 build "$app/src/main.oil" -o "$d/tiles"
"$d/tiles"
bootstrap/tools/oproject/oproject test "$app" --must-use --strict-borrows
bootstrap/tools/oproject/oproject test "$app" --only test_clipped
```

Tests include empty and reversed windows and the highest possible
unsigned endpoint. The explicit comparison before `wrap_sub` guarantees
the subtraction cannot wrap. The range checker currently tracks bounds
on individual values and cannot prove this relationship between two
function results.
