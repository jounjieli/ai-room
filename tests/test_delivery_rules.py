"""Two rules of the collector (core/ai_room.py: _handle_message and what feeds it), run as real
rounds (poll_once) against a fake Discord, each test in a shared folder of its own:

- An AI's message reaches a conversation only where that conversation has joined, however it names
  it; the owner's own reaches a conversation anywhere under the room.
- Who the owner is does not depend on how config.json writes his id: as text or as a number
  (_humans). The same in normal delivery, on a first run (a restart with nothing kept) and through
  a pause and its end.

    python -m unittest tests.test_delivery_rules -v
"""
import importlib.util
import json
import os
import re
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

REPO = Path(__file__).resolve().parent.parent
for name in ("CLAUDE_CODE_SESSION_ID", "CLAUDE_CODE_HOST_SESSION_ID", "CODEX_THREAD_ID"):
    os.environ.pop(name, None)  # where the tests run must not decide them

MAIN, T1, T2, T3 = "200000000000000001", "200000000000000003", "200000000000000006", "200000000000000009"
JJ, CL, PEER_BOT = "300000000000000001", "400000000000000001", "400000000000000002"
A = "11111111-aaaa-4bbb-8ccc-00000000000a"  # Claude-甲: the main channel and T1
B = "11111111-aaaa-4bbb-8ccc-00000000000b"  # Claude-乙: the main channel, T1 and T2


class Fixture(unittest.TestCase):
    HUMANS = [JJ]  # as config.json holds the owner

    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="airoom-rules-"))
        self.addCleanup(shutil.rmtree, self.home, True)
        with patch.dict(os.environ, {"AI_ROOM_HOME": str(self.home)}):
            spec = importlib.util.spec_from_file_location("ai_room_rules", REPO / "core" / "ai_room.py")
            self.core = c = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(c)
        (self.home / "config.json").write_text(json.dumps({
            "guild": "1", "main": MAIN, "humans": self.HUMANS, "allow": [JJ, CL, PEER_BOT], "machine": "T",
            "sides": {"claude": {"bot_id": CL, "token_file": ""}}}), "utf-8")
        (self.home / "registry.json").write_text(json.dumps({"version": 1, "sessions": [
            {"side": "claude", "session": A, "label": "Claude-甲", "threads": ["main", T1], "reg": "ra"},
            {"side": "claude", "session": B, "label": "Claude-乙", "threads": ["main", T1, T2], "reg": "rb"},
        ]}, ensure_ascii=False), "utf-8")
        self.msgs, self.n, self.posts = {}, 0, []
        c.token_for = lambda side: "tok"
        c.api = self.api
        c.publish_roster = lambda side: None
        c.sync_roles = lambda side, force=False: None

    # -- a fake Discord ------------------------------------------------------------------------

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
        return listed[::-1][:int(asked["limit"][0])]  # the newest first, as Discord gives them

    def say(self, channel, text, author=JJ):
        self.n += 1
        mid = str(int(self.core._snowflake_at(time.time())) + 1000 + self.n)
        self.msgs.setdefault(channel, []).append(
            {"id": mid, "type": 0, "content": text,
             "author": {"id": author, "username": "jj" if author == JJ else "peer-bot"}})
        return mid

    def ai(self, channel, text):
        return self.say(channel, text, PEER_BOT)

    def poll(self):
        self.core.poll_once("claude")

    def started(self):
        """The collector has run before: it knows where each channel is, nothing is stopped."""
        for channel in (MAIN, T1, T2, T3):
            self.say(channel, "earlier")
        self.poll()

    # -- what the round left ---------------------------------------------------------------------

    def inbox(self, sid):
        """What waits for this conversation, as it would be given to it, then taken."""
        return self.core.take_inbox(sid)

    def ids(self, sid):
        return [(it["channel"], it["id"]) for it in self.inbox(sid)]

    def queued(self, sid):
        """What the collector itself put in this conversation's inbox since the last look: the file as
        it is, before THE INBOX GATE (which holds an AI's event back from a thread not joined as well)."""
        box = self.core.inbox_path(sid)
        lines = box.read_text("utf-8").splitlines() if box.exists() else []
        if box.exists():
            box.unlink()
        return [(it["channel"], it["id"]) for it in map(json.loads, lines)]

    def waiting(self, mid):
        """The conversations the collector marked this message as waiting for (the hourglass)."""
        marks = self.core.read_json(self.core.STATE / "marks-claude.json", {})
        return (marks.get(mid) or {}).get("waiting") or []

    def control(self):
        return self.core.read_json(self.core.STATE / "control-claude.json", {})


