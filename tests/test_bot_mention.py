"""The owner picks this side's bot (a real Discord mention of its user) in a channel or thread
(core/ai_room.py: _handle_message, _say_nobody_joined). The owner's decision of 12-17: 「只叫醒有在對話串的」.
It wakes only this side's conversations that joined there; when none did, nobody is woken and this
side answers once there. Run as real rounds (poll_once) against a fake Discord, each test in a
shared folder of its own.

    python -m unittest tests.test_bot_mention -v
"""
import importlib.util
import json
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

REPO = Path(__file__).resolve().parent.parent
for name in ("CLAUDE_CODE_SESSION_ID", "CLAUDE_CODE_HOST_SESSION_ID", "CODEX_THREAD_ID"):
    os.environ.pop(name, None)  # where the tests run must not decide them

MAIN, T1, T2, T3 = "200000000000000001", "200000000000000003", "200000000000000006", "200000000000000009"
JJ, CL, CX, PEER_BOT = "300000000000000001", "400000000000000001", "400000000000000003", "400000000000000002"
A = "11111111-aaaa-4bbb-8ccc-00000000000a"  # Claude-甲: T1
B = "11111111-aaaa-4bbb-8ccc-00000000000b"  # Claude-乙: T1 and T2
SAID = "這個串沒有對話加入，所以沒有叫醒任何對話。要叫誰請打 @名牌，或請那個對話加入這個串。"


class Fixture(unittest.TestCase):
    def setUp(self):
        from unittest.mock import patch
        self.home = Path(tempfile.mkdtemp(prefix="airoom-bot-"))
        self.addCleanup(shutil.rmtree, self.home, True)
        with patch.dict(os.environ, {"AI_ROOM_HOME": str(self.home)}):
            spec = importlib.util.spec_from_file_location("ai_room_bot", REPO / "core" / "ai_room.py")
            self.core = c = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(c)
        (self.home / "config.json").write_text(json.dumps({
            "guild": "1", "main": MAIN, "humans": [JJ], "allow": [JJ, CL, CX, PEER_BOT], "machine": "T",
            "sides": {"claude": {"bot_id": CL, "token_file": ""}, "codex": {"bot_id": CX, "token_file": ""}}}), "utf-8")
        (self.home / "registry.json").write_text(json.dumps({"version": 1, "sessions": [
            {"side": "claude", "session": A, "label": "Claude-甲", "threads": [T1], "reg": "ra"},
            {"side": "claude", "session": B, "label": "Claude-乙", "threads": [T1, T2], "reg": "rb"},
        ]}, ensure_ascii=False), "utf-8")
        self.msgs, self.n, self.posts = {}, 0, []
        c.token_for = lambda side: "tok"
        c.api = self.api
        c.publish_roster = lambda side: None
        c.sync_roles = lambda side, force=False: None

    def api(self, token, method, path, body=None, files=None):
        if path.startswith("/guilds/1/threads/active"):
            return {"threads": [{"id": t, "parent_id": MAIN, "name": f"串{t[-1]}"} for t in (T1, T2, T3)]}
        if path.startswith("/guilds/1/roles"):
            return []
        channel = path.split("?")[0].split("/")[2]
        if method != "GET":
            if method == "POST" and path.endswith("/messages"):
                self.posts.append((channel, (body or {}).get("content") or ""))
            return {"id": "999", "name": "x"}
        asked = parse_qs(urlsplit(path).query)
        listed = sorted(self.msgs.get(channel, []), key=lambda m: int(m["id"]))
        if "after" in asked:
            return [m for m in listed if int(m["id"]) > int(asked["after"][0])][:int(asked["limit"][0])]
        return listed[::-1][:int(asked["limit"][0])]

    def say(self, channel, text, author=JJ, ago=0.0):
        self.n += 1
        mid = str(int(self.core._snowflake_at(time.time() - ago)) + 1000 + self.n)
        m = {"id": mid, "type": 0, "content": text,
             "author": {"id": author, "username": "jj" if author == JJ else "peer-bot"}}
        self.msgs.setdefault(channel, []).append(m)
        return mid

    def poll(self):
        self.core.poll_once("claude")

    def started(self):
        for channel in (MAIN, T1, T2, T3):
            self.say(channel, "earlier")
        self.poll()

    def queued(self, sid):
        box = self.core.inbox_path(sid)
        lines = box.read_text("utf-8").splitlines() if box.exists() else []
        if box.exists():
            box.unlink()
        return [(it["channel"], it["id"]) for it in map(json.loads, lines)]

    def marked(self):
        return self.core.read_json(self.core.STATE / "marks-claude.json", {})

    def replies(self, channel=None):
        return [(ch, t) for ch, t in self.posts if SAID in t and (channel is None or ch == channel)]

    def handle(self, channel, mid):
        """The collector's judgement of one message again, as a restarted collector would make it."""
        c = self.core
        m = next(x for x in self.msgs[channel] if x["id"] == mid)
        sessions = [s for s in c.load()["sessions"] if s["side"] == "claude"]
        subs = {s["session"]: set(c.channels_for(s, MAIN)) for s in sessions}
        return c._handle_message("tok", "claude", c.config(), channel, m, CL, {JJ, CL, CX, PEER_BOT},
                                 sessions, subs, {}, 0, {})


