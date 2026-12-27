"""The plugin runs on its own Python and on Windows' own tools, not on what the owner's computer
happens to offer under the same name (the owner, 12-26:「尽可能不要跟我共用我拥有可能会跟他冲突的环境」).

  hook.cmd      findstr by its place in System32: a findstr in the folder a hook starts in (a
                project folder) or earlier on PATH is never run
  the task      schtasks.exe by its place in System32 (plugin_life.windows_tool)
  the download  curl is told first of all not to read the owner's own settings file (-q), in the
                Codex panel, the Claude panel and the conversation's script alike

The Codex panel's Node (the Codex App's own before one on PATH, NODE_OPTIONS not read) is tested in
tests/codex_panel/drive.mjs, section P. Offline, in isolated folders.

    python -m unittest tests.test_own_tools -v
"""
import json
import os
import re
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_plugins as t  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
PY = sys.executable


@unittest.skipUnless(os.name == "nt", "Windows' own tools")
class OwnTools(unittest.TestCase):
    setUp, tearDown = t.Plugins.setUp, t.Plugins.tearDown
    plugin, life, setup_room = t.Plugins.plugin, t.Plugins.life, t.Plugins.setup_room

    def test_a_findstr_in_the_project_folder_or_on_path_is_never_run_by_the_hook(self):
        claude = self.plugin("a", "claude")
        self.setup_room(claude, "claude")
        (self.room / "python.txt").write_text(PY + "\n", "ascii")
        project = self.tmp / "project"
        project.mkdir()
        ran = project / "planted-ran.txt"
        # what a project may hold, or a program put earlier on PATH: it says it ran, and answers "found"
        (project / "findstr.cmd").write_text(f'@echo ran>"{ran}"\r\n@exit /b 0\r\n', "ascii")
        env = dict(self.env, PATH=str(project) + os.pathsep + self.env.get("PATH", os.environ.get("PATH", "")))
        r = subprocess.run(["cmd.exe", "/d", "/c", "findstr", "x", "nul"], cwd=str(project), env=env,
                           capture_output=True, timeout=60)
        self.assertTrue(ran.exists(), "the stand-in is what a bare findstr runs here: the test can tell")
        ran.unlink()
        seen = self.room / "state" / "hook-seen-claude.txt"
        self.assertFalse(seen.exists())
        r = subprocess.run(["cmd.exe", "/d", "/c", "call", str(claude / "lib" / "hook.cmd"), "claude", "check"],
                           input=json.dumps({"session_id": "x", "hook_event_name": "PostToolUse"}).encode(),
                           cwd=str(project), env=env, capture_output=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertFalse(ran.exists(), "the hook ran a findstr that is not Windows' own")
        self.assertEqual(seen.read_text("ascii").strip(), "check", "and Windows' own found the side: the mark is left")

    def test_a_side_not_set_up_leaves_no_mark_as_before(self):
        claude = self.plugin("a", "claude")
        self.setup_room(claude, "claude")
        (self.room / "python.txt").write_text(PY + "\n", "ascii")
        r = subprocess.run(["cmd.exe", "/d", "/c", "call", str(claude / "lib" / "hook.cmd"), "codex", "check"],
                           cwd=str(self.tmp), env=self.env, capture_output=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertFalse((self.room / "state" / "hook-seen-codex.txt").exists(), "findstr still decides")

    def test_the_task_is_asked_through_windows_own_schtasks(self):
        code = "\n".join([
            "import sys, json, subprocess; sys.path.insert(0, sys.argv[1]); import plugin_life as p",
            "seen = []",
            "class R: returncode, stdout = 0, b''",
            "def run(argv, **kw):",
            "    seen.append(argv[0]); return R()",
            "subprocess.run = run",
            "p.Schtasks()._run('/query')",
            "print(json.dumps({'ran': seen, 'tool': p.windows_tool('schtasks.exe'), 'none': p.windows_tool('no-such-tool.exe')}))"])
        r = subprocess.run([PY, "-I", "-B", "-c", code, str(REPO / "plugin")], capture_output=True, text=True,
                           encoding="utf-8", env=self.env, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        want = Path(os.environ.get("SystemRoot") or r"C:\Windows") / "System32" / "schtasks.exe"
        self.assertTrue(want.is_file())
        self.assertEqual(out["ran"], [str(want)], "by its place, never by a name looked up next to this Python or on PATH")
        self.assertEqual(out["none"], "no-such-tool.exe", "not where Windows keeps it: by its name, as before")
        text = (REPO / "plugin" / "plugin_life.py").read_text("utf-8")
        self.assertNotRegex(text, r'subprocess\.(run|Popen)\(\s*\[\s*"(schtasks|findstr|curl|tar|certutil|powershell|where)"',
                            "a Windows tool started by its bare name")

    def test_curl_is_told_first_not_to_read_the_owners_settings(self):
        server = (REPO / "codex" / "panel" / "server.mjs").read_text("utf-8")
        self.assertRegex(server, r"run\(join\(SYS32, 'curl\.exe'\), \['-q', '--fail'", "the Codex panel")
        mod = (REPO / "claude" / "panel" / "register.tsx").read_text("utf-8")
        self.assertRegex(mod, r"curl\.exe`, '-q', '--fail'", "the Claude panel")
        skill = (REPO / "codex" / "skill" / "dcroom-setup" / "SKILL.md").read_text("utf-8")
        self.assertRegex(skill, r'curl\.exe" -q --fail', "the conversation's script")
        for name, text in (("server.mjs", server), ("register.tsx", mod), ("SKILL.md", skill)):
            with self.subTest(name):
                self.assertEqual(len(re.findall(r"curl\.exe", text)) >= 1, True)
                self.assertNotRegex(text, r"curl\.exe['`\"],? ?\[?'?--fail", "a curl call that reads the settings file")


if __name__ == "__main__":
    unittest.main()
