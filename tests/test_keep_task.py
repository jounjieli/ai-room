"""KEEP (build 82): the always-on programs come back after the App that started them ends.

One task in Windows' Task Scheduler per Windows account runs `plugin_life.py keep` every five minutes;
setup's own starts ask that task to start the program, so it runs under the task and not under the
App. Here the scheduler is a stand-in (fake_win32.Schtasks, its state in a JSON file) and nothing is
started: what the pass and setup would start is written down instead. The real scheduler is never
reached: scheduler() gives it only for this Windows account's own ~/.ai-room, and AI_ROOM_HOME points
into a temporary folder.

The start order: the task first, then Windows' shell opening the startup shortcut, and only then a
start under the App (which ends with the App). The shell is a stand-in as well (SHELL): explorer.exe
is never run, its ask is written down; the startup shortcut is a real one in this test's own APPDATA.
What was tried and what was confirmed are said apart (start_tried, started_by): a step says "yes" only
when the program was seen holding its own lock by the very process that step started, and which process
that is, is read from the lock after a start, never taken from the start alone.

    python -m unittest tests.test_keep_task -v
"""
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
TESTS = Path(__file__).resolve().parent
sys.path.insert(0, str(REPO / "tools"))
import build_plugins  # noqa: E402

PY = sys.executable
GUILD, CHANNEL = "100000000000000001", "100000000000000002"

# Every script starts so: the stand-in scheduler (a run does KEEP's pass here, unless the test made the
# pass "late"), and every start written down (pass: KEEP's pass; setup: setup's own start_detached).
PRE = """
import sys, json, time, os
lib, tests, sched_file, starts_file = sys.argv[1:5]
args = sys.argv[5:]
sys.path.insert(0, lib); sys.path.insert(0, tests)
import plugin_setup as ps, plugin_life as pl, fake_win32
from pathlib import Path
def _rec(kind, argv):
    p = Path(starts_file)
    data = json.loads(p.read_text('utf-8')) if p.exists() else []
    data.append([kind, [str(a) for a in argv]])
    p.write_text(json.dumps(data), 'utf-8')
class Child:
    pid = 4000000000
pl.keep_start = lambda argv: (_rec('pass', argv), Child())[1]
ps.spawn = lambda argv, **kw: (_rec('setup', argv), Child())[1]
pl.start_apart = lambda argv, cwd=None: (_rec('apart', argv), Child())[1]
S = fake_win32.Schtasks(sched_file, on_run=lambda: None if S.load().get('late') else pl.keep_pass())
pl.SCHTASKS = S
pl.ASK_WAIT, pl.ASK_LIFE = 1.0, 3.0
ps.CONFIRM_WAIT = 0.3  # what a stand-in "starts" never holds a lock: not waited for long
ps.WINDOWS = True
real_write_shortcut = ps.write_shortcut
ps.write_shortcut = lambda side, argv: False
ps.room_ready = lambda side, step: ({'side': side, 'guild': '%s', 'channel': '%s', 'roster': None, 'bot_id': '1',
                                     '_token': 't'}, None)
ps.check_step8 = lambda side, *a, **k: {'step': 8, 'state': 'done', 'say': 'step8', 'facts': {}, 'action': None}
told = []
pl.discord_call = lambda side, token, method, path, body=None: told.append([side, method, path, body])
pl.side_token = lambda side: 't'
""" % (GUILD, CHANNEL)


# The start order (task, then Windows' shell, then here): on top of PRE the shell is a stand-in too.
# explorer.exe is never run: its ask is written down as 'shell', and `mode` says what the shell then
# does ('up': the program holds its own lock and writes its note, in this very process; 'nothing';
# 'refused': the ask itself fails; 'late': nothing in time, and its program holds the lock right
# after setup has started its own). `who`: what Windows would say of a process (ps.process_facts).
# `here='up'`: what setup itself starts comes up at once (it holds the lock, as this very process: Me);
# starts_it('pass') is the same for what the pass of the task starts. Otherwise what is started is
# Child, a process that is not there and never holds a lock.
# The startup shortcut is the real one setup writes, in this test's own APPDATA.
SHELL = """
ps.write_shortcut = real_write_shortcut
ps.SHELL_WAIT = 1.5
held, during_ask = [], []
ASKED = 4000000001
def child_of(name, pid=77, began=-3600.0):
    return {'created': time.time(), 'parent': name, 'parent_pid': pid, 'parent_created': time.time() + began, 'why': ''}
def take(lock='receiver-claude.lock', note='receiver-claude.json'):
    import msvcrt
    f = open(pl.STATE / lock, 'a+')
    msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
    held.append(f)
    pl.write_json(pl.STATE / note, {'pid': os.getpid(), 'started': time.time()})
class Me:
    pid = os.getpid()
def starts_it(kind, files=('receiver-claude.lock', 'receiver-claude.json')):
    def start(argv, **kw):
        _rec(kind, argv)
        take(*files)
        return Me()
    return start
def shell(mode, who=lambda pid: child_of('explorer.exe'), during=None, files=('receiver-claude.lock', 'receiver-claude.json'),
          here=None):
    def spawn(argv, **kw):
        if Path(str(argv[0])).name.lower() != 'explorer.exe':
            _rec('setup', argv)
            if here == 'up':
                take(*files)
                return Me()
            if mode == 'late':  # the shortcut's program, not the one started here, takes the lock now
                take(*files)
            return Child()
        _rec('shell', argv)
        assert kw.get('creationflags') == pl.NO_WINDOW, kw
        if during:
            during_ask.append(during())
        if mode == 'refused':
            raise PermissionError(13, 'Access is denied')
        if mode == 'up':
            take(*files)
        class Asked:
            pid = ASKED
        return Asked()
    ps.spawn = spawn
    ps.process_facts = who
def tried(got):
    return [[s.get('what'), s['by'], s['result']] for s in (got.get('start_tried') or got.get('tried') or [])]
"""


