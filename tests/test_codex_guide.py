"""Tests for Codex's setup guide (codex/skill/dcroom-setup/SKILL.md, built into the Codex
plugin's skills/): Codex has no panel, so this text is what sets the Codex side up.

- The pinned Python in the text is the pin (plugin/python_pin.json): build_plugins.py fills it in.
- Every setup command it names is one plugin_setup.py takes, for the Codex side.
- Its PowerShell for the room's own Python, run for real with Windows PowerShell on a stand-in
  download (this computer's own Python laid out like the embeddable package, as
  tests/test_private_python.py does): nothing is downloaded; the one network line is replaced.

    python -m unittest tests.test_codex_guide -v
"""
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))
sys.path.insert(0, str(REPO / "tests"))
import build_plugins  # noqa: E402
import test_private_python as tpp  # noqa: E402

SOURCE = REPO / "codex" / "skill" / "dcroom-setup" / "SKILL.md"
BUILT = REPO / "plugins" / "codex" / "skills" / "dcroom-setup" / "SKILL.md"
SKILLS = REPO / "plugins" / "codex" / "skills"
REMOVE = SKILLS / "dcroom-remove" / "SKILL.md"  # the removal: its own skill (D2), the guide's old §5
PIN = json.loads((REPO / "plugin" / "python_pin.json").read_text("utf-8"))
POWERSHELL = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
LIB_MARK = "'<外掛 lib 資料夾的完整路徑>'"
CURL_LINE = re.compile(r'^\s*& "\$sys32\\curl\.exe" .*$', re.M)
SID = "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d"


def block(text, name):
    """The PowerShell under the guide's <!-- ai-room: name --> mark."""
    m = re.search(r"<!-- ai-room: " + re.escape(name) + r" -->\s*```powershell\n(.*?)```", text, re.S)
    if not m:
        raise AssertionError(f"the guide has no {name} block")
    return m.group(1)


def setup_commands(text):
    """Each plugin_setup.py command the guide names: after $setup in its code, and in its inline code
    (`do ...`, `check ...`, `status ...`, `removal ...`, `private-python ...`). As argv lists, its
    placeholders filled with sample values."""
    found = re.findall(r"-B \$setup\s+([^\r\n`]+)", text)
    found += re.findall(r"plugin_setup\.py'\)\s+(private-python[^\r\n|]+)", text)
    found += re.findall(r"`((?:do|check|status|removal) [^`]+)`", text)
    out = []
    for line in found:
        if line.startswith("<"):  # "run the check's own arguments": not one command
            continue
        line = line.replace("$env:CODEX_THREAD_ID", SID).replace("$tag", "3.14.10-abcdef012345")
        line = re.sub(r"<[^>]*>", "100000000000000001", line).split(" | ")[0].strip()
        out.append(shlex.split(line))
    return out


