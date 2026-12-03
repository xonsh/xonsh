"""Tests for :mod:`xonsh.imphooks` loaders while import events are active.

With a handler registered for a loader import event,
``XonshImportEventHook`` wraps module loaders in ``XonshImportEventLoader``,
which must still expose what ``importlib.resources`` needs.
"""

import importlib.resources
import sys
from importlib import import_module

import pytest

from xonsh import imphooks


@pytest.fixture(autouse=True)
def imp_env(xession):
    xession.env.update({"PATH": [], "PATHEXT": []})
    imphooks.install_import_hooks(xession.execer)
    yield


def test_resource_reader_with_import_events(xonsh_events, tmp_path, monkeypatch):
    """importlib.resources can read package data through the wrapped loader."""
    pkg_name = "xonsh_imphooks_resource_pkg"
    pkg_dir = tmp_path / pkg_name
    pkg_dir.mkdir()
    (pkg_dir / "__init__.py").write_text("")
    (pkg_dir / "data.txt").write_text("package data")
    monkeypatch.syspath_prepend(str(tmp_path))

    @xonsh_events.on_import_post_exec_module
    def _on_import(module, **kwargs):
        pass

    try:
        mod = import_module(pkg_name)
        assert isinstance(mod.__spec__.loader, imphooks.XonshImportEventLoader)
        resource = importlib.resources.files(pkg_name).joinpath("data.txt")
        assert resource.read_text() == "package data"
    finally:
        sys.modules.pop(pkg_name, None)
