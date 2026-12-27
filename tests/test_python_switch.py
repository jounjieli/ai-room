"""THE SWITCH of Python (build 91): after python.txt is pointed at another Python, the sign-in
shortcut, KEEP's task and a program already running follow it, both sides, by one command.

python.txt is the one file the hooks read every run. The shortcut, the task and a running program
each hold the Python they were written or started with, so a computer set up with the owner's own
Python and later given the room's own keeps using the owner's in those three places until something
moves them. `do repoint` moves them, and only what is there and still setup's own: a shortcut that
is gone or the owner's, and a task that is absent, switched off or changed stay as they are; nobody
is enrolled, no second shortcut is made. A program is ended and started again only when its own note
says another Python runs it, one side after the other.

Two Pythons stand for "the owner's" and "the room's": copies of this Python laid out like the
embeddable package (test_private_python.embedded), each in its own folder under the test's temp
folder. The scheduler, the shell and every start are stand-ins (test_keep_task's): nothing is
started, the real scheduler and the real Startup folder are never reached.

    python -m unittest tests.test_python_switch -v
"""
import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

TESTS = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS))
import test_keep_task as kt  # noqa: E402
import test_private_python as pp  # noqa: E402

# On top of test_keep_task's PRE and SHELL: a "running" program is this very process holding the
# program's lock, its note naming the Python that runs it; one that is asked to end lets go at once;
# what a pass of the task starts holds the lock and names the Python it was started with. A running
# program collects as the core's does (THE ROUND'S REPORT): it holds its side's poller lock, and its
# report there says what its last round read. `round`: that round ({"read", "failed", "gone"} or
# {"skipped"}; GOOD: the main channel read, nothing failed), None for a program that has made none,
# OLD for one whose core does not report its rounds. `polls`: the same, by side, for what a pass starts.
SWITCH = """
stopped, running, polls = [], {}, {}
MAIN_ID = str(pl.read_json(pl.ROOM / 'config.json', {}).get('main'))
GOOD, OLD = {'read': [MAIN_ID]}, 'old'
def reports(side, round=GOOD, pid=None):
    was = pl.read_json(pl.STATE / f'poller-{side}.json', {})
    whole = was.get('whole') if isinstance(was, dict) else None  # THE TAKE-OVER'S MARK, as the file has it
    if 'poller-' + side not in running:
        take(f'poller-{side}.lock', f'poller-{side}.json')
        running['poller-' + side] = held.pop()
    mine = pl.read_json(pl.STATE / f'receiver-{side}.json', {})
    report = {'pid': pid or mine.get('pid'), 'when': time.time()}
    if round != OLD:
        report['round'] = None if round is None else dict({'t': time.time()}, **round)
    if whole:
        report['whole'] = whole  # it stays, as the core keeps it
    pl.write_json(pl.STATE / f'poller-{side}.json', report)
    # ... and is said anew by a round that takes over, of the program itself. Here by collected()'s
    # own rule; the core is held to the same one with real rounds (the test of the mark below, and
    # tests.test_round_report)
    if report.get('round') and report['pid'] == mine.get('pid') and ps.collected(side) in ps.TAKEN:
        pl.write_json(pl.STATE / f'poller-{side}.json',
                      dict(report, whole={'t': report['round']['t'], 'began': mine.get('started')}))
def runs(side, python, round=GOOD):
    take(f'receiver-{side}.lock', f'receiver-{side}.json')
    running[side] = held.pop()
    note = pl.read_json(pl.STATE / f'receiver-{side}.json', {})
    pl.write_json(pl.STATE / f'receiver-{side}.json', dict(note, python=python))
    reports(side, round)
def asked(side):  # as stop_old_collector asks: the note every collector looks at, marked a restart
    pl.write_json(pl.STATE / f'removed-{side}.json', {'when': time.time(), 'at': pl.now(), 'restart': True})
def ends(side):
    stopped.append(side)
    asked(side)
    poller = running.pop('poller-' + side, None)
    if poller:
        poller.close()
    running.pop(side).close()
    return True
def started_by_pass(argv, **kw):
    _rec('pass', argv)
    side = 'codex' if 'ai_room_codex.py' in ' '.join(map(str, argv)) else 'claude'
    runs(side, str(argv[0]), polls.get(side, GOOD))
    return Me()
import contextlib
@contextlib.contextmanager
def file_held(path):  # another program has it open and lets nobody read it meanwhile: all of it locked, by another handle
    import msvcrt
    f, size = open(path, 'r+b'), os.path.getsize(path)
    msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, size)
    try:
        yield
    finally:
        f.seek(0)
        msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, size)
        f.close()
ps.stop_old_collector = ends
pl.keep_start = started_by_pass
shell('nothing')
ps.REPOINT_WAIT, ps.PASS_WAIT, ps.ROUND_WAIT = 3.0, 1.0, 2.0
def rows(got):
    return dict(got['facts']['rows'])
"""
THREAD = "700000000000000001"  # a thread under the main channel that a conversation follows

ISOLATED = ("import sys, json; json.dump({'path': sys.path, 'isolated': sys.flags.isolated, "
            "'user': sys.flags.no_user_site}, open(sys.argv[1], 'w', encoding='utf-8'))")


@unittest.skipUnless(os.name == "nt" and (pp.BASE / "python.exe").is_file() and pp.DLLS, "a Windows Python install")
class Switch(kt.Keep):
    def setUp(self):
        super().setUp()
        self.old = self.python("own-python")  # the owner's own, as the computer was set up
        self.new = self.python("room-python")  # the one python.txt names after the switch

    def python(self, name):
        """A Python of its own folder; its ._pth named after the DLL, as the embeddable package's is
        (python._pth is read by python.exe only: pythonw.exe would not start with that alone)."""
        exe = pp.embedded(self.tmp / name)
        pth = exe.with_name("python._pth").read_text("utf-8")
        exe.with_name("python%d%d._pth" % sys.version_info[:2]).write_text(pth, "utf-8")
        return exe

    def note(self, exe):
        (self.room / "python.txt").write_text(str(exe) + "\n", "ascii")

    def w(self, exe):
        return str(exe.with_name("pythonw.exe"))

    def run_code(self, text, side="claude"):
        return self.code(kt.SHELL + SWITCH + text, side)

    def started_up(self, *sides):
        """Each side started once under the plugin with the owner's Python: its own shortcut, the task.
        A conversation of each side is registered, in the main channel."""
        self.install(*sides)
        self.note(self.old)
        for side in sides:
            got = self.run_code(f"print(json.dumps(ps.do_start({side!r}, False)))", side)
            self.assertEqual(got["state"], "done", got)
        self.clear_starts()
        self.registered({side: ["main"] for side in sides})

    def registered(self, threads):
        """The registry: one conversation for each side of `threads` ({side: what it follows})."""
        sessions = [{"side": side, "session": f"conversation-{side}", "label": f"{side.title()}-test", "threads": list(follows)}
                    for side, follows in threads.items()]
        (self.room / "registry.json").write_text(json.dumps({"version": 1, "sessions": sessions}), "utf-8")

    def shortcut(self, side="claude"):
        return self.code(f"print(json.dumps(pl.our_shortcut({side!r})))", side)

    def links(self):
        return sorted(p.name for p in self.startup().glob("*.lnk")) if self.startup().is_dir() else []


# The tests of test_keep_task are not run a second time from here.
for _name in [n for n in dir(kt.Keep) if n.startswith("test_")]:
    setattr(Switch, _name, None)


def test(fn):
    setattr(Switch, fn.__name__, fn)
    return fn


@test
def test_the_task_is_pointed_anew_only_while_it_is_there_on_and_ours(self):
    self.install("claude", "codex")
    self.start("claude")
    name = next(iter(self.sched_data()["tasks"]))
    got = self.code("print(json.dumps(pl.repoint_keep_task('C:/other/pythonw.exe')))")
    self.assertEqual((got["state"], got.get("moved")), ("ours", True), got)
    self.assertEqual(self.ledger()["action"]["exe"], "C:/other/pythonw.exe")
    self.assertEqual(sorted(self.ledger()["sides"]), ["claude"], "nobody is enrolled by a switch")
    self.assertEqual(len(self.verbs("create")), 2)
    got = self.code("print(json.dumps(pl.repoint_keep_task('C:/other/pythonw.exe')))")
    self.assertEqual((got["state"], got.get("moved")), ("ours", None), "the same Python: nothing created again")
    self.assertEqual(len(self.verbs("create")), 2)
    # switched off by the owner: as he left it
    data = self.sched_data()
    on = data["tasks"][name]
    data["tasks"][name] = on.replace("<Enabled>true</Enabled></Settings>", "<Enabled>false</Enabled></Settings>")
    self.assertNotEqual(on, data["tasks"][name])
    self.sched.write_text(json.dumps(data), "utf-8")
    got = self.code("print(json.dumps(pl.repoint_keep_task('C:/third/pythonw.exe')))")
    self.assertEqual(got["state"], "disabled", got)
    # changed by the owner: as he left it
    data["tasks"][name] = on.replace(" keep</Arguments>", " keep --mine</Arguments>")
    self.sched.write_text(json.dumps(data), "utf-8")
    got = self.code("print(json.dumps(pl.repoint_keep_task('C:/third/pythonw.exe')))")
    self.assertEqual(got["state"], "changed", got)
    # deleted by the owner: not made again, and the side that never started is not put on it
    data["tasks"] = {}
    self.sched.write_text(json.dumps(data), "utf-8")
    got = self.code("print(json.dumps(pl.repoint_keep_task('C:/third/pythonw.exe')))", "codex")
    self.assertEqual(got["state"], "absent", got)
    self.assertEqual(self.sched_data()["tasks"], {})
    self.assertEqual(len(self.verbs("create")), 2, "nothing was created by any of them")
    self.assertEqual(sorted(self.ledger()["sides"]), ["claude"])
    self.assertEqual(self.ledger()["action"]["exe"], "C:/other/pythonw.exe", "the ledger's action is what was last put in place")


