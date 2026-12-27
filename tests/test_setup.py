"""Tests for the setup steps (plugin/plugin_setup.py), run from plugins built into a temporary folder.

AI_ROOM_HOME, the apps' settings folders, APPDATA and USERPROFILE all point into a temporary folder:
nothing on this computer is read or touched, and nothing goes to Discord.

    python -m unittest tests.test_setup -v
"""
import contextlib
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))
import build_plugins  # noqa: E402

PY = sys.executable
KEYS = {"step", "state", "say", "facts", "action"}
STATES = {"done", "todo", "waiting", "stuck", "blocked"}
CJK = re.compile(r"[一-鿿]")
# Shaped like a real bot token (bot ID in base64, a time part, an HMAC part), so a leak scan means something.
FAKE_TOKEN = "MTQwMDAwMDAwMDAwMDAwMDAx" + ".GhT3xQ." + "q8Vd0bLmZr4TnWy7KpXe2sJcAo9uHf1iNg6DvBtE"
FAKE_TOKEN2 = "MTQwMDAwMDAwMDAwMDAwMDAy" + ".Hk4ZyR." + "w3Nc7pLdQx2VbTm9KsYe5rJgAf8uHo1iZn6DtCvE"  # another Bot
FAKE_TOKEN3 = "MTQwMDAwMDAwMDAwMDAwMDAx" + ".Jm5WaS." + "e7Rt2yUiOp4AsDf6GhJk8LzXc1VbNm3QwErTy9Ui"  # the same Bot, reset
FAKE_BOT = "140000000000000001"  # the Bot FAKE_TOKEN is of (its first part, read back from base64)
# FAKE_TOKEN kept as setup's window keeps it (encrypted for this Windows user); prints its file's SHA-256.
# `status` counts step 4 only while the kept token reads back as the Bot on record.
KEEP_TOKEN = f"ps.core().write_token(ps.token_path('claude'), {FAKE_TOKEN!r}); print(ps.snapshot('claude')[1])"


def tree_hash(folder):
    h = hashlib.sha256()
    for p in sorted(Path(folder).rglob("*")):
        h.update(p.relative_to(folder).as_posix().encode())
        if p.is_file():
            h.update(p.read_bytes())
    return h.hexdigest()


def hold_open(path):
    """Another program (an editor) has the file open: it can be read, but not replaced or removed
    until closed (Windows: no FILE_SHARE_DELETE). Returns something with close()."""
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateFileW.restype = wintypes.HANDLE
    k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                                wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    handle = k32.CreateFileW(str(path), 0x80000000, 0x1, None, 3, 0x80, None)  # read; others may read
    if handle in (None, wintypes.HANDLE(-1).value):
        raise OSError(ctypes.get_last_error(), "could not open", str(path))

    class Held:
        def close(self):
            k32.CloseHandle(wintypes.HANDLE(handle))
    return Held()


@contextlib.contextmanager
def held_whole(path):
    """Another program has the file open and lets nobody read it meanwhile."""
    import msvcrt
    f, size = open(path, "r+b"), os.path.getsize(path)
    msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, size)
    try:
        yield
    finally:
        f.seek(0)
        msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, size)
        f.close()


def hold_lock(path):
    """Take the one-byte lock the programs use, from this process."""
    path.parent.mkdir(parents=True, exist_ok=True)
    f = open(path, "a+")
    if os.name == "nt":
        import msvcrt
        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    return f


class Setup(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="airoom-setup-"))
        self.room = self.tmp / "room"
        self.env = dict(os.environ, AI_ROOM_HOME=str(self.room), PYTHONIOENCODING="utf-8",
                        CLAUDE_CONFIG_DIR=str(self.tmp / "claude-home"), CLAUDE_HOME=str(self.tmp / "claude-home"),
                        CODEX_HOME=str(self.tmp / "codex-home"),
                        APPDATA=str(self.tmp / "appdata"), USERPROFILE=str(self.tmp / "home"),
                        HOME=str(self.tmp / "home"))
        self.env.pop("CODEX_THREAD_ID", None)
        self.env.pop("AI_ROOM_HOOK", None)
        # Never this computer's desktop app (its own command line) or temp folder (THE STAND-IN).
        self.env.update(LOCALAPPDATA=str(self.tmp / "localappdata"), TEMP=str(self.tmp / "temp"),
                        TMP=str(self.tmp / "temp"))
        (self.tmp / "temp").mkdir(exist_ok=True)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    # -------------------------------------------------------------- helpers

    def plugin(self, side, tag="a", **overrides):
        build_plugins.build(self.tmp / tag, sides=(side,), **overrides)
        return self.tmp / tag / side

    def setup(self, root, *args):
        """Run plugin_setup.py; return (exit code, its one JSON answer)."""
        r = subprocess.run([PY, "-I", "-B", str(root / "lib" / "plugin_setup.py"), *args],
                           capture_output=True, text=True, encoding="utf-8", env=self.env, timeout=120)
        self.assertEqual(r.stderr, "", r.stderr)
        lines = r.stdout.splitlines()
        self.assertEqual(len(lines), 1, f"one JSON line and nothing else: {r.stdout!r}")
        out = json.loads(lines[0])
        self.assert_shape(out)
        return r.returncode, out

    def code(self, root, text):
        """Python run with the plugin's lib folder first on the path (plugin_setup imported as ps)."""
        prog = "import sys, json; sys.path.insert(0, sys.argv[1]); import plugin_setup as ps, plugin_life as pl\n" + text
        r = subprocess.run([PY, "-I", "-B", "-c", prog, str(root / "lib")], capture_output=True, text=True,
                           encoding="utf-8", env=self.env, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def assert_shape(self, out):
        self.assertEqual(set(out), KEYS, out)
        self.assertIn(out["state"], STATES)
        self.assertIsInstance(out["say"], str)
        self.assertTrue(CJK.search(out["say"]), "say is for the owner, in Chinese")
        self.assertIsInstance(out["facts"], dict)
        if out["action"] is not None:
            self.assertEqual(set(out["action"]), {"id", "label", "args"})
            self.assertTrue(all(isinstance(a, str) for a in out["action"]["args"]))
            self.assertTrue(CJK.search(out["action"]["label"]))

    def progress(self, side="claude"):
        path = self.room / "state" / f"setup-{side}.json"
        data = path.read_bytes()
        self.assertNotIn(b"\r\n", data)
        return json.loads(data)

    def rec(self):
        return json.loads((self.room / "plugins.json").read_text("utf-8"))

    # -------------------------------------------------------------- tests

    def test_build_puts_the_setup_steps_in_both_plugins(self):
        src = (REPO / "plugin" / "plugin_setup.py").read_bytes()
        self.assertNotIn(b"\r\n", src)
        for side in ("claude", "codex"):
            lib = REPO / "plugins" / side / "lib"
            self.assertEqual((lib / "plugin_setup.py").read_bytes(), src, side)
            files = json.loads((lib / "bundle.json").read_text("utf-8"))["files"]
            self.assertEqual(files["plugin_setup.py"], hashlib.sha256(src).hexdigest())

    def test_first_computer_todo_then_begin_then_done(self):
        root = self.plugin("claude")
        before = tree_hash(root)
        rc, out = self.setup(root, "check", "--step", "1")
        self.assertEqual((rc, out["step"], out["state"]), (0, 1, "todo"), out)
        self.assertEqual(out["action"]["args"], ["do", "begin", "--side", "claude"])
        f = out["facts"]
        self.assertEqual((f["side"], f["flow"], f["next_step"]), ("claude", "first", 2))
        self.assertTrue(f["python"]["ok"])
        self.assertEqual(f["legacy"]["ids"], [])
        self.assertEqual(f["shared"], {"room": str(self.room), "exists": False, "config": False})
        self.assertFalse(self.room.exists(), "a check writes nothing")

        rc, out = self.setup(root, *out["action"]["args"])
        self.assertEqual((rc, out["state"]), (0, "done"), out)
        self.assertIn("伺服器", out["say"])
        self.assertIn("claude", self.rec()["sides"])
        for name in ("ai_room.py", "ai_room_check.py", "plugin_life.py", "python.txt"):
            self.assertTrue((self.room / name).is_file(), name)
        self.assertFalse((self.room / "config.json").exists(), "config.json is written at step 6, not here")
        self.assertFalse((self.room / "plugin_setup.py").exists(), "setup runs from the plugin only")
        prog = self.progress()
        self.assertEqual(set(prog), {"begun"})

        rc, again = self.setup(root, "check", "--step", "1")
        self.assertEqual((rc, again["state"], again["action"]), (0, "done", None))
        self.assertTrue(again["facts"]["this_side"]["on_record"])
        self.assertEqual(tree_hash(root), before, "the plugin's own folder is never written")

    def test_status_says_where_setup_stands_from_the_files_alone(self):
        root = self.plugin("claude")
        sid = "0f6b7a52-1d2c-4e8f-9a3b-5c6d7e8f9a0b"
        state = self.room / "state"

        def status(*more):
            rc, out = self.setup(root, "status", *more)
            self.assertEqual(rc, 0, out)
            return out

        out = status("--session", sid)
        self.assertEqual((out["step"], out["state"], out["action"]), (1, "todo", None), out)
        f = out["facts"]
        self.assertEqual((f["finished"], f["step"], f["flow"]), (False, 1, "first"))
        self.assertEqual(f["checks"][0], ["check", "--step", "1", "--side", "claude"])
        self.assertEqual([c[2] for c in f["checks"]], ["1", "2", "4", "5", "6", "7", "8"])
        self.assertIn(str(self.room / "claude-bot.dpapi"), f["token_files"])
        self.assertFalse(self.room.exists(), "status writes nothing")

        self.setup(root, "do", "begin")
        before = {p: p.read_bytes() for p in self.room.rglob("*") if p.is_file()}
        self.assertEqual(status()["step"], 2)
        marks = [({"guild": "100000000000000001"}, None, 4),
                 ({}, {"ok": True}, 5),
                 ({"channel": "100000000000000002", "roster": "100000000000000003", "notice": "100000000000000004"}, None, 6),
                 ({"config_written": True}, None, 7)]
        for more, token, step in marks:
            self.code(root, f"ps.save_progress('claude', {{**ps.load_progress('claude'), **{more!r}}})")
            if token:  # the record counts only with the token file it was written for, read back as its Bot's
                sealed = self.code(root, KEEP_TOKEN).strip()
                (state / "setup-token-claude.json").write_text(json.dumps(token), "utf-8")
                self.assertEqual(status()["step"], 4, "a record without the file's SHA-256 is no record")
                token = {**token, "sealed": sealed, "bot_id": FAKE_BOT}
                (state / "setup-token-claude.json").write_text(json.dumps(token), "utf-8")
            self.assertEqual(status()["step"], step, more)
        self.assertEqual(status()["facts"]["checks"], [["check", "--step", "8", "--side", "claude"]],
                         "without this conversation's ID the step 7 check is left out")
        self.assertEqual(status("--session", sid)["facts"]["checks"][0],
                         ["check", "--step", "7", "--side", "claude", "--session", sid])
        self.code(root, "ps.save_progress('claude', {**ps.load_progress('claude'), 'session': sys.argv[2], 'label': 'c1'})"
                  .replace("sys.argv[2]", repr(sid)))
        self.assertEqual(status()["step"], 8)
        self.code(root, "ps.save_progress('claude', {**ps.load_progress('claude'), 'wake_ok': True})")
        out = status("--session", sid)
        self.assertEqual((out["step"], out["state"], out["facts"]["finished"], out["facts"]["checks"]),
                         (None, "done", True, []), out)
        after = {p: p.read_bytes() for p in self.room.rglob("*") if p.is_file() and p.name != "setup-claude.json"
                 and p.name not in ("setup-token-claude.json", "claude-bot.dpapi")}
        self.assertEqual(after, {p: b for p, b in before.items() if p.name != "setup-claude.json"},
                         "status writes nothing")

        rc, out = self.setup(root, "status", "--session", "not-a-session")
        self.assertEqual((rc, out["state"]), (2, "stuck"))

    def test_status_on_the_second_flow_walks_its_own_steps(self):
        root = self.plugin("claude")
        self.room.mkdir(parents=True)
        (self.room / "config.json").write_text(json.dumps({"machine": "TEST", "guild": "100000000000000001"}), "utf-8")
        self.setup(root, "do", "begin")
        rc, out = self.setup(root, "status")
        self.assertEqual((out["step"], out["facts"]["flow"]), (4, "second"), out)
        self.assertEqual(out["facts"]["checks"], [["check", "--step", "4", "--side", "claude"],
                                                  ["check", "--flow", "second", "--side", "claude"],
                                                  ["check", "--step", "8", "--side", "claude"]])
        sealed = self.code(root, KEEP_TOKEN).strip()
        (self.room / "state" / "setup-token-claude.json").write_text(json.dumps(
            {"ok": True, "sealed": sealed, "bot_id": FAKE_BOT}), "utf-8")
        self.assertEqual(self.setup(root, "status")[1]["step"], 6)
        self.code(root, "ps.save_progress('claude', {**ps.load_progress('claude'), 'joined': True})")
        self.assertEqual(self.setup(root, "status")[1]["step"], 7)

    def test_a_shared_folder_already_set_up_is_the_second_flow(self):
        claude, codex = self.plugin("claude"), self.plugin("codex")
        self.room.mkdir(parents=True)
        (self.room / "config.json").write_text(json.dumps({"machine": "TEST", "guild": "100000000000000001"}), "utf-8")
        rc, out = self.setup(claude, "do", "begin")
        self.assertEqual((rc, out["state"]), (0, "done"), out)
        self.assertEqual((out["facts"]["flow"], out["facts"]["next_step"]), ("second", 3))
        self.assertIn("沿用", out["say"])
        self.assertEqual(json.loads((self.room / "config.json").read_text("utf-8"))["guild"], "100000000000000001")

        rc, out = self.setup(codex, "check", "--step", "1")
        self.assertEqual((rc, out["state"], out["facts"]["flow"]), (0, "todo", "second"), out)
        self.assertEqual(out["facts"]["other_side"]["via"], "plugin")
        self.assertIn("Claude 那一邊", out["say"])

    def test_the_side_that_wrote_config_stays_on_the_first_flow(self):
        root = self.plugin("claude")
        self.room.mkdir(parents=True)
        (self.room / "config.json").write_text("{}", "utf-8")
        (self.room / "state").mkdir()
        (self.room / "state" / "setup-claude.json").write_text(json.dumps({"config_written": True}), "utf-8")
        rc, out = self.setup(root, "check", "--step", "1")
        self.assertEqual(out["facts"]["flow"], "first", out)

    def test_the_old_way_blocks_until_the_owner_answers(self):
        root = self.plugin("claude")
        skill = self.tmp / "claude-home" / "skills" / "discord-ai-room"
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text("old", "utf-8")
        rc, out = self.setup(root, "check", "--step", "1")
        self.assertEqual((rc, out["state"]), (1, "blocked"), out)
        self.assertEqual(out["facts"]["legacy"]["ids"], ["skill"])
        self.assertIn("舊裝法", out["say"])
        self.assertEqual(out["action"]["args"], ["do", "begin", "--side", "claude", "--handover"])

        rc, out = self.setup(root, "do", "begin")
        self.assertEqual((rc, out["state"]), (1, "blocked"), "no answer, nothing done")
        self.assertFalse((self.room / "plugins.json").exists())
        self.assertFalse((self.room / "state" / "setup-claude.json").exists())

        rc, out = self.setup(root, "do", "begin", "--handover")
        self.assertEqual((rc, out["state"]), (0, "done"), out)
        self.assertEqual(self.progress()["legacy_answer"], ["skill"])
        self.assertTrue((skill / "SKILL.md").is_file(), "nothing of the old way is taken at step 1")

        # Something more of the old way turns up: asked again.
        (self.room / "installed.json").write_text(json.dumps({"sides": {"claude": {"version": "1.9.10"}}}), "utf-8")
        rc, out = self.setup(root, "check", "--step", "1")
        self.assertEqual((out["state"], out["facts"]["legacy"]["ids"]), ("blocked", ["record", "skill"]), out)

    def test_not_done_until_the_hooks_python_is_written_down(self):
        root = self.plugin("claude")
        self.assertEqual(self.setup(root, "do", "begin")[1]["state"], "done")
        (self.room / "python.txt").unlink()
        rc, out = self.setup(root, "check", "--step", "1")
        self.assertEqual((out["state"], out["action"]["id"]), ("todo", "begin"), out)
        self.assertEqual(self.setup(root, "do", "begin")[1]["state"], "done")
        self.assertTrue((self.room / "python.txt").is_file())

    def test_stuck_when_the_plugin_cannot_use_the_core(self):
        old = self.plugin("claude", "old")
        self.setup(old, "do", "begin")
        new = self.plugin("claude", "new", version="9.0.0", needs={"claude": [7, 7]})
        rc, out = self.setup(new, "do", "begin")
        self.assertEqual((rc, out["state"]), (1, "stuck"), out)
        self.assertIn("介面", out["say"])
        self.assertEqual(out["action"]["id"], "begin")
        self.assertEqual(set(self.progress()), {"begun"}, "kept from the first, good begin only")
        rc, out = self.setup(new, "check", "--step", "1")
        self.assertEqual((rc, out["state"]), (1, "stuck"), out)
        self.assertTrue(out["facts"]["this_side"]["blocked"])
        self.assertTrue(out["facts"]["problem"])

    def test_a_failed_first_begin_keeps_no_progress(self):
        root = self.plugin("claude", needs={"claude": [7, 7]})
        rc, out = self.setup(root, "do", "begin")
        self.assertEqual((rc, out["state"]), (1, "stuck"), out)
        self.assertFalse((self.room / "state" / "setup-claude.json").exists())

    def test_waiting_while_the_other_side_installs(self):
        root = self.plugin("claude")
        lock = hold_lock(self.room / "state" / "install.lock")
        try:
            rc, out = self.setup(root, "do", "begin", "--wait", "0.3")
        finally:
            lock.close()
        self.assertEqual((rc, out["state"]), (0, "waiting"), out)
        self.assertEqual(out["action"]["id"], "begin")
        self.assertFalse((self.room / "plugins.json").exists())
        self.assertFalse((self.room / "state" / "setup-claude.json").exists(), "nothing to keep yet")
        rc, out = self.setup(root, "do", "begin")
        self.assertEqual(out["state"], "done", out)

    def test_the_owners_answer_holds_while_waiting(self):
        root = self.plugin("claude")
        skill = self.tmp / "claude-home" / "skills" / "discord-ai-room"
        skill.mkdir(parents=True)
        lock = hold_lock(self.room / "state" / "install.lock")
        try:
            rc, out = self.setup(root, "do", "begin", "--handover", "--wait", "0.3")
        finally:
            lock.close()
        self.assertEqual(out["state"], "waiting", out)
        self.assertEqual(self.progress(), {"legacy_answer": ["skill"]})
        rc, out = self.setup(root, "do", "begin")
        self.assertEqual(out["state"], "done", "not asked again")

    def test_python_too_old_is_stuck(self):
        root = self.plugin("claude")
        out = json.loads(self.code(root, "ps.MIN_PYTHON = (99, 0); print(json.dumps(ps.check_step1('claude')))"))
        self.assertEqual(out["state"], "stuck")
        self.assertIn("3.9", out["say"])
        out = json.loads(self.code(root, "ps.MIN_PYTHON = (99, 0); print(json.dumps(ps.do_begin('claude')))"))
        self.assertEqual(out["state"], "stuck")
        self.assertFalse((self.room / "plugins.json").exists())

    def test_codex_plugin_has_the_same_steps(self):
        root = self.plugin("codex")
        rc, out = self.setup(root, "check", "--step", "1")
        self.assertEqual((out["state"], out["facts"]["side"]), ("todo", "codex"), out)
        rc, out = self.setup(root, "do", "begin")
        self.assertEqual((rc, out["state"]), (0, "done"), out)
        self.assertIn("codex", self.rec()["sides"])

    def test_bad_use_still_answers_one_json(self):
        root = self.plugin("claude")
        for args in ([], ["check"], ["check", "--step", "99"], ["check", "--step", "1", "--side", "codex"],
                     ["do", "nothing"]):
            rc, out = self.setup(root, *args)
            self.assertEqual((rc, out["state"], out["step"]), (2, "stuck", None), args)
            self.assertTrue(out["facts"]["usage"])
        self.assertFalse(self.room.exists())

    def test_progress_keeps_ids_and_short_words_only(self):
        root = self.plugin("claude")
        bad = [FAKE_TOKEN, {"note": "token " + FAKE_TOKEN}, str(self.tmp / "x"), "x" * 41, ["ok", 1.5],
               {"token": b"x".hex() + FAKE_TOKEN}]
        out = self.code(root, "\n".join([
            "for v in json.loads(sys.argv[2]):",
            "    try: ps.save_progress('claude', {'v': v}); print('kept')",
            "    except ValueError as e: print('refused', 'MTQw' in str(e))",
            "ps.save_progress('claude', {'guild': '100000000000000001', 'legacy_answer': ['skill'],",
            "                            'begun': pl.now(), 'config_written': True, 'owner': '名牌甲'})",
            "print('ok')",
            "import re; ps.SAFE_TEXT = re.compile('.*')  # the token rule alone, should the length rule change",
            "try: ps.save_progress('claude', {'v': " + repr(FAKE_TOKEN) + "}); print('kept')",
            "except ValueError: print('refused')"]).replace("sys.argv[2]", repr(json.dumps(bad))))
        self.assertEqual(out.split(), ["refused", "False"] * len(bad) + ["ok", "refused"])
        prog = self.progress()
        self.assertEqual(prog["guild"], "100000000000000001")
        for path in self.room.rglob("*"):
            if path.is_file():
                self.assertNotIn(FAKE_TOKEN.encode(), path.read_bytes(), path)

    # -------------------------------------------------------------- taking a side away after setup

    def fake_setup(self, root, side="claude"):
        """What the later steps leave behind: progress files, the token, the Bot in sides.json and allow.json."""
        self.assertEqual(self.setup(root, "do", "begin")[1]["state"], "done")
        token = self.room / f"{side}-bot.dpapi"
        if os.name == "nt":
            self.code(root, "import ai_room as core; core.write_token(sys.argv[2], sys.argv[3])"
                      .replace("sys.argv[2]", repr(str(token))).replace("sys.argv[3]", repr(FAKE_TOKEN)))
        else:
            token.write_bytes(b"\1\0\0\0sealed")
        self.code(root, f"pl.note_side({side!r}, {{'bot_id': '100000000000000011', 'token_file': {str(token)!r}}}); "
                        f"pl.allow_bot({side!r}, '100000000000000011')")
        for name in (f"setup-{side}.json", f"setup-token-{side}.json"):
            (self.room / "state" / name).write_text('{"ok": true}', "utf-8")
        return token

    def life(self, root, *args):
        r = subprocess.run([PY, "-I", "-B", str(root / "lib" / "plugin_life.py"), *args],
                           capture_output=True, text=True, encoding="utf-8", env=self.env, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r.stdout

    def test_uninstall_takes_what_setup_made(self):
        root = self.plugin("claude")
        token = self.fake_setup(root)
        sealed = token.read_bytes()
        (self.room / "sides.json").write_text(json.dumps({"sides": {
            "claude": json.loads((self.room / "sides.json").read_text("utf-8"))["sides"]["claude"],
            "codex": {"bot_id": "100000000000000012"}}}), "utf-8")
        (self.room / "codex-bot.dpapi").write_bytes(b"theirs")

        dry = json.loads(self.life(root, "uninstall", "--side", "claude", "--dry-run", "--json"))
        self.assertEqual(dry["token_moved"], [[str(token), None]])
        self.assertEqual(dry["sides_removed"], "100000000000000011")
        self.assertEqual(dry["tokens_kept"], [], "listed once, as going")
        self.assertTrue(token.is_file() and (self.room / "state" / "setup-claude.json").is_file())
        text = self.life(root, "uninstall", "--side", "claude", "--dry-run")
        self.assertIn("trash", text)
        self.assertIn("sides.json", text)

        rep = json.loads(self.life(root, "uninstall", "--side", "claude", "--json"))
        self.assertFalse(token.exists())
        (src, dest), = rep["token_moved"]
        self.assertEqual(src, str(token))
        self.assertEqual(Path(dest).parent.parent, self.room / "trash")
        self.assertEqual(Path(dest).read_bytes(), sealed, "moved as it was, not deleted")
        left = json.loads((self.room / "sides.json").read_text("utf-8"))["sides"]
        self.assertEqual(left, {"codex": {"bot_id": "100000000000000012"}}, "only this side's entry goes")
        self.assertEqual((self.room / "codex-bot.dpapi").read_bytes(), b"theirs")
        # The last side (the other one only named in sides.json): state/ went with the last leftovers.
        self.assertFalse((self.room / "state").exists(), rep.get("cleared"))
        self.assertIn(str(self.room / "state"), rep["cleared"])
        self.assertFalse((self.room / "allow.json").exists())
        for path in self.room.rglob("*"):
            if path.is_file():
                self.assertNotIn(FAKE_TOKEN.encode(), path.read_bytes(), path)

    def test_the_last_side_leaves_only_the_owners_files_and_trash(self):
        root = self.plugin("claude")
        token = self.fake_setup(root)
        (self.room / "config.json").write_text(json.dumps({"machine": "TEST"}), "utf-8")
        rep = json.loads(self.life(root, "uninstall", "--side", "claude", "--json"))
        self.assertTrue(rep["core_removed"], rep)
        self.assertEqual(sorted(p.name for p in self.room.iterdir()), ["config.json", "trash"])
        state = self.room / "state"
        self.assertEqual(rep["cleared"], [str(state / "removed-claude.json"), str(state / "install.lock"), str(state)],
                         "the last side, nothing waiting: its lock and note, then state/, deleted directly")
        moved = list((self.room / "trash").rglob(f"claude-{token.name}"))
        self.assertEqual(len(moved), 1)
        self.assertEqual(rep["tokens_kept"], [])

    def test_a_token_already_in_trash_today_is_not_overwritten(self):
        root = self.plugin("claude")
        token = self.fake_setup(root)
        day = json.loads(self.life(root, "uninstall", "--side", "claude", "--json"))["token_moved"][0][1]
        first = Path(day).read_bytes()
        token = self.fake_setup(root)
        self.life(root, "uninstall", "--side", "claude", "--json")
        found = sorted((self.room / "trash").rglob("*claude-bot.dpapi"))
        self.assertEqual(len(found), 2, found)
        self.assertEqual(Path(day).read_bytes(), first)
        self.assertFalse(token.exists())

    def test_the_cleaner_moves_the_setup_token_and_the_owners_one(self):
        root = self.plugin("claude")
        token = self.fake_setup(root)
        own = self.tmp / "own.env"
        own.write_bytes(f"DISCORD_BOT_TOKEN={FAKE_TOKEN}\n".encode())
        (self.room / "config.json").write_text(json.dumps(
            {"machine": "TEST", "sides": {"claude": {"token_file": str(own)}}}), "utf-8")
        home = self.tmp / "claude-home" / "plugins"
        home.mkdir(parents=True)
        (home / "installed_plugins.json").write_text(json.dumps({"version": 2, "plugins": {}}), "utf-8")
        mine = self.rec()["sides"]["claude"]
        (self.room / "state" / "plugin-cleanup-claude.json").write_text(
            json.dumps({"by": 0, "gen": mine["gen"], "app_home": mine["app_home"]}), "utf-8")
        self.life(root, "cleanup", "--side", "claude")
        report = json.loads(next((self.room / "trash").rglob("removed-claude-*.json")).read_text("utf-8"))
        self.assertEqual(sorted(Path(s).name for s, _ in report["token_moved"]), ["claude-bot.dpapi", "own.env"])
        self.assertFalse(token.exists() or own.exists())
        self.assertEqual(report["tokens_kept"], [])

    def test_a_token_sides_json_names_elsewhere_goes_too(self):
        root = self.plugin("claude")
        self.fake_setup(root)
        other = self.room / "state-kept" / "claude-token.dpapi"
        other.parent.mkdir()
        other.write_bytes(b"\1\0\0\0sealed")
        self.code(root, f"pl.note_side('claude', {{'bot_id': '100000000000000011', 'token_file': {str(other)!r}}})")
        rep = json.loads(self.life(root, "uninstall", "--side", "claude", "--json"))
        self.assertEqual(sorted(Path(s).name for s, _ in rep["token_moved"]), ["claude-bot.dpapi", "claude-token.dpapi"])
        self.assertFalse(other.exists())

    def test_the_bot_in_sides_json_is_the_one_whose_commands_go(self):
        root = self.plugin("claude")
        self.fake_setup(root)
        (self.room / "config.json").write_text(json.dumps({"guild": "100000000000000001"}), "utf-8")
        (self.room / "state" / "commands-claude.json").write_text(json.dumps(
            {"app": "100000000000000011", "guild": "100000000000000001", "ids": {"x": "100000000000000099"}}), "utf-8")
        dry = json.loads(self.life(root, "uninstall", "--side", "claude", "--dry-run", "--json"))
        self.assertIn("斜線指令 /x", dry["discord"]["planned"])

    # -------------------------------------------------------------- step 4: the token window

    def window(self, root, *runs, life=None, windows=True, mode="console", side="claude"):
        """Run the token window (token-prompt) once per run, in one Python, with a stand-in for what
        the owner types and for Discord. A run: {"inputs": [...], "me": [...], "apps": [...]}; an
        input "TOKEN" is the fake token, "UNINSTALL" removes this side first, "NOTE" writes a newer
        removal note first, "HANG" never answers, "SLOWKEEP" is the token, whose write then takes 3 s,
        "FAILWRITE" the token, whose next write fails (PermissionError), "SLOWFAIL" the same once
        「取消」 was pressed (the next input "CANCEL"), so 取消 always comes while it is written.
        Discord's answers: a dict, "401", "429", "offline",
        or {"slow": seconds, "reply": answer}.
        mode: "console" (no tkinter: the console asks), "box" (the box, drawn by tests/fake_tk.py;
        inputs may then be fake_tk's actions), "no-draw" (tkinter there, but it cannot draw),
        "win32" (no tkinter: the Windows box, made by tests/fake_win32.py; inputs may be its actions),
        "win32-fail" (no tkinter, and the Windows box cannot be made). side: whose window (the plugin's own).
        Returns (stdout, stderr, exit code, [[exit code, result file, calls, token kept, check 4, log], ...]).
        Every text and file is scanned for the token first."""
        prog = "\n".join([
            "import sys, json, time, threading; from pathlib import Path",
            "sys.path.insert(0, sys.argv[1]); import plugin_setup as ps, plugin_life as pl, ai_room as core",
            "sys.path.insert(0, sys.argv[2]); import fake_tk, fake_win32",
            "plan = json.loads(sys.stdin.read()); token = plan['token']; state = {}; pressed = threading.Event()",
            "def api(tok, method, path, body=None, files=None):",
            "    state['calls'].append([method, path, tok == token])",
            "    reply = state['me' if path == '/users/@me' else 'apps'].pop(0)",
            "    if isinstance(reply, dict) and 'slow' in reply: time.sleep(reply['slow']); reply = reply['reply']",
            "    if reply == '401': raise RuntimeError('Discord 401: {\"message\": \"401: Unauthorized\", \"code\": 0}')",
            "    if reply == '429': raise core.RateLimited(3.0)",
            "    if reply == 'offline': raise OSError('no route')",
            "    if reply == 'boom': raise KeyError(tok)",
            "    return reply",
            "real_write = core.write_token",
            "def slow_write(*a):",
            "    time.sleep(3.0); return real_write(*a)",
            "def fail_write(*a):",
            "    core.write_token = real_write; raise PermissionError(13, 'in use')",
            "def swap_after(path, tok):  # kept, then at once replaced by the same Bot's reset token (SWAPAFTER)",
            "    core.write_token = real_write; real_write(path, tok); return real_write(path, plan['t3'])",
            "def slow_fail(*a):",
            "    pressed.wait(10); time.sleep(0.3); fail_write(*a)",
            "def secret(prompt):",
            "    if prompt is not None: print(prompt, flush=True)  # the console shows its question",
            "    if not state['inputs']: raise EOFError",
            "    typed = state['inputs'].pop(0)",
            "    if typed == 'UNINSTALL': pl.uninstall(plan['side']); typed = 'TOKEN'",
            "    if typed == 'NOTE': pl.write_json(pl.STATE / ('removed-' + plan['side'] + '.json'), {'when': time.time() + 60}); typed = 'TOKEN'",
            "    if typed == 'HANG': time.sleep(60)",
            "    if typed == 'CANCEL': pressed.set()",
            "    if typed.startswith('FAILREPLACE:'): core.os.replace = failing_replace; typed = typed[12:]",
            "    if typed == 'SLOWKEEP': core.write_token = slow_write; typed = 'TOKEN'",
            "    if typed == 'SWAPAFTER': core.write_token = swap_after; typed = 'TOKEN'",
            "    if typed in ('FAILWRITE', 'SLOWFAIL'): core.write_token = fail_write if typed == 'FAILWRITE' else slow_fail; typed = 'TOKEN'",
            "    return typed.replace('TOKEN2', plan['t2']).replace('TOKEN3', plan['t3']).replace('TOKEN', token)",
            "real_replace = core.os.replace",
            "def failing_replace(src, dst):  # the token file's own replacement fails once (FAILREPLACE)",
            "    if str(dst) != str(ps.token_path(plan['side'])): return real_replace(src, dst)",
            "    core.os.replace = real_replace; raise PermissionError(13, 'in use')",
            "def no_discord(*a, **k): raise AssertionError('removal must not reach Discord here')",
            "core.api, ps.read_secret, ps.set_title, pl.discord_call = api, secret, lambda text: None, no_discord",
            "ps.CLOSE_AFTER_OK = 0; ps.WINDOWS = plan['windows']",
            "fake_tk.owner = fake_win32.owner = lambda: secret(None); fake_tk.fail = plan['mode'] == 'no-draw'",
            "win32 = plan['mode'].startswith('win32'); fake_win32.fail = plan['mode'] == 'win32-fail'",
            "ps.load_tk = (lambda: None) if plan['mode'] == 'console' or win32 else (lambda: fake_tk)",
            "ps.load_win32 = (lambda: fake_win32.Win32()) if win32 else (lambda: None)",
            "if plan['life']: ps.WINDOW_LIFE = plan['life']",
            "for run in plan['runs']:",
            "    state.update(inputs=list(run.get('inputs', [])), me=list(run.get('me', [])), apps=list(run.get('apps', [])), calls=[])",
            "    rc = ps.main(['token-prompt', '--side', plan['side']])",
            "    got = core.read_token_file(ps.token_path(plan['side']))",
            "    kept = got == token or {plan['t2']: '2', plan['t3']: '3'}.get(got, False)  # which one reads back",
            "    check = ps.check_step4(plan['side'])",
            "    log = fake_win32.log if win32 else fake_tk.log",
            "    print('@@' + json.dumps([rc, ps.load_result(plan['side']), state['calls'], kept, check, log]), flush=True)"])
        plan = {"token": FAKE_TOKEN, "t2": FAKE_TOKEN2, "t3": FAKE_TOKEN3, "runs": list(runs), "life": life,
                "windows": windows, "mode": mode, "side": side}
        r = subprocess.run([PY, "-I", "-B", "-c", prog, str(root / "lib"), str(REPO / "tests")], input=json.dumps(plan),
                           capture_output=True, text=True, encoding="utf-8", env=self.env, timeout=120)
        self.assert_no_leak(r.stdout, r.stderr)
        found = [json.loads(line[2:]) for line in r.stdout.splitlines() if line.startswith("@@")]
        return r.stdout, r.stderr, r.returncode, found

    def assert_no_leak(self, *texts):
        """No piece of the token (any 12 characters of its long parts) in any text given, nor in any
        file under the temporary folder (the encrypted token file must not hold it in the clear either)."""
        parts = sorted({p[i:i + 12] for t in (FAKE_TOKEN, FAKE_TOKEN2, FAKE_TOKEN3)
                        for p in t.split(".") if len(p) >= 20 for i in range(len(p) - 11)})
        for text in texts:
            for part in parts:
                self.assertNotIn(part, text)
        for path in self.tmp.rglob("*"):
            if path.is_file():
                try:
                    data = path.read_bytes()
                except PermissionError:
                    if path.suffix == ".lock":
                        continue  # held by this test (a collector stand-in): empty
                    raise
                for part in parts:
                    self.assertNotIn(part.encode(), data, path)
                    self.assertNotIn(part.encode("utf-16-le"), data, path)

    ME = {"id": "140000000000000001", "username": "AI Room Test", "bot": True}
    APP = {"id": "140000000000000001", "bot_public": False, "bot_require_code_grant": False, "flags": 1 << 19,
           "integration_types_config": {"0": {}}}

    def app(self, **change):
        return {**self.APP, **change}

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI")
    def test_the_window_keeps_a_good_token_encrypted_and_says_nothing_of_it(self):
        root = self.plugin("claude")
        self.setup(root, "do", "begin")
        rc, out = self.setup(root, "check", "--step", "4")
        self.assertEqual((rc, out["state"], out["action"]["args"]), (0, "todo", ["do", "token-window", "--side", "claude"]))
        stdout, stderr, code, runs = self.window(root, {"inputs": ["  TOKEN \n"], "me": [self.ME], "apps": [self.APP]})
        (rc, res, calls, kept, _, _), = runs
        self.assertEqual((rc, kept), (0, True), stdout + stderr)
        self.assertEqual(calls, [["GET", "/users/@me", True], ["GET", "/oauth2/applications/@me", True]])
        self.assertEqual({k: res[k] for k in ("ok", "bot_id", "app_id", "flags", "problems", "open")},
                         {"ok": True, "bot_id": "140000000000000001", "app_id": "140000000000000001",
                          "flags": 1 << 19, "problems": [], "open": False})
        self.assertIn("AI Room Test", stdout)
        self.assertNotIn("{", stdout.split("@@")[0], "the window prints no JSON")
        token = self.room / "claude-bot.dpapi"
        self.assertTrue(token.is_file())
        self.assertNotIn(b"\r\n", (self.room / "state" / "setup-token-claude.json").read_bytes())
        rc, out = self.setup(root, "check", "--step", "4")
        self.assertEqual((rc, out["state"], out["facts"]["bot_id"]), (0, "done", "140000000000000001"), out)
        self.assert_no_leak(json.dumps(out, ensure_ascii=False))
        # The older content flag counts as on too (guess: either bit).
        stdout, stderr, code, runs = self.window(root, {"inputs": ["TOKEN"], "me": [self.ME], "apps": [self.app(flags=1 << 18)]})
        self.assertEqual(runs[0][0], 0, stdout)
        token.unlink()
        rc, out = self.setup(root, "check", "--step", "4")
        self.assertEqual((rc, out["state"], out["action"]["label"]), (1, "stuck", "再開一次金鑰視窗"), out)

    def test_each_problem_is_named_and_nothing_is_kept(self):
        root = self.plugin("claude")
        self.setup(root, "do", "begin")
        tok = FAKE_TOKEN
        cases = [
            ("", [], [], "empty", "沒有貼到"),
            ("140000000000000001", [], [], "app_id", "Application ID"),
            ("Zq8Vd0bLmZr4TnWy7KpXe2sJcAo9uHf1", [], [], "client_secret", "Client Secret"),
            ("0f" * 32, [], [], "public_key", "Public Key"),
            (tok.rsplit(".", 1)[0], [], [], "format", "兩個點"),
            ("QUJDREVGR0hJSktMTU5PUFFS" + tok[24:], [], [], "format", "兩個點"),  # first part is no Bot ID
            ("TOKEN", ["401"], [], "bad_token", "不能用"),
            ("TOKEN", [{**self.ME, "bot": False}], [], "not_bot", "不是機器人"),
            ("TOKEN", [self.ME], [self.app(bot_public=True)], "public", "Public Bot 開著"),
            ("TOKEN", [self.ME], [self.app(flags=0)], "intent", "Message Content Intent"),
            ("TOKEN", [self.ME], [self.app(install_params={"scopes": ["bot"], "permissions": "0"})], "install_link", "Install Link"),
            ("TOKEN", [self.ME], [self.app(custom_install_url="https://example.invalid/")], "install_link", "Install Link"),
            ("TOKEN", [self.ME], [self.app(integration_types_config={"0": {"oauth2_install_params": {"scopes": ["bot"]}}})],
             "install_link", "Install Link"),
            ("TOKEN", [self.ME], [self.app(bot_require_code_grant=True)], "code_grant", "Code Grant"),
            ("TOKEN", ["429"], [], "rate_limited", "太快"),
            ("TOKEN", ["offline"], [], "network", "連不到"),
            ("TOKEN", [self.ME], ["429"], "rate_limited", "太快"),
        ]
        for mode in ("console", "box", "win32"):
            with self.subTest(mode=mode):
                stdout, stderr, code, runs = self.window(
                    root, *({"inputs": [i], "me": m, "apps": a} for i, m, a, _, _ in cases), mode=mode)
                self.assertEqual(len(runs), len(cases), stdout + stderr)
                chunks = stdout.split("@@")
                for (typed, _, _, problem, words), (rc, res, calls, kept, out, log), said in zip(cases, runs, chunks):
                    self.assertEqual((rc, kept, res["ok"]), (1, False, False), problem)
                    self.assertEqual(res["problems"], [problem, "closed"], problem)
                    self.assertIn(words, said, problem)
                    self.assertEqual(calls == [], problem in ("empty", "app_id", "client_secret", "public_key", "format"),
                                     f"{problem}: only a token of the right shape goes to Discord")
                    self.assert_shape(out)
                    self.assertEqual((out["state"], out["action"]["id"]), ("stuck", "token-window"), problem)
                    self.assertIn(words, out["say"], problem)
                    self.assertIn("關掉了", out["say"])
                    if mode != "console":
                        self.assertRegex(said, r"(?m)^\[say\] .*" + re.escape(words), "the problem shows in the status line")
                        self.assertIn("[box] closed", said, problem)
                    if mode == "win32":
                        self.assertIn(["color", 0x2000B0], log, "a problem shows in red")
                self.assertFalse((self.room / "claude-bot.dpapi").exists())
        # Several at once are all named, the install link first (Public Bot cannot go off before it).
        stdout, stderr, code, runs = self.window(root, {"inputs": ["TOKEN"], "me": [self.ME], "apps": [self.app(
            bot_public=True, flags=0, custom_install_url="https://example.invalid/")]})
        self.assertEqual(runs[0][1]["problems"], ["install_link", "public", "intent", "closed"])

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI")
    def test_after_fixing_the_portal_enter_checks_the_same_token_again(self):
        root = self.plugin("claude")
        self.setup(root, "do", "begin")
        for mode in ("console", "box", "win32"):
            with self.subTest(mode=mode):
                stdout, stderr, code, runs = self.window(root, {"inputs": ["TOKEN", ""], "me": [self.ME, self.ME],
                                                                "apps": [self.app(bot_public=True), self.APP]}, mode=mode)
                (rc, res, calls, kept, _, _), = runs
                self.assertEqual((rc, kept, res["ok"], res["problems"]), (0, True, True, []), stdout)
                self.assertEqual([c[2] for c in calls], [True] * 4, "the same token, not asked for again")
                self.assertIn("Public Bot", stdout)
                self.assertIn("再檢查一次", stdout)
                # A token Discord refused is not tried again: Enter alone is "nothing pasted".
                stdout, stderr, code, runs = self.window(root, {"inputs": ["TOKEN", ""], "me": ["401"]}, mode=mode)
                self.assertEqual(runs[0][1]["problems"], ["empty", "closed"])
                self.assertEqual(len(runs[0][2]), 1)
                (self.room / "claude-bot.dpapi").unlink()

    def test_nothing_is_kept_once_this_side_is_removed(self):
        root = self.plugin("claude")
        self.setup(root, "do", "begin")
        for mode in ("console", "box", "win32"):
            with self.subTest(mode=mode):
                stdout, stderr, code, runs = self.window(root, {"inputs": ["UNINSTALL"], "me": [self.ME], "apps": [self.APP]},
                                                         mode=mode)
                (rc, res, calls, kept, _, _), = runs
                self.assertEqual((rc, kept, res), (1, False, {}), stdout)
                self.assertIn("移除", stdout)
                self.assertFalse((self.room / "claude-bot.dpapi").exists())
                self.assertFalse((self.room / "state" / "setup-token-claude.json").exists(), "nothing written after removal")
                # Set up again, then a removal note newer than the window: still nothing kept.
                self.setup(root, "do", "begin")
                stdout, stderr, code, runs = self.window(root, {"inputs": ["NOTE"], "me": [self.ME], "apps": [self.APP]},
                                                         mode=mode)
                self.assertEqual((runs[0][0], runs[0][3], runs[0][1]["ok"]), (1, False, False), stdout)
                self.assertFalse((self.room / "claude-bot.dpapi").exists())
                (self.room / "state" / "removed-claude.json").unlink()
                (self.room / "state" / "setup-token-claude.json").unlink()

    def test_the_window_before_step_one_writes_nothing(self):
        root = self.plugin("claude")
        stdout, stderr, code, runs = self.window(root, {"inputs": ["TOKEN"], "me": [self.ME], "apps": [self.APP]})
        self.assertEqual((runs[0][0], runs[0][1], runs[0][2]), (1, {}, []), stdout)
        self.assertEqual(sorted(p.name for p in self.room.rglob("*") if p.is_file()),
                         ["install.lock", "token-window-claude.lock"])
        rc, out = self.setup(root, "check", "--step", "4")
        self.assertEqual((out["state"], out["action"]["id"]), ("todo", "begin"), out)

    def test_the_window_closes_itself_when_its_time_is_up(self):
        root = self.plugin("claude")
        self.setup(root, "do", "begin")
        for mode in ("console", "box", "win32"):
            with self.subTest(mode=mode):
                stdout, stderr, code, runs = self.window(root, {"inputs": ["TOKEN", "HANG"], "me": ["401"]}, life=2.0,
                                                         mode=mode)
                self.assertEqual((code, runs), (1, []), "ended by its clock, not by an answer")
                res = json.loads((self.room / "state" / "setup-token-claude.json").read_text("utf-8"))
                self.assertEqual((res["problems"], res["open"], res["ok"]), (["bad_token", "timeout"], False, False))
                self.assertIn("15 分鐘", stdout)
                rc, out = self.setup(root, "check", "--step", "4")
                self.assertEqual((out["state"], out["facts"]["window_open"]), ("stuck", False), out)
                self.assertIn("15 分鐘", out["say"])

    def test_not_windows_says_so_and_keeps_nothing(self):
        root = self.plugin("claude")
        self.setup(root, "do", "begin")
        stdout, stderr, code, runs = self.window(root, {"inputs": ["TOKEN"], "me": [self.ME], "apps": [self.APP]},
                                                 windows=False)
        self.assertEqual((runs[0][0], runs[0][1]["problems"], runs[0][2]), (1, ["not_windows"], []), stdout)
        self.assertIn("只支援 Windows", stdout)
        self.assertFalse(list(self.room.glob("*.dpapi")) + list(self.room.glob("*bot*")))
        out = self.code(root, "ps.WINDOWS = False; ps.spawn = None\n"
                              "for r in (ps.do_token_window('claude'), ps.check_step4('claude')): print(json.dumps(r))")
        for line in out.splitlines():
            r = json.loads(line)
            self.assertEqual((r["state"], r["action"]), ("stuck", None))
            self.assertIn("只支援 Windows", r["say"])

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI")
    def test_the_box_shows_stars_comes_to_front_once_and_closes_after_success(self):
        root = self.plugin("claude")
        self.setup(root, "do", "begin")
        for typed in ("PASTE:TOKEN\n", "MENU:TOKEN", "CLICK:  TOKEN ", "TOKEN"):
            with self.subTest(typed=typed):
                stdout, stderr, code, runs = self.window(root, {"inputs": [typed], "me": [self.ME], "apps": [self.APP]},
                                                         mode="box")
                (rc, res, calls, kept, out, log), = runs
                self.assertEqual((rc, kept, res["ok"], out["state"]), (0, True, True, "done"), stdout + stderr)
                said = stdout.split("@@")[0]
                lines = said.splitlines()
                self.assertIn("[box] title Discord AI 討論室：機器人金鑰", lines)
                self.assertIn("[box] entry show=*", lines, "one * per character, never the character")
                self.assertTrue(any("第 4 步" in line and "Claude" in line for line in lines), said)
                self.assertTrue(any("Developer Portal" in line and "Reset Token" in line for line in lines), said)
                self.assertIn("[say] 向 Discord 確認中…", lines)
                self.assertTrue(any(line.startswith("[say] 好了") and "AI Room Test" in line for line in lines), said)
                self.assertEqual(lines[-1], "[box] closed", "closes by itself after success")
                self.assertEqual(log.count(["asked"]), 1, "closed by itself, not by the owner after success")
                self.assertEqual([e for e in log if e[0] in ("topmost", "lift", "focus")],
                                 [["lift"], ["topmost", True], ["focus"], ["topmost", False]],
                                 "brought to the front once, then not kept above other windows")
                self.assertIn(["state", "Entry", "disabled"], log, "no second token while one is checked")
                self.assertFalse(stdout.split("@@")[0].lstrip().startswith("{"))
                (self.room / "claude-bot.dpapi").unlink()

    def test_the_box_cancel_or_close_keeps_nothing_and_says_why(self):
        root = self.plugin("claude")
        self.setup(root, "do", "begin")
        stdout, stderr, code, runs = self.window(
            root, {"inputs": ["CANCEL"]}, {"inputs": []},
            {"inputs": ["TOKEN", "CANCEL"], "me": [self.ME], "apps": [self.app(bot_public=True)]}, mode="box")
        self.assertEqual([(r[0], r[1]["problems"], r[3]) for r in runs],
                         [(1, ["closed"], False), (1, ["closed"], False), (1, ["public", "closed"], False)], stdout)
        self.assertIn("改好了就直接按「確定」再檢查一次", stdout, "a settings problem keeps the token for another try")
        self.assertEqual(stdout.count("[box] closed"), 3)
        self.assertFalse((self.room / "claude-bot.dpapi").exists())

    def test_a_window_error_names_only_its_kind(self):
        root = self.plugin("claude")
        self.setup(root, "do", "begin")
        for mode in ("console", "box", "win32"):
            with self.subTest(mode=mode):
                stdout, stderr, code, runs = self.window(root, {"inputs": ["TOKEN"], "me": ["boom"]}, mode=mode)
                (rc, res, calls, kept, out, _), = runs
                self.assertEqual((rc, kept, res["problems"], res["open"]), (1, False, ["error"], False), stdout + stderr)
                self.assertRegex(stdout, r"出錯了.*（KeyError）")
                self.assertEqual(out["state"], "stuck")
                if mode != "console":
                    self.assertIn("[box] closed", stdout)
        # Something going wrong in the Windows box itself (here: reading the input box) is named by kind only.
        stdout, stderr, code, runs = self.window(root, {"inputs": ["CRASH:TOKEN"]}, mode="win32")
        (rc, res, calls, kept, out, _), = runs
        self.assertEqual((rc, kept, calls, res["problems"], res["open"]), (1, False, [], ["error"], False), stdout + stderr)
        self.assertRegex(stdout, r"\[say\] .*出錯了.*（ZeroDivisionError）")
        self.assertNotIn("reading the box failed", stdout, "never the error's message")
        self.assertIn("[box] closed", stdout)

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI")
    def test_where_the_box_cannot_be_drawn_the_console_asks(self):
        root = self.plugin("claude")
        self.setup(root, "do", "begin")
        stdout, stderr, code, runs = self.window(root, {"inputs": ["TOKEN"], "me": [self.ME], "apps": [self.APP]},
                                                 mode="no-draw")
        (rc, res, calls, kept, out, _), = runs
        self.assertEqual((rc, kept, out["state"]), (0, True, "done"), stdout + stderr)
        self.assertIn("每個字只顯示一個 *", stdout)
        self.assertNotIn("[box]", stdout)
        # Neither tkinter nor the Windows box: the console all the same.
        stdout, stderr, code, runs = self.window(root, {"inputs": ["TOKEN"], "me": [self.ME], "apps": [self.APP]},
                                                 mode="win32-fail")
        self.assertEqual((runs[0][0], runs[0][3]), (0, True), stdout + stderr)
        self.assertIn("每個字只顯示一個 *", stdout)
        self.assertNotIn("[box]", stdout)

    # -------------------------------------------------------------- the Windows box (tests/fake_win32.py)

    GREEN, RED = 0x2A7F1B, 0x2000B0  # COLORS' "ok" and "problem" as Windows writes colours (0x00bbggrr)

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI")
    def test_the_windows_box_shows_stars_comes_to_front_once_and_closes_after_success(self):
        root = self.plugin("claude")
        self.setup(root, "do", "begin")
        for typed in ("PASTE:TOKEN\n", "MENU:TOKEN", "CLICK:  TOKEN ", "TOKEN"):
            with self.subTest(typed=typed):
                stdout, stderr, code, runs = self.window(root, {"inputs": [typed], "me": [self.ME], "apps": [self.APP]},
                                                         mode="win32")
                (rc, res, calls, kept, out, log), = runs
                self.assertEqual((rc, kept, res["ok"], out["state"]), (0, True, True, "done"), stdout + stderr)
                lines = stdout.split("@@")[0].splitlines()
                self.assertEqual(lines[0], "[box] title Discord AI 討論室：機器人金鑰")
                self.assertIn("[box] entry password=yes", lines, "Windows' password box")
                self.assertIn("[box] entry show=*", lines, "one * per character, never the character")
                self.assertTrue(any("第 4 步" in line and "Claude" in line for line in lines), lines)
                self.assertTrue(any("Developer Portal" in line and "Reset Token" in line for line in lines), lines)
                self.assertIn("[say] 向 Discord 確認中…", lines)
                self.assertTrue(any(line.startswith("[say] 好了") and "AI Room Test" in line for line in lines), lines)
                self.assertEqual(lines[-1], "[box] closed", "closes by itself after success")
                self.assertEqual(log.count(["asked"]), 1, "closed by itself, not by the owner after success")
                self.assertEqual(log[0], ["dpi_aware"])
                self.assertEqual([e for e in log if e[0] in ("shown", "topmost", "foreground")],
                                 [["shown"], ["topmost", True], ["foreground"], ["topmost", False]],
                                 "brought to the front once, then not kept above other windows")
                self.assertIn(["focus", "EDIT"], log)
                self.assertIn(["enabled", "EDIT", False], log, "no second token while one is checked")
                self.assertIn(["text", "EDIT", 0], log, "the input box is emptied once read")
                self.assertEqual(log.count(["enter", 1]), 0 if typed.startswith(("MENU", "CLICK")) else 1,
                                 "Enter presses 確定")
                self.assertEqual([e for e in log if e[0] == "color"][-1], ["color", self.GREEN])
                self.assertIn(["label", "BUTTON", "關閉"], log)
                self.assertIn(["timer", 2, 0], log, "closing after CLOSE_AFTER_OK (0 here)")
                made = {e[1] for e in log if e[0] == "font"}
                self.assertEqual((len(made), made), (2, {e[1] for e in log if e[0] == "drop"}), "its fonts given back")
                (self.room / "claude-bot.dpapi").unlink()

    def test_the_windows_box_cancel_esc_or_close_keeps_nothing_and_says_why(self):
        root = self.plugin("claude")
        self.setup(root, "do", "begin")
        stdout, stderr, code, runs = self.window(
            root, {"inputs": ["CANCEL"]}, {"inputs": ["ESC"]}, {"inputs": []},
            {"inputs": ["TOKEN", "CANCEL"], "me": [self.ME], "apps": [self.app(bot_public=True)]}, mode="win32")
        self.assertEqual([(r[0], r[1]["problems"], r[3]) for r in runs],
                         [(1, ["closed"], False)] * 3 + [(1, ["public", "closed"], False)], stdout + stderr)
        self.assertIn("改好了就直接按「確定」再檢查一次", stdout, "a settings problem keeps the token for another try")
        self.assertEqual(stdout.count("[box] closed"), 4)
        self.assertFalse((self.room / "claude-bot.dpapi").exists())

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI")
    def test_cancel_while_discord_is_asked_keeps_nothing_and_leaves_the_token_on_file(self):
        root = self.plugin("claude")
        self.setup(root, "do", "begin")
        token = self.room / "claude-bot.dpapi"
        stdout, stderr, code, runs = self.window(root, {"inputs": ["TOKEN"], "me": [self.ME], "apps": [self.APP]},
                                                 mode="win32")
        self.assertEqual(runs[0][0], 0, stdout + stderr)
        before = token.read_bytes()  # DPAPI gives other bytes on every write: unchanged bytes mean no write
        stdout, stderr, code, runs = self.window(
            root, {"inputs": ["TOKEN", "CANCEL"], "me": [{"slow": 3.0, "reply": self.ME}], "apps": [self.APP]},
            mode="win32")
        (rc, res, calls, kept, out, log), = runs
        self.assertEqual((rc, res["problems"], res["open"]), (1, ["closed"], False), stdout + stderr)
        self.assertEqual(len(calls), 2, "Discord answered after the window had gone")
        self.assertEqual(token.read_bytes(), before, "a late answer does not write over the token on file")
        self.assertEqual((kept, res["ok"], out["state"]), (True, True, "done"), "the token on file still counts")
        self.assertEqual(log.count(["asked"]), 2, "取消 came while Discord was asked")
        self.assertNotIn(["label", "BUTTON", "關閉"], log)
        # 取消 once the write has begun is too late: the box says so and the token is kept.
        stdout, stderr, code, runs = self.window(root, {"inputs": ["SLOWKEEP", "CANCEL"], "me": [self.ME],
                                                        "apps": [self.APP]}, mode="win32")
        (rc, res, calls, kept, out, log), = runs
        self.assertEqual((rc, kept, res["ok"], res["problems"]), (0, True, True, []), stdout + stderr)
        self.assertNotEqual(token.read_bytes(), before)
        self.assertIn("[say] 金鑰正在加密存放，請稍等。", stdout)
        self.assertTrue(any(line.startswith("[say] 好了") for line in stdout.splitlines()), "the window says it was kept")
        self.assertEqual(out["state"], "done", "and so does the panel")
        # The same after a failed write: the failure is not read by the next check's 取消.
        before = token.read_bytes()
        stdout, stderr, code, runs = self.window(root, {"inputs": ["FAILWRITE", "SLOWKEEP", "CANCEL"],
                                                        "me": [self.ME, self.ME], "apps": [self.APP, self.APP]},
                                                 mode="win32")
        (rc, res, calls, kept, out, log), = runs
        self.assertEqual((rc, kept, res["ok"], res["problems"], out["state"]), (0, True, True, [], "done"),
                         stdout + stderr)
        self.assertNotEqual(token.read_bytes(), before)
        self.assertIn("[say] 金鑰正在加密存放，請稍等。", stdout)
        self.assertTrue(self.said(stdout)[-1].startswith("[say] 好了"))
        # The decision itself: whichever comes first, 取消 or the write, wins.
        out = json.loads(self.code(root, "import threading\n"
                                         "a = ps.TokenCheck('claude', 0, threading.Lock()); b = ps.TokenCheck('claude', 0, threading.Lock())\n"
                                         "print(json.dumps([a.may_keep(a.attempt), a.stop(), b.stop(), b.may_keep(b.attempt)]))"))
        self.assertEqual(out, [True, False, True, False])

    def old_token(self, root):
        """Keep the fake token once through the Windows box; the bytes on file (DPAPI writes other
        bytes every time, so unchanged bytes mean no write since)."""
        stdout, stderr, code, runs = self.window(root, {"inputs": ["TOKEN"], "me": [self.ME], "apps": [self.APP]},
                                                 mode="win32")
        self.assertEqual(runs[0][0], 0, stdout + stderr)
        return (self.room / "claude-bot.dpapi").read_bytes()

    def said(self, stdout):
        return [line for line in stdout.split("@@")[0].splitlines() if line.startswith("[say] ")]

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI")
    def test_cancel_after_a_failed_write_keeps_the_token_on_file(self):
        """A failed write leaves nothing for the next check: 取消 while the next one asks Discord
        closes the window as cancelled, and that check's late answer writes nothing (Codex, B2 P1)."""
        root = self.plugin("claude")
        self.setup(root, "do", "begin")
        before = self.old_token(root)
        stdout, stderr, code, runs = self.window(
            root, {"inputs": ["FAILWRITE", "", "CANCEL"], "me": [self.ME, {"slow": 3.0, "reply": self.ME}],
                   "apps": [self.APP, self.APP]}, mode="win32")
        (rc, res, calls, kept, out, log), = runs
        self.assertEqual((rc, res["problems"], res["open"]), (1, ["write", "closed"], False), stdout + stderr)
        self.assertIn("改好了就直接按「確定」再檢查一次", stdout, "the failed write could be tried again")
        self.assertEqual(len(calls), 4, "Discord answered the second check after the window had gone")
        self.assertEqual((self.room / "claude-bot.dpapi").read_bytes(), before, "the late answer wrote nothing")
        self.assertNotIn("金鑰正在加密存放", stdout)
        self.assertFalse(any(line.startswith("[say] 好了") for line in self.said(stdout)))
        self.assertEqual(stdout.split("@@")[0].splitlines()[-1], "[box] closed", "nothing shown after it closed")
        self.assertEqual((log.count(["asked"]), out["state"]), (3, "done"), "the token on file still counts")

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI")
    def test_cancel_during_a_write_that_fails_ends_the_window(self):
        root = self.plugin("claude")
        self.setup(root, "do", "begin")
        before = self.old_token(root)
        stdout, stderr, code, runs = self.window(root, {"inputs": ["SLOWFAIL", "CANCEL"], "me": [self.ME],
                                                        "apps": [self.APP]}, mode="win32")
        (rc, res, calls, kept, out, log), = runs
        self.assertEqual((rc, res["problems"], res["open"]), (1, ["write", "closed"], False), stdout + stderr)
        self.assertEqual((self.room / "claude-bot.dpapi").read_bytes(), before)
        said = self.said(stdout)
        self.assertIn("[say] 金鑰正在加密存放，請稍等。", said, "取消 came during the write: the box waited")
        self.assertIn("照你按的「取消」", said[-1])
        self.assertFalse(any(line.startswith("[say] 好了") for line in said))
        self.assertEqual(log.count(["asked"]), 2, "no more input once cancelled")
        self.assertNotIn(["enabled", "EDIT", True], log[log.index(["asked"], log.index(["asked"]) + 1):])
        self.assertEqual([e for e in log if e[0] == "color"][-1], ["color", self.RED])
        self.assertIn(["label", "BUTTON", "關閉"], log)

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI")
    def test_a_failed_write_tried_again_keeps_the_token(self):
        root = self.plugin("claude")
        self.setup(root, "do", "begin")
        for mode in ("win32", "box"):  # tkinter's box: its 「確認中請稍等」 flow unchanged
            with self.subTest(mode=mode):
                before = self.old_token(root)
                stdout, stderr, code, runs = self.window(root, {"inputs": ["FAILWRITE", ""], "me": [self.ME, self.ME],
                                                                "apps": [self.APP, self.APP]}, mode=mode)
                (rc, res, calls, kept, out, log), = runs
                self.assertEqual((rc, kept, res["ok"], res["problems"], out["state"]), (0, True, True, [], "done"),
                                 stdout + stderr)
                self.assertIn("金鑰存不進去", stdout)
                self.assertIn("改好了就直接按「確定」再檢查一次", stdout)
                self.assertNotEqual((self.room / "claude-bot.dpapi").read_bytes(), before, "the retry wrote it")
                self.assertEqual(len(calls), 4)

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI")
    def test_cancel_while_the_kept_answer_is_on_its_way_says_kept(self):
        root = self.plugin("claude")
        self.setup(root, "do", "begin")
        stdout, stderr, code, runs = self.window(root, {"inputs": ["HOLD:TOKEN", "CANCEL"], "me": [self.ME],
                                                        "apps": [self.APP]}, mode="win32")
        (rc, res, calls, kept, out, log), = runs
        self.assertEqual((rc, kept, res["ok"], res["problems"], out["state"]), (0, True, True, [], "done"),
                         stdout + stderr)
        said = self.said(stdout)
        self.assertIn("[say] 金鑰正在加密存放，請稍等。", said)
        self.assertTrue(said[-1].startswith("[say] 好了"), said)
        self.assertEqual([e for e in log if e[0] == "color"][-1], ["color", self.GREEN])

    def test_a_cancelled_window_refuses_its_late_answer_for_good(self):
        root = self.plugin("claude")
        self.setup(root, "do", "begin")
        stdout, stderr, code, runs = self.window(
            root, {"inputs": ["TOKEN", "CANCEL"], "me": [{"slow": 3.0, "reply": self.ME}], "apps": [self.APP]},
            mode="win32")
        (rc, res, calls, kept, out, log), = runs
        self.assertEqual((rc, kept, res["ok"], res["problems"]), (1, False, False, ["closed"]), stdout + stderr)
        self.assertEqual(len(calls), 2, "Discord answered after the window had gone")
        self.assertEqual(stdout.split("@@")[0].splitlines()[-1], "[box] closed", "nothing shown after it closed")
        self.assertFalse((self.room / "claude-bot.dpapi").exists())
        # The check itself: once cancelled, every later answer is refused, and nothing reaches Discord.
        out = json.loads(self.code(root, "import threading, ai_room as core\n"
                                         "calls = []; core.api = lambda *a, **k: calls.append(1) or {}\n"
                                         "c = ps.TokenCheck('claude', 0, threading.Lock())\n"
                                         f"first = c.stop(); a = c.give({FAKE_TOKEN!r}, say=lambda t: None)\n"
                                         "b = c.give('', say=lambda t: None)\n"
                                         "print(json.dumps([first, a[0], b[0], len(calls), ps.token_path('claude').exists()]))"))
        self.assertEqual(out, [True, 1, 1, 0, False])

    def test_the_windows_box_follows_the_screen_scaling(self):
        root = self.plugin("claude")
        self.setup(root, "do", "begin")
        stdout, stderr, code, runs = self.window(root, {"inputs": ["DPI:144", "CANCEL"]}, mode="win32")
        (rc, res, calls, kept, out, log), = runs
        self.assertEqual((rc, res["problems"]), (1, ["closed"]), stdout + stderr)
        moves = [e[2] for e in log if e[0] == "move" and e[1] in ("box", "EDIT")]
        self.assertEqual(moves, [[16, 86, 448, 26], [712, 249, 496, 331],  # 100%: centred across, a third down
                                 [24, 129, 672, 39], [100, 50, 736, 477]],  # 150%: where Windows says
                         "every part scaled, the window where Windows put it")
        fonts = [e[1:] for e in log if e[0] == "font"]
        self.assertEqual([f[1:] for f in fonts], [[96, False], [96, True], [144, False], [144, True]])
        self.assertEqual([e[1] for e in log if e[0] == "drop"], [f[0] for f in fonts], "old fonts given back first")

    @unittest.skipUnless(os.name == "nt", "the Windows box")
    def test_tkinter_first_then_the_windows_box(self):
        """Until the owner has tried the Windows box, tkinter's comes first where this Python has it."""
        root = self.plugin("claude")
        out = self.code(root, "\n".join([
            f"import threading; sys.path.insert(0, {str(REPO / 'tests')!r}); import fake_tk, fake_win32",
            "chk = ps.TokenCheck('claude', 0, threading.Lock()); got = []",
            "ps.load_win32 = lambda: fake_win32.Win32()",
            "for tk, fail in ((fake_tk, False), (None, False), (fake_tk, True)):",
            "    fake_tk.fail = fail; ps.load_tk = lambda: tk",
            "    got.append(type(ps.make_box(chk)).__name__)",
            "fake_win32.fail = True; got.append(repr(ps.make_box(chk)))",
            "print('@@' + json.dumps(got))"]))
        got = json.loads(out.split("@@")[-1])
        self.assertEqual(got, ["TokenBox", "Win32Box", "Win32Box", "None"])

    @unittest.skipUnless(os.name == "nt", "Windows' own controls")
    def test_the_real_layer_loads_and_the_fake_has_the_same_calls(self):
        """Win32() only loads user32 and gdi32 and names each call's types (no window is made);
        every call the box can make is there, and tests/fake_win32.py offers the same ones."""
        root = self.plugin("claude")
        out = json.loads(self.code(root, "\n".join([
            f"sys.path.insert(0, {str(REPO / 'tests')!r}); import fake_win32, inspect",
            "w = ps.Win32()",
            "own = lambda cls: sorted(n for n, f in vars(cls).items() if callable(f) and not n.startswith('_'))",
            "typed = all(getattr(w.user, n).argtypes is not None for n in ('CreateWindowExW', 'SendMessageW', 'PostMessageW', "
            "'GetMessageW', 'IsDialogMessageW', 'SetWindowPos', 'SetTimer', 'GetDpiForWindow', 'AdjustWindowRectExForDpi'))",
            "print(json.dumps([own(ps.Win32), own(fake_win32.Win32), typed, w.has('SetProcessDpiAwarenessContext'), "
            "ps.colorref('#b00020'), ps.colorref(ps.COLORS['ok'])]))"])))
        real, fake, typed, dpi_calls, red, green = out
        helpers_real, helpers_fake = {"sign", "has", "failed"}, {"checking", "pending", "name", "find", "click", "type", "enter",
                                                         "act"}
        self.assertEqual(set(real) - helpers_real, set(fake) - helpers_fake)
        self.assertTrue(typed and dpi_calls, "64-bit safe types for every call; this Windows has the DPI calls")
        self.assertEqual((red, green), (self.RED, self.GREEN))

    def test_load_win32_only_on_windows(self):
        root = self.plugin("claude")
        out = self.code(root, "ps.WINDOWS = False; a = ps.load_win32() is None\n"
                              "ps.WINDOWS = True; ps.Win32 = lambda: (_ for _ in ()).throw(OSError('no user32'))\n"
                              "print(json.dumps([a, ps.load_win32() is None]))")
        self.assertEqual(json.loads(out), [True, True])

    def run_try(self, root, *rounds):
        """`token-prompt --try` once per round, with the fake Windows box: (stdout, [[exit code, log], ...]).
        A round: (what the owner does, seconds of the try's pause). Discord and the token file must not be reached."""
        prog = "\n".join([
            f"sys.path.insert(0, {str(REPO / 'tests')!r}); import fake_win32, ai_room",
            "def no(*a, **k): raise AssertionError('a try reaches nothing')",
            "ai_room.api = ai_room.write_token = pl.discord_call = no",
            "ps.load_win32 = lambda: fake_win32.Win32(); ps.CLOSE_AFTER_OK = 0",
            f"for inputs, pause in {[list(r) for r in rounds]!r}:",
            "    inputs = [i.replace('TOKEN', " + repr(FAKE_TOKEN) + ") for i in inputs]; ps.TRY_PAUSE = pause",
            "    def owner():",
            "        if not inputs: raise EOFError",
            "        return inputs.pop(0)",
            "    fake_win32.owner = owner",
            "    rc = ps.main(['token-prompt', '--side', 'claude', '--try'])",
            "    print('@@' + json.dumps([rc, fake_win32.log]), flush=True)"])
        out = self.code(root, prog)
        self.assert_no_leak(out)
        return out, [json.loads(line[2:]) for line in out.splitlines() if line.startswith("@@")]

    def test_the_try_checks_the_shape_only_and_keeps_sends_and_prints_nothing(self):
        root = self.plugin("claude")
        out, runs = self.run_try(root, (["abc", "PASTE:TOKEN"], 0), ([], 0), (["TOKEN", "CANCEL"], 3.0))
        self.assertEqual([r[0] for r in runs], [0, 1, 1], out)
        first = out.split("@@")[0]
        self.assertIn("[box] title Discord AI 討論室：機器人金鑰（試用）", first)
        self.assertIn("兩個點", first, "the shape check's own words")
        self.assertIn("[say] 格式看起來是機器人的金鑰", first)
        self.assertIn("沒有送去 Discord", first)
        self.assertEqual(out.count("[box] closed"), 3)
        self.assertEqual(runs[2][1].count(["asked"]), 2, "取消 while the try 'checks'")
        self.assertFalse(self.room.exists(), "a try writes nothing at all")
        # The command line the owner runs from this repository: it reads (a wrong one says so, opens nothing).
        r = subprocess.run([PY, "-I", "-B", str(REPO / "plugin" / "plugin_setup.py"), "token-prompt", "--side", "claude",
                            "--try", "--self-test"], capture_output=True, text=True, encoding="utf-8", env=self.env,
                           timeout=60)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("用法不對", r.stdout)

    def test_the_self_test_works_the_hidden_box_through(self):
        root = self.plugin("claude")
        out = self.code(root, "\n".join([
            f"sys.path.insert(0, {str(REPO / 'tests')!r}); import fake_win32",
            "def owner(): raise AssertionError('the self-test needs nobody')",
            "real = ps.load_win32; fake_win32.owner = owner; ps.load_win32 = lambda: fake_win32.Win32()",
            "rc = ps.main(['token-prompt', '--side', 'claude', '--self-test'])",
            "print('@@' + json.dumps([rc, fake_win32.log]), flush=True)",
            "fake_win32.fail = True; print('@@' + json.dumps(ps.self_test('claude')))",
            "ps.WINDOWS, ps.load_win32 = False, real; print('@@' + json.dumps(ps.self_test('claude')))"]))
        lines = out.splitlines()
        seen = json.loads(next(line for line in lines if line.startswith("{")))
        self.assertEqual(seen, {"typed": True, "clicked": True, "answered": True, "emptied": True, "ended": "closed",
                                "end": 1, "error": None, "ok": True})
        (rc, log), failed, no_win = (json.loads(line[2:]) for line in lines if line.startswith("@@"))
        self.assertEqual(rc, 0)
        self.assertNotIn(["shown"], log, "hidden: never shown on the screen")
        self.assertEqual(failed, {"ok": False, "why": "create", "error": "OSError"})
        self.assertEqual(no_win, {"ok": False, "why": "no_win32"})
        self.assertFalse(self.room.exists(), "the self-test writes nothing")

    def test_a_console_that_cannot_hide_what_is_typed_asks_nothing(self):
        root = self.plugin("claude")
        out = self.code(root, "ps.WINDOWS = False\n"
                              "try:\n    ps.read_starred('金鑰：'); print('asked')\n"
                              "except EOFError:\n    print('refused')")
        self.assertEqual(out.strip(), "refused")

    def test_the_console_shows_a_star_for_each_character(self):
        """read_starred with a stand-in for the keyboard: what it returns, and what the console shows."""
        root = self.plugin("claude")
        cases = [
            ("abc\r", "abc", "***"),
            ("ab\bc\r", "ac", "**\b \b*"),  # Backspace takes one back
            ("\b\ba\r", "a", "*"),  # Backspace with nothing typed shows nothing
            ("a\xe0Kb\x00;c\xe0M\r", "abc", "***"),  # left arrow, F1, right arrow: ignored, with their second code
            ("a\tb\x1b\x1ac\r", "abc", "***"),  # Tab, Esc, Ctrl+Z: ignored
            ("x\x16y\r", "x" + FAKE_TOKEN + "y", "*" * (len(FAKE_TOKEN) + 2)),  # Ctrl+V the console handed over
            (FAKE_TOKEN + "\r\n", FAKE_TOKEN, "*" * len(FAKE_TOKEN)),  # a paste arrives as keys
            ("\nab\n", "ab", "**"),  # a lone \n left from a line end is not an empty answer
        ]
        out = json.loads(self.code(root, "\n".join([
            f"cases = {[c[0] for c in cases]!r}; results = []",
            f"ps.clipboard_text = lambda: {FAKE_TOKEN!r} + '\\r\\n'",
            "for keys in cases:",
            "    keys, shown = list(keys), []",
            "    got = ps.read_starred('金鑰：', key=lambda: keys.pop(0), put=shown.append)",
            "    results.append([got, ''.join(shown), len(keys)])",
            "keys, shown = list('ab\\x03c'), []",
            "try:",
            "    ps.read_starred('金鑰：', key=lambda: keys.pop(0), put=shown.append); gave_up = False",
            "except KeyboardInterrupt:",
            "    gave_up = True",
            "print(json.dumps([results, gave_up, ''.join(shown), ps.read_secret is ps.read_starred]))"])))
        results, gave_up, shown, default = out
        for (keys, want, stars), (got, said, left) in zip(cases, results):
            self.assertEqual(got, want, repr(keys))
            self.assertEqual(said, "金鑰：" + stars + "\n", repr(keys))
            self.assertEqual(left, 0 if not keys.endswith("\r\n") else 1, repr(keys))
        self.assertEqual((gave_up, shown), (True, "金鑰：**\n"), "Ctrl+C gives up")
        self.assertTrue(default, "the console window reads with stars")
        self.assert_no_leak(json.dumps(results[5][1] + results[6][1]))

    @unittest.skipUnless(os.name == "nt", "Windows' creation flags")
    def test_an_always_on_program_starts_with_a_console_that_shows_no_window(self):
        """start_detached (the collector, step 8's watch, THE FINISH from the panel): a console with no
        window, which each console program it starts shares (NO WINDOW in plugin_life.py); never
        DETACHED_PROCESS, beside which Windows ignores CREATE_NO_WINDOW and each console program it
        starts gets a window of its own. Out of the caller's job when it may, else as it is."""
        root = self.plugin("claude")
        starts = json.loads(self.code(root, "\n".join([
            "starts = []",
            "class Child: pid = 1",
            "def spawner(refuse):",
            "    def spawn(argv, **kw):",
            "        starts[-1].append(kw['creationflags'])",
            "        if refuse and kw['creationflags'] & ps.CREATE_BREAKAWAY_FROM_JOB:",
            "            raise PermissionError(5, 'Access is denied')",
            "        return Child()",
            "    return spawn",
            "for refuse in (False, True):",
            "    starts.append([])",
            "    ps.spawn = spawner(refuse)",
            "    ps.start_detached(['x'])",
            "print(json.dumps(starts))"])))
        hidden = 0x08000000 | 0x00000200
        self.assertEqual(starts, [[hidden | 0x01000000], [hidden | 0x01000000, hidden]])
        for flags in starts[0] + starts[1]:
            self.assertEqual((flags & 0x08000000, flags & 0x00000200, flags & 0x00000008), (0x08000000, 0x200, 0), hex(flags))

    def opener(self, root, fail_breakaway=False, fail=False, pythonw=None):
        """`do token-window` twice in one Python with a stand-in for starting processes: returns
        (answers, starts). The stand-in's process is this Python, so the window counts as open.
        pythonw: what box_python finds (None: no pythonw.exe)."""
        out = self.code(root, "\n".join([
            f"import os; starts = []; ps.box_python = lambda: {pythonw!r}",
            "class Child: pid = os.getpid()",
            "def spawn(argv, **kw):",
            "    starts.append([argv, {k: v for k, v in kw.items() if k != 'cwd'}])",
            f"    if {fail} or ({fail_breakaway} and kw['creationflags'] & ps.CREATE_BREAKAWAY_FROM_JOB):",
            "        raise PermissionError(5, 'Access is denied')",
            "    return Child()",
            "ps.spawn = spawn",
            "answers = [ps.do_token_window('claude'), ps.do_token_window('claude'), ps.check_step4('claude')]",
            "print(json.dumps([answers, starts]))"]))
        return json.loads(out)

    def test_the_window_opens_in_a_console_of_its_own_and_the_command_returns(self):
        root = self.plugin("claude")
        self.setup(root, "do", "begin")
        answers, starts = self.opener(root)
        self.assertEqual(len(starts), 1, "one window at a time")
        (argv, kw), = starts
        self.assertEqual(argv[1:3], ["-I", "-B"])
        self.assertEqual(Path(argv[3]), (root / "lib" / "plugin_setup.py").resolve())
        self.assertEqual(argv[4:], ["token-prompt", "--side", "claude"])
        self.assertEqual(kw, {"stdin": None, "stdout": None, "stderr": None, "close_fds": True,
                              "creationflags": 0x10 | 0x01000000})
        for a in answers:
            self.assert_shape(a)
            self.assertEqual((a["step"], a["state"], a["facts"]["window_open"]), (4, "waiting", True), a)
        rc, out = self.setup(root, "check", "--step", "4")  # that Python has ended: the window is gone
        self.assertEqual((rc, out["state"], out["action"]["args"]), (0, "todo", ["do", "token-window", "--side", "claude"]))
        answers, starts = self.opener(root, fail_breakaway=True)
        self.assertEqual([kw["creationflags"] for _, kw in starts], [0x10 | 0x01000000, 0x10],
                         "a job that does not allow breaking away: a new console all the same")
        self.assertEqual(answers[0]["state"], "waiting")
        answers, starts = self.opener(root, fail=True)
        self.assertEqual((answers[0]["state"], answers[0]["action"]["id"]), ("stuck", "token-window"))
        # With pythonw.exe there: the box, with no console behind it (detached), out of the job if it may.
        answers, starts = self.opener(root, pythonw="C:/Py/pythonw.exe")
        (argv, kw), = starts
        self.assertEqual(argv[:3], ["C:/Py/pythonw.exe", "-I", "-B"])
        self.assertEqual(argv[4:], ["token-prompt", "--side", "claude"])
        self.assertEqual(kw, {"stdin": None, "stdout": None, "stderr": None, "close_fds": True,
                              "creationflags": 0x08 | 0x01000000})
        self.assertEqual(answers[0]["state"], "waiting")
        answers, starts = self.opener(root, fail_breakaway=True, pythonw="C:/Py/pythonw.exe")
        self.assertEqual([kw["creationflags"] for _, kw in starts], [0x08 | 0x01000000, 0x08])
        # box_python: pythonw.exe beside this Python, when it is there and passes the present check:
        # an empty file there never does (test_private_python opens with a real one).
        py = self.tmp / "py"
        py.mkdir()
        out = json.loads(self.code(root, f"from pathlib import Path; d = Path({str(py)!r})\n"
                                   "(d / 'python.exe').write_bytes(b''); ps.sys.executable = str(d / 'python.exe')\n"
                                   "a = ps.box_python(); (d / 'pythonw.exe').write_bytes(b''); b = ps.box_python()\n"
                                   "ps.sys.executable = str(d / 'pythonw.exe'); c = ps.box_python()\n"
                                   "print(json.dumps([a, b and Path(b).name, c and Path(c).name, Path(ps.console_python()).name]))"))
        self.assertEqual(out[0], None)
        self.assertEqual(out[1:], [None, None, "python.exe"], "an empty pythonw.exe is not usable: never launched")

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI")
    def test_the_window_works_for_codex_and_sends_the_owner_back_to_the_codex_conversation(self):
        """Codex has no panel: its guide runs the same window (do token-window --side codex). The token
        is kept in codex-bot.dpapi, step 4 says done, the window sends the owner back to the Codex
        conversation, and it never prints JSON."""
        root = self.plugin("codex")
        self.setup(root, "do", "begin")
        rc, out = self.setup(root, "check", "--step", "4")
        self.assertEqual((rc, out["state"], out["action"]["args"]), (0, "todo", ["do", "token-window", "--side", "codex"]), out)
        stdout, stderr, code, runs = self.window(root, {"inputs": ["TOKEN"], "me": [self.ME], "apps": [self.APP]},
                                                 side="codex")
        (rc, res, calls, kept, check, _), = runs
        self.assertEqual((rc, kept), (0, True), stdout + stderr)
        self.assertEqual((res["ok"], res["bot_id"]), (True, "140000000000000001"))
        self.assertIn("回到 Codex 對話繼續", stdout)
        self.assertNotIn("面板", stdout.split("@@")[0], "no panel on the Codex side")
        self.assertNotIn("{", stdout.split("@@")[0], "the window talks to the owner, not to a program")
        self.assertTrue((self.room / "codex-bot.dpapi").is_file())
        self.assertFalse((self.room / "claude-bot.dpapi").exists())
        self.assertEqual((check["state"], check["facts"]["side"]), ("done", "codex"), check)
        rc, out = self.setup(root, "check", "--step", "4")
        self.assertEqual((rc, out["state"], out["facts"]["bot_id"]), (0, "done", "140000000000000001"), out)
        self.assert_no_leak(json.dumps(out, ensure_ascii=False))

    # -------------------------------------------------------------- step 2: the server; step 5: the invite

    GUILD = "100000000000000001"
    BOT = "140000000000000001"  # what FAKE_TOKEN's first part holds
    APP_ID = "140000000000000009"  # not the Bot's ID, so the invite is seen to use the application's
    EVERYONE_ROLE = {"id": GUILD, "permissions": "0"}
    BOT_ROLE = {"id": "100000000000000021", "permissions": "309237746768"}  # base + Manage Channels

    def guild_replies(self, info=None, member=None, roles=None):
        g = self.GUILD
        return {f"/guilds/{g}": {"id": g, "name": "我的 AI 討論室", "owner_id": "100000000000000050"} if info is None else info,
                f"/guilds/{g}/members/{self.BOT}": {"user": {"id": self.BOT}, "roles": [self.BOT_ROLE["id"]]}
                if member is None else member,
                f"/guilds/{g}/roles": [self.EVERYONE_ROLE, self.BOT_ROLE] if roles is None else roles}

    def token_done(self, root, token=FAKE_TOKEN, bot=None, side="claude"):
        """Steps 1 and 4 done: the fake token kept encrypted and the window's result on record."""
        self.assertEqual(self.setup(root, "do", "begin")[1]["state"], "done")
        r = subprocess.run([PY, "-I", "-B", "-c", "import sys; sys.path.insert(0, sys.argv[1]); import plugin_setup as ps, "
                            "ai_room as core; core.write_token(ps.token_path(sys.argv[2]), sys.stdin.read())",
                            str(root / "lib"), side],
                           input=token, capture_output=True, text=True, env=self.env, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        (self.room / "state" / f"setup-token-{side}.json").write_text(json.dumps(
            {"ok": True, "bot_id": bot or self.BOT, "app_id": self.APP_ID, "flags": 1 << 19, "problems": [], "open": False,
             "sealed": hashlib.sha256((self.room / f"{side}-bot.dpapi").read_bytes()).hexdigest()}), "utf-8")

    def asked(self, root, replies, *args, pre=""):
        """Run plugin_setup with args in one Python, Discord answered from replies {path: reply} (or
        {"METHOD path": reply}; "other ..." for a call made with another token); a reply "401", "403",
        "404" or "500" fails as Discord would, "429" is too fast, "offline" no network, "204" is an
        empty answer, {"seq": [...]} answers each in turn. `pre` is run first (more stand-ins).
        Returns (exit code, the answer, calls [method, path, with the kept token, and the body when
        one was sent])."""
        prog = "\n".join([
            "import sys, json; sys.path.insert(0, sys.argv[1]); import plugin_setup as ps, plugin_life as pl, ai_room as core",
            "plan = json.loads(sys.stdin.read()); calls = []",
            "def api(tok, method, path, body=None, files=None):",
            "    calls.append([method, path, tok == plan['token']] + ([body] if body is not None else []))",
            "    key = method + ' ' + path",
            "    who = '' if tok == plan['token'] else 'other '",
            "    reply = plan['replies'][next(k for k in (who + key, who + path, key, path) if k in plan['replies'])]",
            "    if isinstance(reply, dict) and 'seq' in reply:",
            "        reply = reply['seq'].pop(0) if len(reply['seq']) > 1 else reply['seq'][0]",
            "    if reply == '204': return None",
            "    if reply in ('401', '403', '404', '500'): raise RuntimeError('Discord ' + reply + ': {\"message\": \"x\", \"code\": 0}')",
            "    if reply == '429': raise core.RateLimited(2.0)",
            "    if reply == 'offline': raise OSError('no route')",
            "    return reply",
            "core.api = api",
            pre,
            "res = ps.run(plan['args'])",
            "print(json.dumps([ps.exit_code(res), res, calls], ensure_ascii=False))"])
        plan = {"token": FAKE_TOKEN, "replies": replies, "args": list(args)}
        r = subprocess.run([PY, "-I", "-B", "-c", prog, str(root / "lib")], input=json.dumps(plan),
                           capture_output=True, text=True, encoding="utf-8", env=self.env, timeout=120)
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        self.assert_no_leak(r.stdout)
        rc, out, calls = json.loads(r.stdout)
        self.assert_shape(out)
        return rc, out, calls

    def test_the_server_link_in_its_forms(self):
        root = self.plugin("claude")
        self.setup(root, "do", "begin")
        rc, out = self.setup(root, "check", "--step", "2")
        self.assertEqual((rc, out["step"], out["state"], out["facts"]["guild"]), (0, 2, "todo", None), out)
        link = f"https://discord.com/channels/{self.GUILD}/100000000000000002"
        rc, out = self.setup(root, "do", "guild", "--link", link)
        self.assertEqual((rc, out["step"], out["state"], out["facts"]["guild"]), (0, 2, "done", self.GUILD), out)
        self.assertEqual(self.progress(), {"begun": self.progress()["begun"], "guild": self.GUILD}, "the ID only, not the link")
        rc, out = self.setup(root, "check", "--step", "2")
        self.assertEqual((out["state"], out["facts"]["guild"]), ("done", self.GUILD))
        other = "100000000000000007"
        good = [(f"https://discord.com/channels/{other}", other, None),
                (f"https://ptb.discord.com/channels/{other}/100000000000000002/100000000000000003", other, "100000000000000002"),
                (f"https://canary.discordapp.com/channels/{other}/", other, None),
                (f" <https://discord.com/channels/{other}/100000000000000002?x=1> \n", other, "100000000000000002"),
                (f"discord.com/channels/{other}", other, None),
                (f"  {other}\n", other, None)]
        bad = [("", "empty"), ("https://discord.gg/abcDEF12", "invite"), ("discord.com/invite/abcDEF12", "invite"),
               ("https://discord.com/channels/@me/100000000000000002", "dm"),
               (f"https://discord.com/oauth2/authorize?client_id={self.BOT}&scope=bot", "bot_invite"),
               (f"https://discord.com/developers/applications/{self.BOT}/bot", "portal"),
               (f"https://example.com/channels/{other}", "other_site"), ("https://discord.com/channels/abc", "bad_link"),
               ("https://discord.com/app", "bad_link"), ("12345", "bad_id"), ("9" * 20, "bad_id"),
               ("我的伺服器", "junk"), (FAKE_TOKEN, "junk")]
        cases = [text for text, *_ in good] + [text for text, _ in bad]
        out = self.code(root, "\n".join([
            "for text in json.loads(sys.stdin_cases):",
            "    r = ps.do_guild('claude', text)",
            "    print(json.dumps([r['state'], r['facts']['guild'], r['facts']['channel'], r['facts']['problem'], r['say'],",
            "                      pl.read_json(ps.progress_path('claude'), {}).get('guild')], ensure_ascii=False))",
        ]).replace("sys.stdin_cases", repr(json.dumps(cases))))
        rows = [json.loads(line) for line in out.splitlines()]
        self.assertEqual(len(rows), len(cases))
        for (text, guild, channel), (state, got, chan, problem, say, kept) in zip(good, rows):
            self.assertEqual((state, got, chan, problem, kept), ("done", guild, channel, None, guild), text)
        for (text, problem), (state, got, chan, named, say, kept) in zip(bad, rows[len(good):]):
            self.assertEqual((state, got, named, kept), ("stuck", None, problem, other), text)
            self.assertTrue(CJK.search(say))
        self.assertEqual(len({row[4] for row in rows[len(good):]}), len({p for _, p in bad}), "each kind has its own words")
        self.assert_no_leak(out)
        rc, out = self.setup(root, "do", "guild")
        self.assertEqual((rc, out["state"], out["facts"]["problem"]), (1, "stuck", "empty"))

    def test_the_panel_and_the_program_read_links_alike(self):
        """The mod test's LINK_SAMPLES (the JSON between its two marks), fed to parse_guild_link; and
        the panel's words for a link it cannot use are the program's, word for word."""
        mod = (REPO / "tests" / "mod" / "steps.test.tsx").read_text("utf-8")
        block = mod[mod.index("// samples-begin") + len("// samples-begin"):mod.index("] // samples-end")]
        samples = json.loads("[" + block + "]")
        self.assertGreater(len(samples), 20)
        root = self.plugin("claude")
        got = json.loads(self.code(root, "print(json.dumps([ps.parse_guild_link(t) for t in json.loads(sys.stdin_cases)]))"
                                   .replace("sys.stdin_cases", repr(json.dumps([s[0] for s in samples])))))
        for (text, *want), row in zip(samples, got):
            self.assertEqual(row, want, text)
        panel = (REPO / "claude" / "panel" / "register.tsx").read_text("utf-8")
        table = panel[panel.index("const LINK_PROBLEMS"):]
        table = table[:table.index("\n}\n")]
        words = dict(re.findall(r"^\s+(\w+): '([^']*)',?$", table, re.M))
        theirs = json.loads(self.code(root, "print(json.dumps([ps.GUILD_PROBLEMS, ps.USE_PROBLEM], ensure_ascii=False))"))
        self.assertEqual(words, theirs[0])
        self.assertIn(f"const CHANNEL_PROBLEM = '{theirs[1]}'", panel)

    def test_the_server_and_channel_given_as_ids_only(self):
        root = self.plugin("claude")
        self.setup(root, "do", "begin")
        rc, out = self.setup(root, "do", "guild", f"--guild-id={self.GUILD}")
        self.assertEqual((rc, out["state"], out["facts"]["guild"]), (0, "done", self.GUILD), out)
        self.assertEqual(self.progress()["guild"], self.GUILD)
        wide = "".join(chr(0xFF10 + int(c)) for c in "100000000000000007")
        for bad in ("abc", "12345", "9" * 20, wide, wide.replace("１", "1", 1), f"https://discord.com/channels/{self.GUILD}"):
            rc, out = self.setup(root, "do", "guild", f"--guild-id={bad}")
            self.assertEqual((rc, out["state"], out["facts"]["guild"], out["facts"]["problem"]), (1, "stuck", None, "bad_id"), bad)
            self.assertNotIn(bad, out["say"])
            self.assertEqual(self.progress()["guild"], self.GUILD, "kept as it was")
        # A server pasted in full-width digits was taken as an ID before: not any more.
        rc, out = self.setup(root, "do", "guild", "--link", wide)
        self.assertEqual((out["state"], self.progress()["guild"]), ("stuck", self.GUILD), out)
        # The channel: its ID, and the server its link named; a server link alone is not a channel.
        got = json.loads(self.code(root, "\n".join([
            f"g = {self.GUILD!r}",
            "print(json.dumps([ps.use_ids('100000000000000035', None, g), ps.use_ids('100000000000000035', g, g),",
            "                  ps.use_ids('100000000000000035', '100000000000000007', g), ps.use_ids('x', None, g),",
            f"                  ps.use_ids('100000000000000035', {wide!r}, g),",
            "                  ps.parse_use('https://discord.com/channels/' + g, g),",
            "                  ps.parse_use('https://discord.com/channels/' + g + '/abc', g), ps.parse_use(' 100000000000000035 ', g)],",
            "                 ensure_ascii=False))"])))
        use = got[3][1]
        self.assertEqual(got, [["100000000000000035", None], ["100000000000000035", None],
                               [None, "這個頻道在別的伺服器（100000000000000007），不是 " + self.GUILD + "。"], [None, use],
                               [None, use], [None, use], [None, use], ["100000000000000035", None]])
        self.assertIn("頻道", use)

    def test_the_second_flow_keeps_the_server_already_set_up(self):
        root = self.plugin("claude")
        self.room.mkdir(parents=True)
        (self.room / "config.json").write_text(json.dumps({"guild": self.GUILD}), "utf-8")
        self.setup(root, "do", "begin")
        rc, out = self.setup(root, "check", "--step", "2")
        self.assertEqual((out["state"], out["facts"]["guild"], out["facts"]["flow"]), ("done", self.GUILD, "second"), out)
        self.assertIn("沿用", out["say"])
        rc, out = self.setup(root, "do", "guild", "--link", f"https://discord.com/channels/{self.GUILD}")
        self.assertEqual(out["state"], "done", out)
        rc, out = self.setup(root, "do", "guild", "--link", "100000000000000007")
        self.assertEqual((rc, out["state"], out["facts"]["guild"]), (1, "stuck", self.GUILD), out)
        self.assertIn("100000000000000007", out["say"])
        self.assertIn(self.GUILD, out["say"])
        self.assertNotIn("guild", self.progress(), "config.json's server is used, not kept again")
        self.assertEqual(json.loads((self.room / "config.json").read_text("utf-8")), {"guild": self.GUILD})

    def test_the_permission_numbers(self):
        root = self.plugin("claude")
        out = json.loads(self.code(root, "print(json.dumps([ps.BASE_PERMISSIONS, ps.needed_permissions('first', False), "
                                         "ps.needed_permissions('first', True), ps.needed_permissions('second', False), "
                                         "ps.permission_names(ps.needed_permissions('first', True))], ensure_ascii=False))"))
        self.assertEqual(out[:4], [309237746752, 309237746768, 309506182224, 309237746752])
        self.assertEqual(out[4], ["檢視頻道", "傳送訊息", "讀取訊息歷史", "新增反應", "附加檔案", "在討論串中傳送訊息",
                                  "建立公開討論串", "管理頻道", "管理身分組"])

    def invite_query(self, url):
        from urllib.parse import parse_qs, urlsplit
        parts = urlsplit(url)
        self.assertEqual(f"{parts.scheme}://{parts.netloc}{parts.path}", "https://discord.com/oauth2/authorize")
        return {k: v[0] for k, v in parse_qs(parts.query).items()}

    def test_the_invite_waits_for_the_server_and_the_token(self):
        root = self.plugin("claude")
        self.setup(root, "do", "begin")
        rc, out = self.setup(root, "invite-url")
        self.assertEqual((rc, out["step"], out["state"], out["facts"]["invite_url"]), (0, 5, "todo", None), out)
        self.assertIn("第 2 步", out["say"])
        self.setup(root, "do", "guild", "--link", self.GUILD)
        for args in (["invite-url"], ["check", "--step", "5"]):
            rc, out = self.setup(root, *args)
            self.assertEqual((rc, out["state"], out["facts"]["invite_url"]), (0, "todo", None), out)
            self.assertIn("第 4 步", out["say"])
            self.assertEqual(out["action"]["id"], "token-window")

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI")
    def test_the_invite_link_and_its_rights(self):
        root = self.plugin("claude")
        self.token_done(root)
        self.setup(root, "do", "guild", "--link", f"https://discord.com/channels/{self.GUILD}")
        rc, out = self.setup(root, "invite-url")
        self.assertEqual((rc, out["state"], out["action"]["args"]), (0, "todo", ["check", "--step", "5", "--side", "claude"]))
        self.assertEqual(self.invite_query(out["facts"]["invite_url"]),
                         {"client_id": self.APP_ID, "scope": "bot", "permissions": "309237746768",
                          "guild_id": self.GUILD, "disable_guild_select": "true"})
        self.assertIn("管理頻道", out["say"])
        self.assertNotIn("管理身分組", out["say"])
        rc, out = self.setup(root, "invite-url", "--with-manager")
        self.assertEqual(self.invite_query(out["facts"]["invite_url"])["permissions"], "309506182224")
        self.assertEqual(out["action"]["args"][-1], "--with-manager", "the check asks for the same rights")
        self.assertIn("管理身分組", out["say"])
        # config.json says the manager runs on this side (here the first side wrote it): Manage Roles too.
        (self.room / "config.json").write_text(json.dumps({"guild": self.GUILD, "manage_roles": "claude"}), "utf-8")
        prog = self.progress()
        prog["config_written"] = True
        (self.room / "state" / "setup-claude.json").write_text(json.dumps(prog), "utf-8")
        rc, out = self.setup(root, "invite-url")
        self.assertEqual(self.invite_query(out["facts"]["invite_url"])["permissions"], "309506182224")
        # The second side: the channel is made already, so no Manage Channels.
        prog.pop("config_written")
        (self.room / "state" / "setup-claude.json").write_text(json.dumps(prog), "utf-8")
        (self.room / "config.json").write_text(json.dumps({"guild": self.GUILD}), "utf-8")
        rc, out = self.setup(root, "invite-url")
        self.assertEqual((out["facts"]["flow"], self.invite_query(out["facts"]["invite_url"])["permissions"]),
                         ("second", "309237746752"))
        self.assert_no_leak(json.dumps(out))

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI")
    def test_step5_done_when_the_bot_is_in_with_its_rights(self):
        root = self.plugin("claude")
        self.token_done(root)
        self.setup(root, "do", "guild", "--link", self.GUILD)
        before = {p: p.read_bytes() for p in self.room.rglob("*") if p.is_file()}
        rc, out, calls = self.asked(root, self.guild_replies(), "check", "--step", "5")
        self.assertEqual((rc, out["step"], out["state"], out["action"]), (0, 5, "done", None), out)
        g = self.GUILD
        self.assertEqual(calls, [["GET", f"/guilds/{g}", True], ["GET", f"/guilds/{g}/members/{self.BOT}", True],
                                 ["GET", f"/guilds/{g}/roles", True]])
        self.assertEqual((out["facts"]["missing"], out["facts"]["in_guild"], out["facts"]["admin"]), ([], True, False))
        self.assertIn("我的 AI 討論室", out["say"])
        self.assertEqual({p: p.read_bytes() for p in self.room.rglob("*") if p.is_file()}, before, "a check writes nothing")
        # The rights from @everyone count as well.
        rc, out, _ = self.asked(root, self.guild_replies(member={"roles": []}, roles=[
            {"id": g, "permissions": "309237746752"}, {"id": "100000000000000022", "permissions": "16"}]), "check", "--step", "5")
        self.assertEqual((out["state"], out["facts"]["missing"]), ("todo", ["管理頻道"]), out)

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI")
    def test_step5_names_each_missing_right_and_gives_the_link_again(self):
        root = self.plugin("claude")
        self.token_done(root)
        self.setup(root, "do", "guild", "--link", self.GUILD)
        g = self.GUILD
        weak = {"id": "100000000000000021", "permissions": str(309237746752 - (1 << 11) - (1 << 35))}
        strong = {"id": "100000000000000023", "permissions": str((1 << 41) - 1)}  # every right, but not the Bot's role
        rc, out, _ = self.asked(root, self.guild_replies(roles=[self.EVERYONE_ROLE, weak, strong]), "check", "--step", "5")
        self.assertEqual((rc, out["state"], out["action"]["id"]), (0, "todo", "check-5"), out)
        self.assertEqual(out["facts"]["missing"], ["傳送訊息", "建立公開討論串", "管理頻道"])
        for name in out["facts"]["missing"]:
            self.assertIn(name, out["say"])
        self.assertEqual(self.invite_query(out["facts"]["invite_url"])["permissions"], "309237746768")
        rc, out, _ = self.asked(root, self.guild_replies(), "check", "--step", "5", "--with-manager")
        self.assertEqual((out["state"], out["facts"]["missing"], out["action"]["args"][-1]),
                         ("todo", ["管理身分組"], "--with-manager"), out)
        # Administrator, or owning the server, counts as every right.
        admin = {"id": "100000000000000021", "permissions": str(1 << 3)}
        rc, out, _ = self.asked(root, self.guild_replies(roles=[self.EVERYONE_ROLE, admin]), "check", "--step", "5", "--with-manager")
        self.assertEqual((out["state"], out["facts"]["admin"]), ("done", True), out)
        owner = {"id": g, "name": "x", "owner_id": self.BOT}
        rc, out, _ = self.asked(root, self.guild_replies(info=owner, member={"roles": []}, roles=[self.EVERYONE_ROLE]),
                                "check", "--step", "5", "--with-manager")
        self.assertEqual(out["state"], "done", out)

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI")
    def test_step5_when_the_bot_is_not_in_the_server(self):
        root = self.plugin("claude")
        self.token_done(root)
        self.setup(root, "do", "guild", "--link", self.GUILD)
        g = self.GUILD
        for change, n_calls in (({f"/guilds/{g}": "403"}, 1), ({f"/guilds/{g}": "404"}, 1),
                                ({f"/guilds/{g}/members/{self.BOT}": "404"}, 2)):
            rc, out, calls = self.asked(root, {**self.guild_replies(), **change}, "check", "--step", "5")
            self.assertEqual((rc, out["state"], out["facts"]["in_guild"], out["action"]["id"]), (0, "todo", False, "check-5"), out)
            self.assertEqual(len(calls), n_calls)
            self.assertIn("不在", out["say"])
            self.assertEqual(self.invite_query(out["facts"]["invite_url"])["guild_id"], g)

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI")
    def test_step5_when_discord_says_no(self):
        root = self.plugin("claude")
        self.token_done(root)
        self.setup(root, "do", "guild", "--link", self.GUILD)
        g = self.GUILD
        cases = [("401", "stuck", "token-window", "不能用"), ("429", "waiting", "check-5", "太快"),
                 ("offline", "stuck", "check-5", "連不到"), ("500", "stuck", "check-5", "錯誤")]
        for reply, state, button_id, words in cases:
            rc, out, _ = self.asked(root, {f"/guilds/{g}": reply}, "check", "--step", "5")
            self.assertEqual((out["state"], out["action"]["id"]), (state, button_id), reply)
            self.assertIn(words, out["say"], reply)
        rc, out, _ = self.asked(root, self.guild_replies(info={"id": "100000000000000007", "name": "x"}), "check", "--step", "5")
        self.assertEqual(out["state"], "stuck", "another server's answer is not taken")


    # -------------------------------------------------------------- step 6: #ai-room, and who the owner is

    CHANNEL = "100000000000000031"
    NOTICE = "100000000000000033"
    ROSTER = NOTICE  # started from the instruction: Discord gives a thread started from a message its ID
    OWNER = "100000000000000050"
    FRIEND = "100000000000000051"
    OTHER_BOT = "100000000000000052"

    def room_files(self):
        return {p: p.read_bytes() for p in self.room.rglob("*") if p.is_file() and p.suffix != ".lock"}

    def step5_done(self, root):
        self.token_done(root)
        self.setup(root, "do", "guild", "--link", self.GUILD)

    def made_replies(self):
        g, c = self.GUILD, self.CHANNEL
        return {f"GET /guilds/{g}/channels": [], f"GET /guilds/{g}/threads/active": {"threads": []},
                f"POST /guilds/{g}/channels": {"id": c, "type": 0, "guild_id": g, "name": "ai-room"},
                f"GET /channels/{c}/threads/archived/public": {"threads": [], "has_more": False},
                f"POST /channels/{c}/messages/{self.NOTICE}/threads": {"id": self.NOTICE, "type": 11, "parent_id": c},
                f"POST /channels/{c}/messages": {"id": self.NOTICE, "channel_id": c}}

    def msg(self, mid, author, content, bot=False, **more):
        a = {"id": author, "username": f"user{author[-2:]}", "global_name": f"名字{author[-2:]}"}
        if bot:
            a["bot"] = True
        return {"id": mid, "type": 0, "author": a, "content": content, **more}

    def messages_path(self):
        return f"/channels/{self.CHANNEL}/messages?after={self.NOTICE}&limit=100"

    def channel_made(self, root):
        """Steps 1 to 5 done and #ai-room made, with the instruction posted."""
        self.step5_done(root)
        rc, out, _ = self.asked(root, {**self.made_replies(), self.messages_path(): []}, "do", "channel")
        self.assertEqual(out["state"], "waiting", out)

    def claims(self):
        """After the instruction: Bots' !我 first, a webhook's, a person's hello, then the owner's
        ！我 (full width), then a friend's !我. Not in order, as Discord may send them."""
        return [self.msg("100000000000000045", self.FRIEND, "!我"),
                self.msg("100000000000000041", self.OTHER_BOT, "!我", bot=True),
                self.msg("100000000000000044", self.OWNER, " ！我 "),
                self.msg("100000000000000042", "100000000000000053", "!我", webhook_id="100000000000000054"),
                self.msg("100000000000000043", self.FRIEND, "大家好"),
                self.msg("100000000000000040", self.BOT, "!我", bot=True)]

    def assert_lf(self, path):
        data = path.read_bytes()
        self.assertNotIn(b"\r\n", data, path)
        return json.loads(data)

    def test_step6_waits_for_steps_2_and_4(self):
        root = self.plugin("claude")
        self.setup(root, "do", "begin")
        for args in (["check", "--step", "6"], ["do", "channel"], ["do", "confirm-owner", "--user", self.OWNER]):
            rc, out = self.setup(root, *args)
            self.assertEqual((rc, out["step"], out["state"]), (0, 6, "todo"), out)
            self.assertIn("第 2 步", out["say"])
        self.assertEqual(set(self.progress()), {"begun"})
        self.assertFalse((self.room / "config.json").exists())
        rc, out = self.setup(root, "do", "confirm-owner")
        self.assertEqual((rc, out["facts"]), (2, {"usage": True}), "--user is needed")

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI")
    def test_the_channel_thread_and_instruction_exactly(self):
        root = self.plugin("claude")
        self.step5_done(root)
        rc, out, calls = self.asked(root, {}, "check", "--step", "6")
        self.assertEqual((rc, out["step"], out["state"], calls), (0, 6, "todo", []), out)
        self.assertEqual(out["action"]["args"], ["do", "channel", "--side", "claude"])
        before = self.progress()
        rc, out, calls = self.asked(root, {**self.made_replies(), self.messages_path(): []}, *out["action"]["args"])
        g, c = self.GUILD, self.CHANNEL
        made = re.fullmatch(r"Discord AI 討論室：Claude 和 Codex 的對話在這裡討論（設定程式建的私人頻道）（設定編號 ([0-9a-f]{16})）",
                            calls[0][3]["topic"])
        self.assertTrue(made, calls[0])  # the attempt's id, written down before the channel was made
        nonce = calls[4][3].get("nonce", "")  # after the channel, active, archived, active again
        self.assertTrue(re.fullmatch(r"[0-9a-f]{16}", nonce), calls[4])
        note = self.assert_lf(self.room / "state" / "room-setup.json")["rooms"][g]
        self.assertEqual((note["intents"], note["past"][0], len(note["past"])), ({}, made.group(1), 3), "each attempt done")
        self.assertEqual(note["past"][1], nonce, "the instruction is sent first, its attempt's id as its nonce")
        self.assertEqual(calls, [
            ["POST", f"/guilds/{g}/channels", True,
             {"name": "ai-room", "type": 0,
              "topic": f"Discord AI 討論室：Claude 和 Codex 的對話在這裡討論（設定程式建的私人頻道）（設定編號 {made.group(1)}）",
              "permission_overwrites": [{"id": g, "type": 0, "allow": "0", "deny": "1024"},
                                        {"id": self.BOT, "type": 1, "allow": "309237746752", "deny": "0"}]}],
            ["GET", f"/guilds/{g}/threads/active", True],  # no 名冊 under it yet: one is made
            ["GET", f"/channels/{c}/threads/archived/public", True],
            ["GET", f"/guilds/{g}/threads/active", True],  # read again: one may have moved meanwhile
            ["POST", f"/channels/{c}/messages", True,
             {"content": "[設定]→[JJ]：這是 Discord AI 討論室的私人頻道，只有你和機器人看得到。"
                         f"請在這個頻道打 !我 送出，設定面板會問你那是不是你。（設定編號 {nonce}）",
              "allowed_mentions": {"parse": []}, "nonce": nonce, "enforce_nonce": True}],
            # The roster thread: always 名冊 (shared by every computer and version), started from the
            # instruction, so its ID is the instruction's, known before it is made.
            ["POST", f"/channels/{c}/messages/{self.NOTICE}/threads", True, {"name": "名冊", "auto_archive_duration": 10080}],
            ["GET", self.messages_path(), True]])
        self.assertEqual((rc, out["state"], out["action"]["id"]), (0, "waiting", "check-6"), out)
        self.assertIn("!我", out["say"])
        self.assertEqual(out["facts"]["channel_link"], f"https://discord.com/channels/{g}/{c}")
        self.assertEqual(self.progress(), {**before, "channel": c, "roster": self.ROSTER, "notice": self.NOTICE,
                                           "channel_made": True, "channel_guild": g, "attempts": {
                                               "channel": note["past"][0], "roster": note["past"][2], "notice": nonce}})
        for name in ("config.json", "sides.json", "allow.json"):
            self.assertFalse((self.room / name).exists(), f"{name}: nothing is written before the owner says so")
        # Pressed again: nothing is made twice; the channel is only looked at.
        rc, out, calls = self.asked(root, {f"/channels/{c}": {"id": c}, self.messages_path(): []}, "do", "channel")
        self.assertEqual([x[:2] for x in calls], [["GET", f"/channels/{c}"], ["GET", self.messages_path()]])
        self.assertEqual(out["state"], "waiting")

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI")
    def test_making_the_channel_goes_on_where_it_stopped(self):
        root = self.plugin("claude")
        self.step5_done(root)
        c = self.CHANNEL
        thread = f"/channels/{c}/messages/{self.NOTICE}/threads"
        rc, out, calls = self.asked(root, {**self.made_replies(), f"POST {thread}": "403"}, "do", "channel")
        self.assertEqual((rc, out["state"], out["action"]["id"]), (1, "stuck", "channel"), out)
        self.assertIn("建立公開討論串", out["say"])
        self.assertEqual((self.progress()["channel"], self.progress()["notice"]), (c, self.NOTICE),
                         "the channel and instruction made are kept, so they are not made twice")
        self.assertNotIn("roster", self.progress())
        rc, out, calls = self.asked(root, {**self.made_replies(), f"/channels/{c}": {"id": c}, self.messages_path(): []},
                                    "do", "channel")
        self.assertEqual([x[:2] for x in calls], [["GET", f"/channels/{c}"],  # Discord said no: nothing to look for
                                                  ["GET", f"/guilds/{self.GUILD}/threads/active"],
                                                  ["GET", f"/channels/{c}/threads/archived/public"],
                                                  ["GET", f"/guilds/{self.GUILD}/threads/active"],
                                                  ["POST", thread], ["GET", self.messages_path()]])
        # The channel was deleted in Discord: made again.
        rc, out, calls = self.asked(root, {**self.made_replies(), f"/channels/{c}": "404", self.messages_path(): []},
                                    "do", "channel")
        self.assertEqual([x[:2] for x in calls][:2], [["GET", f"/channels/{c}"], ["POST", f"/guilds/{self.GUILD}/channels"]])
        self.assertEqual(out["state"], "waiting", out)
        # Without Manage Channels, or no longer in the server: back to step 5.
        prog = self.progress()
        for key in ("channel", "roster", "notice"):
            prog.pop(key)
        (self.room / "state" / "setup-claude.json").write_text(json.dumps(prog), "utf-8")
        (self.room / "state" / "room-setup.json").unlink()  # and nothing shared with the other side
        for reply, state, button_id, words in (("403", "stuck", "channel", "管理頻道"), ("404", "todo", "check-5", "第 5 步"),
                                               ("429", "waiting", "channel", "太快"), ("401", "stuck", "token-window", "不能用"),
                                               ("offline", "stuck", "channel", "連不到")):
            rc, out, _ = self.asked(root, {f"GET /guilds/{self.GUILD}/channels": [],
                                           f"POST /guilds/{self.GUILD}/channels": reply}, "do", "channel")
            self.assertEqual((out["state"], out["action"]["id"]), (state, button_id), reply)
            self.assertIn(words, out["say"], reply)
        self.assertNotIn("channel", self.progress())
        # No answer at all: it may have been made. The next press looks for it by its id, makes none.
        rc, out, calls = self.asked(root, {f"GET /guilds/{self.GUILD}/channels": [],
                                           f"POST /guilds/{self.GUILD}/channels": {"id": c}}, "do", "channel")
        self.assertEqual((out["state"], out["action"]["id"], [x[:2] for x in calls]),
                         ("stuck", "channel-fresh", [["GET", f"/guilds/{self.GUILD}/channels"]]), out)

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI")
    def test_using_a_channel_the_owner_made(self):
        root = self.plugin("claude")
        self.step5_done(root)
        g, mine = self.GUILD, "100000000000000035"
        private = {"id": mine, "type": 0, "guild_id": g,
                   "permission_overwrites": [{"id": g, "type": 0, "allow": "0", "deny": str((1 << 10) | (1 << 11))}]}
        theirs = "100000000000000037"
        replies = {f"/channels/{mine}": private, f"/channels/{mine}/messages?limit=1": [],
                   f"/guilds/{g}/threads/active": {"threads": [
                       {"id": "100000000000000036", "name": "名冊", "parent_id": "100000000000000099"},
                       {"id": theirs, "name": "名冊", "parent_id": mine, "owner_id": self.BOT}]},
                   f"/channels/{mine}/threads/archived/public": {"threads": [], "has_more": False},
                   f"/channels/{theirs}": {"id": theirs, "type": 11, "guild_id": g, "parent_id": mine},
                   f"POST /channels/{mine}/messages": {"id": self.NOTICE},
                   f"/channels/{mine}/messages?after={self.NOTICE}&limit=100": []}
        bad = [("我的頻道", "看不懂"), (f"https://discord.com/channels/100000000000000007/{mine}", "別的伺服器"),
               (mine, "每個人都看得到", {f"/channels/{mine}": {**private, "permission_overwrites": []}}),
               (mine, "文字頻道", {f"/channels/{mine}": {**private, "type": 2}}),
               (mine, "不在伺服器", {f"/channels/{mine}": {**private, "guild_id": "100000000000000007"}}),
               (mine, "看不到", {f"/channels/{mine}": "403"}),
               (mine, "讀取訊息歷史", {f"/channels/{mine}/messages?limit=1": "403"})]
        for text, words, *change in bad:
            rc, out, calls = self.asked(root, {**replies, **(change[0] if change else {})}, "do", "channel", "--use", text)
            self.assertEqual((rc, out["state"]), (1, "stuck"), text)
            self.assertIn(words, out["say"], text)
            self.assertFalse([x for x in calls if x[0] != "GET"], "nothing is posted to a channel not taken")
            self.assertNotIn("channel", self.progress())
        rc, out, calls = self.asked(root, replies, "do", "channel", "--use", f"https://discord.com/channels/{g}/{mine}")
        # The one 名冊 under it, made by this room's Bot: offered for the owner to confirm, nothing made or sent.
        self.assertEqual((out["state"], out["action"]["args"], out["facts"]["roster_pick"][0]["id"]),
                         ("todo", ["do", "channel", "--side", "claude", "--channel-id", theirs], theirs), out)
        self.assertEqual([x[:2] for x in calls], [["GET", f"/channels/{mine}"], ["GET", f"/channels/{mine}/messages?limit=1"],
                                                  ["GET", f"/guilds/{g}/threads/active"],
                                                  ["GET", f"/channels/{mine}/threads/archived/public"],
                                                  ["GET", f"/guilds/{g}/threads/active"],
                                                  ["GET", f"/channels/{mine}"]])
        rc, out, calls = self.asked(root, replies, *out["action"]["args"])
        self.assertEqual(out["state"], "waiting", out)
        self.assertEqual([x[:2] for x in calls], [["GET", f"/channels/{theirs}"], ["POST", f"/channels/{mine}/messages"],
                                                  ["GET", f"/channels/{mine}/messages?after={self.NOTICE}&limit=100"]])
        prog = self.progress()
        self.assertEqual((prog["channel"], prog["roster"], prog["notice"], prog["channel_made"]),
                         (mine, theirs, self.NOTICE, False), "the roster thread already under it is used")

    BASE = 309237746752  # the rights setup gives a Bot or the owner in #ai-room

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI")
    def test_a_channel_the_owner_made_keeps_what_he_set_there(self):
        root = self.plugin("claude")
        self.step5_done(root)
        g, mine = self.GUILD, "100000000000000035"
        own = {"id": self.OWNER, "type": 1, "allow": str(1 << 13), "deny": str((1 << 11) | (1 << 17))}
        others = [{"id": g, "type": 0, "allow": "0", "deny": "1024"},
                  {"id": self.FRIEND, "type": 1, "allow": str(1 << 13), "deny": str(1 << 11)},
                  {"id": "100000000000000023", "type": 0, "allow": "0", "deny": str(1 << 15)}]
        private = {"id": mine, "type": 0, "guild_id": g, "permission_overwrites": [*others, own]}
        replies = {f"/channels/{mine}": private, f"/channels/{mine}/messages?limit=1": [],
                   f"/guilds/{g}/threads/active": {"threads": [
                       {"id": "100000000000000037", "name": "名冊", "parent_id": mine, "owner_id": self.BOT}]},
                   f"/channels/{mine}/threads/archived/public": {"threads": [], "has_more": False},
                   "/channels/100000000000000037": {"id": "100000000000000037", "type": 11, "guild_id": g, "parent_id": mine},
                   f"POST /channels/{mine}/messages": {"id": self.NOTICE},
                   f"/channels/{mine}/messages?after={self.NOTICE}&limit=100": [self.msg("100000000000000044", self.OWNER, "!我")],
                   f"PUT /channels/{mine}/permissions/{self.OWNER}": "204"}
        rc, out, _ = self.asked(root, replies, "do", "channel", "--use", mine)
        self.assertEqual(out["action"]["id"], "roster-use", out)
        rc, out, _ = self.asked(root, replies, *out["action"]["args"])
        self.assertEqual(out["action"]["id"], "confirm-owner", out)
        rc, out, calls = self.asked(root, replies, "do", "confirm-owner", "--user", self.OWNER, "--machine", "PC1")
        self.assertEqual(out["state"], "done", out)
        # Only his own setting is sent, with the rights missing added and his other choices kept;
        # the other members' and roles' settings are not sent at all, so they stay bit for bit.
        self.assertEqual([x for x in calls if x[0] != "GET"],
                         [["PUT", f"/channels/{mine}/permissions/{self.OWNER}", True,
                           {"type": 1, "allow": str((1 << 13) | self.BASE), "deny": str(1 << 17)}]])
        # No setting of his there yet: just the rights.
        got = json.loads(self.code(root, f"print(json.dumps(ps.overwrite_with({{'permission_overwrites': {others!r}}}, "
                                         f"{self.OWNER!r}, 1, ps.OWNER_PERMISSIONS)))"))
        self.assertEqual(got, {"type": 1, "allow": str(self.BASE), "deny": "0"})

    def other_side_at_step5(self, other, token=FAKE_TOKEN, bot=BOT):
        """The Codex side up to step 5 in the same shared folder (its own token window comes in a
        later version: the token is kept here as the window would, and step 4 is stood in for)."""
        self.assertEqual(self.setup(other, "do", "begin")[1]["state"], "done")
        r = subprocess.run([PY, "-I", "-B", "-c", "import sys; sys.path.insert(0, sys.argv[1]); import plugin_setup as ps, "
                            "ai_room as core; core.write_token(ps.token_path('codex'), sys.stdin.read())", str(other / "lib")],
                           input=token, capture_output=True, text=True, env=self.env, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        (self.room / "state" / "setup-token-codex.json").write_text(json.dumps(
            {"ok": True, "bot_id": bot, "app_id": self.APP_ID, "flags": 1 << 19, "problems": [], "open": False,
             "sealed": hashlib.sha256((self.room / "codex-bot.dpapi").read_bytes()).hexdigest()}), "utf-8")
        self.setup(other, "do", "guild", "--link", self.GUILD)

    STEP4 = "ps.check_step4 = lambda side: ps.answer(4, 'done', '第 4 步好了', {})"

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI")
    def test_both_sides_set_up_first_at_once_make_one_room(self):
        root, other = self.plugin("claude"), self.plugin("codex", tag="b")
        self.step5_done(root)
        self.other_side_at_step5(other)
        g, c = self.GUILD, self.CHANNEL
        shared = self.room / "state" / "room-setup.json"
        # A note left for another server is not this room.
        shared.parent.mkdir(parents=True, exist_ok=True)
        shared.write_text(json.dumps({"guild": "100000000000000007", "channel": c, "roster": self.ROSTER,
                                      "notice": self.NOTICE}), "utf-8")
        rc, out, calls = self.asked(root, {}, "check", "--step", "6")
        self.assertEqual((out["state"], out["facts"]["channel"], calls), ("todo", None, []), out)
        shared.unlink()
        # The other side is making the room right now: this side waits and makes nothing.
        held = hold_lock(self.room / "state" / "room-setup.lock")
        try:
            rc, out, calls = self.asked(root, self.made_replies(), "do", "channel")
            self.assertEqual((rc, out["state"], calls), (0, "waiting", []), out)
            self.assertIn("另一邊正在建", out["say"])
            rc, out, calls = self.asked(root, {}, "check", "--step", "6")
            self.assertEqual((out["state"], calls), ("waiting", []), "the panel keeps asking while it waits")
        finally:
            held.close()
        self.assertFalse(shared.exists())
        # This side makes it: kept for the other side as soon as each part exists.
        rc, out, calls = self.asked(root, {**self.made_replies(), self.messages_path(): []}, "do", "channel")
        self.assertEqual(out["state"], "waiting", out)
        note = self.assert_lf(shared)
        self.assertEqual((note["form"], list(note["rooms"])), (2, [g]), note)
        note = note["rooms"][g]
        self.assertEqual((note.pop("intents"), len(note.pop("past"))), ({}, 3), note)
        self.assertEqual(note, {"channel": c, "roster": self.ROSTER, "notice": self.NOTICE, "channel_made": True})
        # The other side, before anyone confirmed the owner: shown the same room, and pressing
        # "建 #ai-room 頻道" there makes nothing new and posts nothing.
        rc, out, calls = self.asked(other, {self.messages_path(): []}, "check", "--step", "6", pre=self.STEP4)
        self.assertEqual((out["state"], out["facts"]["channel"], out["facts"]["notice"]), ("waiting", c, self.NOTICE), out)
        rc, out, calls = self.asked(other, {f"/channels/{c}": {"id": c}, self.messages_path(): [], **self.made_replies()},
                                    "do", "channel", pre=self.STEP4)
        self.assertEqual((out["state"], [x for x in calls if x[0] != "GET"]), ("waiting", []), out)
        self.assertEqual([self.progress("codex").get(k) for k in ("channel", "roster", "notice")], [c, self.ROSTER, self.NOTICE])
        # The roster thread made by one side was cut short (say): the other side's press makes it once,
        # and the first side then uses that one too.
        self.code(root, "rooms = ps.read_rooms()\n"
                        f"rooms[{g!r}] = {{k: v for k, v in rooms[{g!r}].items() if k not in ('roster', 'notice')}}\n"
                        "ps.write_rooms(rooms)")
        for side in ("claude", "codex"):
            self.code(root, f"ps.save_progress({side!r}, {{k: v for k, v in ps.load_progress({side!r}).items() "
                            "if k not in ('roster', 'notice')})")
        rc, out, calls = self.asked(other, {f"/channels/{c}": {"id": c}, self.messages_path(): [], **self.made_replies()},
                                    "do", "channel", pre=self.STEP4)
        self.assertEqual([x[:2] for x in calls if x[0] != "GET"], [["POST", f"/channels/{c}/messages"],
                                                                  ["POST", f"/channels/{c}/messages/{self.NOTICE}/threads"]])
        rc, out, calls = self.asked(root, {f"/channels/{c}": {"id": c}, self.messages_path(): [], **self.made_replies()},
                                    "do", "channel")
        self.assertEqual(([x for x in calls if x[0] != "GET"], out["state"]), ([], "waiting"), out)
        # The owner confirmed on the other side, which had only looked (nothing of the room in its own
        # progress): config.json holds the shared room; the note goes, and this side follows
        # config.json (the second flow).
        self.code(root, "ps.save_progress('codex', {k: v for k, v in ps.load_progress('codex').items() "
                        "if k not in ('channel', 'roster', 'notice', 'channel_made')})")
        put = f"PUT /channels/{c}/permissions/{self.OWNER}"
        rc, out, _ = self.asked(other, {self.messages_path(): self.claims(), put: "403"},
                                "do", "confirm-owner", "--user", self.OWNER, "--machine", "PC1", pre=self.STEP4)
        self.assertEqual(out["state"], "done", out)
        cfg = json.loads((self.room / "config.json").read_text("utf-8"))
        self.assertEqual((cfg["main"], cfg["roster_thread"]), (c, self.ROSTER))
        self.assertFalse(shared.exists())
        self.assertEqual(self.setup(root, "check", "--step", "1")[1]["facts"]["flow"], "second")

    def test_an_unfinished_shared_room_note_goes_with_the_last_side(self):
        root = self.plugin("claude")
        self.setup(root, "do", "begin")
        note = self.room / "state" / "room-setup.json"
        note.write_text(json.dumps({"guild": self.GUILD, "channel": self.CHANNEL}), "utf-8")
        self.code(root, "pl.discord_call = lambda *a: None\npl.uninstall('claude')")
        self.assertFalse(note.exists())

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI")
    def test_step6_finds_the_first_person_who_typed_me(self):
        root = self.plugin("claude")
        self.channel_made(root)
        before = self.room_files()
        rc, out, calls = self.asked(root, {self.messages_path(): self.claims()}, "check", "--step", "6")
        self.assertEqual((rc, out["state"]), (0, "todo"), out)
        self.assertEqual(out["facts"]["claim"], {"id": self.OWNER, "name": "名字50", "username": "user50",
                                                 "message": "100000000000000044"})
        self.assertIn("名字50", out["say"])
        self.assertEqual(out["action"], {"id": "confirm-owner", "label": "是我",
                                         "args": ["do", "confirm-owner", "--side", "claude", "--user", self.OWNER]})
        self.assertEqual(calls, [["GET", self.messages_path(), True]])
        self.assertEqual(self.room_files(), before, "finding who it is writes nothing")
        # Only Bots, a webhook and talk: still waiting. Text unreadable: the intent is named.
        others = [m for m in self.claims() if m["author"]["id"] not in (self.OWNER, self.FRIEND)]
        rc, out, _ = self.asked(root, {self.messages_path(): others}, "check", "--step", "6")
        self.assertEqual((out["state"], out["facts"]["claim"], out["facts"]["unreadable"]), ("waiting", None, 0), out)
        self.assertNotIn("Message Content", out["say"])
        blank = [self.msg("100000000000000046", self.OWNER, "")]
        rc, out, _ = self.asked(root, {self.messages_path(): blank}, "check", "--step", "6")
        self.assertEqual((out["state"], out["facts"]["unreadable"]), ("waiting", 1))
        self.assertIn("Message Content Intent", out["say"])
        rc, out, _ = self.asked(root, {self.messages_path(): "404"}, "check", "--step", "6")
        self.assertEqual((out["state"], out["action"]["id"]), ("stuck", "channel"))
        self.assertEqual(self.room_files(), before)

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI")
    def test_step6_reads_on_past_a_full_page(self):
        root = self.plugin("claude")
        self.channel_made(root)
        talk = [self.msg(str(100000000000001000 + i), self.FRIEND, f"第 {i} 則") for i in range(100)]
        later = f"/channels/{self.CHANNEL}/messages?after=100000000000001099&limit=100"
        rc, out, calls = self.asked(root, {self.messages_path(): talk[::-1], later: [self.msg("100000000000002000", self.OWNER, "!我")]},
                                    "check", "--step", "6")
        self.assertEqual((out["state"], out["facts"]["claim"]["id"]), ("todo", self.OWNER), out)
        self.assertEqual(len(calls), 2)

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI")
    def test_confirm_owner_writes_config_once(self):
        root = self.plugin("claude")
        self.channel_made(root)
        before = self.room_files()
        found = {self.messages_path(): self.claims()}
        # Not the one who typed !我 first: nothing written.
        rc, out, calls = self.asked(root, found, "do", "confirm-owner", "--user", self.FRIEND)
        self.assertEqual((rc, out["state"], out["action"]["id"]), (1, "stuck", "check-6"), out)
        self.assertEqual(calls, [["GET", self.messages_path(), True]])
        self.assertEqual(self.room_files(), before)
        rc, out, calls = self.asked(root, found, "do", "confirm-owner", "--user", self.OWNER, "--machine", "PC 1")
        self.assertEqual((out["state"], calls), ("stuck", []), "a name with a space is refused")
        self.assertEqual(self.room_files(), before)
        # Adding the owner to the channel fails for a reason other than rights: nothing written.
        put = f"PUT /channels/{self.CHANNEL}/permissions/{self.OWNER}"
        rc, out, _ = self.asked(root, {**found, put: "500"}, "do", "confirm-owner", "--user", self.OWNER)
        self.assertEqual(out["state"], "stuck", out)
        self.assertEqual(self.room_files(), before)

        rc, out, calls = self.asked(root, {**found, put: "403"}, "do", "confirm-owner", "--user", self.OWNER, "--machine", "PC1")
        self.assertEqual((rc, out["state"], out["action"]), (0, "done", None), out)
        self.assertEqual(calls, [["GET", self.messages_path(), True],
                                 ["PUT", f"/channels/{self.CHANNEL}/permissions/{self.OWNER}", True,
                                  {"type": 1, "allow": "309237746752", "deny": "0"}]])
        self.assertIn("管理身分組", out["say"], "why the owner was not added to the channel")
        cfg = self.assert_lf(self.room / "config.json")
        self.assertEqual(cfg, {"guild": self.GUILD, "main": self.CHANNEL, "humans": [self.OWNER],
                               "allow": [self.OWNER], "machine": "PC1", "roster_thread": self.ROSTER},
                         "this side's Bot is let in by allow.json (taken away with the side), not by his file")
        self.assertEqual(json.loads((self.room / "allow.json").read_text("utf-8"))["bots"], {"claude": self.BOT})
        sides = json.loads((self.room / "sides.json").read_text("utf-8"))
        self.assertEqual(sides["sides"], {"claude": {"bot_id": self.BOT, "token_file": str(self.room / "claude-bot.dpapi")}})
        prog = self.progress()
        self.assertEqual((prog["config_written"], prog["owner"], prog["owner_added"], "config_pending" in prog),
                         (True, self.OWNER, False, False))
        written = (self.room / "config.json").read_bytes()
        # Done stays done without asking Discord; pressing again rewrites nothing; still the first flow.
        rc, out, calls = self.asked(root, {}, "check", "--step", "6")
        self.assertEqual((out["state"], calls), ("done", []), out)
        rc, out, calls = self.asked(root, {}, "do", "confirm-owner", "--user", self.FRIEND)
        self.assertEqual((out["state"], calls), ("done", []), out)
        rc, out, calls = self.asked(root, {}, "do", "channel")
        self.assertEqual((out["state"], calls), ("done", []), out)
        self.assertEqual((self.room / "config.json").read_bytes(), written)
        self.assertEqual(self.setup(root, "check", "--step", "1")[1]["facts"]["flow"], "first")
        # This side's Bot missing from sides.json: not done; "是我" again writes only that.
        sides_bytes = (self.room / "sides.json").read_bytes()
        (self.room / "sides.json").unlink()
        rc, out, calls = self.asked(root, {}, "check", "--step", "6")
        self.assertEqual((out["state"], out["action"]["args"][-2:], calls), ("todo", ["--user", self.OWNER], []), out)
        rc, out, calls = self.asked(root, {}, *out["action"]["args"])
        self.assertEqual((out["state"], calls), ("done", []), out)
        self.assertEqual(json.loads((self.room / "sides.json").read_bytes())["sides"], json.loads(sides_bytes)["sides"])
        self.assertEqual((self.room / "config.json").read_bytes(), written)
        # sides.json names this Bot with another token file (one the window never checked): not done
        # either; "是我" again points it at the saved one.
        self.code(root, f"pl.note_side('claude', {{'bot_id': {self.BOT!r}, 'token_file': {str(self.tmp / 'elsewhere.env')!r}}})")
        rc, out, calls = self.asked(root, {}, "check", "--step", "6")
        self.assertEqual((out["state"], out["action"]["id"]), ("todo", "confirm-owner"), out)
        rc, out, calls = self.asked(root, {}, *out["action"]["args"])
        self.assertEqual(out["state"], "done", out)
        self.assertEqual(json.loads((self.room / "sides.json").read_bytes())["sides"], json.loads(sides_bytes)["sides"])
        # The same for allow.json: the other side would not take this Bot's messages.
        (self.room / "allow.json").unlink()
        rc, out, calls = self.asked(root, {}, "check", "--step", "6")
        self.assertEqual((out["state"], out["action"]["id"], calls), ("todo", "confirm-owner", []), out)
        rc, out, calls = self.asked(root, {}, *out["action"]["args"])
        self.assertEqual((out["state"], calls), ("done", []), out)
        self.assertEqual(json.loads((self.room / "allow.json").read_text("utf-8"))["bots"], {"claude": self.BOT})
        # The core reads all it needs from it: the room, the owner, this side's Bot and its token.
        out = json.loads(self.code(root, "\n".join([
            "import ai_room as core; c = core.config()",
            "print(json.dumps([c['guild'], c['main'], c['humans'], c['allow'], c['machine'], c['roster_thread'],",
            "                  c['sides']['claude']['bot_id'], core.token_for('claude') == " + repr(FAKE_TOKEN) + "]))"])))
        self.assertEqual(out, [self.GUILD, self.CHANNEL, [self.OWNER], [self.OWNER, self.BOT], "PC1", self.ROSTER,
                               self.BOT, True])
        # He writes another Bot for this side into config.json: step 6 is no longer done; both named.
        cfg_mine = json.loads(written)
        (self.room / "config.json").write_text(json.dumps(dict(cfg_mine, sides={"claude": {"bot_id": "123456789012345678"}})), "utf-8")
        rc, out, calls = self.asked(root, {}, "check", "--step", "6")
        self.assertEqual((out["state"], out["action"]["id"], out["facts"]["bot_in_use"], calls),
                         ("todo", "switch-bot", "123456789012345678", []), out)
        (self.room / "config.json").write_bytes(written)
        # This side removed: its Bot is no longer let in; config.json (if left) is not edited.
        self.code(root, "pl.discord_call = lambda *a: None\npl.uninstall('claude')")
        if (self.room / "config.json").exists():
            self.assertEqual((self.room / "config.json").read_bytes(), written)
            self.assertEqual(self.core_view(root)[2], [self.OWNER])

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI")
    def test_confirm_owner_with_the_manager_here(self):
        root = self.plugin("claude")
        self.channel_made(root)
        put = f"PUT /channels/{self.CHANNEL}/permissions/{self.OWNER}"
        rc, out, _ = self.asked(root, {self.messages_path(): self.claims(), put: "204"},
                                "do", "confirm-owner", "--user", self.OWNER, "--with-manager")
        self.assertEqual(out["state"], "done", out)
        self.assertNotIn("管理身分組", out["say"])
        cfg = self.assert_lf(self.room / "config.json")
        self.assertEqual((cfg["manage_roles"], "relay_bots" in cfg), ("claude", False),
                         "the relay is the program's (allow.json), not written into his file")
        self.assertTrue(cfg["machine"] and not re.search(r"[\s\[\]()/@,]", cfg["machine"]), cfg["machine"])
        self.assertTrue(self.progress()["owner_added"])
        self.assertEqual(json.loads((self.room / "allow.json").read_text("utf-8"))["relay"], ["claude"])
        # One he wrote himself is kept beside it.
        mine = "100000000000000077"
        (self.room / "config.json").write_text(json.dumps(dict(cfg, relay_bots=[mine])), "utf-8")

        def relay(bot):
            """[the core's relay_bots, whether a slash command's answer by `bot` counts as the owner's]."""
            m = {"type": 20, "id": "1", "author": {"id": bot}, "interaction_metadata": {"user": {"id": self.OWNER}}}
            return json.loads(self.code(root, "import ai_room as core; c = core.config(); "
                                              f"print(json.dumps([c.get('relay_bots'), core._as_owner({m!r}, c) is not None]))"))
        self.assertEqual(relay(self.BOT), [[mine, self.BOT], True])
        rc, out, _ = self.asked(root, {}, "check", "--step", "6")
        self.assertEqual(out["state"], "done", out)
        # The relay missing from allow.json: not done; "是我" again puts it back.
        allow = self.room / "allow.json"
        allow.write_text(json.dumps({"bots": {"claude": self.BOT}}), "utf-8")
        rc, out, _ = self.asked(root, {}, "check", "--step", "6")
        self.assertEqual((out["state"], out["action"]["id"]), ("todo", "confirm-owner"), out)
        rc, out, _ = self.asked(root, {}, *out["action"]["args"])
        self.assertEqual((out["state"], json.loads(allow.read_text("utf-8"))["relay"]), ("done", ["claude"]), out)
        # This side's Bot switched: the relay follows it, the old one no longer counts.
        new = "140000000000000002"
        self.code(root, f"pl.allow_bot('claude', {new!r})")
        self.assertEqual(relay(self.BOT), [[mine, new], False])
        self.code(root, f"pl.allow_bot('claude', {self.BOT!r})")
        # This side removed: its Bot's relay goes with it; his own stays.
        self.code(root, "pl.discord_call = lambda *a: None\npl.uninstall('claude')")
        if not (self.room / "config.json").exists():  # the last side's own config.json may go: his stands in
            (self.room / "config.json").write_text(json.dumps(dict(cfg, relay_bots=[mine])), "utf-8")
        self.assertEqual(relay(self.BOT), [[mine], False])
        self.assertEqual(relay(mine)[1], True)

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI")
    def test_an_existing_config_is_never_touched(self):
        root = self.plugin("claude")
        self.channel_made(root)
        own = b'{"guild": "%s", "main": "100000000000000099", "humans": ["1"]}\r\n' % self.GUILD.encode()
        (self.room / "config.json").write_bytes(own)  # the owner's own, written meanwhile
        before = self.room_files()
        for args in (["do", "confirm-owner", "--user", self.OWNER], ["do", "channel"], ["check", "--step", "6"]):
            rc, out, calls = self.asked(root, {}, *args)
            self.assertEqual((out["state"], out["facts"]["flow"], calls), ("done", "second", []), args)
            self.assertIn("沿用", out["say"])
            self.assertEqual(out["facts"]["channel"], "100000000000000099")
        self.assertEqual(self.room_files(), before)
        self.assertFalse((self.room / "sides.json").exists())
        # Made between the look and the write: the writer still leaves it alone.
        out = self.code(root, "print(ps.write_config_once({'guild': 'x'}))")
        self.assertEqual(out.strip(), "False")
        out = self.code(root, "\n".join([  # it appears just after the look: the link into place fails
            "real = ps.Path.exists",
            "ps.Path.exists = lambda self: False if self.name == 'config.json' else real(self)",
            "print(ps.write_config_once({'guild': 'x'}))"]))
        self.assertEqual(out.strip(), "False")
        self.assertEqual((self.room / "config.json").read_bytes(), own)
        self.assertEqual(sorted(p.name for p in self.room.iterdir() if p.name.startswith("config")), ["config.json"])

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI")
    def test_a_config_written_before_a_crash_is_taken_as_this_sides(self):
        root = self.plugin("claude")
        self.channel_made(root)
        prog = self.progress()
        prog.update(owner=self.OWNER, owner_added=False, config_pending=True)
        (self.room / "state" / "setup-claude.json").write_text(json.dumps(prog), "utf-8")
        cfg = {"guild": self.GUILD, "main": self.CHANNEL, "humans": [self.OWNER], "allow": [self.OWNER, self.BOT],
               "machine": "PC1", "roster_thread": self.ROSTER}
        (self.room / "config.json").write_text(json.dumps(cfg), "utf-8")
        before = (self.room / "config.json").read_bytes()
        rc, out, calls = self.asked(root, {}, "do", "confirm-owner", "--user", self.OWNER)
        self.assertEqual((out["state"], calls), ("done", []), out)
        self.assertTrue(self.progress()["config_written"])
        self.assertNotIn("config_pending", self.progress())
        self.assertEqual((self.room / "config.json").read_bytes(), before)
        self.assertIn("claude", json.loads((self.room / "sides.json").read_text("utf-8"))["sides"])
        # Another channel in the config found: not this side's after all, left alone.
        prog = self.progress()
        prog.pop("config_written")
        prog["config_pending"] = True
        (self.room / "state" / "setup-claude.json").write_text(json.dumps(prog), "utf-8")
        (self.room / "config.json").write_text(json.dumps({**cfg, "main": "100000000000000099"}), "utf-8")
        rc, out, calls = self.asked(root, {}, "do", "confirm-owner", "--user", self.OWNER)
        self.assertEqual((out["state"], out["facts"]["flow"], calls), ("done", "second", []), out)
        self.assertNotIn("config_pending", self.progress())
        self.assertNotIn("config_written", self.progress())

    # -------------------------------------------------------------- steps 7 and 8; the second side

    SID = "0f1e2d3c-4b5a-4968-8776-655443322110"
    LABEL = "Claude-測試"
    ROSTER_MSG = "100000000000000060"
    TEST_MSG = "100000000000000061"
    HELPER_TOKEN = "MTAwMDAwMDAwMDAwMDAwMDUy" + ".Hx9pQw." + "Zr4TnWy7KpXe2sJcAo9uHf1iNg6DvBtEq8Vd0bLm"

    def room_done(self, root):
        """Steps 1 to 6 done on the first side: config.json, sides.json, the token."""
        self.channel_made(root)
        put = f"PUT /channels/{self.CHANNEL}/permissions/{self.OWNER}"
        rc, out, _ = self.asked(root, {self.messages_path(): self.claims(), put: "403"},
                                "do", "confirm-owner", "--user", self.OWNER, "--machine", "PC1")
        self.assertEqual(out["state"], "done", out)

    def register(self):
        """What `ai_room join-room` leaves: the registry entry and the roster message's ID."""
        (self.room / "registry.json").write_text(json.dumps({"version": 1, "sessions": [
            {"side": "claude", "session": self.SID, "label": self.LABEL, "threads": ["main"]}]}), "utf-8")
        (self.room / "state" / "roster-msg-claude.json").write_text(json.dumps({"id": self.ROSTER_MSG}), "utf-8")

    def waiter(self, started, pid=None, old=False):
        """What Claude's Stop hook leaves while this conversation waits for mail: its waiter (this
        test's own process stands in for it, so it is alive), begun at `started`, running the shared
        ai_room.py (`old`: as the waiters of 2.0.0 wrote it, without saying which file they run)."""
        path = self.room / "state" / "waiters" / f"{self.SID}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        note = {"token": "t", "pid": pid or os.getpid(), "started": started}
        if not old:
            note["files"] = {"ai_room.py": hashlib.sha256((self.room / "ai_room.py").read_bytes()).hexdigest()}
        path.write_text(json.dumps(note), "utf-8")

    def woke_by(self, root, mid, at=None):
        """What the core's waiter writes when it ends to wake this conversation with message `mid`
        (state/woke/<id>.json), at time `at` (now when not given)."""
        path = self.room / "state" / "woke" / f"{self.SID}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        data = json.loads(path.read_text("utf-8")) if path.exists() else {"wakes": []}
        data["wakes"].append({"t": time.time() if at is None else at, "ids": [f"{self.CHANNEL}:{mid}"]})
        path.write_text(json.dumps(data), "utf-8")

    def test_the_waiter_writes_down_what_woke_the_conversation(self):
        root = self.plugin("claude")
        self.setup(root, "do", "begin")
        (self.room / "state").mkdir(parents=True, exist_ok=True)
        self.register()
        items = [{"channel": self.CHANNEL, "id": self.TEST_MSG, "from": "設定", "tag": self.LABEL},
                 {"channel": self.CHANNEL, "n": 2}]  # a count of more, not one message: no ID
        out = self.code(root, "\n".join([
            "import ai_room as core, argparse",
            f"core.read_event = lambda: {{'session_id': {self.SID!r}}}",
            f"core.take_inbox = lambda sid: {items!r}",
            "class Host:\n    def alive(self): return True",
            "core.Host = Host",
            "core.summary = lambda items, busy=False: ''",
            "rc = core.cmd_wait(argparse.Namespace(side='claude', lifetime=30))",
            f"print(json.dumps([rc == core.WAKE, core.read_json(core.STATE / 'woke' / {self.SID + '.json'!r}, {{}}), "
            f"core.read_json(core.STATE / 'waiters' / {self.SID + '.json'!r}, {{}})]))"]))
        ok, rec, note = json.loads(out)
        self.assertTrue(ok)
        lib = root / "lib" / "ai_room.py"  # the waiter says which program it runs (setup looks for a replaced one)
        self.assertEqual(note["files"]["ai_room.py"], hashlib.sha256(lib.read_bytes()).hexdigest())
        self.assertEqual([w["ids"] for w in rec["wakes"]], [[f"{self.CHANNEL}:{self.TEST_MSG}"]])
        self.assertLess(abs(rec["wakes"][0]["t"] - time.time()), 60)

    # Discord answers the test's POST 3 seconds late, and the collector and the waiter were quicker:
    # the wake is written down (at the real time) before the answer comes back.
    LATE_ANSWER = "\n".join([
        "import time as _t, types as _types",
        "_api, _real, _late = core.api, _t.time, [0]",
        "ps.time = _types.SimpleNamespace(**{k: getattr(_t, k) for k in dir(_t) if not k.startswith('_')})",
        "ps.time.time = lambda: _real() + _late[0]",
        "def late(tok, method, path, body=None, files=None):",
        "    reply = _api(tok, method, path, body, files)",
        "    if method == 'POST':",
        "        p = pl.STATE / 'woke' / (SID + '.json'); p.parent.mkdir(parents=True, exist_ok=True)",
        "        p.write_text(json.dumps({'wakes': [{'t': _real(), 'waiter': 1, 'ids': [CH + ':' + reply['id']]}]}))",
        "        _late[0] = 3",
        "    return reply",
        "core.api = late"])

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI; the shortcut is Windows'")
    def test_step8_a_wake_before_discords_answer_counts_and_done_says_only_what_is_shown(self):
        root = self.plugin("claude")
        self.room_done(root)
        self.register()
        roster_path = f"/channels/{self.ROSTER}/messages/{self.ROSTER_MSG}"
        rc, out, _ = self.asked(root, {roster_path: {"id": self.ROSTER_MSG, "content": f"- 呼叫 @{self.LABEL}｜參加 主頻道"}},
                                "check", "--step", "7", "--session", self.SID)
        self.assertEqual(out["state"], "done", out)
        held = hold_lock(self.room / "state" / "receiver-claude.lock")
        try:
            self.starter(root)
            (self.room / "state" / "poll-cursor-claude.json").write_text(json.dumps({self.CHANNEL: self.NOTICE}), "utf-8")
            self.waiter(time.time() - 100)
            pre =f"SID, CH = {self.SID!r}, {self.CHANNEL!r}\n" + self.LATE_ANSWER
            rc, out, calls = self.asked(root, {f"POST /channels/{self.CHANNEL}/messages": {"id": self.TEST_MSG}},
                                        "check", "--step", "8", pre=pre)
            self.assertEqual([c[0] for c in calls], ["POST"], out)
            f = out["facts"]
            self.assertEqual((out["state"], f["woke"]), ("done", True), out)
            self.assertIs(f.get("active_after_wake"), False, out)
            self.assertNotIn("自己跑了一輪", out["say"], "no new turn is shown: not said")
            self.assertIn("要在桌面上看", out["say"])
            # A step of a turn finished after the wake (the check after each step touches busy/): went on.
            busy = self.room / "state" / "busy" / self.SID
            busy.parent.mkdir(parents=True, exist_ok=True)
            busy.write_bytes(b"")
            os.utime(busy, (time.time() + 2, time.time() + 2))
            rc, out, calls = self.asked(root, {}, "check", "--step", "8")
            self.assertEqual((out["state"], out["facts"]["active_after_wake"]), ("done", True), out)
            busy.unlink()
            # A turn ended after the wake (its Stop hook started a newer waiter): the owner may have
            # started it himself, so it is shown as activity after the wake, never as the wake's turn.
            self.waiter(time.time() + 2)
            rc, out, calls = self.asked(root, {}, "check", "--step", "8")
            self.assertEqual((out["state"], out["facts"]["woke"], out["facts"]["active_after_wake"], calls),
                             ("done", True, True, []), out)
            self.assertNotIn("resumed", out["facts"])
            self.assertIn("看到這個對話有活動", out["say"])
            self.assertNotIn("新的一輪", out["say"], "activity is not proof the wake started a turn")
            self.assertIn("要在桌面上看", out["say"])
        finally:
            held.close()

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI; the shortcut is Windows'")
    def test_step8_tests_a_conversation_in_a_thread_it_follows(self):
        root = self.plugin("claude")
        self.room_done(root)
        self.register()
        path = self.room / "registry.json"
        roster = json.loads(path.read_text("utf-8"))
        roster["sessions"][0]["threads"] = [self.ROSTER]
        path.write_text(json.dumps(roster), "utf-8")
        roster_path = f"/channels/{self.ROSTER}/messages/{self.ROSTER_MSG}"
        _, out, _ = self.asked(root, {roster_path: {"id": self.ROSTER_MSG, "content": f"- 呼叫 @{self.LABEL}"}},
                               "check", "--step", "7", "--session", self.SID)
        self.assertEqual(out["state"], "done", out)
        with hold_lock(self.room / "state" / "receiver-claude.lock"):
            self.starter(root)
            (self.room / "state" / "poll-cursor-claude.json").write_text(
                json.dumps({self.CHANNEL: self.NOTICE, self.ROSTER: self.NOTICE}), "utf-8")
            self.waiter(time.time() - 100)
            pre = f"SID, CH = {self.SID!r}, {self.ROSTER!r}\n" + self.LATE_ANSWER
            test_path = f"/channels/{self.ROSTER}/messages"
            _, out, calls = self.asked(root, {f"POST {test_path}": {"id": self.TEST_MSG}}, "check", "--step", "8", pre=pre)
            self.assertEqual([c[:2] for c in calls], [["POST", test_path]])
            self.assertTrue(out["facts"]["woke"], out)
            _, again, calls = self.asked(root, {}, "check", "--step", "8")
            self.assertTrue(again["facts"]["woke"], again)
            self.assertEqual(calls, [])

    def starter(self, root, *args):
        """`do start` in one Python with a stand-in for starting processes (its process is that
        Python, so it counts as just started). Returns (answer, starts)."""
        out = self.code(root, "\n".join([
            "import os; starts = []",
            "class Child: pid = os.getpid()",
            "def spawn(argv, **kw):",
            "    starts.append([argv, kw])",
            "    return Child()",
            "ps.spawn = spawn",
            f"print(json.dumps([ps.run(['do', 'start'] + {list(args)!r}), starts]))"]))
        return json.loads(out)

    def startup(self):
        return self.tmp / "appdata" / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI; the shortcut is Windows'")
    def test_a_whole_first_run_then_uninstall_leaves_only_the_owners_files(self):
        root = self.plugin("claude")
        self.room_done(root)
        roster_path = f"/channels/{self.ROSTER}/messages/{self.ROSTER_MSG}"
        # Step 7: not registered yet: the button that sends 加入 Discord into this chat.
        rc, out, calls = self.asked(root, {}, "check", "--step", "7", "--session", self.SID)
        self.assertEqual((rc, out["step"], out["state"], calls), (0, 7, "todo", []), out)
        self.assertEqual(out["action"], {"id": "join-room", "label": "登記這個對話",
                                         "args": ["check", "--step", "7", "--side", "claude", "--session", self.SID]})
        self.assertEqual(out["facts"]["prompt"], "加入 Discord")
        for bad in (["check", "--step", "7"], ["check", "--step", "7", "--session", "x"], ["check"],
                    ["check", "--step", "7", "--flow", "second", "--session", self.SID]):
            self.assertEqual(self.setup(root, *bad)[0], 2, bad)
        (self.room / "registry.json").write_text(json.dumps({"version": 1, "sessions": [
            {"side": "codex", "session": self.SID, "label": "Codex-x", "threads": ["main"]}]}), "utf-8")
        rc, out, _ = self.asked(root, {}, "check", "--step", "7", "--session", self.SID)
        self.assertEqual(out["state"], "todo", "the other side's conversation of that ID is not this one")
        self.register()
        rc, out, _ = self.asked(root, {roster_path: {"id": self.ROSTER_MSG, "content": "（目前沒有）"}},
                                "check", "--step", "7", "--session", self.SID)
        self.assertEqual(out["state"], "waiting", "the roster message does not show it yet")
        rc, out, _ = self.asked(root, {roster_path: "404"}, "check", "--step", "7", "--session", self.SID)
        self.assertEqual(out["state"], "waiting")
        self.assertNotIn("session", self.progress())
        shown = {roster_path: {"id": self.ROSTER_MSG, "content": f"[PC1-claude-名冊]→[JJ]：…\n- 呼叫 @{self.LABEL}｜參加 主頻道"}}
        rc, out, calls = self.asked(root, shown, "check", "--step", "7", "--session", self.SID)
        self.assertEqual((rc, out["state"], out["facts"]["label"]), (0, "done", self.LABEL), out)
        self.assertEqual(calls, [["GET", roster_path, True]])
        self.assertEqual((self.progress()["session"], self.progress()["label"]), (self.SID, self.LABEL))

        # Step 8: start: the shortcut, and one collector started on its own.
        rc, out, calls = self.asked(root, {}, "check", "--step", "8")
        self.assertEqual((out["state"], out["action"]["args"], calls), ("todo", ["do", "start", "--side", "claude"], []), out)
        out, starts = self.starter(root)
        self.assertEqual((out["state"], out["facts"]["shortcut"], out["facts"]["collecting"]), ("waiting", True, False), out)
        (argv, kw), = starts
        self.assertEqual(argv[1:], ["-B", str(self.room / "ai_room.py"), "serve", "--side", "claude"])
        self.assertEqual(kw, {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL,
                              "close_fds": True, "cwd": str(self.room), "creationflags": 0x08000000 | 0x200 | 0x01000000})
        link = self.startup() / "AI Room Claude (plugin).lnk"
        got = json.loads(self.code(root, f"print(json.dumps([pl.shell_link({str(link)!r}), pl.legacy_shortcuts('claude')]))"))
        self.assertEqual(got[0], [argv[0], subprocess.list2cmdline(argv[1:])], "the shortcut starts the same")
        self.assertEqual(got[1], [[], []], "the plugin's own shortcut is not the old way's")
        self.assertEqual(sorted(p.name for p in self.startup().iterdir()), [link.name])
        # Not running (the stand-in has ended): stuck, start again. A collector running: none started.
        rc, out, _ = self.asked(root, {}, "check", "--step", "8")
        self.assertEqual((out["state"], out["action"]["id"]), ("stuck", "start"), out)
        held = hold_lock(self.room / "state" / "receiver-claude.lock")
        try:
            out, starts = self.starter(root)
            self.assertEqual(starts, [], "never a second collector")
            self.assertEqual((out["state"], out["facts"]["collecting"]), ("waiting", True), out)
            self.assertIn("第一次看過", out["say"], "no test before the collector has looked at #ai-room once")
            (self.room / "state" / "poll-cursor-claude.json").write_text(json.dumps({self.CHANNEL: self.NOTICE}), "utf-8")
            sent = {f"POST /channels/{self.CHANNEL}/messages": {"id": self.TEST_MSG}}
            # The conversation is not waiting for mail (working, or its turn not ended): no test yet.
            rc, out, calls = self.asked(root, sent, "check", "--step", "8")
            self.assertEqual((out["state"], calls, out["facts"]["wake_sent"]), ("waiting", [], False), out)
            self.assertIn("這一輪結束", out["say"])
            ended = subprocess.run([PY, "-c", "import os; print(os.getpid())"], capture_output=True, text=True)
            self.waiter(time.time() - 100, pid=int(ended.stdout))  # its waiter's process has ended
            rc, out, calls = self.asked(root, sent, "check", "--step", "8")
            self.assertEqual((out["state"], calls), ("waiting", []), out)
            idle_since = time.time() - 100
            self.waiter(idle_since)
            rc, out, calls = self.asked(root, sent, "check", "--step", "8")
            nonce = calls[0][3].get("nonce", "") if calls and len(calls[0]) > 3 else ""
            self.assertTrue(re.fullmatch(r"[0-9a-f]{16}", nonce), calls)  # the intent's id, written down first
            self.assertEqual(calls, [["POST", f"/channels/{self.CHANNEL}/messages", True, {
                "content": f"[設定]→[{self.LABEL}]：這是設定面板送的叫醒測試。你被叫醒了，就表示 Discord 叫得到你。不用回覆。",
                "allowed_mentions": {"parse": []}, "nonce": nonce, "enforce_nonce": True}]])
            self.assertEqual((out["state"], out["facts"]["wake"]), ("waiting", None), out)
            self.assertEqual([out["facts"][k] for k in ("wake_sent", "delivered", "read", "woke")], [True, False, False, False])
            self.assertEqual(self.progress()["wake_test"], self.TEST_MSG)
            out = self.code(root, f"import ai_room as core; print(core.wakes(ps.WAKE_TEXT.format(label={self.LABEL!r}), "
                                  f"{self.BOT!r}, {self.BOT!r}, {self.LABEL!r}))")
            self.assertEqual(out.strip(), "True", "the core wakes that conversation with it, though its own Bot wrote it")
            inbox = self.room / "state" / "inbox" / f"{self.SID}.jsonl"
            inbox.parent.mkdir(parents=True)
            inbox.write_text(json.dumps({"channel": self.CHANNEL, "id": self.TEST_MSG}) + "\n", "utf-8")
            rc, out, calls = self.asked(root, {}, "check", "--step", "8")
            self.assertEqual((out["state"], out["facts"]["wake"], calls), ("waiting", "delivered", []), "sent once")
            self.assertEqual([out["facts"][k] for k in ("delivered", "read", "woke")], [True, False, False])
            # A turn ran (the owner typed in it), yet the test still waits in the inbox: not woken by it.
            self.waiter(time.time() + 2)
            rc, out, calls = self.asked(root, {}, "check", "--step", "8")
            self.assertEqual((out["state"], out["facts"]["woke"]), ("waiting", False), out)
            self.waiter(idle_since)  # back to the waiter that was waiting when the test went out
            inbox.unlink()
            # Only a record that it was read (as when someone asks for it): read, but not woken.
            shown = self.room / "state" / "read" / f"{self.SID}.json"
            shown.parent.mkdir(parents=True)
            shown.write_text(json.dumps({self.CHANNEL: [self.TEST_MSG]}), "utf-8")
            rc, out, calls = self.asked(root, {}, "check", "--step", "8")
            self.assertEqual((out["state"], out["facts"]["wake"], calls), ("waiting", "read", []), out)
            self.assertEqual([out["facts"][k] for k in ("delivered", "read", "woke")], [True, True, False])
            sent_at = self.progress()["wake_sent"]
            self.code(root, "ps.save_progress('claude', {**ps.load_progress('claude'), 'wake_sent': 1})")
            rc, out, _ = self.asked(root, {}, "check", "--step", "8")
            self.assertEqual((out["state"], out["action"]["id"]), ("stuck", "wake-again"), out)
            self.assertIn("讀到", out["say"])
            self.code(root, f"ps.save_progress('claude', {{**ps.load_progress('claude'), 'wake_sent': {sent_at}}})")
            # Read by hand, then a newer turn ended (a newer Stop waiter): read and a turn after it,
            # but nothing says a wake started that turn: not woken.
            self.waiter(time.time() + 2)
            rc, out, calls = self.asked(root, {}, "check", "--step", "8")
            self.assertEqual((out["state"], out["facts"]["woke"], out["facts"]["turn_after"]), ("waiting", False, True), out)
            self.waiter(idle_since)
            shown.unlink()
            # Told by its waiter, and a turn ran since, yet no record of a wake by the test: not woken.
            told = self.room / "state" / "notified" / f"{self.SID}.json"
            told.parent.mkdir(parents=True)
            told.write_text(json.dumps({f"{self.CHANNEL}:{self.TEST_MSG}": {"channel": self.CHANNEL, "id": self.TEST_MSG}}), "utf-8")
            self.waiter(time.time() + 2)
            rc, out, calls = self.asked(root, {}, "check", "--step", "8")
            self.assertEqual((out["state"], out["facts"]["woke"]), ("waiting", False), out)
            # A wake by another message, or one from before the test, is not this one.
            self.woke_by(root, "100000000000000999")
            self.woke_by(root, self.TEST_MSG, at=1)
            rc, out, calls = self.asked(root, {}, "check", "--step", "8")
            self.assertEqual((out["state"], out["facts"]["woke"]), ("waiting", False), out)
            # The core's waiter ended to wake it with the test message.
            self.woke_by(root, self.TEST_MSG)
            rc, out, calls = self.asked(root, {}, "check", "--step", "8")
            self.assertEqual((rc, out["state"], out["facts"]["wake"], calls), (0, "done", "woke", []), out)
            self.assertEqual([out["facts"][k] for k in ("delivered", "read", "woke")], [True, False, True])
            self.assertIn(f"@{self.LABEL} 測試", out["say"], "the owner's own try is offered")
            self.assertTrue(self.progress()["wake_ok"])
            # The shortcut changed: noticed; starting again makes ours under the next name (no second
            # collector) and leaves the changed one alone: it may be the owner's now.
            link.write_bytes(b"not a shortcut")
            rc, out, _ = self.asked(root, {}, "check", "--step", "8")
            self.assertEqual((out["state"], out["action"]["id"]), ("todo", "start"), out)
            out, starts = self.starter(root)
            self.assertEqual((starts, out["state"]), ([], "done"), out)
            self.assertEqual(link.read_bytes(), b"not a shortcut")
            self.assertEqual(out["facts"]["shortcut_name"], "AI Room Claude (plugin) 2.lnk")
            link.unlink()
            link = self.startup() / "AI Room Claude (plugin) 2.lnk"
        finally:
            held.close()

        # Taking it away leaves the owner's files and the trash; the shortcut goes too, and, the last side
        # gone with nothing waiting, the empty shared locks, the removal note and the emptied registry.
        rep = json.loads(self.code(root, "\n".join([
            "calls = []",
            "def call(side, token, method, path, body=None):",
            "    calls.append([method, path])",
            "    if method == 'GET' and '/messages/' in path:  # the roster note, as this side's Bot posted it",
            "        return {'id': path.rsplit('/', 1)[1], 'channel_id': path.split('/')[2],",
            "                'author': {'id': pl.side_bot(side)}, 'content': pl.roster_note_head(side) + '[JJ]：…'}",
            "pl.discord_call = call",
            "rep = pl.uninstall('claude'); rep['calls'] = calls; print(json.dumps(rep))"])))
        self.assertIn(["DELETE", f"/channels/{self.ROSTER}/messages/{self.ROSTER_MSG}"], rep["calls"])
        self.assertFalse(link.exists())
        self.assertEqual(sorted(p.name for p in self.room.iterdir()), ["config.json", "trash"])
        state = self.room / "state"
        self.assertEqual(sorted(rep["cleared"]), sorted(str(p) for p in (
            state / "removed-claude.json", self.room / "registry.json", state / "registry.lock",
            state / "room-setup.lock", state / "install.lock", state)))
        self.assertEqual(list(self.startup().iterdir()), [])
        self.assert_no_leak(json.dumps(rep))

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI; the shortcut is Windows'")
    def test_start_with_the_manager(self):
        root = self.plugin("claude")
        self.room_done(root)
        self.register()
        # The panel's choice starts as config.json says, until a start says otherwise.
        rc, out, _ = self.asked(root, {}, "check", "--step", "8")
        self.assertEqual((out["facts"]["manager_default"], out["facts"]["can_manager"]), (False, True), out)
        cfg_path = self.room / "config.json"
        cfg = json.loads(cfg_path.read_text("utf-8"))
        cfg_path.write_text(json.dumps({**cfg, "manage_roles": "claude"}), "utf-8")
        rc, out, _ = self.asked(root, {}, "check", "--step", "8")
        self.assertIs(out["facts"]["manager_default"], True, out)
        cfg_path.write_text(json.dumps(cfg), "utf-8")
        held = hold_lock(self.room / "state" / "receiver-claude.lock")  # a plain collector runs already
        try:
            out, starts = self.starter(root, "--with-manager")
        finally:
            held.close()
        (argv, _), = starts
        self.assertEqual(argv[1:], ["-B", str(self.room / "ai_room_manager.py")], "the manager also collects")
        self.assertTrue((self.room / "ai_room_manager.py").is_file())
        self.assertTrue(self.rec()["sides"]["claude"]["manager"])
        self.assertTrue(self.progress()["manager"])
        link = self.startup() / "AI Room Claude (plugin).lnk"
        got = json.loads(self.code(root, f"print(json.dumps(pl.shell_link({str(link)!r})))"))
        self.assertTrue(got[1].endswith("ai_room_manager.py\"") or got[1].endswith("ai_room_manager.py"), got)
        self.assertEqual((out["state"], out["facts"]["manager"], out["facts"]["manager_default"]), ("todo", True, True), out)
        self.assertIn("第 7 步", out["say"], "started all the same; the wake test waits for step 7")
        prog = self.progress()
        prog.update(session="0f1e2d3c-4b5a-4968-8776-000000000000", label=self.LABEL)  # not on the registry
        (self.room / "state" / "setup-claude.json").write_text(json.dumps(prog), "utf-8")
        rc, out, calls = self.asked(root, {}, "check", "--step", "8")
        self.assertEqual((out["state"], calls), ("todo", []), out)
        self.assertIn("第 7 步", out["say"])

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI; the shortcut is Windows'")
    def test_a_later_setups_config_with_the_owners_relay_bots_is_not_asked_about(self):
        root = self.plugin("claude")
        self.room_done(root)
        cfg_path = self.room / "config.json"
        cfg = {**json.loads(cfg_path.read_text("utf-8")), "relay_bots": [self.BOT, "100000000000000888"]}
        cfg_path.write_text(json.dumps(cfg), "utf-8")  # the owner's own entry: this setup never writes it
        rc, out, _ = self.asked(root, {}, "check", "--step", "6")
        self.assertEqual((out["state"], out["action"]), ("done", None), out)
        self.assertEqual(json.loads(cfg_path.read_text("utf-8")), cfg)

    def early_relay(self, root):
        """config.json with this side's Bot and another in relay_bots (the manager here), in the owner's
        own layout (four spaces, \\u escapes). Returns (config, its bytes)."""
        cfg_path = self.room / "config.json"
        early = {**json.loads(cfg_path.read_text("utf-8")), "manage_roles": "claude",
                 "relay_bots": [self.BOT, "100000000000000888"], "machine": "書房"}
        raw = json.dumps(early, indent=4).encode("utf-8")
        cfg_path.write_bytes(raw)
        return early, raw

    def config_copies(self):
        return [c.read_bytes() for c in sorted((self.room / "trash").rglob("config-*.json"))]

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI; the shortcut is Windows'")
    def test_removal_asks_about_this_sides_bot_in_relay_bots_and_does_as_the_owner_chose(self):
        root = self.plugin("claude")
        self.room_done(root)
        self.apps_list_the_plugin()
        early, raw = self.early_relay(root)
        cfg_path, row = self.room / "config.json", f"config.json 的 relay_bots：ID {self.BOT}"
        # Not opened the panel since the update: the look lists it under what he does, no confirm yet.
        rc, out, _ = self.asked(root, {}, "removal", pre=self.REMOVAL)
        self.assertEqual((out["state"], out["action"], out["facts"].get("relay_ids")), ("todo", None, [self.BOT]), out)
        goes, keeps, hand = self.assert_cards(out)
        self.assertIn(row, [k for k, v in hand])
        self.assertNotIn("100000000000000888", json.dumps(out["facts"]), "only ids of this side's Bot are asked about")
        # His choice is part of what the look shows: keep's button does not drop.
        rc, keep, _ = self.asked(root, {}, "removal", "--relay", "keep", pre=self.REMOVAL)
        self.assertEqual((keep["facts"]["relay_choice"], row in dict(keep["facts"]["keep"])), ("keep", True), keep)
        args = keep["action"]["args"]
        self.assertEqual(args[3:5], ["--relay", "keep"])
        rc, out, _ = self.asked(root, {}, *[("drop" if a == "keep" else a) for a in args], pre=self.REMOVAL)
        self.assertEqual(out["state"], "stuck", out)
        self.assertEqual((cfg_path.read_bytes(), self.config_copies()), (raw, []))
        rc, drop, _ = self.asked(root, {}, "removal", "--relay", "drop", pre=self.REMOVAL)
        self.assertIn("按確定後第一件事：從 config.json 拿掉（改之前會先備份原檔到 trash）", dict(drop["facts"]["remove"])[row])
        rc, out, _ = self.asked(root, {}, *drop["action"]["args"], pre=self.REMOVAL)
        self.assertEqual(out["state"], "done", out)
        self.assertEqual(json.loads(cfg_path.read_text("utf-8")), {**early, "relay_bots": ["100000000000000888"]},
                         "the records that tell it were read before they went; only that id is taken")
        self.assertEqual(self.config_copies(), [raw])
        self.assertIn("原檔備份在", dict(out["facts"]["remove"])[row])

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI; the shortcut is Windows'")
    def test_a_confirm_with_drop_does_nothing_when_the_app_list_cannot_be_read_then(self):
        root = self.plugin("claude")
        self.room_done(root)
        self.apps_list_the_plugin()
        self.early_relay(root)
        rc, drop, _ = self.asked(root, {}, "removal", "--relay", "drop", pre=self.REMOVAL)
        self.assertEqual(drop["action"]["id"], "remove-confirm", drop)
        before = self.room_files_but_state()  # config.json, allow.json, the install record
        (self.tmp / "claude-home" / "plugins" / "installed_plugins.json").write_bytes(b"[]")
        rc, out, _ = self.asked(root, {}, *drop["action"]["args"], pre=self.REMOVAL)
        self.assertEqual(out["state"], "stuck", out)
        self.assertIn("App 的外掛清單暫時讀不到", out["say"])
        self.assertEqual((self.room_files_but_state(), self.config_copies()), (before, []), "no act, not even config.json")
        rc, out, _ = self.asked(root, {}, "removal", "--relay", "drop", pre=self.REMOVAL)
        self.assertEqual((out["state"], out["action"]), ("stuck", None), "no confirm button while unknown")
        self.assertIn("什麼都沒動", out["say"])

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI; the shortcut is Windows'")
    def test_a_look_whose_app_marks_are_unknown_gives_no_confirm_and_its_confirm_does_nothing(self):
        root = self.plugin("claude")
        self.room_done(root)
        self.apps_list_the_plugin()
        self.early_relay(root)
        rc, drop, _ = self.asked(root, {}, "removal", "--relay", "drop", pre=self.REMOVAL)
        self.assertEqual(drop["action"]["id"], "remove-confirm", drop)
        before = self.room_files_but_state()  # config.json, allow.json, the install record
        blind = "\n".join([self.REMOVAL,  # the pre-read fine; the look's App marks read None
                           "real_marks = pl.look_marks",
                           "pl.look_marks = lambda side, rep, rec=None: {s: dict(m, plugin=None) for s, m in real_marks(side, rep, rec).items()}",
                           "pl.app_mark = lambda side, home: None",
                           "ps.removal_mark = lambda *a, **kw: '0' * 16  # two Nones hashed alike"])
        rc, out, _ = self.asked(root, {}, "removal", "--relay", "drop", pre=blind)
        self.assertEqual((out["state"], out["action"]), ("stuck", None), "no confirm button on an unknown mark")
        self.assertIn("App 的外掛清單暫時讀不到", out["say"])
        args = list(drop["action"]["args"])
        args[args.index("--mark") + 1] = "0" * 16
        rc, out, calls = self.asked(root, {}, *args, pre=blind)
        self.assertEqual(out["state"], "stuck", out)
        self.assertIn("App 的外掛清單暫時讀不到", out["say"])
        self.assertEqual((self.room_files_but_state(), self.config_copies()), (before, []), "config.json, allow.json byte for byte")
        self.assertEqual([c for c in calls if c[0] == "CLI"], [], "no App asked")

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI; the shortcut is Windows'")
    def test_a_confirm_with_drop_writes_the_removal_record_first_and_stops_when_it_cannot(self):
        root = self.plugin("claude")
        self.room_done(root)
        self.apps_list_the_plugin()
        self.early_relay(root)
        rc, drop, _ = self.asked(root, {}, "removal", "--relay", "drop", pre=self.REMOVAL)
        self.assertEqual(drop["action"]["id"], "remove-confirm", drop)
        before = self.room_files_but_state()  # config.json, allow.json, the install record
        fail = self.REMOVAL + "\ndef fail(side, note): raise PermissionError(13, 'refused for the test')\npl.write_record = fail"
        rc, out, calls = self.asked(root, {}, *drop["action"]["args"], pre=fail)
        self.assertEqual(out["state"], "stuck", out)
        self.assertIn("移除紀錄寫不進去，什麼都沒動", out["say"])
        self.assertEqual((self.room_files_but_state(), self.config_copies()), (before, []), "config.json, allow.json byte for byte")
        self.assertEqual([c for c in calls if c[0] != "CLI"], [], "nothing removed, nothing started, Discord not called")
        self.assertFalse((self.room / "state" / "plugin-pending-claude.json").exists())
        # Written fine: the same button writes the round first, then takes the relay out and removes.
        rc, out, calls = self.asked(root, {}, *drop["action"]["args"], pre=self.REMOVAL)
        self.assertEqual(out["state"], "done", out)
        spawn, = [x for x in calls if x[0] == "SPAWN"]
        round_ = json.loads(spawn[1][spawn[1].index("--round") + 1])
        self.assertEqual(round_["app_home"], str(self.tmp / "claude-home"), "the background step closes this round only")
        note = json.loads((self.room / "state" / "plugin-pending-claude.json").read_text("utf-8"))
        self.assertEqual((note["id"], note["app_wait"], note["stage"]), (round_["id"], ["discord-ai-room@ai-room"], "app"))

    def relays_now(self, root):
        """The relay Bots the core counts now (what every poller and the manager use)."""
        return json.loads(self.code(root, "import ai_room as core; print(json.dumps(core.config().get('relay_bots')))"))

    def room_files_but_state(self):
        """Every file of the shared folder but state/ (the look's notes and locks), with its bytes."""
        return {str(f): f.read_bytes() for f in sorted(self.room.rglob("*"))
                if f.is_file() and "state" not in f.relative_to(self.room).parts}

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI; the shortcut is Windows'")
    def test_a_removal_with_drop_stops_first_of_all_when_config_json_is_locked_and_is_tried_again(self):
        root = self.plugin("claude")
        self.room_done(root)
        self.apps_list_the_plugin()
        early, raw = self.early_relay(root)
        cfg_path = self.room / "config.json"
        rc, drop, _ = self.asked(root, {}, "removal", "--relay", "drop", pre=self.REMOVAL)
        before = self.room_files_but_state()
        held = hold_open(cfg_path)  # another program has it open: read, but not replaced
        try:
            rc, out, calls = self.asked(root, {}, *drop["action"]["args"], pre=self.REMOVAL)
        finally:
            held.close()
        self.assertEqual((out["state"], out["facts"]["confirmed"], out["action"]["label"]), ("todo", False, "再試一次"), out)
        self.assertIn("鎖住", out["say"])
        self.assertIn("什麼都沒動", out["say"])
        self.assertEqual(calls, [], "nothing of the removal ran, not even Discord")
        self.assertEqual(self.room_files_but_state(), before, "config.json and every other file as they were, no copy left")
        self.assertIn(self.BOT, self.relays_now(root))
        # Free again: the same button re-checks the look and takes it out first, then removes.
        rc, out, _ = self.asked(root, {}, *out["action"]["args"], pre=self.REMOVAL)
        self.assertEqual(out["state"], "done", out)
        self.assertTrue(out["say"].startswith(f"轉送已撤回：ID {self.BOT}"), out)
        self.assertEqual(json.loads(cfg_path.read_text("utf-8")), {**early, "relay_bots": ["100000000000000888"]})
        self.assertEqual(self.config_copies(), [raw])

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI; the shortcut is Windows'")
    def test_config_json_written_then_the_uninstall_fails_the_relay_stays_taken_out(self):
        root = self.plugin("claude")
        self.room_done(root)
        self.apps_list_the_plugin()
        early, raw = self.early_relay(root)
        rc, drop, _ = self.asked(root, {}, "removal", "--relay", "drop", pre=self.REMOVAL)
        for fails in ("pl.remove = lambda *a, **k: real_remove(*a, **k) if k.get('dry_run') else {'stopped': 'Claude App 卸載失敗'}",
                      "def broke(*a, **k):\n    if k.get('dry_run'): return real_remove(*a, **k)\n    raise OSError('卸載失敗')\n"
                      "pl.remove = broke"):
            with self.subTest(fails=fails[:40]):
                (self.room / "config.json").write_bytes(raw)  # as before the press, each time
                rc, out, _ = self.asked(root, {}, *drop["action"]["args"],
                                        pre=self.REMOVAL + "\nreal_remove = pl.remove\n" + fails)
                self.assertEqual(out["state"], "todo", out)
                self.assertTrue(out["say"].startswith("轉送已撤回，外掛仍在："), out)
                self.assertIn("卸載失敗", out["say"])
                self.assertEqual(json.loads((self.room / "config.json").read_text("utf-8"))["relay_bots"],
                                 ["100000000000000888"], "never put back")
                self.assertNotIn(self.BOT, self.relays_now(root))
        # The background part that takes this plugin out of its app failed: said the same way.
        state = self.room / "state"
        (state / "plugin-out-end-claude.json").write_text(json.dumps({"run": "r1", "state": "failed", "failed": ["x"]}), "utf-8")
        rc, out = self.setup(root, "plugin-out-result", "--run", "r1", "--revoked")
        self.assertEqual(out["state"], "stuck")
        self.assertTrue(out["say"].startswith("轉送已撤回，外掛仍在："), out)

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI; the shortcut is Windows'")
    def test_an_id_also_relayed_by_this_sides_allow_json_goes_from_both_before_it_is_said_revoked(self):
        root = self.plugin("claude")
        self.room_done(root)
        self.apps_list_the_plugin()
        early, raw = self.early_relay(root)
        allow = self.room / "allow.json"
        allow.write_text(json.dumps({"bots": {"claude": self.BOT}, "relay": ["claude"]}), "utf-8")
        rc, drop, _ = self.asked(root, {}, "removal", "--relay", "drop", pre=self.REMOVAL)
        stops = ("real_remove = pl.remove\npl.remove = lambda *a, **k: real_remove(*a, **k) if k.get('dry_run') "
                 "else {'stopped': 'Codex 那一邊沒回應'}")  # the rest never runs: only the first step's work shows
        rc, out, _ = self.asked(root, {}, *drop["action"]["args"], pre=self.REMOVAL + "\n" + stops)
        self.assertEqual(json.loads(allow.read_text("utf-8")).get("relay", []), [], "this side's relay went in the same step")
        self.assertEqual(json.loads(allow.read_text("utf-8"))["bots"], {"claude": self.BOT}, "the rest of allow.json stays")
        self.assertNotIn(self.BOT, self.relays_now(root))
        self.assertTrue(out["say"].startswith("轉送已撤回，外掛仍在："), out)

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI; the shortcut is Windows'")
    def test_an_id_another_source_still_relays_is_not_said_revoked_and_the_source_is_named(self):
        root = self.plugin("claude")
        self.room_done(root)
        self.apps_list_the_plugin()
        early, raw = self.early_relay(root)
        allow = self.room / "allow.json"
        allow.write_text(json.dumps({"bots": {"claude": self.BOT, "codex": self.BOT}, "relay": ["claude", "codex"]}), "utf-8")
        rc, drop, _ = self.asked(root, {}, "removal", "--relay", "drop", pre=self.REMOVAL)
        rc, out, _ = self.asked(root, {}, *drop["action"]["args"], pre=self.REMOVAL)
        self.assertEqual(json.loads((self.room / "config.json").read_text("utf-8"))["relay_bots"], ["100000000000000888"])
        self.assertIn(self.BOT, self.relays_now(root), "Codex's entry still makes it count")
        self.assertEqual((out["state"], out["facts"]["relay_still"]), ("todo", [self.BOT]), out)
        self.assertNotIn("已撤回", out["say"])
        self.assertIn("allow.json：Codex 那一邊的機器人也是它", out["say"])
        self.assertIn("在這台電腦還是算你下的", out["say"])
        self.assertIn(f"config.json 的 relay_bots：ID {self.BOT}", dict(out["facts"]["keep"]))
        # With keep, config.json is not touched and the screen says where it counts from.
        rc, out, _ = self.asked(root, {}, "status")
        self.assertNotIn("relay_ask", out["facts"])

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI; the shortcut is Windows'")
    def test_keep_leaves_config_json_and_says_where_the_relay_counts_from(self):
        root = self.plugin("claude")
        self.room_done(root)
        self.apps_list_the_plugin()
        early, raw = self.early_relay(root)
        rc, keep, _ = self.asked(root, {}, "removal", "--relay", "keep", pre=self.REMOVAL)
        rc, out, _ = self.asked(root, {}, *keep["action"]["args"], pre=self.REMOVAL)
        self.assertEqual(((self.room / "config.json").read_bytes(), self.config_copies()), (raw, []))
        self.assertIn("config.json 的 relay_bots（你手寫的）", dict(out["facts"]["keep"])[f"config.json 的 relay_bots：ID {self.BOT}"])
        self.assertNotIn("已撤回", out["say"])

    def cleanup_claude(self, root):
        """Claude's plugin gone from its app: the background cleanup runs (Discord faked)."""
        app = self.tmp / "claude-home" / "plugins"
        app.mkdir(parents=True, exist_ok=True)
        (app / "installed_plugins.json").write_text("{}", "utf-8")
        return json.loads(self.code(root, "\n".join([
            "pl.discord_call = lambda *a, **k: None",
            "rec = pl.record(); claim = {'gen': pl.mine_of(rec, 'claude').get('gen'), 'app_home': sys.argv[2]}",
            "print(json.dumps(pl._cleanup('claude', claim, 0).get('relay_ask')))"]).replace(
                "sys.argv[2]", repr(str(self.tmp / "claude-home")))))

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI; the shortcut is Windows'")
    def test_the_background_cleanup_never_touches_config_json_and_status_asks_once(self):
        root = self.plugin("claude")
        self.room_done(root)
        early, raw = self.early_relay(root)
        mystery = "100000000000000999"
        cfg_path = self.room / "config.json"
        raw = json.dumps({**early, "relay_bots": [self.BOT, "100000000000000888", mystery]}, indent=4).encode()
        cfg_path.write_bytes(raw)
        self.assertEqual(self.cleanup_claude(root), [self.BOT], "only the id its records tie to this side")
        self.assertFalse((self.room / "sides.json").exists(), "the side's records went")
        self.assertEqual(cfg_path.read_bytes(), raw, "config.json byte for byte as he left it")
        self.assertEqual(sorted(self.relays_now(root)), sorted([self.BOT, "100000000000000888", mystery]),
                         "nothing suspended: it is only a note")
        note = self.room / "state" / "relay-ask.json"
        self.assertEqual(list(json.loads(note.read_text("utf-8"))["ids"]), [self.BOT], "it outlives the last side")
        (self.room / "relay-revoked.json").write_text(json.dumps({"ids": {mystery: {"state": "revoked"}}}), "utf-8")
        # The next status, and Codex's check, ask: 從 config.json 拿掉 or 留著.
        for args in (("status",), ("check", "--step", "2")):
            rc, out, _ = self.asked(root, {}, *args)
            self.assertEqual((out["state"], out["action"]["id"], out["facts"]["also"]["id"], out["facts"]["relay_ask"]),
                             ("todo", "relay-ask-drop", "relay-ask-keep", [self.BOT]), out)
        self.assertIn("不會讓它在 Discord 失效", out["say"])
        self.assertIn("在這台電腦就算你下的", out["say"])
        self.assertIn("sides.json 記著它是 Claude 的機器人", out["say"])
        self.assertNotIn("只有", out["say"])
        drop, keep = out["action"], out["facts"]["also"]
        stale = [("0" * 16 if a == keep["args"][keep["args"].index("--mark") + 1] else a) for a in keep["args"]]
        self.assertEqual(self.setup(root, *stale)[1]["state"], "stuck", "a press counts only for what was shown")
        rc, out, _ = self.asked(root, {}, *keep["args"])
        self.assertNotIn("relay_ask", out["facts"])
        self.assertFalse(note.exists(), "留著: the note goes")
        self.assertEqual((cfg_path.read_bytes(), self.config_copies()), (raw, []))
        # Noted again, then 拿掉: his file to trash first, only that id out, said revoked.
        self.code(root, f"pl.ask_about_relays({{{self.BOT!r}: {{'side': 'claude', 'from': 'sides.json 記著它是 Claude 的機器人'}}}})")
        rc, out, _ = self.asked(root, {}, *drop["args"])
        self.assertEqual((out["state"], out["facts"]["stay"]), ("done", True), out)
        self.assertTrue(out["say"].startswith(f"轉送已撤回：ID {self.BOT}"), out)
        self.assertEqual(json.loads(cfg_path.read_text("utf-8"))["relay_bots"], ["100000000000000888", mystery])
        self.assertEqual(self.config_copies(), [raw])
        self.assertFalse(note.exists())
        self.assertEqual(sorted(self.relays_now(root)), ["100000000000000888", mystery], "the stray record changes nothing")
        # A note whose id config.json no longer lists ends by itself.
        self.code(root, f"pl.ask_about_relays({{{self.BOT!r}: {{'side': 'claude', 'from': 'x'}}}})")
        rc, out, _ = self.asked(root, {}, "status")
        self.assertNotIn("relay_ask", out["facts"])
        self.assertFalse(note.exists())

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI; the shortcut is Windows'")
    def test_the_asked_take_out_stops_when_config_json_is_locked(self):
        root = self.plugin("claude")
        self.room_done(root)
        early, raw = self.early_relay(root)
        self.code(root, f"pl.ask_about_relays({{{self.BOT!r}: {{'side': 'claude', 'from': 'x'}}}})")
        rc, out, _ = self.asked(root, {}, "status")
        held = hold_open(self.room / "config.json")
        try:
            rc, out, _ = self.asked(root, {}, *out["action"]["args"])
        finally:
            held.close()
        self.assertEqual((out["state"], out["action"]["label"]), ("todo", "再試一次"), out)
        self.assertEqual(((self.room / "config.json").read_bytes(), self.config_copies()), (raw, []))
        self.assertTrue((self.room / "state" / "relay-ask.json").exists())
        rc, out, _ = self.asked(root, {}, *out["action"]["args"])
        self.assertEqual(out["state"], "done", out)
        self.assertEqual(json.loads((self.room / "config.json").read_text("utf-8"))["relay_bots"], ["100000000000000888"])

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI; the shortcut is Windows'")
    def test_taken_out_is_said_only_once_no_collector_runs_an_older_build(self):
        root = self.plugin("claude")
        self.room_done(root)
        self.early_relay(root)
        self.code(root, f"pl.ask_about_relays({{{self.BOT!r}: {{'side': 'claude', 'from': 'x'}}}})")
        rc, out, _ = self.asked(root, {}, "status")
        shared = build_plugins.core_build_of((self.room / "ai_room.py").read_text("utf-8"))
        self.assertGreater(shared, 0)
        note = self.room / "state" / "receiver-claude.json"
        version = (REPO / "VERSION").read_text("utf-8").strip()

        def collector(build):  # what a collector of that build writes when it starts (this process: alive)
            core = {} if build is None else {"core": {"version": version, "build": build}}
            note.write_text(json.dumps({"pid": os.getpid(), "files": {}, **core}), "utf-8")
        collector(shared - 1)  # started before the update: same version, older build
        held = hold_lock(self.room / "state" / "receiver-claude.lock")
        try:
            rc, out, _ = self.asked(root, {}, *out["action"]["args"])
            self.assertEqual((out["state"], out["facts"]["collectors_behind"]), ("todo", ["claude"]), out)
            self.assertIn("要重啟收件程式", out["say"])
            self.assertNotIn("已撤回", out["say"])
            self.assertEqual((out["action"]["id"], out["action"]["label"]), ("start", "再啟動一次"), out)
            self.assertEqual(json.loads((self.room / "config.json").read_text("utf-8"))["relay_bots"],
                             ["100000000000000888"], "the take-out itself is done")
            old = "print(json.dumps(ps.collector_old('claude')))"
            self.assertTrue(json.loads(self.code(root, old)), "step 8's 再啟動一次 ends it too")
            report = "print(json.dumps(ps.relay_report([" + repr(self.BOT) + "])[0]))"
            collector(None)  # a collector of 2.0.1 does not say what it loaded: older
            self.assertIn("要重啟收件程式", json.loads(self.code(root, report)))
            collector(shared)  # started again: the shared folder's build
            self.assertTrue(json.loads(self.code(root, report)).startswith(f"轉送已撤回：ID {self.BOT}"))
            self.assertFalse(json.loads(self.code(root, old)))
        finally:
            held.close()

    def poller_report(self, pid=None, t=None, ids=None, **more):
        """What the one holding poller-claude.lock writes (core _note_poller, _note_relays)."""
        shared = build_plugins.core_build_of((self.room / "ai_room.py").read_text("utf-8"))
        core = {"version": (REPO / "VERSION").read_text("utf-8").strip(), "build": shared}
        note = {"pid": os.getpid() if pid is None else pid, "when": time.time(), "core": core, **more}
        if t is not None:
            note["relay"] = {"t": t, "ids": ids or []}
        (self.room / "state" / "poller-claude.json").write_text(json.dumps(note), "utf-8")

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI; the shortcut is Windows'")
    def test_taken_out_is_said_only_once_the_one_collecting_reports_a_read_after_the_write(self):
        root = self.plugin("claude")
        self.room_done(root)
        self.early_relay(root)
        self.code(root, f"pl.ask_about_relays({{{self.BOT!r}: {{'side': 'claude', 'from': 'x'}}}})")
        rc, out, _ = self.asked(root, {}, "status")
        state = self.room / "state"
        held = hold_lock(state / "poller-claude.lock")  # a collector is in the middle of a round
        quick = "ps.RELAY_TAKEUP_WAIT = 0.3"
        try:
            self.poller_report(t=time.time() - 1, ids=[self.BOT, "100000000000000888"])  # read before the press
            rc, out, _ = self.asked(root, {}, *out["action"]["args"], pre=quick)
            self.assertEqual((out["state"], out["facts"]["collectors_pending"]), ("todo", ["claude"]), out)
            self.assertIn("已從設定拿掉，等收件程式套用", out["say"])
            self.assertNotIn("已撤回", out["say"])
            self.assertEqual((out["action"]["id"], out["action"]["label"]), ("relay-check", "再查一次"), out)
            again = out["action"]["args"]
            self.assertNotIn(self.BOT, self.relays_now(root), "the files are written")
            rc, out, _ = self.asked(root, {}, "status", pre=quick)
            self.assertEqual(out["facts"].get("relay_taken"), [self.BOT], "status asks again")
            later = time.time() + 1
            gone = subprocess.run([PY, "-c", "import os; print(os.getpid())"], capture_output=True, text=True)
            for left in ({"t": later, "ids": [], "released": time.time()},  # the previous holder's, let go
                         {"pid": int(gone.stdout), "t": later, "ids": []},  # a process ended
                         None):  # deleted (a removal does) while the lock is still held
                with self.subTest(left=left):
                    if left is None:
                        (state / "poller-claude.json").unlink()
                    else:
                        self.poller_report(**left)
                    rc, out, _ = self.asked(root, {}, *again, pre=quick)
                    # let go: a new holder may not have read them yet; ended or no report (and
                    # this side not going): one that does not report, an older one (K2's 要重啟)
                    waited = out["facts"].get("collectors_pending") or out["facts"].get("collectors_behind")
                    self.assertEqual((out["state"], waited), ("todo", ["claude"]), out)
                    self.assertNotIn("已撤回", out["say"])
            self.poller_report(t=later, ids=["100000000000000888"])  # the holder read them after the write
            rc, out, _ = self.asked(root, {}, *again, pre=quick)
            self.assertNotIn("relay_taken", out["facts"], out)
            self.assertFalse((state / "relay-taken.json").exists(), "taken up: the note ends")
        finally:
            held.close()

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI; the shortcut is Windows'")
    def test_the_side_going_counts_only_once_its_collector_ended_or_reported(self):
        root = self.plugin("claude")
        self.room_done(root)
        self.early_relay(root)
        cfg = json.loads((self.room / "config.json").read_text("utf-8"))
        (self.room / "config.json").write_text(json.dumps(dict(cfg, relay_bots=["100000000000000888"])), "utf-8")
        report = ("t = __import__('time').time()\n"
                  f"print(json.dumps(ps.relay_report([{self.BOT!r}], ['claude'], t - 0.5, 0)[0]))")
        held = hold_lock(self.room / "state" / "poller-claude.lock")  # mid-round; its report deleted
        try:
            self.assertNotIn("已撤回", json.loads(self.code(root, report)))
            self.poller_report(t=time.time() - 60, ids=[])  # a read before the write: says nothing of now
            self.assertNotIn("已撤回", json.loads(self.code(root, report)))
            self.poller_report(t=time.time() + 5, ids=[])
            self.assertTrue(json.loads(self.code(root, report)).startswith("轉送已撤回"), "reported")
            (self.room / "state" / "poller-claude.json").unlink()
            self.assertNotIn("已撤回", json.loads(self.code(root, report)))
        finally:
            held.close()
        self.assertTrue(json.loads(self.code(root, report)).startswith("轉送已撤回"), "ended: nobody holds the lock")

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI; the shortcut is Windows'")
    def test_nobody_collecting_taken_out_is_said_only_once_setup_made_the_kept_queue_safe(self):
        root = self.plugin("claude")
        self.room_done(root)
        early, raw = self.early_relay(root)
        jj = "100000000000000050"
        (self.room / "config.json").write_text(json.dumps(dict(early, relay_bots=["100000000000000888"],
                                                               humans=[jj])), "utf-8")
        state = self.room / "state"
        control = state / "control-claude.json"
        entry = {"ch": "1", "t": time.time(), "owner": True, "stopped": False, "paused": [],
                 "m": {"id": "1300000000000000001", "type": 0, "content": "x",
                       "author": {"id": jj, "username": "jj"}, "mention_roles": []}}
        queue = json.dumps({"cmd": "0", "stop": False, "unresolved": [entry]})
        control.write_text(queue, "utf-8")  # kept by an older program: its source is not known
        report = ("t = __import__('time').time()\n"
                  f"print(json.dumps(ps.relay_report([{self.BOT!r}], [], t - 0.5, 0)[0]))")
        for hold, why in ((state / "install.lock", "a removal or install runs"),
                          (state / "poller-claude.lock", "a collector took it, no report yet"),
                          (control, "the control file cannot be written")):
            with self.subTest(why=why):
                held = hold_open(hold) if hold == control else hold_lock(hold)
                try:
                    said = json.loads(self.code(root, report))
                finally:
                    held.close()
                # (a lock holder with no report of its own counts as an older one: K2's 要重啟)
                self.assertIn("要重啟收件程式" if "poller" in hold.name else "等收件程式套用", said)
                self.assertNotIn("已撤回", said)
                self.assertEqual(control.read_text("utf-8"), queue, "left as it was")
        old = "ps.KEPT_SINCE = {'version': '99.0', 'build': 1}\n"  # the shared core is older than that
        said = json.loads(self.code(root, old + report))
        self.assertIn("還是舊版安裝", said)
        self.assertNotIn("已撤回", said)
        self.assertEqual(control.read_text("utf-8"), queue, "not moved where no collector would deliver it")
        self.assertTrue(json.loads(self.code(root, report)).startswith("轉送已撤回"), "made safe by setup itself")
        ctl = json.loads(control.read_text("utf-8"))
        self.assertEqual(([e["m"]["id"] for e in ctl["kept_raw"]], "unresolved" in ctl),
                         (["1300000000000000001"], False))
        control.unlink()  # a removal took this side's state away
        self.assertTrue(json.loads(self.code(root, old + report)).startswith("轉送已撤回"))
        self.assertTrue(json.loads(self.code(root, report)).startswith("轉送已撤回"))
        self.assertFalse(control.exists(), "a control file a removal deleted is not made again")
        self.assertFalse((state / "control-codex.json").exists())

    # A waiter takes poller-claude.lock after setup saw it free and before setup's own try: the core
    # answers "busy" (the old queue left as it was), which is never 已撤回, whatever the shared core.
    RACE = ("import os, msvcrt\n"
            "real, grabbed = ps.settle_side, []\n"
            "def racing(side):  # setup saw the lock free; the waiter takes it now\n"
            "    if side == 'claude' and not grabbed:\n"
            "        f = open(pl.STATE / 'poller-claude.lock', 'a+')\n"
            "        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)\n"
            "        grabbed.append(f)\n"
            "    return real(side)\n"
            "ps.settle_side = racing\n"
            "t = __import__('time').time()\n"
            "report = lambda: ps.relay_report([{bot!r}], [], t - 0.5, 0)\n"
            "say, still, behind, pending = report()\n"
            "print(json.dumps([say, pending, bool(grabbed)]))\n"
            "grabbed[0].close()  # the waiter lets go: 「再查一次」\n"
            "say, still, behind, pending = report()\n"
            "print(json.dumps([say, pending]))\n")

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI; the shortcut is Windows'")
    def test_a_collector_taking_the_lock_between_the_two_looks_is_waited_for_on_old_and_new_cores(self):
        root = self.plugin("claude")
        self.room_done(root)
        early, raw = self.early_relay(root)
        jj = "100000000000000050"
        (self.room / "config.json").write_text(json.dumps(dict(early, relay_bots=["100000000000000888"],
                                                               humans=[jj])), "utf-8")
        control = self.room / "state" / "control-claude.json"
        entry = {"ch": "1", "t": time.time(), "owner": True, "stopped": False, "paused": [],
                 "m": {"id": "1300000000000000001", "type": 0, "content": "x",
                       "author": {"id": jj, "username": "jj"}, "mention_roles": []}}
        queue = json.dumps({"cmd": "0", "stop": False, "unresolved": [entry]})
        shared = self.room / "ai_room.py"
        new = shared.read_bytes()
        old = subprocess.run(["git", "-C", str(Path(__file__).resolve().parents[1]), "show", "4e30a53:core/ai_room.py"],
                             capture_output=True, timeout=60).stdout
        self.assertTrue(old and b"CORE_VERSION" not in old, "1.9.10: older than any core with a version")
        race = self.RACE.format(bot=self.BOT)
        try:
            for core_bytes, after in ((old, "還是舊版安裝"), (new, "轉送已撤回")):
                with self.subTest(shared="1.9.10" if core_bytes is old else "this build"):
                    shared.write_bytes(core_bytes)
                    control.write_text(queue, "utf-8")
                    first, again = map(json.loads, self.code(root, race).splitlines())
                    self.assertEqual((first[1], first[2]), (["claude"], True), first)
                    self.assertIn("等收件程式套用", first[0])
                    self.assertNotIn("已撤回", first[0])
                    self.assertIn("已撤回" if after == "轉送已撤回" else after, again[0])
                    if core_bytes is old:  # still unsure once let go: still waited for, the update said
                        self.assertEqual(again[1], ["claude"])
                        self.assertNotIn("已撤回", again[0].replace("才算撤回", ""))
                        self.assertEqual(control.read_text("utf-8"), queue, "left as it was")
                    else:
                        self.assertTrue(again[0].startswith("轉送已撤回"), again)
            # any answer of the core but an explicit done (one this setup does not know) is not done
            shared.write_bytes(new)
            control.write_text(queue, "utf-8")
            for move in ("", "ps.KEPT_SINCE = {'version': '99.0', 'build': 1}\n"):
                said = json.loads(self.code(root, move + "import ai_room\nai_room.settle_kept = lambda side, move=True: 'later'\n"
                                            f"print(json.dumps(ps.relay_report([{self.BOT!r}], [], 0, 0)[0]))"))
                self.assertIn("等收件程式套用", said)
                self.assertNotIn("已撤回", said)
        finally:
            shared.write_bytes(new)

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI; the shortcut is Windows'")
    def test_two_half_done_take_outs_are_kept_one_per_side_and_each_retry_finishes_its_own(self):
        root = self.plugin("claude")
        self.room_done(root)
        early, raw = self.early_relay(root)
        x = "100000000000000777"  # Codex's Bot
        cfg = self.room / "config.json"
        cfg.write_text(json.dumps(dict(early, relay_bots=[self.BOT, x, "100000000000000888"])), "utf-8")
        allow = self.room / "allow.json"
        allow.write_text(json.dumps({"bots": {"claude": self.BOT, "codex": x}, "relay": ["claude", "codex"]}), "utf-8")
        take = ("try:\n    print(json.dumps(list(ps.take_out_relays([{i!r}], [{s!r}]))))\n"
                "except ps.PartlyTaken as part:\n    print(json.dumps(['partly', part.copy, part.sides]))\n")
        held = hold_open(allow)  # the same allow.json locked for both presses
        try:
            c = json.loads(self.code(root, take.format(i=self.BOT, s="claude")))
            x_ = json.loads(self.code(root, take.format(i=x, s="codex")))
        finally:
            held.close()
        self.assertEqual((c[0], c[2], x_[0], x_[2]), ("partly", ["claude"], "partly", ["codex"]))
        self.assertNotEqual(c[1], x_[1], "each press its own backup")
        notes = json.loads(self.code(root, "print(json.dumps(ps.partly_notes()))"))
        self.assertEqual({s: (n["ids"], n["copy"]) for s, n in notes.items()},
                         {"claude": ([self.BOT], c[1]), "codex": ([x], x_[1])}, "both kept")
        self.assertEqual(json.loads(allow.read_text("utf-8"))["relay"], ["claude", "codex"], "both still count")
        look = "print(json.dumps([ps.removal_relay([{s!r}]), ps.partly_note([{s!r}])]))"
        for side, i, other, other_id, copy in (("claude", self.BOT, "codex", x, c[1]), ("codex", x, "claude", self.BOT, x_[1])):
            with self.subTest(retry=side):
                ids, part = json.loads(self.code(root, look.format(s=side)))
                self.assertEqual((ids, part["ids"], part["copy"]), ([i], [i], copy), "this retry's own ids and backup")
                backup, since = json.loads(self.code(root, take.format(i=i, s=side)))
                self.assertEqual(backup, copy, "the backup of its first press")
                note = json.loads((self.room / "state" / "relay-taken.json").read_text("utf-8"))
                self.assertIn(i, note["ids"])
                self.assertEqual(sorted((note.get("partly") or {})), [] if side == "codex" else ["codex"],
                                 "the other side's record stays")
                bots = json.loads(allow.read_text("utf-8"))
                self.assertNotIn(side, bots.get("relay", []))
                self.assertEqual(other in bots.get("relay", []), side == "claude", "the other's grant stays until its retry")
                said = json.loads(self.code(root, f"print(json.dumps(ps.relay_report([{i!r}], [], {since!r}, 0)[0]))"))
                self.assertTrue(said.startswith(f"轉送已撤回：ID {i}"), said)
                self.assertEqual(other_id in self.relays_now(root), side == "claude")
        self.assertEqual(json.loads(self.code(root, "print(json.dumps(ps.partly_notes()))")), {})

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI; the shortcut is Windows'")
    def test_a_take_out_clears_only_the_half_done_note_it_finished(self):
        root = self.plugin("claude")
        self.room_done(root)
        early, raw = self.early_relay(root)
        other = "100000000000000777"
        (self.room / "config.json").write_text(json.dumps(dict(early, relay_bots=[other])), "utf-8")
        partly = "print(json.dumps(ps.partly_note(['claude'])))\n"
        out = self.code(root, f"ps.note_partly([{self.BOT!r}], ['claude'], 'copy.json')\n"
                              f"ps.take_out_relays([{other!r}], [])\n" + partly  # a Codex note's 拿掉
                              + f"ps.take_out_relays([{self.BOT!r}], ['claude'])\n" + partly)  # its retry
        first, second = map(json.loads, out.splitlines())
        self.assertEqual((first.get("ids"), first.get("sides")), ([self.BOT], ["claude"]), "another's: kept")
        self.assertEqual(second, {}, "the one finished: cleared")

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI; the shortcut is Windows'")
    def test_config_json_written_and_allow_json_locked_says_what_was_done_and_a_fresh_look_retries(self):
        root = self.plugin("claude")
        self.room_done(root)
        self.apps_list_the_plugin()
        early, raw = self.early_relay(root)
        allow = self.room / "allow.json"
        allow.write_text(json.dumps({"bots": {"claude": self.BOT}, "relay": ["claude"]}), "utf-8")
        state = self.room / "state"
        collecting = hold_lock(state / "poller-claude.lock")  # Claude's collector judges with the old list
        try:
            self.p2_partly_then_retry(root, allow, state, raw)
        finally:
            collecting.close()

    def p2_partly_then_retry(self, root, allow, state, raw):
        self.poller_report(t=time.time() - 1, ids=[self.BOT, "100000000000000888"])
        rc, drop, _ = self.asked(root, {}, "removal", "--relay", "drop", pre=self.REMOVAL)
        held = hold_open(allow)
        try:
            rc, out, _ = self.asked(root, {}, *drop["action"]["args"], pre=self.REMOVAL)
        finally:
            held.close()
        self.assertEqual((out["state"], out["facts"]["confirmed"]), ("todo", False), out)
        self.assertIn("config.json 已改", out["say"])
        self.assertIn("原檔備份在", out["say"])
        self.assertIn("allow.json 裡 Claude 那一邊的轉送沒拿掉", out["say"])
        self.assertIn("移除還沒開始", out["say"])
        self.assertNotIn("什麼都沒動", out["say"])
        self.assertEqual(json.loads((self.room / "config.json").read_text("utf-8"))["relay_bots"], ["100000000000000888"])
        self.assertEqual(self.config_copies(), [raw])
        self.assertEqual(out["facts"]["relay_partly"]["allow_sides"], ["claude"])
        self.assertIn(self.BOT, self.relays_now(root), "allow.json still makes it count")
        self.assertEqual(out["action"]["id"], "remove-confirm")
        # a fresh look of the same take-out (its ids kept): its mark is the first press's, which works too
        self.assertEqual(out["action"]["args"], drop["action"]["args"])
        self.assertEqual(out["facts"]["relay_ids"], [self.BOT], "the same take-out, not a new one without it")
        backup = out["facts"]["relay_partly"]["config_backup"]
        rc, out, _ = self.asked(root, {}, *out["action"]["args"], pre=self.REMOVAL + "\nps.RELAY_TAKEUP_WAIT = 0.3")
        self.assertEqual((out["state"], out["facts"].get("collectors_pending")), ("todo", ["claude"]), out)
        self.assertIn("已從設定拿掉，等收件程式套用", out["say"])
        self.assertNotIn("轉送已撤回", out["say"])
        self.assertIn(f"拿掉了（原檔備份在 {backup}）", [cell for row in out["facts"]["remove"] for cell in row],
                      "the backup of the first press")
        note = json.loads((state / "relay-taken.json").read_text("utf-8"))
        self.assertEqual((note["ids"], "partly" in note), ([self.BOT], False), "the take-up is waited for")
        self.assertNotIn(self.BOT, self.relays_now(root))

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI; the shortcut is Windows'")
    def test_an_update_notice_the_conversation_never_took_times_out_and_is_sent_again(self):
        root = self.plugin("claude")
        self.room_done(root)
        self.register()
        self.code(root, f"ps.save_progress('claude', {{**ps.load_progress('claude'), 'session': {self.SID!r}, "
                        f"'label': {self.LABEL!r}}})")
        self.starter(root)
        state = self.room / "state"
        held = hold_lock(state / "receiver-claude.lock")
        try:
            (state / "receiver-claude.json").write_text(json.dumps({"pid": os.getpid(), "files": {
                "ai_room.py": hashlib.sha256((self.room / "ai_room.py").read_bytes()).hexdigest()}}), "utf-8")
            (state / "poll-cursor-claude.json").write_text(json.dumps({self.CHANNEL: self.NOTICE}), "utf-8")
            self.waiter(time.time() - 100, old=True)
            post = f"POST /channels/{self.CHANNEL}/messages"
            refresh = f"[設定]→[{self.LABEL}]：共用程式剛更新，這則只是讓你的等待程序換成新的。不用回覆，直接結束這一輪。"
            rc, out, calls = self.asked(root, {post: {"id": "100000000000000070"}}, "check", "--step", "8")
            self.assertEqual(([c[3]["content"] for c in calls], out["state"]), ([refresh], "waiting"), out)
            # A notice left under way by a check that ended before Discord's answer, 10 s ago by the wall
            # clock: a new check never sends it again by itself (rule 3); the owner's 「再送一次」 names it.
            self.code(root, "import time\np = ps.load_progress('claude'); me = pl.mine_of(pl.record(), 'claude')\n"
                            f"p['refresh_intent'] = {{'id': '0123456789abcdef', 'channel': {self.CHANNEL!r}, 'bot': {self.BOT!r}, "
                            "'install': me['install_id'], 'gen': me['gen'], 'at': int(time.time()) - 10, 'for': p['refresh_for']}\n"
                            "ps.save_progress('claude', p)")
            rc, out, calls = self.asked(root, {post: {"id": "100000000000000073"}}, "check", "--step", "8")
            self.assertEqual((out["state"], out["facts"]["pending"]["why"], calls), ("stuck", "unconfirmed", []), out)
            self.assertEqual(out["action"]["args"][-2:], ["--resend", "0123456789abcdef"])
            rc, out, calls = self.asked(root, {post: {"id": "100000000000000073"}}, *out["action"]["args"])
            self.assertEqual(([c[3]["content"] for c in calls], out["state"]), ([refresh], "waiting"), out)
            self.assertNotEqual(calls[0][3]["nonce"], "0123456789abcdef")
            self.assertEqual(self.progress()["refresh_past"], ["0123456789abcdef"])
            # Sent, but the conversation never took it: twice the usual wait later, a plain timeout.
            wait = int(self.code(root, "print(ps.WAKE_PATIENCE)"))
            late = int(time.time()) - 2 * wait - 1
            self.code(root, f"ps.save_progress('claude', {{**ps.load_progress('claude'), 'refresh_sent': {late}}})")
            rc, out, calls = self.asked(root, {post: {"id": "100000000000000071"}}, "check", "--step", "8")
            self.assertEqual((out["state"], (out["action"] or {}).get("id"), calls), ("stuck", "refresh-again", []), out)
            self.assertEqual(out["action"]["label"], "再送一次")
            self.assertEqual(out["action"]["args"][-2:], ["--resend", self.progress()["refresh_attempt"]])
            rc, out, calls = self.asked(root, {post: {"id": "100000000000000072"}}, *out["action"]["args"])
            self.assertEqual(([c[3]["content"] for c in calls], out["state"]), ([refresh], "waiting"), "really sent again")
            self.assertGreater(self.progress()["refresh_sent"], late, "the wait starts over")
        finally:
            held.close()

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI; the shortcut is Windows'")
    def test_after_an_update_the_collector_and_the_waiter_on_the_old_programs_are_started_again(self):
        root = self.plugin("claude")
        self.room_done(root)
        self.register()
        self.code(root, f"ps.save_progress('claude', {{**ps.load_progress('claude'), 'session': {self.SID!r}, "
                        f"'label': {self.LABEL!r}}})")  # step 7 done
        self.starter(root)
        state = self.room / "state"
        held = [hold_lock(state / "receiver-claude.lock")]  # a collector started before the update
        note = state / "receiver-claude.json"
        note.write_text(json.dumps({"pid": os.getpid(), "files": {"ai_room.py": "0" * 64}}), "utf-8")
        (state / "poll-cursor-claude.json").write_text(json.dumps({self.CHANNEL: self.NOTICE}), "utf-8")

        answered = threading.Event()

        def ends_when_told():  # the old collector looks at the removal note each round, and ends
            while not answered.wait(0.05):  # for as long as `start` runs: on a busy PC it is slow to begin
                if (state / "removed-claude.json").exists():
                    held[0].close()
                    return
        try:
            rc, out, calls = self.asked(root, {}, "check", "--step", "8")
            self.assertEqual((out["state"], (out["action"] or {}).get("id"), calls), ("todo", "start", []), out)
            self.assertIn("舊程式", out["say"])
            watcher = threading.Thread(target=ends_when_told)
            watcher.start()
            try:
                out, starts = self.starter(root)
            finally:
                answered.set()
                watcher.join()
            self.assertEqual(len(starts), 1, "the old one ended, a new one started")
            self.assertIs(json.loads((state / "removed-claude.json").read_text("utf-8"))["restart"], True)
            self.assertEqual(self.code(root, "print(ps.still_installed('claude', 0))").strip(), "True",
                             "a restart is not a removal: a token window open now keeps its token")
            # The new collector runs; the conversation's waiter is one of before the update.
            held[0] = hold_lock(state / "receiver-claude.lock")
            note.write_text(json.dumps({"pid": os.getpid(), "files": {
                "ai_room.py": hashlib.sha256((self.room / "ai_room.py").read_bytes()).hexdigest()}}), "utf-8")
            self.waiter(time.time() - 100, old=True)
            post = f"POST /channels/{self.CHANNEL}/messages"
            refresh = f"[設定]→[{self.LABEL}]：共用程式剛更新，這則只是讓你的等待程序換成新的。不用回覆，直接結束這一輪。"
            rc, out, calls = self.asked(root, {post: {"id": "100000000000000070"}}, "check", "--step", "8")
            self.assertEqual(out["state"], "waiting", out)
            self.assertEqual([c[3]["content"] for c in calls], [refresh])
            self.assertNotIn("wake_test", self.progress())
            rc, out, calls = self.asked(root, {post: {"id": "100000000000000071"}}, "check", "--step", "8")
            self.assertEqual((out["state"], calls), ("waiting", []), "one message per old waiter")
            got = self.code(root, f"import ai_room as core; print(core.wakes(ps.REFRESH_TEXT.format(label={self.LABEL!r}), "
                                  f"{self.BOT!r}, {self.BOT!r}, {self.LABEL!r}))")
            self.assertEqual(got.strip(), "True", "the core wakes that conversation with it")
            # Its turn ran and ended: the Stop hook's new waiter runs the new programs. Now the test.
            self.waiter(time.time())
            rc, out, calls = self.asked(root, {post: {"id": self.TEST_MSG}}, "check", "--step", "8")
            self.assertEqual([c[3]["content"] for c in calls], [
                f"[設定]→[{self.LABEL}]：這是設定面板送的叫醒測試。你被叫醒了，就表示 Discord 叫得到你。不用回覆。"], out)
            self.assertEqual(self.progress()["wake_test"], self.TEST_MSG)
        finally:
            held[0].close()

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI; the shortcut is Windows'")
    def test_a_shortcut_of_the_same_name_that_is_not_ours_is_never_touched(self):
        root = self.plugin("claude")
        self.room_done(root)
        self.register()
        theirs = self.startup() / "AI Room Claude (plugin).lnk"
        theirs.parent.mkdir(parents=True)
        work = self.tmp / "owners-work.cmd"
        self.code(root, f"ps.save_link({str(theirs)!r}, {str(work)!r}, '--nightly', {str(self.tmp)!r}, 'mine')")
        owned = theirs.read_bytes()
        held = hold_lock(self.room / "state" / "receiver-claude.lock")
        try:
            out, starts = self.starter(root, "--with-manager")  # it starts as the old way's manager did
        finally:
            held.close()
        self.assertEqual(theirs.read_bytes(), owned, "the owner's shortcut is not overwritten")
        ours = self.startup() / "AI Room Claude (plugin) 2.lnk"
        self.assertTrue(ours.is_file(), out)
        self.assertIn(ours.name, out["say"] + json.dumps(out["facts"], ensure_ascii=False))
        rc, out, _ = self.asked(root, {}, "check", "--step", "8")
        self.assertNotEqual(out["action"] and out["action"]["id"], "start", "ours is found under its own name")
        # The removal lists theirs as kept, takes only ours; one of ours the owner changed stays too.
        rc, out, _ = self.asked(root, {}, "removal", pre=self.REMOVAL)
        goes, keeps, _ = self.assert_cards(out)
        self.assertEqual(goes["開機自動啟動"], ours.name)
        self.assertIn(str(theirs), [v for k, v in out["facts"]["keep"]])
        self.assertNotIn(theirs.name, json.dumps(out["facts"]["remove"], ensure_ascii=False))
        self.assertEqual(json.loads(self.code(root, "print(json.dumps(pl.legacy_shortcuts('claude')))")), [[], []],
                         "ours under another name is not the old way's")
        # Ours changed by the owner afterwards: his now, kept like his other one.
        self.code(root, f"ps.save_link({str(ours)!r}, {str(work)!r}, '--changed', {str(self.tmp)!r}, 'mine')")
        changed = ours.read_bytes()
        rc, out, _ = self.asked(root, {}, "removal", pre=self.REMOVAL)
        goes, keeps, _ = self.assert_cards(out)
        self.assertNotIn("開機自動啟動", goes)
        rep = json.loads(self.code(root, "pl.discord_call = lambda *a: None\nprint(json.dumps(pl.uninstall('claude')))"))
        self.assertEqual((theirs.read_bytes(), ours.read_bytes()), (owned, changed))
        self.assertEqual(rep["shortcut_kept"], sorted([str(theirs), str(ours)]))

    def second_side(self, root):
        """The shared folder set up by the Codex side; this Claude side's token kept (step 4)."""
        self.token_done(root)
        (self.room / "config.json").write_text(json.dumps({
            "guild": self.GUILD, "main": self.CHANNEL, "roster_thread": self.ROSTER, "humans": [self.OWNER],
            "allow": [self.OWNER, self.OTHER_BOT], "machine": "PC1"}), "utf-8")
        self.code(root, f"pl.note_side('codex', {{'bot_id': {self.OTHER_BOT!r}}})")

    HELPER = ("pl.side_token = lambda s: " + repr(HELPER_TOKEN) + " if s == 'codex' else ''\n"
              "pl.discord_call = lambda s, tok, m, p, b=None: core.api(tok, m, p, b)")

    def helper_replies(self, role_bits, channel_over=()):
        g, c = self.GUILD, self.CHANNEL
        role = {"id": "100000000000000022", "permissions": str(role_bits)}
        return {f"other /guilds/{g}": {"id": g, "owner_id": self.OWNER},
                f"other /guilds/{g}/members/{self.OTHER_BOT}": {"roles": [role["id"]]},
                f"other /guilds/{g}/roles": [self.EVERYONE_ROLE, role],
                f"other /channels/{c}": {"id": c, "guild_id": g, "permission_overwrites": [
                    {"id": g, "type": 0, "allow": "0", "deny": "1024"},
                    {"id": self.OTHER_BOT, "type": 1, "allow": "309237746752", "deny": "0"}, *channel_over]},
                f"other PUT /channels/{c}/permissions/{self.BOT}": "204"}

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI")
    def test_the_second_side_gets_into_the_channel(self):
        root = self.plugin("claude")
        self.second_side(root)
        g, c = self.GUILD, self.CHANNEL
        rc, out, _ = self.asked(root, {}, "check", "--step", "1")
        self.assertEqual(out["facts"]["flow"], "second")
        visible = {"id": c, "guild_id": g, "type": 0}
        manage = 309237746752 | (1 << 28)
        # The Codex Bot may not set permissions there (the right is denied in #ai-room): the manual steps.
        replies = {**self.guild_replies(), f"/channels/{c}": "403",
                   **self.helper_replies(manage, [{"id": "100000000000000022", "type": 0, "allow": "0", "deny": str(1 << 28)}])}
        rc, out, calls = self.asked(root, replies, "check", "--flow", "second", pre=self.HELPER)
        self.assertEqual((rc, out["step"], out["state"], out["action"]["id"]), (0, 6, "todo", "check-second"), out)
        self.assertIn("檢視頻道", out["say"])
        self.assertFalse([x for x in calls if x[0] != "GET"], "nothing changed in Discord")
        self.assertFalse((self.room / "allow.json").exists())
        # It may and does, yet this Bot still cannot read the channel: not done.
        replies = {**self.guild_replies(), f"/channels/{c}": "403", **self.helper_replies(manage)}
        rc, out, calls = self.asked(root, replies, "check", "--flow", "second", pre=self.HELPER)
        self.assertEqual((out["state"], len([x for x in calls if x[0] == "PUT"])), ("todo", 1), out)
        self.assertFalse((self.room / "allow.json").exists())
        # It may: it adds this Bot with exactly the base rights, then this Bot sees the channel.
        replies = {**self.guild_replies(), f"/channels/{c}": {"seq": ["403", visible]}, **self.helper_replies(manage)}
        rc, out, calls = self.asked(root, replies, "check", "--flow", "second", pre=self.HELPER)
        self.assertEqual((rc, out["state"], out["facts"]["added_by"]), (0, "done", "codex"), out)
        puts = [x for x in calls if x[0] != "GET"]
        self.assertEqual(puts, [["PUT", f"/channels/{c}/permissions/{self.BOT}", False,
                                 {"type": 1, "allow": "309237746752", "deny": "0"}]])
        self.assertEqual(json.loads((self.room / "allow.json").read_text("utf-8"))["bots"], {"claude": self.BOT})
        sides = json.loads((self.room / "sides.json").read_text("utf-8"))["sides"]
        self.assertEqual(sides["claude"], {"bot_id": self.BOT, "token_file": str(self.room / "claude-bot.dpapi")})
        self.assertEqual(sides["codex"], {"bot_id": self.OTHER_BOT})
        # Without Manage Roles anywhere: manual steps again; seen directly: no other Bot is asked.
        (self.room / "allow.json").unlink()
        replies = {**self.guild_replies(), f"/channels/{c}": "403", **self.helper_replies(309237746752)}
        rc, out, calls = self.asked(root, replies, "check", "--flow", "second", pre=self.HELPER)
        self.assertEqual((out["state"], [x for x in calls if x[0] != "GET"]), ("todo", []), out)
        replies = {**self.guild_replies(), f"/channels/{c}": visible}
        rc, out, calls = self.asked(root, replies, "check", "--flow", "second", pre=self.HELPER)
        self.assertEqual(out["state"], "done", out)
        self.assertTrue(all(x[2] for x in calls), "only this side's Bot was asked")
        self.assertTrue(self.progress()["joined"])

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI")
    def test_the_other_sides_bot_adds_only_what_is_missing(self):
        root = self.plugin("claude")
        self.second_side(root)
        g, c = self.GUILD, self.CHANNEL
        mine = {"id": self.BOT, "type": 1, "allow": str(1 << 13), "deny": str((1 << 11) | (1 << 17))}
        friend = {"id": self.FRIEND, "type": 1, "allow": str(1 << 13), "deny": str(1 << 10)}
        replies = {**self.guild_replies(), f"/channels/{c}": {"seq": ["403", {"id": c, "guild_id": g, "type": 0}]},
                   **self.helper_replies(self.BASE | (1 << 28), [mine, friend])}
        rc, out, calls = self.asked(root, replies, "check", "--flow", "second", pre=self.HELPER)
        self.assertEqual((out["state"], out["facts"]["added_by"]), ("done", "codex"), out)
        self.assertEqual([x for x in calls if x[0] != "GET"],
                         [["PUT", f"/channels/{c}/permissions/{self.BOT}", False,
                           {"type": 1, "allow": str((1 << 13) | self.BASE), "deny": str(1 << 17)}]],
                         "this Bot's own setting with the rights added; the friend's and the others' not sent")

    # -- SET UP BEFORE THIS SETUP (build 112) --------------------------------------------------------

    def before_the_panel(self, root, side="claude"):
        """A computer whose room was made before the plugins had a setup, the plugin put in since: the
        owner's config.json with this side's Bot and plain token file, a conversation, mail collected."""
        self.assertEqual(self.setup(root, "do", "begin")[1]["state"], "done")
        kept = self.tmp / "old-token.env"
        kept.write_text("DISCORD_BOT_TOKEN=" + FAKE_TOKEN + "\n", "utf-8")
        own = {"bot_id": self.BOT, "token_file": str(kept)}
        (self.room / "config.json").write_text(json.dumps({
            "guild": self.GUILD, "main": self.CHANNEL, "roster_thread": self.ROSTER, "humans": [self.OWNER],
            "allow": [self.OWNER, self.BOT], "machine": "PC1", "sides": {side: own}}), "utf-8")
        (self.room / "registry.json").write_text(json.dumps({"version": 1, "sessions": [
            {"side": side, "session": "11111111-2222-3333-4444-555555555555", "label": "X-1", "threads": ["main"]}]}), "utf-8")
        (self.room / "state" / f"poll-cursor-{side}.json").write_text(json.dumps({"__last_poll": 1700000000.0}), "utf-8")
        return kept

    def test_a_side_in_use_before_this_setup_is_not_sent_to_make_its_bot_again(self):
        root = self.plugin("claude")
        kept = self.before_the_panel(root)
        before = kept.read_bytes(), (self.room / "config.json").read_bytes()
        rc, out = self.setup(root, "status")
        self.assertEqual((rc, out["step"], out["state"]), (0, None, "done"), out)
        self.assertEqual((out["facts"]["finished"], out["facts"]["checks"]), (True, []), out)
        self.assertIn("沿用這台原本的機器人和金鑰", out["say"])
        self.assertNotIn(FAKE_TOKEN, json.dumps(out))
        self.assertIn(["Claude 設定", "做完了"], self.setup(root, "room-status")[1]["facts"]["rows"])
        self.assertEqual((kept.read_bytes(), (self.room / "config.json").read_bytes()), before)
        rc, out = self.setup(root, "check", "--step", "4")
        self.assertEqual((rc, out["step"], out["state"], out["action"]), (0, 4, "done", None), out)
        self.assertNotIn("Reset Token", out["say"])

    def not_sent_to_reset(self, root, side="claude"):
        """What `status` and step 4 asked directly say: neither sends the owner to reset a token."""
        out = [self.setup(root, "status")[1], self.setup(root, "check", "--step", "4", "--side", side)[1]]
        for one in out:
            self.assertNotIn("Reset Token", one["say"], one)
            self.assertNotIn("token-window", json.dumps(one), one)
        return out

    def test_a_broken_registry_is_not_a_bot_to_make_again(self):
        """Codex's review of 92de399: one bad entry, of the other side even, and both sides were told
        to reset their token. The registry is told of, first; the setup is as good as it was."""
        for side in ("claude", "codex"):
            with self.subTest(side=side):
                shutil.rmtree(self.room, ignore_errors=True)
                root = self.plugin(side, tag="r-" + side)
                self.before_the_panel(root, side)
                if side == "codex":
                    kept = self.tmp / "home" / ".codex" / "mcp" / "discord" / "bot.credential.xml"
                    kept.parent.mkdir(parents=True)
                    kept.write_text("<not read here/>", "utf-8")
                reg = self.room / "registry.json"
                good = json.loads(reg.read_text("utf-8"))
                bad = dict(good["sessions"][0], side="codex" if side == "claude" else "claude", label="Y-2", threads=[5])
                reg.write_text(json.dumps({"version": 1, "sessions": [*good["sessions"], bad]}), "utf-8")
                now, _ = self.not_sent_to_reset(root, side)
                self.assertTrue(now["facts"]["finished"], now)
                self.assertTrue(now["say"].startswith("名冊檔讀不出來（寫壞的登記是「Y-2」）"), now["say"])
                reg.write_text('{"version": 1, "sess', "utf-8")
                self.assertNotIn("名冊檔", self.setup(root, "status")[1]["say"], "for a moment: not said yet")
                (self.room / "state" / f"poller-{side}.json").write_text(json.dumps({"round": {"skipped": "registry"}}), "utf-8")
                now, _ = self.not_sent_to_reset(root, side)
                self.assertTrue(now["say"].startswith("名冊檔讀不出來（檔案打不開，或內容不完整）"), now["say"])
                reg.write_text(json.dumps(good), "utf-8")
                self.assertTrue(self.setup(root, "status")[1]["say"].startswith("DC 平台設定好了。"))

    def test_settings_that_cannot_be_read_now_are_not_a_bot_to_make_again(self):
        """Held by another program, or broken: it cannot be told, and nothing is to be reset."""
        root = self.plugin("claude")
        kept = self.before_the_panel(root)
        cfg = self.room / "config.json"
        written = cfg.read_bytes()
        cfg.write_text('{"guild": "1', "utf-8")
        cases = [("config.json broken", contextlib.nullcontext())]
        if os.name == "nt":
            cases.append(("the token file held", held_whole(kept)))
        for what, holding in cases:
            with self.subTest(what=what), holding:
                for out in self.not_sent_to_reset(root):
                    self.assertEqual((out["step"], out["state"]), (None, "stuck"), out)
                    self.assertNotIn("finished", out["facts"])
                    self.assertIn("先不要重建機器人，也不要重設金鑰", out["say"])
            cfg.write_bytes(written)
        self.assertTrue(self.setup(root, "status")[1]["facts"]["finished"], "read again")

    def test_a_side_not_in_use_before_this_setup_goes_through_it(self):
        """One of what shows it in use missing: the step it stood at before, its token window offered."""
        root = self.plugin("claude")
        kept = self.before_the_panel(root)
        state, cfg = self.room / "state", self.room / "config.json"
        other = json.loads(cfg.read_text("utf-8"))
        other["sides"]["claude"]["bot_id"] = "123456789012345678"
        no_bot = dict(other, sides={})
        for what, path, new in (("its token file is gone", kept, None), ("another Bot's token", cfg, json.dumps(other)),
                                ("no Bot of this side in it", cfg, json.dumps(no_bot)),
                                ("never collected", state / "poll-cursor-claude.json", None),
                                ("begun in the panel", state / "setup-claude.json", json.dumps({"joined": True}))):
            was = path.read_bytes() if path.exists() else None
            with self.subTest(what=what):
                path.unlink() if new is None else path.write_text(new, "utf-8")
                rc, out = self.setup(root, "status")
                self.assertEqual((rc, out["step"], out["facts"]["finished"]), (0, 4, False), out)
                self.assertEqual(self.setup(root, "check", "--step", "4")[1]["action"]["id"], "token-window")
            path.write_bytes(was) if was is not None else path.unlink()
        self.assertTrue(self.setup(root, "status")[1]["facts"]["finished"], "all of it there again")

    def test_the_codex_side_in_use_before_this_setup(self):
        root = self.plugin("codex")
        self.before_the_panel(root, "codex")
        self.assertEqual(self.setup(root, "status")[1]["step"], 4, "no token of the Codex program here")
        kept = self.tmp / "home" / ".codex" / "mcp" / "discord" / "bot.credential.xml"
        kept.parent.mkdir(parents=True)
        kept.write_text("<not read here/>", "utf-8")
        rc, out = self.setup(root, "status")
        self.assertEqual((rc, out["step"], out["facts"]["finished"]), (0, None, True), out)

    def core_view(self, root):
        """What the core uses: this side's Bot, whether its token is FAKE_TOKEN, and allow."""
        return json.loads(self.code(root, "\n".join([
            "import ai_room as core; c = core.config()",
            "print(json.dumps([((c.get('sides') or {}).get('claude') or {}).get('bot_id'),",
            "                  core.token_for('claude') == " + repr(FAKE_TOKEN) + ", c.get('allow')]))"])))

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI")
    def test_the_second_side_is_done_only_with_the_bot_the_core_uses(self):
        root = self.plugin("claude")
        self.second_side(root)
        old_bot = "123456789012345678"
        old_file = self.tmp / "old-claude-token.env"  # the old way's plain token file, the old Bot's
        old_file.write_text("DISCORD_BOT_TOKEN=unit-test-legacy-bot\n")
        cfg = json.loads((self.room / "config.json").read_text("utf-8"))
        cfg["sides"] = {"claude": {"bot_id": old_bot, "token_file": str(old_file)}}
        (self.room / "config.json").write_text(json.dumps(cfg), "utf-8")
        written = (self.room / "config.json").read_bytes()
        g, c = self.GUILD, self.CHANNEL
        replies = {**self.guild_replies(), f"/channels/{c}": {"id": c, "guild_id": g, "type": 0}}
        # The new token checks out, yet config.json names the old Bot for this side: not done, both named.
        rc, out, _ = self.asked(root, replies, "check", "--flow", "second")
        self.assertEqual((rc, out["state"], out["action"]["id"]), (0, "todo", "switch-bot"), out)
        self.assertEqual((out["facts"]["bot_id"], out["facts"]["bot_in_use"]), (self.BOT, old_bot))
        self.assertIn(old_bot, out["say"])
        self.assertIn(self.BOT, out["say"])
        self.assertFalse((self.room / "allow.json").exists(), "nothing written before the owner chooses")
        self.assertNotIn("claude", json.loads((self.room / "sides.json").read_text("utf-8"))["sides"])
        self.assertEqual(self.core_view(root)[0], old_bot)
        self.assertEqual(self.setup(root, "status")[1]["facts"]["finished"], False)
        # A switch button from before config.json changed does nothing.
        stale = [*out["action"]["args"][:-1], "0123456789abcdef"]
        rc, again, _ = self.asked(root, replies, *stale)
        self.assertEqual((again["state"], self.core_view(root)[0]), ("todo", old_bot), again)
        self.assertNotIn("claude", json.loads((self.room / "sides.json").read_text("utf-8"))["sides"], "nothing written")
        # The owner chooses the new Bot: his file stays as it is; the core now uses it, and lets it in.
        rc, out, _ = self.asked(root, replies, *out["action"]["args"])
        self.assertEqual((rc, out["state"]), (0, "done"), out)
        self.assertEqual((self.room / "config.json").read_bytes(), written)
        bot, token_ok, allow = self.core_view(root)
        self.assertEqual((bot, token_ok), (self.BOT, True))
        self.assertIn(self.BOT, allow)
        rc, out, _ = self.asked(root, replies, "check", "--flow", "second")
        self.assertEqual(out["state"], "done", "it stays done")
        self.assertEqual(self.code(root, "print(pl.side_entry('claude')['bot_id'])").strip(), self.BOT, "the plugin reads it alike")
        # He writes yet another Bot into his file later: his is used again, and the panel asks again.
        third = dict(cfg, sides={"claude": {"bot_id": "123456789012345679", "token_file": str(old_file)}})
        (self.room / "config.json").write_text(json.dumps(third), "utf-8")
        self.assertEqual(self.core_view(root)[0], "123456789012345679")
        rc, out, _ = self.asked(root, replies, "check", "--flow", "second")
        self.assertEqual((out["state"], out["facts"]["bot_in_use"]), ("todo", "123456789012345679"), out)
        (self.room / "config.json").write_bytes(written)
        # This side removed: the owner's own Bot is used again; his file and his token file untouched.
        self.code(root, "pl.discord_call = lambda *a: None\npl.uninstall('claude')")
        self.assertEqual((self.room / "config.json").read_bytes(), written)
        self.assertTrue(old_file.is_file())
        bot, _, allow = self.core_view(root)
        self.assertEqual(bot, old_bot)
        self.assertNotIn(self.BOT, allow)

    def owners_entry(self, root, entry):
        """config.json (the second side's, as in second_side) naming `entry` for this Claude side."""
        cfg = json.loads((self.room / "config.json").read_text("utf-8"))
        cfg["sides"] = {"claude": entry}
        (self.room / "config.json").write_text(json.dumps(cfg), "utf-8")
        return (self.room / "config.json").read_bytes()

    OLD_KEY = "DISCORD_BOT_TOKEN=unit-test-legacy-bot\n"

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI")
    def test_an_owners_entry_without_a_bot_id_is_checked_by_its_own_key(self):
        root = self.plugin("claude")
        self.second_side(root)
        old_file = self.tmp / "old-claude-token.env"
        old_file.write_text(self.OLD_KEY)
        written = self.owners_entry(root, {"token_file": str(old_file)})
        g, c = self.GUILD, self.CHANNEL
        seen = {**self.guild_replies(), f"/channels/{c}": {"id": c, "guild_id": g, "type": 0}}
        # His file's key is another Bot's: the switch is offered, and its button takes (not refused
        # for an empty old ID).
        old_bot = "123456789012345678"
        replies = {**seen, "other GET /users/@me": {"id": old_bot, "bot": True}}
        rc, out, calls = self.asked(root, replies, "check", "--flow", "second")
        self.assertEqual((out["state"], out["action"]["id"], out["facts"]["bot_in_use"]), ("todo", "switch-bot", old_bot), out)
        self.assertNotIn("", out["action"]["args"])
        self.assertIn(["GET", "/users/@me", False], calls, "the key the core reads was asked, not the saved one")
        rc, out, _ = self.asked(root, replies, *out["action"]["args"])
        self.assertEqual((rc, out["state"]), (0, "done"), out)
        self.assertEqual(self.core_view(root)[:2], [self.BOT, True])
        self.assertEqual((self.room / "config.json").read_bytes(), written)
        self.assertEqual(old_file.read_text(), self.OLD_KEY)
        # He fills in a Bot ID later: his entry is his again (the choice was for the entry as it was).
        self.owners_entry(root, {"token_file": str(old_file), "bot_id": old_bot})
        self.assertEqual(self.core_view(root)[0], old_bot)
        # His file's key is this same Bot's and Discord takes it: done as it is, nothing to switch.
        self.code(root, "pl.note_side('claude', {'bot_id': '1'}); import os; os.remove(str(pl.SIDES_NOTE))")
        self.owners_entry(root, {"token_file": str(old_file)})
        old_file.write_text("DISCORD_BOT_TOKEN=unit-test-current-bot\n")
        replies = {**seen, "other GET /users/@me": {"id": self.BOT, "bot": True}}
        rc, out, _ = self.asked(root, replies, "check", "--flow", "second")
        self.assertEqual(out["state"], "done", out)
        rc, out, calls = self.asked(root, replies, "check", "--flow", "second")
        self.assertEqual((out["state"], ["GET", "/users/@me", False] in calls), ("done", False), "asked once, then kept")

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI")
    def test_the_same_bot_with_a_new_key_is_switched_to_the_saved_key(self):
        root = self.plugin("claude")
        self.second_side(root)
        old_file = self.tmp / "old-claude-token.env"  # his own file: the key from before the reset
        old_file.write_text(self.OLD_KEY)
        written = self.owners_entry(root, {"bot_id": self.BOT, "token_file": str(old_file)})
        g, c = self.GUILD, self.CHANNEL
        replies = {**self.guild_replies(), f"/channels/{c}": {"id": c, "guild_id": g, "type": 0},
                   "other GET /users/@me": "401"}
        rc, out, _ = self.asked(root, replies, "check", "--flow", "second")
        self.assertEqual((out["state"], out["action"]["id"]), ("todo", "switch-bot"), out)
        self.assertIn(str(old_file), out["say"])
        self.assertEqual(self.core_view(root)[:2], [self.BOT, False], "the core still reads his old key")
        self.assertEqual(self.setup(root, "status")[1]["facts"]["finished"], False)
        rc, out, _ = self.asked(root, replies, *out["action"]["args"])
        self.assertEqual(out["state"], "done", out)
        self.assertEqual(self.core_view(root)[:2], [self.BOT, True], "the core now reads the saved key")
        self.assertEqual((self.room / "config.json").read_bytes(), written)
        self.assertEqual(old_file.read_text(), self.OLD_KEY)
        # He points his entry at another file later: his entry is used again.
        self.owners_entry(root, {"bot_id": self.BOT, "token_file": str(old_file) + ".3"})
        self.assertEqual(self.core_view(root)[1], False)
        self.assertEqual(self.code(root, "print(pl.side_entry('claude')['token_file'])").strip(), str(old_file) + ".3")
        (self.room / "config.json").write_bytes(written)
        # His entry changed since the look: a button from before does nothing.
        self.code(root, "import os; os.remove(str(pl.SIDES_NOTE))")
        rc, out, _ = self.asked(root, replies, "check", "--flow", "second")
        args = out["action"]["args"]
        self.owners_entry(root, {"bot_id": self.BOT, "token_file": str(old_file) + ".2"})
        rc, out, _ = self.asked(root, replies, *args)
        self.assertEqual((out["state"], self.core_view(root)[1]), ("todo", False), out)
        # Removed: his entry is used again, his files as they were.
        self.code(root, "pl.discord_call = lambda *a: None\npl.uninstall('claude')")
        self.assertEqual(old_file.read_text(), self.OLD_KEY)

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI")
    def test_the_second_side_is_shown_its_invite_link(self):
        root = self.plugin("claude")
        self.second_side(root)
        g = self.GUILD
        rc, out, calls = self.asked(root, {f"/guilds/{g}": "404"}, "check", "--flow", "second")
        self.assertEqual((out["step"], out["state"], out["action"]["id"]), (6, "todo", "check-5"), out)
        url = out["facts"]["invite_url"]
        self.assertTrue(url.startswith("https://discord.com/oauth2/authorize?"), url)
        self.assertIn(f"guild_id={g}", url)
        self.assertIn("permissions=309237746752&", url, "no Manage Channels on the second side")
        self.assertNotIn("管理頻道", out["facts"]["needs"])
        rc, out, _ = self.asked(root, {f"/guilds/{g}": "404"}, "check", "--flow", "second", "--with-manager")
        self.assertIn(f"permissions={309237746752 | (1 << 28)}&", out["facts"]["invite_url"], "the manager runs here")
        self.assertIn("--with-manager", out["action"]["args"])
        self.assertIn("管理身分組", out["facts"]["needs"])
        self.assert_no_leak(json.dumps(out))

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI")
    def test_the_second_side_must_use_the_same_server(self):
        root = self.plugin("claude")
        self.second_side(root)
        prog = self.progress()
        prog["guild"] = "100000000000000007"
        (self.room / "state" / "setup-claude.json").write_text(json.dumps(prog), "utf-8")
        rc, out, calls = self.asked(root, {}, "check", "--flow", "second")
        self.assertEqual((rc, out["state"], calls), (1, "stuck", []), out)
        self.assertIn("同一個伺服器", out["say"])
        prog.pop("guild")
        (self.room / "state" / "setup-claude.json").write_text(json.dumps(prog), "utf-8")
        rc, out, calls = self.asked(root, {**self.guild_replies(), f"/channels/{self.CHANNEL}": {
            "id": self.CHANNEL, "guild_id": "100000000000000007"}}, "check", "--flow", "second")
        self.assertEqual(out["state"], "stuck", "a channel of another server is not taken")
        self.assertFalse((self.room / "allow.json").exists())

    def test_channel_permissions_follow_discords_order(self):
        root = self.plugin("claude")
        g, me, r1, r2 = "100000000000000001", "100000000000000052", "100000000000000021", "100000000000000022"
        out = self.code(root, "\n".join([
            f"g = {{'id': {g!r}, 'owner_id': '1'}}; m = {{'roles': [{r1!r}, {r2!r}]}}",
            f"roles = [{{'id': {g!r}, 'permissions': '1024'}}, {{'id': {r1!r}, 'permissions': str(1 << 28)}}, {{'id': {r2!r}, 'permissions': '0'}}]",
            "def ch(*o): return {'permission_overwrites': list(o)}",
            f"print(json.dumps([ps.channel_permissions(g, m, roles, ch(), {me!r}),",
            f"  ps.channel_permissions(g, m, roles, ch({{'id': {r2!r}, 'type': 0, 'deny': str(1 << 28)}}), {me!r}),",
            f"  ps.channel_permissions(g, m, roles, ch({{'id': {r2!r}, 'type': 0, 'deny': str(1 << 28)}}, {{'id': {me!r}, 'type': 1, 'allow': str(1 << 28)}}), {me!r}),",
            f"  ps.channel_permissions(g, m, roles, ch({{'id': {g!r}, 'type': 0, 'deny': '1024'}}), {me!r}),",
            f"  ps.channel_permissions(g, m, [{{'id': {r1!r}, 'permissions': '8'}}], ch({{'id': {me!r}, 'type': 1, 'deny': str(1 << 28)}}), {me!r}) == ps.ALL_PERMISSIONS]))"]))
        self.assertEqual(json.loads(out), [1024 | (1 << 28), 1024, 1024 | (1 << 28), 1 << 28, True])

    # -------------------------------------------------------------- removal from the panel, and the whole way

    CODEX_SID = "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d"
    CODEX_LABEL = "Codex-測試"
    CODEX_ROSTER_MSG = "100000000000000062"
    # Stand-ins for a removal: Discord through the side's program, the detached start, the apps' command lines.
    REMOVAL = "\n".join([
        "def discord(s, tok, m, p, b=None):",
        "    calls.append([m, p, s])",
        "    if m == 'GET' and '/messages/' in p:  # the roster note, as this side's Bot posted it",
        "        return {'id': p.rsplit('/', 1)[1], 'channel_id': p.split('/')[2],",
        "                'author': {'id': pl.side_bot(s)}, 'content': pl.roster_note_head(s) + '[JJ]：…'}",
        "pl.discord_call = discord",
        # The Codex program reads its Bot's token its own way (part 4); here each side's kept file.
        "pl.side_token = lambda s: core.read_token_file(str(pl.ROOM / (s + '-bot.dpapi')))",
        "class Child: pid = 1",
        "ps.spawn = lambda argv, **kw: calls.append(['SPAWN', argv, kw.get('cwd'), kw.get('creationflags')]) or Child()",
        "pl.shutil.which = lambda name: 'C:/fake/' + name",
        "def cli(exe, side, home, args, timeout):",  # the app's command line: takes the plugin off its record
        "    calls.append(['CLI', side, args])",
        "    if args[1] in ('uninstall', 'remove'):",
        "        import pathlib; h = pathlib.Path(home) / 'plugins'",
        "        (h / 'installed_plugins.json').write_text('{}') if side == 'claude' else pl.shutil.rmtree(h / 'cache')",
        "    return True, ''",
        "pl._app_cli = cli"])

    @staticmethod
    def at_once(argv):
        """THE FINISH's command line (plugin_life.py finish ..., from its stand-in) as plugin_setup's
        own finish runs it here: the same options, confirming once (--for 0)."""
        args = list(argv[4:])
        args[args.index("--for") + 1] = "0"
        return args

    QUICK = "\npl.PLUGIN_OUT_WAIT = 0"

    def apps_list_the_plugin(self):
        """Both apps' own records show this plugin installed (the removal takes it out with their command lines)."""
        claude = self.tmp / "claude-home" / "plugins" / "installed_plugins.json"
        claude.parent.mkdir(parents=True, exist_ok=True)
        claude.write_text(json.dumps({"version": 2, "plugins": {"discord-ai-room@ai-room": [{"version": "2.0.0"}]}}), "utf-8")
        codex = self.tmp / "codex-home" / "plugins" / "cache" / "ai-room" / "discord-ai-room" / "2.0.0" / ".codex-plugin"
        codex.mkdir(parents=True, exist_ok=True)
        (codex / "plugin.json").write_text("{}", "utf-8")

    def owners_files(self):
        """What the owner has in the shared folder before setup: his notes, never touched."""
        (self.room / "notes").mkdir(parents=True, exist_ok=True)
        (self.room / "notes" / "my-notes.md").write_bytes("我的筆記\n".encode("utf-8"))

    def first_side_whole(self, root):
        """Steps 1 to 8 on the Claude side, through the JSON commands, Discord faked."""
        self.room_done(root)
        self.register()
        roster_path = f"/channels/{self.ROSTER}/messages/{self.ROSTER_MSG}"
        rc, out, _ = self.asked(root, {roster_path: {"id": self.ROSTER_MSG, "content": f"- 呼叫 @{self.LABEL}｜參加 主頻道"}},
                                "check", "--step", "7", "--session", self.SID)
        self.assertEqual(out["state"], "done", out)
        held = hold_lock(self.room / "state" / "receiver-claude.lock")  # the collector runs
        try:
            out, starts = self.starter(root)
            self.assertEqual(starts, [])
            (self.room / "state" / "poll-cursor-claude.json").write_text(json.dumps({self.CHANNEL: self.NOTICE}), "utf-8")
            self.waiter(time.time() - 100)
            self.asked(root, {f"POST /channels/{self.CHANNEL}/messages": {"id": self.TEST_MSG}}, "check", "--step", "8")
            told = self.room / "state" / "notified" / f"{self.SID}.json"
            told.parent.mkdir(parents=True)
            told.write_text(json.dumps({f"{self.CHANNEL}:{self.TEST_MSG}": {"channel": self.CHANNEL, "id": self.TEST_MSG}}), "utf-8")
            self.woke_by(root, self.TEST_MSG)
            self.waiter(time.time() + 2)
            rc, out, _ = self.asked(root, {}, "check", "--step", "8")
            self.assertEqual((out["state"], out["facts"]["wake"]), ("done", "woke"), out)
        finally:
            held.close()
        self.assertTrue(self.setup(root, "status")[1]["facts"]["finished"])

    def second_side_joins(self, root):
        """The Codex side on the same computer: its own program in place, its Bot's token kept as its
        token window keeps it (codex-bot.dpapi, step 4 its own check), its Bot let into #ai-room, a
        conversation registered."""
        self.token_done(root, token=self.HELPER_TOKEN, bot=self.OTHER_BOT, side="codex")
        rc, out = self.setup(root, "check", "--step", "4")
        self.assertEqual((out["state"], out["facts"]["bot_id"]), ("done", self.OTHER_BOT), out)
        g, c = self.GUILD, self.CHANNEL
        role = {"id": "100000000000000022", "permissions": "309237746752"}
        replies = {f"other /guilds/{g}": {"id": g, "name": "我的 AI 討論室", "owner_id": self.OWNER},
                   f"other /guilds/{g}/members/{self.OTHER_BOT}": {"user": {"id": self.OTHER_BOT}, "roles": [role["id"]]},
                   f"other /guilds/{g}/roles": [self.EVERYONE_ROLE, role],
                   f"other /channels/{c}": {"id": c, "guild_id": g, "type": 0}}
        rc, out, calls = self.asked(root, replies, "check", "--flow", "second")
        self.assertEqual((out["state"], out["facts"]["flow"]), ("done", "second"), out)
        self.assertEqual([x for x in calls if x[0] != "GET"], [], "joining changes nothing in Discord")
        self.assertEqual(json.loads((self.room / "allow.json").read_text("utf-8"))["bots"],
                         {"claude": self.BOT, "codex": self.OTHER_BOT}, "each side's Bot in its own entry")
        reg = json.loads((self.room / "registry.json").read_text("utf-8"))
        reg["sessions"].append({"side": "codex", "session": self.CODEX_SID, "label": self.CODEX_LABEL, "threads": ["main"]})
        (self.room / "registry.json").write_text(json.dumps(reg), "utf-8")
        (self.room / "state" / "roster-msg-codex.json").write_text(json.dumps({"id": self.CODEX_ROSTER_MSG}), "utf-8")
        inbox = self.room / "state" / "inbox" / f"{self.CODEX_SID}.jsonl"
        inbox.parent.mkdir(parents=True, exist_ok=True)
        inbox.write_text("{}\n", "utf-8")
        roster_path = f"/channels/{self.ROSTER}/messages/{self.CODEX_ROSTER_MSG}"
        rc, out, _ = self.asked(root, {f"other {roster_path}": {"id": self.CODEX_ROSTER_MSG, "content": f"@{self.CODEX_LABEL}"}},
                                "check", "--step", "7", "--session", self.CODEX_SID)
        self.assertEqual(out["state"], "done", out)

    # The Codex program's wake, run for real, with the app's parts stood in for: codex.exe accepts the
    # notice into that same conversation and the wake link opens. Prints what was queued and linked.
    CODEX_WAKES = "\n".join([
        "import ai_room_codex as cx; got = []",
        "cx.config = lambda: {'main': CH}",
        "cx.check_app = lambda log=None, force=False: 'codex.exe'",
        "cx.app_codex = lambda: 'codex.exe'",
        "cx.app_runs = lambda exe: True",
        "cx.thread_busy = lambda sid: False",
        "cx.queue_notice = lambda exe, sid, text: got.append(['queue', sid])",
        "cx.wake_link = lambda sid: got.append(['link', sid])",
        "cx.wake_idle()",
        "print(json.dumps(got))"])

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI; the shortcut is Windows'")
    def test_step8_on_codex_desktop_tests_an_idle_conversation_and_counts_the_apps_wake(self):
        claude, codex = self.plugin("claude", "a"), self.plugin("codex", "b")
        self.first_side_whole(claude)
        self.second_side_joins(codex)
        sid, state = self.CODEX_SID, self.room / "state"
        held = hold_lock(state / "receiver-codex.lock")
        try:
            out, starts = self.starter(codex, "--side", "codex")
            self.assertEqual(starts, [])
            (state / "poll-cursor-codex.json").write_text(json.dumps({self.CHANNEL: self.NOTICE}), "utf-8")
            sent = {f"other POST /channels/{self.CHANNEL}/messages": {"id": self.TEST_MSG}}
            rc, out, calls = self.asked(codex, sent, "check", "--step", "8")
            self.assertEqual((out["state"], calls), ("waiting", []), "working (no idle mark): no test yet")
            # A mark whose wake is already under way (a notice queued for other mail): not waiting.
            mark = state / "idle" / f"{sid}.json"
            mark.parent.mkdir(parents=True, exist_ok=True)
            mark.write_text(json.dumps({"side": "codex", "turn_id": "turn-0", "since": time.time() - 200,
                                        "queued": True, "told": {}}), "utf-8")
            rc, out, calls = self.asked(codex, sent, "check", "--step", "8")
            self.assertEqual((out["state"], calls), ("waiting", []), out)
            # Its turn ended on the desktop: the Stop hook left the idle mark, and no waiter runs.
            mark.write_text(json.dumps({"side": "codex", "turn_id": "turn-1", "since": time.time() - 100}), "utf-8")
            self.assertFalse((state / "waiters" / f"{sid}.json").exists())
            rc, out, calls = self.asked(codex, sent, "check", "--step", "8")
            self.assertEqual([c[:3] for c in calls], [["POST", f"/channels/{self.CHANNEL}/messages", False]], out)
            self.assertEqual((out["state"], out["facts"]["wake_sent"], out["facts"]["woke"]), ("waiting", True, False), out)
            # The collector puts it in the inbox; the Codex program queues it in the app and opens the link.
            (state / "inbox" / f"{sid}.jsonl").write_text(json.dumps(
                {"channel": self.CHANNEL, "main": True, "id": self.TEST_MSG, "from": "設定", "tag": self.CODEX_LABEL}) + "\n", "utf-8")
            got = json.loads(self.code(codex, f"CH = {self.CHANNEL!r}\n" + self.CODEX_WAKES))
            self.assertEqual(got, [["queue", sid], ["link", sid]])
            rc, out, calls = self.asked(codex, {}, "check", "--step", "8")
            f = out["facts"]
            self.assertEqual((out["state"], f["delivered"], f["woke"], f["active_after_wake"], calls),
                             ("done", True, True, False, []), out)
            self.assertIn("要在桌面上看", out["say"])
            self.assertFalse(mark.exists(), "the wake took the idle mark")
            # A turn of it ended after the wake: its Stop hook left a new idle mark.
            mark.write_text(json.dumps({"side": "codex", "turn_id": "turn-2", "since": time.time() + 2}), "utf-8")
            rc, out, calls = self.asked(codex, {}, "check", "--step", "8")
            self.assertEqual((out["state"], out["facts"]["active_after_wake"]), ("done", True), out)
            mark.unlink()
            # A record of what the turn that had ended was told is not a new turn.
            window = state / "codex-windows" / f"{sid}.json"
            pending = window.read_bytes()
            window.write_text(json.dumps({"turn_id": "turn-1", "expires": time.time() + 60, "notified": {}}), "utf-8")
            rc, out, calls = self.asked(codex, {}, "check", "--step", "8")
            self.assertEqual((out["state"], out["facts"]["active_after_wake"]), ("done", False), out)
            window.write_bytes(pending)
            # The turn the wake started takes over what the notice told at its first step.
            self.code(codex, f"import ai_room_codex as cx; cx.adopt_window({sid!r}, 'turn-2')")
            rc, out, calls = self.asked(codex, {}, "check", "--step", "8")
            self.assertEqual((out["state"], out["facts"]["active_after_wake"]), ("done", True), out)
        finally:
            held.close()

    # Step 8's background check, as Codex's guide starts it (`check --step 8 --watch`): a stand-in
    # for starting processes; prints [the answer, what was started].
    WATCH = "\n".join([
        "starts = []",
        "class Child: pid = 1",
        "ps.spawn = lambda argv, **kw: starts.append([argv, kw.get('creationflags')]) or Child()",
        "def no_discord(*a, **k): raise AssertionError('no Discord call here')",
        "core.api = no_discord",
        "print(json.dumps([ps.run(['check', '--step', '8', '--side', 'codex', '--watch']), starts]))"])

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI; the shortcut is Windows'")
    def test_codex_first_then_claude_second_each_by_its_own_steps(self):
        """The other order: the Codex side sets the room up by the steps its guide runs (no panel: the
        same commands with --side codex, its token through its own window, the step 8 wake test kept
        asking in the background), then the Claude side joins by the second side's short flow. Discord
        is faked; nothing runs in the background for real."""
        codex, claude = self.plugin("codex", "a"), self.plugin("claude", "b")
        sid, state, g, c = self.CODEX_SID, self.room / "state", self.GUILD, self.CHANNEL
        lib = "import ai_room as core\n"
        # Step 1, then step 2 (the server's link, pasted in the conversation).
        self.assertEqual(self.setup(codex, "do", "begin")[1]["state"], "done")
        rc, out = self.setup(codex, "status", "--session", sid)
        self.assertEqual((out["facts"]["flow"], out["facts"]["checks"][0]), ("first", ["check", "--step", "2", "--side", "codex"]), out)
        self.assertEqual(self.setup(codex, "check", "--step", "2")[1]["state"], "todo")
        rc, out = self.setup(codex, "do", "guild", "--side", "codex", "--link", f"https://discord.com/channels/{g}/{c}")
        self.assertEqual(out["state"], "done", out)
        # Step 4: its own token window (codex-bot.dpapi).
        rc, out = self.setup(codex, "check", "--step", "4")
        self.assertEqual(out["action"]["args"], ["do", "token-window", "--side", "codex"], out)
        _, _, _, runs = self.window(codex, {"inputs": ["TOKEN"], "me": [self.ME], "apps": [self.APP]}, side="codex")
        self.assertEqual((runs[0][0], runs[0][3], runs[0][4]["state"]), (0, True, "done"), runs)
        # Step 5, then step 6: #ai-room, the owner's !我, and 「是我」 run as its button says.
        rc, out, _ = self.asked(codex, self.guild_replies(), "check", "--step", "5")
        self.assertEqual(out["state"], "done", out)
        rc, out, calls = self.asked(codex, {**self.made_replies(), self.messages_path(): []}, "do", "channel")
        self.assertEqual(out["state"], "waiting", out)
        notice = [x[3]["content"] for x in calls if x[0] == "POST" and x[1] == f"/channels/{c}/messages"]
        self.assertEqual(len(notice), 1, calls)
        self.assertIn("Codex 對話會問你那是不是你", notice[0])
        self.assertNotIn("面板", notice[0], "no panel on the Codex side")
        self.assertIn("Codex 對話會問你", out["say"])
        put = f"PUT /channels/{c}/permissions/{self.OWNER}"
        rc, out, _ = self.asked(codex, {self.messages_path(): self.claims(), put: "403"}, "check", "--step", "6")
        self.assertEqual((out["action"]["id"], out["action"]["args"]),
                         ("confirm-owner", ["do", "confirm-owner", "--side", "codex", "--user", self.OWNER]), out)
        rc, out, _ = self.asked(codex, {self.messages_path(): self.claims(), put: "403"}, *out["action"]["args"])
        self.assertEqual(out["state"], "done", out)
        entry = json.loads((self.room / "sides.json").read_text("utf-8"))["sides"]["codex"]
        self.assertEqual((entry["bot_id"], Path(entry["token_file"]).name), (self.BOT, "codex-bot.dpapi"))
        # The Codex program uses what setup kept (no channel.json of the 1.9 way): its Bot, its token.
        got = json.loads(self.code(codex, lib + "\n".join([
            "import ai_room_codex as cx, hashlib",
            f"cx.discord_api = lambda tok, m, p, b=None, files=None: {{'id': {self.BOT!r}, 'bot': True, 'username': 'x'}}",
            "tok, bot = cx.identity(); cfg = cx.config()",
            "print(json.dumps([hashlib.sha256(tok.encode()).hexdigest(), bot['id'], cfg['sides']['codex']['bot_id'], cfg['allow']]))"])))
        self.assertEqual(got, [hashlib.sha256(FAKE_TOKEN.encode()).hexdigest(), self.BOT, self.BOT, sorted([self.BOT, self.OWNER])])
        # Step 7: the conversation registers itself (its guide runs join-room); here what join-room leaves.
        rc, out, _ = self.asked(codex, {}, "check", "--step", "7", "--session", sid)
        self.assertEqual((out["state"], out["action"]["id"]), ("todo", "join-room"), out)
        self.assertIn("這個 Codex 對話會自己取一個名牌登記", out["say"])
        (self.room / "registry.json").write_text(json.dumps({"version": 1, "sessions": [
            {"side": "codex", "session": sid, "label": self.CODEX_LABEL, "threads": ["main"]}]}), "utf-8")
        (state / "roster-msg-codex.json").write_text(json.dumps({"id": self.CODEX_ROSTER_MSG}), "utf-8")
        roster = f"/channels/{self.ROSTER}/messages/{self.CODEX_ROSTER_MSG}"
        rc, out, _ = self.asked(codex, {roster: {"id": self.CODEX_ROSTER_MSG, "content": f"@{self.CODEX_LABEL}"}},
                                *out["action"]["args"])
        self.assertEqual(out["state"], "done", out)
        # Step 8: start collecting, then the background check; the turn ends, the test wakes it.
        held = hold_lock(state / "receiver-codex.lock")
        try:
            out, starts = self.starter(codex, "--side", "codex")
            self.assertEqual(starts, [])
            (state / "poll-cursor-codex.json").write_text(json.dumps({c: self.NOTICE}), "utf-8")
            out, starts = json.loads(self.code(codex, lib + self.WATCH))
            self.assertEqual((out["state"], out["facts"]["watch"]), ("waiting", "started"), out)
            (argv, flags), = starts
            self.assertEqual(argv[-6:], ["check", "--step", "8", "--side", "codex", "--watching"])
            self.assertEqual((argv[1:3], Path(argv[3]).name), (["-I", "-B"], "plugin_setup.py"))
            self.assertEqual((flags & 0x08000000, flags & 0x08), (0x08000000, 0), "a console with no window, never detached")
            self.assertEqual(sorted(p.name for p in state.iterdir() if "watch" in p.name), [], "no file of its own")
            # It stops once this side is not installed (a removal meanwhile), before asking anything.
            out = json.loads(self.code(codex, "pl.mine_of = lambda rec, side: {}\n"
                                              "print(json.dumps(ps.watch_step8('codex', every=0, limit=60)))"))
            self.assertEqual((out["state"], out["facts"]["watch"]), ("todo", "ended"), out)
            mark = state / "idle" / f"{sid}.json"
            mark.parent.mkdir(parents=True, exist_ok=True)
            mark.write_text(json.dumps({"side": "codex", "turn_id": "turn-1", "since": time.time() - 100}), "utf-8")
            sent = {f"POST /channels/{c}/messages": {"id": self.TEST_MSG}}
            # The background check itself: it asks step 8 again until it is not waiting (or its time is up).
            pre = "ps.WATCH_EVERY = 0.05\n"
            rc, out, calls = self.asked(codex, sent, "check", "--step", "8", "--side", "codex", "--watching",
                                        pre=pre + "ps.WATCH_LIMIT = 0.5")
            self.assertEqual((out["state"], out["facts"]["wake_sent"]), ("waiting", True), out)
            posts = [x for x in calls if x[0] == "POST"]
            self.assertEqual(len(posts), 1, "sent once, however often it asks")
            self.assertIn("這是 Codex 對話送的叫醒測試", posts[0][3]["content"])
            self.assertTrue(posts[0][3]["content"].startswith(f"[設定]→[{self.CODEX_LABEL}]："))
            (state / "inbox" / f"{sid}.jsonl").parent.mkdir(parents=True, exist_ok=True)
            (state / "inbox" / f"{sid}.jsonl").write_text(json.dumps(
                {"channel": c, "main": True, "id": self.TEST_MSG, "from": "設定", "tag": self.CODEX_LABEL}) + "\n", "utf-8")
            self.assertEqual(json.loads(self.code(codex, f"CH = {c!r}\n" + self.CODEX_WAKES)), [["queue", sid], ["link", sid]])
            rc, out, calls = self.asked(codex, {}, "check", "--step", "8", "--side", "codex", "--watching", pre=pre)
            self.assertEqual((out["state"], out["facts"]["woke"], calls), ("done", True, []), out)
            rc, out = self.setup(codex, "status", "--session", sid)
            self.assertTrue(out["facts"]["finished"], out)
        finally:
            held.close()
        # The Claude side second: its token (another Bot), the short flow, its conversation, its wake.
        self.token_done(claude, token=self.HELPER_TOKEN, bot=self.OTHER_BOT)
        rc, out = self.setup(claude, "status", "--session", self.SID)
        self.assertEqual((out["facts"]["flow"], out["facts"]["checks"][0]),
                         ("second", ["check", "--flow", "second", "--side", "claude"]), out)
        role = {"id": "100000000000000022", "permissions": "309237746752"}
        replies = {f"other /guilds/{g}": {"id": g, "name": "我的 AI 討論室", "owner_id": self.OWNER},
                   f"other /guilds/{g}/members/{self.OTHER_BOT}": {"user": {"id": self.OTHER_BOT}, "roles": [role["id"]]},
                   f"other /guilds/{g}/roles": [self.EVERYONE_ROLE, role],
                   f"other /channels/{c}": {"id": c, "guild_id": g, "type": 0}}
        rc, out, calls = self.asked(claude, replies, "check", "--flow", "second")
        self.assertEqual((out["state"], out["facts"]["flow"]), ("done", "second"), out)
        self.assertEqual(json.loads((self.room / "allow.json").read_text("utf-8"))["bots"],
                         {"codex": self.BOT, "claude": self.OTHER_BOT}, "each side's Bot in its own entry")
        reg = json.loads((self.room / "registry.json").read_text("utf-8"))
        reg["sessions"].append({"side": "claude", "session": self.SID, "label": self.LABEL, "threads": ["main"]})
        (self.room / "registry.json").write_text(json.dumps(reg), "utf-8")
        (state / "roster-msg-claude.json").write_text(json.dumps({"id": self.ROSTER_MSG}), "utf-8")
        roster = f"/channels/{self.ROSTER}/messages/{self.ROSTER_MSG}"
        rc, out, _ = self.asked(claude, {f"other {roster}": {"id": self.ROSTER_MSG, "content": f"@{self.LABEL}"}},
                                "check", "--step", "7", "--session", self.SID)
        self.assertEqual(out["state"], "done", out)
        held = hold_lock(state / "receiver-claude.lock")
        try:
            self.starter(claude)
            (state / "poll-cursor-claude.json").write_text(json.dumps({c: self.NOTICE}), "utf-8")
            self.waiter(time.time() - 100)
            rc, out, calls = self.asked(claude, {f"other POST /channels/{c}/messages": {"id": self.TEST_MSG}},
                                        "check", "--step", "8")
            self.assertIn("這是設定面板送的叫醒測試", [x for x in calls if x[0] == "POST"][0][3]["content"])
            self.woke_by(claude, self.TEST_MSG)
            self.waiter(time.time() + 2)
            rc, out, _ = self.asked(claude, {}, "check", "--step", "8")
            self.assertEqual((out["state"], out["facts"]["woke"]), ("done", True), out)
        finally:
            held.close()
        self.assertTrue(self.setup(claude, "status")[1]["facts"]["finished"])
        self.assertTrue(self.setup(codex, "status")[1]["facts"]["finished"], "the first side stays set up")

    def assert_cards(self, out):
        f = out["facts"]
        for card in ("remove", "keep", "by_hand"):
            self.assertIsInstance(f[card], list)
            for row in f[card]:
                self.assertTrue(len(row) == 2 and all(isinstance(x, str) and x for x in row), row)
        self.assertIn(["Discord 伺服器、頻道、機器人", "不動，它們是你的。不要了，自己到 Discord 和 Developer Portal 刪。"],
                      f["keep"], "the owner's Discord is always listed as kept")
        return {label: value for label, value in f["remove"]}, {label: value for label, value in f["keep"]}, f["by_hand"]

    def assert_discord_kept(self, calls):
        """Only what this computer made goes: never the server, a channel, the roster thread or a Bot."""
        for x in calls:
            if x[0] in ("DELETE", "PATCH", "PUT", "POST"):
                self.assertRegex(x[1], r"^/channels/\d+/messages/\d+$|^/applications/\d+/guilds/\d+/commands/\d+$", x)

    def test_the_removal_cards_show_each_python_copy_once_and_list_the_rest_of_python_as_his(self):
        root = self.plugin("claude")
        py = self.room / "python"
        copy, kept = py / "3.14.10-abcdef012345", py / "3.14.10-kept00000001"
        for folder in (copy, kept):
            folder.mkdir(parents=True)
        (py / "readme.txt").write_text("我的筆記", "utf-8")
        rep = {"removed": [str(copy / "LICENSE.txt"), str(copy / "Lib" / "site.py"), str(self.room / "ai_room.py")],
               "in_use": [str(copy / "python.exe"), str(copy / "python314.dll")], "python_copies": [str(copy)],
               "python_kept": [[str(kept), "not_ours"]], "cleared": []}
        goes, stays, _ = json.loads(self.code(root, "print(json.dumps(ps.side_rows(json.loads(sys.argv[2]), '', False)))"
                                              .replace("sys.argv[2]", repr(json.dumps(rep)))))
        self.assertIn(["共用資料夾裡的程式和紀錄", "1 個檔"], goes, "the copy's files are not counted one by one")
        self.assertIn(["討論室自己的 Python（設定時下載的那份；直接刪，不進 trash）", str(copy)], goes)
        self.assertIn(["使用中，之後再清（程式放開後照原樣才刪）", f"{copy}（討論室自己的 Python，2 個檔）"], stays)
        self.assertIn(["討論室 Python 資料夾裡的一份（不是設定時下載、記下來的那一份（或記下後被換過），不刪）", str(kept)], stays)
        left = json.loads(self.code(root, "print(json.dumps(ps.left_for_owner([json.loads(sys.argv[2])])))"
                                    .replace("sys.argv[2]", repr(json.dumps(rep)))))
        self.assertEqual(left, [str(py / "readme.txt")], "python/ itself is not his; what else is in it is")

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI; the shortcut is Windows'")
    def test_whole_way_first_side_second_side_then_removal_one_then_both(self):
        self.owners_files()
        claude, codex = self.plugin("claude", "a"), self.plugin("codex", "b")
        self.first_side_whole(claude)
        self.second_side_joins(codex)
        self.apps_list_the_plugin()
        link = self.startup() / "AI Room Claude (plugin).lnk"
        self.assertTrue(link.is_file())

        # The panel's 「移除…」, both sides: only a look (the other side's own removal step, dry run).
        before = self.room_files_but_state()
        rc, out, calls = self.asked(claude, {}, "removal", "--both", pre=self.REMOVAL)
        self.assertEqual((rc, out["state"], out["step"]), (0, "todo", None), out)
        self.assertEqual(out["action"], {"id": "remove-confirm", "label": "確定兩邊都刪",
                                         "args": ["removal", "--side", "claude", "--both", "--confirm", "--mark", out["action"]["args"][-1]]})
        goes, keeps, hand = self.assert_cards(out)
        self.assertEqual(goes["Codex 登記的對話"], "1 個（從名冊拿掉）")
        self.assertEqual(goes["Claude 開機自動啟動"], link.name)
        self.assertEqual(goes["Claude 機器人金鑰"], "移到 trash 資料夾（不是刪掉）")
        self.assertIn("claude plugin uninstall", goes["Claude 外掛"])
        self.assertIn("codex plugin remove", goes["Codex 外掛"])
        self.assertEqual([v for k, v in out["facts"]["keep"] if k.startswith("你的檔")],
                         [str(self.room / n) for n in ("config.json", "notes")],
                         "both going: the owner's files are listed, the programs' are not (the registry is the core's)")
        self.assertEqual(goes["空鎖檔、移除紀錄、清空的名冊、收件程式的紀錄檔"], "兩邊都移除完、沒有東西在等了就直接刪（不進 trash）")
        self.assertEqual(hand, [])
        self.assertEqual([x for x in calls if x[0] != "CLI"], [], "a look calls nothing and starts nothing")
        self.assertTrue(all(x[2] == ["plugin", "--help"] for x in calls), calls)
        self.assertEqual(self.room_files_but_state(), before, "a look changes nothing")

        # 「只刪這邊」 from the Codex side: Codex goes, the Claude side keeps working.
        rc, out, calls = self.asked(codex, {}, "removal", pre=self.REMOVAL)
        self.assertEqual(out["action"]["args"][:-1], ["removal", "--side", "codex", "--confirm", "--mark"])
        goes, keeps, hand = self.assert_cards(out)
        self.assertEqual(keeps["共用程式和設定"], "留著：Claude 那一邊還在用")
        rc, out, calls = self.asked(codex, {}, *out["action"]["args"], pre=self.REMOVAL)
        self.assertEqual((rc, out["state"], out["facts"]["plugin_later"]), (0, "done", True), out)
        self.assert_discord_kept(calls)
        self.assertIn(["DELETE", f"/channels/{self.ROSTER}/messages/{self.CODEX_ROSTER_MSG}", "codex"], calls, out)
        spawn, = [x for x in calls if x[0] == "SPAWN"]
        stand_in = Path(spawn[1][3])
        self.assertEqual(spawn[1][1:3] + spawn[1][4:7], ["-I", "-B", "finish", "--side", "codex"])
        self.assertEqual((stand_in.name, stand_in.parent.parent), ("plugin_life.py", self.tmp / "temp"),
                         "THE FINISH runs from a stand-in in the temp folder, never from the plugin")
        self.assertTrue(stand_in.parent.name.startswith("ai-room-cleaner-"))
        self.assertEqual(stand_in.read_bytes(), (codex / "lib" / "plugin_life.py").read_bytes())
        argv = spawn[1]
        self.assertEqual(argv[argv.index("--home") + 1], str(self.tmp / "codex-home"))
        self.assertIn("--take", argv, "the App's command line takes it out")
        self.assertNotIn(argv[argv.index("--after") + 1], ("", "0"), "it waits for the removal's own command to end")
        self.assertEqual(Path(spawn[2]), self.tmp / "temp", "not started in the plugin's folder, which the app deletes")
        self.assertFalse(any(x[0] == "CLI" and x[2][1] == "remove" for x in calls), "the plugin itself only later")
        # The detached last part: Codex's plugin out with its own command line.
        rc, out, calls = self.asked(codex, {}, *self.at_once(spawn[1]),
                                    pre=self.REMOVAL + "\npl.PLUGIN_OUT_WAIT = 0")
        self.assertEqual(out["state"], "done", out)
        self.assertIn(["CLI", "codex", ["plugin", "remove", "discord-ai-room@ai-room"]], calls)
        self.assertEqual(self.rec()["sides"].keys(), {"claude"})
        self.assertTrue(self.setup(claude, "status")[1]["facts"]["finished"], "the Claude side is still set up")
        self.assertEqual(json.loads((self.room / "sides.json").read_text("utf-8"))["sides"].keys(), {"claude"})
        self.assertEqual(json.loads((self.room / "allow.json").read_text("utf-8"))["bots"], {"claude": self.BOT},
                         "only the Codex side's Bot is no longer let in")
        self.assertFalse((self.room / "codex-bot.dpapi").exists())
        sessions = json.loads((self.room / "registry.json").read_text("utf-8"))["sessions"]
        self.assertEqual([s["side"] for s in sessions], ["claude"])
        self.assertTrue((self.room / "ai_room.py").is_file())

        # 「兩邊都刪」 from the Claude side: Codex is no longer here, then Claude, its plugin last.
        rc, out, calls = self.confirmed(claude, "--both", pre=self.REMOVAL)
        spawn, = [x for x in calls if x[0] == "SPAWN"]
        self.assertEqual((rc, out["state"], out["facts"]["plugin_later"]), (0, "done", True), out)
        goes, keeps, hand = self.assert_cards(out)
        self.assertEqual(keeps["Codex"], "這台沒設定過，沒有要清的檔")
        self.assertIn("面板也會跟著不見", out["say"])
        self.assert_discord_kept(calls)
        self.assertIn(["DELETE", f"/channels/{self.ROSTER}/messages/{self.ROSTER_MSG}", "claude"], calls)
        self.assertEqual([x for x in calls if x[0] == "CLI" and x[1] == "codex"], [], "Codex's plugin is out of its app already")
        self.assertFalse(any(x[0] == "CLI" and x[1] == "claude" and x[2][1] == "uninstall" for x in calls))
        rc, out, calls = self.asked(claude, {}, *self.at_once(spawn[1]),
                                    pre=self.REMOVAL + "\npl.PLUGIN_OUT_WAIT = 0")
        self.assertEqual(out["state"], "done", out)
        self.assertIn(["CLI", "claude", ["plugin", "uninstall", "discord-ai-room@ai-room"]], calls)

        # The background step ended the last wait: it took the empty shared locks, the removal notes
        # (how each background step ended too) and the emptied registry, then state/, and says so in
        # trash/. What remains is the owner's: his notes and settings, the trash with the Bot's token.
        # No shortcut, nothing else.
        self.assertFalse(link.exists())
        self.assertEqual(list(self.startup().iterdir()), [])
        self.assertEqual(sorted(p.name for p in self.room.iterdir()), ["config.json", "notes", "trash"])
        self.assertEqual((self.room / "notes" / "my-notes.md").read_bytes(), "我的筆記\n".encode("utf-8"))
        state = self.room / "state"
        self.assertEqual(sorted(out["facts"]["cleared"]), sorted(str(p) for p in (
            state / "removed-claude.json", state / "removed-codex.json", state / "plugin-out-end-claude.json",
            state / "plugin-out-end-codex.json", self.room / "registry.json", state / "registry.lock",
            state / "room-setup.lock", state / "install.lock", state)))
        trash = sorted(p.name for p in (self.room / "trash").rglob("*") if p.is_file())
        self.assertEqual(len(trash), 4, trash)  # the Bots' tokens, and what each background step took
        self.assertTrue(list((self.room / "trash").rglob("finish-codex-*.json")))
        said, = [p for p in (self.room / "trash").rglob("finish-claude-*.json")]
        self.assertEqual(sorted(json.loads(said.read_text("utf-8"))["cleared"]), sorted(out["facts"]["cleared"]))
        # The removal screen still open asks how its background step went: its end note went with the
        # rest, and the App's list says the plugin is out.
        argv = spawn[1]
        rc, out, _ = self.asked(claude, {}, "plugin-out-result", "--side", "claude", "--run", argv[argv.index("--run") + 1],
                                "--home", argv[argv.index("--home") + 1], "--pid", "0", pre=self.REMOVAL)
        self.assertEqual((rc, out["state"]), (0, "done"), out)
        self.assert_no_leak(*(p.read_bytes().decode("utf-8", "replace") for p in self.room.rglob("*")
                              if p.is_file() and "trash" not in p.parts))

    def test_both_at_once_the_other_sides_own_step_first_then_this_side_its_plugin_last(self):
        self.owners_files()
        root, codex = self.plugin("claude"), self.plugin("codex", "b")
        self.fake_setup(root)
        self.fake_setup(codex, "codex")
        self.apps_list_the_plugin()
        rc, out, calls = self.confirmed(root, "--both", pre=self.REMOVAL)
        self.assertEqual((rc, out["state"], out["facts"]["plugin_later"]), (0, "done", True), out)
        goes, keeps, hand = self.assert_cards(out)
        self.assertIn("Codex 共用資料夾裡的程式和紀錄", goes)
        self.assertIn("拿掉了 discord-ai-room@ai-room", goes["Codex 外掛"])
        self.assertIn(str(self.room / "notes"), [v for k, v in out["facts"]["keep"]])
        cli = [x for x in calls if x[0] in ("CLI", "SPAWN")]
        self.assertEqual([x[:2] for x in cli], [["CLI", "codex"], ["CLI", "codex"], ["CLI", "claude"], ["SPAWN", cli[-1][1]]],
                         "Codex's plugin out first; Claude's only looked at, then started on its own last")
        self.assertEqual(self.rec_or_none(), None)
        self.assertEqual(sorted(p.name for p in self.room.iterdir()), ["notes", "state", "trash"])

    def rec_or_none(self):
        return self.rec() if (self.room / "plugins.json").exists() else None

    def test_removal_stops_when_the_other_sides_own_step_fails_and_starts_nothing(self):
        root = self.plugin("claude")
        self.fake_setup(root)
        self.fake_setup(self.plugin("codex", "b"), "codex")
        self.apps_list_the_plugin()  # so a plugin taken out after all would show
        before = self.room_files_but_state()
        pre = self.REMOVAL + ("\npl.other_side_removal = lambda side, theirs, dry_run, timeout=600, expect=None: "
                              "calls.append(['WAIT', timeout]) or ((pl.uninstall(side, dry_run=True), 'x', None) "
                              "if dry_run else (None, 'x', '結束碼 3'))")  # the look went well, the removal not
        rc, out, calls = self.confirmed(root, "--both", pre=pre)
        self.assertEqual((rc, out["state"]), (1, "stuck"), out)
        self.assertIn(["WAIT", 240], calls, "the other side's step fits in the panel's 10 minutes")
        self.assertIn("後面都沒動", out["say"])
        self.assertIn(["Codex 自己的移除沒做完", "結束碼 3"], out["facts"]["by_hand"])
        self.assertEqual([x for x in calls if x[0] in ("SPAWN", "DELETE")], [])
        self.assertEqual(self.room_files_but_state(), before)

    def test_a_plugin_left_in_its_app_is_named_for_the_owner(self):
        root = self.plugin("claude")
        self.fake_setup(root)
        self.apps_list_the_plugin()
        home = str(self.tmp / "claude-home")
        fail = self.REMOVAL + "\npl.PLUGIN_OUT_WAIT = 0\npl._app_cli = lambda exe, side, home, args, timeout: (args[1] == '--help', '結束碼 1')"
        fail += "\n_record = pl.record\npl.record = lambda strict=False: _record(strict=True) if strict else {'sides': {}}"
        # as after the removal that started it (the strict reads, of the last tidy, see the side set up)
        mark =self.code(root, f"print(pl.app_mark('claude', {home!r}))").strip()
        rc, out, _ = self.asked(root, {}, "plugin-out", "--side", "claude", "--home", home, "--app-mark", mark,
                                "--run", "1" * 16, pre=fail)
        self.assertEqual((rc, out["state"]), (1, "stuck"), out)
        note = self.room / "state" / "plugin-out-claude.json"
        self.assertNotIn(b"\r\n", note.read_bytes())
        rc, out, _ = self.asked(root, {}, "removal", pre=self.REMOVAL)
        self.assertTrue(any(label == "Claude 外掛" and "上次在背景沒拿掉" in value for label, value in out["facts"]["by_hand"]), out)
        # Without a command line (none on PATH, no desktop app's own): the owner's exact step, and
        # THE FINISH is started to confirm it, without taking anything out itself.
        rc, out, calls = self.confirmed(root, pre=self.REMOVAL + "\npl.shutil.which = lambda name: None")
        self.assertEqual((out["state"], out["facts"]["plugin_later"], out["facts"]["plugin_watch"]), ("done", False, True), out)
        step = "在 Claude App 的 Code 分頁送出 /plugin uninstall discord-ai-room@ai-room"
        self.assertTrue(any(label == "Claude 外掛" and value.startswith(step) for label, value in out["facts"]["by_hand"]), out)
        self.assertIn(["Claude App 裡的外掛", f"要你動手：{step}；拿掉後會自動確認"], out["facts"]["parts"])
        self.assertIn(f"Claude App 裡的外掛：要你動手：{step}", out["say"])
        spawn, = [x for x in calls if x[0] == "SPAWN"]
        self.assertNotIn("--take", spawn[1], "it only confirms")
        end = json.loads((self.room / "state" / "plugin-out-end-claude.json").read_text("utf-8"))
        self.assertEqual(end["state"], "manual")
        self.assertFalse(note.exists(), "the next removal took the note away")

    # Files held by a real exclusive Win32 handle in the panel's own Python while it runs (let go when
    # it ends); the later tries it would start, and the other side's own step, run nowhere else.
    LATER = "\n".join([
        "pl.start_later = lambda s: calls.append(['LATER', s]) or True",
        "pl.other_side_removal = lambda side, theirs, dry_run, timeout=600, expect=None: "
        "(pl.uninstall(side, dry_run=dry_run, expect=expect, later_tries=False), 'x', None)"])

    @staticmethod
    def hold(paths):
        return "\n".join([
            "import ctypes; from ctypes import wintypes",
            "k = ctypes.WinDLL('kernel32', use_last_error=True)",
            "k.CreateFileW.restype = wintypes.HANDLE",
            "k.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,",
            "                          wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]",
            f"held = [k.CreateFileW(t, 0x80000000, 0, None, 3, 0x02000000, None) for t in {list(map(str, paths))!r}]",
            "assert all(h not in (None, wintypes.HANDLE(-1).value) for h in held), 'cannot hold'"])

    def removal_held(self, root, held, *args, pre=""):
        """The panel's real preview, then its confirm with `held` held: (exit code, answer, calls)."""
        pre = self.REMOVAL + "\n" + self.LATER + "\n" + pre
        rc, out, _ = self.asked(root, {}, "removal", *args, pre=pre)
        self.assertEqual(out["action"]["id"], "remove-confirm", out)
        return self.asked(root, {}, *out["action"]["args"], pre=pre + "\n" + self.hold(held))

    def manager_held_at_removal(self):
        root = self.plugin("claude")
        self.fake_setup(root)
        self.code(root, "pl.ensure('claude', with_manager=True)")
        manager = self.room / "ai_room_manager.py"
        self.assertTrue(manager.is_file())
        self.apps_list_the_plugin()
        rc, out, calls = self.removal_held(root, [manager])
        self.assertEqual((rc, out["state"]), (0, "done"), out)
        self.assertIn("使用中，之後再清", out["say"])
        self.assertIn(["使用中，之後再清（程式放開後照原樣才刪）", str(manager)], out["facts"]["keep"])
        self.assertEqual(out["facts"]["by_hand"], [], "it cleans itself: nothing left for the owner")
        self.assertIn(["LATER", "claude"], calls)
        self.assertNotIn("claude", self.rec()["sides"] if (self.room / "plugins.json").exists() else {})
        return root, manager

    def test_a_file_held_at_the_confirm_is_in_use_not_left_for_the_owner(self):
        self.manager_held_at_removal()

    def test_a_second_removal_in_the_panel_keeps_a_file_edited_after_its_release(self):
        root, manager = self.manager_held_at_removal()
        manager.write_bytes(manager.read_bytes() + b"\n# the owner added this line\n")
        pre = self.REMOVAL + "\n" + self.LATER
        rc, out, _ = self.asked(root, {}, "removal", pre=pre)
        self.assertIn(["改過的檔（改過，留著）", str(manager)], out["facts"]["keep"], out)
        self.assertIn(["之前移除過", "照當時記下的樣子再清一次；之後改過的留著"], out["facts"]["keep"])
        rc, out, _ = self.asked(root, {}, *out["action"]["args"], pre=pre)
        self.assertEqual(out["state"], "done", out)
        self.assertIn(["改過的檔（改過，留著）", str(manager)], out["facts"]["keep"])
        self.assertIn(b"# the owner added this line", manager.read_bytes())
        note = json.loads((self.room / "state" / "plugin-pending-claude.json").read_text("utf-8"))
        self.assertEqual(note["kept"], {str(manager): "changed"})

    def test_a_second_removal_in_the_panel_removes_an_unchanged_file(self):
        root, manager = self.manager_held_at_removal()
        rc, out, _ = self.removal_held(root, [])
        self.assertEqual(out["state"], "done", out)
        self.assertFalse(manager.exists(), out)
        note = json.loads((self.room / "state" / "plugin-pending-claude.json").read_text("utf-8"))
        self.assertEqual((note["in_use"], note["kept"]), ([], {}), "its file entries are closed")
        # B1F13: only the App part waits, until the background step (a stand-in here) confirms it out
        self.assertEqual((note["app_wait"], note["app_home"]),
                         (["discord-ai-room@ai-room"], str(self.tmp / "claude-home")), note)

    def test_a_panel_removal_again_goes_by_the_records_app_folder(self):
        root, manager = self.manager_held_at_removal()  # its record: the App part waits, in claude-home
        other = self.tmp / "claude-other"  # this process's default now: a blank folder
        (other / "plugins").mkdir(parents=True)
        (other / "plugins" / "installed_plugins.json").write_text(json.dumps({"version": 2, "plugins": {}}), "utf-8")
        self.env.update(CLAUDE_CONFIG_DIR=str(other), CLAUDE_HOME=str(other))
        rc, out, calls = self.removal_held(root, [])
        self.assertEqual(out["state"], "done", out)
        spawn, = [x for x in calls if x[0] == "SPAWN"]
        argv = spawn[1]
        self.assertEqual(argv[argv.index("--home") + 1], str(self.tmp / "claude-home"),
                         "the removal record's App folder, never this process's default")

    def test_in_use_and_the_other_plugin_still_in_its_app_are_shown_apart(self):
        root = self.plugin("claude")
        self.fake_setup(root)
        self.fake_setup(self.plugin("codex", "b"), "codex")
        self.apps_list_the_plugin()
        codex = self.room / "ai_room_codex.py"
        self.assertTrue(codex.is_file())
        refuse = "\n".join([
            "def refuse(exe, side, home, args, timeout):",
            "    calls.append(['CLI', side, args])",
            "    return args[1] == '--help' or side != 'codex', '結束碼 1'",
            "pl._app_cli = refuse"])
        rc, out, _ = self.removal_held(root, [codex], "--both", pre=refuse)
        self.assertEqual(out["state"], "stuck", out)
        self.assertIn(["Codex 使用中，之後再清（程式放開後照原樣才刪）", str(codex)], out["facts"]["keep"])
        mine = [v for label, v in out["facts"]["by_hand"] if label == "Claude（這一邊）"]
        self.assertTrue(mine and mine[0].startswith("還沒動"), out["facts"]["by_hand"])
        self.assertFalse(any("使用中" in label for label, _ in out["facts"]["by_hand"]))
        self.assertIn("claude", self.rec()["sides"], "this side not touched")

    def confirmed(self, root, *args, pre=""):
        """A look at a removal, then its confirm button pressed: (exit code, answer, calls)."""
        rc, out, _ = self.asked(root, {}, "removal", *args, pre=pre)
        self.assertEqual(out["action"]["id"], "remove-confirm", out)
        return self.asked(root, {}, *out["action"]["args"], pre=pre)

    def test_a_confirm_after_setup_changed_is_refused(self):
        root = self.plugin("claude")
        self.fake_setup(root)
        self.apps_list_the_plugin()
        rc, out, _ = self.asked(root, {}, "removal", pre=self.REMOVAL)
        stale = out["action"]["args"]
        self.assertIn("--mark", stale, "the button carries what the look showed")
        self.assertEqual(self.setup(root, "removal", "--confirm")[0], 2, "no removal without a look")
        # Installed again with another settings folder after the look: the old button does nothing.
        self.code(root, "pl.uninstall('claude')")
        self.env["CLAUDE_CONFIG_DIR"] = str(self.tmp / "claude-home-2")
        self.assertEqual(self.setup(root, "do", "begin")[1]["state"], "done")
        before = self.room_files_but_state()
        rc, out, calls = self.asked(root, {}, *stale, pre=self.REMOVAL)
        self.assertEqual((rc, out["state"]), (1, "stuck"), out)
        self.assertIn("設定在預覽之後變了，請重新看一次", out["say"])
        self.assertEqual([x for x in calls if x[0] != "CLI"], [], "nothing removed, nothing started")
        self.assertEqual(self.room_files_but_state(), before)
        self.assertEqual(self.rec()["sides"]["claude"]["app_home"], str(self.tmp / "claude-home-2"))
        # Installed again in the same folder: another install all the same.
        rc, out, _ = self.asked(root, {}, "removal", pre=self.REMOVAL)
        stale = out["action"]["args"]
        self.code(root, "pl.uninstall('claude')")
        self.setup(root, "do", "begin")
        rc, out, calls = self.asked(root, {}, *stale, pre=self.REMOVAL)
        self.assertEqual((rc, out["state"]), (1, "stuck"), out)
        self.assertIn("claude", self.rec()["sides"])
        # Something it lists came meanwhile (same install): looked at again, refused.
        rc, out, _ = self.asked(root, {}, "removal", pre=self.REMOVAL)
        stale = out["action"]["args"]
        (self.room / "state" / "poll-cursor-claude.json").write_text("{}", "utf-8")
        rc, out, calls = self.asked(root, {}, *stale, pre=self.REMOVAL)
        self.assertEqual((rc, out["state"]), (1, "stuck"), out)
        self.assertIn("claude", self.rec()["sides"])
        # Installed again between that look and the removal itself: the removal checks again.
        rep = json.loads(self.code(root, "\n".join([
            "_u = pl.uninstall",
            "def again(side, dry_run=False, **kw):",  # set up again just before this side goes
            "    if not dry_run:",
            "        rec = pl.record(); rec['sides'][side]['install_id'] = 'new'; pl.write_json(pl.RECORD, rec)",
            "    return _u(side, dry_run=dry_run, **kw)",
            "pl.uninstall = again",
            "expect = pl.look_marks('claude', pl.remove('claude', dry_run=True), pl.record())",
            "print(json.dumps(pl.remove('claude', expect=expect)))"])))
        self.assertEqual((rep["stopped"], rep.get("changed")), ("設定在預覽之後變了，請重新看一次。", True))
        self.assertIn("claude", self.rec()["sides"])
        rep = json.loads(self.code(root, "expect = pl.look_marks('claude', pl.remove('claude', dry_run=True), pl.record())\n"
                                         "expect['codex'] = {'mark': None, 'plugin': 'old'}\n"
                                         "print(json.dumps(pl.remove('claude', expect=expect)))"))
        self.assertEqual(rep.get("changed"), True, "any side shown that changed stops it before anything")
        self.assertIn("claude", self.rec()["sides"])
        # A fresh look's button does it.
        rc, out, calls = self.confirmed(root, pre=self.REMOVAL)
        self.assertEqual(out["state"], "done", out)
        self.assertNotIn("claude", (self.rec_or_none() or {"sides": {}})["sides"])

    def test_the_background_plugin_out_does_nothing_after_a_reinstall(self):
        root = self.plugin("claude")
        self.fake_setup(root)
        self.apps_list_the_plugin()
        rc, out, calls = self.confirmed(root, pre=self.REMOVAL)
        self.assertEqual(out["facts"]["plugin_later"], True, out)
        spawn, = [x for x in calls if x[0] == "SPAWN"]
        later = self.at_once(spawn[1])
        self.assertEqual(later[:3], ["finish", "--side", "claude"])
        quick = self.REMOVAL + "\npl.PLUGIN_OUT_WAIT = 0"
        note = self.room / "state" / "plugin-out-claude.json"
        # Set up again before it ran: it does nothing and writes nothing.
        self.assertEqual(self.setup(root, "do", "begin")[1]["state"], "done")
        failing = quick + "\npl._app_cli = lambda exe, side, home, args, timeout: calls.append(['CLI', side, args]) or (args[1] == '--help', 'x')"
        rc, out, calls = self.asked(root, {}, *later, pre=failing)
        self.assertEqual([x for x in calls if x[0] == "CLI" and x[2][1] == "uninstall"], [], out)
        self.assertFalse(note.exists())
        self.assertIn("claude", self.rec()["sides"])
        # Taken away again, but the plugin was installed again in the app meanwhile: nothing either.
        self.code(root, "pl.uninstall('claude')")
        installed = self.tmp / "claude-home" / "plugins" / "installed_plugins.json"
        installed.write_text(json.dumps({"version": 2, "plugins": {"discord-ai-room@ai-room": [
            {"version": "2.0.0", "installedAt": "2026-12-07T10:00:00Z"}]}}), "utf-8")
        rc, out, calls = self.asked(root, {}, *later, pre=failing)
        self.assertEqual([x for x in calls if x[0] == "CLI" and x[2][1] == "uninstall"], [], out)
        self.assertFalse(note.exists())
        # Installed again in the app while it asked the app's command line: looked at right before.
        rc, out, calls = self.confirmed(root, pre=self.REMOVAL)
        spawn, = [x for x in calls if x[0] == "SPAWN"]
        during = failing + "\n".join([
            "", "def cli(exe, side, home, args, timeout):",
            "    calls.append(['CLI', side, args])",
            "    if args[1] == '--help':",
            "        import pathlib; f = pathlib.Path(home) / 'plugins' / 'installed_plugins.json'",
            "        f.write_text(f.read_text('utf-8').replace('10:00', '11:00'), 'utf-8')",
            "    return args[1] == '--help', 'x'",
            "pl._app_cli = cli"])
        rc, out, calls = self.asked(root, {}, *self.at_once(spawn[1]), pre=during)
        self.assertIn(["CLI", "claude", ["plugin", "--help"]], calls)
        self.assertEqual([x for x in calls if x[0] == "CLI" and x[2][1] == "uninstall"], [], out)
        self.assertFalse(note.exists())

    def test_both_stop_before_this_side_when_the_other_apps_plugin_stays(self):
        root = self.plugin("claude")
        self.fake_setup(root)
        self.fake_setup(self.plugin("codex", "b"), "codex")
        self.apps_list_the_plugin()
        pre = self.REMOVAL + "\n".join([
            "", "_cli = pl._app_cli",
            "def fail(exe, side, home, args, timeout):",
            "    if side == 'codex' and args[1] == 'remove': calls.append(['CLI', side, args]); return False, '結束碼 1'",
            "    return _cli(exe, side, home, args, timeout)",
            "pl._app_cli = fail"])
        rc, out, calls = self.confirmed(root, "--both", pre=pre)
        self.assertEqual((rc, out["state"]), (1, "stuck"), out)
        self.assertIn("Codex 共用資料夾裡的程式和紀錄", dict(out["facts"]["remove"]), "what was done is shown")
        hand = dict(out["facts"]["by_hand"])
        self.assertIn("結束碼 1", hand["Codex 外掛"])
        self.assertIn("Claude（這一邊）", hand, "what is pending is shown")
        self.assertEqual([x for x in calls if x[0] == "SPAWN"], [])
        self.assertEqual(self.rec()["sides"].keys(), {"claude"}, "this side's shared data stays")
        self.assertTrue((self.room / "claude-bot.dpapi").exists())
        self.assertTrue((self.room / "ai_room.py").exists())

    def test_the_open_removal_screen_learns_the_background_step_failed(self):
        root = self.plugin("claude")
        self.fake_setup(root)
        self.apps_list_the_plugin()
        rc, out, calls = self.confirmed(root, pre=self.REMOVAL)
        check = out["facts"]["plugin_out_check"]
        self.assertEqual(check[:3], ["plugin-out-result", "--side", "claude"])
        rc, res, _ = self.asked(root, {}, *check, pre="pl._pid_alive = lambda pid: True")
        self.assertEqual(res["state"], "waiting", res)
        rc, res, _ = self.asked(root, {}, *check, pre="pl._pid_alive = lambda pid: False")
        self.assertEqual(res["state"], "stuck", "ended without a final state, the app still lists it")
        old = self.room / "state" / "plugin-out-claude.json"  # an earlier removal's: not this one
        old.write_text(json.dumps({"failed": ["x"], "time": 1.0}), "utf-8")
        rc, res, _ = self.asked(root, {}, *check, pre="pl._pid_alive = lambda pid: False")
        self.assertEqual(res["state"], "stuck", res)
        self.assertIn("待確認", res["say"])
        spawn, = [x for x in calls if x[0] == "SPAWN"]
        fail = self.REMOVAL + "\npl.PLUGIN_OUT_WAIT = 0\npl._app_cli = lambda exe, side, home, args, timeout: (args[1] == '--help', '結束碼 1')"
        self.asked(root, {}, *self.at_once(spawn[1]), pre=fail)
        rc, res, _ = self.asked(root, {}, *check, pre="pl._pid_alive = lambda pid: False")
        self.assertEqual((rc, res["state"]), (1, "stuck"), res)
        self.assertIn("沒拿掉，要你手動移除", res["say"])
        self.assertTrue(any(label == "Claude 外掛" for label, _ in res["facts"]["by_hand"]), res)

    def test_a_codex_removal_cut_short_by_a_restart_is_said_before_and_seen_after(self):
        """The background step that takes the plugin out of Codex was started under the Codex App and
        ends with it (measured on the isolated app-server: restarted right after the confirm, 2 of 2
        left the plugin in, with no receipt). So the removal's own row says to wait before restarting;
        and when it was cut short all the same, the next look at setup says the last removal is not
        finished (this computer's files are gone, the plugin is still in Codex) instead of looking
        like a computer never set up. It stops saying so once the plugin is out of the App's list."""
        root = self.plugin("codex")
        self.fake_setup(root, "codex")
        self.apps_list_the_plugin()
        rc, out, calls = self.confirmed(root, pre=self.REMOVAL)
        self.assertEqual((out["state"], out["facts"]["plugin_later"]), ("done", True), out)
        row = dict(out["facts"]["parts"])["Codex App 裡的外掛"]
        self.assertIn("先別關閉或重開 Codex", row, "said in the row that speaks of the background step")
        self.assertNotIn("；重開 Codex 後生效", row, "not told to restart while it is still being taken out")
        self.assertIn("先別關閉或重開 Codex", out["say"], "the Codex conversation says the rows: it says this too")
        self.assertEqual([x for x in calls if x[0] == "CLI" and x[2][1] != "--help"], [],
                         "the background step never ran here (the App ended first): only asked whether the command line can")
        # The App is opened again: the plugin is still in its list, setup stands at step 1.
        rc, st = self.setup(root, "status")
        left = st["facts"].get("removal_left")
        self.assertEqual((st["facts"]["step"], (left or {}).get("listed")), (1, True), st)
        self.assertIn("上次的移除沒做完", left["say"])
        self.assertIn("discord-ai-room@ai-room", left["step"], "what he does by hand names the plugin as the App lists it")
        self.assertIn(left["step"], left["say"])
        self.assertEqual(self.setup(root, "status")[1]["facts"].get("removal_left"), left, "said every time, as long as it waits")
        # He took it out by hand: confirmed by whatever of ours runs next, and no longer said.
        shutil.rmtree(self.tmp / "codex-home" / "plugins" / "cache")
        rc, st = self.setup(root, "status")
        self.assertNotIn("removal_left", st["facts"], st)

    def test_a_claude_removal_row_is_worded_as_before(self):
        root = self.plugin("claude")
        self.fake_setup(root)
        self.apps_list_the_plugin()
        rc, out, _ = self.confirmed(root, pre=self.REMOVAL)
        self.assertEqual(dict(out["facts"]["parts"])["Claude App 裡的外掛"],
                         "幾秒後在背景用 claude plugin uninstall 拿掉，這個面板也會跟著不見，拿掉後讀回 App 的清單確認；重開 Claude 後生效")

    STARTUP_PARTS = ("appdata", "Microsoft", "Windows", "Start Menu", "Programs", "Startup")

    def our_link(self, side, name):
        """A startup shortcut as setup makes it and writes down (state/startup-<side>.json), in the
        MS-SHLLINK layout plugin_life.shell_link reads (a relative target and arguments, UTF-16)."""
        import struct
        startup = self.tmp.joinpath(*self.STARTUP_PARTS)
        target, args = "pythonw.exe", f'-B "{self.room}/ai_room.py" serve --side {side}'

        def text(t):
            return struct.pack("<H", len(t)) + t.encode("utf-16-le")
        head = struct.pack("<I", 0x4C) + bytes(16) + struct.pack("<I", 0x8 | 0x20 | 0x80) + bytes(52)
        startup.mkdir(parents=True, exist_ok=True)
        data = head + text(target) + text(args) + bytes(4)
        (startup / name).write_bytes(data)
        (self.room / "state" / f"startup-{side}.json").write_bytes(json.dumps(  # with the whole file's fingerprint
            {"path": str(startup / name), "target": str(startup / target), "args": args,
             "lnk": hashlib.sha256(data).hexdigest()}).encode("utf-8"))
        return startup / name

    def test_both_confirm_is_bound_to_what_the_look_showed_of_the_other_side(self):
        root = self.plugin("claude")
        self.fake_setup(root)
        self.fake_setup(self.plugin("codex", "b"), "codex")
        self.apps_list_the_plugin()

        def taken(calls):
            return [x for x in calls if x[0] == "SPAWN" or (x[0] == "CLI" and x[2][1] in ("uninstall", "remove"))]
        # Setup made Codex's startup shortcut after the look: the old button leaves it, and all the rest.
        rc, out, _ = self.asked(root, {}, "removal", "--both", pre=self.REMOVAL)
        stale = out["action"]["args"]
        link = self.our_link("codex", "AI Room Codex (plugin).lnk")
        before = self.room_files_but_state()
        rc, res, calls = self.asked(root, {}, *stale, pre=self.REMOVAL)
        self.assertEqual((rc, res["state"]), (1, "stuck"), res)
        self.assertIn("設定在預覽之後變了，請重新看一次", res["say"])
        self.assertTrue(link.exists(), "the shortcut made after the look stays")
        self.assertEqual(self.room_files_but_state(), before)
        self.assertEqual(taken(calls), [])
        # Codex's app got the plugin again after the look: the same.
        rc, out, _ = self.asked(root, {}, "removal", "--both", pre=self.REMOVAL)
        stale = out["action"]["args"]
        again = self.tmp / "codex-home" / "plugins" / "cache" / "ai-room" / "discord-ai-room" / "2.0.1" / ".codex-plugin"
        again.mkdir(parents=True)
        (again / "plugin.json").write_bytes(b"{}")
        rc, res, calls = self.asked(root, {}, *stale, pre=self.REMOVAL)
        self.assertEqual((rc, res["state"]), (1, "stuck"), res)
        self.assertEqual(self.room_files_but_state(), before)
        self.assertEqual(taken(calls), [])
        # So did Claude's (this side's) app: the same.
        rc, out, _ = self.asked(root, {}, "removal", "--both", pre=self.REMOVAL)
        stale = out["action"]["args"]
        installed = self.tmp / "claude-home" / "plugins" / "installed_plugins.json"
        installed.write_bytes(installed.read_bytes().replace(b'"2.0.0"', b'"2.0.1"'))
        rc, res, calls = self.asked(root, {}, *stale, pre=self.REMOVAL)
        self.assertEqual((rc, res["state"]), (1, "stuck"), res)
        self.assertEqual(self.room_files_but_state(), before)
        self.assertEqual(taken(calls), [])
        # A fresh look's button takes both, the shortcut setup made with them.
        rc, res, calls = self.confirmed(root, "--both", pre=self.REMOVAL)
        self.assertEqual(res["state"], "done", res)
        self.assertFalse(link.exists())
        self.assertEqual((self.rec_or_none() or {"sides": {}})["sides"], {})

    def test_the_other_sides_step_checks_the_look_inside_the_install_lock(self):
        root = self.plugin("claude")
        self.fake_setup(root)
        self.fake_setup(self.plugin("codex", "b"), "codex")
        self.apps_list_the_plugin()
        moved = str(self.tmp / "codex-home-2")
        prog = "\n".join([
            "import ai_room as core; calls = []", self.REMOVAL,
            "look = ps.do_removal('claude', both=True)",
            "_o = pl.other_side_removal",
            "def step(side, theirs, dry_run, *a, **kw):",
            "    if not dry_run:  # Codex set up again in another app folder right before its own step",
            f"        rec = pl.record(); rec['sides'][side]['app_home'] = {moved!r}; pl.write_json(pl.RECORD, rec)",
            "    return _o(side, theirs, dry_run, *a, **kw)",
            "pl.other_side_removal = step",
            "res = ps.do_removal('claude', both=True, confirm=True, mark=look['action']['args'][-1])",
            "print(json.dumps([res, calls], ensure_ascii=False))"])
        res, calls = json.loads(self.code(root, prog).splitlines()[-1])
        self.assertEqual([x for x in calls if x[0] == "SPAWN" or (x[0] == "CLI" and x[2][1] in ("uninstall", "remove"))], [])
        self.assertEqual(res["state"], "stuck", res)
        self.assertIn("設定在預覽之後變了，請重新看一次", res["say"])
        self.assertEqual(self.rec()["sides"]["codex"]["app_home"], moved, "the new record stays")
        self.assertTrue((self.room / "codex-bot.dpapi").exists())
        self.assertIn("claude", self.rec()["sides"])
        # Its own step refuses a look that is not what it sees, before writing anything.
        before = self.room_files_but_state()
        r = subprocess.run([PY, "-I", "-B", str(self.tmp / "b" / "codex" / "lib" / "plugin_life.py"), "uninstall",
                            "--side", "codex", "--json", "--expect", "0" * 16], capture_output=True, text=True,
                           encoding="utf-8", env=self.env, timeout=120)
        self.assertEqual(json.loads(r.stdout or "{}").get("look_changed"), True, r.stdout + r.stderr)
        self.assertEqual(self.room_files_but_state(), before)

    def test_the_background_steps_end_is_known_even_without_its_note(self):
        root = self.plugin("claude")
        self.fake_setup(root)
        self.apps_list_the_plugin()
        rc, out, calls = self.confirmed(root, pre=self.REMOVAL)
        check = out["facts"]["plugin_out_check"]
        ended = "pl._pid_alive = lambda pid: False"
        # It ended and wrote nothing (stopped from outside, say), and the app still lists the plugin.
        rc, res, _ = self.asked(root, {}, *check, pre=ended)
        self.assertEqual((rc, res["state"]), (1, "stuck"), res)
        self.assertIn("待確認", res["say"])
        self.assertTrue(any(label == "Claude 外掛" for label, _ in res["facts"]["by_hand"]), res)
        # It ran to its end: its own final state answers. (A collector still holds its lock, so the
        # last leftovers wait and its end note stays; when nothing waits it goes, see the whole way.)
        spawn, = [x for x in calls if x[0] == "SPAWN"]
        held = hold_lock(self.room / "state" / "receiver-claude.lock")  # till the test ends: no tidy yet
        self.addCleanup(held.close)
        self.asked(root, {}, *self.at_once(spawn[1]), pre=self.REMOVAL + "\npl.PLUGIN_OUT_WAIT = 0")
        end = self.room / "state" / "plugin-out-end-claude.json"
        self.assertNotIn(b"\r\n", end.read_bytes())
        rc, res, _ = self.asked(root, {}, *check, pre=ended)
        self.assertEqual((rc, res["state"]), (0, "done"), res)
        # Another removal's final state is not this one's: the app's record is looked at instead.
        data = json.loads(end.read_bytes())
        data["run"] = "0" * 16
        end.write_bytes(json.dumps(data).encode("utf-8"))
        self.apps_list_the_plugin()
        rc, res, _ = self.asked(root, {}, *check, pre=ended)
        self.assertEqual((rc, res["state"]), (1, "stuck"), res)
        self.assertIn("待確認", res["say"])
        # Without a final state, an app whose record no longer has it says it went.
        (self.tmp / "claude-home" / "plugins" / "installed_plugins.json").write_bytes(b"{}")
        rc, res, _ = self.asked(root, {}, *check, pre=ended)
        self.assertEqual(res["state"], "done", res)
        # It stopped on an error of its own: that is written as its final state too.
        self.apps_list_the_plugin()
        boom = "\n".join(["import ai_room as core; calls = []", self.REMOVAL, "pl.PLUGIN_OUT_WAIT = 0",
                          "def boom(*a, **kw): raise RuntimeError('x')", "pl.take_plugin_out = boom",
                          f"print(json.dumps(ps.run({self.at_once(spawn[1])!r})['state']))"])
        self.assertEqual(self.code(root, boom).strip().splitlines()[-1], '"stuck"', "said, and it went on")
        rc, res, _ = self.asked(root, {}, *check, pre=ended)
        self.assertEqual((rc, res["state"]), (1, "stuck"), res)
        self.assertIn("背景程式出錯（RuntimeError）", res["facts"]["by_hand"][0][1])

    def test_the_other_apps_list_is_looked_at_right_before_its_command_line(self):
        root = self.plugin("claude")
        self.fake_setup(root)
        self.fake_setup(self.plugin("codex", "b"), "codex")
        self.apps_list_the_plugin()
        again = self.tmp / "codex-home" / "plugins" / "cache" / "ai-room" / "discord-ai-room" / "2.0.1" / ".codex-plugin"
        prog = "\n".join([
            "import ai_room as core, pathlib; calls = []", self.REMOVAL,
            "look = ps.do_removal('claude', both=True)",
            "_o = pl.other_side_removal",
            "def step(side, theirs, dry_run, *a, **kw):",
            "    got = _o(side, theirs, dry_run, *a, **kw)",
            "    if not dry_run:  # Codex's app got the plugin again while Codex's own step ran",
            f"        p = pathlib.Path({str(again)!r}); p.mkdir(parents=True); (p / 'plugin.json').write_text('{{}}')",
            "    return got",
            "pl.other_side_removal = step",
            "res = ps.do_removal('claude', both=True, confirm=True, mark=look['action']['args'][-1])",
            "print(json.dumps([res, calls], ensure_ascii=False))"])
        res, calls = json.loads(self.code(root, prog).splitlines()[-1])
        self.assertEqual(res["state"], "stuck", res)
        self.assertIn("設定在預覽之後變了，請重新看一次", res["say"])
        self.assertEqual([x for x in calls if x[0] == "SPAWN" or (x[0] == "CLI" and x[2][1] in ("uninstall", "remove"))], [])
        self.assertIn("claude", self.rec()["sides"], "this side not touched")
        self.assertTrue((self.room / "claude-bot.dpapi").exists())

    def test_remove_stops_before_the_other_side_when_anything_shown_changed(self):
        root = self.plugin("claude")
        self.fake_setup(root)
        self.fake_setup(self.plugin("codex", "b"), "codex")
        self.apps_list_the_plugin()
        again = self.tmp / "codex-home" / "plugins" / "cache" / "ai-room" / "discord-ai-room" / "2.0.1" / ".codex-plugin"
        prog = "\n".join([
            "import ai_room as core, pathlib; calls = []", self.REMOVAL,
            "def changed_then_removed(change):",
            "    rec = pl.record(); expect = pl.look_marks('claude', pl.remove('claude', both=True, dry_run=True), rec)",
            "    undo = change()",
            "    rep = pl.remove('claude', both=True, expect=expect)",
            "    left = sorted(pl.record()['sides'])",
            "    undo()",
            "    return [rep.get('stopped'), left]",
            "def this_side_again():",  # Claude set up again after the look
            "    rec = pl.record(); old = rec['sides']['claude']['install_id']",
            "    rec['sides']['claude']['install_id'] = 'new'; pl.write_json(pl.RECORD, rec)",
            "    def undo():",
            "        rec = pl.record(); rec['sides']['claude']['install_id'] = old; pl.write_json(pl.RECORD, rec)",
            "    return undo",
            "def codex_app_again():",  # Codex's app got the plugin again after the look
            f"    p = pathlib.Path({str(again)!r}); p.mkdir(parents=True); (p / 'plugin.json').write_text('{{}}')",
            "    return lambda: pl.shutil.rmtree(p.parent)",
            "print(json.dumps([changed_then_removed(this_side_again), changed_then_removed(codex_app_again), calls],",
            "                 ensure_ascii=False))"])
        mine, app, calls = json.loads(self.code(root, prog).splitlines()[-1])
        for got in (mine, app):
            self.assertEqual(got, ["設定在預覽之後變了，請重新看一次。", ["claude", "codex"]], "nothing removed on either side")
        self.assertEqual([x for x in calls if x[0] == "CLI" and x[2][1] in ("uninstall", "remove")], [])
        self.assertTrue((self.room / "codex-bot.dpapi").exists())

    def test_removal_is_not_done_from_a_hook(self):
        root = self.plugin("claude")
        self.fake_setup(root)
        self.env["AI_ROOM_HOOK"] = "1"
        before = self.room_files_but_state()
        rc, out, calls = self.asked(root, {}, "removal", "--confirm", "--mark", "0" * 16, pre=self.REMOVAL)
        self.assertEqual((rc, out["state"]), (1, "stuck"), out)
        self.assertEqual(self.room_files_but_state(), before)
        self.assertEqual(self.setup(root, "removal", "--side", "codex")[0], 2, "this plugin removes its own side")

    # -------------------------------------------------------------- the real thing decides; its record follows

    ME2 = {"id": "140000000000000002", "username": "AI Room Two", "bot": True}  # FAKE_TOKEN2's Bot
    ASKED = [["GET", "/users/@me"], ["GET", "/oauth2/applications/@me"]]

    def sealed_now(self):
        token = self.room / "claude-bot.dpapi"
        return hashlib.sha256(token.read_bytes()).hexdigest() if token.exists() else None

    def keep_by_hand(self, root, token):
        """The token file replaced outside the window (as another copy of the window would)."""
        r = subprocess.run([PY, "-I", "-B", "-c", "import sys; sys.path.insert(0, sys.argv[1]); import plugin_setup as ps, "
                            "ai_room as core; core.write_token(ps.token_path('claude'), sys.stdin.read())", str(root / "lib")],
                           input=token, capture_output=True, text=True, env=self.env, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)

    def recheck(self, root, me, pre=""):
        return self.asked(root, {"/users/@me": me, "/oauth2/applications/@me": self.APP}, "check", "--step", "4", pre=pre)

    def token_at_step4(self, root):
        self.setup(root, "do", "begin")
        self.setup(root, "do", "guild", "--link", self.GUILD)

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI")
    def test_a_token_kept_while_its_record_is_held_is_kept_and_its_record_filled_in(self):
        root = self.plugin("claude")
        self.token_at_step4(root)
        record = self.room / "state" / "setup-token-claude.json"
        record.write_text('{"problems": []}', "utf-8")  # as the panel leaves it when it opens the window
        for typed, me, which in (("TOKEN", self.ME, True), ("TOKEN2", self.ME2, "2"), ("TOKEN3", self.ME, "3")):
            old = self.sealed_now()  # first save, then another Bot, then the same Bot's reset token
            held = hold_open(record)  # another program has the panel's record open: it cannot be replaced
            try:
                stdout, stderr, code, runs = self.window(root, {"inputs": [typed], "me": [me, me], "apps": [self.APP] * 2})
            finally:
                held.close()
            (rc, res, calls, kept, check, _), = runs
            self.assertEqual((rc, kept), (2, which), stdout + stderr)  # kept, only its record not written
            self.assertIn("加密存好了", stdout)
            self.assertIn("金鑰是對的，只有設定面板的紀錄寫不進去", stdout)
            self.assertIn("再查一次", stdout)
            self.assertNotIn("讀回不符", stdout)
            self.assertNotEqual(self.sealed_now(), old, typed)
            self.assertEqual((check["state"], check["action"]["id"], check["facts"]["ok"]), ("stuck", "token-recheck", False),
                             check)  # the panel, the record still held: not done
            self.assertEqual(self.setup(root, "status")[1]["step"], 4, typed)
            rc, out, calls = self.recheck(root, me)  # released: 「再查一次」 fills the record in from the file
            self.assertEqual((out["state"], out["facts"]["bot_id"], [c[:2] for c in calls]), ("done", me["id"], self.ASKED), out)
            self.assertEqual(json.loads(record.read_text("utf-8"))["sealed"], self.sealed_now())
            self.assertEqual(self.setup(root, "status")[1]["step"], 5, typed)
        self.assertEqual(list(self.room.rglob("*.tmp")), [])

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI")
    def test_a_token_file_replaced_behind_its_record_is_checked_again(self):
        root = self.plugin("claude")
        self.token_at_step4(root)
        stdout, stderr, code, runs = self.window(root, {"inputs": ["TOKEN"], "me": [self.ME], "apps": [self.APP]})
        self.assertEqual(runs[0][4]["state"], "done", stdout)
        token = self.room / "claude-bot.dpapi"
        record = self.room / "state" / "setup-token-claude.json"
        # The same Bot's reset token, put back with the old file's times: only the SHA-256 tells.
        st = token.stat()
        self.keep_by_hand(root, FAKE_TOKEN3)
        os.utime(token, ns=(st.st_atime_ns, st.st_mtime_ns))
        self.assertEqual(self.setup(root, "status")[1]["step"], 4)
        rc, out, calls = self.recheck(root, self.ME)
        self.assertEqual((out["state"], [c[:2] for c in calls]), ("done", self.ASKED), out)
        self.assertEqual(json.loads(record.read_text("utf-8"))["sealed"], self.sealed_now())
        # A malformed SHA-256 is no record.
        bad = json.loads(record.read_text("utf-8"))
        record.write_text(json.dumps({**bad, "sealed": bad["sealed"].upper()}), "utf-8")
        self.assertEqual(self.setup(root, "status")[1]["step"], 4)
        # Replaced again while step 4 asks Discord: nothing is written for the file it asked about.
        self.keep_by_hand(root, FAKE_TOKEN)
        before = record.read_bytes()
        swap = ("inner = core.api\n"
                "def swap(tok, m, p, b=None, files=None):\n"
                "    if p == '/oauth2/applications/@me': core.write_token(ps.token_path('claude'), sys.stdin_token)\n"
                "    return inner(tok, m, p, b, files)\n"
                "core.api = swap").replace("sys.stdin_token", repr(FAKE_TOKEN2))
        rc, out, calls = self.recheck(root, self.ME, pre=swap)
        self.assertEqual((out["state"], out["action"]["id"]), ("waiting", "token-recheck"), out)
        self.assertEqual(record.read_bytes(), before, "no record for the file asked about")
        rc, out, calls = self.recheck(root, self.ME2)
        self.assertEqual((out["state"], out["facts"]["bot_id"]), ("done", self.ME2["id"]), out)

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI")
    def test_a_token_file_not_replaced_is_not_kept(self):
        root = self.plugin("claude")
        self.token_at_step4(root)
        stdout, stderr, code, runs = self.window(root, {"inputs": ["FAILREPLACE:TOKEN"], "me": [self.ME], "apps": [self.APP]})
        (rc, res, calls, kept, check, _), = runs
        self.assertEqual((rc, kept, check["state"]), (1, False, "stuck"), stdout)
        self.assertFalse((self.room / "claude-bot.dpapi").exists(), "a first save leaves no file")
        self.assertEqual(list(self.room.rglob("*.tmp")), [])
        self.window(root, {"inputs": ["TOKEN"], "me": [self.ME], "apps": [self.APP]})
        old = (self.room / "claude-bot.dpapi").read_bytes()
        stdout, stderr, code, runs = self.window(root, {"inputs": ["FAILREPLACE:TOKEN2"], "me": [self.ME2], "apps": [self.APP]})
        (rc, res, calls, kept, check, _), = runs
        self.assertEqual((rc, kept), (1, True), stdout)
        self.assertEqual((self.room / "claude-bot.dpapi").read_bytes(), old, "a replacement keeps the old file")
        self.assertEqual((check["state"], check["facts"]["bot_id"]), ("done", self.BOT), check)

    # -------------------------------------------------------------- intent first, then the act, then done

    def hold_shared(self, when):
        """pre: room-setup.json cannot be written while `when` (on `data`, and `n`: its writes so far) holds."""
        return ("real_safe = ps.write_safe; n = [0]\n"
                "def held(path, data):\n"
                "    if path == pl.ROOM_SETUP:\n"
                "        n[0] += 1\n"
                f"        if {when}: raise PermissionError(13, 'in use')\n"
                "    return real_safe(path, data)\n"
                "ps.write_safe = held")

    def shared_note(self, guild=None):
        """This server's room in room-setup.json (one room per server)."""
        data = json.loads((self.room / "state" / "room-setup.json").read_text("utf-8"))
        if "form" not in data:  # builds 17 to 20 kept one server at the top (read so a run on them fails on what it does)
            return data if data.get("guild") == (guild or self.GUILD) else {}
        return data["rooms"].get(guild or self.GUILD, {})

    def posts(self, calls):
        return [x for x in calls if x[0] == "POST"]

    def history(self, intent, channel=None):
        """Where an attempt's message is looked for: the channel's messages from 10 minutes before its time."""
        after = ((int(intent["at"]) - 600) * 1000 - 1420070400000) << 22
        return f"/channels/{channel or self.CHANNEL}/messages?after={after}&limit=100"

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI")
    def test_nothing_is_made_on_discord_when_its_intent_cannot_be_written(self):
        root = self.plugin("claude")
        self.step5_done(root)
        g, c = self.GUILD, self.CHANNEL
        replies = {**self.made_replies(), f"/channels/{c}": {"id": c}, self.messages_path(): []}
        made = []
        for task, url in (("channel", f"/guilds/{g}/channels"), ("notice", f"/channels/{c}/messages"),
                          ("roster", f"/channels/{c}/messages/{self.NOTICE}/threads")):
            rc, out, calls = self.asked(root, replies, "do", "channel",
                                        pre=self.hold_shared(f"{task!r} in (data.get('rooms', {{}}).get({g!r}, {{}})"
                                                             ".get('intents') or {})"))
            self.assertEqual((out["state"], out["action"]["id"]), ("stuck", "channel"), out)
            self.assertIn("記下來之前不會", out["say"])
            self.assertEqual([x[1] for x in self.posts(calls)], made[-1:], task)  # nothing of this task on Discord
            self.assertNotIn(task, self.progress())
            made.append(url)
        rc, out, calls = self.asked(root, replies, "do", "channel")
        self.assertEqual((out["state"], [x[1] for x in self.posts(calls)]),
                         ("waiting", [f"/channels/{c}/messages/{self.NOTICE}/threads"]), out)

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI")
    def test_a_channel_attempt_is_found_again_only_by_its_id_through_the_bot_that_made_it(self):
        root, other = self.plugin("claude"), self.plugin("codex", tag="b")
        self.step5_done(root)
        self.other_side_at_step5(other, FAKE_TOKEN2, self.ME2["id"])  # another Bot: calls with its token are "other"
        g, c = self.GUILD, self.CHANNEL
        # Claude makes #ai-room; its intent was written, its "done" cannot be.
        rc, out, calls = self.asked(root, {**self.made_replies(), self.messages_path(): []}, "do", "channel",
                                    pre=self.hold_shared("n[0] > 1"))
        self.assertEqual(out["state"], "stuck", out)
        self.assertEqual([x[1] for x in self.posts(calls)], [f"/guilds/{g}/channels"])
        attempt = self.shared_note()["intents"]["channel"]
        self.assertEqual((attempt["side"], attempt["bot"], attempt["guild"], attempt["task"]), ("claude", self.BOT, g, "channel"))
        self.assertEqual(attempt["gen"], self.rec()["sides"]["claude"]["gen"])
        self.assertNotIn("channel", self.shared_note())
        topic = self.posts(calls)[0][3]["topic"]
        self.assertTrue(topic.endswith(f"（設定編號 {attempt['id']}）"), topic)
        # Discord: an older #ai-room by the same name and words, one carrying another attempt's id, and ours.
        # Codex's own Bot sees none of them (Discord leaves out what a Bot cannot see).
        base = {"type": 0, "guild_id": g, "name": "ai-room", "permission_overwrites": [
            {"id": g, "type": 0, "allow": "0", "deny": "1024"}, {"id": self.BOT, "type": 1, "allow": "309237746752", "deny": "0"}]}
        older = {**base, "id": str(int(c) - 2), "topic": "Discord AI 討論室：Claude 和 Codex 的對話在這裡討論（設定程式建的私人頻道）"}
        twin = {**base, "id": str(int(c) - 1), "topic": topic.replace(attempt["id"], "0123456789abcdef")}
        ours = {**base, "id": c, "topic": topic}
        replies = {**self.made_replies(), self.messages_path(): [], f"other GET /guilds/{g}/channels": []}
        # The Bot that made it cannot be asked from here (Claude set up again since): to confirm, nothing made.
        rec = self.rec()
        rec["sides"]["claude"]["gen"] += 1
        (self.room / "plugins.json").write_text(json.dumps(rec), "utf-8")
        rc, out, calls = self.asked(other, {**replies, f"GET /guilds/{g}/channels": [older, twin, ours]}, "do", "channel",
                                    pre=self.STEP4)
        self.assertEqual((out["state"], out["facts"]["pending"]["why"], calls), ("stuck", "no_maker", []), out)
        self.assertEqual(out["action"]["args"], ["do", "channel", "--side", "codex", "--give-up", attempt["id"]])
        rec["sides"]["claude"]["gen"] -= 1
        (self.room / "plugins.json").write_text(json.dumps(rec), "utf-8")
        # Through that Bot, no channel carries its id (same names and words do not count): to confirm.
        rc, out, calls = self.asked(other, {**replies, f"GET /guilds/{g}/channels": [older, twin]}, "do", "channel",
                                    pre=self.STEP4)
        self.assertEqual((out["state"], out["facts"]["pending"]["why"], self.posts(calls)), ("stuck", "none", []), out)
        self.assertEqual(self.shared_note()["intents"]["channel"], attempt, "the attempt stays under way")
        # Found by its id: that one, and the setup messages go only there.
        rc, out, calls = self.asked(other, {**replies, f"GET /guilds/{g}/channels": [older, twin, ours]}, "do", "channel",
                                    pre=self.STEP4)
        self.assertEqual(out["state"], "waiting", out)
        self.assertEqual([x[:2] for x in calls if x[2]], [["GET", f"/guilds/{g}/channels"]], "only the maker's Bot looks")
        self.assertEqual([x[1] for x in self.posts(calls)], [f"/channels/{c}/messages", f"/channels/{c}/messages/{self.NOTICE}/threads"])
        self.assertEqual((self.shared_note()["channel"], self.progress("codex")["channel"]), (c, c))
        self.assertNotIn("channel", self.shared_note()["intents"])

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI")
    def test_an_older_setup_on_the_other_side_keeps_the_room_from_being_made(self):
        root, other = self.plugin("claude"), self.plugin("codex", tag="b")
        self.step5_done(root)
        self.other_side_at_step5(other)
        rec = self.rec()
        # 4d1bfa5's (2.0.2, build 20): it reads one server at the top, so this build's note as none.
        # Its version too: a build counts only between equal versions, and this one is a later version.
        rec["sides"]["codex"].update(version="2.0.2", build=20)
        (self.room / "plugins.json").write_text(json.dumps(rec), "utf-8")
        rc, out, calls = self.asked(root, {**self.made_replies(), self.messages_path(): []}, "do", "channel")
        self.assertEqual((out["state"], self.posts(calls)), ("stuck", []), out)
        self.assertIn("建置 20", out["say"])
        self.assertIn("更新", out["say"])
        self.assertFalse((self.room / "state" / "room-setup.json").exists(), "no intent an older setup would misread")
        rec["sides"]["codex"]["build"] = 21
        (self.room / "plugins.json").write_text(json.dumps(rec), "utf-8")
        rc, out, calls = self.asked(root, {**self.made_replies(), self.messages_path(): []}, "do", "channel")
        self.assertEqual(out["state"], "waiting", out)

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI")
    def test_the_instruction_is_sent_again_only_with_its_nonce_inside_discords_window(self):
        root = self.plugin("claude")
        self.step5_done(root)
        c = self.CHANNEL
        send = ["POST", f"/channels/{c}/messages"]
        replies = {**self.made_replies(), f"/channels/{c}": {"id": c}, self.messages_path(): [],
                   f"POST /channels/{c}/messages": "offline"}
        quick = "ps.SEND_PAUSE = 0"
        # Discord made the message, but its answer never came back: this process tries once more, with
        # the same nonce, inside the window by its own monotonic clock.
        rc, out, calls = self.asked(root, replies, "do", "channel", pre=quick)
        self.assertEqual(out["state"], "stuck", out)
        intent = self.shared_note()["intents"]["notice"]
        tries = [x[3] for x in calls if x[:2] == send]
        self.assertEqual([(t["nonce"], t["enforce_nonce"]) for t in tries], [(intent["id"], True)] * 2)
        self.assertEqual((intent["channel"], intent["bot"]), (c, self.BOT))
        # A new process, only 10 seconds later by the wall clock (which may have been set back): it
        # never sends it again by itself; to confirm (rule 3).
        self.code(root, "import time\nrooms = ps.read_rooms()\n"
                        f"rooms[{self.GUILD!r}]['intents']['notice']['at'] = int(time.time()) - 10\nps.write_rooms(rooms)")
        looked = self.history(self.shared_note()["intents"]["notice"])
        replies[looked] = []  # its id is in no message there: not found is no proof; to confirm
        rc, out, calls = self.asked(root, {**replies, f"POST /channels/{c}/messages": {"id": self.NOTICE}}, "do", "channel")
        self.assertEqual((out["state"], out["facts"]["pending"]["why"], self.posts(calls)), ("stuck", "unconfirmed", []), out)
        self.assertEqual(out["action"]["args"][-2:], ["--give-up", intent["id"]])
        # The owner chose to send again from the answer showing that attempt: given up by its id, a new one.
        button = out["action"]["args"]
        rc, out, calls = self.asked(root, {**replies, f"POST /channels/{c}/messages": {"id": self.NOTICE}}, *button)
        (fresh,) = [x[3]["nonce"] for x in calls if x[:2] == send]
        self.assertNotEqual(fresh, intent["id"])
        self.assertEqual((out["state"], self.progress()["notice"]), ("waiting", self.NOTICE), out)
        self.assertIn(intent["id"], self.shared_note()["past"])
        # The same button pressed again: that attempt is no longer under way; nothing sent.
        rc, out, calls = self.asked(root, {**replies, f"/channels/{c}": {"id": c},
                                           f"POST /channels/{c}/messages": {"id": self.NOTICE}}, *button)
        self.assertEqual((out["state"], self.posts(calls)), ("waiting", []), out)

    def test_step8_messages_intent_then_send_then_done(self):
        root = self.plugin("claude")
        self.setup(root, "do", "begin")
        out = json.loads(self.code(root, "\n".join([
            "import time, types; bodies = []; seen = []; fail = [1]",
            "def api(tok, m, p, b=None, files=None):",
            "    bodies.append(b)",
            "    seen.append(ps.load_progress('claude').get('wake_intent'))",
            "    if fail[0]: fail[0] -= 1; raise OSError('no answer')  # Discord took it; its answer was lost",
            "    return {'id': '1000000000000000' + str(76 + len(bodies))}",
            "ps.core().api = api; ps.SEND_PAUSE = 0",
            f"tok, ch = {FAKE_TOKEN!r}, '100000000000000031'",
            "need, done = (lambda p: not p.get('wake_test')), (lambda p, mid, i: p.update(wake_test=mid))",
            "def send(resend=None):",
            "    return ps.step8_send('claude', 'wake', tok, ch, 'x', resend, need, done, session='s1')",
            "mid = send()  # the first try's answer lost: tried again by this process, the same nonce",
            "after = ps.load_progress('claude')",
            "again = send()  # sent: not needed any more",
            # an attempt left under way (its process ended), the wall clock saying only 10 s ago
            "p = ps.load_progress('claude'); p.pop('wake_test'); p['wake_intent'] = {**seen[0], 'at': int(time.time()) - 10}",
            "ps.save_progress('claude', p); n = len(bodies)",
            "try:",
            "    send(); why = None",
            "except ps.Unsure as exc: why = exc.why",
            "fresh = send(resend=seen[0]['id'])  # the owner's 「再送一次」 for that very attempt: a new one",
            "past = ps.load_progress('claude')['wake_past']",
            "stale = send(resend=seen[0]['id'])  # that button again: not the last one any more",
            # inside one process, past the window by its monotonic clock: not tried again
            "p = ps.load_progress('claude'); p.pop('wake_test'); ps.save_progress('claude', p)",
            "clock = iter([0.0, 500.0, 500.0]); real = ps.time",
            "ps.time = types.SimpleNamespace(time=real.time, sleep=lambda s: None, monotonic=lambda: next(clock))",
            "fail[0] = 1; k = len(bodies)",
            "try:",
            "    send(); late = False",
            "except OSError: late = True",
            "ps.time = real; late_tries = len(bodies) - k",
            # while it is sent, another intent takes its place (a writer outside the lock): no "done" for it
            "def swap(tok, m, p, b=None, files=None):",
            "    q = ps.load_progress('claude'); q['wake_intent'] = dict(q['wake_intent'], id='0' * 16)",
            "    ps.save_progress('claude', q); return {'id': '100000000000000090'}",
            "ps.core().api = swap; p = ps.load_progress('claude'); p.pop('wake_intent'); ps.save_progress('claude', p)",
            "try:",
            "    send(); other = None",
            "except ps.Unsure as exc: other = exc.why",
            "kept = ps.load_progress('claude'); other = [other, kept.get('wake_test'), kept['wake_intent']['id']]",
            "def held(*a): raise PermissionError(13, 'in use')",
            "ps.save_progress = held; m = len(bodies)",
            "try:",
            "    send(resend=ps.load_progress('claude')['wake_intent']['id']); refused = False",
            "except PermissionError: refused = True",
            "print(json.dumps([seen[0], mid, after, again, [b['nonce'] for b in bodies[:2]], bodies[0]['enforce_nonce'], n,",
            "                  why, fresh, bodies[n]['nonce'], past, stale, late, late_tries, refused, len(bodies) - m, other]))"])))
        (pending, mid, after, again, nonces, enforced, n, why, fresh, fresh_nonce, past, stale, late, late_tries,
         refused, unsent, other) = out
        self.assertEqual(other, ["unconfirmed", None, "0" * 16], "done only for the very intent it sent")
        self.assertEqual((pending["channel"], pending["bot"], pending["session"]), (self.CHANNEL, self.BOT, "s1"))
        self.assertEqual((pending["install"], pending["gen"]), (self.rec()["sides"]["claude"]["install_id"],
                                                                self.rec()["sides"]["claude"]["gen"]))
        self.assertEqual((nonces, enforced, mid), ([pending["id"]] * 2, True, "100000000000000078"))
        self.assertEqual((after["wake_test"], after["wake_attempt"], "wake_intent" in after), (mid, pending["id"], False))
        self.assertEqual((again, n), (None, 2), "sent once: not again")
        self.assertEqual(why, "unconfirmed", "a new process never sends an unconfirmed message again by itself")
        self.assertTrue(fresh)
        self.assertNotEqual(fresh_nonce, pending["id"])
        self.assertEqual((past, stale), ([pending["id"]], None))
        self.assertEqual((late, late_tries), (True, 1), "past the window by its own clock: not tried again")
        self.assertEqual((refused, unsent), (True, 0), "the intent not written: nothing sent")

    @unittest.skipUnless(os.name == "nt", "the shortcut is Windows'")
    def test_a_shortcut_is_written_after_its_intent_and_found_only_by_its_fingerprint(self):
        root = self.plugin("claude")
        self.setup(root, "do", "begin")
        put = "print(ps.write_shortcut('claude', ps.collector_argv('claude', {})))"
        tried = "try:\n    {}\nexcept OSError:\n    print('refused')"
        base = self.startup() / "AI Room Claude (plugin).lnk"
        note = self.room / "state" / "startup-claude.json"
        note.write_text("{}", "utf-8")
        held = hold_open(note)  # the intent cannot be written: no shortcut
        try:
            self.assertEqual(self.code(root, tried.format(put.format(False))).strip(), "refused")
        finally:
            held.close()
        self.assertFalse(base.exists())
        self.code(root, put.format(False))
        self.assertEqual(json.loads(note.read_text("utf-8"))["lnk"], hashlib.sha256(base.read_bytes()).hexdigest())
        before = base.read_bytes()
        held = hold_open(note)  # an update whose intent cannot be written: not rewritten
        try:
            self.assertEqual(self.code(root, tried.format(put.format(True))).strip(), "refused")
        finally:
            held.close()
        self.assertEqual(base.read_bytes(), before)
        # Replaced, but its "done" cannot be written: the intent names this very file.
        self.code(root, "def held(*a): raise PermissionError(13, 'in use')\npl.shortcut_done = held\n" + put.format(True))
        self.assertNotEqual(base.read_bytes(), before)
        self.assertEqual(self.code(root, "print(pl.our_shortcut('claude')['path'])").strip(), str(base))
        self.code(root, put.format(False))  # the next update: the same shortcut again
        self.assertEqual(sorted(p.name for p in self.startup().iterdir()), [base.name])
        dry = json.loads(self.life(root, "uninstall", "--side", "claude", "--dry-run", "--json"))
        self.assertIn(str(base), dry["removed"])
        # No note at all: nothing says it is setup's (its words and target do not count).
        note.unlink()
        self.assertEqual(self.code(root, "print(pl.our_shortcut('claude'))").strip(), "None")

    @unittest.skipUnless(os.name == "nt", "the shortcut is Windows'")
    def test_a_shortcut_edited_in_any_field_is_the_owners(self):
        root = self.plugin("claude")
        self.setup(root, "do", "begin")
        put = "print(ps.write_shortcut('claude', ps.collector_argv('claude', False)))"
        base = self.startup() / "AI Room Claude (plugin).lnk"
        note = self.room / "state" / "startup-claude.json"
        other_py = self.tmp / "other" / "python.exe"
        other_py.parent.mkdir()
        other_py.write_bytes(b"")
        for field in ("workdir", "target"):
            with self.subTest(field=field):
                for p in self.startup().iterdir() if self.startup().is_dir() else []:
                    p.unlink()
                note.unlink(missing_ok=True)
                self.code(root, put)
                n = json.loads(note.read_text("utf-8"))
                target = str(other_py) if field == "target" else n["target"]
                workdir = str(self.tmp) if field == "workdir" else str(self.room)
                self.code(root, f"ps.save_link({str(base)!r}, {target!r}, {n['args']!r}, {workdir!r}, "
                                "f\"Discord AI 討論室：{pl.APP_NAME['claude']} 的收件程式 {pl.shortcut_mark('claude')}\")")
                owned = base.read_bytes()
                self.assertEqual(self.code(root, "print(pl.our_shortcut('claude'))").strip(), "None")
                dry = json.loads(self.life(root, "uninstall", "--side", "claude", "--dry-run", "--json"))
                self.assertNotIn(str(base), dry["removed"])
                self.assertIn(str(base), dry["shortcut_kept"])
                self.code(root, put)
                self.assertEqual(base.read_bytes(), owned, "never rewritten")
                self.assertTrue((self.startup() / "AI Room Claude (plugin) 2.lnk").is_file())
        # Edited by the owner after setup looked at it and wrote its intent, right before the replacement: his.
        mine = self.startup() / "AI Room Claude (plugin) 2.lnk"
        got = self.code(root, "\n".join([
            "real = pl.shortcut_intent",
            "def edited(side, intent):",
            "    real(side, intent)",
            "    ps.save_link(intent['path'], intent['target'], intent['args'], str(pl.STATE), 'mine')",
            "pl.shortcut_intent = edited",
            "try:",
            "    ps.write_shortcut('claude', ps.collector_argv('claude', True))",
            "except OSError:",
            "    print('refused')"]))
        self.assertEqual(got.strip(), "refused")
        self.assertEqual(self.code(root, f"print(pl.read_link({str(mine)!r})['name'])").strip(), "mine", "his edit stays")

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI")
    def test_step4_hashes_decrypts_and_asks_from_one_read(self):
        root = self.plugin("claude")
        self.token_at_step4(root)
        self.keep_by_hand(root, FAKE_TOKEN)  # file A, no record yet
        a = (self.room / "claude-bot.dpapi").read_bytes()
        # A -> B -> A: replaced by another Bot's after step 4's second read, put back while Discord is asked.
        pre = "\n".join([
            "import pathlib; real_rb = pathlib.Path.read_bytes; reads = []",
            "def rb(self):",
            "    data = real_rb(self)",
            "    if self.name == 'claude-bot.dpapi':",
            "        reads.append(data)",
            f"        if len(reads) == 2: core.write_token(self, {FAKE_TOKEN2!r})",
            "    return data",
            "pathlib.Path.read_bytes = rb",
            "inner = core.api",
            "def back(tok, m, p, b=None, files=None):",
            "    if p == '/oauth2/applications/@me': ps.token_path('claude').write_bytes(reads[0])",
            "    return inner(tok, m, p, b, files)",
            "core.api = back"])
        rc, out, calls = self.asked(root, {"/users/@me": self.ME, "other /users/@me": self.ME2,
                                           "/oauth2/applications/@me": self.APP}, "check", "--step", "4", pre=pre)
        record = json.loads((self.room / "state" / "setup-token-claude.json").read_text("utf-8"))
        self.assertEqual((self.room / "claude-bot.dpapi").read_bytes(), a)
        self.assertEqual([x[2] for x in calls], [True, True], "asked with the token of the bytes it hashed")
        self.assertEqual((record["bot_id"], record["sealed"]), (self.BOT, hashlib.sha256(a).hexdigest()))
        self.assertEqual((out["state"], out["facts"]["bot_id"]), ("done", self.BOT), out)

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI")
    def test_a_token_file_replaced_right_after_its_save_is_not_recorded_for_it(self):
        root = self.plugin("claude")
        self.token_at_step4(root)
        stdout, stderr, code, runs = self.window(root, {"inputs": ["SWAPAFTER"], "me": [self.ME, self.ME],
                                                        "apps": [self.APP, self.APP]})
        (rc, res, calls, kept, check, _), = runs
        self.assertEqual((rc, kept), (3, "3"), stdout)  # written, then replaced by the same Bot's reset token
        self.assertIn("讀回不符", stdout)
        self.assertNotIn("加密存好了", stdout, "what read back is not the token checked: not said kept")
        self.assertIn("第 4 步", stdout)
        self.assertNotEqual(res.get("sealed"), self.sealed_now(), "no record names a file Discord was not asked about")
        self.assertNotEqual(check["state"], "done", check)
        self.assertEqual(self.setup(root, "status")[1]["step"], 4)
        rc, out, calls = self.recheck(root, self.ME)  # step 4 asks Discord about the file there now
        self.assertEqual((out["state"], [c[:2] for c in calls]), ("done", self.ASKED), out)
        self.assertEqual(json.loads((self.room / "state" / "setup-token-claude.json").read_text("utf-8"))["sealed"],
                         self.sealed_now())

    def test_one_token_window_per_side_and_a_damaged_record_does_not_stop_it(self):
        root = self.plugin("claude")
        self.setup(root, "do", "begin")
        record = self.room / "state" / "setup-token-claude.json"
        for sealed in ("ABCDEF0123456789" * 3 + "ABCDEF0123456789"[:15], "ABCDEF0123456789" * 4):
            with self.subTest(sealed=len(sealed)):
                record.write_text(json.dumps({"ok": True, "bot_id": self.BOT, "sealed": sealed, "problems": []}), "utf-8")
                answers, starts = self.opener(root)  # no token kept: a window opens
                self.assertEqual((len(starts), answers[0]["state"], answers[0]["facts"]["window_open"]), (1, "waiting", True))
                res = json.loads(record.read_text("utf-8"))
                self.assertEqual((res["sealed"], res["ok"], res["bot_id"], res["open"]), (None, False, None, True))
        record.unlink()
        held = hold_lock(self.room / "state" / "token-window-claude.lock")  # a window is open (it holds its lock)
        try:
            answers, starts = self.opener(root)
            self.assertEqual((starts, [a["facts"]["window_open"] for a in answers]), ([], [True] * 3))
            if os.name == "nt":
                stdout, stderr, code, runs = self.window(root, {"inputs": ["TOKEN"], "me": [self.ME], "apps": [self.APP]})
                self.assertEqual(code, 0, stderr)
                self.assertEqual((runs[0][0], runs[0][2], runs[0][3]), (1, [], False), "a second window ends, asking nothing")
                self.assertFalse(record.exists())
        finally:
            held.close()

    # -------------------------------------------------------------- B2F4: each act checks right before it acts;
    # an intent is kept per server and install; resent only by the process that sent it; unreadable is kept

    @unittest.skipUnless(os.name == "nt", "the shortcut is Windows'")
    def test_a_shortcut_edited_while_its_replacement_is_refused_stays_the_owners(self):
        root = self.plugin("claude")
        self.setup(root, "do", "begin")
        base = self.startup() / "AI Room Claude (plugin).lnk"
        self.code(root, "ps.write_shortcut('claude', ps.collector_argv('claude', False))")
        n = json.loads((self.room / "state" / "startup-claude.json").read_text("utf-8"))
        # Windows refuses the first replacement (the file is held); meanwhile the owner changes only its
        # start-in folder. The next try must look at the file again and leave his edit.
        got = self.code(root, "\n".join([
            "import hashlib; real = ps.os.replace; n = [0]",
            "def refused(src, dst):",
            "    if str(dst).endswith('.lnk') and n[0] == 0:",
            "        n[0] += 1",
            f"        ps.save_link(str(dst), {n['target']!r}, {n['args']!r}, str(pl.STATE),",
            "                     f\"Discord AI 討論室：{pl.APP_NAME['claude']} 的收件程式 {pl.shortcut_mark('claude')}\")",
            "        raise PermissionError(5, 'Access is denied')",
            "    return real(src, dst)",
            "ps.os.replace = refused; ps.REPLACE_PAUSE = 0",
            "try:",
            "    ps.write_shortcut('claude', ps.collector_argv('claude', True)); print('replaced')",
            "except ps.OwnerEdited:",
            "    print('kept', hashlib.sha256(open(sys.argv[2], 'rb').read()).hexdigest())"]).replace(
                "sys.argv[2]", repr(str(base))))
        word, edited = got.split()
        self.assertEqual(word, "kept")
        self.assertEqual(hashlib.sha256(base.read_bytes()).hexdigest(), edited, "his edit is what stays")
        self.assertEqual(self.code(root, f"print(pl.read_link({str(base)!r})['args'])").strip(), n["args"])
        self.assertEqual(self.code(root, "print(pl.our_shortcut('claude'))").strip(), "None", "his, not setup's")

    @unittest.skipUnless(os.name == "nt", "the shortcut is Windows'")
    def test_a_shortcut_held_so_it_cannot_be_read_is_waited_for_not_the_owners(self):
        root = self.plugin("claude")
        self.setup(root, "do", "begin")
        # B1F8: held by an exclusive handle, even reading it fails; that is not his edit. Let go at
        # the first pause, it is replaced as it was looked at.
        got = self.code(root, "\n".join([
            "import ctypes; from ctypes import wintypes",
            "k = ctypes.WinDLL('kernel32', use_last_error=True); k.CreateFileW.restype = wintypes.HANDLE",
            "k.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,",
            "                          wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]",
            "path, tmp = pl.STATE / 'held.lnk', pl.STATE / 'new.lnk'",
            "path.write_bytes(b'as looked at'); tmp.write_bytes(b'new'); was = pl.sha(path)",
            "h = k.CreateFileW(str(path), 0x80000000, 0, None, 3, 0, None)",
            "print(pl.file_state(path, was))",
            "ps.time.sleep = lambda s: k.CloseHandle(h)",
            "try:",
            "    ps.replace_unchanged(tmp, path, was); print(path.read_bytes().decode())",
            "except ps.OwnerEdited:",
            "    print('taken as his')"]))
        self.assertEqual(got.split(), ["held", "new"])

    @unittest.skipUnless(os.name == "nt", "the shortcut is Windows'")
    def test_a_replaced_shortcut_whose_done_was_not_written_is_completed_first(self):
        root = self.plugin("claude")
        self.setup(root, "do", "begin")
        base = self.startup() / "AI Room Claude (plugin).lnk"
        note = self.room / "state" / "startup-claude.json"
        put = "print(ps.write_shortcut('claude', ps.collector_argv('claude', {})))"
        self.code(root, put.format(False))
        # Replaced, then the note held: its "done" is not written.
        self.code(root, "def held(*a): raise PermissionError(13, 'in use')\npl.shortcut_done = held\n" + put.format(True))
        self.assertIn("intent", json.loads(note.read_text("utf-8")))
        # Released: the shortcut is right, and the intent whose file is in place is completed before that is said.
        self.assertEqual(self.code(root, put.format(True)).strip(), "False")
        n = json.loads(note.read_text("utf-8"))
        self.assertNotIn("intent", n)
        self.assertEqual(n["lnk"], hashlib.sha256(base.read_bytes()).hexdigest())
        self.assertIn("ai_room_manager.py", n["args"])

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI")
    def test_an_attempt_of_an_earlier_install_of_the_side_is_never_taken(self):
        root, other = self.plugin("claude"), self.plugin("codex", tag="b")
        self.step5_done(root)
        self.other_side_at_step5(other, FAKE_TOKEN2, self.ME2["id"])
        g, c = self.GUILD, self.CHANNEL
        rc, out, calls = self.asked(root, {**self.made_replies(), self.messages_path(): []}, "do", "channel",
                                    pre=self.hold_shared("n[0] > 1"))  # made; its "done" cannot be written
        attempt = self.shared_note()["intents"]["channel"]
        rec = self.rec()
        self.assertEqual((attempt["install"], attempt["gen"]), (rec["sides"]["claude"]["install_id"], rec["sides"]["claude"]["gen"]))
        ours = {"id": c, "type": 0, "guild_id": g, "name": "ai-room", "topic": self.posts(calls)[0][3]["topic"]}
        replies = {**self.made_replies(), f"GET /guilds/{g}/channels": [ours], self.messages_path(): []}
        # Claude removed and set up again: a new install id, its generation the same as the attempt's.
        mine = dict(rec["sides"]["claude"], install_id="00112233445566ff")
        (self.room / "plugins.json").write_text(json.dumps({**rec, "sides": {**rec["sides"], "claude": mine}}), "utf-8")
        rc, out, calls = self.asked(other, replies, "do", "channel", pre=self.STEP4)
        self.assertEqual((out["state"], out["facts"]["pending"]["why"], calls), ("stuck", "no_maker", []), out)
        self.assertEqual(self.shared_note()["intents"]["channel"], attempt, "kept as it is")
        (self.room / "plugins.json").write_text(json.dumps(rec), "utf-8")  # the very install: found by its id
        rc, out, calls = self.asked(other, replies, "do", "channel", pre=self.STEP4)
        self.assertEqual((out["state"], self.progress("codex")["channel"]), ("waiting", c), out)
        self.assertNotIn(f"/guilds/{g}/channels", [x[1] for x in self.posts(calls)])

    B_GUILD = "100000000000000002"
    B_CHANNEL = "100000000000000131"

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI")
    def test_a_to_b_and_back_to_a_with_both_creates_unanswered_makes_one_room_in_each(self):
        root = self.plugin("claude")
        self.step5_done(root)
        a, b, ca, cb = self.GUILD, self.B_GUILD, self.CHANNEL, self.B_CHANNEL
        rc, out, calls = self.asked(root, {f"GET /guilds/{a}/channels": [], f"POST /guilds/{a}/channels": "offline"},
                                    "do", "channel")  # Discord made it; its answer was lost
        attempt_a = self.shared_note(a)["intents"]["channel"]
        room_a = {"id": ca, "type": 0, "guild_id": a, "name": "ai-room", "topic": self.posts(calls)[0][3]["topic"]}
        self.setup(root, "do", "guild", "--link", b)
        # On B, A's attempt is kept: not found by its id there -> settled first, nothing made on B.
        rc, out, calls = self.asked(root, {f"GET /guilds/{a}/channels": [], f"POST /guilds/{b}/channels": "offline"},
                                    "do", "channel")
        self.assertEqual((out["state"], out["facts"]["pending"]["guild"], out["facts"]["pending"]["id"], self.posts(calls)),
                         ("stuck", a, attempt_a["id"], []), out)
        self.assertEqual(out["action"]["label"], "放棄那一次")
        self.assertIn(a, out["say"])
        self.assertEqual(self.shared_note(a)["intents"]["channel"], attempt_a)
        # Found by its id through its Bot: A's room keeps that channel; B's own CREATE (answer lost too).
        rc, out, calls = self.asked(root, {f"GET /guilds/{a}/channels": [room_a], f"GET /guilds/{b}/channels": [],
                                           f"POST /guilds/{b}/channels": "offline"}, "do", "channel")
        self.assertEqual([x[1] for x in self.posts(calls)], [f"/guilds/{b}/channels"], out)
        self.assertEqual((self.shared_note(a)["channel"], self.shared_note(a)["intents"]), (ca, {}))
        attempt_b = self.shared_note(b)["intents"]["channel"]
        self.assertEqual((attempt_b["guild"], attempt_a["id"] in self.shared_note(a)["past"]), (b, True))
        room_b = {"id": cb, "type": 0, "guild_id": b, "name": "ai-room", "topic": self.posts(calls)[0][3]["topic"]}
        # Back on A: A's own channel, no second CREATE there; B's attempt settled by its id, kept as B's.
        self.setup(root, "do", "guild", "--link", a)
        rc, out, calls = self.asked(root, {**self.made_replies(), f"GET /guilds/{b}/channels": [room_b],
                                           f"/channels/{ca}": {"id": ca}, self.messages_path(): []}, "do", "channel")
        self.assertEqual([x[1] for x in self.posts(calls)], [f"/channels/{ca}/messages",
                                                             f"/channels/{ca}/messages/{self.NOTICE}/threads"], out)
        self.assertEqual((out["state"], out["facts"]["channel_link"]), ("waiting", f"https://discord.com/channels/{a}/{ca}"))
        self.assertEqual((self.shared_note(b)["channel"], self.progress()["channel"]), (cb, ca))

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI")
    def test_a_room_finished_on_b_is_never_used_or_linked_back_on_a(self):
        root = self.plugin("claude")
        self.step5_done(root)
        a, b, ca, cb = self.GUILD, self.B_GUILD, self.CHANNEL, self.B_CHANNEL
        self.setup(root, "do", "guild", "--link", b)
        nb = "100000000000000133"
        rc, out, calls = self.asked(root, {f"GET /guilds/{b}/channels": [], f"POST /guilds/{b}/channels": {"id": cb},
                                           f"/guilds/{b}/threads/active": {"threads": []},
                                           f"/channels/{cb}/threads/archived/public": {"threads": [], "has_more": False},
                                           f"POST /channels/{cb}/messages/{nb}/threads": {"id": nb},
                                           f"POST /channels/{cb}/messages": {"id": nb},
                                           f"/channels/{cb}/messages?after={nb}&limit=100": []}, "do", "channel")
        self.assertEqual((out["state"], self.progress()["channel"], self.progress()["channel_guild"]), ("waiting", cb, b), out)
        # Back to A before any config.json: B's channel is not A's, never linked as A's.
        self.setup(root, "do", "guild", "--link", a)
        rc, out, calls = self.asked(root, {}, "check", "--step", "6")
        self.assertEqual((out["state"], out["facts"]["channel"], out["facts"]["channel_link"], calls), ("todo", None, None, []), out)
        rc, out = self.setup(root, "status")
        self.assertEqual(out["step"], 5, "B's channel does not count as step 6 begun on A")
        rc, out, calls = self.asked(root, {**self.made_replies(), self.messages_path(): []}, "do", "channel")
        self.assertEqual([x[1] for x in self.posts(calls)][0], f"/guilds/{a}/channels", out)
        self.assertNotIn(cb, json.dumps([x[1] for x in calls]))
        self.assertEqual((out["facts"]["channel_link"], self.shared_note(b)["channel"]),
                         (f"https://discord.com/channels/{a}/{ca}", cb))

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI")
    def test_a_roster_thread_is_found_again_only_by_its_own_id(self):
        root = self.plugin("claude")
        self.step5_done(root)
        g, c = self.GUILD, self.CHANNEL
        thread = f"/channels/{c}/messages/{self.NOTICE}/threads"
        rc, out, calls = self.asked(root, {**self.made_replies(), f"POST {thread}": "offline"}, "do", "channel")
        attempt = self.shared_note()["intents"]["roster"]
        self.assertEqual((attempt["source"], self.posts(calls)[-1][3]), (self.NOTICE, {"name": "名冊", "auto_archive_duration": 10080}))
        # Meanwhile: an older 名冊 open again, and another computer with the same Bot made a 名冊 under
        # the same channel almost at once. Both carry the same name, Bot and place: neither is taken.
        older = {"id": "100000000000000028", "name": "名冊", "type": 11, "parent_id": c, "owner_id": self.BOT}
        twin = {"id": "100000000000000029", "name": "名冊", "type": 11, "parent_id": c, "owner_id": self.BOT}
        ours = {"id": self.NOTICE, "name": "名冊", "type": 11, "guild_id": g, "parent_id": c, "owner_id": self.BOT}
        replies = {**self.made_replies(), f"/channels/{c}": {"id": c}, self.messages_path(): [],
                   f"/channels/{older['id']}": {**older, "guild_id": g}, f"/channels/{twin['id']}": {**twin, "guild_id": g},
                   f"GET /guilds/{g}/threads/active": {"threads": [older, twin]},
                   f"GET /channels/{c}/threads/archived/public": {"threads": [ours], "has_more": False}}
        # The thread of the source's ID cannot be looked at (403), or that ID is something else: to confirm.
        for reply, why in (("403", "unreadable"), ({**ours, "parent_id": "100000000000000099"}, "none")):
            rc, out, calls = self.asked(root, {**replies, f"GET /channels/{self.NOTICE}": reply}, "do", "channel")
            self.assertEqual((out["state"], out["facts"]["pending"]["why"], self.posts(calls)), ("stuck", why, []), out)
            self.assertEqual(out["facts"]["also"]["args"], ["do", "channel", "--side", "claude"])
            self.assertNotIn("roster", self.progress())
            self.assertEqual(self.shared_note()["intents"]["roster"], attempt)
        # Looked at by the source's ID (archived since): that one, and only that one.
        rc, out, calls = self.asked(root, {**replies, f"GET /channels/{self.NOTICE}": ours}, "do", "channel")
        self.assertEqual((out["state"], self.progress()["roster"], self.posts(calls)), ("waiting", self.NOTICE, []), out)
        self.assertEqual(self.shared_note()["intents"], {})
        # No thread of that ID (404) while its source is there: none was started from it, so it is
        # started from that same message (Discord starts one thread per message), never a search.
        self.code(root, f"p = ps.load_progress('claude'); p.pop('roster'); p['attempts'].pop('roster'); ps.save_progress('claude', p)\n"
                        f"rooms = ps.read_rooms(); rooms[{g!r}].pop('roster'); rooms[{g!r}]['intents'] = {{'roster': {attempt!r}}}\n"
                        "ps.write_rooms(rooms)")
        rc, out, calls = self.asked(root, {**replies, f"GET /channels/{self.NOTICE}": "404",
                                           f"GET /channels/{c}/messages/{self.NOTICE}": {"id": self.NOTICE}}, "do", "channel")
        self.assertEqual(([x[1] for x in self.posts(calls)], self.progress()["roster"]), ([thread], self.NOTICE), out)

    def other_computer(self):
        """From here on the test is another computer: its own home (config.json, shared folder, token)."""
        pc = self.tmp / "pc2"
        self.room = pc / "room"
        self.env = dict(self.env, AI_ROOM_HOME=str(self.room), CLAUDE_CONFIG_DIR=str(pc / "claude-home"),
                        CLAUDE_HOME=str(pc / "claude-home"), CODEX_HOME=str(pc / "codex-home"),
                        APPDATA=str(pc / "appdata"), USERPROFILE=str(pc / "home"), HOME=str(pc / "home"))

    def who(self, lib, room, replies):
        """`ai_room.py who` of the core in `lib`, run for the home `room`, Discord answered from replies."""
        prog = "\n".join([
            "import sys, json; sys.path.insert(0, sys.argv[1]); import ai_room as core",
            "replies = json.loads(sys.stdin.read())",
            "core.api = lambda tok, method, path, body=None, files=None: replies[path]",
            "core.token_for = lambda side: 'x'",
            "sys.argv = ['ai_room.py', 'who']",
            "core.main()"])
        r = subprocess.run([PY, "-I", "-B", "-c", prog, str(lib)], input=json.dumps(replies), capture_output=True,
                           text=True, encoding="utf-8", env=dict(self.env, AI_ROOM_HOME=str(room)), timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI")
    def test_two_computers_on_one_private_channel_share_one_roster(self):
        self.share_one_roster(lambda g, c, roster: {f"/guilds/{g}/threads/active": {"threads": [roster]},
                                                    f"/channels/{c}/threads/archived/public": {"threads": [], "has_more": False}})

    def archived_pages(self, c, second):
        """The channel's archived threads on two pages: a person's two threads first (newest first, has_more),
        `second` after (asked for before the last one's archive time)."""
        others = [{"id": i, "name": "閒聊", "type": 11, "parent_id": c, "owner_id": self.OWNER,
                   "thread_metadata": {"archived": True, "archive_timestamp": f"2026-12-08T13:{m}:00.000000+00:00"}}
                  for i, m in (("100000000000000041", "10"), ("100000000000000038", "05"))]
        return {f"/channels/{c}/threads/archived/public": {"threads": others, "has_more": True},
                f"/channels/{c}/threads/archived/public?before=2026-12-08T13%3A05%3A00.000000%2B00%3A00": second}

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI")
    def test_a_roster_on_the_second_archived_page_is_found(self):
        # Computer 1's 名冊 archived and listed only on the second page: still offered, never a second one.
        def listing(g, c, roster):
            archived = dict(roster, thread_metadata={"archived": True, "archive_timestamp": "2026-12-08T13:00:00.000000+00:00"})
            return {f"/guilds/{g}/threads/active": {"threads": []},
                    **self.archived_pages(c, {"threads": [archived], "has_more": False})}
        self.share_one_roster(listing)

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI")
    def test_archived_threads_not_all_listed_make_nothing(self):
        root = self.plugin("claude")
        self.step5_done(root)
        g, c, made = self.GUILD, self.CHANNEL, "100000000000000039"
        private = {"id": c, "type": 0, "guild_id": g, "permission_overwrites": [{"id": g, "type": 0, "allow": "0", "deny": "1024"}]}
        roster = {"id": self.NOTICE, "name": "名冊", "type": 11, "guild_id": g, "parent_id": c, "owner_id": self.OTHER_BOT}
        base = {f"/channels/{c}": private, f"/channels/{c}/messages?limit=1": [], f"/guilds/{g}/threads/active": {"threads": []},
                f"/channels/{self.NOTICE}": roster, f"POST /channels/{c}/messages": {"id": made},
                f"POST /channels/{c}/messages/{made}/threads": {"id": made}, f"/channels/{c}/messages?after={made}&limit=100": []}
        stalled = {"threads": [{"id": "100000000000000040", "name": "x", "type": 11, "parent_id": c,
                                "thread_metadata": {"archive_timestamp": "2026-12-08T13:05:00.000000+00:00"}}], "has_more": True}
        # The second page fails, the cursor does not move, or the page does not say it is the last
        # (no `threads`, no `has_more`, or `has_more` not a boolean): incomplete, never the end.
        for second in ("500", "403", "429", "offline", stalled, {}, {"has_more": False}, {"threads": []},
                       {"threads": [], "has_more": "true"}, {"threads": [], "has_more": None}):
            rc, out, calls = self.asked(root, {**base, **self.archived_pages(c, second)}, "do", "channel", "--use", c)
            self.assertEqual((out["state"], (out["action"] or {}).get("id"), out["facts"].get("roster_pick"), self.posts(calls)),
                             ("stuck", "roster-look", [], []), (second, out))
            self.assertIn("待確認", out["say"])
            self.assertNotIn("roster", self.progress())
        # The open threads answered without a `threads` list (first read, or the second one): the same.
        for active in ({}, {"seq": [{"threads": []}, {"threads": None}]}):
            rc, out, calls = self.asked(root, {**base, **self.archived_pages(c, {"threads": [], "has_more": False}),
                                               f"/guilds/{g}/threads/active": active}, "do", "channel", "--use", c)
            self.assertEqual((out["state"], (out["action"] or {}).get("id"), self.posts(calls)), ("stuck", "roster-look", []), out)
        # A cursor that keeps moving with more pages each time: stops at the page limit, incomplete.
        endless = json.loads(self.code(root, "\n".join([
            "import ai_room as core; n = []",
            "core.api = lambda tok, m, p, b=None, files=None: n.append(p) or {'has_more': True, 'threads': [",
            "    {'id': str(len(n)), 'thread_metadata': {'archive_timestamp': f'2026-12-08T12:{60 - len(n):02d}:00'}}]}",
            "t, why = ps.archived_threads('t', '1'); print(json.dumps([len(t), why, len(set(n)), ps.ARCHIVE_PAGES]))"])))
        self.assertEqual(endless[:3], [endless[3], "太多頁", endless[3]])
        # The owner pastes the existing 名冊's link: that one is used, no thread made.
        rc, out, calls = self.asked(root, {**base, **self.archived_pages(c, "500")},
                                    "do", "channel", "--channel-id", self.NOTICE, "--in-guild", g)
        self.assertEqual(self.progress().get("roster"), self.NOTICE, out)
        self.assertNotIn(f"/channels/{c}/messages/{made}/threads", [x[1] for x in self.posts(calls)])

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI")
    def test_a_roster_opened_again_while_listing_is_found(self):
        # Computer 1's 名冊 is archived, on the second page. Computer 2 reads the active threads and the
        # first archived page; meanwhile computer 1 posts a roster message, which opens the thread
        # again. The second page (has_more false) no longer lists it: the active threads read again
        # after the archived scan do. Offered, never a second one; `who` on both sees computer 1.
        def listing(g, c, roster):
            return {f"/guilds/{g}/threads/active": {"seq": [{"threads": []}, {"threads": [roster]}]},
                    **self.archived_pages(c, {"threads": [], "has_more": False})}
        self.share_one_roster(listing)

    def share_one_roster(self, listing):
        root = self.plugin("claude")
        g, c = self.GUILD, self.CHANNEL
        self.room_done(root)  # computer 1, Bot 1: #ai-room made, its roster started from the instruction
        first = self.room
        cfg1 = json.loads((first / "config.json").read_text("utf-8"))
        self.assertEqual((cfg1["main"], cfg1["roster_thread"]), (c, self.NOTICE))
        # Computer 2: its own setup and Bot, step 6 「選用既有私人頻道」 with the same channel.
        self.other_computer()
        root2 = self.plugin("claude", tag="pc2-plugin")
        bot2, mine2 = self.ME2["id"], "100000000000000034"
        self.token_done(root2, FAKE_TOKEN2, bot2)
        self.setup(root2, "do", "guild", "--link", g)
        private = {"id": c, "type": 0, "guild_id": g, "permission_overwrites": [
            {"id": g, "type": 0, "allow": "0", "deny": "1024"}, {"id": self.BOT, "type": 1, "allow": str(self.BASE), "deny": "0"},
            {"id": bot2, "type": 1, "allow": str(self.BASE), "deny": "0"}]}
        roster = {"id": self.NOTICE, "name": "名冊", "type": 11, "guild_id": g, "parent_id": c, "owner_id": self.BOT}
        replies = {f"/channels/{c}": private, f"/channels/{c}/messages?limit=1": [], **listing(g, c, roster),
                   f"/guilds/{g}/members/{self.BOT}": {"user": {"id": self.BOT, "bot": True}},
                   f"/channels/{self.NOTICE}": roster, f"POST /channels/{c}/messages": {"id": mine2},
                   f"/channels/{c}/messages?after={mine2}&limit=100": [self.msg("100000000000000044", self.OWNER, "!我")],
                   f"PUT /channels/{c}/permissions/{self.OWNER}": "403"}
        rc, out, calls = self.asked(root2, replies, "do", "channel", "--channel-id", c, "--in-guild", g)
        # Computer 1's 名冊 (its Bot is let into this room): offered to the owner, nothing made, nothing sent.
        self.assertEqual((out["state"], out["action"]["id"], self.posts(calls)), ("todo", "roster-use", []), out)
        self.assertIn(self.NOTICE, out["say"])
        rc, out, calls = self.asked(root2, replies, *out["action"]["args"])
        self.assertEqual(([x[1] for x in self.posts(calls)], out["action"]["id"]), ([f"/channels/{c}/messages"], "confirm-owner"), out)
        rc, out, _ = self.asked(root2, replies, "do", "confirm-owner", "--user", self.OWNER, "--machine", "PC2")
        self.assertEqual(out["state"], "done", out)
        cfg2 = json.loads((self.room / "config.json").read_text("utf-8"))
        self.assertEqual((cfg2["main"], cfg2["roster_thread"]), (c, cfg1["roster_thread"]), "both point at one thread")
        # Computer 2's `who` (this core, and the real 1.9.10's) sees computer 1's registrations.
        line = "[PC1-claude-名冊]→[JJ]：PC1 的 Claude 對話｜最後在線 12-08 13:00\n- 呼叫 @甲｜參加 主頻道"
        discord = {f"/channels/{self.NOTICE}/messages?limit=50": [{"id": "100000000000000060", "content": line}],
                   f"/guilds/{g}/threads/active": {"threads": [roster]}}
        old = self.tmp / "core-1.9.10"
        old.mkdir()
        got = subprocess.run(["git", "show", "4e30a53:core/ai_room.py"], cwd=REPO, capture_output=True, timeout=60)
        self.assertEqual(got.returncode, 0, "the real 1.9.10 core, from the repository's history")
        (old / "ai_room.py").write_bytes(got.stdout)
        for lib in (root2 / "lib", old):
            self.assertIn("@甲", self.who(lib, self.room, discord), lib)
            self.assertIn("@甲", self.who(lib, first, discord), lib)

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI")
    def test_several_rosters_under_a_channel_are_chosen_by_the_owner(self):
        root = self.plugin("claude")
        self.step5_done(root)
        g, mine = self.GUILD, "100000000000000035"
        private = {"id": mine, "type": 0, "guild_id": g, "permission_overwrites": [{"id": g, "type": 0, "allow": "0", "deny": "1024"}]}
        one = {"id": "100000000000000036", "name": "名冊", "type": 11, "parent_id": mine, "owner_id": self.OWNER}
        two = {"id": "100000000000000037", "name": "名冊", "type": 11, "parent_id": mine, "owner_id": self.OTHER_BOT}
        replies = {f"/channels/{mine}": private, f"/channels/{mine}/messages?limit=1": [],
                   f"/guilds/{g}/threads/active": {"threads": [one]}, f"/channels/{mine}/threads/archived/public": {"threads": [two], "has_more": False},
                   f"/channels/{two['id']}": {**two, "guild_id": g}, f"POST /channels/{mine}/messages": {"id": self.NOTICE},
                   f"/channels/{mine}/messages?after={self.NOTICE}&limit=100": []}
        # One 名冊, opened by a person (not one of this room's Bots): not offered; the owner pastes it.
        rc, out, calls = self.asked(root, {**replies, f"/channels/{mine}/threads/archived/public": {"threads": [], "has_more": False}},
                                    "do", "channel", "--use", mine)
        self.assertEqual((out["state"], out["action"], len(out["facts"]["roster_pick"]), self.posts(calls)),
                         ("todo", None, 1, []), out)
        # One known here (config.json's, as 1.9.10 reads it): checked by its ID and used, no list read.
        known = json.loads(self.code(root, "\n".join([
            "import ai_room as core; calls = []",
            f"pl.write_json(pl.ROOM / 'config.json', {{'guild': {g!r}, 'main': {mine!r}, 'roster_thread': {two['id']!r}}})",
            "core.api = lambda tok, m, p, b=None, files=None: calls.append(p) or " + repr({**two, "guild_id": g}),
            f"print(json.dumps([ps.roster_for('t', {g!r}, {mine!r}), calls]))"])))
        self.assertEqual(known, [two["id"], [f"/channels/{two['id']}"]])
        (self.room / "config.json").unlink()
        for _ in range(2):  # pressed again: still asked, never a second 名冊 made
            rc, out, calls = self.asked(root, replies, "do", "channel", "--use", mine)
            self.assertEqual((out["state"], out["action"], self.posts(calls)), ("todo", None, []), out)
            self.assertEqual([r["id"] for r in out["facts"]["roster_pick"]], [one["id"], two["id"]])
        rc, out, calls = self.asked(root, replies, "do", "channel")
        self.assertEqual((out["facts"].get("roster_pick") is not None, self.posts(calls)), (True, []), out)
        # The owner pastes the link of the one he chose.
        rc, out, calls = self.asked(root, replies, "do", "channel", "--channel-id", two["id"], "--in-guild", g)
        self.assertEqual((out["state"], self.progress()["roster"]), ("waiting", two["id"]), out)

    def notice_lost_then_refused(self, refusal):
        """The instruction's first try left unanswered (Discord made it), the same nonce's second try
        refused, while the owner already typed !我 after that first one."""
        root = self.plugin("claude")
        self.step5_done(root)
        c = self.CHANNEL
        replies = {**self.made_replies(), f"/channels/{c}": {"id": c}, self.messages_path(): [],
                   f"POST /channels/{c}/messages": {"seq": ["offline", refusal]}}
        rc, out, calls = self.asked(root, replies, "do", "channel", pre="ps.SEND_PAUSE = 0")
        intent = self.shared_note()["intents"]["notice"]
        self.assertEqual([x[3]["nonce"] for x in self.posts(calls) if x[1] == f"/channels/{c}/messages"], [intent["id"]] * 2)
        self.assertEqual((out["state"], out["facts"]["pending"]["why"], out["facts"]["pending"]["id"]),
                         ("stuck", "unconfirmed", intent["id"]), "the refusal speaks only for the second try")
        self.assertNotIn("notice", self.progress())
        # History refused: to confirm, nothing sent again.
        looked = self.history(intent)
        rc, out, calls = self.asked(root, {**replies, looked: "403"}, *out["facts"]["also"]["args"])
        self.assertEqual((out["state"], out["facts"]["pending"]["why"], self.posts(calls)), ("stuck", "unreadable", []), out)
        self.assertEqual(self.shared_note()["intents"]["notice"], intent)
        # Found by its id in its text, from its Bot (another attempt's, and a person's copy, are not it);
        # the owner's !我 after it counts, and the roster starts from it. No second instruction.
        mine = self.msg(self.NOTICE, self.BOT, f"說明……（設定編號 {intent['id']}）", bot=True)
        other = self.msg("100000000000000030", self.BOT, "說明……（設定編號 0123456789abcdef）", bot=True)
        copy = self.msg("100000000000000034", self.FRIEND, f"（設定編號 {intent['id']}）")
        claim = self.msg("100000000000000044", self.OWNER, "!我")
        rc, out, calls = self.asked(root, {**replies, looked: [other, mine, copy, claim], self.messages_path(): [copy, claim]},
                                    "do", "channel")
        self.assertEqual(([x[1] for x in self.posts(calls)], out["action"]["id"]),
                         ([f"/channels/{c}/messages/{self.NOTICE}/threads"], "confirm-owner"), out)
        self.assertEqual((self.progress()["notice"], self.progress()["attempts"]["notice"]), (self.NOTICE, intent["id"]))

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI")
    def test_an_instruction_unanswered_then_refused_429_is_kept(self):
        self.notice_lost_then_refused("429")

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI")
    def test_an_instruction_unanswered_then_refused_403_is_kept(self):
        self.notice_lost_then_refused("403")

    def test_step8_messages_unanswered_then_refused_are_kept(self):
        root = self.plugin("claude")
        self.setup(root, "do", "begin")
        out = json.loads(self.code(root, "\n".join([
            "bodies = []; answers = []",
            "def api(tok, m, p, b=None, files=None):",
            "    bodies.append(b); a = answers.pop(0)",
            "    if a == 'lost': raise OSError('no answer')  # Discord took it; its answer was lost",
            "    if a == '429': raise ps.core().RateLimited(2.0)",
            "    raise RuntimeError('Discord 403: {\"message\": \"x\", \"code\": 0}')",
            "ps.core().api = api; ps.SEND_PAUSE = 0",
            f"tok, ch = {FAKE_TOKEN!r}, '100000000000000031'",
            "got = []",
            "for key in ('wake', 'refresh'):",
            "    for refusal in ('429', '403'):",
            "        p = ps.load_progress('claude'); p.pop(key + '_intent', None); ps.save_progress('claude', p)",
            "        answers[:] = ['lost', refusal]; n = len(bodies)",
            "        try:",
            "            ps.step8_send('claude', key, tok, ch, 'x', None, lambda p: True, lambda p, mid, i: None); why = None",
            "        except ps.Unsure as exc: why = exc.why",
            "        kept = ps.load_progress('claude').get(key + '_intent') or {}",
            "        try:",  # a new check: never sent again by itself
            "            ps.step8_send('claude', key, tok, ch, 'x', None, lambda p: True, lambda p, mid, i: None); again = None",
            "        except ps.Unsure as exc: again = exc.why",
            "        got.append([key, refusal, why, [b['nonce'] for b in bodies[n:]] == [kept.get('id')] * 2, again])",
            "print(json.dumps(got))"])))
        for key, refusal, why, same_nonce, again in out:
            self.assertEqual((why, same_nonce, again), ("unconfirmed", True, "unconfirmed"), (key, refusal))

    def at_step8(self, root):
        """Steps 1 to 7 done, collecting runs (this test holds the collector's lock: returned), the
        conversation waits for mail."""
        self.room_done(root)
        self.register()
        roster_path = f"/channels/{self.ROSTER}/messages/{self.ROSTER_MSG}"
        rc, out, _ = self.asked(root, {roster_path: {"id": self.ROSTER_MSG, "content": f"- 呼叫 @{self.LABEL}｜參加 主頻道"}},
                                "check", "--step", "7", "--session", self.SID)
        self.assertEqual(out["state"], "done", out)
        held = hold_lock(self.room / "state" / "receiver-claude.lock")
        self.starter(root)
        (self.room / "state" / "poll-cursor-claude.json").write_text(json.dumps({self.CHANNEL: self.NOTICE}), "utf-8")
        self.waiter(time.time() - 100)
        return held

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI; the shortcut is Windows'")
    def test_step8_two_checks_from_one_old_reading_send_one_test_and_a_new_check_never_resends(self):
        root = self.plugin("claude")
        held = self.at_step8(root)
        try:
            post = f"POST /channels/{self.CHANNEL}/messages"
            stale = self.progress()
            rc, out, calls = self.asked(root, {post: {"id": self.TEST_MSG}}, "check", "--step", "8")
            self.assertEqual([c[0] for c in calls], ["POST"], out)
            # Another check that read the progress before that one sent: it reads again under the lock.
            pre = ("real_load, real_enter, inside = ps.load_progress, pl.FileLock.__enter__, []\n"
                   "def enter(self):\n"
                   "    got = real_enter(self)\n"
                   "    if self.path.name.startswith('step8-'): inside.append(1)\n"
                   "    return got\n"
                   "pl.FileLock.__enter__ = enter\n"
                   "def load(side):  # the old reading everywhere but under step 8's lock\n"
                   "    return real_load(side) if inside else json.loads(" + repr(json.dumps(stale)) + ")\n"
                   "ps.load_progress = load")
            rc, out, calls = self.asked(root, {post: {"id": "100000000000000062"}}, "check", "--step", "8", pre=pre)
            self.assertEqual((calls, self.progress()["wake_test"]), ([], self.TEST_MSG), out)
            # A test left under way by a check that ended, 10 s ago by the wall clock: to confirm, not resent.
            self.code(root, "import time\np = ps.load_progress('claude'); me = pl.mine_of(pl.record(), 'claude')\n"
                            f"p['wake_intent'] = {{'id': 'fedcba9876543210', 'channel': {self.CHANNEL!r}, 'bot': {self.BOT!r}, "
                            f"'install': me['install_id'], 'gen': me['gen'], 'at': int(time.time()) - 10, 'session': {self.SID!r}}}\n"
                            "ps.save_progress('claude', p)")
            rc, out, calls = self.asked(root, {post: {"id": "100000000000000063"}}, "check", "--step", "8")
            self.assertEqual((out["state"], out["facts"]["pending"]["why"], calls), ("stuck", "unconfirmed", []), out)
            button = out["action"]["args"]
            self.assertEqual(button[-2:], ["--resend", "fedcba9876543210"])
            rc, out, calls = self.asked(root, {post: {"id": "100000000000000063"}}, *button)
            self.assertEqual(len(calls), 1, out)
            self.assertNotEqual(calls[0][3]["nonce"], "fedcba9876543210")
            self.assertEqual((self.progress()["wake_test"], self.progress()["wake_past"]), ("100000000000000063", ["fedcba9876543210"]))
            rc, out, calls = self.asked(root, {post: {"id": "100000000000000064"}}, *button)  # pressed twice
            self.assertEqual(calls, [], "that attempt is no longer the one shown: nothing sent")
        finally:
            held.close()

    @unittest.skipUnless(os.name == "nt", "the token is kept with Windows DPAPI")
    def test_a_room_note_this_build_does_not_understand_is_kept_and_nothing_is_made(self):
        root = self.plugin("claude")
        self.step5_done(root)
        note = self.room / "state" / "room-setup.json"
        note.parent.mkdir(parents=True, exist_ok=True)
        for text in (json.dumps({"form": 3, "rooms": {}}), json.dumps({"form": 2, "rooms": {}, "more": 1}),
                     json.dumps({"guild": self.GUILD, "rooms2": {}}), "{not json"):
            with self.subTest(text=text):
                note.write_text(text, "utf-8")
                for args in (["do", "channel"], ["check", "--step", "6"]):
                    rc, out, calls = self.asked(root, {**self.made_replies(), self.messages_path(): []}, *args)
                    self.assertEqual((out["state"], out["facts"]["pending"]["why"], calls), ("stuck", "unreadable", []), out)
                    self.assertIn("待確認", out["say"])
                    self.assertEqual(note.read_text("utf-8"), text, "kept as it is")
        # A note of builds 17 to 20 (one server at the top) holding only an attempt is that server's, not empty.
        intent = {"id": "0123456789abcdef", "task": "channel", "guild": self.GUILD, "side": "codex", "bot": self.BOT,
                  "gen": 1, "at": 1}
        note.write_text(json.dumps({"guild": self.GUILD, "intents": {"channel": intent}, "past": []}), "utf-8")
        rc, out, calls = self.asked(root, self.made_replies(), "do", "channel")
        self.assertEqual((out["state"], out["facts"]["pending"]["id"], calls), ("stuck", "0123456789abcdef", []), out)

if __name__ == "__main__":
    unittest.main()
