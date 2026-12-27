"""Two rules of the collector (core/ai_room.py: _handle_message and what feeds it), run as real
rounds (poll_once) against a fake Discord, each test in a shared folder of its own:

- An AI's message reaches a conversation where that conversation has joined; where it has not, only
  when the message itself names it by its tag or an alias exactly as written (THE DIRECT NAME, the
  owner's decision of 12-26). 「全部」, a Bot, the start of a name, a name that is only near and a
  message that names nobody stay with those that joined. The owner's own reaches a conversation he
  names anywhere under the room; his plain typing only those that joined.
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
    """The line in _handle_message that narrows `sessions`, for every message that is not the
    owner's, to those that joined the channel or that the message names itself (THE DIRECT NAME)."""

    def alias(self, name="監督"):
        registry = json.loads((self.home / "registry.json").read_text("utf-8"))
        registry["sessions"][0]["aliases"] = [name]
        (self.home / "registry.json").write_text(json.dumps(registry, ensure_ascii=False), "utf-8")

    def threads(self, sid):
        registry = json.loads((self.home / "registry.json").read_text("utf-8"))
        return next(e["threads"] for e in registry["sessions"] if e["session"] == sid)

    def test_an_ai_naming_a_conversation_by_its_tag_wakes_it_where_it_has_not_joined(self):
        self.started()
        there = self.ai(T2, "[Codex-丙]→[Claude-甲,Claude-乙]：請看")  # 甲 has not joined T2
        self.poll()
        box = self.core.inbox_path(A)
        queued = [json.loads(line) for line in box.read_text("utf-8").splitlines()]
        self.assertEqual([(it["channel"], it["id"], it.get("direct"), it["human"]) for it in queued],
                         [(T2, there, ["Claude-甲"], False)], "queued for it, marked with the name it wrote")
        self.assertEqual(self.ids(A), [(T2, there)], "and given to it: the gate at hand-over lets what names it through")
        self.assertEqual(self.ids(B), [(T2, there)], "the one that joined gets it as before")
        self.assertEqual(sorted(self.waiting(there)), sorted([A, B]), "the message waits for both")
        self.assertEqual(sorted(self.control().get("wakes") or {}), sorted([A, B]), "and it counts against 甲's budget as any AI's message")
        self.assertEqual(self.threads(A), ["main", T1], "being named joins it to nothing")
        self.poll()
        self.assertEqual((self.queued(A), self.queued(B)), ([], []), "once: another round gives it no second time")
        after = self.ai(T2, "[Codex-丙]：補充一點")  # the next message there names nobody
        everyone = self.ai(T2, "[Codex-丙]→[全部]：大家看")
        self.poll()
        self.assertEqual(self.queued(A), [], "what follows in that thread and does not name it stays out")
        self.assertEqual(self.queued(B), [(T2, after), (T2, everyone)], "「全部」 is those who joined")

    def test_an_alias_and_the_at_form_name_it_too_when_written_exactly(self):
        self.alias()
        self.started()
        by_alias = self.ai(T2, "[Codex-丙]→[監督]：請看")
        at_form = self.ai(T2, "@Claude-甲 請看")
        self.poll()
        self.assertEqual(self.ids(A), [(T2, by_alias), (T2, at_form)])

    def test_a_tag_given_up_since_brings_nothing_that_named_it(self):
        """What named it reaches it in a thread it has not joined only while it still goes by that
        name: the same registration under another tag does not get what was written to the tag it
        gave up (its reminder neither); an alias it keeps still brings what named the alias."""
        self.alias()
        self.started()
        self.ai(T2, "[Codex-丙]→[Claude-甲]：請看")
        by_alias = self.ai(T2, "[Codex-丙]→[監督]：請看")
        self.poll()
        registry = json.loads((self.home / "registry.json").read_text("utf-8"))
        registry["sessions"][0]["label"] = "Claude-丁"  # the same registration, another tag
        (self.home / "registry.json").write_text(json.dumps(registry, ensure_ascii=False), "utf-8")
        self.assertEqual(self.ids(A), [(T2, by_alias)], "only what named a name it still has")

    def test_a_name_that_is_only_near_wakes_no_conversation_that_has_not_joined(self):
        self.alias()
        self.started()
        for text in ("[Codex-丙]→[Claude-甲2]：請看",  # another name that begins with its tag
                     "[Codex-丙]→[claude-甲]：請看",  # its tag in other letters
                     "[Codex-丙]→[Claude－甲]：請看",  # a full-width hyphen
                     "@Claude-甲幫我看",  # the start of a longer token
                     "@claude-甲 請看",
                     "@監督們 請看",
                     "[Codex-丙]→[Claude-乙]：請看 Claude-甲 做的",  # named in the text, not as a recipient
                     "[Claude-甲]→[Claude-甲]：我自己"):  # its own tag as the sender: never its own message
            self.ai(T2, text)
        self.ai(T2, "請 Claude-甲 看一下")  # no header at all
        self.say(T2, "[Codex-丙]→[Claude-甲]：請看", "400000000000000099")  # a Bot config.json does not allow
        self.poll()
        self.assertEqual(self.queued(A), [])
        self.assertEqual(self.control().get("wakes", {}).get(A), None, "none of them counts against its budget")

    def test_the_owners_plain_typing_reaches_only_those_that_joined(self):
        """His words of 12-26: typing in a thread used to wake many conversations that had nothing to
        do with it. Naming one is what reaches it."""
        self.started()
        plain = self.say(T2, "這個串的各位，進度如何")
        reply = self.say(T2, "好，照這樣")
        self.poll()
        self.assertEqual(self.queued(A), [], "甲 has not joined T2")
        self.assertEqual(self.queued(B), [(T2, plain), (T2, reply)])

    def test_an_ai_mentioning_the_bot_where_nobody_joined_wakes_nobody(self):
        self.started()
        nobody = self.ai(T3, f"<@{CL}> 有人在嗎")  # nobody here has joined T3
        self.poll()
        self.assertEqual((self.queued(A), self.queued(B), self.waiting(nobody)), ([], [], []))
        mine = self.ai(T2, f"<@{CL}> 有人在嗎")
        self.poll()
        self.assertEqual((self.queued(A), self.queued(B)), ([], [(T2, mine)]), "only those who joined that thread")

    def test_a_pause_holds_for_a_thread_not_joined_only_what_names_it(self):
        self.started()
        self.say(MAIN, "!停")
        self.poll()
        unnamed = self.ai(T2, "[Codex-丙]→[全部]：大家看")
        self.poll()
        missed = self.control().get("missed") or {}
        self.assertNotIn(A, missed, "a pause does not remember, for 甲, a thread 甲 has not joined")
        self.assertEqual(missed[B][T2]["ids"], [unnamed])
        held = self.ai(T2, "[Codex-丙]→[Claude-甲]：請看")
        self.poll()
        self.assertEqual(self.queued(A), [], "held: not given while he has stopped everything")
        slot = self.control()["missed"][A][T2]
        self.assertEqual((slot["ids"], slot.get("direct")), ([held], {held: ["Claude-甲"]}))
        self.say(MAIN, "!繼續")
        self.poll()
        got = self.inbox(A)  # through the gate, as a conversation takes it
        self.assertEqual([(it["channel"], it.get("ids")) for it in got if "n" in it], [(T2, [held])],
                         "handed back when he lets them go on: a pointer to what named it there")

    def test_after_it_left_a_thread_a_pause_hands_back_only_what_named_it(self):
        self.started()
        self.say(MAIN, "!停")
        self.poll()
        self.ai(T1, "[Codex-丙]→[全部]：大家看")  # 甲 follows T1 for now
        named = self.ai(T1, "[Codex-丙]→[Claude-甲]：請看")
        self.ai(T1, "[Codex-丙]：補充")
        self.poll()
        self.assertEqual(self.control()["missed"][A][T1]["n"], 3)
        registry = json.loads((self.home / "registry.json").read_text("utf-8"))
        registry["sessions"][0]["threads"] = ["main"]  # it leaves T1, the same registration
        (self.home / "registry.json").write_text(json.dumps(registry, ensure_ascii=False), "utf-8")
        self.say(MAIN, "!繼續")
        self.poll()
        got = [(it["channel"], it["ids"], it["n"], it["id"]) for it in self.inbox(A) if "n" in it]
        self.assertEqual(got, [(T1, [named], 1, named)], "what did not name it is not handed back there")
        self.assertEqual([(it["channel"], it["n"]) for it in self.inbox(B) if "n" in it], [(T1, 2)],
                         "乙 still follows it: all that it was held from (the one naming 甲 was never 乙's)")

    # -- THE DIRECT NAME, message by message, in a pointer to what a pause held ------------------------

    def entry(self, **change):
        registry = json.loads((self.home / "registry.json").read_text("utf-8"))
        registry["sessions"][0].update(change)  # 甲: the same registration
        (self.home / "registry.json").write_text(json.dumps(registry, ensure_ascii=False), "utf-8")

    def switch(self, word):
        self.say(MAIN, word)
        self.poll()

    def pointers(self, sid):
        """The pointers this conversation is given now, as it takes them (through the gate)."""
        return [(it["channel"], it["ids"], it["n"], it["id"], it.get("direct")) for it in self.inbox(sid) if "n" in it]

    def test_a_token_one_character_longer_than_a_tag_is_not_that_tag(self):
        """A tag may have 40 characters, and an "@" token used to be read up to 40 as well: of a
        longer token only the first 40 were kept, and those spelled the tag."""
        tag = "甲" * 40
        self.entry(label=tag)
        self.started()
        whole = self.ai(T2, f"@{tag} 請看")
        for text in (f"@{tag}X 請看", f"@{tag}乙 請看", f"@{tag}XYZ：請看", f"[Codex-丙]→[{tag}X]：請看"):
            self.ai(T2, text)
        self.poll()
        self.assertEqual(self.ids(A), [(T2, whole)], "only the token that is the tag and nothing more")
        typed = self.say(T2, f"@{tag}幫我看")  # the owner's own: the longest name the token starts with, as before
        self.say(T2, f"@{tag}X 幫我看")  # but never a tag that only begins the token
        self.poll()
        self.assertEqual(self.queued(A), [(T2, typed)])

    def test_a_tag_given_up_after_the_pause_ended_takes_only_its_own_messages_along(self):
        """Between !繼續 and the moment the conversation takes the pointer it may give a tag up: what
        was written to that tag goes, what named a name it keeps stays, and the count follows."""
        self.alias()
        self.started()
        self.switch("!停")
        self.ai(T2, "[Codex-丙]→[Claude-甲]：請看")  # 甲 has not joined T2
        by_alias = self.ai(T2, "[Codex-丙]→[監督]：請看")
        self.poll()
        self.switch("!繼續")
        self.entry(label="Claude-丁")
        self.assertEqual(self.core._told_ids(A, T2), [by_alias])
        self.assertEqual(self.pointers(A), [(T2, [by_alias], 1, by_alias, {by_alias: ["監督"]})])

    def test_leaving_a_thread_after_the_pause_ended_keeps_what_named_it(self):
        self.started()
        self.switch("!停")
        self.ai(T1, "[Codex-丙]→[全部]：大家看")  # 甲 follows T1
        named = self.ai(T1, "[Codex-丙]→[Claude-甲]：請看")
        self.poll()
        self.switch("!繼續")  # the pointer it is handed is the whole of the thread
        self.entry(threads=["main"])  # and it leaves before it takes it
        self.assertEqual(self.core._told_ids(A, T1), [named])
        self.assertEqual(self.pointers(A), [(T1, [named], 1, named, {named: ["Claude-甲"]})],
                         "as an event that named it would still be its: the one for everyone is not")

    def test_a_second_pause_does_not_bring_back_what_an_earlier_one_pointed_to(self):
        """What a hook told the conversation of pauses is one record a thread. The first pointer was
        for a thread it followed; it left; the second names it there. Joined in that record, each
        message is still judged by itself."""
        self.started()
        self.switch("!停")
        everyone = self.ai(T1, "[Codex-丙]→[全部]：大家看")
        self.poll()
        self.switch("!繼續")
        self.core._note_notified(A, self.inbox(A))  # a hook took it and told the conversation
        self.entry(threads=["main"])
        self.switch("!停")
        named = self.ai(T1, "[Codex-丙]→[Claude-甲]：請看")
        self.poll()
        self.switch("!繼續")
        self.core._note_notified(A, self.inbox(A))
        record = self.core.read_json(self.core._notified_path(A), {})[f"{T1}:pause:ra"]
        self.assertEqual((record["ids"], record["n"], record.get("direct")),
                         ([everyone, named], 2, {named: ["Claude-甲"]}))
        self.assertEqual(self.core._told_ids(A, T1), [named], "the one for everyone is not its any more")
        again = [(it["ids"], it["n"], it["id"]) for it in self.core._unread_notices(A, 0) if "n" in it]
        self.assertEqual(again, [([named], 1, named)], "nor is it reminded of it")

    def test_reading_one_of_them_leaves_the_others_with_their_own_names(self):
        self.alias()
        self.started()
        self.switch("!停")
        by_tag = self.ai(T2, "[Codex-丙]→[Claude-甲]：請看")
        by_alias = self.ai(T2, "[Codex-丙]→[監督]：請看")
        self.poll()
        self.switch("!繼續")
        self.core._mark_read(A, T2, [by_tag])  # `read` showed the first while the pointer waits in the inbox
        line = [json.loads(x) for x in self.core.inbox_path(A).read_text("utf-8").splitlines() if '"n"' in x]
        self.assertEqual([(it["ids"], it["n"], it["id"], it["direct"]) for it in line],
                         [([by_alias], 1, by_alias, {by_alias: ["監督"]})])
        self.entry(aliases=[])  # the alias goes: nothing in the pointer names it any more
        self.assertEqual(self.pointers(A), [])

    def test_reading_one_of_them_after_a_hook_told_of_both(self):
        self.alias()
        self.started()
        self.switch("!停")
        by_tag = self.ai(T2, "[Codex-丙]→[Claude-甲]：請看")
        by_alias = self.ai(T2, "[Codex-丙]→[監督]：請看")
        self.poll()
        self.switch("!繼續")
        self.core._note_notified(A, self.inbox(A))
        self.core._mark_read(A, T2, [by_alias])
        record = self.core.read_json(self.core._notified_path(A), {})[f"{T2}:pause:ra"]
        self.assertEqual((record["ids"], record["n"], record["id"], record["direct"]),
                         ([by_tag], 1, by_tag, {by_tag: ["Claude-甲"]}))
        self.entry(label="Claude-丁")
        self.assertEqual(self.core._told_ids(A, T2), [], "the one left was written to the tag it gave up")

    def test_the_notices_of_two_ids_are_joined_message_by_message(self):
        """THE FOLLOW joins what two ids of one conversation were told (_merge_notified)."""
        key = f"{T2}:pause:ra"
        old = {key: {"channel": T2, "id": "5", "ids": ["3", "5"], "n": 2, "t": 1.0, "reg": "ra",
                     "direct": {"3": ["Claude-甲"], "5": ["監督"]}}}
        new = {key: {"channel": T2, "id": "9", "ids": ["4", "9"], "n": 2, "t": 2.0, "reg": "ra", "direct": {"9": ["Claude-甲"]}}}
        got = self.core._merge_notified(old, new)[key]
        self.assertEqual((got["ids"], got["n"], got["id"], got["direct"]),
                         (["3", "4", "5", "9"], 4, "9", {"3": ["Claude-甲"], "5": ["監督"], "9": ["Claude-甲"]}))
        plain = {key: {"channel": T2, "id": "4", "ids": ["4"], "n": 1, "t": 2.0, "reg": "ra"}}
        self.assertEqual(self.core._merge_notified(old, plain)[key]["direct"], {"3": ["Claude-甲"], "5": ["監督"]})
        self.assertNotIn("direct", self.core._merge_notified(plain, plain)[key])

    # -- a pointer keeps every message it stands for; one long recipient costs the others nothing -----

    def held(self, named, plain, channel=T1):
        """Sent while he has stopped everything: `named` messages naming 甲, then `plain` for everyone."""
        ids = []
        for i in range(named + plain):
            ids.append(self.ai(channel, f"[Codex-丙]→[{'Claude-甲' if i < named else '全部'}]：第 {i} 則"))
            if i % 25 == 24:
                self.poll()
        self.poll()
        return ids

    def test_telling_a_conversation_of_a_long_pause_loses_none_of_it(self):
        """There was a limit of 200 messages a thread, kept in several places each by itself: the one
        that named it, then 200 for everyone, and being told of them took the first away."""
        self.started()
        self.switch("!停")
        ids = self.held(1, 200)
        slot = self.control()["missed"][A][T1]
        self.assertEqual((slot["n"], slot["ids"], slot.get("direct")), (201, ids, {ids[0]: ["Claude-甲"]}))
        self.switch("!繼續")
        self.assertEqual(self.core._told_ids(A, T1), ids)
        got = self.inbox(A)
        self.assertEqual([(it["n"], it["ids"], it["id"], it.get("direct")) for it in got if "n" in it],
                         [(201, ids, ids[-1], {ids[0]: ["Claude-甲"]})])
        self.core._note_notified(A, got)  # a hook took it and told the conversation
        self.assertEqual(self.core._told_ids(A, T1), ids, "told of them: every one is still its own to read")
        self.entry(threads=["main"])
        self.assertEqual(self.core._told_ids(A, T1), ids[:1], "off the thread: the one that named it, the oldest")

    def test_more_than_two_hundred_that_named_it_keep_their_names_and_no_other_gets_one(self):
        self.started()
        self.switch("!停")
        ids = self.held(201, 5)
        self.switch("!繼續")
        got = [it for it in self.inbox(A) if "n" in it]
        self.assertEqual([(it["n"], it["ids"], it["id"]) for it in got], [(206, ids, ids[-1])])
        self.assertEqual(list(got[0]["direct"]), ids[:201])
        self.core._note_notified(A, got)
        self.assertEqual(self.core._told_ids(A, T1), ids)
        self.entry(threads=["main"])
        self.assertEqual(self.core._told_ids(A, T1), ids[:201], "off the thread: all that named it, none of the rest")

    def test_several_pauses_told_of_are_one_record_with_every_message(self):
        self.started()
        told = []
        for _ in range(3):
            self.switch("!停")
            told += self.held(1, 80)
            self.switch("!繼續")
            self.core._note_notified(A, self.inbox(A))
        record = self.core.read_json(self.core._notified_path(A), {})[f"{T1}:pause:ra"]
        named = [told[0], told[81], told[162]]
        self.assertEqual((record["n"], record["ids"], list(record["direct"])), (243, told, named))
        self.assertEqual(self.core._told_ids(A, T1), told)
        self.entry(threads=["main"])
        self.assertEqual(self.core._told_ids(A, T1), named)

    def test_the_notices_of_two_ids_keep_every_message_beyond_two_hundred(self):
        key = f"{T2}:pause:ra"
        first, second = [str(i) for i in range(1, 151)], [str(i) for i in range(151, 301)]
        old = {key: {"channel": T2, "id": "150", "ids": first, "n": 150, "t": 1.0, "reg": "ra", "direct": {"1": ["Claude-甲"]}}}
        new = {key: {"channel": T2, "id": "300", "ids": second, "n": 150, "t": 2.0, "reg": "ra", "direct": {"300": ["監督"]}}}
        got = self.core._merge_notified(old, new)[key]
        self.assertEqual((got["ids"], got["n"], got["id"], got["direct"]),
                         (first + second, 300, "300", {"1": ["Claude-甲"], "300": ["監督"]}))

    def test_a_pause_told_of_today_does_not_expire_with_one_told_of_yesterday(self):
        """What a hook told the conversation of is forgotten after 24 hours unread. One record holds
        every pause of a thread: its 24 hours are counted from the last time something new came in."""
        path = self.core._notified_path(A)

        def later(hours):  # that long goes by, nothing read; then it is told of something else
            data = self.core.read_json(path, {})
            for record in data.values():
                for at in ("t", "last"):
                    if at in record:
                        record[at] -= hours * 3600
            self.core.write_json(path, data)
            self.core._note_notified(A, [{"channel": MAIN, "id": str(hours), "from": "JJ", "human": True}])

        self.started()
        self.switch("!停")
        first = self.held(1, 0)
        self.switch("!繼續")
        self.core._note_notified(A, self.inbox(A))
        later(23)
        self.switch("!停")
        second = self.held(1, 0)
        self.switch("!繼續")
        self.core._note_notified(A, self.inbox(A))
        later(2)  # the first pause was told of 25 hours ago, the second two hours ago
        self.assertEqual(self.core._told_ids(A, T1), first + second)
        later(21)
        self.assertEqual(self.core._told_ids(A, T1), first + second, "23 hours since anything new came in")
        later(2)
        self.assertEqual(self.core._told_ids(A, T1), [], "25 hours: forgotten, as a record always was")

    def test_every_recipient_written_is_read_whatever_its_length(self):
        parse, long = self.core.parse_header, "X" * 42
        self.assertEqual(parse(f"@{long} @Claude-甲 請看"), (None, ["X" * 41, "Claude-甲"]),
                         "a token longer than a tag is read to its end: 41 characters name it, never a tag")
        self.assertEqual(parse(f"@{long}，@Claude-甲、請看"), (None, ["X" * 41, "Claude-甲"]))
        many = [f"Codex-第{i:02d}號對話" for i in range(30)]  # well over 200 characters
        self.assertEqual(parse(f"[Codex-丙]→[{'、'.join(many)}、Claude-甲]：請看"), ("Codex-丙", [*many, "Claude-甲"]))

    def test_a_recipient_too_long_to_be_a_tag_costs_the_others_nothing(self):
        self.started()
        long = "X" * 42
        after = self.ai(T2, f"@{long} @Claude-甲 請看")
        comma = self.ai(T2, f"@{long}，@Claude-甲 請看")
        before = self.ai(T2, f"@Claude-甲 @{long} 請看")
        self.poll()
        self.assertEqual(self.ids(A), [(T2, after), (T2, comma), (T2, before)])

    def test_a_header_naming_many_names_each_of_them(self):
        """Its recipients had a limit of 200 characters: beyond it the header was no header, so none
        of them was named, and a thread's every conversation was woken as by a message to nobody."""
        self.started()
        many = "、".join(f"Codex-第{i:02d}號對話" for i in range(30))
        first = self.ai(T2, f"[Codex-丙]→[Claude-甲、{many}]：請看")
        last = self.ai(T2, f"[Codex-丙]→[{many}、Claude-甲]：請看")
        self.poll()
        self.assertEqual(self.ids(A), [(T2, first), (T2, last)], "甲 has not joined the thread: named, so woken")
        self.assertEqual(self.ids(B), [], "乙 follows the thread and is not one of those named")

    def test_what_named_it_stays_given_until_it_is_read(self):
        """A reminder of it, and the unread alert, go through the same gate as the event did."""
        self.started()
        mid = self.ai(T2, "[Codex-丙]→[Claude-甲]：請看")
        self.poll()
        self.assertEqual(self.core._told_ids(A, T2), [mid], "in its inbox")
        self.core._note_notified(A, self.inbox(A))  # a hook took it out and told the conversation
        self.assertEqual(self.core._told_ids(A, T2), [mid], "told, not read yet: still its own to read")
        self.assertEqual(self.waiting(mid), [A])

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
