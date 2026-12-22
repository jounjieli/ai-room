"""A 1.9.x Codex side never had the helper: its being there keeps nothing of the helper's (W7, F6).

A real 1.9.x Codex side (its installer's record, its two programs, its skill, its hooks) next to the
Claude plugin that runs the helper. The Claude plugin is removed: the helper's file, log and lock are
the Claude side's and go with it. Kept "for the other side", the file alone was again a sign of a
1.9.x Claude side once the removal's record had closed, config.json still named Claude for the
helper, and the Codex side, later the plugin, was told the helper already ran on Claude.
The other way round stays: a 1.9.x Claude side runs its own helper, so removing the Codex plugin next
to it keeps the three (tests.test_helper_kept_for_other, and one case here).
Offline, isolated folders, nothing started.

    python -m unittest tests.test_helper_not_kept_for_old_codex -v
"""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_dcroom as d  # noqa: E402

HELPER = "ai_room_manager.py"
THREE = (HELPER, "state/manager.log", "state/manager.lock")
LOOK = ("import sys, json; sys.path.insert(0, sys.argv[1]); import plugin_setup as ps; pl = ps.pl; "
        "rec = pl.record(); "
        "print(json.dumps({'signs': pl.legacy_signs('claude'), 'claude': pl.side_state(rec, 'claude'), "
        "'codex': pl.side_state(rec, 'codex'), 'pending': pl.in_use_note('claude').exists(), "
        "'named': pl.helper_side(), 'chosen': ps.helper_chosen(), 'gone': ps.helper_gone()}))")


class HelperNotKeptForOldCodex(unittest.TestCase):
    setUp, tearDown = d.Room.setUp, d.Room.tearDown
    plugin, run_py, setup_cmd, life, install, plan = (d.Room.plugin, d.Room.run_py, d.Room.setup_cmd,
                                                      d.Room.life, d.Room.install, d.Room.plan)

    def old_side(self, side):
        """A real 1.9.x side: its installer's record, its programs, its skill and its hooks (no plugin record)."""
        (self.room / "installed.json").write_text(json.dumps({"sides": {side: {"version": "1.9.10"}}}), "utf-8")
        home = self.tmp / f"{side}-home"
        (home / "skills" / "discord-ai-room").mkdir(parents=True, exist_ok=True)
        (home / "skills" / "discord-ai-room" / "SKILL.md").write_text("old", "utf-8")
        hooks = json.dumps({"hooks": {"Stop": [{"hooks": [
            {"type": "command", "command": f"python {self.room.as_posix()}/ai_room.py wait"}]}]}})
        (home / ("settings.json" if side == "claude" else "hooks.json")).write_text(hooks, "utf-8")
        if side == "codex":  # what its installer put in the shared folder: never the helper
            (self.room / "ai_room_codex.py").write_text("# the 1.9.x Codex program\n", "utf-8")
            (self.room / "codex_hook.cmd").write_text("@echo off\n", "utf-8")

    def helper_state(self):
        (self.room / "state" / "manager.log").write_text("12-17 18:10:00 helper started\n", "utf-8")
        (self.room / "state" / "manager.lock").write_text("", "utf-8")

    def remove(self, root, side):
        return json.loads(self.life(root, "uninstall", "--side", side, "--json"))

    def test_the_claude_plugin_with_the_helper_removed_next_to_a_1_9_codex(self):
        roots = self.install(("claude",), helper="claude")
        self.old_side("codex")
        self.helper_state()
        before = self.run_py(roots["claude"], LOOK)
        self.assertEqual((before["claude"], before["codex"], before["chosen"]), ("installed", "legacy", "claude"))
        rep = self.remove(roots["claude"], "claude")
        self.assertFalse(rep.get("for_other"), "a 1.9.x Codex side has no helper: nothing of it is kept for that side")
        for name in THREE:
            self.assertFalse((self.room / name).exists(), f"{name} was the Claude side's: it goes with it")
        self.assertIn(str(self.room / HELPER), rep.get("removed") or [])
        for name in ("ai_room_codex.py", "codex_hook.cmd", "ai_room.py"):
            self.assertTrue((self.room / name).is_file(), f"{name}: the 1.9.x Codex side still uses it")
        after = self.run_py(roots["claude"], LOOK)
        self.assertFalse(after["pending"], "nothing waits: the removal's record is closed")
        self.assertEqual(after["signs"], [], "nothing left looks like a 1.9.x Claude side")
        self.assertIsNone(after["claude"])
        self.assertEqual(after["codex"], "legacy", "the 1.9.x Codex side is as it was")
        # config.json still names Claude (a removal never rewrites it): that is no helper, never one
        # that "already runs on Claude" for the Codex side set up as a plugin later
        self.assertEqual((after["named"], after["chosen"], after["gone"]), ("claude", None, "claude"))

    def test_the_codex_plugin_removed_next_to_a_1_9_claude_keeps_that_side_s_helper(self):
        roots = self.install(("codex",), helper="codex")
        self.old_side("claude")
        self.helper_state()
        rep = self.remove(roots["codex"], "codex")
        for name in THREE:
            self.assertTrue((self.room / name).is_file(), f"{name} stays: a 1.9.x Claude side runs its own helper")
            self.assertIn(str(self.room / name), rep.get("for_other") or [])


if __name__ == "__main__":
    unittest.main()