@test
def test_one_command_moves_the_shortcut_the_task_and_the_running_program(self):
    self.started_up("claude")
    self.assertTrue(pp_same(self.shortcut()["target"], self.w(self.old)), self.shortcut())
    self.assertEqual(self.ledger()["action"]["exe"], self.shortcut()["target"])
    self.note(self.new)
    before = self.run_code(f"runs('claude', {self.w(self.old)!r}); "
                           "print(json.dumps(ps.switch_left(pl.record(), ps.helper_now(), 'claude')))")
    self.assertEqual([what for what, _, _ in before], ["Claude 的開機捷徑", "Claude 的收件程式", "自動重新啟動的排程"], before)
    self.assertTrue(all(str(self.old.parent) in line for _, _, line in before), before)
    # 「這台的狀態」 says which Python the hooks use and lists the same places, with where to press
    rows = self.run_code(f"runs('claude', {self.w(self.old)!r}); print(json.dumps(ps.room_status('claude')['facts']['rows']))")
    said = dict(rows)
    self.assertEqual(said["掛勾用的 Python"], f"{self.new}（這台原本的）")
    for what, _, line in before:
        self.assertTrue(said[what].startswith(line) and "把這幾處也換過去" in said[what], said[what])
    # the finished status (the panel's card): the same places, in its sentence too, and the button that moves them
    st = self.run_code(f"runs('claude', {self.w(self.old)!r}); ps.status_from = lambda *a: None; "
                       "print(json.dumps(ps.status('claude')))")
    self.assertEqual((st["state"], st["action"]["id"], st["action"]["args"]),
                     ("done", "repoint", ["do", "repoint", "--side", "claude"]), st)
    self.assertEqual([what for what, _ in st["facts"]["python_left"]], [what for what, _, _ in before])
    self.assertIn("還沒跟著換的：Claude 的開機捷徑", st["say"])
    self.assertEqual(st["facts"]["python_own"]["path"], str(self.new), "python.txt names a Python outside the room's own folder")
    got = self.run_code(f"runs('claude', {self.w(self.old)!r}); got = ps.do_repoint('claude'); "
                        "got['stopped'] = stopped; ps.status_from = lambda *a: None; got['status'] = ps.status('claude'); "
                        "got['after'] = ps.switch_left(pl.record(), ps.helper_now(), 'claude'); print(json.dumps(got))")
    self.assertNotIn("python_left", got["status"]["facts"], "nothing left: the card says nothing of it")
    self.assertEqual((got["status"]["say"], got["status"]["action"]), ("DC 平台設定好了。", None), got["status"])
    self.assertIn("Claude 的收件程式：重新啟動好了", got["say"], "every place is in the one sentence a panel shows")
    self.assertEqual(got["state"], "done", got)
    self.assertEqual(got["action"], None)
    r = dict(got["facts"]["rows"])
    self.assertEqual(r["Claude 的開機捷徑"], "換好了")
    self.assertEqual(r["自動重新啟動的排程"], "換好了")
    self.assertEqual(r["Claude 的收件程式"], "重新啟動好了，用新的這一份")
    self.assertEqual(got["stopped"], ["claude"], "the running one was asked to end, once")
    self.assertEqual(got["after"], [], "nothing is left on the Python before")
    self.assertTrue(pp_same(self.shortcut()["target"], self.w(self.new)), self.shortcut())
    self.assertTrue(pp_same(self.ledger()["action"]["exe"], self.w(self.new)), self.ledger())
    self.assertEqual(self.links(), ["AI Room Claude (plugin).lnk"] if self.links() else [], "one shortcut, never a second")
    self.assertEqual(len(self.links()), 1)
    started = self.started("pass")
    self.assertEqual(len(started), 1, self.kinds())
    self.assertTrue(pp_same(started[0][0], self.w(self.new)), started)
    self.assertEqual((self.room / "python.txt").read_text("ascii").strip(), str(self.new), "python.txt is not written by it")
    # a second run finds everything as it should be: nothing ended, nothing created, nothing started
    self.clear_starts()
    calls = len(self.verbs("create"))
    again = self.run_code(f"runs('claude', {self.w(self.new)!r}); got = ps.do_repoint('claude'); "
                          "got['stopped'] = stopped; print(json.dumps(got))")
    self.assertEqual((again["state"], again["stopped"]), ("done", []), again)
    self.assertEqual(dict(again["facts"]["rows"])["Claude 的收件程式"], "本來就是這一份")
    self.assertEqual((len(self.verbs("create")), self.started()), (calls, []))


@test
def test_what_is_not_setups_own_stays_and_nothing_is_made_anew(self):
    self.started_up("claude")
    self.install("codex")  # on record, never started: not on the task, no shortcut, no program
    self.note(self.old)
    for link in self.startup().glob("*.lnk"):
        link.unlink()  # the owner deleted setup's shortcut
    data = self.sched_data()
    data["tasks"] = {}  # and the task
    self.sched.write_text(json.dumps(data), "utf-8")
    creates = len(self.verbs("create"))
    self.note(self.new)
    got = self.run_code("got = ps.do_repoint('claude'); got['stopped'] = stopped; print(json.dumps(got))")
    r = dict(got["facts"]["rows"])
    self.assertEqual(got["state"], "done", got)
    self.assertTrue(r["Claude 的開機捷徑"].startswith("沒動："), r)
    self.assertEqual(r["自動重新啟動的排程"], "沒動：這台沒有這個排程")
    self.assertEqual(r["Claude 的收件程式"], "現在沒在跑；下次啟動就用新的")
    self.assertNotIn("Codex 的開機捷徑", r, "a side never started is not touched or listed")
    self.assertEqual(self.links(), [], "no shortcut is made, under any name")
    self.assertEqual((self.sched_data()["tasks"], len(self.verbs("create"))), ({}, creates))
    self.assertEqual(sorted(self.ledger()["sides"]), ["claude"])
    self.assertEqual((got["stopped"], self.started()), ([], []))


@test
def test_a_side_that_does_not_end_keeps_the_next_from_being_ended(self):
    self.started_up("claude", "codex")
    self.note(self.new)
    got = self.run_code(f"runs('claude', {self.w(self.old)!r}); runs('codex', {self.w(self.old)!r})\n"
                        "def stuck(side):\n    stopped.append(side)\n    return False\n"
                        "ps.stop_old_collector = stuck\n"
                        "got = ps.do_repoint('claude'); got['stopped'] = stopped; print(json.dumps(got))")
    r = dict(got["facts"]["rows"])
    self.assertEqual(got["state"], "waiting", got)
    self.assertEqual(got["action"]["id"], "repoint")
    self.assertEqual(r["Claude 的收件程式"], "已經請它結束，它還沒停下來；再按一次會把它啟動回來")
    self.assertEqual(r["Codex 的收件程式"], "還沒動：前一邊還沒換好，先不停這一邊")
    self.assertEqual(got["stopped"], ["claude"], "the other side's program was not asked to end")
    self.assertEqual(self.started(), [])
    self.assertEqual((r["Claude 的開機捷徑"], r["Codex 的開機捷徑"], r["自動重新啟動的排程"]), ("換好了", "換好了", "換好了"))
    self.assertEqual(sorted(w for w, _ in got["facts"]["left"]), ["Claude 的收件程式", "Codex 的收件程式"], got["facts"]["left"])
    # both sides, from the Codex side's panel, once they do end: one order whoever asks (two panels
    # pressed at once never end both sides: the second waits for the first side's start lock)
    self.clear_starts()
    got = self.run_code(f"runs('claude', {self.w(self.old)!r}); runs('codex', {self.w(self.old)!r})\n"
                        "got = ps.do_repoint('codex'); got['stopped'] = stopped; print(json.dumps(got))", "codex")
    r = dict(got["facts"]["rows"])
    self.assertEqual((got["state"], got["stopped"]), ("done", ["claude", "codex"]), got)
    self.assertIs(got["facts"]["stay"], True, "a result to read: a panel does not walk on past it")
    self.assertEqual((r["Claude 的收件程式"], r["Codex 的收件程式"]), ("重新啟動好了，用新的這一份",) * 2)
    self.assertEqual(got["facts"]["left"], [])
    self.assertEqual(len(self.started("pass")), 2, self.kinds())


@test
def test_a_program_ended_and_not_started_is_brought_back_by_the_next_ask(self):
    """The start after the end is refused (an install under way), or the command is cut short there:
    the program does not run. The next ask does not call that "not running, fine": it starts it."""
    self.started_up("claude", "codex")
    self.note(self.new)
    got, again = self.run_code(
        f"runs('claude', {self.w(self.old)!r}); runs('codex', {self.w(self.old)!r})\n"
        "real = ps.start_resident\n"
        "ps.start_resident = lambda side, what, argv, op: {'what': what, 'side': side, 'argv': argv, 'pid': None,\n"
        "                                                  'why': '正在安裝、搬移或啟動（install.lock）', 'by': None, 'tried': []}\n"
        "got = ps.do_repoint('claude'); got['stopped'] = list(stopped)\n"
        "ps.start_resident = real\n"
        "again = ps.do_repoint('claude'); again['stopped'] = list(stopped); print(json.dumps([got, again]))")
    r = dict(got["facts"]["rows"])
    self.assertEqual((got["state"], got["action"]["id"], got["stopped"]), ("waiting", "repoint", ["claude"]), got)
    self.assertEqual(r["Claude 的收件程式"], "已經結束，還沒啟動回來；再按一次會把它啟動回來（正在安裝、搬移或啟動（install.lock））")
    self.assertEqual(r["Codex 的收件程式"], "還沒動：前一邊還沒換好，先不停這一邊")
    self.assertEqual([[w, line] for w, line in got["facts"]["left"] if w == "Claude 的收件程式"],
                     [["Claude 的收件程式", "被請去結束之後還沒啟動回來，現在沒在收訊息"]],
                     "listed after the answer too: what the panel shows next has the button")
    r = dict(again["facts"]["rows"])
    self.assertEqual((again["state"], again["stopped"]), ("done", ["claude", "codex"]), again)
    self.assertEqual((r["Claude 的收件程式"], r["Codex 的收件程式"]), ("重新啟動好了，用新的這一份",) * 2)
    self.assertEqual(again["facts"]["left"], [])
    self.assertEqual(len(self.started("pass")), 2, self.kinds())


@test
def test_a_program_that_is_down_is_listed_only_while_it_may_be_brought_back(self):
    """What the status lists (switch_left) is what the button does: a collector ended by setup's ask
    and not back is listed; one whose plugin was turned off since is not (it is not to be started
    from here: said once, counted as done); one never asked to end is not."""
    self.started_up("claude")
    self.note(self.new)
    got = self.run_code(
        f"runs('claude', {self.w(self.new)!r})\nargv = ps.side_argv('claude')[0]\n"
        "left = lambda: [w for w, _, _ in ps.switch_left(pl.record(), ps.helper_now(), 'claude') if w.endswith('收件程式')]\n"
        "out = {'running': left()}\n"
        "running.pop('claude').close()\n"  # ended by itself: nobody asked
        "out['ended'] = [left(), ps.repoint_program('claude', argv)['state']]\n"
        "asked('claude')\n"
        "out['asked'] = [left(), ps.collector_down('claude')]\n"
        "presence = pl.app_presence; pl.app_presence = lambda side, home: 'disabled'\n"
        "off = ps.repoint_program('claude', argv)\n"
        "out['off'] = [left(), off['state'], off.get('why'), ps.refusal_passes(off.get('why') or '')]\n"
        "pl.app_presence = presence\n"
        "import msvcrt\n"
        "move = open(pl.STATE / 'helper-move.lock', 'a+'); msvcrt.locking(move.fileno(), msvcrt.LK_NBLCK, 1)\n"
        "busy = ps.repoint_program('claude', argv)\n"
        "out['busy'] = [busy['state'], ps.refusal_passes(busy.get('why') or '')]\n"
        "print(json.dumps(out))")
    self.assertEqual(got["running"], [])
    self.assertEqual(got["ended"], [[], "not_running"])
    self.assertEqual(got["asked"], [["Claude 的收件程式"], True])
    self.assertEqual(got["off"], [[], "not_running", "外掛關掉了", False])
    self.assertEqual(got["busy"], ["down", True])
    self.assertEqual(self.started(), [])


