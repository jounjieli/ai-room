"""Order across channels while an inbox refuses (core/ai_room.py: poll_once, _control).

THE REFUSED WRITE made a message whose inbox would not be written wait for the next round, and
with it only its own channel: what was said LATER in the other channels was handled in the same
round, ahead of it. Reproduced at build 80:

(a) said in this order: the main channel, an AI's message for 甲; the main channel, the owner's
    !停; a thread, an AI's message for 乙. With 甲's inbox refused for a round the !停 waited with its
    channel, and 乙 was given the thread's message and woken after the owner had said stop;
(b) the side is stopped and both missed a message; the owner's !繼續 in the main channel meets a
    refused inbox; his newer !停 in a thread was handled and announced; the next round tried the
    older !繼續 again while the stop held: nothing was handed over, yet 「已恢復」 was announced.

Now the refused message is the point the round stops at, in every channel: each position stays
before what was not handled, and the next round goes through all of it in the order it was said.
And a switch is announced only when it is the one in force once it has been handled.

Real rounds (poll_once) against the fake Discord and the refusing inbox of
tests/test_refused_write.py.

    python -m unittest tests.test_refused_order -v
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_refused_write as trw  # noqa: E402

MAIN, T1, A, B, ALWAYS, later = trw.MAIN, trw.T1, trw.A, trw.B, trw.ALWAYS, trw.later


class Fixture(trw.Fixture):
    def positions(self):
        return self.cursor(), self.cursor(T1)

    def switches(self):
        """What was announced about the owner's switch, in the order it was posted."""
        return ["已暫停" if "已暫停" in text else "已恢復" for method, path, text in self.calls
                if method == "POST" and ("已暫停" in text or "已恢復" in text)]

    def lines(self, sid):
        """(channel, ids pointed at, or the message itself) of every line in its inbox."""
        return [(it["channel"], it["ids"] if "n" in it else it["id"]) for it in self.queued(sid)]

    def stopped_with_one_missed_each(self):
        """The side is stopped and each conversation missed one message of the main channel."""
        self.missed = self.core._snowflake_at(self.now - 400)
        slot = lambda sid: {MAIN: {"id": self.missed, "n": 1, "ids": [self.missed],  # noqa: E731
                                   "reg": next(e["reg"] for e in self.entries if e["session"] == sid)}}
        self.core.write_json(self.core.STATE / "control-claude.json", {
            "cmd": self.core._snowflake_at(self.now - 500), "stop": True, "missed": {A: slot(A), B: slot(B)}})


class StopSaidAfterARefusedMessage(Fixture):
    """(a)"""

    def test_a_thread_message_said_after_the_stop_wakes_nobody_ahead_of_it(self):
        start = self.positions()
        x = self.to("甲", 300)                # the main channel: an AI's message for 甲
        stop = self.say(290, "!停")           # the main channel: the owner stops
        y = self.to("乙", 280, channel=T1)    # a thread: an AI's message for 乙, said after the stop
        self.refuse[A] = ALWAYS
        self.poll()
        self.assertEqual(self.ids(B), [], "乙 is not woken by what was said after a stop that waits")
        self.assertEqual(self.positions(), start, "every channel stays before what was not handled")
        self.assertEqual(self.notes()["at"], {MAIN: {"id": x, "given": []}})
        self.assertIn("waits", self.errors()[MAIN], "and a person can see why")
        self.assertEqual((self.control().get("stop"), self.switches()), (False, []), "the stop comes in its place")
        self.refuse.clear()
        self.poll()
        self.assertEqual((self.ids(A), self.ids(B)), ([x], []), "甲 has what was said before the stop; 乙 nothing")
        ctl = self.control()
        self.assertEqual((ctl["cmd"], ctl["stop"]), (stop, True))
        self.assertEqual(ctl["missed"], {B: {T1: {"id": y, "n": 1, "ids": [y], "reg": self.entries[1]["reg"],
                                                  "direct": {y: [self.entries[1]["label"]]}}}},
                         "the thread's message is a missed message of the pause (and it named 乙: THE DIRECT NAME)")
        self.assertEqual(self.switches(), ["已暫停"])
        self.assertEqual((self.positions(), self.notes()), ((stop, y), None))
        self.assertEqual((self.budget(A), self.budget(B)), (1, 0), "counted once, and not for the one held")

    def test_what_was_said_before_it_is_handled_and_only_that(self):
        w = self.to("乙", 310, channel=T1)    # said before the refused one, in the thread
        x = self.to("甲", 300)
        y = self.to("乙", 290, channel=T1)    # said after it, in the thread
        z = self.to("乙", 280)                # and in its own channel
        self.refuse[A] = ALWAYS
        for n in (1, 2):
            self.poll()
            self.assertEqual((self.ids(A), self.ids(B)), ([], [w]), f"round {n}: up to the refused message, once")
            self.assertEqual(self.cursor(T1), w, "the thread stands at the last message handled there")
        self.refuse.clear()
        self.poll()
        self.assertEqual((self.ids(A), self.ids(B)), ([x], [w, y, z]), "then all of it, in the order it was said")
        self.assertEqual((self.positions(), self.notes()), ((z, y), None))
        self.assertEqual((self.budget(A), self.budget(B)), (1, 3))

    def test_the_bound_stays_and_ends_the_wait_of_every_channel(self):
        x = self.to("甲", 300)
        stop = self.say(290, "!停", channel=T1)
        y = self.to("乙", 280, channel=T1)
        self.refuse[A] = ALWAYS
        self.poll()
        with later(60):
            self.poll()
        self.assertEqual((self.ids(B), self.control().get("stop"), self.cursor(T1)),
                         ([], False, self.core._snowflake_at(self.now - 600)), "a minute on everything still waits")
        with later(self.core.REFUSED_FOR + 1):
            self.poll()
        self.assertEqual((self.ids(A), self.ids(B)), ([], []), "what the inbox refused is given up, as before")
        ctl = self.control()
        self.assertEqual((ctl["stop"], ctl["missed"][B][T1]["ids"]), (True, [y]), "and the rest went on, in order")
        self.assertEqual((self.positions(), self.notes()["at"]), ((x, y), {}))
        self.assertNotIn("waits", self.errors()[MAIN])
        self.assertEqual(ctl["cmd"], stop)


