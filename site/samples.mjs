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
  [
    "Bounds error",
    "This example fails on purpose. Change the index to 2 and run it again.",
    `fn demo() -> u64 {
    at("Oil", 3)
}`,
  ],
];
