"""Reproducible Linux stdin workloads for the standalone Oil core utilities."""

from itertools import groupby

# Every program receives the same non-seekable input. The final group is
# a singleton and the last paste pair has no partner.
CASES = {
    "line_count": ("wc", ["-l"]),
    "byte_count": ("wc", ["-c"]),
    "first_lines": ("head", ["-n", "10000"]),
    "first_bytes": ("head", ["-c", "1048576"]),
    "last_lines": ("tail", ["-n", "1000"]),
    "last_bytes": ("tail", ["-c", "65536"]),
    "cut_field": ("cut", ["-d,", "-f2"]),
    "cut_bytes": ("cut", ["-b", "1-8"]),
    "unique_count": ("uniq", ["-c"]),
    "duplicates": ("uniq", ["-d"]),
    "paste_pairs": ("paste", ["-", "-"]),
    "paste_serial": ("paste", ["-s", "-d,"]),
    "upper": ("tr", ["a-z", "A-Z"]),
    "delete_digits": ("tr", ["-d", "0-9"]),
}


def fixtures():
    """Generate expected bytes independently, including separators and padding."""
    rows = [
        f"item-{j:05},region-{j % 31:02},request {j % 257:03} accepted".encode()
        for i in range(65537)
        for j in [i // 4]
    ]

    def lines(records):
        return b"".join(line + b"\n" for line in records)

    source = lines(rows)
    groups = [(row, len(list(run))) for row, run in groupby(rows)]
    outputs = {
        "line_count": f"{len(rows)}\n".encode(),
        "byte_count": f"{len(source)}\n".encode(),
        "first_lines": lines(rows[:10000]),
        "first_bytes": source[:1048576],
        "last_lines": lines(rows[-1000:]),
        "last_bytes": source[-65536:],
        "cut_field": lines(row.split(b",")[1] for row in rows),
        "cut_bytes": lines(row[:8] for row in rows),
        "unique_count": lines(b"%7d " % count + row for row, count in groups),
        "duplicates": lines(row for row, count in groups if count > 1),
        "paste_pairs": lines(
            row + b"\t" + partner for row, partner in zip(rows[::2], rows[1::2] + [b""], strict=True)
        ),
        "paste_serial": b",".join(rows) + b"\n",
        "upper": source.upper(),
        "delete_digits": source.translate(None, b"0123456789"),
    }
    return source, outputs