@test
def test_a_program_that_ends_late_is_brought_back_too(self):
    """Asked to end, it does not let go within the wait, and ends a moment later by itself."""
    self.started_up("claude")
    self.note(self.new)
    got, again = self.run_code(
        f"runs('claude', {self.w(self.old)!r})\n"
        "def late(side):\n    stopped.append(side)\n    asked(side)\n    return False\n"
        "ps.stop_old_collector = late\n"
        "got = ps.do_repoint('claude')\n"
        "running.pop('claude').close()\n"
        "again = ps.do_repoint('claude'); again['stopped'] = list(stopped); print(json.dumps([got, again]))")
    self.assertEqual((got["state"], got["action"]["id"]), ("waiting", "repoint"), got)
    self.assertEqual(dict(got["facts"]["rows"])["Claude 的收件程式"], "已經請它結束，它還沒停下來；再按一次會把它啟動回來")
    self.assertEqual((again["state"], again["stopped"]), ("done", ["claude"]), again)
    self.assertEqual(dict(again["facts"]["rows"])["Claude 的收件程式"], "重新啟動好了，用新的這一份")
    self.assertTrue(pp_same(self.started("pass")[0][0], self.w(self.new)), self.started())


@test
def test_a_program_that_could_not_be_started_again_now_is_not_ended(self):
    """A move of the helper is under way (its lock is held): a start would be refused. Looked at
    before the program is asked to end: it goes on running, with the Python before."""
    self.started_up("claude")
    self.note(self.new)
    got = self.run_code(
        f"runs('claude', {self.w(self.old)!r})\n"
        "import msvcrt\n"
        "move = open(pl.STATE / 'helper-move.lock', 'a+'); msvcrt.locking(move.fileno(), msvcrt.LK_NBLCK, 1)\n"
        "got = ps.do_repoint('claude'); got['stopped'] = stopped\n"
        "got['held'] = ps.lock_held('receiver-claude.lock'); print(json.dumps(got))")
    row = dict(got["facts"]["rows"])["Claude 的收件程式"]
    self.assertEqual((got["state"], got["stopped"], got["held"]), ("waiting", [], True), got)
    self.assertTrue(row.startswith("沒動：現在沒辦法把它啟動回來，所以沒有請它結束（") and "helper-move.lock" in row, row)
    self.assertEqual(self.started(), [])


@test
def test_a_task_that_was_not_moved_keeps_the_programs_from_being_ended(self):
    """The task could not be pointed anew (Windows refuses the create): a program ended now could
    be started again by it with the Python before. Nothing is ended; the task stays listed."""
    self.started_up("claude")
    self.note(self.new)
    self.set_sched(fail=["create"])
    got = self.run_code(f"runs('claude', {self.w(self.old)!r})\n"
                        "got = ps.do_repoint('claude'); got['stopped'] = stopped; print(json.dumps(got))")
    r = dict(got["facts"]["rows"])
    self.assertEqual((got["state"], got["stopped"]), ("waiting", []), got)
    self.assertEqual(r["自動重新啟動的排程"], "沒換成：Windows 不讓建立排程")
    self.assertEqual(r["Claude 的收件程式"], "還沒動：排程還沒換成，先不重新啟動它（不然它可能又用回原本的 Python）")
    self.assertIn("自動重新啟動的排程", [w for w, _ in got["facts"]["left"]], "still listed after a look that did not move it")
    self.set_sched(fail=[])
    got = self.run_code(f"runs('claude', {self.w(self.old)!r})\n"
                        "got = ps.do_repoint('claude'); got['stopped'] = stopped; print(json.dumps(got))")
    self.assertEqual((got["state"], got["stopped"], got["facts"]["left"]), ("done", ["claude"], []), got)


@test
def test_no_second_shortcut_is_ever_made(self):
    """The shortcut is not setup's own at the moment it would be replaced (the owner's file has the
    name): nothing is made under another name, and it is said as it is."""
    self.started_up("claude")
    for link in self.startup().glob("*.lnk"):
        link.write_bytes(b"the owner's own")
    self.note(self.new)
    got = self.run_code("argv = ps.side_argv('claude')[0]\n"
                        "try:\n    ps.write_shortcut('claude', argv, only=True); out = 'made'\n"
                        "except OSError as exc:\n    out = str(exc)\n"
                        "print(json.dumps({'out': out, 'got': ps.repoint_shortcut('claude', argv)}))")
    self.assertEqual((got["got"], self.links()), ("not_ours", ["AI Room Claude (plugin).lnk"]), got)
    self.assertIn("no shortcut of setup's own", got["out"])


@test
def test_no_program_is_ended_when_the_time_is_nearly_up(self):
    self.started_up("claude")
    self.note(self.new)
    got = self.run_code(f"runs('claude', {self.w(self.old)!r})\nps.REPOINT_BUDGET = 0.0\n"
                        "got = ps.do_repoint('claude'); got['stopped'] = stopped; print(json.dumps(got))")
    self.assertEqual((got["state"], got["stopped"]), ("waiting", []), got)
    self.assertEqual(dict(got["facts"]["rows"])["Claude 的收件程式"], "還沒動：這一次的時間快用完了，再按一次接著換")


@test
def test_the_helper_beside_a_collector_has_it_started_again(self):
    """The collector runs with python.txt's Python already; the helper beside it (a process of its
    own) still with the one before: the collector is ended and started again, which ends the helper
    by the same ask and has the new collector bring it back with its own Python."""
    self.started_up("claude")
    self.note(self.new)
    got = self.run_code(f"runs('claude', {self.w(self.new)!r})\nargv = ps.side_argv('claude')[0]\n"
                        "ps.repoint_shortcut('claude', argv); pl.repoint_keep_task(argv[0])\n"  # what starts it again, moved first
                        "a = ps.repoint_program('claude', argv); b = ps.repoint_program('claude', argv, helper=True)\n"
                        "print(json.dumps({'a': a['state'], 'b': b['state'], 'stopped': stopped}))")
    self.assertEqual(got, {"a": "same", "b": "moved", "stopped": ["claude"]})


@test
def test_two_asks_at_once_never_end_both_sides(self):
    """Another ask holds the first side's start lock (it is in the middle of ending and starting that
    side's program): nothing of that side is moved here, and the next side is not ended either."""
    self.started_up("claude", "codex")
    self.note(self.new)
    got = self.run_code(
        f"runs('claude', {self.w(self.old)!r}); runs('codex', {self.w(self.old)!r})\n"
        "import msvcrt\nps.WINDOW_LOCK_WAIT = 1.0\n"
        "other = open(pl.STATE / 'start-claude.lock', 'a+'); msvcrt.locking(other.fileno(), msvcrt.LK_NBLCK, 1)\n"
        "got = ps.do_repoint('codex'); got['stopped'] = stopped; print(json.dumps(got))", "codex")
    r = dict(got["facts"]["rows"])
    self.assertEqual((got["state"], got["stopped"]), ("waiting", []), got)
    self.assertEqual(r["Claude 的開機捷徑"], "另一個「啟動」或「換過去」還在進行，這次沒動")
    self.assertTrue(r["Claude 的收件程式"].startswith("還沒動：它的開機捷徑還沒換成"), r)
    self.assertEqual(r["Codex 的收件程式"], "還沒動：前一邊還沒換好，先不停這一邊")
    self.assertEqual(self.started(), [])


@test
def test_a_start_made_a_moment_ago_is_not_made_twice(self):
    """Ended by the ask, started again, not up yet (the first ask said "pending"): a second ask finds
    its lock free and that start still under way, and starts no second program beside it."""
    self.started_up("claude")
    self.note(self.new)
    got = self.run_code(
        f"runs('claude', {self.w(self.old)!r})\nargv = ps.side_argv('claude')[0]\n"
        "ends('claude')\n"
        "progress = ps.load_progress('claude'); progress.update(started_pid=os.getpid(), started_at=int(time.time()) + 1)\n"
        "progress.pop('started_pending', None); ps.save_progress('claude', progress)\n"
        "a = ps.repoint_program('claude', argv)\n"
        "progress.update(started_at=int(time.time()) - 600); ps.save_progress('claude', progress)\n"
        "ps.repoint_shortcut('claude', argv); pl.repoint_keep_task(argv[0])\n"
        "b = ps.repoint_program('claude', argv)\n"
        "print(json.dumps({'a': a['state'], 'b': b['state']}))")
    self.assertEqual(got, {"a": "pending", "b": "moved"})
    self.assertEqual(len(self.started("pass")), 1, self.kinds())


@test
def test_a_program_that_says_nothing_of_its_python_is_not_ended(self):
    self.started_up("claude")
    self.note(self.new)
    got = self.run_code("take('receiver-claude.lock', 'receiver-claude.json')\n"  # a note from before build 91
                        "got = ps.do_repoint('claude'); got['stopped'] = stopped\n"
                        "got['other'] = ps.runs_other_python(ps.receiver_note('claude')); print(json.dumps(got))")
    self.assertEqual((got["state"], got["stopped"], got["other"]), ("waiting", [], None), got)
    self.assertTrue(dict(got["facts"]["rows"])["Claude 的收件程式"].startswith("看不出它用哪一份 Python"), got)
    self.assertEqual(self.started(), [])


@test
def test_a_program_from_before_this_build_is_started_again_with_the_rest(self):
    """Updated to this build and switched in one go: the program still running is from the build
    before (no Python in its note, its files since replaced). It is ended and started again by the
    same press, not left for a second button on each side."""
    self.started_up("claude")
    self.note(self.new)
    got = self.run_code("take('receiver-claude.lock', 'receiver-claude.json')\n"
                        "running['claude'] = held.pop()\n"
                        "note = pl.read_json(pl.STATE / 'receiver-claude.json', {})\n"
                        "pl.write_json(pl.STATE / 'receiver-claude.json', dict(note, files={'ai_room.py': '0' * 64}))\n"
                        "old = [ps.collector_old('claude', python=False), ps.runs_other_python(ps.receiver_note('claude'))]\n"
                        "got = ps.do_repoint('claude'); got['stopped'], got['old'] = stopped, old; print(json.dumps(got))")
    self.assertEqual((got["old"], got["state"], got["stopped"]), ([True, None], "done", ["claude"]), got)
    self.assertEqual(dict(got["facts"]["rows"])["Claude 的收件程式"], "重新啟動好了，用新的這一份")
    self.assertTrue(pp_same(self.started("pass")[0][0], self.w(self.new)), self.started())


@test
def test_a_program_started_again_under_the_app_is_said_so(self):
    """The task cannot be run and the shell starts nothing: the program is started again by setup
    itself, under the App that runs the command. The answer says so, as `do start` does: it ends
    with that App."""
    self.started_up("claude")
    self.note(self.new)
    self.set_sched(fail=["run"])
    got = self.run_code("runs('claude', %r)\n"
                        "def here(argv, **kw):\n"
                        "    if Path(str(argv[0])).name.lower() == 'explorer.exe':\n"
                        "        _rec('shell', argv)\n"
                        "        class Asked:\n"
                        "            pid = ASKED\n"
                        "        return Asked()\n"
                        "    _rec('setup', argv)\n"
                        "    runs('claude', str(argv[0]))\n"
                        "    return Me()\n"
                        "ps.spawn = here\n"
                        "got = ps.do_repoint('claude'); print(json.dumps(got))" % str(self.old))
    f = got["facts"]
    self.assertEqual((got["state"], f.get("started_by")), ("done", "direct"), got)
    self.assertEqual(dict(f["rows"])["Claude 的收件程式"], "重新啟動好了，用新的這一份")
    self.assertIn("直接啟動", f["started_say"])
    self.assertIn(f["started_say"], got["say"], "in the one sentence a panel shows")
    self.assertTrue(pp_same(self.started("setup")[0][0], self.w(self.new)), self.started())


