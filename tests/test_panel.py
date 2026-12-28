"""Tests for the Claude setup panel (claude/panel/register.tsx, built into plugins/claude/hooks/).

The mod tests (tests/mod/*.test.tsx) run with `claude plugin test` on a copy of plugins/claude in a
temporary folder, so test files are never shipped in the plugin. process.run is answered by the
tests' fixtures: no program runs, nothing is written, nothing goes to Discord. Without the `claude`
command those two tests are skipped; the file checks still run.

    python -m unittest tests.test_panel -v
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
PLUGIN = REPO / "plugins" / "claude"
PANEL = REPO / "claude" / "panel"
CLAUDE = shutil.which("claude")
# The background hooks as they were before the panel came: the panel only adds "modules".
BACKGROUND = {
    "SessionStart": ("startup|resume", "wait", 604800, True),
    "Stop": (None, "wait", 604800, True),
    "PostToolUse": (None, "check", 10, None),
}


POWERSHELL = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"


def ts_constant(name):
    """A string constant of register.tsx (literals joined by +), as the panel hands it to PowerShell."""
    src = (PANEL / "register.tsx").read_text("utf-8")
    start = src.index(f"const {name} = ") + len(f"const {name} = ")
    end = src.index("\nconst ", start)
    parts = re.findall(r'"((?:[^"\\]|\\.)*)"|\'((?:[^\'\\]|\\.)*)\'|`((?:[^`\\]|\\.)*)`', src[start:end])
    return "".join(re.sub(r"\\(.)", r"\1", "".join(p)) for p in parts)


def powershell(script, wait=True, **env):
    """The panel's PowerShell entry: [powershell.exe, -NoProfile, -NonInteractive, -Command, script],
    what it needs in the environment, no window."""
    full = dict(os.environ, AI_ROOM_CMD=str(POWERSHELL.parents[2] / "cmd.exe"), **env)
    argv = [str(POWERSHELL), "-NoProfile", "-NonInteractive", "-Command", script]
    kw = dict(env=full, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=0x08000000)
    if not wait:
        return subprocess.Popen(argv, **kw)
    r = subprocess.run(argv, timeout=120, **kw)
    r.stdout, r.stderr = r.stdout.decode("utf-8", "replace"), r.stderr.decode("mbcs" if os.name == "nt" else "utf-8", "replace")
    return r


def run_claude(*args, timeout=300):
    return subprocess.run([CLAUDE, "plugin", *args], capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=timeout)


class Panel(unittest.TestCase):
    def test_the_build_puts_the_panel_and_its_contract_in_the_claude_plugin(self):
        for src, dest in (("register.tsx", "hooks/register.tsx"), ("panel-state.d.ts", "types/index.d.ts")):
            data = (PANEL / src).read_bytes()
            self.assertNotIn(b"\r\n", data, src)
            self.assertEqual((PLUGIN / dest).read_bytes(), data, dest)
        manifest = json.loads((PLUGIN / ".claude-plugin" / "plugin.json").read_text("utf-8"))
        self.assertEqual(manifest["types"], "./types/index.d.ts")
        self.assertFalse((REPO / "plugins" / "codex" / "hooks" / "register.tsx").exists(), "Claude only")
        self.assertFalse(list(PLUGIN.rglob("*.test.*")), "tests are never shipped")

    def test_hooks_json_adds_the_module_and_keeps_the_background_hooks(self):
        raw = (PLUGIN / "hooks" / "hooks.json").read_bytes()
        self.assertNotIn(b"\r\n", raw)
        hooks = json.loads(raw)
        self.assertEqual(hooks["modules"], ["./register.tsx"])
        self.assertEqual(set(hooks["hooks"]), set(BACKGROUND))
        for event, (matcher, what, timeout, rewake) in BACKGROUND.items():
            [entry] = hooks["hooks"][event]
            self.assertEqual(entry.get("matcher"), matcher, event)
            [hook] = entry["hooks"]
            self.assertEqual(hook["args"], ["/d", "/c", "call", "${CLAUDE_PLUGIN_ROOT}\\lib\\hook.cmd", "claude", what])
            self.assertEqual((hook["command"], hook["timeout"], hook.get("asyncRewake")), ("cmd.exe", timeout, rewake))

    def test_the_panel_keeps_nothing_past_the_session(self):
        src = (PANEL / "register.tsx").read_text("utf-8")
        code = re.sub(r"//[^\n]*", "", src)  # what it says about them in comments does not count
        for call in ("$.store", "hookEnv", "$.fs.rename", "$.fs.copy", "lasts:"):
            self.assertNotIn(call, code, call)
        # One file only: a Python download's claim, written only while absent; it makes the try's folder.
        self.assertEqual(code.count("$.fs.write("), 1)
        self.assertIn("$.fs.write(at.claim, at.id, { ifVersion: 0 })", code)
        # It removes nothing, not even a failed Python download: it cannot write that try down.
        self.assertNotIn("$.fs.remove", code)
        self.assertIn("'-I', '-B'", code, "plugin_setup.py runs isolated and writes no __pycache__")

    def test_one_launch_starts_every_python_after_its_disk_check(self):
        code = re.sub(r"//[^\n]*", "", (PANEL / "register.tsx").read_text("utf-8"))

        def body(name):
            start = code.index(f"function {name}(")
            return code[start:code.index("\n}\n", start)]
        self.assertEqual(code.count("$.process.run("), 2, "only THE LAUNCH (Pythons) and runTool (Windows' tools) start programs")
        launch, tool = body("launch"), body("runTool")
        self.assertIn("$.process.run([exe, ...rest], init)", launch)
        self.assertLess(launch.index("await startable($, exe)"), launch.index("$.process.run("), "the disk check first")
        self.assertLess(tool.index("await system32($)"), tool.index("$.process.run("), "Windows' own tools only")
        for name in ("askNow", "runWith"):
            self.assertIn("await launch($, ", body(name), name)
        place = body("startable")
        self.assertIn("inPlace($, room, tag)", place)  # the room's own copies: THE PLACE
        self.assertIn("gate($, exe, ", place)  # any other: THE GATE
        # One reader of setup's answers, and no default stands in for what the finish decides.
        self.assertEqual(code.count("JSON.parse(line)"), 1)
        self.assertIn("readAnswer(", body("runWith"))
        for name in ("finishOf", "choiceOf", "readAnswer"):  # no value stands in: x ?? y, x || 'text', x || at.tag
            self.assertNotRegex(body(name), r"\?\?|\|\|\s*(?:at\.|['\"`\d])", name)
        # B3F5: the finish goes by this download's own choice record (its tag and claim id), never by
        # python.txt or the pending switch; the launch's outcome is not looked at again afterwards.
        finish, choice = body("finishOf"), body("choiceOf")
        self.assertIn("await choiceOf($, room, at)", finish)
        for word in ("pending", "python.txt", "tagNamed", "ownTags"):
            self.assertNotIn(word, finish, word)
        self.assertIn("python-finish-${at.tag}.json", choice)
        self.assertIn("record.claim !== at.id", choice)
        self.assertNotIn("pendingTag", code)
        tried = body("tryInto")
        self.assertNotIn("inPlace(", tried, "no later look at the place decides why it did not start")
        self.assertIn("full.launched === 'refused'", tried)
        # B3F6: blocked needs the stage: a refusal code counts only when the start call itself failed
        # (FAILED AT, recorded by THE LAUNCH), never by words found anywhere in an error.
        self.assertIn("at.stage === 'start' && REFUSAL.has(at.code) ? 'refused' : 'failed'", launch)
        self.assertEqual(code.count("REFUSAL.has("), 1, "the code is asked only together with the stage")
        self.assertIn("failedAt(err, exe)", launch)
        self.assertNotIn("refusedStart", code)

    def test_the_pane_has_no_field_for_a_token_and_speaks_to_the_model_once(self):
        code = re.sub(r"//[^\n]*", "", (PANEL / "register.tsx").read_text("utf-8"))
        fields = re.findall(r"<Input\b[^>]*>", code)
        self.assertEqual([re.search(r'key="([^"]+)"', f).group(1) for f in fields], ["guild-link", "channel-link", "roster-link"])
        for f in fields:
            self.assertNotRegex(f, r"(?i)金鑰|token|password", "a link field only")
        self.assertEqual(code.count("$.prompt.submit("), 1, "only 登記這個對話 sends anything into the chat")
        self.assertIn("$.prompt.submit({ text: JOIN_PROMPT, asUser: true })", code)
        self.assertIn("const JOIN_PROMPT = '加入 Discord'", code)
        for call in ("$.session.append", "$.session.send", "$.prompt.fill", "$.skill.prompt", "$.agent."):
            self.assertNotIn(call, code, call)

    # The panel's own PowerShell entries, run for real on Windows (no window; temporary folders only).
    @unittest.skipUnless(sys.platform == "win32" and POWERSHELL.is_file(), "Windows PowerShell")
    def test_mkdir_entry_makes_a_folder_once_keeping_every_letter_and_missing_parents(self):
        script = ts_constant("PS_MKDIR")
        self.assertNotIn("New-Item", script)
        with tempfile.TemporaryDirectory(prefix="airoom-mk-") as tmp:
            target = Path(tmp) / "王 小明 & a!b%PATH%c" / "3.14.10-abc123"  # its parent is not there yet
            first, second = powershell(script, AI_ROOM_NEW_DIR=str(target)), powershell(script, AI_ROOM_NEW_DIR=str(target))
            self.assertEqual(first.returncode, 0, first.stderr)
            self.assertTrue(target.is_dir())
            self.assertEqual(sorted(p.name for p in Path(tmp).iterdir()), ["王 小明 & a!b%PATH%c"], "every letter kept")
            self.assertNotEqual(second.returncode, 0, "a folder already there: this try did not make it")
            (target / "x").write_bytes(b"kept")
            self.assertNotEqual(powershell(script, AI_ROOM_NEW_DIR=str(target / "x")).returncode, 0)
            self.assertEqual((target / "x").read_bytes(), b"kept")
            # Two at once, a few times: always exactly one makes it.
            for n in range(6):
                race = Path(tmp) / f"race {n}"
                procs = [powershell(script, wait=False, AI_ROOM_NEW_DIR=str(race)) for _ in range(2)]
                codes = sorted((p.communicate(timeout=120), p.returncode)[1] for p in procs)
                self.assertEqual(codes[0], 0, codes)
                self.assertNotEqual(codes[1], 0, codes)

    @unittest.skipUnless(sys.platform == "win32" and POWERSHELL.is_file(), "Windows PowerShell")
    def test_long_path_entry_reads_an_8_3_name_as_the_long_one(self):
        import ctypes
        with tempfile.TemporaryDirectory(prefix="airoom-ln-") as tmp:
            folder = Path(tmp) / "王 小明 & co İİ" / "3.14.10-abcdef123456"  # İ: two letters once lower-cased
            folder.mkdir(parents=True)
            (folder / "python.exe").write_bytes(b"MZ")
            buf = ctypes.create_unicode_buffer(1024)
            ctypes.windll.kernel32.GetShortPathNameW(str(folder / "python.exe"), buf, 1024)
            if buf.value == str(folder / "python.exe"):
                self.skipTest("no 8.3 names on this disk")
            r = powershell(ts_constant("PS_LONG"), AI_ROOM_PATH=buf.value)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(r.stdout.lstrip("\ufeff").strip(), os.path.realpath(folder / "python.exe"))

    @unittest.skipUnless(CLAUDE, "the claude command is not installed")
    def test_validate_passes(self):
        r = run_claude("validate", str(PLUGIN), "--json")
        out = json.loads(r.stdout)
        self.assertTrue(out["success"], r.stdout[-2000:])
        for part in [out["manifest"], *out["contents"]]:
            self.assertEqual((part["errors"], part["warnings"]), ([], []), part["file"])
        hooks = {g["pattern"]: g["hasCatch"] for c in out["contents"] for g in c["gatingHooks"]}
        self.assertEqual(hooks, {"command.run": True, "prompt.submit": True, "tool.call": True})

    def test_the_guard_for_helpers_knows_the_guides_commands_and_every_action(self):
        """Codex's review of build 121: the guard knew the guide's Bash way and not its PowerShell way."""
        guide = (REPO / "claude" / "skill" / "discord-ai-room" / "SKILL.md").read_text("utf-8")
        test = (REPO / "tests" / "mod" / "panel.test.tsx").read_text("utf-8")
        for lang, name in (("bash", "BASH_WAY"), ("powershell", "POWERSHELL_WAY")):
            shown = re.search(rf"```{lang}\n(.*?)<動作> …\n```", guide, re.S).group(1)
            tried = re.search(rf"const {name} = String\.raw`(.*?)`", test, re.S).group(1)
            self.assertEqual(tried, shown, f"the mod test tries another {lang} command than the guide shows")
        code = (PANEL / "register.tsx").read_text("utf-8")
        known = set()
        for name in ("HELPER_MAY", "HELPER_MAY_NOT"):
            known |= set(re.findall(r"'([a-z-]+)'", re.search(rf"const {name} = new Set\(\[(.*?)\]\)", code, re.S).group(1)))
        core = (REPO / "core" / "ai_room.py").read_text("utf-8")
        main = core[core.index("\ndef main("):]
        actions = set(re.findall(r'sub\.add_parser\("([a-z-]+)"', main))
        actions |= set(re.findall(r'"([a-z-]+)"', re.search(r"for name in \((.*?)\):\n\s+p = sub\.add_parser\(name\)", main, re.S).group(1)))
        self.assertEqual(known | {"read"}, actions, "an action the guard does not know is let through")

    @unittest.skipUnless(CLAUDE, "the claude command is not installed")
    def test_the_mod_tests_pass_on_a_copy_of_the_plugin(self):
        with tempfile.TemporaryDirectory(prefix="airoom-panel-") as tmp:
            copy = Path(tmp) / "discord-ai-room"
            shutil.copytree(PLUGIN, copy, ignore=shutil.ignore_patterns("__pycache__"))
            (copy / "tests").mkdir()
            tests = sorted((REPO / "tests" / "mod").glob("*.test.tsx"))
            self.assertTrue(tests)
            for t in tests:
                shutil.copyfile(t, copy / "tests" / t.name)
            r = run_claude("test", str(copy))
            self.assertEqual(r.returncode, 0, (r.stdout + r.stderr)[-4000:])
            sys.stdout.write("\n" + (r.stdout.strip().splitlines() or [""])[-1] + "\n")


if __name__ == "__main__":
    unittest.main()
