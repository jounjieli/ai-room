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
WAIT = {"claude": b'"%py%" -I -B "%~dp0plugin_life.py" run --side claude ai_room.py wait --side claude',
        "codex": b'"%py%" -I -B "%~dp0plugin_life.py" run --side codex ai_room_codex.py wait --lifetime "%~3"'}
NEXT = {"claude": b"exit /b %errorlevel%", "codex": b"exit /b 0"}  # the line after it in 2.1.1
# Where these two lines start in the hook.cmd of 2.1.1 (builds 108 to 113) and of build 114.
AT = {"claude": 3323, "codex": 3565}
# Stands in for plugin_life.py: says that it runs, waits to be let go, then ends as asked.
STAND_IN = """import sys, time
from pathlib import Path
here = Path(sys.argv[0]).parent.parent.parent
(here / "started").write_text("x")
end = time.time() + 60
while not (here / "go").exists() and time.time() < end:
    time.sleep(0.05)
sys.stderr.write("a new message")
sys.exit(int((here / "code").read_text()))
"""


def of_2_1_1(side):
    """That file as far as this wait goes: its line at the same byte, the exit on the next one."""
    now = HOOK.read_bytes()
    line = next(x for x in now.split(N) if x.startswith(WAIT[side]))
    head, tail = now.split(line + N)
    head = head.replace(b"setlocal" + N, b"setlocal" + N + b"rem fill" + N, 1)  # room to fit it below
    head = head.replace(b"rem fill" + N, b"rem " + b"x" * (AT[side] - len(head) + 4) + N) \
        if len(head) <= AT[side] else head.replace(b"rem fill" + N, b"")
    return head + WAIT[side] + N + NEXT[side] + N + tail


@unittest.skipUnless(os.name == "nt", "the hook launcher is a Windows .cmd")
class HookSwapped(unittest.TestCase):
    def wait(self, first, change, side="claude", code=2):
        """Start a wait under `first`, let `change(lib)` happen while it waits, then let it end."""
        root = Path(tempfile.mkdtemp(prefix="airoom-hook-"))
        try:
            lib, room = root / "plug" / "lib", root / "room"
            lib.mkdir(parents=True)
            (room / "state").mkdir(parents=True)
            (room / "python.txt").write_text(PY, "ascii")
            (room / "plugins.json").write_text('{"claude": {}, "codex": {}}', "ascii")
            (root / "code").write_text(str(code), "ascii")
            (lib / "plugin_life.py").write_text(STAND_IN, "ascii")
            (lib / "hook.cmd").write_bytes(first)
            p = subprocess.Popen(["cmd.exe", "/d", "/c", "call", str(lib / "hook.cmd"), side, "wait", "5"],
                                 env=dict(os.environ, AI_ROOM_HOME=str(room)), cwd=str(root),
                                 stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            end = time.time() + 40
            while not (root / "started").exists() and time.time() < end and p.poll() is None:
                time.sleep(0.05)
            self.assertTrue((root / "started").exists(), "the wait never started")
            change(lib)
            (root / "go").write_text("x")
            out, err = p.communicate(timeout=60)
            return p.returncode, out, err
        finally:
            shutil.rmtree(root, ignore_errors=True)

    def many(self, cases):
        """Each case: what it is, the file it starts under, the change, the side, its program's exit
        code, the exit code the App must see. A few at a time."""
        with ThreadPoolExecutor(4) as pool:
            got = list(pool.map(lambda c: self.wait(*c[1:5]), cases))
        for case, (rc, out, err) in zip(cases, got):
            with self.subTest(case[0]):
                self.assertEqual((rc, out, err), (case[5], b"", b"a new message"))

    def test_the_exit_code_comes_through_whatever_happened_to_the_file(self):
        now = HOOK.read_bytes()

        def put(data):
            return lambda lib: (lib / "hook.cmd").write_bytes(data)

        def deleted(lib):
            (lib / "hook.cmd").unlink()

        def moved(lib):
            os.rename(lib.parent, lib.parent.with_name("plug-old"))
        longer = now.replace(b"setlocal" + N, b"setlocal" + N + (b"rem a longer file" + N) * 20)
        shorter = re.sub(rb"(?m)^rem .*\r\n", b"", now)
        self.assertTrue(len(shorter) < len(now) < len(longer))
        self.many([
            ("nothing changed", now, lambda lib: None, "claude", 2, 2),
            ("a longer file", now, put(longer), "claude", 2, 2),
            ("a shorter file", now, put(shorter), "claude", 2, 2),
            ("an empty file", now, put(b""), "claude", 2, 2),
            ("the file deleted", now, deleted, "claude", 2, 2),
            ("the plugin's folder moved", now, moved, "claude", 2, 2),
            ("the end of its time: 0 stays 0", now, put(longer), "claude", 0, 0),
            ("the Codex wait ends with 0 whatever its program said", now, put(longer), "codex", 2, 0),
            ("the Codex wait, the file deleted", now, deleted, "codex", 2, 0),
        ])

    def test_a_wait_of_2_1_1_wakes_after_this_file_came_in_its_place(self):
        now = HOOK.read_bytes()
        old = {side: of_2_1_1(side) for side in AT}
        for side in AT:
            self.assertEqual(now.index(WAIT[side]), AT[side], f"{side}: the waits of 2.1.1 read on by this place")
            self.assertEqual(old[side].index(WAIT[side]), AT[side], f"{side}: and the stand-in has it there too")

        def update(lib):
            (lib / "hook.cmd").write_bytes(now)

        def elsewhere(lib):
            (lib / "hook.cmd").write_bytes(now.replace(b"setlocal" + N, b"setlocal" + N + b"rem " + b"x" * 299 + N))
        self.many([("2.1.1 to this one, Claude", old["claude"], update, "claude", 2, 2),
                   ("2.1.1 to this one, Codex", old["codex"], update, "codex", 2, 0)])
        rc, _, _ = self.wait(old["claude"], elsewhere)
        self.assertNotEqual(rc, 2, "with the lines elsewhere such a wake is lost: this test can tell")

    def test_nothing_is_left_to_read_after_a_program(self):
        data = HOOK.read_bytes()
        runs = [x for x in data.split(N) if x.startswith(b'"%py%"')]
        self.assertEqual(len(runs), 5)
        for line in runs:
            self.assertRegex(line, rb" & exit( 0)?$")
        self.assertEqual([x for x in runs if x.endswith(b"& exit")], [WAIT["claude"] + b" & exit"],
                         "only this one passes its program's exit code on")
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
            hook.write_bytes(was.replace(b"setlocal" + N, b"setlocal" + N + b"rem " + b"x" * 299 + N))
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
