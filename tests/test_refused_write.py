"""THE REFUSED WRITE (core/ai_room.py: deliver, _give, poll_once, _handle_message, _control).

On Windows a file another program has open for a moment refuses to be written (PermissionError).
A round of the collector used to note the error and move the channel's position past the message:
it never reached that inbox and nobody knew. Real rounds (poll_once) against the fake Discord of
tests/test_registration_time.py; the refusal is made where Windows makes it, when the inbox is
opened to add a line.

What each class shows:
- Briefly: a refusal that passes within a moment costs nothing (deliver tries again).
- Held: a refusal that lasts keeps the round at that message, in every channel (what was said after
  it anywhere waits with it: tests/test_refused_order.py); once the inbox takes lines again the
  message arrives, once for everyone, and what was said after it follows in the order it was said.
  Nobody is given or counted anything twice by the tries.
- Resume: the same for the owner's switch (!繼續) and the pointers it hands out.
- GivenUp: an inbox that refuses for more than two minutes holds nothing up any longer.
- Kept: a message kept for later meets the same refusal when it is handed out.
- RealRefusal: the refusal as Windows makes it, not the stand-in.
- AsBefore: any other error, and notes that are not what this build writes.

    python -m unittest tests.test_refused_write -v
"""
import builtins
import importlib.util
import json
import os
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_registration_time as trt  # noqa: E402

MAIN, T1, JJ, PEER_BOT, DAY = trt.MAIN, trt.T1, trt.JJ, trt.PEER_BOT, trt.DAY
A, B = trt.OLD, trt.NEW  # tagged 甲 and 乙, on the registry in that order unless a test says otherwise
ALWAYS = float("inf")


def later(seconds):
    return patch.object(time, "time", lambda real=time.time: real() + seconds)


class Fixture(trt.Fixture):
    ORDER = (A, B)

    def setUp(self):
        super().setUp()
        for sid in self.ORDER:
            self.register(sid, "甲" if sid == A else "乙", ago=2 * DAY)
            self.entries[-1]["threads"] = ["main", T1]
        self.write_registry()
        self.core.write_json(self.cursor_file(), {MAIN: self.core._snowflake_at(self.now - 600),
                                                  T1: self.core._snowflake_at(self.now - 600),
                                                  "__last_poll": self.now - 600})
        self.core.write_json(self.core.STATE / "control-claude.json", {"cmd": "0", "stop": False})
        self.refuse = {}  # {conversation: how many more times its inbox refuses to be opened for a line}
        self.refusals = 0
        self.refuse_opens(self.core)

    def refuse_opens(self, core):
        def opener(path, mode="r", *args, **kwargs):
            p = Path(path)
            sid = p.name[:-len(".jsonl")]
            if "a" in mode and p.parent.name == "inbox" and self.refuse.get(sid, 0) > 0:
                self.refuse[sid] -= 1
                self.refusals += 1
                raise PermissionError(13, "Permission denied", str(p))
            return builtins.open(path, mode, *args, **kwargs)
        core.open = opener  # the module's own name: only the core's writes meet it

    def cursor_file(self):
        return self.core.STATE / "poll-cursor-claude.json"

    def cursor(self, key=MAIN):
        return self.core.read_json(self.cursor_file(), {}).get(key)

    def notes(self):
        return self.core.read_json(self.cursor_file(), {}).get("__refused")

    def errors(self):
        return self.core.read_json(self.core.STATE / "poll-error-claude.json", {}).get("channels") or {}

    def to(self, label, ago, text="請看", channel=MAIN):
        """An AI's message for one conversation."""
        return self.ai(ago, f"[Codex-丙]→[{label}]：{text}", channel)

    def to_all(self, ago, text="進度更新", channel=MAIN):
        return self.ai(ago, f"[Codex-丙]→[全部]：{text}", channel)

    def budget(self, sid):
        return len((self.control().get("wakes") or {}).get(sid) or [])

    def said(self, words):
        return [text for method, path, text in self.calls if method == "POST" and words in text]


