"""E1, THE FOLLOW (core/ai_room.py): the Claude desktop app can give a conversation a new id; its
registration follows it, by the app session id every hook and command of the conversation gets in
its environment. Real hooks (cmd_wait, cmd_check, ai_room_check.py), commands (main) and collector
rounds (poll_once) against a fake Discord, each test in a shared folder of its own.

    python -m unittest tests.test_follow -v
"""
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

REPO = Path(__file__).resolve().parent.parent

# Where these tests run must not decide them: inside the desktop app this process has an app session
# and a conversation id of its own.
for name in ("CLAUDE_CODE_SESSION_ID", "CLAUDE_CODE_HOST_SESSION_ID", "CODEX_THREAD_ID", "CLAUDE_PID"):
    os.environ.pop(name, None)

MAIN, T1, T2 = "200000000000000001", "200000000000000003", "200000000000000006"
JJ, CL = "300000000000000001", "400000000000000001"
OLD = "11111111-aaaa-4bbb-8ccc-00000000000a"
NEW = "11111111-aaaa-4bbb-8ccc-00000000000b"
THIRD = "11111111-aaaa-4bbb-8ccc-00000000000c"
OTHER = "22222222-aaaa-4bbb-8ccc-000000000001"
HOST, HOST2 = "local_0a0a0a0a-1111-4222-8333-444444444444", "local_0b0b0b0b-1111-4222-8333-444444444444"
LINE = "[Discord 登記]"


@contextmanager
def conversation(sid, host=HOST):
    """The environment a hook or command of conversation `sid` runs in (no app session: host None)."""
    env = {"CLAUDE_CODE_SESSION_ID": sid, **({"CLAUDE_CODE_HOST_SESSION_ID": host} if host else {})}
    with patch.dict(os.environ, env):
        if not host:
            os.environ.pop("CLAUDE_CODE_HOST_SESSION_ID", None)
        yield


def fresh_core(home):
    """A copy of the core of its own, with its shared folder at `home`."""
    with patch.dict(os.environ, {"AI_ROOM_HOME": str(home)}):
        spec = importlib.util.spec_from_file_location("ai_room_fresh", REPO / "core" / "ai_room.py")
        core = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(core)
    return core


class FakeHost:
    def alive(self):
        return True


class Fixture(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="airoom-follow-"))
        self.core = c = fresh_core(self.home)
        (self.home / "config.json").write_text(json.dumps({
            "guild": "1", "main": MAIN, "humans": [JJ], "allow": [JJ, CL], "machine": "T",
            "sides": {"claude": {"bot_id": CL, "token_file": ""}}}), "utf-8")
        self.msgs, self.n, self.calls, self.during = {}, 0, [], None
        c.token_for = lambda side: "tok"
        c.api = self.fake_api
        c._labels_elsewhere = lambda side, strict=False: {}
        c._check_threads = lambda side, threads: None
        self.started_by_app = c._started_by_app  # the real one
        c._started_by_app = lambda: True
        c.Host = FakeHost
        self.entry = {"side": "claude", "session": OLD, "label": "Claude-甲", "aliases": ["監督"],
                      "threads": ["main", T1], "note": "負責監督", "joined": "2026-12-01T10:00:00+0800",
                      "reg": "r1", "host": HOST}
        self.registry([self.entry])

    def tearDown(self):
        shutil.rmtree(self.home, ignore_errors=True)

    # -- the shared folder -------------------------------------------------------------------

    def registry(self, sessions=None):
        path = self.home / "registry.json"
        if sessions is not None:
            path.write_text(json.dumps({"version": 1, "sessions": sessions}, ensure_ascii=False), "utf-8")
        return json.loads(path.read_text("utf-8"))["sessions"]

    def state(self, *parts):
        return self.core.STATE.joinpath(*parts)

    def queue(self, sid, *ids, reg="r1", channel=MAIN):
        for mid in ids:
            self.core.deliver(sid, {"channel": channel, "main": channel == MAIN, "id": mid, "from": "jj",
                                    "tag": "", "human": True}, reg)

    def lines(self, sid):
        box = self.core.inbox_path(sid)
        return [json.loads(x)["id"] for x in box.read_text("utf-8").splitlines()] if box.exists() else []

    def taken(self, sid):
        return [it["id"] for it in self.core.take_inbox(sid)]

    # -- a fake Discord ------------------------------------------------------------------------

    def fake_api(self, token, method, path, body=None, files=None):
        self.calls.append((method, path))
        if self.during is not None:
            self.during(method, path)
        if path.startswith("/guilds/1/threads/active"):
            return {"threads": [{"id": t, "parent_id": MAIN} for t in (T1, T2)]}
        if path.startswith("/guilds/1/roles"):
            return []
        if method != "GET":
            return {"id": "999", "name": "x"}
        listed = self.msgs.get(path.split("/")[2], [])
        if "after=" not in path:
            return sorted(listed, key=lambda m: -int(m["id"]))[:1]
        after = int(path.split("after=")[1].split("&")[0])
        return [m for m in listed if int(m["id"]) > after][:50]

    def say(self, channel, text, author=JJ):
        self.n += 1
        mid = str(int(self.core._snowflake_at(time.time())) + 1000 + self.n)
        self.msgs.setdefault(channel, []).append(
            {"id": mid, "author": {"id": author, "username": "jj" if author == JJ else "claude-bot"},
             "content": text, "type": 0})
        return mid

    def poll(self):
        self.core.poll_once("claude")

    def control(self, **change):
        path = self.state("control-claude.json")
        ctl = self.core.read_json(path, {})
        if change:
            ctl.update(change)
            self.core.write_json(path, ctl)
        return ctl

    # -- hooks and commands of a conversation --------------------------------------------------

    def check(self, sid, host=HOST):
        """The look after a step (cmd_check): what it tells the conversation, "" when nothing."""
        out = io.StringIO()
        with conversation(sid, host), redirect_stdout(out):
            self.assertEqual(self.core.cmd_check(None, {"session_id": sid, "hook_event_name": "PostToolUse"}), 0)
        return json.loads(out.getvalue())["hookSpecificOutput"]["additionalContext"] if out.getvalue() else ""

    def wait(self, sid, host=HOST, lifetime=2.5):
        """The end of a turn (cmd_wait) while an always-on collector runs: (exit code, what it says)."""
        held = self.core.try_lock(self.state("receiver-claude.lock"))  # so the waiter itself never collects
        err = io.StringIO()
        try:
            with conversation(sid, host), patch.object(self.core, "read_event", lambda: {"session_id": sid}), \
                    redirect_stderr(err):
                code = self.core.cmd_wait(SimpleNamespace(side="claude", lifetime=lifetime))
        finally:
            if held is not None:
                held.close()
        return code, err.getvalue()

    def run_main(self, sid, *argv, host=HOST):
        """A command typed in conversation `sid`: (exit code or message, stdout, stderr)."""
        out, err = io.StringIO(), io.StringIO()
        with conversation(sid, host), patch.object(sys, "argv", ["ai_room.py", *argv]), \
                redirect_stdout(out), redirect_stderr(err):
            try:
                code = self.core.main()
            except SystemExit as stop:
                code = stop.code
        return code, out.getvalue(), err.getvalue()

    def follow(self, sid=NEW, host=HOST):
        with conversation(sid, host):
            return self.core._follow("claude", sid)


