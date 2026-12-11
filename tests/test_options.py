"""Small --help excerpts exercise the parsers without installed binaries."""

import unittest

from bench.options import parse_help


class HelpTests(unittest.TestCase):
    def test_rg(self):
        text = """\
USAGE:
    rg [OPTIONS] --files [PATH ...]
INPUT OPTIONS:
    -e PATTERN, --regexp=PATTERN
        -e/--regexp flag, then all patterns provided are searched.
        --no-pre flag will disable this behavior.
    --dfa-size-limit=NUM+SUFFIX?
    -., --hidden
    -0, --null
            --colors 'path:none'
"""
        self.assertEqual(
            parse_help("rg", text),
            ["--dfa-size-limit", "--hidden", "--null", "--regexp", "-.", "-0", "-e"],
        )

    def test_fd(self):
        text = """\
Options:
  -u, --unrestricted...
      --hyperlink[=<when>]
  -x, --exec <cmd>...
          - find all *.zip files and unzip them:
              --newer 2018-10-27
  -1
"""
        self.assertEqual(
            parse_help("fd", text),
            ["--exec", "--hyperlink", "--unrestricted", "-1", "-u", "-x"],
        )

    def test_du(self):
        text = """\
  -B, --block-size=SIZE
  -H                      equivalent to --dereference-args (-D)
      --time
      --time=WORD
      --files0-from=F
"""
        self.assertEqual(
            parse_help("du", text), ["--block-size", "--files0-from", "--time", "-B", "-H"]
        )

    def test_jq(self):
        text = """\
Command options:
  -L, --library-path dir    search modules from the directory;
      --arg name value      set $name to the string value;
      --raw-output0         implies -r and output NUL after each output;
  --build-configuration     show jq's build configuration;
  --                        terminates argument processing;
"""
        self.assertEqual(
            parse_help("jq", text),
            ["--arg", "--build-configuration", "--library-path", "--raw-output0", "-L"],
        )

    def test_gawk(self):
        text = """\
Usage: gawk [POSIX or GNU style options] -f progfile [--] file ...
\t-F fs\t\t\t--field-separator=fs
\t-v var=val\t\t--assign=var=val
\t-L[fatal|invalid|no-ext]\t--lint[=fatal|invalid|no-ext]
\t-h\t\t\t--help
Examples:
\tgawk -F: '{ print $1 }' /etc/passwd
"""
        self.assertEqual(
            parse_help("gawk", text),
            ["--assign", "--field-separator", "--help", "--lint", "-F", "-L", "-h", "-v"],
        )
