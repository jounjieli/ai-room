"""D2: the always-on helper on either side, and the four commands both sides pick from a menu.

The acceptance list of the review (12-10): the helper moved both ways, turned on with only Codex
installed, turned off while both sides keep collecting, a failed move going back (and pausing the
removal that asked for it), and after a move the owner's slash command (answered by the other side's
Bot) still reaching the original Claude conversation. Also: the status read from the real thing (the
lock held, a recent heartbeat), what belongs to which side when one is removed, the helper program
leaving and handing collecting back, the Codex collector starting it, and exactly four command
names on each side that clash with nothing else.

Offline: temporary shared folders, both plugins built into a temporary folder, a fake Discord
(commands per Bot, the server, its roles) and stand-ins for the helper and the collectors (threads
holding the very locks the programs hold). Nothing real is started; no window.

    python -m unittest tests.test_dcroom -v
"""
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

PY = sys.executable
GUILD, CHANNEL, ROSTER, OWNER = "100000000000000001", "200000000000000001", "200000000000000002", "300000000000000001"
BOTS = {"claude": "140000000000000001", "codex": "140000000000000002"}
FOUR = {"dcroom-setup", "dcroom-status", "dcroom-manager", "dcroom-remove"}

# A fake Discord and stand-ins for the programs, run inside one Python with a plugin's lib first on
# the path. The helper stand-in does what the helper does that setup looks at: it takes manager.lock,
# writes its note, registers its commands with its side's Bot and writes them down, writes its
# heartbeat, ends when config.json no longer names its side, and on the Claude side holds the
# collector's lock while it runs and hands collecting back when it ends. plan["fail"]: the side whose
# helper never connects; plan["real"]: the sides whose stand-in registers with the helper's own
# register() (plan["budget"]: its REGISTER_PATIENCE), connecting whether or not that succeeded.
PRELUDE = r'''
import sys, json, os, time, threading
sys.path.insert(0, sys.argv[1])
import plugin_setup as ps, plugin_life as pl, ai_room as core
plan = json.loads(sys.stdin.read() or "{}")
G, CH, BOTS = plan["guild"], plan["channel"], plan["bots"]
TOKENS = {"claude": "tok-claude", "codex": "tok-codex"}
cmds = {app: dict(plan.get("cmds", {}).get(app, {})) for app in BOTS.values()}
calls, starts, kept, errors = [], [], [], []
stop = threading.Event()
nid = [900000000000000000]
ROLE = {"claude": "500000000000000001", "codex": "500000000000000002"}

# plan["fails"]: Discord refusing some calls about a Bot's commands, each {side, method, nth, times,
# code, retry}: from that side's nth such call on, `times` calls get `code` (429 with retry_after
# `retry`, or another status); fails.clear() is Discord back to normal.
fails = [dict(f, seen=0) for f in plan.get("fails", [])]
counted, refused = {}, []

def trouble(side, method, path):
    counted[(side, method)] = n = counted.get((side, method), 0) + 1
    for f in fails:
        if (f["side"], f["method"]) == (side, method) and n >= f.get("nth", 1) and f["seen"] < f.get("times", 1):
            f["seen"] += 1
            refused.append([side, method, path, f.get("code", 429)])
            if f.get("code", 429) == 429:
                raise core.RateLimited(float(f.get("retry", 1)))
            raise RuntimeError('Discord %d: {"message": "Service Unavailable", "code": 0}' % f["code"])

def disc(token, method, path, body=None):
    side = next(s for s, t in TOKENS.items() if t == token)
    app = BOTS[side]
    calls.append([side, method, path])
    base = "/applications/%s/guilds/%s/commands" % (app, G)
    if path.split("?")[0] == base or path.startswith(base + "/"):
        trouble(side, method, path)
    if path.split("?")[0] == base and method == "GET":
        return [{"id": i, "name": n, "type": 1} for i, n in cmds[app].items()]
    if path == base and method == "POST":  # one command: made, or the one of that name replaced (its id kept)
        cid = next((i for i, n in cmds[app].items() if n == body["name"]), None)
        if cid is None:
            nid[0] += 1
            cid = str(nid[0])
        cmds[app][cid] = body["name"]
        return dict(body, id=cid, application_id=app, guild_id=G, version="1")
    if path.startswith(base + "/") and method == "DELETE":
        cid = path.rsplit("/", 1)[1]
        if cid not in cmds[app]:
            raise RuntimeError('Discord 404: {"message": "Unknown application command", "code": 10063}')
        del cmds[app][cid]
        return None
    if path == "/guilds/" + G:
        return {"id": G, "owner_id": "1", "name": "srv"}
    if path == "/guilds/%s/members/%s" % (G, app):
        return {"roles": [ROLE[side]]}
    if path == "/guilds/%s/roles" % G:
        perm = plan.get("perm", {})
        return [{"id": G, "permissions": "0", "position": 0}] + [
            {"id": ROLE[s], "permissions": str(perm.get(s, 8)), "position": 5} for s in BOTS] + [
            {"id": r, "name": n, "permissions": "0", "position": p} for r, n, p in plan.get("tags", [])]
    if path == "/channels/" + CH:
        return {"id": CH, "guild_id": G}
    raise RuntimeError('Discord 404: {"message": "x", "code": 0}')

core.api = lambda tok, m, p, body=None, files=None: disc(tok, m, p, body)
pl.discord_call = lambda side, tok, m, p, body=None: disc(tok, m, p, body)
pl.side_token = lambda side: TOKENS[side]
ps.HELPER_LEAVE, ps.HELPER_ONLINE = 8.0, float(plan.get("online", 6.0))

def take(name, wait=20):
    end = time.time() + wait
    while time.time() < end:
        lock = core.try_lock(pl.STATE / name)
        if lock is not None:
            return lock
        time.sleep(0.05)
    return None

def collector(side):
    if plan.get("quiet") == side:
        return  # a removal of that side is tested: nothing of it keeps running
    def run():
        lock = take("receiver-%s.lock" % side)
        if lock is not None:
            kept.append(lock)
    threading.Thread(target=run, daemon=True).start()

def helper(side):
    def run():
        lock = take("manager.lock")
        if lock is None:
            return
        # its note at once, not yet connected (main(): before it registers)
        core.write_json(pl.STATE / "manager.json", {"side": side, "pid": os.getpid(), "beat": None})
        recv = take("receiver-claude.lock", 3) if side == "claude" else None
        try:
            if side in plan.get("real", ()):  # the helper's own register(), as its main() runs it
                import ai_room_manager as m
                m.SIDE, m.REGISTER_PATIENCE = side, float(plan.get("budget", m.REGISTER_PATIENCE))
                try:
                    m.register(TOKENS[side], BOTS[side], core.config())
                except Exception as exc:  # main() logs it and connects all the same
                    errors.append(type(exc).__name__)
                core.write_json(pl.STATE / "manager.json", {"side": side, "pid": os.getpid(), "beat": time.time()})
            elif plan.get("fail") != side:
                app, ids = BOTS[side], {}
                # As Discord keeps them: a command of that name is replaced, its id kept. A helper started
                # again (a move gone back) registers after its wait for the collector's lock, seconds after
                # the answer; counted anew each time, the old side showed 8 or 16 by how busy the computer was.
                for name in pl.manager_commands():
                    cid = next((i for i, n in cmds[app].items() if n == name), None)
                    if cid is None:
                        nid[0] += 1
                        cid = str(nid[0])
                    cmds[app][cid] = name
                    ids[name] = cid
                core.write_json(pl.STATE / ("commands-%s.json" % side), {"app": app, "guild": G, "ids": ids})
                core.write_json(pl.STATE / "manager.json", {"side": side, "pid": os.getpid(), "beat": time.time()})
            while pl.helper_side() == side and not stop.is_set():
                time.sleep(0.05)
        finally:
            if recv is not None:
                recv.close()
            lock.close()
        if side == "claude":
            collector("claude")  # it hands collecting back to the plain collector before it ends
    threading.Thread(target=run, daemon=True).start()

class Child:
    pid = os.getpid()

def start(argv, cwd=None):
    starts.append([str(a) for a in argv])
    if str(argv[2]).endswith("ai_room_manager.py"):
        side = argv[argv.index("--side") + 1] if "--side" in argv else "claude"
        if plan.get("nostart") != side:  # nostart: that side's helper is started but never comes up
            helper(side)
    elif "serve" in argv:
        collector(argv[-1] if "--side" in argv else "codex")
    return Child()
ps.start_detached = start

def until(test, wait=10):
    end = time.time() + wait
    while time.time() < end:
        if test():
            return True
        time.sleep(0.05)
    return False

def report(**more):
    rec = pl.record()
    out = {"config": pl.read_json(pl.ROOM / "config.json", {}), "allow": pl.read_json(pl.ALLOW_NOTE, {}),
           "files": {s: sorted((pl.mine_of(rec, s).get("files") or {})) for s in rec["sides"]},
           "manager": {s: pl.mine_of(rec, s).get("manager") for s in rec["sides"]},
           "cmds": {s: sorted(cmds[BOTS[s]].values()) for s in BOTS}, "calls": calls, "starts": starts,
           "now": ps.helper_now(), "helper_file": (pl.ROOM / "ai_room_manager.py").is_file(),
           "noted": {s: (pl.STATE / ("commands-%s.json" % s)).exists() for s in BOTS},
           "receiving": {s: ps.lock_held("receiver-%s.lock" % s) for s in BOTS},
           "roles": pl.read_json(pl.STATE / "roles-sync.json", {}), "refused": refused, "errors": errors,
           "noted_ids": {s: (pl.read_json(pl.STATE / ("commands-%s.json" % s), {}).get("ids") or {}) for s in BOTS}}
    out.update(more)
    stop.set()
    print(json.dumps(out, ensure_ascii=False))
'''