class BotMention(Fixture):
    def test_some_joined_only_those(self):
        self.started()
        mid = self.say(T2, f"<@{CL}> 看一下")
        self.poll()
        self.assertEqual((self.queued(A), self.queued(B)), ([], [(T2, mid)]))
        self.assertEqual(self.replies(), [])

    def test_none_joined_nobody_and_one_reply(self):
        self.started()
        mid = self.say(T3, f"<@{CL}> 看一下")
        self.poll()
        self.poll()
        self.assertEqual((self.queued(A), self.queued(B)), ([], []))
        self.assertNotIn(mid, self.marked(), "no hourglass, so no unread alert either")
        ctl = self.core.read_json(self.core.STATE / "control-claude.json", {})
        self.assertEqual(ctl.get("wakes") or {}, {}, "nothing counted")
        said = self.replies()
        self.assertEqual(len(said), 1)
        self.assertEqual(said[0], (T3, f"[T-系統]→[JJ]：{SAID}"))

    def test_main_channel_counts_as_main(self):
        self.started()
        self.say(MAIN, f"<@{CL}> 看一下")
        self.poll()
        self.assertEqual((self.queued(A), self.queued(B)), ([], []), "nobody joined main")
        self.assertEqual(len(self.replies(MAIN)), 1)
        registry = json.loads((self.home / "registry.json").read_text("utf-8"))
        registry["sessions"][0]["threads"].append("main")
        (self.home / "registry.json").write_text(json.dumps(registry, ensure_ascii=False), "utf-8")
        mid = self.say(MAIN, f"<@{CL}> 再看")
        self.poll()
        self.assertEqual((self.queued(A), self.queued(B)), ([(MAIN, mid)], []))
        self.assertEqual(len(self.replies(MAIN)), 1)

    def test_a_restart_does_not_answer_again(self):
        self.started()
        mid = self.say(T3, f"<@{CL}> 看一下")
        self.poll()
        self.handle(T3, mid)  # judged again after a restart, or by a second waiter
        self.assertEqual(len(self.replies()), 1)
        self.assertEqual((self.queued(A), self.queued(B)), ([], []))

    def test_an_old_message_gets_no_reply(self):
        self.started()
        mid = self.say(T3, f"<@{CL}> 看一下", ago=2 * 3600)
        self.handle(T3, mid)
        self.assertEqual(self.replies(), [])
        self.assertEqual((self.queued(A), self.queued(B)), ([], []))

    def test_a_name_with_the_bot_follows_the_name_rules(self):
        self.started()
        mid = self.say(T3, f"@Claude-甲 <@{CL}> 看一下")
        hdr = self.say(T3, f"[Claude-別]→[Claude-乙]：<@{CL}> 看", JJ)
        self.poll()
        self.assertEqual((self.queued(A), self.queued(B)), ([(T3, mid)], [(T3, hdr)]))
        self.assertEqual(self.replies(), [])

    def test_the_other_sides_bot_is_nothing_here(self):
        self.started()
        self.say(T3, f"<@{CX}> 看一下")
        self.say(T2, f"<@{CX}> 看一下")
        self.poll()
        self.assertEqual((self.queued(A), self.queued(B), self.replies()), ([], [], []))

    def test_an_ai_mentioning_the_bot_is_as_before(self):
        self.started()
        self.say(T3, f"<@{CL}> 有人在嗎", PEER_BOT)
        mine = self.say(T2, f"<@{CL}> 有人在嗎", PEER_BOT)
        self.poll()
        self.assertEqual((self.queued(A), self.queued(B), self.replies()), ([], [(T2, mine)], []))


if __name__ == "__main__":
    unittest.main()
