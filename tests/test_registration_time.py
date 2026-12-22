"""A conversation is never handed a message written before it registered (core/ai_room.py: poll_once).

While a side has no registered conversation its collector skips its rounds and the positions stay
where they were. The first conversation to register afterwards was handed everything said in
between (the owner's unaddressed messages, an AI's 「全部」): each with its hourglass, counted in its
budget, and unread alerts after. Measured: an hour's gap, 9 messages, 4 handed over; a day's gap on
the Codex side, 168 messages, 96 handed over.

Real rounds (poll_once) against a fake Discord, each test in a shared folder of its own. What must
not change is here too: the catch-up of a conversation that was already registered when the
messages were written (the computer was off for a day), and the replay of a stop and its end.

    python -m unittest tests.test_registration_time -v
"""
import importlib.util
import json
import os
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

MAIN, T1 = "200000000000000001", "200000000000000003"
JJ, OWN, PEER_BOT = "300000000000000001", "400000000000000001", "400000000000000002"
OLD = "22222222-aaaa-4bbb-8ccc-00000000000a"  # registered long before the messages
NEW = "22222222-aaaa-4bbb-8ccc-00000000000b"  # registers after them
HOUR, DAY = 3600.0, 86400.0


class Fixture(unittest.TestCase):
    SIDE = "claude"

    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="airoom-regtime-"))
        self.addCleanup(shutil.rmtree, self.home, True)
        with patch.dict(os.environ, {"AI_ROOM_HOME": str(self.home)}):
            spec = importlib.util.spec_from_file_location("ai_room_regtime", REPO / "core" / "ai_room.py")
            self.core = c = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(c)
        self.now = time.time()
        self.config()
        self.entries, self.msgs, self.n, self.calls = [], {}, 0, []
        self.write_registry()
        c.token_for = lambda side: "tok"
        c.api = self.api
        c.publish_roster = lambda side: None
        c.sync_roles = lambda side, force=False: None

    def config(self, **more):
        (self.home / "config.json").write_text(json.dumps({
            "guild": "1", "main": MAIN, "humans": [JJ], "allow": [JJ, OWN, PEER_BOT], "machine": "T",
            "sides": {self.SIDE: {"bot_id": OWN, "token_file": ""}}, **more}), "utf-8")

    # -- a fake Discord ------------------------------------------------------------------------

    def api(self, token, method, path, body=None, files=None):
        if path.startswith("/guilds/1/threads/active"):
            return {"threads": [{"id": T1, "parent_id": MAIN, "name": "串"}]}
        if path.startswith("/guilds/1/roles"):
            return []
        channel = path.split("?")[0].split("/")[2]
        if method != "GET":
            self.calls.append((method, path, (body or {}).get("content") or ""))
            return {"id": "999", "name": "x"}
        asked = parse_qs(urlsplit(path).query)
        listed = sorted(self.msgs.get(channel, []), key=lambda m: int(m["id"]))
        if "after" in asked:
            return [m for m in listed if int(m["id"]) > int(asked["after"][0])][:int(asked["limit"][0])]
        return listed[::-1][:int(asked["limit"][0])]  # the newest first, as Discord gives them

    def say(self, ago, text, author=JJ, channel=MAIN):
        """A message written `ago` seconds ago: its id says so, as Discord's ids do."""
        self.n += 1
        mid = str(int(self.core._snowflake_at(self.now - ago)) + self.n)
        self.msgs.setdefault(channel, []).append(
            {"id": mid, "type": 0, "content": text,
             "author": {"id": author, "username": "jj" if author == JJ else "peer-bot"}})
        return mid

    def ai(self, ago, text, channel=MAIN):
        return self.say(ago, text, PEER_BOT, channel)

    # -- the registry, as join-room writes it ----------------------------------------------------

    def write_registry(self):
        (self.home / "registry.json").write_text(
            json.dumps({"version": 1, "sessions": self.entries}, ensure_ascii=False), "utf-8")

    def register(self, sid, label, ago, joined=True):
        """This conversation registered `ago` seconds ago (`joined` False: an entry that does not say)."""
        entry = {"side": self.SIDE, "session": sid, "label": label, "threads": ["main"], "note": "",
                 "reg": "r" + sid[-1] + str(len(self.entries))}
        if joined:
            entry["joined"] = time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(self.now - ago))
        self.entries.append(entry)
        self.write_registry()

    def leave(self, sid):
        self.entries[:] = [e for e in self.entries if e["session"] != sid]
        self.write_registry()

    def poll(self):
        return self.core.poll_once(self.SIDE)

    def collected_until(self, ago):
        """The collector's last round was `ago` seconds ago: it stands at what had been said by then."""
        self.core.write_json(self.core.STATE / f"poll-cursor-{self.SIDE}.json", {
            MAIN: self.core._snowflake_at(self.now - ago), "__last_poll": self.now - ago})
        self.core.write_json(self.core.STATE / f"control-{self.SIDE}.json", {"cmd": "0", "stop": False})

    # -- what the round left ---------------------------------------------------------------------

    def queued(self, sid):
        """What the collector put in this conversation's inbox: the file as it is."""
        box = self.core.inbox_path(sid)
        return [json.loads(line) for line in box.read_text("utf-8").splitlines()] if box.exists() else []

    def ids(self, sid):
        return [it["id"] for it in self.queued(sid)]

    def marks(self):
        return self.core.read_json(self.core.STATE / f"marks-{self.SIDE}.json", {})

    def waiting_for(self, sid):
        return sorted(mid for mid, e in self.marks().items() if sid in (e.get("waiting") or []))

    def control(self):
        return self.core.read_json(self.core.STATE / f"control-{self.SIDE}.json", {})

    def hourglasses(self):
        return [path.split("/")[4] for method, path, _ in self.calls if method == "PUT" and "/reactions/" in path]

    def alerts(self):
        return [text for method, path, text in self.calls if method == "POST" and "還沒讀這裡給它的訊息" in text]

    def nothing_for(self, sid):
        self.assertEqual(self.queued(sid), [], "nothing is handed to it")
        self.assertEqual(self.waiting_for(sid), [], "no message waits for it (no hourglass)")
        self.assertNotIn(sid, self.control().get("wakes") or {}, "nothing counts against its budget")
        self.assertNotIn(sid, self.control().get("missed") or {}, "nothing is held for it either")

    def an_hour_of_talk(self, start=HOUR, step=400.0):
        """Nine messages, one every `step` seconds from `start` ago: the four a conversation in the
        main channel is woken by (the owner's unaddressed ones, an AI's 「全部」), and five it is not."""
        told = [(JJ, "大家注意一下", True), (JJ, "@別人 你看這個", False), (PEER_BOT, "[Codex-丙]→[全部]：進度更新", True),
                (PEER_BOT, "[Codex-丙]→[別人]：請看", False), (JJ, "補充一點", True), (PEER_BOT, "[Codex-丙]→[JJ]：回報", False),
                (OWN, "[舊對話]→[JJ]：做完了", False), (PEER_BOT, "[Codex-丙]→[全部]：再更新", True), (JJ, "!說明", False)]
        ids = [(self.say(start - i * step, text, author), wakes) for i, (author, text, wakes) in enumerate(told)]
        return [mid for mid, _ in ids], [mid for mid, wakes in ids if wakes]