@test
def test_a_start_again_ends_a_program_on_the_python_before(self):
    """「再啟動一次」 (do start) on its own side does the same for that side: the program that another
    Python runs is ended and started again, though its files are the ones in the shared folder."""
    self.started_up("claude")
    self.note(self.new)
    got = self.run_code(f"runs('claude', {self.w(self.old)!r}); old = [ps.collector_old('claude'), "
                        "ps.collector_old('claude', python=False)]; got = ps.do_start('claude', False); "
                        "got['stopped'], got['old'] = stopped, old; print(json.dumps(got))")
    self.assertEqual((got["old"], got["stopped"]), ([True, False], ["claude"]), got)
    self.assertTrue(pp_same(self.shortcut()["target"], self.w(self.new)), self.shortcut())
    self.assertTrue(pp_same(self.started("pass")[0][0], self.w(self.new)), self.started())


@test
def test_the_command_line_takes_it(self):
    """`plugin_setup.py do repoint --side <side>` as a panel runs it: one JSON answer. On a computer
    where nothing was started under the plugin there is nothing to move, and nothing is made."""
    self.install("claude")
    self.note(self.new)
    r = subprocess.run([kt.PY, "-I", "-B", str(self.built / "claude" / "lib" / "plugin_setup.py"), "do", "repoint",
                        "--side", "claude"], capture_output=True, text=True, encoding="utf-8", env=self.env, timeout=180)
    out = json.loads(r.stdout.strip().splitlines()[-1])
    self.assertEqual((r.returncode, out["state"], out["action"]), (0, "done", None), r.stdout + r.stderr)
    self.assertIn("沒有東西要換", out["say"])
    self.assertEqual(self.links(), [])
    self.assertFalse((self.state / "keep-task.json").exists(), "no ledger is written for a task nobody has")
    # python.txt names a Python that cannot be used: nothing is touched, and it says so
    self.note(self.tmp / "gone" / "python.exe")
    r = subprocess.run([kt.PY, "-I", "-B", str(self.built / "claude" / "lib" / "plugin_setup.py"), "do", "repoint",
                        "--side", "claude"], capture_output=True, text=True, encoding="utf-8", env=self.env, timeout=180)
    out = json.loads(r.stdout.strip().splitlines()[-1])
    self.assertEqual(out["state"], "stuck", r.stdout + r.stderr)
    self.assertIn("都沒有動", out["say"])


@test
def test_the_rooms_own_python_does_not_read_the_owners_settings(self):
    """A Python laid out like the embeddable package, started as the always-on programs are (-B, no
    -I), by python.exe and by pythonw.exe: PYTHONPATH and the user's site-packages are not on
    sys.path. Taken away, its ._pth no longer says so: the test would catch it."""
    marker, script = self.tmp / "owner-packages", self.tmp / "scripts" / "look.py"
    marker.mkdir()
    script.parent.mkdir()
    script.write_text(ISOLATED, "utf-8")
    env = dict(self.env, PYTHONPATH=str(marker), APPDATA=str(self.tmp / "appdata"))

    def look(exe):
        out = self.tmp / f"seen-{exe.parent.name}-{exe.stem}.json"
        r = subprocess.run([str(exe), "-B", str(script), str(out)], env=env, capture_output=True, timeout=60)
        self.assertEqual(r.returncode, 0, (exe, r.stdout, r.stderr))
        return json.loads(out.read_text("utf-8"))

    for exe in (self.new, self.new.with_name("pythonw.exe")):
        seen = look(exe)
        path = [p.lower() for p in seen["path"]]
        self.assertEqual(seen["isolated"], 1, (exe, seen))
        self.assertNotIn(str(marker).lower(), path, exe)
        self.assertFalse([p for p in path if "site-packages" in p], (exe, path))
    bare = self.python("bare")
    for pth in bare.parent.glob("*._pth"):
        pth.unlink()
    seen = subprocess.run([str(bare), "-B", "-c", "import sys; print(sys.flags.isolated)"],
                          env=dict(env, PYTHONHOME=str(pp.BASE)), capture_output=True, text=True, timeout=60)
    self.assertEqual(seen.stdout.strip(), "0", "without its ._pth it is not isolated, and this test tells")


@test
def test_once_switched_the_python_before_can_be_deleted(self):
    """The owner, 12-26:「我如果删除 Anaconda，它应该也要能够跑。」 After the switch nothing that starts
    or runs a program of the room names the Python before: python.txt, both shortcuts, the task and
    its ledger, both running programs. With that Python gone from the disk the status is still the
    finished one, and a start still works."""
    self.started_up("claude", "codex")
    self.note(self.new)
    both = f"runs('claude', {self.w(self.old)!r}); runs('codex', {self.w(self.old)!r}); "
    got = self.run_code(both + "got = ps.do_repoint('claude'); "
                        "got['runs'] = {s: pl.read_json(pl.STATE / f'receiver-{s}.json', {}).get('python') for s in pl.SIDES}; "
                        "got['after'] = ps.switch_left(pl.record(), ps.helper_now()); print(json.dumps(got))")
    self.assertEqual((got["state"], got["after"]), ("done", []), got)
    new = self.w(self.new)
    self.assertEqual((self.room / "python.txt").read_text("ascii").strip(), str(self.new))
    for side in ("claude", "codex"):
        self.assertTrue(pp_same(self.shortcut(side)["target"], new), (side, self.shortcut(side)))
        self.assertTrue(pp_same(got["runs"][side], new), (side, got["runs"]))
    exe = self.ledger()["action"]["exe"]
    self.assertTrue(pp_same(exe, new), self.ledger())
    tasks = self.sched_data()["tasks"]
    self.assertEqual(len(tasks), 1, tasks)
    for xml in tasks.values():
        self.assertIn(exe, xml, "the task runs the Python its ledger names")
        self.assertNotIn(self.old.parent.name, xml)
    shutil.rmtree(self.old.parent)  # the owner deletes his own Python
    self.assertFalse(self.old.exists())
    now = f"runs('claude', {new!r}); runs('codex', {new!r}); ps.status_from = lambda *a: None; "
    for side in ("claude", "codex"):
        st = self.run_code(now + f"print(json.dumps(ps.status({side!r})))", side)
        self.assertEqual((st["state"], st["say"], st["action"]), ("done", "DC 平台設定好了。", None), st)
        self.assertNotIn("python_left", st["facts"])
    self.clear_starts()
    again = self.run_code("print(json.dumps(ps.do_start('claude', False)))")  # the computer was restarted
    self.assertEqual(again["state"], "done", again)
    started = self.started()
    self.assertTrue(started and all(pp_same(argv[0], new) for argv in started), started)


# ── Build 94: what Codex's review of dc5c7a2 found (THE TAKE-OVER, the look after the wait, the role, the helper) ──
SILENT = "已經用新的這一份在跑，還沒看到它收完一輪信；另一邊先不動，等一下再按一次"
OWED = "換 Python 時重新啟動過，還沒看到它收到信"
NOT_RUNNING = "現在沒在跑；下次啟動就用新的"
NEXT_KEPT = "還沒動：前一邊還沒換好，先不停這一邊"
MOVED = "重新啟動好了，用新的這一份"
ASK = ("got = ps.do_repoint({side!r}); got['stopped'] = stopped; got['up'] = sorted(k for k in running if '-' not in k)\n"
       "got['button'] = (got['action'] or {{}}).get('id'); print(json.dumps(got))")


@test
def test_a_side_not_seen_collecting_keeps_the_next_from_being_ended(self):
    """A program that came up on the new Python and holds its lock is not yet one that collects. Until
    its own round is seen, the other side's program, still on the Python before, is the only one
    collecting: it is not ended. The time of the last poll says nothing either way."""
    self.started_up("claude", "codex")
    self.note(self.new)
    old, new = self.w(self.old), self.w(self.new)
    got = self.run_code(f"runs('claude', {old!r}); runs('codex', {old!r})\n"
                        "polls['claude'] = None\n"  # what the pass starts reports no round
                        "for side in ('claude', 'codex'):\n"
                        "    pl.write_json(pl.STATE / f'poll-cursor-{side}.json', {'__last_poll': time.time() - 86400})\n"
                        + ASK.format(side="codex"), "codex")
    r = dict(got["facts"]["rows"])
    self.assertEqual((got["state"], got["button"]), ("waiting", "repoint"), got)
    self.assertEqual((got["stopped"], got["up"]), (["claude"], ["claude", "codex"]), "the other side's program was not asked to end")
    self.assertEqual((r["Claude 的收件程式"], r["Codex 的收件程式"]), (SILENT, NEXT_KEPT))
    # both are still to do, and said so where the button is: the one started again and not seen collecting, too
    self.assertEqual(got["facts"]["left"][0], ["Claude 的收件程式", OWED], got["facts"]["left"])
    self.assertEqual([w for w, _ in got["facts"]["left"]], ["Claude 的收件程式", "Codex 的收件程式"], got["facts"]["left"])
    # asked again while it reports none: nothing is ended, though the time of the last poll is of this moment
    self.clear_starts()
    got = self.run_code(f"runs('claude', {new!r}, None); runs('codex', {old!r})\n"
                        "pl.write_json(pl.STATE / 'poll-cursor-claude.json', {'__last_poll': time.time()})\n"
                        + ASK.format(side="codex"), "codex")
    r = dict(got["facts"]["rows"])
    self.assertEqual((got["state"], got["button"], got["stopped"]), ("waiting", "repoint", []), got)
    self.assertEqual((r["Claude 的收件程式"], r["Codex 的收件程式"]), (SILENT, NEXT_KEPT))
    self.assertEqual(self.started(), [])
    # once its round is there, the next ask goes on to the other side; an error file left from before holds nothing
    got = self.run_code(f"runs('claude', {new!r}); runs('codex', {old!r})\n"
                        "pl.write_json(pl.STATE / 'poll-error-claude.json', {'t': time.time() - 60, 'channels': {MAIN_ID: 'timed out'}})\n"
                        + ASK.format(side="codex"), "codex")
    r = dict(got["facts"]["rows"])
    self.assertEqual((got["state"], got["stopped"]), ("done", ["codex"]), got)
    self.assertEqual((r["Claude 的收件程式"], r["Codex 的收件程式"]), ("本來就是這一份", MOVED))
    self.assertEqual(got["facts"]["left"], [])


