"""What the old way (1.9.x) left, listed once setup is done (review 12-17, B2).

Step 1 promises that, once the plugin took over, the old way's leftovers are listed and taken only
after the owner says so. That promise is kept by the status: once setup is done, `status` (the panel)
and `room-status` (/dcroom-status, $dcroom-status) list what is left for the side, with the words to
say to the AI (「清掉舊裝法」); and step 1 says exactly that. Offline, isolated folders.

    python -m unittest tests.test_legacy_left -v
"""
import json
import subprocess
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_dcroom as d  # noqa: E402
from test_plugins import PYW, make_links  # noqa: E402

REPO = Path(__file__).resolve().parent.parent


class LegacyLeft(unittest.TestCase):
    setUp, tearDown = d.Room.setUp, d.Room.tearDown
    plugin, run_py, setup_cmd, life, install, plan = (d.Room.plugin, d.Room.run_py, d.Room.setup_cmd,
                                                      d.Room.life, d.Room.install, d.Room.plan)

    def test_once_set_up_the_status_lists_what_the_old_way_left(self):
        roots = self.install(("codex",))
        text = "\n".join([
            "import sys, json; sys.path.insert(0, sys.argv[1]); import plugin_setup as ps",
            "ps.status_from = lambda *a: None  # setup done",
            "out = {}",
            "def look(key):",
            "    s, r = ps.status('codex'), ps.room_status('codex')",
            "    out[key] = {'say': s['say'], 'left': s['facts'].get('legacy_left'), 'rows': dict(r['facts']['rows'])}",
            "look('clean')",
            "skill = ps.pl.APP_HOME['codex'] / 'skills' / 'discord-ai-room'",
            "skill.mkdir(parents=True); (skill / 'SKILL.md').write_text('old', 'utf-8')",
            "look('old')",
            "print(json.dumps(out, ensure_ascii=False))"])
        out = self.run_py(roots["codex"], text)
        self.assertEqual(out["clean"]["say"], "DC 平台設定好了。", "nothing left: as before")
        self.assertIsNone(out["clean"]["left"])
        self.assertNotIn("Codex 舊裝法留下的", out["clean"]["rows"])
        old = out["old"]
        self.assertIn("清掉舊裝法", old["say"])
        self.assertNotIn("舊的說明檔", old["say"], "the list is its own row: not said twice on one screen")
        self.assertIn("舊的說明檔", old["left"][1])
        self.assertEqual(old["left"][0], "Codex 舊裝法留下的")
        self.assertIn("清掉舊裝法", old["rows"]["Codex 舊裝法留下的"])
        self.assertIn(str(self.tmp / "codex-home" / "skills" / "discord-ai-room"), old["rows"]["Codex 舊裝法留下的"])

    # ---- the sign-in shortcut: the old one may not go before the plugin has its own (build 121)

    def handed_over(self):
        """The Codex side set up under the plugin while the old way's program ran: the plugin never made
        a sign-in shortcut of its own, and the old one is the only one."""
        roots = self.install(("codex",))
        manifest = self.tmp / "codex-home" / "plugins" / "cache" / "ai-room" / "discord-ai-room" / "2.0.0" / ".codex-plugin"
        manifest.mkdir(parents=True)
        (manifest / "plugin.json").write_text("{}", "utf-8")
        self.startup = self.tmp / "appdata" / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
        make_links(self.startup, {"AI Room Codex Collector.lnk": (PYW, f'-B "{self.room.as_posix()}/ai_room_codex.py" serve')})
        return roots["codex"]

    def legacy(self, *more):
        """As the guide has the AI run it: the copy in the shared folder."""
        r = subprocess.run([d.PY, "-I", "-B", str(self.room / "plugin_life.py"), "legacy", "--side", "codex", "--json", *more],
                           capture_output=True, text=True, encoding="utf-8", env=self.env, timeout=180)
        self.assertEqual(r.stderr, "", r.stderr)
        return r.returncode, json.loads(r.stdout)

    def links(self):
        return sorted(p.name for p in self.startup.glob("*.lnk"))

    @unittest.skipUnless(sys.platform == "win32", "Windows shortcuts")
    def test_the_old_shortcut_goes_only_after_the_plugins_own_is_in_place(self):
        root = self.handed_over()
        said = next(i for i in self.legacy()[1]["items"] if i["id"] == "shortcut")["what"]
        self.assertIn("現在靠它開機啟動", said)
        rc, rep = self.legacy("--remove", "shortcut", "--dry-run")
        self.assertEqual((rc, self.links()), (0, ["AI Room Codex Collector.lnk"]), "a dry run makes nothing either")
        rc, rep = self.legacy("--remove", "shortcut")
        self.assertEqual((rc, rep["failed"]), (0, []), rep)
        self.assertEqual(self.links(), ["AI Room Codex (plugin).lnk"])
        self.assertTrue((Path(rep["backup"]) / "AI Room Codex Collector.lnk").is_file())
        own = self.run_py(root, "import sys, json; sys.path.insert(0, sys.argv[1]); import plugin_life as pl; "
                                "print(json.dumps(pl.our_shortcut('codex')))")
        self.assertIn("ai_room_codex.py", own["args"])
        self.assertIn("serve", own["args"])
        self.assertEqual(self.legacy()[1]["items"], [], "and the plugin's own is not taken for the old way's")

    @unittest.skipUnless(sys.platform == "win32", "Windows shortcuts")
    def test_when_the_plugins_own_cannot_be_made_the_old_one_stays(self):
        root = self.handed_over()
        (root / "lib" / "plugin_setup.py").rename(root / "lib" / "gone.py")
        rc, rep = self.legacy("--remove", "all")
        self.assertEqual((rc, self.links()), (1, ["AI Room Codex Collector.lnk"]), rep)
        self.assertTrue(any("開機還要靠它，先留著" in f for f in rep["failed"]), rep["failed"])

    @unittest.skipUnless(sys.platform == "win32", "Windows shortcuts")
    def test_one_of_the_plugins_own_that_starts_a_python_that_is_gone_does_not_count(self):
        """Its file is as setup made it, and it starts nothing: made anew first, or the old one stays."""
        root = self.handed_over()
        gone = self.tmp / "py-before" / "pythonw.exe"
        aim = ("import sys, json; sys.path.insert(0, sys.argv[1]); import plugin_setup as ps, plugin_life as pl; "
               "argv = ps.side_argv('codex')[0]; "
               f"print(json.dumps([ps.write_shortcut('codex', [{str(gone)!r}] + argv[1:]), bool(pl.our_shortcut('codex'))]))")
        self.assertEqual(self.run_py(root, aim), [True, True], "setup's own, by its fingerprint")
        said = next(i for i in self.legacy()[1]["items"] if i["id"] == "shortcut")["what"]
        self.assertIn("現在靠它開機啟動", said)

        note = self.room / "python.txt"  # no Python to make it anew for: the old one is all there is
        noted = note.read_bytes()
        note.write_text(str(self.tmp / "nowhere" / "python.exe"), "ascii")
        rc, rep = self.legacy("--remove", "shortcut")
        self.assertEqual((rc, self.links()), (1, ["AI Room Codex (plugin).lnk", "AI Room Codex Collector.lnk"]), rep)
        self.assertTrue(any("現在不能用" in f and "先留著" in f for f in rep["failed"]), rep["failed"])

        note.write_bytes(noted)
        rc, rep = self.legacy("--remove", "shortcut")
        self.assertEqual((rc, rep["failed"], self.links()), (0, [], ["AI Room Codex (plugin).lnk"]))
        target = self.run_py(root, "import sys, json; sys.path.insert(0, sys.argv[1]); import plugin_life as pl; "
                                   "print(json.dumps(pl.our_shortcut('codex')['target']))")
        self.assertTrue(Path(target).is_file() and "py-before" not in target, target)

    @unittest.skipUnless(sys.platform == "win32", "Windows shortcuts")
    def test_a_shortcut_changed_while_ours_is_made_stays_where_it_is(self):
        """After the list, before the old one is moved: the owner points the old file at something of
        their own, or the plugin's own one is changed. Either way nothing is moved, and it is said."""
        root = self.handed_over()
        old, own = self.startup / "AI Room Codex Collector.lnk", self.startup / "AI Room Codex (plugin).lnk"
        his = self.tmp / "his"
        make_links(his, {"other.lnk": (PYW, "--version"),
                         "same.lnk": (PYW, f'-B "{self.room.as_posix()}/ai_room_codex.py" serve --quiet')})
        first = old.read_bytes()
        run = ("import sys, json, shutil; sys.path.insert(0, sys.argv[1]); import plugin_life as pl; made = pl.own_shortcut; "
               "plan = json.load(sys.stdin)\n"
               "move, busy = shutil.move, []\n"
               "def then(side):\n    said = made(side); shutil.copyfile(*plan['copy']); return said\n"
               "def held(*a):\n"  # the first try finds the file held by another program, and what changes changes then
               "    if busy: return move(*a)\n"
               "    busy.append(1); plan['copy'] and shutil.copyfile(*plan['copy']); raise PermissionError(13, 'held')\n"
               "if plan['held']: shutil.move = held\n"
               "else: pl.own_shortcut = then\n"
               "print(json.dumps(pl.legacy('codex', ['shortcut'])))")
        for swap, over, why in ((his / "other.lnk", old, "在清的途中變了"), (his / "same.lnk", old, "在清的途中變了"),
                                (his / "other.lnk", own, "外掛自己的開機捷徑剛才變了")):
            for held in (False, True):
                with self.subTest(swap=swap.name, over=over.name, held=held):
                    own.unlink(missing_ok=True)  # the one changed in the case before is the owner's: ours would take "… 2"
                    old.write_bytes(first)
                    rep = self.run_py(root, run, {"copy": [str(swap), str(over)], "held": held})
                    self.assertEqual((rep["removed"], len(rep["failed"])), ([], 1), rep)
                    self.assertIn(why, rep["failed"][0])
                    self.assertEqual(old.read_bytes(), swap.read_bytes() if over == old else first)
        old.write_bytes(first)  # held for a moment and nothing changed: the next try takes it
        rep = self.run_py(root, run, {"copy": None, "held": True})
        self.assertEqual((rep["removed"], rep["failed"]), ([str(old)], []), rep)

    @unittest.skipUnless(sys.platform == "win32", "Windows shortcuts")
    def test_it_waits_for_a_move_of_the_helper(self):
        """A move changes which program the Claude side starts at sign-in, in its own lock."""
        import msvcrt
        root = self.handed_over()
        with open(self.room / "state" / "helper-move.lock", "a+") as lock:
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            run = subprocess.Popen([d.PY, "-I", "-B", str(root / "lib" / "plugin_setup.py"), "do", "shortcut", "--side", "codex"],
                                   stdout=subprocess.PIPE, text=True, encoding="utf-8", env=self.env)
            with self.assertRaises(subprocess.TimeoutExpired):
                run.wait(5)
            self.assertEqual(self.links(), ["AI Room Codex Collector.lnk"])
        out = json.loads(run.communicate(timeout=60)[0])
        self.assertEqual((out["state"], self.links()), ("done", ["AI Room Codex (plugin).lnk", "AI Room Codex Collector.lnk"]), out)

    @unittest.skipUnless(sys.platform == "win32", "Windows shortcuts")
    def test_a_removal_that_ends_first_leaves_no_shortcut_behind(self):
        """`do shortcut` begins while a removal has the install lock; that ends with this side gone."""
        import msvcrt
        root = self.handed_over()

        def held(name):
            with open(self.room / "state" / name, "a+") as f:
                try:
                    msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                except OSError:
                    return True
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
                return False
        with open(self.room / "state" / "install.lock", "a+") as lock:
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            run = subprocess.Popen([d.PY, "-I", "-B", str(root / "lib" / "plugin_setup.py"), "do", "shortcut", "--side", "codex"],
                                   stdout=subprocess.PIPE, text=True, encoding="utf-8", env=self.env)
            until = time.time() + 60
            while run.poll() is None and not held("start-codex.lock") and time.time() < until:
                time.sleep(0.05)
            record = json.loads((self.room / "plugins.json").read_text("utf-8"))
            record["sides"].pop("codex")
            (self.room / "plugins.json").write_text(json.dumps(record), "utf-8")
        out = json.loads(run.communicate(timeout=60)[0])
        self.assertEqual((out["state"], self.links()), ("stuck", ["AI Room Codex Collector.lnk"]), out)

    @unittest.skipUnless(sys.platform == "win32", "Windows shortcuts")
    def test_with_the_plugins_own_there_the_list_says_the_old_one_is_not_needed(self):
        root = self.handed_over()
        self.assertEqual(self.setup_cmd(root, "do", "shortcut", "--side", "codex")["state"], "done")
        self.assertEqual(self.links(), ["AI Room Codex (plugin).lnk", "AI Room Codex Collector.lnk"])
        said = next(i for i in self.legacy()[1]["items"] if i["id"] == "shortcut")["what"]
        self.assertIn("外掛已經有自己的", said)
        self.assertEqual(self.setup_cmd(root, "do", "shortcut", "--side", "codex")["facts"]["made"], False, "there: left alone")

    def test_step_one_says_what_really_happens(self):
        text = (REPO / "plugin" / "plugin_setup.py").read_text("utf-8")
        self.assertNotIn("等外掛真的接手後，再把這些列給你看", text, "nothing ever did that")
        self.assertIn("跟 AI 說「清掉舊裝法」", text)
        for skill in ("claude/skill/discord-ai-room/SKILL.md", "codex/skill/dcroom-status/SKILL.md"):
            body = (REPO / skill).read_text("utf-8")
            tail = body[body.rindex("## "):]
            self.assertTrue(tail.startswith("## 清掉舊裝法"), skill)
            self.assertIn("legacy --side", tail)
            self.assertIn("--remove", tail)
            self.assertIn("說好", tail)
            # Round 2, T4: the words are in the description, so a new conversation loads the skill
            line = next(x for x in body.splitlines() if x.startswith("description: "))
            self.assertRegex(line, r'^description: "[^"]*"$', "one double-quoted line")
            self.assertIn("清掉舊裝法", line, skill)


if __name__ == "__main__":
    unittest.main()
