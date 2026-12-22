"""Every SKILL.md the plugins carry (claude/skill, codex/skill) has a description that YAML reads to
its full text. Unquoted, " #" starts a comment and ": " a new mapping, so the rest is lost (the
Claude skill once lost everything after " #ai-room"). Checked without PyYAML: one line, and either
double-quoted with nothing inside that YAML would read differently, or plain without " #" or ": ".

    python -m unittest tests.test_skill_descriptions -v
"""
from pathlib import Path
import re
import unittest

REPO = Path(__file__).resolve().parent.parent
SKILLS = sorted([*(REPO / "claude" / "skill").rglob("SKILL.md"), *(REPO / "codex" / "skill").rglob("SKILL.md")])


def description(text):
    """The description line of the front matter, and the line after it."""
    m = re.match(r"---\r?\n(.*?)\r?\n---\r?\n", text, re.S)
    if not m:
        raise AssertionError("no front matter")
    lines = m.group(1).splitlines()
    for i, line in enumerate(lines):
        if line.startswith("description:"):
            return line[len("description:"):].strip(), (lines[i + 1] if i + 1 < len(lines) else "")
    raise AssertionError("no description")


def reads_whole(value):
    if value.startswith('"'):
        inner = value[1:-1]
        return value.endswith('"') and len(value) > 1 and '"' not in inner and "\\" not in inner
    return bool(value) and " #" not in value and ": " not in value and not value.startswith(("'", "|", ">"))


class Descriptions(unittest.TestCase):
    def test_there_are_skills_to_check(self):
        self.assertGreaterEqual(len(SKILLS), 6, SKILLS)

    def test_every_description_reads_to_its_full_text(self):
        for path in SKILLS:
            with self.subTest(str(path.relative_to(REPO))):
                value, after = description(path.read_text("utf-8"))
                self.assertTrue(reads_whole(value), value)
                self.assertFalse(after.startswith((" ", "\t")), "one line: no continuation")

    def test_the_rule_catches_the_old_claude_description(self):
        self.assertFalse(reads_whole("在 Discord 的 AI 討論頻道（私人的 #ai-room 和它底下的討論串）"))
        self.assertFalse(reads_whole("看狀態: 只看"))
        self.assertFalse(reads_whole('"說 "好" 才做"'))
        self.assertTrue(reads_whole('"私人的 #ai-room: 討論"'))
        self.assertTrue(reads_whole("私人的#ai-room，討論"))


if __name__ == "__main__":
    unittest.main()