@test
def test_a_round_counts_only_when_it_is_this_programs_and_covers_what_the_side_follows_now(self):
    self.started_up("claude")
    self.note(self.new)
    new = self.w(self.new)
    self.registered({"claude": ["main", THREAD]})
    both = f"{{'read': [MAIN_ID, {THREAD!r}]}}"
    cases = [
        ("GOOD", "no"),  # the main channel only: the thread a conversation follows was not read
        (both, "yes"),
        (f"{{'read': [MAIN_ID], 'gone': [{THREAD!r}]}}", "yes"),  # a thread that is gone is not waited for
        (f"{{'read': [MAIN_ID], 'failed': [{THREAD!r}]}}", "failing"),
        (f"{{'read': [{THREAD!r}], 'failed': [MAIN_ID]}}", "failing"),
        (f"{{'read': [{THREAD!r}], 'gone': [MAIN_ID]}}", "failing"),  # the main channel is never left out
        ("{'skipped': 'token'}", "token"),
        ("{'skipped': 'none'}", "no"),  # a round made before the conversation was registered
        ("None", "no"),  # no round yet
        ("OLD", "old"),  # a core that does not report its rounds
        (f"{{'read': [MAIN_ID, {THREAD!r}], 't': time.time() - 3600}}", "no"),  # a round from before this program began
    ]
    code = f"runs('claude', {new!r})\nout = []\n" + "".join(
        f"reports('claude', {round})\nout.append(ps.collected('claude'))\n" for round, _ in cases)
    code += ("pl.write_json(pl.STATE / 'poll-cursor-claude.json', {'__last_poll': time.time()})\n"
             f"reports('claude', {both}, pid=4000000001)\nout.append(ps.collected('claude'))\n"  # another process collects (a waiter)
             f"reports('claude', {both})\n"
             "note = pl.read_json(pl.STATE / 'poller-claude.json', {})\n"
             "pl.write_json(pl.STATE / 'poller-claude.json', dict(note, released=time.time()))\n"
             "out.append(ps.collected('claude'))\n"  # it let go of the poller lock
             f"reports('claude', {both}); running.pop('poller-claude').close(); out.append(ps.collected('claude'))\n"  # nobody holds it
             "print(json.dumps(out))")
    got = self.run_code(code)
    self.assertEqual(got, [want for _, want in cases] + ["no", "no", "no"], got)
    # no conversation of this side registered: no round is made, none is waited for
    self.registered({})
    self.assertEqual(self.run_code(f"runs('claude', {new!r}, None); print(json.dumps(ps.collected('claude')))"), "none")


@test
def test_a_side_whose_token_cannot_be_read_keeps_the_next_from_being_ended(self):
    self.started_up("claude", "codex")
    self.note(self.new)
    old = self.w(self.old)
    got = self.run_code(f"runs('claude', {old!r}); runs('codex', {old!r})\npolls['claude'] = {{'skipped': 'token'}}\n"
                        + ASK.format(side="claude"))
    r = dict(got["facts"]["rows"])
    self.assertEqual((got["state"], got["button"], got["stopped"]), ("waiting", "repoint", ["claude"]), got)
    self.assertIn("金鑰讀不出來，收不到信；另一邊先不動", r["Claude 的收件程式"])
    self.assertIn("Claude 的設定面板（/dcroom-setup）的第 4 步", r["Claude 的收件程式"])
    self.assertEqual(r["Codex 的收件程式"], NEXT_KEPT)


@test
def test_a_side_with_no_conversation_registered_is_said_so_and_holds_nothing(self):
    self.started_up("claude", "codex")
    self.registered({"codex": ["main"]})
    self.note(self.new)
    old = self.w(self.old)
    got = self.run_code(f"runs('claude', {old!r}); runs('codex', {old!r})\npolls['claude'] = None\n" + ASK.format(side="claude"))
    r = dict(got["facts"]["rows"])
    self.assertEqual((got["state"], got["stopped"]), ("done", ["claude", "codex"]), got)
    self.assertEqual(r["Claude 的收件程式"], MOVED + "（這一邊沒有登記的對話，現在沒有信要收）")
    self.assertEqual(r["Codex 的收件程式"], MOVED)


@test
def test_a_collector_that_reports_no_rounds_is_started_again_only_when_its_files_are_old(self):
    self.started_up("claude")
    self.note(self.new)
    new = self.w(self.new)
    ask = ("argv = ps.side_argv('claude')[0]\n"
           "ps.repoint_shortcut('claude', argv); pl.repoint_keep_task(argv[0])\n"  # what starts it again, moved first
           "got = ps.repoint_program('claude', argv); print(json.dumps([got, stopped]))")
    got, stopped = self.run_code(f"runs('claude', {new!r}, OLD)\n" + ask)
    self.assertEqual((got, stopped), ({"state": "silent", "why": "old"}, []), "its files are the ones installed: not ended, said")
    # the only side of this computer: the row says so without a word of another side
    one = self.run_code(f"runs('claude', {new!r}, None)\n" + ASK.format(side="claude"))
    self.assertEqual((one["state"], one["button"], one["stopped"]), ("waiting", "repoint", []), one)
    self.assertEqual(dict(one["facts"]["rows"])["Claude 的收件程式"], "已經用新的這一份在跑，還沒看到它收完一輪信；等一下再按一次")
    got, stopped = self.run_code(f"runs('claude', {new!r}, OLD)\n"
                                 "note = pl.read_json(pl.STATE / 'receiver-claude.json', {})\n"
                                 "pl.write_json(pl.STATE / 'receiver-claude.json', dict(note, files={'ai_room.py': '0' * 64}))\n" + ask)
    self.assertEqual((got["state"], got.get("collects"), stopped), ("moved", "yes", ["claude"]), got)


@test
def test_what_changed_while_the_pass_was_waited_for_ends_nothing(self):
    """Up to 15 seconds pass between the first look at a running program and the ask to end it (a
    pass of the task is let end). What that look found is looked at again right before the ask."""
    self.started_up("claude", "codex")
    self.note(self.new)
    old, third = self.w(self.old), self.python("third-python")
    wait = ("real_wait, changed = ps.wait_for, []\n"
            "def wait(fn, limit, *a, **kw):\n"
            "    done = real_wait(fn, limit, *a, **kw)\n"
            "    if limit == ps.PASS_WAIT and not changed:\n"
            "        changed.append(1)\n"
            "        change()\n"
            "    return done\n"
            "ps.wait_for = wait\n")
    changes = {
        # the plugin was switched off in its App (Codex's review): it could not be started again
        "off": ("orig = pl.app_presence\ndef change():\n"
                "    pl.app_presence = lambda side, home: 'disabled' if side == 'claude' else orig(side, home)\n",
                "沒動：現在沒辦法把它啟動回來，所以沒有請它結束"),
        # python.txt names yet another Python: what would be started is not what was looked at
        "python": (f"def change():\n    (pl.ROOM / 'python.txt').write_text({str(third)!r} + chr(10), 'ascii')\n",
                   "沒動：等排程檢查的那幾秒裡，這一邊的收件程式、Python 或設定變了，所以沒有請它結束；再按一次會重新看"),
        # another process holds the lock now (it ended and something started it again)
        "program": ("def change():\n    note = pl.read_json(pl.STATE / 'receiver-claude.json', {})\n"
                    "    pl.write_json(pl.STATE / 'receiver-claude.json', dict(note, pid=os.getppid()))\n",
                    "沒動：等排程檢查的那幾秒裡，這一邊的收件程式、Python 或設定變了，所以沒有請它結束；再按一次會重新看"),
    }
    for name, (change, said) in changes.items():
        with self.subTest(name):
            self.note(self.new)
            self.clear_starts()
            got = self.run_code(f"runs('claude', {old!r}); runs('codex', {old!r})\n" + change + wait + ASK.format(side="codex"), "codex")
            r = dict(got["facts"]["rows"])
            self.assertEqual((got["state"], got["button"]), ("waiting", "repoint"), got)
            self.assertNotIn("claude", got["stopped"], "not ended on what was read before the wait")
            self.assertIn("claude", got["up"])
            self.assertTrue(r["Claude 的收件程式"].startswith(said), r["Claude 的收件程式"])
            self.assertFalse(any("claude" in " ".join(argv).lower() and "codex" not in " ".join(argv).lower()
                                 for argv in self.started("pass")), self.started())
            if name != "off":  # what this ask read at its start no longer holds: the other side is not ended on it either
                self.assertEqual((got["stopped"], r["Codex 的收件程式"]), ([], "還沒動：前一邊還沒換好，先不停這一邊"), got)


@test
def test_a_round_too_old_or_a_registry_not_whole_is_no_take_over(self):
    """Codex's review of f601a8a. A collector that began an hour ago and last read fifty minutes ago
    says nothing of now (one looks every 4 to 30 seconds). A registry half written, or not of the
    shape the core writes, is not "nobody is registered": what this side has to read cannot be told."""
    self.started_up("claude")
    self.note(self.new)
    new = self.w(self.new)
    self.registered({"claude": ["main"]})
    code = (f"runs('claude', {new!r})\nout = []\n"
            "note = pl.read_json(pl.STATE / 'receiver-claude.json', {})\n"
            "pl.write_json(pl.STATE / 'receiver-claude.json', dict(note, started=time.time() - 3600))\n"
            "for age in (3000, ps.ROUND_FRESH + 5, ps.ROUND_FRESH - 30, 0):\n"
            "    reports('claude', {'read': [MAIN_ID], 't': time.time() - age}); out.append(ps.collected('claude'))\n"
            "registry = pl.ROOM / 'registry.json'\nwhole = registry.read_text('utf-8')\n"
            "for text in (whole[:len(whole) // 2], '[]', json.dumps({'version': 1}), json.dumps({'sessions': {}}),\n"
            "             json.dumps({'sessions': ['x']})):\n"
            "    registry.write_text(text, 'utf-8')\n"
            "    reports('claude'); out.append(ps.collected('claude'))\n"
            "    reports('claude', None); out.append(ps.collected('claude'))\n"  # with no round made: still not "none"
            # an entry that names no side, or no conversation, may be this side's (Codex's review of a4edc78)
            "entry = json.loads(whole)['sessions'][0]\n"
            # nor one whose side is not one of the two exactly, whose conversation has blanks around it,
            # or whose threads are no list (Codex's review of 08b8805): told by what a registration writes
            "for bad in ({k: v for k, v in entry.items() if k != 'side'}, {}, dict(entry, side=''), dict(entry, session=None),\n"
            "            dict(entry, side=' '), dict(entry, side='claude '), dict(entry, side='Claude'), dict(entry, side=['claude']),\n"
            "            dict(entry, session='  '), dict(entry, session=entry['session'] + ' '), dict(entry, threads='main'),\n"
            # nor one the core does not take for an entry (build 110: it holds the whole registry back then)
            "            {k: v for k, v in entry.items() if k != 'label'}, dict(entry, threads=[5]), dict(entry, aliases=[1])):\n"
            "    registry.write_text(json.dumps({'version': 1, 'sessions': [bad]}), 'utf-8')\n"
            "    reports('claude'); out.append(ps.collected('claude'))\n"
            "    reports('claude', None); out.append(ps.collected('claude'))\n"
            "registry.write_text(whole, 'utf-8'); reports('claude'); out.append(ps.collected('claude'))\n"
            # a round dated after now (the clock was set back): not a round of now either
            "reports('claude', {'read': [MAIN_ID], 't': time.time() + 600}); out.append(ps.collected('claude'))\n"
            "registry.unlink(); reports('claude', None); out.append(ps.collected('claude'))\n"  # no registry: nobody joined yet
            "print(json.dumps(out))")
    got = self.run_code(code)
    # a registry that cannot be read or is not whole: "no"; an entry that no registration writes: "entry"
    self.assertEqual(got, ["no", "no", "yes", "yes"] + ["no", "no"] * 4 + ["entry", "entry"] * 15
                     + ["yes", "no", "none"], got)