class Briefly(Fixture):
    def test_one_refusal_then_success_is_delivered_once(self):
        x = self.say(300, "大家注意一下")
        self.refuse[B] = 1
        self.poll()
        self.assertEqual(self.refusals, 1, "the inbox did refuse once")
        self.assertEqual((self.ids(A), self.ids(B)), ([x], [x]), "and the line is there, once")
        self.assertEqual(self.cursor(), x)
        self.assertEqual((self.notes(), self.errors()), (None, {}), "nothing to note: no error, nothing waits")
        self.assertEqual(self.waiting_for(B), [x])
        self.poll()
        self.assertEqual(self.ids(B), [x], "the next round adds nothing")

    def test_deliver_itself_tries_six_times_and_writes_one_line(self):
        item = {"channel": MAIN, "main": True, "id": "7", "from": "jj", "tag": "", "human": True}
        self.refuse[B] = 5
        self.core.deliver(B, item, "r")
        self.assertEqual((self.refusals, self.queued(B)), (5, [dict(item, reg="r")]))
        self.refuse[B] = 6
        with self.assertRaises(PermissionError):
            self.core.deliver(B, dict(item, id="8"))
        self.assertEqual(self.refuse[B], 0, "six tries, then the error goes up")
        self.assertEqual(self.ids(B), ["7"], "nothing half written")


class Held(Fixture):
    def test_refused_for_three_rounds_then_delivered_once_and_what_follows_in_order(self):
        start = self.cursor(), self.cursor(T1)
        x = self.say(300, "大家注意一下")
        w = self.to("甲", 290, channel=T1)  # another channel, for a conversation whose inbox is fine: said after x
        y = self.to("乙", 280)
        z = self.say(270, "補充一點")
        self.refuse[B] = ALWAYS
        for n in (1, 2, 3):
            self.poll()
            self.assertEqual(self.ids(B), [], f"round {n}: nothing reaches the refused inbox, in any order")
            self.assertEqual(self.ids(A), [x], f"round {n}: 甲 has the message once; what was said after it waits, "
                             "in the other channel too")
            self.assertEqual((self.cursor(), self.cursor(T1)), start, "every channel stays before what was not handled")
            self.assertEqual(self.notes()["at"][MAIN]["id"], x)
            self.assertIn("waits", self.errors()[MAIN], "and a person can see why")
        self.refuse.clear()
        self.poll()
        self.assertEqual(self.ids(B), [x, y, z], "the message, then what was said after it there, in order")
        self.assertEqual(self.ids(A), [x, w, z], "nothing twice for the one that had it")
        self.assertEqual(self.cursor(), z)
        self.assertIsNone(self.notes(), "nothing waits any more")
        self.assertEqual((self.waiting_for(A), self.waiting_for(B)), (sorted([x, w, z]), sorted([x, y, z])))
        self.assertEqual((self.budget(A), self.budget(B)), (1, 1), "one AI message each: counted once")
        self.poll()
        self.assertEqual((self.ids(A), self.ids(B)), ([x, w, z], [x, y, z]), "and nothing more afterwards")

    def test_an_ai_message_tried_three_times_counts_once_against_each_budget(self):
        x = self.to_all(300)
        self.refuse[B] = ALWAYS
        for _ in range(3):
            self.poll()
            self.assertEqual((self.budget(A), self.budget(B)), (1, 0), "the one not woken is not counted yet")
        self.refuse.clear()
        self.poll()
        self.assertEqual((self.ids(A), self.ids(B)), ([x], [x]))
        self.assertEqual((self.budget(A), self.budget(B)), (1, 1))

    def test_a_conversation_that_took_its_line_meanwhile_is_not_given_it_again(self):
        x = self.say(300, "大家注意一下")
        self.refuse[B] = ALWAYS
        self.poll()
        self.assertEqual([it["id"] for it in self.core.take_inbox(A)], [x])  # its waiter woke it; not read yet
        self.core.write_json(self.core.STATE / "marks-claude.json", {})  # nor does a mark say so any more
        self.poll()
        self.refuse.clear()
        self.poll()
        self.assertEqual((self.ids(A), self.ids(B)), ([], [x]), "what was written for the message is what counts")

    def test_a_paused_conversation_is_held_for_once(self):
        ctl = self.control()
        ctl["paused"] = {A: {"at": "1", "why": "test"}}
        self.core.write_json(self.core.STATE / "control-claude.json", ctl)
        x = self.to_all(300)
        self.refuse[B] = ALWAYS
        for _ in range(3):
            self.poll()
            slot = self.control()["missed"][A][MAIN]
            self.assertEqual((slot["n"], slot["ids"]), (1, [x]), "held once however often the message is tried")
        self.refuse.clear()
        self.poll()
        self.assertEqual((self.ids(A), self.ids(B)), ([], [x]))
        self.assertEqual(self.control()["missed"][A][MAIN]["n"], 1)

    def test_the_next_round_may_be_another_program(self):
        x = self.say(300, "大家注意一下")
        y = self.say(290, "補充一點")
        self.refuse[B] = ALWAYS
        self.poll()
        self.refuse.clear()
        with patch.dict(os.environ, {"AI_ROOM_HOME": str(self.home)}):  # a waiter that takes over the collecting
            spec = importlib.util.spec_from_file_location("ai_room_refused_2", trt.REPO / "core" / "ai_room.py")
            other = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(other)
        other.token_for, other.api = (lambda side: "tok"), self.api
        other.publish_roster, other.sync_roles = (lambda side: None), (lambda side, force=False: None)
        other.poll_once("claude")
        self.assertEqual((self.ids(A), self.ids(B)), ([x, y], [x, y]), "it goes on from the notes: once each, in order")

    def test_the_owners_message_is_noted_as_unread_for_each_once(self):
        x = self.say(300, "大家注意一下")
        self.refuse[B] = ALWAYS
        self.poll()
        self.assertEqual((self.waiting_for(A), self.waiting_for(B)), ([x], []), "no hourglass for a line not written")
        self.refuse.clear()
        self.poll()
        self.assertEqual((self.waiting_for(A), self.waiting_for(B)), ([x], [x]))
        self.assertEqual(self.marks()[x]["alert"], [A, B])