class AfterAGap(Fixture):
    """Each test here fails without the rule in poll_once."""

    def test_an_hours_gap_hands_the_first_conversation_nothing_from_before_it_registered(self):
        self.config(unread_alert=0.05)  # an unread alert would come at once
        self.collected_until(2 * HOUR)
        everything, would_wake = self.an_hour_of_talk()  # nobody on this side is registered: rounds are skipped
        self.assertFalse(self.poll())
        self.assertEqual((len(everything), len(would_wake)), (9, 4))
        self.register(NEW, "新對話", ago=30)
        self.poll()
        self.nothing_for(NEW)
        time.sleep(0.1)
        self.poll()
        self.assertEqual((self.hourglasses(), self.alerts()), ([], []), "no mark on Discord, no unread alert")
        cursor = self.core.read_json(self.core.STATE / "poll-cursor-claude.json", {})
        self.assertEqual(cursor[MAIN], everything[-1], "the gap is behind the collector all the same")
        after = self.say(-1, "新對話在嗎")  # said after it registered
        self.poll()
        self.assertEqual(self.ids(NEW), [after], "from its registration on it is handed everything")
        self.assertEqual(self.waiting_for(NEW), [after])

    def test_the_other_conversations_of_the_round_are_judged_as_if_it_were_not_there_yet(self):
        self.register(OLD, "舊對話", ago=2 * DAY)
        self.collected_until(2 * HOUR)
        everything, would_wake = self.an_hour_of_talk()
        self.register(NEW, "新對話", ago=1000)  # between the seventh message and the eighth
        self.poll()
        self.assertEqual(self.ids(OLD), would_wake, "the one registered all along gets all of it")
        self.assertEqual(self.ids(NEW), [everything[7]], "the new one only what was said after it registered")
        self.assertEqual(self.waiting_for(NEW), [everything[7]])
        self.assertEqual(len(self.control()["wakes"][NEW]), 1, "one AI message counts against its budget, not two")

    def test_a_conversation_that_left_and_came_back_gets_nothing_from_while_it_was_away(self):
        self.register(NEW, "新對話", ago=2 * DAY)
        self.collected_until(2 * HOUR)
        self.leave(NEW)
        self.an_hour_of_talk()
        self.poll()
        self.register(NEW, "新對話", ago=30)  # the same conversation, the same tag: a new registration
        self.poll()
        self.nothing_for(NEW)

    def test_a_stop_and_its_end_from_before_it_registered_hand_it_nothing(self):
        self.collected_until(2 * HOUR)
        stop = self.say(3000, "!停")
        self.ai(2400, "[Codex-丙]→[全部]：停的時候說的")
        go = self.say(1800, "!繼續")
        self.register(NEW, "新對話", ago=30)
        self.poll()
        self.nothing_for(NEW)
        ctl = self.control()
        self.assertEqual((ctl["cmd"], ctl["stop"]), (go, False), f"the switches themselves are replayed ({stop} then {go})")