class Follows(Fixture):
    def test_the_entry_moves_to_the_new_id_and_keeps_everything(self):
        self.assertEqual(self.check(NEW), LINE + " 這個對話的編號被 App 換過，名牌 [Claude-甲] 已自動跟到新的編號，"
                         "不用重新登記；換編號前還沒讀的訊息現在會出現。")
        [now] = self.registry()
        self.assertEqual(now["session"], NEW)
        kept = ("side", "label", "aliases", "threads", "note", "joined", "reg", "host")
        self.assertEqual({k: now[k] for k in kept}, {k: self.entry[k] for k in kept})
        self.assertEqual([w["session"] for w in now["was"]], [OLD], "the id it had, for a person to see")
        self.assertIsNone(self.core.find("claude", OLD), "the old id is off the registry")

    def test_a_turn_end_follows_and_waits(self):
        self.queue(OLD, "1")
        code, said = self.wait(NEW)
        self.assertEqual(code, self.core.WAKE, "it waits under the new id and is woken by what was queued")
        self.assertIn("[Discord 喚醒]", said)
        self.assertEqual(self.registry()[0]["session"], NEW)

    def test_a_command_follows_before_it_decides(self):
        code, out, err = self.run_main(NEW, "send", "hello", "--to", "Codex")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("已送出", out)
        self.assertIn(("POST", f"/channels/{MAIN}/messages"), self.calls)
        self.assertEqual(self.registry()[0]["session"], NEW)
        for argv in (("join", "--threads", T2), ("part", "--threads", T2), ("join-room", "--threads", T2, "--quiet"),
                     ("read", "--limit", "1"), ("react", "--message", "5"), ("new-thread", "--name", "x")):
            with self.subTest(command=argv[0]):
                self.registry([self.entry])
                code, out, err = self.run_main(NEW, *argv)
                self.assertEqual(code, 0, out + err)
                self.assertEqual([s["session"] for s in self.registry()], [NEW])
                self.assertEqual(self.registry()[0]["label"], "Claude-甲")

    def test_registering_again_in_the_new_conversation_keeps_its_tag(self):
        code, out, _ = self.run_main(NEW, "register", "--label", "Claude-甲", "--threads", "main")
        self.assertEqual(code, 0)
        [now] = self.registry()
        self.assertEqual((now["session"], now["reg"], now["aliases"]), (NEW, "r1", ["監督"]))

    def test_inbox_items_come_along_in_order_none_lost_none_doubled(self):
        self.queue(OLD, "1", "2", "3")
        self.follow()
        self.assertEqual(self.lines(NEW), ["1", "2", "3"])
        self.assertFalse(self.core.inbox_path(OLD).exists())
        self.assertEqual(self.taken(NEW), ["1", "2", "3"], "the registration is the same one: the gate gives them")
        self.assertEqual(self.taken(NEW), [])

    def test_items_carried_later_come_before_what_the_new_id_has(self):
        self.follow()
        self.queue(NEW, "7")
        self.queue(OLD, "5", "6")  # by a round of the collector that began before the move
        self.follow()  # any hook or command of the conversation carries what lies under the old id
        self.assertEqual(self.taken(NEW), ["5", "6", "7"])
        self.assertEqual(list(self.state("inbox").glob("*")), [], "all taken, none left under either id")

    def test_a_take_cut_short_under_the_old_id_comes_along(self):
        self.queue(OLD, "1")
        box = self.core.inbox_path(OLD)
        os.replace(box, box.with_name(f"{box.name}.999999.taking"))  # its process is gone
        self.queue(OLD, "2")
        self.follow()
        self.assertEqual(self.taken(NEW), ["1", "2"])

    def test_what_its_hooks_keep_comes_along(self):
        c = self.core
        c._mark_read(OLD, T1, ["11", "12"])
        c._note_notified(OLD, [{"channel": T1, "id": "21", "from": "x", "tag": "Codex", "reg": "r1"}])
        c._note_woke(OLD, [{"channel": T1, "id": "21"}], 5.0)
        c.write_json(self.state("waiters", f"{OLD}.json"), {"token": "t", "pid": 1, "started": 1.0})
        self.state("busy").mkdir(parents=True, exist_ok=True)
        self.state("busy", OLD).write_text("", "utf-8")
        self.follow()
        self.assertEqual(c.read_json(self.state("read", f"{NEW}.json"), {}), {T1: ["11", "12"]})
        self.assertEqual(list(c.read_json(self.state("notified", f"{NEW}.json"), {})), [f"{T1}:21"])
        self.assertEqual([w["ids"] for w in c.read_json(self.state("woke", f"{NEW}.json"), {})["wakes"]], [[f"{T1}:21"]])
        self.assertEqual(c.read_json(self.state("waiters", f"{NEW}.json"), {})["token"], "t")
        self.assertTrue(self.state("busy", NEW).exists())
        left = [p.name for p in self.core.STATE.rglob("*") if OLD in p.name]
        self.assertEqual(left, [], "nothing stays under the old id")
        self.assertEqual([it["id"] for it in c._unread_notices(NEW, 0)], ["21"], "its reminder comes under the new id")

    def test_what_the_new_id_already_has_is_joined_with_it(self):
        c = self.core
        self.follow()
        c._mark_read(NEW, T1, ["13"])
        c._note_notified(NEW, [{"channel": T1, "id": "22", "from": "x", "tag": "", "reg": "r1"}])
        c._mark_read(OLD, T1, ["11", "13"])  # a hook of the old id wrote once more
        c._note_notified(OLD, [{"channel": T1, "id": "21", "from": "x", "tag": "", "reg": "r1"}])
        self.follow()
        self.assertEqual(c.read_json(self.state("read", f"{NEW}.json"), {})[T1], ["11", "13"])
        self.assertEqual(sorted(c.read_json(self.state("notified", f"{NEW}.json"), {})), [f"{T1}:21", f"{T1}:22"])
        self.assertFalse(self.state("read", f"{OLD}.json").exists() or self.state("notified", f"{OLD}.json").exists())

    def test_a_second_change_keeps_both_earlier_ids(self):
        self.follow(NEW)
        self.queue(NEW, "1")
        self.follow(THIRD)
        [now] = self.registry()
        self.assertEqual((now["session"], [w["session"] for w in now["was"]]), (THIRD, [OLD, NEW]))
        self.assertEqual(self.taken(THIRD), ["1"])

    def test_the_trail_is_short(self):
        ids = [f"33333333-aaaa-4bbb-8ccc-{n:012d}" for n in range(23)]
        for sid in ids:
            self.follow(sid)
        [now] = self.registry()
        self.assertEqual(now["session"], ids[-1])
        self.assertEqual([w["session"] for w in now["was"]], ids[-21:-1], "the last twenty")

    def test_the_line_is_said_once(self):
        self.follow()
        self.assertIn(LINE, self.check(NEW))
        self.assertEqual(self.check(NEW), "")
        self.assertEqual(self.wait(NEW, lifetime=1.2), (0, ""))

    def test_the_line_comes_with_the_mail_and_the_usual_words_stay(self):
        self.queue(OLD, "1")
        said = self.check(NEW)
        usual = self.core.summary([{"channel": MAIN, "main": True, "id": "1", "from": "jj", "tag": "", "human": True,
                                    "reg": "r1"}], busy=True)
        self.assertEqual(said.split("\n")[0], usual)
        self.assertTrue(said.split("\n")[1].startswith(LINE))
        self.assertEqual(self.check(NEW), "")

    def test_a_wake_says_it_once(self):
        self.follow()
        self.queue(NEW, "1")
        code, said = self.wait(NEW)
        self.assertEqual((code, said.count(LINE)), (self.core.WAKE, 1))
        self.assertTrue(said.startswith("[Discord 喚醒]"))
        self.queue(NEW, "2")
        self.assertNotIn(LINE, self.wait(NEW)[1])

    def test_nothing_goes_to_discord_and_no_network_is_used(self):
        def no_network(*a, **k):
            raise AssertionError("the network was used")
        self.queue(OLD, "1")
        with patch.object(self.core, "api", no_network), patch("urllib.request.urlopen", no_network), \
                patch("socket.create_connection", no_network), patch.object(self.core, "publish_roster", no_network), \
                patch.object(self.core, "sync_roles", no_network):
            self.assertIn(LINE, self.check(NEW))
            self.assertEqual(self.wait(THIRD, lifetime=1.2), (0, ""))
        self.assertEqual(self.registry()[0]["session"], THIRD)
        self.assertEqual(self.calls, [])