class ResumeThenStop(Fixture):
    """(b)"""

    def setUp(self):
        super().setUp()
        self.stopped_with_one_missed_each()
        self.go = self.say(300, "!繼續")              # the main channel
        self.again = self.say(290, "!停", channel=T1)  # a thread, said after it

    def test_the_newer_stop_is_not_handled_ahead_of_the_resume_that_waits(self):
        start = self.positions()
        stopped = self.control()["cmd"]
        self.refuse[A] = ALWAYS
        self.poll()
        ctl = self.control()
        self.assertEqual((ctl["cmd"], ctl["stop"], self.switches()), (stopped, True, []),
                         "the switch is as it was and nothing is announced: both come next round")
        self.assertEqual(self.positions(), start)
        self.refuse.clear()
        self.poll()
        ctl = self.control()
        self.assertEqual((ctl["cmd"], ctl["stop"]), (self.again, True), "stopped, as he said last")
        self.assertEqual(self.switches(), ["已暫停"], "only his newest switch is announced; no 「已恢復」 after it")
        for sid in (A, B):  # the resume was applied in its place: what the first pause held is pointed at, once
            self.assertEqual(self.lines(sid), [(MAIN, [self.missed]), (MAIN, self.go)])
        self.assertEqual((self.positions(), self.notes()), ((self.go, self.again), None))
        self.poll()
        self.assertEqual(self.switches(), ["已暫停"])


class AnOlderSwitchComesRoundLate(Fixture):
    """The second half of (b) by itself, from what a round of build 80 left behind: the newer !停
    of the thread applied and announced, the older !繼續 of the main channel still to be tried."""

    def setUp(self):
        super().setUp()
        self.stopped_with_one_missed_each()
        self.go = self.say(300, "!繼續")
        self.again = self.say(290, "!停", channel=T1)
        ctl = self.control()
        ctl["cmd"] = self.again
        self.core.write_json(self.core.STATE / "control-claude.json", ctl)
        cursors = self.core.read_json(self.cursor_file(), {})
        cursors[T1] = self.again
        cursors["__refused"] = {"since": {A: self.now - 5}, "at": {MAIN: {"id": self.go, "given": []}}}
        self.core.write_json(self.cursor_file(), cursors)

    def test_a_switch_that_is_not_the_one_in_force_is_not_announced(self):
        before = self.control()
        self.poll()
        self.assertEqual(self.switches(), [], "nothing was resumed: nothing says so")
        ctl = self.control()
        self.assertEqual((ctl["cmd"], ctl["stop"], ctl["missed"]), (self.again, True, before["missed"]))
        self.assertEqual((self.lines(A), self.lines(B)), ([], []), "and nothing was handed over")
        self.assertEqual(self.cursor(), self.go, "it is behind the collector all the same")

    def test_the_switch_in_force_is_still_announced(self):
        go2 = self.say(280, "!繼續")  # his newest: it takes effect and says so
        self.poll()
        ctl = self.control()
        self.assertEqual((ctl["cmd"], ctl["stop"], ctl["missed"]), (go2, False, {}))
        self.assertEqual(self.switches(), ["已恢復"])
        for sid in (A, B):
            self.assertEqual(self.lines(sid), [(MAIN, [self.missed]), (MAIN, go2)])


if __name__ == "__main__":
    unittest.main()