class ADayOnTheCodexSide(Fixture):
    SIDE = "codex"

    def test_a_days_gap_hands_the_first_conversation_nothing(self):
        self.collected_until(DAY + HOUR)
        hour = [(JJ, "大家注意一下", True), (PEER_BOT, "[Claude-甲]→[全部]：進度更新", True), (JJ, "@別人 你看這個", False),
                (JJ, "補充一點", True), (PEER_BOT, "[Claude-甲]→[別人]：請看", False),
                (PEER_BOT, "[Claude-甲]→[全部]：再更新", True), (PEER_BOT, "[Claude-甲]→[JJ]：回報", False)]
        wakes = 0
        for h in range(24):
            for i, (author, text, woke) in enumerate(hour):
                self.say(DAY - h * HOUR - i * 500, text, author)
                wakes += woke
        self.assertEqual((sum(len(v) for v in self.msgs.values()), wakes), (168, 96))
        self.assertFalse(self.poll())
        self.register(NEW, "Codex-新", ago=30)
        self.poll()
        self.nothing_for(NEW)
        self.assertEqual(self.hourglasses(), [])
        after = self.say(-1, "Codex 在嗎")
        self.poll()
        self.assertEqual(self.ids(NEW), [after])


class WhatStays(Fixture):
    """These pass with and without the rule: it must change none of them."""

    def test_a_new_install_with_history_still_gets_none_of_it(self):
        self.an_hour_of_talk()
        self.an_hour_of_talk(start=40, step=1.0)  # some of it said seconds before
        self.register(NEW, "新對話", ago=30)
        self.poll()  # the first round ever only notes where each channel stands
        self.assertEqual((self.queued(NEW), self.marks()), ([], {}))
        after = self.say(-1, "新對話在嗎")
        self.poll()
        self.assertEqual(self.ids(NEW), [after])

    def test_the_catch_up_after_a_day_off_is_what_it_was(self):
        self.register(OLD, "舊對話", ago=30 * DAY)
        self.collected_until(DAY + HOUR)  # the computer went off then
        everything, mine = self.an_hour_of_talk(start=DAY, step=9000.0)
        self.poll()
        got = self.queued(OLD)
        self.assertEqual([it["id"] for it in got], mine, "all of what it was sent while the computer was off")
        self.assertEqual([(it["channel"], it["main"], it["from"], it["tag"], it["human"], it["reg"]) for it in got],
                         [(MAIN, True, "jj", "", True, "ra0"), (MAIN, True, "peer-bot", "Codex-丙", False, "ra0"),
                          (MAIN, True, "jj", "", True, "ra0"), (MAIN, True, "peer-bot", "Codex-丙", False, "ra0")])
        self.assertEqual(self.waiting_for(OLD), sorted(mine), "each waits for it")
        self.assertEqual(sorted(self.hourglasses()), sorted(mine), "each got its hourglass")
        self.assertEqual({mid: e.get("alert") for mid, e in self.marks().items()},
                         {mine[0]: [OLD], mine[1]: None, mine[2]: [OLD], mine[3]: None},
                         "his own are the ones an unread alert would be about")
        self.assertEqual(len(self.control()["wakes"][OLD]), 2, "the two AI messages count against its budget")

    def test_the_replay_of_a_stop_and_its_end_is_what_it_was(self):
        self.register(OLD, "舊對話", ago=30 * DAY)
        self.collected_until(DAY + HOUR)
        before = self.ai(DAY, "[Codex-丙]→[舊對話]：停之前")
        self.say(DAY - 1000, "!停")
        held = [self.ai(DAY - 2000, "[Codex-丙]→[舊對話]：停的時候說的"), self.ai(DAY - 2500, "[Codex-丙]→[全部]：也是")]
        own = self.say(DAY - 3000, "@舊對話 這是我本人")
        go = self.say(DAY - 4000, "!繼續")
        after = self.ai(DAY - 5000, "[Codex-丙]→[舊對話]：恢復之後")
        self.poll()
        got = self.queued(OLD)
        self.assertEqual([(it["id"], it.get("ids"), it.get("n"), it["from"]) for it in got],
                         [(before, None, None, "peer-bot"), (own, None, None, "jj"),
                          (held[-1], held, 2, "暫停期間的訊息"), (go, None, None, "JJ"), (after, None, None, "peer-bot")],
                         "before the stop; his own through it; at its end a pointer to what was held, and the end itself")
        ctl = self.control()
        self.assertEqual((ctl["cmd"], ctl["stop"], ctl["missed"]), (go, False, {}))
        self.assertEqual(self.waiting_for(OLD), sorted([before, own, after]))

    def test_an_entry_that_does_not_say_when_it_registered_is_judged_as_before(self):
        self.collected_until(2 * HOUR)
        everything, would_wake = self.an_hour_of_talk()
        self.register(NEW, "新對話", ago=30, joined=False)  # written by an older build, or by hand
        self.poll()
        self.assertEqual(self.ids(NEW), would_wake)

    def test_a_clock_running_ahead_does_not_lose_what_is_said_right_after_registering(self):
        self.collected_until(2 * HOUR)
        self.register(NEW, "新對話", ago=-20)  # this computer's clock is 20 seconds ahead of Discord's
        first = self.say(0, "新對話在嗎")  # by Discord's clock, "before" the time the entry has
        self.poll()
        self.assertEqual(self.ids(NEW), [first])


if __name__ == "__main__":
    unittest.main()
