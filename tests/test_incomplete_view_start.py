"""The owner's typed @name under an INCOMPLETE roster view (core/ai_room.py: _handle_message, the
owner's typed form): some computer's roster note says conversations do not fit, or was cut, so a
longer name may exist that this computer cannot see. With the fake Discord, the roster thread and
the second computer of tests/test_roster_note_fits.py.

This computer (T) has Codex-研究; the other computer's note is cut and Codex-研究統籌 is in the part
that does not fit. The owner types 「@Codex-研究統籌 幫我看」.

- A token that is one of this computer's names only by its start, with no exact or longer name
  known: that conversation is not woken here, and this computer's bot says so once, in that channel.
- With a complete view nothing changes: a name followed directly by text keeps working.
- An exact name, one equal after folding and a pick from the @ menu are unaffected.

    python -m unittest tests.test_incomplete_view_start -v
"""
import sys
import time
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_names as tn  # noqa: E402
import test_roster_note_fits as fits  # noqa: E402

A, X, T1, T2, MAIN, ROSTER, JJ = tn.A, tn.X, tn.T1, tn.T2, tn.MAIN, tn.ROSTER, tn.JJ
conversation = fits.conversation
ROLE = "500000000000000001"


def later(seconds):
    return patch.object(time, "time", lambda real=time.time: real() + seconds)


def answer(token, name, machine="T"):
    return (f"[{machine}-系統]→[JJ]：這台讀到的名冊不完整（有對話列不下），「{token}」只對到 @{name} 的開頭，"
            f"分不出是不是叫它，所以這台沒有叫醒它。要叫它請打「@{name} 」（名牌後面加一個空格）再接內容，"
            "或從 @ 選單選它的身分組。")


def too_many():
    """More conversations than fit even without their notes; the last one registered is the long name."""
    rows = [conversation(1, "Codex-研究室", threads=("main", T1, T2))]
    rows += [conversation(n, f"Codex-第{n:02d}號長長長長長長的名字", "負責很多事", threads=("main", T1, T2))
             for n in range(2, 41)]
    return rows + [conversation(41, "Codex-研究統籌", threads=("main", T1))]


class Base(fits.Base):
    post_down = False

    def api(self, token, method, path, body=None, files=None):
        if self.post_down and method == "POST" and path == f"/channels/{T1}/messages":
            self.calls.append((method, path))
            raise RuntimeError("Discord 503: down")
        return super().api(token, method, path, body, files)

    def poll(self, side="codex"):
        super().poll(side)

    def started(self, side="codex"):
        super().started(side)

    def said(self, channel=T1):
        return [text for ch, text in self.posts if ch == channel]


