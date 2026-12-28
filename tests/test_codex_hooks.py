import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

REPO = Path(__file__).resolve().parents[1]
CODEX = REPO / "codex"
PY = sys.executable
SID = "00000000-0000-4000-8000-000000000001"
OTHER = "00000000-0000-4000-8000-000000000002"
CHANNEL = "200000000000000003"
OTHER_CHANNEL = "200000000000000001"
MID = "500000000000000001"
BOT = "400000000000000002"
WINDOW = 604800
SHIM = r"""
import sys
import ai_room
import ai_room_codex as bridge
from types import SimpleNamespace
channel = "200000000000000003"
bot = "400000000000000002"
bridge.config = lambda: {"main": channel}
bridge.check_channel = lambda *args: None
bridge.identity = lambda: ("fixture.test.credential", {"bot": True, "id": bot})
bridge.room.poll_once = lambda side: False
bridge.app_wake = lambda: None  # these tests cover waiting in the Stop hook

def api(token, method, path, body=None, files=None):
    assert method == "GET"
    return [{"id": "500000000000000001", "timestamp": "2025-02-03T04:05:06Z",
             "author": {"id": "400000000000000001", "username": "Claude"}, "content": "message"}]
bridge.discord_api = api
if "AI_ROOM_TEST_CREDENTIAL_FAILURE_MARKER" in bridge.os.environ:
    def fail():
        with open(bridge.os.environ["AI_ROOM_TEST_CREDENTIAL_FAILURE_MARKER"], "a") as out:
            out.write("check\n")
        raise ValueError("test unreadable token")
    bridge.identity = fail
if "AI_ROOM_TEST_POLLER_MARKER" in bridge.os.environ:
    def must_not_poll(side):
        with open(bridge.os.environ["AI_ROOM_TEST_POLLER_MARKER"], "a") as out:
            out.write("poll\n")
        return False
    bridge.room.poll_once = must_not_poll
raise SystemExit(bridge.main())
"""

def message_id(sent_at):
    return str((int(sent_at * 1000) - 1420070400000) << 22)


