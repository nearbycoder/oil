"""Check token identity and idempotence against every bootstrap Oil source."""
import re
import subprocess
import sys
from pathlib import Path

# Independent lexical oracle. A leading slash starts a comment only if a
# second slash follows. Horizontal comment whitespace is part of its text.
TOKEN = re.compile(
    rb'//[^\n]*|"(?:\\.|[^"\\])*"|[a-zA-Z_][a-zA-Z_0-9]*|[0-9]+|\.\.=|->|[!=<>]=|&&|\|\||[^ \t\r\n]'
)


def tokens(data):
    return [token.rstrip(b"\r") if token.startswith(b"//") else token for token in TOKEN.findall(data)]


def verify(native, emulator, other):
    paths = sorted(Path(__file__).resolve().parents[3].rglob("*.oil"))
    count = 0
    for path in paths:
        source = path.read_bytes()
        original = tokens(source)
        formatted = subprocess.check_output([native], input=source, timeout=15)
        assert original == tokens(formatted), f"token drift in {path}"
        assert formatted == subprocess.check_output([native], input=formatted, timeout=15), path
        if emulator:
            cross = subprocess.check_output([emulator, other], input=source, timeout=15)
            assert formatted == cross, f"architecture mismatch in {path}"
        count += len(original)
    assert any(path.name == "oil.oil" for path in paths)
    print(f"Preserved {count} tokens across {len(paths)} bootstrap sources, all idempotent")


if __name__ == "__main__":
    verify(*sys.argv[1:])
