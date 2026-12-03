"""Tests for ``xonsh.parsers.v315``: lazy imports (PEP 810)."""

import ast
import sys

import pytest

from xonsh.parsers.lexer import Lexer

needs_py315 = pytest.mark.skipif(
    sys.version_info < (3, 15), reason="lazy imports need Python 3.15+"
)


@needs_py315
@pytest.mark.parametrize(
    "inp",
    [
        "lazy import x",
        "lazy import x.y as z, w",
        "lazy from x import y",
        "lazy from x.y import z as w, v",
        "lazy from . import x",
        "lazy from ..x import (y, z)",
        "if True:\n    lazy import x",
        "x = 1; lazy import y",
        # checked by the compiler, not the parser
        "lazy from x import *",
        "def f():\n    lazy import x",
    ],
)
def test_lazy_import(inp, check_stmts):
    check_stmts(inp, run=False)


@needs_py315
def test_lazy_import_is_lazy(parser):
    node = parser.parse("lazy import json\n").body[0]
    assert node.is_lazy == 1
    ctx = {}
    exec(compile(parser.parse("lazy import json\n"), "<test>", "exec"), ctx)
    assert type(ctx["json"]).__name__ == "lazy_import"


@needs_py315
@pytest.mark.parametrize(
    "inp, msg",
    [
        ("def f():\n    lazy import x\n", "inside functions"),
        ("class A:\n    lazy import x\n", "inside classes"),
        ("lazy from x import *\n", "not allowed"),
    ],
)
def test_lazy_import_misuse_is_a_syntax_error(inp, msg, parser):
    with pytest.raises(SyntaxError, match=msg):
        compile(parser.parse(inp), "<test>", "exec")


@pytest.mark.skipif(sys.version_info >= (3, 15), reason="valid on Python 3.15+")
@pytest.mark.parametrize("inp", ["lazy import x\n", "lazy from x import y\n"])
def test_lazy_import_is_not_python_before_py315(inp, parser):
    # Not Python here, so the execer may still run ``lazy`` as a command.
    with pytest.raises(SyntaxError):
        parser.parse(inp)


@pytest.mark.parametrize(
    "inp",
    [
        "lazy = 1",
        "lazy = 1; lazy += 1; x = lazy + 1",
        "lazy = [0]; lazy[0]",
        "lazy = {}; lazy.update(lazy=1)",
        "def lazy(lazy=1): return lazy\nlazy(lazy=2)",
        "lazy: int = 1",
        "class lazy: lazy = 1\nlazy.lazy",
        "lazy = lambda lazy: lazy",
        "for lazy in []: pass",
    ],
)
def test_lazy_is_still_a_name(inp, check_stmts):
    check_stmts(inp)


@pytest.mark.parametrize(
    "inp", ["import lazy", "from lazy import lazy", "import x as lazy"]
)
def test_lazy_as_module_name(inp, check_stmts):
    check_stmts(inp, run=False)


def test_plain_import_matches_python(check_stmts):
    # On 3.15+ the nodes carry ``is_lazy=0``.
    check_stmts("import x", run=False)
    check_stmts("from x import y", run=False)
    if sys.version_info >= (3, 15):
        assert ast.parse("import x").body[0].is_lazy == 0


def test_lazy_token():
    lexer = Lexer()
    lexer.input("lazy import x")
    assert [t.type for t in lexer] == ["LAZY", "IMPORT", "NAME"]


def test_lazy_in_subproc_mode_is_a_word(parser):
    tree = parser.parse("$[lazy import x]\n")
    words = [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant)]
    assert words[:3] == ["lazy", "import", "x"]