class HooksCheck(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="codex-hook-fixture-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        assert self.root.is_relative_to(Path(tempfile.gettempdir()).resolve())
        self.env = {
            **os.environ,
            "AI_ROOM_HOME": str(self.root),
            "CODEX_THREAD_ID": SID,
            "PYTHONPATH": os.pathsep.join((str(REPO / "core"), str(CODEX))),
        }
        self.owner = self.root / "state" / "waiters" / f"{SID}.json"
        self.box = self.root / "state" / "inbox" / f"{SID}.jsonl"
        self.window = self.root / "state" / "codex-windows" / f"{SID}.json"
        self.put(self.root / "registry.json", {"version":1, "sessions":[
            {"side":"codex", "session":SID, "label":"Codex", "threads":[CHANNEL]},
        ]})

    def put(self, file, data):
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(json.dumps(data), "utf-8")

    def event(self, turn="test-turn", sid=SID, **spares):
        return json.dumps({"session_id":sid,"turn_id":turn,**spares})

    def run_hook(self, action, event, *opts, env=None, shim=True, bound=None):
        entry = ["-c",SHIM] if shim else [str(CODEX / "ai_room_codex.py")]
        binding = ["--bound-thread", bound] if bound else []
        argv = [PY, "-B", *entry, action, *binding, *opts]
        return subprocess.run(argv, input=event, cwd=REPO, env=env or self.env,
                              text=True, encoding="utf-8", capture_output=True, timeout=30)

    def inbox(self, *rows):
        self.box.parent.mkdir(parents=True, exist_ok=True)
        self.box.write_text("\n".join(map(json.dumps, rows)) + "\n", "utf-8")

    def test_binding_and_legacy_reentry_exit_quietly(self):
        for raw in [self.event(sid=OTHER), self.event(stop_hook_active=True)]:
            run = self.run_hook("wait", raw, "--lifetime", "85800")
            self.assertEqual((run.returncode, run.stdout, run.stderr),(0,"",""))
        self.assertFalse(self.owner.exists())

    def test_global_hooks_use_roster_and_isolate_pending_messages(self):
        second = OTHER
        unregistered = "00000000-0000-4000-8000-000000000003"
        self.put(self.root / "registry.json", {"version": 1, "sessions": [
            {"side": "codex", "session": SID, "label": "Codex", "threads": [CHANNEL]},
            {"side": "codex", "session": second, "label": "Codex-B", "threads": [OTHER_CHANNEL]},
            {"side": "claude", "session": unregistered, "label": "Claude", "threads": [CHANNEL]},
        ]})
        credential = self.root / "unexpected-preflight"
        for action in ("wait", "interrupt"):
            output = self.run_hook(action, self.event(sid=unregistered),
                                   env={**self.env, "CODEX_THREAD_ID": unregistered,
                                        "AI_ROOM_TEST_CREDENTIAL_FAILURE_MARKER": str(credential)})
            self.assertEqual((output.returncode, output.stdout, output.stderr), (0, "", ""))
        self.assertFalse(credential.exists())
        self.assertFalse((self.root / "state").exists())

        self.inbox({"channel": CHANNEL, "id": MID})
        second_box = self.box.with_name(f"{second}.jsonl")
        second_box.write_text(json.dumps({"channel": OTHER_CHANNEL, "id": MID}) + "\n", "utf-8")
        first = self.run_hook("wait", self.event(), "--lifetime", "2")
        self.assertIn(CHANNEL, json.loads(first.stdout)["reason"])
        self.assertNotIn(OTHER_CHANNEL, first.stdout)
        peer = self.run_hook("wait", self.event(sid=second), "--lifetime", "2",
                             env={**self.env, "CODEX_THREAD_ID": second})
        self.assertIn(OTHER_CHANNEL, json.loads(peer.stdout)["reason"])
        self.assertNotIn(CHANNEL, peer.stdout)
        self.assertTrue(self.box.exists())
        self.assertTrue(second_box.exists())
        rejected = self.run_hook("wait", self.event(sid=second), "--lifetime", "2",
                                 env={**self.env, "CODEX_THREAD_ID": second}, bound=SID)
        self.assertEqual((rejected.returncode, rejected.stdout, rejected.stderr), (0, "", ""))

    def test_missing_credential_bails_after_one_check(self):
        marker = self.root / "preflight.log"
        run = self.run_hook("wait", self.event(), "--lifetime", "85800",
                       env={**self.env, "AI_ROOM_TEST_CREDENTIAL_FAILURE_MARKER":str(marker)})
        self.assertEqual(run.returncode,0)
        self.assertIn("Discord 等待沒啟動",json.loads(run.stdout)["systemMessage"])
        self.assertTrue(run.stdout.isascii())
        self.assertEqual(marker.read_text("utf-8"),"check\n")
        self.assertFalse(self.owner.exists())

    def test_duplicate_or_expired_window_does_not_extend_deadline(self):
        self.inbox({"channel":CHANNEL,"id":MID})
        before = time.time()
        a = self.run_hook("wait", self.event())
        self.assertEqual(a.returncode,0)
        self.assertTrue(a.stdout.isascii())
        data = json.loads(a.stdout)
        self.assertEqual(data["decision"], "block")
        self.assertIn("--to", data["reason"])
        self.assertIn("Discord 上的人看不到", data["reason"])
        self.assertIn("只是收到就不用回", data["reason"])
        self.assertTrue(self.box.exists())
        window = json.loads(self.window.read_text("utf-8"))
        self.assertEqual(window["notified"][CHANNEL],int(MID))
        self.assertGreaterEqual(window["expires"], before + WINDOW)
        self.assertLessEqual(window["expires"], time.time() + WINDOW)
        window["expires"] = time.time()+0.1
        self.put(self.window, window)
        b = self.run_hook("wait", self.event(stop_hook_active=True))
        self.assertEqual((b.returncode,b.stdout,b.stderr),(0,"",""))
        self.assertEqual(json.loads(self.window.read_text("utf-8"))["expires"],window["expires"])

    def test_valid_new_message_renews_from_its_discord_time(self):
        now = int(time.time())
        earlier = message_id(now - 3600)
        fresh = message_id(now - 2)
        self.put(self.window, {
            "turn_id": "test-turn",
            "expires": now - 3600 + WINDOW,
            "notified": {CHANNEL: int(earlier)},
        })
        self.inbox({"channel": CHANNEL, "id": earlier}, {"channel": CHANNEL, "id": fresh})
        result = self.run_hook("wait", self.event(stop_hook_active=True), "--lifetime", "999999")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f"{CHANNEL} 有 1 則新訊息", json.loads(result.stdout)["reason"])
        window = json.loads(self.window.read_text("utf-8"))
        self.assertEqual(window["expires"], now - 2 + WINDOW)
        self.assertEqual(window["notified"][CHANNEL], int(fresh))

    def test_resume_pointer_survives_newer_messages_and_does_not_renew(self):
        self.put(self.root / "registry.json", {"version": 1, "sessions": [
            {"side": "codex", "session": SID, "label": "Codex", "threads": [CHANNEL, OTHER_CHANNEL]}]})
        now = int(time.time())
        missed = message_id(now - 180)
        previous = message_id(now - 90)
        resume = message_id(now - 1)
        expiry = now + WINDOW - 90
        self.put(self.window, {
            "turn_id": "test-turn",
            "expires": expiry,
            "notified": {CHANNEL: int(previous)},
        })
        current = {"channel": CHANNEL, "id": missed, "n": 3, "resume_id": resume}
        self.inbox(current, current)
        result = self.run_hook("wait", self.event(stop_hook_active=True))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f"{CHANNEL} 有 3 則待補讀", json.loads(result.stdout)["reason"])
        window = json.loads(self.window.read_text("utf-8"))
        self.assertEqual(window["expires"], expiry)
        self.assertEqual(window["notified"], {CHANNEL: int(previous), f"resume:{CHANNEL}": int(resume)})

        legacy = {"channel": OTHER_CHANNEL, "id": missed, "n": 2}
        human = {"channel": OTHER_CHANNEL, "id": resume, "human": True}
        self.inbox(current, legacy, human)
        result = self.run_hook("wait", self.event(stop_hook_active=True))
        reason = json.loads(result.stdout)["reason"]
        self.assertNotIn(f"{CHANNEL} 有", reason)
        self.assertIn(f"{OTHER_CHANNEL} 有 1 則新訊息、2 則待補讀", reason)
        window = json.loads(self.window.read_text("utf-8"))
        self.assertEqual(window["notified"][f"legacy-resume:{OTHER_CHANNEL}"], int(missed))
        self.assertEqual(window["expires"], now - 1 + WINDOW)

    def test_interrupt_rotates_owner_preserves_inbox_and_next_turn_runs(self):
        p = subprocess.Popen([PY, "-B", "-c", SHIM, "wait", "--lifetime", "12"],
                             stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                             cwd=REPO,env=self.env,text=True,encoding="utf-8")
        with p:
            try:
                p.stdin.write(self.event(turn="active-turn"))
                p.stdin.close()
                deadline = time.monotonic()+30
                while not self.owner.exists() and time.monotonic()<deadline:
                    time.sleep(0.02)
                self.assertTrue(self.owner.exists())
                before = json.loads(self.owner.read_text("utf-8"))
                self.assertEqual(before["turn_id"],"active-turn")
                stale = self.run_hook("interrupt", self.event(turn="earlier-turn"), shim=False)
                self.assertEqual(stale.returncode,0)
                self.assertEqual(json.loads(self.owner.read_text("utf-8"))["token"],before["token"])
                stop = self.run_hook("interrupt", self.event(turn="active-turn"), shim=False)
                self.assertEqual((stop.returncode,stop.stdout,stop.stderr),(0,"",""))
                self.inbox({"channel":CHANNEL,"id":MID})
                self.assertEqual(p.wait(timeout=30),0)
                self.assertEqual(p.stdout.read(),"")
                self.assertNotEqual(json.loads(self.owner.read_text("utf-8"))["token"],before["token"])
                new = self.run_hook("wait",self.event(turn="next-turn"),"--lifetime","3")
                self.assertEqual(json.loads(new.stdout)["decision"],"block")
                self.assertTrue(self.box.exists())
            finally:
                if p.poll() is None:
                    p.kill()

    def test_read_acknowledges_only_the_bound_chat_and_channel(self):
        self.inbox({"channel":CHANNEL,"id":MID},
                   {"channel":OTHER_CHANNEL,"id":"500000000000000002"})
        argv = [PY, "-B", "-c", SHIM, "read", "--thread", CHANNEL]
        out = subprocess.run(argv, cwd=REPO,env=self.env,text=True,encoding="utf-8",capture_output=True,timeout=30)
        self.assertEqual(out.returncode,0,out.stderr)
        self.assertIn("message",out.stdout)
        rows = [json.loads(line) for line in self.box.read_text("utf-8").splitlines()]
        self.assertEqual([row["channel"] for row in rows],[OTHER_CHANNEL])

    def test_read_catchup_is_not_notified_again_in_a_new_turn(self):
        self.inbox({
            "channel": CHANNEL, "id": MID, "n": 1,
            "resume_id": "500000000000000003",
        })
        first = self.run_hook("wait", self.event(), "--lifetime", "2")
        self.assertIn("1 則待補讀", json.loads(first.stdout)["reason"])
        read = subprocess.run([PY, "-B", "-c", SHIM, "read", "--thread", CHANNEL],
                              cwd=REPO, env=self.env, text=True, encoding="utf-8",
                              capture_output=True, timeout=30)
        self.assertEqual(read.returncode, 0, read.stderr)
        self.assertIn(MID, read.stdout)

        next_turn = self.run_hook("wait", self.event(turn="next-turn"), "--lifetime", "0.15")
        self.assertEqual((next_turn.returncode, next_turn.stdout, next_turn.stderr), (0, "", ""))


    def test_active_check_is_offline_scoped_and_deduplicated(self):
        self.put(self.root / "registry.json", {"version": 1, "sessions": [
            {"side": "codex", "session": SID, "label": "Codex", "threads": [CHANNEL, OTHER_CHANNEL]}]})
        credential = self.root / "unexpected-preflight"
        poller = self.root / "unexpected-poll"
        env = {
            **self.env,
            "AI_ROOM_TEST_CREDENTIAL_FAILURE_MARKER": str(credential),
            "AI_ROOM_TEST_POLLER_MARKER": str(poller),
        }
        newer = "500000000000000003"
        rows = [
            {"channel": CHANNEL, "id": newer, "human": True, "from": "owner display name"},
            {"channel": OTHER_CHANNEL, "id": MID, "human": "true", "content": "external text"},
        ]
        self.inbox(*rows)
        event = self.event(hook_event_name="PostToolUse", tool_name="Bash")
        for rejected in (
            self.run_hook("check", self.event(sid=OTHER), env=env),
            self.run_hook("check", self.event(sid=OTHER), env={**env, "CODEX_THREAD_ID": OTHER}),
            self.run_hook("check", event, env=env, bound=OTHER),
            self.run_hook("check", self.event(agent_id=OTHER), env=env),
        ):
            self.assertEqual((rejected.returncode, rejected.stdout, rejected.stderr), (0, "", ""))
        self.assertFalse((self.root / "state" / "codex-checks").exists())
        busy = self.root / "state" / "busy" / SID
        self.assertFalse(busy.parent.exists())

        first = self.run_hook("check", event, env=env)
        self.assertEqual((first.returncode, first.stderr), (0, ""))
        output = json.loads(first.stdout)
        self.assertEqual(set(output), {"hookSpecificOutput"})
        hook = output["hookSpecificOutput"]
        self.assertEqual(hook["hookEventName"], "PostToolUse")
        context = hook["additionalContext"]
        self.assertIn(f"擁有者訊息在 {CHANNEL} 有 1 則。請現在讀取", context)
        self.assertIn(f"AI 訊息在 {OTHER_CHANNEL} 有 1 則。手上這段工作完成後再讀取", context)
        self.assertNotIn("owner display name", context)
        self.assertNotIn("external text", context)
        self.assertTrue(busy.is_file())

        stale = time.time() - 900
        os.utime(busy, (stale, stale))
        repeated = self.run_hook("check", event, env=env)
        self.assertEqual((repeated.returncode, repeated.stdout, repeated.stderr), (0, "", ""))
        self.assertGreater(busy.stat().st_mtime, time.time() - 600)
        # A late-arriving older message still needs its own notification.
        self.inbox(*rows, {"channel": CHANNEL, "id": MID, "human": True})
        box_before = self.box.read_bytes()
        late = self.run_hook("check", event, env=env)
        self.assertEqual((late.returncode, late.stderr), (0, ""))
        context = json.loads(late.stdout)["hookSpecificOutput"]["additionalContext"]
        self.assertIn(f"擁有者訊息在 {CHANNEL} 有 1 則", context)
        self.assertNotIn(OTHER_CHANNEL, context)
        self.assertEqual(self.box.read_bytes(), box_before)
        self.assertFalse(self.window.exists())
        self.assertFalse(self.owner.exists())
        self.assertFalse(credential.exists())
        self.assertFalse(poller.exists())

    def test_check_gives_only_what_was_queued_for_this_registration(self):
        # B1F15, THE INBOX GATE: pending_items goes through it too.
        self.put(self.root / "registry.json", {"version": 1, "sessions": [
            {"side": "codex", "session": SID, "label": "Codex", "threads": [CHANNEL], "reg": "b" * 32}]})
        self.inbox({"channel": OTHER_CHANNEL, "id": MID, "human": True, "reg": "a" * 32},  # an earlier registration's
                   {"channel": OTHER_CHANNEL, "id": "500000000000000002", "human": True},  # an older build's: before
                   {"channel": CHANNEL, "id": "500000000000000003", "reg": "b" * 32},
                   {"channel": OTHER_CHANNEL, "id": "500000000000000004", "reg": "b" * 32})  # outside this registration's threads
        out = self.run_hook("check", self.event(hook_event_name="PostToolUse", tool_name="Bash"))
        self.assertEqual((out.returncode, out.stderr), (0, ""))
        context = json.loads(out.stdout)["hookSpecificOutput"]["additionalContext"]
        self.assertIn(f"AI 訊息在 {CHANNEL} 有 1 則", context)
        self.assertNotIn(OTHER_CHANNEL, context)
        self.assertNotIn("擁有者訊息", context)

    def test_active_check_runs_through_windows_template_without_repeating_stop(self):
        hook_dir = self.root / "installed room"
        hook_dir.mkdir()
        for name in ("codex_hook.cmd", "ai_room_codex.py"):
            shutil.copyfile(CODEX / name, hook_dir / name)
        template = json.loads((CODEX / "hooks.template.json").read_text("utf-8"))
        command = template["hooks"]["PostToolUse"][0]["hooks"][0]["commandWindows"]
        cmd = (Path(os.environ["SystemRoot"]) / "System32" / "cmd.exe").as_posix()
        command = (command.replace("__CMD_EXE__", cmd)
                   .replace("__AI_ROOM_DIR__", hook_dir.as_posix())
                   .replace("__PYTHON_EXE__", Path(PY).as_posix()))
        window = {"turn_id": "test-turn", "expires": time.time() + WINDOW,
                  "notified": {CHANNEL: int(MID)}}
        self.put(self.window, window)
        self.inbox({"channel": CHANNEL, "id": MID},
                   {"channel": OTHER_CHANNEL, "id": MID, "human": True})
        powershell = Path(os.environ["SystemRoot"]) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
        argv = [str(powershell), "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", command]
        result = subprocess.run(argv, input=self.event(hook_event_name="PostToolUse"),
                                cwd=REPO, env=self.env, text=True, encoding="utf-8",
                                capture_output=True, timeout=30)

        self.assertEqual((result.returncode, result.stderr), (0, ""))
        context = json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"]
        self.assertIn(OTHER_CHANNEL, context)
        self.assertNotIn(CHANNEL, context)
        self.assertEqual(json.loads(self.window.read_text("utf-8")), window)
        self.assertTrue((self.root / "state" / "busy" / SID).is_file())

        without_env_thread = subprocess.run(argv, input=self.event(turn="no-env", hook_event_name="PostToolUse"),
                                            cwd=REPO, env={**self.env, "CODEX_THREAD_ID": ""},
                                            text=True, encoding="utf-8", capture_output=True, timeout=30)
        self.assertEqual((without_env_thread.returncode, without_env_thread.stderr), (0, ""))
        self.assertIn(OTHER_CHANNEL, json.loads(without_env_thread.stdout)["hookSpecificOutput"]["additionalContext"])

        self.box.unlink()
        (hook_dir / "ai_room_codex.py").write_text("raise RuntimeError('Python should not be started')\n", "utf-8")
        empty = subprocess.run(argv, input=self.event(hook_event_name="PostToolUse"),
                               cwd=REPO, env=self.env, text=True, encoding="utf-8", capture_output=True, timeout=30)
        self.assertEqual((empty.returncode, empty.stdout, empty.stderr), (0, "", ""))

    def test_argument_error_and_missing_runner_cannot_continue(self):
        failed = subprocess.run([PY,"-B",str(CODEX/"ai_room_codex.py"),"wait","--lifetime","bad"],cwd=REPO,env=self.env,
                                text=True,encoding="utf-8",capture_output=True,timeout=30)
        self.assertEqual(failed.returncode,1)
        self.assertEqual(failed.stdout,"")
        wrapper = self.root / "codex_hook.cmd"
        shutil.copyfile(CODEX / wrapper.name, wrapper)
        cmd = str(Path(os.environ["SystemRoot"]) / "System32" / "cmd.exe")
        run = [cmd,"/d","/c","call",str(wrapper),"wait",PY,str(WINDOW)]
        a = subprocess.run(run,cwd=REPO,env=self.env,capture_output=True,timeout=30)
        self.assertEqual((a.returncode,a.stdout),(0,b""))
        (self.root / "ai_room_codex.py").write_text("raise SystemExit(2)\n","utf-8")
        b = subprocess.run(run,cwd=REPO,env=self.env,capture_output=True,timeout=30)
        self.assertEqual((b.returncode,b.stdout),(0,b""))
        old = subprocess.run([*run[:6], SID, *run[6:]],cwd=REPO,env=self.env,
                             capture_output=True,timeout=30)
        self.assertEqual((old.returncode,old.stdout),(0,b""))

if __name__ == "__main__":
    unittest.main()
