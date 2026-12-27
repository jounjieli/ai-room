"""A wait that is woken after its hook.cmd was replaced, deleted or moved still wakes the conversation.

cmd reads a .cmd file line by line and opens it again, at the byte it had reached, each time a program
it waited for ends. A wait lasts for days; on 12-28 an update put a longer hook.cmd in the place of
the one three idle conversations were waiting under. Each of their waits ended with the exit code that
wakes (2), cmd then read some other line of the new file (exit /b 0), and the messages woke nobody.

    python -m unittest tests.test_hook_swapped -v
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_plugins as t  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
HOOK = REPO / "plugin" / "hook.cmd"
PY = sys.executable
N = b"\r\n"
LIFE = b'"%py%" -I -B "%~dp0plugin_life.py" run --side '
RUNS = {  # the five hooks: the line that runs the program, and the byte it starts at in 2.1.1 (builds 108 to 114)
    ("claude", "wait"): (LIFE + b"claude ai_room.py wait --side claude", 3323),
    ("claude", "check"): (b'"%py%" -I -S -B "%room%\\ai_room_check.py"', 3496),
    ("codex", "wait"): (LIFE + b'codex ai_room_codex.py wait --lifetime "%~3"', 3565),
    ("codex", "interrupt"): (LIFE + b"codex ai_room_codex.py interrupt", 3688),
    ("codex", "check"): (LIFE + b"codex ai_room_codex.py check", 4268),
}
WAKES = ("claude", "wait")  # the one whose exit code the App looks at
# Stands in for the programs: says that it ran, waits to be let go, then ends as asked.
STAND_IN = """import os, sys, time
from pathlib import Path
here = Path(os.environ["AI_ROOM_HOME"]).parent
with open(here / "ran", "a") as f:
    f.write("x")
end = time.time() + 60
while not (here / "go").exists() and time.time() < end:
    time.sleep(0.05)