@test
def test_an_entry_put_on_with_a_blank_is_said_and_taking_it_off_lets_the_ask_go_on(self):
    """Codex's review of cf364ea: join-room took an id pasted with a blank after it. With such an
    entry on the registry the ask waited, said only to try again, and no try mended it. The row says
    which entry and what to do; the registry is left as it is; once the entry is off, the ask goes on."""
    self.started_up("claude", "codex")
    self.registered({"claude": ["main"], "codex": ["main"]})
    path = self.room / "registry.json"
    whole = path.read_bytes()
    data = json.loads(whole)
    mine = next(e for e in data["sessions"] if e["side"] == "claude")
    data["sessions"].append(dict(mine, session=mine["session"] + " ", label="Claude-貼錯"))
    path.write_text(json.dumps(data, ensure_ascii=False), "utf-8")
    before = path.read_bytes()
    self.note(self.new)
    old, new = self.w(self.old), self.w(self.new)
    got = self.run_code(f"runs('claude', {new!r}); runs('codex', {old!r})\n" + ASK.format(side="codex"), "codex")
    r = dict(got["facts"]["rows"])
    self.assertEqual((got["state"], got["button"], got["stopped"]), ("waiting", "repoint", []), got)
    self.assertEqual(r["Claude 的收件程式"],
                     "已經用新的這一份在跑，但名冊上有登記的資料不完整（多半是加入時對話編號多帶了空白），"
                     "看不出是哪一邊的對話；另一邊先不動，請 AI 用名冊檔裡一模一樣的編號執行 leave-room 把它移掉、"
                     "再讓那個對話重新加入，然後再按一次（是名冊上的 [Claude-貼錯]）")
    self.assertEqual(r["Codex 的收件程式"], NEXT_KEPT)
    self.assertEqual(path.read_bytes(), before)
    path.write_bytes(whole)  # the entry taken off (leave-room, by its id as written)
    self.clear_starts()
    got = self.run_code(f"runs('claude', {new!r}); runs('codex', {old!r})\n" + ASK.format(side="codex"), "codex")
    self.assertEqual((got["state"], got["stopped"]), ("done", ["codex"]), got)


@test
def test_a_side_whose_last_round_is_old_keeps_the_next_from_being_ended(self):
    """Codex's review of f601a8a, through `do repoint`: Claude's collector is on the new Python since an
    hour, its last good round fifty minutes old. Codex's, on the Python before, is not ended on that."""
    self.started_up("claude", "codex")
    self.note(self.new)
    old, new = self.w(self.old), self.w(self.new)
    aged = ("note = pl.read_json(pl.STATE / 'receiver-claude.json', {})\n"
            "pl.write_json(pl.STATE / 'receiver-claude.json', dict(note, started=time.time() - 3600))\n"
            "reports('claude', {'read': [MAIN_ID], 't': time.time() - 3000})\n")
    got = self.run_code(f"runs('claude', {new!r}); runs('codex', {old!r})\n" + aged + ASK.format(side="codex"), "codex")
    r = dict(got["facts"]["rows"])
    self.assertEqual((got["state"], got["button"], got["stopped"]), ("waiting", "repoint", []), got)
    self.assertEqual((r["Claude 的收件程式"], r["Codex 的收件程式"]), (SILENT, NEXT_KEPT))
    self.assertEqual(self.started(), [])
    # a registry half written at that moment: the same, though Claude's round is of this moment
    self.clear_starts()
    got = self.run_code(f"runs('claude', {new!r}); runs('codex', {old!r})\n"
                        "registry = pl.ROOM / 'registry.json'\nwhole = registry.read_text('utf-8')\n"
                        "registry.write_text(whole[:len(whole) // 2], 'utf-8')\n" + ASK.format(side="codex"), "codex")
    r = dict(got["facts"]["rows"])
    self.assertEqual((got["state"], got["button"], got["stopped"]), ("waiting", "repoint", []), got)
    self.assertEqual((r["Claude 的收件程式"], r["Codex 的收件程式"]), (SILENT, NEXT_KEPT))


@test
def test_a_thread_the_bot_may_not_read_is_named_and_nobody_is_taken_out_of_it(self):
    """Codex's review of a4edc78: the row says which thread the round could not read and that the ask
    goes on once the Bot may read it again; the registry is left as it is."""
    self.started_up("claude", "codex")
    self.registered({"claude": ["main", THREAD], "codex": ["main"]})
    self.note(self.new)
    old, new = self.w(self.old), self.w(self.new)
    before = (self.room / "registry.json").read_bytes()
    refused = f"{{'read': [MAIN_ID], 'failed': [{THREAD!r}]}}"
    got = self.run_code(f"runs('claude', {new!r}, {refused}); runs('codex', {old!r})\n" + ASK.format(side="codex"), "codex")
    r = dict(got["facts"]["rows"])
    self.assertEqual((got["state"], got["button"], got["stopped"]), ("waiting", "repoint", []), got)
    self.assertEqual(r["Claude 的收件程式"],
                     "已經用新的這一份在跑，但它這一輪讀不到 Discord（網路不通，或機器人進不了頻道）；另一邊先不動，等一下再按一次"
                     f"（讀不到的是編號 {THREAD} 的串；是機器人被擋在外面的話，把它的權限加回去之後再按一次，不用讓對話退出那個串）")
    self.assertEqual(r["Codex 的收件程式"], NEXT_KEPT)
    self.assertEqual((self.room / "registry.json").read_bytes(), before)
    # the Bot may read it again: the next round reads it, and the ask goes on to the other side
    self.clear_starts()
    read = f"{{'read': [MAIN_ID, {THREAD!r}]}}"
    got = self.run_code(f"runs('claude', {new!r}, {read}); runs('codex', {old!r})\n" + ASK.format(side="codex"), "codex")
    self.assertEqual((got["state"], got["stopped"]), ("done", ["codex"]), got)
    self.assertEqual((self.room / "registry.json").read_bytes(), before)


@test
def test_a_side_that_cannot_be_started_again_holds_the_next_unless_it_is_seen_collecting(self):
    """A program that could not be started again is left running (`blocked`). Left running and seen
    collecting, the next side moves as before; not seen collecting, the next may be the only one that
    collects, and it is not ended (Codex's review of f601a8a)."""
    self.started_up("claude", "codex")
    self.note(self.new)
    old = self.w(self.old)
    off = ("orig = pl.app_presence\n"
           "pl.app_presence = lambda side, home: 'disabled' if side == 'claude' else orig(side, home)\n")
    left = "沒動：現在沒辦法把它啟動回來，所以沒有請它結束"
    got = self.run_code(f"runs('claude', {old!r}); runs('codex', {old!r})\n" + off + ASK.format(side="codex"), "codex")
    r = dict(got["facts"]["rows"])
    self.assertTrue(r["Claude 的收件程式"].startswith(left), r["Claude 的收件程式"])
    self.assertEqual((got["stopped"], r["Codex 的收件程式"]), (["codex"], MOVED), got)
    self.note(self.new)
    self.clear_starts()
    got = self.run_code(f"runs('claude', {old!r}, None); runs('codex', {old!r})\n" + off + ASK.format(side="codex"), "codex")
    r = dict(got["facts"]["rows"])
    self.assertTrue(r["Claude 的收件程式"].startswith(left), r["Claude 的收件程式"])
    self.assertEqual((got["state"], got["button"]), ("waiting", "repoint"), got)
    self.assertEqual((got["stopped"], r["Codex 的收件程式"]), ([], NEXT_KEPT), got)
    self.assertEqual(self.started(), [])


@test
def test_the_switch_never_changes_which_program_a_shortcut_starts(self):
    """Which of the two the Claude side's shortcut starts (the helper that also collects, the plain
    collector) is the owner's choice at step 8. THE SWITCH moves the Python only."""
    self.started_up("claude")
    self.config(manage_roles="claude")
    helper = "ai_room_manager.py"

    def switched(progress, with_helper):
        self.note(self.old)
        self.run_code("p = ps.load_progress('claude')\n" + progress + "ps.save_progress('claude', p)\n"
                      f"ps.write_shortcut('claude', ps.collector_argv('claude', {with_helper!r}))")
        before = self.shortcut()
        self.assertEqual((helper in before["args"], pp_same(before["target"], self.w(self.old))), (with_helper, True), before)
        self.note(self.new)
        got = self.run_code("got = ps.do_repoint('claude'); print(json.dumps(got))")
        self.assertEqual(dict(got["facts"]["rows"])["Claude 的開機捷徑"], "換好了", got)
        after = self.shortcut()
        self.assertTrue(pp_same(after["target"], self.w(self.new)), after)
        return helper in after["args"]

    # the progress no longer says (Codex's review): step 8's own default, config.json, says it runs here
    self.assertIs(switched("p.pop('manager', None)\n", True), True)
    # the progress says the plain collector while the shortcut starts the helper: it goes on starting the helper
    self.assertIs(switched("p['manager'] = False\n", True), True)
    # and the other way round: it goes on starting the plain collector
    self.assertIs(switched("p['manager'] = True\n", False), False)
    self.assertEqual(len(self.links()), 1, "one shortcut, never a second")


@test
def test_a_helper_not_seen_on_the_new_python_is_never_said_done(self):
    """The helper as a process of its own (the Codex side's) follows its collector: it is brought back
    by the collector started again, within five minutes. Until it is seen on the new Python the answer
    is not "done"; and a collector started a moment ago is not ended a second time for it."""
    self.started_up("codex")
    self.note(self.new)
    new = self.w(self.new)
    helper = ("ps.helper_apart = lambda now: True\n"
              "ps.helper_now = lambda: dict(side='codex', chosen='codex', running=True, connected=True, beat_age=1)\n"
              "ps.helper_behind = lambda now: None\n"
              f"ps.helper_note = lambda: dict(side='codex', python={self.w(self.old)!r}, beat=0)\n")
    got = self.run_code(f"runs('codex', {new!r})\n" + helper + ASK.format(side="codex"), "codex")
    r = dict(got["facts"]["rows"])
    self.assertEqual((got["state"], got["action"], got["stopped"]), ("waiting", None, []), got)
    self.assertIn("這次沒有再重新啟動收件程式", r["常駐小程式"])
    self.assertEqual(r["Codex 的收件程式"], "本來就是這一份")
    self.assertEqual([w for w, _ in got["facts"]["left"]], ["常駐小程式"], "still listed, as the status lists it with its button")
    self.assertEqual(self.started(), [])
    # past the time its collector takes to bring it back: the same ask starts the collector again for it
    got = self.run_code(f"runs('codex', {new!r})\n"
                        "note = pl.read_json(pl.STATE / 'receiver-codex.json', {})\n"
                        "pl.write_json(pl.STATE / 'receiver-codex.json', dict(note, started=time.time() - ps.HELPER_FOLLOWS - 5))\n"
                        + helper + ASK.format(side="codex"), "codex")
    r = dict(got["facts"]["rows"])
    self.assertEqual((got["state"], got["action"], got["stopped"]), ("waiting", None, ["codex"]), got)
    self.assertIn("跟著 Codex 的收件程式一起結束", r["常駐小程式"])
    self.assertEqual(r["Codex 的收件程式"], MOVED)
    st = self.run_code(f"runs('codex', {new!r})\n" + helper + "ps.status_from = lambda *a: None; print(json.dumps(ps.status('codex')))", "codex")
    self.assertEqual((st["state"], st["action"]["id"]), ("done", "repoint"), "the finished status keeps the button while it is listed")
    self.assertEqual([w for w, _ in st["facts"]["python_left"]], ["常駐小程式"])


