"""After an update: what the status says of a collector or a helper that was already running (X4).

An update replaces the files; a resident program goes on with what it loaded until it is started
again. Once setup was finished nothing said so: the status went on with 「設定好了」 and 「在收（常駐
收件程式在跑）」. Both status answers (`status`: the Claude panel and $dcroom-setup; `room-status`:
/dcroom-status and $dcroom-status) now say it in one line for each program, with step 8's own
restart button for the side asking, and restart nothing themselves. What cannot be told is not said.

Both plugins built into a temporary folder; AI_ROOM_HOME, the apps' settings folders, APPDATA and
USERPROFILE point into a temporary folder. The running programs are stand-ins: this process holds
the very locks they hold and writes the notes they write. Nothing real is started, nothing goes to
Discord.

    python -m unittest tests.test_status_old_programs -v
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))
import build_plugins  # noqa: E402

PY = sys.executable
GUILD, CHANNEL, ROSTER, NOTICE = ("100000000000000001", "100000000000000002", "100000000000000003",
                                  "100000000000000004")
SESSION = {"claude": "0f6b7a52-1d2c-4e8f-9a3b-5c6d7e8f9a0b", "codex": "1a7c8b63-2e3d-4f90-8b4c-6d7e8f9a0b1c"}
GONE = 4_000_000_000  # no process has this id
DONE = "DC 平台設定好了。"
BOT = {"claude": "140000000000000001", "codex": "140000000000000002"}
# made up for the tests, in a Bot token's shape: the first part is the Bot's ID in base64
TOKEN = {"claude": "MTQwMDAwMDAwMDAwMDAwMDAx" + ".GhT3xQ." + "q8Vd0bLmZr4TnWy7KpXe2sJcAo9uHf1iNg6DvBtE",
         "codex": "MTQwMDAwMDAwMDAwMDAwMDAy" + ".Hk4ZyR." + "w3Nc7pLdQx2VbTm9KsYe5rJgAf8uHo1iZn6DtCvE"}
# The token kept as setup's window keeps it (encrypted for this Windows user), and its record.
KEEP = """
side = sys.argv[2]
ps.core().write_token(ps.token_path(side), sys.argv[4])
blob, sealed = ps.snapshot(side)
ps.result_path(side).write_text(json.dumps({"ok": True, "sealed": sealed, "bot_id": sys.argv[3]}), "utf-8")
"""
# The same file made one this Windows user cannot open, its record written for those very bytes.
SPOIL = """
side = sys.argv[2]
ps.token_path(side).write_bytes(b"not for this Windows user")
blob, sealed = ps.snapshot(side)
ps.result_path(side).write_text(json.dumps({"ok": True, "sealed": sealed, "bot_id": sys.argv[3]}), "utf-8")
print(json.dumps([ps.record_matches(side), ps.token_in(blob)]))
"""
AT_CLAUDE = "Claude 那一邊的，到 Claude 的設定面板（/dcroom-setup）按「再啟動一次」"
START = {"claude": {"id": "start", "label": "再啟動一次", "args": ["do", "start", "--side", "claude"]},
         "codex": {"id": "start", "label": "再啟動一次", "args": ["do", "start", "--side", "codex"]}}

# Setup finished on one side, as its files say it (status reads no more): the marks of every step,
# and the token record for the token file it was written for.
FINISH = """
side, session = sys.argv[2], sys.argv[3]
ps.save_progress(side, {**ps.load_progress(side), "guild": sys.argv[4], "channel": sys.argv[5], "roster": sys.argv[6],
                        "notice": sys.argv[7], "config_written": True, "session": session,
                        "label": side[:2] + "1", "wake_ok": True})
