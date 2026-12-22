"""The helper's file is no sign of a 1.9.x Claude side (review 12-17, B5).

Only Codex installed, the helper turned on there (ai_room_manager.py in the shared folder, on the Codex
side's record): removing Codex takes the shared programs and settings too, as the last side's removal
does. A real 1.9.x Claude side (its installer's record, its hooks, its skill, its conversations) still
keeps them, as before. Offline, isolated folders, nothing started.

    python -m unittest tests.test_helper_not_legacy -v
"""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_dcroom as d  # noqa: E402

SHARED = ("ai_room.py", "ai_room_check.py", "plugin_life.py", "plugins.json", "python.txt")


class HelperNotLegacy(unittest.TestCase):
    setUp, tearDown = d.Room.setUp, d.Room.tearDown
    plugin, run_py, setup_cmd, life, install, plan = (d.Room.plugin, d.Room.run_py, d.Room.setup_cmd,
                                                      d.Room.life, d.Room.install, d.Room.plan)

    def old_claude(self, sign):
        """One sign of a real 1.9.x Claude side."""
        home = self.tmp / "claude-home"
        if sign == "installed.json":
            (self.room / "installed.json").write_text(json.dumps({"sides": {"claude": {"version": "1.9.10"}}}), "utf-8")
        elif sign == "hooks":
            home.mkdir(parents=True, exist_ok=True)
            (home / "settings.json").write_text(json.dumps({"hooks": {"Stop": [{"hooks": [
                {"type": "command", "command": f"python {self.room.as_posix()}/ai_room.py wait"}]}]}}), "utf-8")
        elif sign == "skill":
            (home / "skills" / "discord-ai-room").mkdir(parents=True, exist_ok=True)
            (home / "skills" / "discord-ai-room" / "SKILL.md").write_text("old", "utf-8")
        elif sign == "registry":
            (self.room / "registry.json").write_text(json.dumps({"version": 1, "sessions": [
                {"side": "claude", "session": "11111111-2222-3333-4444-555555555555", "label": "Claude"}]}), "utf-8")

    def remove_codex(self, roots):
        rep = json.loads(self.life(roots["codex"], "uninstall", "--side", "codex", "--json"))
        return rep, {n: (self.room / n).is_file() for n in SHARED}

    def test_only_codex_with_the_helper_is_the_last_side(self):
        roots = self.install(("codex",), helper="codex")
        self.assertTrue((self.room / "ai_room_manager.py").is_file(), "the helper's file is there")
        self.assertEqual(self.run_py(roots["codex"], "import sys, json; sys.path.insert(0, sys.argv[1]); "
                                     "import plugin_life as pl; print(json.dumps(pl.legacy_signs('claude')))"), [])
        rep, left = self.remove_codex(roots)
        self.assertTrue(rep["core_removed"], rep)
        self.assertEqual(left, dict.fromkeys(SHARED, False), "nothing of ours stays for a Claude side that never was")
        self.assertFalse((self.room / "ai_room_manager.py").exists())

    def test_a_real_1_9_claude_side_still_keeps_the_shared_programs(self):
        for sign in ("installed.json", "hooks", "skill", "registry"):
            with self.subTest(sign=sign):
                d.shutil.rmtree(self.tmp / "claude-home", ignore_errors=True)
                d.shutil.rmtree(self.room, ignore_errors=True)
                roots = self.install(("codex",), helper="codex")
                self.old_claude(sign)
                rep, left = self.remove_codex(roots)
                self.assertFalse(rep["core_removed"], rep)
                self.assertTrue(all(left[n] for n in ("ai_room.py", "ai_room_check.py", "plugin_life.py")), left)
                self.assertTrue((self.room / "python.txt").is_file(), "the 1.9.x side's hooks still find Python")
                still = self.run_py(roots["codex"], "import sys, json; sys.path.insert(0, sys.argv[1]); import plugin_life as pl; "
                                    "print(json.dumps([pl.side_state(pl.record(), 'claude'), pl.legacy_signs('claude')]))")
                self.assertEqual(still[0], "legacy", "the 1.9.x side is still there, untouched")
                self.assertTrue(still[1], still)


if __name__ == "__main__":
    unittest.main()