@test
def test_a_program_the_switch_started_that_is_gone_is_owed_on_the_next_ask_too(self):
    """Build 101 (Codex's review of 9da87fe). Both sides run. The switch ends the first and starts
    it again; the one started ends before its first round (the new Python does not run it, the App
    that started it was closed). On the next ask that side "does not run": it used to be taken for
    one the owner keeps off, the ask went on, ended the other side's program, the only one
    collecting, and said done. What the switch ended or started is its to see collecting, across
    asks: it is started again, and the other side is not ended until then. Once it has collected,
    one that is gone later is the owner's to start: it is not brought back."""
    self.started_up("claude", "codex")
    self.note(self.new)
    old, new = self.w(self.old), self.w(self.new)
    got = self.run_code(f"runs('claude', {old!r}); runs('codex', {old!r})\npolls['claude'] = None\n" + ASK.format(side="codex"), "codex")
    r = dict(got["facts"]["rows"])
    self.assertEqual((got["state"], got["stopped"]), ("waiting", ["claude"]), got)
    self.assertEqual((r["Claude 的收件程式"], r["Codex 的收件程式"]), (SILENT, NEXT_KEPT))
    # the one started is gone, with no round made: nothing holds the Claude side's lock now
    self.clear_starts()
    got = self.run_code(f"runs('codex', {old!r})\npolls['claude'] = None\n"
                        "before = [ps.switch_owes('claude') > 0, ps.ended_by_ask('claude'), ps.owed_left('claude')]\n"
                        "left = [w for w, _, _ in ps.switch_left(pl.record(), ps.helper_now(), 'codex')]\n"
                        "got = ps.do_repoint('codex'); got.update(stopped=stopped, before=before, was_left=left)\n"
                        "got['button'] = (got['action'] or {}).get('id'); print(json.dumps(got))", "codex")
    r = dict(got["facts"]["rows"])
    self.assertEqual(got["before"], [True, 0.0, True], "owed by the switch, though a program was started after the ask to end")
    self.assertEqual(got["was_left"], ["Claude 的收件程式", "Codex 的收件程式"], "listed, so the button is there")
    self.assertEqual((got["state"], got["button"], got["stopped"]), ("waiting", "repoint", []), got)
    self.assertEqual((r["Claude 的收件程式"], r["Codex 的收件程式"]), (SILENT, NEXT_KEPT), "started again, the other side not ended")
    self.assertEqual(len(self.started("pass")), 1, self.started())
    self.assertTrue(pp_same(self.started("pass")[0][0], new), self.started())
    # gone again; this time the one started collects: the ask goes on to the other side
    self.clear_starts()
    got = self.run_code(f"runs('codex', {old!r})\n" + ASK.format(side="codex"), "codex")
    r = dict(got["facts"]["rows"])
    self.assertEqual((got["state"], got["stopped"], got["facts"]["left"]), ("done", ["codex"], []), got)
    self.assertEqual((r["Claude 的收件程式"], r["Codex 的收件程式"]), (MOVED, MOVED))
    # it collected and is gone since (the owner ended it): no longer the switch's, and not brought back
    self.clear_starts()
    got = self.run_code(f"runs('codex', {new!r})\nowes = ps.switch_owes('claude')\n"
                        "got = ps.do_repoint('codex'); got.update(stopped=stopped, owes=owes); print(json.dumps(got))", "codex")
    r = dict(got["facts"]["rows"])
    self.assertEqual((got["owes"], got["state"], got["stopped"], got["facts"]["left"]), (0.0, "done", [], []), got)
    self.assertEqual((r["Claude 的收件程式"], r["Codex 的收件程式"]), (NOT_RUNNING, "本來就是這一份"))
    self.assertEqual(self.started(), [])


@test
def test_a_side_left_as_it_is_holds_the_next_unless_it_is_seen_collecting(self):
    """Build 101 (Codex's review of 9da87fe). The first side's program is left as it is, by a branch
    that used to hold nothing: its lock is held and it has written no note yet (nothing can be told
    of it), or its own shortcut cannot be read this moment (so it is not started again). The other
    side's program was ended all the same, with the first never seen collecting. One rule before
    any side is ended: every side before it is seen collecting, or does not run."""
    self.started_up("claude", "codex")
    self.note(self.new)
    old = self.w(self.old)
    unknown = "看不出它用哪一份 Python（它剛啟動、紀錄還沒寫好，或它的紀錄和鎖檔讀不到），這次沒動"
    got = self.run_code(f"runs('claude', {old!r}, None); runs('codex', {old!r})\n"
                        "(pl.STATE / 'receiver-claude.json').unlink()\n" + ASK.format(side="codex"), "codex")
    r = dict(got["facts"]["rows"])
    self.assertEqual((got["state"], got["button"], got["stopped"]), ("waiting", "repoint", []), got)
    self.assertEqual((r["Claude 的收件程式"], r["Codex 的收件程式"]), (unknown, NEXT_KEPT))
    self.assertEqual(self.started(), [])
    held = ("fn = ps.repoint_shortcut\n"
            "ps.repoint_shortcut = lambda side, *a: 'held' if side == 'claude' else fn(side, *a)\n")
    kept = "還沒動：它的開機捷徑還沒換成，先不重新啟動它（不然它可能又用回原本的 Python）"
    got = self.run_code(f"runs('claude', {old!r}, None); runs('codex', {old!r})\n" + held + ASK.format(side="codex"), "codex")
    r = dict(got["facts"]["rows"])
    self.assertEqual((got["state"], got["stopped"]), ("waiting", []), got)
    self.assertEqual((r["Claude 的收件程式"], r["Codex 的收件程式"]), (kept, NEXT_KEPT))
    # the same, with the first seen collecting as it is: the other side may be ended, another still collects
    got = self.run_code(f"runs('claude', {old!r}); runs('codex', {old!r})\n" + held + ASK.format(side="codex"), "codex")
    r = dict(got["facts"]["rows"])
    self.assertEqual((got["state"], got["stopped"]), ("waiting", ["codex"]), got)
    self.assertEqual((r["Claude 的收件程式"], r["Codex 的收件程式"]), (kept, MOVED))


@test
def test_a_round_that_handed_out_nothing_is_no_take_over(self):
    """Build 101 (Codex's review of 9da87fe). A thread no conversation of this side follows could
    not be read just then: the collector's round read all this side needs and handed out nothing of
    it (it waits for that thread, up to five minutes). The report says "held"; such a round was
    taken for one that collects, and the other side's program was ended. After five minutes the
    round goes on without that thread and no longer says so: the ask goes on."""
    self.started_up("claude", "codex")
    self.note(self.new)
    old, new = self.w(self.old), self.w(self.new)
    waits = {"read": ["$MAIN"], "failed": [THREAD], "held": True}
    code = lambda round: (f"round = json.loads({json.dumps(round)!r}); round['read'] = [MAIN_ID]\n"  # noqa: E731
                          f"runs('claude', {new!r}, round); runs('codex', {old!r})\n" + ASK.format(side="codex"))
    got = self.run_code(code(waits), "codex")
    r = dict(got["facts"]["rows"])
    self.assertEqual((got["state"], got["button"], got["stopped"]), ("waiting", "repoint", []), got)
    self.assertEqual(r["Claude 的收件程式"], "已經用新的這一份在跑，但有頻道或串這一刻連不上，它怕漏掉你在那裡說的「!停」，"
                     "先把這一輪收到的信扣著不發（最多 5 分鐘）；另一邊先不動，等一下再按一次"
                     f"（連不上的是編號 {THREAD} 的串）")
    self.assertEqual(r["Codex 的收件程式"], NEXT_KEPT)
    self.assertEqual(self.started(), [])
    got = self.run_code(code({"read": ["$MAIN"], "failed": [THREAD]}), "codex")
    r = dict(got["facts"]["rows"])
    self.assertEqual((got["state"], got["stopped"]), ("done", ["codex"]), got)
    self.assertEqual((r["Claude 的收件程式"], r["Codex 的收件程式"]), ("本來就是這一份", MOVED))


@test
def test_programs_that_do_not_say_their_python_are_left_and_listed_with_the_button(self):
    """Build 101 (Codex's review of 9da87fe). The shared folder still holds the programs from before
    build 91 and the collectors run those (the plugin's hooks have not run since it was updated):
    their notes name no Python, and their files are the folder's as they are. Nothing can be told of
    them, so neither is ended, the second no more than the first. And the status said nothing was
    left, with no button: they are listed, and the ask says how to get on."""
    self.started_up("claude", "codex")
    self.note(self.new)
    unsaid = ("看不出它用哪一份 Python：它跑的是討論室更新前的程式，不會記下自己用哪一份，這次沒動；"
              "重開 App 讓外掛把討論室的程式更新好，再按一次")
    got = self.run_code("for side in ('claude', 'codex'):\n"
                        "    take(f'receiver-{side}.lock', f'receiver-{side}.json')\n"  # notes as before build 91
                        "    running[side] = held.pop()\n" + ASK.format(side="codex"), "codex")
    r = dict(got["facts"]["rows"])
    self.assertEqual((got["state"], got["button"], got["stopped"]), ("waiting", "repoint", []), got)
    self.assertEqual((r["Claude 的收件程式"], r["Codex 的收件程式"]), (unsaid, NEXT_KEPT))
    left = dict(got["facts"]["left"])
    self.assertEqual(sorted(left), ["Claude 的收件程式", "Codex 的收件程式"], got["facts"]["left"])
    self.assertTrue(all(line.startswith("看不出它用哪一份 Python") for line in left.values()), left)
    self.assertEqual(self.started(), [])
    # one on the Python before whose note says so is not "unsaid": it is listed by what its note says
    got = self.run_code(f"runs('claude', {self.w(self.old)!r})\n"
                        "print(json.dumps([ps.unsaid('claude'), [w for w, _, _ in ps.switch_left(pl.record(), ps.helper_now(), 'claude')]]))")
    self.assertEqual(got, [False, ["Claude 的收件程式"]])


