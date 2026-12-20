import pytest

from xonsh.history.main import history_main


@pytest.fixture(autouse=True)
def fresh_history_main_parser(monkeypatch):
    """``history_main`` caches its parser, and the parser only gets ``diff``
    when the backend is ``JsonHistory``. Rebuild it for each test so the
    commands match the backend the test uses, whatever ran before."""
    monkeypatch.setattr(history_main, "_parser", None)
