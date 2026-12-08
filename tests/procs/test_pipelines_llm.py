"""LLM-generated tests for ``xonsh.procs.pipelines``."""

import os
import sys

from xonsh.procs.pipelines import CommandPipeline
from xonsh.procs.specs import run_subproc
from xonsh.pytest.tools import skip_if_on_windows


@skip_if_on_windows
def test_returncode_finalizes_unreaped_proc(xonsh_session):
    """Regression for #6456: if ``tee_stdout`` bails before reaping
    (intermittent under load), ``end()`` leaves ``proc.returncode``
    unset.  ``CommandPipeline.returncode`` must still produce a
    definite int — not ``None`` — so the raise-check helpers don't
    conflate "undetermined" with "succeeded".

    Use a successful ``!(true)`` as the carrier pipeline (so the test
    is independent of ``$XONSH_SUBPROC_CMD_RAISE_ERROR``, which the
    in-CI ``run-tests.xsh`` enables) and inject the bug state by
    swapping ``pipeline.proc`` for one whose ``returncode`` is ``None``
    until ``poll()`` is called.
    """
    pipeline: CommandPipeline = xonsh_session.execer.eval("!(true)")
    pipeline.end()
    assert pipeline.proc.returncode == 0  # sanity

    real_rc = 7

    class _UnreapedProc:
        returncode = None

        def poll(self):
            self.returncode = real_rc
            return real_rc

    pipeline.proc = _UnreapedProc()
    assert pipeline.returncode == real_rc


@skip_if_on_windows
def test_returncode_stays_none_when_proc_still_alive(xonsh_session):
    """The poll-based fallback added for #6456 must not block: a
    still-alive proc keeps ``returncode`` at ``None`` so suspended /
    background pipelines still report "undetermined" to the
    raise-checks (which intentionally skip on ``None``).
    """
    pipeline: CommandPipeline = xonsh_session.execer.eval("!(true)")
    pipeline.end()
    assert pipeline.proc.returncode == 0

    class _AliveProc:
        returncode = None

        def poll(self):
            return None  # proc still running

    pipeline.proc = _AliveProc()
    assert pipeline.returncode is None


@skip_if_on_windows
def test_returncode_poll_failure_trace(xonsh_session, monkeypatch, capsys):
    """When ``$XONSH_SUBPROC_TRACE`` is enabled, a failing ``poll()`` in
    the #6456 fallback must surface its exception on stderr instead of
    silently swallowing it — so that the rare "proc disappeared" path
    is debuggable.  With trace off, the swallow stays silent.
    """
    pipeline: CommandPipeline = xonsh_session.execer.eval("!(true)")
    pipeline.end()

    class _PollFails:
        returncode = None

        def poll(self):
            raise RuntimeError("simulated poll failure")

    pipeline.proc = _PollFails()

    # Trace off — silent swallow, returncode is None.
    monkeypatch.setitem(xonsh_session.env, "XONSH_SUBPROC_TRACE", 0)
    assert pipeline.returncode is None
    assert "simulated poll failure" not in capsys.readouterr().err

    # Trace on — exception surfaces on stderr; returncode is still None.
    monkeypatch.setitem(xonsh_session.env, "XONSH_SUBPROC_TRACE", 1)
    assert pipeline.returncode is None
    assert "simulated poll failure" in capsys.readouterr().err


@skip_if_on_windows
def test_captured_object_pipeline_in_return_command_shares_shell_process_group(
    xonsh_session,
):
    """A ``!(...)`` nested inside a @return_command alias body must run in
    xonsh's process group (#6687).

    The body runs on the main thread while the outer command is being
    resolved, and a captured="object" pipeline never takes the terminal,
    so a child that reads the terminal (e.g. fzf) would otherwise land
    in a background process group, be stopped with SIGTTIN, and the
    capture would come back empty.
    """
    xonsh_session.env["XONSH_INTERACTIVE"] = True
    child = [sys.executable, "-c", "import os; print(os.getpgid(0))"]

    @xonsh_session.aliases.register("wakka")
    @xonsh_session.aliases.return_command
    def _wakka(args):
        cp = run_subproc([child], captured="object")
        return ["echo", cp.out.strip()]

    assert run_subproc([["wakka"]], captured="stdout").strip() == str(os.getpgid(0))


@skip_if_on_windows
def test_captured_object_pipeline_at_top_level_keeps_own_process_group(
    xonsh_session,
):
    """A top-level ``!(...)`` keeps the previous behaviour: the child
    runs in its own process group. The shell returns to the prompt as
    soon as the live pipeline object is created, so a tty-reading child
    would race readline for input instead of owning the terminal.
    """
    xonsh_session.env["XONSH_INTERACTIVE"] = True
    child = [sys.executable, "-c", "import os; print(os.getpgid(0))"]
    cp = run_subproc([child], captured="object")
    assert cp.out.strip() == str(cp.proc.pid)
    assert cp.out.strip() != str(os.getpgid(0))
