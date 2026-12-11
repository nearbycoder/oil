"""Discover option spellings in native help tables for coverage review.

An entry records a documented name only. It says nothing about Oil support.
"""

import re

# Match only declaration columns. Deeper indents contain prose and examples
# that may themselves start with flags. rg can put a metavar before the comma.
_ROW = (
    r"(?:(-[\w.])(?: \S+)?, +)?"  # Optional alias, e.g. "-e PATTERN, "
    r"(--\w[\w-]*|-[\w.])"        # Long name or standalone short name
    r"(?=$|\s|=|\[|\.\.\.)"       # Exclude arguments and repetition markers
)
_COLUMNS = re.compile(r"^(?: {2}| {6})" + _ROW, re.MULTILINE)
_TABLES = {
    "rg": re.compile(r"^ {4}" + _ROW, re.MULTILINE),
    "fd": _COLUMNS,
    "du": _COLUMNS,
    "jq": _COLUMNS,
    # gawk separates columns with tabs and can attach [args] to short names.
    "gawk": re.compile(
        r"^[ \t]+(-\w)(?:\[\S+\]| \S+)?[ \t]+(--\w[\w-]*)", re.MULTILINE
    ),
}


def parse_help(tool, text):
    """Return sorted, distinct long and short names from one --help listing."""
    pairs = _TABLES[tool].findall(text)
    return sorted({name for pair in pairs for name in pair if name})
