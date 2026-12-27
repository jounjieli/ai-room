"""Tests for the two plugins (plugin/plugin_life.py, plugin/hook.cmd, tools/build_plugins.py).

Everything runs in temporary folders: plugins are built there, and AI_ROOM_HOME points the programs
at a temporary shared folder. Nothing on this computer is touched.

    python -m unittest tests.test_plugins -v
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))
import build_plugins  # noqa: E402

VERSION = (REPO / "VERSION").read_text("utf-8").strip()


def _above(version, part):
    """A version above this one: its next minor (part 1) or its next patch (part 2). The tests that
    make up "a newer plugin" use these, so a new VERSION never lands on a number a test made up
    (2.1.0 did: eleven tests here took NEWER and NEXT_PATCH for newer than this one)."""
    nums = [int(x) for x in version.split(".")]
    nums[part] += 1
    return ".".join(map(str, nums[:part + 1] + [0] * (len(nums) - part - 1)))


NEWER, NEXT_PATCH = _above(VERSION, 1), _above(VERSION, 2)

PY = sys.executable
PYW = str(Path(PY).with_name("pythonw.exe")) if Path(PY).with_name("pythonw.exe").is_file() else PY
NOTEPAD = str(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "notepad.exe")


def our_link(startup, room, side, name):
    """A startup shortcut as setup makes it, written down as setup does (state/startup-<side>.json):
    the MS-SHLLINK layout plugin_life.shell_link reads (a relative target and arguments, UTF-16)."""
    import struct
    target, args = "pythonw.exe", f'-B "{room}/ai_room.py" serve --side {side}'

    def text(t):
        return struct.pack("<H", len(t)) + t.encode("utf-16-le")
    head = struct.pack("<I", 0x4C) + bytes(16) + struct.pack("<I", 0x8 | 0x20 | 0x80) + bytes(52)
    startup.mkdir(parents=True, exist_ok=True)
    data = head + text(target) + text(args) + bytes(4)
    (startup / name).write_bytes(data)
    (room / "state").mkdir(parents=True, exist_ok=True)
    (room / "state" / f"startup-{side}.json").write_text(json.dumps(  # with the whole file's fingerprint
        {"path": str(startup / name), "target": str(startup / target), "args": args,
         "lnk": hashlib.sha256(data).hexdigest()}), "utf-8")


def make_links(folder, links):
    """Real Windows shortcuts, saved by Windows itself (WScript.Shell): {name: (target, arguments)}."""
    folder.mkdir(parents=True, exist_ok=True)

    def q(s):
        return "'" + str(s).replace("'", "''") + "'"
    lines = ["$w = New-Object -ComObject WScript.Shell"]
    for name, (target, args) in links.items():
        lines.append(f"$s = $w.CreateShortcut({q(folder / name)}); $s.TargetPath = {q(target)}; "
                     f"$s.Arguments = {q(args)}; $s.Save()")
    r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", "; ".join(lines)],
                       capture_output=True, text=True, timeout=120)
    if r.returncode != 0 or not all((folder / name).is_file() for name in links):
        raise RuntimeError("could not make the shortcuts: " + r.stderr)


def tree_hash(folder):
    h = hashlib.sha256()
    for p in sorted(Path(folder).rglob("*")):
        h.update(p.relative_to(folder).as_posix().encode())
        if p.is_file():
            h.update(p.read_bytes())
    return h.hexdigest()


class Plugins(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="airoom-plugins-"))
        self.room = self.tmp / "room"
        self.env = dict(os.environ, AI_ROOM_HOME=str(self.room), PYTHONIOENCODING="utf-8",
                        CLAUDE_CONFIG_DIR=str(self.tmp / "claude-home"), CLAUDE_HOME=str(self.tmp / "claude-home"),
                        CODEX_HOME=str(self.tmp / "codex-home"),  # not this computer's apps,
                        APPDATA=str(self.tmp / "appdata"), USERPROFILE=str(self.tmp / "home"))  # startup, tokens
        self.env.pop("CODEX_THREAD_ID", None)
        # Never this computer's desktop app (its own command line) or temp folder (THE STAND-IN).
        self.env.update(LOCALAPPDATA=str(self.tmp / "localappdata"), TEMP=str(self.tmp / "temp"),
                        TMP=str(self.tmp / "temp"))
        (self.tmp / "temp").mkdir(exist_ok=True)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    # -------------------------------------------------------------- helpers

    def plugin(self, tag, side, **overrides):
        """Build one side's plugin into tmp/<tag>/<side> and return its folder."""
        build_plugins.build(self.tmp / tag, sides=(side,), **overrides)
        return self.tmp / tag / side

    def life(self, root, *args, stdin=""):
        r = subprocess.run([PY, "-I", "-B", str(root / "lib" / "plugin_life.py"), *args], input=stdin,
                           capture_output=True, text=True, encoding="utf-8", env=self.env, timeout=60)
        return r.returncode, r.stdout + r.stderr

    def setup_room(self, root, side, *extra):
        self.room.mkdir(parents=True, exist_ok=True)
        (self.room / "config.json").write_text(json.dumps({"machine": "TEST"}), "utf-8")
        rc, out = self.life(root, "ensure", "--side", side, "--create", *extra)
        self.assertEqual(rc, 0, out)
        return out

    def direct_rc(self):
        """What the core answers to an unknown command when run by itself (not 0)."""
        r = subprocess.run([PY, "-B", str(REPO / "core" / "ai_room.py"), "no-such-command"],
                           capture_output=True, env=dict(self.env, AI_ROOM_HOME=str(self.tmp / "direct")))
        self.assertNotEqual(r.returncode, 0)
        return r.returncode

    def change_program(self, root, name):
        """Make this plugin's copy of a program differ from other builds (as a new version would)."""
        path = root / "lib" / name
        path.write_bytes(path.read_bytes() + f"\n# {root.parent.name}\n".encode())
        b = json.loads((root / "lib" / "bundle.json").read_text("utf-8"))
        b["files"][name] = hashlib.sha256(path.read_bytes()).hexdigest()
        (root / "lib" / "bundle.json").write_text(json.dumps(b), "utf-8")

    def sha_of(self, path):
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()

    def rec(self):
        return json.loads((self.room / "plugins.json").read_text("utf-8"))

    def core_version(self):
        text = (self.room / "ai_room.py").read_text("utf-8")
        return build_plugins.core_constants(text)

    # -------------------------------------------------------------- tests

    def test_build_matches_sources(self):
        self.assertEqual(build_plugins.check(), [], "plugins/ is stale: run python tools/build_plugins.py")

    def test_marketplaces_list_only_their_own_plugin(self):
        claude = json.loads((REPO / ".claude-plugin" / "marketplace.json").read_text("utf-8"))
        codex = json.loads((REPO / ".agents" / "plugins" / "marketplace.json").read_text("utf-8"))
        self.assertEqual([p["source"] for p in claude["plugins"]], ["./plugins/claude"])
        self.assertEqual([p["source"]["path"] for p in codex["plugins"]], ["./plugins/codex"])
        self.assertTrue((REPO / "plugins" / "claude" / ".claude-plugin" / "plugin.json").is_file())
        self.assertFalse((REPO / "plugins" / "claude" / ".codex-plugin").exists())
        self.assertTrue((REPO / "plugins" / "codex" / ".codex-plugin" / "plugin.json").is_file())
        self.assertFalse((REPO / "plugins" / "codex" / ".claude-plugin").exists())

    def test_hook_before_setup_does_nothing(self):
        root = self.plugin("a", "claude")
        rc, out = self.life(root, "run", "--side", "claude", "ai_room.py", "wait", "--side", "claude")
        self.assertEqual(rc, 0, out)
        self.assertFalse(self.room.exists())

    def test_setup_then_run_passes_exit_code(self):
        root = self.plugin("a", "claude")
        self.setup_room(root, "claude")
        for name in ("ai_room.py", "ai_room_check.py", "python.txt", "plugins.json"):
            self.assertTrue((self.room / name).is_file(), name)
        self.assertFalse((self.room / "ai_room_manager.py").exists(), "manager only when asked for")
        self.assertTrue((self.room / "python.txt").read_bytes().isascii())
        rc, out = self.life(root, "run", "--side", "claude", "ai_room.py", "no-such-command")
        self.assertEqual(rc, self.direct_rc(), out)  # the program's own refusal, passed on
        rc, out = self.life(root, "run", "--side", "claude", "ai_room_codex.py", "check")
        self.assertEqual(rc, 2, "the other side's programs are not this side's to run")

    def test_second_side_same_version_keeps_core(self):
        claude, codex = self.plugin("a", "claude"), self.plugin("a", "codex")
        self.setup_room(claude, "claude", "--with-manager")
        before = (self.room / "ai_room.py").stat().st_mtime_ns
        rc, out = self.life(codex, "ensure", "--side", "codex", "--create")
        self.assertEqual(rc, 0, out)
        self.assertEqual((self.room / "ai_room.py").stat().st_mtime_ns, before)
        self.assertTrue((self.room / "ai_room_codex.py").is_file())
        self.assertTrue((self.room / "ai_room_manager.py").is_file())
        rec = self.rec()
        self.assertEqual(set(rec["sides"]), {"claude", "codex"})
        self.assertEqual(rec["sides"]["claude"]["manager"], True)

    def test_newer_core_waits_for_the_other_side(self):
        old_claude, codex = self.plugin("a", "claude"), self.plugin("a", "codex")
        self.setup_room(old_claude, "claude")
        self.assertEqual(self.life(codex, "ensure", "--side", "codex", "--create")[0], 0)
        new_claude = self.plugin("b", "claude", version=NEWER, core_version=NEWER, core_api=2,
                                 needs={"claude": [2, 2]})
        rc, out = self.life(new_claude, "ensure", "--side", "claude")
        self.assertEqual(rc, 1, out)
        self.assertEqual(self.core_version()[0], VERSION, "core kept: codex cannot use API 2")
        problem = json.loads((self.room / "state" / "plugin-claude.json").read_text("utf-8"))["text"]
        self.assertIn("codex", problem)
        rc, out = self.life(new_claude, "run", "--side", "claude", "ai_room.py", "no-such-command")
        self.assertEqual(rc, 0, "a side that cannot use the core does not run it")
        self.assertEqual(self.life(codex, "ensure", "--side", "codex")[0], 0, "codex goes on as before")
        # codex updates to a version that can use API 2: now the swap goes through
        new_codex = self.plugin("c", "codex", version=NEWER, core_version=NEWER, core_api=2,
                                needs={"codex": [1, 2]})
        self.assertEqual(self.life(new_codex, "ensure", "--side", "codex")[0], 0)
        self.assertEqual(self.core_version()[:2], (NEWER, 2))
        self.assertEqual(self.life(new_claude, "ensure", "--side", "claude")[0], 0)

    def test_old_plugin_never_goes_backwards(self):
        old = self.plugin("a", "claude")
        new = self.plugin("b", "claude", version=NEWER, core_version=NEWER)
        self.setup_room(old, "claude", "--with-manager")
        rc, out = self.life(new, "ensure", "--side", "claude")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.core_version()[0], NEWER)
        self.assertTrue(any((self.room / "backup").iterdir()), "the replaced core is backed up")
        # a conversation opened before the update ends a turn: its hook runs the old plugin
        rc, out = self.life(old, "run", "--side", "claude", "ai_room.py", "no-such-command")
        self.assertEqual(rc, self.direct_rc(), out)
        self.assertEqual(self.core_version()[0], NEWER)
        rec = self.rec()["sides"]["claude"]
        self.assertEqual((rec["version"], rec["root"]), (NEWER, str(new)))

    def early(self, tag, side):
        """A plugin as the early 2.0.0 builds were: the same version number as 2.0.0, other programs."""
        root = self.plugin(tag, side, version="2.0.0", core_version="2.0.0")
        for name in ("ai_room.py", "plugin_life.py"):
            self.change_program(root, name)
            b = json.loads((root / "lib" / "bundle.json").read_text("utf-8"))
            b["core"]["files"][name] = b["files"][name]
            (root / "lib" / "bundle.json").write_text(json.dumps(b), "utf-8")
        return root

    def test_an_early_2_0_0_core_is_replaced_in_either_order(self):
        self.assertNotEqual(VERSION, "2.0.0", "this version must be above the early 2.0.0 builds")
        for first in ("claude", "codex"):
            with self.subTest(first=first):
                shutil.rmtree(self.room, ignore_errors=True)
                early = {side: self.early(f"early-{first}", side) for side in ("claude", "codex")}
                new = {side: self.plugin(f"new-{first}", side) for side in ("claude", "codex")}
                self.setup_room(early["claude"], "claude")
                self.assertEqual(self.life(early["codex"], "ensure", "--side", "codex", "--create")[0], 0)
                then = first, "codex" if first == "claude" else "claude"
                rc, out = self.life(new[then[0]], "ensure", "--side", then[0])
                self.assertEqual(rc, 0, out)
                want = json.loads((new[first] / "lib" / "bundle.json").read_text("utf-8"))["core"]["files"]
                for name in ("ai_room.py", "plugin_life.py", "ai_room_check.py"):
                    self.assertEqual(self.sha_of(self.room / name), want[name], name)
                self.assertEqual(self.life(new[then[1]], "ensure", "--side", then[1])[0], 0)
                # A conversation opened before the update ends a turn: its early hook changes nothing.
                for side in ("claude", "codex"):
                    rc, out = self.life(early[side], "run", "--side", side, "ai_room.py", "no-such-command")
                    self.assertEqual(rc, self.direct_rc(), out)
                    self.assertEqual(self.life(early[side], "ensure", "--side", side)[0], 0)
                for name in ("ai_room.py", "plugin_life.py"):
                    self.assertEqual(self.sha_of(self.room / name), want[name], f"{name} not put back")
                self.assertEqual(self.rec()["core"]["version"], VERSION)

    def test_legacy_codex_counts_as_api_0_to_1(self):
        self.room.mkdir(parents=True)
        legacy = build_plugins.patched_core((REPO / "core" / "ai_room.py").read_text("utf-8"))
        legacy = legacy.replace(f'CORE_VERSION = "{VERSION}"', "").replace("CORE_API = 1", "").replace("DATA_FORMAT = 1", "")
        (self.room / "ai_room.py").write_text(legacy, "utf-8")
        (self.room / "ai_room_codex.py").write_text("# 1.9.10\n", "utf-8")
        (self.room / "installed.json").write_text(json.dumps({"sides": {"codex": {"version": "1.9.10"}}}), "utf-8")
        api2 = self.plugin("b", "claude", version=NEWER, core_version=NEWER, core_api=2,
                           needs={"claude": [2, 2]})
        self.setup_room_without_ensure()
        rc, out = self.life(api2, "ensure", "--side", "claude", "--create")
        self.assertEqual(rc, 1, out)
        self.assertEqual(self.core_version()[1], 0, "1.9.10's codex cannot use API 2: core kept")
        api1 = self.plugin("a", "claude")
        rc, out = self.life(api1, "ensure", "--side", "claude")
        self.assertEqual(rc, 1, "the newer claude plugin is still here: the older one changes nothing")
        shutil.rmtree(api2)  # the API-2 plugin is removed: going back to the older one works
        rc, out = self.life(api1, "ensure", "--side", "claude")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.core_version()[:2], (VERSION, 1), "API 1 keeps what 1.9.10 uses")
        legacy_record = json.loads((self.room / "installed.json").read_text("utf-8"))
        self.assertEqual(legacy_record["sides"]["codex"]["version"], "1.9.10", "installed.json left alone")

    def setup_room_without_ensure(self):
        (self.room / "config.json").write_text(json.dumps({"machine": "TEST"}), "utf-8")

    def test_plugin_folders_are_never_written(self):
        claude, codex = self.plugin("a", "claude"), self.plugin("a", "codex")
        before = (tree_hash(claude), tree_hash(codex))
        self.setup_room(claude, "claude", "--with-manager")
        self.life(codex, "ensure", "--side", "codex", "--create")
        self.life(claude, "run", "--side", "claude", "ai_room.py", "no-such-command")
        self.life(codex, "status", "--side", "codex", "--json")
        self.life(claude, "uninstall", "--side", "claude")
        self.assertEqual((tree_hash(claude), tree_hash(codex)), before)
        self.assertFalse(list(self.tmp.joinpath("a").rglob("__pycache__")))

    def test_uninstall_one_side_then_the_last(self):
        claude, codex = self.plugin("a", "claude"), self.plugin("a", "codex")
        self.setup_room(claude, "claude", "--with-manager")
        self.life(codex, "ensure", "--side", "codex", "--create")
        state = self.room / "state"
        c_id, x_id = "11111111-2222-3333-4444-555555555555", "66666666-7777-8888-9999-000000000000"
        (self.room / "registry.json").write_text(json.dumps({"version": 1, "sessions": [
            {"side": "claude", "session": c_id, "label": "Claude-甲"},
            {"side": "codex", "session": x_id, "label": "Codex-乙"}]}), "utf-8")
        for rel in (f"inbox/{c_id}.jsonl", f"read/{c_id}.json", f"inbox/{x_id}.jsonl", f"idle/{x_id}.json",
                    "poll-cursor-claude.json", "control-claude.json", "poll-cursor-codex.json",
                    "roster-msg-claude.json", "manager.log", "codex-app.json", "roles-sync.json"):
            (state / rel).parent.mkdir(parents=True, exist_ok=True)
            (state / rel).write_text("{}", "utf-8")
        (self.room / "local.md").write_text("這台的說明\n", "utf-8")

        rc, out = self.life(claude, "uninstall", "--side", "claude", "--json")
        self.assertEqual(rc, 0, out)
        rep = json.loads(out)
        self.assertEqual(rep["conversations"], 1)
        self.assertFalse((self.room / "ai_room_manager.py").exists())
        for rel in (f"inbox/{c_id}.jsonl", f"read/{c_id}.json", "poll-cursor-claude.json",
                    "control-claude.json", "manager.log", "roster-msg-claude.json"):
            self.assertFalse((state / rel).exists(), rel)
        for rel in (f"inbox/{x_id}.jsonl", f"idle/{x_id}.json", "poll-cursor-codex.json", "codex-app.json",
                    "roles-sync.json"):
            self.assertTrue((state / rel).exists(), rel)
        self.assertTrue((self.room / "ai_room.py").exists(), "codex still uses the core")
        reg = json.loads((self.room / "registry.json").read_text("utf-8"))["sessions"]
        self.assertEqual([s["side"] for s in reg], ["codex"])
        self.assertEqual(set(self.rec()["sides"]), {"codex"})

        rc, out = self.life(codex, "uninstall", "--side", "codex", "--json")
        rep = json.loads(out)
        self.assertTrue(rep["core_removed"], out)
        for name in ("ai_room.py", "ai_room_check.py", "ai_room_codex.py", "python.txt", "plugins.json"):
            self.assertFalse((self.room / name).exists(), name)
        self.assertTrue((self.room / "config.json").exists() and (self.room / "local.md").exists())
        kept = {Path(p).name for p in rep["kept_for_you"]}
        self.assertEqual(kept, {"config.json", "local.md"}, "the owner's; the emptied registry is not")
        self.assertFalse((self.room / "registry.json").exists(), "emptied, it went with the last side")
        self.assertIn(str(self.room / "registry.json"), rep["cleared"])

    def test_old_installer_refuses_after_plugins(self):
        claude = self.plugin("a", "claude")
        self.setup_room(claude, "claude")
        before = tree_hash(self.room)
        env = dict(self.env, CODEX_HOME=str(self.tmp / "codex"), CLAUDE_HOME=str(self.tmp / "claude-home"))
        r = subprocess.run([PY, "-B", str(REPO / "tools" / "install.py"), "--side", "codex"], capture_output=True,
                           text=True, encoding="utf-8", env=env, timeout=60)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("外掛版", r.stdout)
        self.assertEqual(tree_hash(self.room), before)

    def test_uninstall_lists_an_edited_program(self):
        codex = self.plugin("a", "codex")
        self.setup_room(codex, "codex")
        with open(self.room / "ai_room_codex.py", "a", encoding="utf-8") as f:
            f.write("\n# edited here\n")
        rep = json.loads(self.life(codex, "uninstall", "--side", "codex", "--json")[1])
        self.assertTrue((self.room / "ai_room_codex.py").exists())
        self.assertEqual([Path(p).name for p in rep["changed"]], ["ai_room_codex.py"])

    def test_dry_run_changes_nothing(self):
        claude = self.plugin("a", "claude")
        self.setup_room(claude, "claude")
        before = tree_hash(self.room)
        rep = json.loads(self.life(claude, "uninstall", "--side", "claude", "--dry-run", "--json")[1])
        self.assertTrue(rep["removed"])
        self.assertEqual(tree_hash(self.room), before)

    # -------------------------------------------------------------- data format (rule 3)

    def old_core_writes(self, root):
        """A program with this plugin's core, already running, writes a shared file."""
        code = ("import sys; sys.path.insert(0, sys.argv[1]); import ai_room as a;"
                "a.write_json(a.STATE / 'probe.json', {'x': 1})")
        return subprocess.run([PY, "-I", "-B", "-c", code, str(root / "lib")], capture_output=True, text=True,
                              encoding="utf-8", env=self.env, timeout=30)

    def test_newer_data_format_stops_older_programs(self):
        old = self.plugin("a", "claude")
        self.setup_room(old, "claude")
        self.assertFalse((self.room / "format.json").exists(), "format 1 is the format of 1.9.x: no note")
        self.assertEqual(self.old_core_writes(old).returncode, 0)
        new = self.plugin("b", "claude", version=NEWER, core_version=NEWER, data_format=2)
        rc, out = self.life(new, "ensure", "--side", "claude")
        self.assertEqual(rc, 0, out)
        self.assertEqual(json.loads((self.room / "format.json").read_text("utf-8"))["format"], 2)
        (self.room / "state" / "probe.json").unlink()
        r = self.old_core_writes(old)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("第 2 版", r.stderr)
        self.assertFalse((self.room / "state" / "probe.json").exists(), "the older program stopped before writing")
        self.assertEqual(self.old_core_writes(new).returncode, 0, "the newer one writes")
        rc, out = self.life(new, "uninstall", "--side", "claude", "--json")
        self.assertFalse((self.room / "format.json").exists(), "removed with the core: " + out)

    def test_core_older_than_the_data_is_not_put_in(self):
        self.room.mkdir(parents=True)
        (self.room / "format.json").write_text(json.dumps({"format": 2}), "utf-8")
        claude = self.plugin("a", "claude")
        rc, out = self.life(claude, "ensure", "--side", "claude", "--create")
        self.assertEqual(rc, 1, out)
        self.assertIn("第 2 版", out)
        self.assertFalse((self.room / "ai_room.py").exists())

    # -------------------------------------------------------------- the second side joins (rule 1)

    def core_config(self, root):
        code = ("import sys, json; sys.path.insert(0, sys.argv[1]); import ai_room as a;"
                "print(json.dumps(a.config().get('allow') or []))")
        r = subprocess.run([PY, "-I", "-B", "-c", code, str(root / "lib")], capture_output=True, text=True,
                           encoding="utf-8", env=self.env, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        return set(json.loads(r.stdout))

    def test_second_side_adds_its_own_bot(self):
        claude, codex = self.plugin("a", "claude"), self.plugin("a", "codex")
        self.setup_room(claude, "claude")
        jj, claude_bot, codex_bot = "300000000000000001", "400000000000000001", "400000000000000002"
        cfg = {"guild": "100000000000000001", "main": "200000000000000001", "humans": [jj],
               "allow": [jj, claude_bot]}
        (self.room / "config.json").write_text(json.dumps(cfg), "utf-8")
        before = (self.room / "config.json").read_bytes()
        self.assertEqual(self.life(codex, "ensure", "--side", "codex", "--create")[0], 0)
        rc, out = self.life(codex, "allow", "--side", "codex", "--bot", codex_bot, "--guild", "100000000000000009")
        self.assertEqual(rc, 1, out)
        self.assertIn("同一個伺服器", out)
        self.assertFalse((self.room / "allow.json").exists(), "another server: nothing written")
        rc, out = self.life(codex, "allow", "--side", "codex", "--bot", codex_bot, "--guild", cfg["guild"])
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.core_config(claude), {jj, claude_bot, codex_bot})
        self.assertEqual((self.room / "config.json").read_bytes(), before, "config.json is the owner's: untouched")
        (self.room / "config.json").write_text(json.dumps({**cfg, "allow": []}), "utf-8")
        self.assertEqual(self.core_config(claude), set(), "no allow list in use: still open to everyone")
        rep = json.loads(self.life(codex, "uninstall", "--side", "codex", "--json")[1])
        self.assertEqual(rep["allow_removed"], codex_bot)
        self.assertFalse((self.room / "allow.json").exists(), "its only entry was codex's")

    # -------------------------------------------------------------- the always-on programs (rule 7)

    def resident(self, side, now):
        """What an always-on program is told, asking the copy of plugin_life.py in the shared folder."""
        code = ("import sys; sys.path.insert(0, sys.argv[1]); import plugin_life as p;"
                "print(p.resident_check(sys.argv[2], float(sys.argv[3])))")
        r = subprocess.run([PY, "-I", "-B", "-c", code, str(self.room), side, str(now)], capture_output=True,
                           text=True, encoding="utf-8", env=self.env, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.strip()

    def codex_app_version(self, version):
        """The Codex app's cache holding this plugin at one version (None: no version at all)."""
        cache = self.tmp / "codex-home" / "plugins" / "cache" / "ai-room" / "discord-ai-room"
        shutil.rmtree(cache, ignore_errors=True)
        (self.tmp / "codex-home" / "plugins").mkdir(parents=True, exist_ok=True)
        if version:
            (cache / version / ".codex-plugin").mkdir(parents=True)
            (cache / version / ".codex-plugin" / "plugin.json").write_text("{}", "utf-8")

    def test_plugin_life_is_put_in_the_shared_folder(self):
        claude = self.plugin("a", "claude")
        self.setup_room(claude, "claude")
        self.assertEqual(self.sha_of(self.room / "plugin_life.py"), self.sha_of(claude / "lib" / "plugin_life.py"))
        self.assertEqual(self.rec()["sides"]["claude"]["app_home"], str(self.tmp / "claude-home"))

    def test_update_or_a_moment_without_the_plugin_is_not_a_removal(self):
        codex = self.plugin("a", "codex")
        self.setup_room(codex, "codex")
        self.codex_app_version(None)
        self.assertEqual(self.resident("codex", 1000), "run", "never seen installed: not judged")
        self.assertEqual(self.resident("codex", 2000), "run")
        self.codex_app_version("2.0.0")
        self.assertEqual(self.resident("codex", 3000), "run")
        self.codex_app_version(NEWER)  # an update swaps the version folder
        self.assertEqual(self.resident("codex", 3600), "run")
        self.codex_app_version(None)  # a moment between taking the old one away and putting the new one in
        self.assertEqual(self.resident("codex", 4000), "run")
        self.codex_app_version(NEWER)
        self.assertEqual(self.resident("codex", 4700), "run", "back again: the clock starts over")
        self.codex_app_version(None)
        self.assertEqual(self.resident("codex", 5000), "run")
        self.assertEqual(self.resident("codex", 5500), "run", "seen gone twice, but not ten minutes apart")
        self.assertIn("codex", self.rec()["sides"], "nothing cleaned while judging")
        self.assertEqual(self.resident("codex", 5600), "removed")

    def test_not_sure_in_between_starts_the_count_over(self):
        codex = self.plugin("a", "codex")
        self.setup_room(codex, "codex")
        self.codex_app_version("2.0.0")
        self.assertEqual(self.resident("codex", 1000), "run")
        self.codex_app_version(None)
        self.assertEqual(self.resident("codex", 2000), "run")
        shutil.rmtree(self.tmp / "codex-home" / "plugins")  # the app's record cannot be told for a moment
        self.assertEqual(self.resident("codex", 2400), "run")
        self.codex_app_version(None)
        self.assertEqual(self.resident("codex", 2700), "run", "gone, not sure, gone: not twice in a row")
        self.assertEqual(self.resident("codex", 3400), "removed")

    def test_a_program_too_old_for_the_data_leaves_the_inbox_whole(self):
        claude = self.plugin("a", "claude")
        self.setup_room(claude, "claude")
        sid = "11111111-2222-3333-4444-555555555555"
        inbox = self.room / "state" / "inbox" / f"{sid}.jsonl"
        inbox.parent.mkdir(parents=True, exist_ok=True)
        inbox.write_text('{"channel": "1", "id": "2"}\n', "utf-8")
        (self.room / "format.json").write_text(json.dumps({"format": 2}), "utf-8")
        for verb in ("take_inbox", "check"):
            code = ("import sys, json; sys.path.insert(0, sys.argv[1]); import ai_room as r; "
                    + ("r.take_inbox(sys.argv[2])" if verb == "take_inbox" else
                       "r.cmd_check(None, {'session_id': sys.argv[2], 'hook_event_name': 'PostToolUse'})"))
            r = subprocess.run([PY, "-I", "-B", "-c", code, str(self.room), sid], capture_output=True,
                               text=True, encoding="utf-8", env=self.env, timeout=30)
            self.assertNotEqual(r.returncode, 0, verb)
            self.assertIn("第 2 版", r.stderr, verb)
            self.assertEqual(inbox.read_text("utf-8"), '{"channel": "1", "id": "2"}\n', verb)
            self.assertEqual(sorted(p.name for p in inbox.parent.iterdir()), [inbox.name], "nothing moved aside")

    def test_updating_both_plugins_while_an_always_on_program_runs_takes_nothing_away(self):
        claude, codex = self.plugin("a", "claude"), self.plugin("a", "codex")
        self.setup_room(claude, "claude", "--with-manager")
        self.assertEqual(self.life(codex, "ensure", "--side", "codex", "--create")[0], 0)
        home = self.tmp / "claude-home"
        (home / "plugins").mkdir(parents=True)
        (home / "plugins" / "installed_plugins.json").write_text(json.dumps(
            {"version": 2, "plugins": {"discord-ai-room@ai-room": [{"version": "2.0.0"}]}}), "utf-8")
        self.codex_app_version("2.0.0")
        for side in ("claude", "codex"):
            self.assertEqual(self.resident(side, 1000), "run")
        stop = self.tmp / "stop-resident"
        code = "\n".join([  # what the core's always-on loop looks at on every round, for both sides
            "import sys, time; from pathlib import Path; sys.path.insert(0, sys.argv[1]); import ai_room as room",
            "print('started', flush=True)",
            "while not Path(sys.argv[2]).exists():",
            "    for side in ('claude', 'codex'):",
            "        if room.side_removed(side): print('ended', side, flush=True); sys.exit(0)",
            "    time.sleep(0.05)",
            "print('ran on', flush=True)"])
        p = subprocess.Popen([PY, "-I", "-B", "-c", code, str(self.room), str(stop)], stdout=subprocess.PIPE,
                             text=True, env=self.env)
        try:
            self.assertEqual(p.stdout.readline().strip(), "started")
            new = {side: self.plugin("b", side, version=NEXT_PATCH) for side in ("claude", "codex")}
            self.change_program(new["claude"], "ai_room_manager.py")
            self.change_program(new["codex"], "ai_room_codex.py")
            (home / "plugins" / "installed_plugins.json").write_text(json.dumps(
                {"version": 2, "plugins": {"discord-ai-room@ai-room": [{"version": NEXT_PATCH}]}}), "utf-8")
            self.codex_app_version(NEXT_PATCH)
            for side, root in new.items():  # the next hook of each side runs from the new plugin
                rc, out = self.life(root, "ensure", "--side", side)
                self.assertEqual(rc, 0, out)
            stop.write_text("", "utf-8")
            self.assertEqual(p.wait(timeout=10), 0)
            self.assertEqual(p.stdout.readline().strip(), "ran on", "an update never ends the program")
        finally:
            p.kill()
            p.stdout.close()
        rec = self.rec()
        for side, name in (("claude", "ai_room_manager.py"), ("codex", "ai_room_codex.py")):
            self.assertEqual(rec["sides"][side]["version"], NEXT_PATCH, side)
            self.assertEqual(self.sha_of(self.room / name), self.sha_of(new[side] / "lib" / name))
            self.assertEqual(self.resident(side, 5000), "run", side)
            self.assertFalse((self.room / "state" / f"removed-{side}.json").exists())

    def test_the_settings_folder_written_down_at_setup_is_the_one_looked_at(self):
        """CLAUDE_CONFIG_DIR / CODEX_HOME: the always-on program, or the other app's conversation,
        may not have the variable the app was started with."""
        claude, codex = self.both_set_up()
        home = self.tmp / "claude-home"
        (home / "plugins").mkdir(parents=True)
        (home / "plugins" / "installed_plugins.json").write_text(json.dumps(
            {"version": 2, "plugins": {"discord-ai-room@ai-room": [{}]}}), "utf-8")
        plain = {k: v for k, v in self.env.items() if k not in ("CLAUDE_CONFIG_DIR", "CLAUDE_HOME", "CODEX_HOME")}
        code = ("import sys; sys.path.insert(0, sys.argv[1]); import plugin_life as p;"
                "print(p.resident_check('claude', float(sys.argv[2])))")

        def check(now):
            r = subprocess.run([PY, "-I", "-B", "-c", code, str(self.room), str(now)], capture_output=True,
                               text=True, encoding="utf-8", env=plain, timeout=30)
            return r.stdout.strip() or r.stderr
        self.assertEqual(check(1000), "run")
        (home / "plugins" / "installed_plugins.json").write_text(json.dumps({"version": 2, "plugins": {}}), "utf-8")
        self.assertEqual(check(2000), "run")
        self.assertEqual(check(2700), "removed", "the app's own folder, not the default one")
        env, log = self.apps_with_the_plugin()
        env = {k: v for k, v in env.items() if k != "CODEX_HOME"}
        rc, out = self.life_in(env, claude, "uninstall", "--side", "claude", "--both", "--json")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.asked(log), [["codex", "plugin", "--help"], ["codex", "plugin", "remove", "discord-ai-room@ai-room"]])
        lines = [json.loads(x) for x in log.read_text("utf-8").splitlines()]
        self.assertTrue(all(x[-1] == str(self.tmp / "codex-home") for x in lines), lines)

    def test_both_sides_set_up_at_the_same_moment(self):
        claude, codex = self.plugin("a", "claude"), self.plugin("a", "codex")
        self.room.mkdir(parents=True, exist_ok=True)
        (self.room / "config.json").write_text(json.dumps({"machine": "TEST"}), "utf-8")
        procs = [subprocess.Popen([PY, "-I", "-B", str(root / "lib" / "plugin_life.py"), "ensure", "--side", side,
                                   "--create"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                  encoding="utf-8", env=self.env)
                 for root, side in ((claude, "claude"), (codex, "codex"))]
        outs = [(p.wait(timeout=90), p.stdout.read()) for p in procs]
        for p in procs:
            p.stdout.close()
        for rc, out in outs:
            self.assertEqual(rc, 0, out)
        self.assertEqual(set(self.rec()["sides"]), {"claude", "codex"})
        for name in ("ai_room.py", "ai_room_check.py", "plugin_life.py", "ai_room_codex.py"):
            self.assertEqual(self.sha_of(self.room / name), self.sha_of(codex / "lib" / name), name)
        self.assertEqual([p.name for p in self.room.rglob("*.tmp")], [], "no half-written file left")

    def test_a_computer_with_one_side_is_left_clean(self):
        claude = self.plugin("a", "claude")
        self.setup_room(claude, "claude", "--with-manager")
        rc, out = self.life(claude, "uninstall", "--side", "claude", "--json")
        self.assertEqual(rc, 0, out)
        rep = json.loads(out)
        self.assertTrue(rep["core_removed"])
        left = sorted(p.name for p in self.room.iterdir())
        self.assertEqual(left, ["config.json"], "only what the owner wrote: the lock and the note went, then state/")
        self.assertEqual([Path(p).name for p in rep["kept_for_you"]], ["config.json"])
        state = self.room / "state"
        self.assertEqual(rep["cleared"], [str(state / "removed-claude.json"), str(state / "install.lock"), str(state)])

    def test_turned_off_stops_and_removes_nothing(self):
        claude = self.plugin("a", "claude")
        self.setup_room(claude, "claude")
        home = self.tmp / "claude-home"
        (home / "plugins").mkdir(parents=True)
        (home / "plugins" / "installed_plugins.json").write_text(json.dumps(
            {"version": 2, "plugins": {"discord-ai-room@ai-room": [{"version": "2.0.0"}]}}), "utf-8")
        self.assertEqual(self.resident("claude", 1000), "run")
        (home / "settings.json").write_text(json.dumps({"enabledPlugins": {"discord-ai-room@ai-room": False}}), "utf-8")
        self.assertEqual(self.resident("claude", 2000), "stop")
        self.assertEqual(self.resident("claude", 9000), "stop")
        self.assertIn("claude", self.rec()["sides"])
        (home / "plugins" / "installed_plugins.json").write_text("{not json", "utf-8")
        self.assertEqual(self.resident("claude", 20000), "run", "unreadable: cannot tell, changes nothing")
        self.assertEqual(self.resident("claude", 30000), "run")

    def claude_app(self, installed):
        home = self.tmp / "claude-home"
        (home / "plugins").mkdir(parents=True, exist_ok=True)
        (home / "plugins" / "installed_plugins.json").write_text(json.dumps(
            {"version": 2, "plugins": {"discord-ai-room@ai-room": [{}]} if installed else {}}), "utf-8")

    def cleaner_claim(self, side, gen=None):
        """What start_cleanup writes when an always-on program judged the plugin removed."""
        mine = self.rec()["sides"][side]
        (self.room / "state" / f"plugin-cleanup-{side}.json").write_text(json.dumps(
            {"by": 0, "gen": mine["gen"] if gen is None else gen, "app_home": mine["app_home"]}), "utf-8")

    def run_cleaner(self, side):
        r = subprocess.run([PY, "-I", "-B", str(self.room / "plugin_life.py"), "cleanup", "--side", side],
                           capture_output=True, text=True, encoding="utf-8", env=self.env, timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return json.loads(next((self.room / "trash").rglob(f"removed-{side}-*.json")).read_text("utf-8"))

    def test_the_cleaner_takes_nothing_once_the_plugin_is_back(self):
        claude = self.plugin("a", "claude")
        self.setup_room(claude, "claude")
        self.claude_app(installed=False)
        self.cleaner_claim("claude")
        self.claude_app(installed=True)  # put back in the app before the cleaner got to it
        report = self.run_cleaner("claude")
        self.assertTrue(report.get("abandoned"), report)
        self.assertIn("claude", self.rec()["sides"])
        self.assertTrue((self.room / "ai_room.py").exists())

    def test_the_cleaner_takes_nothing_after_an_install_in_between(self):
        claude = self.plugin("a", "claude")
        self.setup_room(claude, "claude")
        self.claude_app(installed=False)
        self.cleaner_claim("claude")
        self.setup_room(claude, "claude")  # set up again: a new install, the judgement is stale
        report = self.run_cleaner("claude")
        self.assertTrue(report.get("abandoned"), report)
        self.assertIn("claude", self.rec()["sides"])

    def test_a_held_file_is_tried_again_only_as_it_was(self):
        self.room.mkdir(parents=True, exist_ok=True)
        held, same = self.room / "held.py", self.room / "same.py"
        held.write_text("installed again\n", "utf-8")
        same.write_text("as it was\n", "utf-8")
        code = "\n".join([
            "import sys, json; sys.path.insert(0, sys.argv[1]); import plugin_life as p",
            "held, same = sys.argv[2], sys.argv[3]",
            "first = {'id': '0123456789abcdef', 'in_use': [held, same], 'in_use_sha': {held: '0' * 64, same: p.sha(p.Path(same))}}",
            "p.write_record('claude', p.record_of('claude', p.normal(dict(first, files={}))))  # the round's first list",
            "rep = {'side': 'claude', 'removed': [], 'in_use': [held, same], 'in_use_sha': first['in_use_sha']}",
            "print(p.retry_in_use(rep, lambda: True)); print(json.dumps(rep))",
            "rep2 = {'side': 'claude', 'removed': [], 'in_use': [same]}",
            "print(p.retry_in_use(rep2, lambda: False))"])
        r = subprocess.run([PY, "-I", "-B", "-c", code, str(self.plugin("a", "claude") / "lib"), str(held), str(same)],
                           capture_output=True, text=True, encoding="utf-8", env=self.env, timeout=60)
        lines = r.stdout.splitlines()
        self.assertEqual(lines[0], "True", r.stderr)
        rep = json.loads(lines[1])
        self.assertTrue(held.exists(), "something else is at that path now: left alone")
        self.assertEqual(rep["removed"], [str(same)])
        self.assertFalse(same.exists())
        self.assertEqual(lines[2], "False", "set up again or back in the app: stop trying")

    # A file held by a real Win32 handle (Python's open shares read and write, not delete: the first
    # delete answers 32); at retry's first wait the handle is let go and, with "edit", the file changed.
    HELD = "\n".join([
        "import sys, json, time; sys.path.insert(0, sys.argv[1]); import plugin_life as p",
        "target, how, edit = p.Path(sys.argv[2]), sys.argv[3], sys.argv[4] == 'edit'",
        "held, real, let_go = open(target, 'rb'), time.sleep, []",
        "def sleep(s):",
        "    if not let_go:",
        "        try:",
        "            target.unlink()",
        "            raise SystemExit('the handle did not block the delete')",
        "        except PermissionError:",
        "            pass",
        "        held.close(); let_go.append(1)",
        "        if edit:",
        "            target.write_bytes(target.read_bytes() + b'\\r\\n# the owner added this line\\r\\n')",
        "    real(min(s, 0.01))",
        "p.time.sleep = sleep",
        "if how == 'uninstall':",
        "    rep = p.uninstall(sys.argv[5])",
        "elif how == 'cleanup':",
        "    rep = p.cleanup(sys.argv[5], retry_for=0)",
        "else:  # the cleaner's later try at what was held, as the round's first list has it",
        "    rep = {'side': 'claude', 'removed': [], 'in_use': [str(target)], 'in_use_sha': {str(target): sys.argv[5]}}",
        "    p.write_record('claude', p.record_of('claude', p.normal({'id': '0123456789abcdef', 'files': {},",
        "                                                             'in_use': rep['in_use'], 'in_use_sha': rep['in_use_sha']})))",
        "    p.retry_in_use(rep, lambda: True)",
        "print(json.dumps({'let_go': bool(let_go), 'rep': rep}, ensure_ascii=False))"])

    def held_run(self, root_lib, target, how, edit, arg):
        r = subprocess.run([PY, "-I", "-B", "-c", self.HELD, str(root_lib), str(target), how,
                            "edit" if edit else "keep", arg],
                           capture_output=True, text=True, encoding="utf-8", env=self.env, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        out = json.loads(r.stdout.splitlines()[-1])
        self.assertTrue(out["let_go"], "the held file was tried and waited for")
        return out["rep"]

    def startup_link(self, side):
        startup = self.tmp / "appdata" / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
        name = "AI Room Claude (plugin).lnk" if side == "claude" else "AI Room Codex (plugin).lnk"
        our_link(startup, self.room, side, name)
        return startup / name

    def test_a_held_program_changed_before_its_release_is_kept(self):
        claude = self.plugin("a", "claude")
        for edit in (True, False):
            with self.subTest(edit=edit):
                shutil.rmtree(self.room, ignore_errors=True)
                self.setup_room(claude, "claude", "--with-manager")
                manager = self.room / "ai_room_manager.py"
                rep = self.held_run(claude / "lib", manager, "uninstall", edit, "claude")
                self.assertEqual(manager.exists(), edit, rep)
                self.assertEqual(str(manager) in rep["changed"], edit, rep)
                self.assertEqual(str(manager) in rep["removed"], not edit, rep)
                self.assertNotIn(str(manager), rep["in_use"])
                if edit:
                    self.assertIn("# the owner added this line", manager.read_text("utf-8"))

    def test_a_held_startup_shortcut_rewritten_before_its_release_is_kept(self):
        claude = self.plugin("a", "claude")
        for how in ("uninstall", "cleanup"):
            for edit in (True, False):
                with self.subTest(how=how, edit=edit):
                    shutil.rmtree(self.room, ignore_errors=True)
                    shutil.rmtree(self.tmp / "appdata", ignore_errors=True)
                    shutil.rmtree(self.tmp / "claude-home", ignore_errors=True)
                    self.setup_room(claude, "claude")
                    link = self.startup_link("claude")
                    if how == "cleanup":
                        self.claude_app(installed=False)
                        self.cleaner_claim("claude")
                    rep = self.held_run(self.room if how == "cleanup" else claude / "lib", link, how, edit, "claude")
                    self.assertEqual(link.exists(), edit, rep)
                    self.assertEqual(str(link) in rep["changed"], edit, rep)
                    self.assertNotIn(str(link), rep["in_use"])
                    if how == "cleanup":
                        self.assertEqual(rep["shortcut_removed"], None if edit else str(link))

    def test_the_cleaners_later_try_keeps_a_file_changed_while_it_waits(self):
        claude = self.plugin("a", "claude")
        self.setup_room(claude, "claude")
        for edit in (True, False):
            with self.subTest(edit=edit):
                f = self.room / "state" / "manager.log"
                f.write_text("as the first try found it\n", "utf-8")
                rep = self.held_run(claude / "lib", f, "later", edit, self.sha_of(f))
                self.assertEqual(f.exists(), edit, rep)
                self.assertEqual(rep.get("changed", []), [str(f)] if edit else [])
                self.assertEqual(rep["removed"], [] if edit else [str(f)])
                self.assertEqual(rep["in_use"], [])

    def test_a_folder_goes_only_once_empty_and_each_file_only_as_listed(self):
        claude = self.plugin("a", "claude")
        self.setup_room(claude, "claude")
        code = "\n".join([
            "import sys; sys.path.insert(0, sys.argv[1]); import plugin_life as p",
            "d = p.STATE / 'idle'; (d / 'sub').mkdir(parents=True)",
            "a, b, new = d / 'a.json', d / 'sub' / 'b.json', d / 'new.json'",
            "a.write_text('{}'); b.write_text('{}')",
            "first = {'files': {str(a): p.sha(a), str(b): p.sha(b)}, 'kept': {}}",
            "new.write_text('{}')  # came after the list: stays, and the folder with it",
            "print([p.delete_one(x, first) for x in (b, new)], p.empty_folders([d, d / 'sub'], first),",
            "      sorted(x.name for x in d.rglob('*')))",
            "print(p.delete_one(a, dict(first, kept={str(d): 'changed'})), a.exists())  # kept: all inside it",
            "print(p.delete_one(a, first), p.delete_one(new, first), new.exists())",
            "new.unlink(); print(p.empty_folders([d], first)[0] == [str(d)], d.exists())",
            "f = p.STATE / 'x.json'; f.write_text('1')",
            "print(p.delete_one(f, {'files': {str(f): None}}), f.exists())"])
        r = subprocess.run([PY, "-I", "-B", "-c", code, str(claude / "lib")],
                           capture_output=True, text=True, encoding="utf-8", env=self.env, timeout=60)
        sub = str(self.room / "state" / "idle" / "sub")
        self.assertEqual(r.stdout.splitlines(), [f"['removed', 'added'] ([{sub!r}], []) ['a.json', 'new.json']",
                                                 "kept True", "removed added True", "True False", "unreadable True"],
                         r.stdout + r.stderr)

    def test_a_1_9_side_without_stored_shas_is_removed_as_it_was_found(self):
        codex = self.plugin("a", "codex")
        self.setup_room(codex, "codex")
        c_id, x_id = "11111111-2222-3333-4444-555555555555", "66666666-7777-8888-9999-000000000000"
        (self.room / "registry.json").write_text(json.dumps({"version": 1, "sessions": [
            {"side": "claude", "session": c_id, "label": "Claude-甲"},
            {"side": "codex", "session": x_id, "label": "Codex-乙"}]}), "utf-8")
        state = self.room / "state"
        for rel in (f"inbox/{c_id}.jsonl", f"inbox/{x_id}.jsonl", "poll-cursor-claude.json",
                    "poll-cursor-codex.json", "manager.log"):
            (state / rel).parent.mkdir(parents=True, exist_ok=True)
            (state / rel).write_text("{}", "utf-8")
        (self.room / "local.md").write_text("這台的說明\n", "utf-8")
        manager = self.room / "ai_room_manager.py"  # the 1.9.x installer's, with no SHA kept anywhere
        manager.write_text("# ai-room 1.9.4 manager\n", "utf-8")
        self.assertNotIn("claude", self.rec()["sides"])
        rc, out = self.life(codex, "uninstall", "--side", "claude", "--json")
        self.assertEqual(rc, 0, out)
        rep = json.loads(out)
        self.assertFalse(manager.exists(), out)
        for rel in (f"inbox/{c_id}.jsonl", "poll-cursor-claude.json", "manager.log"):
            self.assertFalse((state / rel).exists(), rel)
        for rel in (f"inbox/{x_id}.jsonl", "poll-cursor-codex.json"):
            self.assertTrue((state / rel).exists(), rel)
        for name in ("ai_room.py", "ai_room_codex.py", "local.md", "config.json"):
            self.assertTrue((self.room / name).exists(), name)
        self.assertEqual(rep["changed"], [])
        # held, and changed before it is let go: kept
        manager.write_text("# ai-room 1.9.4 manager\n", "utf-8")
        rep = self.held_run(codex / "lib", manager, "uninstall", True, "claude")
        self.assertTrue(manager.exists())
        self.assertIn(str(manager), rep["changed"])

    def test_a_held_shared_file_stays_once_the_other_side_has_come(self):
        claude, codex = self.plugin("a", "claude"), self.plugin("a", "codex")
        self.setup_room(claude, "claude")
        core = self.room / "ai_room.py"
        code = "\n".join([  # claude went last; ai_room.py was held; meanwhile codex is set up (argv[3])
            "import sys, json, subprocess; sys.path.insert(0, sys.argv[1]); import plugin_life as p",
            "core = str(p.ROOM / 'ai_room.py')",
            "rep = {'side': 'claude', 'removed': [], 'in_use': [core], 'in_use_sha': {core: p.sha(p.Path(core))}}",
            "p.write_record('claude', p.record_of('claude', p.normal({'id': '0123456789abcdef', 'files': {},",
            "                                                         'in_use': [core], 'in_use_sha': rep['in_use_sha']})))",
            "p.RECORD.unlink()",
            "if sys.argv[3] == 'yes':",
            "    subprocess.run([sys.executable, '-I', '-B', sys.argv[2], 'ensure', '--side', 'codex', '--create'],",
            "                   check=True, capture_output=True)",
            "print(p.retry_in_use(rep, lambda: True)); print(json.dumps(rep))"])
        r = subprocess.run([PY, "-I", "-B", "-c", code, str(claude / "lib"), str(codex / "lib" / "plugin_life.py"), "yes"],
                           capture_output=True, text=True, encoding="utf-8", env=self.env, timeout=120)
        rep = json.loads(r.stdout.splitlines()[1])
        self.assertTrue(core.exists(), "codex uses it now")
        self.assertEqual(rep["in_use_left"], [str(core)])
        self.assertIn("codex", self.rec()["sides"])
        shutil.rmtree(self.room)
        self.setup_room(claude, "claude")
        r = subprocess.run([PY, "-I", "-B", "-c", code, str(claude / "lib"), str(codex / "lib" / "plugin_life.py"), "no"],
                           capture_output=True, text=True, encoding="utf-8", env=self.env, timeout=120)
        self.assertFalse(core.exists(), r.stdout + r.stderr)  # nobody came: it goes

    # Files and folders held by a real exclusive Win32 handle (share mode 0): even reading them fails
    # (32). The handles are let go at the later tries' first wait (a sleep of a second or more), the
    # files named in "edit" changed then, and "reinstall" set the side up again then.
    EXCLUSIVE = "\n".join([
        "import sys, json, time, io, contextlib, subprocess, ctypes",
        "from ctypes import wintypes",
        "sys.path.insert(0, sys.argv[1]); import plugin_life as p",
        "how, side, plan = sys.argv[2], sys.argv[3], json.loads(sys.argv[4])",
        "k = ctypes.WinDLL('kernel32', use_last_error=True)",
        "k.CreateFileW.restype = wintypes.HANDLE",
        "k.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,",
        "                          wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]",
        "handles = []",
        "for t in plan['hold']:",
        "    h = k.CreateFileW(t, 0x80000000, plan.get('share', 0), None, 3, 0x02000000, None)  # read; share nothing (1: reads)",
        "    if h in (None, wintypes.HANDLE(-1).value): raise SystemExit('cannot hold ' + t)",
        "    handles.append(h)",
        "    if p.Path(t).is_file() and not plan.get('share'):",
        "        try:",
        "            open(t, 'rb').read(); raise SystemExit('the handle did not block reading')",
        "        except PermissionError:",
        "            pass",
        "real, seen = time.sleep, {}",
        "def sleep(s):",
        "    if s >= 1.0 and 'note' not in seen:",
        "        seen['note'] = p.read_json(p.in_use_note(side), {})",
        "        seen['room'] = sorted(q.relative_to(p.ROOM).as_posix() for q in p.ROOM.rglob('*'))  # while held",
        "        for h in handles: k.CloseHandle(h)",
        "        for t in plan.get('edit', []):",
        "            p.Path(t).write_bytes(p.Path(t).read_bytes() + b'\\n# the owner added this line\\n')",
        "        if plan.get('app_back'):  # the app lists the plugin again; setup has not run",
        "            p.Path(plan['app_back']).write_text(json.dumps({'version': 2, 'plugins': {'discord-ai-room@ai-room': [{}]}}), 'utf-8')",
        "        if plan.get('reinstall'):",
        "            subprocess.run([sys.executable, '-I', '-B', plan['reinstall'], 'ensure', '--side', side,",
        "                            '--create', '--with-manager'], check=True, capture_output=True)",
        "    real(min(s, 0.01))",
        "p.time.sleep = sleep",
        "started = []",
        "p.start_later = lambda s: started.append(s) or True  # the later tries run below, not apart",
        "out = io.StringIO()",
        "if how == 'cleanup':",
        "    rep = p.cleanup(side, retry_for=60)",
        "else:  # the normal entry, then the later tries it started, by their own entry",
        "    with contextlib.redirect_stdout(out):",
        "        p.main(['uninstall', '--side', side])",
        "    seen['before'] = p.read_json(p.in_use_note(side), {})",
        "    p.main(['later', '--side', side])",
        "    rep = json.loads(next(p.TRASH.rglob(f'later-{side}-*.json')).read_text('utf-8'))",
        "print(json.dumps({'rep': rep, 'note': seen.get('note'), 'room': seen.get('room'), 'before': seen.get('before'), 'started': started,",
        "                  'out': out.getvalue(), 'left': p.in_use_note(side).exists()}, ensure_ascii=False))"])

    def exclusive_run(self, lib, how, side, plan, kept=False):
        r = subprocess.run([PY, "-I", "-B", "-c", self.EXCLUSIVE, str(lib), how, side, json.dumps(plan)],
                           capture_output=True, text=True, encoding="utf-8", env=self.env, timeout=300)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        out = json.loads(r.stdout.splitlines()[-1])
        self.assertTrue(out["note"], "the later tries waited, with the pending note written")
        self.assertEqual(out["left"], kept, "the removal record stays only while a file it kept is there")
        return out

    def held_set(self, claude):
        """claude alone, with the manager and setup's startup shortcut; (manager, core, link)."""
        self.setup_room(claude, "claude", "--with-manager")
        return self.room / "ai_room_manager.py", self.room / "ai_room.py", self.startup_link("claude")

    def assert_pending(self, note, held, gen):
        self.assertEqual(sorted(note["in_use"]), sorted(map(str, held)), note)
        self.assertEqual(note["gen"], gen, "the note names the install it belongs to")
        for path in held:
            self.assertTrue(note["in_use_sha"].get(str(path)), f"the expectation is kept: {path}")

    def test_files_unreadable_when_the_app_removed_the_plugin_are_in_use_not_changed(self):
        claude = self.plugin("a", "claude")
        manager, core, link = held = self.held_set(claude)
        gen, manager_sha = self.rec()["sides"]["claude"]["gen"], self.sha_of(manager)
        self.claude_app(installed=False)
        self.cleaner_claim("claude")
        out = self.exclusive_run(self.room, "cleanup", "claude", {"hold": list(map(str, held)), "edit": [str(manager)]},
                                 kept=True)
        self.assert_pending(out["note"], held, gen)
        self.assertEqual(out["note"]["in_use_sha"][str(manager)], manager_sha, "the record's SHA, carried")
        rep = out["rep"]
        self.assertNotIn(str(link), rep["shortcut_kept"], "held is not the owner's")
        self.assertTrue(manager.exists(), "changed while held: kept")
        self.assertIn(str(manager), rep["changed"])
        self.assertFalse(core.exists(), rep)
        self.assertFalse(link.exists(), rep)
        self.assertEqual(rep["changed"], [str(manager)])
        self.assertIn(str(core), rep["removed"])
        self.assertIn(str(link), rep["removed"])
        self.assertEqual(rep["in_use"], [])
        self.assertEqual(rep["shortcut_removed"], None, "it went later, not in the first go")

    def test_files_unreadable_at_a_manual_uninstall_are_cleaned_after_release(self):
        claude = self.plugin("a", "claude")
        manager, core, link = held = self.held_set(claude)
        gen = self.rec()["sides"]["claude"]["gen"]
        out = self.exclusive_run(claude / "lib", "uninstall", "claude", {"hold": list(map(str, held)), "edit": [str(core)]},
                                 kept=True)
        self.assertEqual(out["started"], ["claude"], "the later tries were started")
        self.assert_pending(out["before"], held, gen)
        for path in held:
            self.assertIn(f"使用中，之後再清：{path}", out["out"])
        self.assertNotIn("改過，留著", out["out"], "nothing read as changed while it could not be read")
        rep = out["rep"]
        self.assertFalse(manager.exists(), rep)
        self.assertFalse(link.exists(), rep)
        self.assertTrue(core.exists(), "changed while held: kept")
        self.assertEqual(rep["changed"], [str(core)])
        self.assertEqual(sorted(rep["removed"]), sorted([str(manager), str(link)]))
        self.assertIn("# the owner added this line", core.read_text("utf-8"))

    def test_a_reinstall_while_the_later_tries_wait_keeps_the_new_files(self):
        claude = self.plugin("a", "claude")
        manager, core, link = self.held_set(claude)
        mine = self.rec()["sides"]["claude"]
        out = self.exclusive_run(claude / "lib", "uninstall", "claude",
                                 {"hold": [str(manager)], "reinstall": str(claude / "lib" / "plugin_life.py")})
        self.assertEqual([out["before"]["install"], out["before"]["gen"]], [mine["install_id"], mine["gen"]])
        self.assertNotEqual(self.rec()["sides"]["claude"]["install_id"], mine["install_id"], "a new install")
        self.assertTrue(manager.exists(), "the new install's file at the same path stays")
        self.assertTrue(core.exists())
        self.assertEqual(out["rep"]["in_use_left"], [str(manager)])
        self.assertEqual(out["rep"]["removed"], [])

    def test_an_empty_state_folder_held_open_is_in_use_and_removed_after_release(self):
        codex = self.plugin("a", "codex")
        self.setup_room(codex, "codex")
        idle = self.room / "state" / "idle"
        idle.mkdir(parents=True, exist_ok=True)
        out = self.exclusive_run(codex / "lib", "uninstall", "codex", {"hold": [str(idle)]})
        self.assertIn(f"使用中，之後再清：{idle}", out["out"])
        self.assertEqual(out["before"]["in_use"], [str(idle)])
        self.assertEqual(out["before"]["in_use_sha"][str(idle)], {})
        self.assertFalse(idle.exists(), out["rep"])
        self.assertEqual(out["rep"]["removed"], [str(idle)])

    def test_a_manual_uninstall_starts_its_later_tries_for_real(self):
        import ctypes
        from ctypes import wintypes
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateFileW.restype = wintypes.HANDLE
        k.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                                  wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
        codex = self.plugin("a", "codex")
        self.setup_room(codex, "codex")
        idle = self.room / "state" / "idle"
        idle.mkdir(parents=True, exist_ok=True)
        h = k.CreateFileW(str(idle), 0x80000000, 0, None, 3, 0x02000000, None)  # held open, shared with nobody
        try:
            rc, out = self.life(codex, "uninstall", "--side", "codex")
        finally:
            k.CloseHandle(h)
        self.assertEqual(rc, 0, out)
        self.assertIn(f"使用中，之後再清：{idle}", out)
        note = self.room / "state" / "plugin-pending-codex.json"
        for _ in range(300):  # the program the removal started tries again after 2 s
            if not idle.exists() and not note.exists() and list((self.room / "trash").rglob("later-codex-*.json")):
                time.sleep(0.5)  # its report is written whole
                break
            time.sleep(0.1)
        self.assertFalse(idle.exists(), "removed by the later tries once it was let go")
        self.assertFalse(note.exists())
        rep = json.loads(next((self.room / "trash").rglob("later-codex-*.json")).read_text("utf-8"))
        self.assertEqual(rep["removed"], [str(idle)])

    # A removal again while (or after) a removal record waits: steps run in one Python, files held by
    # real exclusive Win32 handles, the later tries run in place (start_later only noted), the CLI by
    # its own entry. Each step's result in order: {rc, out} for "life", later's report, notes for "note".
    STEPS = "\n".join([
        "import sys, json, io, contextlib, ctypes",
        "from ctypes import wintypes",
        "sys.path.insert(0, sys.argv[1]); import plugin_life as p",
        "k = ctypes.WinDLL('kernel32', use_last_error=True)",
        "k.CreateFileW.restype = wintypes.HANDLE",
        "k.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,",
        "                          wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]",
        "real, countdown = p.time.sleep, [0]",
        "def sleep(s):  # short; after `release_later` n sleeps, every handle is let go",
        "    if countdown[0] > 0:",
        "        countdown[0] -= 1",
        "        if countdown[0] == 0: release_all()",
        "    real(0.01)",
        "p.time.sleep = sleep",
        "started = []; p.start_later = lambda s: started.append(s) or True",
        "handles, out, blind = [], [], set()",
        "def release_all():",
        "    for h in handles: k.CloseHandle(h)",
        "    handles.clear()",
        "def hold(paths, share=0):",
        "    for t in paths:",
        "        h = k.CreateFileW(t, 0x80000000, share, None, 3, 0x02000000, None)  # read, share nothing (or `share`)",
        "        if h in (None, wintypes.HANDLE(-1).value): raise SystemExit('cannot hold ' + t)",
        "        handles.append(h)",
        "real_lstat, real_stat = p.os.lstat, p.os.stat",
        "def refused(real_call):  # a path in `blind` cannot be looked at now, as a refused I/O",
        "    def call(path, *a, **kw):",
        "        if str(path) in blind: raise PermissionError(13, 'refused for the test', str(path))",
        "        return real_call(path, *a, **kw)",
        "    return call",
        "p.os.lstat, p.os.stat = refused(real_lstat), refused(real_stat)",
        "for step, *rest in json.loads(sys.argv[2]):",
        "    if step == 'hold':",
        "        hold(rest[0])",
        "    elif step == 'hold_read':  # readable by others, never deleted while held (share read only)",
        "        hold(rest[0], 1)",
        "    elif step == 'write':",
        "        for t, text in rest[0].items(): p.Path(t).write_text(text, 'utf-8')",
        "    elif step == 'blind':",
        "        blind.clear(); blind.update(rest[0])",
        "    elif step == 'after_first':  # these are held once the other side's own removal is done",
        "        def first_then_hold(*a, _real=p.other_side_removal, _paths=rest[0], **kw):",
        "            done = _real(*a, **kw)",
        "            hold(_paths)",
        "            return done",
        "        p.other_side_removal = first_then_hold",
        "    elif step == 'before_first':  # these are held when the other side's removal step would start",
        "        def hold_then_first(*a, _real=p.other_side_removal, _paths=rest[0], **kw):",
        "            hold(_paths)",
        "            return _real(*a, **kw)",
        "        p.other_side_removal = hold_then_first",
        "    elif step == 'spoil_before_first':  # this file is written when the other side's removal step would start",
        "        def spoil_then_first(*a, _real=p.other_side_removal, _path=rest[0], _text=rest[1], **kw):",
        "            p.Path(_path).write_text(_text, 'utf-8')",
        "            return _real(*a, **kw)",
        "        p.other_side_removal = spoil_then_first",
        "    elif step == 'release':",
        "        release_all()",
        "    elif step == 'release_later':",
        "        countdown[0] = rest[0]",
        "    elif step == 'edit':",
        "        for t in rest[0]: p.Path(t).write_bytes(p.Path(t).read_bytes() + b'\\n# the owner added this line\\n')",
        "    elif step == 'life':",
        "        text = io.StringIO()",
        "        with contextlib.redirect_stdout(text): rc = p.main(rest[0])",
        "        out.append({'rc': rc, 'out': text.getvalue()})",
        "    elif step == 'later':",
        "        out.append(p.later(rest[0], retry_for=rest[1]))",
        "    elif step == 'note':",
        "        out.append({s: p.read_json(p.in_use_note(s), {}) or None for s in p.SIDES})",
        "print(json.dumps({'out': out, 'started': started}, ensure_ascii=False))"])

    def steps(self, root, plan, env=None):
        r = subprocess.run([PY, "-I", "-B", "-c", self.STEPS, str(root / "lib"), json.dumps(plan)],
                           capture_output=True, text=True, encoding="utf-8", env=env or self.env, timeout=300)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return json.loads(r.stdout.splitlines()[-1])["out"]

    def held_manager(self):
        """claude alone with the manager; its first removal finds the manager held: (root, path, SHA)."""
        claude = self.plugin("a", "claude")
        self.setup_room(claude, "claude", "--with-manager")
        manager = str(self.room / "ai_room_manager.py")
        return claude, manager, self.sha_of(manager)

    FIRST = [["hold", []], ["life", ["uninstall", "--side", "claude"]], ["note"]]

    def first_removal(self, manager, sha0, first, note, gone=True):
        self.assertIn(f"使用中，之後再清：{manager}", first["out"])
        self.assertEqual(note["claude"]["in_use_sha"][manager], sha0, "the record keeps the original SHA")
        sides = self.rec()["sides"] if (self.room / "plugins.json").exists() else {}
        self.assertEqual("claude" in sides, not gone, "no install record any more (unless set up again)")

    def test_a_second_uninstall_keeps_a_file_edited_after_its_release(self):
        claude, manager, sha0 = self.held_manager()
        first = [["hold", [manager]], *self.FIRST[1:]]
        out = self.steps(claude, first + [["release"], ["edit", [manager]],
                                          ["life", ["uninstall", "--side", "claude"]], ["note"]])
        self.first_removal(manager, sha0, *out[:2])
        again, note = out[2:]
        self.assertIn(f"改過，留著：{manager}", again["out"])
        self.assertIn("之前移除過", again["out"])
        self.assertIn("# the owner added this line", Path(manager).read_text("utf-8"), "the owner's edit stays")
        self.assertEqual(note["claude"]["kept"], {manager: "changed"}, "the record lives while it is there")
        self.assertEqual(note["claude"]["in_use"], [])
        rc, text = self.life(claude, "uninstall", "--side", "claude")  # and once more: never taken
        self.assertIn(f"改過，留著：{manager}", text)
        self.assertTrue(Path(manager).exists())

    def test_the_in_use_records_id_has_its_own_key(self):
        claude, manager, _ = self.held_manager()
        out = self.steps(claude, [["hold", [manager]], ["life", ["uninstall", "--side", "claude", "--json"]], ["note"]])
        rep = json.loads(out[0]["out"])
        self.assertEqual(rep["in_use"], [manager])
        self.assertEqual(rep["later_note"], out[1]["claude"]["id"])
        self.assertNotIn("pending", rep, "pending means one thing: the other side's plugin stayed in its app")

    def test_a_second_uninstall_removes_an_unchanged_file_and_closes_the_record(self):
        claude, manager, sha0 = self.held_manager()
        out = self.steps(claude, [["hold", [manager]], *self.FIRST[1:], ["release"],
                                  ["life", ["uninstall", "--side", "claude"]], ["note"]])
        self.first_removal(manager, sha0, *out[:2])
        self.assertFalse(Path(manager).exists(), out[2])
        self.assertEqual(out[3]["claude"], None, "nothing it lists is left: the record is closed")

    def test_a_file_the_later_tries_kept_as_changed_stays_at_the_next_uninstall(self):
        claude, manager, sha0 = self.held_manager()
        out = self.steps(claude, [["hold", [manager]], *self.FIRST[1:], ["release"], ["edit", [manager]],
                                  ["later", "claude", 60], ["note"]])
        self.first_removal(manager, sha0, *out[:2])
        rep, note = out[2:]
        self.assertEqual(rep["changed"], [manager], "the background tries ended: changed")
        self.assertTrue(list((self.room / "trash").rglob("later-claude-*.json")), "its report is on disk")
        self.assertEqual(note["claude"]["kept"], {manager: "changed"})
        rc, text = self.life(claude, "uninstall", "--side", "claude")
        self.assertEqual(rc, 0, text)
        self.assertIn(f"改過，留著：{manager}", text)
        self.assertIn("# the owner added this line", Path(manager).read_text("utf-8"))

    def test_after_the_later_tries_timed_out_a_manual_uninstall_uses_the_original_sha(self):
        claude, manager, sha0 = self.held_manager()
        out = self.steps(claude, [["hold", [manager]], *self.FIRST[1:], ["later", "claude", 0.05], ["note"],
                                  ["release"], ["life", ["uninstall", "--side", "claude"]], ["note"]])
        self.first_removal(manager, sha0, *out[:2])
        rep, note, again, closed = out[2:]
        self.assertEqual(rep["in_use_left"], [manager], "timed out while held")
        self.assertEqual(note["claude"]["in_use_sha"], {manager: sha0}, "the record stays, with the original SHA")
        self.assertFalse(Path(manager).exists(), again)
        self.assertEqual(closed["claude"], None)

    def removed_claude_then_codex_both(self, extra_hold=(), reinstall=False):
        claude, manager, sha0 = self.held_manager()
        self.assertEqual(self.life(self.plugin("b", "codex"), "ensure", "--side", "codex", "--create")[0], 0)
        core = str(self.room / "ai_room.py")
        plan = [["hold", [manager]], *self.FIRST[1:], ["hold", list(extra_hold)],
                ["life", ["uninstall", "--side", "codex", "--both", "--dry-run"]],
                ["life", ["uninstall", "--side", "codex", "--both"]], ["release"]]
        if reinstall:
            plan.append(["life", ["ensure", "--side", "claude", "--create", "--with-manager"]])
        out = self.steps(claude, plan + [["later", "claude", 60], ["later", "codex", 60], ["note"]])
        self.first_removal(manager, sha0, *out[:2], gone=not reinstall)
        for look in out[2:4]:
            self.assertIn("之前移除過，還有檔等著清（不是舊裝法）", look["out"])
            self.assertNotIn("舊裝法交接", look["out"])
            self.assertIn(f"使用中，之後再清：{manager}", look["out"])
        return manager, core, out

    def test_both_from_the_other_side_knows_a_side_removed_with_cleanup_pending(self):
        manager, core, out = self.removed_claude_then_codex_both()
        self.assertEqual(out[3]["rc"], 0, out[3])
        self.assertFalse(Path(core).exists(), "both sides left: the shared core went, as it was")
        self.assertFalse(Path(manager).exists(), "the background took the manager once let go")
        self.assertEqual(out[-1], {"claude": None, "codex": None})
        self.assertFalse((self.room / "plugins.json").exists())

    def test_a_side_set_up_again_meanwhile_keeps_the_new_shared_files(self):
        core = str(self.room / "ai_room.py")
        manager, core, out = self.removed_claude_then_codex_both(extra_hold=[core], reinstall=True)
        self.assertIn(f"使用中，之後再清：{core}", out[3]["out"], "the core waited for codex's later tries")
        self.assertTrue(Path(core).exists(), "claude came back: the core is its now")
        self.assertTrue(Path(manager).exists(), "the new install's manager stays")
        self.assertEqual(set(self.rec()["sides"]), {"claude"})

    # B1F10: a record that cannot be read now is not absent; a removal record closes in one place only.
    UNREADABLE = "紀錄暫時讀不到，什麼都沒動，稍後再試"

    def snapshot(self):
        """Every file of the shared folder, the apps' settings, startup and tokens, with its SHA
        (the locks a run makes are left out)."""
        found = {}
        for top in ("room", "claude-home", "codex-home", "appdata", "home"):
            for f in (self.tmp / top).rglob("*"):
                if f.is_file() and not f.name.endswith(".lock"):
                    found[str(f)] = self.sha_of(f)
        return found

    def held_then_changed(self):
        """claude removed with the manager held; edited once let go: its removal record keeps it as changed."""
        claude, manager, sha0 = self.held_manager()
        out = self.steps(claude, [["hold", [manager]], *self.FIRST[1:], ["release"], ["edit", [manager]],
                                  ["later", "claude", 60], ["note"]])
        self.assertEqual(out[-1]["claude"]["kept"], {manager: "changed"})
        return claude, manager

    def assert_edit_kept(self, claude, manager):
        rc, text = self.life(claude, "uninstall", "--side", "claude")
        self.assertEqual(rc, 0, text)
        self.assertIn(f"改過，留著：{manager}", text)
        self.assertIn("# the owner added this line", Path(manager).read_text("utf-8"))

    def test_a_removal_record_held_now_stops_the_removal_before_anything(self):
        claude, manager = self.held_then_changed()
        note = self.room / "state" / "plugin-pending-claude.json"
        was, before = note.read_bytes(), self.snapshot()
        out = self.steps(claude, [["hold", [str(note)]], ["life", ["uninstall", "--side", "claude"]], ["release"]])
        self.assertNotEqual(out[0]["rc"], 0, out[0])
        self.assertIn(self.UNREADABLE, out[0]["out"])
        self.assertNotIn("舊裝法", out[0]["out"])
        self.assertEqual(note.read_bytes(), was, "the record as it was")
        self.assertEqual(self.snapshot(), before, "nothing touched")
        self.assert_edit_kept(claude, manager)  # let go: the edit stays

    def test_an_install_record_held_now_stops_the_removal_before_discord(self):
        claude, manager, _ = self.held_manager()
        rec = str(self.room / "plugins.json")
        before = self.snapshot()
        out = self.steps(claude, [["hold", [rec]], ["life", ["uninstall", "--side", "claude", "--json"]], ["release"]])
        self.assertNotEqual(out[0]["rc"], 0, out[0])
        rep = json.loads(out[0]["out"])
        self.assertEqual(rep["record_unreadable"], rec)
        self.assertNotIn("discord", rep, "Discord not even looked at")
        self.assertEqual(rep["removed"], [])
        self.assertEqual(self.snapshot(), before, "nothing touched")

    def test_a_broken_record_cannot_be_read_now_and_is_not_absent(self):
        claude, manager = self.held_then_changed()
        note = self.room / "state" / "plugin-pending-claude.json"
        was = note.read_bytes()
        for broken in (b'{"side": "claude", "kept": {', b"", b"[]"):
            with self.subTest(broken=broken):
                note.write_bytes(broken)
                before = self.snapshot()
                rc, text = self.life(claude, "uninstall", "--side", "claude")
                self.assertNotEqual(rc, 0, text)
                self.assertIn(self.UNREADABLE, text)
                self.assertEqual(self.snapshot(), before)
        note.write_bytes(was)
        self.assert_edit_kept(claude, manager)

    def test_a_removal_record_that_cannot_be_replaced_keeps_the_install_record(self):
        claude, manager, _ = self.held_manager()
        note = self.room / "state" / "plugin-pending-claude.json"
        gone = str(self.room / "gone-long-ago.txt")  # an old record listing only what is gone already
        note.write_text(json.dumps({"id": "0" * 16, "side": "claude", "in_use": [gone],
                                    "in_use_sha": {gone: "0" * 64}, "kept": {}}), "utf-8")
        Path(manager).write_bytes(Path(manager).read_bytes() + b"\n# the owner added this line\n")
        os.chmod(note, 0o444)  # readable, cannot be replaced (Win32 error 5)
        try:
            rc, text = self.life(claude, "uninstall", "--side", "claude")
        finally:
            os.chmod(note, 0o644)
        self.assertNotEqual(rc, 0, text)
        self.assertIn("移除紀錄寫不進去，什麼都沒動", text, "B1F14: the record is written first, so nothing was done")
        self.assertNotIn("改過，留著", text)
        self.assertIn("claude", self.rec()["sides"], "the install record stays until the removal record is on disk")
        self.assertEqual(list((self.room / "state").glob("*.tmp")), [])
        self.assert_edit_kept(claude, manager)
        self.assertEqual(json.loads(note.read_text("utf-8"))["kept"], {manager: "changed"})

    def removed_claude_installed_codex(self):
        claude, manager, sha0 = self.held_manager()
        self.steps(claude, [["hold", [manager]], *self.FIRST[1:], ["release"]])
        codex = self.plugin("b", "codex")
        self.assertEqual(self.life(codex, "ensure", "--side", "codex", "--create")[0], 0)
        return claude, manager

    def test_both_reads_both_sides_records_before_its_first_act(self):
        claude, manager = self.removed_claude_installed_codex()
        note = str(self.room / "state" / "plugin-pending-claude.json")
        before = self.snapshot()
        out = self.steps(claude, [["hold", [note]], ["life", ["uninstall", "--side", "claude", "--both"]], ["release"]])
        self.assertNotEqual(out[0]["rc"], 0, out[0])
        self.assertIn(self.UNREADABLE, out[0]["out"])
        self.assertEqual(self.snapshot(), before, "neither side's files, Discord notes nor app settings touched")
        self.assertEqual(set(self.rec()["sides"]), {"codex"})

    def test_both_names_the_side_done_when_a_record_cannot_be_read_after_it(self):
        claude = self.plugin("a", "claude")
        self.setup_room(claude, "claude", "--with-manager")
        self.assertEqual(self.life(self.plugin("b", "codex"), "ensure", "--side", "codex", "--create")[0], 0)
        manager = self.room / "ai_room_manager.py"
        rec = str(self.room / "plugins.json")
        out = self.steps(claude, [["after_first", [rec]], ["life", ["uninstall", "--side", "claude", "--both"]],
                                  ["release"]])
        self.assertNotEqual(out[0]["rc"], 0, out[0])
        self.assertIn("另一邊（Codex）已經移除了", out[0]["out"])
        self.assertIn(self.UNREADABLE, out[0]["out"])
        self.assertEqual(set(self.rec()["sides"]), {"claude"}, "codex done; claude's part stopped")
        self.assertTrue(manager.exists())

    # B1F11: every record that decides what is whose is read by its shape, at every depth and layer.

    def edited_manager(self):
        claude, manager, _ = self.held_manager()
        Path(manager).write_bytes(Path(manager).read_bytes() + b"\n# the owner added this line\n")
        return claude, manager

    def assert_stopped_untouched(self, root, *args):
        before = self.snapshot()
        rc, text = self.life(root, *args)
        self.assertNotEqual(rc, 0, text)
        self.assertIn(self.UNREADABLE, text)
        self.assertEqual(self.snapshot(), before, "nothing deleted, nothing written")
        return text

    # B1F12: one nested field table (THE SHAPES), one checker that walks it.

    WALK = "\n".join([
        "def unknown(value, spec, where=''):",
        "    '''Fields of `value`, at any depth, that the table does not name.'''",
        "    if isinstance(spec, list):",
        "        fit = [s for s in spec if not p.misfit(value, s)]",
        "        return unknown(value, fit[0], where) if fit else [where + ' (misfit)']",
        "    if isinstance(spec, dict):",
        "        return [x for k, v in value.items() for x in",
        "                (unknown(v, spec[k], where + '.' + k) if k in spec else [where + '.' + k])]",
        "    if isinstance(spec, tuple) and spec[0] in ('list', 'map'):",
        "        pairs = enumerate(value) if spec[0] == 'list' else value.items()",
        "        return [x for k, v in pairs for x in unknown(v, spec[1], f'{where}.{k}')]",
        "    return []",
        "def spots(value, where=()):",
        "    '''Every place in a record: (path, value), at every depth.'''",
        "    pairs = value.items() if isinstance(value, dict) else enumerate(value) if isinstance(value, list) else []",
        "    for k, v in pairs:",
        "        yield where + (k,), v",
        "        yield from spots(v, where + (k,))",
        "def put(value, path, new):",
        "    value = json.loads(json.dumps(value))",
        "    at = value",
        "    for k in path[:-1]:",
        "        at = at[k]",
        "    at[path[-1]] = new",
        "    return value"])

    def test_every_field_with_a_wrong_type_at_any_depth_cannot_be_read(self):
        claude = self.plugin("a", "claude")
        sha = "0" * 64
        link = {"path": "x.lnk", "target": "t", "args": "a", "lnk": sha, "when": "t"}
        entry = {"scope": "user", "installPath": "p", "version": "1", "installedAt": "t", "lastUpdated": "t",
                 "gitCommitSha": "c", "projectPath": "q", "isLocal": False}
        side = {"version": "2.0.2", "build": 43, "root": "r", "needs_core_api": [1, 1], "files": {"a.py": sha},
                "when": "t", "installed": {"version": "2.0.2", "build": 43, "needs": [1, 1]}, "app_home": "h",
                "gen": 1, "install_id": "i", "manager": True, "blocked": False}
        full = {
            "install_shape": {"sides": {"claude": side}, "core": {"version": "2.0.2", "build": 43, "api": 1,
                              "format": 1, "by": "claude", "when": "t", "files": {"ai_room.py": sha}}, "core_held": "2"},
            "removal_shape('claude')": {"id": "a", "side": "claude", "install": "i", "gen": 1, "when": "t",
                                        "in_use": ["x"], "in_use_sha": {"x": [sha], "y": sha, "z": None, "d": {"f": sha}},
                                        "kept": {"k": "changed", "l": "unreadable"}},
            "shortcut_shape": {**link, "intent": {**link, "id": "i", "was": None}, "past": ["h"]},
            "app_list_shape": {"version": 2, "plugins": {"d@m": [entry]}},
            "app_list_shape ": {"version": 1, "plugins": {"d@m": entry}},
            "app_list_shape  ": {"d@m": entry},
        }
        code = "\n".join([
            "import sys, json; sys.path.insert(0, sys.argv[1]); import plugin_life as p", self.WALK,
            "full, out = json.loads(sys.stdin.read()), []",
            "for name, record in full.items():",
            "    shape = eval('p.' + name.strip())",
            "    if shape(record): out.append([name, 'the full record', shape(record)])",
            "    for path, value in list(spots(record)):",
            "        wrongs = [1.5] + ([True] if type(value) is int else [])  # a JSON true is no int",
            "        for wrong in wrongs:",
            "            if not shape(put(record, path, wrong)): out.append([name, path, wrong])",
            "print(json.dumps(out))"])
        r = subprocess.run([PY, "-I", "-B", "-c", code, str(claude / "lib")], input=json.dumps(full),
                           capture_output=True, text=True, encoding="utf-8", env=self.env, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout), [], "each of these still reads as a record")

    def test_every_field_the_writers_write_is_in_the_table(self):
        claude, manager, sha0 = self.held_manager()
        codex = self.plugin("b", "codex")
        self.assertEqual(self.life(codex, "ensure", "--side", "codex", "--create")[0], 0)
        written = {"install_shape": self.rec()}  # setup's own record, both sides and the core
        out = self.steps(claude, [["hold", [manager]], *self.FIRST[1:], ["release"], ["edit", [manager]],
                                  ["later", "claude", 60], ["note"]])
        written["removal_shape('claude')"] = json.loads((self.room / "state" / "plugin-pending-claude.json").read_text("utf-8"))
        code = "\n".join([
            "import sys, json; sys.path.insert(0, sys.argv[1]); import plugin_life as p", self.WALK,
            "written, keys = json.loads(sys.stdin.read()), sys.argv[2].split(',')  # setup's own intent fields",
            "for n in (1, 2):  # the first done, the second under way: every field the note writers write",
            "    intent = {k: f'{k}{n}' for k in keys}",
            "    intent.update(id=f'i{n}', lnk=str(n) * 64, was=None)",
            "    p.shortcut_intent('claude', intent)",
            "    if n == 1: p.shortcut_done('claude', intent)",
            "written['shortcut_shape'] = json.loads(p.shortcut_note('claude').read_text('utf-8'))",
            "specs = {'install_shape': p.INSTALL_SPEC, \"removal_shape('claude')\": p.removal_spec('claude'),",
            "         'shortcut_shape': p.SHORTCUT_SPEC}",
            "print(json.dumps({name: unknown(record, specs[name]) for name, record in written.items()}))"])
        src = (REPO / "plugin" / "plugin_setup.py").read_text("utf-8")
        keys = re.findall(r'"(\w+)":', re.search(r"intent = (\{\"id\": secrets\.token_hex\(8\), \"path\".*?\})", src, re.S).group(1))
        self.assertIn("was", keys)
        r = subprocess.run([PY, "-I", "-B", "-c", code, str(claude / "lib"), ",".join(keys)], input=json.dumps(written),
                           capture_output=True, text=True, encoding="utf-8", env=self.env, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        found = json.loads(r.stdout)
        self.assertEqual(set(found), {"install_shape", "removal_shape('claude')", "shortcut_shape"})
        self.assertEqual(found, {k: [] for k in found}, "a field a writer writes is missing from THE SHAPES")
        self.assertTrue(written["removal_shape('claude')"]["kept"] or out, "the removal record has its kept")

    def test_an_app_list_version_of_the_wrong_type_takes_nothing(self):
        claude, manager, sha0 = self.held_manager()
        home = self.tmp / "claude-home"
        self.claude_app(installed=False)
        self.cleaner_claim("claude")
        install_id = self.rec()["sides"]["claude"]["install_id"]
        listing = home / "plugins" / "installed_plugins.json"
        for version in ("2", True, 3, None):
            with self.subTest(version=version):
                listing.write_text(json.dumps({"version": version, "plugins": {}}), "utf-8")
                self.assertEqual(self.app_presence(home), "unknown")
                rep = self.run_cleaner("claude")
                self.assertIn("nothing taken", rep["cause"])
                self.assertEqual((self.rec()["sides"]["claude"]["install_id"], self.sha_of(manager)), (install_id, sha0))
                shutil.rmtree(self.room / "trash", ignore_errors=True)
                self.cleaner_claim("claude")
        for legal in ({"plugins": {}}, {"version": 1, "plugins": {}}, {}):
            listing.write_text(json.dumps(legal), "utf-8")
            self.assertEqual(self.app_presence(home), "absent", legal)
        self.run_cleaner("claude")
        self.assertFalse(Path(manager).exists(), "a legal list without the plugin: the cleaner removes")

    def test_ensure_create_writes_nothing_over_a_wrong_api_range(self):
        claude = self.plugin("a", "claude")
        self.setup_room(claude, "claude")
        rec, path = self.rec(), self.room / "plugins.json"
        for field, bad in (("installed", [2, 1]), ("installed", [1, True]), ("needs_core_api", [1]),
                           ("needs_core_api", ["1", 2]), ("needs_core_api", [True, 2])):
            with self.subTest(field=field, bad=bad):
                wrong = json.loads(json.dumps(rec))
                if field == "installed":
                    wrong["sides"]["claude"]["installed"]["needs"] = bad
                else:
                    wrong["sides"]["claude"]["needs_core_api"] = bad
                path.write_text(json.dumps(wrong), "utf-8")
                text = self.assert_stopped_untouched(claude, "ensure", "--side", "claude", "--create")
                self.assertIn(f"sides.claude.{field}", text, "the answer says which field")
        path.write_text(json.dumps(rec), "utf-8")
        self.assertEqual(self.life(claude, "ensure", "--side", "claude", "--create")[0], 0)

    def test_a_removal_record_with_a_wrong_in_use_sha_item_removes_nothing(self):
        claude, manager, sha0 = self.held_manager()
        self.steps(claude, [["hold", [manager]], *self.FIRST[1:], ["release"]])
        note = self.room / "state" / "plugin-pending-claude.json"
        data = json.loads(note.read_text("utf-8"))
        self.assertEqual(data["in_use_sha"][manager], sha0, "a real record the removal wrote")
        for item in (5, [sha0, 5], True, {"sha": 5}):  # a folder's expectation maps names to text
            with self.subTest(item=item):
                note.write_text(json.dumps(dict(data, in_use_sha={manager: item})), "utf-8")
                self.assert_stopped_untouched(claude, "uninstall", "--side", "claude")
        note.write_text(json.dumps(data), "utf-8")
        rc, text = self.life(claude, "uninstall", "--side", "claude")
        self.assertFalse(Path(manager).exists(), text)

    def test_a_side_entry_that_is_a_list_is_not_absent(self):
        claude, manager = self.edited_manager()
        path = self.room / "plugins.json"
        rec = self.rec()
        rec["sides"]["claude"] = [rec["sides"]["claude"]]
        path.write_text(json.dumps(rec), "utf-8")
        self.assert_stopped_untouched(claude, "uninstall", "--side", "claude")
        self.assertIn("# the owner added this line", Path(manager).read_text("utf-8"))

    def test_a_kept_removal_record_without_its_side_is_not_absent(self):
        claude, manager = self.held_then_changed()
        note = self.room / "state" / "plugin-pending-claude.json"
        data = json.loads(note.read_text("utf-8"))
        self.assertEqual(data["kept"], {manager: "changed"}, "a real record the removal wrote")
        for wrong in ({k: v for k, v in data.items() if k != "side"}, dict(data, side="codex"),
                      dict(data, kept={manager: "maybe"}), dict(data, in_use={})):
            with self.subTest(wrong=wrong):
                note.write_text(json.dumps(wrong), "utf-8")
                self.assert_stopped_untouched(claude, "uninstall", "--side", "claude")
        note.write_text(json.dumps(data), "utf-8")
        self.assert_edit_kept(claude, manager)

    def app_presence(self, home):
        code = ("import sys; sys.path.insert(0, sys.argv[1]); import plugin_life as p;"
                "print(p.app_presence('claude', sys.argv[2]))")
        r = subprocess.run([PY, "-I", "-B", "-c", code, str(self.room), str(home)], capture_output=True,
                           text=True, encoding="utf-8", env=self.env, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.strip()

    def test_an_app_list_of_the_wrong_shape_is_unknown_and_the_cleaner_takes_nothing(self):
        claude, manager, sha0 = self.held_manager()  # the manager as setup put it: only the id tells
        home = self.tmp / "claude-home"
        self.claude_app(installed=True)
        self.cleaner_claim("claude")
        install_id = self.rec()["sides"]["claude"]["install_id"]
        listing = home / "plugins" / "installed_plugins.json"
        for wrong in ([], {"version": 2, "plugins": []}, {"version": 2, "plugins": {"x@y": "text"}}):
            with self.subTest(wrong=wrong):
                listing.write_text(json.dumps(wrong), "utf-8")
                self.assertEqual(self.app_presence(home), "unknown")
                rep = self.run_cleaner("claude")
                self.assertIn("nothing taken", rep["cause"])
                self.assertEqual(self.rec()["sides"]["claude"]["install_id"], install_id)
                self.assertEqual(self.sha_of(manager), sha0, "the program stays")
                shutil.rmtree(self.room / "trash")
                self.cleaner_claim("claude")
        listing.write_text(json.dumps({"version": 2, "plugins": {}}), "utf-8")  # valid and empty: gone
        self.assertEqual(self.app_presence(home), "absent")
        self.run_cleaner("claude")
        self.assertFalse(Path(manager).exists())
        self.assertNotIn("claude", self.rec().get("sides", {}) if (self.room / "plugins.json").exists() else {})

    def test_an_app_list_that_cannot_be_read_stops_a_removal_of_both_before_anything(self):
        claude, codex = self.both_set_up()
        env, log = self.apps_with_the_plugin()
        listing = self.tmp / "claude-home" / "plugins" / "installed_plugins.json"
        listing.write_text("[]", "utf-8")
        before = self.snapshot()
        rc, out = self.life_in(env, codex, "uninstall", "--side", "codex", "--both", "--json")
        self.assertNotEqual(rc, 0, out)
        rep = json.loads(out)
        self.assertEqual((rep["app_unknown"], rep["both"]), (["claude"], None), rep)
        self.assertIn("什麼都沒動", rep["stopped"])
        self.assertEqual(self.snapshot(), before, "the App list is read before the first act: nothing done")
        self.assertEqual(self.asked(log), [])
        any_expect = {"codex": {"mark": "a", "plugin": "b"}, "claude": {"mark": None, "plugin": None}}
        rep = self.py_in(env, codex, f"print(json.dumps(p.remove('codex', both=True, expect={any_expect!r})))")
        self.assertEqual(rep["app_unknown"], ["claude"], rep)
        self.assertEqual(self.snapshot(), before, "a direct remove() with any expect stops as early")
        self.assertEqual(sorted(self.rec()["sides"]), ["claude", "codex"])

    def py_in(self, env, root, *lines):
        """Run lines with plugin_life as p (from `root`'s lib); the last line printed, as JSON."""
        code = "\n".join(["import sys, json, os; sys.path.insert(0, sys.argv[1]); import plugin_life as p",
                          "from pathlib import Path", *lines])
        r = subprocess.run([PY, "-I", "-B", "-c", code, str(root / "lib"), str(self.tmp)], capture_output=True,
                           text=True, encoding="utf-8", env=env, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return json.loads(r.stdout.splitlines()[-1])

    def test_a_codex_cache_not_listed_whole_is_unknown_never_absent(self):
        claude, codex = self.both_set_up()
        env, _ = self.apps_with_the_plugin()
        home = "Path(sys.argv[2]) / 'codex-home'"
        out = self.py_in(env, codex, f"print(json.dumps([p.app_snapshot('codex', {home})['state'], p.app_presence('codex', {home})]))")
        self.assertEqual(out, ["listed", "installed"])
        out = self.py_in(env, codex, "real, n = os.scandir, [0]",
                         "def flaky(path):",
                         "    n[0] += 1",
                         "    if n[0] == 2: raise PermissionError(13, 'refused')",
                         "    return real(path)",
                         "os.scandir = flaky",
                         f"s = p.app_snapshot('codex', {home})",
                         f"n[0] = 0; print(json.dumps([s['state'], s['mark'], p.app_presence('codex', {home})]))")
        self.assertEqual(out, ["unknown", None, "unknown"])

    def test_only_the_one_reader_opens_an_app_list(self):
        import ast
        for src in sorted((REPO / "plugin").glob("*.py")) + sorted((REPO / "core").glob("*.py")):
            tree = ast.parse(src.read_text("utf-8"))
            funcs = [f for f in ast.walk(tree) if isinstance(f, ast.FunctionDef)]
            for node in ast.walk(tree):
                if isinstance(node, ast.Constant) and node.value in ("installed_plugins.json", ".codex-plugin"):
                    owner = min((f for f in funcs if f.lineno <= node.lineno <= f.end_lineno),
                                key=lambda f: f.end_lineno - f.lineno, default=None)
                    self.assertIn(getattr(owner, "name", None), ("app_snapshot", "_codex_found"),
                                  f"{src.name}:{node.lineno} reads an App list on its own")

    TAKE_OUT = ["listed = {'state': 'listed', 'ids': ['discord-ai-room@ai-room'], 'mark': 'm'}",
                "unknown = {'state': 'unknown', 'ids': [], 'mark': None}",
                "asked = []",
                "p.shutil.which = lambda name: 'x'",
                "p._app_cli = lambda exe, side, home, args, t: (asked.append(args[1]), (True, ''))[1]"]

    def test_take_plugin_out_decides_from_one_read_at_a_time(self):
        claude, codex = self.both_set_up()
        env, _ = self.apps_with_the_plugin()
        out = self.py_in(env, codex, *self.TAKE_OUT,
                         "reads = [unknown, listed, listed]  # the first read unknown, later ones recover",
                         "p.app_snapshot = lambda s, h: reads.pop(0) if reads else listed",
                         "a = p.take_plugin_out('codex', sys.argv[2])",
                         "reads[:] = [listed, unknown]  # the command line succeeds, the read-back is unknown",
                         "b = p.take_plugin_out('codex', sys.argv[2])",
                         "print(json.dumps([a, b, asked]))")
        first, then, asked = out
        self.assertEqual((first["removed"], first["manual"], first["unconfirmed"]), ([], True, []), first)
        self.assertEqual((then["removed"], then["manual"], then["unconfirmed"]),
                         ([], True, ["discord-ai-room@ai-room"]), then)
        self.assertEqual(asked.count("--help"), 1, "the first, unknown read asks no command line")

    def test_an_unknown_read_back_stops_the_next_side_and_a_retry_finishes(self):
        claude, codex = self.both_set_up()
        env, log = self.apps_with_the_plugin()
        rep = self.py_in(env, claude, *self.TAKE_OUT,
                         "real = p.app_snapshot",
                         "p.app_snapshot = lambda s, h: unknown if 'uninstall' in asked or 'remove' in asked else real(s, h)",
                         "print(json.dumps(p.remove('claude', both=True)))")
        self.assertEqual(rep.get("app_unconfirmed"), "codex", rep)
        self.assertIn("不確定外掛拿掉沒有", rep["stopped"])
        self.assertIn(str(self.room / "ai_room_codex.py"), rep["both"]["report"]["removed"], "its local parts went")
        self.assertEqual(rep["both"]["app"]["removed"], [])
        self.assertEqual(sorted(self.rec()["sides"]), ["claude"], "claude (the next side) not touched")
        rc, out = self.life_in(env, claude, "uninstall", "--side", "claude", "--both", "--json")
        self.assertEqual(rc, 0, out)
        rep = json.loads(out)
        self.assertIsNone(rep["both"]["report"], "codex's finished removal is not run again")
        self.assertFalse((self.room / "plugins.json").exists() and "claude" in self.rec().get("sides", {}))

    def test_the_cleaner_moves_no_token_while_the_install_record_has_a_wrong_shape(self):
        claude = self.plugin("a", "claude")
        self.setup_room(claude, "claude")
        self.claude_app(installed=False)
        mine = self.rec()["sides"]["claude"]
        token = self.tmp / "token-file.txt"
        code = "\n".join([
            "import sys, json; sys.path.insert(0, sys.argv[1]); import plugin_life as p",
            "from pathlib import Path",
            "token = Path(sys.argv[2]); token.write_text('x', 'utf-8')",
            "p.token_paths = lambda side: [token]",
            "p.time.sleep = lambda s: None",
            "real = p.uninstall",
            "def then_wrong(*a, **kw):  # the record gets a wrong shape once this side is taken away",
            "    done = real(*a, **kw)",
            "    p.RECORD.write_text(json.dumps({'sides': {'codex': []}}), 'utf-8')",
            "    return done",
            "p.uninstall = then_wrong",
            "rep = p._cleanup('claude', {'app_home': sys.argv[3], 'gen': int(sys.argv[4])}, 0.0)",
            "print(json.dumps({'moved': rep.get('token_moved'), 'there': token.exists()}))"])
        r = subprocess.run([PY, "-I", "-B", "-c", code, str(self.room), str(token), mine["app_home"], str(mine["gen"])],
                           capture_output=True, text=True, encoding="utf-8", env=self.env, timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        out = json.loads(r.stdout.splitlines()[-1])
        self.assertEqual(out, {"moved": [], "there": True}, "not known to be gone: the token stays")

    def test_the_legal_older_formats_still_read_as_before(self):
        claude = self.plugin("a", "claude")
        self.setup_room(claude, "claude")
        code = "\n".join([
            "import sys, json; sys.path.insert(0, sys.argv[1]); import plugin_life as p",
            "out = {}",
            "def shape(name, f, data): out[name] = f(data)",
            "shape('2.0.1 install', p.install_shape, {'sides': {'claude': {'version': '2.0.1', 'root': 'x',",
            "      'needs_core_api': [1, 2], 'files': {'a.py': '0' * 64}, 'when': 't'}},",
            "      'core': {'version': '2.0.1', 'api': 2, 'format': 1, 'by': 'claude', 'when': 't',",
            "      'files': {'ai_room.py': '0' * 64}}, 'core_held': '2.0.1'})",
            "shape('blocked', p.install_shape, {'sides': {'codex': {'blocked': True, 'installed': None}}})",
            "shape('empty install', p.install_shape, {})",
            "shape('first removal', p.removal_shape('claude'), {'id': 'a1', 'side': 'claude', 'install': None,",
            "      'gen': None, 'when': 't', 'in_use': ['x'], 'in_use_sha': {'x': ['0' * 64]}})",
            "shape('shortcut without lnk', p.shortcut_shape, {'path': 'x.lnk', 'target': 't', 'args': 'a'})",
            "shape('shortcut intent', p.shortcut_shape, {'intent': {'id': 'i', 'path': 'x', 'target': 't',",
            "      'args': 'a', 'lnk': '0' * 64, 'was': None}, 'past': ['h']})",
            "shape('list v2', p.app_list_shape, {'version': 2, 'plugins': {'d@m': [{'scope': 'user'}]}})",
            "shape('list v1', p.app_list_shape, {'version': 1, 'plugins': {'d@m': {'version': '1'}}})",
            "shape('list oldest', p.app_list_shape, {'d@m': {'version': '1'}})",
            "shape('wrong install', p.install_shape, {'sides': {'claude': {'files': []}}})",
            "shape('wrong core', p.install_shape, {'core': {'files': {'a': 1}}})",
            "shape('wrong shortcut', p.shortcut_shape, {'intent': []})",
            "print(json.dumps(out))"])
        r = subprocess.run([PY, "-I", "-B", "-c", code, str(claude / "lib")], capture_output=True,
                           text=True, encoding="utf-8", env=self.env, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        for name, why in out.items():
            self.assertEqual(bool(why), name.startswith("wrong"), (name, why))
        home = self.tmp / "claude-home"
        (home / "plugins").mkdir(parents=True, exist_ok=True)
        for data, seen in (({"discord-ai-room@ai-room": {"version": "1"}}, "installed"),
                           ({"version": 1, "plugins": {"discord-ai-room@ai-room": {}}}, "installed"),
                           ({"version": 2, "plugins": {}}, "absent")):
            (home / "plugins" / "installed_plugins.json").write_text(json.dumps(data), "utf-8")
            self.assertEqual(self.app_presence(home), seen, data)
        rec = self.rec()  # a 2.0.1 record: no build, gen, install id, app home, installed, manager
        for key in ("build", "gen", "install_id", "app_home", "installed", "manager"):
            rec["sides"]["claude"].pop(key, None)
        (self.room / "plugins.json").write_text(json.dumps(rec), "utf-8")
        rc, text = self.life(claude, "uninstall", "--side", "claude", "--dry-run")
        self.assertEqual(rc, 0, text)
        self.assertNotIn(self.UNREADABLE, text)

    # B1F13: each fact of a removal has one source, the record its first look made.

    def test_a_path_in_the_removal_record_is_decided_by_that_record_only(self):
        for between in (["later", "codex", 60], None):  # the background tries first, or none
            with self.subTest(later=bool(between)):
                shutil.rmtree(self.room, ignore_errors=True)
                codex = self.plugin("a", "codex")
                self.setup_room(codex, "codex")
                idle = self.room / "state" / "idle"
                idle.mkdir(parents=True, exist_ok=True)
                for name in ("a.json", "b.json"):
                    (idle / name).write_text(name, "utf-8")
                a, c = str(idle / "a.json"), str(idle / "c.json")
                sha_a = self.sha_of(a)
                # a conversation of this side registered after the release: its file is inside the folder
                talk = "12121212-3434-5656-7878-909090909090"
                y = str(idle / f"{talk}.json")
                registry = json.dumps({"version": 1, "sessions": [{"side": "codex", "session": talk, "label": "Codex-丙"}]})
                # a.json held by a real Win32 handle that lets others read it, never delete it
                plan = [["hold_read", [a]], ["life", ["uninstall", "--side", "codex"]], ["note"], ["release"],
                        ["write", {a: "rewritten after the release", c: "new after the release", y: "{}",
                                   str(self.room / "registry.json"): registry}]]
                plan += [between, ["note"]] if between else []
                out = self.steps(codex, plan + [["life", ["uninstall", "--side", "codex", "--json"]], ["note"]])
                self.assertIn(f"使用中，之後再清：{a}", out[0]["out"])  # THE ONE DELETE: the file, not its folder
                self.assertEqual(out[1]["codex"]["in_use_sha"][a], sha_a, "the original SHA")
                self.assertEqual(out[1]["codex"]["files"][a], sha_a, "the round's first list has it")
                self.assertNotIn(str(idle), out[1]["codex"]["in_use"], "a folder never waits by a fingerprint")
                if between:
                    self.assertEqual(out[2]["changed"], [a], "the background tries keep it")
                    self.assertEqual(out[3]["codex"]["kept"], {a: "changed"})
                rep = json.loads(out[-2]["out"])
                self.assertEqual(Path(a).read_text("utf-8"), "rewritten after the release", rep)
                self.assertTrue(Path(c).exists(), "added after the release: stays")
                # not on the round's first list: never the round's to take; once the last side is
                # completely removed, a conversation file of a kind of ours is THE LAST TIDY's (REMOVAL 14)
                self.assertFalse(Path(y).exists())
                self.assertIn(y, rep["cleared"])
                self.assertTrue(idle.is_dir(), "a folder that holds anything stays")
                self.assertIn(a, rep["changed"])
                self.assertEqual(sorted(rep["added"]), [c], "listed as staying: what nothing of ours takes")
                inside = [p for k in ("removed", "in_use") for p in rep[k] if Path(p) == idle or idle in Path(p).parents]
                self.assertEqual(inside, [], "decided by the record only, never fingerprinted afresh")
                lists = [set(rep.get(k) or []) for k in ("removed", "in_use", "changed", "unreadable", "added")]
                self.assertEqual(sum(map(len, lists)), len(set().union(*lists)), "no path in two lists")
                self.assertEqual(out[-1]["codex"]["kept"], {a: "changed"}, "the record keeps it")

    def test_a_versioned_app_list_without_its_plugins_is_unknown_and_takes_nothing(self):
        claude, manager, sha0 = self.held_manager()
        home = self.tmp / "claude-home"
        self.claude_app(installed=False)
        self.cleaner_claim("claude")
        install_id = self.rec()["sides"]["claude"]["install_id"]
        listing = home / "plugins" / "installed_plugins.json"
        for wrong in ({"version": 2}, {"version": 1}, {"version": 2, "plugin": {}}):
            with self.subTest(wrong=wrong):
                listing.write_text(json.dumps(wrong), "utf-8")
                self.assertEqual(self.app_presence(home), "unknown")
                rep = self.run_cleaner("claude")
                self.assertIn("nothing taken", rep["cause"])
                self.assertEqual((self.rec()["sides"]["claude"]["install_id"], self.sha_of(manager)), (install_id, sha0))
                shutil.rmtree(self.room / "trash", ignore_errors=True)
                self.cleaner_claim("claude")
        for legal, seen in (({"version": 2, "plugins": {}}, "absent"), ({"version": 1, "plugins": {}}, "absent"),
                            ({}, "absent"), ({"discord-ai-room@ai-room": {"version": "1"}}, "installed")):
            listing.write_text(json.dumps(legal), "utf-8")
            self.assertEqual(self.app_presence(home), seen, legal)
        listing.write_text(json.dumps({"version": 2, "plugins": {}}), "utf-8")
        self.run_cleaner("claude")
        self.assertFalse(Path(manager).exists(), "an explicit empty list: the cleaner removes")

    def test_the_look_marks_come_from_the_app_lists_the_look_checked(self):
        claude, codex = self.both_set_up()
        env, _ = self.apps_with_the_plugin()
        out = self.py_in(env, codex,
                         "real, reads = p.app_snapshot, []",
                         "p.app_snapshot = lambda s, h: reads.append(s) or real(s, h)",
                         "look = p.remove('codex', both=True, dry_run=True, ask_apps=False)",
                         "n = len(reads)",
                         "p.app_snapshot = lambda s, h: {'state': 'unknown', 'ids': [], 'mark': None}  # read later: unknown",
                         "marks = p.look_marks('codex', look, p.record())",
                         "now = {s: real(s, p.app_home_of(p.record(), s))['mark'] for s in p.SIDES}",
                         "print(json.dumps([n, marks, now, p.marks_known(marks), p.marks_known({'codex': {'plugin': None}})]))")
        n, marks, now, known, unknown = out
        self.assertEqual(n, 2, "each App list read once by the look")
        self.assertEqual({s: m["plugin"] for s, m in marks.items()}, now, "the marks of the very lists it checked")
        self.assertEqual((known, unknown), (True, False), "a mark of None is never confirmed")

    def two_claude_homes(self):
        """Both sides set up, Claude's settings in claude-home (A, its install record says so), both Apps
        listing the plugin; the removals below run where Claude's default folder is another, blank one
        (B). Returns (claude, codex, env with B as the default, log of the Apps' command lines, A)."""
        claude, codex = self.both_set_up()
        env, log = self.apps_with_the_plugin()
        a, b = self.tmp / "claude-home", self.tmp / "claude-other"
        (b / "plugins").mkdir(parents=True)
        (b / "plugins" / "installed_plugins.json").write_text(json.dumps({"version": 2, "plugins": {}}), "utf-8")
        self.assertEqual(self.rec()["sides"]["claude"]["app_home"], str(a))
        return claude, codex, dict(env, CLAUDE_CONFIG_DIR=str(b), CLAUDE_HOME=str(b)), log, a

    def homes_asked(self, log, app):
        """The settings folder each removal by `app`'s command line ran on."""
        lines = map(json.loads, log.read_text("utf-8").splitlines()) if log.exists() else []
        return [line[-1] for line in lines if line[0] == app and line[2] in ("uninstall", "remove")]

    def claude_note(self):
        path = self.room / "state" / "plugin-pending-claude.json"
        return json.loads(path.read_text("utf-8")) if path.exists() else None

    def test_a_retry_after_an_unconfirmed_app_goes_by_the_records_app_folder(self):
        claude, codex, env_b, log, a = self.two_claude_homes()
        listed = {"discord-ai-room@ai-room": [{"scope": "user"}]}
        rep = self.py_in(env_b, codex, *self.TAKE_OUT,
                         "real = p.app_snapshot",
                         "p.app_snapshot = lambda s, h: unknown if 'uninstall' in asked else real(s, h)",
                         "print(json.dumps(p.remove('codex', both=True)))")
        self.assertEqual(rep.get("app_unconfirmed"), "claude", rep)
        note = self.claude_note()
        self.assertEqual((note["app_home"], note["app_wait"], note["in_use"], note["kept"]),
                         (str(a), ["discord-ai-room@ai-room"], [], {}), "local parts done, its App waits: kept")
        self.assertEqual(sorted(self.rec()["sides"]), ["codex"])
        rc, out = self.life_in(dict(env_b, FAKE_APP_REFUSES="1"), codex, "uninstall", "--side", "codex", "--both", "--json")
        self.assertEqual(rc, 1, out)  # still listed in A: pending, Codex stays
        self.assertTrue(json.loads(out)["pending"], out)
        self.assertEqual(self.homes_asked(log, "claude"), [str(a)], "the record's App folder, never the default")
        self.assertEqual(json.loads((a / "plugins" / "installed_plugins.json").read_text("utf-8"))["plugins"], listed)
        self.assertEqual(sorted(self.rec()["sides"]), ["codex"])
        self.assertTrue((self.room / "ai_room_codex.py").exists())
        self.assertEqual(self.claude_note()["app_wait"], ["discord-ai-room@ai-room"], "it still waits")
        rc, out = self.life_in(env_b, codex, "uninstall", "--side", "codex", "--both", "--json")  # a normal retry
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.homes_asked(log, "claude"), [str(a)] * 2)
        self.assertEqual(json.loads((a / "plugins" / "installed_plugins.json").read_text("utf-8"))["plugins"], {})
        self.assertIsNone(self.claude_note(), "its App confirmed out: the record closed")
        self.assertFalse((self.room / "plugins.json").exists())

    def test_a_removal_ended_before_the_apps_command_line_resumes_from_its_record(self):
        claude, codex, env_b, log, a = self.two_claude_homes()
        code = "\n".join(["import sys, os; sys.path.insert(0, sys.argv[1]); import plugin_life as p",
                          "p.take_plugin_out = lambda *a, **kw: os._exit(3)  # the process ends right before the App",
                          "p.remove('codex', both=True)"])
        r = subprocess.run([PY, "-I", "-B", "-c", code, str(codex / "lib")], capture_output=True, text=True,
                           encoding="utf-8", env=env_b, timeout=120)
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        note = self.claude_note()
        self.assertEqual((note["app_home"], note["app_wait"], note["in_use"], note["kept"]),
                         (str(a), ["discord-ai-room@ai-room"], [], {}), "nothing left to clean, the App wait kept")
        self.assertEqual(sorted(self.rec()["sides"]), ["codex"], "claude's local parts went; codex not touched")
        rc, out = self.life_in(env_b, claude, "uninstall", "--side", "claude", "--json")  # a removal again, alone
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.homes_asked(log, "claude"), [], "a removal without its App part leaves the App alone")
        note = self.claude_note() or {}
        self.assertEqual((note.get("app_home"), note.get("app_wait")), (str(a), ["discord-ai-room@ai-room"]),
                         "the App wait and its folder carried over")
        rc, out = self.life_in(env_b, codex, "uninstall", "--side", "codex", "--both", "--json")
        self.assertEqual(rc, 0, out)
        rep = json.loads(out)
        self.assertEqual(rep["both"]["how"], "移除過，之後再清")
        self.assertIsNone(rep["both"]["report"], "claude's finished removal is not run again")
        self.assertEqual(self.homes_asked(log, "claude"), [str(a)], "resumed on the record's App folder")
        self.assertEqual(json.loads((a / "plugins" / "installed_plugins.json").read_text("utf-8"))["plugins"], {})
        self.assertIsNone(self.claude_note())
        self.assertFalse((self.room / "plugins.json").exists())

    def test_a_reinstall_before_the_apps_command_line_stops_before_touching_it(self):
        claude, codex, env_b, log, a = self.two_claude_homes()
        old_id = self.rec()["sides"]["claude"]["install_id"]
        ensure = [PY, "-I", "-B", str(claude / "lib" / "plugin_life.py"), "ensure", "--side", "claude", "--create"]
        rep = self.py_in(env_b, codex,
                         "import subprocess",
                         "real = p.other_side_removal",
                         "def then_again(*a, **kw):  # claude's local parts go, then it is set up again",
                         "    done = real(*a, **kw)",
                         f"    subprocess.run({ensure!r}, check=True, capture_output=True,",
                         f"                   env=dict(os.environ, CLAUDE_CONFIG_DIR={str(a)!r}, CLAUDE_HOME={str(a)!r}))",
                         "    return done",
                         "p.other_side_removal = then_again",
                         "print(json.dumps(p.remove('codex', both=True)))")
        self.assertEqual(rep["stopped"], "設定在預覽之後變了，請重新看一次。", rep)
        self.assertEqual(self.homes_asked(log, "claude"), [], "the new install's plugin in its App untouched")
        self.assertEqual(sorted(self.rec()["sides"]), ["claude", "codex"], "codex not touched")
        self.assertNotEqual(self.rec()["sides"]["claude"]["install_id"], old_id, "the new install stays")
        self.assertTrue((self.room / "ai_room_codex.py").exists())
        self.assertFalse((self.claude_note() or {}).get("app_wait"), "no App wait left for the new install")

    def test_a_reinstall_after_the_app_wait_is_written_stops_and_ends_the_wait(self):
        claude, codex, env_b, log, a = self.two_claude_homes()
        old_id = self.rec()["sides"]["claude"]["install_id"]
        ensure = [PY, "-I", "-B", str(claude / "lib" / "plugin_life.py"), "ensure", "--side", "claude", "--create"]
        rep = self.py_in(env_b, codex,
                         "import subprocess",
                         "real, seen = p.take_plugin_out, []",
                         "def then_again(*a, **kw):  # the App wait is in the record, then claude is set up again",
                         "    seen.append(json.loads((p.STATE / 'plugin-pending-claude.json').read_text('utf-8'))['app_wait'])",
                         f"    subprocess.run({ensure!r}, check=True, capture_output=True,",
                         f"                   env=dict(os.environ, CLAUDE_CONFIG_DIR={str(a)!r}, CLAUDE_HOME={str(a)!r}))",
                         "    return real(*a, **kw)",
                         "p.take_plugin_out = then_again",
                         "print(json.dumps([seen, p.remove('codex', both=True)]))")
        seen, rep = rep
        self.assertEqual(seen, [["discord-ai-room@ai-room"]], "the wait was written before the new setup")
        self.assertEqual(rep["stopped"], "設定在預覽之後變了，請重新看一次。", rep)
        self.assertEqual(self.homes_asked(log, "claude"), [], "the new install's plugin in its App untouched")
        self.assertEqual(sorted(self.rec()["sides"]), ["claude", "codex"], "codex not touched")
        self.assertNotEqual(self.rec()["sides"]["claude"]["install_id"], old_id, "the new install stays")
        self.assertTrue((self.room / "ai_room_codex.py").exists())
        self.assertFalse((self.claude_note() or {}).get("app_wait"), "the new setup ended the App wait")

    # B1F14: one removal, one record (its round), written before anything is let go and closed only by
    # its own round; folders inside-out.

    def ended_at(self, env, root, *lines):
        """Run lines with plugin_life as p (from `root`'s lib) that end the process with code 3 at some
        point of a removal (os._exit, nothing more written): the removal is interrupted there."""
        code = "\n".join(["import sys, json, os; sys.path.insert(0, sys.argv[1]); import plugin_life as p", *lines])
        r = subprocess.run([PY, "-I", "-B", "-c", code, str(root / "lib")], capture_output=True, text=True,
                           encoding="utf-8", env=env, timeout=120)
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)

    CUTS = {  # where a removal of both from codex ends: between two of its writes
        "after the record": ["p.other_side_removal = lambda *a, **kw: os._exit(3)"],
        "after the local part": ["p.take_out_waiting = lambda *a, **kw: os._exit(3)"],
        "after the App's command line": ["real = p._app_cli",
                                         "def cli(exe, side, home, args, t):",
                                         "    done = real(exe, side, home, args, t)",
                                         "    if args[1] == 'uninstall': os._exit(3)",
                                         "    return done",
                                         "p._app_cli = cli"],
        "before the close": ["p.app_wait_done = lambda *a, **kw: os._exit(3)"],
    }

    def test_a_removal_interrupted_between_its_writes_goes_on_from_its_one_record(self):
        listed = {"discord-ai-room@ai-room": [{"scope": "user"}]}
        for cut, lines in self.CUTS.items():
            with self.subTest(cut=cut):
                for top in ("room", "claude-home", "claude-other", "codex-home", "fakebin", "appdata", "home"):
                    shutil.rmtree(self.tmp / top, ignore_errors=True)
                if (self.tmp / "apps.log").exists():
                    (self.tmp / "apps.log").unlink()
                claude, codex, env_b, log, a = self.two_claude_homes()  # Claude's App in A; B the default here
                mine = self.rec()["sides"]["claude"]
                self.ended_at(env_b, codex, *lines, "p.remove('codex', both=True)")
                note = self.claude_note()
                self.assertEqual((note["app_home"], note["install"], note["gen"]), (str(a), mine["install_id"], mine["gen"]),
                                 "the round: its App folder and the install it removes")
                self.assertEqual(note["app_wait"], ["discord-ai-room@ai-room"], "the App part waits from the first write")
                gone = cut != "after the record"
                self.assertEqual(note["stage"], "app" if gone else "local")
                self.assertEqual("claude" in self.rec()["sides"], not gone, "the install record goes last")
                self.assertTrue((self.room / "ai_room_codex.py").exists(), "codex not touched")
                first_id = note["id"]
                if cut == "after the local part":  # Codex case 1: the App still lists it, refusing: pending
                    rc, out = self.life_in(dict(env_b, FAKE_APP_REFUSES="1"), codex, "uninstall", "--side", "codex",
                                           "--both", "--json")
                    self.assertEqual(rc, 1, out)
                    self.assertTrue(json.loads(out)["pending"], out)
                    self.assertEqual(self.homes_asked(log, "claude"), [str(a)], "the record's App folder, never B")
                    self.assertEqual(json.loads((a / "plugins" / "installed_plugins.json").read_text("utf-8"))["plugins"], listed)
                    self.assertEqual(sorted(self.rec()["sides"]), ["codex"], "the Codex side stays")
                    self.assertTrue((self.room / "ai_room_codex.py").exists())
                    self.assertEqual((self.claude_note()["id"], self.claude_note()["app_wait"]),
                                     (first_id, ["discord-ai-room@ai-room"]), "the same round still waits")
                rc, out = self.life_in(env_b, codex, "uninstall", "--side", "codex", "--both", "--json")  # it goes on
                self.assertEqual(rc, 0, out)
                asked = self.homes_asked(log, "claude")
                self.assertEqual(set(asked), {str(a)}, "only the record's App folder")
                self.assertEqual(len(asked), {"after the App's command line": 1, "before the close": 1,
                                              "after the local part": 2}.get(cut, 1), asked)
                self.assertEqual(json.loads((a / "plugins" / "installed_plugins.json").read_text("utf-8"))["plugins"], {})
                self.assertIsNone(self.claude_note(), "its own round closed it")
                self.assertFalse((self.room / "plugins.json").exists(), "both sides removed")
                self.assertFalse((self.room / "ai_room_codex.py").exists())

    def test_a_removal_ended_after_the_registry_finds_the_conversations_files_from_its_record(self):
        claude = self.plugin("a", "claude")
        self.setup_room(claude, "claude")
        talk = "56565656-7878-9090-1212-343434343434"
        (self.room / "registry.json").write_text(json.dumps(
            {"version": 1, "sessions": [{"side": "claude", "session": talk, "label": "Claude-丁"}]}), "utf-8")
        files = [self.room / "state" / "inbox" / f"{talk}.jsonl", self.room / "state" / "read" / f"{talk}.json"]
        for f in files:
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text("{}", "utf-8")
        self.ended_at(self.env, claude, "real = p.drop_conversations",
                      "def cut(side, dry_run, first, listing):  # the registry changes, then the process ends",
                      "    real(side, dry_run, first, listing)",
                      "    os._exit(3)",
                      "p.drop_conversations = cut",
                      "p.uninstall('claude')")
        self.assertEqual(json.loads((self.room / "registry.json").read_text("utf-8"))["sessions"], [], "off the registry")
        self.assertTrue(all(f.exists() for f in files), "its files not handled yet")
        self.assertEqual((self.claude_note()["sessions"], self.claude_note()["stage"]), ([talk], "local"))
        self.assertIn("claude", self.rec()["sides"])
        rc, out = self.life(claude, "uninstall", "--side", "claude", "--json")
        self.assertEqual(rc, 0, out)
        rep = json.loads(out)
        self.assertEqual(rep["conversations"], 1, "the batch found again by the record's ids")
        self.assertEqual([f.exists() for f in files], [False, False], rep)
        self.assertFalse((self.room / "plugins.json").exists())
        self.assertIsNone(self.claude_note(), "nothing waits: closed")

    # B1F15, THE BATCH FIRST: the conversations a removal takes off the registry are in its record before.
    ONE, TWO = "56565656-7878-9090-1212-343434343401", "56565656-7878-9090-1212-343434343402"
    THREE = "56565656-7878-9090-1212-343434343403"
    OLD_THREAD, NEW_THREAD = "200000000000000003", "200000000000000004"

    def joins(self, talk):
        """Lines: a conversation `talk` of the side joins (with its files) after the round's first record,
        right before the registry lock (`joins`, in drop_conversations' place)."""
        return ["real = p.drop_conversations",
                "def joins(side, dry_run, first, listing):",
                "    reg = p.ROOM / 'registry.json'",
                "    data = json.loads(reg.read_text('utf-8'))",
                f"    data['sessions'].append({{'side': 'claude', 'session': {talk!r}, 'label': 'Claude-{talk[-1]}',",
                f"                             'threads': [{self.OLD_THREAD!r}], 'reg': {talk[-2:]!r} * 16}})",
                "    reg.write_text(json.dumps(data), 'utf-8')",
                f"    for f in (p.STATE / 'inbox' / {talk + '.jsonl'!r}, p.STATE / 'read' / {talk + '.json'!r}):",
                "        f.parent.mkdir(parents=True, exist_ok=True)",
                "        f.write_text('{}', 'utf-8')",
                "    return real(side, dry_run, first, listing)"]

    def two_talks(self):
        claude = self.plugin("a", "claude")
        self.setup_room(claude, "claude")
        (self.room / "registry.json").write_text(json.dumps({"version": 1, "sessions": [
            {"side": "claude", "session": self.ONE, "label": "Claude-甲", "threads": [self.OLD_THREAD],
             "reg": "a" * 32}]}), "utf-8")
        files = [self.room / "state" / folder / f"{talk}{ext}" for talk in (self.ONE, self.TWO, self.THREE)
                 for folder, ext in (("inbox", ".jsonl"), ("read", ".json"))]
        for f in files[:2]:
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text("{}", "utf-8")
        return claude, files

    def test_a_conversation_joining_during_a_removal_is_in_its_batch_and_its_new_registration_gets_nothing_old(self):
        claude, files = self.two_talks()
        files = files[:4]
        self.ended_at(self.env, claude, *self.joins(self.TWO),
                      "def cut(side, dry_run, first, listing):  # the registry written, then the process ends",
                      "    joins(side, dry_run, first, listing)",
                      "    os._exit(3)",
                      "p.drop_conversations = cut",
                      "p.uninstall('claude')")
        self.assertEqual(json.loads((self.room / "registry.json").read_text("utf-8"))["sessions"], [], "both off")
        self.assertTrue(all(f.exists() for f in files), "their files not handled yet")
        note = self.claude_note()
        self.assertEqual(note["sessions"], [self.ONE, self.TWO], "the batch was in the record before the registry")
        self.assertTrue(all(str(f) in note["files"] for f in files), "the joined one's files on the first list")
        rc, out = self.life(claude, "uninstall", "--side", "claude", "--json")
        self.assertEqual(rc, 0, out)
        rep = json.loads(out)
        self.assertEqual(rep["conversations"], 2, rep)
        self.assertEqual([f.exists() for f in files], [False] * 4, rep)
        self.assertNotIn("added", rep)
        self.assertIsNone(self.claude_note(), "nothing waits: closed")
        # The same conversation registers again, on another thread, with the plugin set up again; a collector
        # round that read the registry before the removal queues one more event for its old registration,
        # and an older build one without a stamp.
        self.setup_room(claude, "claude")
        old = {"channel": self.OLD_THREAD, "main": False, "from": "jj", "tag": "", "human": True}
        got = self.py_in(self.env, claude,
                         "sys.path.insert(0, str(p.ROOM)); import ai_room as a",
                         "from types import SimpleNamespace",
                         "a.api = lambda *x, **k: {'id': '1'}",
                         "a.publish_roster = a._sync_roles_quietly = lambda side: None",
                         "a._labels_elsewhere = lambda side, strict=False: {}",
                         "a._check_threads = lambda side, threads: None",
                         f"a.deliver({self.ONE!r}, dict({old!r}, id='500000000000000001'), 'a' * 32)",
                         f"a.deliver({self.ONE!r}, dict({old!r}, id='500000000000000002'))",
                         f"a.cmd_join_room(SimpleNamespace(side='claude', session={self.ONE!r}, "
                         f"threads={self.NEW_THREAD!r}, new_thread=None, label='Claude-甲', note='', quiet=True))",
                         f"entry = a.find('claude', {self.ONE!r})",
                         "before = a.take_inbox(entry['session'])",
                         f"a.deliver({self.ONE!r}, {{'channel': {self.NEW_THREAD!r}, 'main': False, "
                         "'id': '500000000000000003', 'from': 'jj', 'tag': ''}, entry['reg'])",
                         "print(json.dumps([entry, before, a.take_inbox(entry['session'])]))")
        entry, before, after = got
        self.assertNotEqual(entry["reg"], "a" * 32)
        self.assertEqual(entry["threads"], [self.NEW_THREAD])
        self.assertEqual(before, [], "nothing from the old thread")
        self.assertEqual([it["id"] for it in after], ["500000000000000003"], "a new event comes as usual")

    def test_a_batch_that_cannot_be_written_leaves_the_registry_as_it_was(self):
        claude, files = self.two_talks()
        rep = self.py_in(self.env, claude, *self.joins(self.TWO),
                         "p.drop_conversations = joins",
                         "real_write = p.write_record",
                         "def full(side, note):",
                         "    if len(note.get('sessions') or []) > 1:",
                         "        raise OSError('the disk is full (test)')",
                         "    return real_write(side, note)",
                         "p.write_record = full",
                         "print(json.dumps(p.uninstall('claude')))")
        self.assertIn("移除紀錄寫不進去", rep.get("stopped", ""), rep)
        sessions = json.loads((self.room / "registry.json").read_text("utf-8"))["sessions"]
        self.assertEqual([s["session"] for s in sessions], [self.ONE, self.TWO], "the registry untouched")
        self.assertTrue(all(f.exists() for f in files[:4]), "nothing of theirs touched")
        self.assertEqual(self.claude_note()["sessions"], [self.ONE], "the record as it was")
        self.assertIn("claude", self.rec()["sides"], "the install record stays")
        self.assertNotIn("later", rep, "a stopped round starts nothing")
        # A later try (the round goes on by its first list); a third conversation joins during it, too.
        rep = self.py_in(self.env, claude, *self.joins(self.THREE), "p.drop_conversations = joins",
                         "print(json.dumps(p.uninstall('claude')))")
        self.assertEqual(rep["conversations"], 3, rep)
        self.assertFalse((self.room / "registry.json").exists(), "all off: emptied, it went with the last side")
        self.assertIn(str(self.room / "registry.json"), rep["cleared"])
        # A retry never claims what its first list lacks: the ones that joined since are not the round's.
        # Off the registry, their side completely removed, their files are THE LAST TIDY's (REMOVAL 14):
        # taken by their kind, as read now, and no longer listed as staying.
        self.assertEqual([f.exists() for f in files], [False] * 6)
        self.assertEqual(sorted(set(map(str, files[2:])) & set(rep["cleared"])), sorted(map(str, files[2:])), rep)
        self.assertEqual(rep["added"], [], rep)

    def test_a_registry_that_cannot_be_read_in_its_lock_stops_the_round_and_stays_as_it_is(self):
        claude, files = self.two_talks()
        half_written = (self.room / "registry.json").read_bytes()[:-3]
        rep = self.py_in(self.env, claude,
                         "real, real_ids = p.drop_conversations, p.side_sessions",
                         "def half(side):  # read whole just before the registry lock; half written in it",
                         "    ids = real_ids(side)",
                         "    reg = p.ROOM / 'registry.json'",
                         "    reg.write_bytes(reg.read_bytes()[:-3])",
                         "    return ids",
                         "def drop(*a, **kw):",
                         "    p.side_sessions = half",
                         "    return real(*a, **kw)",
                         "p.drop_conversations = drop",
                         "print(json.dumps(p.uninstall('claude')))")
        self.assertIn("名冊現在讀不到", rep.get("stopped", ""), rep)
        self.assertEqual((self.room / "registry.json").read_bytes(), half_written, "not written back")
        self.assertTrue(all(f.exists() for f in files[:2]), "nothing of the conversation's touched")
        self.assertIn("claude", self.rec()["sides"], "the install record stays")

    def test_an_older_rounds_close_does_not_clear_a_newer_rounds_record(self):
        claude = self.plugin("a", "claude")
        self.setup_room(claude, "claude")
        env, log = self.apps_with_the_plugin()
        a, b = self.tmp / "claude-home", self.tmp / "claude-other"  # two App folders: A first, B later
        (b / "plugins").mkdir(parents=True)
        listed = {"discord-ai-room@ai-room": [{"scope": "user"}]}
        (b / "plugins" / "installed_plugins.json").write_text(json.dumps({"version": 2, "plugins": listed}), "utf-8")
        life = str(claude / "lib" / "plugin_life.py")
        env_b = dict(env, CLAUDE_CONFIG_DIR=str(b), CLAUDE_HOME=str(b))
        rep = self.py_in(env, claude,
                         "import subprocess",
                         "real = p.take_plugin_out",
                         "def then_b(side, home, dry_run=False, still=None):  # A's plugin out; then B set up and pending",
                         "    out = real(side, home, dry_run, still=still)",
                         f"    subprocess.run([sys.executable, '-I', '-B', {life!r}, 'ensure', '--side', 'claude', '--create'],",
                         f"                   env={env_b!r}, check=True, capture_output=True)",
                         f"    subprocess.run([sys.executable, '-I', '-B', {life!r}, 'uninstall', '--side', 'claude',",
                         f"                    '--remove-plugin', '--json'], env=dict({env_b!r}, FAKE_APP_REFUSES='1'),",
                         "                   capture_output=True)",
                         "    return out",
                         "p.take_plugin_out = then_b",
                         "print(json.dumps(p.remove('claude', remove_plugin=True)))")
        self.assertEqual(self.homes_asked(log, "claude"), [str(a), str(b)], "A's plugin out; B's refused")
        self.assertEqual(json.loads((a / "plugins" / "installed_plugins.json").read_text("utf-8"))["plugins"], {})
        note = self.claude_note()
        self.assertNotEqual(note["id"], rep["rounds"]["claude"]["id"], "the record is B's round now")
        self.assertEqual((note["app_home"], note["app_wait"]), (str(b), ["discord-ai-room@ai-room"]),
                         "A's close left B's round as it was: B's plugin still pending")
        self.assertIn("另一輪", rep["plugin_out"]["not_closed"], "the report says it was not closed")
        self.assertEqual(json.loads((b / "plugins" / "installed_plugins.json").read_text("utf-8"))["plugins"], listed)
        rc, out = self.life_in(env_b, claude, "uninstall", "--side", "claude", "--remove-plugin", "--json")
        self.assertEqual(rc, 0, out)  # B's own round finishes it
        self.assertIsNone(self.claude_note())

    def test_a_round_is_its_id_app_folder_and_install_and_only_its_own_close_ends_its_wait(self):
        claude = self.plugin("a", "claude")
        self.setup_room(claude, "claude")
        start = ["rec, ids = p.record(strict=True), ['discord-ai-room@ai-room']"]
        first, same, removed, newer = self.py_in(
            self.env, claude, *start,
            "with p.install_lock():",
            "    first = p.open_round('claude', rec, {}, app_wait=ids, app_home='A')",
            "    same = p.open_round('claude', rec, first)  # the same install: it goes on",
            "    removed = p.open_round('claude', {'sides': {}}, same)  # no install record now: it goes on",
            "    newer = p.open_round('claude', rec, dict(first, gen=-1))  # another install's record: a new round",
            "print(json.dumps([first, same, removed, newer]))")
        self.assertEqual([same["id"], removed["id"]], [first["id"]] * 2, "the round goes on")
        self.assertEqual((removed["app_home"], removed["app_wait"]), (same["app_home"], first["app_wait"]),
                         "with its App part, by the record (no install record to say otherwise)")
        self.assertNotEqual(newer["id"], first["id"], "another install: a new round")
        self.assertEqual(newer["app_wait"], [], "the other install's App wait is not carried into it")
        said, before, after = self.py_in(
            self.env, claude, *start,
            "with p.install_lock():",
            "    r = p.round_of(p.open_round('claude', rec, {}, app_wait=ids, app_home='A'))",
            "before = json.loads(p.in_use_note('claude').read_text('utf-8'))",
            "said = [p.app_wait_done('claude', dict(r, **{k: v}))",
            "        for k, v in (('id', 'f' * 16), ('app_home', 'B'), ('install', 'another'), ('gen', -1))]",
            "same = json.loads(p.in_use_note('claude').read_text('utf-8'))",
            "said.append(p.app_wait_done('claude', r))",
            "print(json.dumps([said, [before, same], p.removal_record('claude', live=False)]))")
        self.assertEqual(said, ["other"] * 4 + [None], "id, App folder and install: all of them, or it is another's")
        self.assertEqual(before[1], before[0], "another round's close leaves the record as it was")
        self.assertEqual((after["id"], after["app_wait"]), (before[0]["id"], []), "its own close ends its App wait")

    def test_a_kept_child_keeps_its_folder_and_the_rest_of_the_folder_goes(self):
        codex = self.plugin("a", "codex")
        self.setup_room(codex, "codex")
        idle = self.room / "state" / "idle"
        (idle / "deep").mkdir(parents=True, exist_ok=True)
        kept, beside, deeper = idle / "a.json", idle / "b.json", idle / "deep" / "c.json"
        for f in (kept, beside, deeper):
            f.write_text(f.name, "utf-8")
        self.py_in(self.env, codex, f"p.close_removal('codex', {{}}, {{'changed': [{str(kept)!r}]}})",
                   "print(json.dumps(p.removal_record('codex')))")  # the real writer: an old record keeps only a.json
        self.assertEqual(json.loads((self.room / "state" / "plugin-pending-codex.json").read_text("utf-8"))["kept"],
                         {str(kept): "changed"})
        rc, out = self.life(codex, "uninstall", "--side", "codex", "--dry-run", "--json")
        look = json.loads(out)
        self.assertIn(str(beside), look["removed"], "the look lists the folder's other items one by one")
        self.assertNotIn(str(idle), look["removed"], "never the folder whole")
        rc, out = self.life(codex, "uninstall", "--side", "codex", "--json")
        self.assertEqual(rc, 0, out)
        rep = json.loads(out)
        self.assertEqual(kept.read_text("utf-8"), "a.json", "the kept file and its content stay")
        self.assertTrue(idle.is_dir(), "its folder stays")
        self.assertFalse(beside.exists() or deeper.exists() or (idle / "deep").exists(), "the checked items beside it go")
        self.assertIn(str(kept), rep["changed"])
        self.assertIn(str(beside), rep["removed"])
        self.assertNotIn(str(idle), rep["removed"])
        for key in ("removed", "in_use", "changed", "unreadable"):  # the report and the disk agree
            for path in rep.get(key) or []:
                self.assertEqual(Path(path).exists(), key != "removed", (key, path))
        lists = [set(rep.get(k) or []) for k in ("removed", "in_use", "changed", "unreadable")]
        self.assertEqual(sum(map(len, lists)), len(set().union(*lists)), "no path in two lists")
        self.assertEqual(json.loads((self.room / "state" / "plugin-pending-codex.json").read_text("utf-8"))["kept"],
                         {str(kept): "changed"}, "the record keeps it")

    def test_a_record_that_cannot_be_written_first_leaves_everything_as_it_was(self):
        claude, codex = self.both_set_up()
        env, log = self.apps_with_the_plugin()
        (self.room / "allow.json").write_text(json.dumps({"bots": {"claude": "1", "codex": "2"}, "relay": []}), "utf-8")
        before = self.snapshot()
        fail = "def fail(side, note): raise PermissionError(13, 'refused for the test')"
        for call in ("p.remove('codex', both=True, remove_plugin=True)", "p.uninstall('codex')",
                     "p.begin_removal('codex', both=True, app_after=True)"):
            with self.subTest(call=call):
                rep = self.py_in(env, codex, fail, "p.write_record = fail", f"print(json.dumps({call}))")
                said = rep[1] if isinstance(rep, list) else rep["stopped"]
                self.assertIn("移除紀錄寫不進去，什麼都沒動", said, rep)
                self.assertEqual(self.snapshot(), before, "config.json, allow.json, files and records as they were")
                self.assertEqual(self.asked(log), [], "no App asked")
        rc, out = self.life_in(env, codex, "uninstall", "--side", "codex", "--both", "--json")  # then it goes
        self.assertEqual(rc, 0, out)

    def test_a_record_that_does_not_read_back_as_written_stops_before_anything(self):
        claude, codex = self.both_set_up()
        env, log = self.apps_with_the_plugin()
        records = {str(self.room / "state" / f"plugin-pending-{s}.json") for s in ("claude", "codex")}
        before = self.snapshot()
        rep = self.py_in(env, codex,
                         "real = p.write_json",
                         "def landed(path, data):  # the record is on disk, but not as this removal wrote it",
                         "    if path.name.startswith('plugin-pending-'):",
                         "        data = dict(data, id='0' * 16)",
                         "    return real(path, data)",
                         "p.write_json = landed",
                         "print(json.dumps(p.remove('codex', both=True, remove_plugin=True)))")
        self.assertIn("移除紀錄寫不進去，什麼都沒動", rep["stopped"], rep)
        self.assertEqual({k: v for k, v in self.snapshot().items() if k not in records},
                         {k: v for k, v in before.items() if k not in records}, "nothing else touched")
        self.assertEqual(sorted(self.rec()["sides"]), ["claude", "codex"])
        self.assertEqual(self.asked(log), [], "no App asked")

    # B1F15: THE STOP GATE, THE ONE DELETE, the batch first.

    def test_a_cleanup_whose_first_record_cannot_be_written_touches_nothing(self):
        claude = self.plugin("a", "claude")
        self.setup_room(claude, "claude")
        token = self.tmp / "claude-bot.env"  # the file config.json points to: a stand-in, no token in it
        token.write_text("placeholder for the test\n", "utf-8")
        bot = "400000000000000001"
        (self.room / "config.json").write_text(json.dumps(
            {"machine": "TEST", "relay_bots": [bot], "sides": {"claude": {"bot_id": bot, "token_file": str(token)}}}),
            "utf-8")
        link = self.startup_link("claude")
        self.claude_app(installed=False)  # the App took the plugin out
        rec = self.rec()
        rec["sides"].pop("claude")  # an earlier process let go of the install record already
        (self.room / "plugins.json").write_text(json.dumps(rec), "utf-8")
        claim = self.room / "state" / "plugin-cleanup-claude.json"
        claim.write_text(json.dumps({"by": 0, "gen": None, "app_home": str(self.tmp / "claude-home")}), "utf-8")
        before = {k: v for k, v in self.snapshot().items() if k != str(claim)}
        rep = self.py_in(self.env, claude, "def fail(side, note): raise PermissionError(13, 'refused for the test')",
                         "p.write_record = fail", "print(json.dumps(p.cleanup('claude', retry_for=0)))")
        self.assertTrue(rep.get("record_unwritten"), rep)
        self.assertIn("什麼都沒動", rep["stopped"])
        self.assertIn("nothing taken", rep["cause"])
        self.assertEqual((rep["removed"], rep["token_moved"]), ([], []), rep)
        self.assertNotIn("shortcut_removed", rep)
        self.assertEqual(token.read_text("utf-8"), "placeholder for the test\n", "the file config.json points to stays")
        self.assertTrue(link.is_file(), "the startup shortcut stays")
        self.assertFalse((self.room / "state" / "relay-ask.json").exists(), "no relay note")
        after = {k: v for k, v in self.snapshot().items()
                 if k != str(claim) and not Path(k).name.startswith("removed-claude-")}  # its own report, in trash/
        self.assertEqual(after, before, "nothing moved, deleted or written")

    def build_48_record(self, codex):
        """codex removed by build 48, which let go of its install record and took its programs and the
        core: its removal record still waits for state/idle as a whole, by that folder's fingerprint
        (a.json and b.json in it), and keeps a.json as changed. a.json is, byte for byte, what the
        fingerprint says: kept wins all the same. c.json came later. Returns (idle, a, b, c)."""
        self.setup_room(codex, "codex")
        idle = self.room / "state" / "idle"
        idle.mkdir(parents=True, exist_ok=True)
        a, b, c = idle / "a.json", idle / "b.json", idle / "c.json"
        for f in (a, b):
            f.write_text(f.name, "utf-8")
        mine = self.rec()["sides"]["codex"]
        note = {"id": "4848484848484848", "side": "codex", "install": mine["install_id"], "gen": mine["gen"],
                "when": "2026-12-08 21:20:00", "in_use": [str(idle)],
                "in_use_sha": {str(idle): {"a.json": self.sha_of(a), "b.json": self.sha_of(b)}},
                "kept": {str(a): "changed"}, "app_home": str(self.tmp / "codex-home"), "app_wait": []}
        for name in ("plugins.json", "ai_room.py", "ai_room_check.py", "plugin_life.py", "ai_room_codex.py", "python.txt"):
            (self.room / name).unlink(missing_ok=True)  # what build 48 took
        (self.room / "state" / "plugin-pending-codex.json").write_text(json.dumps(note), "utf-8")
        c.write_text("came later", "utf-8")
        return idle, a, b, c

    def test_a_build_48_record_keeps_its_kept_child_through_uninstall_later_and_cleanup(self):
        for how in ("uninstall", "later", "cleanup"):
            with self.subTest(how=how):
                shutil.rmtree(self.room, ignore_errors=True)
                shutil.rmtree(self.tmp / "codex-home", ignore_errors=True)
                codex = self.plugin("a", "codex")
                idle, a, b, c = self.build_48_record(codex)
                if how == "uninstall":
                    rc, out = self.life(codex, "uninstall", "--side", "codex", "--json")
                    self.assertEqual(rc, 0, out)
                    rep = json.loads(out)
                elif how == "later":
                    rc, out = self.life(codex, "later", "--side", "codex")
                    self.assertEqual(rc, 0, out)
                    rep = json.loads(next((self.room / "trash").rglob("later-codex-*.json")).read_text("utf-8"))
                else:  # the App let the plugin go; the cleaner, by the claim an always-on program left
                    (self.tmp / "codex-home" / "plugins").mkdir(parents=True)
                    (self.room / "state" / "plugin-cleanup-codex.json").write_text(json.dumps(
                        {"by": 0, "gen": None, "app_home": str(self.tmp / "codex-home")}), "utf-8")
                    rep = self.py_in(self.env, codex, "print(json.dumps(p.cleanup('codex', retry_for=0)))")
                    self.assertFalse(rep.get("stopped"), rep)
                self.assertEqual(a.read_text("utf-8"), "a.json", "kept: never taken, even as it was")
                self.assertTrue(c.exists() and idle.is_dir(), "added later, and the folder that holds them")
                self.assertFalse(b.exists(), rep)
                self.assertEqual([p for p in rep["removed"] if idle in Path(p).parents or Path(p) == idle], [str(b)])
                self.assertEqual(rep["changed"], [str(a)], "the report says what the disk shows")
                self.assertNotIn(str(a), rep.get("in_use") or [])
                if how != "later":  # the later tries only try what waits: they do not look for more
                    self.assertIn(str(c), rep["added"])
                note = json.loads((self.room / "state" / "plugin-pending-codex.json").read_text("utf-8"))
                self.assertEqual((note["kept"], note["in_use"]), ({str(a): "changed"}, []), "kept, carried on")

    def test_a_clean_removal_of_one_side_then_the_last_takes_everything_of_ours(self):
        claude, codex = self.plugin("a", "claude"), self.plugin("a", "codex")
        self.setup_room(claude, "claude", "--with-manager")
        (self.room / "config.json").unlink()  # nothing of the owner's in the shared folder
        self.life(codex, "ensure", "--side", "codex", "--create")
        link = self.startup_link("claude")
        state = self.room / "state"
        c_id, x_id = "11111111-2222-3333-4444-555555555555", "66666666-7777-8888-9999-000000000000"
        (self.room / "registry.json").write_text(json.dumps({"version": 1, "sessions": [
            {"side": "claude", "session": c_id, "label": "Claude-甲"},
            {"side": "codex", "session": x_id, "label": "Codex-乙"}]}), "utf-8")
        for rel in (f"inbox/{c_id}.jsonl", f"read/{c_id}.json", f"inbox/{x_id}.jsonl", f"idle/{x_id}.json",
                    "poll-cursor-claude.json", "control-claude.json", "poll-cursor-codex.json", "manager.log",
                    "codex-app.json"):
            (state / rel).parent.mkdir(parents=True, exist_ok=True)
            (state / rel).write_text("{}", "utf-8")
        ours = sorted(str(p) for p in self.room.rglob("*") if p.is_file() and p.name != "install.lock")
        for side, root in (("claude", claude), ("codex", codex)):
            rc, out = self.life(root, "uninstall", "--side", side, "--json")
            self.assertEqual(rc, 0, out)
            rep = json.loads(out)
            for key in ("in_use", "changed", "unreadable", "added"):
                self.assertEqual(rep.get(key) or [], [], (side, key, rep))
            if side == "claude":  # one side gone, the other stays: none of the last leftovers go
                self.assertFalse(link.exists())
                self.assertTrue((state / f"inbox/{x_id}.jsonl").exists() and (self.room / "ai_room.py").exists())
                self.assertNotIn("cleared", rep)
                for rel in ("removed-claude.json", "install.lock", "registry.lock"):
                    self.assertTrue((state / rel).is_file(), rel)
                self.assertEqual([s["side"] for s in json.loads((self.room / "registry.json").read_text("utf-8"))["sessions"]],
                                 ["codex"])
        # Said plainly: after a clean removal of both, nothing of ours stays. The last step took the
        # removal notes, the emptied registry and the locks, then state/ and the shared folder, each
        # only once empty (nothing of the owner's was in it).
        self.assertFalse(self.room.exists(), sorted(p.as_posix() for p in self.room.rglob("*")))
        self.assertEqual(sorted(rep["cleared"]), sorted(map(str, [
            state / "removed-claude.json", state / "removed-codex.json", self.room / "registry.json",
            state / "registry.lock", state / "install.lock", state, self.room])))
        self.assertEqual(rep["kept_for_you"], [])
        self.assertTrue(all(not Path(p).exists() for p in ours))

    def test_a_state_file_held_through_the_removal_goes_later_by_the_first_list(self):
        claude = self.plugin("a", "claude")
        cursor = self.room / "state" / "poll-cursor-claude.json"
        for edit in (False, True):
            with self.subTest(edit=edit):
                shutil.rmtree(self.room, ignore_errors=True)
                self.setup_room(claude, "claude")
                cursor.write_text('{"after": "1"}', "utf-8")
                sha0 = self.sha_of(cursor)
                # held by a real handle that lets others read it, never delete it; let go at the later
                # tries' first wait (and, with edit, changed then)
                out = self.exclusive_run(claude / "lib", "uninstall", "claude",
                                         {"hold": [str(cursor)], "share": 1, "edit": [str(cursor)] if edit else []},
                                         kept=edit)
                self.assertEqual(out["before"]["files"][str(cursor)], sha0, "on the round's first list")
                self.assertEqual(out["before"]["in_use"], [str(cursor)])
                rep = out["rep"]
                self.assertEqual(cursor.exists(), edit, rep)
                self.assertEqual(rep.get("changed") or [], [str(cursor)] if edit else [])
                self.assertEqual(rep["removed"], [] if edit else [str(cursor)])
        # The owner's from now on, in a later round too: set up again and removed again, even with the
        # content back to what the first list had.
        cursor.write_text('{"after": "1"}', "utf-8")
        self.assertEqual(self.sha_of(cursor), sha0)
        self.setup_room(claude, "claude")
        rc, out = self.life(claude, "uninstall", "--side", "claude", "--json")
        rep = json.loads(out)
        self.assertTrue(cursor.exists(), rep)
        self.assertEqual(rep["changed"], [str(cursor)])
        self.assertNotIn(str(cursor), rep["removed"])

    def test_a_file_added_after_the_first_list_stays_and_is_listed(self):
        claude = self.plugin("a", "claude")
        self.setup_room(claude, "claude")
        late = self.room / "state" / "claude-late.json"
        rep, text = self.py_in(self.env, claude, "import io, contextlib",
                               "real = p.list_round",
                               "def listed(*a):",
                               "    got = real(*a)",
                               "    (p.STATE / 'claude-late.json').write_text('{}', 'utf-8')  # right after the list",
                               "    return got",
                               "p.list_round = listed",
                               "rep = p.uninstall('claude', later_tries=False)",
                               "said = io.StringIO()",
                               "with contextlib.redirect_stdout(said): p._print_side(rep, False)",
                               "print(json.dumps([rep, said.getvalue()]))")
        self.assertTrue(late.exists(), rep)
        self.assertEqual(rep["added"], [str(late)])
        self.assertNotIn(str(late), rep["removed"])
        self.assertIn(f"不在這次移除的清單上（後來才有，或看不出是這一邊的），留著：{late}", text)
        self.assertFalse((self.room / "plugins.json").exists(), "the rest went")

    def test_a_round_that_ended_after_its_first_list_goes_on_by_that_list(self):
        claude = self.plugin("a", "claude")
        self.setup_room(claude, "claude")
        state = self.room / "state"
        cursor, control = state / "poll-cursor-claude.json", state / "control-claude.json"
        for f in (cursor, control):
            f.write_text("{}", "utf-8")
        self.ended_at(self.env, claude, "p.drop_conversations = lambda *a, **kw: os._exit(3)",  # after the list
                      "p.uninstall('claude')")
        listed = self.claude_note()["files"]
        self.assertTrue(str(cursor) in listed and str(control) in listed, listed)
        cursor.write_text('{"after": "edited"}', "utf-8")  # the owner's now: not what the list has
        later = state / "claude-later.json"
        later.write_text("{}", "utf-8")
        rc, out = self.life(claude, "uninstall", "--side", "claude", "--json")
        rep = json.loads(out)
        self.assertEqual(rc, 0, out)
        self.assertTrue(cursor.exists() and later.exists(), rep)
        self.assertFalse(control.exists(), rep)
        self.assertEqual(rep["changed"], [str(cursor)], "never read afresh: the list's SHA decides")
        self.assertEqual(rep["added"], [str(later)], "not on the list: never claimed on a retry")

    # B1F16: THE LAST TIDY.

    def test_the_last_leftovers_wait_for_a_held_file_and_go_with_the_step_that_ends_the_wait(self):
        for how in ("uninstall", "cleanup"):  # the later tries a manual removal starts; the cleaner
            with self.subTest(how=how):
                shutil.rmtree(self.room, ignore_errors=True)
                shutil.rmtree(self.tmp / "claude-home", ignore_errors=True)
                claude = self.plugin("a", "claude")
                self.setup_room(claude, "claude")
                state = self.room / "state"
                (self.room / "notes").mkdir()
                (self.room / "notes" / "mine.md").write_text("我的筆記\n", "utf-8")
                (self.room / "claude-bot.dpapi").write_bytes(b"sealed for the test")  # setup's token: to trash
                (self.room / "registry.json").write_text(json.dumps({"version": 1, "sessions": [
                    {"side": "claude", "session": "11111111-2222-3333-4444-555555555555", "label": "Claude-甲"}]}), "utf-8")
                cursor = state / "poll-cursor-claude.json"
                cursor.write_text('{"after": "1"}', "utf-8")
                if how == "cleanup":  # the App let the plugin go; the cleaner, by an always-on program's claim
                    self.claude_app(installed=False)
                    self.cleaner_claim("claude")
                out = self.exclusive_run(self.room if how == "cleanup" else claude / "lib", how, "claude",
                                         {"hold": [str(cursor)], "share": 1})  # read, never deleted, until let go
                self.assertEqual(out["note"]["in_use"], [str(cursor)])
                for rel in ("registry.json", "state/removed-claude.json", "state/install.lock", "state/registry.lock"):
                    self.assertIn(rel, out["room"], "while a file waits, the last leftovers stay")
                rep = out["rep"]
                self.assertFalse(cursor.exists(), rep)
                self.assertEqual(sorted(p.name for p in self.room.iterdir()), ["config.json", "notes", "trash"], rep)
                self.assertEqual((self.room / "notes" / "mine.md").read_text("utf-8"), "我的筆記\n")
                self.assertTrue(list((self.room / "trash").rglob("claude-claude-bot.dpapi")), "the token, in trash")
                self.assertEqual(sorted(rep["cleared"]), sorted(map(str, [
                    state / "removed-claude.json", self.room / "registry.json", state / "registry.lock",
                    state / "install.lock", state])), "the step that ended the wait took them, and says so")

    @unittest.skipUnless(os.name == "nt", "lock files are deleted only on Windows (and held with msvcrt here)")
    def test_the_last_leftovers_go_only_as_expected_and_never_after_a_stopped_round(self):
        claude = self.plugin("a", "claude")
        self.setup_room(claude, "claude")
        state, reg = self.room / "state", self.room / "registry.json"
        reg.write_text(json.dumps({"version": 1, "sessions": [
            {"side": "claude", "session": "11111111-2222-3333-4444-555555555555", "label": "Claude-甲"}]}), "utf-8")
        # The last side removed with its last step held back: what is left is what the next step finds.
        self.py_in(self.env, claude, "p.clear_leftovers = lambda: []", "print(json.dumps(p.uninstall('claude')))")
        self.assertEqual(sorted(q.name for q in state.iterdir()), ["install.lock", "registry.lock", "removed-claude.json"])
        before = {str(q): q.read_bytes() for q in self.room.rglob("*") if q.is_file()}
        # A stopped round does none of it: its first record cannot be written (uninstall; the cleaner).
        fail = "def fail(side, note): raise PermissionError(13, 'refused for the test')"
        for entry in ("p.uninstall('claude')", "p.cleanup('claude', retry_for=0)"):
            with self.subTest(entry=entry):
                if "cleanup" in entry:
                    self.claude_app(installed=False)
                    (state / "plugin-cleanup-claude.json").write_text(json.dumps(
                        {"by": 0, "gen": None, "app_home": str(self.tmp / "claude-home")}), "utf-8")
                rep = self.py_in(self.env, claude, fail, "p.write_record = fail", f"print(json.dumps({entry}))")
                self.assertTrue(rep.get("record_unwritten"), rep)
                self.assertNotIn("cleared", rep)
                now = {str(q): q.read_bytes() for q in self.room.rglob("*") if q.is_file() and "trash" not in q.parts}
                self.assertEqual(now, before, "nothing deleted")
        shutil.rmtree(self.room / "trash", ignore_errors=True)  # the cleaner's report

        def tidy(*held):
            """THE LAST TIDY now, with these lock files held by this process meanwhile."""
            import msvcrt
            handles = []
            try:
                for name in held:
                    f = open(state / name, "a+")
                    msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                    handles.append(f)
                return self.py_in(self.env, claude, "print(json.dumps(p.clear_leftovers()))")
            finally:
                for f in handles:
                    f.close()
        # A collector still runs (it holds its lock): nothing goes.
        self.assertEqual(tidy("receiver-claude.lock"), [])
        (state / "receiver-claude.lock").unlink()
        self.assertTrue((state / "removed-claude.json").exists())
        # A lock another program holds, one written to, a registry with a conversation on it and a note
        # with a field this program never writes: they stay.
        (state / "room-setup.lock").write_text("busy", "utf-8")
        reg.write_text(json.dumps({"version": 1, "sessions": [{"side": "gemini", "session": "x", "label": "G"}]}), "utf-8")
        (state / "removed-codex.json").write_text(json.dumps({"when": 1.0, "at": "2026-12-09 14:00:00", "mine": 1}), "utf-8")
        self.assertEqual(sorted(tidy("registry.lock")), [str(state / "install.lock"), str(state / "removed-claude.json")])
        self.assertEqual(sorted(q.name for q in state.iterdir()), ["registry.lock", "removed-codex.json", "room-setup.lock"])
        self.assertTrue(reg.exists(), "its lock held: not even looked at")
        (state / "removed-codex.json").unlink()
        self.assertEqual(tidy(), [str(state / "registry.lock"), str(state / "install.lock")])
        self.assertTrue(reg.exists(), "a conversation is on it")
        reg.write_text(json.dumps({"version": 1, "sessions": [], "mine": "my note"}), "utf-8")
        tidy()
        self.assertTrue(reg.exists(), "something not the core's is in it")
        reg.write_text(json.dumps({"version": 1, "sessions": []}), "utf-8")
        (state / "room-setup.lock").write_bytes(b"")
        self.assertEqual(tidy(), [str(reg), str(state / "registry.lock"), str(state / "room-setup.lock"),
                                  str(state / "install.lock"), str(state)])
        self.assertEqual(sorted(q.name for q in self.room.iterdir()), ["config.json"], "the owner's settings stay")
        # The removal's own report says what went (the command line too).
        self.setup_room(claude, "claude")
        rc, out = self.life(claude, "uninstall", "--side", "claude")
        self.assertEqual(rc, 0, out)
        self.assertIn("空鎖檔、移除紀錄、清空的名冊、收件程式的紀錄檔也直接刪了", out)
        self.assertIn(str(state / "removed-claude.json"), out)
        self.assertFalse(state.exists(), out)

    def test_the_last_tidy_takes_the_always_on_programs_logs_as_they_write_them(self):
        claude = self.plugin("a", "claude")
        self.setup_room(claude, "claude")
        state = self.room / "state"
        self.py_in(self.env, claude, "p.clear_leftovers = lambda: []", "print(json.dumps(p.uninstall('claude')))")
        line = "12-09 17:45:00 claude was taken off this computer: this program ends\n"
        ours = ("collector-claude.log", "collector-claude.log.1", "collector-codex.log", "manager.log", "manager.log.1")
        for name in ours:
            (state / name).write_text(line * 3, "utf-8")
        (state / "collector-codex.log.1").write_text("my own notes under that name\n", "utf-8")
        cleared = self.py_in(self.env, claude, "print(json.dumps(p.clear_leftovers()))")
        for name in ours:
            self.assertIn(str(state / name), cleared)
            self.assertFalse((state / name).exists())
        self.assertEqual(sorted(q.name for q in state.iterdir()), ["collector-codex.log.1"],
                         "not as their lines begin: it stays, and state/ with it")

    # B4: THE LAST SIDE'S PYTHON (copies of our own Python under python/; the removal runs from this
    # computer's Python here, so nothing holds them unless a test does).

    COPY_FILES = ("python.exe", "python314.dll", "LICENSE.txt", "Lib/site.py")

    def own_copy(self, root, how="attempt", tag=None):
        """A copy of our own Python under python/ with a few files: "attempt" (its folder made and written
        down by begin_private_attempt), "claim" (made by the panel with no Python: its claim bound at the
        finish, bind_claim), "unbound" (written down at a finish, no creation record), "none" (no record)."""
        if how == "attempt":
            tag = self.py_in(self.env, root, "print(json.dumps(p.begin_private_attempt('claude')[0]))")
        folder = self.room / "python" / tag
        folder.mkdir(parents=True, exist_ok=True)
        for name in self.COPY_FILES:
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            (folder / name).write_bytes(f"{tag} {name}".encode())
        (folder / ".ai-room-python.json").write_text(json.dumps({"ours": "discord-ai-room", "tag": tag}), "utf-8")
        if how == "claim":
            (folder / ".ai-room-fetch").write_text("ab" * 16, "utf-8")
            self.py_in(self.env, root, f"p.bind_claim(p.copies(), {tag!r})", "print(1)")
        if how == "unbound":
            self.py_in(self.env, root, "known = p.copies()",
                       f"known[{tag!r}] = {{'state': 'ours', 'made_here': False, 'by': 'claude'}}",
                       "p.write_copies(known)", "print(1)")
        return folder

    def test_the_last_side_takes_only_the_copies_its_records_name_and_their_notes(self):
        claude = self.plugin("a", "claude")
        self.setup_room(claude, "claude")
        py, state = self.room / "python", self.room / "state"
        made = self.own_copy(claude)
        panel = self.own_copy(claude, "claim", "3.14.10-panel0000001")
        nobody = self.own_copy(claude, "none", "3.14.10-nobody000001")
        unbound = self.own_copy(claude, "unbound", "3.14.10-unbound00001")
        swapped = self.own_copy(claude)  # moved away to keep; another folder at its path, its mark copied in
        swapped.rename(self.tmp / "kept-for-a-look")
        swapped.mkdir()
        shutil.copyfile(self.tmp / "kept-for-a-look" / ".ai-room-made.json", swapped / ".ai-room-made.json")
        (swapped / "theirs.txt").write_text("new data", "utf-8")
        reclaimed = self.own_copy(claude, "claim", "3.14.10-reclaimed0001")
        (reclaimed / ".ai-room-fetch").write_text("cd" * 16, "utf-8")  # not the claim bound at its finish
        (py / "readme.txt").write_text("我的筆記", "utf-8")
        for tag in (made.name, nobody.name):
            (state / f"python-finish-{tag}.json").write_text(json.dumps(dict.fromkeys(
                ("ours", "tag", "claim", "used", "why", "by", "at"), "x") | {"tag": tag}), "utf-8")
        (state / "python-switch.json").write_text(json.dumps(
            {"to": None, "zips": [], "why": "zip", "by": "claude", "at": "x", "left": ["zip"]}), "utf-8")
        (state / "python-missing.txt").write_bytes(b"C:\\gone\\python.exe\r\n")
        before = tree_hash(py)
        rc, out = self.life(claude, "uninstall", "--side", "claude", "--dry-run", "--json")
        look = json.loads(out)
        self.assertEqual(tree_hash(py), before, "a look deletes nothing")
        self.assertEqual(look["python_copies"], sorted(map(str, (made, panel))))
        rc, out = self.life(claude, "uninstall", "--side", "claude", "--json")
        self.assertEqual(rc, 0, out)
        rep = json.loads(out)
        self.assertEqual(rep["python_copies"], sorted(map(str, (made, panel))))
        for folder in (made, panel):
            self.assertFalse(folder.exists(), rep)
            for name in self.COPY_FILES:
                self.assertIn(str(folder / name), rep["removed"])
        for folder in (nobody, unbound, swapped, reclaimed):
            self.assertTrue(folder.is_dir(), f"no record made when it was created names it: kept {folder}")
        self.assertEqual((swapped / "theirs.txt").read_text("utf-8"), "new data")
        self.assertEqual(sorted(map(tuple, rep["python_kept"])), sorted(
            (str(f), "not_ours") for f in (unbound, swapped, reclaimed)))
        for path in (nobody, unbound, swapped, reclaimed, py / "readme.txt"):
            self.assertIn(str(path), rep["kept_for_you"])
        self.assertNotIn(str(py), rep["kept_for_you"])
        # THE LAST TIDY: the notes of copies that are gone, the pending switch and the hooks' note went;
        # the records of python/ stay while copies they list are there, and so state/ and the folder.
        left = sorted(q.name for q in state.iterdir())
        self.assertEqual(left, ["python-copies.json", f"python-finish-{nobody.name}.json"], rep["cleared"])
        for name in (f"python-finish-{made.name}.json", "python-switch.json", "python-missing.txt"):
            self.assertIn(str(state / name), rep["cleared"])

    def test_one_side_removed_leaves_python_whole_and_the_last_side_takes_it(self):
        claude, codex = self.both_set_up()
        copy = self.own_copy(claude)
        py, records = self.room / "python", self.room / "state" / "python-copies.json"
        before, note, kept = tree_hash(py), (self.room / "python.txt").read_bytes(), records.read_bytes()
        rc, out = self.life(claude, "uninstall", "--side", "claude", "--json")
        self.assertEqual(rc, 0, out)
        rep = json.loads(out)
        self.assertEqual((tree_hash(py), (self.room / "python.txt").read_bytes(), records.read_bytes()),
                         (before, note, kept), "nothing under python/, nor what names it, while codex stays")
        self.assertNotIn("python_copies", rep)
        self.assertFalse(any(str(py) in p for p in rep["removed"] + rep["in_use"]))
        rc, out = self.life(codex, "uninstall", "--side", "codex", "--json")
        self.assertEqual(rc, 0, out)
        rep = json.loads(out)
        self.assertEqual(rep["python_copies"], [str(copy)])
        self.assertFalse(py.exists(), rep)
        self.assertFalse((self.room / "state").exists(), rep["cleared"])
        self.assertEqual(sorted(p.name for p in self.room.iterdir()), ["config.json"])

    def test_a_held_copy_file_keeps_the_last_round_open_and_the_later_step_takes_it_then_tidies(self):
        claude = self.plugin("a", "claude")
        self.setup_room(claude, "claude")
        copy = self.own_copy(claude)
        held = copy / "python.exe"
        # held as a running program holds its own python.exe: others may read it, nobody may delete it
        out = self.exclusive_run(claude / "lib", "uninstall", "claude", {"hold": [str(held)], "share": 1})
        self.assertEqual(out["before"]["in_use"], [str(held)], "the copy's file waits, as listed")
        self.assertIn(f"使用中，之後再清：{held}", out["out"])
        for rel in (f"python/{copy.name}/python.exe", "state/removed-claude.json", "state/install.lock",
                    "state/python-copies.json"):
            self.assertIn(rel, out["room"], "while a copy file waits, the round stays open: no last tidy")
        rep = out["rep"]
        self.assertFalse((self.room / "python").exists(), rep)
        self.assertIn(str(held), rep["removed"])
        self.assertEqual(sorted(p.name for p in self.room.iterdir()), ["config.json", "trash"], rep)
        self.assertIn(str(self.room / "state" / "python-copies.json"), rep["cleared"])

    def test_a_held_copy_file_is_not_taken_once_a_side_is_set_up_again_meanwhile(self):
        claude = self.plugin("a", "claude")
        self.setup_room(claude, "claude")
        copy = self.own_copy(claude)
        held = copy / "python.exe"
        out = self.exclusive_run(claude / "lib", "uninstall", "claude",
                                 {"hold": [str(held)], "share": 1, "reinstall": str(claude / "lib" / "plugin_life.py")},
                                 kept=True)  # its entry stays in the removal record
        self.assertEqual(out["before"]["in_use"], [str(held)])
        self.assertTrue(held.is_file(), "set up again while it waited: the copy is not taken")
        self.assertIn(str(held), out["rep"]["in_use_left"])
        self.assertTrue((self.room / "state" / "python-copies.json").is_file())

    def test_records_of_python_that_cannot_be_read_now_stop_the_last_removal_before_anything(self):
        claude = self.plugin("a", "claude")
        self.setup_room(claude, "claude")
        self.own_copy(claude)
        records = self.room / "state" / "python-copies.json"
        for bad in ("{not json", json.dumps({"copies": {"3.14.10-abcdef": {"state": "mine"}}})):
            with self.subTest(bad=bad):
                records.write_text(bad, "utf-8")
                before = self.snapshot()
                rc, out = self.life(claude, "uninstall", "--side", "claude", "--json")
                rep = json.loads(out)
                self.assertEqual(rep["record_unreadable"], str(records), rep)
                self.assertEqual(self.snapshot(), before, "nothing done")

    def test_a_copy_a_shortcut_of_the_owners_starts_stays(self):
        claude = self.plugin("a", "claude")
        self.setup_room(claude, "claude")
        copy = self.own_copy(claude)
        startup = self.tmp / "appdata" / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
        startup.mkdir(parents=True, exist_ok=True)
        (startup / "my collector.lnk").write_bytes(b"L\0\0\0" + str(copy / "pythonw.exe").encode("utf-16-le"))
        rc, out = self.life(claude, "uninstall", "--side", "claude", "--json")
        rep = json.loads(out)
        self.assertTrue((copy / "python.exe").exists(), rep)
        self.assertEqual(rep["python_kept"], [[str(copy), "referenced"]])
        self.assertTrue((startup / "my collector.lnk").exists())

    def test_the_hooks_missing_python_note_goes_once_python_txt_names_a_checked_one(self):
        claude = self.plugin("a", "claude")
        self.setup_room(claude, "claude")
        state = self.room / "state"
        note = self.room / "python.txt"
        hook = claude / "lib" / "hook.cmd"

        def hook_run():
            r = subprocess.run(["cmd.exe", "/d", "/c", "call", str(hook), "claude", "check"], capture_output=True,
                               env=self.env, cwd=str(self.tmp), timeout=60)
            self.assertEqual(r.returncode, 0, r.stderr)
            return r
        working = note.read_bytes()
        hook_run()
        self.assertFalse((state / "python-missing.txt").exists(), "python.txt's Python is there")
        note.write_bytes(str(self.tmp / "gone (x86) & co" / "python.exe").encode())
        r = hook_run()
        self.assertEqual((r.stdout, r.stderr), (b"", b""), "the hook stays silent in the conversation")
        self.assertEqual((state / "python-missing.txt").read_bytes(), b"claude\r\n", "said for the panel")
        note.unlink()
        (state / "python-missing.txt").unlink()
        hook_run()
        self.assertFalse((state / "python-missing.txt").exists(), "no python.txt: setup not done, nothing said")
        note.write_bytes(str(self.tmp / "gone" / "python.exe").encode())
        record = (self.room / "plugins.json").read_bytes()
        (self.room / "plugins.json").unlink()  # as after the last removal, python.txt still held
        hook_run()
        self.assertFalse((state / "python-missing.txt").exists(), "after a removal: nothing said")
        (self.room / "plugins.json").write_bytes(record)
        hook_run()
        self.assertTrue((state / "python-missing.txt").exists())
        note.write_bytes(working)
        self.setup_room(claude, "claude")  # 修好: python.txt written again with a Python checked now
        self.assertFalse((state / "python-missing.txt").exists())

    # The reviewer's case (12-09, build 57): both sides' always-on collectors running, each holding its
    # receiver and poller locks; the sides removed one by one. The locks a program of ours holds wait
    # (in use) and go once it has ended; the last step then runs THE LAST TIDY.

    @staticmethod
    def held(path):
        try:
            Path(path).read_bytes()
        except PermissionError:
            return True
        except OSError:
            return False
        return False

    def running_collectors(self):
        code = "import sys; sys.path.insert(0, sys.argv[1]); import ai_room as a; a.serve(sys.argv[2])"
        procs = [subprocess.Popen([PY, "-I", "-B", "-c", code, str(self.room), side], env=self.env,
                                  stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                  creationflags=0x08000000) for side in ("claude", "codex")]
        self.addCleanup(lambda: [p.kill() for p in procs if p.poll() is None])
        locks = {side: [self.room / "state" / f"{name}-{side}.lock" for name in ("receiver", "poller")]
                 for side in ("claude", "codex")}
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline and not all(self.held(p) for ps in locks.values() for p in ps):
            time.sleep(0.2)
        self.assertTrue(all(self.held(p) for ps in locks.values() for p in ps), "both collectors hold their locks")
        return procs, locks

    def removed_while_collecting(self, first, second):
        claude, codex = self.both_set_up()
        roots = {"claude": claude, "codex": codex}
        (self.room / "notes.txt").write_text("我的筆記", "utf-8")
        config = (self.room / "config.json").read_bytes()
        procs, locks = self.running_collectors()
        for side in (first, second):
            rc, out = self.life(roots[side], "uninstall", "--side", side, "--json")
            self.assertEqual(rc, 0, out)
            rep = json.loads(out)
            for lock in locks[side]:
                self.assertNotIn(str(lock), rep.get("unreadable") or [], "a lock of ours a program of ours holds is not kept")
                self.assertIn(str(lock), rep["in_use"], "it waits, as listed")
            self.assertTrue(rep["later"], "the later step is started")
        for p in procs:
            self.assertEqual(p.wait(timeout=60), 0, "each collector sees its side removed and ends")
        deadline = time.monotonic() + 120
        while (self.room / "state").exists() and time.monotonic() < deadline:
            time.sleep(0.5)
        left = sorted(str(p.relative_to(self.room)) for p in self.room.rglob("*") if "trash" not in p.parts)
        self.assertFalse((self.room / "state").exists(), left)
        self.assertEqual(sorted(p.name for p in self.room.iterdir()), ["config.json", "notes.txt", "trash"], left)
        self.assertEqual((self.room / "config.json").read_bytes(), config)
        self.assertEqual((self.room / "notes.txt").read_text("utf-8"), "我的筆記")

    def test_collectors_running_claude_removed_first_their_locks_and_notes_go_once_they_end(self):
        self.removed_while_collecting("claude", "codex")

    def test_collectors_running_codex_removed_first_their_locks_and_notes_go_once_they_end(self):
        self.removed_while_collecting("codex", "claude")

    # The reviewer's case (12-09, build 64): the same, with each side's collector started by its real
    # entry point, as its startup shortcut starts it (collector_argv), so each writes its log under
    # state/ (collector_log) and says there that its side was removed. THE LAST TIDY takes the logs too,
    # once both have ended, and an ending collector makes neither state/ nor its log again.

    def collectors_by_entry_points(self):
        # No Discord: the bots are not shown online, and the Codex one looks for no codex.exe.
        (self.room / "config.json").write_text(json.dumps({"machine": "TEST", "presence": False,
                                                           "codex_wake": False}), "utf-8")
        argv = {"claude": [PY, "-B", str(self.room / "ai_room.py"), "serve", "--side", "claude"],
                "codex": [PY, "-B", str(self.room / "ai_room_codex.py"), "serve"]}
        procs = {side: subprocess.Popen(argv[side], env=self.env, cwd=str(self.tmp), stdin=subprocess.DEVNULL,
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                        creationflags=0x08000000) for side in argv}
        self.addCleanup(lambda: [p.kill() for p in procs.values() if p.poll() is None])
        locks = {side: [self.room / "state" / f"{name}-{side}.lock" for name in ("receiver", "poller")]
                 for side in argv}
        logs = [self.room / "state" / f"collector-{side}.log" for side in argv]
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline and not (all(self.held(p) for ps in locks.values() for p in ps)
                                                   and all(p.is_file() for p in logs)):
            time.sleep(0.2)
        self.assertTrue(all(self.held(p) for ps in locks.values() for p in ps), "both collectors hold their locks")
        self.assertTrue(all("started" in p.read_text("utf-8") for p in logs), "each logs to its file")
        return procs, locks

    def removed_while_collecting_by_entry_points(self, first, second):
        claude, codex = self.both_set_up()
        roots = {"claude": claude, "codex": codex}
        (self.room / "notes.txt").write_text("我的筆記", "utf-8")
        procs, locks = self.collectors_by_entry_points()
        config = (self.room / "config.json").read_bytes()
        rc, out = self.life(roots[first], "uninstall", "--side", first, "--json")
        self.assertEqual(rc, 0, out)
        self.assertEqual(procs[first].wait(timeout=60), 0, f"{first}'s collector sees its side removed and ends")
        self.assertIsNone(procs[second].poll(), f"{second}'s goes on")
        rc, out = self.life(roots[second], "uninstall", "--side", second, "--json")
        self.assertEqual(rc, 0, out)
        self.assertTrue(json.loads(out)["later"], "the later step is started")
        self.assertEqual(procs[second].wait(timeout=60), 0)
        deadline = time.monotonic() + 120
        while (self.room / "state").exists() and time.monotonic() < deadline:
            time.sleep(0.5)
        left = sorted(str(p.relative_to(self.room)) for p in self.room.rglob("*") if "trash" not in p.parts)
        self.assertFalse((self.room / "state").exists(), left)
        self.assertEqual(sorted(p.name for p in self.room.iterdir()), ["config.json", "notes.txt", "trash"], left)
        self.assertEqual((self.room / "config.json").read_bytes(), config)
        self.assertEqual((self.room / "notes.txt").read_text("utf-8"), "我的筆記")

    def test_collectors_by_their_entry_points_claude_removed_first_state_goes_logs_too(self):
        self.removed_while_collecting_by_entry_points("claude", "codex")

    def test_collectors_by_their_entry_points_codex_removed_first_state_goes_logs_too(self):
        self.removed_while_collecting_by_entry_points("codex", "claude")

    # Every delete in plugin_life.py, by the function it is in. THE ONE DELETE: a removal deletes a file
    # only in delete_one and a folder only in empty_folders (an empty rmdir); anything else is one of
    # these, each for its reason. A new delete anywhere else fails this test.
    DELETES_ALLOWED = {
        "delete_one": "THE ONE DELETE: a file, only as the round's first list has it, never while kept",
        "empty_folders": "THE ONE DELETE's folder step: a folder only by an empty rmdir",
        "write_json": "its own tmp file, made by this same run, when the replace fails",
        "drop_file": "notes only this program writes (python-switch.json, its own tmp files) and the hooks' "
                     "python-missing.txt once python.txt names a Python checked just now",
        "clear_problem": "the problem note, a note only this program writes",
        "finish_switch": "the ZIP of a finished Python copy, checked on each try",
        "replace_files": "its own half copies (.new files), undone when a copy fails",
        "_ensure_locked": "a program file a new setup no longer wants, only while its install record's SHA says so",
        "release_claim": "the cleaner's own claim, only while it is still the one given",
        "write_relay_ask": "relay-ask.json, a note only this program writes, once nothing is left in it",
        "drop_install_record": "plugins.json, once it lists no side and no core",
        "close_record": "the removal record itself, once nothing it lists waits",
        "without_old_hooks": "its own tmp file of an App settings rewrite",
        "take_helper_commands": "state/commands-<side>.json, a note only the helper writes, once every command it "
                                "lists was taken away from Discord (the helper moved to the other side)",
        "drop_stand_in": "THE STAND-IN: a folder of ours in the system's temp folder (named and marked so), file by "
                         "file once nothing runs from it, then its empty rmdir; never under the shared folder",
        "Schtasks": "KEEP's task XML, its own tmp file in the system's temp folder, made by this same create",
    }

    def test_every_delete_in_plugin_life_is_the_one_delete_or_a_named_exception(self):
        import ast
        tree = ast.parse((REPO / "plugin" / "plugin_life.py").read_text("utf-8"))
        found = {}
        for top in tree.body:
            for node in ast.walk(top):
                if not isinstance(node, ast.Attribute):
                    continue
                named = node.attr in ("unlink", "rmdir", "rmtree", "removedirs") or \
                    (node.attr == "remove" and isinstance(node.value, ast.Name) and node.value.id == "os")
                if named:
                    where = top.name if isinstance(top, (ast.FunctionDef, ast.ClassDef)) else "<module>"
                    found.setdefault(where, []).append((node.attr, node.lineno))
        self.assertIn("delete_one", found)
        self.assertIn("empty_folders", found)
        stray = {f: lines for f, lines in found.items() if f not in self.DELETES_ALLOWED}
        self.assertEqual(stray, {}, "a delete outside THE ONE DELETE and its named exceptions")
        rmtree = [(f, n) for f, lines in found.items() for a, n in lines if a == "rmtree"]
        self.assertEqual(rmtree, [], "no rmtree at all: a folder goes only once empty")
        self.assertEqual({a for a, _ in found["empty_folders"]}, {"rmdir"})
        self.assertEqual({a for a, _ in found["delete_one"]}, {"unlink"})

    def test_both_never_hands_over_to_an_older_removal_and_stops_on_its_record(self):
        claude, codex = self.both_set_up()
        for life in (codex / "lib" / "plugin_life.py", self.room / "plugin_life.py"):
            life.write_text(re.sub(r"^REMOVAL = \d+", "REMOVAL = 3", life.read_text("utf-8"), flags=re.M), "utf-8")
        env, log = self.apps_with_the_plugin()
        rec = str(self.room / "plugins.json")
        before = self.snapshot()
        out = self.steps(claude, [["before_first", [rec]], ["life", ["uninstall", "--side", "claude", "--both",
                                                                     "--remove-plugin", "--json"]], ["release"]], env)
        self.assertNotEqual(out[0]["rc"], 0, out[0])
        rep = json.loads(out[0]["out"])
        self.assertIn("這一支", rep["both"]["how"], "an older side is removed by this program")
        self.assertEqual(rep["removed_sides"], [], "neither side removed")
        self.assertIn("兩邊都沒移除", rep["stopped"])
        self.assertEqual(self.asked(log), [], "no app asked to take anything out")
        self.assertEqual(self.snapshot(), before, "nothing deleted")
        rc, text = self.life_in(env, claude, "uninstall", "--side", "claude", "--both", "--json")
        self.assertEqual(rc, 0, text)  # readable: the mixed removal goes through
        rep = json.loads(text)
        self.assertIn("這一支", rep["both"]["how"])
        self.assertFalse((self.room / "ai_room_codex.py").exists())

    BUILD_42 = "81d1b08"  # build 42: REMOVAL 4, and no nested field checks in its removal

    def committed_plugin(self, commit, side):
        """A side's plugin as committed at `commit`, read with git; the test skips without the history."""
        def git(*args):
            return subprocess.run(["git", "-C", str(REPO), *args], capture_output=True, timeout=60)
        names = git("ls-tree", "-r", "--name-only", commit, "--", f"plugins/{side}")
        if names.returncode != 0 or not names.stdout:
            self.skipTest(f"{commit} is not in this copy's history")
        for name in names.stdout.decode("utf-8").split("\n"):
            if name:
                dest = self.tmp / commit / name[len("plugins/"):]
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(git("show", f"{commit}:{name}").stdout)
        return self.tmp / commit / side

    def test_a_removal_hands_over_only_to_one_with_its_checks_and_takes_an_older_side_over(self):
        old = self.committed_plugin(self.BUILD_42, "codex")
        self.assertEqual(json.loads((old / "lib" / "bundle.json").read_text("utf-8"))["build"], 42)
        for codex_is, spoil in (("new", True), ("42", True), ("42", False)):
            with self.subTest(codex=codex_is, spoiled=spoil):
                for top in ("room", "claude-home", "codex-home", "fakebin"):
                    shutil.rmtree(self.tmp / top, ignore_errors=True)
                claude = self.plugin("a", "claude")
                codex = self.plugin("a", "codex") if codex_is == "new" else old
                self.setup_room(claude, "claude")
                self.assertEqual(self.life(codex, "ensure", "--side", "codex", "--create")[0], 0)
                env, log = self.apps_with_the_plugin()
                rec_path = self.room / "plugins.json"
                spoiled = self.rec()
                spoiled["sides"]["codex"]["installed"]["needs"] = "1"  # a nested field of the wrong type
                before = {k: v for k, v in self.snapshot().items() if k != str(rec_path)}
                plan = [["spoil_before_first", str(rec_path), json.dumps(spoiled)]] if spoil else []
                out = self.steps(claude, plan + [["life", ["uninstall", "--side", "claude", "--both", "--json"]]], env)
                rep = json.loads(out[0]["out"])
                ours = str(codex / "lib" / "plugin_life.py") if codex_is == "new" else str(self.room / "plugin_life.py")
                self.assertEqual(rep["both"]["how"], ours, "its own step at the same REMOVAL; else the newer copy")
                if spoil:
                    self.assertNotEqual(out[0]["rc"], 0, rep)
                    self.assertIn("兩邊都沒移除", rep["stopped"])  # its step said it did nothing (B1F14)
                    self.assertEqual(json.loads(rec_path.read_text("utf-8")), spoiled, "neither side's record touched")
                    self.assertEqual({k: v for k, v in self.snapshot().items() if k != str(rec_path)}, before,
                                     "nothing removed on either side")
                    self.assertEqual(self.asked(log), [], "no App asked")
                else:  # the newer build takes the older side over: the whole removal goes through
                    self.assertEqual(out[0]["rc"], 0, rep)
                    self.assertFalse((self.room / "ai_room_codex.py").exists())
                    self.assertFalse(rec_path.exists(), "both sides removed")
                    self.assertIn(str(self.room / "state" / "removed-codex.json"), rep["cleared"],
                                  "its note written, then taken with the last leftovers")

    def test_setup_never_rewrites_an_install_record_it_cannot_confirm(self):
        codex = self.plugin("b", "codex")
        self.assertEqual(self.life(codex, "ensure", "--side", "codex", "--create")[0], 0)
        path = self.room / "plugins.json"
        good = path.read_bytes()
        install_id = self.rec()["sides"]["codex"]["install_id"]
        claude = self.plugin("a", "claude")
        for broken in (good[:len(good) // 2], b"[]", json.dumps({"sides": {"codex": "x"}}).encode()):
            with self.subTest(broken=broken[:30]):
                path.write_bytes(broken)
                text = self.assert_stopped_untouched(claude, "ensure", "--side", "claude", "--create")
                self.assertIn("安裝紀錄沒有改寫", text)
        path.write_bytes(good)
        before = self.snapshot()
        out = self.steps(claude, [["hold", [str(path)]], ["life", ["ensure", "--side", "claude", "--create"]],
                                  ["release"]])
        self.assertNotEqual(out[0]["rc"], 0, out[0])
        self.assertIn("安裝紀錄沒有改寫", out[0]["out"])
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.rec()["sides"]["codex"]["install_id"], install_id)
        self.assertEqual(self.life(claude, "ensure", "--side", "claude", "--create")[0], 0)  # readable: set up
        self.assertEqual(set(self.rec()["sides"]), {"claude", "codex"})

    def test_a_listed_path_that_cannot_be_looked_at_now_keeps_its_entry(self):
        claude, manager, sha0 = self.held_manager()
        out = self.steps(claude, [["hold", [manager]], *self.FIRST[1:], ["release"], ["blind", [manager]],
                                  ["life", ["uninstall", "--side", "claude"]], ["later", "claude", 0.05], ["note"],
                                  ["blind", []]])
        self.first_removal(manager, sha0, *out[:2])
        again, _, note = out[2:]
        self.assertIn("之前移除過", again["out"], "removed before, never the old way")
        self.assertIn(f"使用中，之後再清：{manager}", again["out"])
        self.assertEqual(note["claude"]["in_use_sha"], {manager: sha0}, "the entry and its SHA stay")
        self.assertTrue(Path(manager).exists())

    def test_a_new_setup_takes_over_a_waiting_path_and_its_record_decides_then(self):
        claude, manager, sha0 = self.held_manager()
        out = self.steps(claude, [["hold", [manager]], *self.FIRST[1:], ["release"],
                                  ["life", ["ensure", "--side", "claude", "--create", "--with-manager"]], ["note"]])
        self.first_removal(manager, sha0, *out[:2], gone=False)  # set up again since
        self.assertEqual(out[3]["claude"], None, "the new install lists it with its own SHA: the entry closed")
        rc, text = self.life(claude, "uninstall", "--side", "claude")
        self.assertEqual(rc, 0, text)
        self.assertNotIn("之前移除過", text)
        self.assertFalse(Path(manager).exists(), "removed as the new install record says")

    def test_the_later_tries_wait_while_the_install_record_cannot_be_read(self):
        claude, manager, sha0 = self.held_manager()
        rec = self.room / "plugins.json"
        out = self.steps(claude, [["hold", [manager]], *self.FIRST[1:], ["release"]])
        rec.write_text(json.dumps({"sides": {}}), "utf-8")  # there, and held at the tries below
        out = self.steps(claude, [["hold", [manager, str(rec)]], ["release_later", 4], ["later", "claude", 60], ["note"]])
        self.assertEqual(out[0]["removed"], [manager], "tried again once it could be read, never taken as stop")
        self.assertFalse(Path(manager).exists())
        self.assertEqual(out[1]["claude"], None)

    def test_the_cleaner_stopped_by_the_plugin_back_in_its_app_keeps_the_record(self):
        claude = self.plugin("a", "claude")
        manager, core, link = self.held_set(claude)
        mine, sha0 = self.rec()["sides"]["claude"], self.sha_of(manager)
        self.claude_app(installed=False)
        self.cleaner_claim("claude")
        app = self.tmp / "claude-home" / "plugins" / "installed_plugins.json"
        out = self.exclusive_run(self.room, "cleanup", "claude", {"hold": [str(manager)], "app_back": str(app)},
                                 kept=True)
        self.assertEqual(out["rep"]["in_use_left"], [str(manager)])
        note = json.loads((self.room / "state" / "plugin-pending-claude.json").read_text("utf-8"))
        self.assertEqual(note["in_use_sha"], {str(manager): sha0}, "the original SHA stays")
        self.assertEqual([note["install"], note["gen"]], [mine["install_id"], mine["gen"]])
        manager.write_bytes(manager.read_bytes() + b"\n# the owner added this line\n")
        self.assert_edit_kept(claude, str(manager))

    def test_a_real_1_9_install_is_still_removed_the_old_way(self):
        claude = self.plugin("a", "claude")
        self.room.mkdir(parents=True, exist_ok=True)
        for src, name in (("core/ai_room.py", "ai_room.py"), ("manager/ai_room_manager.py", "ai_room_manager.py")):
            r = subprocess.run(["git", "-C", str(REPO), "show", f"4e30a53:{src}"], capture_output=True, timeout=60)
            if r.returncode != 0:
                self.skipTest("1.9.10 is not in this repository's history")
            (self.room / name).write_bytes(r.stdout)
        (self.room / "installed.json").write_text(json.dumps({"sides": {"claude": {"version": "1.9.10"}}}), "utf-8")
        rc, text = self.life(claude, "uninstall", "--side", "claude", "--dry-run")
        self.assertIn("會移除 1 個", text)
        rc, text = self.life(claude, "uninstall", "--side", "claude")
        self.assertEqual(rc, 0, text)
        self.assertFalse((self.room / "ai_room_manager.py").exists(), "no records of ours: the old way's file goes")
        self.assertNotIn("claude", json.loads((self.room / "installed.json").read_text("utf-8"))["sides"])

    def test_a_cleaner_that_ended_or_is_gone_does_not_block_the_next(self):
        claude = self.plugin("a", "claude")
        self.setup_room(claude, "claude")
        claim = self.room / "state" / "plugin-cleanup-claude.json"
        self.claude_app(installed=False)
        self.cleaner_claim("claude")
        self.claude_app(installed=True)
        self.assertTrue(self.run_cleaner("claude").get("abandoned"))
        self.assertFalse(claim.exists(), "an abandoned cleaner gives its claim back")
        code = "\n".join([  # start_cleanup with the start of the cleaner faked: argv[2] = its pid, or 'fail'
            "import sys, subprocess; sys.path.insert(0, sys.argv[1]); import plugin_life as p",
            "class Started: pid = 0 if sys.argv[2] == 'fail' else int(sys.argv[2])",
            "def start(*a, **k):",
            "    if sys.argv[2] == 'fail': raise OSError('cannot start')",
            "    return Started()",
            "subprocess.Popen = start",
            "print(p.start_cleanup('claude', 1), p.start_cleanup('claude', 1))"])

        def start(pid):
            r = subprocess.run([PY, "-I", "-B", "-c", code, str(claude / "lib"), str(pid)],
                               capture_output=True, text=True, encoding="utf-8", env=self.env, timeout=60)
            return r.stdout.strip() + r.stderr
        self.assertEqual(start(os.getpid()), "True False", "one at a time while it runs")
        dead = subprocess.run([PY, "-c", "import os; print(os.getpid())"], capture_output=True, text=True).stdout.strip()
        held = json.loads(claim.read_text("utf-8"))
        claim.write_text(json.dumps(dict(held, cleaner=int(dead))), "utf-8")
        self.assertEqual(start(os.getpid()), "True False", "its cleaner was stopped: the claim does not block")
        claim.unlink()
        self.assertEqual(start("fail"), "False False")
        self.assertFalse(claim.exists(), "a start that failed gives the claim back")

    def test_a_settings_file_held_for_a_moment_is_read_again(self):
        root = self.plugin("a", "claude")
        settings, _ = self.old_way("claude")
        code = "\n".join([  # the first replace finds the file held, and the app saves it meanwhile
            "import sys, os, json; sys.path.insert(0, sys.argv[1]); import plugin_life as p",
            "path = p.Path(sys.argv[2]); real = os.replace; n = [0]",
            "def replace(a, b):",
            "    if n[0] == 0:",
            "        n[0] = 1; app = json.loads(path.read_text('utf-8')); app['theme'] = 'saved meanwhile'",
            "        path.write_text(json.dumps(app), 'utf-8'); raise PermissionError('held')",
            "    return real(a, b)",
            "os.replace = replace",
            "p.without_old_hooks(path, path.with_name('backup.json')); print('done')"])
        r = subprocess.run([PY, "-I", "-B", "-c", code, str(root / "lib"), str(settings)],
                           capture_output=True, text=True, encoding="utf-8", env=self.env, timeout=60)
        self.assertEqual(r.stdout.strip(), "done", r.stderr)
        after = json.loads(settings.read_text("utf-8"))
        self.assertEqual(after["theme"], "saved meanwhile", "never put back from the old snapshot")
        self.assertNotIn("ai_room", json.dumps(after["hooks"]))

    def test_cleanup_after_removal_moves_the_token_to_trash(self):
        claude = self.plugin("a", "claude")
        self.setup_room(claude, "claude")
        token = self.tmp / "claude-bot.env"
        token.write_text("DISCORD_BOT_TOKEN=test-only\n", "utf-8")
        (self.room / "config.json").write_text(json.dumps(
            {"machine": "TEST", "sides": {"claude": {"token_file": str(token)}}}), "utf-8")
        env = dict(self.env, APPDATA=str(self.tmp / "appdata"), USERPROFILE=str(self.tmp / "home"))
        startup = self.tmp / "appdata" / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
        startup.mkdir(parents=True)
        our_link(startup, self.room, "claude", "AI Room Claude (plugin).lnk")
        (startup / "someone else's.lnk").write_bytes(b"")
        self.claude_app(installed=False)
        self.cleaner_claim("claude")
        r = subprocess.run([PY, "-I", "-B", str(self.room / "plugin_life.py"), "cleanup", "--side", "claude"],
                           capture_output=True, text=True, encoding="utf-8", env=env, timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertFalse(token.exists())
        bins = list((self.room / "trash").iterdir())
        self.assertEqual(len(bins), 1)
        self.assertEqual((bins[0] / "claude-claude-bot.env").read_text("utf-8"), "DISCORD_BOT_TOKEN=test-only\n")
        report = json.loads(next(bins[0].glob("removed-claude-*.json")).read_text("utf-8"))
        self.assertTrue(report["core_removed"], report)
        self.assertFalse((startup / "AI Room Claude (plugin).lnk").exists())
        self.assertTrue((startup / "someone else's.lnk").exists())
        self.assertFalse((self.room / "plugins.json").exists() and "claude" in self.rec()["sides"])

    def test_always_on_loop_ends_when_the_plugin_is_turned_off(self):
        codex = self.plugin("a", "codex")
        self.setup_room(codex, "codex")
        self.codex_app_version("2.0.0")
        (self.tmp / "codex-home" / "config.toml").write_text(
            '[plugins."discord-ai-room@ai-room"]\nenabled = false\n', "utf-8")
        code = "import sys; sys.path.insert(0, sys.argv[1]); import ai_room as a; a.serve('codex'); print('returned')"
        t0 = time.monotonic()
        r = subprocess.run([PY, "-I", "-B", "-c", code, str(self.room)], capture_output=True, text=True,
                           encoding="utf-8", env=self.env, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("returned", r.stdout, "the whole program ends, not just the loop")
        self.assertLess(time.monotonic() - t0, 20)
        self.assertTrue((self.room / "ai_room_codex.py").exists(), "turned off: nothing removed")

    def test_always_on_program_starts_the_cleaner_and_it_waits(self):
        codex = self.plugin("a", "codex")
        self.setup_room(codex, "codex")
        (self.room / "state" / "plugin-presence-codex.json").write_text(json.dumps(
            {"seen_installed": True, "gone_since": 1.0}), "utf-8")
        self.codex_app_version(None)
        env = dict(self.env, USERPROFILE=str(self.tmp / "home"), APPDATA=str(self.tmp / "appdata"))
        code = "import sys; sys.path.insert(0, sys.argv[1]); import ai_room as a; print(a.plugin_check('codex'))"
        r = subprocess.run([PY, "-I", "-B", "-c", code, str(self.room)], capture_output=True, text=True,
                           encoding="utf-8", env=env, timeout=60)
        self.assertEqual(r.stdout.strip(), "removed", r.stderr)
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline and (self.room / "ai_room_codex.py").exists():
            time.sleep(0.5)
        self.assertFalse((self.room / "ai_room_codex.py").exists(), "the cleaner took the side away")
        r = subprocess.run([PY, "-I", "-B", "-c", code, str(self.room)], capture_output=True, text=True,
                           encoding="utf-8", env=env, timeout=60)
        self.assertNotEqual(r.stdout.strip(), "removed", "once removed, nothing is judged again")

    # -------------------------------------------------------------- what the programs made on Discord

    def uninstall_with_fake_discord(self, root, side, fail=(), error="Discord 403: Missing Permissions",
                                    token=True, listing=None):
        """Remove a side with Discord answered by a stand-in: returns (report, calls), each call
        [side, token, method, path, body]. Paths containing anything in `fail` raise `error`; without
        `token` the side's token cannot be read; a GET answers `listing`."""
        code = "\n".join([
            "import sys, json; sys.path.insert(0, sys.argv[1]); import plugin_life as p",
            "calls = []; fail, error, token, listing = json.loads(sys.argv[3])",
            "def call(side, token, method, path, body=None):",
            "    calls.append([side, token, method, path, body])",
            "    if any(f in path for f in fail): raise RuntimeError(error)",
            "    if method == 'GET' and '/messages/' in path:  # the roster note, as this side's Bot posted it",
            "        return {'id': path.rsplit('/', 1)[1], 'channel_id': path.split('/')[2],",
            "                'author': {'id': p.side_bot(side)}, 'content': p.roster_note_head(side) + '[JJ]：…'}",
            "    return listing if method == 'GET' else None",
            "known = p.side_bot  # the Codex Bot's id: by its connector, here by this stand-in",
            "p.side_bot = lambda side: known(side) or ('400000000000000002' if side == 'codex' else '')",
            "p.discord_call = call; p.side_token = lambda side: ('token-' + side) if token else None",
            "print(json.dumps({'report': p.uninstall(sys.argv[2]), 'calls': calls}, ensure_ascii=False))"])
        r = subprocess.run([PY, "-I", "-B", "-c", code, str(root / "lib"), side,
                            json.dumps([list(fail), error, token, listing])],
                           capture_output=True, text=True, encoding="utf-8", env=self.env, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        return out["report"], out["calls"]

    def discord_room(self):
        cfg = {"machine": "TEST", "guild": "100000000000000001", "main": "200000000000000001",
               "roster_thread": "200000000000000002", "manage_roles": "claude",
               "sides": {"claude": {"bot_id": "400000000000000001"}}}
        (self.room / "config.json").write_text(json.dumps(cfg), "utf-8")
        state = self.room / "state"
        (state / "roster-msg-claude.json").write_text(json.dumps({"id": "500000000000000001"}), "utf-8")
        (state / "roster-msg-codex.json").write_text(json.dumps({"id": "500000000000000002"}), "utf-8")
        (state / "roles-sync.json").write_text(json.dumps(
            {"made": {"600000000000000001": "Claude-甲", "600000000000000002": "Codex-乙"}}), "utf-8")
        return cfg

    def test_removing_one_side_takes_its_roster_message_and_keeps_the_roles(self):
        claude, codex = self.plugin("a", "claude"), self.plugin("a", "codex")
        self.setup_room(claude, "claude", "--with-manager")
        self.life(codex, "ensure", "--side", "codex", "--create")
        self.discord_room()
        commands = "/applications/400000000000000001/guilds/100000000000000001/commands"
        (self.room / "state" / "commands-claude.json").write_text(json.dumps(
            {"app": "400000000000000001", "guild": "100000000000000001",
             "ids": {"名冊": "700000000000000001", "叫": "700000000000000002"}}), "utf-8")
        rep, calls = self.uninstall_with_fake_discord(claude, "claude")
        self.assertEqual(sorted((m, p) for _, _, m, p, _ in calls), sorted([
            ("GET", "/channels/200000000000000002/messages/500000000000000001"),  # seen to be its own, first
            ("DELETE", "/channels/200000000000000002/messages/500000000000000001"),
            ("DELETE", f"{commands}/700000000000000001"), ("DELETE", f"{commands}/700000000000000002")]),
            "only the commands it wrote down, one by one: never the Bot's whole list")
        self.assertTrue(all(s == "claude" and token == "token-claude" for s, token, *_ in calls))
        self.assertEqual(rep["discord"]["failed"], [])
        self.assertFalse((self.room / "state" / "roster-msg-claude.json").exists())
        self.assertTrue((self.room / "state" / "roster-msg-codex.json").exists())
        made = json.loads((self.room / "state" / "roles-sync.json").read_text("utf-8"))["made"]
        self.assertEqual(len(made), 2, "rule 6: codex may still be called by them")
        self.assertEqual(len(rep["discord"]["kept"]), 1, rep["discord"])
        rep, calls = self.uninstall_with_fake_discord(codex, "codex")
        self.assertEqual([c[:4] for c in calls],
                         [["codex", "token-codex", "GET", "/channels/200000000000000002/messages/500000000000000002"],
                          ["codex", "token-codex", "DELETE", "/channels/200000000000000002/messages/500000000000000002"]],
                         "the Codex Bot, through the Codex program's limits, only the room's messages")
        self.assertEqual(len(rep["discord"]["kept"]), 2, rep["discord"])
        self.assertTrue(all("手動" in x for x in rep["discord"]["kept"]))

    def test_commands_not_written_down_are_found_by_the_managers_own_names(self):
        claude = self.plugin("a", "claude")
        self.setup_room(claude, "claude", "--with-manager")
        self.discord_room()
        commands = "/applications/400000000000000001/guilds/100000000000000001/commands"
        import ast
        tree = ast.parse((REPO / "manager" / "ai_room_manager.py").read_text("utf-8"))
        defined = next(ast.literal_eval(n.value) for n in tree.body if isinstance(n, ast.Assign)
                       and any(getattr(t, "id", None) == "COMMANDS" for t in n.targets))
        about = {c["name"]: c["description"] for c in defined}
        call = next(c for c in defined if c["name"] == "叫")
        listing = [{"id": "700000000000000001", "name": "名冊", "type": 1, "description": about["名冊"]},
                   {"id": "700000000000000009", "name": "別的程式的", "type": 1, "description": "x"},
                   {"id": "700000000000000008", "name": "名冊", "type": 2, "description": ""},  # a user-menu one
                   {"id": "700000000000000007", "name": "停", "type": 1, "description": "another program's /停"},
                   {"id": "700000000000000006", "name": "叫", "type": 1, "description": about["叫"],
                    "options": call["options"][:1]},  # the same words, other options: another's
                   {"id": "700000000000000005", "name": "說明", "type": 1, "description": about["說明"],
                    "options": [{"type": 3, "name": "主題", "description": "x", "required": True}]},
                   {"id": "700000000000000004", "name": "叫", "type": 1, "description": about["叫"],
                    "options": call["options"], "default_member_permissions": None},
                   {"id": "700000000000000003", "name": "繼續", "description": about["繼續"]}]  # type left out: 1
        rep, calls = self.uninstall_with_fake_discord(claude, "claude", listing=listing)
        asked = [(m, p) for _, _, m, p, _ in calls if "/commands" in p]
        self.assertEqual(asked, [("GET", commands + "?with_localizations=true"), ("DELETE", f"{commands}/700000000000000001"),
                                 ("DELETE", f"{commands}/700000000000000004"),
                                 ("DELETE", f"{commands}/700000000000000003")])
        self.assertIn("斜線指令 /名冊", rep["discord"]["done"])
        self.assertEqual(len([k for k in rep["discord"]["kept"] if "同名的指令" in k]), 4, rep["discord"]["kept"])

    def test_a_same_named_command_is_judged_by_its_whole_definition(self):
        claude = self.plugin("a", "claude")
        self.setup_room(claude, "claude", "--with-manager")
        self.discord_room()
        commands = "/applications/400000000000000001/guilds/100000000000000001/commands"
        import ast
        tree = ast.parse((REPO / "manager" / "ai_room_manager.py").read_text("utf-8"))
        defined = {c["name"]: c for c in next(ast.literal_eval(n.value) for n in tree.body if isinstance(n, ast.Assign)
                                              and any(getattr(t, "id", None) == "COMMANDS" for t in n.targets))}

        def as_discord(c, id, **extra):  # as Discord lists it with localizations: assigned and filled-in fields too
            options = [dict(o, name_localizations=None, description_localizations=None) for o in c.get("options", [])]
            return {"id": id, "application_id": "400000000000000001", "guild_id": "100000000000000001",
                    "version": "1500000000000000001", "type": 1, "default_permission": True, "nsfw": False,
                    "contexts": None, "integration_types": [0], "default_member_permissions": None,
                    "name_localizations": None, "description_localizations": None,
                    **c, **({"options": options} if options else {}), **extra}
        call = as_discord(defined["叫"], "700000000000000002")
        call["options"][1]["max_length"] = 120  # one limit more on one option: another's
        listing = [as_discord(defined["名冊"], "700000000000000001"), call,
                   as_discord(defined["停"], "700000000000000003", description_localizations={"en-US": "pause"})]
        rep, calls = self.uninstall_with_fake_discord(claude, "claude", listing=listing)
        asked = [(m, p) for _, _, m, p, _ in calls if "/commands" in p]
        self.assertEqual(asked, [("GET", commands + "?with_localizations=true"),
                                 ("DELETE", f"{commands}/700000000000000001")], rep["discord"])
        kept = [k for k in rep["discord"]["kept"] if "同名的指令" in k]
        self.assertEqual(sorted(k.split()[1][:1] for k in kept), ["停", "叫"], kept)

    def test_an_empty_record_of_commands_means_none_to_take(self):
        claude = self.plugin("a", "claude")
        self.setup_room(claude, "claude", "--with-manager")
        self.discord_room()
        (self.room / "state" / "commands-claude.json").write_text(json.dumps(
            {"app": "400000000000000001", "guild": "100000000000000001", "ids": {}}), "utf-8")
        listing = [{"id": "700000000000000001", "name": "名冊", "type": 1, "description": "x"}]
        rep, calls = self.uninstall_with_fake_discord(claude, "claude", listing=listing)
        self.assertEqual([c for c in calls if "/commands" in c[3]], [], "the manager made none: none to look for")

    def test_the_manager_and_the_removal_judge_a_command_alike(self):
        code = "\n".join([
            "import sys, json; sys.path[:0] = sys.argv[1:4]",
            "import ai_room_manager as m, plugin_life as p",
            "samples = [dict(type=1, **c) for c in m.COMMANDS] + [",
            "    {'type': 1, 'name': '停', 'description': m.COMMANDS[6]['description'], 'options': [{'type': 3, 'name': 'x', 'description': 'y'}]},",
            "    {'type': 2, 'name': '名冊'}, {'name': '叫', 'description': 'z', 'options': [], 'default_member_permissions': '8'},",
            "    {'type': 1, 'name': '說明', 'description': m.COMMANDS[4]['description'], 'options': None, 'nsfw': True},",
            "    dict(m.COMMANDS[5], type=1, options=[m.COMMANDS[5]['options'][0], dict(m.COMMANDS[5]['options'][1], max_length=120)]),",
            "    dict(m.COMMANDS[5], type=1, options=[m.COMMANDS[5]['options'][0], dict(m.COMMANDS[5]['options'][1], min_length=1)]),",
            "    dict(m.COMMANDS[6], type=1, description_localizations={'en-US': 'pause'}),",
            "    dict(m.COMMANDS[6], type=1, name_localizations={'en-US': 'stop'}),",
            "    dict(m.COMMANDS[0], type=1, options=[{'type': 4, 'name': 'n', 'description': 'd', 'min_value': 1}]),",
            "    dict(m.COMMANDS[0], type=1, options=[{'type': 4, 'name': 'n', 'description': 'd', 'min_value': 2}])]",
            "same = [(dict(m.COMMANDS[0], type=1), dict(m.COMMANDS[0], id='9', application_id='1', guild_id='2', version='3',",
            "         default_permission=True, nsfw=False, contexts=None, integration_types=[0], default_member_permissions=None,",
            "         name_localizations=None, description_localizations=None, dm_permission=True)),",
            "        (dict(m.COMMANDS[5], type=1, contexts=[0]), dict(m.COMMANDS[5], id='9', version='3', type=1, contexts=None,",
            "         options=[dict(o, name_localizations=None, description_localizations=None, choices=[])",
            "                  for o in m.COMMANDS[5]['options']]))]  # unset fields inside the options too",
            "print(all(m.command_shape(a) == p.command_shape(a) for a in samples),",
            "      len({p.command_shape(a) for a in samples}) == len(samples),",
            "      all(m.command_shape(a) == m.command_shape(b) == p.command_shape(b) for a, b in same))"])
        r = subprocess.run([PY, "-I", "-B", "-c", code, str(REPO / "core"), str(REPO / "manager"), str(REPO / "plugin")],
                           capture_output=True, text=True, encoding="utf-8", env=self.env, timeout=60)
        self.assertEqual(r.stdout.strip(), "True True True", r.stderr)

    def test_without_a_token_nothing_is_called_and_all_is_listed_for_the_owner(self):
        claude = self.plugin("a", "claude")
        self.setup_room(claude, "claude")
        self.discord_room()
        rep, calls = self.uninstall_with_fake_discord(claude, "claude", token=False)
        self.assertEqual(calls, [])
        self.assertEqual(len(rep["discord"]["failed"]), 3, rep["discord"])
        self.assertTrue(all("金鑰" in x for x in rep["discord"]["failed"]))
        made = json.loads((self.room / "state" / "roles-sync.json").read_text("utf-8"))["made"]
        self.assertEqual(len(made), 2, "still on record, to be removed by hand")

    def test_already_gone_on_discord_counts_as_cleared(self):
        claude = self.plugin("a", "claude")
        self.setup_room(claude, "claude")
        self.discord_room()
        rep, _ = self.uninstall_with_fake_discord(claude, "claude", fail=["/"], error="Discord 404: Unknown Message")
        self.assertEqual(rep["discord"]["failed"], [])
        self.assertEqual(len(rep["discord"]["done"]), 3, rep["discord"])
        # No role of this computer's left on record: THE LAST TIDY takes the record (REMOVAL 14).
        self.assertFalse((self.room / "state" / "roles-sync.json").exists())
        self.assertIn(str(self.room / "state" / "roles-sync.json"), rep["cleared"])

    def test_last_side_takes_the_roles_this_computer_made(self):
        claude = self.plugin("a", "claude")
        self.setup_room(claude, "claude")
        self.discord_room()
        rep, calls = self.uninstall_with_fake_discord(claude, "claude", fail=["600000000000000002"])
        paths = sorted(p for _, _, _, p, _ in calls)
        self.assertIn("/guilds/100000000000000001/roles/600000000000000001", paths)
        self.assertIn("/guilds/100000000000000001/roles/600000000000000002", paths)
        self.assertEqual(len(rep["discord"]["failed"]), 1, rep["discord"])
        self.assertIn("Codex-乙", rep["discord"]["failed"][0])
        made = json.loads((self.room / "state" / "roles-sync.json").read_text("utf-8"))["made"]
        self.assertEqual(list(made), ["600000000000000002"], "the one that failed is still on record")

    def test_dry_run_lists_discord_and_calls_nothing(self):
        claude = self.plugin("a", "claude")
        self.setup_room(claude, "claude")
        self.discord_room()
        rep = json.loads(self.life(claude, "uninstall", "--side", "claude", "--dry-run", "--json")[1])
        self.assertEqual(len(rep["discord"]["planned"]), 3, rep["discord"])
        self.assertTrue((self.room / "state" / "roster-msg-claude.json").exists())

    # -------------------------------------------------------------- both sides, the plugins in the apps

    FAKE_APP = "\n".join([
        "import json, os, shutil, sys",
        "from pathlib import Path",
        "app, args = sys.argv[1], sys.argv[2:]",
        "home = os.environ.get('CLAUDE_CONFIG_DIR' if app == 'claude' else 'CODEX_HOME')",
        "with open(os.environ['FAKE_APP_LOG'], 'a', encoding='utf-8') as f:",
        "    f.write(json.dumps([app, *args, home]) + '\\n')",
        "if args == ['plugin', '--help']:",
        "    sys.exit(0)",
        "if os.environ.get('FAKE_APP_REFUSES'):",
        "    sys.exit(1)",
        "if app == 'codex' and args[:2] == ['plugin', 'remove']:",
        "    name, market = args[2].split('@')",
        "    shutil.rmtree(Path(home) / 'plugins' / 'cache' / market / name)",
        "    sys.exit(0)",
        "if app == 'claude' and args[:2] == ['plugin', 'uninstall']:",
        "    p = Path(home) / 'plugins' / 'installed_plugins.json'",
        "    data = json.loads(p.read_text('utf-8')); data['plugins'].pop(args[2]); p.write_text(json.dumps(data), 'utf-8')",
        "    sys.exit(0)",
        "sys.exit(3)"])

    def apps_with_the_plugin(self, clis=("claude", "codex")):
        """Both apps list this plugin; `clis` have a stand-in command line (the only ones on PATH,
        with the system folder for cmd). Returns (env, log of what the command lines were asked)."""
        claude_home, codex_home = self.tmp / "claude-home", self.tmp / "codex-home"
        (claude_home / "plugins").mkdir(parents=True, exist_ok=True)
        (claude_home / "plugins" / "installed_plugins.json").write_text(json.dumps(
            {"version": 2, "plugins": {"discord-ai-room@ai-room": [{"scope": "user"}]}}), "utf-8")
        manifest = codex_home / "plugins" / "cache" / "ai-room" / "discord-ai-room" / "2.0.0" / ".codex-plugin"
        manifest.mkdir(parents=True, exist_ok=True)
        (manifest / "plugin.json").write_text("{}", "utf-8")
        bin_ = self.tmp / "fakebin"
        bin_.mkdir(exist_ok=True)
        (bin_ / "fake_app.py").write_text(self.FAKE_APP, "utf-8")
        for app in clis:
            (bin_ / f"{app}.cmd").write_bytes(f'@"{PY}" "%~dp0fake_app.py" {app} %*\r\n'.encode())
        system = os.environ.get("SystemRoot", r"C:\Windows")
        log = self.tmp / "apps.log"
        env = dict(self.env, PATH=os.pathsep.join([str(bin_), str(Path(system) / "System32"), system]),
                   FAKE_APP_LOG=str(log))
        return env, log

    def asked(self, log):
        return [line[:-1] for line in map(json.loads, log.read_text("utf-8").splitlines())] if log.exists() else []

    def life_in(self, env, root, *args):
        r = subprocess.run([PY, "-I", "-B", str(root / "lib" / "plugin_life.py"), *args],
                           capture_output=True, text=True, encoding="utf-8", env=env, timeout=120)
        return r.returncode, r.stdout + r.stderr

    def both_set_up(self):
        claude, codex = self.plugin("a", "claude"), self.plugin("a", "codex")
        self.setup_room(claude, "claude")
        self.assertEqual(self.life(codex, "ensure", "--side", "codex", "--create")[0], 0)
        return claude, codex

    def test_both_removes_the_other_side_first_then_this_one_and_takes_both_plugins_out(self):
        claude, codex = self.both_set_up()
        env, log = self.apps_with_the_plugin()
        rc, out = self.life_in(env, claude, "uninstall", "--side", "claude", "--both", "--remove-plugin", "--json")
        self.assertEqual(rc, 0, out)
        rep = json.loads(out)
        self.assertEqual(rep["both"]["how"], str(codex / "lib" / "plugin_life.py"), "codex's own removal step")
        self.assertIn(str(self.room / "ai_room_codex.py"), rep["both"]["report"]["removed"])
        self.assertTrue(rep["core_removed"], "claude went last: the core goes with it")
        self.assertEqual([a[:3] for a in self.asked(log)], [
            ["codex", "plugin", "--help"], ["codex", "plugin", "remove"],
            ["claude", "plugin", "--help"], ["claude", "plugin", "uninstall"]])
        self.assertEqual(self.asked(log)[1][3], "discord-ai-room@ai-room")
        self.assertFalse((self.tmp / "codex-home" / "plugins" / "cache" / "ai-room" / "discord-ai-room").exists())
        plugins = json.loads((self.tmp / "claude-home" / "plugins" / "installed_plugins.json").read_text("utf-8"))
        self.assertEqual(plugins["plugins"], {})
        self.assertFalse((self.room / "plugins.json").exists())
        # This side's plugin out of its App was the last wait: the removal notes went then, and the rest.
        for side in ("claude", "codex"):
            self.assertIn(str(self.room / "state" / f"removed-{side}.json"), rep["cleared"], side)
        self.assertFalse((self.room / "state").exists(), rep["cleared"])
        self.assertEqual(sorted(p.name for p in self.room.iterdir()), ["config.json"])

    def test_both_without_the_other_apps_command_line_leaves_its_plugin_to_the_owner(self):
        claude, _ = self.both_set_up()
        env, log = self.apps_with_the_plugin(clis=("claude",))
        rc, out = self.life_in(env, claude, "uninstall", "--side", "claude", "--both")
        self.assertEqual(rc, 1, out)
        self.assertIn("要你到 Codex App 的外掛清單手動移除 discord-ai-room@ai-room", out)
        self.assertIn("停：Codex 的外掛沒從 App 拿掉，Claude（這一邊）還沒動。", out)
        self.assertEqual(set(self.rec()["sides"]), {"claude"}, "this side stays until the other app's plugin is out")
        self.assertTrue((self.room / "ai_room.py").is_file())
        self.assertIn("找不到 codex 的命令列", out)
        self.assertFalse((self.room / "ai_room_codex.py").exists(), "the other side's files are cleared anyway")
        self.assertTrue((self.tmp / "codex-home" / "plugins" / "cache" / "ai-room").is_dir(), "the app's files untouched")
        self.assertEqual(self.asked(log), [], "without --remove-plugin this side's plugin stays in its app")

    def test_a_command_line_that_does_not_take_is_left_to_the_owner(self):
        claude, _ = self.both_set_up()
        env, log = self.apps_with_the_plugin()
        rc, out = self.life_in(dict(env, FAKE_APP_REFUSES="1"), claude,
                               "uninstall", "--side", "claude", "--both", "--json")
        self.assertEqual(rc, 1, out)
        self.assertTrue(json.loads(out)["pending"])
        self.assertEqual(set(self.rec()["sides"]), {"claude"})
        app = json.loads(out)["both"]["app"]
        self.assertTrue(app["manual"], app)
        self.assertEqual(app["removed"], [])

    def test_both_stops_when_the_other_sides_removal_does_not_finish(self):
        claude, codex = self.both_set_up()
        (codex / "lib" / "plugin_life.py").write_text("REMOVAL = 99\nimport sys\nprint('broken')\nsys.exit(1)\n", "utf-8")
        env, log = self.apps_with_the_plugin()
        rc, out = self.life_in(env, claude, "uninstall", "--side", "claude", "--both", "--remove-plugin")
        self.assertEqual(rc, 1, out)
        self.assertIn("後面都沒動", out)
        self.assertEqual(self.asked(log), [], "no plugin taken out of any app")
        self.assertEqual(set(self.rec()["sides"]), {"claude", "codex"})
        self.assertTrue((self.room / "ai_room.py").is_file())

    def test_both_dry_run_lists_and_changes_nothing(self):
        claude, _ = self.both_set_up()
        env, log = self.apps_with_the_plugin()
        before = tree_hash(self.room)
        rc, out = self.life_in(env, claude, "uninstall", "--side", "claude", "--both", "--remove-plugin", "--dry-run")
        self.assertEqual(rc, 0, out)
        self.assertIn("會用 Codex 的命令列拿掉 discord-ai-room@ai-room", out)
        self.assertIn("會用 Claude 的命令列拿掉 discord-ai-room@ai-room", out)
        self.assertEqual([a[1:3] for a in self.asked(log)], [["plugin", "--help"]] * 2, "only asked whether they work")
        self.assertEqual(tree_hash(self.room), before)

    def test_both_with_an_older_other_side_still_does_the_whole_removal(self):
        claude, codex = self.both_set_up()
        startup = self.tmp / "appdata" / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
        startup.mkdir(parents=True)
        our_link(startup, self.room, "codex", "AI Room Codex (plugin).lnk")
        env, log = self.apps_with_the_plugin()

        def older(path):  # as the first build was: no REMOVAL, and no shortcut, note or Discord step
            text = path.read_text("utf-8")
            path.write_text(re.sub(r"^REMOVAL = \d+", "", text, flags=re.M), "utf-8")
        older(codex / "lib" / "plugin_life.py")
        rc, out = self.life_in(env, claude, "uninstall", "--side", "claude", "--both", "--json", "--dry-run")
        self.assertEqual(json.loads(out)["both"]["how"], str(self.room / "plugin_life.py"), "the shared copy does it all")
        older(self.room / "plugin_life.py")
        rc, out = self.life_in(env, claude, "uninstall", "--side", "claude", "--both", "--json")
        self.assertEqual(rc, 0, out)
        rep = json.loads(out)
        self.assertIn("這一支", rep["both"]["how"], "neither does: this program's own removal, for codex")
        self.assertFalse((startup / "AI Room Codex (plugin).lnk").exists())
        self.assertIn(str(self.room / "state" / "removed-codex.json"), rep["cleared"],
                      "its note written, then taken with the last leftovers")
        self.assertFalse((self.room / "ai_room_codex.py").exists())

    def test_plugins_are_not_taken_out_from_a_hook(self):
        claude, _ = self.both_set_up()
        env, log = self.apps_with_the_plugin()
        for extra in (["--both"], ["--remove-plugin"]):
            rc, out = self.life_in(dict(env, AI_ROOM_HOOK="1"), claude, "uninstall", "--side", "claude", *extra)
            self.assertEqual(rc, 1, out)
            self.assertIn("不在掛勾裡做", out)
        self.assertEqual(self.asked(log), [])
        self.assertEqual(set(self.rec()["sides"]), {"claude", "codex"})
        self.assertIn('set "AI_ROOM_HOOK=1"', (claude / "lib" / "hook.cmd").read_text("ascii"))

    def test_an_always_on_program_ends_when_its_side_is_removed(self):
        claude, codex = self.both_set_up()
        startup = self.tmp / "appdata" / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
        startup.mkdir(parents=True)
        our_link(startup, self.room, "codex", "AI Room Codex (plugin).lnk")
        our_link(startup, self.room, "claude", "AI Room Claude (plugin).lnk")
        go = self.tmp / "go"
        code = "\n".join([  # the round the core's always-on loop starts with, looked at only after `go`
            "import sys, time; from pathlib import Path; sys.path.insert(0, sys.argv[1]); import ai_room as room",
            "print('started', flush=True)",
            "while not Path(sys.argv[2]).exists(): time.sleep(0.05)",
            "while not room.side_removed('codex'): time.sleep(0.1)",
            "print('ended', flush=True)"])
        p = subprocess.Popen([PY, "-I", "-B", "-c", code, str(self.room), str(go)], stdout=subprocess.PIPE,
                             text=True, env=self.env)
        try:
            self.assertEqual(p.stdout.readline().strip(), "started")
            self.assertEqual(self.life(codex, "uninstall", "--side", "codex")[0], 0)
            # set up again at once, before the old program has looked: it must still end
            self.assertEqual(self.life(codex, "ensure", "--side", "codex", "--create")[0], 0)
            go.write_text("", "utf-8")
            self.assertEqual(p.wait(timeout=10), 0)
            self.assertEqual(p.stdout.readline().strip(), "ended")
        finally:
            p.kill()
            p.stdout.close()
        self.assertFalse((startup / "AI Room Codex (plugin).lnk").exists())
        self.assertTrue((startup / "AI Room Claude (plugin).lnk").exists())
        later = subprocess.run([PY, "-I", "-B", "-c", "import sys; sys.path.insert(0, sys.argv[1]); import ai_room as r; "
                                "print(r.side_removed('codex'))", str(self.room)],
                               capture_output=True, text=True, env=self.env)
        self.assertEqual(later.stdout.strip(), "False", "one started after the removal is not ended by it")

    # -------------------------------------------------------------- the old way, handed over (rule 8)

    def old_way(self, side):
        """What the 1.9.x installer and its guide left for a side, the hooks from that version's own
        templates; next to them a hook and settings of the owner's that must stay."""
        room = self.room.as_posix()
        if side == "claude":
            home = self.tmp / "claude-home"
            text = (REPO / "claude" / "settings-hook.json").read_text("utf-8")
            data = json.loads(text.replace("__AI_ROOM_DIR__", room).replace("__PYTHON_EXE__", Path(PY).as_posix()))
            data["hooks"]["Stop"][0]["hooks"].append({"type": "command", "command": "echo mine"})
            data["hooks"]["Notification"] = [{"hooks": [{"type": "command", "command": "echo also mine"}]}]
            data.update(model="opus", enabledPlugins={"other@somewhere": True})
            settings = home / "settings.json"
        else:
            home = self.tmp / "codex-home"
            text = (REPO / "codex" / "hooks.template.json").read_text("utf-8")
            data = json.loads(text.replace("__CMD_EXE__", "C:/Windows/System32/cmd.exe")
                              .replace("__AI_ROOM_DIR__", room).replace("__PYTHON_EXE__", Path(PY).as_posix()))
            settings = home / "hooks.json"
            self.room.mkdir(parents=True, exist_ok=True)
            (self.room / "codex_hook.cmd").write_text("@echo off\r\n", "ascii")
            connector = self.tmp / "home" / ".codex" / "mcp" / "discord"
            connector.mkdir(parents=True, exist_ok=True)
            (connector / "channel.json").write_text("{}", "utf-8")
        settings.parent.mkdir(parents=True, exist_ok=True)
        settings.write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf-8")
        (home / "skills" / "discord-ai-room").mkdir(parents=True, exist_ok=True)
        (home / "skills" / "discord-ai-room" / "SKILL.md").write_text("old", "utf-8")
        startup = self.tmp / "appdata" / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
        name = "Claude" if side == "claude" else "Codex"
        args = f'-B "{room}/ai_room.py" serve --side claude' if side == "claude" else f'-B "{room}/ai_room_codex.py" serve'
        make_links(startup, {f"AI Room {name} Collector.lnk": (PYW, args)})  # as the 1.9.x guide said
        self.room.mkdir(parents=True, exist_ok=True)
        (self.room / "installed.json").write_text(json.dumps(
            {"sides": {"claude": {"version": "1.9.10"}, "codex": {"version": "1.9.10"}}}), "utf-8")
        return settings, startup

    def legacy_json(self, root, side, *args):
        rc, out = self.life(root, "legacy", "--side", side, "--json", *args)
        return rc, (json.loads(out) if out.lstrip().startswith("{") else out)

    def test_the_old_claude_way_is_listed_then_taken_away_only_after_setup(self):
        root = self.plugin("a", "claude")
        settings, startup = self.old_way("claude")
        before = settings.read_text("utf-8")
        rc, rep = self.legacy_json(root, "claude")
        self.assertEqual([i["id"] for i in rep["items"]], ["hooks", "skill", "shortcut", "record"], rep)
        self.assertIn("3 個", rep["items"][0]["what"])
        rc, out = self.life(root, "legacy", "--side", "claude", "--remove", "all")
        self.assertEqual(rc, 1, out)
        self.assertIn("還沒用外掛設定好", out)
        self.assertEqual(settings.read_text("utf-8"), before, "a side that works the old way keeps it")
        self.setup_room(root, "claude")
        rc, out = self.life(root, "legacy", "--side", "claude", "--remove", "all")
        self.assertEqual(rc, 1, out)
        self.assertIn("看不出 Claude", out)  # the app's record is not there: cannot tell, the old way stays
        self.in_the_app("claude")
        rc, rep = self.legacy_json(root, "claude", "--remove", "all")
        self.assertEqual(rc, 0, rep)
        self.assertEqual(rep["items"], [])
        after = json.loads(settings.read_text("utf-8"))
        self.assertNotIn("ai_room", json.dumps(after))
        self.assertEqual(after["hooks"]["Stop"], [{"hooks": [{"type": "command", "command": "echo mine"}]}])
        self.assertEqual(set(after["hooks"]), {"Stop", "Notification"}, "events left with nothing go")
        self.assertEqual((after["model"], after["enabledPlugins"]), ("opus", {"other@somewhere": True}))
        backup = Path(rep["backup"])
        self.assertEqual((backup / "settings.json").read_text("utf-8"), before, "the settings as they were")
        self.assertEqual((backup / "skill-discord-ai-room" / "SKILL.md").read_text("utf-8"), "old")
        self.assertTrue((backup / "AI Room Claude Collector.lnk").exists())
        self.assertFalse((startup / "AI Room Claude Collector.lnk").exists())
        self.assertEqual(list(json.loads((self.room / "installed.json").read_text("utf-8"))["sides"]), ["codex"])
        self.assertEqual(self.legacy_json(root, "claude")[1]["items"], [])

    def in_the_app(self, side):
        """The plugin as its app lists it once installed (the settings folder this process uses)."""
        if side == "claude":
            self.claude_app(installed=True)
            return
        manifest = self.tmp / "codex-home" / "plugins" / "cache" / "ai-room" / "discord-ai-room" / "2.0.0" / ".codex-plugin"
        manifest.mkdir(parents=True, exist_ok=True)
        (manifest / "plugin.json").write_text("{}", "utf-8")

    def test_the_old_codex_hook_script_goes_only_with_its_hooks(self):
        root = self.plugin("a", "codex")
        settings, _ = self.old_way("codex")
        self.assertEqual(self.life(root, "ensure", "--side", "codex", "--create")[0], 0)
        self.in_the_app("codex")
        rc, out = self.life(root, "legacy", "--side", "codex", "--remove", "hook_script")
        self.assertEqual(rc, 1, out)
        self.assertIn("舊掛勾還在", out)
        self.assertTrue((self.room / "codex_hook.cmd").exists())
        rc, rep = self.legacy_json(root, "codex", "--remove", "hooks", "hook_script", "--dry-run")
        self.assertEqual(len(rep["removed"]), 2, rep)
        self.assertTrue((self.room / "codex_hook.cmd").exists(), "a dry run takes nothing")
        rc, rep = self.legacy_json(root, "codex", "--remove", "hooks", "hook_script")
        self.assertEqual(rc, 0, rep)
        self.assertEqual(json.loads(settings.read_text("utf-8"))["hooks"], {})
        self.assertFalse((self.room / "codex_hook.cmd").exists())
        self.assertTrue((Path(rep["backup"]) / "codex_hook.cmd").exists())
        self.assertEqual([i["id"] for i in rep["items"]], ["skill", "shortcut", "record"])
        self.assertTrue(any("連線設定和金鑰" in k for k in rep["kept"]), "the connection is the plugin's too")

    def test_old_shortcuts_are_found_by_what_they_really_start(self):
        root = self.plugin("a", "claude")
        startup = self.tmp / "appdata" / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
        room = self.room.as_posix()
        make_links(startup, {
            "My room helper.lnk": (PYW, f'-B "{room}/ai_room_manager.py"'),
            "AI Room Claude (plugin).lnk": (PYW, f'-B "{room}/ai_room_manager.py"'),  # the plugin's own
            "Codex mail.lnk": (PY, f'-B "{room}/ai_room_codex.py" serve'),
            "Something else.lnk": (PY, f'-B "{room}/notes.py"'),
            "Read the manager.lnk": (NOTEPAD, f'"{room}/ai_room_manager.py"'),  # opens it, does not run it
            "AI Room Manager.lnk": (NOTEPAD, "readme.txt"),  # the guide's name, starting something else
            "Elsewhere.lnk": (PY, '-B "C:/dev/ai_room_manager.py"'),  # the program, not the shared folder's
        })
        (startup / "Broken.lnk").write_bytes(b"L\x00\x00" + "ai_room_manager.py".encode("utf-16-le"))

        def names(rep, key):
            if key == "unsure":
                return sorted(Path(p).name for p in rep["unsure"] if p.endswith(".lnk"))
            return [Path(p).name for i in rep["items"] if i["id"] == "shortcut" for p in i["paths"]]
        rc, rep = self.legacy_json(root, "claude")
        self.assertEqual(names(rep, "found"), ["My room helper.lnk"])
        self.assertEqual(names(rep, "unsure"), ["AI Room Manager.lnk", "Broken.lnk", "Elsewhere.lnk"])
        rc, rep = self.legacy_json(self.plugin("b", "codex"), "codex")
        self.assertEqual(names(rep, "found"), ["Codex mail.lnk"])
        self.setup_room(root, "claude")
        self.in_the_app("claude")
        rc, rep = self.legacy_json(root, "claude", "--remove", "shortcut")
        self.assertEqual(rc, 0, rep)
        left = sorted(p.name for p in startup.iterdir())
        self.assertNotIn("My room helper.lnk", left)
        for kept in ("Read the manager.lnk", "AI Room Manager.lnk", "Broken.lnk", "Elsewhere.lnk", "Codex mail.lnk"):
            self.assertIn(kept, left)

    def test_only_hooks_that_run_the_shared_programs_are_the_old_way(self):
        root = self.plugin("a", "claude")
        settings, _ = self.old_way("claude")
        data = json.loads(settings.read_text("utf-8"))
        room = self.room.as_posix()
        talks = {"type": "command", "command": "echo done", "statusMessage": "ran ai_room.py"}  # only its message
        elsewhere = {"type": "command", "command": f'"{PY}" C:/dev/ai_room.py wait --side claude'}
        hashes = {"type": "command", "command": f"Get-FileHash -LiteralPath '{room}/ai_room.py'"}  # reads it
        both = {"type": "command", "command": f'mytool.exe sync && "{PY}" {room}/ai_room.py wait --side claude'}
        data["hooks"]["Stop"][0]["hooks"] += [talks, elsewhere, hashes, both]
        settings.write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf-8")
        self.setup_room(root, "claude")
        self.in_the_app("claude")
        rc, rep = self.legacy_json(root, "claude")
        self.assertIn("3 個", rep["items"][0]["what"])
        self.assertEqual(len([u for u in rep["unsure"] if "Stop" in u]), 3, rep["unsure"])
        rc, rep = self.legacy_json(root, "claude", "--remove", "hooks")
        self.assertEqual(rc, 0, rep)
        stop = json.loads(settings.read_text("utf-8"))["hooks"]["Stop"]
        self.assertEqual(stop, [{"hooks": [{"type": "command", "command": "echo mine"}, talks, elsewhere, hashes, both]}])

    def test_a_hook_left_that_names_the_hook_script_keeps_it(self):
        root = self.plugin("a", "codex")
        settings, _ = self.old_way("codex")
        data = json.loads(settings.read_text("utf-8"))
        script = f'"{self.room.as_posix()}/codex_hook.cmd"'
        mixed = {"type": "command", "command": f"C:/Windows/System32/cmd.exe /d /c mytool.exe && call {script} check"}
        data["hooks"]["PostToolUse"][0]["hooks"].append(mixed)
        settings.write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf-8")
        self.assertEqual(self.life(root, "ensure", "--side", "codex", "--create")[0], 0)
        self.in_the_app("codex")
        rc, rep = self.legacy_json(root, "codex", "--remove", "hooks", "hook_script")
        self.assertEqual(rc, 1, rep)
        self.assertEqual(json.loads(settings.read_text("utf-8"))["hooks"]["PostToolUse"], [{"hooks": [mixed]}])
        self.assertTrue((self.room / "codex_hook.cmd").exists(), "a hook left still calls it")
        self.assertTrue(any("還有掛勾" in f for f in rep["failed"]), rep["failed"])

    def test_the_old_way_is_judged_and_changed_in_the_settings_folder_of_setup(self):
        root = self.plugin("a", "codex")
        settings, _ = self.old_way("codex")  # in codex-home, where setup ran
        self.assertEqual(self.life(root, "ensure", "--side", "codex", "--create")[0], 0)
        self.in_the_app("codex")
        other = self.tmp / "other-codex-home"
        other.mkdir()
        (other / "hooks.json").write_bytes(settings.read_bytes())  # the same old hooks in another folder
        env = dict(self.env, CODEX_HOME=str(other))
        r = subprocess.run([PY, "-I", "-B", str(root / "lib" / "plugin_life.py"), "legacy", "--side", "codex",
                            "--remove", "hooks", "--json"], capture_output=True, text=True, encoding="utf-8",
                           env=env, timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(json.loads(settings.read_text("utf-8"))["hooks"], {})
        self.assertIn("codex_hook.cmd", (other / "hooks.json").read_text("utf-8"), "another folder: untouched")

    def test_the_old_way_is_left_when_set_up_again_before_the_lock(self):
        root = self.plugin("a", "codex")
        settings, _ = self.old_way("codex")  # in codex-home (A), where setup ran first
        self.assertEqual(self.life(root, "ensure", "--side", "codex", "--create")[0], 0)
        self.in_the_app("codex")
        other = self.tmp / "other-codex-home"  # B: the plugin there too
        manifest = other / "plugins" / "cache" / "ai-room" / "discord-ai-room" / "2.0.0" / ".codex-plugin"
        manifest.mkdir(parents=True)
        (manifest / "plugin.json").write_text("{}", "utf-8")
        before = settings.read_text("utf-8")
        code = "\n".join([  # set up again from B after the list was made, just before the lock is taken
            "import sys, os, subprocess; sys.path.insert(0, sys.argv[1]); import plugin_life as p",
            "real, done = p.install_lock, []",
            "def lock(*a, **k):",
            "    if not done:",
            "        done.append(1)",
            "        subprocess.run([sys.executable, '-I', '-B', sys.argv[2], 'ensure', '--side', 'codex', '--create'],",
            "                       env=dict(os.environ, CODEX_HOME=sys.argv[3]), check=True, capture_output=True)",
            "    return real(*a, **k)",
            "p.install_lock = lock",
            "try:",
            "    p.legacy('codex', ['hooks']); print('changed')",
            "except RuntimeError as e:",
            "    print('stopped')"])
        r = subprocess.run([PY, "-I", "-B", "-c", code, str(root / "lib"), str(root / "lib" / "plugin_life.py"), str(other)],
                           capture_output=True, text=True, encoding="utf-8", env=self.env, timeout=120)
        self.assertEqual(r.stdout.strip(), "stopped", r.stderr)
        self.assertEqual(self.rec()["sides"]["codex"]["app_home"], str(other))
        self.assertEqual(settings.read_text("utf-8"), before, "listed for A, set up from B meanwhile: nothing changed")

    def test_the_old_way_stays_until_the_plugin_really_runs_the_side(self):
        root = self.plugin("a", "codex")
        settings, _ = self.old_way("codex")
        before = settings.read_text("utf-8")
        self.assertEqual(self.life(root, "ensure", "--side", "codex", "--create")[0], 0)
        self.in_the_app("codex")
        program = self.room / "ai_room_codex.py"
        as_put = program.read_bytes()

        def refused(why):
            rc, out = self.life(root, "legacy", "--side", "codex", "--remove", "all")
            self.assertEqual(rc, 1, out)
            self.assertIn(why, out)
            self.assertEqual(settings.read_text("utf-8"), before, why)

        program.write_bytes(as_put + b"\n# changed by hand\n")
        refused("跟外掛放進去的不一樣")
        program.write_bytes(as_put)
        rec = self.rec()
        rec["sides"]["codex"]["blocked"] = True
        (self.room / "plugins.json").write_text(json.dumps(rec), "utf-8")
        refused("停在半路")
        rec["sides"]["codex"]["blocked"] = False
        rec["sides"]["codex"]["installed"] = {"version": "1.9.10"}
        (self.room / "plugins.json").write_text(json.dumps(rec), "utf-8")
        refused("還沒放進共用資料夾")
        rec["sides"]["codex"]["installed"] = {"version": rec["sides"]["codex"]["version"],
                                              "build": rec["sides"]["codex"]["build"]}
        (self.room / "plugins.json").write_text(json.dumps(rec), "utf-8")
        check = (self.room / "ai_room_check.py").read_bytes()
        (self.room / "ai_room_check.py").unlink()
        refused("共用程式不完整")
        (self.room / "ai_room_check.py").write_bytes(check)
        shutil.rmtree(self.tmp / "codex-home" / "plugins" / "cache")  # the app keeps plugins, and not this one
        refused("已經拿掉了")
        shutil.rmtree(self.tmp / "codex-home" / "plugins")  # the app's record cannot be told
        refused("看不出 Codex")
        self.in_the_app("codex")
        rc, rep = self.legacy_json(root, "codex", "--remove", "hooks", "hook_script")
        self.assertEqual(rc, 0, rep)

    def test_the_hooks_are_changed_only_as_last_read(self):
        root = self.plugin("a", "claude")
        settings, _ = self.old_way("claude")
        code = "\n".join([  # the app saves the file right after a snapshot is read (`saves` times)
            "import sys, json; sys.path.insert(0, sys.argv[1]); import plugin_life as p",
            "path, saves = p.Path(sys.argv[2]), int(sys.argv[3]); real = json.loads; n = [0]",
            "def loads(s, *a, **k):",
            "    d = real(s, *a, **k)",
            "    if isinstance(d, dict) and 'hooks' in d and n[0] < saves:",
            "        n[0] += 1; app = real(path.read_text('utf-8')); app['saved'] = n[0]",
            "        path.write_text(json.dumps(app), 'utf-8')",
            "    return d",
            "json.loads = loads",
            "try:",
            "    p.without_old_hooks(path, path.with_name('backup.json')); print('done')",
            "except RuntimeError as e:",
            "    print('stopped')"])

        def run(saves):
            r = subprocess.run([PY, "-I", "-B", "-c", code, str(root / "lib"), str(settings), str(saves)],
                               capture_output=True, text=True, encoding="utf-8", env=self.env, timeout=60)
            return r.stdout.strip() + r.stderr
        self.assertEqual(run(2), "done")
        after = json.loads(settings.read_text("utf-8"))
        self.assertEqual(after["saved"], 2, "what the app saved last is kept")
        self.assertNotIn("ai_room", json.dumps(after["hooks"]))
        self.assertEqual(json.loads(settings.with_name("backup.json").read_text("utf-8"))["saved"], 2,
                         "the backup is the snapshot that was changed")
        self.old_way("claude")
        self.assertEqual(run(3), "stopped")
        after = json.loads(settings.read_text("utf-8"))
        self.assertEqual(after["saved"], 3)
        self.assertIn("ai_room", json.dumps(after["hooks"]), "never settled: nothing changed")

    def test_a_removal_says_where_the_token_still_is(self):
        root = self.plugin("a", "codex")
        self.assertEqual(self.life(root, "ensure", "--side", "codex", "--create")[0], 0)
        token = self.tmp / "home" / ".codex" / "mcp" / "discord" / "bot.credential.xml"
        token.parent.mkdir(parents=True)
        token.write_text("<not a real one/>", "utf-8")
        rc, out = self.life(root, "uninstall", "--side", "codex")
        self.assertEqual(rc, 0, out)
        self.assertIn("金鑰還在，要不要刪由你決定", out)
        self.assertTrue(token.exists())

    # -------------------------------------------------------------- from Codex's review of bdd0f76

    def test_blocked_side_installs_once_the_core_fits(self):
        claude, codex = self.plugin("a", "claude"), self.plugin("a", "codex")
        self.setup_room(claude, "claude")
        self.assertEqual(self.life(codex, "ensure", "--side", "codex", "--create")[0], 0)
        codex21 = self.plugin("b", "codex", version=NEWER, needs={"codex": [2, 2]})
        self.change_program(codex21, "ai_room_codex.py")
        self.assertEqual(self.life(codex21, "ensure", "--side", "codex")[0], 1, "core is API 1: blocked")
        claude21 = self.plugin("c", "claude", version=NEWER, core_version=NEWER, core_api=2,
                               needs={"claude": [1, 2]})
        rc, out = self.life(claude21, "ensure", "--side", "claude")
        self.assertEqual((rc, self.core_version()[1]), (0, 2), out)
        rc, out = self.life(codex21, "ensure", "--side", "codex")
        self.assertEqual(rc, 0, out)
        want = json.loads((codex21 / "lib" / "bundle.json").read_text("utf-8"))["files"]["ai_room_codex.py"]
        self.assertEqual(self.sha_of(self.room / "ai_room_codex.py"), want, "the 2.1 program is put in")
        self.assertFalse(self.rec()["sides"]["codex"].get("blocked"))

    def test_hand_installed_claude_keeps_the_core(self):
        codex = self.plugin("a", "codex")
        self.setup_room(codex, "codex")
        (self.room / "ai_room_manager.py").write_text("# put here by hand\n", "utf-8")
        rep = json.loads(self.life(codex, "uninstall", "--side", "codex", "--json")[1])
        self.assertEqual((rep["other_side"] or {}).get("via"), "legacy", rep)
        self.assertTrue((self.room / "ai_room.py").is_file(), "the manager still needs the core")

    def test_last_removal_keeps_an_edited_core(self):
        codex = self.plugin("a", "codex")
        self.setup_room(codex, "codex")
        with open(self.room / "ai_room.py", "a", encoding="utf-8") as f:
            f.write("\n# edited here\n")
        rep = json.loads(self.life(codex, "uninstall", "--side", "codex", "--json")[1])
        self.assertTrue((self.room / "ai_room.py").is_file())
        self.assertIn(str(self.room / "ai_room.py"), rep["changed"])
        self.assertFalse((self.room / "ai_room_check.py").exists(), "the unchanged one goes")

    def test_held_swap_goes_through_once_the_other_side_is_removed(self):
        claude, codex = self.plugin("a", "claude"), self.plugin("a", "codex")
        self.setup_room(claude, "claude")
        self.life(codex, "ensure", "--side", "codex", "--create")
        claude21 = self.plugin("b", "claude", version=NEWER, core_version=NEWER, core_api=2,
                               needs={"claude": [1, 2]})
        self.assertEqual(self.life(claude21, "ensure", "--side", "claude")[0], 0)
        self.assertEqual(self.core_version()[0], VERSION, "held: codex 2.0 cannot use API 2")
        self.life(codex, "uninstall", "--side", "codex")
        self.assertEqual(self.life(claude21, "ensure", "--side", "claude")[0], 0)
        self.assertEqual(self.core_version()[0], NEWER)

    def test_removed_side_stays_removed_while_its_plugin_is_still_in_the_app(self):
        claude, codex = self.plugin("a", "claude"), self.plugin("a", "codex")
        self.setup_room(claude, "claude")
        self.life(codex, "ensure", "--side", "codex", "--create")
        self.life(codex, "uninstall", "--side", "codex")
        rc, out = self.life(codex, "run", "--side", "codex", "ai_room_codex.py", "check", stdin="{}")
        self.assertEqual(rc, 0, out)
        self.assertNotIn("codex", self.rec()["sides"])
        self.assertFalse((self.room / "ai_room_codex.py").exists())

    def test_missing_core_file_is_put_back(self):
        claude = self.plugin("a", "claude")
        self.setup_room(claude, "claude")
        (self.room / "ai_room_check.py").unlink()
        rc, out = self.life(claude, "ensure", "--side", "claude")
        self.assertEqual(rc, 0, out)
        self.assertTrue((self.room / "ai_room_check.py").is_file(), out)

    # -------------------------------------------------------------- from Codex's review of 3b4f75e

    def test_missing_main_core_file_is_never_put_back_older(self):
        claude21 = self.plugin("b", "claude", version=NEWER, core_version=NEWER, core_api=2,
                               needs={"claude": [2, 2]})
        codex = self.plugin("a", "codex", needs={"codex": [1, 2]})
        self.setup_room(claude21, "claude")
        self.assertEqual(self.life(codex, "ensure", "--side", "codex", "--create")[0], 0)
        check_before = self.sha_of(self.room / "ai_room_check.py")
        (self.room / "ai_room.py").unlink()
        rc, out = self.life(codex, "ensure", "--side", "codex")
        self.assertEqual(rc, 1, out)
        self.assertIn("不能補", out)
        self.assertFalse((self.room / "ai_room.py").exists(), "codex carries 2.0: it must not put that back")
        self.assertEqual(self.sha_of(self.room / "ai_room_check.py"), check_before)
        rc, out = self.life(claude21, "ensure", "--side", "claude")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.core_version()[:2], (NEWER, 2), "the plugin that carries 2.1 puts it back")

    def test_missing_main_core_file_put_back_alone(self):
        claude = self.plugin("a", "claude")
        self.setup_room(claude, "claude")
        with open(self.room / "ai_room_check.py", "a", encoding="utf-8") as f:
            f.write("\n# edited here\n")
        edited = self.sha_of(self.room / "ai_room_check.py")
        (self.room / "ai_room.py").unlink()
        rc, out = self.life(claude, "ensure", "--side", "claude")
        self.assertEqual(rc, 0, out)
        self.assertTrue((self.room / "ai_room.py").is_file())
        self.assertEqual(self.sha_of(self.room / "ai_room_check.py"), edited, "only the missing file is put back")

    def test_both_sides_moving_on_while_the_main_core_file_is_missing(self):
        claude, codex = self.plugin("a", "claude"), self.plugin("a", "codex")
        self.setup_room(claude, "claude")
        self.life(codex, "ensure", "--side", "codex", "--create")
        (self.room / "ai_room.py").unlink()
        claude21 = self.plugin("b", "claude", version=NEWER, core_version=NEWER, core_api=2,
                               needs={"claude": [2, 2]})
        codex21 = self.plugin("c", "codex", version=NEWER, core_version=NEWER, core_api=2,
                              needs={"codex": [2, 2]})
        self.assertEqual(self.life(claude21, "ensure", "--side", "claude")[0], 1, "codex 2.0 cannot use API 2 yet")
        self.assertEqual(self.rec()["sides"]["claude"]["needs_core_api"], [2, 2], "what claude 2.1 needs is on record")
        rc, out = self.life(codex21, "ensure", "--side", "codex")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.core_version()[:2], (NEWER, 2), "both sides can use API 2: the core is put in")
        rc, out = self.life(claude21, "ensure", "--side", "claude")
        self.assertEqual(rc, 0, out)
        self.assertFalse(self.rec()["sides"]["claude"].get("blocked"))
    @unittest.skipUnless(os.name == "nt", "the hook launcher is a Windows .cmd")
    def test_codex_check_hook_does_not_run_a_program_the_core_no_longer_fits(self):
        claude, codex = self.plugin("a", "claude"), self.plugin("a", "codex")
        self.setup_room(claude, "claude")
        self.life(codex, "ensure", "--side", "codex", "--create")
        codex21 = self.plugin("b", "codex", version=NEWER, needs={"codex": [2, 2]})
        self.change_program(codex21, "ai_room_codex.py")
        self.assertEqual(self.life(codex21, "ensure", "--side", "codex")[0], 1, "blocked: core is API 1")
        claude21 = self.plugin("c", "claude", version=NEWER, core_version=NEWER, core_api=2,
                               needs={"claude": [1, 2]})
        self.assertEqual(self.life(claude21, "ensure", "--side", "claude")[0], 0)
        self.assertEqual(self.core_version()[1], 2)
        # what is in the shared folder now is the API-1 Codex program; a stand-in shows if it runs
        (self.room / "ai_room_codex.py").write_text(
            "open(__file__ + '.ran', 'w').write('ran')\n", "utf-8")
        ran = self.room / "ai_room_codex.py.ran"
        for root in (codex, codex21):  # an old conversation's hook, then the current one's
            r = subprocess.run(["cmd.exe", "/d", "/c", "call", str(root / "lib" / "hook.cmd"), "codex", "check"],
                               input="{}", capture_output=True, text=True, encoding="utf-8", env=self.env, timeout=60)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertFalse(ran.exists(), f"{root.parent.name}: the API-1 program was run against an API-2 core")
        want = json.loads((codex21 / "lib" / "bundle.json").read_text("utf-8"))["files"]["ai_room_codex.py"]
        self.assertEqual(self.sha_of(self.room / "ai_room_codex.py"), want, "the current plugin put 2.1 in first")
    @unittest.skipUnless(os.name == "nt", "the hook launcher is a Windows .cmd")
    def test_busy_lock_never_runs_a_program_the_core_no_longer_fits(self):
        claude, codex = self.plugin("a", "claude"), self.plugin("a", "codex")
        stand_in = codex / "lib" / "ai_room_codex.py"  # codex 2.0's program, as a stand-in that shows if it runs
        stand_in.write_text("open(__file__ + '.ran', 'w').write('ran')\n", "utf-8")
        b = json.loads((codex / "lib" / "bundle.json").read_text("utf-8"))
        b["files"]["ai_room_codex.py"] = self.sha_of(stand_in)
        (codex / "lib" / "bundle.json").write_text(json.dumps(b), "utf-8")
        self.setup_room(claude, "claude")
        self.assertEqual(self.life(codex, "ensure", "--side", "codex", "--create")[0], 0)
        codex21 = self.plugin("b", "codex", version=NEWER, needs={"codex": [2, 2]})
        self.assertEqual(self.life(codex21, "ensure", "--side", "codex")[0], 1, "blocked: core is API 1")
        claude21 = self.plugin("c", "claude", version=NEWER, core_version=NEWER, core_api=2,
                               needs={"claude": [1, 2]})
        self.assertEqual(self.life(claude21, "ensure", "--side", "claude")[0], 0)
        self.assertEqual(self.core_version()[1], 2)
        holder = subprocess.Popen(
            [PY, "-I", "-B", "-c", "import sys, time; sys.path.insert(0, sys.argv[1]); import plugin_life as p\n"
             "with p.install_lock():\n    print('held', flush=True); time.sleep(20)", str(REPO / "plugin")],
            stdout=subprocess.PIPE, text=True, env=self.env)
        try:
            self.assertEqual(holder.stdout.readline().strip(), "held")
            for root in (codex21, codex):  # the current conversation's hook, then an old one's
                r = subprocess.run(["cmd.exe", "/d", "/c", "call", str(root / "lib" / "hook.cmd"), "codex", "check"],
                                   input="{}", capture_output=True, text=True, encoding="utf-8", env=self.env,
                                   timeout=60)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertFalse((self.room / "ai_room_codex.py.ran").exists(),
                                 f"{root.parent.name}: lock busy, the API-1 program was run against an API-2 core")
        finally:
            holder.kill()
            holder.wait()
            holder.stdout.close()
        self.assertEqual(self.sha_of(self.room / "ai_room_codex.py"), b["files"]["ai_room_codex.py"], "nothing put in yet")
        rc, out = self.life(codex21, "ensure", "--side", "codex")
        self.assertEqual(rc, 0, out)
        self.assertFalse(self.rec()["sides"]["codex"].get("blocked"), "once the lock is free 2.1 goes in")
    @unittest.skipUnless(os.name == "nt", "the hook launcher is a Windows .cmd")
    def test_interrupt_runs_while_config_is_missing(self):
        codex = self.plugin("a", "codex")
        self.setup_room(codex, "codex")
        sid = "66666666-7777-8888-9999-000000000000"
        (self.room / "registry.json").write_text(json.dumps({"version": 1, "sessions": [
            {"side": "codex", "session": sid, "label": "Codex-乙", "threads": ["main"]}]}), "utf-8")
        (self.room / "config.json").unlink()
        r = subprocess.run(["cmd.exe", "/d", "/c", "call", str(codex / "lib" / "hook.cmd"), "codex", "interrupt"],
                           input=json.dumps({"session_id": sid, "turn_id": "t1", "hook_event_name": "Interrupt"}),
                           capture_output=True, text=True, encoding="utf-8", env=self.env, timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        marks = list((self.room / "state" / "codex-interruptions").rglob("*.json"))
        self.assertTrue(marks, "the cancel is written down: " + r.stdout + r.stderr)
    @unittest.skipUnless(os.name == "nt", "the hook launcher is a Windows .cmd")
    def test_hook_cmd_end_to_end(self):
        claude, codex = self.plugin("a", "claude"), self.plugin("a", "codex")
        hook = str(claude / "lib" / "hook.cmd")

        def call(root, *args, stdin="{}"):
            t = time.monotonic()
            r = subprocess.run(["cmd.exe", "/d", "/c", "call", str(root / "lib" / "hook.cmd"), *args],
                               input=stdin, capture_output=True, text=True, encoding="utf-8",
                               env=self.env, timeout=60)
            return r.returncode, r.stdout + r.stderr, time.monotonic() - t

        rc, out, _ = call(claude, "claude", "wait")
        self.assertEqual(rc, 0, out)
        self.assertFalse(self.room.exists(), "before setup the hook does nothing")
        self.setup_room(claude, "claude")
        self.assertEqual(self.life(codex, "ensure", "--side", "codex", "--create")[0], 0)
        unregistered = json.dumps({"session_id": "99999999-8888-7777-6666-555555555555",
                                   "hook_event_name": "Stop", "cwd": str(self.tmp)})
        rc, out, took = call(claude, "claude", "wait", stdin=unregistered)
        self.assertEqual(rc, 0, out)
        self.assertLess(took, 20, "an unregistered conversation does not wait")
        rc, out, _ = call(claude, "claude", "check", stdin=json.dumps({"session_id": "x", "hook_event_name": "PostToolUse"}))
        self.assertEqual(rc, 0, out)
        rc, out, _ = call(codex, "codex", "check")
        self.assertEqual(rc, 0, out)
        seen = self.room / "state" / "hook-seen-codex.txt"
        self.assertEqual(seen.read_text("ascii").strip(), "check", "the hook leaves its mark")
        self.assertTrue(Path(hook).is_file())

    def test_python_note_is_ascii(self):
        if os.name != "nt":
            self.skipTest("short names are a Windows thing")
        odd = self.tmp / "使用者" / "python.exe"
        odd.parent.mkdir(parents=True)
        odd.write_bytes(b"")
        # Only the line's form here: an empty file never passes the present check, which
        # test_private_python tests with a real copy (here it is stood in for: usable says yes).
        code = ("import sys; sys.path.insert(0, sys.argv[1]); import plugin_life as p;"
                "p.usable = lambda exe, timeout=0: '';"
                "print(p.write_python_note(sys.argv[2]))")
        r = subprocess.run([PY, "-B", "-c", code, str(REPO / "plugin"), str(odd)], capture_output=True,
                           text=True, encoding="utf-8", env=self.env, timeout=30)
        note = self.room / "python.txt"
        if r.returncode == 0:
            text = note.read_bytes().decode("ascii")
            self.assertTrue(Path(text).is_file() and Path(text).resolve() == odd.resolve(), text)
        else:
            self.assertIn("短名稱", r.stdout + r.stderr)  # this disk keeps no 8.3 names


    # -------------------------------------------------------------- THE APP CONFIRM, THE FINISH (REMOVAL 14)
    # The first real-PC run (12-10, build 65): after the last side went, state/ stayed (the App part of a
    # round waited for ever: confirmed only by a background step that could not run, never by the
    # owner's own hand), a removed side's hook wrote hook-seen again, and the tidy knew few kinds.

    def panel(self, env, root, *args):
        """plugin_setup.py of a plugin, as the panel or the Codex conversation runs it: (rc, its answer)."""
        r = subprocess.run([PY, "-I", "-B", str(root / "lib" / "plugin_setup.py"), *args], capture_output=True,
                           text=True, encoding="utf-8", env=env, cwd=str(self.tmp), timeout=180)
        self.assertTrue(r.stdout.strip(), r.stderr)
        return r.returncode, json.loads(r.stdout.splitlines()[-1])

    def removed_by_panel(self, env, root, side):
        """The removal as the panel (or the Codex conversation) does it: a look, then its confirm button."""
        rc, look = self.panel(env, root, "removal", "--side", side)
        self.assertEqual((look["action"] or {}).get("id"), "remove-confirm", look)
        rc, out = self.panel(env, root, *look["action"]["args"])
        self.assertEqual(out["facts"]["confirmed"], True, out)
        return out

    def until(self, what, seconds=120):
        deadline = time.monotonic() + seconds
        while not what() and time.monotonic() < deadline:
            time.sleep(0.5)
        return what()

    def stand_ins(self):
        return sorted(p.name for p in (self.tmp / "temp").glob("ai-room-cleaner-*"))

    def app_lists(self):
        """(Claude's list has the plugin, Codex's cache has it), as the apps' own files say."""
        claude = self.tmp / "claude-home" / "plugins" / "installed_plugins.json"
        cache = self.tmp / "codex-home" / "plugins" / "cache" / "ai-room" / "discord-ai-room"
        return "discord-ai-room@ai-room" in json.loads(claude.read_text("utf-8")).get("plugins", {}), cache.exists()

    def taken_by_hand(self, side):
        """The owner takes the plugin out of a side's App himself (its own list says so)."""
        if side == "claude":
            p = self.tmp / "claude-home" / "plugins" / "installed_plugins.json"
            data = json.loads(p.read_text("utf-8"))
            data["plugins"].pop("discord-ai-room@ai-room")
            p.write_text(json.dumps(data), "utf-8")
        else:
            shutil.rmtree(self.tmp / "codex-home" / "plugins" / "cache" / "ai-room")

    def owners_notes(self):
        notes = self.room / "notes" / "我的筆記.md"
        notes.parent.mkdir(parents=True, exist_ok=True)
        notes.write_text("我的筆記", "utf-8")
        old = self.room / "trash" / "2026-12-01" / "舊的.txt"  # what an earlier removal kept for him
        old.parent.mkdir(parents=True, exist_ok=True)
        old.write_text("留著", "utf-8")
        return notes

    def all_gone_but_the_owners(self, config, notes):
        """The end of a whole removal: state/ and every stand-in gone; config.json, trash/ and his notes kept."""
        self.assertTrue(self.until(lambda: not (self.room / "state").exists()),
                        sorted(str(p.relative_to(self.room)) for p in self.room.rglob("*") if "trash" not in p.parts))
        self.assertEqual(sorted(p.name for p in self.room.iterdir()), ["config.json", "notes", "trash"])
        self.assertEqual((self.room / "config.json").read_bytes(), config)
        self.assertEqual(notes.read_text("utf-8"), "我的筆記")
        self.assertEqual((self.room / "trash" / "2026-12-01" / "舊的.txt").read_text("utf-8"), "留著")
        self.assertTrue(self.until(lambda: not self.stand_ins(), 60), self.stand_ins())

    def removed_by_panel_in_order(self, first, second):
        claude, codex = self.both_set_up()
        roots = {"claude": claude, "codex": codex}
        notes, config = self.owners_notes(), (self.room / "config.json").read_bytes()
        env, log = self.apps_with_the_plugin()
        out = self.removed_by_panel(env, roots[first], first)
        self.assertEqual((out["state"], out["facts"]["plugin_later"]), ("done", True), out)
        parts = dict(out["facts"]["parts"])
        self.assertEqual(list(parts)[0], "這台的檔案")
        self.assertIn(f"{'Claude' if first == 'claude' else 'Codex'} App 裡的外掛", parts)
        self.assertEqual(parts["最後整理"], f"不用做：{'Codex' if first == 'claude' else 'Claude'} 那一邊還在用")
        self.assertIn("最後整理：不用做", out["say"])
        # THE FINISH, apart from the panel: the plugin out of its App, read back, the round closed.
        gone = self.room / "state" / f"plugin-pending-{first}.json"
        self.assertTrue(self.until(lambda: not gone.exists()), "its App part confirmed")
        self.assertEqual(self.app_lists(), (first != "claude", first != "codex"))
        rc, res = self.panel(env, roots[first], *out["facts"]["plugin_out_check"])
        self.assertEqual(res["state"], "done", res)
        self.assertIn(second, self.rec()["sides"], "the other side stays set up")
        out = self.removed_by_panel(env, roots[second], second)
        self.assertEqual(out["state"], "done", out)
        self.assertIn("最後整理", dict(out["facts"]["parts"]))
        self.all_gone_but_the_owners(config, notes)
        self.assertEqual(self.app_lists(), (False, False))
        self.assertEqual(sorted(a[:3] for a in self.asked(log) if a[1:3] != ["plugin", "--help"]),
                         [["claude", "plugin", "uninstall"], ["codex", "plugin", "remove"]])

    def test_both_orders_by_the_panel_claude_first_state_and_stand_ins_go(self):
        self.removed_by_panel_in_order("claude", "codex")

    def test_both_orders_by_the_panel_codex_first_state_and_stand_ins_go(self):
        self.removed_by_panel_in_order("codex", "claude")

    def hook(self, env, root, side, *args):
        r = subprocess.run(["cmd.exe", "/d", "/c", "call", str(root / "lib" / "hook.cmd"), side, *args],
                           capture_output=True, env=env, cwd=str(self.tmp), timeout=120)
        return r.returncode

    @unittest.skipUnless(os.name == "nt", "hook.cmd")
    def test_the_first_side_leaving_the_other_still_runs_and_confirms_what_it_left(self):
        claude, codex = self.both_set_up()
        env, log = self.apps_with_the_plugin(clis=("codex",))  # no claude on PATH, no desktop app's own
        seen = {s: self.room / "state" / f"hook-seen-{s}.txt" for s in ("claude", "codex")}
        rc, out = self.life_in(env, claude, "uninstall", "--side", "claude", "--remove-plugin", "--json")
        self.assertEqual(rc, 0, out)
        rep = json.loads(out)
        self.assertTrue(rep["plugin_out"]["manual"], rep["plugin_out"])
        self.assertNotIn("watch", rep, "the other side is still here: its runs confirm")
        note = self.room / "state" / "plugin-pending-claude.json"
        self.assertEqual(json.loads(note.read_text("utf-8"))["app_wait"], ["discord-ai-room@ai-room"])
        # Claude's hooks still run in its App (the plugin is still there): they write no hook-seen.
        seen["claude"].unlink(missing_ok=True)
        self.assertEqual(self.hook(env, claude, "claude", "check"), 0)
        self.assertFalse(seen["claude"].exists(), "a removed side's hook writes nothing")
        # Codex goes on: its hook runs its program, and says it runs.
        self.assertEqual(self.hook(env, codex, "codex", "check"), 0)
        self.assertTrue(seen["codex"].is_file())
        self.assertTrue(note.exists(), "the plugin is still in Claude's App: nothing confirmed")
        # The owner takes it out by hand; Codex's next hook confirms it.
        self.taken_by_hand("claude")
        self.assertEqual(self.hook(env, codex, "codex", "check"), 0)
        self.assertFalse(note.exists(), "the other side's run confirmed the App part it left")
        self.assertIn("codex", self.rec()["sides"])
        self.assertTrue((self.room / "state").is_dir(), "no last tidy while a side is set up")

    @unittest.skipUnless(os.name == "nt", "hook.cmd")
    def test_a_hook_writes_its_hook_seen_only_while_its_side_is_set_up(self):
        claude, codex = self.both_set_up()
        env, _ = self.apps_with_the_plugin()
        seen = {s: self.room / "state" / f"hook-seen-{s}.txt" for s in ("claude", "codex")}
        for side, root in (("claude", claude), ("codex", codex)):
            self.assertEqual(self.hook(env, root, side, "check"), 0)
            self.assertTrue(seen[side].is_file(), side)
        rc, out = self.life_in(env, codex, "uninstall", "--side", "codex", "--json")
        self.assertEqual(rc, 0, out)
        self.assertFalse(seen["codex"].exists(), "its removal took it")
        self.assertEqual(self.hook(env, codex, "codex", "check"), 0)
        self.assertFalse(seen["codex"].exists(), "not written again by a side removed")
        before = seen["claude"].read_bytes()
        seen["claude"].unlink()
        self.assertEqual(self.hook(env, claude, "claude", "check"), 0)
        self.assertEqual(seen["claude"].read_bytes(), before, "the other side's goes on")

    @unittest.skipUnless(os.name == "nt", "hook.cmd")
    def test_a_removed_sides_hook_says_nothing_of_a_missing_python_either(self):
        """The python-missing note behind the same gate as hook-seen: only while its side is set up.
        Codex removed, Claude still set up (plugins.json there), python.txt names a Python not there."""
        claude, codex = self.both_set_up()
        env, _ = self.apps_with_the_plugin()
        rc, out = self.life_in(env, codex, "uninstall", "--side", "codex", "--json")
        self.assertEqual(rc, 0, out)
        missing = self.room / "state" / "python-missing.txt"
        (self.room / "python.txt").write_bytes(str(self.tmp / "gone" / "python.exe").encode())
        self.assertEqual(self.hook(env, codex, "codex", "check"), 0)
        self.assertFalse(missing.exists(), "a removed side's hook writes nothing")
        self.assertEqual(self.hook(env, claude, "claude", "check"), 0)
        self.assertEqual(missing.read_bytes(), b"claude\r\n", "the side still set up says it")

    # The desktop app's own command line, when none is on PATH (stood in for: its answers, by path).
    DESKTOP = [
        "base = Path(os.environ['LOCALAPPDATA']) / 'Claude-Data'",
        "exes = {v: base / acct / 'claude-code' / v / 'h' / 'claude.exe' for acct, v in"
        " (('claude_a1', '2.1.300'), ('claude_a1', '2.1.9'), ('claude_b2', '2.0.50'))}",
        "for e in exes.values(): e.parent.mkdir(parents=True, exist_ok=True); e.write_bytes(b'MZ')",
        "asked = []",
        "def run(exe, side, home, args, t):",
        "    v = Path(exe).parts[-3]; asked.append([v, args])",
        "    if args == ['plugin', '--help']: return 0, 'Commands: install, uninstall, list'",
        "    if args == ['plugin', 'marketplace', 'list']: return 0, MARKETS.get(v, '')",
        "    if args[:2] == ['plugin', 'uninstall'] and v in MARKETS:",
        "        f = Path(home) / 'plugins' / 'installed_plugins.json'",
        "        d = json.loads(f.read_text('utf-8')); d['plugins'].pop(args[2]); f.write_text(json.dumps(d), 'utf-8')",
        "        return 0, ''",
        "    return 3, 'no'",
        "p._app_run = run"]

    def test_the_desktop_apps_own_command_line_takes_the_plugin_out_when_none_is_on_path(self):
        claude, codex = self.both_set_up()
        env, _ = self.apps_with_the_plugin(clis=("codex",))
        out, asked = self.py_in(env, claude, "MARKETS = {'2.1.300': 'ai-room  (directory)'}", *self.DESKTOP,
                                "out = p.take_plugin_out('claude', Path(sys.argv[2]) / 'claude-home')",
                                "print(json.dumps([out, asked]))")
        self.assertEqual((out["removed"], out["manual"]), (["discord-ai-room@ai-room"], False), out)
        self.assertEqual(asked, [["2.1.300", ["plugin", "--help"]], ["2.1.300", ["plugin", "marketplace", "list"]],
                                 ["2.1.300", ["plugin", "uninstall", "discord-ai-room@ai-room"]]], "the newest first")
        self.assertEqual(self.app_lists()[0], False)

    def test_a_desktop_command_line_that_reads_other_settings_is_not_used(self):
        claude, codex = self.both_set_up()
        env, _ = self.apps_with_the_plugin(clis=("codex",))
        # The newest knows no ai-room marketplace (another account's settings): the next one does.
        out, asked = self.py_in(env, claude, "MARKETS = {'2.1.9': 'ai-room'}", *self.DESKTOP,
                                "out = p.take_plugin_out('claude', Path(sys.argv[2]) / 'claude-home')",
                                "print(json.dumps([out, asked]))")
        self.assertEqual(out["removed"], ["discord-ai-room@ai-room"], out)
        self.assertNotIn(["2.1.300", ["plugin", "uninstall", "discord-ai-room@ai-room"]], asked)
        self.assertIn(["2.1.9", ["plugin", "uninstall", "discord-ai-room@ai-room"]], asked)
        # None of them: by hand, with the step said in so many words.
        self.apps_with_the_plugin(clis=("codex",))
        out, asked, step = self.py_in(env, claude, "MARKETS = {}", *self.DESKTOP,
                                      "out = p.take_plugin_out('claude', Path(sys.argv[2]) / 'claude-home')",
                                      "print(json.dumps([out, asked, p.manual_step('claude', out['ids'])]))")
        self.assertTrue(out["manual"], out)
        self.assertEqual([a for a in asked if a[1][:2] == ["plugin", "uninstall"]], [], "never one that does not fit")
        self.assertIn("桌面 App 內建的", out["failed"][0])
        self.assertEqual(step, "在 Claude App 的 Code 分頁送出 /plugin uninstall discord-ai-room@ai-room")
        self.assertEqual(self.app_lists()[0], True, "still there: nothing claimed")

    def test_no_command_line_the_owner_takes_it_out_and_the_next_run_of_ours_finishes(self):
        claude = self.plugin("a", "claude")
        self.setup_room(claude, "claude")
        notes, config = self.owners_notes(), (self.room / "config.json").read_bytes()
        env, _ = self.apps_with_the_plugin(clis=())  # no command line anywhere
        rep = self.py_in(env, claude, "p.start_finish = lambda side: False  # nothing confirms but the next run",
                         "print(json.dumps(p.remove('claude', remove_plugin=True)))")
        self.assertTrue(rep["plugin_out"]["manual"], rep["plugin_out"])
        self.assertTrue((self.room / "state" / "plugin-pending-claude.json").exists(), "its App part waits")
        self.assertTrue((self.room / "state").is_dir(), "no last tidy while it waits")
        rc, out = self.life_in(env, claude, "status", "--side", "claude", "--json")
        self.assertTrue((self.room / "state").is_dir(), "still in the App: nothing confirmed, nothing tidied")
        self.taken_by_hand("claude")
        rc, out = self.life_in(env, claude, "status", "--side", "claude", "--json")
        self.assertEqual(rc, 0, out)
        self.all_gone_but_the_owners(config, notes)

    def test_an_app_list_that_cannot_be_read_is_never_taken_as_out(self):
        claude = self.plugin("a", "claude")
        self.setup_room(claude, "claude")
        env, _ = self.apps_with_the_plugin(clis=())
        rep = self.py_in(env, claude, "p.start_finish = lambda side: False",
                         "print(json.dumps(p.remove('claude', remove_plugin=True)))")
        self.assertTrue(rep["plugin_out"]["manual"])
        listed = self.tmp / "claude-home" / "plugins" / "installed_plugins.json"
        listed.write_text("{not json", "utf-8")  # the App rewriting it, say
        said = self.py_in(env, claude, "print(json.dumps(p.confirm_apps()))")
        self.assertEqual(said, {"claude": "unknown"})
        home = str(self.tmp / "claude-home")
        rc, res = self.panel(env, claude, "plugin-out-result", "--side", "claude", "--run", "0" * 16,
                             "--home", home, "--pid", "0")
        self.assertNotEqual(res["state"], "done", res)
        self.assertIn("讀不到不算拿掉", res["say"])
        self.py_in(env, claude, "p.note_plugin_out_end('claude', '1' * 16, 'manual', ids=['discord-ai-room@ai-room'])",
                   "print(1)")
        rc, res = self.panel(env, claude, "plugin-out-result", "--side", "claude", "--run", "1" * 16, "--home", home)
        self.assertEqual(res["state"], "stuck", res)
        self.assertEqual(json.loads((self.room / "state" / "plugin-pending-claude.json").read_text("utf-8"))["app_wait"],
                         ["discord-ai-room@ai-room"], "never closed on a list it could not read")
        listed.write_text(json.dumps({"version": 2, "plugins": {}}), "utf-8")
        rc, res = self.panel(env, claude, "plugin-out-result", "--side", "claude", "--run", "1" * 16, "--home", home)
        self.assertEqual(res["state"], "done", res)
        self.assertFalse((self.room / "state").exists(), "confirmed, then the last tidy")

    def test_the_plugin_installed_again_in_the_same_round_is_not_confirmed(self):
        claude = self.plugin("a", "claude")
        self.setup_room(claude, "claude")
        env, _ = self.apps_with_the_plugin(clis=())
        self.py_in(env, claude, "p.start_finish = lambda side: False",
                   "print(json.dumps(p.remove('claude', remove_plugin=True)))")
        note = self.room / "state" / "plugin-pending-claude.json"
        mine = "r = p.round_of(p.removal_record('claude', live=False))"
        self.taken_by_hand("claude")
        self.apps_with_the_plugin(clis=())  # and installed again before anything of ours ran
        said = self.py_in(env, claude, mine, "print(json.dumps([p.confirm_apps(), p.app_wait_done('claude', r)]))")
        self.assertEqual(said, [{"claude": "listed"}, "listed"])
        self.assertEqual(json.loads(note.read_text("utf-8"))["app_wait"], ["discord-ai-room@ai-room"])
        # Out again: another round's record is never closed by this one, nor while another install of
        # the side is there; its own round is.
        self.taken_by_hand("claude")
        said = self.py_in(env, claude, mine,
                          "a = p.app_wait_done('claude', dict(r, id='f' * 16))",
                          "real = p.install_identity",
                          "p.install_identity = lambda rec, side: ['another', 1]",
                          "b = p.app_wait_done('claude', r)",
                          "p.install_identity = real",
                          "print(json.dumps([a, b, p.app_wait_done('claude', r)]))")
        self.assertEqual(said, ["other", "set_up", None])
        self.assertFalse(note.exists(), "its own round confirmed: closed")

    def test_the_last_tidy_takes_every_state_file_of_ours_and_keeps_what_is_not(self):
        claude, codex = self.both_set_up()
        notes, config = self.owners_notes(), (self.room / "config.json").read_bytes()
        state = self.room / "state"
        old, sha = "0e0e0e0e-1111-4222-8333-444455556666", "ab" * 32  # a conversation long off the registry
        made = {  # as the programs write them (the real PC's leftovers among them; a side's own go with its round)
            "thread-names.json": '{"1": "主頻道"}', "claims-pruned.json": '{"t": 1.5}', "codex-app.json": "{}",
            "poll-cursor-codex.json": '{"5": "6"}', "roles-sync.json": '{"made": {}}', "role-bots.json": "{}",
            "commands-claude.json": '{"ids": []}', "relay-taken.json": '{"ids": [], "since": 1}',
            "acks-claude.jsonl": '{"id": "1"}\n{"id": "2"}\n', "poke-codex": "1765000000.25",
            "hook-seen-claude.txt": "check\r\n", "hook-seen-codex.txt": "wait\r\n",
            "manager.lock": "", "registry-codex.lock": "", "token-window-claude.lock": "",
            "thread-names.json.4242.tmp": '{"1": "x"}',
            f"busy/{old}": "", f"claims/unread-{old}-5": "123", "claims/cmd-77": "",
            f"read/{old}.json": '{"5": ["6"]}', f"waiters/{old}.json": '{"pid": 1}', f"woke/{old}.json": "{}",
            f"notified/{old}.json": "{}", f"idle/{old}.json": '{"t": 1}', f"inbox/{old}.jsonl": '{"id": "9"}\n',
            f"inbox/{old}.jsonl.77.taking": '{"id": "8"}\n', f"codex-checks/{old}.json": "{}",
            f"codex-checks/{old}.lock": "", f"codex-windows/{old}.json": "{}", f"codex-wake/{old}.lock": "",
            f"codex-interruptions/{old}/{sha}.json": '{"turn": "t"}',
        }
        for name, text in made.items():
            (state / name).parent.mkdir(parents=True, exist_ok=True)
            (state / name).write_bytes(text.encode("utf-8"))
        for side, root in (("claude", claude), ("codex", codex)):
            rc, out = self.life(root, "uninstall", "--side", side, "--json")
            self.assertEqual(rc, 0, out)
        rep = json.loads(out)
        self.assertEqual(rep.get("added") or [], [], "nothing of these listed as staying")
        cleared = set(rep["cleared"])
        for name in ("thread-names.json", "claims-pruned.json", "roles-sync.json", f"busy/{old}",  # not a side's own
                     f"read/{old}.json", f"inbox/{old}.jsonl.77.taking", f"waiters/{old}.json"):
            self.assertIn(str(state / name), cleared, name)
        self.all_gone_but_the_owners(config, notes)

    def test_the_last_tidy_leaves_what_is_not_as_ours_would_be(self):
        claude, codex = self.both_set_up()
        state = self.room / "state"
        old = "0e0e0e0e-1111-4222-8333-444455556666"
        kept = {f"read/{old}.json": "我改過，不是 JSON", "thread-names.json": "nope", "roles-sync.json": "[1",
                "room-setup.lock": "held for something", "mine.txt": "我的", f"busy/{old}": "x",
                f"claims/{'x' * 5000}"[:120]: "y" * 5000, "relay-ask.json": json.dumps({"ids": ["1"]})}
        for name, text in kept.items():
            (state / name).parent.mkdir(parents=True, exist_ok=True)
            (state / name).write_bytes(text.encode("utf-8"))
        for side, root in (("claude", claude), ("codex", codex)):
            rc, out = self.life(root, "uninstall", "--side", side, "--json")
            self.assertEqual(rc, 0, out)
        left = sorted(str(p.relative_to(state)).replace("\\", "/") for p in state.rglob("*") if p.is_file())
        self.assertEqual(left, sorted(kept), "only these stay, each as it was")
        for name, text in kept.items():
            self.assertEqual((state / name).read_bytes(), text.encode("utf-8"))

    def test_after_the_last_tidy_the_removal_lists_what_is_left_never_the_whole_folder(self):
        """The reviewer's case (build 67): Claude ran the helper, Claude removed, then Codex; nothing
        waits. The name-tag roles' record stays (the owner removes those roles by hand) and a file the
        owner put under state/ stays: the last part says so, by name, and never that state/ may go."""
        claude, codex = self.both_set_up()
        state = self.room / "state"
        cfg = json.loads((self.room / "config.json").read_text("utf-8"))
        (self.room / "config.json").write_text(json.dumps(dict(cfg, manage_roles="claude")), "utf-8")
        (state / "roles-sync.json").write_text(json.dumps({"made": {"600000000000000001": "PC1-Claude"}}), "utf-8")
        (state / "我的備忘.txt").write_bytes("我放的".encode("utf-8"))
        code = "\n".join([
            "import sys, json; sys.path.insert(0, sys.argv[1]); import plugin_setup as ps",
            "print(json.dumps([ps.tidy_row('codex', True), ps.TIDY_LATER], ensure_ascii=False))"])

        def row(root):
            r = subprocess.run([PY, "-I", "-B", "-c", code, str(root / "lib")], capture_output=True, text=True,
                               encoding="utf-8", env=self.env, timeout=60)
            self.assertEqual(r.returncode, 0, r.stderr)
            return json.loads(r.stdout)
        waiting, later = row(codex)
        for text in (waiting[1], later):
            self.assertNotIn("整個", text, "never the whole folder")
            self.assertNotIn("可以直接刪", text)
        for side, root in (("claude", claude), ("codex", codex)):
            rc, out = self.life(root, "uninstall", "--side", side, "--json")
            self.assertEqual(rc, 0, out)
        left = sorted(p.name for p in state.rglob("*") if p.is_file())
        self.assertEqual(left, ["roles-sync.json", "我的備忘.txt"])
        (label, text), _ = row(codex)
        self.assertEqual(label, "最後整理")
        self.assertTrue(text.startswith("做完了"), text)
        self.assertIn("名牌身分組要你自己在 Discord 刪：PC1-Claude", text)
        self.assertIn("我的備忘.txt", text)
        self.assertNotIn("整個", text)
        for name in left:
            (state / name).unlink()
        state.rmdir()
        (_, text), _ = row(codex)
        self.assertIn("沒有留下", text, "nothing left: said so")

    def test_the_last_tidy_takes_a_one_line_mark_only_as_ours_writes_it(self):
        """poke-<side> and hook-seen-<side>.txt reach THE LAST TIDY when written after their side's own
        round (a late hook of the side removed first). Ours is one short line of plain ASCII; named like
        ours but two lines, other text or a long line is not ours as written: it stays, as it was."""
        cases = (("hook-seen-claude.txt", "check\r\nwait\r\n", "poke-claude", "1765000000.25"),
                 ("poke-claude", "1765000000.25 我改過", "hook-seen-claude.txt", "check\r\n"),
                 ("hook-seen-claude.txt", "9" * 300, "poke-claude", "1765000000.25\n"))
        for n, (bad, text, normal, plain) in enumerate(cases):
            with self.subTest(bad=bad, text=text[:20]):
                self.room = self.tmp / f"room{n}"
                self.env["AI_ROOM_HOME"] = str(self.room)
                claude, codex = self.plugin(f"t{n}", "claude"), self.plugin(f"t{n}", "codex")
                self.setup_room(claude, "claude")
                self.assertEqual(self.life(codex, "ensure", "--side", "codex", "--create")[0], 0)
                rc, out = self.life(claude, "uninstall", "--side", "claude", "--json")
                self.assertEqual(rc, 0, out)
                state = self.room / "state"
                (state / bad).write_bytes(text.encode("utf-8"))
                (state / normal).write_bytes(plain.encode("utf-8"))
                rc, out = self.life(codex, "uninstall", "--side", "codex", "--json")
                self.assertEqual(rc, 0, out)
                self.assertIn(str(state / normal), json.loads(out)["cleared"], "the normal one is taken")
                left = sorted(p.name for p in state.rglob("*") if p.is_file())
                self.assertEqual(left, [bad], "only it stays")
                self.assertEqual((state / bad).read_bytes(), text.encode("utf-8"), "as it was")

    def test_a_stand_in_left_behind_is_swept_at_the_next_chance_never_one_in_use(self):
        claude = self.plugin("a", "claude")
        self.setup_room(claude, "claude")
        temp = self.tmp / "temp"
        left, held, young, other = (temp / f"ai-room-cleaner-{n}" for n in ("left01", "held01", "young1", "notone"))
        for folder in (left, held, young, other):
            folder.mkdir()
            (folder / "plugin_life.py").write_text("x", "utf-8")
            (folder / "python.exe").write_bytes(b"MZ")
        for folder, age in ((left, 999), (held, 999), (young, 0)):
            (folder / "stand-in.json").write_text(json.dumps({"made": "x", "time": time.time() - age, "by": 1,
                                                              "template": False}), "utf-8")
        older = temp / "ai-room-cleaner-older1"  # an older build's: no marker, its plugin_life.py
        older.mkdir()
        (older / "plugin_life.py").write_text('STAND_IN = "ai-room-cleaner-"\n', "utf-8")
        os.utime(older, (time.time() - 999, time.time() - 999))
        with open(held / "running", "w"):  # its program still runs from it
            rc, out = self.life(claude, "status", "--side", "claude", "--json")
            self.assertEqual(rc, 0, out)
        self.assertEqual(self.stand_ins(), ["ai-room-cleaner-held01", "ai-room-cleaner-notone", "ai-room-cleaner-young1"])
        self.assertEqual(sorted(p.name for p in held.iterdir()), ["plugin_life.py", "python.exe", "running", "stand-in.json"],
                         "one in use stays whole")
        rc, out = self.life(claude, "status", "--side", "claude", "--json")
        self.assertEqual(self.stand_ins(), ["ai-room-cleaner-notone", "ai-room-cleaner-young1"], "its next chance")

    # -------------------------------------------------------------- NO WINDOW (REMOVAL 15)

    # The test run of 92c9e73 (12-10): a Windows Terminal window "ping -n 3 127.0.0.1" kept showing on
    # the owner's screen. The stand-in's deleter (cmd) was started with DETACHED_PROCESS, beside which
    # Windows ignores CREATE_NO_WINDOW: cmd had no console, and each ping it ran got a new one, shown.
    NO_WINDOW, NEW_GROUP, DETACHED, BREAKAWAY = 0x08000000, 0x00000200, 0x00000008, 0x01000000

    def started_flags(self, root, call, refuse_breakaway=False):
        """The creationflags of each start `call` makes (Python with plugin_life imported as p),
        subprocess.Popen stood in for: nothing starts. refuse_breakaway: the job refuses breaking away."""
        code = "\n".join([
            "import sys, json, subprocess; sys.path.insert(0, sys.argv[1]); import plugin_life as p",
            "flags = []",
            "class Child: pid = 1",
            "def popen(argv, **kw):",
            "    flags.append(kw.get('creationflags', 0))",
            f"    if {refuse_breakaway} and flags[-1] & {self.BREAKAWAY}:",
            "        raise PermissionError(5, 'Access is denied')",
            "    return Child()",
            "subprocess.Popen = popen",
            call,
            "print(json.dumps(flags))"])
        r = subprocess.run([PY, "-I", "-B", "-c", code, str(root / "lib")], capture_output=True, text=True,
                           encoding="utf-8", env=self.env, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout.strip().splitlines()[-1])

    def assert_no_window(self, flags):
        """Each start: a console with no window (what it starts shares it), a group of its own, never
        DETACHED_PROCESS."""
        self.assertTrue(flags)
        for f in flags:
            self.assertEqual((bool(f & self.NO_WINDOW), bool(f & self.NEW_GROUP), bool(f & self.DETACHED)),
                             (True, True, False), hex(f))

    @unittest.skipUnless(os.name == "nt", "Windows' creation flags")
    def test_start_apart_gives_a_console_with_no_window_never_none(self):
        """start_apart (the later tries, THE FINISH, the stand-in's deleter): out of the caller's job when
        it may, else as it is; a console with no window either way."""
        claude = self.plugin("a", "claude")
        flags = self.started_flags(claude, "p.start_apart(['x'])")
        self.assertEqual(flags, [self.NO_WINDOW | self.NEW_GROUP | self.BREAKAWAY])
        refused = self.started_flags(claude, "p.start_apart(['x'])", refuse_breakaway=True)
        self.assertEqual(refused, [self.NO_WINDOW | self.NEW_GROUP | self.BREAKAWAY, self.NO_WINDOW | self.NEW_GROUP],
                         "a job that does not allow breaking away: started all the same")
        self.assert_no_window(flags + refused)

    @unittest.skipUnless(os.name == "nt", "Windows' creation flags")
    def test_the_cleaner_starts_with_a_console_with_no_window(self):
        claude = self.plugin("a", "claude")
        self.setup_room(claude, "claude")
        flags = self.started_flags(claude, "assert p.start_cleanup('claude', 1)")
        self.assertEqual(flags, [self.NO_WINDOW | self.NEW_GROUP])
        self.assert_no_window(flags)

    def test_every_program_we_start_or_run_shows_no_window(self):
        """In the programs of ours, every call that starts a program passes creationflags with the
        no-window value (NO_WINDOW, APART, CREATE_NO_WINDOW) and never DETACHED_PROCESS; the only ones
        without are the token window's launch and the non-Windows branches (start_new_session)."""
        problems = [f"{name}:{line}: {text}" for name in NO_WINDOW_FILES
                    for line, text in starts_with_a_window((REPO / name).read_text("utf-8"), name)]
        self.assertEqual(problems, [], "a program started so can show a window (NO WINDOW in plugin_life.py)")
        # The checker itself: a new bare call, or one detached, is caught; the named exceptions are not.
        caught = starts_with_a_window("\n".join([
            "import subprocess",
            "def a(x):",
            "    subprocess.run(x, capture_output=True)",
            "    subprocess.Popen(x, creationflags=DETACHED_PROCESS | CREATE_NO_WINDOW)",
            "    spawn(x, creationflags=0x00000008)",
            "    ps.spawn(x)",
            "    subprocess.check_output(x)",
            "    os.system('x')",
            "    subprocess.run(x, creationflags=NO_WINDOW)",
            "    subprocess.Popen(x, start_new_session=True)",
            "def launch(x):",
            "    spawn(x, creationflags=CREATE_NEW_CONSOLE)"]), "plugin/plugin_setup.py")
        self.assertEqual([line for line, _ in caught], [3, 4, 5, 6, 7, 8])
        r = subprocess.run([PY, "-I", "-B", "-c", "import sys; sys.path.insert(0, sys.argv[1]); import plugin_life as p; "
                            "print(p.NO_WINDOW, p.APART)", str(REPO / "plugin")],
                           capture_output=True, text=True, env=self.env, timeout=60)
        want = [self.NO_WINDOW, self.NO_WINDOW | self.NEW_GROUP] if os.name == "nt" else [0, 0]
        self.assertEqual([int(n) for n in r.stdout.split()], want, r.stderr)

    @unittest.skipUnless(os.name == "nt", "Windows' consoles")
    def test_a_program_started_apart_and_what_it_runs_show_no_window(self):
        """For real: start_apart starts cmd, which runs ping and then a small Python that says which
        processes share its console and whether that console has a window that shows. It shares cmd's
        (cmd had a console, so ping did not get a new one either) and none shows. Only the fixed way is
        run here: the broken one would show a window on the screen."""
        claude = self.plugin("a", "claude")
        out, probe = self.tmp / "console.json", self.tmp / "probe.py"
        probe.write_text("\n".join([
            "import ctypes, json, os, sys",
            "k = ctypes.windll.kernel32",
            "k.GetConsoleWindow.restype = ctypes.c_void_p",
            "pids = (ctypes.c_uint * 16)()",
            "n = k.GetConsoleProcessList(pids, 16)",
            "w = k.GetConsoleWindow()",
            "shown = bool(w) and bool(ctypes.windll.user32.IsWindowVisible(ctypes.c_void_p(w)))",
            "with open(sys.argv[1] + '.part', 'w') as f:",
            "    json.dump({'console': list(pids)[:n], 'shown': shown}, f)",
            "os.replace(sys.argv[1] + '.part', sys.argv[1])"]), "utf-8")
        shell = os.environ.get("ComSpec") or str(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "cmd.exe")
        line = f'"{shell}" /d /s /c "ping -n 2 127.0.0.1 >nul & "{PY}" -I "{probe}" "{out}""'
        code = ("import sys; sys.path.insert(0, sys.argv[1]); import plugin_life as p; "
                "c = p.start_apart(sys.argv[2], cwd=sys.argv[3]); print(c.pid if c else 0)")
        r = subprocess.run([PY, "-I", "-B", "-c", code, str(claude / "lib"), line, str(self.tmp)],
                           capture_output=True, text=True, encoding="utf-8", env=self.env, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        cmd = int(r.stdout.strip())
        self.assertNotEqual(cmd, 0, "started")
        deadline = time.time() + 30
        while not out.is_file() and time.time() < deadline:
            time.sleep(0.2)
        got = json.loads(out.read_text("utf-8"))
        self.assertIn(cmd, got["console"], "what cmd ran shares cmd's console: cmd had one (no new console)")
        self.assertFalse(got["shown"], "and that console shows no window")


# NO WINDOW: the programs of ours whose calls that start a program are checked, and what may stand there.
NO_WINDOW_FILES = ("plugin/plugin_life.py", "plugin/plugin_setup.py", "core/ai_room.py",
                   "manager/ai_room_manager.py", "codex/ai_room_codex.py")
STARTS = {"run", "Popen", "call", "check_call", "check_output"}
HIDDEN = re.compile(r"\b(NO_WINDOW|APART|CREATE_NO_WINDOW)\b")
SHOWN = re.compile(r"DETACHED|\b0x0*8\b")


def starts_with_a_window(text, name):
    """The calls in a program's source that start a program and may show a window: [(line, source)].
    A start is subprocess.run/Popen/call/check_call/check_output, spawn (plugin_setup's), os.system,
    os.popen and os.spawn*. Each must pass creationflags naming the no-window value and nothing
    detached; but for the token window's launch in plugin_setup.py (pythonw draws its own window; its
    console fallback is meant to be seen) and the non-Windows branches (start_new_session=True)."""
    import ast
    tree = ast.parse(text)
    parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}

    def within(node):
        while node in parents:
            node = parents[node]
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                return node.name
        return None

    def kind(call):
        f = call.func
        if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name):
            if f.value.id == "subprocess" and f.attr in STARTS:
                return "start"
            if f.value.id == "os" and (f.attr in ("system", "popen") or f.attr.startswith("spawn")):
                return "never"  # no creation flags at all
        attr = f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else ""
        return "start" if attr in ("spawn", "Popen", "check_output") else None

    found = []
    for call in (n for n in ast.walk(tree) if isinstance(n, ast.Call)):
        what = kind(call)
        if what is None:
            continue
        kw = {k.arg: k.value for k in call.keywords if k.arg}
        if what == "start" and (name.endswith("plugin_setup.py") and within(call) == "launch"
                                or (isinstance(kw.get("start_new_session"), ast.Constant)
                                    and kw["start_new_session"].value is True)):
            continue
        flags = ast.unparse(kw["creationflags"]) if "creationflags" in kw else ""
        if what == "never" or not HIDDEN.search(flags) or SHOWN.search(flags):
            found.append((call.lineno, ast.unparse(call)[:120]))
    return sorted(found)


if __name__ == "__main__":
    unittest.main()
