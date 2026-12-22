"""The owner's typed @name when the roster cannot be read again (core/ai_room.py: _view_for_typed),
with the fake Discord and roster of tests/test_names.py.

This computer has Codex-研究. The roster view, read a minute ago, lists Codex-研究統籌 on another
computer. The owner types 「@Codex-研究統籌 幫我看」 and the roster thread will not read again: a 403
(decided at once) or a 503 (decided after ROSTER_HOLD seconds).

- The message is decided with the names of the last view that was read, however old, together with
  this computer's names: Codex-研究 is not woken for the other computer's longer name.
- An old view proves no absence: no 「名冊上沒有」 from it.
- When no view lists an exact or longer name, the decision is as before: at once (403) or after the
  hold (503), the longest name of this computer.

    python -m unittest tests.test_typed_last_view -v
"""
import sys
import time
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_names as tn  # noqa: E402

X, T1, ROSTER = tn.X, tn.T1, tn.ROSTER
note, row = tn.note, tn.row


def later(seconds):
    return patch.object(time, "time", lambda real=time.time: real() + seconds)


class Base(tn.Fixture):
    SESSIONS = [{"side": "codex", "session": X, "label": "Codex-研究", "threads": ["main", T1], "reg": "rx"}]
    NOTES = [note("Z2", "codex", [row("Codex-研究統籌", ["main", T1])]),
             note("T", "codex", [row("Codex-研究", ["main", T1])])]  # this computer's own note

    def api(self, token, method, path, body=None, files=None):
        if self.roster_down == "403" and path.startswith(f"/channels/{ROSTER}/"):
            self.calls.append((method, path))
            raise RuntimeError('Discord 403: {"message": "Missing Access", "code": 50001}')
        return super().api(token, method, path, body, files)

    def poll(self, side="codex"):
        super().poll(side)

    def started(self, side="codex"):
        super().started(side)

    def kept(self):
        ctl = self.core.read_json(self.core.STATE / "control-codex.json", {})
        return {e["m"]["id"] for e in ctl.get("unresolved") or []}

    def view_age(self):
        return time.time() - self.core.read_json(self.core.STATE / "roster-view.json", {})["t"]


class TheLongerNameIsInTheLastView(Base):
    def test_the_roster_reads_again_nobody_here(self):
        self.started()
        with later(60):
            self.say(T1, "@Codex-研究統籌 幫我看")
            self.poll()
            self.assertEqual((self.woken(X), self.kept()), ([], set()), "the other computer's")

    def test_a_403_decides_at_once_and_not_for_the_short_name(self):
        self.started()
        self.roster_down = "403"
        with later(60):
            reads = self.roster_reads()
            self.say(T1, "@Codex-研究統籌 幫我看")
            self.poll()
            self.assertEqual(self.roster_reads(), reads + 1, "it was asked again, and refused")
            self.assertEqual(self.kept(), set(), "decided at once")
            self.assertEqual(self.woken(X), [], "the view read a minute ago names the longer one")
            self.say(T1, "@Codex-研究統籌幫我看")
            self.poll()
            self.assertEqual((self.woken(X), self.kept()), ([], set()), "text right after the name: the same")
            own = self.say(T1, "@Codex-研究 幫我看")
            self.poll()
            self.assertEqual(self.woken(X), [own], "its own name still wakes it")

    def test_a_503_past_the_hold_is_not_for_the_short_name(self):
        self.started()
        self.roster_down = True  # a 503
        with later(60):
            mid = self.say(T1, "@Codex-研究統籌 幫我看")
            self.poll()
            self.assertEqual((self.woken(X), self.kept()), ([], {mid}), "held while the roster may come back")
        with later(60 + self.core.ROSTER_HOLD + 5):
            self.poll()
            self.assertEqual(self.kept(), set(), "decided after the hold")
            self.assertEqual(self.woken(X), [], "with the names of the view read before")

    def test_however_old_the_last_view_is_a_403(self):
        self.started()
        self.roster_down = "403"
        with later(7200):
            self.say(T1, "@Codex-研究統籌 幫我看")
            self.poll()
            self.assertGreater(self.view_age(), 2 * self.core.ROSTER_EVERY, "older than a round would use")
            self.assertEqual((self.woken(X), self.kept()), ([], set()))

    def test_however_old_the_last_view_is_a_503(self):
        self.started()
        self.roster_down = True
        with later(7200):
            mid = self.say(T1, "@Codex-研究統籌 幫我看")
            self.poll()
            self.assertGreater(self.view_age(), 2 * self.core.ROSTER_EVERY, "older than a round would use")
            self.assertEqual((self.woken(X), self.kept()), ([], {mid}))
        with later(7200 + self.core.ROSTER_HOLD + 5):
            self.poll()
            self.assertEqual((self.woken(X), self.kept()), ([], set()))

    def test_an_old_view_never_says_a_name_does_not_exist(self):
        self.started()
        self.roster_down = "403"
        with later(60):
            self.say(T1, "@Codex-丁 幫我看")
            self.say(T1, "@Codex-研究統籌 幫我看")
            self.poll()
        self.assertEqual([t for ch, t in self.posts if "名冊上沒有" in t or "不只一個名牌" in t], [])


class NoViewListsALongerName(Base):
    """As before: a name followed directly by text is how the owner usually writes."""
    NOTES = [note("Z2", "codex", [row("Codex-別台", ["main", T1])]),
             note("T", "codex", [row("Codex-研究", ["main", T1])])]

    def test_a_403_decides_at_once_with_the_longest_local_name(self):
        self.started()
        self.roster_down = "403"
        with later(60):
            got = [self.say(T1, text) for text in ("@Codex-研究幫我看", "@Codex-研究統籌 幫我看")]
            self.poll()
            self.assertEqual((self.woken(X), self.kept()), (got, set()))

    def test_a_503_holds_then_the_longest_local_name(self):
        self.started()
        self.roster_down = True
        with later(60):
            got = [self.say(T1, text) for text in ("@Codex-研究幫我看", "@Codex-研究統籌 幫我看")]
            self.poll()
            self.assertEqual((self.woken(X), self.kept()), ([], set(got)))
        with later(60 + self.core.ROSTER_HOLD + 5):
            self.poll()
            self.assertEqual((self.woken(X), self.kept()), (got, set()))

    def test_no_view_was_ever_read(self):
        self.roster_down = "403"
        self.started()
        self.assertNotIn("names", self.core.read_json(self.core.STATE / "roster-view.json", {}))
        with later(60):
            mid = self.say(T1, "@Codex-研究統籌 幫我看")
            self.poll()
            self.assertEqual((self.woken(X), self.kept()), ([mid], set()), "only this computer's names to go by")


if __name__ == "__main__":
    import unittest
    unittest.main()
