export const cut = [
  "Shot cut",
  "Moving the cut from frame 186 to 201 extends the chase by half a second at 30 fps. Both camera moves change, so Oil returns 132 frames. Drag to either end to see an empty shot return 0.",
  `const CUT: u64 = 201;
fn demo() -> u64 {
    if valid_cut(96, CUT, 228) {
        dirty_frames(96, 228)
    } else { 0 }
}

export fn valid_cut(first: u64, next: u64, end: u64) -> bool {
    first < next && next < end
}

export fn dirty_frames(first: u64, end: u64) -> u64 {
    if end > first { end - first } else { 0 }
}`,
];

export const camera = [
  "Camera name",
  'Change "chase" to "wheel" or another name. The native caller supplies a pointer and a byte count. In this editor Oil evaluates the same function directly.',
  `export native fn camera_id(name: bytes) -> u8[0..=2] {
    if equal(name, "chase") { 1 } else {
        if equal(name, "wheel") { 2 } else { 0 }
    }
}

fn demo() -> u64 {
    camera_id("chase")
}`,
];

export const easing = [
  "Camera ease",
  "Drag to set the shot time. Oil computes the camera position with the integer implementation of binary32. Output shows the raw bits as a decimal integer.",
  `use float32;
const TWO: u64 = 1073741824;
const THREE: u64 = 1077936128;
fn demo() -> u32 {
    camera_ease(1048576000)
}

export fn camera_ease(bits: u64) -> u32 {
    if bits > 4294967295 || !f32_is_finite(bits) || f32_cmp(bits, 0) != F32_GREATER {
        0
    } else {
        if f32_cmp(bits, F32_ONE) != F32_LESS {
            F32_ONE
        } else {
            // Smoothstep follows u * u * (3 - 2 * u).
            let square = f32_native_mul(bits, bits);
            let twice = f32_native_mul(TWO, bits);
            f32_native_mul(square, f32_native_sub(THREE, twice))
        }
    }
}`,
];

export const surface = [
  "Surface",
  'Choose a finish or edit the color values and run again. Oil checks each channel against 0–255 and roughness against 0–1000. An unknown name gives neutral gray.',
  `record Surface(
    red: u8, green: u8, blue: u8,
    roughness: u16[0..=1000], metallic: bool
);

fn demo() -> Surface {
    surface("blue")
}

export native fn surface(name: bytes) -> Surface {
    if equal(name, "blue") {
        Surface(24, 80, 143, 260, true)
    } else {
        if equal(name, "chrome") {
            Surface(242, 245, 250, 25, true)
        } else {
            Surface(128, 128, 128, 500, false)
        }
    }
}`,
];

export const samples = [
  [
    "Safe division",
    "Change 4 to 0, or remove the guard to see diagnostic E041.",
    `fn average(total: u64, count: u64) -> u64 {
    if count == 0 {
        0
    } else {
        total / count
    }
}

fn demo() -> u64 {
    average(512, 4)
}`,
  ],
  [
    "Game tick",
    "Try a speed above 31. The checker rejects it at the call site.",
    `fn step(x: u64[0..=1023], speed: u64[0..=31]) -> u64 {
    (x + speed) % 1024
}

fn demo() -> u64 {
    step(1012, 20)
}`,
  ],
  [
    "Byte hash",
    "Edit the string. Each byte is read with a statically checked index.",
    `fn hash(data: bytes) -> u64 {
    fold i in range(len(data)) with state = 14695981039346656037 {
        wrap_mul(state ^ at(data, i), 1099511628211)
    }
}

fn demo() -> u64 {
    hash("Oil")
}`,
  ],
  [
    "Typed failures",
    "Replace 12 with a word to see err(3), or use a very large quantity to test overflow.",
    `fn price(input: bytes) -> result {
    let quantity = try parse_u64(input);
    checked_mul(quantity, 250)
}

fn demo() -> result {
    price("12")
}`,
  ],
  [
    "Records",
    "Check the record layout in Agent JSON. Change the input to calculate a different total.",
    `record Stats(count: u64, total: u64);

fn demo() -> Stats {
    fold b in bytes("abc") with s = Stats(0, 0) {
        Stats(sat_add(s.count, 1), sat_add(s.total, b))
    }
}`,
  ],
  camera,
  easing,
  surface,
  cut,
  [
    "Bounds error",
    "This example fails on purpose. Change the index to 2 and run it again.",
    `fn demo() -> u64 {
    at("Oil", 3)
}`,
  ],
];
