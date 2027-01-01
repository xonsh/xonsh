import pytest


@pytest.mark.parametrize(
    "code",
    [
        "x = [l.startswith('a') and l[:-1] or l for l in lines]",
        "x = {l.startswith('a') and l[:-1] or l for l in lines}",
        "x = {l: l.startswith('a') and l[:-1] or l for l in lines}",
        "x = list(l.startswith('a') and l[:-1] or l for l in lines)",
        "x = [l.startswith('a') and l[:-1] or l for a in [lines] for l in a]",
    ],
)
def test_comprehension_variable_is_not_a_command(xonsh_execer, code):
    ctx = {"lines": ["abc", "xyz"]}
    xonsh_execer.exec(code, glbs=ctx)
    assert "abc"[:-1] in ctx["x"] or ctx["x"]["abc"] == "ab"
