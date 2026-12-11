"""Command-level binary pipelines and invalid terminal groups."""
import base64
import random


def base64_stream():
    rng = random.Random(4648)
    cases = []
    for size in (0, 1, 2, 3, 8191, 8192, 49150, 49151, 49152, 49153, 49154, 98304, 262145):
        raw = rng.randbytes(size)
        text = base64.b64encode(raw)
        url = base64.urlsafe_b64encode(raw).rstrip(b"=")
        cases.extend([
            (["encode"], raw, text, 0, b""),
            (["decode"], text, raw, 0, b""),
            (["encode-url"], raw, url, 0, b""),
            (["decode-url"], url, raw, 0, b""),
        ])
    usage = b"usage: base64 encode|decode|encode-url|decode-url\n"
    for args in ([], ["bogus"], ["encode", "extra"]):
        cases.append((args, b"", b"", 2, usage))
    for text, code in ((b"Zg", 7), (b"Zg==\n", 7), (b"Zh==", 5), (b"AA=A", 4)):
        cases.append((["decode"], text, b"", 2, f"base64 error {code}\n".encode()))
    for text, code in ((b"Zg==", 4), (b"Z", 7), (b"Zh", 5), (b"////", 4)):
        cases.append((["decode-url"], text, b"", 2, f"base64 error {code}\n".encode()))
    # A padded group at the end of a page is valid only at EOF.
    cases.append((["decode"], b"A" * 65532 + b"AA==AAAA", b"", 2, b"base64 error 4\n"))
    # Completed pages before the rejected page have already reached stdout.
    cases.append((["decode"], b"A" * 65536 + b"AB==", bytes(49152), 2, b"base64 error 5\n"))
    return cases
