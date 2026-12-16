import contextlib
import io
import os
import signal
import sys
import threading
from unittest.mock import patch

import pytest

from xonsh.platform import ON_WINDOWS
from xonsh.procs.proxies import ProcProxy, ProcProxyThread, still_writable
from xonsh.procs.readers import safe_fdclose

skip_if_not_on_windows = pytest.mark.skipif(
    not ON_WINDOWS, reason="SIGBREAK / Ctrl+Break only exist on Windows"
)

# ── Helpers ──────────────────────────────────────────────────────────────


def _make_fake_spec(**overrides):
    defaults = dict(
        last_in_pipeline=False,
        captured_stdout=None,
        captured_stderr=None,
        pipe_channels=[],
        stack=None,
    )
    defaults.update(overrides)
    return type("FakeSpec", (), defaults)()


def _make_proc_proxy(f, xession, stdin=None, stdout=None, stderr=None):
    """Create a ProcProxy with a fake spec already attached."""
    p = ProcProxy(f=f, args=[], stdin=stdin, stdout=stdout, stderr=stderr, env={})
    p.spec = _make_fake_spec()
    return p


def _fd_is_open(fd):
    try:
        os.fstat(fd)
        return True
    except OSError:
        return False


# ── still_writable: fd=-1 must not mask real errors ──────────────────────


def test_still_writable_negative_fd_returns_true():
    """fd=-1 means no pipe — treat as writable so OSError is not masked."""
    assert still_writable(-1) is True


def test_still_writable_closed_fd_returns_false():
    """A closed fd should return False (pipe broken by downstream)."""
    r, w = os.pipe()
    os.close(w)
    assert still_writable(w) is False
    os.close(r)


def test_still_writable_open_fd_returns_true():
    """An open writable fd should return True."""
    r, w = os.pipe()
    assert still_writable(w) is True
    os.close(r)
    os.close(w)


def test_proc_proxy_thread_oserror_not_masked_without_pipe(xession):
    """Alias raising OSError without piped stdout must return 1, not 0."""
    with patch.object(ProcProxyThread, "start"):
        p = ProcProxyThread(
            f=lambda: (_ for _ in ()).throw(OSError("real error")),
            args=[],
            stdin=None,
            stdout=None,
            stderr=None,
            env={},
        )
    p.spec = _make_fake_spec()
    # c2pwrite and errwrite are -1 (no pipe)
    assert p.c2pwrite == -1
    assert p.errwrite == -1

    p.run()

    assert p.returncode == 1, (
        f"expected returncode=1 for real OSError, got {p.returncode}"
    )


# ── ProcProxyThread: devnull leak on f=None ──────────────────────────────


def test_close_devnull_called_when_f_is_none(xession):
    """_close_devnull must be called even when f is None (early return)."""
    with patch.object(ProcProxyThread, "start"):
        p = ProcProxyThread(
            f=None,
            args=[],
            stdin=None,
            stdout=None,
            stderr=None,
        )

    p._devnull = os.open(os.devnull, os.O_RDWR)
    devnull_fd = p._devnull

    p.run()

    assert not hasattr(p, "_devnull"), "_devnull attr should be deleted"
    assert not _fd_is_open(devnull_fd), f"fd {devnull_fd} should be closed"


# ── ProcProxy.wait(): explicit fd cleanup ────────────────────────────────


