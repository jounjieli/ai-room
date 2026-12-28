"""The Codex setup panel's place in the build, and what its server asks of plugin_setup.py.

The panel's own files (codex/panel: the MCP server, its page, what finds Node for it, and the mcp.json
Codex reads) are written and tested elsewhere (tests/codex_panel). Here they are stand-ins, put into a
copy of what a build reads, so these tests say the same whether the real ones are there yet or not:

  the build   plugins/codex gets panel/{server.mjs,page.html,launch.cmd} and .mcp.json (from
              codex/panel/mcp.json), its manifest names that file under mcpServers, nothing of it goes
              into lib/ or bundle.json, the Claude plugin is as it was, and a missing source stops the
              build with its name before anything is written; so does an mcp.json Codex could
              start nothing from (no server, or one that starts a file the build does not put in the
              plugin), and the real codex/panel/mcp.json, when it is there, is held to the same.
              tools/build_plugins.py itself runs only inside that copy: nothing is written into this
              repository.
  the hooks   Codex switches hooks on and off for each project. `status` and `room-status` take
              --project-dir: the hooks are looked at for that folder, not for where the command runs;
              without it, the folder the command runs in, as before (the same one question, the same
              codex_hooks and rows; three facts more: the two parts apart, and which folder it was); a
              folder that cannot be looked at is "unknown", never another folder in its place.
              "Switched on for this project" and "trusted" are said apart: a project that switches
              them off lists none (as the real Codex answers), and their trust, kept once for every
              project, is then read where they are listed. A question that fails says why.
  the front   The Codex side's texts send the owner back to the Codex conversation (its guide runs
              setup there). The panel's server runs every command with AI_ROOM_SETUP_FRONT=panel: the
              same texts then say the panel, as the Claude side's do. Exactly that value, on the Codex
              side only; anything else, or no variable: word for word as before (SENTENCES lists
              each text both ways, and is held to every text the program sends through back_to).

No App, no real scheduler, no network, no window: what would ask the Codex app or Discord is a stand-in.

    python -m unittest tests.test_codex_panel -v
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))
import build_plugins  # noqa: E402

PY = sys.executable
PANEL = {  # the stand-ins: source in the repository -> its bytes
    "codex/panel/server.mjs": b"// a stand-in for the panel's server\n",
    "codex/panel/page.html": b"<!doctype html><title>a stand-in for the panel's page</title>\n",
    "codex/panel/launch.cmd": b"@echo off\r\nrem a stand-in for what finds Node\r\n",
    "codex/panel/mcp.json": json.dumps({"mcpServers": {"dcroom-setup": {
        "command": "cmd.exe", "args": ["/d", "/c", ".\\panel\\launch.cmd"], "cwd": "."}}}, indent=2).encode("utf-8"),
}
IN_PLUGIN = {"codex/panel/server.mjs": "panel/server.mjs", "codex/panel/page.html": "panel/page.html",
             "codex/panel/launch.cmd": "panel/launch.cmd", "codex/panel/mcp.json": ".mcp.json"}
FIX = {}


def copy_repo(dest, panel=True):
    """What a build, the build script and tools/make_sums.py read, copied to `dest`: the sources, the
    plugins as committed, the tools, manage.cmd and VERSION. The panel's sources there are the stand-ins (`panel`),
    or none at all."""
    dest = Path(dest)
    for part in ("core", "codex", "claude", "manager", "plugin", "plugins", "tools"):
        shutil.copytree(REPO / part, dest / part, ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copyfile(REPO / "VERSION", dest / "VERSION")
    shutil.copyfile(REPO / "manage.cmd", dest / "manage.cmd")
    shutil.rmtree(dest / "codex" / "panel", ignore_errors=True)
    for side in ("claude", "codex"):  # what the committed plugins hold of a panel is not a source
        shutil.rmtree(dest / "plugins" / side / "panel", ignore_errors=True)
        (dest / "plugins" / side / ".mcp.json").unlink(missing_ok=True)
    if panel:
        for src, data in PANEL.items():
            (dest / src).parent.mkdir(parents=True, exist_ok=True)
            (dest / src).write_bytes(data)
    return dest


def files_of(folder):
    return sorted(p.relative_to(folder).as_posix() for p in Path(folder).rglob("*") if p.is_file() and "__pycache__" not in p.parts)


def setUpModule():
    FIX["tmp"] = Path(tempfile.mkdtemp(prefix="airoom-codex-panel-"))
    FIX["repo"] = copy_repo(FIX["tmp"] / "repo")
    FIX["out"] = FIX["tmp"] / "out"
    build_plugins.build(FIX["out"], repo=FIX["repo"], build_no=7)


def tearDownModule():
    shutil.rmtree(FIX["tmp"], ignore_errors=True)


class Packaging(unittest.TestCase):
    def test_the_panel_is_in_the_codex_plugin(self):
        root = FIX["out"] / "codex"
        for src, dest in IN_PLUGIN.items():
            with self.subTest(dest):
                self.assertEqual((root / dest).read_bytes(), PANEL[src], "copied as it is")
        self.assertEqual(sorted(p.name for p in (root / "panel").iterdir()), ["launch.cmd", "page.html", "server.mjs"])
        self.assertFalse((root / "panel" / "mcp.json").exists(), "the mcp file sits at the plugin's top, as .mcp.json")
        self.assertEqual(sorted(dest for src, dest in build_plugins.FILES["codex"] if src.startswith("codex/panel/")),
                         sorted(IN_PLUGIN.values()))

    def test_the_manifest_names_the_mcp_file_and_nothing_else_changed(self):
        root = FIX["out"] / "codex"
        manifest = json.loads((root / ".codex-plugin" / "plugin.json").read_text("utf-8"))
        self.assertEqual(manifest["mcpServers"], "./.mcp.json")
        named = (root / manifest["mcpServers"]).resolve()
        self.assertEqual(named, (root / ".mcp.json").resolve())
        servers = json.loads(named.read_text("utf-8"))["mcpServers"]
        for name, server in servers.items():  # what it starts is in the plugin, from the plugin's own folder
            for arg in server["args"]:
                if arg.startswith((".\\", "./")):
                    self.assertTrue((root / arg.replace("\\", "/")).is_file(), f"{name}: {arg}")
        committed = json.loads((REPO / "plugins" / "codex" / ".codex-plugin" / "plugin.json").read_text("utf-8"))
        rest = lambda m: {k: v for k, v in m.items() if k != "mcpServers"}  # noqa: E731
        self.assertEqual(rest(manifest), rest(committed), "the rest of the manifest is as it was")
        self.assertEqual((manifest["skills"], manifest["hooks"]), ("./skills/", "./hooks/hooks.json"))

    def test_nothing_of_the_panel_goes_into_lib_or_the_bundle(self):
        lib = FIX["out"] / "codex" / "lib"
        self.assertEqual(sorted(p.name for p in lib.iterdir()),
                         sorted(p.name for p in (REPO / "plugins" / "codex" / "lib").iterdir() if p.name != "__pycache__"),
                         "lib/ holds what it held")
        self.assertEqual(sorted(p.name for p in lib.iterdir()), sorted(
            ["ai_room.py", "ai_room_check.py", "ai_room_codex.py", "ai_room_manager.py", "plugin_life.py",
             "plugin_setup.py", "hook.cmd", "python_pin.json", "bundle.json"]))
        bundle = json.loads((lib / "bundle.json").read_text("utf-8"))
        self.assertEqual(sorted(bundle["files"]), ["ai_room.py", "ai_room_check.py", "ai_room_codex.py",
                                                   "ai_room_manager.py", "plugin_life.py", "plugin_setup.py"])
        self.assertEqual(sorted(bundle["core"]["files"]), sorted(build_plugins.CORE))
        committed = json.loads((REPO / "plugins" / "codex" / "lib" / "bundle.json").read_text("utf-8"))
        self.assertEqual(sorted(bundle), sorted(committed), "the bundle has the fields it had")
        text = (lib / "bundle.json").read_text("utf-8")
        for word in ("panel", "server.mjs", "page.html", "launch.cmd", "mcp"):
            self.assertNotIn(word, text)

    def test_the_claude_plugin_is_as_it_was(self):
        root = FIX["out"] / "claude"
        self.assertFalse((root / "panel").exists())
        self.assertFalse((root / ".mcp.json").exists())
        manifest = json.loads((root / ".claude-plugin" / "plugin.json").read_text("utf-8"))
        self.assertNotIn("mcpServers", manifest)
        self.assertEqual(manifest, json.loads((REPO / "plugins" / "claude" / ".claude-plugin" / "plugin.json").read_text("utf-8")))
        self.assertEqual(files_of(root), files_of(REPO / "plugins" / "claude"), "the same files as the committed plugin")
        # The same bytes whether the panel's sources are there or not: it is built without them too.
        bare = copy_repo(FIX["tmp"] / "no-panel", panel=False)
        build_plugins.build(FIX["tmp"] / "no-panel-out", repo=bare, sides=("claude",), build_no=7)
        self.assertEqual(build_plugins.tree_hash(FIX["tmp"] / "no-panel-out" / "claude"), build_plugins.tree_hash(root))

    def test_a_missing_source_stops_the_build_and_names_it(self):
        repo = copy_repo(FIX["tmp"] / "missing")
        (repo / "codex" / "panel" / "page.html").unlink()
        line = "找不到 codex/panel/page.html（codex 外掛的 panel/page.html 要從它產生）"
        self.assertEqual(build_plugins.missing_sources(repo=repo), [line])
        out = FIX["tmp"] / "missing-out"
        with self.assertRaises(build_plugins.CannotBuild) as caught:
            build_plugins.build(out, repo=repo, build_no=7)
        self.assertEqual(str(caught.exception), "沒有建置：" + line)
        self.assertFalse(out.exists(), "nothing was written, not the Claude side either")
        shutil.rmtree(repo / "codex" / "panel")  # none of them: each is named
        self.assertEqual([m.split("（")[0] for m in build_plugins.missing_sources(repo=repo)],
                         ["找不到 " + src for src in PANEL])
        self.assertEqual(build_plugins.missing_sources(("claude",), repo), [], "the Claude side needs none of them")
        # An mcp file Codex could start nothing from is not shipped either.
        for bad in (b"[]", b"{not json", b"\xff\xfe"):
            with self.subTest(bad):
                repo2 = FIX["tmp"] / "bad-mcp"
                shutil.rmtree(repo2, ignore_errors=True)
                copy_repo(repo2)
                (repo2 / "codex" / "panel" / "mcp.json").write_bytes(bad)
                with self.assertRaises(build_plugins.CannotBuild) as caught:
                    build_plugins.build(FIX["tmp"] / "bad-out", repo=repo2, build_no=7)
                self.assertIn("codex/panel/mcp.json 不是一個 JSON 物件", str(caught.exception))
                self.assertFalse((FIX["tmp"] / "bad-out").exists())
        # Nor a JSON object that names no server, or a server that starts a file the build does not put
        # in the plugin (the trial plugin's layout: launch.cmd at the top), or starts it from elsewhere.
        good = json.loads(PANEL["codex/panel/mcp.json"])["mcpServers"]["dcroom-setup"]
        for name, bad, said in (
                ("no servers", {}, "codex/panel/mcp.json 的mcpServers 是空的或不是物件"),
                ("an empty list of servers", {"mcpServers": {}}, "codex/panel/mcp.json 的mcpServers 是空的或不是物件"),
                ("a file that is not shipped", {"mcpServers": {"dcroom-setup": dict(good, args=["/d", "/c", ".\\launch.cmd"])}},
                 "codex/panel/mcp.json 的伺服器 dcroom-setup 要啟動 .\\launch.cmd，外掛裡沒有這個檔"),
                ("the same, with the other slash", {"mcpServers": {"dcroom-setup": dict(good, args=["./panel/gone.cmd"])}},
                 "要啟動 ./panel/gone.cmd，外掛裡沒有這個檔"),
                ("no folder to start in", {"mcpServers": {"dcroom-setup": {k: v for k, v in good.items() if k != "cwd"}}},
                 "codex/panel/mcp.json 的伺服器 dcroom-setup 的 cwd 要是"),
                ("no program", {"mcpServers": {"dcroom-setup": {"args": good["args"], "cwd": "."}}},
                 "codex/panel/mcp.json 的伺服器 dcroom-setup 的 command 要是字串"),
                ("a server that is no object", {"mcpServers": {"dcroom-setup": ["cmd.exe"]}}, "的 command 要是字串")):
            with self.subTest(name):
                repo2 = FIX["tmp"] / "bad-mcp"
                shutil.rmtree(repo2, ignore_errors=True)
                copy_repo(repo2)
                (repo2 / "codex" / "panel" / "mcp.json").write_text(json.dumps(bad), "utf-8")
                self.assertEqual(len(build_plugins.missing_sources(repo=repo2)), 1)
                with self.assertRaises(build_plugins.CannotBuild) as caught:
                    build_plugins.build(FIX["tmp"] / "bad-out", repo=repo2, build_no=7)
                self.assertIn(said, str(caught.exception))
                self.assertFalse((FIX["tmp"] / "bad-out").exists())
        # What the stand-in starts, written with the other slash, is shipped all the same.
        other = {"mcpServers": {"dcroom-setup": dict(good, args=["/d", "/c", "./panel/launch.cmd"])}}
        self.assertEqual(build_plugins.mcp_problems(other, "codex"), [])
        self.assertEqual(build_plugins.mcp_problems(json.loads(PANEL["codex/panel/mcp.json"]), "codex"), [])

    @unittest.skipUnless((REPO / "codex" / "panel" / "mcp.json").is_file(), "the panel's own mcp.json is not written yet")
    def test_the_real_mcp_file_starts_only_what_the_build_ships(self):
        """The one place the Python tests look at the real file (everything else here is a stand-in):
        a server in it that starts a file FILES does not put in the plugin would ship a panel that
        never appears."""
        problems = [m for m in build_plugins.missing_sources(("codex",), REPO) if "codex/panel/mcp.json" in m]
        self.assertEqual(problems, [])
        data = json.loads((REPO / "codex" / "panel" / "mcp.json").read_text("utf-8"))
        self.assertEqual(build_plugins.mcp_problems(data, "codex"), [])
        self.assertTrue(data["mcpServers"], "at least one server")

    def test_the_script_swaps_the_panel_and_the_mcp_file_in(self):
        """tools/build_plugins.py and tools/make_sums.py, run inside a copy: never in this repository."""
        watched = [REPO / "tools" / "builds.json", REPO / "SHA256SUMS", REPO / "core" / "ai_room.py"]
        before = (build_plugins.tree_hash(REPO / "plugins"), [p.read_bytes() for p in watched])
        repo = copy_repo(FIX["tmp"] / "swap")
        self.assertNotEqual(repo.resolve(), REPO.resolve())
        codex = repo / "plugins" / "codex"
        (codex / "panel").mkdir()
        (codex / "panel" / "old.txt").write_bytes(b"left by an older build")
        (codex / "panel" / "server.mjs").write_bytes(b"stale")
        (codex / ".mcp.json").write_bytes(b"stale")
        hooks = (codex / "hooks" / "hooks.json").read_bytes()

        def tool(name, *args):
            r = subprocess.run([PY, "-B", str(repo / "tools" / name), *args], capture_output=True, text=True,
                               encoding="utf-8", cwd=repo, timeout=600, env=dict(os.environ, PYTHONIOENCODING="utf-8"))
            return r.returncode, r.stdout + r.stderr

        rc, said = tool("build_plugins.py")
        self.assertEqual(rc, 0, said)
        self.assertIn("兩個外掛都寫好了", said)
        for src, dest in IN_PLUGIN.items():
            self.assertEqual((codex / dest).read_bytes(), PANEL[src], dest)
        self.assertEqual(sorted(p.name for p in (codex / "panel").iterdir()), ["launch.cmd", "page.html", "server.mjs"],
                         "what an older build left is gone")
        self.assertEqual((codex / "hooks" / "hooks.json").read_bytes(), hooks, "the hand-written file stays")
        self.assertEqual(json.loads((codex / ".codex-plugin" / "plugin.json").read_text("utf-8"))["mcpServers"], "./.mcp.json")
        self.assertFalse((repo / "plugins" / "claude" / "panel").exists())
        self.assertFalse((repo / "plugins" / "claude" / ".mcp.json").exists())
        rc, said = tool("build_plugins.py", "--check")
        self.assertEqual(rc, 0, said)
        ledger, built = (repo / "tools" / "builds.json").read_bytes(), build_plugins.tree_hash(repo / "plugins")
        rc, said = tool("build_plugins.py")  # again: the same number, the same files
        self.assertEqual((rc, (repo / "tools" / "builds.json").read_bytes(), build_plugins.tree_hash(repo / "plugins")),
                         (0, ledger, built), said)
        rc, said = tool("make_sums.py")
        self.assertEqual(rc, 0, said)
        sums = dict(reversed(line.split("  ", 1)) for line in (repo / "SHA256SUMS").read_text("utf-8").splitlines())
        self.assertEqual(sums.get("manage.cmd"), hashlib.sha256((repo / "manage.cmd").read_bytes()).hexdigest().upper())
        for src, dest in IN_PLUGIN.items():
            digest = hashlib.sha256(PANEL[src]).hexdigest().upper()
            self.assertEqual((sums.get(src), sums.get(f"plugins/codex/{dest}")), (digest, digest), dest)
        # A source gone: said, and nothing is touched.
        (repo / "codex" / "panel" / "launch.cmd").unlink()
        rc, said = tool("build_plugins.py")
        self.assertEqual(rc, 1, said)
        self.assertIn("沒有建置：找不到 codex/panel/launch.cmd", said)
        self.assertEqual(((repo / "tools" / "builds.json").read_bytes(), build_plugins.tree_hash(repo / "plugins")), (ledger, built))
        rc, said = tool("build_plugins.py", "--check")
        self.assertEqual(rc, 1, said)
        self.assertIn("找不到 codex/panel/launch.cmd", said)
        self.assertEqual((build_plugins.tree_hash(REPO / "plugins"), [p.read_bytes() for p in watched]), before,
                         "this repository itself was not written")

    @unittest.skipUnless(os.name == "nt", "it is Windows that will not move a folder a program has a file open in")
    def test_a_swap_that_cannot_finish_leaves_everything_as_it_was(self):
        """The script, run inside a copy while a program has one file of plugins/ open: all of the new
        build goes in, or none of it; the build number and CORE_BUILD are written only once it is in."""
        repo = copy_repo(FIX["tmp"] / "held")
        codex = repo / "plugins" / "codex"
        (codex / "panel").mkdir()
        (codex / "panel" / "page.html").write_bytes(b"stale")
        kept = [repo / "tools" / "builds.json", repo / "core" / "ai_room.py", codex / "hooks" / "hooks.json"]

        def now():
            return (build_plugins.tree_hash(repo / "plugins"), [p.read_bytes() for p in kept],
                    sorted(p.name for p in (repo / "plugins").rglob("*") if p.name.endswith((".new", ".old"))))

        def tool(*args):
            r = subprocess.run([PY, "-B", str(repo / "tools" / "build_plugins.py"), *args], capture_output=True, text=True,
                               encoding="utf-8", cwd=repo, timeout=600, env=dict(os.environ, PYTHONIOENCODING="utf-8"))
            return r.returncode, r.stdout + r.stderr

        before = now()
        self.assertEqual(before[2], [])
        for held in ("plugins/codex/panel/page.html",  # the last folder but two of the last plugin: most are moved by then
                     "plugins/codex/hooks/hooks.json",  # the hand-written file: never lost
                     "plugins/claude/lib/ai_room.py"):
            with self.subTest(held):
                with open(repo / held, "rb"):
                    rc, said = tool()
                self.assertEqual(rc, 1, said)
                self.assertIn("沒有換上去，plugins/、建置號和 CORE_BUILD 都照舊", said)
                self.assertEqual(now(), before, "nothing of the new build is in, and nothing of the old one is gone")
        rc, said = tool()  # nothing holds a file now
        self.assertEqual(rc, 0, said)
        self.assertEqual((codex / "panel" / "page.html").read_bytes(), PANEL["codex/panel/page.html"])
        after = now()
        self.assertEqual((after[1][2], after[2]), (before[1][2], []), "the hand-written file as it was; nothing left beside")
        self.assertNotEqual(after[1][0], before[1][0], "the build number, written now")
        self.assertEqual(tool("--check")[0], 0)
        # A run that was killed between its two moves left <part>.old as the only copy, and a copy beside
        # another part: the next swap puts both right.
        live = FIX["tmp"] / "killed"
        shutil.copytree(repo / "plugins", live)
        (live / "codex" / "lib").rename(live / "codex" / "lib.old")
        shutil.copytree(live / "codex" / "skills", live / "codex" / "skills.new")
        self.assertEqual(build_plugins.swap_in(FIX["out"], live), [])
        self.assertEqual(build_plugins.differences(FIX["out"], live), [])
        # A part that will not move back either is said, not passed over.
        real = Path.rename

        def rename(path, target):
            if path.name == "lib" and Path(target).name == "lib.new":  # a step back of a part that was moved already
                raise PermissionError(13, "Access is denied")
            return real(path, target)
        with open(live / "claude" / "hooks" / "hooks.json", "rb"), unittest.mock.patch.object(Path, "rename", rename):
            with self.assertRaises(build_plugins.HalfSwapped) as caught:
                build_plugins.swap_in(FIX["out"], live)
        self.assertIn("not moved back", str(caught.exception))
        self.assertEqual(build_plugins.swap_in(FIX["out"], live), [], "the next run swaps all of it again")
        self.assertEqual(build_plugins.differences(FIX["out"], live), [])


# What every hook script starts with: the Codex plugin as built above, a Codex home of this test's own
# with the plugin in its cache, and a stand-in for the question to the Codex app (`asked`: the folders
# it was asked about; `replies`: what it says of a folder).
HOOKS = r'''
import sys, os, json
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import plugin_setup as ps, plugin_life as pl
project, here = Path(sys.argv[2]), Path.cwd()
pl.STATE.mkdir(parents=True)
home = pl.APP_HOME['codex']
root = home / 'plugins/cache/trial/discord-ai-room/2.0.2'
source = root / 'hooks/hooks.json'
pl.write_json(source, {})
pid = 'discord-ai-room@trial'
ps.WINDOWS = True
pl.record = lambda: {'sides': {'codex': {'root': str(root), 'app_home': str(home)}}}
pl.codex_desktop = lambda timeout: ['synthetic.exe']
pl.shutil.which = lambda *a: None
ps.status = lambda side, session=None: ps.answer(None, 'done', '', {'finished': True})
ps.room_status = lambda side: ps.answer(None, 'done', '', {'rows': [['a', 'b']]})
asked, replies = [], {}
real_query = ps.codex_hook_query
def hook(event, **more):
    return dict(dict(eventName=event, source='plugin', sourcePath=str(source), pluginId=pid,
                     enabled=True, currentHash='sha256:sample', trustStatus='trusted'), **more)
def query(exe, home_, cwd, timeout):
    asked.append(str(cwd))
    return {'data': [{'cwd': str(cwd), 'hooks': replies.get(str(cwd), []), 'errors': []}]}
ps.codex_hook_query = query
EVENTS = ['PostToolUse', 'Stop', 'Interrupt']
all_trusted = [hook('postToolUse'), hook('stop'), hook('interrupt')]
'''


@unittest.skipUnless(os.name == "nt", "the Codex hooks are looked at on Windows only; a project folder is a drive's path")
class Hooks(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="airoom-codex-panel-hooks-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.env = dict(os.environ, AI_ROOM_HOME=str(self.tmp / "room"), PYTHONIOENCODING="utf-8",
                        CLAUDE_CONFIG_DIR=str(self.tmp / "claude-home"), CLAUDE_HOME=str(self.tmp / "claude-home"),
                        CODEX_HOME=str(self.tmp / "codex-home"), APPDATA=str(self.tmp / "appdata"),
                        USERPROFILE=str(self.tmp / "home"), HOME=str(self.tmp / "home"),
                        LOCALAPPDATA=str(self.tmp / "localappdata"), TEMP=str(self.tmp / "temp"), TMP=str(self.tmp / "temp"))
        for name in ("CODEX_THREAD_ID", "AI_ROOM_HOOK"):
            self.env.pop(name, None)
        self.project, self.here = self.tmp / "project", self.tmp / "home"
        for folder in (self.tmp / "temp", self.project, self.here):
            folder.mkdir()
        self.lib = FIX["out"] / "codex" / "lib"

    def exercise(self, body):
        """The script, run where the panel's server runs its commands: in the home folder, not the project."""
        r = subprocess.run([PY, "-I", "-B", "-c", HOOKS + body + "\nprint(json.dumps('ok'))", str(self.lib), str(self.project)],
                           capture_output=True, text=True, encoding="utf-8", env=self.env, cwd=self.here, timeout=180)
        self.assertEqual(r.returncode, 0, r.stdout[-2000:] + r.stderr[-3000:])
        self.assertEqual(json.loads(r.stdout.strip().splitlines()[-1]), "ok")

    def command(self, *args):
        r = subprocess.run([PY, "-I", "-B", str(self.lib / "plugin_setup.py"), *args], capture_output=True, text=True,
                           encoding="utf-8", env=self.env, cwd=self.here, timeout=180)
        self.assertEqual(r.stderr, "", r.stderr)
        return r.returncode, json.loads(r.stdout.strip().splitlines()[-1])

    def test_the_project_given_is_asked_about_not_where_the_command_runs(self):
        self.exercise(r'''
replies[str(project)] = all_trusted
replies[str(here)] = []  # where the command runs, nothing of ours is loaded
for cmd in ('status', 'room-status'):
    asked.clear()
    out = ps.run([cmd, '--side', 'codex', '--project-dir', str(project)])
    f = out['facts']
    assert asked == [str(project)], (cmd, asked)
    assert f['codex_hooks'] == dict.fromkeys(EVENTS, 'trusted'), f
    assert f['codex_hooks_project'] == {'path': str(project), 'given': True, 'found': True, 'why': ''}, f
    rows = [[f'Codex 掛勾 {e}', '已信任'] for e in EVENTS]
    assert (f['rows'] == [['a', 'b']] + rows) if cmd == 'room-status' else (f['codex_hook_rows'] == rows), f
    assert out['say'] == '' and out['state'] == 'done'
''')

    def test_without_it_the_folder_the_command_runs_in_as_before(self):
        # As before: the same one question, the same codex_hooks and rows. Three facts are new there too
        # (the two parts apart, and which folder was looked at): the panel reads the trust from them.
        self.exercise(r'''
replies[str(here)] = all_trusted
replies[str(project)] = []
replies[str(home)] = all_trusted
for cmd in ('status', 'room-status'):
    asked.clear()
    out = ps.run([cmd, '--side', 'codex'])
    f = out['facts']
    assert asked == [str(here)], (cmd, asked)
    assert f['codex_hooks'] == dict.fromkeys(EVENTS, 'trusted'), f
    assert f['codex_hooks_project'] == {'path': str(here), 'given': False, 'found': True, 'why': ''}, f
# The call as it always was (two arguments), and what test_codex_desktop pins of its answer.
replies[str(here)] = []
asked.clear()
out = ps.with_codex_hooks('codex', ps.answer(None, 'done', '', {'finished': True}))
assert set(out['facts']['codex_hooks'].values()) == {'missing'} and out['say'] == ''
assert asked == [str(here)], 'one question, also when it lists none: no other folder is asked without the option'
assert set(out['facts']['codex_hooks_trust'].values()) == {'missing'}, out['facts']
assert len(out['facts']['codex_hook_rows']) == 3 and 'Stop' in out['facts']['codex_hook_rows'][1][0]
assert out['facts']['codex_hook_rows'][0] == ['Codex 掛勾 PostToolUse', ps.HOOK_WORDS['missing']]
out = ps.with_codex_hooks('codex', ps.answer(None, 'done', '', {'rows': []}))
assert len(out['facts']['rows']) == 3
n = len(asked)
ps.with_codex_hooks('claude', ps.answer(None, 'done', ''), str(project))
ps.with_codex_hooks('codex', ps.answer(None, 'blocked', ''), str(project))
assert len(asked) == n, 'the Claude side and a blocked answer ask nothing'
assert ps.codex_hook_states(home, root, here) == dict.fromkeys(EVENTS, 'missing')
''')

    def test_the_program_the_collector_found_is_asked_first(self):
        # Looking for the Codex App takes seconds on a busy computer; the collector has it written down.
        self.exercise(r'''
assert str(pl.STATE).startswith(str(pl.ROOM)) and 'airoom' in str(pl.ROOM), pl.ROOM  # a folder of this test's
known = pl.ROOM.parent / 'known-codex.exe'
known.write_bytes(b'')
used = []
def query2(exe, home_, cwd, timeout):
    used.append(str(exe))
    return query(exe, home_, cwd, timeout)
ps.codex_hook_query = query2
looked = []
pl.codex_desktop = lambda timeout: looked.append(timeout) or ['synthetic.exe']
replies[str(project)] = all_trusted
def states(note):
    used.clear(); looked.clear()
    if note is None:
        (pl.STATE / 'codex-app.json').unlink(missing_ok=True)
    else:
        pl.write_json(pl.STATE / 'codex-app.json', note)
    out = ps.run(['status', '--side', 'codex', '--project-dir', str(project)])
    return set(out['facts']['codex_hooks'].values())
assert states({'exe': str(known), 'runs': True}) == {'trusted'} and used == [str(known)] and looked == [], (used, looked)
for note in (None, {'exe': str(known), 'runs': False}, {'exe': str(known) + '.gone', 'runs': True}, ['x'], {'exe': 5, 'runs': True}):
    assert states(note) == {'trusted'} and used == ['synthetic.exe'] and len(looked) == 1, (note, used, looked)
# It no longer answers (the App was updated under it): the App is looked for as before.
def query3(exe, home_, cwd, timeout):
    used.append(str(exe))
    if str(exe) == str(known):
        raise OSError('gone')
    return query(exe, home_, cwd, timeout)
ps.codex_hook_query = query3
assert states({'exe': str(known), 'runs': True}) == {'trusted'} and used == [str(known), 'synthetic.exe'], used
''')

    def test_a_folder_that_cannot_be_looked_at_is_unknown_never_another_in_its_place(self):
        self.exercise(r'''
replies[str(here)] = all_trusted  # what the folder the command runs in would say
(project / 'a-file.txt').write_text('x', 'utf-8')
cases = [str(project / 'gone'), str(project / 'a-file.txt'), 'relative/folder', '', '\\\\server\\share\\project', '/project']
for given in cases:
    for cmd in ('status', 'room-status'):
        out = ps.run([cmd, '--side', 'codex', '--project-dir', given])
        f = out['facts']
        assert asked == [], (given, asked)
        assert f['codex_hooks'] == dict.fromkeys(EVENTS, 'unknown'), (given, f)
        assert f['codex_hooks_enabled'] == f['codex_hooks_trust'] == dict.fromkeys(EVENTS, 'unknown'), (given, f)
        where = f['codex_hooks_project']
        assert where['given'] is True and where['found'] is False and where['why'], (given, where)
        assert where['path'] == str(Path(given)), (given, where)
        rows = f['rows'][1:] if cmd == 'room-status' else f['codex_hook_rows']
        assert rows == [[f'Codex 掛勾 {e}', ps.HOOK_WORDS['unknown']] for e in EVENTS], rows
# The question itself failing, for a folder that is there: unknown too, and only that folder was asked.
def fails(exe, home_, cwd, timeout):
    asked.append(str(cwd))
    raise TimeoutError
ps.codex_hook_query = fails
out = ps.run(['status', '--side', 'codex', '--project-dir', str(project)])
assert asked == [str(project)] and set(out['facts']['codex_hooks'].values()) == {'unknown'}
assert out['facts']['codex_hooks_project']['found'] is True
''')

    def test_a_question_that_fails_says_why(self):
        # `found` is the folder alone; why Codex could not be asked, or its answer not read, is in `why`.
        self.exercise(r'''
def look(**more):
    asked.clear()
    out = ps.run(['status', '--side', 'codex', '--project-dir', str(project)])
    f = out['facts']
    assert set(f['codex_hooks_enabled'].values()) == set(f['codex_hooks_trust'].values()) == {'unknown'}, f
    where = f['codex_hooks_project']
    assert where['given'] is True and where['found'] is True and where['path'] == str(project), where
    return where['why']
def raises(exc):
    def query(exe, home_, cwd, timeout):
        asked.append(str(cwd))
        raise exc
    return query
ps.codex_hook_query = raises(TimeoutError())
assert look() == 'Codex could not be asked: TimeoutError', look()
ps.codex_hook_query = raises(ValueError('closed'))
assert look() == 'Codex could not be asked: ValueError: closed', look()
# Codex started and never answered: that is "too slow" as well, not an empty word of ours.
popen = ps.subprocess.Popen
ps.subprocess.Popen = lambda argv, **kw: popen([sys.executable, '-I', '-c', 'import sys; sys.stdin.read()'], **kw)
ps.codex_hook_query = lambda exe, home_, cwd, timeout: real_query(exe, home_, cwd, 0.5)
assert look() == 'Codex could not be asked: TimeoutError', look()
ps.subprocess.Popen = popen
ps.codex_hook_query = raises(NotADirectoryError(20, 'The directory name is invalid'))
assert 'NotADirectoryError' in look() and 'The directory name is invalid' in look()
ps.codex_hook_query = lambda exe, home_, cwd, timeout: {'data': [{'cwd': str(cwd), 'hooks': [], 'errors': ['oops']}]}
assert look() == "Codex's answer about this folder could not be read", look()
ps.codex_hook_query = lambda exe, home_, cwd, timeout: {'data': [{'cwd': str(cwd), 'hooks': []}] * 2}
assert look() == "Codex's answer about this folder could not be read", look()
ps.codex_hook_query = query
pl.codex_desktop = lambda timeout: []
assert look() == 'no Codex program was found to ask' and asked == [], look()
# Looking for it took all the time it had (a full computer): said so, not taken for "there is none".
import time
find, ps.HOOK_FIND = ps.HOOK_FIND, 0.05
pl.codex_desktop = lambda timeout: (time.sleep(timeout + 0.02), [])[1]
assert look() == ps.HOOK_SLOW and asked == [], look()
ps.HOOK_FIND = find
pl.codex_desktop = lambda timeout: ['synthetic.exe']
source.unlink()
# The recorded folder's hooks.json is gone (the plugin was swapped for another version, whose first hook has
# not run yet, so the record still names the old folder): the app is asked all the same, as it may be loading
# the hooks from the new version's folder. Here it lists the file that is gone: unknown, with the cause.
assert look() == "the plugin's hooks/hooks.json is not there", look()
assert asked and set(asked) <= {str(project), str(home)}, asked
pl.write_json(source, {})
pl.record = lambda: {'sides': {'codex': {'root': str(home / 'elsewhere'), 'app_home': str(home)}}}
assert look() == "the plugin is not in Codex's plugin cache" and asked == [], look()
pl.record = lambda: {'sides': {'codex': {'root': str(root), 'app_home': str(home)}}}
# Read: no cause, as the tests above pin it.
replies[str(project)] = all_trusted
out = ps.run(['status', '--side', 'codex', '--project-dir', str(project)])
assert out['facts']['codex_hooks_project'] == {'path': str(project), 'given': True, 'found': True, 'why': ''}, out['facts']
# What asks only for the states is as it was.
ps.codex_hook_query = raises(TimeoutError())
assert ps.codex_hook_states(home, root, project) == dict.fromkeys(EVENTS, 'unknown')
assert ps.codex_hook_details(home, root, project) == dict.fromkeys(EVENTS, {'enabled': 'unknown', 'trust': 'unknown'})
''')

    def test_a_folder_windows_will_not_start_a_program_in_is_asked_about_all_the_same(self):
        # A project folder whose path is 259 characters or longer is a folder (--project-dir takes it),
        # but Windows starts no program in it. The request names the folder, so the app is started where
        # this command runs instead, and the hooks are read. The refusal is a stand-in (as Windows makes it).
        self.exercise(r'''
import io
from unittest.mock import Mock, patch
class Input(io.BytesIO):
    def close(self):
        self.sent = [json.loads(x) for x in self.getvalue().splitlines()]
ps.codex_hook_query = real_query
started = []
def popen(argv, **kw):
    started.append(kw.get('cwd'))
    if kw.get('cwd') is not None:
        raise NotADirectoryError(20, 'The directory name is invalid', str(kw['cwd']), 267)
    answer = {'id': 2, 'result': {'data': [{'cwd': str(project), 'hooks': all_trusted, 'errors': []}]}}
    return Mock(stdin=Input(), stdout=io.BytesIO(b'{"id":1,"result":{}}\n' + json.dumps(answer).encode() + b'\n'))
with patch('subprocess.Popen', side_effect=popen):
    f = ps.run(['status', '--side', 'codex', '--project-dir', str(project)])['facts']
assert started == [project, None], started  # in the folder first, as it always was; then where this runs
assert f['codex_hooks'] == dict.fromkeys(EVENTS, 'trusted'), f
assert f['codex_hooks_enabled'] == dict.fromkeys(EVENTS, 'yes'), f
assert f['codex_hooks_project'] == {'path': str(project), 'given': True, 'found': True, 'why': ''}, f
# A folder it can be started in: once, there.
del started[:]
def popen_ok(argv, **kw):
    started.append(kw.get('cwd'))
    answer = {'id': 2, 'result': {'data': [{'cwd': str(project), 'hooks': all_trusted, 'errors': []}]}}
    return Mock(stdin=Input(), stdout=io.BytesIO(b'{"id":1,"result":{}}\n' + json.dumps(answer).encode() + b'\n'))
with patch('subprocess.Popen', side_effect=popen_ok):
    assert ps.codex_hook_query('synthetic.exe', home, project, 5)['data'][0]['hooks'] == all_trusted
assert started == [project], started
# A program that cannot be started anywhere: raised as it was, and said as the cause.
def popen_no(argv, **kw):
    raise FileNotFoundError(2, 'The system cannot find the file specified')
with patch('subprocess.Popen', side_effect=popen_no):
    f = ps.run(['status', '--side', 'codex', '--project-dir', str(project)])['facts']
assert set(f['codex_hooks'].values()) == {'unknown'} and 'FileNotFoundError' in f['codex_hooks_project']['why'], f
''')

    def test_switched_on_for_this_project_and_trusted_are_said_apart(self):
        self.exercise(r'''
# One trust record for every project; each project switches the hooks on and off for itself. As the
# real Codex answers (0.180, 12-25): a project that switched hooks (or the plugin) off lists none of
# them, while a folder that did not lists them with their trust.
mixed = [hook('postToolUse'), hook('stop', trustStatus='untrusted'), hook('interrupt', trustStatus='modified')]
replies[str(project)] = []
replies[str(here)] = replies[str(home)] = mixed
f = ps.run(['status', '--side', 'codex', '--project-dir', str(project)])['facts']
assert asked == [str(project), str(home)], asked  # the trust, asked once more where it is kept for every project
assert f['codex_hooks_trust'] == {'PostToolUse': 'trusted', 'Stop': 'untrusted', 'Interrupt': 'modified'}, f
assert f['codex_hooks_enabled'] == dict.fromkeys(EVENTS, 'missing'), f  # never taken from the other folder
assert f['codex_hooks'] == dict.fromkeys(EVENTS, 'missing'), f  # the one word, as it always said
assert f['codex_hooks_project'] == {'path': str(project), 'given': True, 'found': True, 'why': ''}, f
del asked[:]
g = ps.run(['status', '--side', 'codex'])['facts']
assert asked == [str(here)], asked
assert g['codex_hooks_enabled'] == dict.fromkeys(EVENTS, 'yes'), g
assert g['codex_hooks_trust'] == f['codex_hooks_trust'], 'the same trust in both projects'
assert g['codex_hooks'] == {'PostToolUse': 'trusted', 'Stop': 'untrusted', 'Interrupt': 'modified'}, g
# Listed nowhere (the plugin has no such hooks, or the user switched hooks off for every project): missing.
replies[str(home)] = []
del asked[:]
f = ps.run(['status', '--side', 'codex', '--project-dir', str(project)])['facts']
assert asked == [str(project), str(home)], asked
assert f['codex_hooks_trust'] == f['codex_hooks_enabled'] == dict.fromkeys(EVENTS, 'missing'), f
# The second question not answered: the trust is not known, and it is said why; never "missing".
def second_fails(exe, home_, cwd, timeout):
    asked.append(str(cwd))
    if str(cwd) == str(home):
        raise TimeoutError
    return {'data': [{'cwd': str(cwd), 'hooks': [], 'errors': []}]}
ps.codex_hook_query = second_fails
del asked[:]
f = ps.run(['status', '--side', 'codex', '--project-dir', str(project)])['facts']
assert asked == [str(project), str(home)], asked
assert f['codex_hooks_trust'] == dict.fromkeys(EVENTS, 'unknown'), f
assert f['codex_hooks_enabled'] == dict.fromkeys(EVENTS, 'missing'), f
assert f['codex_hooks_project']['found'] is True and 'their trust could not be asked: TimeoutError' in f['codex_hooks_project']['why'], f
ps.codex_hook_query = query
# A project that lists them is asked about alone, whatever it says of them.
replies[str(project)] = [hook('postToolUse'), hook('stop', pluginId=pid + '2'), hook('interrupt')]
replies[str(home)] = mixed
del asked[:]
f = ps.run(['status', '--side', 'codex', '--project-dir', str(project)])['facts']
assert asked == [str(project)], asked
assert f['codex_hooks_trust'] == {'PostToolUse': 'trusted', 'Stop': 'missing', 'Interrupt': 'trusted'}, f
# The one switch of a single hook is the user's own: it shows the same in every folder, with its trust.
off = [hook('postToolUse', enabled=False), hook('stop', trustStatus='untrusted'), hook('interrupt', enabled=False, trustStatus='modified')]
replies[str(project)] = replies[str(here)] = off
del asked[:]
f = ps.run(['status', '--side', 'codex', '--project-dir', str(project)])['facts']
assert asked == [str(project)], asked
assert f['codex_hooks'] == {'PostToolUse': 'disabled', 'Stop': 'untrusted', 'Interrupt': 'disabled'}, f  # as it always said
assert f['codex_hooks_enabled'] == {'PostToolUse': 'no', 'Stop': 'yes', 'Interrupt': 'no'}, f
assert f['codex_hooks_trust'] == {'PostToolUse': 'trusted', 'Stop': 'untrusted', 'Interrupt': 'modified'}, f
g = ps.run(['status', '--side', 'codex'])['facts']
assert (g['codex_hooks'], g['codex_hooks_enabled'], g['codex_hooks_trust']) == (f['codex_hooks'], f['codex_hooks_enabled'], f['codex_hooks_trust']), g

# Each part on its own, and the one word made of the two is what hook_states always gave.
def both(*hooks):
    reply = {'data': [{'cwd': str(here), 'hooks': list(hooks), 'errors': []}]}
    details, states = ps.hook_details(reply, here, pid, source), ps.hook_states(reply, here, pid, source)
    assert states == {e: ps.hook_word(d) for e, d in details.items()}
    return details['Stop'], states['Stop']
table = [
    ([hook('stop')], {'enabled': 'yes', 'trust': 'trusted'}, 'trusted'),
    ([hook('stop', trustStatus='untrusted')], {'enabled': 'yes', 'trust': 'untrusted'}, 'untrusted'),
    ([hook('stop', trustStatus='modified')], {'enabled': 'yes', 'trust': 'modified'}, 'modified'),
    ([hook('stop', enabled=False)], {'enabled': 'no', 'trust': 'trusted'}, 'disabled'),
    ([hook('stop', enabled=False, trustStatus='untrusted')], {'enabled': 'no', 'trust': 'untrusted'}, 'disabled'),
    ([hook('stop', enabled=False, currentHash=None)], {'enabled': 'no', 'trust': 'unknown'}, 'disabled'),
    ([hook('stop', enabled=None)], {'enabled': 'unknown', 'trust': 'trusted'}, 'unknown'),
    ([hook('stop', currentHash=None)], {'enabled': 'yes', 'trust': 'unknown'}, 'unknown'),
    ([hook('stop', trustStatus='unexpected')], {'enabled': 'yes', 'trust': 'unknown'}, 'unknown'),
    ([hook('stop', pluginId=pid + '2')], {'enabled': 'missing', 'trust': 'missing'}, 'missing'),
    ([hook('stop', sourcePath=str(root / 'old.json'))], {'enabled': 'unknown', 'trust': 'unknown'}, 'unknown'),
    ([hook('stop'), hook('stop')], {'enabled': 'unknown', 'trust': 'unknown'}, 'unknown'),
]
for hooks, detail, word in table:
    assert both(*hooks) == (detail, word), (hooks, both(*hooks))
assert ps.hook_details({'data': [{'cwd': str(home), 'hooks': []}]}, here, pid, source) is None
assert ps.hook_details({'data': [{'cwd': str(here), 'hooks': [], 'errors': ['oops']}]}, here, pid, source) is None
assert ps.hook_states({'data': 'no list'}, here, pid, source) is None
''')

    def test_the_option_is_taken_by_the_two_commands_that_say_the_hooks(self):
        for cmd in ("status", "room-status"):
            with self.subTest(cmd):
                code, out = self.command(cmd, "--side", "codex", "--project-dir", str(self.project))
                self.assertNotEqual(code, 2, out)
                self.assertNotIn("usage", out["facts"])
                self.assertNotIn("error", out["facts"])
        code, out = self.command("check", "--step", "1", "--side", "codex", "--project-dir", str(self.project))
        self.assertEqual((code, out["facts"].get("usage")), (2, True), "a command that says no hooks does not take it")


