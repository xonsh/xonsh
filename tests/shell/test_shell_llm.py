"""Tests for shell type selection in ``xonsh.shell.Shell``."""

import os
import subprocess
import sys

import pytest

import xonsh.shells.readline_shell as rl_shell
from xonsh.shell import Shell


@pytest.mark.parametrize(
    "init_shell_type, exp_shell_type",
    [
        # Non-interactive runs (-c, script, stdin) ask for "none": TERM=dumb
        # must not turn it into the readline-based dumb shell.
        ("none", "none"),
        # Explicit interactive types still give way to TERM=dumb.
        ("readline", "dumb"),
        ("prompt_toolkit", "dumb"),
        ("dumb", "dumb"),
    ],
)
def test_choose_shell_type_term_dumb(init_shell_type, exp_shell_type):
    assert Shell.choose_shell_type(init_shell_type, {"TERM": "dumb"}) == exp_shell_type


def test_term_dumb_script_stdout_is_clean(tmp_path):
    """With TERM=dumb and no readline module, ``xonsh -c`` and a script file
    print only their own output: no readline setup notice on stdout.
    """
    script = tmp_path / "script.xsh"
    script.write_text('print("out")\n')
    # Hide readline the way it is missing on Windows, then run xonsh's main.
    runner = (
        "import sys\n"
        "sys.modules['readline'] = sys.modules['gnureadline'] = None\n"
        "from xonsh.main import main\n"
        "sys.argv = ['xonsh'] + sys.argv[1:]\n"
        "main()\n"
    )
    env = dict(os.environ, TERM="dumb")
    for args in (["-c", 'print("out")'], [str(script)]):
        proc = subprocess.run(
            [sys.executable, "-c", runner, "--no-rc", "--no-env", *args],
            capture_output=True,
            text=True,
            env=env,
            timeout=60,
        )
        assert proc.returncode == 0, proc.stderr
        assert proc.stdout.replace("\r\n", "\n") == "out\n"
        assert "Skipping setup" not in proc.stderr


def test_setup_readline_notice_goes_to_stderr(monkeypatch, capsys):
    def no_readline(name):
        raise ImportError(name)

    monkeypatch.setattr(rl_shell, "RL_COMPLETION_SUPPRESS_APPEND", None)
    monkeypatch.setattr(rl_shell, "readline", None)
    monkeypatch.setattr(rl_shell.importlib, "import_module", no_readline)
    rl_shell.setup_readline()
    out, err = capsys.readouterr()
    assert out == ""
    assert "Skipping setup" in err
