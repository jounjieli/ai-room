"""`read` and what was sent to a conversation (C4, C6).

- A message addressed to a conversation is read by `read --thread` even when it is not among the
  newest messages (more than 100 newer ones, a small --limit) or no longer exists: it is fetched by
  id, shown under its own heading and cleared; a deleted one is cleared and said in one line.
- An item the inbox gate drops (its conversation no longer follows that thread) releases its ⏳
  and is not alerted to the owner; the owner's own messages are never dropped.

Real join, register, collector rounds (poll_once) and `read` against a fake Discord. All ids are
made up.

    python -m unittest tests.test_read_backlog -v
"""
import importlib.util
import io
import json
import os
import re
import shutil
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import parse_qs, unquote, urlsplit

REPO = Path(__file__).resolve().parent.parent
MAIN, T1, T2 = "200000000000000001", "200000000000000003", "200000000000000004"
JJ, CL = "300000000000000001", "400000000000000001"
TALK = "56565656-7878-9090-1212-343434343434"
OTHER = "56565656-7878-9090-1212-343434343435"
HEADING = "之前給你、還沒讀的"


def fresh_core(home):
    """A copy of the core of its own, with its shared folder at `home`."""
    with patch.dict(os.environ, {"AI_ROOM_HOME": str(home)}):
        spec = importlib.util.spec_from_file_location("ai_room_backlog", REPO / "core" / "ai_room.py")
        core = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(core)
    return core


class Fixture(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="airoom-backlog-"))
        self.core = c = fresh_core(self.home)
        (self.home / "config.json").write_text(json.dumps({
            "guild": "1", "main": MAIN, "humans": [JJ], "allow": [JJ, CL], "machine": "T", "unread_alert": 600,
            "sides": {"claude": {"bot_id": CL, "token_file": ""}}}), "utf-8")
        self.msgs, self.n, self.calls, self.broken = {}, 0, [], {}
        c.token_for = lambda side: "tok"
        c.api = self.fake_api
        c.check_channel = lambda token, channel: None
        c.publish_roster = lambda side: None
        c._sync_roles_quietly = lambda side: None
        c._labels_elsewhere = lambda side, strict=False: {}
        c._check_threads = lambda side, threads: None
        c.poke = lambda side: None
        c.waiter_alive = lambda sid: False
        c._worked_since = lambda sid, t: False
        for ch in (MAIN, T1, T2):
            self.say(ch, "earlier")
        (self.home / "registry.json").write_text(json.dumps({"version": 1, "sessions": [
            {"side": "claude", "session": "S0", "label": "Claude-乙", "threads": ["main", T1, T2]}]}), "utf-8")
        c.poll_once("claude")  # the first look: where each channel is, nothing delivered

    def tearDown(self):
        shutil.rmtree(self.home, ignore_errors=True)

    def fake_api(self, token, method, path, body=None, files=None):
        self.calls.append((method, path))
        if path.startswith("/guilds/1/threads/active"):
            return {"threads": [{"id": t, "parent_id": MAIN} for t in (T1, T2)]}
        if path.startswith("/guilds/1/roles"):
            return []
        if method != "GET":
            return {"id": "999"}
        one = re.fullmatch(r"/channels/(\d+)/messages/(\d+)", path)
        if one:
            if one[2] in self.broken:
                raise self.broken[one[2]]
            for m in self.msgs.get(one[1], []):
                if m["id"] == one[2]:
                    return dict(m, channel_id=one[1])
            raise RuntimeError('Discord 404: {"message": "Unknown Message", "code": 10008}')
        ch, q = path.split("/")[2], parse_qs(urlsplit(path).query)
        listed = self.msgs.get(ch, [])
        if "after" in q:
            return [m for m in listed if int(m["id"]) > int(q["after"][0])][:50]
        newest = sorted(listed, key=lambda m: -int(m["id"]))
        if "before" in q:
            newest = [m for m in newest if int(m["id"]) < int(q["before"][0])]
        return newest[:min(100, int(q.get("limit", ["50"])[0]))]

    def say(self, channel, text, author=None):
        self.n += 1
        mid = str(int(self.core._snowflake_at(time.time())) + 1000 + self.n)
        self.msgs.setdefault(channel, []).append({
            "id": mid, "author": author or {"id": JJ, "username": "jj"}, "content": text, "type": 0,
            "timestamp": "2026-12-17T10:00:00+00:00"})
        return mid

    def to(self, channel, label, text):  # an AI's message, as `send --to <label>`
        return self.say(channel, f"[Claude-乙]→[{label}]：{text}", {"id": CL, "username": "claude-bot"})

    def chatter(self, channel, n):
        for i in range(n):
            self.say(channel, f"chatter {i}", {"id": "300000000000000009", "username": "someone"})

    def join(self, threads, session=TALK, label="Claude-甲"):
        with redirect_stdout(io.StringIO()):
            self.core.cmd_join_room(SimpleNamespace(side="claude", session=session, threads=threads, new_thread=None,
                                                    label=label, note="", quiet=True))
        return self.core.find("claude", session)

    def register(self, label, threads, session=TALK):
        argv = ["ai_room.py", "register", "--label", label, "--threads", threads]
        with patch.object(sys, "argv", argv), patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": session}), \
                redirect_stdout(io.StringIO()):
            self.assertEqual(self.core.main(), 0)
        return self.core.find("claude", session)

    def read(self, thread=T1, limit=20, session=TALK):
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(self.core.cmd_read(SimpleNamespace(side="claude", session=session, thread=thread,
                                                                limit=limit)), 0)
        return out.getvalue()

    def queued(self, session=TALK):
        box = self.core.inbox_path(session)
        return [json.loads(line) for line in box.read_text("utf-8").splitlines()] if box.exists() else []

    def hook_takes(self, session=TALK):
        """What the Claude hook does when it wakes the conversation: takes the inbox, notes it told."""
        items = self.core.take_inbox(session)
        self.core._note_notified(session, items)
        return items

    def marks(self):
        return self.core.read_json(self.core.STATE / "marks-claude.json", {})

    def reactions(self, mid):
        return [(m, unquote(p.rsplit("/", 2)[-2])) for m, p in self.calls if f"/messages/{mid}/reactions/" in p]

    def listed(self, out):
        return re.findall(r"\(id: (\d+)", out)