# Every text that sends the owner back to where setup is run from, or says where a question will come
# (plugin_setup.back_to): first as the program writes it, which is what the Claude side says and what
# the Codex side says when its panel runs the command; then what the Codex side says without the
# variable, as it always did. {} stands for what the program fills in; {label} is the program's own.
SENTENCES = [
    # the token window: the token kept
    ("回到設定面板繼續。",
     "回到 Codex 對話繼續。"),
    # the token window: kept, only its record not written
    ("金鑰是對的，只有設定面板的紀錄寫不進去（檔案被別的程式占著）；回到設定面板按「再查一次」，它會照存好的金鑰補上。",
     "金鑰是對的，只有 Codex 對話的紀錄寫不進去（檔案被別的程式占著）；回到 Codex 對話按「再查一次」，它會照存好的金鑰補上。"),
    # the token window: written, but read back as another token
    ("讀回不符：金鑰寫進去了，可是讀回來的不是剛才這把（金鑰檔同時被別的程式換掉了），所以不能說已經存好。"
     "回到設定面板看第 4 步：它會照現在的金鑰檔重新檢查（「再查一次」）；不對就再開一次金鑰視窗。",
     "讀回不符：金鑰寫進去了，可是讀回來的不是剛才這把（金鑰檔同時被別的程式換掉了），所以不能說已經存好。"
     "回到 Codex 對話看第 4 步：它會照現在的金鑰檔重新檢查（「再查一次」）；不對就再開一次金鑰視窗。"),
    # the token window: its 15 minutes are up
    ("回到設定面板可以再開一次。",
     "回到 Codex 對話可以再開一次。"),
    # the token window: this side is not installed (any more)
    ("回到設定面板看看。",
     "回到 Codex 對話看看。"),
    # the token window: the box or the console broke (the same text in four places)
    ("金鑰視窗出錯了，金鑰沒有存。（{}）回設定面板再開一次。",
     "金鑰視窗出錯了，金鑰沒有存。（{}）回 Codex 對話再開一次。"),
    # the token window: the program itself broke
    ("金鑰視窗出錯了，金鑰沒有存。（{}）關掉這個視窗，回設定面板再開一次。",
     "金鑰視窗出錯了，金鑰沒有存。（{}）關掉這個視窗，回 Codex 對話再開一次。"),
    # step 6: the message setup posts in #ai-room
    ("[設定]→[JJ]：這是 Discord AI 討論室的私人頻道，只有你和機器人看得到。請在這個頻道打 !我 送出，設定面板會問你那是不是你。",
     "[設定]→[JJ]：這是 Discord AI 討論室的私人頻道，只有你和機器人看得到。請在這個頻道打 !我 送出，Codex 對話會問你那是不是你。"),
    # step 6: what the step says while nobody has typed !我
    ("到 Discord 的 #ai-room 頻道（{}），打 !我 送出。設定面板會問你那是不是你。",
     "到 Discord 的 #ai-room 頻道（{}），打 !我 送出。Codex 對話會問你那是不是你。"),
    # step 8: the wake test setup posts in Discord
    ("[設定]→[{label}]：這是設定面板送的叫醒測試。你被叫醒了，就表示 Discord 叫得到你。不用回覆。",
     "[設定]→[{label}]：這是 Codex 對話送的叫醒測試。你被叫醒了，就表示 Discord 叫得到你。不用回覆。"),
]

