"""Independent byte spans for Oil formatter and compact map verification."""
import re

# The native compiler counts '..=' as three tokens. In pretty printing
# mode ofmt gives the whole marker one gap on each side.
NATIVE = re.compile(
    rb'(?P<comment>//[^\n]*)|(?P<open>f")|"(?:\\.|[^"\\])*"|[a-zA-Z_][a-zA-Z_0-9]*|[0-9]+'
    rb'|->|[!=<>]=|&&|\|\||[^ \t\r\n]'
)
TOKEN = re.compile(rb'\.\.=|' + NATIVE.pattern)

# A doubled brace terminates the literal run that contains it. Neither
# it nor a // sequence in raw text starts an expression or a comment.
TEXT = re.compile(rb'(?P<literal>(?:\\.|[^"{}\\])*(?:\{\{|\}\})|(?:\\.|[^"{}\\])+)'
                  rb'|(?P<field>\{)|(?P<final>")')
EMPTY = re.compile(rb'(?P<literal>")')


def lex(data, pattern=TOKEN):
    """Yield regex matches. Each field re-enters ordinary Oil lexing."""
    if b'f"' not in data:
        yield from pattern.finditer(data)
        return
    pos, levels = 0, []
    while pos < len(data):
        if levels and levels[-1] == -1:
            token = TEXT.match(data, pos)
            if token is None:
                raise ValueError(f"unrecognized literal at {pos}")
            if token.lastgroup == 'final':
                levels.pop()
            elif token.lastgroup == 'field':
                levels[-1] = 0
        else:
            token = pattern.search(data, pos)
            if token is None:
                break
            if token.lastgroup == 'open':
                levels.append(-1)
                if data.startswith(b'"', token.end()):
                    # The opening marker, empty text and end quote have
                    # one byte each in a non-overlapping compact map.
                    yield pattern.match(data, token.start(), token.start() + 1)
                    token = EMPTY.match(data, token.start() + 1)
            elif levels and token[0] in (b'{', b'}'):
                levels[-1] += 1 if token[0] == b'{' else -1
        yield token
        pos = token.end()
    if levels:
        raise ValueError("unterminated interpolation")


def code(data):
    return [m for m in lex(data, NATIVE) if m.lastgroup != "comment"]


def tokens(data, comments=True):
    return [m[0].rstrip(b"\r") if m.lastgroup == "comment" else m[0] for m in lex(data)
            if comments or m.lastgroup != "comment"]
