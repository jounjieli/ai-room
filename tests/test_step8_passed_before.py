"""Step 8 once its wake test has passed: a later check is not stuck because the wake's record aged out (W7, F7).

A side is set up and its wake test passed. A day of normal wakes pushes the test's entry out of
state/woke/<id>.json (the programs keep the last 20 of 24 hours). The owner presses 「再啟動一次」 (the
status tells him to after an update): the new collector runs, yet step 8 no longer found the wake and
answered stuck with 「再送一次測試」, while `status` went on saying done. Now the same test of the same
conversation, once seen to pass, stays done: said as passed before (never as a wake seen now), with
no row of the test for the panel; a test sent again later is judged on its own records, as before.
The one check serves both sides (the Claude panel and Codex's guide run `check --step 8`): both here.

Both plugins built into a temporary folder; every folder the programs use points into a temporary
one; Discord is answered by a stand-in and nothing is started for real.

    python -m unittest tests.test_step8_passed_before -v
"""
import json
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_setup as base  # noqa: E402

# test_setup's helpers and constants, none of its tests.
Helpers = type("Helpers", (unittest.TestCase,),
               {k: v for k, v in vars(base.Setup).items() if not k.startswith(("test", "__"))})
DAY = 25 * 3600
NEW_MSG = "100000000000000071"
SEEN_NOW = "也要求了叫醒"  # what done says when the wake's record is read in this check
WINDOWS = unittest.skipUnless(base.os.name == "nt", "the token is kept with Windows DPAPI; the shortcut is Windows'")


