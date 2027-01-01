"""The ``$()``, ``@$()`` and ``$[]`` helpers check the pipeline they ran.

``XSH.lastcmd`` is shared by all threads.  A helper that reads it may
check, end or wait for a command that another thread started (#6632).
"""

import sys
import threading
from subprocess import CalledProcessError

import pytest

from xonsh.aliases import ExecAlias
from xonsh.built_ins import (
    subproc_captured_hiddenobject,
    subproc_captured_inject,
    subproc_captured_object,
    subproc_captured_stdout,
    subproc_check_boolop,
    subproc_uncaptured,
)
from xonsh.procs.specs import run_subproc
from xonsh.pytest.tools import skip_if_on_windows
from xonsh.tools import unthreadable

# Each helper with the value it returns for a command that prints a label.
HELPERS = [
    pytest.param(subproc_captured_stdout, lambda label: label, id="stdout"),
    pytest.param(subproc_captured_inject, lambda label: [label], id="inject"),
    pytest.param(subproc_uncaptured, lambda label: None, id="uncaptured"),
]


@pytest.fixture
def raise_env(xonsh_session):
    """The default policy: raise for a failed statement, not inside every
    pipeline.  CI turns on ``$XONSH_SUBPROC_CMD_RAISE_ERROR``."""
    xonsh_session.env.update(
        XONSH_SUBPROC_RAISE_ERROR=True,
        XONSH_SUBPROC_CMD_RAISE_ERROR=False,
    )
    return xonsh_session.env


def _capture(helper, cmd, in_boolop):
    """Run ``cmd`` as the parser would, alone or in a ``&&``/``||`` chain."""
    if in_boolop:
        return subproc_check_boolop(helper(cmd, in_boolop=True))
    return helper(cmd)


@pytest.mark.parametrize("thread_subprocs", [True, False])
@pytest.mark.parametrize("in_boolop", [False, True])
@pytest.mark.parametrize("helper, expected", HELPERS)
def test_capture_returns_while_other_thread_runs(
    capture_gates, raise_env, helper, expected, in_boolop, thread_subprocs
):
    """A capture that ends while another thread's command runs returns at
    once.  When it read ``XSH.lastcmd``, that was the other pipeline: it
    waited for it and ended it from the wrong thread (#6632)."""
    raise_env["THREAD_SUBPROCS"] = thread_subprocs
    first, second = capture_gates.command("first"), capture_gates.command("second")
    first_result = capture_gates.start(_capture, helper, first, in_boolop)
    capture_gates.wait_running(first)
    second_result = capture_gates.start(_capture, helper, second, in_boolop)
    capture_gates.wait_running(second)

    capture_gates.release("first")
    assert first_result.result(capture_gates.timeout) == expected("first")
    assert not second_result.done()
    capture_gates.release("second")
    assert second_result.result(capture_gates.timeout) == expected("second")


@pytest.mark.parametrize("thread_subprocs", [True, False])
@pytest.mark.parametrize("failing", ["first", "second"])
@pytest.mark.parametrize("in_boolop", [False, True])
@pytest.mark.parametrize("helper, expected", HELPERS)
def test_capture_raises_for_own_failure(
    capture_gates, raise_env, helper, expected, in_boolop, failing, thread_subprocs
):
    """Of two overlapping captures, only the failed one raises, with its
    own command, status and output."""
    raise_env["THREAD_SUBPROCS"] = thread_subprocs
    cmds = {
        label: capture_gates.alias(label, status=7 if label == failing else 0)
        for label in ("first", "second")
    }
    results = {}
    for label, cmd in cmds.items():
        results[label] = capture_gates.start(_capture, helper, cmd, in_boolop)
        capture_gates.wait_running(cmd)

    for label, cmd in cmds.items():
        capture_gates.release(label)
        error = results[label].exception(capture_gates.timeout)
        if label == failing:
            assert isinstance(error, CalledProcessError)
            assert (error.returncode, error.cmd) == (7, cmd)
            assert error.output == ("" if expected(label) is None else label)
        else:
            assert error is None
            assert results[label].result() == expected(label)


@pytest.mark.parametrize("threadable", [True, False])
def test_alias_capture_reports_alias_status(xonsh_session, raise_env, threadable):
    """``$(alias)`` checks the status of the alias, not of the last command
    the alias captured."""

    def nested(args):
        assert (
            subproc_captured_stdout([sys.executable, "-c", "print('inner')"]) == "inner"
        )
        assert subproc_captured_inject(
            [sys.executable, "-c", "print('two words')"]
        ) == ["two", "words"]
        return "outer\n", None, 6

    xonsh_session.aliases["nested_capture"] = (
        nested if threadable else unthreadable(nested)
    )
    with pytest.raises(CalledProcessError) as raised:
        subproc_captured_stdout(["nested_capture"])
    assert raised.value.returncode == 6
    assert raised.value.cmd == ["nested_capture"]
    assert raised.value.output == "outer"


@pytest.mark.parametrize("threadable", [True, False])
def test_alias_capture_ignores_handled_failure(xonsh_session, raise_env, threadable):
    """An alias that handled the failure of a command it captured succeeds."""

    def handles(args, stdout):
        try:
            subproc_captured_stdout(["exit5"])
        except CalledProcessError as error:
            print(f"handled {error.returncode}", file=stdout)

    xonsh_session.aliases["exit5"] = lambda: 5
    xonsh_session.aliases["handles"] = handles if threadable else unthreadable(handles)
    assert subproc_captured_stdout(["handles"]) == "handled 5"