class Stamp(Fixture):
    def test_an_entry_of_an_older_build_gets_its_app_session_once(self):
        del self.entry["host"]
        self.registry([self.entry])
        saves = []
        real = self.core.save
        self.core.save = lambda data: (saves.append(1), real(data))[1]
        self.assertEqual(self.check(OLD), "")
        self.assertEqual((self.registry()[0]["host"], len(saves)), (HOST, 1))
        files = self.home / "registry.json", self.state("claude-host", f"{HOST}.json")
        before = [(f.read_bytes(), f.stat().st_mtime_ns) for f in files]
        for _ in range(3):
            self.assertEqual(self.check(OLD), "")
            self.assertEqual(self.wait(OLD, lifetime=1.2), (0, ""))
        self.assertEqual(len(saves), 1)
        self.assertEqual([(f.read_bytes(), f.stat().st_mtime_ns) for f in files], before, "nothing written again")
        self.assertEqual(self.run_main(OLD, "join", "--threads", "main")[0], 0)
        self.assertEqual(len(saves), 2, "only the command itself wrote once more")

    def test_a_new_registration_has_it_from_the_start(self):
        self.registry([])
        self.assertEqual(self.run_main(NEW, "join-room", "--label", "Claude-乙", "--quiet")[0], 0)
        self.assertEqual(self.registry()[0]["host"], HOST)
        self.registry([])
        self.assertEqual(self.run_main(NEW, "register", "--label", "Claude-乙", "--threads", "main")[0], 0)
        self.assertEqual(self.registry()[0]["host"], HOST)

    def test_no_app_session_id_changes_nothing(self):
        before = (self.home / "registry.json").read_bytes()
        self.assertEqual(self.check(NEW, host=None), "")
        self.assertEqual(self.wait(NEW, host=None), (0, ""))
        self.assertEqual(self.check(OLD, host=None), "")
        self.assertEqual((self.home / "registry.json").read_bytes(), before)
        self.assertFalse(self.state("claude-host").exists())
        del self.entry["host"]
        self.registry([self.entry])
        self.assertEqual(self.run_main(OLD, "join", "--threads", T2, host=None)[0], 0)
        self.assertNotIn("host", self.registry()[0], "a terminal conversation's entry stays as it was")

    def test_a_session_given_with_session_is_never_stamped(self):
        other = {"side": "claude", "session": OTHER, "label": "Claude-乙", "threads": ["main"]}
        self.registry([self.entry, other])
        self.assertEqual(self.run_main(OLD, "join", "--session", OTHER, "--threads", T2)[0], 0)
        self.assertEqual(self.run_main(OLD, "join-room", "--session", OTHER, "--threads", T1, "--quiet")[0], 0)
        self.assertEqual(self.run_main(OLD, "register", "--session", THIRD, "--label", "Claude-丙", "--threads", "main")[0], 0)
        by = {s["session"]: s for s in self.registry()}
        self.assertEqual(by[OTHER]["threads"], ["main", T2, T1])
        self.assertNotIn("host", by[OTHER], "the caller's app session says nothing about another conversation")
        self.assertNotIn("host", by[THIRD])
        self.assertEqual(by[OLD]["host"], HOST)