class Step8PassedBefore(Helpers):
    def codex_side_whole(self, codex):
        """Step 8 on the Codex side, as its guide runs it: collecting, the conversation idle, the test
        sent, the Codex program's own wake of it (its record written by that program)."""
        sid, state = self.CODEX_SID, self.room / "state"
        with base.hold_lock(state / "receiver-codex.lock"):
            self.starter(codex, "--side", "codex")
            (state / "poll-cursor-codex.json").write_text(json.dumps({self.CHANNEL: self.NOTICE}), "utf-8")
            self.idle_mark("turn-1")
            self.asked(codex, {f"other POST /channels/{self.CHANNEL}/messages": {"id": self.TEST_MSG}}, "check", "--step", "8")
            (state / "inbox" / f"{sid}.jsonl").write_text(json.dumps(
                {"channel": self.CHANNEL, "main": True, "id": self.TEST_MSG, "from": "設定", "tag": self.CODEX_LABEL}) + "\n", "utf-8")
            self.code(codex, f"CH = {self.CHANNEL!r}\n" + self.CODEX_WAKES)
            _, out, _ = self.asked(codex, {}, "check", "--step", "8")
            self.assertEqual((out["state"], out["facts"]["woke"]), ("done", True), out)

    def idle_mark(self, turn):
        mark = self.room / "state" / "idle" / f"{self.CODEX_SID}.json"
        mark.parent.mkdir(parents=True, exist_ok=True)
        mark.write_text(json.dumps({"side": "codex", "turn_id": turn, "since": time.time() - 100}), "utf-8")

    def a_day_later(self, root, side, sid):
        """A day of normal use: 20 wakes by other messages, each written by the program that writes
        them (the core's waiter for Claude, the Codex program for Codex), so the test's entry is no
        longer kept; the test itself was read long ago (nothing of it waits or is to be told); and
        what setup noted of the test and of the start is a day old."""
        state = self.room / "state"
        writer = ("import ai_room as core\nfor n in range(20): core._note_woke(SID, [{'channel': CH, 'id': str(BASE + n)}], 1)"
                  if side == "claude" else
                  "import ai_room_codex as cx\nfor n in range(20): cx.note_woke(SID, [CH + ':' + str(BASE + n)], 'turn-%d' % n)")
        self.code(root, f"SID, CH, BASE = {sid!r}, {self.CHANNEL!r}, 100000000000000900\n{writer}\n"
                  f"p = ps.load_progress({side!r})\n"
                  f"p.update(wake_sent=p['wake_sent'] - {DAY}, started_at=p['started_at'] - {DAY})\n"
                  f"ps.save_progress({side!r}, p)")
        (state / "notified" / f"{sid}.json").unlink(missing_ok=True)
        if (state / "inbox" / f"{sid}.jsonl").exists():
            (state / "inbox" / f"{sid}.jsonl").write_text("", "utf-8")
        wakes = json.loads((state / "woke" / f"{sid}.json").read_text("utf-8"))["wakes"]
        self.assertEqual(len(wakes), 20)
        self.assertFalse([w for w in wakes if f"{self.CHANNEL}:{self.TEST_MSG}" in w["ids"]], "the test's wake aged out")

    def started_again(self, root, side, sid, label):
        """「再啟動一次」 with no collector running (the old one has ended): one is started; then, the new
        one holding its lock, step 8 is asked as the panel and the guide ask it. Asserts the answer."""
        state, more = self.room / "state", ["--side", side]
        was = self.progress(side)
        self.assertTrue(was["wake_ok"], "its wake test passed")
        out, starts = self.starter(root, *more)
        self.assertEqual((len(starts), out["state"]), (1, "waiting"), out)
        self.assertIn("剛啟動", out["say"])
        with base.hold_lock(state / f"receiver-{side}.lock"):
            _, out, calls = self.asked(root, {}, "check", "--step", "8", *more)
            self.assertEqual((out["step"], out["state"], out["action"], calls), (8, "done", None, []), out)
            say, f = out["say"], out["facts"]
            self.assertIn("之前就通過了", say)
            self.assertIn("這次沒有重測", say)
            self.assertNotIn(SEEN_NOW, say, "no wake was seen in this check: never said as if it was")
            self.assertNotIn("再送一次測試", say)
            self.assertIn(f"@{label} 測試", say, "the owner's own try is offered, as before")
            self.assertIs(f["woke_before"], True)
            self.assertIs(f["collecting"], True)
            # No fact of the test is given as read now (its records aged out): the panel shows no row of it.
            self.assertEqual([f[k] for k in ("wake", "wake_sent", "delivered", "read", "woke", "active_after_wake")],
                             [None, False, None, None, None, None], out)
            # The background check Codex's guide starts ends on it too; and the status agrees.
            _, watched, _ = self.asked(root, {}, "check", "--step", "8", *more, "--watch")
            self.assertEqual((watched["state"], watched["facts"]["watch"], watched["say"]), ("done", False, say))
            self.assertTrue(self.setup(root, "status", *more)[1]["facts"]["finished"])
            now = self.progress(side)
            self.assertEqual((now["wake_ok"], now["wake_test"], now["wake_session"]), (True, self.TEST_MSG, sid))

    def sent_again(self, root, side, sid, token_of="", wake=None):
        """A test sent again later (the older button's --again) is another test: judged on its own
        records (waiting, then stuck, done only once a wake by it is written), never as passed before."""
        state, more = self.room / "state", ["--side", side]
        with base.hold_lock(state / f"receiver-{side}.lock"):
            sent = {f"{token_of}POST /channels/{self.CHANNEL}/messages": {"id": NEW_MSG}}
            _, out, calls = self.asked(root, sent, "check", "--step", "8", *more, "--again")
            self.assertEqual([c[0] for c in calls], ["POST"], out)
            self.assertEqual((out["state"], out["facts"]["wake_sent"], out["facts"]["woke"]), ("waiting", True, False), out)
            self.assertNotIn("woke_before", out["facts"])
            now = self.progress(side)
            self.assertEqual((now["wake_ok"], now["wake_test"]), (False, NEW_MSG))
            self.assertFalse(self.setup(root, "status", *more)[1]["facts"]["finished"], "as the status says too")
            self.code(root, f"p = ps.load_progress({side!r}); p['wake_sent'] -= 600; ps.save_progress({side!r}, p)")
            _, out, calls = self.asked(root, {}, "check", "--step", "8", *more)
            self.assertEqual((out["state"], out["action"]["id"], calls), ("stuck", "wake-again", []), out)
            self.assertNotIn("woke_before", out["facts"])
            wake()
            _, out, calls = self.asked(root, {}, "check", "--step", "8", *more)
            self.assertEqual((out["state"], out["facts"]["woke"], calls), ("done", True, []), out)
            self.assertIn(SEEN_NOW, out["say"])
            self.assertNotIn("woke_before", out["facts"])
            self.assertTrue(self.progress(side)["wake_ok"])

    @WINDOWS
    def test_claude_started_again_a_day_after_its_wake_test_passed(self):
        root = self.plugin("claude")
        self.first_side_whole(root)
        self.a_day_later(root, "claude", self.SID)
        self.started_again(root, "claude", self.SID, self.LABEL)

        def wake():  # the core's waiter ends to wake it with the new test
            self.code(root, f"import ai_room as core; core._note_woke({self.SID!r}, "
                            f"[{{'channel': {self.CHANNEL!r}, 'id': {NEW_MSG!r}}}], 1)")
        self.sent_again(root, "claude", self.SID, wake=wake)

    @WINDOWS
    def test_codex_started_again_a_day_after_its_wake_test_passed(self):
        claude, codex = self.plugin("claude", "a"), self.plugin("codex", "b")
        self.first_side_whole(claude)
        self.second_side_joins(codex)
        self.codex_side_whole(codex)
        self.a_day_later(codex, "codex", self.CODEX_SID)
        self.started_again(codex, "codex", self.CODEX_SID, self.CODEX_LABEL)
        self.idle_mark("turn-30")  # its turn ended: a test may be sent

        def wake():  # the Codex program asked the app to wake it with the new test
            self.code(codex, f"import ai_room_codex as cx; cx.note_woke({self.CODEX_SID!r}, "
                             f"[{(self.CHANNEL + ':' + NEW_MSG)!r}], 'turn-30')")
        self.sent_again(codex, "codex", self.CODEX_SID, token_of="other ", wake=wake)


if __name__ == "__main__":
    unittest.main()