# What every front script starts with: the Codex plugin as built above, the table on its input, and
# `want`: what the Codex side must say of each text in the environment this script was started with.
FRONT = r'''
import sys, os, json, ast, threading, time
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import plugin_setup as ps, plugin_life as pl
sys.stdin.reconfigure(encoding='utf-8')
rows = json.loads(sys.stdin.read())
panel = os.environ.get('AI_ROOM_SETUP_FRONT') == 'panel'
want = {written: (written if panel else guide) for written, guide in rows}
WINDOW_BROKE, PROGRAM_BROKE, NOTICE, STEP6, WAKE = [written for written, guide in rows[5:]]
ps.WINDOWS = True
'''

# Each text, by the function they all go through and by the code that says it.
FRONT_CHECKS = r'''
assert panel is (sys.argv[2] == 'panel'), (panel, sys.argv[2])
for written, guide in rows:
    assert ps.back_to(written, 'claude') == written, written  # the Claude side: as written, whatever the variable
    assert ps.back_to(written, 'codex') == want[written], (written, ps.back_to(written, 'codex'))
    assert ('設定面板' in want[written], 'Codex 對話' in want[written]) == (panel, not panel), want[written]

# The table is every text the program sends through back_to: each call of it in the program's source.
def written_at(node):
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name):
        return getattr(ps, node.id)
    assert isinstance(node, ast.JoinedStr), ast.dump(node)
    return ''.join(p.value if isinstance(p, ast.Constant) else
                   ps.PROBLEMS['error'] if ast.unparse(p.value) == "PROBLEMS['error']" else '{}' for p in node.values)
calls = [n for n in ast.walk(ast.parse(Path(ps.__file__).read_text('utf-8')))
         if isinstance(n, ast.Call) and getattr(n.func, 'id', None) == 'back_to']
assert sorted({written_at(n.args[0]) for n in calls}) == sorted(want), sorted({written_at(n.args[0]) for n in calls})

# The token window, by its own code: kept, kept with its record not written, read back as another.
ps.CLOSE_AFTER_OK = 0
told = []
ps.tell = told.append
ps.token_shape = lambda token: None
ps.ask_discord = lambda token: ([], {'name': 'Bot', 'bot_id': '140000000000000001'})
ps.note_window = lambda *a, **k: True
ps.close_window = lambda *a, **k: None
kept, closing = '好了：機器人「Bot」（ID 140000000000000001）的金鑰檢查過、加密存好了。', '這個視窗 0 秒後自己關掉。'
for outcome, code, written in ((None, ps.KEPT, rows[0][0]), (ps.UNRECORDED, ps.KEPT_UNRECORDED, ps.UNRECORDED_SAY),
                               (ps.READBACK, ps.READ_BACK_OTHER, ps.READBACK_SAY)):
    ps.keep_token = lambda *a, outcome=outcome: outcome
    got = ps.TokenCheck('codex', 0, threading.Lock()).give('pasted', say=lambda text: None)
    assert got == (code, ('' if outcome == ps.READBACK else kept) + want[written] + closing), got
    assert ps.TokenCheck('claude', 0, threading.Lock()).give('pasted', say=lambda text: None)[1].count('設定面板') >= 1
# This side not installed (any more) when the window opens.
ps.note_window = lambda *a, **k: False
assert ps._token_prompt('codex') == 1
assert told == [ps.PROBLEMS['removed'] + want[rows[4][0]]], told
# The window program itself breaking: only the kind of error is shown.
def breaks(side):
    raise RuntimeError('what was pasted is never shown')
ps.token_prompt = breaks
assert ps.window_main(['token-prompt', '--side', 'codex']) == 1
assert told[-1] == want[PROGRAM_BROKE].replace('{}', 'RuntimeError'), told

# Step 6: the message posted in #ai-room, and what the step says while nobody has typed !我.
assert ps.NOTICE == NOTICE and ps.notice_text('a1b2c3', 'codex') == want[NOTICE] + '（設定編號 a1b2c3）'
assert ps.notice_text('a1b2c3') == NOTICE + '（設定編號 a1b2c3）'
link = 'https://discord.com/channels/100000000000000001/100000000000000002'
ps.load_progress = lambda side: {'channel': '100000000000000002', 'roster': '100000000000000003', 'notice': '100000000000000004'}
ps.step6_facts = lambda side, progress: {'side': side, 'guild': '100000000000000001'}
ps.with_shared = lambda progress, guild: progress
ps.step6_ready = lambda side, progress: ({'side': side, '_token': 'x', 'channel_link': link}, None)
ps.first_claim = lambda token, channel, notice: (None, 0)
out = ps.check_step6('codex')
assert (out['state'], out['say']) == ('waiting', want[STEP6].replace('{}', link)), out
assert ps.check_step6('claude')['say'] == STEP6.replace('{}', link)

# Step 8: the wake test, as check_step8 makes it.
assert ps.WAKE_TEXT == WAKE
sent = ps.back_to(ps.WAKE_TEXT, 'codex').format(label='Codex-a')
assert sent.startswith('[設定]→[Codex-a]：這是' + ('設定面板' if panel else ' Codex 對話') + '送的叫醒測試。'), sent

# The window and step 8's background check are started with this command's own environment: nothing
# takes the variable away from them, so they say what the command that started them says.
started = []
class Child:
    pid = 1
ps.spawn = lambda argv, **kw: started.append((argv, kw)) or Child()
ps.launch('codex', None)
ps.start_detached(ps.watch_argv('codex'))
assert [argv[4:] for argv, kw in started] == [['token-prompt', '--side', 'codex'], ['check', '--step', '8', '--side', 'codex', '--watching']], started
assert not any('env' in kw for argv, kw in started), started
'''

