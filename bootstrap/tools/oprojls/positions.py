"""Translate between LSP code units and file-local Oil byte offsets."""

from array import array
from bisect import bisect_right
import re


class Positions:
    def __init__(self, source, encoding):
        self.source = source
        self.utf8 = encoding == "utf-8"
        self.lines = array("I", [0])
        self.lines.extend(m.end() for m in re.finditer(rb"\r\n?|\n", source))

    def line_end(self, line):
        if line + 1 == len(self.lines):
            return len(self.source)
        end = self.lines[line + 1] - 1
        if end > self.lines[line] and self.source[end - 1] == 13:
            end -= 1
        return end

    def units(self, data):
        return len(data) if self.utf8 else len(data.decode().encode("utf-16-le")) // 2

    def byte(self, position):
        line, char = position["line"], position["character"]
        if (type(line) is not int or type(char) is not int
                or not 0 <= line < len(self.lines) or char < 0):
            raise ValueError("invalid position")
        start = self.lines[line]
        data = self.source[start:self.line_end(line)]
        if self.utf8:
            if char > len(data) or (char < len(data) and data[char] & 0xc0 == 0x80):
                raise ValueError("invalid UTF-8 boundary")
            return start + char
        wide = data.decode().encode("utf-16-le")
        if 2 * char > len(wide):
            raise ValueError("invalid UTF-16 boundary")
        # Strict decoding also rejects a position between a surrogate pair.
        return start + len(wide[:2 * char].decode("utf-16-le").encode())

    def position(self, byte):
        if not 0 <= byte <= len(self.source):
            raise ValueError("invalid byte offset")
        line = bisect_right(self.lines, byte) - 1
        end = min(byte, self.line_end(line))
        return dict(line=line, character=self.units(self.source[self.lines[line]:end]))

    def span(self, start, end):
        return dict(start=self.position(start), end=self.position(end))

    def diagnostic(self, byte):
        # A native point diagnostic covers one scalar, never half a character
        # or the line ending. Keep its original byte in Diagnostic.data.
        data = self.source
        start = min(byte, len(data))
        while 0 < start < len(data) and data[start] & 0xc0 == 0x80:
            start -= 1
        end = start
        if start < len(data) and data[start] not in (10, 13):
            end += 1
            while end < len(data) and data[end] & 0xc0 == 0x80:
                end += 1
        return self.span(start, end)


def apply_changes(source, changes, encoding):
    """Resolve each range against the result of the preceding change."""
    if not isinstance(changes, list) or not changes:
        raise ValueError("expected changes")
    for change in changes:
        text = change["text"]
        if not isinstance(text, str) or "\0" in text:
            raise ValueError("invalid text")
        replacement = text.encode()
        if "range" in change:
            positions = Positions(source, encoding)
            span = change["range"]
            start = positions.byte(span["start"])
            end = positions.byte(span["end"])
            if start > end:
                raise ValueError("reversed range")
            if "rangeLength" in change:
                size = change["rangeLength"]
                if type(size) is not int or size != positions.units(source[start:end]):
                    raise ValueError("invalid range length")
            source = source[:start] + replacement + source[end:]
        elif "rangeLength" in change:
            raise ValueError("missing range")
        else:
            source = replacement
        if len(source) > 3145728:
            raise ValueError("file exceeds opack limit")
    return source
