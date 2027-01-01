# when xonsh is not installed in the current env
# pytest_plugins = ("xonsh.pytest.plugin",)

import concurrent.futures
import sys
import threading
import time

import pytest

# Waits for its release file, then prints its label.
_GATED_CHILD = """\
import os, sys, time
release, label = sys.argv[1:]
while not os.path.exists(release):
    time.sleep(0.005)
print(label)
"""


class CaptureGates:
    """Commands that keep running until the test releases them.

    A test runs a command in a thread, waits until its pipeline is the
    published ``XSH.lastcmd`` and then starts the next command, so the
    commands overlap at a known point without patching xonsh internals.
    """

    # Generous: on a loaded CI runner a child may take seconds to start.
    timeout = 30

    def __init__(self, session, path):
        self.session = session
        self.path = path
        self.script = path / "gated_child.py"
        self.script.write_text(_GATED_CHILD)
        self.events = {}
        self.started = {}
        self.aliases = []
        self.threads = []

    def command(self, label):
        """An external command that prints ``label`` once released."""
        self.events.setdefault(label, threading.Event())
        return [sys.executable, str(self.script), str(self.path / label), label]

    def alias(self, label, status=0):
        """A callable alias that prints ``label`` and returns ``status``
        once released."""
        event = self.events.setdefault(label, threading.Event())
        started = threading.Event()

        def gate(args, stdout):
            started.set()
            event.wait(self.timeout)
            print(label, file=stdout)
            return status

        name = f"gate_{label}"
        self.session.aliases[name] = gate
        self.aliases.append(name)
        self.started[name] = started
        return [name]

    def start(self, func, *args, **kwargs):
        """Call ``func`` in a daemon thread and return its future."""
        future = concurrent.futures.Future()

        def run():
            try:
                future.set_result(func(*args, **kwargs))
            except BaseException as error:
                future.set_exception(error)

        thread = threading.Thread(target=run, daemon=True)
        self.threads.append(thread)
        thread.start()
        return future

    def wait_running(self, cmd):
        """Wait until the pipeline of ``cmd`` is the published ``lastcmd``.

        For an alias, also wait until its body runs.  Its thread swaps the
        process's streams before that, and releasing another alias while it
        does would hit a race in that swap instead (fixed by #6703).
        """
        started = self.started.get(cmd[0])
        if started is not None and not started.wait(self.timeout):
            raise AssertionError(f"{cmd} did not start")
        deadline = time.monotonic() + self.timeout
        while time.monotonic() < deadline:
            last = self.session.lastcmd
            if last is not None and list(last.args) == cmd:
                return last
            time.sleep(0.002)
        raise AssertionError(f"{cmd} did not start")

    def release(self, label):
        (self.path / label).touch()
        self.events[label].set()

    def close(self):
        for label in self.events:
            self.release(label)
        for thread in self.threads:
            thread.join(self.timeout)
        for name in self.aliases:
            self.session.aliases.pop(name, None)


@pytest.fixture
def capture_gates(xonsh_session, tmp_path):
    """Commands that block until released; see ``CaptureGates``."""
    gates = CaptureGates(xonsh_session, tmp_path)
    yield gates
    gates.close()