class HeldFirstInLine(Fixture):
    ORDER = (B, A)  # the refused inbox comes before the other one

    def test_the_one_after_it_waits_with_it_and_gets_everything_once(self):
        x = self.say(300, "大家注意一下")
        y = self.say(290, "補充一點")
        self.refuse[B] = ALWAYS
        self.poll()
        self.poll()
        self.assertEqual((self.ids(A), self.ids(B)), ([], []))
        self.refuse.clear()
        self.poll()
        self.assertEqual((self.ids(A), self.ids(B)), ([x, y], [x, y]))


class Resume(Fixture):
    """The owner's !繼續 while both conversations were stopped and each missed one message."""

    def setUp(self):
        super().setUp()
        self.missed = self.core._snowflake_at(self.now - 400)
        slot = lambda sid: {MAIN: {"id": self.missed, "n": 1, "ids": [self.missed],  # noqa: E731
                                   "reg": next(e["reg"] for e in self.entries if e["session"] == sid)}}
        self.core.write_json(self.core.STATE / "control-claude.json", {
            "cmd": self.core._snowflake_at(self.now - 500), "stop": True, "missed": {A: slot(A), B: slot(B)}})
        self.go = self.say(300, "!繼續")

    def lines(self, sid):
        """(channel, ids pointed at, or the message itself) of every line in its inbox."""
        return [(it["channel"], it["ids"] if "n" in it else it["id"]) for it in self.queued(sid)]

    def test_a_refused_line_of_the_resume_is_tried_again_and_everything_is_handed_out_once(self):
        stopped = self.control()["cmd"]
        self.refuse[B] = ALWAYS
        self.poll()
        self.assertEqual(self.lines(A), [(MAIN, [self.missed]), (MAIN, self.go)])
        self.assertEqual(self.lines(B), [])
        ctl = self.control()
        self.assertEqual((ctl["cmd"], ctl["stop"]), (stopped, True), "the switch is as it was: the message comes again")
        self.assertEqual(self.said("已恢復"), [], "and nothing is announced yet")
        self.assertEqual(self.cursor(), self.core._snowflake_at(self.now - 600))
        self.poll()
        self.assertEqual(self.lines(A), [(MAIN, [self.missed]), (MAIN, self.go)], "still refused: nothing twice")
        self.refuse.clear()
        self.poll()
        self.assertEqual(self.lines(A), [(MAIN, [self.missed]), (MAIN, self.go)])
        self.assertEqual(self.lines(B), [(MAIN, [self.missed]), (MAIN, self.go)])
        ctl = self.control()
        self.assertEqual((ctl["cmd"], ctl["stop"], ctl["missed"], ctl["paused"]), (self.go, False, {}, {}))
        self.assertEqual(len(self.said("已恢復")), 1, "announced once, when it took effect")
        self.assertEqual(self.cursor(), self.go)
        self.assertIsNone(self.notes())

    def test_what_was_said_after_the_switch_in_another_channel_waits_with_it_and_then_wakes_as_usual(self):
        start = self.cursor(T1)
        more = self.to_all(290, channel=T1)  # said after the switch, in another channel
        self.refuse[B] = ALWAYS
        self.poll()
        self.assertEqual(self.lines(A), [(MAIN, [self.missed]), (MAIN, self.go)])
        self.assertEqual((self.control()["missed"][A], self.cursor(T1)), ({}, start),
                         "not handled ahead of the switch: not held as a message of the pause he has ended")
        self.refuse.clear()
        self.poll()
        for sid in (A, B):  # after his !繼續: an AI's message wakes again, the message itself and no pointer
            self.assertEqual(self.lines(sid), [(MAIN, [self.missed]), (MAIN, self.go), (T1, more)])

    def test_what_was_held_between_the_tries_is_pointed_at_once_and_nothing_twice(self):
        self.refuse[B] = ALWAYS
        self.poll()
        self.assertEqual(self.lines(A), [(MAIN, [self.missed]), (MAIN, self.go)])
        # Held between the tries, while the stop still holds: nothing of this round's channels any
        # more (they wait with the switch), but a kept message handed out before the next try
        # (_retry_unresolved, through _allow_ai) leaves exactly this.
        more = self.core._snowflake_at(self.now - 350)
        ctl = self.control()
        for n, sid in enumerate((A, B)):
            ctl["missed"][sid][T1] = {"id": more, "n": 1, "ids": [more], "reg": self.entries[n]["reg"]}
        self.core.write_json(self.core.STATE / "control-claude.json", ctl)
        self.refuse.clear()
        self.poll()
        self.assertEqual(self.lines(A), [(MAIN, [self.missed]), (MAIN, self.go), (T1, [more])])
        self.assertEqual(self.lines(B), [(MAIN, [self.missed]), (T1, [more]), (MAIN, self.go)])

    def test_the_owners_line_refused_after_the_pointers_is_still_written(self):
        self.refuse[A] = ALWAYS
        real = self.core.deliver

        def deliver(sid, item, reg=None):  # 甲's inbox takes its pointer and then refuses
            if sid == A and "n" in item:
                self.refuse.pop(A, None)
                real(sid, item, reg)
                self.refuse[A] = ALWAYS
            else:
                real(sid, item, reg)
        with patch.object(self.core, "deliver", deliver):
            self.poll()
        self.assertEqual(self.lines(A), [(MAIN, [self.missed])])
        self.refuse.clear()
        self.poll()
        self.assertEqual(self.lines(A), [(MAIN, [self.missed]), (MAIN, self.go)], "the pointer once, then his line")
        self.assertEqual(self.lines(B), [(MAIN, [self.missed]), (MAIN, self.go)])


