// Each lesson compiles as one source. scripts/lab.mjs bundles the named
// dependencies from bootstrap/lib in order, ahead of the editable caller.
export const examples = [
  {
    id: "contours", group: "Live apps", title: "Contour map",
    guide: "Move the slider to change the spacing between rings. Oil reads cell 0 and paints all 12,288 pixels. Try replacing + with ^ between the two squares.",
    control: "Spacing", initial: 22,
    source: `fn main() -> unit needs { native } {
    let gap = 12 + (cell(0) & 127);
    for y in range(96) {
        for x in range(128) {
            let u = ((x / 32 % 2) * 31 ^ x) & 31;
            let v = ((y / 32 % 2) * 31 ^ y) & 31;
            let r = (u * u + v * v) / gap % 8;
            let ink = if r < 3 { 4285056767 } else {
                if r == 4 { 4290828897 } else { 4280816918 }
            };
            let p = pixel_store(y * 128 + x, ink);
        }
    }
}`,
  },
  {
    id: "turn", group: "Live apps", title: "Quarter turn",
    guide: "Slide the orange point left or right through zero. The mint point shows a clockwise quarter turn around the white center. Try changing -24 to 12 in the source.",
    control: "Start x", min: -36, max: 36, initial: -18,
    source: `fn main() -> unit needs { native, stdout } {
    let x = clamp(cell_i64(0));
    let y = put_cell_i64(1, -24);

    // On a screen, positive y points down.
    let rx = put_cell_i64(2, -y);
    let ry = put_cell_i64(3, x);
    print(f"Start  ({x}, {y})");
    print(f"Turn   ({rx}, {ry})");

    grid();
    arm(x, y, 4283476479);
    arm(rx, ry, 4291881825);
    dot(0, 0, 2, 4294965752)
}

fn clamp(n: i64) -> i64[-36..=36] {
    if n < -36 { -36 } else {
        if n > 36 { 36 } else { n }
    }
}

fn arm(x: i64[-36..=36], y: i64[-36..=36], ink: u32) -> unit needs { native } {
    dot(x / 4, y / 4, 1, ink);
    dot(x / 2, y / 2, 1, ink);
    dot(3 * x / 4, 3 * y / 4, 1, ink);
    dot(x, y, 3, ink)
}

fn dot(x: i64[-36..=36], y: i64[-36..=36], r: u8, ink: u32) -> unit needs { native } {
    // Translate the 7 by 7 stamp to a positive pixel offset.
    let start = put_cell_i64(4, (45 + y) * 128 + 61 + x);
    let p = cell(4);
    if p < 12288 {
        for j in range(7) {
            let dy = if j < 3 { 3 - j } else { j - 3 };
            for i in range(7) {
                let dx = if i < 3 { 3 - i } else { i - 3 };
                if dx * dx + dy * dy <= r * r {
                    let pixel = pixel_store(p + j * 128 + i, ink);
                }
            }
        }
    }
}

fn grid() -> unit needs { native } {
    for row in range(96) {
        for col in range(128) {
            let ink = if row == 48 || col == 64 { 4285026116 } else {
                if row % 12 == 0 && col % 12 == 4 { 4282724393 } else { 4280686868 }
            };
            let p = pixel_store(row * 128 + col, ink);
        }
    }
}`,
  },
  {
    id: "packing", group: "Live apps", title: "Packing calculator",
    guide: "Each crate holds 12 pieces. Change the order size, then try a crate size of zero. The checked division returns an error that the caller handles.",
    control: "Pieces", initial: 42,
    files: ["checked/checked.oil"],
    source: `fn main() -> unit needs { native, stdout } {
    let total = cell(0);
    let size = 12;
    match checked_div_ceil(total, size) {
        ok(n) {
            write("Crates required  ");
            print(n);
            write("Pieces ordered   ");
            print(total)
        }
        err(code) { print("Check the crate size") }
    }
}`,
  },
  {
    id: "hello", group: "Language", title: "Hello, Oil",
    guide: "Write keeps the cursor on the same line. Print adds a newline. Edit the greeting or the arithmetic and run it again.",
    source: `fn main() -> unit needs { stdout } {
    write("Hello, Oil!  ");
    print(6 * 7)
}`,
  },
  {
    id: "readings", group: "Language", title: "Stop readings · Oil 0.4",
    guide: "A stop can be closed or open with nobody waiting. Change none in the loop to some(9) and run again. The two tests run in the downloadable project.",
    source: `// A closed stop has no count. An open stop can have zero passengers.
enum Reading<T> { Open(T), Closed }

fn reading(count: option<u64>) -> Reading<u64> {
    match count {
        some(n) { Reading.Open(n) }
        none { Reading.Closed }
    }
}

fn test_empty_platform() -> bool {
    match reading(some(0)) {
        Reading.Open(n) { n == 0 }
        Reading.Closed { false }
    }
}

fn test_closed_stop() -> bool {
    match reading(none) {
        Reading.Open(n) { false }
        Reading.Closed { true }
    }
}

fn main() -> unit needs { stdout } {
    for i, count in [some(42), none, some(0)] {
        match reading(count) {
            Reading.Open(n) { print(f"Stop {i}: {n} waiting") }
            Reading.Closed { print(f"Stop {i}: closed") }
        }
    }
}`,
  },
  {
    id: "effect", group: "Language", title: "Fix a missing effect",
    guide: "This example fails on purpose. Jump to the call, then add needs { stdout } after unit to declare the effect. The compiler checks each edit.",
    source: `fn main() -> unit {
    print("Ready for takeoff")
}`,
  },
  {
    id: "records", group: "Language", title: "Update a record",
    guide: "Copy the unchanged fields with ..first. Change the stop count in the second record and compare the two outputs.",
    source: `record Route(id: u64, stops: u64);

fn show(route: Route) -> unit needs { stdout } {
    write(route.id);
    write(" · stops ");
    print(route.stops)
}

fn main() -> unit needs { stdout } {
    let first = Route(id: 2, stops: 8);
    let next = Route(stops: 12, ..first);
    show(first);
    show(next)
}`,
  },
  {
    id: "options", group: "Language", title: "Missing or out of range?",
    guide: "The first sensor reports zero. The second has no reading. The fourth index is outside the array. Change the range to visit fewer sensors.",
    source: `fn main() -> unit needs { stdout } {
    let readings = [some(0), none, some(42)];
    for i in range(4) {
        match array_get(readings, i) {
            ok(item) {
                match item {
                    some(n) { print(n) }
                    none { print("missing") }
                }
            }
            err(index) { print("out of range") }
        }
    }
}`,
  },
  {
    id: "hex", group: "Standard library", title: "Decimal to hex",
    guide: "Convert a string of digits into lowercase hex. Try an empty string, a negative number or a value above the unsigned 64-bit limit.",
    files: ["ascii.oil", "parse.oil", "parse_u64.oil", "hex.oil"],
    source: `fn main() -> unit needs { native, stdout } {
    match parse_decimal_u64("3735928559") {
        ok(n) {
            for i in range(hex_len(n)) {
                let b = emit_byte(hex_byte(n, i));
            };
            print("")
        }
        err(code) {
            write("Invalid input, code ");
            print(code)
        }
    }
}`,
  },
  {
    id: "text", group: "Standard library", title: "Read UTF-8 bytes",
    guide: "A prefix can contain non-ASCII letters. The decimal parser reports the first invalid byte. Move the accented character to see the offset change.",
    files: ["portable/types.oil", "portable/text.oil"],
    source: `fn main() -> unit needs { stdout } {
    if portable_starts_with("café noir", "café") {
        print("Prefix matched")
    };
    match portable_decimal("12é4") {
        ok(n) { print(n) }
        err(problem) {
            match problem {
                PortableNumberError.Empty(i) { print("empty") }
                PortableNumberError.Digit(i) { print(i) }
                PortableNumberError.Overflow(i) { print("overflow") }
            }
        }
    }
}`,
  },
  {
    id: "map", group: "Standard library", title: "A three-slot map",
    guide: "Store a zero at key 7. Compare the updated map to the original, then change some(0) to none to remove the entry.",
    files: ["portable/types.oil", "portable/map.oil", "portable/collection.oil"],
    source: `fn lookup(table: PortableMap<u64>) -> unit needs { stdout } {
    match portable_get(table, 7) {
        some(value) { print(value) }
        none { print("absent") }
    }
}

fn main() -> unit needs { stdout } {
    let old = portable_empty();
    match portable_set(old, 7, some(0)) {
        ok(next) { lookup(next); lookup(old) }
        err(problem) { print("update failed") }
    }
}`,
  },
  {
    id: "packet", group: "Standard library", title: "Pack a binary word",
    guide: "Write 258 in big-endian order and read it back. Try an offset of 1 in the writer. Both bytes must fit before either can change.",
    files: ["portable/types.oil", "portable/binary.oil"],
    source: `fn main() -> unit needs { native, stdout } {
    let data = packed_slice(0, 2);
    match portable_write_u16be(data, 0, 258) {
        ok(end) {
            print(packed_get(0));
            print(packed_get(1));
            match portable_read_u16be(data, 0) {
                ok(n) { print(n) }
                err(problem) { print("bad read") }
            }
        }
        err(problem) { print("bad write") }
    }
}`,
  },
  {
    id: "stream", group: "Standard library", title: "Decode a byte stream",
    guide: "The decoder has already seen a high byte of 1. Give it the low byte or replace ok(some(2)) with ok(none) to signal early end of input.",
    files: ["portable/types.oil", "portable/stream.oil"],
    source: `fn main() -> unit needs { stdout } {
    match portable_step(some(1), ok(some(2))) {
        ok(step) {
            match step.word {
                some(n) { print(n) }
                none { print("waiting") }
            }
        }
        err(problem) { print("incomplete word") }
    }
}`,
  },
  {
    id: "time", group: "Standard library", title: "Elapsed time",
    guide: "Pass samples in the same time unit. Supply ok(13) to reverse the clock or err(5) to simulate a clock failure.",
    files: ["portable/types.oil", "portable/time.oil"],
    source: `fn main() -> unit needs { stdout } {
    match portable_elapsed(17, ok(59)) {
        ok(elapsed) { print(elapsed) }
        err(problem) {
            match problem {
                PortableTimeError.Clock(code) { print("no clock") }
                PortableTimeError.Reversed(n) { print("reversed") }
            }
        }
    }
}`,
  },
];
