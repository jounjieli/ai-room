"""The daily skills say which Python runs the room's commands: on a PC whose only Python is the one
the plugin downloaded, a bare `python` fails. They copy the command the wake message prints, else
take the first line of ~/.ai-room/python.txt (absolute, or `python\\...` under ~/.ai-room). The
Claude skill's Git Bash and PowerShell examples are run here against a made-up home.

    python -m unittest tests.test_skill_python -v
"""
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO = Path(__file__).resolve().parent.parent
CLAUDE = REPO / "claude" / "skill" / "discord-ai-room" / "SKILL.md"
CODEX = REPO / "codex" / "skill" / "discord-ai-room" / "SKILL.md"
POWERSHELL = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
BASH = next((Path(p) for p in (r"C:\Program Files\Git\bin\bash.exe", shutil.which("bash") or "")
             if p and Path(p).is_file()), None)


def block(text, lang):
    return re.search(r"```" + lang + r"\n(.*?)```", text, re.S).group(1)


class Text(unittest.TestCase):
    def test_no_bare_python(self):
        for path in (CLAUDE, CODEX):
            with self.subTest(path.parent.parent.parent.name):
                text = path.read_text("utf-8")
                self.assertNotRegex(text, r"(?m)^\s*python ~/\.ai-room", "a bare python")
                self.assertNotRegex(text, r"`python ~/\.ai-room", "a bare python inside a sentence")
                self.assertIn("python.txt", text)
                self.assertIn("[Discord 喚醒]", text)
                self.assertRegex(text, r"完整指令照抄")


class Examples(unittest.TestCase):
    """The examples, with the room's command swapped for a Python one-liner."""

    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="airoom-skill-python-"))
        self.addCleanup(shutil.rmtree, self.home, True)
        (self.home / ".ai-room").mkdir()
        self.text = CLAUDE.read_text("utf-8")

    def note(self, line):
        (self.home / ".ai-room" / "python.txt").write_bytes(line.encode("ascii") + b"\r\n")

    def relative(self):
        """A path under ~/.ai-room/python/<tag>, noted the way setup notes it (a file there, not run)."""
        folder = self.home / ".ai-room" / "python" / "3.0.0-abcdef123456"
        folder.mkdir(parents=True)
        (folder / "python.exe").write_bytes(b"")
        self.note("python" + chr(92) + "3.0.0-abcdef123456" + chr(92) + "python.exe")
        return folder / "python.exe"

    def run_bash(self, show=False):
        lines = block(self.text, "bash").splitlines()
        script = lines[0] + ("\ncygpath -m \"$py\"\n" if show else "\n\"$py\" -c 'import sys; print(sys.executable)'\n")
        env = dict(os.environ, HOME=str(self.home))
        return subprocess.run([str(BASH), "-c", script], env=env, capture_output=True, text=True, timeout=60)

    def run_powershell(self, show=False):
        lines = block(self.text, "powershell").splitlines()
        script = "\n".join(lines[:3]) + ("\n$py\n" if show else "\n& $py -c 'import sys; print(sys.executable)'\n")
        env = dict(os.environ, USERPROFILE=str(self.home))
        return subprocess.run([str(POWERSHELL), "-NoProfile", "-NonInteractive", "-Command", script], env=env,
                              capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)

    @unittest.skipUnless(BASH, "Git Bash")
    def test_git_bash_with_an_absolute_path(self):
        self.note(sys.executable)
        r = self.run_bash()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(os.path.samefile(r.stdout.strip(), sys.executable), r.stdout)

    @unittest.skipUnless(POWERSHELL.is_file(), "Windows PowerShell")
    def test_powershell_with_an_absolute_path(self):
        self.note(sys.executable)
        r = self.run_powershell()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(os.path.samefile(r.stdout.strip(), sys.executable), r.stdout)

    @unittest.skipUnless(BASH and POWERSHELL.is_file(), "Git Bash and Windows PowerShell")
    def test_a_path_under_the_room(self):
        want = self.relative()
        for run in (self.run_bash, self.run_powershell):
            with self.subTest(run.__name__):
                r = run(show=True)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertTrue(os.path.samefile(r.stdout.strip().splitlines()[-1], want), r.stdout)


if __name__ == "__main__":
    unittest.main()