class Refuses(Fixture):
    def unchanged(self, sessions=None):
        self.assertEqual(self.registry(), sessions or [self.entry])

    def test_another_app_session_does_not_move(self):
        self.queue(OLD, "1")
        self.assertEqual(self.check(NEW, host=HOST2), "")  # the owner forked the conversation in the app
        self.assertEqual(self.wait(NEW, host=HOST2), (0, ""))
        self.unchanged()
        self.assertEqual(self.lines(OLD), ["1"], "the original keeps its tag and its mail")
        code, out, _ = self.run_main(NEW, "send", "hello", "--to", "Codex", host=HOST2)
        self.assertIn("這個對話還沒登記名牌", code)
        self.assertEqual(self.calls, [], "nothing was sent")

    def test_two_entries_with_the_app_session_do_not_move(self):
        two = [self.entry, {**self.entry, "session": OTHER, "label": "Claude-乙", "reg": "r2"}]
        self.registry(two)
        self.assertEqual(self.check(NEW), "")
        self.assertEqual(self.wait(NEW), (0, ""))
        self.unchanged(two)

    def test_an_entry_of_the_other_side_does_not_move(self):
        self.entry["side"] = "codex"
        self.registry([self.entry])
        self.assertEqual(self.check(NEW), "")
        self.unchanged()

    def test_a_late_hook_of_the_old_id_does_not_pull_it_back(self):
        self.follow()
        moved = self.registry()
        self.queue(OLD, "9")  # a round of the collector that began before the move
        self.assertEqual(self.wait(OLD), (0, ""), "it ends quietly")
        self.assertEqual(self.check(OLD), "")
        self.assertEqual(self.run_main(OLD, "send", "hello", "--to", "Codex")[1], "")
        self.unchanged(moved)
        self.assertEqual(self.taken(OLD), [], "and takes nothing")
        self.assertEqual(self.lines(OLD), ["9"])
        self.assertIn("1 則", self.check(NEW), "the mail reaches the conversation, under the id it has now")
        self.assertIn(OLD, self.core.read_json(self.state("claude-host", f"{HOST}.json"), {})["not"])

    def test_a_waiter_of_the_old_id_ends_by_itself(self):
        done = {}
        held = self.core.try_lock(self.state("receiver-claude.lock"))
        self.addCleanup(held.close)

        def move_then_queue(seconds):  # the id changes while the old id's waiter sleeps
            self.follow()
            self.queue(OLD, "9")
            done["moved"] = time.time()
        real_sleep = self.core.time.sleep
        calls = []

        def sleep(seconds):
            calls.append(seconds)
            if len(calls) == 1:
                move_then_queue(seconds)
            real_sleep(0.05)
        with conversation(OLD), patch.object(self.core, "read_event", lambda: {"session_id": OLD}), \
                patch.object(self.core.time, "sleep", sleep), redirect_stderr(io.StringIO()) as err:
            code = self.core.cmd_wait(SimpleNamespace(side="claude", lifetime=30.0))
        self.assertEqual((code, err.getvalue()), (0, ""))
        self.assertLess(len(calls), 5, "it ended at once, long before its time was up")
        self.assertEqual(self.lines(OLD), ["9"], "what was queued under the old id was not swallowed")
        self.assertEqual(self.registry()[0]["session"], NEW)

    def test_an_item_taken_just_as_the_id_changes_is_put_back(self):
        self.queue(OLD, "1")
        real = self.core.registry_now
        reads = []

        def registry_now():
            data = real()
            reads.append(1)
            if len(reads) == 1:  # the old id's hook has read the registry; now the id changes
                self.entry.update(session=NEW, was=[{"session": OLD, "until": "x"}])
                self.registry([self.entry])
            return data
        with patch.object(self.core, "registry_now", registry_now):
            self.assertEqual(self.taken(OLD), [])
        self.assertEqual(self.lines(OLD), ["1"], "whole, for the id the conversation has now")
        self.assertIn("1 則", self.check(NEW))

    def test_a_session_given_with_session_never_moves(self):
        code, out, _ = self.run_main(NEW, "join", "--session", NEW, "--threads", T2)
        self.assertIn("還沒登記", code)
        self.unchanged()
        self.assertEqual(self.run_main(NEW, "leave-room", "--session", OLD, "--quiet")[0], 0)  # the manual way back
        self.assertEqual(self.registry(), [], "the old entry was taken off as asked, not moved first")
        self.assertEqual(self.run_main(NEW, "join-room", "--label", "Claude-甲", "--quiet")[0], 0)
        [now] = self.registry()
        self.assertEqual((now["session"], now["label"], now["host"]), (NEW, "Claude-甲", HOST))
        self.assertNotIn("was", now)

    def test_the_way_back_by_hand_on_the_codex_side(self):
        del self.entry["host"]
        self.entry["side"] = "codex"  # a Codex conversation's entry never follows: the skill names this way
        self.registry([self.entry])
        self.assertEqual(self.run_main(NEW, "leave-room", "--session", OLD, "--side", "codex", "--quiet")[0], 0)
        self.assertEqual(self.registry(), [])

    def test_an_old_entry_without_an_app_session_is_left_alone(self):
        del self.entry["host"]
        self.registry([self.entry])
        self.queue(OLD, "1")
        self.assertEqual(self.check(NEW), "")
        self.assertEqual(self.wait(NEW), (0, ""))
        self.unchanged()
        self.assertEqual(self.lines(OLD), ["1"])
        code, out, _ = self.run_main(NEW, "send", "hello", "--to", "Codex")
        self.assertEqual(code.splitlines(), [
            "這個對話還沒登記名牌：先用 join-room 登記，或用 --as <名牌>。",
            "如果它原本有名牌（對話編號被換掉就會這樣，`list` 看得到舊編號）：先 "
            "leave-room --session <舊編號> --side claude，再 join-room --label <原名牌>。"])
        self.assertNotIn("Claude-甲", code, "which tag was its own is not guessed")
        self.assertEqual(self.calls, [])

    def test_a_claude_started_inside_a_conversation_does_not_take_the_tag(self):
        self.core._started_by_app = lambda: False
        self.queue(OLD, "1")
        self.assertEqual(self.check(NEW), "")
        self.assertEqual(self.wait(NEW), (0, ""))
        self.unchanged()
        self.assertEqual(self.lines(OLD), ["1"])
        note = self.core.read_json(self.state("claude-host", f"{HOST}.json"), {})
        self.assertEqual((note["not"], note["refused"]["session"]), ([NEW], NEW), "said why, for a person to read")

    def test_which_program_was_started_by_the_app(self):
        me = os.getpid()
        app = {1: (0, "explorer.exe"), 2: (1, "claude.exe"), 3: (2, "claude.exe"), 4: (3, "claude.exe"),
               5: (4, "cmd.exe")}
        cases = (("a hook of the app's own conversation", {**app, me: (5, "python.exe")}, None, True),
                 ("a claude started from a shell inside it", {**app, 6: (5, "claude.exe"), 7: (6, "cmd.exe"),
                                                              me: (7, "python.exe")}, None, False),
                 ("the same, started through node", {**app, 6: (5, "node.exe"), 7: (6, "cmd.exe"),
                                                    me: (7, "python.exe")}, "6", False),
                 ("a claude in a terminal", {1: (0, "explorer.exe"), 2: (1, "powershell.exe"), 3: (2, "claude.exe"),
                                           me: (3, "python.exe")}, None, False),
                 ("the list cannot be read", {}, None, False))
        for name, table, named, want in cases:
            with self.subTest(name), patch.object(self.core, "_processes", lambda t=table: t), \
                    patch.dict(os.environ, {"CLAUDE_PID": named} if named else {}):
                if os.name == "nt":
                    self.assertIs(self.started_by_app(), want)