def hold_lock(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    f = open(path, "a+")
    import msvcrt
    msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
    return f


@unittest.skipUnless(os.name == "nt", "KEEP is Windows' Task Scheduler")
class Keep(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.built = Path(tempfile.mkdtemp(prefix="airoom-keep-built-"))
        build_plugins.build(cls.built, sides=("claude", "codex"))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.built, ignore_errors=True)

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="airoom-keep-"))
        self.room, self.state = self.tmp / "room", self.tmp / "room" / "state"
        self.env = dict(os.environ, AI_ROOM_HOME=str(self.room), PYTHONIOENCODING="utf-8",
                        CLAUDE_CONFIG_DIR=str(self.tmp / "claude-home"), CLAUDE_HOME=str(self.tmp / "claude-home"),
                        CODEX_HOME=str(self.tmp / "codex-home"), APPDATA=str(self.tmp / "appdata"),
                        USERPROFILE=str(self.tmp / "home"), HOME=str(self.tmp / "home"),
                        LOCALAPPDATA=str(self.tmp / "localappdata"), TEMP=str(self.tmp / "temp"), TMP=str(self.tmp / "temp"))
        for name in ("CODEX_THREAD_ID", "AI_ROOM_HOOK"):
            self.env.pop(name, None)
        (self.tmp / "temp").mkdir()
        self.sched, self.starts = self.tmp / "sched.json", self.tmp / "starts.json"
        self.held = {}
        self.addCleanup(self.let_go)

    def let_go(self):
        for f in self.held.values():
            f.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    # -------------------------------------------------------------- helpers

    def install(self, *sides, helper=None):
        """Sides installed by their plugins, the App lists showing the plugin, config.json written."""
        self.room.mkdir(parents=True, exist_ok=True)
        self.config(manage_roles=helper)
        for side in sides:
            r = subprocess.run([PY, "-I", "-B", str(self.built / side / "lib" / "plugin_life.py"), "ensure", "--side",
                                side, "--create", "--with-manager"], capture_output=True, text=True,
                               encoding="utf-8", env=self.env, timeout=120)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.app(side, True)

    def app(self, side, there):
        if side == "claude":
            home = self.tmp / "claude-home" / "plugins"
            home.mkdir(parents=True, exist_ok=True)
            (home / "installed_plugins.json").write_text(json.dumps(
                {"version": 2, "plugins": {"discord-ai-room@ai-room": [{"version": "2.0.2"}]} if there else {}}), "utf-8")
        else:
            cache = self.tmp / "codex-home" / "plugins" / "cache" / "ai-room" / "discord-ai-room"
            shutil.rmtree(cache, ignore_errors=True)
            (self.tmp / "codex-home" / "plugins" / "cache").mkdir(parents=True, exist_ok=True)
            if there:
                (cache / "2.0.2" / ".codex-plugin").mkdir(parents=True)
                (cache / "2.0.2" / ".codex-plugin" / "plugin.json").write_text("{}", "utf-8")

    def config(self, manage_roles=None, **more):
        cfg = {"guild": GUILD, "main": CHANNEL, "humans": ["300000000000000001"], "machine": "PC1", **more}
        if manage_roles:
            cfg["manage_roles"] = manage_roles
        (self.room / "config.json").write_text(json.dumps(cfg), "utf-8")

    def code(self, text, side="claude", *args):
        r = subprocess.run([PY, "-I", "-B", "-c", PRE + text, str(self.built / side / "lib"), str(TESTS),
                            str(self.sched), str(self.starts), *map(str, args)],
                           capture_output=True, text=True, encoding="utf-8", env=self.env, timeout=180)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        lines = r.stdout.strip().splitlines()
        return json.loads(lines[-1]) if lines else None

    def keep_pass(self):
        return self.code("pl.keep_pass(); print(json.dumps(told))")

    def started(self, kind=None):
        data = json.loads(self.starts.read_text("utf-8")) if self.starts.exists() else []
        return [argv for k, argv in data if kind is None or k == kind]

    def kinds(self):
        """Who started what, in order: 'pass' (KEEP's pass), 'shell' (explorer.exe asked), 'setup' (here)."""
        return [k for k, _ in (json.loads(self.starts.read_text("utf-8")) if self.starts.exists() else [])]

    def startup(self):
        return self.tmp / "appdata" / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"

    def direct(self):
        path = self.state / "keep-direct.json"
        return json.loads(path.read_text("utf-8")) if path.exists() else {}

    def clear_starts(self):
        if self.starts.exists():
            self.starts.unlink()

    def sched_data(self):
        return json.loads(self.sched.read_text("utf-8")) if self.sched.exists() else {"tasks": {}, "fail": [], "calls": []}

    def set_sched(self, **change):
        data = self.sched_data()
        data.update(change)
        self.sched.write_text(json.dumps(data), "utf-8")

    def verbs(self, verb):
        return [c for c in self.sched_data()["calls"] if c[0] == verb]

    def ledger(self):
        return json.loads((self.state / "keep-task.json").read_text("utf-8"))

    def beat(self):
        return json.loads((self.state / "keep.json").read_text("utf-8"))

    def hold(self, name):
        if name not in self.held:
            self.held[name] = hold_lock(self.state / name)

    def free(self, name):
        f = self.held.pop(name, None)
        if f:
            f.close()

    def start(self, side, manager=False):
        return self.code(f"print(json.dumps(ps.do_start({side!r}, {manager!r})))", side)

    def row(self, side="claude"):
        rows = dict(self.code(f"print(json.dumps(ps.room_status({side!r})['facts']['rows']))", side))
        return rows["自動重新啟動"]

    def program(self, side):
        return [str(self.room / "ai_room_codex.py"), "serve"] if side == "codex" else \
            [str(self.room / "ai_room.py"), "serve", "--side", side]

    def tail(self, argv):
        return argv[2:]  # past the Python and -B

    # -------------------------------------------------------------- tests

    def test_the_real_scheduler_is_never_reached_from_a_test(self):
        self.install("claude")
        got = self.code("pl.SCHTASKS = None; print(json.dumps([pl.scheduler() is None, pl._real_home(),"
                        " pl.ensure_keep_task('claude', sys.executable)]))")
        self.assertEqual(got, [True, False, {"state": "none"}])
        self.assertFalse((self.state / "keep-task.json").exists(), "no scheduler: nothing written")

    def test_claude_only_its_start_goes_through_the_task(self):
        self.install("claude")
        out = self.start("claude")
        self.assertEqual(out["say"], "step8")
        led = self.ledger()
        self.assertEqual((led["seen"], list(led["sides"]), led["intent"]), ("ours", ["claude"], None))
        self.assertEqual(led["action"]["args"], ["-I", "-B", str(self.room / "plugin_life.py"), "keep"])
        self.assertEqual(len(self.verbs("create")), 1)
        self.assertEqual([self.tail(a) for a in self.started("pass")], [self.program("claude")])
        self.assertEqual(self.started("setup"), [], "setup did not start it itself")
        self.assertFalse((self.state / "keep-direct.json").exists())
        receipts = json.loads((self.state / "keep-ask.json").read_text("utf-8"))
        self.assertEqual(receipts["asks"], {})
        self.assertEqual([r["state"] for r in receipts["receipts"].values()], ["done"])
        self.assertTrue(self.row().startswith("開著；上次檢查 0 分鐘前"), self.row())
        self.start("claude")  # again: the same task, not created again
        self.assertEqual(len(self.verbs("create")), 1)

    def test_codex_only_then_both_share_one_task(self):
        self.install("codex")
        self.start("codex")
        self.assertEqual([self.tail(a) for a in self.started("pass")], [self.program("codex")])
        self.install("claude")
        self.clear_starts()
        self.start("claude")
        self.assertEqual(sorted(self.ledger()["sides"]), ["claude", "codex"])
        self.assertEqual(len(self.verbs("create")), 1, "one task for both sides")
        self.assertIn(self.program("claude"), [self.tail(a) for a in self.started("pass")])

    def test_a_set_up_side_not_covered_is_said_and_do_keep_enrols_it(self):
        self.install("claude", "codex")
        self.start("claude")
        self.code("p = ps.load_progress('codex'); p['started_at'] = 1; ps.save_progress('codex', p)", "codex")
        self.assertIn("Codex 那一邊還沒加入", self.row())
        out = self.code("print(json.dumps(ps.do_keep('codex')))", "codex")
        self.assertEqual(out["state"], "done", out)
        self.assertEqual(sorted(self.ledger()["sides"]), ["claude", "codex"])
        self.assertNotIn("還沒加入", self.row())

    def test_the_helper_on_claude_on_codex_and_off(self):
        self.install("claude", "codex", helper="claude")
        self.code("pl.ensure_keep_task('claude', sys.executable); pl.ensure_keep_task('codex', sys.executable)")
        self.keep_pass()
        got = sorted(self.tail(a) for a in self.started("pass"))
        self.assertEqual(got, sorted([[str(self.room / "ai_room_manager.py")], self.program("codex")]),
                         "on Claude the helper is the Claude side's program")
        # On Codex: its collector goes first; the helper after manager.lock was free two passes in a row.
        self.config(manage_roles="codex")
        self.clear_starts()
        self.hold("receiver-codex.lock")  # the Codex collector runs, the helper does not
        self.code("pl.KEEP_GRACE = 0.0; pl.keep_pass()")
        helper = [str(self.room / "ai_room_manager.py"), "--side", "codex"]
        self.assertNotIn(helper, [self.tail(a) for a in self.started("pass")], "the collector's own start goes first")
        self.assertEqual(self.beat()["seen"]["helper"]["state"], "collector_first")
        self.code("pl.KEEP_GRACE = 0.0; pl.keep_pass()")
        self.assertEqual([self.tail(a) for a in self.started("pass")].count(helper), 1)
        self.hold("manager.lock")  # it runs now: no second start
        self.code("pl.KEEP_GRACE = 0.0; pl.keep_pass()")
        self.assertEqual([self.tail(a) for a in self.started("pass")].count(helper), 1)
        self.free("manager.lock")
        # The collector not running and failing to start: the helper is still started after the wait.
        self.free("receiver-codex.lock")
        self.clear_starts()
        for _ in range(3):
            self.code("pl.KEEP_GRACE = 0.0; pl.keep_pass()")
        self.assertIn(helper, [self.tail(a) for a in self.started("pass")])
        # Off: no helper anywhere.
        self.config()
        self.clear_starts()
        self.code("pl.KEEP_GRACE = 0.0; pl.keep_pass()")
        self.assertFalse([a for a in self.started("pass") if "ai_room_manager.py" in " ".join(a)])

    def test_grace_backoff_and_one_notice_only_when_asked_for(self):
        self.install("claude")
        self.code("pl.ensure_keep_task('claude', sys.executable)")
        self.keep_pass()
        self.assertEqual(len(self.started("pass")), 1)
        self.keep_pass()  # within the grace: not again
        self.assertEqual(len(self.started("pass")), 1)
        self.assertEqual(self.beat()["seen"]["claude"]["state"], "grace")
        quick = "pl.KEEP_GRACE = 0.0; pl.keep_pass(); print(json.dumps(told))"
        told = [self.code(quick) for _ in range(3)]  # each start failed: its lock never held
        st = self.beat()["programs"]["claude"]
        self.assertEqual(st["fails"], 3)
        self.assertGreater(st["backoff_until"], time.time() + 3000)
        self.assertEqual(st["why"], "啟動 3 次都沒起來")
        self.assertEqual(told, [[], [], []], "no notice unless config.json keep_alert is true")
        self.assertIn("Claude 的收件程式連續幾次都沒起來", self.row())
        n = len(self.started("pass"))
        self.code(quick)
        self.assertEqual(len(self.started("pass")), n, "backing off: not started")
        # Turned on: one notice when a program enters back-off, never twice in a day.
        self.config(keep_alert=True)
        self.code("b = json.loads(pl.KEEP_BEAT.read_text('utf-8')); b['programs']['claude'].update(backoff_until=0);"
                  "pl.write_json(pl.KEEP_BEAT, b)")
        self.code(quick)  # started again after the back-off
        sent = self.code(quick)  # failed again: back off longer, and tell
        self.assertEqual(len(sent), 1, sent)
        side, method, path, body = sent[0]
        self.assertEqual((side, method, path), ("claude", "POST", f"/channels/{CHANNEL}/messages"))
        self.assertTrue(body["content"].startswith("[PC1-系統]→[JJ]：PC1 的 Claude 的收件程式自動重新啟動 4 次都沒起來，先停 2 小時再試。"),
                        body["content"])
        self.assertNotIn("!串", body["content"])
        self.assertEqual(body["allowed_mentions"], {"parse": [], "users": ["300000000000000001"]})
        self.assertEqual(self.beat()["programs"]["claude"]["tell"], "sent")
        self.code("b = json.loads(pl.KEEP_BEAT.read_text('utf-8')); b['programs']['claude'].update(backoff_until=0);"
                  "pl.write_json(pl.KEEP_BEAT, b)")
        self.code(quick)
        self.assertEqual(self.code(quick), [], "at most once a day per program")
        # An ask ends the back-off and starts it at once.
        n = len(self.started("pass"))
        got = self.code("print(json.dumps(pl.keep_ask(S, 'claude', 'program', 'start')))")
        self.assertEqual(got["state"], "done", got)
        self.assertEqual(len(self.started("pass")), n + 1)
        self.assertEqual(self.beat()["programs"]["claude"]["fails"], 0)

    def test_creation_refused_setup_goes_on_and_status_says_so(self):
        self.install("claude")
        self.set_sched(fail=["create"])
        out = self.start("claude")
        self.assertEqual(out["say"], "step8", "setup went on")
        self.assertEqual(self.ledger()["refused"]["why"], "create")
        self.assertEqual(len(self.started("setup")), 1, "started by setup itself, as before")
        self.assertIn("claude", json.loads((self.state / "keep-direct.json").read_text("utf-8")))
        self.assertTrue(self.row().startswith("這台不能建排程（建排程時被拒絕"), self.row())

    def test_a_task_the_owner_switched_off_or_changed_is_his(self):
        self.install("claude")
        self.start("claude")
        name = self.ledger()["name"]
        data = self.sched_data()
        off = data["tasks"][name].replace("<ExecutionTimeLimit>PT5M</ExecutionTimeLimit><Enabled>true</Enabled>",
                                          "<ExecutionTimeLimit>PT5M</ExecutionTimeLimit><Enabled>false</Enabled>")
        self.assertNotEqual(off, data["tasks"][name])
        data["tasks"][name] = off
        self.sched.write_text(json.dumps(data), "utf-8")
        self.clear_starts()
        self.start("claude")  # a later do start: neither created again nor switched on
        self.code("print(json.dumps(pl.ensure_keep_task('claude', 'C:/other/pythonw.exe')))")
        self.assertEqual(self.sched_data()["tasks"][name], off)
        self.assertEqual(len(self.verbs("create")), 1)
        self.assertEqual(self.ledger()["seen"], "disabled")
        self.assertEqual(self.started("pass"), [], "no run of a switched-off task")
        self.assertEqual(len(self.started("setup")), 1, "setup started it itself")
        self.assertTrue(self.row().startswith("你把排程關掉了"), self.row())
        data = self.sched_data()
        data["tasks"][name] = off.replace("<Enabled>false</Enabled></Settings>", "<Enabled>true</Enabled></Settings>") \
            .replace(" keep</Arguments>", " keep --mine</Arguments>")
        self.sched.write_text(json.dumps(data), "utf-8")
        self.code("print(json.dumps(pl.ensure_keep_task('claude', sys.executable)))")
        self.assertEqual(self.ledger()["seen"], "changed")
        self.assertEqual(len(self.verbs("create")), 1)
        self.assertTrue(self.row().startswith("排程被改過"), self.row())
        rep = self.code("print(json.dumps(pl.uninstall('claude')))")
        self.assertEqual(rep["keep"]["state"], "kept_changed")
        self.assertIn(name, self.sched_data()["tasks"], "kept")
        self.assertEqual(self.verbs("delete"), [])

    def removal_order(self, first, last):
        self.install("claude", "codex")
        self.start("claude")
        self.start("codex")
        name = self.ledger()["name"]
        rep = self.code(f"print(json.dumps(pl.uninstall({first!r})))", first)
        self.assertEqual(rep["keep"]["state"], "kept_for_other")
        self.assertEqual(list(self.ledger()["sides"]), [last])
        self.assertIn(name, self.sched_data()["tasks"])
        self.clear_starts()
        self.code("pl.KEEP_GRACE = 0.0; pl.keep_pass()")  # only the side that stays
        self.assertEqual([self.tail(a) for a in self.started("pass")], [self.program(last)])
        rep = self.code(f"print(json.dumps(pl.uninstall({last!r})))", last)
        self.assertEqual(rep["keep"]["state"], "deleted")
        self.assertNotIn(name, self.sched_data()["tasks"])
        self.assertEqual(self.verbs("query")[-1], ["query", name], "said deleted only once a look found it gone")
        self.assertFalse((self.state / "keep-task.json").exists(), "THE LAST TIDY took KEEP's files")
        before = sorted(str(p) for p in self.room.rglob("*"))
        self.clear_starts()
        self.code("pl.keep_pass()", last)  # a pass that still runs: writes nothing, starts nothing
        self.assertEqual(sorted(str(p) for p in self.room.rglob("*")), before)
        self.assertEqual(self.started("pass"), [])

    def test_the_description_s_words_do_not_make_it_changed(self):
        """The description comes back through the console's code page, which on another language of
        Windows cannot say its words: only our mark in it counts, so the task stays ours (and a removal
        still takes it); without the mark it is no longer the one setup made."""
        self.install("claude")
        self.start("claude")
        name = self.ledger()["name"]
        data = self.sched_data()
        mark = "<Description>[ai-room-setup:keep]"
        head, _, rest = data["tasks"][name].partition(mark)
        self.assertTrue(rest, "the task has our mark in its description")
        garbled = head + mark + " ???? ??????" + rest[rest.index("</Description>"):]
        self.assertNotEqual(garbled, data["tasks"][name])
        data["tasks"][name] = garbled
        self.sched.write_text(json.dumps(data), "utf-8")
        look = "print(json.dumps(pl.keep_task(pl.SCHTASKS, pl.keep_ledger())[0]))"
        self.assertEqual(self.code(look), "ours")
        data["tasks"][name] = garbled.replace("[ai-room-setup:keep]", "")
        self.sched.write_text(json.dumps(data), "utf-8")
        self.assertEqual(self.code(look), "changed")

    # ---- found by the independent review of build 82 (each failed before its fix)

    def test_a_side_not_enrolled_is_not_started_past_an_install(self):
        """The first do start, while another install or update holds install.lock: the side is not
        enrolled (busy), and the start does not go round the checks an enrolled side passes."""
        self.install("codex")
        self.hold("install.lock")
        r = self.start("codex")
        self.assertEqual(self.started(), [], r["say"])
        self.assertEqual(r["state"], "waiting")
        self.assertIn("install.lock", r["say"])
        self.assertFalse((self.state / "keep-task.json").exists(), "busy: nothing written")
        self.held.pop("install.lock").close()
        self.start("codex")  # the install over: enrolled, and started by the task
        self.assertEqual(list(self.ledger()["sides"]), ["codex"])
        self.assertEqual([self.tail(v) for v in self.started("pass")], [self.program("codex")])
        self.assertEqual(self.started("setup"), [])

    def test_a_look_that_cannot_see_enrols_nobody(self):
        """do keep while the scheduler cannot tell: it says nothing was changed, and nothing was: the
        side is not in the ledger, so no later pass starts its programs."""
        self.install("claude", "codex")
        self.start("claude")
        self.clear_starts()
        self.hold("receiver-claude.lock")
        self.set_sched(fail=["query"])
        r = self.code("print(json.dumps(ps.do_keep('codex')))", "codex")
        self.set_sched(fail=[])
        self.assertEqual(r["state"], "waiting")
        self.assertIn("還沒加入", r["say"])
        self.assertEqual(list(self.ledger()["sides"]), ["claude"])
        self.assertEqual(self.ledger()["seen"], "unknown")
        self.keep_pass()
        self.assertEqual(self.started(), [])

    def test_settings_caught_half_written_start_nothing_on_a_pass(self):
        """The App's list is fine, the file its owner turns the plugin off in is caught half written
        (it said off a moment ago): an automatic pass waits for the next one, it does not read "on"."""
        self.install("claude", "codex")
        for side in ("codex", "claude"):
            got = self.code(f"print(json.dumps(ps.do_keep({side!r})['facts']['keep']))", side)
            self.assertEqual(got["state"], "ours")
        toml, sett = self.tmp / "codex-home" / "config.toml", self.tmp / "claude-home" / "settings.json"
        toml.write_text('[plugins."discord-ai-room@ai-room"]\nenabled = false\n', "utf-8")
        sett.write_text(json.dumps({"enabledPlugins": {"discord-ai-room@ai-room": False}}), "utf-8")
        self.keep_pass()
        self.assertEqual(self.started(), [], "switched off: not started")
        toml.write_text('[plugins."discord-ai-room@ai-room"]\nenabled = false\n[x', "utf-8")
        sett.write_text('{"enabledPlugins":{"discord-ai-room@ai-room":false},', "utf-8")
        self.keep_pass()
        self.assertEqual(self.started(), [], "not readable whole: looked at again next pass")
        toml.unlink()
        sett.unlink()
        self.keep_pass()  # no settings at all turn nothing off
        self.assertEqual(sorted(self.tail(v) for v in self.started("pass")),
                         sorted([self.program("claude"), self.program("codex")]))

    def test_the_second_run_looks_at_the_task_again(self):
        """No receipt after the first run, and the task's action changed meanwhile: the run half way
        is not made (the task is looked at again, as before the first)."""
        self.install("codex")
        self.code("pl.ensure_keep_task('codex', sys.executable)", "codex")
        self.code("""
def changed():
    data = S.load()
    name = pl.keep_name()
    data['tasks'][name] = data['tasks'][name].replace(' keep</Arguments>', ' keep --edited</Arguments>')
    S.save(data)
S.on_run = changed
print(json.dumps(pl.keep_ask(S, 'codex', 'program', 'start')))
""", "codex")
        self.assertIn("--edited", self.sched_data()["tasks"][self.ledger()["name"]])
        self.assertEqual(len(self.verbs("run")), 1, "changed after the first run: not run again")

    def test_a_handed_over_codex_side_enrols_by_do_keep_and_its_helper_comes_back(self):
        """A side from an older install (collector running, setup never at step 8), the helper on
        Codex: do keep enrols it and starts nothing; the helper is started by the second pass."""
        self.install("codex", helper="codex")
        self.hold("receiver-codex.lock")
        self.assertIn("Codex 那一邊還沒加入", self.row("codex"))
        r = self.code("print(json.dumps(ps.do_keep('codex')))", "codex")
        self.assertEqual(r["facts"]["keep"]["state"], "ours")
        self.assertNotIn("還沒加入", self.row("codex"))
        self.assertEqual(self.verbs("run"), [])
        self.assertEqual(self.started(), [])
        self.keep_pass()
        self.assertEqual(self.started(), [])
        self.keep_pass()
        self.assertEqual([self.tail(v) for v in self.started("pass")],
                         [[str(self.room / "ai_room_manager.py"), "--side", "codex"]])

    def test_remove_claude_then_codex(self):
        self.removal_order("claude", "codex")

    def test_remove_codex_then_claude(self):
        self.removal_order("codex", "claude")

    def test_a_query_that_fails_is_not_absent(self):
        self.install("claude")
        self.start("claude")
        name = self.ledger()["name"]
        self.set_sched(fail=["query"])
        self.code("print(json.dumps(pl.ensure_keep_task('claude', 'C:/other/pythonw.exe')))")
        self.assertEqual(len(self.verbs("create")), 1, "never created over what cannot be told")
        self.assertEqual(self.ledger()["seen"], "unknown")
        self.assertTrue(self.row().startswith("查不到排程現在的狀態"), self.row())
        rep = self.code("print(json.dumps(pl.uninstall('claude')))")
        self.assertEqual(rep["keep"]["state"], "unknown", "never said deleted")
        self.assertEqual(self.verbs("delete"), [])
        self.assertIn(name, self.sched_data()["tasks"])

    def test_a_delete_not_confirmed_is_not_said_done(self):
        self.install("claude")
        self.start("claude")
        self.set_sched(fail=["delete"])
        rep = self.code("print(json.dumps(pl.uninstall('claude')))")
        self.assertEqual(rep["keep"]["state"], "delete_unsure")

    def test_mid_change_the_pass_starts_nothing(self):
        self.install("claude")
        self.code("pl.ensure_keep_task('claude', sys.executable)")
        for why, before, after in [
            ("install", lambda: self.hold("install.lock"), lambda: self.free("install.lock")),
            ("move", lambda: self.hold("helper-move.lock"), lambda: self.free("helper-move.lock")),
            ("start", lambda: self.hold("start-claude.lock"), lambda: self.free("start-claude.lock")),
            ("plugin off", lambda: (self.tmp / "claude-home" / "settings.json").write_text(json.dumps(
                {"enabledPlugins": {"discord-ai-room@ai-room": False}}), "utf-8"),
             lambda: (self.tmp / "claude-home" / "settings.json").unlink()),
            ("plugin gone", lambda: self.app("claude", False), lambda: self.app("claude", True)),
            ("App list unreadable", lambda: (self.tmp / "claude-home" / "plugins" / "installed_plugins.json")
             .write_text("{not json", "utf-8"), lambda: self.app("claude", True)),
            ("cleaner on its way", lambda: (self.state / "plugin-cleanup-claude.json").write_text(json.dumps(
                {"by": 1, "when": "x"}), "utf-8"), lambda: (self.state / "plugin-cleanup-claude.json").unlink()),
        ]:
            with self.subTest(why):
                before()
                self.clear_starts()
                self.keep_pass()
                self.assertEqual(self.started("pass"), [], why)
                self.assertEqual(self.beat()["seen"]["claude"]["state"], "skipped")
                after()
        # An ask from setup: past its own start lock and an unreadable App list, never past the rest.
        self.hold("start-claude.lock")
        (self.tmp / "claude-home" / "plugins" / "installed_plugins.json").write_text("{not json", "utf-8")
        got = self.code("print(json.dumps(pl.keep_ask(S, 'claude', 'program', 'start')))")
        self.assertEqual(got["state"], "done", got)
        self.hold("install.lock")
        got = self.code("print(json.dumps(pl.keep_ask(S, 'claude', 'program', 'start')))")
        self.assertEqual((got["state"], got["why"]), ("refused", "正在安裝、搬移或啟動（install.lock）"))

    def test_another_interpreter_creates_it_again(self):
        self.install("claude")
        self.code("pl.ensure_keep_task('claude', 'C:/py/a/pythonw.exe')")
        self.code("pl.ensure_keep_task('claude', 'C:/py/a/pythonw.exe')")
        self.assertEqual(len(self.verbs("create")), 1)
        self.code("pl.ensure_keep_task('claude', 'C:/py/b/pythonw.exe')")
        self.assertEqual(len(self.verbs("create")), 2)
        self.assertEqual(self.ledger()["action"]["exe"], "C:/py/b/pythonw.exe")
        self.assertIn("<Command>C:/py/b/pythonw.exe</Command>", self.sched_data()["tasks"][self.ledger()["name"]])

    def test_a_run_that_fails_falls_back_and_a_late_pass_does_not_start_it_too(self):
        self.install("claude")
        self.code("pl.ensure_keep_task('claude', sys.executable)")
        self.set_sched(fail=["run"])
        self.start("claude")
        self.assertEqual(len(self.started("setup")), 1)
        self.assertIn("claude", json.loads((self.state / "keep-direct.json").read_text("utf-8")))
        self.keep_pass()  # the task's own next pass: setup started it a moment ago
        self.assertEqual(self.started("pass"), [])
        # The pass is late: setup's ask gets no answer, is withdrawn, and setup starts it itself.
        self.set_sched(fail=[], late=True)
        (self.state / "keep-direct.json").unlink()
        self.clear_starts()
        self.start("claude")
        self.assertEqual(len(self.started("setup")), 1)
        self.assertEqual(json.loads((self.state / "keep-ask.json").read_text("utf-8"))["asks"], {}, "withdrawn")
        self.keep_pass()
        self.assertEqual(self.started("pass"), [], "the late pass neither does the ask nor starts it again")
        direct = json.loads((self.state / "keep-direct.json").read_text("utf-8"))
        direct["claude"]["pid"] = os.getpid()  # what setup started still runs
        (self.state / "keep-direct.json").write_text(json.dumps(direct), "utf-8")
        self.assertIn("在 App 裡直接啟動", self.row())

    def test_an_ask_past_its_deadline_is_ignored(self):
        self.install("claude")
        self.code("pl.ensure_keep_task('claude', sys.executable)")
        self.hold("start-claude.lock")  # an automatic pass starts nothing now
        (self.state / "keep-ask.json").write_text(json.dumps({"asks": {"a1": {
            "side": "claude", "what": "program", "op": "start", "deadline": time.time() - 1}}, "receipts": {}}), "utf-8")
        self.keep_pass()
        self.assertEqual(self.started("pass"), [])
        data = json.loads((self.state / "keep-ask.json").read_text("utf-8"))
        self.assertEqual((data["asks"], data["receipts"]), ({}, {}))

    def test_a_legacy_shortcut_is_left_alone(self):
        self.install("claude")
        startup = self.tmp / "appdata" / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
        startup.mkdir(parents=True)
        (startup / "AI Room Manager.lnk").write_bytes(b"an old shortcut")
        self.start("claude")
        self.hold("receiver-claude.lock")  # what it started runs (or the legacy one does): never a second
        self.clear_starts()
        self.code("pl.KEEP_GRACE = 0.0; pl.keep_pass()")
        self.assertEqual(self.started(), [])
        self.assertEqual((startup / "AI Room Manager.lnk").read_bytes(), b"an old shortcut")
        self.assertEqual(sorted(p.name for p in startup.iterdir()), ["AI Room Manager.lnk"])

    # -------------------------------------------------------------- the review's four findings

    def test_a_ledger_naming_another_task_deletes_neither(self):
        self.install("claude")
        self.start("claude")
        name = self.ledger()["name"]
        led = self.ledger()
        led["name"] = "AI Room keep 000000000000"
        (self.state / "keep-task.json").write_text(json.dumps(led), "utf-8")
        rep = self.code("print(json.dumps(pl.uninstall('claude')))")
        self.assertEqual((rep["keep"]["state"], rep["keep"]["name"]), ("name_mismatch", name))
        self.assertEqual(self.verbs("delete"), [])
        self.assertIn(name, self.sched_data()["tasks"])

    def test_a_task_changed_since_it_was_seen_ours_is_not_run(self):
        self.install("claude")
        self.code("pl.ensure_keep_task('claude', sys.executable)")
        self.assertEqual(self.ledger()["seen"], "ours")
        name = self.ledger()["name"]
        for why, edit in [("changed", lambda x: x.replace(" keep</Arguments>", " keep --mine</Arguments>")),
                          ("switched off", lambda x: x.replace("<Enabled>true</Enabled></Settings>",
                                                               "<Enabled>false</Enabled></Settings>"))]:
            with self.subTest(why):
                data = self.sched_data()
                was = data["tasks"][name]
                data["tasks"][name] = edit(was)
                self.assertNotEqual(data["tasks"][name], was)
                self.sched.write_text(json.dumps(data), "utf-8")
                self.clear_starts()
                runs = len(self.verbs("run"))
                got = self.code("print(json.dumps(ps.start_via_task('claude', 'program', ['py', '-B', 'x'], 'start')))")
                self.assertEqual(len(self.verbs("run")), runs, "looked at right before: not run")
                self.assertEqual(got[1], "")
                self.assertEqual(self.started("pass"), [])
                self.assertEqual(len(self.started("setup")), 1, "started by setup itself, after the pass's checks")
                data = self.sched_data()
                data["tasks"][name] = was
                self.sched.write_text(json.dumps(data), "utf-8")

    def test_a_refusal_or_a_fallback_never_passes_the_pass_s_checks(self):
        self.install("claude")
        self.code("pl.ensure_keep_task('claude', sys.executable)")
        call = "print(json.dumps(ps.start_via_task('claude', 'program', ['py', '-B', 'x'], 'start')))"
        self.hold("install.lock")
        got = self.code(call)
        self.assertEqual(got, [None, "正在安裝、搬移或啟動（install.lock）"], "refused by the pass: said, not started")
        self.set_sched(late=True)  # no answer in time: setup's own start checks the same
        got = self.code(call)
        self.assertEqual(got, [None, "正在安裝、搬移或啟動（install.lock）"])
        self.free("install.lock")
        self.set_sched(fail=["run"], late=False)  # the run fails: the same checks
        self.hold("helper-move.lock")
        self.assertEqual(self.code(call)[1], "正在安裝、搬移或啟動（helper-move.lock）", "an unrelated move")
        self.free("helper-move.lock")
        (self.tmp / "claude-home" / "settings.json").write_text(json.dumps(
            {"enabledPlugins": {"discord-ai-room@ai-room": False}}), "utf-8")
        self.assertEqual(self.code(call)[1], "外掛關掉了")
        self.code("pl.write_json(pl.STATE / 'plugin-cleanup-claude.json', {'by': 1})")
        (self.tmp / "claude-home" / "settings.json").unlink()
        self.assertEqual(self.code(call)[1], "正在移除")
        self.assertEqual(self.started(), [], "nothing started by anyone")
        (self.state / "plugin-cleanup-claude.json").unlink()
        self.assertEqual(self.code(call)[1], "")
        self.assertEqual(len(self.started("setup")), 1)
        self.hold("install.lock")  # do start says why it started nothing
        self.set_sched(fail=[])
        out = self.start("claude")
        self.assertEqual(out["state"], "waiting", out)
        self.assertIn("install.lock", out["say"])

    def test_an_ask_covers_only_the_program_it_names(self):
        # Only the Codex helper is asked for (its move holds helper-move.lock) while the App list cannot be
        # read: the helper is started; the collector, not asked for, waits for the next pass.
        self.install("codex", helper="codex")
        self.code("pl.ensure_keep_task('codex', sys.executable)", "codex")
        shutil.rmtree(self.tmp / "codex-home" / "plugins")
        (self.tmp / "codex-home" / "plugins").write_text("not a folder", "utf-8")  # cannot be listed: unknown
        self.hold("helper-move.lock")
        got = self.code("print(json.dumps(pl.keep_ask(S, 'codex', 'helper', 'helper-move')))", "codex")
        self.assertEqual(got["state"], "done", got)
        self.assertEqual([self.tail(a) for a in self.started("pass")],
                         [[str(self.room / "ai_room_manager.py"), "--side", "codex"]])
        self.assertEqual(self.beat()["seen"]["codex"]["state"], "skipped")

    def test_r6_a_codex_only_computer_starts_its_helper(self):
        # config.json names Codex already, its collector runs, the helper does not (found by Codex-DC).
        self.install("codex", helper="codex")
        self.hold("receiver-codex.lock")
        out = self.code(
            "ps.HELPER_ONLINE = 3\n"
            "ps.helper_commands_back = lambda side: (True, '')\n"
            "def now():\n"
            "    up = any('ai_room_manager.py' in ' '.join(a) for k, a in json.load(open(starts_file)))\n"
            "    return {'chosen': 'codex', 'running': up, 'side': 'codex' if up else None, 'connected': up, 'beat_age': 1}\n"
            "ps.helper_now = now\n"
            "print(json.dumps(ps.do_start('codex', True)))", "codex")
        self.assertEqual(out["say"], "step8", out)
        helper = [str(self.room / "ai_room_manager.py"), "--side", "codex"]
        self.assertIn(helper, [self.tail(a) for a in self.started()])
        self.assertTrue(self.code("print(json.dumps(ps.load_progress('codex')['manager']))", "codex"))
        # Not coming up: said apart from the collector, not "done".
        self.clear_starts()
        out = self.code(
            "ps.HELPER_ONLINE = 1\n"
            "ps.helper_now = lambda: {'chosen': 'codex', 'running': False, 'side': None, 'connected': False, 'beat_age': None}\n"
            "print(json.dumps(ps.do_start('codex', True)))", "codex")
        self.assertEqual(out["state"], "stuck")
        self.assertTrue(out["say"].startswith("收件程式啟動了，常駐小程式沒開成："), out["say"])

    # -------------------------------------------------------------- the start order: task, shell, here

    def test_order_the_task_first_and_nothing_else_when_it_starts_it(self):
        self.install("claude")
        out = self.code(SHELL + "shell('up')\npl.keep_start = starts_it('pass')\nout = ps.do_start('claude', False)\n"
                                "out['me'] = os.getpid(); out['progress'] = ps.load_progress('claude')\nprint(json.dumps(out))")
        self.assertEqual(out["say"], "step8")
        f = out["facts"]
        self.assertEqual(f["started_by"], "task")
        self.assertEqual([[s["what"], s["by"], s["result"]] for s in f["start_tried"]], [["program", "task", "yes"]])
        self.assertEqual((f["start_tried"][0]["pid"], f["start_tried"][0]["up"]), (out["me"], "yes"),
                         "the process the pass's receipt names, seen holding the program's lock")
        self.assertEqual(out["progress"]["started_pid"], out["me"])
        self.assertEqual(self.kinds(), ["pass"], "neither the shell nor setup itself was asked")
        self.assertEqual(self.direct(), {})
        self.assertNotIn("started_say", f)
        self.assertNotIn("comes_back", f)
        self.assertNotIn("raw", f, "nothing failed: no raw cause")
        self.assertTrue((self.startup() / "AI Room Claude (plugin).lnk").is_file(), "the shortcut is there all the same")

    def test_a_step_says_yes_only_when_the_program_is_seen_up_by_its_own_process(self):
        self.install("claude")
        # The pass started a process (its receipt), which does not hold the program's lock: the route is
        # the task's, on the receipt; that it is up is not said.
        out = self.code(SHELL + "shell('up')\nprint(json.dumps(ps.do_start('claude', False)))")
        f = out["facts"]
        self.assertEqual(f["started_by"], "task", "the route, on the pass's own receipt")
        self.assertEqual([[s["by"], s["result"], s["pid"], s["up"]] for s in f["start_tried"]], [["task", "unknown", 4000000000, "no"]])
        self.assertEqual(f["start_tried"][0]["why"], "started as process 4000000000; it did not hold its lock within 0.3 s")
        self.assertEqual(self.kinds(), ["pass"], "nothing more is started beside it")
        # Started here, the same: launched is not up.
        self.set_sched(fail=["run"])
        self.clear_starts()
        out = self.code(SHELL + "shell('refused')\nprint(json.dumps(ps.do_start('claude', False)))")
        here = out["facts"]["start_tried"][-1]
        self.assertEqual((here["by"], here["result"], here["pid"], here["up"]), ("direct", "unknown", 4000000000, "no"))
        self.assertEqual(here["why"], "started as process 4000000000; it did not hold its lock within 0.3 s")
        self.assertEqual(out["facts"]["started_by"], "direct", "the only process started: the route is known")
        self.assertEqual(self.direct()["claude"]["pid"], 4000000000, "written down for the pass: it may still come up")
        # The lock held by a process that is not the one the receipt names: not the task's "yes".
        self.set_sched(fail=[])
        self.clear_starts()
        (self.state / "keep-direct.json").unlink()
        out = self.code(SHELL + "shell('nothing', who=lambda pid: child_of('Codex.exe'))\n"
                                "pl.keep_start = lambda argv: (_rec('pass', argv), take(), Child())[2]\n"
                                "out = ps.do_start('claude', False)\nout['me'] = os.getpid()\nprint(json.dumps(out))")
        f = out["facts"]
        self.assertEqual(f["started_by"], "unknown")
        self.assertEqual([[s["by"], s["result"]] for s in f["start_tried"]], [["task", "no"]])
        self.assertEqual(f["start_tried"][0]["why"], f"started as process 4000000000, but the program's lock is held by "
                                                     f"process {out['me']}, which is not it")
        self.assertEqual(self.kinds(), ["pass"])
        # The Python's own launcher was started, and started the process that holds the lock: that is it.
        self.clear_starts()
        out = self.code(SHELL + "shell('nothing', who=lambda pid: child_of(Path(ps.collector_argv('claude', False)[0]).name, pid=4000000000))\n"
                                "pl.keep_start = lambda argv: (_rec('pass', argv), take(), Child())[2]\n"
                                "out = ps.do_start('claude', False)\nout['me'] = os.getpid()\n"
                                "out['progress'] = ps.load_progress('claude')\nprint(json.dumps(out))")
        f = out["facts"]
        self.assertEqual((f["started_by"], [[s["by"], s["result"]] for s in f["start_tried"]]), ("task", [["task", "yes"]]))
        self.assertEqual(out["progress"]["started_pid"], out["me"], "the process that runs")

    def test_order_the_task_then_the_shell_then_here(self):
        self.install("claude")
        self.code("pl.ensure_keep_task('claude', sys.executable)")
        self.set_sched(fail=["run"])  # the task cannot be run: nobody answers the ask
        out = self.code(SHELL + "shell('nothing', here='up')\nout = ps.do_start('claude', False)\n"
                                "out['me'] = os.getpid(); out['progress'] = ps.load_progress('claude')\nprint(json.dumps(out))")
        self.assertEqual(out["say"], "step8", "the answer's own words stay as they were")
        f = out["facts"]
        self.assertEqual([[s["what"], s["by"], s["result"]] for s in f["start_tried"]],
                         [["program", "task", "no"], ["program", "shell", "unknown"], ["program", "direct", "yes"]])
        self.assertEqual(f["started_by"], "direct", "only what was confirmed: the process started here holds the lock")
        self.assertEqual(self.kinds(), ["shell", "setup"], "the shell before setup itself")
        (explorer, link), = self.started("shell")
        self.assertTrue(Path(explorer).is_absolute() and Path(explorer).name.lower() == "explorer.exe", explorer)
        self.assertEqual(Path(link), self.startup() / "AI Room Claude (plugin).lnk", "the shortcut setup wrote, nothing else")
        self.assertTrue(Path(link).is_file())
        self.assertEqual([self.tail(a) for a in self.started("setup")], [self.program("claude")])
        self.assertEqual(self.direct()["claude"]["pid"], out["me"], "written down as running under the App")
        self.assertEqual(out["progress"]["started_pid"], out["me"])
        task, shell, here = f["start_tried"]
        self.assertIn("ask was withdrawn", task["why"])
        self.assertIn("did not hold its lock within 1.5 s", shell["why"])
        self.assertEqual((here["why"], here["pid"], here["up"]), ("", out["me"], "yes"))
        self.assertIn("直接啟動", f["started_say"])

    def test_the_shell_s_program_coming_up_after_the_wait_is_not_said_direct(self):
        # The shell was asked and its program did not hold the lock in time, so setup started its own.
        # Then the shell's program takes the lock (the one started here finds it held and ends by
        # itself): the answer names the process that runs, never the one started here.
        self.install("claude")
        self.code("pl.ensure_keep_task('claude', sys.executable)")
        self.set_sched(fail=["run"])
        run = ("\nps.CONFIRM_WAIT = 3.0\nout = ps.do_start('claude', False)\n"
               "out['me'] = os.getpid(); out['progress'] = ps.load_progress('claude')\nprint(json.dumps(out))")
        out = self.code(SHELL + "shell('late')" + run)
        f = out["facts"]
        self.assertEqual(self.kinds(), ["shell", "setup"], "both were started: the program's own lock lets one run")
        self.assertEqual(f["started_by"], "shell", "the process that holds the lock is the shell's child")
        self.assertEqual([[s["by"], s["result"], s["pid"]] for s in f["start_tried"]],
                         [["task", "no", None], ["shell", "yes", out["me"]], ["direct", "no", 4000000000]])
        self.assertIn("only after the 1.5 s it was waited for", f["start_tried"][1]["why"])
        self.assertEqual(f["start_tried"][2]["why"], f"started as process 4000000000, but the program's lock is held by "
                                                     f"process {out['me']}, which is not it")
        self.assertEqual(out["progress"]["started_pid"], out["me"], "the process that runs, not the one started here")
        self.assertEqual(self.direct(), {}, "what runs is not under the App: nothing written down as such")
        self.assertNotIn("started_say", f, "no warning that it stops with the App")
        self.assertNotIn("comes_back", f)
        # The process that took the lock is not seen to be the shell's child: no route is named.
        self.clear_starts()
        out = self.code(SHELL + "shell('late', who=lambda pid: child_of('Codex.exe'))" + run)
        f = out["facts"]
        self.assertEqual(f["started_by"], "unknown")
        self.assertEqual([[s["by"], s["result"]] for s in f["start_tried"]], [["task", "no"], ["shell", "unknown"], ["direct", "no"]])
        self.assertEqual(out["progress"]["started_pid"], out["me"])
        self.assertEqual(self.direct(), {})
        self.assertIn("看不出來", f["started_say"])
        self.assertNotIn("直接啟動", f["started_say"])
        # Up at the look before setup's own start, the shell's child: said so, and no second one started.
        self.clear_starts()
        out = self.code(SHELL + "shell('nothing')\nreal_shell_start = ps.shell_start\n"
                                "ps.shell_start = lambda *a: (real_shell_start(*a), take())[0]" + run)
        f = out["facts"]
        self.assertEqual((f["started_by"], [[s["by"], s["result"]] for s in f["start_tried"]]),
                         ("shell", [["task", "no"], ["shell", "yes"]]))
        self.assertEqual(self.kinds(), ["shell"], "nothing was started here")
        self.assertEqual(out["progress"]["started_pid"], out["me"])
        # Neither holds the lock in time: two were started, either may still come up. No route is named,
        # the one started here is written down for the pass (it may be the one), and nothing says "up".
        self.clear_starts()
        out = self.code(SHELL + "shell('nothing')\nps.CONFIRM_WAIT = 0.3\nprint(json.dumps(ps.do_start('claude', False)))")
        f = out["facts"]
        self.assertEqual(f["started_by"], "unknown")
        self.assertEqual([[s["by"], s["result"]] for s in f["start_tried"]], [["task", "no"], ["shell", "unknown"], ["direct", "unknown"]])
        self.assertEqual(self.direct()["claude"]["pid"], 4000000000)
        self.assertIn("看不出來", f["started_say"])

    def test_the_shell_starting_it_nothing_is_started_here(self):
        self.install("claude")
        self.code("pl.ensure_keep_task('claude', sys.executable)")
        self.set_sched(fail=["run"])
        out = self.code(SHELL + "shell('up')\nout = ps.do_start('claude', False)\n"
                                "out['me'] = os.getpid(); out['progress'] = ps.load_progress('claude')\nprint(json.dumps(out))")
        f = out["facts"]
        self.assertEqual(f["started_by"], "shell")
        self.assertEqual([[s["by"], s["result"]] for s in f["start_tried"]], [["task", "no"], ["shell", "yes"]])
        self.assertEqual(f["start_tried"][1]["pid"], out["me"], "the process its own note names")
        self.assertEqual(out["progress"]["started_pid"], out["me"])
        self.assertEqual(self.kinds(), ["shell"], "no start by setup itself")
        self.assertEqual(self.direct(), {}, "not written down as running under the App")
        self.assertNotIn("started_say", f, "nothing to warn of")
        self.assertEqual(out["say"], "step8")

    def test_a_home_with_no_scheduler_asks_neither_the_task_nor_the_shell(self):
        # As before build 82: a home that is not this account's own (a test's) reaches neither the real
        # scheduler nor the real shell, though the shortcut is there.
        self.install("claude")
        out = self.code(SHELL + "pl.SCHTASKS = None\nshell('up')\nprint(json.dumps(ps.do_start('claude', False)))")
        f = out["facts"]
        self.assertTrue((self.startup() / "AI Room Claude (plugin).lnk").is_file())
        self.assertEqual(self.kinds(), ["setup"], "one start, by setup itself")
        self.assertEqual([[s["by"], s["result"], s["why"]] for s in f["start_tried"]],
                         [["direct", "unknown", "started as process 4000000000; its lock is not held yet"]],
                         "one look, nothing waited for: started is not up")
        self.assertEqual((out["say"], f["started_by"], f["comes_back"]), ("step8", "direct", {"task": "no", "shortcut": "yes"}))
        self.assertEqual(self.direct(), {}, "nothing written down, as before")
        self.assertEqual(self.sched_data()["calls"], [], "the scheduler stand-in was not reached either")
        self.assertIn("排程現在沒有開著，停了不會在幾分鐘內自己回來；下次登入 Windows 時會自己啟動。", f["started_say"])

    def test_a_shell_that_cannot_be_asked_is_said_with_its_cause_and_setup_starts_it(self):
        self.install("claude")
        self.code("pl.ensure_keep_task('claude', sys.executable)")
        self.set_sched(fail=["run"])
        out = self.code(SHELL + "shell('refused')\nprint(json.dumps(ps.do_start('claude', False)))")
        f = out["facts"]
        self.assertEqual([[s["by"], s["result"]] for s in f["start_tried"]], [["task", "no"], ["shell", "no"], ["direct", "unknown"]])
        self.assertIn("PermissionError", f["start_tried"][1]["why"])
        self.assertIn("Access is denied", f["start_tried"][1]["why"], "the raw cause, not a guess")
        self.assertEqual(f["started_by"], "direct")
        self.assertEqual(self.kinds(), ["shell", "setup"])

    def test_the_shell_opens_only_setup_s_own_shortcut_of_the_very_program(self):
        self.install("claude")
        self.code("pl.ensure_keep_task('claude', sys.executable)")
        self.set_sched(fail=["run"])
        # No shortcut of setup's own (PRE: none is written): the shell is not asked.
        out = self.start("claude")
        self.assertEqual([[s["by"], s["result"]] for s in out["facts"]["start_tried"]],
                         [["task", "no"], ["shell", "no"], ["direct", "unknown"]])
        self.assertEqual(out["facts"]["start_tried"][1]["why"], "no startup shortcut of setup's own")
        self.assertEqual(self.kinds(), ["setup"], "explorer.exe was not asked")
        # Setup's own shortcut, for another program than the one asked for: not opened.
        self.clear_starts()
        got = self.code(SHELL + "shell('up')\nargv = ps.collector_argv('claude', False)\nreal_write_shortcut('claude', argv)\n"
                                "print(json.dumps(ps.start_resident('claude', 'program', [argv[0], '-B', 'x'], 'start')))")
        self.assertEqual([[s["by"], s["result"]] for s in got["tried"]], [["task", "no"], ["shell", "no"], ["direct", "unknown"]])
        self.assertIn("another program", got["tried"][1]["why"])
        self.assertEqual(self.kinds(), ["setup"])
        # The owner changed it since: it is his, and is not opened.
        link = self.startup() / "AI Room Claude (plugin).lnk"
        link.write_bytes(link.read_bytes() + b"owner")
        self.clear_starts()
        got = self.code(SHELL + "shell('up')\nargv = ps.collector_argv('claude', False)\n"
                                "print(json.dumps(ps.start_resident('claude', 'program', argv, 'start')))")
        self.assertEqual([[s["by"], s["result"]] for s in got["tried"]], [["task", "no"], ["shell", "no"], ["direct", "unknown"]])
        self.assertEqual(self.kinds(), ["setup"])

    def test_up_by_a_route_that_cannot_be_told_is_unknown_and_nothing_more_is_started(self):
        self.install("claude")
        self.code("pl.ensure_keep_task('claude', sys.executable)")
        self.set_sched(fail=["run"])
        run = "\nprint(json.dumps(ps.do_start('claude', False)))"
        cases = [
            ("the App's child", "lambda pid: child_of('Codex.exe')", "unknown"),
            ("the explorer.exe asked here", "lambda pid: child_of('explorer.exe', pid=ASKED)", "unknown"),
            ("an explorer.exe begun after the ask", "lambda pid: child_of('explorer.exe', began=60.0)", "unknown"),
            # What Windows does for `explorer.exe <file>`: a new explorer.exe, started by its service host,
            # opens the file. Of svchost.exe nothing but its name can be read (parent_seen).
            ("a new explorer.exe begun after the ask, started by svchost.exe",
             "lambda pid: child_of('explorer.exe', began=60.0) if pid == os.getpid() else"
             " {'created': time.time(), 'parent': None, 'parent_pid': None, 'parent_created': None,"
             " 'parent_seen': 'svchost.exe', 'why': 'the program that started it has ended, or may not be looked at'}", "shell"),
            ("a new explorer.exe begun after the ask, started by the App",
             "lambda pid: child_of('explorer.exe', began=60.0) if pid == os.getpid() else"
             " dict(child_of('Codex.exe'), parent_seen='Codex.exe')", "unknown"),
            ("a new explorer.exe begun after the ask, started by the explorer.exe asked here",
             "lambda pid: child_of('explorer.exe', began=60.0) if pid == os.getpid() else"
             " dict(child_of('explorer.exe', pid=ASKED), parent_seen='explorer.exe')", "unknown"),
            ("cannot be read", "lambda pid: {'created': time.time(), 'parent': None, 'parent_pid': None,"
                               " 'parent_created': None, 'why': 'the program that started it has ended'}", "unknown"),
            ("the Python's launcher, started by the shell",
             "lambda pid: child_of(Path(ps.collector_argv('claude', False)[0]).name, pid=78) if pid == os.getpid()"
             " else child_of('explorer.exe')", "shell"),
            ("the Python's launcher, started by the App",
             "lambda pid: child_of(Path(ps.collector_argv('claude', False)[0]).name, pid=78) if pid == os.getpid()"
             " else child_of('Codex.exe')", "unknown"),
        ]
        for name, who, by in cases:
            with self.subTest(name):
                self.clear_starts()
                out = self.code(SHELL + f"shell('up', who={who})" + run)
                f = out["facts"]
                self.assertEqual(f["started_by"], by)
                self.assertEqual([[s["by"], s["result"]] for s in f["start_tried"]],
                                 [["task", "no"], ["shell", "yes" if by == "shell" else "unknown"]])
                self.assertEqual(self.kinds(), ["shell"], "it is up: setup starts no second one")
                self.assertEqual(self.direct(), {})
                if by == "unknown":
                    self.assertIn("not seen to be the shell's child", f["start_tried"][1]["why"])
                    self.assertEqual(f["started_say"], "Claude 的收件程式這次是誰帶起來的看不出來（排程、捷徑或別的程式都有可能）："
                                                       "Claude 關掉時它會不會跟著停，這裡不能確定。")
                else:
                    self.assertNotIn("started_say", f)
        # Its lock held, its note naming no process begun since the ask: up, by nobody that can be named.
        self.clear_starts()
        out = self.code(SHELL + "shell('up', who=lambda pid: dict(child_of('explorer.exe'), created=time.time() - 600))" + run)
        self.assertEqual(out["facts"]["started_by"], "unknown")
        self.assertIn("names no process that began since the ask", out["facts"]["start_tried"][1]["why"])
        self.assertEqual(self.kinds(), ["shell"])

    def test_a_pass_that_comes_late_starts_nothing_beside_the_chain(self):
        self.install("claude")
        self.code("pl.ensure_keep_task('claude', sys.executable)")
        self.set_sched(late=True)  # the task runs, its pass does not come: the ask is withdrawn
        late = ("def late():\n"
                "    locked = pl.lock_in_use('start-claude.lock')\n"
                "    pl.KEEP_GRACE = 0.0\n"
                "    pl.keep_pass()\n"  # the pass, only now: while the shell is being asked
                "    return locked\n")
        # Through `do start`, which holds start-claude.lock itself.
        out = self.code(SHELL + late + "shell('nothing', during=late, here='up')\nout = ps.do_start('claude', False)\n"
                                       "out['during'] = during_ask\nprint(json.dumps(out))")
        self.assertEqual(out["during"], [True], "the chain ran under the start lock")
        self.assertEqual(self.started("pass"), [], "the late pass started nothing")
        self.assertEqual(self.kinds(), ["shell", "setup"], "one start by setup, none beside it")
        self.assertEqual(out["facts"]["started_by"], "direct")
        self.assertEqual(json.loads((self.state / "keep-ask.json").read_text("utf-8"))["asks"], {}, "withdrawn")
        self.assertEqual(self.beat()["seen"]["claude"]["state"], "skipped", "the pass saw the start under way")
        # Called without the lock: the chain takes it itself, and lets go of it after.
        self.clear_starts()
        (self.state / "keep-direct.json").unlink()
        got = self.code(SHELL + late + "shell('nothing', during=late, here='up')\nargv = ps.collector_argv('claude', False)\n"
                                       "real_write_shortcut('claude', argv)\n"
                                       "got = ps.start_resident('claude', 'program', argv, 'start')\n"
                                       "print(json.dumps([tried(got), got['by'], during_ask, pl.lock_in_use('start-claude.lock')]))")
        self.assertEqual(got, [[[None, "task", "no"], [None, "shell", "unknown"], [None, "direct", "yes"]], "direct", [True], False])
        self.assertEqual(self.started("pass"), [])
        self.assertEqual(self.kinds(), ["shell", "setup"])
        # The pass after the chain: setup started it a moment ago, so not again.
        self.keep_pass()
        self.assertEqual(self.started("pass"), [])

    def test_what_came_up_meanwhile_is_not_started_again_nor_given_a_route(self):
        self.install("claude")
        self.code("pl.ensure_keep_task('claude', sys.executable)")
        call = "got = ps.start_resident('claude', 'program', ps.collector_argv('claude', False), 'start')\n" \
               "print(json.dumps([tried(got), got['by'], got['why'], got['pid'] == os.getpid()]))"
        # Up before the chain began: nothing is tried, nothing started, no route named.
        got = self.code(SHELL + "shell('up')\ntake()\n" + call)
        self.assertEqual(got, [[], None, "", True])
        self.assertEqual(self.kinds(), [])
        self.assertEqual(len(self.verbs("run")), 0, "the task was not even asked")
        # A pass took the ask and has not answered: it may be starting it. Setup starts nothing.
        got = self.code(SHELL + "shell('up')\npl.keep_ask = lambda *a: {'state': 'taken'}\n" + call)
        self.assertEqual(got, [[[None, "task", "unknown"]], "unknown", "", False])
        self.assertEqual(self.kinds(), [])
        # The ask unanswered, but the program came up meanwhile (a pass answering late, the sign-in
        # shortcut, anybody): seen at the look before the shell is asked.
        got = self.code(SHELL + "shell('nothing')\npl.keep_ask = lambda *a: take()\n" + call)
        self.assertEqual(got, [[[None, "task", "no"]], "unknown", "", True])
        self.assertEqual(self.kinds(), [], "neither the shell nor setup started a second one")
        # The pass found it running already: started by neither.
        got = self.code(SHELL + "shell('up')\npl.keep_ask = lambda *a: {'state': 'done', 'why': 'running', 'pid': 123}\n" + call)
        self.assertEqual(got[:3], [[[None, "task", "no"]], "unknown", ""])
        self.assertEqual(self.kinds(), [])
        # The shell was asked and nothing was seen in time, then it is up at the look before setup's
        # own start: no second one, and no route named.
        self.set_sched(fail=["run"])
        got = self.code(SHELL + "shell('nothing')\nreal_write_shortcut('claude', ps.collector_argv('claude', False))\n"
                                "ps.shell_start = lambda *a: (take(), {'result': 'unknown', 'pid': None, 'why': 'not in time', 'up': False})[1]\n"
                        + call)
        self.assertEqual(got[:3], [[[None, "task", "no"], [None, "shell", "unknown"]], "unknown", ""])
        self.assertEqual(self.kinds(), [], "no start by setup after it")
        self.assertEqual(self.direct(), {})
        # do start says the same in its facts, apart from what it tried.
        out = self.code(SHELL + "shell('up')\npl.keep_ask = lambda *a: {'state': 'taken'}\nprint(json.dumps(ps.do_start('claude', False)))")
        self.assertEqual(out["facts"]["started_by"], "unknown")
        self.assertEqual([[s["by"], s["result"]] for s in out["facts"]["start_tried"]], [["task", "unknown"]])
        self.assertIn("看不出來", out["facts"]["started_say"])
        self.assertEqual(self.kinds(), [])
        # That start is on its way: step 8 waits for it (just_started) and does not say it stopped, and
        # pressing start again within that time starts nothing beside the pass.
        got = self.code("p = ps.load_progress('claude')\nprint(json.dumps([ps.just_started(p), p.get('started_pending'), p.get('started_pid')]))")
        self.assertEqual(got, [True, True, 0])
        out = self.code(SHELL + "shell('up')\nprint(json.dumps(ps.do_start('claude', False)))")
        self.assertEqual((self.kinds(), "start_tried" in out["facts"]), ([], False), "not started a second time meanwhile")
        self.code("p = ps.load_progress('claude')\np['started_at'] -= ps.START_GRACE + 1\nps.save_progress('claude', p)")
        self.assertEqual(self.code("print(json.dumps(ps.just_started(ps.load_progress('claude'))))"), False, "only for a moment")
        # The next start that is not such a one takes the mark away (the task cannot be run here: the shell's).
        out = self.code(SHELL + "shell('up')\nout = ps.do_start('claude', False)\n"
                                "print(json.dumps(['started_pending' in ps.load_progress('claude'), out['facts']['started_by']]))")
        self.assertEqual(out, [False, "shell"])

    def test_a_start_lock_that_cannot_be_had_is_not_taken_for_the_caller_s(self):
        self.install("claude")
        self.code("pl.ensure_keep_task('claude', sys.executable)")
        call = "got = ps.start_resident('claude', 'program', ps.collector_argv('claude', False), 'start')\n" \
               "print(json.dumps([tried(got), got['by'], got['why'], got['pid']]))"
        # Another process holds the lock of the operation (another start under way): nothing is started,
        # by no route, and it is said.
        self.hold("start-claude.lock")
        got = self.code(SHELL + "shell('up')\n" + call)
        self.assertEqual(got, [[], None, "正在安裝、搬移或啟動（start-claude.lock）", None])
        self.assertEqual(self.kinds(), [], "neither the pass, nor the shell, nor setup started anything")
        self.assertEqual(len(self.verbs("run")), 0, "the task was not even asked")
        self.set_sched(fail=["run"])
        self.assertEqual(self.code(SHELL + "shell('up')\n" + call)[:3], [[], None, "正在安裝、搬移或啟動（start-claude.lock）"])
        self.assertEqual(self.kinds(), [])
        # The helper's start, the same, by the lock of its own operation.
        self.hold("helper-move.lock")
        got = self.code("ps.helper_argv = lambda side: ps.collector_argv('claude', True)\n"
                        "try:\n    ps.helper_start('claude')\n    print(json.dumps('started'))\n"
                        "except OSError as exc:\n    print(json.dumps(str(exc)))")
        self.assertEqual(got, "正在安裝、搬移或啟動（helper-move.lock）")
        self.assertEqual(self.kinds(), [])
        self.free("helper-move.lock")
        self.free("start-claude.lock")
        # The lock file cannot be opened at all: not held by the caller either.
        got = self.code(SHELL + "shell('up')\nclass No:\n    def __init__(self, *a): pass\n"
                                "    def __enter__(self): raise PermissionError(13, 'Access is denied')\n"
                                "pl.FileLock = No\n" + call)
        self.assertEqual(got, [[], None, "鎖檔 start-claude.lock 打不開（PermissionError）", None])
        self.assertEqual(self.kinds(), [])
        # Held by this very process's own operation (own_lock): the chain runs under it, as `do start` does.
        self.set_sched(fail=[])
        got = self.code(SHELL + "shell('up')\nwith ps.own_lock('start-claude.lock', 1.0, 'busy'):\n"
                                "    held = sorted(ps.OWN_LOCKS)\n"
                                "    got = ps.start_resident('claude', 'program', ps.collector_argv('claude', False), 'start')\n"
                                "print(json.dumps([tried(got), got['by'], got['why'], held, sorted(ps.OWN_LOCKS), pl.lock_in_use('start-claude.lock')]))")
        self.assertEqual(got, [[[None, "task", "unknown"]], "task", "", ["start-claude.lock"], [], False])
        self.assertEqual(self.kinds(), ["pass"])

    def test_the_helper_s_lock_held_while_this_side_does_not_collect_starts_no_second_one(self):
        # The Claude side's program is the helper (it collects too). Its own lock is held, by one that is
        # starting or ending, while this side's mail is not collected: no second one is started beside it,
        # nothing is written down as started, and the answer says so instead of "it stopped after starting".
        self.install("claude", helper="claude")
        self.hold("manager.lock")
        for why, change in (("the task cannot be run", {"fail": ["run"]}), ("the task could be asked", {"fail": []})):
            with self.subTest(why):
                self.set_sched(**change)
                out = self.code("out = ps.do_start('claude', True)\nout['progress'] = ps.load_progress('claude')\nprint(json.dumps(out))")
                self.assertEqual(out["state"], "waiting", out)
                self.assertIn("常駐小程式已經有一個在跑", out["say"])
                self.assertIn("沒有再啟動一個", out["say"])
                self.assertEqual(out["action"]["args"], ["do", "start", "--side", "claude"], "the button to press again")
                self.assertEqual(self.kinds(), [], "nothing started")
                self.assertNotIn("start_tried", out["facts"])
                self.assertNotIn("started_by", out["facts"])
                self.assertEqual((out["progress"].get("started_pid"), "started_at" in out["progress"], out["progress"]["manager"]),
                                 (None, False, True))
        # Once that one has let go of the lock, the next press starts it.
        self.free("manager.lock")
        out = self.start("claude", True)
        self.assertEqual(out["say"], "step8", out)
        self.assertEqual([self.tail(a) for a in self.started()], [[str(self.room / "ai_room_manager.py")]])

    def test_a_start_here_that_fails_is_not_said_started(self):
        self.install("claude")
        self.code("pl.ensure_keep_task('claude', sys.executable)")
        self.set_sched(fail=["run"])
        out = self.code("def no(argv, **kw):\n    raise PermissionError(13, 'Access is denied')\nps.spawn = no\n"
                        "print(json.dumps(ps.do_start('claude', False)))")
        self.assertEqual(out["state"], "stuck", out)
        self.assertEqual(out["say"], "收件程式啟動不了（PermissionError）。再按一次試試。")
        f = out["facts"]
        self.assertNotIn("started_by", f, "nothing was started: no route is named")
        self.assertEqual([[s["by"], s["result"]] for s in f["start_tried"]], [["task", "no"], ["shell", "no"], ["direct", "no"]])
        self.assertIn("Access is denied", f["start_tried"][2]["why"])
        self.assertNotIn("started_say", f)
        self.assertEqual(self.direct(), {})
        # The raw cause where a caller that shows or logs only `raw` finds it: every step that was not "yes".
        self.assertIn("program direct no: PermissionError: [Errno 13] Access is denied", f["raw"])
        self.assertIn("program task no: the task could not be run", f["raw"])
        self.assertLessEqual(len(f["raw"]), 600)
        # A raw the answer has already is left alone; an answer that is done gets none.
        got = self.code(
            "tried = [{'by': 'direct', 'result': 'no', 'why': 'x' * 900, 'pid': None}]\n"
            "start = [{'what': 'program', 'side': 'claude', 'by': None, 'pid': None, 'why': '', 'tried': tried}]\n"
            "print(json.dumps([ps.start_facts('claude', ps.answer(8, state, 's', facts), start)['facts'].get('raw')\n"
            "                  for state, facts in (('stuck', {}), ('waiting', {}), ('stuck', {'raw': 'its own'}), ('done', {}), ('todo', {}))]))")
        self.assertEqual([len(got[0]), got[0] == got[1], got[2:]], [600, True, ["its own", None, None]])

    def test_the_direct_warning_promises_only_what_is_there(self):
        self.install("codex")
        # Every pair of the two facts, each of three: the words follow them.
        got = self.code(
            "out = {}\n"
            "for task in ('yes', 'no', 'unknown'):\n"
            "    for link in ('yes', 'no', 'unknown'):\n"
            "        ps.comes_back = lambda side, *a, t=task, l=link: {'task': t, 'shortcut': l}\n"
            "        a = ps.start_facts('codex', ps.answer(8, 'done', 'x'), [{'what': 'program', 'side': 'codex', 'by': 'direct',\n"
            "                           'pid': 1, 'why': '', 'tried': [{'by': 'direct', 'result': 'yes', 'why': '', 'pid': 1}]}])\n"
            "        assert a['say'] == 'x' and a['facts']['comes_back'] == {'task': task, 'shortcut': link}\n"
            "        out[task + '/' + link] = a['facts']['started_say']\n"
            "print(json.dumps(out))", "codex")
        self.assertEqual(len(got), 9)
        for key, say in got.items():
            task, link = key.split("/")
            with self.subTest(key):
                self.assertTrue(say.startswith("Codex 的收件程式這次是在 Codex 裡直接啟動的：Codex 關掉時它會跟著停。"), say)
                self.assertEqual("通常幾分鐘內會再把它叫起來" in say, task == "yes", "promised only with the task on")
                self.assertEqual("排程現在沒有開著，停了不會在幾分鐘內自己回來" in say, task == "no")
                self.assertEqual("排程現在查不到" in say and "幾分鐘內自己回來不確定" in say, task == "unknown")
                self.assertEqual("下次登入 Windows 時會自己啟動" in say, link == "yes", "promised only with the shortcut there")
                self.assertEqual("下次登入 Windows 時不會自己啟動" in say, link == "no")
                self.assertEqual("捷徑現在讀不到" in say and "會不會自己啟動不確定" in say, link == "unknown")
                self.assertEqual("要它回來，到 Codex 的設定面板（或打 $dcroom-setup）按「再啟動一次」。" in say, (task, link) == ("no", "no"))
        # The two facts, read from what is there now.
        look = "print(json.dumps(ps.comes_back('codex')))"
        self.assertEqual(self.code("pl.SCHTASKS = None\n" + look, "codex"), {"task": "no", "shortcut": "no"}, "no scheduler here")
        self.assertEqual(self.code(look, "codex"), {"task": "no", "shortcut": "no"}, "no task yet, no shortcut")
        self.code("pl.ensure_keep_task('claude', sys.executable)", "codex")
        self.assertEqual(self.code(look, "codex")["task"], "no", "the task is there, this side is not covered by it")
        self.code("pl.ensure_keep_task('codex', sys.executable)\nreal_write_shortcut('codex', ps.collector_argv('codex', False))", "codex")
        self.assertEqual(self.code(look, "codex"), {"task": "yes", "shortcut": "yes"})
        name, was = self.ledger()["name"], self.sched_data()["tasks"]
        for why, edit, want in [("switched off", lambda x: x.replace("<Enabled>true</Enabled></Settings>",
                                                                     "<Enabled>false</Enabled></Settings>"), "no"),
                                ("changed by the owner", lambda x: x.replace(" keep</Arguments>", " keep --mine</Arguments>"), "unknown"),
                                ("deleted", None, "no")]:
            with self.subTest(why):
                tasks = dict(was)
                if edit:
                    tasks[name] = edit(was[name])
                    self.assertNotEqual(tasks[name], was[name])
                else:
                    del tasks[name]
                self.set_sched(tasks=tasks)
                self.assertEqual(self.code(look, "codex")["task"], want)
        self.set_sched(tasks=was, fail=["query"])
        self.assertEqual(self.code(look, "codex")["task"], "unknown", "a look that fails is not 'no'")
        self.set_sched(fail=[])
        link = self.startup() / "AI Room Codex (plugin).lnk"
        self.assertEqual(self.code("pl.held_shortcut = lambda side: {'path': 'x', 'lnk': []}\npl.our_shortcut = lambda side: None\n"
                                   + look, "codex")["shortcut"], "unknown", "held open: cannot be read now")
        # Asked of one program: the shortcut counts only while it starts that very program.
        of = "argv = ps.collector_argv('codex', False)\nprint(json.dumps([ps.comes_back('codex', 'program', a)['shortcut'] " \
             "for a in (argv, [argv[0], '-B', 'x'])]))"
        self.assertEqual(self.code(of, "codex"), ["yes", "other"])
        link.unlink()
        self.assertEqual(self.code(look, "codex"), {"task": "yes", "shortcut": "no"})
        self.assertEqual(self.code(of, "codex"), ["no", "no"])
        # The words for a shortcut that starts another program, and for the Codex helper's third fact.
        got = self.code(
            "def say(back, what='program'):\n"
            "    ps.comes_back = lambda side, *a: dict(back)\n"
            "    return ps.start_facts('codex', ps.answer(8, 'done', 'x'), [{'what': what, 'side': 'codex', 'by': 'direct',\n"
            "                          'pid': 1, 'why': '', 'tried': []}])['facts']['started_say']\n"
            "print(json.dumps([say({'task': 'no', 'shortcut': 'other'}),\n"
            "                  say({'task': 'no', 'shortcut': 'no', 'collector': 'yes'}, 'helper'),\n"
            "                  say({'task': 'no', 'shortcut': 'no', 'collector': 'no'}, 'helper'),\n"
            "                  say({'task': 'no', 'shortcut': 'yes', 'collector': 'unknown'}, 'helper'),\n"
            "                  say({'task': 'yes', 'shortcut': 'yes', 'collector': 'yes'}, 'helper')]))", "codex")
        again = "要它回來，到 Codex 的設定面板（或打 $dcroom-setup）按「再啟動一次」。"
        self.assertEqual(got[0], "Codex 的收件程式這次是在 Codex 裡直接啟動的：Codex 關掉時它會跟著停。"
                                 "排程現在沒有開著，停了不會在幾分鐘內自己回來；「啟動」資料夾裡設定放的捷徑啟動的是另一個程式，"
                                 "下次登入 Windows 時不會自己啟動這一個。" + again)
        self.assertEqual(got[1], "常駐小程式這次是在 Codex 裡直接啟動的：Codex 關掉時它會跟著停。"
                                 "Codex 的收件程式在跑時，約 5 分鐘內會把它叫起來；「啟動」資料夾裡沒有設定放的捷徑，"
                                 "下次登入 Windows 時不會自己啟動。", "the collector brings it back: not said to stay away")
        self.assertTrue(got[2].endswith("排程現在沒有開著，停了不會在幾分鐘內自己回來；「啟動」資料夾裡沒有設定放的捷徑，"
                                        "下次登入 Windows 時不會自己啟動。" + again), got[2])
        self.assertIn("Codex 的收件程式有沒有在跑現在查不到，停了會不會在幾分鐘內自己回來不確定；下次登入 Windows 時會自己啟動。", got[3])
        self.assertIn("排程開著，通常幾分鐘內會再把它叫起來；下次登入 Windows 時會自己啟動。", got[4])

    def test_do_start_says_the_direct_start_with_what_brings_it_back(self):
        # The task refused, no shortcut: nothing brings it back, and nothing is promised.
        self.install("codex")
        self.set_sched(fail=["create"])
        out = self.start("codex")
        f = out["facts"]
        self.assertEqual((out["say"], f["started_by"], f["comes_back"]), ("step8", "direct", {"task": "no", "shortcut": "no"}))
        self.assertEqual(f["started_say"], "Codex 的收件程式這次是在 Codex 裡直接啟動的：Codex 關掉時它會跟著停。"
                                           "排程現在沒有開著，停了不會在幾分鐘內自己回來；「啟動」資料夾裡沒有設定放的捷徑，"
                                           "下次登入 Windows 時不會自己啟動。要它回來，到 Codex 的設定面板（或打 $dcroom-setup）按「再啟動一次」。")
        self.assertEqual([[s["by"], s["result"]] for s in f["start_tried"]], [["task", "no"], ["shell", "no"], ["direct", "unknown"]])
        self.assertEqual(f["start_tried"][0]["why"], "the task is not the one the ledger knows, or is switched off: not run")
        # The task on, the shortcut there, the run failing this once: both are said, as what is there.
        self.set_sched(fail=["run"])
        self.clear_starts()
        (self.state / "keep-direct.json").unlink()
        out = self.code(SHELL + "shell('nothing', files=('receiver-codex.lock', 'receiver-codex.json'), here='up')\n"
                                "print(json.dumps(ps.do_start('codex', False)))", "codex")
        f = out["facts"]
        self.assertEqual((f["started_by"], f["comes_back"]), ("direct", {"task": "yes", "shortcut": "yes"}))
        self.assertEqual(f["started_say"], "Codex 的收件程式這次是在 Codex 裡直接啟動的：Codex 關掉時它會跟著停。"
                                           "排程開著，通常幾分鐘內會再把它叫起來；下次登入 Windows 時會自己啟動。")
        self.assertEqual(self.kinds(), ["shell", "setup"])
        # On the Claude side the words name Claude, and say less of what closing it does.
        self.install("claude")
        self.set_sched(fail=["run"])
        self.clear_starts()
        out = self.start("claude")
        self.assertTrue(out["facts"]["started_say"].startswith(
            "Claude 的收件程式這次是在 Claude 裡直接啟動的：Claude 關掉或更新時它可能跟著停。"), out["facts"]["started_say"])

    def test_the_helper_s_own_start_is_said_apart(self):
        self.install("codex", helper="codex")
        self.hold("receiver-codex.lock")  # the collector runs: only the helper is started
        stand = ("ps.HELPER_ONLINE = 3\n"
                 "ps.helper_commands_back = lambda side: (True, '')\n"
                 "def now():\n"
                 "    up = any('ai_room_manager.py' in ' '.join(a) for k, a in json.load(open(starts_file)))\n"
                 "    return {'chosen': 'codex', 'running': up, 'side': 'codex' if up else None, 'connected': up, 'beat_age': 1}\n"
                 "ps.helper_now = now\n")
        out = self.code(stand + "print(json.dumps(ps.do_start('codex', True)))", "codex")
        f = out["facts"]
        self.assertEqual(out["say"], "step8", out)
        self.assertEqual(f["helper_started_by"], "task")
        self.assertNotIn("started_by", f, "the collector ran already: not started, no route")
        self.assertEqual([[s["what"], s["by"], s["result"]] for s in f["start_tried"]], [["helper", "task", "unknown"]],
                         "what the pass started is not there: started, not seen up")
        self.assertEqual(self.kinds(), ["pass"])
        # The task cannot be run: the Codex helper has no shortcut of its own, so it is started here.
        self.set_sched(fail=["run"])
        self.clear_starts()
        out = self.code(SHELL + stand + "shell('up')\nreal_write_shortcut('codex', ps.collector_argv('codex', False))\n"
                                        "print(json.dumps(ps.do_start('codex', True)))", "codex")
        f = out["facts"]
        self.assertEqual(f["helper_started_by"], "direct")
        self.assertEqual([[s["what"], s["by"], s["result"]] for s in f["start_tried"]],
                         [["helper", "task", "no"], ["helper", "shell", "no"], ["helper", "direct", "unknown"]])
        self.assertIn("another program", f["start_tried"][1]["why"], "the shortcut starts the collector, not the helper")
        self.assertEqual(self.kinds(), ["setup"], "the collector's shortcut was not opened for the helper")
        self.assertIn("helper", self.direct())
        self.assertTrue(f["started_say"].startswith("常駐小程式這次是在 Codex 裡直接啟動的：Codex 關掉時它會跟著停。"), f["started_say"])
        self.assertEqual(f["comes_back"], {"task": "yes", "shortcut": "yes", "collector": "yes"},
                         "the Codex collector's own shortcut and the collector itself bring the helper back")

    def test_the_direct_warning_is_about_the_very_program_started(self):
        facts = ("b = len(ps.STARTED)\ngot = ps.start_resident(side, 'helper', ps.helper_argv(side), 'helper-move')\n"
                 "print(json.dumps(ps.start_facts(side, ps.answer(None, 'done', 'x', {}), ps.STARTED[b:])['facts']))")
        # The helper on the Claude side started here while the shortcut still starts the plain collector
        # (it could not be rewritten): sign-in brings back the collector, not the helper.
        self.install("claude", helper="claude")
        self.code("pl.ensure_keep_task('claude', sys.executable)")
        self.set_sched(fail=["run"])
        f = self.code(SHELL + "shell('nothing')\nreal_write_shortcut('claude', ps.collector_argv('claude', False))\nside = 'claude'\n" + facts)
        self.assertEqual((f["helper_started_by"], f["comes_back"]), ("direct", {"task": "yes", "shortcut": "other"}))
        self.assertIn("「啟動」資料夾裡設定放的捷徑啟動的是另一個程式，下次登入 Windows 時不會自己啟動這一個。", f["started_say"])
        self.assertNotIn("下次登入 Windows 時會自己啟動", f["started_say"])
        # With the shortcut starting the helper, it is promised.
        self.clear_starts()
        f = self.code(SHELL + "shell('nothing')\nside = 'claude'\n" + facts.replace("b = len", "ps.shell_start = lambda *a: {'result': "
                      "'no', 'pid': None, 'why': 'not asked in this test', 'up': False}\nreal_write_shortcut('claude', ps.helper_argv(side))\nb = len"))
        self.assertEqual(f["comes_back"], {"task": "yes", "shortcut": "yes"})
        self.assertIn("下次登入 Windows 時會自己啟動。", f["started_say"])

    def test_the_codex_helper_started_here_is_brought_back_by_its_collector(self):
        # The Codex side's helper started here, the task switched off, the Codex collector running: that
        # collector starts the helper again within minutes, so it is not said to stay away.
        facts = ("real_write_shortcut('codex', ps.collector_argv('codex', False))\nb = len(ps.STARTED)\n"
                 "got = ps.start_resident('codex', 'helper', ps.helper_argv('codex'), 'helper-move')\n"
                 "print(json.dumps(ps.start_facts('codex', ps.answer(None, 'done', 'x', {}), ps.STARTED[b:])['facts']))")
        self.install("codex", helper="codex")
        self.code("pl.ensure_keep_task('codex', sys.executable)", "codex")
        data, name = self.sched_data(), self.ledger()["name"]
        data["tasks"][name] = data["tasks"][name].replace("<Enabled>true</Enabled></Settings>", "<Enabled>false</Enabled></Settings>")
        self.sched.write_text(json.dumps(data), "utf-8")
        self.hold("receiver-codex.lock")
        f = self.code(SHELL + "shell('nothing')\n" + facts, "codex")
        self.assertEqual((f["helper_started_by"], f["comes_back"]), ("direct", {"task": "no", "shortcut": "yes", "collector": "yes"}))
        self.assertEqual(f["started_say"], "常駐小程式這次是在 Codex 裡直接啟動的：Codex 關掉時它會跟著停。"
                                           "Codex 的收件程式在跑時，約 5 分鐘內會把它叫起來；下次登入 Windows 時會自己啟動。")
        # The collector not running: nothing brings it back within minutes, as it was said.
        self.free("receiver-codex.lock")
        self.clear_starts()
        f = self.code(SHELL + "shell('nothing')\n" + facts, "codex")
        self.assertEqual(f["comes_back"], {"task": "no", "shortcut": "yes", "collector": "no"})
        self.assertEqual(f["started_say"], "常駐小程式這次是在 Codex 裡直接啟動的：Codex 關掉時它會跟著停。"
                                           "排程現在沒有開著，停了不會在幾分鐘內自己回來；下次登入 Windows 時會自己啟動。")
        # config.json no longer names Codex for the helper: its collector would not start it.
        self.hold("receiver-codex.lock")
        self.config()
        got = self.code("print(json.dumps(ps.comes_back('codex', 'helper', ps.helper_argv('codex'))['collector']))", "codex")
        self.assertEqual(got, "no")


if __name__ == "__main__":
    unittest.main()