class Backlog(Fixture):
    """C4: what was sent to it is read, whatever lies above it."""

    def test_more_than_100_newer_messages(self):
        self.join(T1)
        m0 = self.to(T1, "Claude-甲", "for you")
        self.core.poll_once("claude")
        self.assertEqual([it["id"] for it in self.hook_takes()], [m0])  # announced
        self.chatter(T1, 150)
        out = self.read(limit=20)
        self.assertIn(HEADING, out)
        self.assertEqual(self.listed(out)[0], m0, "first, before the newest")
        self.assertEqual(len(self.listed(out)), 21)
        self.assertEqual(self.core._unread_notices(TALK, 0), [], "not reminded: it was read")
        self.assertNotIn(m0, json.dumps(self.core.read_json(self.core.STATE / "notified" / f"{TALK}.json", {})))
        self.core.poll_once("claude")  # the collector folds the read in: ⏳ becomes 👀
        self.assertNotIn(m0, self.marks())
        self.assertIn(("PUT", "👀"), [(m, e) for m, e in self.reactions(m0)])
        self.assertNotIn(HEADING, self.read(limit=20), "read once")

    def test_left_in_the_inbox_and_a_small_limit(self):
        self.join(T1)
        m0 = self.to(T1, "Claude-甲", "for you")
        self.core.poll_once("claude")
        self.chatter(T1, 5)
        out = self.read(limit=2)
        self.assertIn(HEADING, out)
        self.assertEqual(self.listed(out), [m0] + [m["id"] for m in self.msgs[T1][-2:]])
        self.assertEqual(self.queued(), [], "cleared from the inbox")

    def test_a_deleted_message_is_cleared_and_said(self):
        self.join(T1)
        m0 = self.to(T1, "Claude-甲", "deleted later")
        self.core.poll_once("claude")
        self.msgs[T1] = [m for m in self.msgs[T1] if m["id"] != m0]
        out = self.read()
        self.assertIn("有 1 則給你的訊息已被刪除", out)
        self.assertNotIn(HEADING, out, "nothing to show under it")
        self.assertEqual(self.queued(), [])

    def test_a_fetch_that_fails_otherwise_keeps_the_item(self):
        self.join(T1)
        m0 = self.to(T1, "Claude-甲", "cannot be fetched now")
        self.core.poll_once("claude")
        self.chatter(T1, 3)
        for why, said in (('Discord 404: {"message": "Unknown Channel", "code": 10003}',  # not the message
                           "有 1 則給你的訊息現在讀不到"),
                          ('Discord 403: {"message": "Missing Access", "code": 50001}', "有 1 則給你的訊息現在讀不到"),
                          ('Discord 403: {"message": "Missing Permissions", "code": 50013}', "有 1 則給你的訊息現在讀不到"),
                          ("Discord 503: upstream", "現在連不上 Discord，之前給你的 1 則還沒列出"),
                          ("<urlopen error timed out>", "現在連不上 Discord，之前給你的 1 則還沒列出")):
            with self.subTest(why=why):
                self.broken[m0] = RuntimeError(why)
                out = self.read(limit=2)
                self.assertIn(said, out)
                self.assertNotIn("已被刪除", out)
                self.assertEqual([it["id"] for it in self.queued()], [m0], "kept for the next read")
        del self.broken[m0]
        self.assertIn(HEADING, self.read(limit=2))
        self.assertEqual(self.queued(), [])

    def test_failures_do_not_hold_the_rest_back(self):
        self.join(T1)
        sent = [self.to(T1, "Claude-甲", f"for you {i}") for i in range(40)]
        self.core.poll_once("claude")
        self.chatter(T1, 5)
        for mid in sent[:30]:
            self.broken[mid] = RuntimeError('Discord 403: {"message": "Missing Access", "code": 50001}')
        out = self.read(limit=1)
        self.assertIn("有 30 則給你的訊息現在讀不到", out)
        self.assertEqual(self.listed(out)[:10], sent[30:], "it goes on past the failed ones")
        self.assertEqual(sorted(it["id"] for it in self.queued()), sent[:30], "the failed ones kept")
        self.broken.clear()
        out = self.read(limit=1)
        self.assertEqual(self.listed(out)[:30], sent[:30], "and comes back to them")
        self.assertEqual(self.queued(), [])

    def test_a_pause_replay_taken_by_the_hook(self):
        self.join(T1)
        self.say(MAIN, "!停")
        self.core.poll_once("claude")
        held = [self.to(T1, "Claude-甲", f"said while paused {i}") for i in range(3)]
        self.core.poll_once("claude")
        self.say(MAIN, "!繼續")
        self.core.poll_once("claude")
        items = self.hook_takes()  # the waiter takes the pointer (one line, three ids) and the !繼續
        self.assertEqual([it.get("ids") for it in items if "n" in it], [held])
        self.assertEqual(self.queued(), [])
        self.chatter(T1, 120)
        out = self.read(limit=10)
        self.assertEqual(self.listed(out)[:3], held)
        self.assertNotIn(HEADING, self.read(limit=10), "read once")
        self.assertEqual([it for it in self.core._unread_notices(TALK, 0) if it["channel"] == T1], [],
                         "no reminder for T1 (the !繼續 in the main channel is still unread there)")

    def test_a_long_pause_is_read_to_its_end_some_at_a_time(self):
        """What a pause held is kept whole however many (there was a limit of 200 a thread): the one
        that named it at the start, then 230 for everyone. Each `read` fetches some of them, and
        running it again goes on until none is left."""
        self.join(T1)
        self.say(MAIN, "!停")
        self.core.poll_once("claude")
        held = [self.to(T1, "Claude-甲", "named at the start")]
        for i in range(230):
            held.append(self.to(T1, "全部", f"for everyone {i}"))
            if i % 40 == 39:
                self.core.poll_once("claude")
        self.core.poll_once("claude")
        self.say(MAIN, "!繼續")
        self.core.poll_once("claude")
        self.assertEqual(self.core._told_ids(TALK, T1), held)
        items = self.hook_takes()
        self.assertEqual([(it["n"], it["ids"]) for it in items if "n" in it], [(231, held)])
        self.assertEqual(self.core._told_ids(TALK, T1), held, "telling it of them loses none")
        self.chatter(T1, 120)  # they are far above the newest page by now
        out = self.read(limit=5)
        self.assertIn("再跑一次 read 會接著列", out)
        seen = [i for i in self.listed(out) if i in held]
        self.assertEqual(seen, held[:30], "the oldest first: the one that named it")
        for _ in range(10):
            if not self.core._told_ids(TALK, T1):
                break
            seen += [i for i in self.listed(self.read(limit=5)) if i in held and i not in seen]
        self.assertEqual(seen, held, "every one of them was shown")
        self.assertEqual(self.core._told_ids(TALK, T1), [])

    def test_left_and_rejoined_gets_nothing_of_the_earlier_registration(self):
        self.join(T1)
        m0 = self.to(T1, "Claude-甲", "for the first registration")
        self.core.poll_once("claude")
        self.hook_takes()  # told, as the first registration
        with redirect_stdout(io.StringIO()):
            self.core.cmd_leave_room(SimpleNamespace(side="claude", session=TALK, quiet=True))
        self.join(T1)
        m1 = self.to(T1, "Claude-甲", "for the second registration")
        self.core.poll_once("claude")
        self.hook_takes()
        self.chatter(T1, 120)
        out = self.read(limit=5)
        self.assertIn(m1, self.listed(out))
        self.assertNotIn(m0, self.listed(out), "THE INBOX GATE: not the earlier registration's")

    def test_at_most_30_at_a_time_oldest_first(self):
        self.join(T1)
        sent = [self.to(T1, "Claude-甲", f"for you {i}") for i in range(35)]
        self.core.poll_once("claude")
        self.chatter(T1, 10)
        out = self.read(limit=5)
        self.assertEqual(self.listed(out)[:30], sent[:30])
        self.assertIn("還有 5 則", out)
        out = self.read(limit=5)
        self.assertEqual(self.listed(out)[:5], sent[30:])
        self.assertNotIn("還有", out)
        self.assertNotIn(HEADING, self.read(limit=5))
        self.assertEqual(self.queued(), [])

    def test_the_ordinary_case_is_unchanged(self):
        self.join(T1)
        m0 = self.to(T1, "Claude-甲", "for you")
        self.core.poll_once("claude")
        self.chatter(T1, 3)
        self.calls.clear()
        out = self.read(limit=20)
        self.assertNotIn(HEADING, out)
        self.assertEqual(len(out.splitlines()), len(self.msgs[T1]))
        self.assertEqual([p for m, p in self.calls if m == "GET"], [f"/channels/{T1}/messages?limit=20"])
        self.assertEqual(self.queued(), [])

    def test_a_limit_above_one_request_is_paged(self):
        self.chatter(T1, 240)
        out = self.read(limit=230)
        ids = self.listed(out)
        self.assertEqual(ids, [m["id"] for m in self.msgs[T1][-230:]], "the newest 230, oldest first")

    def test_another_conversations_item_is_not_read(self):
        self.join(T1)
        self.join(T1, session=OTHER, label="Claude-丙")
        m0 = self.to(T1, "Claude-丙", "for the other one")
        self.core.poll_once("claude")
        self.chatter(T1, 5)
        self.assertNotIn(HEADING, self.read(limit=2))
        self.assertEqual([it["id"] for it in self.queued(OTHER)], [m0])