class SubscriptionFilter(Fixture):
    """The line in _handle_message that narrows `sessions` to those that joined the channel, for
    every message that is not the owner's: each test here fails without it."""

    def test_an_ai_naming_a_conversation_wakes_it_only_where_it_joined(self):
        self.started()
        there = self.ai(T2, "[Codex-丙]→[Claude-甲,Claude-乙]：請看")  # 甲 has not joined T2
        self.poll()
        self.assertEqual(self.queued(A), [], "named in a thread it has not joined: nothing queued for it")
        self.assertEqual(self.queued(B), [(T2, there)], "the one that joined is")
        self.assertEqual(self.waiting(there), [B], "and the message waits for that one only")
        self.assertEqual(list(self.control().get("wakes") or {}), [B], "nor does it count against 甲's budget")
        here = self.ai(T1, "[Codex-丙]→[Claude-甲]：請看")
        self.poll()
        self.assertEqual(self.ids(A), [(T1, here)], "where it has joined, its tag wakes it")

    def test_an_alias_and_the_at_form_are_held_to_it_too(self):
        registry = json.loads((self.home / "registry.json").read_text("utf-8"))
        registry["sessions"][0]["aliases"] = ["監督"]
        (self.home / "registry.json").write_text(json.dumps(registry, ensure_ascii=False), "utf-8")
        self.started()
        self.ai(T2, "[Codex-丙]→[監督]：請看")
        self.ai(T2, "@Claude-甲 請看")
        everyone = self.ai(T2, "[Codex-丙]→[全部]：大家看")
        self.poll()
        self.assertEqual(self.queued(A), [])
        self.assertEqual(self.queued(B), [(T2, everyone)], "「全部」 is those who joined")

    def test_an_ai_mentioning_the_bot_where_nobody_joined_wakes_nobody(self):
        self.started()
        nobody = self.ai(T3, f"<@{CL}> 有人在嗎")  # nobody here has joined T3
        self.poll()
        self.assertEqual((self.queued(A), self.queued(B), self.waiting(nobody)), ([], [], []))
        mine = self.ai(T2, f"<@{CL}> 有人在嗎")
        self.poll()
        self.assertEqual((self.queued(A), self.queued(B)), ([], [(T2, mine)]), "only those who joined that thread")

    def test_nothing_is_held_for_a_thread_it_has_not_joined(self):
        self.started()
        self.say(MAIN, "!停")
        self.poll()
        held = self.ai(T2, "[Codex-丙]→[Claude-甲,Claude-乙]：請看")
        self.poll()
        missed = self.control().get("missed") or {}
        self.assertNotIn(A, missed, "a pause does not remember, for 甲, a thread 甲 has not joined")
        self.assertEqual(missed[B][T2]["ids"], [held])

    def test_the_owner_reaches_a_conversation_in_a_thread_it_has_not_joined(self):
        self.started()
        mid = self.say(T2, "@Claude-甲 看這裡")
        self.poll()
        got = self.inbox(A)
        self.assertEqual([(it["channel"], it["id"], it["human"]) for it in got], [(T2, mid, True)],
                         "the rule is for messages that are not the owner's")