class Collected(Fixture):
    """What only the collector writes is carried by the collector, at the start of a round."""

    def setUp(self):
        super().setUp()
        self.registry([self.entry, {"side": "claude", "session": "S0", "label": "Claude-乙", "threads": ["main", T1]}])
        for ch in (MAIN, T1, T2):
            self.say(ch, "earlier")
        self.core.publish_roster = lambda side: None
        self.poll()  # the first look: where each channel is
        self.held = str(int(self.core._snowflake_at(time.time())) + 500)
        self.times = [time.time() - 900, time.time() - 600]
        self.control(paused={OLD: {"at": self.held, "why": "test"}}, wakes={OLD: list(self.times)},
                     warned={OLD: self.times[0]},
                     missed={OLD: {T1: {"id": self.held, "n": 1, "ids": [self.held], "reg": "r1"}}})
        self.core.write_json(self.state("marks-claude.json"), {
            self.held: {"ch": T1, "waiting": [OLD, "S0"], "alert": [OLD], "t": time.time(), "queued": True}})
        self.core._claim(f"unread-{OLD}-{T1}", self.held)

    def ai(self, channel, text):
        return self.say(channel, f"[Claude-乙]→[全部]：{text}", author=CL)

    def carried(self, extra_missed=()):
        ctl = self.control()
        self.assertEqual(ctl["paused"], {NEW: {"at": self.held, "why": "test"}}, "the owner's pause holds")
        self.assertEqual(ctl["wakes"], {NEW: self.times}, "the count does not start over")
        self.assertEqual(ctl["warned"], {NEW: self.times[0]})
        self.assertEqual(ctl["missed"], {NEW: {T1: {"id": [self.held, *extra_missed][-1], "n": 1 + len(extra_missed),
                                                    "ids": [self.held, *extra_missed], "reg": "r1"}}})
        marks = self.core.read_json(self.state("marks-claude.json"), {})
        self.assertEqual((marks[self.held]["waiting"], marks[self.held]["alert"]), ([NEW, "S0"], [NEW]))
        self.assertEqual([p.name for p in self.state("claims").glob("unread-*")], [f"unread-{NEW}-{T1}"])
        self.assertNotIn(OLD, json.dumps(ctl) + json.dumps(marks))

    def test_paused_wake_counts_and_missed_come_along(self):
        self.follow()
        self.assertEqual(self.control()["paused"], {OLD: {"at": self.held, "why": "test"}},
                         "the move itself leaves the collector's file alone")
        self.poll()
        self.carried()
        more = self.ai(T1, "said while it is still paused")
        self.poll()
        self.assertEqual(self.lines(NEW), [], "held as before the change")
        self.carried([more])
        self.say(MAIN, "!繼續")
        self.poll()
        items = self.core.take_inbox(NEW)
        self.assertEqual([(it["channel"], it["ids"]) for it in items if "n" in it], [(T1, [self.held, more])])
        self.assertEqual(len(items), 2, "what it missed, and the owner's switch")

    def test_what_named_it_while_held_under_both_ids_is_one_record(self):
        """THE DIRECT NAME is kept message by message in what a pause holds: joined as the ids are."""
        later = str(int(self.held) + 4096)
        self.control(missed={
            OLD: {T1: {"id": self.held, "n": 1, "ids": [self.held], "reg": "r1", "direct": {self.held: ["Claude-甲"]}}},
            NEW: {T1: {"id": later, "n": 1, "ids": [later], "reg": "r1", "direct": {later: ["監督"]}}}})
        self.follow()
        self.poll()
        self.assertEqual(self.control()["missed"], {NEW: {T1: {
            "id": later, "n": 2, "ids": [self.held, later], "reg": "r1",
            "direct": {self.held: ["Claude-甲"], later: ["監督"]}}}})

    def test_what_was_held_under_both_ids_is_kept_whole_beyond_two_hundred(self):
        """Nothing of what a pause holds is cut when two ids are joined (there was a limit of 200)."""
        first = [str(int(self.held) + 4096 * i) for i in range(1, 151)]
        second = [str(int(self.held) + 4096 * i) for i in range(151, 301)]
        self.control(missed={
            OLD: {T1: {"id": first[-1], "n": 150, "ids": first, "reg": "r1", "direct": {first[0]: ["Claude-甲"]}}},
            NEW: {T1: {"id": second[-1], "n": 150, "ids": second, "reg": "r1", "direct": {second[-1]: ["監督"]}}}})
        self.follow()
        self.poll()
        self.assertEqual(self.control()["missed"], {NEW: {T1: {
            "id": second[-1], "n": 300, "ids": first + second, "reg": "r1",
            "direct": {first[0]: ["Claude-甲"], second[-1]: ["監督"]}}}})

    def test_the_id_changes_while_a_poll_is_in_progress(self):
        mail = self.say(MAIN, "for everyone here, said just before the id changed")
        more = self.ai(T1, "an AI's, held by the pause")
        seen = []

        def during(method, path):  # between this round's reading of the registry and its deliveries
            if method == "GET" and path.startswith(f"/channels/{T1}/messages") and not seen:
                seen.append(1)
                self.follow()
        self.during = during
        self.poll()
        self.during = None
        self.assertEqual(seen, [1])
        self.assertEqual(self.registry()[0]["session"], NEW)
        ctl = self.control()
        self.assertEqual(list(ctl["paused"]), [OLD], "the round wrote back what it had read, under the old id")
        self.assertEqual(ctl["missed"][OLD][T1]["ids"], [self.held, more])
        self.assertEqual(self.lines(OLD), [mail], "and queued under it")
        self.assertEqual(self.taken(OLD), [], "which a hook of the old id does not take")
        self.poll()  # the next round carries all of it
        self.carried([more])
        marks = self.core.read_json(self.state("marks-claude.json"), {})
        self.assertEqual(marks[mail]["waiting"], [NEW, "S0"])
        self.assertEqual(self.taken(NEW), [mail], "nothing lost")
        self.assertFalse(self.core.inbox_path(OLD).exists())
        self.say(MAIN, "!繼續")
        self.poll()
        self.assertEqual([it["ids"] for it in self.core.take_inbox(NEW) if "n" in it], [[self.held, more]])

    def test_a_read_under_the_new_id_clears_what_was_queued_under_the_old(self):
        marks = self.core.read_json(self.state("marks-claude.json"), {})
        self.follow()
        self.core._mark_read(NEW, T1, [self.held], "claude")  # the round that folds it began before the change
        self.core._fold_acks("claude", marks)
        self.assertEqual(marks[self.held]["waiting"], ["S0"])
        self.assertEqual(list(self.state("claims").glob("unread-*")), [], "and mail unread there is news again")

    def test_no_alert_under_an_id_the_conversation_left(self):
        posted = []
        self.core.api = lambda token, method, path, body=None, files=None: posted.append(path)
        old = time.time() - 5000
        marks = {self.held: {"ch": T2, "waiting": [OLD], "alert": [OLD], "t": old}}
        sessions = [dict(self.entry)]  # as the round read them, before the change
        self.follow()
        self.core._unread_alerts("tok", self.core.config(), marks, sessions)
        self.assertEqual(posted, [], "nothing of it waits or works under the old id: not judged there")
        self.core._carry_collected(self.registry(), {}, marks)
        self.core._unread_alerts("tok", self.core.config(), marks, self.registry())
        self.assertEqual(posted, [f"/channels/{T2}/messages"], "under the id it has now, as usual")

    def test_an_id_registered_again_keeps_what_is_its_own(self):
        self.follow()
        again = {"side": "claude", "session": OLD, "label": "Claude-丙", "threads": ["main"], "reg": "r9"}
        self.registry([*self.registry(), again])
        self.queue(OLD, "4", reg="r9")
        self.poll()
        self.assertEqual(list(self.control()["paused"]), [OLD], "it joined again as a conversation of its own")
        self.assertEqual(self.taken(OLD), ["4"])