class GivenUp(Fixture):
    def test_an_inbox_that_refuses_for_good_is_given_up_after_two_minutes_and_the_channel_goes_on(self):
        start = self.cursor()
        x = self.say(300, "大家注意一下")
        self.refuse[B] = ALWAYS
        self.poll()
        with later(60):
            self.poll()
        self.assertEqual((self.cursor(), self.ids(A), self.ids(B)), (start, [x], []), "a minute on it still waits")
        y = self.to("甲", 200)
        z = self.say(190, "補充一點")
        with later(self.core.REFUSED_FOR + 1):
            self.poll()
            self.assertEqual(self.cursor(), z, "past the refused message and all that follows, in this one round")
            self.assertEqual(self.ids(A), [x, y, z], "later messages are delivered, each once")
            self.assertEqual(self.ids(B), [], "what its inbox refused is lost to it, as before")
            self.assertNotIn("waits", self.errors()[MAIN])
            self.assertIn("Permission denied", self.errors()[MAIN], "and the error is on record")
            self.assertEqual(self.notes()["at"], {}, "no channel waits")
            before = self.refusals
            v = self.say(100, "再補充")
            self.poll()
            self.assertEqual((self.cursor(), self.ids(A)), (v, [x, y, z, v]), "the next one is not held either")
            self.assertEqual(self.refusals - before, 6, "one write tried, with deliver's own short retry")
            self.refuse.clear()  # the file is fine again
            u = self.say(90, "好了")
            self.poll()
            self.assertEqual(self.ids(B), [u])
            self.assertIsNone(self.notes(), "a line written: its clock is gone")
            self.refuse[B] = ALWAYS
            t = self.say(80, "又一則")
            self.poll()
            self.assertEqual(self.cursor(), u, "a new refusal is waited for again, from its own start")
            self.assertEqual(self.notes()["at"][MAIN]["id"], t)

    def test_just_under_two_minutes_it_still_waits(self):
        self.say(300, "大家注意一下")
        self.refuse[B] = ALWAYS
        self.poll()
        since = self.notes()["since"][B]
        with patch.object(time, "time", lambda: since + self.core.REFUSED_FOR - 1):
            self.poll()
        self.assertEqual(self.cursor(), self.core._snowflake_at(self.now - 600))

    def test_a_clock_from_the_future_does_not_hold_for_ever(self):
        x = self.say(300, "大家注意一下")
        self.refuse[B] = ALWAYS
        with later(86400):  # this computer's clock was a day ahead when it first refused
            self.poll()
        self.poll()
        with later(self.core.REFUSED_FOR + 5):
            self.poll()
        self.assertEqual(self.cursor(), x, "two minutes from the first round with the right clock")


