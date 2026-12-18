"""Prompt fields that capture commands, rendered by the async prompt."""

import sys

from xonsh.built_ins import subproc_captured_stdout
from xonsh.prompt.base import PromptFields


def test_async_capture_fields(capture_gates, ptk_shell, xonsh_session):
    """Two fields capture commands at once in the async prompt's threads
    (#6632).  The field that ends first must not wait for the other one's
    pipeline, or end it and leave the other field an empty or closed
    output."""
    _, _, shell = ptk_shell
    xonsh_session.env.update(
        ENABLE_ASYNC_PROMPT=True,
        XONSH_SUBPROC_RAISE_ERROR=True,
        XONSH_SUBPROC_CMD_RAISE_ERROR=False,
    )
    cmds = {label: capture_gates.command(label) for label in ("first", "second")}
    # New PromptFields: no value cached by an earlier render or test.
    fields = PromptFields(xonsh_session)
    for label, cmd in cmds.items():
        fields[label] = lambda cmd=cmd: subproc_captured_stdout(cmd)
    xonsh_session.env["PROMPT_FIELDS"] = fields
    formatter = shell.prompt_formatter
    try:
        formatter("{first}", threaded=True, prompt_name="rprompt")
        capture_gates.wait_running(cmds["first"])
        formatter("{second}", threaded=True, prompt_name="bottom_toolbar")
        capture_gates.wait_running(cmds["second"])
        (first,) = formatter.updator.prompts["rprompt"].futures
        (second,) = formatter.updator.prompts["bottom_toolbar"].futures

        capture_gates.release("first")
        assert first.result(capture_gates.timeout) == "first"
        assert not second.done()
        capture_gates.release("second")
        assert second.result(capture_gates.timeout) == "second"
    finally:
        capture_gates.close()
        formatter.updator.executor.thread_pool.shutdown(wait=True)


def test_synchronous_capture_fields(ptk_shell, xonsh_session):
    _, _, shell = ptk_shell
    xonsh_session.env["ENABLE_ASYNC_PROMPT"] = False
    fields = {
        label: lambda label=label: subproc_captured_stdout(
            [sys.executable, "-c", f"print({label!r})"]
        )
        for label in ("first", "second")
    }
    assert (
        shell.prompt_formatter("{first}:{second}", fields=fields, threaded=False)
        == "first:second"
    )
    assert not hasattr(shell.prompt_formatter, "updator")
