"""The always-on helper named on a side that was removed (review 12-17, B1), its move lock (B6).

Both sides installed, the helper on one; that side removed with the default choice (the helper stops
with it). config.json still names the removed side: nothing may start a program for that side, the
status says the helper is off and offers it on the side still here, a collector started for the
removed side ends at once holding no lock, and removing the other side tidies everything. Also: the
lock every helper change takes (state/helper-move.lock) is the product's: the last tidy takes it.

Offline, with test_dcroom's fake Discord and stand-ins (no real program is started, no window).

    python -m unittest tests.test_helper_side_gone -v
"""
import json
import os
import subprocess
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_dcroom as d  # noqa: E402


class HelperSideGone(unittest.TestCase):
    setUp, tearDown = d.Room.setUp, d.Room.tearDown
    plugin, run_py, setup_cmd, life, install, plan = (d.Room.plugin, d.Room.run_py, d.Room.setup_cmd,
                                                      d.Room.life, d.Room.install, d.Room.plan)

    def remove_with_default(self, root, side, **more):
        """`side` removed from its own plugin as the owner would: the look, then its confirm (the
        helper's default choice: it stops with its side)."""
        text = d.PRELUDE + "\n".join([
            "helper(plan['gone']); until(lambda: ps.helper_now()['side'] == plan['gone'])",
            "look = ps.do_removal(plan['gone'])",
            "ran = ps.do_removal(plan['gone'], confirm=True, mark=look['action']['args'][-1])",
            # the helper ends as the real one does once its side is removed; then the removal's later
            # try (started in the background in real life, a stand-in here) takes what it held
            "stop.set(); until(lambda: not ps.lock_held('manager.lock'))",
            "pl.later(plan['gone'], retry_for=5.0)",
            "report(look=look, ran=ran)"])
        return self.run_py(root, text, self.plan(gone=side, quiet=side, **more), timeout=400)

    def state_files(self):
        return sorted(str(p.relative_to(self.room / "state")) for p in (self.room / "state").rglob("*") if p.is_file())

    @unittest.skipUnless(os.name == "nt", "the helper is Windows'")
    def test_a_helper_named_on_a_removed_side_is_off_and_nothing_starts_for_that_side(self):
        for gone in ("claude", "codex"):
            with self.subTest(gone=gone):
                d.shutil.rmtree(self.room, ignore_errors=True)
                here = "codex" if gone == "claude" else "claude"
                roots = self.install(("claude", "codex"), helper=gone)
                out = self.remove_with_default(roots[gone], gone)
                self.assertIn(out["ran"]["state"], ("done", "todo"), out["ran"])
                self.assertNotIn(gone, out["files"], "that side was removed")
                # The status and the helper's look on the side still here: off, the old setting named.
                text = d.PRELUDE + "\n".join([
                    "status = ps.room_status(plan['here'])",
                    "look = ps.do_helper(plan['here'], None)",
                    "off = ps.do_helper(plan['here'], 'off')",
                    "report(status=status, look=look, off=off)"])
                seen = self.run_py(roots[here], text, self.plan(here=here))
                rows = dict(seen["status"]["facts"]["rows"])
                self.assertIn("那一邊已經移除", rows["常駐小程式：設定在哪一邊"], rows)
                self.assertIn("Claude" if gone == "claude" else "Codex", rows["常駐小程式：設定在哪一邊"])
                self.assertIn("沒開", seen["look"]["say"], seen["look"])
                self.assertEqual([b["args"][:3] for b in seen["look"]["facts"]["choices"]],
                                 [["manager", "--to", here]], "only turning it on here")
                self.assertEqual(seen["off"]["state"], "done", "off already: nothing to do")
                self.assertEqual(seen["starts"], [], "nothing was started")
                # Turned on here: config.json written as usual, only this side's program started.
                text = d.PRELUDE + "\n".join([
                    "for s in plan['collecting']: collector(s)",
                    "look = ps.do_helper(plan['here'], plan['here'])",
                    "ran = ps.do_helper(plan['here'], plan['here'], True, look['action']['args'][-1])",
                    "report(look=look, ran=ran)"])
                on = self.run_py(roots[here], text, self.plan(here=here, collecting=[here]))
                self.assertEqual(on["ran"]["state"], "done", on["ran"])
                self.assertEqual(on["config"]["manage_roles"], here)
                said = json.dumps(on["ran"], ensure_ascii=False)
                self.assertNotIn("常駐小程式結束了", said, "no word about a side that is gone")
                self.assertFalse(any(gone in " ".join(s[3:]) or (gone == "claude" and "--side" not in s)
                                     for s in on["starts"]), on["starts"])
                # Off again from here, then the last side removed: everything of ours goes.
                text = d.PRELUDE + "\n".join([
                    "helper(plan['here']); until(lambda: ps.helper_now()['side'] == plan['here'])",
                    "look = ps.do_helper(plan['here'], 'off')",
                    "ran = ps.do_helper(plan['here'], 'off', True, look['action']['args'][-1])",
                    "report(ran=ran)"])
                off = self.run_py(roots[here], text, self.plan(here=here))
                self.assertEqual(off["ran"]["state"], "done", off["ran"])
                self.assertFalse(any(gone in " ".join(s[3:]) or (gone == "claude" and "--side" not in s)
                                     for s in off["starts"]), off["starts"])
                self.life(roots[here], "uninstall", "--side", here, "--json")
                self.assertEqual(self.state_files(), [], "the last clean-up took everything of ours")

    @unittest.skipUnless(os.name == "nt", "the helper is Windows'")
    def test_the_move_lock_is_ours_and_the_last_tidy_takes_it(self):
        """B6: after the helper was turned off once, removing both sides leaves nothing in state/, and
        the move lock is never listed as a file the owner may have put there."""
        roots = self.install(("claude", "codex"), helper="claude")
        text = d.PRELUDE + "\n".join([
            "helper('claude'); until(lambda: ps.helper_now()['side'] == 'claude')",
            "look = ps.do_helper('claude', 'off')",
            "ran = ps.do_helper('claude', 'off', True, look['action']['args'][-1])",
            "report(ran=ran)"])
        out = self.run_py(roots["claude"], text, self.plan(quiet="claude"))
        self.assertEqual(out["ran"]["state"], "done", out["ran"])
        self.assertTrue((self.room / "state" / "helper-move.lock").is_file())
        self.life(roots["codex"], "uninstall", "--side", "codex", "--json")
        last = json.loads(self.life(roots["claude"], "uninstall", "--side", "claude", "--json"))
        self.assertIn(str(self.room / "state" / "helper-move.lock"), last["cleared"], "the last tidy took it")
        said = json.dumps(self.run_py(roots["claude"], "import sys, json; sys.path.insert(0, sys.argv[1]); "
                                      "import plugin_setup as ps; print(json.dumps(ps.tidy_row('claude', True)))"),
                          ensure_ascii=False)
        self.assertNotIn("helper-move.lock", said, "never listed as the owner's")
        self.assertNotIn("可能是你放的", said)
        self.assertEqual(self.state_files(), [], "the last clean-up took it")

    @unittest.skipUnless(os.name == "nt", "the helper is Windows'")
    def test_turned_on_here_while_the_removed_sides_helper_still_lets_go(self):
        """Round 2, T2: Claude (it ran the helper) just removed, its helper still holding manager.lock
        for a few seconds. Turning it on at Codex waits for it to let go, then starts there. And when
        the Codex helper truly never comes up, the go-back leaves config.json naming no removed side."""
        for fails in (False, True):
            with self.subTest(fails=fails):
                d.shutil.rmtree(self.room, ignore_errors=True)
                roots = self.install(("claude", "codex"), helper="claude")
                self.life(roots["claude"], "uninstall", "--side", "claude", "--json")
                text = d.PRELUDE + "\n".join([
                    "held = core.try_lock(pl.STATE / 'manager.lock')",  # the removed side's helper, still ending
                    "core.write_json(pl.STATE / 'manager.json', {'side': 'claude', 'pid': os.getpid(), 'beat': time.time()})",
                    "threading.Timer(3.0, held.close).start()",
                    "collector('codex')",
                    "look = ps.do_helper('codex', 'codex')",
                    "ran = ps.do_helper('codex', 'codex', True, look['action']['args'][-1])",
                    "report(ran=ran)"])
                more = {"fail": "codex", "online": 3.0} if fails else {}
                out = self.run_py(roots["codex"], text, self.plan(**more))
                if not fails:
                    self.assertEqual(out["ran"]["state"], "done", out["ran"])
                    self.assertEqual(out["config"]["manage_roles"], "codex")
                    self.assertEqual([s[3:] for s in out["starts"]], [["--side", "codex"]])
                else:
                    self.assertEqual(out["ran"]["state"], "stuck", out["ran"])
                    self.assertNotIn("manage_roles", out["config"], "never left naming the removed side")

    def old_claude(self):
        """A real 1.9.x Claude side next to the Codex plugin: its installer's record, its skill and its
        hooks in Claude's own settings (no plugin record)."""
        self.room.mkdir(parents=True, exist_ok=True)
        (self.room / "installed.json").write_text(json.dumps({"sides": {"claude": {"version": "1.9.10"}}}), "utf-8")
        home = self.tmp / "claude-home"
        (home / "skills" / "discord-ai-room").mkdir(parents=True, exist_ok=True)
        (home / "skills" / "discord-ai-room" / "SKILL.md").write_text("old", "utf-8")
        (home / "settings.json").write_text(json.dumps({"hooks": {"Stop": [{"hooks": [
            {"type": "command", "command": f"python {self.room.as_posix()}/ai_room.py wait"}]}]}}), "utf-8")

    def test_a_1_9_side_next_to_a_plugin_keeps_running_as_today(self):
        """The addendum (12-17): a side on the 1.9.x install (no plugin record) is installed. Its helper
        stays the chosen one, its collector is never judged gone, even beside an old removal note."""
        roots = self.install(("codex",))
        self.old_claude()
        cfg = json.loads((self.room / "config.json").read_text("utf-8"))
        (self.room / "config.json").write_text(json.dumps(dict(cfg, manage_roles="claude")), "utf-8")
        (self.room / "state" / "removed-claude.json").write_text(json.dumps({"when": 1, "at": "x"}), "utf-8")
        text = d.PRELUDE + "\n".join([
            "status = ps.room_status('codex')",
            "look = ps.do_helper('codex', None)",
            "report(status=status, look=look, legacy=pl.side_state(pl.record(), 'claude'),",
            "       chosen=ps.helper_chosen(), gone=core.side_gone('claude'))"])
        out = self.run_py(roots["codex"], text, self.plan())
        self.assertEqual((out["legacy"], out["chosen"], out["gone"]), ("legacy", "claude", False))
        self.assertEqual(dict(out["status"]["facts"]["rows"])["常駐小程式：設定在哪一邊"], "Claude")
        self.assertEqual([b["args"][:3] for b in out["look"]["facts"]["choices"]],
                         [["manager", "--to", "codex"], ["manager", "--to", "off"]], "as today")
        self.assertEqual(out["starts"], [])

    def test_a_record_not_read_whole_never_counts_as_gone(self):
        """Round 2, T1: the side removed once (its note stays), then: the install record half written
        (a side set up again may be on it), or a 1.9.x side whose removal record cannot be read. Each
        is "cannot tell": the collector goes on. Read whole again: gone, as before."""
        roots = self.install(("claude", "codex"))
        self.life(roots["claude"], "uninstall", "--side", "claude", "--json")
        state, record = self.room / "state", self.room / "plugins.json"
        whole = record.read_bytes()
        ask = ("import sys, json; sys.path.insert(0, sys.argv[1]); import ai_room as core; "
               "print(json.dumps(core.side_gone('claude')))")
        self.assertTrue(self.run_py(roots["codex"], ask), "read whole: gone")
        record.write_bytes(whole[: len(whole) // 2])
        self.assertFalse(self.run_py(roots["codex"], ask), "half written: not gone")
        record.write_bytes(whole)
        self.old_claude()  # a real 1.9.x Claude side, its removal record unreadable
        (state / "plugin-pending-claude.json").write_text("{not json", "utf-8")
        self.assertFalse(self.run_py(roots["codex"], ask), "a removal record that cannot be read: not gone")

    def test_a_collector_for_a_side_removed_ends_at_once_and_holds_no_lock(self):
        roots = self.install(("claude", "codex"))
        self.life(roots["claude"], "uninstall", "--side", "claude", "--json")
        state = self.room / "state"
        self.assertTrue((state / "removed-claude.json").is_file())
        start = time.time()
        r = subprocess.run([d.PY, "-I", "-B", str(self.room / "ai_room.py"), "serve", "--side", "claude"],
                           capture_output=True, text=True, encoding="utf-8", env=self.env, timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertLess(time.time() - start, 20, "it ends by itself, at once")
        self.assertFalse((state / "receiver-claude.lock").exists(), "it took no lock")
        self.assertFalse((state / "collector-claude.log").exists(), "nor made its log again")
        # A restart note (setup's) is no removal: the side is still installed and is not judged.
        text = "\n".join([
            "import sys, json; sys.path.insert(0, sys.argv[1]); import ai_room as core",
            "core.write_json(core.STATE / 'removed-codex.json', {'when': 1, 'at': 'x', 'restart': True})",
            "print(json.dumps({s: core.side_gone(s) for s in ('claude', 'codex')}))"])
        self.assertEqual(self.run_py(roots["codex"], text), {"claude": True, "codex": False})


if __name__ == "__main__":
    unittest.main()