class TestProcProxyWaitFdCleanup:
    """ProcProxy.wait() must explicitly close file handles it creates."""

    def test_stdin_int_fd_explicitly_closed(self, xession):
        """stdin as int fd → safe_fdclose called on the wrapper."""
        r, w = os.pipe()
        os.write(w, b"hello")
        os.close(w)

        def alias(stdin):
            stdin.read()

        p = _make_proc_proxy(alias, xession, stdin=r)
        with patch(
            "xonsh.procs.proxies.safe_fdclose", wraps=safe_fdclose
        ) as mock_close:
            p.wait()
            # At least one call should be a TextIOWrapper wrapping our fd
            closed_handles = [c.args[0] for c in mock_close.call_args_list]
            assert any(isinstance(h, io.TextIOWrapper) for h in closed_handles), (
                f"expected TextIOWrapper in closed handles, got {closed_handles}"
            )

    def test_stdout_int_fd_explicitly_closed(self, xession):
        """stdout as int fd >= 3 → safe_fdclose called on the wrapper."""
        r, w = os.pipe()

        def alias(stdout):
            stdout.write("hi")

        p = _make_proc_proxy(alias, xession, stdout=w)
        with patch(
            "xonsh.procs.proxies.safe_fdclose", wraps=safe_fdclose
        ) as mock_close:
            p.wait()
            closed_handles = [c.args[0] for c in mock_close.call_args_list]
            assert any(isinstance(h, io.TextIOWrapper) for h in closed_handles), (
                f"expected TextIOWrapper in closed handles, got {closed_handles}"
            )
        os.close(r)

    def test_stderr_int_fd_explicitly_closed(self, xession):
        """stderr as int fd >= 3 → safe_fdclose called on the wrapper."""
        r, w = os.pipe()

        def alias(stderr):
            stderr.write("err")

        p = _make_proc_proxy(alias, xession, stderr=w)
        with patch(
            "xonsh.procs.proxies.safe_fdclose", wraps=safe_fdclose
        ) as mock_close:
            p.wait()
            closed_handles = [c.args[0] for c in mock_close.call_args_list]
            assert any(isinstance(h, io.TextIOWrapper) for h in closed_handles), (
                f"expected TextIOWrapper in closed handles, got {closed_handles}"
            )
        os.close(r)

    def test_sys_stdout_not_in_owned(self, xession):
        """stdout=None uses sys.stdout — must NOT be passed to safe_fdclose."""

        def alias():
            pass

        p = _make_proc_proxy(alias, xession)
        with patch(
            "xonsh.procs.proxies.safe_fdclose", wraps=safe_fdclose
        ) as mock_close:
            p.wait()
            closed_handles = [c.args[0] for c in mock_close.call_args_list]
            assert sys.stdout not in closed_handles
            assert sys.stderr not in closed_handles

    def test_filelike_stdout_not_in_owned(self, xession):
        """stdout as file-like we don't own — must NOT be in safe_fdclose."""
        buf = io.StringIO()

        def alias(stdout):
            stdout.write("hi")

        p = _make_proc_proxy(alias, xession, stdout=buf)
        with patch(
            "xonsh.procs.proxies.safe_fdclose", wraps=safe_fdclose
        ) as mock_close:
            p.wait()
            closed_handles = [c.args[0] for c in mock_close.call_args_list]
            assert buf not in closed_handles

    def test_fd_closed_even_on_exception(self, xession):
        """Owned handles closed even when the alias raises."""
        r, w = os.pipe()

        def alias(stdout):
            raise RuntimeError("boom")

        p = _make_proc_proxy(alias, xession, stdout=w)
        with patch(
            "xonsh.procs.proxies.safe_fdclose", wraps=safe_fdclose
        ) as mock_close:
            p.wait()
            assert p.returncode == 1
            closed_handles = [c.args[0] for c in mock_close.call_args_list]
            assert any(isinstance(h, io.TextIOWrapper) for h in closed_handles), (
                "owned stdout must be closed despite exception"
            )
        os.close(r)

    def test_all_three_fds_explicitly_closed(self, xession):
        """stdin + stdout + stderr all as int fds — all explicitly closed."""
        in_r, in_w = os.pipe()
        out_r, out_w = os.pipe()
        err_r, err_w = os.pipe()
        os.write(in_w, b"data")
        os.close(in_w)

        def alias(stdin, stdout, stderr):
            stdout.write(stdin.read())

        p = _make_proc_proxy(alias, xession, stdin=in_r, stdout=out_w, stderr=err_w)
        with patch(
            "xonsh.procs.proxies.safe_fdclose", wraps=safe_fdclose
        ) as mock_close:
            p.wait()
            closed_handles = [c.args[0] for c in mock_close.call_args_list]
            wrappers = [h for h in closed_handles if isinstance(h, io.TextIOWrapper)]
            assert len(wrappers) == 3, (
                f"expected 3 TextIOWrappers closed, got {len(wrappers)}"
            )
        os.close(out_r)
        os.close(err_r)


# ── ProcProxyThread SIGBREAK handling (Windows Ctrl+Break, issue #4852) ────


def _bare_proxy_thread(*, returncode=None, interrupted=False):
    """A ProcProxyThread skeleton with only the attributes the SIGBREAK
    handlers touch — no thread, no callable alias."""
    inst = ProcProxyThread.__new__(ProcProxyThread)
    inst._interrupted = interrupted
    inst.returncode = returncode
    # Both default to None so the GC-time __del__ (which calls _restore_sigint
    # then _restore_sigbreak) is a clean no-op and never touches the
    # Windows-only signal.SIGBREAK on POSIX.
    inst.old_int_handler = None
    inst.old_break_handler = None
    return inst


def test_proxy_signal_break_marks_interrupted_while_running():
    """While the alias is still running, the break only records the
    interrupt; it must not restore the handler yet."""
    inst = _bare_proxy_thread(returncode=None)
    restored = []
    inst._restore_sigbreak = lambda **kw: restored.append(kw)
    inst._signal_break(21, None)
    assert inst._interrupted is True
    assert restored == []


def test_proxy_signal_break_is_idempotent():
    """A second delivery while already interrupted is a no-op."""
    inst = _bare_proxy_thread(returncode=0, interrupted=True)
    restored = []
    inst._restore_sigbreak = lambda **kw: restored.append(kw)
    inst._signal_break(21, None)
    assert restored == []