class RoundTwo(Fixture):
    """What an independent check found (S1, S3 to S6)."""

    def by_id(self):
        return [p for m, p in self.calls if m == "GET" and re.fullmatch(r"/channels/\d+/messages/\d+", p)]

    def test_no_network_ends_the_fetching_at_once(self):
        self.join(T1)
        sent = [self.to(T1, "Claude-甲", f"for you {i}") for i in range(5)]
        self.core.poll_once("claude")
        self.chatter(T1, 3)
        for exc in (RuntimeError("<urlopen error [Errno 11001] getaddrinfo failed>"), TimeoutError("timed out"),
                    RuntimeError("Discord 502: bad gateway"), self.core.RateLimited(5.0)):
            with self.subTest(exc=repr(exc)):
                for mid in sent:
                    self.broken[mid] = exc
                self.calls.clear()
                out = self.read(limit=2)
                self.assertEqual(len(self.by_id()), 1, "the first such failure ends it")
                self.assertIn("現在連不上 Discord，之前給你的 5 則還沒列出，等一下再跑一次 read", out)
                self.assertEqual(self.listed(out), [m["id"] for m in self.msgs[T1][-2:]], "the newest as before")
                self.assertEqual(sorted(it["id"] for it in self.queued()), sent)

    def test_a_time_limit_on_the_fetching(self):
        self.join(T1)
        sent = [self.to(T1, "Claude-甲", f"for you {i}") for i in range(3)]
        self.core.poll_once("claude")
        self.chatter(T1, 3)
        self.core.BACKLOG_SECONDS = -1
        self.calls.clear()
        out = self.read(limit=2)
        self.assertEqual(self.by_id(), [])
        self.assertIn("之前給你的 3 則還沒列出", out)

    def test_a_later_page_that_fails(self):
        self.chatter(T1, 240)
        real = self.fake_api

        def second_page_fails(token, method, path, body=None, files=None):
            if "before=" in path:
                raise RuntimeError("Discord 503: upstream")
            return real(token, method, path, body, files)
        self.core.api = second_page_fails
        out = self.read(limit=230)
        self.assertEqual(self.listed(out), [m["id"] for m in self.msgs[T1][-100:]])
        self.assertIn("只列出最新的 100 則", out)

    def test_never_promises_going_on_when_all_failed(self):
        entry = self.join(T1)
        sent = [self.to(T1, "Claude-甲", f"for you {i}") for i in range(65)]
        for mid in sent:  # queued as the collector does (its wake budget would hold some back)
            self.core.deliver(TALK, {"channel": T1, "id": mid, "from": "x", "tag": "Claude-乙"}, entry["reg"])
        self.chatter(T1, 3)
        for mid in sent[:60]:
            self.broken[mid] = RuntimeError('Discord 403: {"message": "Missing Access", "code": 50001}')
        out = self.read(limit=1)
        self.assertNotIn("會接著列", out)
        self.assertIn("有 60 則給你的訊息現在讀不到", out)
        self.assertIn("還有 5 則之前給你、還沒讀的排在讀不到的後面", out)

    def test_an_expired_pause_record_keeps_the_new_one(self):
        old = [str(int(self.core._snowflake_at(time.time() - 3 * 86400)) + i) for i in range(3)]
        self.core.write_json(self.core.STATE / "notified" / f"{TALK}.json", {f"{T1}:pause:": {
            "channel": T1, "id": old[-1], "ids": old, "n": 3, "main": False, "from": "暫停期間的訊息", "tag": "",
            "t": time.time() - 2 * 86400, "again": True}})
        new = [str(int(self.core._snowflake_at(time.time())) + i) for i in range(25)]
        self.core._note_notified(TALK, [{"channel": T1, "id": new[-1], "ids": new, "n": 25,
                                         "from": "暫停期間的訊息", "tag": ""}])
        rec = self.core.read_json(self.core.STATE / "notified" / f"{TALK}.json", {})[f"{T1}:pause:"]
        self.assertEqual((rec["ids"], rec["n"], rec["again"]), (new, 25, False))

    def test_a_follow_keeps_both_pause_records(self):
        a = {f"{T1}:pause:": {"channel": T1, "id": "12", "ids": ["11", "12"], "n": 2, "t": 5.0}}
        b = {f"{T1}:pause:": {"channel": T1, "id": "13", "ids": ["13"], "n": 1, "t": 6.0}}
        rec = self.core._merge_notified(a, b)[f"{T1}:pause:"]
        self.assertEqual((rec["ids"], rec["n"], rec["id"], rec["t"]), (["11", "12", "13"], 3, "13", 5.0))


