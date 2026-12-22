"""Codex's setup guide, steps 7 and 8 (codex/skill/dcroom-setup/SKILL.md): a registered conversation
that ends its turn while no collector runs waits in the Stop hook, and on Codex what the owner types
is held back until he presses Stop. So the guide asks every question of both steps before it
registers, then registers and starts the collector in the same turn.

    python -m unittest tests.test_codex_setup_order -v
"""
from pathlib import Path
import re
import unittest

REPO = Path(__file__).resolve().parent.parent
SOURCE = REPO / "codex" / "skill" / "dcroom-setup" / "SKILL.md"


class StepsSevenAndEight(unittest.TestCase):
    def setUp(self):
        text = SOURCE.read_text("utf-8")
        steps = text[text.index("## 2. 一步一步設定"):text.index("## 3.")]
        self.part = steps[steps.index("第 7、8 步"):]

    def at(self, needle):
        self.assertIn(needle, self.part)
        return self.part.index(needle)

    def test_every_question_comes_before_the_registration(self):
        asked = max(self.at("名牌用預設還是他要指定的"), self.at("可不可以現在啟動收件程式"),
                    self.at("要不要讓這台兼跑常駐小程式"))
        self.at("還不要登記")
        self.assertLess(asked, self.at("join-room`"), "asked before join-room is run")
        self.assertLess(self.at("join-room`"), self.at("`do start`"), "registered, then the collector started")

    def test_the_collector_starts_in_the_same_turn_without_a_second_question(self):
        self.at("在同一輪依序跑完")
        start = self.part[self.at("**第 8 步**"):]
        self.assertIn("不用再問", start)
        self.assertNotRegex(start.split("\n\n")[0], r"先問擁有者", "no second question between the two steps")
        self.assertLess(start.index("`do start`"), start.index("**結束這一輪**"))

    def test_a_refusal_or_a_failed_start_never_leaves_a_registered_conversation_idle(self):
        self.assertRegex(self.part, r"不想現在啟動收件程式，就先不要登記")
        failed = self.part[self.at("沒啟動成功"):]
        self.assertRegex(failed, r"^[^\n]*先跑 `ai_room_codex\.py leave-room`")
        # Told in the failure answer itself, not in a later turn: stuck turn, press Stop, what next.
        said = failed.split("\n")[0]
        self.assertIn("這同一個回覆", said)
        self.assertRegex(said, r"按 Codex 的停止鍵")
        self.assertRegex(said, r"下一步.*從第 7 步")
        self.assertIn("不要等下一輪才說", said)

    def test_the_owner_is_told_to_press_stop_if_the_turn_seems_stuck(self):
        self.assertRegex(self.part, r"你打的字送不進來，按 Codex 的停止鍵")


if __name__ == "__main__":
    unittest.main()