@skip_if_not_on_windows
def test_proxy_signal_break_restores_and_chains(monkeypatch):
    """Once the alias has finished, the break restores the previous handler
    and chains to it, raising the catchable KeyboardInterrupt."""
    import xonsh.procs.proxies as pmod

    calls = []
    monkeypatch.setattr(pmod.signal, "signal", lambda s, h: calls.append((s, h)))
    inst = _bare_proxy_thread(returncode=0)
    inst.old_break_handler = signal.default_int_handler
    with pytest.raises(KeyboardInterrupt):
        inst._signal_break(int(signal.SIGBREAK), object())
    assert inst._interrupted is True
    assert (signal.SIGBREAK, signal.default_int_handler) in calls
    assert inst.old_break_handler is None


@skip_if_not_on_windows
def test_proxy_restore_sigbreak_without_frame_sets_returncode(monkeypatch):
    """Cleanup-path restore (frame=None) reinstalls the old handler, does not
    chain, and marks an interrupted alias as failed (returncode=1)."""
    import xonsh.procs.proxies as pmod

    calls = []
    monkeypatch.setattr(pmod.signal, "signal", lambda s, h: calls.append((s, h)))
    inst = _bare_proxy_thread(returncode=0, interrupted=True)
    inst.old_break_handler = signal.default_int_handler
    inst._restore_sigbreak()  # frame=None -> no chaining, no raise
    assert (signal.SIGBREAK, signal.default_int_handler) in calls
    assert inst.old_break_handler is None
    assert inst.returncode == 1


# ── Overlapping proxy threads ────────────────────────────────────────────


@pytest.mark.skipif(ON_WINDOWS, reason="uses tr")
@pytest.mark.timeout(30)
def test_stage_that_outlives_the_previous_one_writes_to_its_pipe(xonsh_session):
    """``first | second | tr``: ``second`` starts before ``first`` ends and
    prints after it. The end of ``first`` must not give ``sys.stdout`` back to
    the process (``second``'s line would skip ``tr``), nor close a stream that
    ``first`` did not open (``second`` would never end).
    """
    first_started = threading.Event()
    second_started = threading.Event()
    first_thread = []

    def _first(args, stdin, stdout, stderr):
        first_thread.append(threading.current_thread())
        first_started.set()
        second_started.wait(5)

    def _second(args):
        second_started.set()
        assert first_started.wait(5)
        first_thread[0].join(5)
        print("second")

    xonsh_session.aliases["first"] = _first
    xonsh_session.aliases["second"] = _second
    out = xonsh_session.execer.eval("$(first | second | tr a-z A-Z)")
    assert out == "SECOND"


@pytest.mark.timeout(30)
def test_stage_that_outlives_the_previous_one_writes_to_its_stderr_pipe(
    xonsh_session,
):
    """``first | second``: ``second`` starts before ``first`` ends and writes to
    ``sys.stderr`` after it. ``!()`` must capture that line, and once the
    pipeline is over the process has its own streams back.
    """
    first_started = threading.Event()
    second_started = threading.Event()
    first_thread = []

    def _first(args, stdin, stdout, stderr):
        first_thread.append(threading.current_thread())
        first_started.set()
        second_started.wait(5)

    def _second(args):
        second_started.set()
        assert first_started.wait(5)
        first_thread[0].join(5)
        print("second", file=sys.stderr)

    xonsh_session.aliases["first"] = _first
    xonsh_session.aliases["second"] = _second
    process_stdout, process_stderr = sys.stdout, sys.stderr
    pipeline = xonsh_session.execer.eval("!(first | second)")
    pipeline.end()
    assert pipeline.err == "second\n"
    assert sys.stdout is process_stdout
    assert sys.stderr is process_stderr


@pytest.mark.timeout(30)
def test_alias_writes_to_its_pipe_after_sys_stdout_is_replaced_under_a_running_one(
    xonsh_session,
):
    """The interactive shell puts its Tee in ``sys.stdout`` for every command,
    also while a callable alias thread from an earlier command (one left running
    after Ctrl+C, a background job) still runs. A new alias must still write to
    its own pipe.
    """
    started = threading.Event()
    release = threading.Event()

    def _lingering(args):
        started.set()
        release.wait(10)

    def _hello(args):
        print("hello")

    xonsh_session.aliases["lingering"] = _lingering
    xonsh_session.aliases["hello"] = _hello
    process_stdout = sys.stdout
    lingering = xonsh_session.execer.eval("!(lingering)")
    try:
        assert started.wait(5)
        tee = io.StringIO()  # stands in for the shell's per-command Tee
        with contextlib.redirect_stdout(tee):
            out = xonsh_session.execer.eval("$(hello)")
    finally:
        release.set()
        lingering.end()
    assert out == "hello"
    assert tee.getvalue() == ""
    assert sys.stdout is process_stdout
