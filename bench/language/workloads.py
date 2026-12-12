"""Deterministic Oil programs with one complete function declaration per line."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Case:
    name: str
    files: dict[str, bytes]
    stdout: bytes
    forward: Case | None = None

    def with_reverse_order(self):
        # Keep each declaration and its file intact. Reverse file order in
        # argv and declaration order in each file to put main first.
        files = {}
        for name in reversed(self.files):
            lines = self.files[name].splitlines(keepends=True)
            if not all(line.startswith(b"fn ") and line.endswith(b"}\n") for line in lines):
                raise ValueError("expected one generated function per line")
            files[name] = b"".join(reversed(lines))
        forward = Case(self.name + "-forward", files, self.stdout)
        return Case(self.name, self.files, self.stdout, forward)

    def arguments(self, target):
        return ["build", *self.files, "-o", "image", "--target", target]


def main(expr):
    return f"fn main() -> unit needs {{ stdout }} {{ print({expr}) }}\n"


def total(terms):
    # A balanced expression keeps parser depth logarithmic even with thousands
    # of distinct calls in one function.
    while len(terms) > 1:
        terms = [
            f"wrap_add({left}, {right})"
            for left, right in zip(terms[::2], terms[1::2], strict=True)
        ]
    return terms[0]


def many_functions():
    count = 8192
    source = "".join(f"fn id{i}() -> u64 {{ {i} }}\n" for i in range(count))
    source += main(f"wrap_add(id0(), wrap_add(id{count // 2}(), id{count - 1}()))")
    return Case(
        "many_functions", {"main.oil": source.encode()}, f"{count // 2 + count - 1}\n".encode()
    )


def fanout():
    count = 2048
    source = "".join(
        f"fn leaf{i}(x: u64) -> u64 {{ wrap_mul(x, {i}) }}\n" for i in range(1, count + 1)
    )
    source += main(total([f"leaf{i}({i})" for i in range(1, count + 1)]))
    squares = count * (count + 1) * (2 * count + 1) // 6
    return Case("fanout", {"main.oil": source.encode()}, f"{squares}\n".encode())


def deep_chain():
    count = 2048
    lines = ["fn stage0() -> u64 { 1 }\n"]
    value = 1
    for i in range(1, count):
        lines.append(f"fn stage{i}() -> u64 {{ wrap_add(wrap_mul(stage{i - 1}(), 31), {i}) }}\n")
        value = (value * 31 + i) % (1 << 64)
    lines.append(main(f"stage{count - 1}()"))
    return Case("deep_chain", {"main.oil": "".join(lines).encode()}, f"{value}\n".encode())


def repeated_files():
    # The seed shares a single namespace. Repeat the body, keeping names unique.
    files = {}
    calls = []
    result = 0
    for part in range(32):
        source = "".join(
            f"fn copy{part}_{i}(x: u64) -> u64 {{ wrap_add(wrap_mul(x, 3), 7) }}\n"
            for i in range(64)
        )
        files[f"part{part:02}.oil"] = source.encode()
        for i in (0, 63):
            arg = part * 64 + i
            calls.append(f"copy{part}_{i}({arg})")
            result += 3 * arg + 7
    files["main.oil"] = main(total(calls)).encode()
    return Case("repeated_files", files, f"{result}\n".encode())


def generate():
    return [many_functions(), fanout(), deep_chain(), repeated_files()]
