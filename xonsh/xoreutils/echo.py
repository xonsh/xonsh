"""Implements a simple echo command for xonsh."""

import re

# Only ASCII sequences: ``unicode_escape`` reads other bytes as Latin-1.
_ESCAPE_RE = re.compile(
    r"\\(?:N\{[^}]*\}|x[0-9a-fA-F]{2}|u[0-9a-fA-F]{4}|U[0-9a-fA-F]{8}"
    r"|[0-7]{1,3}|[\x00-\x7f])"
)


def _unescape(text):
    return _ESCAPE_RE.sub(lambda m: m[0].encode().decode("unicode_escape"), text)


def echo(args, stdin, stdout, stderr):
    """A simple echo command."""
    opts = _echo_parse_args(args)
    if opts is None:
        return
    if opts["help"]:
        print(ECHO_HELP, file=stdout)
        return 0
    ender = opts["end"]
    args = map(str, args)
    if opts["escapes"]:
        args = map(_unescape, args)
    print(*args, end=ender, file=stdout)


def _echo_parse_args(args):
    out = {"escapes": False, "end": "\n", "help": False}
    if "-e" in args:
        args.remove("-e")
        out["escapes"] = True
    if "-E" in args:
        args.remove("-E")
        out["escapes"] = False
    if "-n" in args:
        args.remove("-n")
        out["end"] = ""
    if "-h" in args or "--help" in args:
        out["help"] = True
    return out


ECHO_HELP = """Usage: echo [OPTIONS]... [STRING]...
Echo the STRING(s) to standard output.

  -n             do not include the trailing newline
  -e             enable interpretation of backslash escapes
  -E             disable interpretation of backslash escapes (default)
  -h  --help     display this message and exit

This version of echo was written in Python for the xonsh project: http://xon.sh
Based on echo from GNU coreutils: http://www.gnu.org/software/coreutils/"""