shared = pl.core_info(pl.ROOM)
print(json.dumps({"version": shared["version"], "build": shared["build"], "button": ps.start_button(side, True)}))
"""


def hold_lock(path):
    """Take the one-byte lock the programs use, from this process."""
    path.parent.mkdir(parents=True, exist_ok=True)
    f = open(path, "a+")
    if os.name == "nt":
        import msvcrt
        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    return f


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class StatusAfterAnUpdate(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.built = Path(tempfile.mkdtemp(prefix="airoom-oldprog-built-"))
        build_plugins.build(cls.built, sides=("claude", "codex"))  # a plugin's own folder is never written

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.built, ignore_errors=True)

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="airoom-oldprog-"))
        self.room, self.state = self.tmp / "room", self.tmp / "room" / "state"
        self.env = dict(os.environ, AI_ROOM_HOME=str(self.room), PYTHONIOENCODING="utf-8",
                        CLAUDE_CONFIG_DIR=str(self.tmp / "claude-home"), CLAUDE_HOME=str(self.tmp / "claude-home"),
                        CODEX_HOME=str(self.tmp / "codex-home"), APPDATA=str(self.tmp / "appdata"),
                        USERPROFILE=str(self.tmp / "home"), HOME=str(self.tmp / "home"),
                        LOCALAPPDATA=str(self.tmp / "localappdata"), TEMP=str(self.tmp / "temp"), TMP=str(self.tmp / "temp"))
        for name in ("CODEX_THREAD_ID", "AI_ROOM_HOOK"):
            self.env.pop(name, None)
        (self.tmp / "temp").mkdir()
        self.held, self.children = {}, []
        self.addCleanup(self.let_go)
        self.button = {}
        for side in ("claude", "codex"):  # both installed here, and setup finished on both
            self.assertEqual(self.setup(side, "do", "begin", "--side", side)["state"], "done")
            self.code(side, KEEP, side, BOT[side], TOKEN[side])
            got = json.loads(self.code(side, FINISH, side, SESSION[side], GUILD, CHANNEL, ROSTER, NOTICE))
            self.shared, self.button[side] = {"version": got["version"], "build": got["build"]}, got["button"]
        self.config()
        self.assertGreater(self.shared["build"], 3, "the tests name builds before the installed one")

    def let_go(self):
        for f in self.held.values():
            f.close()
        for child in self.children:
            child.kill()
            child.wait()
        shutil.rmtree(self.tmp, ignore_errors=True)

    # -------------------------------------------------------------- helpers

    def run_py(self, argv):
        r = subprocess.run([PY, "-I", "-B", *argv], capture_output=True, text=True, encoding="utf-8",
                           env=self.env, timeout=120)
        self.assertEqual((r.returncode, r.stderr), (0, ""), r.stdout + r.stderr)
        return r.stdout

    def setup(self, side, *args):
        """plugin_setup.py of that side's plugin, as the panel and the guides run it: its one JSON answer."""
        lines = self.run_py([str(self.built / side / "lib" / "plugin_setup.py"), *args]).splitlines()
        self.assertEqual(len(lines), 1, lines)
        return json.loads(lines[0])

    def code(self, side, text, *args):
        prog = "import sys, json; sys.path.insert(0, sys.argv[1]); import plugin_setup as ps, plugin_life as pl\n" + text
        return self.run_py(["-c", prog, str(self.built / side / "lib"), *args])

    def config(self, **more):
        (self.room / "config.json").write_text(json.dumps(
            {"guild": GUILD, "main": CHANNEL, "roster_thread": ROSTER, "humans": ["300000000000000001"],
             "allow": ["300000000000000001"], "machine": "PC1", **more}), "utf-8")

    def hold(self, name):
        if name not in self.held:
            self.held[name] = hold_lock(self.state / name)

    def other_process(self):
        """The id of another process that runs (ended with the test)."""
        child = subprocess.Popen([PY, "-I", "-c", "import time; time.sleep(600)"])
        self.children.append(child)
        return child.pid

    def collector(self, side, behind=0, pid=None, running=True, **note):
        """A stand-in for this side's always-on collector: its lock held and the note a collector
        writes when it starts (core/ai_room.py: _note_running). `behind`: started that many builds
        before the one in the shared folder, from files that are no longer the ones there."""
        names = ["ai_room.py"] + (["ai_room_codex.py"] if side == "codex" else [])
        data = {"pid": pid or os.getpid(), "started": time.time() - 3600,
                "files": {n: "0" * 64 if behind else sha(self.room / n) for n in names},
                "core": {"version": self.shared["version"], "build": self.shared["build"] - behind,
                         "file": str(self.room / "ai_room.py")}}
        data.update(note)
        (self.state / f"receiver-{side}.json").write_text(json.dumps({k: v for k, v in data.items() if v is not None}), "utf-8")
        if running:
            self.hold(f"receiver-{side}.lock")

    def helper(self, side, pid=None, behind=0, record=True):
        """A stand-in for the helper running on that side: config.json names the side, its lock is
        held and its heartbeat is recent (manager/ai_room_manager.py: what its note holds). From
        build 82 its note says what it runs, as a collector's does: `behind`, started that many builds
        before the one in the shared folder, from files that are no longer the ones there. `record`
        False: the note of a helper from before it wrote that down."""
        self.config(manage_roles=side)
        self.hold("manager.lock")
        data = {"bot": "140000000000000001", "started": time.time() - 3600, "online": time.time() - 3500,
                "beat": time.time(), "registered": time.time() - 3400, "commands": 8, "side": side,
                "pid": pid or os.getpid(), "when": time.time()}
        if record:
            names = [n for n in ("ai_room_manager.py", "ai_room.py") if (self.room / n).is_file()]
            data["files"] = {n: "0" * 64 if behind else sha(self.room / n) for n in names}
            data["core"] = {"version": self.shared["version"], "build": self.shared["build"] - behind,
                            "file": str(self.room / "ai_room.py")}
        (self.state / "manager.json").write_text(json.dumps(data), "utf-8")

    def status(self, side):
        out = self.setup(side, "status", "--side", side, "--session", SESSION[side])
        self.assertEqual((out["step"], out["state"], out["facts"]["finished"]), (None, "done", True), out)
        return out

    def rows(self, side):
        out = self.setup(side, "room-status", "--side", side)
        self.assertEqual(out["action"], None, "the look offers nothing to run")
        rows = out["facts"]["rows"]
        self.assertEqual(len({label for label, _ in rows}), len(rows), "each label once")
        return dict(rows)

    def nothing_new(self, side, why):
        out = self.status(side)
        self.assertEqual((out["say"], out["action"]), (DONE, None), why)
        self.assertNotIn("manager_default", out["facts"], why)
        rows = self.rows(side)
        self.assertFalse([label for label in rows if label.endswith("的收件程式") or label == "常駐小程式：版本"], why)
        return rows

    def line(self, was, new=None):
        """「還在跑更新前的版本（建置 X），要再啟動一次才會用新的（建置 Y）」 for those builds."""
        new = self.shared["build"] if new is None else new
        return f"還在跑更新前的版本（建置 {was}），要再啟動一次才會用新的（建置 {new}）"

    def files(self):
        """Every file under the shared folder (a lock held cannot be read: its name only)."""
        return {str(p.relative_to(self.room)): None if p.suffix == ".lock" else p.read_bytes()
                for p in self.room.rglob("*") if p.is_file()}

    # -------------------------------------------------------------- tests

    def test_nothing_new_while_what_runs_is_what_is_installed(self):
        self.helper("claude")
        self.collector("claude")  # the helper that collects: one process, one note
        self.collector("codex", pid=self.other_process())
        for side in ("claude", "codex"):
            rows = self.nothing_new(side, side)
            self.assertTrue(rows["Claude 收件"].startswith("在收（常駐收件程式在跑）"))
            self.assertTrue(rows["Codex 收件"].startswith("在收（常駐收件程式在跑）"))
            self.assertEqual(rows["常駐小程式：實際在跑"], "Claude 那一邊")

    def test_an_old_collector_is_said_with_step_8s_own_button(self):
        self.collector("claude", behind=2)
        self.collector("codex", pid=self.other_process())
        before = self.files()
        out = self.status("claude")
        said = "Claude 的收件程式" + self.line(self.shared["build"] - 2)
        self.assertEqual(out["say"], DONE + said + "。按「再啟動一次」。")
        self.assertEqual(out["action"], START["claude"])
        self.assertEqual(out["action"], self.button["claude"], "the very button step 8 offers (start_button)")
        self.assertIs(out["facts"]["manager_default"], False, "no helper here: started again as the plain collector")
        rows = self.rows("claude")
        self.assertTrue(rows["Claude 收件"].startswith("在收（常駐收件程式在跑）"), "it does collect")
        self.assertEqual(rows["Claude 的收件程式"],
                         self.line(self.shared["build"] - 2) + "。到 Claude 的設定面板（/dcroom-setup）按「再啟動一次」")
        self.assertNotIn("Codex 的收件程式", rows)
        self.assertNotIn("常駐小程式：版本", rows)
        # Nothing is restarted by looking: no file changed, no request to end, the lock still held.
        self.assertEqual(self.files(), before)
        self.assertFalse((self.state / "removed-claude.json").exists())
        self.assertTrue(json.loads(self.code("claude", "print(json.dumps(ps.lock_held('receiver-claude.lock')))")))

    def test_the_helper_that_collects_is_said_too_and_is_started_again_as_the_helper(self):
        self.helper("claude", behind=1)
        self.collector("claude", behind=1)
        self.code("claude", "ps.save_progress('claude', {**ps.load_progress('claude'), 'manager': True})")
        out = self.status("claude")
        self.assertEqual(out["say"], DONE + "Claude 的收件程式、常駐小程式" + self.line(self.shared["build"] - 1)
                         + "。按「再啟動一次」。")
        self.assertEqual(out["action"], START["claude"])
        self.assertIs(out["facts"]["manager_default"], True, "the panel adds --with-manager by it, as at step 8")
        rows = self.rows("claude")
        self.assertEqual(rows["常駐小程式：版本"], self.line(self.shared["build"] - 1) + "（它就是 Claude 的收件程式，一起再啟動）")
        self.assertIn("Claude 的收件程式", rows)
        # Never started through setup's step 8 (an older install): config.json says where it runs.
        self.code("claude", "p = ps.load_progress('claude'); p.pop('manager'); ps.save_progress('claude', p)")
        self.assertIs(self.status("claude")["facts"]["manager_default"], True)
        # Standing by while a plain collector collects: each is judged on its own note, the helper's
        # row no longer says it is the collector.
        self.collector("claude", behind=1, pid=self.other_process())
        self.assertEqual(self.status("claude")["say"], DONE + "Claude 的收件程式、常駐小程式" + self.line(self.shared["build"] - 1)
                         + "。按「再啟動一次」。")
        self.assertEqual(self.rows("claude")["常駐小程式：版本"], self.line(self.shared["build"] - 1))
        self.helper("claude")
        self.assertEqual(self.status("claude")["say"], DONE + "Claude 的收件程式" + self.line(self.shared["build"] - 1)
                         + "。按「再啟動一次」。")

    def test_the_other_sides_is_said_and_started_again_from_there(self):
        self.helper("claude", record=False)  # a helper from before its note said what it runs: it collects,
        self.collector("claude", behind=3)    # so the collector's note is its own
        self.collector("codex", pid=self.other_process())
        both = "Claude 的收件程式、常駐小程式" + self.line(self.shared["build"] - 3)
        out = self.status("codex")
        self.assertEqual(out["say"], DONE + both + "。" + AT_CLAUDE + "。")
        self.assertEqual(out["action"], None, "no button of this side starts the other side's")
        self.assertNotIn("manager_default", out["facts"])
        self.assertEqual(self.rows("codex")["Claude 的收件程式"],
                         self.line(self.shared["build"] - 3) + "。到 Claude 的設定面板（/dcroom-setup）按「再啟動一次」")
        # Both sides' old, each from another build: a line for each, the button for this side's own.
        self.collector("codex", behind=1, pid=self.other_process())
        out = self.status("codex")
        self.assertEqual(out["say"], DONE + both + "；Codex 的收件程式" + self.line(self.shared["build"] - 1)
                         + "。按「再啟動一次」換這一邊的；" + AT_CLAUDE + "。")
        self.assertEqual(out["action"], START["codex"])
        rows = self.rows("claude")
        self.assertEqual(rows["Codex 的收件程式"], self.line(self.shared["build"] - 1) + "。到 Codex 的設定面板（或打 $dcroom-setup）按「再啟動一次」")
        self.assertEqual(list(rows).index("Codex 的收件程式"), list(rows).index("Codex 收件") + 1, "under its own row")

    def test_a_helper_running_apart_is_judged_on_its_own_note(self):
        # The Codex side's helper is a process of its own: its own note (manager.json) says what it runs.
        self.helper("codex", pid=self.other_process())
        self.collector("codex")
        self.collector("claude", pid=self.other_process())
        rows = self.nothing_new("codex", "it runs what is installed")
        self.assertEqual(rows["常駐小程式：實際在跑"], "Codex 那一邊")
        self.helper("codex", pid=self.other_process(), behind=2)
        out = self.status("codex")
        self.assertEqual(out["say"], DONE + "常駐小程式" + self.line(self.shared["build"] - 2) + "。按「再啟動一次」。")
        rows = self.rows("codex")
        self.assertEqual(rows["常駐小程式：版本"], self.line(self.shared["build"] - 2), "not said to be the collector")
        self.assertNotIn("Codex 的收件程式", rows)
        self.assertEqual(self.status("claude")["say"], DONE + "常駐小程式" + self.line(self.shared["build"] - 2) + "。"
                         + "Codex 那一邊的，到 Codex 的設定面板（或打 $dcroom-setup）按「再啟動一次」。")
        # Its own file replaced by an update, the core the same build: old, without numbers.
        self.helper("codex", pid=self.other_process())
        note = json.loads((self.state / "manager.json").read_text("utf-8"))
        note["files"]["ai_room_manager.py"] = "0" * 64
        (self.state / "manager.json").write_text(json.dumps(note), "utf-8")
        self.assertEqual(self.rows("codex")["常駐小程式：版本"], "還在跑更新前的版本，要再啟動一次才會用新的")
        # An old collector and a current helper: only the collector.
        self.helper("codex", pid=self.other_process())
        self.collector("codex", behind=1)
        out = self.status("codex")
        self.assertEqual(out["say"], DONE + "Codex 的收件程式" + self.line(self.shared["build"] - 1) + "。按「再啟動一次」。")
        self.assertEqual(out["action"], START["codex"])
        self.assertNotIn("常駐小程式：版本", self.rows("codex"))

    def test_slash_commands_not_all_in_place_are_said(self):
        # The helper's note says how putting its slash commands in stands (keep_registering): only
        # when they are not all in place is there a row about it.
        self.helper("claude")
        self.collector("claude")

        def note(**fields):
            data = json.loads((self.state / "manager.json").read_text("utf-8"))
            data.update(fields)
            (self.state / "manager.json").write_text(json.dumps(data), "utf-8")
            return self.rows("claude")
        rows = note(commands_ok=True, commands_left={}, commands_saved=True)
        self.assertFalse([k for k in rows if k in ("常駐小程式：斜線指令登記", "常駐小程式：沒放上去的斜線指令")], rows)
        rows = note(commands_ok=False, commands_error="RateLimited", commands_tries=3,
                    commands_next=time.time() + 120, commands_left=None, commands_saved=None)
        self.assertRegex(rows["常駐小程式：斜線指令登記"], r"^還沒全部放上去，還在試（上次：Discord 說太快了；試了 3 次，約 1\d\d 秒後再試）$")
        rows = note(commands_ok="partial", commands_error=None, commands_next=None, commands_saved=True,
                    commands_left={"停": "taken", "叫": "taken"})
        self.assertNotIn("常駐小程式：斜線指令登記", rows)
        self.assertEqual(rows["常駐小程式：沒放上去的斜線指令"], "/停、/叫（機器人已經有同名、不是這裡做的指令，沒動它）")
        rows = note(commands_ok=False, commands_error="NotSaved", commands_saved=False, commands_left={})
        self.assertTrue(rows["常駐小程式：斜線指令登記"].startswith("Discord 上登記好了，可是這台沒記下它們的編號"))
        self.assertNotIn("常駐小程式：沒放上去的斜線指令", rows)

    def test_a_helper_whose_note_does_not_say_what_it_runs_is_of_a_version_not_known(self):
        # A helper from before its note said what it runs, apart from the collector: neither up to
        # date nor old, but not known.
        unknown = "看不出在跑哪個版本（它開始跑時沒有記下來），再啟動一次就看得出來"
        self.helper("codex", pid=self.other_process(), record=False)
        self.collector("codex")
        self.collector("claude", pid=self.other_process())
        out = self.status("codex")
        self.assertEqual(out["say"], DONE + "常駐小程式" + unknown + "。按「再啟動一次」。")
        rows = self.rows("codex")
        self.assertEqual(rows["常駐小程式：版本"], unknown)
        self.assertFalse([label for label in rows if label.endswith("的收件程式")])
        # On the Claude side, standing by while another process collects: the same.
        self.helper("claude", pid=self.other_process(), record=False)
        self.collector("claude")
        self.assertEqual(self.rows("claude")["常駐小程式：版本"], unknown)

    def test_what_cannot_be_told_is_not_said(self):
        other = self.other_process()
        self.collector("codex", pid=other)
        self.collector("claude", files=None, core=None)
        self.nothing_new("claude", "a note that says neither its files nor its core")
        (self.state / "receiver-claude.json").write_text("{ not JSON", "utf-8")
        self.nothing_new("claude", "a note that cannot be read")
        (self.state / "receiver-claude.json").write_text("[1, 2]", "utf-8")
        self.nothing_new("claude", "a note of another shape")
        (self.state / "receiver-claude.json").unlink()
        self.nothing_new("claude", "no note")
        self.collector("claude", behind=2, pid=GONE)
        self.nothing_new("claude", "the note of a process gone: whoever holds the lock now did not write it")
        self.held.pop("receiver-claude.lock").close()
        self.collector("claude", behind=2, running=False)
        rows = self.nothing_new("claude", "not running: nothing runs the old programs")
        self.assertTrue(rows["Claude 收件"].startswith("沒在收"))

    def test_a_kept_token_this_windows_user_cannot_open_is_step_4_again_and_its_check_says_why(self):
        """A10: the token file's bytes are as recorded, but this Windows user cannot open them (the
        password reset by an administrator, the folder brought from another computer). The status
        went on with 「設定好了」 while the collector, with no token, collected nothing."""
        self.status("claude")  # finished, as set up
        self.assertEqual(json.loads(self.code("claude", SPOIL, "claude", BOT["claude"])), [True, ""],
                         "the record is for these bytes, and they do not open")
        out = self.setup("claude", "status", "--side", "claude", "--session", SESSION["claude"])
        self.assertEqual((out["facts"]["finished"], out["facts"]["step"]), (False, 4), out)
        self.assertEqual(out["facts"]["checks"][0], ["check", "--step", "4", "--side", "claude"])
        r = subprocess.run([PY, "-I", "-B", str(self.built / "claude" / "lib" / "plugin_setup.py"), "check", "--step", "4",
                            "--side", "claude"], capture_output=True, text=True, encoding="utf-8", env=self.env, timeout=120)
        self.assertEqual((r.returncode, r.stderr), (1, ""), r.stdout + r.stderr)  # a step that is stuck ends with 1
        check = json.loads(r.stdout.splitlines()[-1])
        self.assertEqual((check["step"], check["state"]), (4, "stuck"), check)
        self.assertIn("存好的金鑰讀不出來", check["say"])
        self.assertIn("不是這個 Windows 使用者存的", check["say"])
        self.assertTrue(check["action"], "the token window is offered again")
        self.assertEqual(self.rows("claude")["Claude 設定"], "做到第 4 步", "dcroom-status says it too")
        self.status("codex")  # the other side's token is its own: still finished

    def test_the_numbers_are_those_known(self):
        self.collector("codex", pid=self.other_process())
        build, version = self.shared["build"], self.shared["version"]
        for why, note, said in [
            ("another version: the versions too", {"core": {"version": "2.0.1"}},
             f"還在跑更新前的版本（2.0.1），要再啟動一次才會用新的（{version} 建置 {build}）"),
            ("another version with its build", {"core": {"version": "1.9.9", "build": 4}},
             f"還在跑更新前的版本（1.9.9 建置 4），要再啟動一次才會用新的（{version} 建置 {build}）"),
            ("its files only (a program before the core was written down)", {"core": None},
             f"還在跑更新前的版本，要再啟動一次才會用新的（建置 {build}）"),
            ("the same build, other files", {"core": dict(self.shared)}, "還在跑更新前的版本，要再啟動一次才會用新的"),
            ("its core only", {"files": None, "core": {"version": version, "build": build - 1}}, self.line(build - 1)),
        ]:
            with self.subTest(why):
                self.collector("claude", behind=1, **note)
                out = self.status("claude")
                self.assertEqual(out["say"], DONE + "Claude 的收件程式" + said + "。按「再啟動一次」。")
                self.assertEqual(out["action"], START["claude"])


if __name__ == "__main__":
    unittest.main()
