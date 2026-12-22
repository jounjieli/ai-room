"""Removing one side never takes the helper's file, log or lock the other side still needs (round 2, T3).

Needs it: the other side's install record lists ai_room_manager.py, or the other side is a real 1.9.x
install (it runs its own helper). Reproduced: (a) only Codex set up, with the helper, and the remove
pressed in the Claude plugin (no Claude record); the same with a real 1.9.x Claude next to the Codex
plugin, the 1.9.x side removed first; (b) a 1.9.x Claude running its own helper and the Codex plugin
with the helper on Codex: removing Codex. And the four right cases stay as they are: both plugins,
the helper on either side, removed in either order, end with only config.json.
Offline, isolated folders, nothing started.

    python -m unittest tests.test_helper_kept_for_other -v
"""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_dcroom as d  # noqa: E402

HELPER = "ai_room_manager.py"
LOG = "12-17 17:20:00 helper started\n"


class HelperKeptForOther(unittest.TestCase):
    setUp, tearDown = d.Room.setUp, d.Room.tearDown
    plugin, run_py, setup_cmd, life, install, plan = (d.Room.plugin, d.Room.run_py, d.Room.setup_cmd,
                                                      d.Room.life, d.Room.install, d.Room.plan)

    def old_claude(self):
        """A real 1.9.x Claude side: its installer's record, its skill and its hooks (no plugin record)."""
        (self.room / "installed.json").write_text(json.dumps({"sides": {"claude": {"version": "1.9.10"}}}), "utf-8")
        home = self.tmp / "claude-home"
        (home / "skills" / "discord-ai-room").mkdir(parents=True, exist_ok=True)
        (home / "skills" / "discord-ai-room" / "SKILL.md").write_text("old", "utf-8")
        (home / "settings.json").write_text(json.dumps({"hooks": {"Stop": [{"hooks": [
            {"type": "command", "command": f"python {self.room.as_posix()}/ai_room.py wait"}]}]}}), "utf-8")

    def helper_state(self):
        (self.room / "state" / "manager.log").write_text(LOG, "utf-8")
        (self.room / "state" / "manager.lock").write_text("", "utf-8")

    def remove(self, root, side):
        return json.loads(self.life(root, "uninstall", "--side", side, "--json"))

    def assert_kept(self, rep, *names):
        for name in names:
            path = self.room / name
            self.assertTrue(path.is_file(), f"{name} stays: the other side needs it")
            self.assertIn(str(path), rep.get("for_other") or [], "and is said to be the other side's")
            self.assertNotIn(str(path), rep.get("removed") or [])
            self.assertNotIn(str(path), rep.get("in_use") or [])

    def test_a_remove_pressed_in_claude_with_only_codex_set_up(self):
        roots = self.install(("codex",), helper="codex")
        claude = self.plugin("claude")
        rep = self.remove(claude, "claude")
        self.assert_kept(rep, HELPER)
        self.assertTrue((self.room / "ai_room_codex.py").is_file())

    def test_a_the_1_9_claude_side_removed_first_next_to_codex_with_the_helper(self):
        roots = self.install(("codex",), helper="codex")
        self.old_claude()
        claude = self.plugin("claude")
        rep = self.remove(claude, "claude")
        self.assert_kept(rep, HELPER)

    def test_b_codex_removed_while_a_1_9_claude_runs_its_own_helper(self):
        roots = self.install(("codex",), helper="codex")
        self.old_claude()
        self.helper_state()
        rep = self.remove(roots["codex"], "codex")
        self.assert_kept(rep, HELPER, "state/manager.log", "state/manager.lock")
        saved = self.tmp / "rep.json"
        saved.write_text(json.dumps(rep), "utf-8")
        stays = self.run_py(roots["codex"], "import sys, json; sys.path.insert(0, sys.argv[1]); import plugin_setup as ps; "
                            f"rep = json.loads(open({str(saved)!r}, encoding='utf-8').read()); "
                            "print(json.dumps(ps.removal_rows('codex', rep, None, False)[1], ensure_ascii=False))")
        kept = [v for label, v in stays if "另一邊還在用的常駐小程式檔" in label]
        self.assertIn(str(self.room / HELPER), kept)

    def test_both_plugins_either_helper_either_order_leave_only_config(self):
        for helper in ("claude", "codex"):
            for first in ("claude", "codex"):
                with self.subTest(helper=helper, first=first):
                    d.shutil.rmtree(self.room, ignore_errors=True)
                    roots = self.install(("claude", "codex"), helper=helper)
                    self.helper_state()
                    second = "codex" if first == "claude" else "claude"
                    one = self.remove(roots[first], first)
                    self.assertEqual((self.room / HELPER).is_file(), first != helper, "with its side, as before")
                    self.assertFalse(one.get("for_other"), "never this side's: nothing to say")
                    self.remove(roots[second], second)
                    self.assertEqual(sorted(p.name for p in self.room.iterdir()), ["config.json"])


if __name__ == "__main__":
    unittest.main()