# The window's 15 minutes being up: the window ends its own process, so this one is run apart.
FRONT_TIME_UP = r'''
ps.WINDOW_LIFE = 0.2
ps.note_window = lambda *a, **k: True
ps.close_window = lambda *a, **k: None
ps.ask_until_kept = lambda check: time.sleep(60)
ps.tell = lambda text: print(json.dumps([text, '\n' + ps.PROBLEMS['timeout'] + want[rows[3][0]]]), flush=True)
ps._token_prompt('codex')
'''


class Front(unittest.TestCase):
    """AI_ROOM_SETUP_FRONT, as the panel's server sets it on every command it runs."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="airoom-codex-panel-front-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.env = dict(os.environ, AI_ROOM_HOME=str(self.tmp / "room"),
                        CLAUDE_CONFIG_DIR=str(self.tmp / "claude-home"), CLAUDE_HOME=str(self.tmp / "claude-home"),
                        CODEX_HOME=str(self.tmp / "codex-home"), APPDATA=str(self.tmp / "appdata"),
                        USERPROFILE=str(self.tmp / "home"), HOME=str(self.tmp / "home"),
                        LOCALAPPDATA=str(self.tmp / "localappdata"), TEMP=str(self.tmp / "temp"), TMP=str(self.tmp / "temp"))
        for name in ("CODEX_THREAD_ID", "AI_ROOM_HOOK", "AI_ROOM_SETUP_FRONT"):
            self.env.pop(name, None)
        for folder in (self.tmp / "temp", self.tmp / "home"):
            folder.mkdir()
        self.lib = FIX["out"] / "codex" / "lib"

    def script(self, body, front):
        """The script, in an environment with the variable set to `front` (None: not there at all)."""
        env = self.env if front is None else dict(self.env, AI_ROOM_SETUP_FRONT=front)
        return subprocess.run([PY, "-I", "-B", "-c", FRONT + body, str(self.lib), str(front)],
                              input=json.dumps(SENTENCES), capture_output=True, text=True, encoding="utf-8", env=env,
                              cwd=self.tmp / "home", timeout=180)

    def passes(self, front):
        r = self.script(FRONT_CHECKS + "\nprint(json.dumps('ok'))", front)
        self.assertEqual(r.returncode, 0, r.stdout[-2000:] + r.stderr[-3000:])
        self.assertEqual(json.loads(r.stdout.strip().splitlines()[-1]), "ok")

    def test_the_table_says_each_text_both_ways(self):
        self.assertEqual(len(SENTENCES), len({written for written, guide in SENTENCES}))
        for written, guide in SENTENCES:
            with self.subTest(written):
                self.assertIn("設定面板", written)
                self.assertNotIn("面板", guide, "no panel in what Codex's guide says")
                self.assertEqual(guide.replace(" Codex 對話", "設定面板").replace("Codex 對話", "設定面板"), written,
                                 "the two differ in the place alone")

    def test_without_the_variable_the_codex_side_says_the_conversation_as_before(self):
        self.passes(None)

    def test_with_the_variable_the_codex_side_says_the_panel_as_the_claude_side_does(self):
        self.passes("panel")

    def test_only_exactly_panel_counts(self):
        for front in ("", "Panel", "PANEL", "panel ", " panel", "panels", "1", "true", "text"):
            with self.subTest(front):
                self.passes(front)

    def test_the_window_whose_time_is_up_says_it_too(self):
        for front in (None, "panel", "Panel"):
            with self.subTest(front):
                r = self.script(FRONT_TIME_UP, front)
                self.assertEqual(r.returncode, 1, r.stdout[-2000:] + r.stderr[-3000:])  # how the window ends then
                told, wanted = json.loads(r.stdout.strip().splitlines()[-1])
                self.assertEqual(told, wanted)
                self.assertIn("回到設定面板可以再開一次。" if front == "panel" else "回到 Codex 對話可以再開一次。", told)


if __name__ == "__main__":
    unittest.main()
