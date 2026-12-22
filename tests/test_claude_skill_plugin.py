"""The Claude skill (claude/skill/discord-ai-room/SKILL.md) describes the plugin, not the old 1.9.x
install: the plugin is updated in the app, an unregistered conversation sends only with --as, and
the hooks come with the plugin. README's update section says it is for the old install.

    python -m unittest tests.test_claude_skill_plugin -v
"""
from pathlib import Path
import re
import unittest

REPO = Path(__file__).resolve().parent.parent
SKILL = REPO / "claude" / "skill" / "discord-ai-room" / "SKILL.md"
README = REPO / "README.md"
CORE = REPO / "core" / "ai_room.py"


class ClaudeSkill(unittest.TestCase):
    def setUp(self):
        self.text = SKILL.read_text("utf-8")

    def test_update_is_the_apps_plugin_update(self):
        line = next(ln for ln in self.text.splitlines() if ln.startswith("**「上 GitHub 確認版本並更新」**"))
        self.assertNotIn("--check", line)
        self.assertIn("外掛更新", line)
        self.assertIn("不要從版本庫跑任何安裝或更新程式", line)

    def test_an_unregistered_conversation_sends_only_with_as(self):
        self.assertNotIn("沒登記的對話一樣可以讀和發", self.text)
        self.assertRegex(self.text, r"沒登記的對話可以讀；要發，得加 `--as <名牌>`")
        # What send really does without a name tag: refuses and names --as.
        self.assertRegex(CORE.read_text("utf-8"), r"這個對話還沒登記名牌：.*--as <名牌>")

    def test_the_hooks_come_with_the_plugin(self):
        self.assertNotRegex(self.text, r"`~/\.claude/settings\.json` 有 Stop")
        self.assertIn("hook 跟著外掛一起裝", self.text)


class ReadmeUpdate(unittest.TestCase):
    def test_the_update_section_starts_by_saying_it_is_for_the_old_install(self):
        text = README.read_text("utf-8")
        section = text[text.index("## 更新："):]
        first = [p for p in section.split("\n\n")[1:] if p.strip()][0]
        self.assertIn("1.9.x", first)
        self.assertRegex(first, r"外掛的.*App 裡更新外掛")


if __name__ == "__main__":
    unittest.main()