class Room(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="airoom-dcroom-"))
        self.room = self.tmp / "room"
        self.env = dict(os.environ, AI_ROOM_HOME=str(self.room), PYTHONIOENCODING="utf-8",
                        CLAUDE_CONFIG_DIR=str(self.tmp / "claude-home"), CLAUDE_HOME=str(self.tmp / "claude-home"),
                        CODEX_HOME=str(self.tmp / "codex-home"), APPDATA=str(self.tmp / "appdata"),
                        USERPROFILE=str(self.tmp / "home"), HOME=str(self.tmp / "home"),
                        LOCALAPPDATA=str(self.tmp / "localappdata"), TEMP=str(self.tmp / "temp"), TMP=str(self.tmp / "temp"))
        for name in ("CODEX_THREAD_ID", "AI_ROOM_HOOK"):
            self.env.pop(name, None)
        windows = os.environ.get("SystemRoot", r"C:\Windows")  # no claude or codex command line on PATH
        self.env["PATH"] = os.pathsep.join([str(Path(PY).parent), str(Path(windows) / "System32"), windows])
        (self.tmp / "temp").mkdir()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    # -------------------------------------------------------------- helpers

    def plugin(self, side):
        build_plugins.build(self.tmp / side, sides=(side,))
        return self.tmp / side / side

    def run_py(self, root, text, plan=None, timeout=180):
        r = subprocess.run([PY, "-I", "-B", "-c", text, str(root / "lib")], input=json.dumps(plan or {}),
                           capture_output=True, text=True, encoding="utf-8", env=self.env, timeout=timeout)
        self.assertEqual(r.returncode, 0, r.stdout[-2000:] + r.stderr[-3000:])
        return json.loads(r.stdout.strip().splitlines()[-1])

    def setup_cmd(self, root, *args):
        r = subprocess.run([PY, "-I", "-B", str(root / "lib" / "plugin_setup.py"), *args], capture_output=True,
                           text=True, encoding="utf-8", env=self.env, timeout=120)
        self.assertEqual(r.stderr, "", r.stderr)
        return json.loads(r.stdout.strip().splitlines()[-1])

    def life(self, root, *args):
        r = subprocess.run([PY, "-I", "-B", str(root / "lib" / "plugin_life.py"), *args], capture_output=True,
                           text=True, encoding="utf-8", env=self.env, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r.stdout

    def install(self, sides, helper=None):
        """Both plugins (or one) installed and set up this far: the shared files, each Bot in sides.json
        and allow.json (the helper's side relaying), config.json naming the helper's side."""
        roots = {s: self.plugin(s) for s in sides}
        for s in sides:
            self.assertEqual(self.setup_cmd(roots[s], "do", "begin")["state"], "done")
        cfg = {"guild": GUILD, "main": CHANNEL, "humans": [OWNER], "allow": [OWNER], "machine": "PC1",
               "roster_thread": ROSTER, **({"manage_roles": helper} if helper else {})}
        (self.room / "config.json").write_text(json.dumps(cfg), "utf-8")
        for s in sides:
            self.run_py(roots[s], "import sys, json; sys.path.insert(0, sys.argv[1]); import plugin_life as pl; "
                        f"pl.note_side({s!r}, {{'bot_id': {BOTS[s]!r}, 'token_file': ''}}); "
                        f"pl.allow_bot({s!r}, {BOTS[s]!r}, relay={s == helper}); print('{{}}')")
        if helper:
            self.life(roots[helper], "ensure", "--side", helper, "--with-manager")
        return roots

    def plan(self, **more):
        return {"guild": GUILD, "channel": CHANNEL, "bots": BOTS, **more}

    def move(self, root, side, old, to, **more):
        """The helper running on `old` (a stand-in), the collectors of `collecting`; then `manager --to`
        looked at and confirmed from `side`'s plugin."""
        text = PRELUDE + "\n".join([
            "if plan['old']:",
            "    helper(plan['old'])",
            "    until(lambda: ps.helper_now()['side'] == plan['old'])",
            "for s in plan.get('collecting', []): collector(s)",
            "until(lambda: all(ps.lock_held('receiver-%s.lock' % s) for s in plan.get('collecting', [])))",
            "look = ps.do_helper(plan['side'], plan['to'])",
            "ran = ps.do_helper(plan['side'], plan['to'], True, look['action']['args'][-1]) if look['action'] else None",
            "until(lambda: all(ps.lock_held('receiver-%s.lock' % s) for s in plan.get('collecting', [])), 5)",
            "report(look=look, ran=ran)"])
        return self.run_py(root, text, self.plan(side=side, old=old, to=to, **more))

    def assert_moved(self, out, old, to):
        self.assertEqual(out["ran"]["state"], "done", out["ran"])
        self.assertEqual(out["config"]["manage_roles"], to)
        self.assertEqual(out["allow"].get("relay"), [to], "only the new side's Bot answers for the owner")
        self.assertIn("ai_room_manager.py", out["files"][to])
        self.assertNotIn("ai_room_manager.py", out["files"][old], "its file is the new side's now")
        self.assertEqual((out["manager"][to], out["manager"][old]), (True, False))
        self.assertTrue(out["helper_file"], "the one file stays where it is, the new side's")
        self.assertEqual(out["cmds"][old], [], "the old side's own commands are taken away")
        self.assertEqual(len(out["cmds"][to]), 8, "the new side registered all of them")
        self.assertEqual((out["noted"][old], out["noted"][to]), (False, True))
        self.assertEqual((out["now"]["side"], out["now"]["connected"]), (to, True))
        # The old side's commands go only after the new side's were read back from Discord.
        calls = [tuple(c) for c in out["calls"]]
        read_back = max(i for i, c in enumerate(calls) if c[0] == to and c[1] == "GET" and "/commands" in c[2])
        first_delete = min(i for i, c in enumerate(calls) if c[0] == old and c[1] == "DELETE")
        self.assertLess(read_back, first_delete, calls)
        self.assertTrue(all(c[2].startswith(f"/applications/{BOTS[old]}/") for c in calls if c[1] == "DELETE"),
                        "only the old Bot's own commands, by id")
        backups = list((self.room / "trash").rglob("config-*.json"))
        self.assertTrue(backups, "config.json's original went to trash first")

    # -------------------------------------------------------------- the acceptance list

    @unittest.skipUnless(os.name == "nt", "the helper and its shortcut are Windows'")
    def test_the_helper_moves_from_claude_to_codex_and_back(self):
        roots = self.install(("claude", "codex"), helper="claude")
        (self.room / "state" / "roles-sync.json").write_text(json.dumps({"t": 1, "made": {"600000000000000001": "PC1-Claude"}}), "utf-8")
        tags = [["600000000000000001", "PC1-Claude", 1]]
        out = self.move(roots["claude"], "claude", "claude", "codex", collecting=["codex"], tags=tags)
        self.assertEqual(out["look"]["state"], "todo", out["look"])
        self.assertTrue(any("relay_bots" in label for label, _ in out["look"]["facts"]["rows"]), "the relay change is shown first")
        self.assert_moved(out, "claude", "codex")
        self.assertEqual(out["receiving"], {"claude": True, "codex": True}, "both sides go on collecting")
        self.assertEqual(out["roles"]["made"], {"600000000000000001": "PC1-Claude"}, "the name-tag roles stay")
        # And back, run from the Codex plugin this time.
        back = self.move(roots["codex"], "codex", "codex", "claude", collecting=["codex"], tags=tags)
        self.assert_moved(back, "codex", "claude")
        self.assertTrue(any(s[2].endswith("ai_room_manager.py") and "--side" not in s for s in back["starts"]),
                        "on the Claude side the sign-in program (it also collects)")
        self.assertEqual(back["receiving"], {"claude": True, "codex": True})

    @unittest.skipUnless(os.name == "nt", "the helper is Windows'")
    def test_with_only_codex_installed_the_helper_is_turned_on_there(self):
        roots = self.install(("codex",))
        out = self.move(roots["codex"], "codex", None, "codex")
        self.assertEqual(out["ran"]["state"], "done", out["ran"])
        self.assertEqual((out["config"]["manage_roles"], out["allow"].get("relay")), ("codex", ["codex"]))
        self.assertEqual((out["files"]["codex"], out["manager"]["codex"]),
                         (["ai_room_codex.py", "ai_room_manager.py"], True))
        self.assertEqual(len(out["cmds"]["codex"]), 8)
        self.assertEqual(out["now"]["side"], "codex")
        self.assertEqual([s[3:] for s in out["starts"]], [["--side", "codex"]], "the helper alone, with the Codex Bot")

    @unittest.skipUnless(os.name == "nt", "the helper is Windows'")
    def test_turned_off_both_sides_go_on_collecting(self):
        for old in ("claude", "codex"):
            with self.subTest(old=old):
                shutil.rmtree(self.room, ignore_errors=True)
                roots = self.install(("claude", "codex"), helper=old)
                collecting = ["codex"] if old == "claude" else ["claude", "codex"]
                out = self.move(roots["claude"], "claude", old, "off", collecting=collecting)
                self.assertEqual(out["ran"]["state"], "done", out["ran"])
                self.assertNotIn("manage_roles", out["config"])
                self.assertEqual(out["allow"].get("relay"), None, "no side answers for the owner any more")
                self.assertEqual(out["cmds"][old], [])
                self.assertFalse(out["now"]["running"])
                self.assertEqual(out["receiving"], {"claude": True, "codex": True}, "stopping it never stops collecting")
                self.assertFalse(out["helper_file"], "turned off: its file goes with its side's record")

    @unittest.skipUnless(os.name == "nt", "the helper is Windows'")
    def test_a_failed_move_goes_back_and_the_old_side_runs_it_again(self):
        roots = self.install(("claude", "codex"), helper="claude")
        out = self.move(roots["claude"], "claude", "claude", "codex", collecting=["codex"], fail="codex", online=3.0)
        self.assertEqual(out["ran"]["state"], "stuck", out["ran"])
        self.assertIn("回到原樣", out["ran"]["say"])
        self.assertEqual(out["config"]["manage_roles"], "claude")
        self.assertEqual(out["allow"].get("relay"), ["claude"])
        self.assertEqual((out["manager"]["claude"], out["manager"]["codex"]), (True, False))
        self.assertIn("ai_room_manager.py", out["files"]["claude"])
        self.assertNotIn("ai_room_manager.py", out["files"]["codex"])
        self.assertEqual(len(out["cmds"]["claude"]), 8, "the old side's commands were never touched")
        self.assertFalse(any(c[1] == "DELETE" and c[0] == "claude" for c in out["calls"]))
        self.assertEqual(out["now"]["side"], "claude", "the old side's helper runs again")
        self.assertIn("跑起來了", json.dumps(out["ran"], ensure_ascii=False), "said once it is seen running")
        self.assertEqual(out["receiving"]["claude"], True)

    @unittest.skipUnless(os.name == "nt", "the helper is Windows'")
    def test_a_failed_move_whose_old_side_does_not_come_back_says_so(self):
        roots = self.install(("claude", "codex"), helper="claude")
        out = self.move(roots["claude"], "claude", "claude", "codex", collecting=["codex"], fail="codex",
                        nostart="claude", online=3.0)
        self.assertEqual(out["ran"]["state"], "stuck", out["ran"])
        said = json.dumps(out["ran"], ensure_ascii=False)
        self.assertIn("還沒看到它跑起來", said, "a start never seen running is not said to run")
        self.assertNotIn("跑起來了", said)
        self.assertEqual(out["config"]["manage_roles"], "claude", "the setting still goes back")
        self.assertEqual(out["now"]["side"], None)

    @unittest.skipUnless(os.name == "nt", "the helper is Windows'")
    def test_a_bot_that_cannot_run_it_is_said_before_anything_changes(self):
        roots = self.install(("claude", "codex"), helper="claude")
        (self.room / "state" / "roles-sync.json").write_text(json.dumps({"made": {"600000000000000001": "PC1-Claude"}}), "utf-8")
        cases = (({"perm": {"codex": 1024 | 2048}}, "管理身分組"),  # no Manage Roles: the invite link
                 ({"tags": [["600000000000000001", "PC1-Claude", 9]]}, "拖到它們上面"))  # a tag role above its role
        for more, word in cases:
            with self.subTest(word=word):
                text = PRELUDE + "look = ps.do_helper('claude', 'codex'); report(look=look)"
                out = self.run_py(roots["claude"], text, self.plan(**more))
                self.assertEqual((out["look"]["state"], out["look"]["action"]), ("stuck", None), out["look"])
                self.assertIn(word, out["look"]["say"])
                self.assertEqual(out["config"]["manage_roles"], "claude")
                url = out["look"]["facts"]["bot_check"]["invite_url"]
                self.assertTrue(url.startswith("https://discord.com/oauth2/authorize?"), url)
                bits = int(re.search(r"permissions=(\d+)", url).group(1))
                self.assertTrue(bits & (1 << 28), "the invite asks for Manage Roles, as step 5 does for the helper")

    @unittest.skipUnless(os.name == "nt", "the helper is Windows'")
    def test_a_confirm_on_what_changed_since_the_look_does_nothing(self):
        roots = self.install(("claude", "codex"), helper="claude")
        text = PRELUDE + "\n".join([
            "helper('claude'); until(lambda: ps.helper_now()['side'] == 'claude')",
            "look = ps.do_helper('claude', 'codex')",
            "pl.allow_bot('codex', BOTS['codex'], relay=True)",  # changed meanwhile
            "ran = ps.do_helper('claude', 'codex', True, look['action']['args'][-1])",
            "report(ran=ran)"])
        out = self.run_py(roots["claude"], text, self.plan())
        self.assertEqual(out["ran"]["state"], "stuck")
        self.assertIn("變了", out["ran"]["say"])
        self.assertEqual(out["config"]["manage_roles"], "claude")

    @unittest.skipUnless(os.name == "nt", "the helper is Windows'")
    def test_removing_the_side_that_runs_it_offers_the_move_and_a_failed_move_pauses_the_removal(self):
        roots = self.install(("claude", "codex"), helper="claude")
        text = PRELUDE + "\n".join([
            "helper('claude'); until(lambda: ps.helper_now()['side'] == 'claude')",
            "plain = ps.do_removal('claude')",
            "look = ps.do_removal('claude', manager='move')",
            "ran = ps.do_removal('claude', confirm=True, mark=look['action']['args'][-1], manager='move')",
            "until(lambda: ps.helper_now()['side'] == 'claude')",
            "report(plain=plain, look=look, ran=ran)"])
        out = self.run_py(roots["claude"], text, self.plan(fail="codex", online=3.0), timeout=400)
        plain = out["plain"]
        self.assertEqual((plain["facts"]["helper_to"], plain["facts"]["helper_choice"]), ("codex", "stop"), plain)
        self.assertEqual([b["args"][-1] for b in plain["facts"]["choices"]], ["move", "stop"])
        self.assertNotIn("--manager", plain["action"]["args"], "as before: it stops with its side")
        self.assertIn("--manager", out["look"]["action"]["args"])
        self.assertNotEqual(out["look"]["action"]["args"][-1], plain["action"]["args"][-1], "the choice is part of the mark")
        self.assertEqual(out["ran"]["state"], "stuck", out["ran"])
        self.assertIn("移除暫停", out["ran"]["say"])
        self.assertIn("claude", out["files"], "nothing was removed")
        self.assertEqual(out["config"]["manage_roles"], "claude")
        self.assertEqual(out["now"]["side"], "claude")

    @unittest.skipUnless(os.name == "nt", "the helper is Windows'")
    def test_removing_the_side_that_runs_it_after_the_move(self):
        roots = self.install(("claude", "codex"), helper="claude")
        text = PRELUDE + "\n".join([
            "helper('claude'); until(lambda: ps.helper_now()['side'] == 'claude')",
            "collector('codex')",
            "look = ps.do_removal('claude', manager='move')",
            "ran = ps.do_removal('claude', confirm=True, mark=look['action']['args'][-1], manager='move')",
            "report(look=look, ran=ran)"])
        out = self.run_py(roots["claude"], text, self.plan(quiet="claude"), timeout=400)
        self.assertIn(out["ran"]["state"], ("done", "todo"), out["ran"])
        self.assertNotIn("claude", out["files"], "the Claude side was removed")
        self.assertIn("ai_room_manager.py", out["files"]["codex"])
        self.assertTrue(out["helper_file"], "the helper's file stayed with the Codex side")
        self.assertEqual(out["config"]["manage_roles"], "codex")
        self.assertEqual(out["now"]["side"], "codex")

    # -------------------------------------------------------------- D3: a rate limit, a failed delete

    def moved_with(self, roots, *steps, timeout=300, **more):
        """The helper on Claude (a stand-in), Codex collecting; moved to Codex from the Claude plugin
        (its look, then its confirm); then `steps` (lines run in the same Python, filling `more`)."""
        text = PRELUDE + "\n".join([
            "helper('claude'); until(lambda: ps.helper_now()['side'] == 'claude')",
            "collector('codex'); until(lambda: ps.lock_held('receiver-codex.lock'))",
            "look = ps.do_helper('claude', 'codex')",
            "ran = ps.do_helper('claude', 'codex', True, look['action']['args'][-1])",
            "more = {}",
            *steps,
            "report(ran=ran, **more)"])
        return self.run_py(roots["claude"], text, self.plan(**more), timeout=timeout)

    TIDY_STEPS = (  # the helper's look on the Claude side, a stale press, then its one action as offered
        "more['look'] = ps.do_helper('claude', None)",
        "tidy = (more['look']['facts'].get('tidy_commands') or {}).get('args')",
        "more['stale'] = ps.run(['manager', '--tidy-commands', '--mark', '0' * 16]) if tidy else None",
        "more['tidied'] = ps.run(tidy) if tidy else None",
        "more['after'] = ps.do_helper('claude', None)")

    @unittest.skipUnless(os.name == "nt", "the helper is Windows'")
    def test_a_rate_limit_while_the_new_side_registers_is_waited_out(self):
        """Finding 1 (12-10): moving to Codex, the first command made, the second POST told to wait once
        (retry_after 1) with the wait budget shrunk to 3 s: the helper's own register() waits it out
        and the move succeeds."""
        roots = self.install(("claude", "codex"), helper="claude")
        once = {"side": "codex", "method": "POST", "nth": 2, "times": 1, "code": 429, "retry": 1}
        out = self.moved_with(roots, real=["codex"], budget=3, fails=[once])
        base = f"/applications/{BOTS['codex']}/guilds/{GUILD}/commands"
        self.assertEqual(out["refused"], [["codex", "POST", base, 429]], "one 429, on the second command")
        self.assertEqual(out["errors"], [], "register() did not stop")
        self.assert_moved(out, "claude", "codex")
        self.assertEqual(sorted(out["noted_ids"]["codex"]), out["cmds"]["codex"], "every one written down")

    @unittest.skipUnless(os.name == "nt", "the helper is Windows'")
    def test_a_rate_limit_past_the_budget_goes_back_and_takes_what_it_made(self):
        """Finding 1: the 429 keeps coming past the budget: register() stops after its first command,
        which it had written down at once; the move goes back and deletes it by that record, so the
        Codex Bot is left with no command of ours and the record is gone. A command of the same name
        the Codex Bot had and nobody wrote down stays. Then the same, the go-back's DELETE failing too:
        the 「回到原樣」 row names what is left and the action; that action alone deletes it later."""
        always = {"side": "codex", "method": "POST", "nth": 2, "times": 99, "code": 429, "retry": 1}
        mine = {BOTS["codex"]: {"990000000000000001": "說明"}}  # the Codex Bot's own, not the helper's
        for failing in (False, True):
            with self.subTest(delete_fails=failing):
                shutil.rmtree(self.room, ignore_errors=True)
                roots = self.install(("claude", "codex"), helper="claude")
                fails = [always] + ([{"side": "codex", "method": "DELETE", "times": 99, "code": 503}] if failing else [])
                steps = ("more['left'] = dict(cmds[BOTS['codex']])", "fails.clear()", *self.TIDY_STEPS) if failing else ()
                out = self.moved_with(roots, *steps, real=["codex"], budget=3, online=3.0, fails=fails,
                                      cmds=mine)
                ran, rows = out["ran"], dict(out["ran"]["facts"]["rows"])
                self.assertEqual(ran["state"], "stuck", ran)
                self.assertIn("回到原樣", ran["say"])
                self.assertEqual(out["errors"], ["RateLimited"], "register() stopped past the budget")
                made = sum(c[:2] == ["codex", "POST"] for c in out["calls"]) - sum(r[:2] == ["codex", "POST"] for r in out["refused"])
                self.assertEqual(made, 1, "one command was made before the limit")
                self.assertEqual(out["config"]["manage_roles"], "claude")
                self.assertEqual(out["now"]["side"], "claude", rows["回到原樣"])  # the old side runs it again
                if not failing:
                    self.assertEqual(out["cmds"]["codex"], ["說明"], "what it made went by the record; the Bot's own stayed")
                    self.assertFalse(out["noted"]["codex"], "the record is gone")
                    self.assertIn("Codex 機器人剛登記的斜線指令刪了", rows["回到原樣"])
                    self.assertNotIn("tidy_commands", ran["facts"])
                    continue
                self.assertEqual(sorted(out["left"].values()), ["名冊", "說明"], "left after the go-back")
                self.assertIn("沒刪成：斜線指令 /名冊：Discord 503", rows["回到原樣"])
                self.assertIn("清掉舊的斜線指令", rows["回到原樣"], "and how to retry")
                self.assertIn("Codex 機器人還留著 /名冊", ran["say"])
                self.assertEqual(ran["facts"]["tidy_commands"]["args"][:2], ["manager", "--tidy-commands"])
                look = out["look"]
                self.assertIn(["Codex 機器人留下的斜線指令",
                               "/名冊（常駐小程式不在這一邊跑，沒人回答；「清掉舊的斜線指令」只刪記下編號的這幾個）"],
                              look["facts"]["rows"])
                self.assertEqual((out["stale"]["state"], out["stale"]["say"]), ("stuck", "設定在預覽之後變了，請重新看一次。"))
                self.assertEqual(out["tidied"]["state"], "done", out["tidied"])
                self.assertEqual(out["cmds"]["codex"], ["說明"], "the tidy took only what was written down")
                self.assertFalse(out["noted"]["codex"])
                self.assertNotIn("tidy_commands", out["after"]["facts"], "nothing left to offer")

    @unittest.skipUnless(os.name == "nt", "the helper is Windows'")
    def test_an_old_side_command_not_deleted_is_offered_and_off_takes_it_too(self):
        """Finding 2 (12-10): the new side ready, the first DELETE of the old side's commands answered
        503 once: the move is done, its row names what is left and the one action that retries it;
        that action alone deletes it. Separately, `off` after that deletes the Claude leftover and
        Codex's eight. A command of the same name the Claude Bot has that was not written down stays
        in every case."""
        once = {"side": "claude", "method": "DELETE", "nth": 1, "times": 1, "code": 503}
        foreign = "cmds[BOTS['claude']]['990000000000000001'] = '說明'"  # the Claude Bot's own, made after
        for then in ("tidy", "off"):
            with self.subTest(then=then):
                shutil.rmtree(self.room, ignore_errors=True)
                roots = self.install(("claude", "codex"), helper="claude")
                steps = (foreign, "more['left'] = sorted(cmds[BOTS['claude']].values())")
                if then == "tidy":
                    steps += self.TIDY_STEPS
                else:
                    steps += ("off = ps.do_helper('claude', 'off')",
                              "more['off'] = ps.do_helper('claude', 'off', True, off['action']['args'][-1])")
                out = self.moved_with(roots, *steps, fails=[once])
                ran, rows = out["ran"], dict(out["ran"]["facts"]["rows"])
                self.assertEqual(ran["state"], "done", ran)
                self.assertIn("沒刪成：斜線指令 /名冊：Discord 503", rows["Claude 機器人的斜線指令"])
                self.assertIn("清掉舊的斜線指令", rows["Claude 機器人的斜線指令"], "the action, not 「下次關掉或搬移」")
                self.assertNotIn("之後再按一次關掉或搬移", json.dumps(ran, ensure_ascii=False))
                self.assertIn("Claude 機器人還留著 /名冊", ran["say"])
                self.assertEqual(ran["facts"]["tidy_commands"]["id"], "helper-tidy")
                self.assertEqual(out["left"], ["名冊", "說明"])
                deletes = [c for c in out["calls"] if c[:2] == ["claude", "DELETE"]]
                self.assertFalse(any(c[2].endswith("/990000000000000001") for c in deletes), "never the Bot's own")
                if then == "tidy":
                    self.assertIn(["Claude 機器人留下的斜線指令",
                                   "/名冊（常駐小程式不在這一邊跑，沒人回答；「清掉舊的斜線指令」只刪記下編號的這幾個）"],
                                  out["look"]["facts"]["rows"])
                    self.assertEqual(out["stale"]["state"], "stuck", "a press on what changed since does nothing")
                    self.assertEqual(out["tidied"]["state"], "done", out["tidied"])
                    self.assertIn(["Claude 機器人留下的斜線指令", "刪了：/名冊"], out["tidied"]["facts"]["rows"])
                    self.assertEqual((out["cmds"]["claude"], len(out["cmds"]["codex"])), (["說明"], 8),
                                     "only the leftover; the side running it untouched")
                    self.assertEqual((out["noted"]["claude"], out["noted"]["codex"]), (False, True))
                    self.assertEqual(out["config"]["manage_roles"], "codex")
                else:
                    self.assertEqual(out["off"]["state"], "done", out["off"])
                    self.assertIn(["Claude 機器人留下的斜線指令", "刪了：/名冊"], out["off"]["facts"]["rows"])
                    self.assertEqual(out["cmds"], {"claude": ["說明"], "codex": []}, "the leftover and Codex's eight")
                    self.assertEqual(out["noted"], {"claude": False, "codex": False})
                    self.assertNotIn("manage_roles", out["config"])

    def test_after_a_whole_removal_the_status_and_the_removal_say_the_same(self):
        """Finding 3 (12-10): the whole removal done, only an owner's note and roles-sync.json (a name-tag
        role left for him to delete) remain: room-status's 最後整理 is the removal summary's, done."""
        roots = self.install(("claude", "codex"))
        state = self.room / "state"
        cfg = json.loads((self.room / "config.json").read_text("utf-8"))
        (self.room / "config.json").write_text(json.dumps(dict(cfg, manage_roles="claude")), "utf-8")
        (state / "roles-sync.json").write_text(json.dumps({"made": {"600000000000000001": "PC1-Claude"}}), "utf-8")
        (self.room / "notes").mkdir()
        (self.room / "notes" / "我的筆記.md").write_bytes("我的".encode("utf-8"))
        for side in ("claude", "codex"):
            self.life(roots[side], "uninstall", "--side", side, "--json")
        self.assertEqual(sorted(p.name for p in state.rglob("*") if p.is_file()), ["roles-sync.json"])
        status = dict(self.setup_cmd(roots["codex"], "room-status", "--side", "codex")["facts"]["rows"])
        summary = self.run_py(roots["codex"], "import sys, json; sys.path.insert(0, sys.argv[1]); import plugin_setup as ps; "
                              "print(json.dumps(ps.tidy_row('codex', True), ensure_ascii=False))")
        self.assertEqual(summary[0], "最後整理")
        self.assertTrue(summary[1].startswith("做完了"), summary)
        self.assertIn("PC1-Claude", summary[1])
        self.assertEqual(status["最後整理"], summary[1], "one judgment, one wording")

    def test_after_a_move_the_owners_slash_command_reaches_the_original_claude_conversation(self):
        """/叫 answered by the Codex Bot (the helper moved there): the Claude side's collector counts it
        as the owner's and puts it in the original conversation's inbox, which wakes it. The Claude
        Bot's answer no longer counts; before the move it was the other way round."""
        lib = self.plugin("claude") / "lib"
        prog = r'''
import sys, json, os, time
sys.path.insert(0, sys.argv[1])
import ai_room as core, ai_room_manager as m
G, MAIN, JJ, CL, CX = "100000000000000001", "200000000000000001", "300000000000000001", "140000000000000001", "140000000000000002"
home = core.ROOT
(home / "state").mkdir(parents=True, exist_ok=True)
def put(name, data): (home / name).write_text(json.dumps(data), "utf-8")
put("config.json", {"guild": G, "main": MAIN, "humans": [JJ], "allow": [JJ], "machine": "T", "manage_roles": "codex"})
put("sides.json", {"sides": {"claude": {"bot_id": CL, "token_file": ""}, "codex": {"bot_id": CX, "token_file": ""}}})
put("registry.json", {"version": 1, "sessions": [{"side": "claude", "session": "S1", "label": "Claude", "threads": ["main"]}]})
base = int(core._snowflake_at(time.time()))
put("state/poll-cursor-claude.json", {MAIN: str(base), "__last_poll": time.time()})
put("state/control-claude.json", {"cmd": "0", "stop": False})
put("state/roster-pub-claude.json", {"t": time.time() + 3600})
put("state/poller-claude.json", {"pid": os.getpid(), "when": time.time(), "core": {}})
core.token_for = lambda side: "t"
msgs = []
def api(token, method, path, body=None, files=None):
    if path.startswith("/guilds/%s/threads/active" % G): return {"threads": []}
    if path == "/guilds/%s/roles" % G: return []
    if method != "GET": return {"id": "999"}
    if "after=" in path: return [x for x in msgs if int(x["id"]) > int(path.split("after=")[1])]
    return []
core.api = api
m.roster = lambda token, cfg: [{"who": [{"label": "Claude"}]}]
out = {}
for n, (relay, bot) in enumerate(((["claude"], CX), (["codex"], CX), (["codex"], CL)), 1):
    put("allow.json", {"bots": {"claude": CL, "codex": CX}, "relay": relay})
    said, why = m.act("t", core.config(), bot, "叫", {"對象": "Claude", "內容": "看一下"})
    content = said["content"] if said else "[JJ]→[Claude]：看一下"
    msgs.append({"id": str(base + n), "type": 20, "content": content, "channel_id": MAIN,
                 "author": {"id": bot, "username": "bot", "bot": True},
                 "interaction_metadata": {"type": 2, "user": {"id": JJ, "username": "jj"}}})
    core.poll_once("claude")
    out[str(n)] = {"act": bool(said), "why": why, "delivered": [i["id"] for i in core.take_inbox("S1")]}
print(json.dumps(out, ensure_ascii=False))
'''
        out = self.run_py(lib.parent, prog)
        self.assertEqual((out["1"]["act"], out["1"]["delivered"]), (False, []), "before the move: not the Codex Bot's")
        self.assertTrue(out["2"]["act"], out["2"])
        self.assertEqual(len(out["2"]["delivered"]), 1, "after the move: the original conversation gets it")
        self.assertEqual(out["3"]["delivered"], [], "the Claude Bot's answer no longer counts as the owner's")

    # -------------------------------------------------------------- the status, from the real thing

    def test_the_status_reads_the_lock_and_the_heartbeat_not_the_setting(self):
        roots = self.install(("claude", "codex"), helper="codex")
        root = roots["codex"]
        state = self.room / "state"
        sys.path.insert(0, str(REPO / "tests"))
        from test_setup import hold_lock
        out = self.setup_cmd(root, "room-status", "--side", "codex")
        rows = dict(out["facts"]["rows"])
        self.assertEqual(rows["常駐小程式：設定在哪一邊"], "Codex")
        self.assertEqual(rows["常駐小程式：實際在跑"], "沒在跑", "a setting alone is not a running helper")
        self.assertTrue(rows["Claude 收件"].startswith("沒在收"))
        held = [hold_lock(state / "manager.lock"), hold_lock(state / "receiver-claude.lock")]
        try:
            (state / "manager.json").write_text(json.dumps({"side": "codex", "pid": os.getpid(), "beat": time.time()}), "utf-8")
            rows = dict(self.setup_cmd(root, "room-status", "--side", "codex")["facts"]["rows"])
            self.assertEqual((rows["常駐小程式：實際在跑"], rows["常駐小程式：連上 Discord"][:1]), ("Codex 那一邊", "是"))
            self.assertTrue(rows["Claude 收件"].startswith("在收"))
            (state / "manager.json").write_text(json.dumps({"side": "codex", "pid": os.getpid(), "beat": time.time() - 3600}), "utf-8")
            rows = dict(self.setup_cmd(root, "room-status", "--side", "codex")["facts"]["rows"])
            self.assertTrue(rows["常駐小程式：連上 Discord"].startswith("沒有"), "an old heartbeat is not connected")
            (state / "manager.json").write_text(json.dumps({"side": "codex", "pid": 4_000_000_000, "beat": time.time()}), "utf-8")
            rows = dict(self.setup_cmd(root, "room-status", "--side", "codex")["facts"]["rows"])
            self.assertEqual(rows["常駐小程式：實際在跑"], "有程式拿著它的鎖，可是沒有它的心跳", "a PID alone is not it")
        finally:
            for f in held:
                f.close()
        for key in ("Claude 設定", "Codex 設定", "Codex 收件", "Claude App 裡的外掛", "Codex App 裡的外掛"):
            self.assertIn(key, rows)
        look = self.setup_cmd(root, "manager", "--side", "codex")
        self.assertEqual(look["action"], None, "the look changes nothing")
        self.assertEqual([b["args"][:3] for b in look["facts"]["choices"]],
                         [["manager", "--to", "claude"], ["manager", "--to", "off"]])
        self.assertFalse(any("--confirm" in b["args"] for b in look["facts"]["choices"]), "each only a look first")

    # -------------------------------------------------------------- what is whose

    def test_the_helpers_things_belong_to_the_side_that_runs_it(self):
        roots = self.install(("claude", "codex"), helper="codex")
        state = self.room / "state"
        for name in ("manager.lock", "manager.log", "manager.json"):
            (state / name).write_text("" if name.endswith(".lock") else "{}", "utf-8")
        (state / "commands-codex.json").write_text(json.dumps(
            {"app": BOTS["codex"], "guild": GUILD, "ids": {"名冊": "700000000000000001"}}), "utf-8")
        (state / "roles-sync.json").write_text(json.dumps({"made": {"600000000000000001": "PC1-Claude"}}), "utf-8")
        text = "\n".join([
            "import sys, json; sys.path.insert(0, sys.argv[1]); import plugin_life as pl",
            "rec = pl.record()",
            "print(json.dumps({s: {'names': sorted(pl.side_state_names(s)), 'locks': list(pl.running_locks(s)),",
            "                      'plan': pl.discord_plan(s, True, pl.mine_of(rec, s))[0]} for s in pl.SIDES}))"])
        out = self.run_py(roots["codex"], text)
        for name in ("manager.lock", "manager.log", "manager.json", "commands-codex.json"):
            self.assertIn(name, out["codex"]["names"])
            self.assertNotIn(name, out["claude"]["names"])
        self.assertEqual(("manager.lock" in out["codex"]["locks"], "manager.lock" in out["claude"]["locks"]), (True, False))
        self.assertIn(["DELETE", f"/applications/{BOTS['codex']}/guilds/{GUILD}/commands/700000000000000001", None,
                       "斜線指令 /名冊"], out["codex"]["plan"])
        self.assertIn(["DELETE", f"/guilds/{GUILD}/roles/600000000000000001", None, "這台建的身分組「PC1-Claude」"],
                      out["codex"]["plan"], "the roles by the Bot of the side that keeps them")
        self.assertFalse(any("/roles/" in p[1] or "/commands" in p[1] for p in out["claude"]["plan"]))
        # The Claude side's removal leaves the helper's file: the Codex side's record lists it.
        dry = self.life(roots["claude"], "uninstall", "--side", "claude", "--dry-run", "--json")
        self.assertNotIn("ai_room_manager.py", dry)
        self.assertNotIn("manager.lock", dry)
        # The helper's calls with the Codex Bot go as the helper made them (the core), its others scoped.
        text = "\n".join([
            "import sys, json; sys.path.insert(0, sys.argv[1]); import plugin_life as pl",
            "used = []",
            "class M:",
            "    def __init__(self, name): self.name = name",
            "    def api(self, *a): used.append(self.name)",
            "    def scoped_api(self, *a): used.append(self.name + ':scoped')",
            "pl._room_module = M",
            "pl.discord_call('codex', 't', 'DELETE', '/applications/1/guilds/2/commands/3')",
            "pl.discord_call('codex', 't', 'DELETE', '/guilds/2/roles/3')",
            "pl.discord_call('codex', 't', 'DELETE', '/channels/2/messages/3')",
            "print(json.dumps(used))"])
        self.assertEqual(self.run_py(roots["codex"], text), ["ai_room", "ai_room", "ai_room_codex:scoped"])

    # -------------------------------------------------------------- the programs themselves

    def test_the_helper_leaves_when_not_named_and_hands_collecting_back(self):
        roots = self.install(("claude", "codex"), helper="codex")
        text = "\n".join([
            "import sys, json, os; sys.path.insert(0, sys.argv[1]); import plugin_life as pl",
            "import ai_room_manager as m",
            "got = []",
            "class P:",
            "    def __init__(self, argv, **kw): got.append([[str(a) for a in argv], kw.get('creationflags')])",
            "m.subprocess.Popen = P",
            "out = {'claude': m.main(['--side', 'claude']), 'claude_starts': list(got)}",
            "got.clear(); out['codex_named'] = None",
            "m.SIDE = 'codex'; m._LOOKED['t'] = 0; out['why_codex'] = m.why_end()",
            "cfg = pl.read_json(pl.ROOM / 'config.json', {}); cfg['manage_roles'] = 'claude'",
            "pl.write_json(pl.ROOM / 'config.json', cfg); m._LOOKED['t'] = 0; out['why_moved'] = m.why_end()",
            "cfg.pop('manage_roles'); pl.write_json(pl.ROOM / 'config.json', cfg); m._LOOKED['t'] = 0",
            "out['why_off'] = m.why_end()",
            "out['codex'] = m.main(['--side', 'codex']); out['codex_starts'] = list(got)",
            "print(json.dumps(out))"])
        out = self.run_py(roots["claude"], text)
        self.assertEqual(out["claude"], 0)
        [(argv, flags)] = out["claude_starts"]
        self.assertEqual(argv[1:], ["-B", str(roots["claude"] / "lib" / "ai_room.py"), "serve", "--side", "claude"],
                         "the plain collector of the Claude side goes on collecting")
        self.assertEqual(flags, 0x08000000 | 0x00000200, "no window, a group of its own")
        self.assertEqual((out["why_codex"], out["why_moved"], out["why_off"]), ("", "moved", "off"))
        self.assertEqual((out["codex"], out["codex_starts"]), (0, []), "the Codex side starts nothing: its collector collects")

    @unittest.skipUnless(os.name == "nt", "the Codex program is Windows'")
    def test_the_codex_collector_starts_the_helper_only_when_named_and_not_running(self):
        roots = self.install(("codex",), helper="codex")
        text = "\n".join([
            "import sys, json; sys.path.insert(0, sys.argv[1]); import plugin_life as pl",
            "import ai_room_codex as cx",
            "got = []",
            "class P:",
            "    def __init__(self, argv, **kw): got.append([[str(a) for a in argv], kw.get('creationflags')])",
            "cx.subprocess.Popen = P",
            "out = {}",
            "cx.start_helper(None, now=1e10); out['named'] = list(got); got.clear()",
            "lock = cx.room.try_lock(pl.STATE / 'manager.lock')",
            "cx.start_helper(None, now=2e10); out['running'] = list(got); lock.close()",
            "cfg = pl.read_json(pl.ROOM / 'config.json', {}); cfg['manage_roles'] = 'claude'",
            "pl.write_json(pl.ROOM / 'config.json', cfg)",
            "cx.start_helper(None, now=3e10); out['other'] = list(got)",
            "print(json.dumps(out))"])
        out = self.run_py(roots["codex"], text)
        [(argv, flags)] = out["named"]
        self.assertEqual(argv[-3:], [str(self.room / "ai_room_manager.py"), "--side", "codex"])
        self.assertTrue(flags & 0x08000000, "no window")
        self.assertEqual((out["running"], out["other"]), ([], []))

    # -------------------------------------------------------------- the four commands

    def test_each_side_has_exactly_the_four_commands_and_they_clash_with_nothing(self):
        panel = (REPO / "claude" / "panel" / "register.tsx").read_text("utf-8")
        block = panel[panel.index("const COMMANDS"):panel.index("}", panel.index("const COMMANDS"))]
        listed = set(re.findall(r"'(dcroom-[a-z]+)':", block))
        run = set(re.findall(r"on\('command\.run', \{ command: '([^']+)' \}", panel))
        self.assertEqual((listed, run), (FOUR, FOUR), "the panel registers and answers exactly the four")
        self.assertIn("for (const [name, description] of Object.entries(COMMANDS)) await $.command.register", panel)
        for name in FOUR:
            desc = re.search(rf"'{name}': '([^']+)'", block).group(1)
            self.assertTrue(desc.startswith("DC 平台"), "reads well in the / menu: says what it belongs to")
        self.assertNotIn("ai-room-setup'", panel.replace("const PANE = 'ai-room-setup'", ""), "no old command name kept")
        self.assertNotIn("/ai-room-setup", panel)
        skills = REPO / "plugins" / "codex" / "skills"
        codex = {p.name for p in skills.iterdir() if p.name.startswith("dcroom")}
        self.assertEqual(codex, FOUR)
        for name in FOUR:
            head = (skills / name / "SKILL.md").read_text("utf-8").split("---")[1]
            self.assertEqual(re.search(r"^name: (.+)$", head, re.M).group(1).strip(), name)
            self.assertIn("DC 平台", re.search(r'^description: "(.+)"$', head, re.M).group(1))
        # Nothing else of these plugins, the old 1.9.x install or the apps' own commands has these names.
        others = {p.name for side in ("claude", "codex") for p in (REPO / "plugins" / side / "skills").iterdir()} - FOUR
        sys.path.insert(0, str(REPO / "plugins" / "claude" / "lib"))
        import ast
        tree = ast.parse((REPO / "manager" / "ai_room_manager.py").read_text("utf-8"))
        slash = {c["name"] for node in tree.body if isinstance(node, ast.Assign)
                 and any(getattr(t, "id", None) == "COMMANDS" for t in node.targets) for c in ast.literal_eval(node.value)}
        legacy = {"discord-ai-room", "ai-room-setup", "ai-room"}
        builtin = {"status", "setup", "help", "init", "review", "model", "clear", "compact", "config", "mcp", "plugin",
                   "plugins", "skills", "resume", "new", "diff", "mention", "approvals", "logout", "quit", "exit",
                   "memory", "doctor", "login", "agents", "hooks", "permissions", "cost", "usage", "bug", "feedback",
                   "theme", "export", "context", "rewind", "add-dir", "remove", "manager", "fork", "undo", "statusline"}
        self.assertEqual(FOUR & (others | slash | legacy | builtin), set())
        self.assertTrue(all(n.startswith("dcroom-") for n in FOUR))
        self.assertFalse(any(n.startswith("dcroom") for n in others | slash | legacy | builtin))
        # The setup skill's old phrases still find their skill.
        text = {n: (skills / n / "SKILL.md").read_text("utf-8") for n in FOUR}
        for phrase in ("設定 Discord 討論室", "裝 DC 平台", "設定 DC 平台"):
            self.assertIn(phrase, text["dcroom-setup"].split("---")[1])
        self.assertIn("移除 DC 平台", text["dcroom-remove"].split("---")[1])
        self.assertFalse((skills / "discord-ai-room-setup").exists(), "the old name is gone")


if __name__ == "__main__":
    unittest.main()
