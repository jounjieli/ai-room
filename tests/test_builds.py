"""Build numbers (tools/build_plugins.py, tools/builds.json) and how the plugins compare
(version, build): update orders from 2.0.1 and from a 1.9.10 install, old hooks after the new core,
missing-file repair, and the collector's note of the core it loaded.

Everything runs in temporary folders (AI_ROOM_HOME and the apps' folders point there). The 2.0.1
plugins are the ones committed in 7ecb211, read with git; without the history those tests skip.

    python -m unittest tests.test_builds -v
"""
import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))
import build_plugins  # noqa: E402

PY = sys.executable
VERSION = (REPO / "VERSION").read_text("utf-8").strip()
OLD = "7ecb211"  # the last 2.0.1 build: its hooks compare versions only
CONFIG = (b'{\n    "machine": "TEST",\n    "relay_bots": ["100000000000000777"],\n'
          b'    "note": "\xe6\x88\x91\xe6\x89\x8b\xe5\xaf\xab\xe7\x9a\x84"\n}\n')  # the owner's own layout


def git(*args):
    return subprocess.run(["git", "-C", str(REPO), *args], capture_output=True, timeout=60)


class Builds(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="airoom-builds-"))
        self.room = self.tmp / "room"
        self.env = dict(os.environ, AI_ROOM_HOME=str(self.room), PYTHONIOENCODING="utf-8",
                        CLAUDE_CONFIG_DIR=str(self.tmp / "claude-home"), CLAUDE_HOME=str(self.tmp / "claude-home"),
                        CODEX_HOME=str(self.tmp / "codex-home"),
                        APPDATA=str(self.tmp / "appdata"), USERPROFILE=str(self.tmp / "home"))
        self.env.pop("CODEX_THREAD_ID", None)
        self.env.pop("AI_ROOM_HOOK", None)
        # Never this computer's desktop app (its own command line) or temp folder (THE STAND-IN).
        self.env.update(LOCALAPPDATA=str(self.tmp / "localappdata"), TEMP=str(self.tmp / "temp"),
                        TMP=str(self.tmp / "temp"))
        (self.tmp / "temp").mkdir(exist_ok=True)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    # -------------------------------------------------------------- helpers

    def plugin(self, tag, side, **overrides):
        build_plugins.build(self.tmp / tag, sides=(side,), **overrides)
        return self.tmp / tag / side

    def old_plugin(self, side):
        """The 2.0.1 plugin of a side, as committed."""
        names = git("ls-tree", "-r", "--name-only", OLD, "--", f"plugins/{side}")
        if names.returncode != 0 or not names.stdout:
            self.skipTest("the 2.0.1 build is not in this copy's history")
        root = self.tmp / "old" / side
        for name in names.stdout.decode("utf-8").split("\n"):
            if name:
                data = git("show", f"{OLD}:{name}").stdout
                dest = self.tmp / "old" / name[len("plugins/"):]
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(data)
        self.assertEqual(json.loads((root / "lib" / "bundle.json").read_text("utf-8"))["version"], "2.0.1")
        return root

    def life(self, root, *args):
        r = subprocess.run([PY, "-I", "-B", str(root / "lib" / "plugin_life.py"), *args], capture_output=True,
                           text=True, encoding="utf-8", env=self.env, timeout=60)
        return r.returncode, r.stdout + r.stderr

    def ensure(self, root, side, *extra):
        rc, out = self.life(root, "ensure", "--side", side, *extra)
        self.assertEqual(rc, 0, out)
        return out

    def rec(self):
        return json.loads((self.room / "plugins.json").read_text("utf-8"))

    def core_now(self):
        """(version, build) of the core in the shared folder, and its files' hashes."""
        text = (self.room / "ai_room.py").read_text("utf-8")
        files = {n: hashlib.sha256((self.room / n).read_bytes()).hexdigest()
                 for n in build_plugins.CORE if (self.room / n).is_file()}
        return build_plugins.core_constants(text)[0], build_plugins.core_build_of(text), files

    def bundle(self, root):
        return json.loads((root / "lib" / "bundle.json").read_text("utf-8"))

    def shared(self):
        """Everything in the shared folder but the notes that change with each look."""
        out = {}
        for p in sorted(self.room.rglob("*")):
            if p.is_file() and "backup" not in p.parts and p.parent.name != "state":
                out[p.relative_to(self.room).as_posix()] = p.read_bytes()
        return out

    def owner_config(self):
        self.room.mkdir(parents=True, exist_ok=True)
        (self.room / "config.json").write_bytes(CONFIG)

    def loaded(self, side):
        """What the core in the shared folder writes as the one collecting for a side: the always-on
        collector's note and the poll lock holder's note, as the running process loaded it."""
        code = ("import sys, json; sys.path.insert(0, sys.argv[1]); import ai_room as room; "
                "room._note_running(sys.argv[2]); room._note_poller(sys.argv[2])")
        r = subprocess.run([PY, "-I", "-B", "-c", code, str(self.room), side], capture_output=True, text=True,
                           encoding="utf-8", env=self.env, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        state = self.room / "state"
        notes = [json.loads((state / f"{n}-{side}.json").read_text("utf-8")) for n in ("receiver", "poller")]
        self.assertEqual(notes[0]["core"], notes[1]["core"])
        return notes[0]["core"]["version"], notes[0]["core"]["build"]

    # -------------------------------------------------------------- the ledger

    def test_the_ledger_matches_what_is_built_and_check_fails_when_it_does_not(self):
        self.assertEqual(build_plugins.ledger_problems(), [])
        last = build_plugins.ledger()
        self.assertGreater(last["build"], 0)
        self.assertEqual(build_plugins.next_build(), last, "the same content keeps its number")
        self.assertEqual(build_plugins.content_hash(), build_plugins.content_hash(), "never a time: same input, same hash")
        built = self.bundle(REPO / "plugins" / "claude")
        self.assertEqual((built["build"], built["core"]["build"]), (last["build"], last["build"]))
        text = (REPO / "plugins" / "codex" / "lib" / "ai_room.py").read_text("utf-8")
        self.assertEqual(build_plugins.core_build_of(text), last["build"], "CORE_BUILD in the core it carries")
        fresh = self.bundle(self.plugin("b7", "codex", build_no=7))
        self.assertEqual((fresh["build"], fresh["core"]["build"]), (7, 7), "the number given goes in both")
        text = (self.tmp / "b7" / "codex" / "lib" / "ai_room.py").read_text("utf-8")
        self.assertEqual(build_plugins.core_build_of(text), 7)
        saved = build_plugins.LEDGER
        try:
            other = self.tmp / "builds.json"
            other.write_text(json.dumps({"build": last["build"], "content": "0" * 64}), "utf-8")
            build_plugins.LEDGER = other  # what was built before: changed content under the old number
            self.assertEqual(build_plugins.next_build()["build"], last["build"] + 1, "changed content: one more")
            self.assertTrue(build_plugins.ledger_problems(), "--check fails")
            self.assertTrue(build_plugins.check())
            other.write_text(json.dumps({"build": last["build"] + 1, "content": last["content"]}), "utf-8")
            self.assertTrue(build_plugins.ledger_problems(), "CORE_BUILD not the ledger's number")
        finally:
            build_plugins.LEDGER = saved

    def test_other_plugins_are_not_published_under_the_same_version(self):
        """2.1.1 build 113 went out over 2.1.1 build 108, and no computer that had it could update."""
        repo = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, repo, ignore_errors=True)

        def run(*args):
            ran = subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t.invalid",
                                  "-c", "core.autocrlf=false", *args], capture_output=True, timeout=60)
            self.assertEqual(ran.returncode, 0, ran.stderr)

        def commit(version, content):
            (repo / "plugins").mkdir(exist_ok=True)
            (repo / "VERSION").write_text(version, "utf-8")
            (repo / "plugins" / "a.py").write_text(content, "utf-8")
            run("add", "-A")
            run("commit", "-q", "--allow-empty", "-m", "x")

        run("init", "-q")
        commit("2.1.9", "old")
        run("tag", "public")
        for version, content, why in (("2.1.9", "old", ""), ("2.1.9", "new", "版本號卻沒有變大"),
                                      ("2.1.8", "new", "版本號卻沒有變大"), ("2.1.10", "new", ""),
                                      ("2.1.x", "new", "查不到")):
            with self.subTest(version=version, content=content):
                commit(version, content)
                got = build_plugins.release_problem("public", repo)
                self.assertTrue(why in got and bool(why) == bool(got), got)
        self.assertIn("查不到", build_plugins.release_problem("no-such-ref", repo))
        (repo / "plugins" / "a.py").write_text("not committed", "utf-8")
        self.assertIn("還有沒提交的改動", build_plugins.release_problem("public", repo))

    def test_the_check_before_publishing_looks_at_the_plugins_first_and_never_builds(self):
        """A plugins/ that is not what the sources give passed --release (alone and with --check), and
        an empty name after --release= went on to a build."""
        def run(argv, diff, why):
            said = io.StringIO()
            with mock.patch.object(build_plugins, "check", return_value=diff), \
                    mock.patch.object(build_plugins, "release_problem", return_value=why) as asked, \
                    mock.patch.object(build_plugins, "build", side_effect=AssertionError("it built")), \
                    mock.patch.object(build_plugins, "swap_in", side_effect=AssertionError("it wrote")), \
                    contextlib.redirect_stdout(said):
                code = build_plugins.main(argv)
            return code, said.getvalue(), [c.args for c in asked.call_args_list]

        for argv in (["--release", "public"], ["--check", "--release", "public"], ["--release=public"]):
            with self.subTest(argv=argv):
                code, said, asked = run(argv, ["codex/plugin.json"], "")
                self.assertEqual((code, asked), (1, []), said)
                self.assertNotIn("可以發布", said)
                self.assertEqual(run(argv, [], "版本號沒有變大")[::2], (1, [("public",)]))
                self.assertEqual(run(argv, [], "")[::2], (0, [("public",)]))
        self.assertEqual(run(["--release"], [], "")[::2], (0, [("origin/main",)]))
        self.assertEqual(run(["--check"], [], "not asked")[::2], (0, []))
        for argv in (["--release="], ["--release", " "], ["--check", "--release="]):
            with self.subTest(argv=argv):
                self.assertEqual(run(argv, [], "")[::2], (1, []))

    def test_a_changed_removal_needs_a_higher_removal_level(self):
        text = build_plugins.LIFE.read_text("utf-8")
        now = build_plugins.removal_now(text)
        self.assertEqual(build_plugins.ledger()["removal"], now, "the ledger keeps this REMOVAL and its fingerprint")
        self.assertEqual(build_plugins.removal_problem(now, now), "")
        reached = build_plugins.removal_names(text)
        for name in ("uninstall", "later", "cleanup", "remove", "take_plugin_out", "misfit", "removal_shape",
                     "app_list_shape", "REMOVAL_SPEC", "APP_LIST_SPEC", "taken_paths", "install_shape", "covered",
                     "open_round", "close_removal", "app_wait_done", "same_round", "LEAVES", "delete_one",
                     "empty_folders", "list_round", "normal", "side_files", "round_stopped",
                     "drop_conversations", "BatchUnwritten"):  # at least, by the calls
            self.assertIn(name, reached)

        def edit(old, new, src=text):
            self.assertEqual(src.count(old), 1, old)
            return src.replace(old, new)

        def level(src, n):
            return re.sub(r"^REMOVAL = \d+", f"REMOVAL = {n}", src, count=1, flags=re.M)
        changed = {  # a change that matters, in each part the fingerprint covers
            "the checker": edit('return "" if ok else where', 'return ""'),
            "the field table": edit('"files": ("map", LISTED_SPEC), "folders": ("list", "text")}',
                                    '"files": ("map", LISTED_SPEC), "folders": ("list", "text"), "x": "text"}'),
            "a removal step": edit('if covered(key, first.get("kept")):', "if False:"),
            "the stop gate": edit('or report.get("stopped"))', ')'),
            "the App list's shape": edit('return ".plugins"  # a field missing', 'return ""  # a field missing'),
            "taken_paths' decision": edit("for name, digest in source.items() if isinstance(digest, str)}",
                                          "for name, digest in source.items() if digest}"),
            "a checker passed as an argument": edit("return misfit(data, INSTALL_SPEC)",
                                                    'return misfit(data, INSTALL_SPEC) if data else ""'),
        }
        for what, src in changed.items():
            with self.subTest(what=what):
                self.assertNotEqual(build_plugins.removal_now(src)["code"], now["code"])
                self.assertIn("REMOVAL", build_plugins.removal_problem(now, build_plugins.removal_now(src)))
                self.assertEqual(build_plugins.removal_problem(now, build_plugins.removal_now(level(src, now["level"] + 1))), "")
        same = {  # what does not count: comments, docstrings, layout, code outside the removal
            "a comment": edit("def misfit(value, spec, where=\".\"):\n", "def misfit(value, spec, where=\".\"):\n    # only a note\n"),
            "a docstring": edit('"""Where `value` does not fit `spec`', '"""Where the value does not fit `spec`'),
            "the layout": edit("TEXT_OR_NULL, INT_OR_NULL, BOOL_OR_NULL = ", "TEXT_OR_NULL, INT_OR_NULL, BOOL_OR_NULL =  "),
            "another function": edit("def release_name(info):\n", "def release_name(info):\n    info = info\n"),
        }
        for what, src in same.items():
            with self.subTest(what=what):
                self.assertEqual(build_plugins.removal_now(src), now)
        self.assertIn("只能往上加", build_plugins.removal_problem(now, build_plugins.removal_now(level(text, now["level"] - 1))))
        with self.assertRaises(ValueError):  # a name of the removal renamed: the list must follow it
            build_plugins.removal_now(edit("def take_plugin_out(", "def take_it_out("))
        saved = build_plugins.LEDGER
        try:  # --check fails while the ledger's entry is another code under the same REMOVAL
            other = self.tmp / "builds.json"
            last = build_plugins.ledger()
            other.write_text(json.dumps(dict(last, removal={"level": now["level"], "code": "0" * 64})), "utf-8")
            build_plugins.LEDGER = other
            self.assertTrue(any("REMOVAL" in p for p in build_plugins.ledger_problems()), build_plugins.ledger_problems())
            said = io.StringIO()  # and nothing is built: it stops before writing anything
            with mock.patch.object(build_plugins, "next_build", side_effect=AssertionError("it went on to build")), \
                    contextlib.redirect_stdout(said):
                self.assertEqual(build_plugins.main([]), 1)
            self.assertIn("REMOVAL", said.getvalue())
            other.write_text(json.dumps({k: v for k, v in last.items() if k != "removal"}), "utf-8")
            self.assertTrue(any("removal" in p for p in build_plugins.ledger_problems()), "an entry not recorded yet")
        finally:
            build_plugins.LEDGER = saved

    def test_the_fingerprint_follows_the_calls_and_the_build_refuses_while_removal_is_not_raised(self):
        text = build_plugins.LIFE.read_text("utf-8")
        now = build_plugins.removal_now(text)

        def edit(src, old, new):
            self.assertEqual(src.count(old), 1, old)
            return src.replace(old, new)
        helper = text + "\n\ndef new_helper(path):\n    return path\n"  # written, called by nothing yet
        calls = edit(helper, "    path = Path(path)\n    return next((k for k in kept or {}",
                     "    path = Path(new_helper(path))\n    return next((k for k in kept or {}")
        changed = {  # each with REMOVAL as it is: the build refuses, --check fails
            "taken_paths' decision only": edit(text, "for name, digest in source.items() if isinstance(digest, str)}",
                                               "for name, digest in source.items() if digest}"),
            "a checker used only as an argument": edit(text, "return misfit(data, INSTALL_SPEC)",
                                                       'return misfit(data, INSTALL_SPEC) if data else ""'),
            "a new helper, once called": calls,
            "that helper's own code": edit(calls, "def new_helper(path):\n    return path", "def new_helper(path):\n    return str(path)"),
        }
        same = {  # REMOVAL as it is: it still builds
            "the layout only": edit(text, "    return {k: (note or {}).get(k) for k in ROUND}",
                                    "    return {k: (note or {}).get(k)\n            for k in ROUND}"),
            "a helper nothing calls": helper,
        }
        self.assertNotIn("new_helper", build_plugins.removal_names(helper))
        self.assertIn("new_helper", build_plugins.removal_names(calls), "counted as soon as it is called")
        saved = build_plugins.LIFE
        life = self.tmp / "plugin_life.py"
        try:
            build_plugins.LIFE = life
            for what, src in {**changed, **same}.items():
                with self.subTest(what=what):
                    life.write_text(src, "utf-8")
                    problems = [p for p in build_plugins.ledger_problems() if "REMOVAL" in p or "removal" in p]
                    said = io.StringIO()

                    class Built(Exception):
                        """main got past its removal check: it would build (nothing written in this test)."""
                    with mock.patch.object(build_plugins, "next_build", side_effect=Built), \
                            contextlib.redirect_stdout(said):
                        try:
                            refused = build_plugins.main([]) == 1
                        except Built:
                            refused = False
                    if what in changed:
                        self.assertNotEqual(build_plugins.removal_now(src)["code"], now["code"])
                        self.assertTrue(problems, "--check fails")
                        self.assertTrue(refused and f"請加到 {now['level'] + 1}" in said.getvalue(), said.getvalue())
                        raised = re.sub(r"^REMOVAL = \d+", f"REMOVAL = {now['level'] + 1}", src, count=1, flags=re.M)
                        self.assertEqual(build_plugins.removal_problem(now, build_plugins.removal_now(raised)), "",
                                         "with REMOVAL raised it builds")
                    else:
                        self.assertEqual(build_plugins.removal_now(src), now)
                        self.assertEqual(problems, [])
                        self.assertFalse(refused, said.getvalue())
        finally:
            build_plugins.LIFE = saved

    # -------------------------------------------------------------- from 2.0.1, both orders

    def from_201(self, first):
        old = {s: self.old_plugin(s) for s in ("claude", "codex")}
        new = {s: self.plugin("new", s) for s in ("claude", "codex")}
        self.owner_config()
        self.ensure(old["claude"], "claude", "--create")
        self.ensure(old["codex"], "codex", "--create")
        self.assertEqual(self.core_now()[:2], ("2.0.1", 0))
        second = "codex" if first == "claude" else "claude"
        self.ensure(new[first], first)
        want = self.bundle(new[first])["core"]
        self.assertEqual(self.core_now(), (VERSION, want["build"], want["files"]), "2.0.2 swapped in")
        self.assertEqual(self.loaded(first), (VERSION, want["build"]))
        before = self.shared()
        for side in ("claude", "codex"):  # 2.0.1 hooks of both sides, from conversations opened before
            self.ensure(old[side], side)
            self.assertEqual(self.shared(), before, f"a 2.0.1 {side} hook changes nothing")
        self.ensure(new[second], second)
        self.assertEqual(self.core_now(), (VERSION, want["build"], want["files"]))
        for side in ("claude", "codex"):
            self.assertEqual((self.rec()["sides"][side]["version"], self.rec()["sides"][side]["build"]),
                             (VERSION, want["build"]), side)
            self.assertEqual(self.loaded(side), (VERSION, want["build"]), side)
        self.ensure(old[first], first)
        self.assertEqual(self.core_now()[:2], (VERSION, want["build"]), "2.0.1 never comes back")
        self.assertEqual((self.room / "config.json").read_bytes(), CONFIG, "config.json byte for byte")

    def test_from_201_claude_first(self):
        self.from_201("claude")

    def test_from_201_codex_first(self):
        self.from_201("codex")

    # -------------------------------------------------------------- from 1.9.10, both orders

    def legacy_1910(self):
        """What is really deployed: 1.9.10 of both sides by the installer (installed.json, its
        programs, a core without the plugins' constants), the owner's config.json with his relay_bots,
        and no plugins.json, sides.json, allow.json or setup progress."""
        self.owner_config()
        core = (REPO / "core" / "ai_room.py").read_text("utf-8")
        for line in ("CORE_VERSION =", "CORE_BUILD =", "CORE_API =", "DATA_FORMAT ="):
            core = "\n".join(x for x in core.split("\n") if not x.startswith(line))
        (self.room / "ai_room.py").write_bytes(core.encode("utf-8"))
        (self.room / "ai_room_check.py").write_bytes(b"# 1.9.10\n")
        (self.room / "ai_room_codex.py").write_bytes(b"# 1.9.10\n")
        (self.room / "ai_room_manager.py").write_bytes(b"# 1.9.10\n")
        (self.room / "installed.json").write_text(json.dumps(
            {"sides": {"claude": {"version": "1.9.10"}, "codex": {"version": "1.9.10"}}}), "utf-8")

    def from_1910(self, first, early_hook):
        self.legacy_1910()
        new = {s: self.plugin("new", s) for s in ("claude", "codex")}
        if early_hook:  # a plugin loaded in the app, its hook ran, setup never ran: it does nothing
            old = self.old_plugin(first)
            before = self.shared()
            rc, out = self.life(old, "run", "--side", first, "ai_room.py", "status")
            self.assertEqual(rc, 0, out)
            self.assertEqual(self.shared(), before, "a hook before setup changes nothing")
            self.assertFalse((self.room / "plugins.json").exists())
        second = "codex" if first == "claude" else "claude"
        self.ensure(new[first], first, "--create")
        want = self.bundle(new[first])["core"]
        self.assertEqual(self.core_now(), (VERSION, want["build"], want["files"]), "1.9.10 counts as API 0..1")
        self.ensure(new[second], second, "--create")
        for side in ("claude", "codex"):
            self.assertEqual(self.rec()["sides"][side]["build"], want["build"])
            self.assertEqual(self.loaded(side), (VERSION, want["build"]), side)
        self.assertEqual((self.room / "config.json").read_bytes(), CONFIG, "config.json byte for byte")
        for name in ("sides.json", "allow.json"):
            self.assertFalse((self.room / name).exists(), name)
        self.assertEqual(json.loads((self.room / "installed.json").read_text("utf-8"))["sides"]["codex"]["version"],
                         "1.9.10", "the installer's record left alone")

    def test_from_1910_claude_first(self):
        self.from_1910("claude", False)

    def test_from_1910_codex_first(self):
        self.from_1910("codex", False)

    def test_from_1910_after_an_early_hook_claude_first(self):
        self.from_1910("claude", True)

    def test_from_1910_after_an_early_hook_codex_first(self):
        self.from_1910("codex", True)

    # -------------------------------------------------------------- same version, another build

    def test_same_version_newer_build_swaps_and_an_older_build_hook_changes_nothing(self):
        older = {s: self.plugin("b4", s, build_no=4) for s in ("claude", "codex")}
        newer = self.plugin("b5", "claude", build_no=5)
        self.owner_config()
        self.ensure(older["claude"], "claude", "--create")
        self.ensure(older["codex"], "codex", "--create")
        self.assertEqual(self.core_now()[:2], (VERSION, 4))
        out = self.ensure(newer, "claude")
        self.assertEqual(self.core_now(), (VERSION, 5, self.bundle(newer)["core"]["files"]), out)
        self.assertIn("建置 5", out)
        before = self.shared()
        for side in ("claude", "codex"):  # build 4 hooks after build 5 is in
            self.ensure(older[side], side)
            self.assertEqual(self.shared(), before, f"a build 4 {side} hook changes nothing")
        self.assertEqual(self.rec()["sides"]["claude"]["build"], 5)

    def test_a_missing_core_file_is_put_back_only_by_the_same_version_and_build(self):
        self.owner_config()
        newer = self.plugin("b5", "claude", build_no=5)
        older = self.plugin("b4", "codex", build_no=4)
        self.ensure(newer, "claude", "--create")
        self.ensure(older, "codex", "--create")
        (self.room / "ai_room_check.py").unlink()
        out = self.life(older, "ensure", "--side", "codex")[1]
        self.assertIn("不能補", out)
        self.assertFalse((self.room / "ai_room_check.py").exists(), "build 4 does not put back build 5's file")
        out = self.ensure(newer, "claude")
        self.assertIn("補回來了", out)
        self.assertEqual(self.core_now(), (VERSION, 5, self.bundle(newer)["core"]["files"]))

    def test_same_version_and_build_with_other_files_is_left_alone_and_said(self):
        self.owner_config()
        root = self.plugin("b5", "claude", build_no=5)
        self.ensure(root, "claude", "--create")
        path = self.room / "ai_room_check.py"
        path.write_bytes(path.read_bytes() + b"\n# changed by hand\n")
        changed = path.read_bytes()
        rc, out = self.life(root, "ensure", "--side", "claude", "--create")  # as setup looks: under the lock
        self.assertIn("同一版不一樣", out)
        self.assertEqual(path.read_bytes(), changed)


if __name__ == "__main__":
    unittest.main()