class Guide(unittest.TestCase):
    def test_the_pin_in_the_guide_is_the_pin_file(self):
        built = BUILT.read_text("utf-8")
        self.assertNotIn("{{", built, "every mark filled")
        pins = re.findall(r"\$pin = @\{(.*?)\}", built)
        self.assertEqual(len(pins), 2, "the find and the download each name the pin")
        for line in pins:
            got = dict(re.findall(r"(\w+) = '([^']*)'", line))
            self.assertEqual(got["version"], PIN["version"])
            self.assertEqual(got["sha256"], PIN["sha256"])
            if "url" in got:
                self.assertEqual((got["url"], int(got["max"])), (PIN["url"], PIN["max_bytes"]))
        for needs in re.findall(r"\$needs = @\((.*?)\)", built):
            self.assertEqual(re.findall(r"'([^']*)'", needs), PIN["needs"])
        self.assertIn(f"Python {PIN['version']}，約 {PIN['size']}", built)
        # The source holds the marks, never the values: the pin has one place.
        src = SOURCE.read_text("utf-8")
        self.assertNotIn(PIN["sha256"], src)
        self.assertNotIn(PIN["url"], src)
        self.assertEqual(build_plugins.fill_pin(src, PIN).encode("utf-8"), BUILT.read_bytes(), "built from the source")

    def test_scheduled_check_explained_before_join_and_enrolment_is_a_setup_action(self):
        guide = BUILT.read_text("utf-8")
        before = guide[guide.index("第 7、8 步"):guide.index("ai_room_codex.py join-room")]
        for detail in ("工作排程器", "每 5 分鐘", "不會定時喚醒對話", "移除最後一邊"):
            self.assertIn(detail, before)
        self.assertIn(["do", "keep", "--side", "codex"], setup_commands(guide))
        status = (SKILLS / "dcroom-status" / "SKILL.md").read_text("utf-8")
        self.assertIn("Codex 那一邊還沒加入", status)
        self.assertNotIn(["do", "keep", "--side", "codex"], setup_commands(status))

    def test_a_mark_the_pin_has_not_stops_the_build(self):
        with self.assertRaises(ValueError):
            build_plugins.fill_pin("{{pin.nothing}}", PIN)
        with self.assertRaises(ValueError):
            build_plugins.fill_pin("{{pin.url}}", {**PIN, "url": "https://x/'; Remove-Item"})

    def test_the_guides_commands_are_setup_commands_for_codex(self):
        text = "\n".join((SKILLS / name / "SKILL.md").read_text("utf-8")
                         for name in ("dcroom-setup", "dcroom-status", "dcroom-manager", "dcroom-remove"))
        commands = setup_commands(text)
        names = {" ".join(c[:2]) if c[0] in ("do", "check") else c[0] for c in commands}
        for name in ("status", "do begin", "do token-window", "do guild", "do start", "do keep", "check --flow", "check --step",
                     "removal", "private-python", "room-status", "manager"):
            self.assertIn(name, names, f"the guide names {name}")
        lib = REPO / "plugins" / "codex" / "lib"
        prog = "\n".join([
            "import sys, json; sys.path.insert(0, sys.argv[1]); import plugin_setup as ps",
            "out = []",
            "for argv in json.loads(sys.stdin.read()):",
            "    try:",
            "        a = ps.parser().parse_args(argv); out.append([True, ps.side_of(getattr(a, 'side', None))])",
            "    except ps.Usage as exc:",
            "        out.append([False, str(exc)])",
            "print(json.dumps(out))"])
        env = dict(os.environ, AI_ROOM_HOME=tempfile.mkdtemp(prefix="airoom-guide-"))
        r = subprocess.run([sys.executable, "-I", "-B", "-c", prog, str(lib)], input=json.dumps(commands),
                           capture_output=True, text=True, encoding="utf-8", env=env, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        for argv, (ok, said) in zip(commands, json.loads(r.stdout)):
            self.assertTrue(ok, f"{argv}: {said}")
            self.assertEqual(said, "codex", argv)
            if any(a.startswith("--") for a in argv):
                self.assertIn("--side", argv, f"{argv}: a full command says which side")
                self.assertEqual(argv[argv.index("--side") + 1], "codex", argv)
        usage = (lib / "plugin_setup.py").read_text("utf-8").split('"""')[1]
        for name in ("check --step 8 --watch", "check --flow second", "do token-window", "removal", "private-python --tag",
                     "status"):
            self.assertIn("plugin_setup.py " + name, usage)
        bridge = (REPO / "codex" / "ai_room_codex.py").read_text("utf-8")
        self.assertIn("join-room", text)
        self.assertIn('"join-room"', bridge, "step 7's command is the Codex program's own")

    def test_the_removal_section_only_reports_and_never_removes_by_itself(self):
        """The first real-PC run (12-10): the removal's App part and tidy belong to the programs. After
        the confirm, the Codex conversation reports `say` (three parts), `facts.parts` and
        `facts.by_hand`, and runs nothing but the setup program."""
        text = REMOVE.read_text("utf-8")
        five = text[text.index("## 移除"):]
        for word in ("`say`", "`facts.parts`", "`facts.by_hand`", "這台的檔案", "App 裡的外掛", "最後整理",
                     "/plugin uninstall discord-ai-room@ai-room"):
            self.assertIn(word, five)
        self.assertIn("**你不要自己跑 `codex plugin remove`、`claude plugin uninstall`，也不要刪任何檔案或資料夾**", five)
        code = [ln.strip() for b in re.findall(r"```powershell\n(.*?)```", five, re.S) for ln in b.splitlines() if ln.strip()]
        self.assertTrue(code)
        for line in code:
            self.assertTrue(line.startswith("& $py -I -B $setup "), f"§5 runs only the setup program: {line}")

    def test_the_token_stays_out_of_the_conversation(self):
        text = BUILT.read_text("utf-8")
        self.assertIn("金鑰（token）只貼進金鑰視窗", text)
        self.assertIn("金鑰不要貼進這個對話", text)
        self.assertNotRegex(text, r"\.dpapi|bot\.credential|read_token|token_for", "the guide never points at a token")


@unittest.skipUnless(os.name == "nt" and POWERSHELL.is_file() and (tpp.BASE / "python.exe").is_file() and tpp.DLLS,
                     "Windows PowerShell and a Windows Python install")
class GuidePowerShell(unittest.TestCase):
    """The guide's own PowerShell, as Codex runs it, with this computer's Python standing in for the
    official package; the room in a folder whose name has Chinese letters."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="airoom-guide-"))
        self.home = self.tmp / "王小明"
        self.room = self.home / ".ai-room"
        self.home.mkdir()
        self.env = dict(os.environ, AI_ROOM_HOME=str(self.room), USERPROFILE=str(self.home), HOME=str(self.home),
                        APPDATA=str(self.tmp / "appdata"), CLAUDE_CONFIG_DIR=str(self.tmp / "claude-home"),
                        CODEX_HOME=str(self.tmp / "codex-home"), CODEX_THREAD_ID=SID)
        for name in ("AI_ROOM_HOOK", "PYTHONPATH", "PYTHONHOME"):
            self.env.pop(name, None)
        # Never this computer's desktop app (its own command line) or temp folder (THE STAND-IN).
        self.env.update(LOCALAPPDATA=str(self.tmp / "localappdata"), TEMP=str(self.tmp / "temp"),
                        TMP=str(self.tmp / "temp"))
        (self.tmp / "temp").mkdir(exist_ok=True)
        # The download stood in for: this Python laid out as the embeddable package, zipped.
        stand_in = tpp.embedded(self.tmp / "package")
        self.zip = self.tmp / "download.zip"
        with zipfile.ZipFile(self.zip, "w", zipfile.ZIP_DEFLATED) as z:
            for f in stand_in.parent.iterdir():
                z.write(f, f.name)
        shutil.rmtree(stand_in.parent)
        self.pin = {"version": tpp.VERSION, "url": "https://www.python.org/ftp/python/x/python-x-embed-amd64.zip",
                    "sha256": hashlib.sha256(self.zip.read_bytes()).hexdigest(), "size": "12.0 MB",
                    "max_bytes": 41943040, "needs": tpp.NEEDS}
        build_plugins.build(self.tmp / "p", sides=("codex",))
        self.lib = self.tmp / "p" / "codex" / "lib"
        (self.lib / "python_pin.json").write_text(json.dumps(self.pin), "utf-8")
        self.text = build_plugins.fill_pin(SOURCE.read_text("utf-8"), self.pin)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_ps(self, script, **env):
        r = subprocess.run([str(POWERSHELL), "-NoProfile", "-NonInteractive", "-Command", script],
                           env=dict(self.env, **env), stdin=subprocess.DEVNULL, capture_output=True,
                           creationflags=0x08000000, timeout=300)
        return r.returncode, r.stdout.decode("utf-8", "replace"), r.stderr.decode("mbcs", "replace")

    def get_python(self, zip_path):
        script = block(self.text, "get-python")
        self.assertEqual(script.count(LIB_MARK), 1)
        self.assertEqual(len(CURL_LINE.findall(script)), 1, "one network line, the panel's curl")
        script = script.replace(LIB_MARK, "'" + str(self.lib) + "'")
        # The one line that reaches the network: the stand-in download is copied there instead.
        script = CURL_LINE.sub("  Copy-Item -LiteralPath $env:AI_ROOM_TEST_ZIP -Destination $zip; $global:LASTEXITCODE = 0",
                               script)
        return self.run_ps(script, AI_ROOM_TEST_ZIP=str(zip_path))

    def found(self, out):
        lines = [x for x in out.splitlines() if x.startswith("PYTHON=")]
        self.assertEqual(len(lines), 1, out)
        return lines[0][len("PYTHON="):]

    def test_the_curl_line_is_the_panels(self):
        script = block(self.text, "get-python")
        line = CURL_LINE.findall(script)[0]
        panel = (REPO / "claude" / "panel" / "register.tsx").read_text("utf-8")
        flags = re.search(r"const curl = \[`\$\{sys32\}\\\\curl\.exe`, (.*?)'--output'", panel, re.S).group(1)
        want = [f.strip().strip("'") for f in flags.replace("\n", " ").split(",") if f.strip()]
        want = [w for w in want if not w.startswith("String(")]
        got = shlex.split(line.split("curl.exe\"", 1)[1])
        self.assertEqual([g for g in got if not g.startswith("$")][:len(want)], want, "the same flags as the panel")
        self.assertIn("$pin.max", got)

    def test_no_python_then_the_download_then_step_1_then_it_is_found(self):
        rc, out, err = self.run_ps(block(self.text, "find-python"))
        self.assertEqual((rc, self.found(out)), (0, ""), out + err)
        rc, out, err = self.get_python(self.zip)
        self.assertEqual(rc, 0, out + err)
        py = Path(self.found(out))
        tag = py.parent.name
        self.assertEqual((py.parent.parent, py.name), (self.room / "python", "python.exe"))
        answer = json.loads([x for x in out.splitlines() if x.startswith("{")][-1])
        self.assertEqual((answer["facts"]["private"]["ok"], answer["facts"]["private"]["why"]), (True, "adopted"), answer)
        self.assertEqual(answer["action"]["args"], ["do", "begin", "--side", "codex"], "step 1's 「開始設定」 is next")
        # The same records as the panel's download: its claim, bound; its choice record; the marker.
        claim = (py.parent / ".ai-room-fetch").read_text("ascii")
        self.assertRegex(claim, r"^[0-9a-f]{32}$")
        self.assertEqual(tag, f"{tpp.VERSION}-{claim[:12]}")
        copies = json.loads((self.room / "state" / "python-copies.json").read_text("utf-8"))["copies"]
        self.assertEqual((copies[tag]["state"], copies[tag]["made_here"], copies[tag]["claim"]), ("ours", False, claim))
        choice = json.loads((self.room / "state" / f"python-finish-{tag}.json").read_text("utf-8"))
        self.assertEqual((choice["claim"], choice["used"], choice["why"]), (claim, tag, "adopted"))
        mark = json.loads((py.parent / ".ai-room-python.json").read_text("utf-8"))
        self.assertEqual((mark["ours"], mark["sha256"]), ("discord-ai-room", self.pin["sha256"]))
        self.assertFalse((py.parent / "python.zip.part").exists(), "the download goes once finished")
        # Step 1 with that Python, as the guide's every command starts.
        r = subprocess.run([str(py), "-I", "-B", str(self.lib / "plugin_setup.py"), "do", "begin", "--side", "codex"],
                           capture_output=True, text=True, encoding="utf-8", env=self.env, timeout=180)
        self.assertEqual(json.loads(r.stdout.splitlines()[-1])["state"], "done", r.stdout + r.stderr)
        noted = (self.room / "python.txt").read_text("ascii").strip()  # a form both sides' hooks read
        self.assertTrue(os.path.samefile(self.room / noted if noted.startswith("python\\") else noted, py), noted)
        # The next conversation (or the other side) finds it: no second download.
        rc, out, err = self.run_ps(block(self.text, "find-python"))
        self.assertEqual((rc, self.found(out)), (0, str(py)), out + err)
        # A download that is not the pinned file: refused in the guide's words, nothing finished.
        bad = self.tmp / "bad.zip"
        data = self.zip.read_bytes()
        bad.write_bytes(data[:100] + bytes([data[100] ^ 0xFF]) + data[101:])  # one byte changed
        rc, out, err = self.get_python(bad)
        self.assertNotEqual(rc, 0, out + err)
        self.assertIn("下載的檔案和官方的不一樣", out + err)
        self.assertEqual([p.name for p in (self.room / "python").glob("*/.ai-room-python.json")],
                         [".ai-room-python.json"], "only the first copy is finished")
        rc, out, err = self.run_ps(block(self.text, "find-python"))
        self.assertEqual(self.found(out), str(py))

    def noted(self, out):
        lines = [x for x in out.splitlines() if x.startswith("NOTED=")]
        self.assertLessEqual(len(lines), 1, out)
        return lines[0][len("NOTED="):] if lines else None

    def test_the_python_python_txt_names_is_used_as_it_is_without_a_download(self):
        """A computer already set up with its own Python (the Claude side first, or the old way):
        python.txt names it, there is no copy of the room's own. It is used; nothing is downloaded,
        python.txt stays as it is. Only python.txt is read: no other Python of this computer."""
        own = tpp.embedded(self.tmp / "own py 1")  # a folder with a space in its name
        self.room.mkdir()
        note = self.room / "python.txt"
        note.write_bytes((str(own) + "\r\n").encode("ascii"))
        find = block(self.text, "find-python")
        rc, out, err = self.run_ps(find)
        self.assertEqual((rc, self.found(out), self.noted(out)), (0, str(own), "used"), out + err)
        self.assertEqual(note.read_bytes(), (str(own) + "\r\n").encode("ascii"))
        self.assertFalse((self.room / "python").exists(), "nothing downloaded, nothing made")
        # two lines: only the first counts, as hook.cmd reads it
        note.write_text(f"{own}\r\nC:\\nowhere\\python.exe\r\n", "ascii")
        rc, out, err = self.run_ps(find)
        self.assertEqual((self.found(out), self.noted(out)), (str(own), "used"), out + err)
        # not usable: the file is gone; a Microsoft Store path (never run); it answers for another file
        for line in (str(self.tmp / "gone" / "python.exe"),
                     r"C:\Users\someone\AppData\Local\Microsoft\WindowsApps\python.exe"):
            note.write_text(line + "\n", "ascii")
            rc, out, err = self.run_ps(find)
            self.assertEqual((rc, self.found(out), self.noted(out)), (0, "", "broken " + line), out + err)
        # not a full path, empty, no python.txt: not this computer's own Python; as a computer never set up
        for line in ("python.exe", r"..\own py 1\python.exe", ""):
            note.write_text(line + "\n", "ascii")
            rc, out, err = self.run_ps(find)
            self.assertEqual((rc, self.found(out), self.noted(out)), (0, "", None), out + err)
        note.unlink()
        rc, out, err = self.run_ps(find)
        self.assertEqual((rc, self.found(out), self.noted(out)), (0, "", None), out + err)

    def test_python_txt_broken_falls_back_to_the_rooms_own_copy_and_says_so(self):
        rc, out, err = self.get_python(self.zip)
        py = Path(self.found(out))
        find = block(self.text, "find-python")
        rc, out, err = self.run_ps(find)  # python.txt names the room's own copy (or is not written yet): no NOTED line
        self.assertEqual((self.found(out), self.noted(out)), (str(py), None), out + err)
        gone = str(self.tmp / "gone" / "python.exe")
        (self.room / "python.txt").write_text(gone + "\n", "ascii")
        rc, out, err = self.run_ps(find)
        self.assertEqual((self.found(out), self.noted(out)), (str(py), "broken " + gone), out + err)
        # both there and python.txt names the computer's own: that one (what the hooks run)
        own = tpp.embedded(self.tmp / "own py 2")
        (self.room / "python.txt").write_text(str(own) + "\n", "ascii")
        rc, out, err = self.run_ps(find)
        self.assertEqual((self.found(out), self.noted(out)), (str(own), "used"), out + err)

    def test_a_finished_copy_of_another_pin_is_not_taken(self):
        rc, out, err = self.get_python(self.zip)
        py = Path(self.found(out))
        mark = py.parent / ".ai-room-python.json"
        data = json.loads(mark.read_text("utf-8"))
        mark.write_text(json.dumps({**data, "sha256": "0" * 64}), "utf-8")
        rc, out, err = self.run_ps(block(self.text, "find-python"))
        self.assertEqual(self.found(out), "", "a copy of another pin is downloaded again")


if __name__ == "__main__":
    unittest.main()