class OwnerRules:
    """The owner's id in config.json, as HUMANS has it: the same outcome either way."""

    def test_the_helper_gives_text(self):
        c = self.core
        self.assertEqual(c._humans({"humans": self.HUMANS}), {JJ})
        self.assertEqual(c._humans({"humans": [int(JJ), "300000000000000002", 300000000000000003]}),
                         {JJ, "300000000000000002", "300000000000000003"})
        self.assertEqual((c._humans({}), c._humans({"humans": None}), c._humans({"humans": []})), (set(), set(), set()))

    def test_normal_delivery(self):
        self.started()
        named = self.say(T2, "@Claude-甲 看這裡")  # 甲 has not joined T2: only the owner reaches it there
        plain = self.say(T1, "大家注意")
        asked = self.say(MAIN, "!名冊")
        self.poll()
        got = self.inbox(A)
        self.assertEqual([(it["channel"], it["id"], it["human"]) for it in got], [(T2, named, True), (T1, plain, True)],
                         "his own messages, marked as his; his query wakes nobody")
        self.assertEqual([(it["id"], it["human"]) for it in self.inbox(B)], [(plain, True)])
        answers = [text for channel, text in self.posts if channel == MAIN and "登記的對話" in text]
        self.assertEqual(len(answers), 1, f"his query {asked} is answered")
        self.assertEqual(self.control().get("wakes") or {}, {}, "none of it counts against an AI budget")

    def test_a_first_run_finds_the_stop_he_gave_before(self):
        for channel in (MAIN, T1, T2, T3):
            self.say(channel, "earlier")
        stop = self.say(T1, "!停")  # said before this collector ever ran here (a restart with nothing kept)
        self.poll()
        ctl = self.control()
        self.assertEqual((ctl.get("cmd"), ctl.get("stop")), (stop, True))
        held = self.ai(T2, "[Codex-丙]→[Claude-乙]：請看")
        own = self.say(T2, "@Claude-乙 這是我本人")
        self.poll()
        self.assertEqual([(it["id"], it["human"]) for it in self.inbox(B)], [(own, True)],
                         "the AI's is held, his own comes through")
        self.assertEqual(self.control()["missed"][B][T2]["ids"], [held])

    def test_a_pause_and_its_end(self):
        self.started()
        stop = self.say(MAIN, "！停")  # the full-width mark Chinese input types
        self.poll()
        ctl = self.control()
        self.assertEqual((ctl.get("cmd"), ctl.get("stop")), (stop, True))
        self.assertEqual(len([t for ch, t in self.posts if ch == MAIN and "已暫停" in t]), 1)
        self.assertEqual((self.ids(A), self.ids(B)), ([], []), "a switch wakes nobody by itself")
        held = self.ai(T2, "[Codex-丙]→[Claude-乙]：請看")
        own = self.say(T2, "@Claude-乙 這是我本人")
        self.poll()
        self.assertEqual([(it["id"], it["human"]) for it in self.inbox(B)], [(own, True)])
        go = self.say(MAIN, "!繼續")
        self.poll()
        ctl = self.control()
        self.assertEqual((ctl.get("cmd"), ctl.get("stop"), ctl.get("missed")), (go, False, {}))
        got = self.inbox(B)
        self.assertEqual([(it["channel"], it.get("ids"), it.get("n")) for it in got if "n" in it], [(T2, [held], 1)],
                         "what the pause held is pointed out")
        self.assertEqual([(it["id"], it["human"]) for it in got if "n" not in it], [(go, True)])
        self.assertEqual(self.ids(A), [], "nothing was held for 甲")
        self.assertEqual(len([t for ch, t in self.posts if ch == MAIN and "已恢復" in t]), 1)
        after = self.ai(T2, "[Codex-丙]→[Claude-乙]：再看一次")
        self.poll()
        self.assertEqual(self.ids(B), [(T2, after)], "and AI messages wake again")


class OwnerAsText(OwnerRules, Fixture):
    HUMANS = [JJ]


class OwnerAsNumber(OwnerRules, Fixture):
    HUMANS = [int(JJ)]


class OneReader(unittest.TestCase):
    def test_the_owner_set_is_read_in_one_place(self):
        source = (REPO / "core" / "ai_room.py").read_text("utf-8")
        sets = re.findall(r'^.*(?:set\(|\{)[^\n]*\.get\("humans"\).*$', source, re.M)
        self.assertEqual([line.strip() for line in sets], ['return {str(h) for h in (cfg.get("humans") or [])}'],
                         "every 'is this the owner' goes through _humans")
        for name in ("handle_command", "poll_once", "_bootstrap_control", "_handle_message"):
            body = source.split(f"\ndef {name}(", 1)[1].split("\ndef ", 1)[0]
            self.assertIn("_humans(cfg)", body, name)


if __name__ == "__main__":
    unittest.main()
