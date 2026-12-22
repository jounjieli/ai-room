"""What the old way (1.9.x) left, listed once setup is done (review 12-17, B2).

Step 1 promises that, once the plugin took over, the old way's leftovers are listed and taken only
after the owner says so. That promise is kept by the status: once setup is done, `status` (the panel)
and `room-status` (/dcroom-status, $dcroom-status) list what is left for the side, with the words to
say to the AI (「清掉舊裝法」); and step 1 says exactly that. Offline, isolated folders.

    python -m unittest tests.test_legacy_left -v
"""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_dcroom as d  # noqa: E402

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
        self.assertIn("舊的說明檔", old["say"])
        self.assertIn("清掉舊裝法", old["say"])
        self.assertEqual(old["left"][0], "Codex 舊裝法留下的")
        self.assertIn("清掉舊裝法", old["rows"]["Codex 舊裝法留下的"])
        self.assertIn(str(self.tmp / "codex-home" / "skills" / "discord-ai-room"), old["rows"]["Codex 舊裝法留下的"])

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