class TheOtherNoteIsCut(Base):
    def setUp(self):
        super().setUp()
        self.computer("Z2", too_many()).publish_roster("codex")
        self.started()
        view = self.core.roster_view()
        self.assertTrue(view["incomplete"], "the case: the other computer's note says rows do not fit")
        self.assertIn("Codex-研究室", view["names"])
        self.assertNotIn("Codex-研究統籌", view["names"])

    def test_the_long_token_does_not_wake_the_short_name_and_is_answered_once(self):
        self.say(T1, "@Codex-研究統籌 幫我看")
        self.poll()
        self.assertEqual(self.woken(X), [], "it may be a longer name of the other computer")
        self.assertEqual(self.said(), [answer("Codex-研究統籌", "Codex-研究")])
        self.poll()
        self.poll("claude")
        self.assertEqual((self.woken(X), len(self.said())), ([], 1), "once")

    def test_text_right_after_the_name_cannot_be_told_either(self):
        self.say(T2, "@Codex-研究幫我看")
        self.poll()
        self.assertEqual(self.woken(X), [])
        self.assertEqual(self.said(T2), [answer("Codex-研究幫我看", "Codex-研究")], "in the channel it was said in")

    def test_an_exact_name_and_one_equal_after_folding_wake_as_before(self):
        got = [self.say(T1, text) for text in ("@Codex-研究 幫我看", "@codex－研究 幫我看", "＠ＣＯＤＥＸ-研究，幫我看")]
        self.poll()
        self.assertEqual((self.woken(X), self.said()), (got, []))

    def test_a_pick_from_the_menu_wakes_as_before(self):
        roles = {ROLE: {"name": "Codex-研究", "bot": "", "tag": True}}
        mid = self.say(T1, f"<@&{ROLE}> 幫我看")
        self.msgs[T1][-1]["mention_roles"] = [ROLE]
        with patch.object(self.core, "_guild_roles", lambda token, need=(): roles):
            self.poll()
        self.assertEqual((self.woken(X), self.said()), ([mid], []))

    def test_a_longer_name_the_view_lists_is_nobodys_here_and_nothing_is_said(self):
        for text in ("@Codex-研究室 幫我看", "@Codex-研究室幫我看"):
            self.say(T1, text)
        self.poll()
        self.assertEqual((self.woken(X), self.said()), ([], []), "the other computer's, as before")

    def test_another_name_in_the_message_that_wakes_it_nothing_is_said(self):
        mid = self.say(T1, "@Codex-研究 @Codex-研究統籌 一起看")
        self.poll()
        self.assertEqual((self.woken(X), self.said()), ([mid], []), "woken by its exact name")

    def test_both_sides_of_this_computer_answer_once(self):
        self.registry(self.SESSIONS + [{"side": "claude", "session": A, "label": "Claude-甲",
                                        "threads": ["main", T1], "reg": "ra"}])
        self.started("claude")
        self.poll("codex")
        self.woken(A), self.woken(X)  # what was said to get the Claude side started
        self.say(T1, "@Codex-研究統籌 幫我看")
        self.poll("claude")
        self.poll("codex")
        self.assertEqual((self.woken(A), self.woken(X)), ([], []))
        self.assertEqual(self.said(), [answer("Codex-研究統籌", "Codex-研究")])

    def test_a_message_over_ten_minutes_old_is_not_answered(self):
        self.say(T1, "@Codex-研究統籌 幫我看")
        with later(660):
            self.poll()
        self.assertEqual((self.woken(X), self.said()), ([], []), "not woken, and no late answer")

    def test_an_answer_that_cannot_be_posted_changes_nothing_else(self):
        self.post_down = True
        self.say(T1, "@Codex-研究統籌 幫我看")
        own = self.say(T1, "@Codex-研究 這則照常")
        self.poll()
        self.assertEqual((self.woken(X), self.said()), ([own], []), "the round went on")
        self.post_down = False
        self.poll()
        self.poll()
        self.assertEqual((self.woken(X), self.said()), ([], [answer("Codex-研究統籌", "Codex-研究")]),
                         "said once Discord takes it")


class TheReviewersNoteAsItWas(Base):
    """The 19 conversations with their notes whole, as publish_roster wrote them before notes were
    shortened: 18 rows and the line that says one does not fit."""

    def test_the_short_name_is_not_woken_and_the_answer_is_posted_once(self):
        rows = [f"- 呼叫 @{s['label']}｜參加 <#{MAIN}>、<#{T1}>｜負責：{s['note']}" for s in fits.nineteen()]
        self.roster_note(*tn.note("Z2", "codex", rows[:18] + ["（還有 1 個對話列不下）"]))
        self.started()
        self.say(T1, "@Codex-研究統籌 幫我看")
        self.poll()
        self.poll()
        self.assertEqual((self.woken(X), self.said()), ([], [answer("Codex-研究統籌", "Codex-研究")]))

    def test_a_note_cut_without_saying_so(self):
        rows = [tn.row(f"Codex-第{n:02d}號長長的名字", [T1]) for n in range(80)]
        text, at = tn.note("Z3", "claude", rows)
        self.roster_note(text[:1990], at)  # as a build before notes said so cut it
        self.started()
        self.say(T1, "@Codex-研究統籌 幫我看")
        self.poll()
        self.assertEqual((self.woken(X), self.said()), ([], [answer("Codex-研究統籌", "Codex-研究")]))


class TheViewIsComplete(Base):
    def setUp(self):
        super().setUp()
        self.computer("Z2", fits.nineteen()[:18]).publish_roster("codex")
        self.started()
        view = self.core.roster_view()
        self.assertEqual((len(view["names"]), view["incomplete"]), (18, False))

    def test_the_same_token_wakes_the_short_name_and_nothing_is_said(self):
        got = [self.say(T1, text) for text in ("@Codex-研究統籌 幫我看", "@Codex-研究幫我看", "@Codex-研究 幫我看")]
        self.poll()
        self.assertEqual((self.woken(X), self.said()), (got, []), "a name followed directly by text keeps working")


if __name__ == "__main__":
    import unittest
    unittest.main()
