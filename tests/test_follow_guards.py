"""THE FOLLOW, three guards (core/ai_room.py: cmd_wait, TRAIL, take_inbox), with the fixture of
tests/test_follow.py:

- a hook event of a helper working inside the conversation (it carries `agent_id`) never moves a
  registration, and takes none of the conversation's mail;
- an entry remembers the last 20 ids it had: a late hook of an id six changes back does not pull the
  name tag back;
- a hook still running for an id the entry had leaves what lies under that id as it is (take_inbox):
  it stays whole for the id the conversation has now, also when the registry cannot be read for a
  moment right after.

    python -m unittest tests.test_follow_guards -v
"""
import io
import os
import sys
from contextlib import redirect_stderr
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_follow as tf  # noqa: E402

MAIN, OLD, NEW, HOST, LINE = tf.MAIN, tf.OLD, tf.NEW, tf.HOST, tf.LINE


class HelperEvent(tf.Fixture):
    """A made-up event: today no hook of a helper is sent to `wait`."""

    def wait_event(self, sid, event):
        held = self.core.try_lock(self.state("receiver-claude.lock"))  # the waiter itself never collects
        self.addCleanup(held.close)
        err = io.StringIO()
        with tf.conversation(sid, HOST), patch.object(self.core, "read_event", lambda: event), redirect_stderr(err):
            code = self.core.cmd_wait(SimpleNamespace(side="claude", lifetime=1.2))
        return code, err.getvalue()

    def test_a_helpers_event_with_another_id_does_not_move_the_registration(self):
        self.queue(OLD, "1")
        before = (self.home / "registry.json").read_bytes()
        self.assertEqual(self.wait_event(NEW, {"session_id": NEW, "agent_id": "helper-1"}), (0, ""))
        self.assertEqual((self.home / "registry.json").read_bytes(), before, "the entry stays where it was")
        self.assertEqual(self.lines(OLD), ["1"], "and so does its mail")
        self.assertEqual(self.lines(NEW), [])
        self.assertFalse(self.state("claude-host").exists(), "nothing noted for the app session either")
        self.assertFalse(self.state("waiters", f"{NEW}.json").exists(), "and no waiter under the helper's id")

    def test_a_helpers_event_with_the_conversations_id_takes_none_of_its_mail(self):
        self.queue(OLD, "1")
        self.assertEqual(self.wait_event(OLD, {"session_id": OLD, "agent_id": "helper-1"}), (0, ""))
        self.assertEqual(self.lines(OLD), ["1"], "the mail is the conversation's, not the helper's")
        self.assertFalse(self.state("waiters", f"{OLD}.json").exists(), "the conversation's own waiter is not replaced")

    def test_the_same_event_without_a_helper_still_follows(self):
        self.queue(OLD, "1")
        code, said = self.wait_event(NEW, {"session_id": NEW})
        self.assertEqual(code, self.core.WAKE)
        self.assertIn(LINE, said)
        self.assertEqual(self.registry()[0]["session"], NEW)


class LongTrail(tf.Fixture):
    IDS = [f"44444444-aaaa-4bbb-8ccc-{n:012d}" for n in range(30)]

    def test_a_late_hook_of_the_oldest_id_after_six_changes_does_not_pull_the_tag_back(self):
        ids = self.IDS[:6]
        for sid in ids:
            self.follow(sid)
        moved = self.registry()
        self.assertEqual((moved[0]["session"], [w["session"] for w in moved[0]["was"]]), (ids[-1], [OLD, *ids[:-1]]))
        self.queue(OLD, "9")  # a round of the collector that began before the first change
        self.assertEqual(self.check(OLD), "")
        self.assertEqual(self.wait(OLD, lifetime=1.2), (0, ""))
        self.assertEqual(self.registry(), moved, "the tag stays with the id the conversation has now")
        self.assertEqual(self.taken(OLD), [])
        self.assertIn("1 則", self.check(ids[-1]), "and the mail reaches it there")

    def test_after_twenty_changes_the_first_id_is_still_refused(self):
        ids = self.IDS[:20]
        for sid in ids:
            self.follow(sid)
        self.assertEqual(self.check(OLD), "")
        [now] = self.registry()
        self.assertEqual((now["session"], [w["session"] for w in now["was"]]), (ids[-1], [OLD, *ids[:-1]]))


class OldIdLeavesItAlone(tf.Fixture):
    """take_inbox for an id whose registration went on to a newer one: nothing is taken, nothing is
    moved aside. (Taking it and putting it back, which the rule further down does for a change that
    happens during a take, is not the same: see each test.)"""

    def setUp(self):
        super().setUp()
        self.follow()
        self.queue(OLD, "5", "6")  # by a round of the collector that began before the move

    def test_the_mail_survives_a_registry_that_cannot_be_read_right_after(self):
        real, reads = self.core.registry_now, []

        def registry_now():
            reads.append(1)
            if len(reads) == 2:  # only a take that went past the rule looks a second time
                raise OSError("held by another program for a moment")
            return real()
        with patch.object(self.core, "registry_now", registry_now):
            self.assertEqual(self.taken(OLD), [])
        self.assertEqual(self.lines(OLD), ["5", "6"], "whole: not taken out and then dropped by the gate")
        self.assertFalse(self.state("acks-claude.jsonl").exists(), "and nobody was told it was given up")
        self.assertIn("2 則", self.check(NEW), "the conversation gets it under the id it has now")

    def test_the_inbox_under_the_old_id_is_never_moved_aside(self):
        real, moves = os.replace, []

        def replace(src, dst):
            moves.append(Path(src).name)
            return real(src, dst)
        with patch.object(os, "replace", replace):
            self.assertEqual(self.taken(OLD), [])
        self.assertEqual(moves, [], "a line the collector adds meanwhile must not end up before these")
        self.assertEqual(self.lines(OLD), ["5", "6"])

    def test_a_take_cut_short_under_the_old_id_is_left_for_the_carry(self):
        box = self.core.inbox_path(OLD)
        cut = box.with_name(f"{box.name}.999999.taking")  # its process is gone
        os.replace(box, cut)
        self.queue(OLD, "7")
        self.assertEqual(self.taken(OLD), [])
        self.assertTrue(cut.exists(), "left as it is")
        self.assertEqual(self.lines(OLD), ["7"])
        self.follow()  # any hook or command of the conversation carries it
        self.assertEqual(self.taken(NEW), ["5", "6", "7"], "in order, none lost, none doubled")


if __name__ == "__main__":
    import unittest
    unittest.main()
