"""Threadable prediction for versioned Python names (``python3.14``...)."""

import pytest

from xonsh.commands_cache import CommandsCache, predict_false
from xonsh.pytest.tools import skip_if_on_windows

# A binary scan of this content predicts "not threadable".
TTY_BINARY = b"Binary with isatty, tcgetattr, tcsetattr."


@pytest.mark.parametrize(
    "cmd0",
    ["python3.14", "python3.13t", "python2.7", "/opt/py/bin/python3.12"],
)
def test_versioned_python_uses_the_python_predictor(cmd0):
    cache = CommandsCache({"PATH": []})
    assert cache.predict_threadable([cmd0, "-c", "pass"]) is True
    assert cache.predict_threadable([cmd0, "script.py"]) is True
    assert cache.predict_threadable([cmd0]) is False  # the REPL


@skip_if_on_windows
def test_venv_python_linked_to_a_versioned_python(tmp_path):
    """A venv's ``python`` links to e.g. ``python3.14`` off ``$PATH``, whose
    binary holds the tty functions (a statically linked CPython)."""
    real = tmp_path / "cpython" / "bin" / "python3.14"
    real.parent.mkdir(parents=True)
    real.write_bytes(TTY_BINARY)
    real.chmod(0o755)
    venv_python = tmp_path / "venv" / "bin" / "python"
    venv_python.parent.mkdir(parents=True)
    venv_python.symlink_to(real)

    cache = CommandsCache({"PATH": []})
    assert cache.predict_threadable([str(venv_python), "-c", "pass"]) is True
    assert cache.predict_threadable([str(venv_python)]) is False


def test_predictor_registered_for_the_versioned_name_wins():
    cache = CommandsCache({"PATH": []})
    cache.threadable_predictors["python3.14"] = predict_false
    assert cache.predict_threadable(["python3.14", "-c", "pass"]) is False


@skip_if_on_windows
@pytest.mark.parametrize("name", ["mypython3.14", "python3.14-config", "python314"])
def test_other_names_still_get_the_binary_scan(tmp_path, name):
    binary = tmp_path / name
    binary.write_bytes(TTY_BINARY)
    binary.chmod(0o755)

    cache = CommandsCache({"PATH": []})
    assert cache.predict_threadable([str(binary), "-c", "pass"]) is False
