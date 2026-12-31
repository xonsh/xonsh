"""LLM-generated unit tests for :mod:`xonsh.aliases`.

Currently covers:

* ``win_sudo`` — the Windows UAC sudo fallback alias. The function under
  test is platform-independent enough to exercise on any host:
  ``xonsh.platforms.winutils.sudo`` is mocked out so the elevation API is
  never actually called. See issue #5706 for the original bug.
* ``cmd_builtin_command_line`` — the command line of the ``cmd.exe``
  builtins (``del``, ``echo``, ...) borrowed on Windows. ``cmd.exe`` parses
  it itself, so ``list2cmdline`` quoting let ``&``, ``,`` or ``""`` in an
  argument run commands or pick the wrong files.
* ``@lxml`` — the optional command decorator that is only registered in
  ``make_default_aliases()`` when the third-party ``lxml`` package is
  importable.
"""

import os

import pytest

from xonsh import aliases
from xonsh.aliases import (
    WINDOWS_CMD_ALIASES,
    cmd_builtin_command_line,
    make_default_aliases,
    win_sudo,
)
from xonsh.procs.specs import SpecAttrDecoratorAlias, run_subproc
from xonsh.pytest.tools import skip_if_on_unix
from xonsh.tools import XonshError


@pytest.fixture
def fake_winutils_sudo(monkeypatch):
    """Record calls to ``winutils.sudo`` instead of triggering ShellExecute."""
    import xonsh.platforms.winutils as winutils

    calls = []

    def recorder(executable, args=None):
        calls.append((executable, list(args) if args is not None else None))
        return "elevated"

    monkeypatch.setattr(winutils, "sudo", recorder)
    return calls


def test_no_args_returns_usage_error(fake_winutils_sudo):
    out, err, rc = win_sudo([])
    assert out == ""
    assert "missing executable" in err
    assert rc == 1
    assert fake_winutils_sudo == []


def test_unknown_executable_returns_127(fake_winutils_sudo, monkeypatch):
    monkeypatch.setattr(aliases, "locate_binary", lambda cmd: None)
    out, err, rc = win_sudo(["nosuchprog", "--flag"])
    assert out == ""
    assert 'cannot find executable "nosuchprog"' in err
    assert rc == 127
    assert fake_winutils_sudo == []


def test_resolved_binary_path_is_normalized(fake_winutils_sudo, monkeypatch):
    """Mixed-slash paths from PATH entries like ``~/.local/bin`` are normalized
    via ``os.path.normpath`` before being passed to ShellExecute (issue #5706).
    """
    raw_path = "foo/./bin/cp.exe"
    monkeypatch.setattr(aliases, "locate_binary", lambda cmd: raw_path)
    result = win_sudo(["cp", "-r", "a", "b"])
    assert result == "elevated"
    [(executable, args)] = fake_winutils_sudo
    assert executable == os.path.normpath(raw_path)
    assert executable != raw_path, "normpath should have collapsed '/./'"
    assert args == ["-r", "a", "b"]


def test_cmd_builtin_dispatched_via_cmd_exe(fake_winutils_sudo, monkeypatch):
    """``dir``/``copy``/... go through ``cmd /D /C CD <cwd> && <cmd>``."""
    monkeypatch.setattr(aliases, "locate_binary", lambda cmd: None)
    monkeypatch.setattr(aliases, "_find_cmd_exe", lambda: "X:\\sys\\cmd.exe")
    monkeypatch.setattr(aliases, "_get_cwd", lambda: "C:\\work")
    win_sudo(["dir", "/B"])
    [(executable, args)] = fake_winutils_sudo
    assert executable == "X:\\sys\\cmd.exe"
    assert args == ["/D", "/C", "CD", "C:\\work", "&&", "dir", "/B"]


def test_cmd_builtin_match_is_case_insensitive(fake_winutils_sudo, monkeypatch):
    monkeypatch.setattr(aliases, "locate_binary", lambda cmd: None)
    monkeypatch.setattr(aliases, "_find_cmd_exe", lambda: "cmd")
    monkeypatch.setattr(aliases, "_get_cwd", lambda: ".")
    win_sudo(["DIR"])
    [(_, args)] = fake_winutils_sudo
    assert args == ["/D", "/C", "CD", ".", "&&", "DIR"]


def test_resolved_binary_takes_precedence_over_cmd_builtin(
    fake_winutils_sudo, monkeypatch
):
    """If a real ``echo.exe`` exists on PATH, use that, not the cmd builtin."""
    monkeypatch.setattr(aliases, "locate_binary", lambda cmd: "C:\\bin\\echo.exe")
    win_sudo(["echo", "hi"])
    [(executable, args)] = fake_winutils_sudo
    assert executable == os.path.normpath("C:\\bin\\echo.exe")
    assert args == ["hi"]


