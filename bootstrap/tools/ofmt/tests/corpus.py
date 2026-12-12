"""Check token identity and idempotence against every bootstrap Oil source."""
import re
import subprocess
import sys
from pathlib import Path

# Independent lexical oracle. A leading slash starts a comment only if a
# second slash follows. Horizontal comment whitespace is part of its text.
NATIVE = re.compile(
    rb'//[^\n]*|"(?:\\.|[^"\\])*"|[a-zA-Z_][a-zA-Z_0-9]*|[0-9]+|->|[!=<>]=|&&|\|\||[^ \t\r\n]'
)

# The formatter treats an inclusive range as a single token.
TOKEN = re.compile(rb'\.\.=|' + NATIVE.pattern)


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
        command = [native, "--compact"]
        compact = subprocess.check_output(command, input=source, timeout=15)
        code = [token for token in original if not token.startswith(b"//")]
        assert code == tokens(compact), f"compact token drift in {path}"
        assert compact == subprocess.check_output(command, input=compact, timeout=15), path
        assert compact == subprocess.check_output(command, input=formatted, timeout=15), path
        if emulator:
            cross = subprocess.check_output([emulator, other], input=source, timeout=15)
            assert formatted == cross, f"architecture mismatch in {path}"
            projection = subprocess.check_output([emulator, other, "--compact"], input=source, timeout=15)
            assert compact == projection, f"compact architecture mismatch in {path}"
        count += len(original)
    assert any(path.name == "oil.oil" for path in paths)
    print(f"Preserved {count} tokens across {len(paths)} bootstrap sources, both modes idempotent")


if __name__ == "__main__":
    verify(*sys.argv[1:])
