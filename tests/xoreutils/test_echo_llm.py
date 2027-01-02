import io

import pytest

from xonsh.xoreutils.echo import echo


@pytest.mark.parametrize(
    "args, exp",
    [
        (["-e", r"a\tb"], "a\tb\n"),
        (["-e", r"\x41\101\u00e9"], "AAé\n"),
        (["-e", r"a\\n"], "a\\n\n"),
        (["-e", r"héllo\tworld"], "héllo\tworld\n"),
        (["-e", r"中文\n\U0001F600"], "中文\n\U0001f600\n"),
        (["-e", "\\é"], "\\é\n"),
    ],
)
def test_echo_escapes(args, exp):
    out = io.StringIO()
    echo(args, None, out, None)
    assert out.getvalue() == exp