def test_windows_cmd_aliases_is_frozen():
    """The constant must be a frozenset so callers cannot mutate it."""
    assert isinstance(WINDOWS_CMD_ALIASES, frozenset)
    assert "dir" in WINDOWS_CMD_ALIASES
    assert "echo" in WINDOWS_CMD_ALIASES


CMD = "C:\\Windows\\System32\\cmd.exe"


@pytest.mark.parametrize(
    "args, expected",
    [
        (["del", "/q", "x.txt"], "del /q x.txt"),
        (["del", "Q&A.txt", "a|b", "<a>"], 'del "Q&A.txt" "a|b" "<a>"'),
        (["del", "a,b.txt", "a;b", "a=b"], 'del "a,b.txt" "a;b" "a=b"'),
        (["DEL", "a^b", "my file", "a(1)"], 'DEL "a^b" "my file" "a(1)"'),
        (["mkdir", '"R&D"'], 'mkdir "R&D"'),
        (["dir", "%USERPROFILE%"], "dir %USERPROFILE%"),
        (["echo", "Q&A", ">", "a|b<c^d(e)"], "echo Q^&A ^> a^|b^<c^^d^(e^)"),
        (["echo", 'say "hi"'], 'echo say ^"hi^"'),
        (["ECHO", "a,b=c;d"], "ECHO a,b=c;d"),
    ],
)
def test_cmd_builtin_command_line(args, expected):
    cmdline = cmd_builtin_command_line([CMD, "/c", *args])
    assert cmdline == f"{CMD} /c {expected}"


@pytest.mark.parametrize(
    "cmd",
    [
        [CMD, "/c", "foo.bat", "a&b"],
        ["prog.exe", "/c", "del", "a&b"],
        [CMD, "/k", "del", "a&b"],
        [CMD],
    ],
)
def test_cmd_builtin_command_line_ignores_other_commands(cmd):
    assert cmd_builtin_command_line(cmd) is None


@pytest.mark.parametrize("arg", ["", '""'])
def test_cmd_builtin_rejects_empty_file_argument(arg):
    """cmd.exe reads ``""`` as the current directory: ``del /q ""`` empties it."""
    with pytest.raises(XonshError):
        cmd_builtin_command_line([CMD, "/c", "del", "/q", arg])


@skip_if_on_unix
def test_cmd_builtin_args_reach_cmd_exe_verbatim(xonsh_session, tmp_path, monkeypatch):
    """``del "Q&A.txt"`` used to delete ``Q`` and then run ``A.txt``."""
    for name in ["Q", "Q&A.txt", "a", "b.txt", "a,b.txt", "ab.txt", "a^b.txt"]:
        (tmp_path / name).touch()
    monkeypatch.chdir(tmp_path)
    run_subproc([["del", "Q&A.txt", "a,b.txt", "a^b.txt"]], "object").end()
    assert sorted(os.listdir(tmp_path)) == ["Q", "a", "ab.txt", "b.txt"]
    out = run_subproc([["echo", "Q&A", ">", "a|b", 'say "hi"']], "stdout")
    assert out.strip() == 'Q&A > a|b say "hi"'


# ---------------------------------------------------------------------------
# ``@lxml`` decorator — optional, gated on third-party ``lxml`` being present.
# ---------------------------------------------------------------------------


def _lxml_output_format():
    return make_default_aliases()["@lxml"].set_attributes["output_format"]


def test_lxml_decorator_registered_when_lxml_available(xession):
    pytest.importorskip("lxml.etree")
    aliases_ = make_default_aliases()
    assert "@lxml" in aliases_
    assert isinstance(aliases_["@lxml"], SpecAttrDecoratorAlias)


def test_lxml_decorator_parses_and_supports_xpath(xession):
    pytest.importorskip("lxml.etree")
    output_format = _lxml_output_format()
    root = output_format(
        [
            '<root attr="v">',
            "  <item>1</item>",
            "  <item>2</item>",
            "</root>",
        ]
    )

    assert root.tag == "root"
    assert dict(root.attrib) == {"attr": "v"}
    assert [i.text for i in root.findall("item")] == ["1", "2"]
    assert root.xpath("//item/text()") == ["1", "2"]


def test_lxml_decorator_unavailable(xession, monkeypatch):
    """When ``lxml`` cannot be located, ``@lxml`` is not registered."""
    import importlib.util as _util

    real_find_spec = _util.find_spec
    monkeypatch.setattr(
        _util,
        "find_spec",
        lambda name, *a, **kw: (
            None if name == "lxml" else real_find_spec(name, *a, **kw)
        ),
    )
    aliases_ = make_default_aliases()
    assert "@lxml" not in aliases_