@skip_if_on_windows
def test_capture_in_piped_alias_does_not_hang(
    capture_gates, raise_env, xonsh_session, xonsh_events
):
    """``$(outer | upper)``, where ``outer`` captures a command, used to hang.

    When the inner capture ended, ``XSH.lastcmd`` was the outer pipeline:
    the inner capture waited for it to end, that is for ``outer`` itself.
    """
    inner = capture_gates.alias("inner")
    upper_started = threading.Event()

    def outer(args, stdout):
        print(subproc_captured_stdout(inner), file=stdout)

    def upper(args, stdin, stdout):
        upper_started.set()
        stdout.write(stdin.read().upper())

    xonsh_session.aliases.update(outer=outer, upper=upper)

    @xonsh_events.on_pre_spec_run
    def publish_inner_first(spec, **_):
        # The outer pipeline is published after its last stage starts. Hold
        # that stage until the inner capture is published, so the outer
        # pipeline is ``lastcmd`` when the inner capture ends.
        if spec.args == ["upper"]:
            capture_gates.wait_running(inner)

    result = capture_gates.start(subproc_captured_stdout, ["outer"], "|", ["upper"])
    capture_gates.wait_running(["upper"])
    assert upper_started.wait(capture_gates.timeout)
    capture_gates.release("inner")
    assert result.result(capture_gates.timeout) == "INNER"


@pytest.mark.parametrize("in_boolop", [False, True])
def test_disabled_raise_reads_no_pipeline(capture_gates, xonsh_session, in_boolop):
    """With ``$XONSH_SUBPROC_RAISE_ERROR`` off nothing is checked: a failed
    capture returns its output while another thread's command runs."""
    xonsh_session.env.update(
        XONSH_SUBPROC_RAISE_ERROR=False,
        XONSH_SUBPROC_CMD_RAISE_ERROR=False,
    )
    first, second = (
        capture_gates.alias("first", status=7),
        capture_gates.alias("second"),
    )
    first_result = capture_gates.start(
        _capture, subproc_captured_stdout, first, in_boolop
    )
    capture_gates.wait_running(first)
    second_result = capture_gates.start(
        _capture, subproc_captured_stdout, second, in_boolop
    )
    capture_gates.wait_running(second)

    capture_gates.release("first")
    assert first_result.result(capture_gates.timeout) == "first"
    capture_gates.release("second")
    assert second_result.result(capture_gates.timeout) == "second"


@pytest.mark.parametrize(
    "captured", [subproc_captured_object, subproc_captured_hiddenobject]
)
def test_object_carries_own_status(xonsh_session, raise_env, captured):
    """``!()`` and ``![]`` return their pipeline with its own status: the
    boolop check raises for ``![]`` and leaves ``!()`` to the user."""

    # An alias returns its status itself.  The status of a child process
    # can read 0 when two threads reap it, which would make this flaky.
    def exit8(args, stdout):
        print("object", file=stdout)
        return 8

    xonsh_session.aliases["exit8"] = exit8
    pipeline = captured(["exit8"])
    try:
        assert (pipeline.returncode, pipeline.output) == (8, "object")
        if captured is subproc_captured_object:
            assert subproc_check_boolop(pipeline) is pipeline
        else:
            with pytest.raises(CalledProcessError) as raised:
                subproc_check_boolop(pipeline)
            assert (raised.value.returncode, raised.value.cmd) == (8, ["exit8"])
            assert raised.value.output == "object"
    finally:
        pipeline.end()


@pytest.mark.parametrize(
    "output_format, expected",
    [
        ("stream_lines", "one\ntwo\n"),
        ("list_lines", ["one", "two"]),
    ],
)
def test_capture_format_contract(xonsh_session, output_format, expected):
    xonsh_session.env["XONSH_SUBPROC_OUTPUT_FORMAT"] = output_format
    assert (
        subproc_captured_stdout([sys.executable, "-c", "print('one'); print('two')"])
        == expected
    )


@pytest.mark.parametrize("helper, expected", HELPERS)
def test_exec_alias_runs_at_call_site(xonsh_session, raise_env, helper, expected):
    """The helpers call ``run_subproc`` directly.  ``ExecAlias`` finds its
    caller's frame by depth, so a call added in between would run the
    alias in the frame of the helper."""
    label = "call_site"
    xonsh_session.aliases["show_label"] = ExecAlias("print(label)")
    assert helper(["show_label"]) == expected(label)


def test_run_subproc_checks_only_when_asked(xonsh_session, raise_env):
    """Callers of ``run_subproc`` other than the helpers see no new errors."""
    xonsh_session.aliases["exit3"] = lambda: 3
    assert run_subproc([["exit3"]], captured="stdout") == ""
    with pytest.raises(CalledProcessError):
        run_subproc([["exit3"]], captured="stdout", check=True)


def test_unload_forgets_last_pipeline(xonsh_session, raise_env):
    """A reloaded session does not check a statement against the status of
    a command that ran before it was unloaded."""
    xonsh_session.aliases["exit3"] = lambda: 3
    assert subproc_captured_hiddenobject(["exit3"]).returncode == 3
    with pytest.raises(CalledProcessError):
        subproc_check_boolop("output")

    execer, env = xonsh_session.execer, xonsh_session.env
    xonsh_session.unload()
    xonsh_session.load(execer=execer, ctx={}, env=env)
    assert xonsh_session.lastcmd is None
    assert xonsh_session.interface.lastcmd is None
    assert subproc_check_boolop("output") == "output"
