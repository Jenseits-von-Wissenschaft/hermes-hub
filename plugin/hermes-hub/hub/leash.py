"""Ends a harness whose Hermes process is gone.

Since Hermes 1.0 each chat's turn and each Kanban card runs in a process of its own, which Hermes may kill (a stopped
step, a time limit, a gateway restart). The harness it started runs in a session of its own and would go on alone,
with nobody to read it. So every run has this small process beside it, holding the read end of a pipe whose write end
only the Hermes process has. The pipe closes when that process ends, however it ends:

- ``x`` was written: the harness has exited; nothing to do.
- ``f`` was written: its reply is in; it gets ``grace`` seconds to exit by itself, then is stopped.
- neither: the Hermes process died in the middle of the run; the harness is stopped at once.

Run as a script with the standard library only: ``python -I -S leash.py <pid> <grace seconds>``.
"""
import os
import signal
import subprocess
import sys
import time


def descendants(pid):
    """Every process below ``pid``, deepest first (a harness starts its shells in sessions of their own)."""
    try:
        listing = subprocess.run(['ps', '-A', '-o', 'pid=,ppid='], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    children = {}
    for line in listing.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
            children.setdefault(int(parts[1]), []).append(int(parts[0]))
    found, todo = [], [pid]
    while todo:
        for child in children.get(todo.pop(), ()):
            found.append(child)
            todo.append(child)
    return found[::-1]


def running(pid):
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def wait_for_exit(pid, seconds):
    until = time.time() + seconds
    while time.time() < until:
        if not running(pid):
            return True
        time.sleep(0.2)
    return not running(pid)


def main(argv):
    pid, grace = int(argv[1]), float(argv[2])
    said = sys.stdin.buffer.read()
    if b'x' in said or (b'f' in said and wait_for_exit(pid, grace)):
        return 0
    left = descendants(pid)
    for sig, seconds in ((signal.SIGINT, 5), (signal.SIGTERM, 5), (signal.SIGKILL, 2)):
        try:
            os.killpg(pid, sig)
        except OSError:
            break
        if wait_for_exit(pid, seconds):
            break
    for child in left:
        try:
            os.kill(child, signal.SIGTERM)
        except OSError:
            pass
    return 0


class Leash:
    """The Hermes process's side: the pipe's write end. Never in a run's way: without a leash the run goes on."""

    def __init__(self, pid, grace):
        self.process = None
        try:
            self.process = subprocess.Popen([sys.executable, '-I', '-S', os.path.abspath(__file__), str(pid),
                                             str(grace)], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                            stderr=subprocess.DEVNULL, start_new_session=True, cwd='/')
        except (OSError, ValueError):
            pass

    def _say(self, byte, close=False):
        if self.process is None or self.process.stdin is None or self.process.stdin.closed:
            return
        try:
            self.process.stdin.write(byte)
            self.process.stdin.flush()
            if close:
                self.process.stdin.close()
        except (OSError, ValueError):
            return

    def replied(self):
        self._say(b'f')

    def exited(self):
        self._say(b'x', close=True)
        if self.process is not None:
            try:
                self.process.wait(5)
            except subprocess.TimeoutExpired:
                pass


if __name__ == '__main__':
    sys.exit(main(sys.argv))