DRIVER = """
import importlib.util, json, os, sys, time
spec = importlib.util.spec_from_file_location("ai_room_fresh", sys.argv[1])
core = importlib.util.module_from_spec(spec)
spec.loader.exec_module(core)
core._started_by_app = lambda: True
sid = sys.argv[2]
while not os.path.exists(sys.argv[3]):
    time.sleep(0.005)
entry = core._follow("claude", sid)
print(json.dumps({"session": entry and entry["session"], "ids": [it["id"] for it in core.take_inbox(sid)],
                  "line": core._followed_line("claude", sid)}))
"""

SHIM = """
import importlib.util, os
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "loaded.txt"), "a") as f:
    f.write("x")
spec = importlib.util.spec_from_file_location("ai_room_real", {core!r})
core = importlib.util.module_from_spec(spec)
spec.loader.exec_module(core)
core._started_by_app = lambda: True
cmd_check = core.cmd_check
"""


class Processes(Fixture):
    def env(self, sid, host=HOST):
        env = {k: v for k, v in os.environ.items() if k not in ("CLAUDE_CODE_HOST_SESSION_ID", "CLAUDE_PID")}
        return {**env, "AI_ROOM_HOME": str(self.home), "CLAUDE_CODE_SESSION_ID": sid,
                **({"CLAUDE_CODE_HOST_SESSION_ID": host} if host else {})}

    def test_two_at_once_move_once_and_lose_nothing(self):
        ids = [str(n) for n in range(1, 41)]
        self.queue(OLD, *ids)
        driver, go = self.home / "driver.py", self.home / "go"
        driver.write_text(DRIVER, "utf-8")
        runs = [subprocess.Popen([sys.executable, "-B", str(driver), str(REPO / "core" / "ai_room.py"), NEW, str(go)],
                                 env=self.env(NEW), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                for _ in range(4)]
        time.sleep(1.0)
        go.write_text("", "utf-8")
        said = []
        for p in runs:
            out, err = p.communicate(timeout=60)
            self.assertEqual((p.returncode, err), (0, b""))
            said.append(json.loads(out))
        self.assertEqual([s["session"] for s in said], [NEW] * 4)
        [now] = self.registry()
        self.assertEqual((now["session"], [w["session"] for w in now["was"]]), (NEW, [OLD]), "one move")
        got = [i for s in said for i in s["ids"]] + self.lines(NEW)
        self.assertEqual(sorted(set(got), key=int), ids, "no item lost")
        self.assertEqual(sum(1 for s in said if s["line"]), 1, "and it is told once")
        self.assertEqual([p.name for p in self.core.STATE.rglob("*") if OLD in p.name], [])

    def quick_look(self, sid, host=HOST):
        """ai_room_check.py as the hook starts it: (what it says, whether it had ai_room.py look)."""
        loaded = self.home / "loaded.txt"
        if loaded.exists():
            loaded.unlink()
        (self.home / "ai_room.py").write_text(SHIM.format(core=str(REPO / "core" / "ai_room.py")), "utf-8")
        p = subprocess.run([sys.executable, "-I", "-S", "-B", str(REPO / "core" / "ai_room_check.py")],
                           input=json.dumps({"session_id": sid, "hook_event_name": "PostToolUse"}).encode(),
                           env=self.env(sid, host), capture_output=True, timeout=60)
        self.assertEqual((p.returncode, p.stderr), (0, b""))
        said = json.loads(p.stdout)["hookSpecificOutput"]["additionalContext"] if p.stdout.strip() else ""
        return said, loaded.exists()

    def test_the_quick_look_asks_only_when_something_changed(self):
        self.assertEqual(self.quick_look(NEW), ("", False), "an app session nobody noted: one failed open")
        self.follow(OLD)  # a hook or command of the registered conversation notes its app session
        self.assertEqual(self.quick_look(OLD), ("", False), "the usual case: nothing loaded")
        self.assertEqual(self.quick_look(NEW, HOST2), ("", False), "another app session")
        self.assertEqual(self.quick_look(NEW, None), ("", False), "no app session")
        self.queue(OLD, "1")
        said, loaded = self.quick_look(NEW)
        self.assertTrue(loaded, "its app session's entry has another id: ai_room.py looks")
        self.assertEqual((said.count("1 則"), said.count(LINE)), (1, 1))
        self.assertEqual(self.registry()[0]["session"], NEW)
        self.core._mark_read(NEW, MAIN, ["1"])  # it read the mail: nothing waits to be said again
        self.assertEqual(self.quick_look(NEW), ("", False), "followed and told: as cheap as before")
        self.assertEqual(self.quick_look(OLD), ("", False), "a late look of the old id asks nothing")

    def test_the_quick_look_passes_the_line_on_after_a_command_followed(self):
        self.follow(OLD)
        self.assertEqual(self.run_main(NEW, "join", "--threads", T2)[0], 0)
        said, loaded = self.quick_look(NEW)
        self.assertEqual((said.count(LINE), loaded), (1, True))
        self.assertEqual(self.quick_look(NEW), ("", False))


if __name__ == "__main__":
    unittest.main()
