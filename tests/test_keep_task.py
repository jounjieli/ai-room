"""KEEP (build 82): the always-on programs come back after the App that started them ends.

One task in Windows' Task Scheduler per Windows account runs `plugin_life.py keep` every five minutes;
setup's own starts ask that task to start the program, so it runs under the task and not under the
App. Here the scheduler is a stand-in (fake_win32.Schtasks, its state in a JSON file) and nothing is
started: what the pass and setup would start is written down instead. The real scheduler is never
reached: scheduler() gives it only for this Windows account's own ~/.ai-room, and AI_ROOM_HOME points
into a temporary folder.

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
ps.WINDOWS = True
ps.write_shortcut = lambda side, argv: False
ps.room_ready = lambda side, step: ({'side': side, 'guild': '%s', 'channel': '%s', 'roster': None, 'bot_id': '1',
                                     '_token': 't'}, None)
ps.check_step8 = lambda side, *a, **k: {'step': 8, 'state': 'done', 'say': 'step8', 'facts': {}, 'action': None}
told = []
pl.discord_call = lambda side, token, method, path, body=None: told.append([side, method, path, body])
pl.side_token = lambda side: 't'
""" % (GUILD, CHANNEL)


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


if __name__ == "__main__":
    unittest.main()