REAL = """
c = ps.core()
c.token_for = lambda side: 'fake'
for name in ('sync_threads', 'roster_view', 'publish_roster', 'sync_roles', '_unread_alerts', '_flush_marks',
             '_bootstrap_control', '_flush_notices', '_read_relays'):
    setattr(c, name, lambda *a, **k: None)
down = {}  # channel -> what reading it raises
def api(token, method, path, *a, **k):
    if path.endswith('/threads/active'):
        return {'threads': [{'id': THREAD, 'parent_id': MAIN_ID}]}
    if method == 'GET' and '/messages' in path and path.split('/')[2] in down:
        raise RuntimeError(down[path.split('/')[2]])
    return []
c.api = api
def places(seen=True):  # where the collector is in each channel; a thread it has not seen yet has no place
    pl.write_json(pl.STATE / 'poll-cursor-claude.json',
                  dict({'__last_poll': time.time() - 60, MAIN_ID: MAIN_ID}, **({THREAD: THREAD} if seen else {})))
registry_held = []  # truthy: another program holds the registry through that round
def real_start(argv, **kw):  # the Claude side's program, once started, makes a round with the core as it is
    side = 'codex' if 'ai_room_codex.py' in ' '.join(map(str, argv)) else 'claude'
    polls[side] = None if side == 'claude' else GOOD
    got = started_by_pass(argv, **kw)
    if side == 'claude':
        with file_held(c.REGISTRY) if registry_held else contextlib.nullcontext():
            c.poll_once('claude')
    return got
pl.keep_start = real_start
def mark():
    return (pl.read_json(pl.STATE / 'poller-claude.json', {}).get('whole') or {}).get('t')
def seen():
    return {'owes': bool(ps.switch_owes('claude')), 'now': ps.collected('claude'),
            'left': [what for what, _, _ in ps.switch_left(pl.record(), ps.helper_now(), 'codex')]}
"""
DENIED = 'Discord 403: {"message": "Missing Access", "code": 50001}'


@test
def test_the_collectors_own_mark_is_said_by_the_rule_the_switch_ends_the_other_side_by(self):
    """Build 102. The core's mark of a whole round and setup's collected() are two programs' words
    for one thing: with real rounds of the core, one is said exactly when the other is "yes"."""
    self.started_up("claude")
    self.note(self.new)
    self.registered({"claude": ["main", THREAD]})
    got = self.run_code(f"THREAD = {THREAD!r}\nruns('claude', {self.w(self.new)!r}, None)\n" + REAL + f"""
out, registry = [], pl.read_json(c.REGISTRY, {{}})
for name, follows, seen_before, broken in (
        ('read', True, True, None),
        ('a thread it follows is closed to the Bot', True, True, {DENIED!r}),
        ('a thread it follows cannot be read just now', True, True, 'timed out'),
        ('a thread it follows is only given its place', True, False, None),
        ('read again', True, True, None),
        ('held back for a thread nobody follows', False, True, 'timed out'),
        ('a thread nobody follows is closed to the Bot', False, True, {DENIED!r}),
        ('no conversation', None, True, None)):
    registry['sessions'][0]['threads'] = ['main', THREAD] if follows else ['main']
    pl.write_json(c.REGISTRY, registry if follows is not None else {{'version': 1, 'sessions': []}})
    places(seen_before)
    down.clear()
    if broken:
        down[THREAD] = broken
    was = mark()
    c.poll_once('claude')
    out.append([name, mark() != was, ps.collected('claude')])
print(json.dumps(out))""")
    self.assertEqual(got, [["read", True, "yes"],
                           ["a thread it follows is closed to the Bot", False, "failing"],
                           ["a thread it follows cannot be read just now", False, "failing"],
                           ["a thread it follows is only given its place", False, "no"],
                           ["read again", True, "yes"],
                           ["held back for a thread nobody follows", False, "held"],
                           ["a thread nobody follows is closed to the Bot", True, "yes"],
                           ["no conversation", True, "none"]])


@test
def test_a_take_over_is_made_once_and_not_undone_by_what_comes_after(self):
    """Build 102 (Codex's review of 9bcd03e, its five cases, with real rounds of the core). Whether
    the switch still has a side's program to see collecting was read off that program's last round:
    (1) a first round that read the main channel and not a thread a conversation follows (closed
    to the Bot, or only given its place) took the debt away, the program ended, and the next ask
    ended the other side's with nobody collecting; (2) after a take-over that was made, a later
    round held back brought the debt back, and the program, ended by the owner, was started again.
    The take-over is said once by the collector and stays; whether it collects now is asked apart."""
    for n, (case, registered, first, later, with_place, owed) in enumerate((
            ("a thread it follows is closed to the Bot, then it ends", True, DENIED, None, True, True),
            ("a thread it follows is only given its place, then it ends", True, None, None, False, True),
            ("held back from its first round on, then it ends", False, "timed out", None, True, True),
            # build 103 (Codex's review of 533a87e): read as "nobody is registered", that round made the mark
            ("the registry cannot be read in its first round, then it ends", False, "registry", None, True, True),
            ("it collected, then the owner ends it", False, None, None, True, False),
            ("it collected, a later round is held back, then the owner ends it", False, None, "timed out", True, False))):
        with self.subTest(case):
            if n:  # each case in a folder of its own
                self.doCleanups()
                self.setUp()
            self.started_up("claude", "codex")
            self.note(self.new)
            old, new = self.w(self.old), self.w(self.new)
            self.registered({"claude": ["main", THREAD] if registered else ["main"], "codex": ["main"]})
            first_ask = self.run_code(f"THREAD = {THREAD!r}\nruns('claude', {old!r}); runs('codex', {old!r})\n" + REAL + f"""
places({with_place})
if {first!r} == 'registry':
    registry_held.append(True)
elif {first!r}:
    down[THREAD] = {first!r}
got = ps.do_repoint('codex')
then = seen()
if {later!r}:
    down[THREAD] = {later!r}
    c.poll_once('claude')
print(json.dumps(dict(state=got['state'], stopped=stopped, then=then, later=seen())))""", "codex")
            taken = ["claude", "codex"] if not owed else ["claude"]
            self.assertEqual((first_ask["state"], first_ask["stopped"], first_ask["then"]["owes"], first_ask["later"]["owes"]),
                             ("waiting" if owed else "done", taken, owed, owed), first_ask)
            if not owed:
                self.assertEqual((first_ask["then"]["left"], first_ask["later"]["left"]), ([], []), "not listed again by a later round")
            # the Claude side's program is gone now (the locks of that process went with it)
            self.clear_starts()
            again = self.run_code(f"THREAD = {THREAD!r}\nruns('codex', {(old if owed else new)!r})\n" + REAL + """
places()
got = ps.do_repoint('codex')
print(json.dumps(dict(state=got['state'], stopped=stopped, rows=rows(got), claude='claude' in running, then=seen())))""", "codex")
            if owed:  # started again and seen collecting this time: only now is the other side's ended
                self.assertEqual((again["state"], again["stopped"], again["claude"], again["then"]["owes"]),
                                 ("done", ["codex"], True, False), again)
            else:  # the owner's own stop is not undone
                self.assertEqual((again["state"], again["stopped"], again["claude"]), ("done", [], False), again)
                self.assertEqual(again["rows"]["Claude 的收件程式"], NOT_RUNNING)


HELD_SAID = "這一邊的設定紀錄這一刻讀不到（檔案正被別的程式開著），這次沒動；等一下再按一次"


@test
def test_a_progress_that_cannot_be_read_this_moment_is_not_a_side_never_switched(self):
    """Build 103 (the same root as Codex's finding in 533a87e, on setup's side). When the switch
    began with a side is kept in that side's progress. load_progress reads a file another program
    holds for a moment as an empty one: "never switched", so a program the switch started and
    never saw collecting read as the owner's to start, and the other side's was ended; and a write
    of that empty progress back took all that was kept. Read for certain: not read now is neither
    "never" nor written over, and nothing is ended or started on it."""
    self.started_up("claude", "codex")
    self.note(self.new)
    old = self.w(self.old)
    self.assertTrue(json.loads((self.state / "setup-claude.json").read_text("utf-8")), "something is kept for the side")
    no_token = "{'skipped': 'token'}"  # it runs and collects nothing: the other side's is not ended
    first = self.run_code(f"runs('claude', {old!r}, {no_token}); runs('codex', {old!r})\npolls['claude'] = {no_token}\n" + """
kept = pl.read_json(ps.progress_path('claude'), {})
# read fails this moment, and a write would go through (the other program lets go in between)
read = Path.read_text
def unread(self, *a, **k):
    if self.name == 'setup-claude.json':
        raise PermissionError(13, 'Permission denied', str(self))
    return read(self, *a, **k)
Path.read_text = unread
try:
    ps.switch_began('claude')
    began = 'written'
except OSError:
    began = 'refused'
Path.read_text = read
same = pl.read_json(ps.progress_path('claude'), {}) == kept
# the file held outright: Claude's program, on the Python before, is not ended on a time that cannot be kept
with file_held(ps.progress_path('claude')):
    got = ps.do_repoint('codex')
out = dict(began=began, same=same, held=[got['state'], rows(got), list(stopped)])
got = ps.do_repoint('codex')  # let go: now it is ended and started again, and collects nothing (no token)
out['after'] = [got['state'], list(stopped), bool(ps.switch_owes('claude'))]
print(json.dumps(out))""", "codex")
    self.assertEqual((first["began"], first["same"]), ("refused", True), "what was kept is not written over unread")
    state, said, stopped = first["held"]
    self.assertEqual((state, said["Claude 的收件程式"], said["Codex 的收件程式"], stopped), ("waiting", HELD_SAID, NEXT_KEPT, []), first)
    self.assertEqual(first["after"], ["waiting", ["claude"], True], first)
    # that Claude program is gone now, never seen collecting: the switch still has it to bring back
    self.clear_starts()
    again = self.run_code(f"runs('codex', {old!r})\n" + """
with file_held(ps.progress_path('claude')):
    owes = ps.switch_owes('claude')
    left = [[what, line] for what, _, line in ps.switch_left(pl.record(), ps.helper_now(), 'codex')]
    got = ps.do_repoint('codex')
out = dict(owes=owes == float('inf'), left=left, held=[got['state'], rows(got), list(stopped), 'claude' in running])
got = ps.do_repoint('codex')  # let go: brought back, seen collecting, and only then the other side's is ended
out['after'] = [got['state'], list(stopped), 'claude' in running, bool(ps.switch_owes('claude'))]
print(json.dumps(out))""", "codex")
    state, said, stopped, up = again["held"]
    self.assertTrue(again["owes"], "not read now is not 'never switched'")
    self.assertIn(["Claude 的收件程式", "設定紀錄這一刻讀不到（檔案正被別的程式開著），看不出這一邊換好了沒"], again["left"],
                  "nor said to be owed: the status says it cannot be read")
    self.assertEqual((state, said["Claude 的收件程式"], said["Codex 的收件程式"], stopped, up),
                     ("waiting", HELD_SAID, NEXT_KEPT, [], False), again)
    self.assertEqual(again["after"], ["done", ["codex"], True, False], again)


def pp_same(a, b):
    """Two paths of one file (a short 8.3 name and the long one are one)."""
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


if __name__ == "__main__":
    unittest.main()