class Kept(Fixture):
    """A message kept for later (its addressee could not be told then) meets the refused inbox when
    it is handed out (_retry_unresolved)."""

    def setUp(self):
        super().setUp()
        self.x = self.core._snowflake_at(self.now - 300)
        ctl = self.control()
        ctl["unresolved"] = [{"ch": MAIN, "t": self.now - 200, "owner": False, "stopped": False, "paused": [],
                              "as_given": True,
                              "m": {"id": self.x, "type": 0, "content": "[Codex-丙]→[全部]：進度更新",
                                    "author": {"id": PEER_BOT, "username": "peer-bot"}, "mention_roles": []}}]
        self.core.write_json(self.core.STATE / "control-claude.json", ctl)
        self.core.write_json(self.cursor_file(), {MAIN: self.core._snowflake_at(self.now - 250),  # past it: kept
                                                  T1: self.core._snowflake_at(self.now - 250),
                                                  "__last_poll": self.now - 250})

    def kept(self):
        return [e["m"]["id"] for e in self.control().get("unresolved") or []]

    def test_it_stays_kept_and_is_handed_out_once_when_the_inbox_takes_lines_again(self):
        self.refuse[B] = ALWAYS
        for _ in range(2):
            self.poll()
            self.assertEqual((self.ids(A), self.ids(B), self.kept()), ([self.x], [], [self.x]))
            self.assertEqual((self.budget(A), self.budget(B)), (1, 0))
        self.refuse.clear()
        self.poll()
        self.assertEqual((self.ids(A), self.ids(B), self.kept()), ([self.x], [self.x], []))
        self.assertEqual((self.budget(A), self.budget(B)), (1, 1))
        self.assertIsNone(self.notes())

    def test_it_is_let_go_once_the_inbox_has_refused_for_two_minutes(self):
        self.refuse[B] = ALWAYS
        self.poll()
        with later(self.core.REFUSED_FOR + 1):
            self.poll()
        self.assertEqual((self.ids(A), self.ids(B), self.kept()), ([self.x], [], []), "not kept for ever")