sys.stdout.write("said")
sys.stderr.write("a new message")
sys.exit(int((here / "code").read_text()))
"""


def of_2_1_1():
    """That file as cmd meets it: every program at the same byte, and the exit on the line after it."""
    data = HOOK.read_bytes()
    for a, b, times in ((b" & exit" + N + b"rem spacer 15" + N, N + b"exit /b %errorlevel%" + N, 1),
                        (b" & exit 0" + N + N, N + b"exit /b 0" + N, 4)):
        assert (data.count(a), len(a)) == (times, len(b)), a
        data = data.replace(a, b)
    return data


def moved_on(data, by):
    """The same file with everything after its first lines `by` bytes further on."""
    return data.replace(b"setlocal" + N, b"setlocal" + N + b"rem " + b"x" * (by - 6) + N, 1)


@unittest.skipUnless(os.name == "nt", "the hook launcher is a Windows .cmd")
class HookSwapped(unittest.TestCase):
    def hook(self, first, change, which, code):
        """Start a hook under `first`, let `change(lib)` happen while its program runs, then let it
        end with `code`: (how many programs ran, the hook's exit code, what it said, its stderr)."""
        root = Path(tempfile.mkdtemp(prefix="airoom-hook-"))
        try:
            lib, room = root / "plug" / "lib", root / "room"
            lib.mkdir(parents=True)
            (room / "state").mkdir(parents=True)
            (room / "python.txt").write_text(PY, "ascii")
            (room / "plugins.json").write_text('{"claude": {}, "codex": {}}', "ascii")
            (root / "code").write_text(str(code), "ascii")
            for program in (lib / "plugin_life.py", room / "ai_room_check.py", room / "ai_room_codex.py"):
                program.write_text(STAND_IN, "ascii")
            (lib / "hook.cmd").write_bytes(first)
            env = dict(os.environ, AI_ROOM_HOME=str(room))
            env.pop("CODEX_THREAD_ID", None)
            p = subprocess.Popen(["cmd.exe", "/d", "/c", "call", str(lib / "hook.cmd"), *which, "5"], env=env,
                                 cwd=str(root), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE)
            end = time.time() + 40
            while not (root / "ran").exists() and time.time() < end and p.poll() is None:
                time.sleep(0.05)
            self.assertTrue((root / "ran").exists(), "the program never started")
            change(lib)
            (root / "go").write_text("x")
            out, err = p.communicate(timeout=60)
            return len((root / "ran").read_text()), p.returncode, out, err
        finally:
            shutil.rmtree(root, ignore_errors=True)

    def all_right(self, cases):
        """Each case: what it is, the file, the change, the hook, its program's exit code. The App must
        see that code from the hook that wakes and 0 from the others, what the program said, no more."""
        with ThreadPoolExecutor(4) as pool:
            got = list(pool.map(lambda c: self.hook(*c[1:]), cases))
        for (what, _, _, which, code), seen in zip(cases, got):
            with self.subTest(f"{' '.join(which)}: {what}"):
                self.assertEqual(seen, (1, code if which == WAKES else 0, b"said", b"a new message"))

    def test_the_exit_code_comes_through_whatever_happened_to_the_file(self):
        now = HOOK.read_bytes()

        def put(data):
            return lambda lib: (lib / "hook.cmd").write_bytes(data)

        def deleted(lib):
            (lib / "hook.cmd").unlink()

        def moved(lib):
            os.rename(lib.parent, lib.parent.with_name("plug-old"))
        shorter = re.sub(rb"(?m)^rem .*\r\n", b"", now)
        self.assertLess(len(shorter), len(now))
        changes = [("nothing changed", lambda lib: None), ("a longer file", put(moved_on(now, 305))),
                   ("a shorter file", put(shorter)), ("an empty file", put(b"")),
                   ("the file deleted", deleted), ("the plugin's folder moved", moved)]
        self.all_right([(what, now, change, which, 2) for which in RUNS for what, change in changes]
                       + [("the end of its time: 0 stays 0", now, put(shorter), WAKES, 0)])

    def test_a_hook_of_2_1_1_ends_right_after_this_file_came_in_its_place(self):
        now, old = HOOK.read_bytes(), of_2_1_1()
        for which, (line, at) in RUNS.items():
            self.assertEqual((now.index(line), old.index(line)), (at, at),
                             f"{which}: a hook of 2.1.1 that is running reads on by this place")

        def update(lib):
            (lib / "hook.cmd").write_bytes(now)
        self.all_right([("2.1.1 to this one", old, update, which, 2) for which in RUNS])
        seen = self.hook(old, lambda lib: (lib / "hook.cmd").write_bytes(moved_on(now, 305)), WAKES, 2)
        self.assertNotEqual(seen[1], 2, "with the lines elsewhere such a wake is lost: this test can tell")

    def test_nothing_is_left_to_read_after_a_program(self):
        data = HOOK.read_bytes()
        runs = [x for x in data.split(N) if x.startswith(b'"%py%"')]
        self.assertEqual(runs, [line + (b" & exit" if which == WAKES else b" & exit 0")
                                for which, (line, _) in RUNS.items()])
        self.assertNotIn(b"\n", data.replace(N, b""), "CRLF throughout: the places above count on it")


@unittest.skipUnless(os.name == "nt", "the hook launcher is a Windows .cmd")
class RealWait(unittest.TestCase):
    setUp, tearDown = t.Plugins.setUp, t.Plugins.tearDown
    plugin, life, setup_room = t.Plugins.plugin, t.Plugins.life, t.Plugins.setup_room

    def test_a_real_wait_wakes_after_an_update_put_another_hook_in_its_place(self):
        """The whole way: a registered conversation, the real programs, one message, exit code 2."""
        claude = self.plugin("a", "claude")
        self.setup_room(claude, "claude")
        sid = "11111111-2222-3333-4444-555555555555"
        (self.room / "registry.json").write_text(json.dumps({"version": 1, "sessions": [
            {"session": sid, "side": "claude", "label": "Claude-test", "threads": ["main"], "note": ""}]}), "utf-8")
        hook = claude / "lib" / "hook.cmd"
        p = subprocess.Popen(["cmd.exe", "/d", "/c", "call", str(hook), "claude", "wait"], env=self.env,
                             cwd=str(self.tmp), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE)
        try:
            p.stdin.write(json.dumps({"session_id": sid, "hook_event_name": "Stop", "cwd": str(self.tmp)}).encode())
            p.stdin.close()
            p.stdin = None
            note, end = self.room / "state" / "waiters" / f"{sid}.json", time.time() + 60
            while not note.exists() and time.time() < end and p.poll() is None:
                time.sleep(0.1)
            self.assertTrue(note.exists(), "the wait never started")
            was = hook.read_bytes()
            hook.write_bytes(moved_on(was, 305))
            inbox = self.room / "state" / "inbox" / f"{sid}.jsonl"
            inbox.parent.mkdir(parents=True, exist_ok=True)
            inbox.write_text(json.dumps({"channel": "1", "main": True, "id": "7", "from": "x", "tag": ""}) + "\n",
                             "utf-8")
            _, err = p.communicate(timeout=60)
        finally:
            if p.poll() is None:
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True)
        said = err.decode("utf-8", "replace")
        self.assertEqual(p.returncode, 2, said)
        self.assertIn("喚醒", said)


if __name__ == "__main__":
    unittest.main()
