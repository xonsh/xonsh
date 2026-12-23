"""Tests for ``xonsh.shells.ptk_shell.soft_wrap``."""

import io

import pytest
from prompt_toolkit import PromptSession
from prompt_toolkit.data_structures import Size
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output.vt100 import Vt100_Output

from xonsh.shells.ptk_shell.soft_wrap import enable_soft_wrap

WIDTH = 20


def final_render(text, soft=True, multiline=False):
    """Bytes of the last render (the one left in the scrollback) of ``text``."""
    buf = io.StringIO()
    out = Vt100_Output(buf, lambda: Size(rows=24, columns=WIDTH), term="xterm")
    with create_pipe_input() as inp:
        # In multiline mode Enter inserts a newline and Escape+Enter accepts.
        inp.send_text(text.replace("\n", "\r") + ("\x1b\r" if multiline else "\r"))
        session = PromptSession(input=inp, output=out, multiline=multiline)
        if soft:
            enable_soft_wrap(session.app)
        assert session.prompt("@ ", prompt_continuation="") == text
    data = buf.getvalue()
    start = data.rindex("\x1b[J", 0, data.rindex("\x1b[J"))
    return data[start:]


def typed(data):
    """Printable characters the terminal receives, with hard breaks kept."""
    out, i = "", 0
    while i < len(data):
        if data[i] == "\x1b":
            i += 2
            while not data[i].isalpha():
                i += 1
        elif data[i] == "\n" or data[i] >= " ":
            out += data[i]
        i += 1
    return out


def test_baseline_has_hard_breaks():
    # Documents the prompt_toolkit behaviour the module works around.
    assert typed(final_render("echo " + "a" * 40, soft=False)).count("\n") == 3


@pytest.mark.parametrize(
    "text, expected",
    [
        # a wrapped line reaches the terminal as one line
        ("echo " + "a" * 40, "@ echo " + "a" * 40 + "\n"),
        # the space on the last column of a row is kept (18 + 2 == WIDTH)
        ("a" * 17 + " " + "b" * 5, "@ " + "a" * 17 + " " + "b" * 5 + "\n"),
        # spaces around the wrap point are kept
        ("a" * 16 + "    " + "b" * 5, "@ " + "a" * 16 + "    " + "b" * 5 + "\n"),
        # a short line is untouched
        ("echo hi", "@ echo hi\n"),
    ],
)
def test_soft_wrap(text, expected):
    assert typed(final_render(text)) == expected


def test_newlines_of_the_command_stay_hard():
    text = "a" * 30 + "\n" + "b" * 30
    out = typed(final_render(text, multiline=True))
    assert out == "@ " + "a" * 30 + "\n" + "b" * 30 + "\n"


def test_exact_width_line():
    # The line fills the row exactly; only the cursor cell wraps.
    out = typed(final_render("a" * (WIDTH - 2)))
    assert out.rstrip(" \n") == "@ " + "a" * (WIDTH - 2)
    assert out.endswith("\n")


def test_wide_chars_fall_back_to_hard_break():
    # 18 columns used, the wide char does not fit in the last one: padding
    # would add a space that is not in the command, so the break stays hard.
    text = "a" * 17 + "漢字"
    assert typed(final_render(text)) == "@ " + "a" * 17 + "\n漢字\n"


def test_wide_chars_filling_the_row_soft_wrap():
    text = "a" * 16 + "漢字"
    assert typed(final_render(text)) == "@ " + text + "\n"


def test_non_vt100_output_is_left_alone():
    from prompt_toolkit.application import Application
    from prompt_toolkit.output import DummyOutput

    app = Application(output=DummyOutput())
    render = app.renderer.render
    enable_soft_wrap(app)
    assert app.renderer.render == render