@unittest.skipUnless(os.name == "nt", "the refusal as Windows itself makes it")
class RealRefusal(Fixture):
    """Not the stand-in: another handle really has the inbox open and shares it with nobody."""

    def setUp(self):
        super().setUp()
        self.core.open = builtins.open

    def hold(self, sid):
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateFileW.restype = wintypes.HANDLE
        k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                                    wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
        k32.CloseHandle.argtypes = [wintypes.HANDLE]
        box = self.core.inbox_path(sid)
        box.parent.mkdir(parents=True, exist_ok=True)
        handle = k32.CreateFileW(str(box), 0x80000000, 0, None, 4, 0x80, None)  # read, no sharing, open or create
        self.assertNotEqual(handle, wintypes.HANDLE(-1).value, ctypes.get_last_error())
        closed = []

        def release():
            if not closed:
                closed.append(k32.CloseHandle(handle))
        self.addCleanup(release)
        return release

    def test_held_for_a_moment_the_line_is_written_by_the_same_round(self):
        x = self.say(300, "大家注意一下")
        timer = threading.Timer(0.1, self.hold(B))
        timer.start()
        self.poll()
        timer.join()
        self.assertEqual((self.ids(A), self.ids(B), self.cursor(), self.notes()), ([x], [x], x, None))

    def test_held_through_a_round_the_message_comes_with_the_next(self):
        start = self.cursor()
        x = self.say(300, "大家注意一下")
        y = self.say(290, "補充一點")
        release = self.hold(B)
        self.poll()
        self.assertEqual((self.ids(A), self.cursor()), ([x], start))
        self.assertIn("Permission denied", self.errors()[MAIN], "what Windows says: a PermissionError")
        self.assertEqual(self.notes()["at"][MAIN]["given"], [[A, MAIN, x, False]])
        release()
        self.poll()
        self.assertEqual((self.ids(A), self.ids(B), self.cursor(), self.notes()), ([x, y], [x, y], y, None))


class AsBefore(Fixture):
    def test_any_other_error_moves_on_and_is_noted(self):
        x = self.say(300, "大家注意一下")
        y = self.say(290, "補充一點")
        real = self.core._handle_message

        def handle(token, side, cfg, ch, m, *rest, **kw):
            if m["id"] == x:
                raise RuntimeError("something else")
            return real(token, side, cfg, ch, m, *rest, **kw)
        with patch.object(self.core, "_handle_message", handle):
            self.poll()
        self.assertEqual((self.cursor(), self.ids(A), self.ids(B)), (y, [y], [y]))
        self.assertEqual((self.errors(), self.notes()), ({MAIN: "something else"}, None))

    def test_notes_that_are_not_ours_never_stop_a_round(self):
        x = self.say(300, "大家注意一下")
        for bad in ({"at": {MAIN: {"id": x, "given": [5, ["a"], None]}}}, "x", [], {"since": [], "at": "y"},
                    {"since": {B: "soon"}, "at": {MAIN: {"id": "no"}, T1: 5}}):
            cur = self.core.read_json(self.cursor_file(), {})
            cur["__refused"] = bad
            self.core.write_json(self.cursor_file(), cur)
            self.poll()
            self.assertIsNone(self.notes(), f"{bad!r} is dropped")
        self.assertEqual((self.ids(A), self.ids(B)), ([x], [x]))

    def test_which_notes_a_round_keeps(self):
        c = self.core
        cursors = {MAIN: "100", T1: "200", "__refused": {
            "since": {A: 5.0, "old-id": 3.0, "gone": 1.0, MAIN: 7.0},
            "at": {MAIN: {"id": "150", "given": [["old-id", MAIN, "150", False], [B, MAIN, "150", False]]},
                   T1: {"id": "200", "given": []},      # the position is at it already: an older core went on
                   "999": {"id": "5", "given": []}}}}   # a thread this side no longer reads
        notes = c._refused_notes(cursors, [{"session": A}, {"session": B}], {MAIN, T1}, {"old-id": B})
        self.assertEqual(notes["since"], {A: 5.0, B: 3.0, MAIN: 7.0}, "by the id it has now; nobody's clock dropped")
        self.assertEqual(notes["at"], {MAIN: {"id": "150", "given": [[B, MAIN, "150", False], [B, MAIN, "150", False]]}})


if __name__ == "__main__":
    unittest.main()