class Dropped(Fixture):
    """C6: an item the inbox gate drops releases its ⏳ and is not alerted. An Agent's message that
    named the conversation is dropped once it is off that thread and no longer goes by the name
    written (THE DIRECT NAME: while it keeps the name, what named it is still for it)."""

    def age(self):
        marks = self.marks()
        for e in marks.values():
            e["t"] = time.time() - 1000
        self.core.write_json(self.core.STATE / "marks-claude.json", marks)

    def alerts(self):
        return [p for m, p in self.calls if m == "POST" and p.endswith("/messages")]

    def test_dropped_at_hand_over_releases_the_mark(self):
        self.join(T1)
        m0 = self.to(T1, "Claude-甲", "for you")
        self.core.poll_once("claude")
        self.assertEqual(self.reactions(m0), [("PUT", "⏳")])
        self.register("Claude-丙", T2)  # it no longer follows T1, nor goes by that name
        self.assertEqual(self.core.take_inbox(TALK), [], "dropped by the gate")
        self.calls.clear()
        self.age()
        self.core.poll_once("claude")
        self.assertEqual(self.reactions(m0), [("DELETE", "⏳")], "⏳ off, and no 👀: nobody read it")
        self.assertNotIn(m0, self.marks())
        self.assertEqual(self.alerts(), [])

    def test_known_undeliverable_when_alerts_are_computed(self):
        self.join(T1)
        m0 = self.to(T1, "Claude-甲", "for you")
        self.core.poll_once("claude")
        self.register("Claude-丙", T2)  # left T1 and gave up the name; its hook has not run since
        self.age()
        self.calls.clear()
        self.core.poll_once("claude")
        self.assertEqual(self.alerts(), [], "nothing can be delivered now: no alert")
        self.core.poll_once("claude")
        self.assertEqual(self.reactions(m0), [], "computing alerts changes nothing")
        self.assertEqual(self.core.take_inbox(TALK), [], "the hand-over drops it")
        self.core.poll_once("claude")
        self.assertEqual(self.reactions(m0), [("DELETE", "⏳")], "and only then ⏳ comes off")

    def test_told_then_left_is_not_alerted(self):
        self.join(T1)
        m0 = self.to(T1, "Claude-甲", "for you")
        self.core.poll_once("claude")
        self.hook_takes()  # handed over and told, then it leaves the thread unread, under another name
        self.register("Claude-丙", T2)
        self.age()
        self.calls.clear()
        self.core.poll_once("claude")
        self.assertEqual(self.alerts(), [])
        self.core.poll_once("claude")
        self.assertEqual(self.reactions(m0), [])
        self.assertEqual(self.core._unread_notices(TALK, 0), [], "its reminder is dropped by the gate")
        self.core.poll_once("claude")
        self.assertEqual(self.reactions(m0), [("DELETE", "⏳")])

    def test_left_a_thread_and_joined_it_again(self):
        """S2(b): computing alerts while it is away changes nothing it gets back on its return."""
        self.join(T1)
        m0 = self.to(T1, "Claude-甲", "for you")
        self.core.poll_once("claude")
        self.register("Claude-丙", T2)
        self.age()
        self.core.poll_once("claude")
        self.core.poll_once("claude")
        self.register("Claude-甲", f"{T1},{T2}")  # back, the same registration, under the name it had
        self.assertEqual([it["id"] for it in self.core.take_inbox(TALK)], [m0], "handed over")
        self.calls.clear()
        self.core.poll_once("claude")
        self.assertEqual(len(self.alerts()), 1, "unread again where it can be delivered: alerted")
        self.read()
        self.core.poll_once("claude")
        self.assertEqual(self.reactions(m0), [("DELETE", "⏳"), ("PUT", "👀")])

    def test_what_named_it_is_still_for_it_off_that_thread_and_alerted_as_any(self):
        """THE DIRECT NAME: it left the thread and kept its name. The message that named it is
        handed over all the same, keeps its ⏳ until read, and is alerted when left unread."""
        self.join(T1)
        m0 = self.to(T1, "Claude-甲", "for you")
        self.core.poll_once("claude")
        self.register("Claude-甲", T2)  # it no longer follows T1
        self.age()
        self.calls.clear()
        self.core.poll_once("claude")
        self.assertEqual(len(self.alerts()), 1, "it can still be delivered: unread, so alerted")
        self.assertEqual([it["id"] for it in self.core.take_inbox(TALK)], [m0], "not dropped")
        self.core.poll_once("claude")
        self.assertNotIn(("DELETE", "⏳"), self.reactions(m0), "still waiting to be read")

    def test_the_owners_message_after_leaving_and_joining_again(self):
        """S2(a): his @X stays marked and alerted as before, though a new registration never gets it."""
        self.join(T1)
        m0 = self.say(T1, "@Claude-甲 the owner's")
        self.core.poll_once("claude")
        with redirect_stdout(io.StringIO()):
            self.core.cmd_leave_room(SimpleNamespace(side="claude", session=TALK, quiet=True))
        self.join(T1)
        self.assertEqual(self.core.take_inbox(TALK), [], "the new registration does not get it")
        self.age()
        self.calls.clear()
        self.core.poll_once("claude")
        self.assertEqual(self.reactions(m0), [], "⏳ stays")
        self.assertEqual(len(self.alerts()), 1, "and he is told it went unread")

    def test_leaving_the_room_releases_what_it_will_never_get(self):
        """S7: an AI's message to 「全部」 and one named for it: ⏳ off when it leaves the room."""
        self.join(T1)
        m0 = self.to(T1, "全部", "for all")
        m1 = self.to(T1, "Claude-甲", "for you")
        mo = self.say(T1, "@Claude-甲 the owner's")
        self.core.poll_once("claude")
        self.hook_takes()  # m0, m1 and mo told, then
        with redirect_stdout(io.StringIO()):
            self.core.cmd_leave_room(SimpleNamespace(side="claude", session=TALK, quiet=True))
        self.calls.clear()
        self.core.poll_once("claude")
        self.assertEqual(self.reactions(m0), [("DELETE", "⏳")])
        self.assertEqual(self.reactions(m1), [("DELETE", "⏳")])
        self.assertEqual(self.reactions(mo), [], "never the owner's own")

    def test_another_conversation_still_waiting_keeps_the_mark(self):
        self.join(T1)
        self.join(T1, session=OTHER, label="Claude-丙")
        m0 = self.to(T1, "全部", "for both")
        self.core.poll_once("claude")
        self.register("Claude-甲", T2)
        self.assertEqual(self.core.take_inbox(TALK), [])
        self.calls.clear()
        self.core.poll_once("claude")
        self.assertEqual(self.reactions(m0), [], "the other one still waits: ⏳ stays")
        self.read(session=OTHER)
        self.core.poll_once("claude")
        self.assertEqual(self.reactions(m0), [("DELETE", "⏳"), ("PUT", "👀")], "read by the other one")

    def test_the_owners_own_message_is_never_dropped(self):
        self.join(T1)
        m0 = self.say(T1, "@Claude-甲 the owner's")
        self.core.poll_once("claude")
        self.assertEqual([it["id"] for it in self.queued()], [m0])
        self.register("Claude-甲", T2)
        self.age()
        self.calls.clear()
        self.assertEqual([it["id"] for it in self.core.take_inbox(TALK)], [m0], "given as before")
        self.core.poll_once("claude")
        self.assertEqual(self.reactions(m0), [], "still waiting for it to be read")


if __name__ == "__main__":
    unittest.main()
