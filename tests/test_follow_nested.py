"""THE FOLLOW and a `claude` started from a shell inside a desktop conversation (core/ai_room.py:
_follow_locked), with the fixture of tests/test_follow.py.

Measured 2026-12-17: such a nested program is a conversation with an id of its own, and it inherits
its parent's CLAUDE_CODE_HOST_SESSION_ID. When it registered, that app session id was written on its
entry although the app never started it. At the parent's next hook the follow then found "the one
entry with my app session", the parent is started by the app, and the nested conversation's entry
(its tag, its registration, its inbox) was moved to the parent. With the parent registered too, two
entries had the app session and the parent's own registration no longer followed it to a new id.

The app session id is written on an entry only by a Claude program the app itself started
(_started_by_app); a nested one never writes it, when it registers or later, and leaves the app
session's note alone.

    python -m unittest tests.test_follow_nested -v
"""
import sys
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_follow as tf  # noqa: E402

T2, OLD, NEW, HOST, LINE = tf.T2, tf.OLD, tf.NEW, tf.HOST, tf.LINE
PARENT = "33333333-aaaa-4bbb-8ccc-00000000000a"  # the desktop conversation; the fixture's programs are app-started
NESTED = "33333333-aaaa-4bbb-8ccc-00000000000b"  # the `claude` started from a shell inside it


class Fixture(tf.Fixture):
    @contextmanager
    def nested(self):
        """What runs is the nested program: the app did not start it (it has the parent's app session id)."""
        with patch.object(self.core, "_started_by_app", lambda: False):
            yield

    def register_nested(self, *argv):
        with self.nested():
            code, out, err = self.run_main(NESTED, *(argv or ("register", "--label", "Claude-巢", "--threads", "main")))
        self.assertEqual(code, 0, out + err)
        return next(s for s in self.registry() if s["session"] == NESTED)

    def note(self):
        return self.core.read_json(self.state("claude-host", f"{HOST}.json"), None)


class ParentNotRegistered(Fixture):
    def setUp(self):
        super().setUp()
        self.registry([])

    def test_registering_writes_no_app_session_on_its_entry(self):
        for argv in (("register", "--label", "Claude-巢", "--threads", "main"),
                     ("join-room", "--label", "Claude-巢", "--quiet")):
            with self.subTest(command=argv[0]):
                self.registry([])
                entry = self.register_nested(*argv)
                self.assertEqual(entry["label"], "Claude-巢")
                self.assertNotIn("host", entry, "the app session is its parent's")

    def test_its_later_hooks_and_commands_write_none_either(self):
        self.register_nested()
        with self.nested():
            self.assertEqual(self.check(NESTED), "")
            self.assertEqual(self.wait(NESTED, lifetime=1.2), (0, ""))
            self.assertEqual(self.run_main(NESTED, "join", "--threads", T2)[0], 0)
            self.assertEqual(self.follow(NESTED)["session"], NESTED, "it is registered, under its own id")
        [entry] = self.registry()
        self.assertEqual((entry["session"], entry["threads"]), (NESTED, ["main", T2]))
        self.assertNotIn("host", entry)
        self.assertIsNone(self.note(), "and it notes nothing for the app session")

    def test_the_parents_hooks_and_commands_do_not_take_its_entry(self):
        entry = self.register_nested()
        self.queue(NESTED, "1", reg=entry["reg"])
        before = self.registry()
        self.assertEqual(self.check(PARENT), "", "nothing followed: the parent is told nothing")
        self.assertEqual(self.wait(PARENT, lifetime=1.2), (0, ""))
        code, out, _ = self.run_main(PARENT, "send", "hello", "--to", "Codex")
        self.assertIn("這個對話還沒登記名牌", code)
        self.assertEqual(self.registry(), before, "the entry stays the nested conversation's, as it was")
        self.assertEqual((self.lines(NESTED), self.lines(PARENT)), (["1"], []), "and so does its mail")
        with self.nested():
            self.assertIn("1 則", self.check(NESTED), "which it still gets")


class ParentRegistered(Fixture):
    """The fixture's own entry is the parent's: registered under OLD, with its app session."""

    def test_the_parents_registration_still_follows_it_to_a_new_id(self):
        self.assertEqual(self.check(OLD), "")  # a hook of the parent: its app session's note names it
        nested = self.register_nested()
        self.assertNotIn("host", nested)
        with self.nested():
            self.assertEqual(self.check(NESTED), "")
            self.assertEqual(self.wait(NESTED, lifetime=1.2), (0, ""))
        self.assertEqual(self.note()["session"], OLD, "the app session's note stays the parent's")
        self.queue(OLD, "1")
        said = self.check(NEW)  # the app gives the parent a new id
        self.assertIn(LINE + " 這個對話的編號被 App 換過，名牌 [Claude-甲] 已自動跟到新的編號", said)
        self.assertIn("1 則", said, "with the mail it had under the old id")
        by = {s["label"]: s for s in self.registry()}
        self.assertEqual((by["Claude-甲"]["session"], by["Claude-巢"]), (NEW, nested),
                         "the parent's entry moved, the nested one's is as it was")


if __name__ == "__main__":
    import unittest
    unittest.main()
