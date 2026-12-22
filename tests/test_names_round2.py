"""Names, second round (core/ai_room.py: roster_view, _roster_read, publish_roster, _view_for_typed,
_named, _say_no_such_name, unjoined_lines), with the fake Discord and roster of tests/test_names.py:

- R1 a view file of any wrong shape counts as never read and never costs a message.
- R2 a cut roster note makes the view incomplete (no 「名冊上沒有」 from it); computer names are
  matched exactly (PC is not PC-2).
- R3 a roster that cannot be read: decided at once with local names when it will not heal, held at
  most two minutes when it may.
- R4 another author's leading @ form is read as before the owner's rules.
- R5 「名冊上沒有」 only for a message under 10 minutes old.
- R6 no reply for full-width everyone/here, or a token that starts with the owner's name.
- R7 the roster notes of the fake Discord are dated when a test sets up, not when its file was
  loaded (a whole run loads every file first; this file's turn may come half an hour later).

    python -m unittest tests.test_names_round2 -v
"""
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_names as tn  # noqa: E402

A, B, C, T1, T2, MAIN, ROSTER, JJ, PEER_BOT = tn.A, tn.B, tn.C, tn.T1, tn.T2, tn.MAIN, tn.ROSTER, tn.JJ, tn.PEER_BOT
note, row = tn.note, tn.row


def later(seconds):
    return patch.object(time, "time", lambda real=time.time: real() + seconds)


class Base(tn.Fixture):
    SESSIONS = tn.Fixture.SESSIONS + [
        {"side": "claude", "session": C, "label": "Claude-研究統籌本機", "threads": ["main", T1], "reg": "rc"}]

    def view_file(self, data):
        (self.home / "state").mkdir(exist_ok=True)
        (self.home / "state" / "roster-view.json").write_text(json.dumps(data, ensure_ascii=False), "utf-8")

    def kept(self):
        ctl = self.core.read_json(self.core.STATE / "control-claude.json", {})
        return {e["m"]["id"] for e in ctl.get("unresolved") or []}


class R1WrongShape(Base):
    def test_a_view_file_of_any_wrong_shape_never_costs_a_message(self):
        now = time.time() + 60  # newer than the message, so the old code used it as it stood
        bad = [{"t": "abc", "names": {}, "seen": []}, {"t": now, "tried": "x", "names": {}, "seen": []},
               {"t": now, "names": {"Claude-乙": 5}, "seen": []}, {"t": now, "names": [], "seen": []},
               {"t": now, "names": {}, "seen": [["Z2", "claude", "x"]]}, ["not", "an", "object"]]
        self.started()
        self.roster_down = True
        for data in bad:
            with self.subTest(data=data):
                self.view_file(data)
                exact = self.say(T1, "@Claude-甲 看")
                self.poll()
                self.assertEqual(self.woken(A), [exact], "delivered, the round did not fail on the file")

    def test_the_view_reads_as_never_read(self):
        self.view_file({"t": "abc", "names": {}, "seen": []})
        self.assertIsNone(self.core.roster_view())
        self.view_file({"t": time.time(), "names": {"x": {"owner": "o", "label": "x", "threads": None}}, "seen": []})
        self.assertEqual(set(self.core.roster_view()["names"]), {"x"})


class R2Cut(Base):
    def long_note(self):
        rows = [row(f"Claude-第{n:02d}號長長的名字", [T1]) for n in range(80)]
        text, at = note("Z3", "claude", rows)
        return text[:1990], at  # cut as a build before this one cut it, with no marker

    def test_an_old_cut_note_makes_the_view_incomplete(self):
        self.roster_note(*self.long_note())
        self.started()
        self.say(T1, "@Claude-第79號長長的名字 看")
        self.poll()
        self.assertEqual(self.replies(T1), [], "it may be in the part that was cut")
        code, out, _ = self.send_line("Claude-第79號長長的名字")
        self.assertEqual(out, ["已送出（channel 200000000000000003，id 900000000000000001）"])

    def test_a_marked_note_makes_it_incomplete_too(self):
        text, at = note("Z3", "codex", [row("Codex-一", [T1]), "（還有 3 個對話列不下）"])
        self.roster_note(text, at)
        self.started()
        self.say(T1, "@Codex-二 看")
        self.poll()
        self.assertEqual(self.replies(T1), [])

    def test_a_complete_view_still_answers(self):
        self.started()
        self.say(T1, "@Codex-二 看")
        self.poll()
        self.assertEqual(len(self.replies(T1)), 1)

    def test_publish_marks_a_note_that_does_not_fit(self):
        with patch.dict(os.environ, {"AI_ROOM_HOME": str(self.home)}):
            core = tn.load_module("ai_room_publish", tn.REPO / "core" / "ai_room.py")
        core.token_for, core.api = (lambda side: "tok"), self.api
        sessions = [{"side": "claude", "session": f"s{n}", "label": f"Claude-第{n:02d}號長長長長長長的名字",
                     "threads": ["main", T1, T2], "note": "負責很多很多事情的說明文字"} for n in range(40)]
        self.registry(sessions)
        core.publish_roster("claude")
        posted = [t for ch, t in self.posts if ch == ROSTER][-1]
        self.assertLessEqual(len(posted), 1990)
        self.assertRegex(posted.splitlines()[-1], r"^（還有 \d+ 個對話列不下）$")
        names, seen, incomplete = core._roster_read([{"id": "1", "content": posted}], "其他")
        self.assertTrue(incomplete)
        shown = len([ln for ln in posted.splitlines() if ln.startswith("- 呼叫")])
        missing = int(re.search(r"還有 (\d+) 個", posted.splitlines()[-1]).group(1))
        self.assertEqual(missing + shown, 40, "whole rows, counted")

    def send_line(self, to):
        import io
        from contextlib import redirect_stderr, redirect_stdout
        out, err = io.StringIO(), io.StringIO()
        with patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": A}), \
                patch.object(sys, "argv", ["ai_room.py", "send", "請看", "--to", to, "--thread", T1]), \
                redirect_stdout(out), redirect_stderr(err):
            code = self.core.main()
        return code, out.getvalue().splitlines(), err.getvalue()


class R2Machines(Base):
    NOTES = tn.Fixture.NOTES + [note("T-2", "claude", [row("Claude-二號", [T1])])]

    def test_a_computer_named_like_this_one_plus_more_is_another_one(self):
        self.started()
        self.say(T1, "@Claude-二號 看")
        self.poll()
        self.assertEqual(self.replies(T1), [], "T-2's name, not this computer's (T)")
        self.assertIn("Claude-二號", self.core.roster_view()["names"])
        self.assertIn(["T-2", "claude"], [s[:2] for s in self.core.roster_view()["seen"]])


class R3Unreadable(Base):
    def test_a_failure_that_will_not_heal_decides_at_once_with_local_names(self):
        self.started()
        self.roster_down = "403"
        guess = self.say(T1, "@Claude-研究幫我看")
        longer = self.say(T1, "@Claude-研究統籌本機幫我看")
        self.poll()
        self.assertEqual((self.woken(B), self.woken(C)), ([guess], [longer]), "the longest local name, at once")
        self.assertEqual(self.kept(), set())

    def test_one_that_may_heal_holds_two_minutes_then_local_names(self):
        self.started()
        self.roster_down = True  # a 503
        both = self.say(T1, "@Claude-甲 @Claude-研究幫我看")
        self.poll()
        self.assertEqual((self.woken(A), self.woken(B)), ([], []), "held, the exact name with it")
        self.assertEqual(self.kept(), {both})
        with later(60):
            self.poll()
        self.assertEqual(self.kept(), {both}, "still within two minutes")
        with later(125):
            self.poll()
        self.assertEqual((self.woken(A), self.woken(B), self.kept()), ([both], [both], set()))
        notices = [t for ch, t in self.posts if "讀不到" in t]
        self.assertEqual(notices, [], "never the 5-minute notice")

    def test_no_roster_thread_decides_at_once(self):
        cfg = dict(self.cfg)
        cfg.pop("roster_thread")
        (self.home / "config.json").write_text(json.dumps(cfg), "utf-8")
        self.started()
        guess = self.say(T1, "@Claude-研究幫我看")
        self.poll()
        self.assertEqual(self.woken(B), [guess])

    def api(self, token, method, path, body=None, files=None):
        if self.roster_down == "403" and path.startswith(f"/channels/{ROSTER}/"):
            raise RuntimeError('Discord 403: {"message": "Missing Access", "code": 50001}')
        return super().api(token, method, path, body, files)


class R4OtherAuthors(Base):
    def test_another_authors_at_form_is_read_as_before(self):
        self.started()
        one = self.say(T1, "@Claude-研究幫我看", PEER_BOT)
        two = self.say(T1, "@Claude-甲幫我看", PEER_BOT)
        self.say(T1, "@claude-甲 看", PEER_BOT)
        self.poll()
        self.assertEqual((self.woken(A), self.woken(B), self.woken(C)), ([two], [one], []),
                         "a prefix wakes, as before; case is not folded for it")
        self.assertEqual(self.replies(T1), [])


class R5Late(Base):
    def test_no_reply_for_a_message_over_ten_minutes_old(self):
        self.started()
        self.say(T1, "@Claude-丁 看")
        with later(660):
            self.poll()
        self.assertEqual(self.replies(T1), [])

    def test_a_reply_under_ten_minutes(self):
        self.started()
        self.say(T1, "@Claude-丁 看")
        with later(540):
            self.poll()
        self.assertEqual(len(self.replies(T1)), 1)


def loaded(minutes, notes):
    """Those notes as a class holds them `minutes` after its file was loaded: made then, not now."""
    out = []
    for n in notes:
        at = (datetime.now(timezone.utc) - timedelta(minutes=minutes + n.minutes_ago)).isoformat()
        old = tuple.__new__(tn.Note, (n[0], at))
        old.minutes_ago = n.minutes_ago
        out.append(old)
    return out


class R7LoadedLongBefore(Base):
    """A whole run loads every test file before its first test. In the run of build 81 the computer
    slept 27 minutes meanwhile, this file's tests began over half an hour after it was loaded, the
    notes made at load were too old for any computer to answer the owner (a note under 40 minutes
    old, _answers_here), and R5Late's reply was not there. Here the class's notes are as a file
    loaded 45 minutes ago holds them: setUp dates them again, a minute old as they were written."""
    NOTES = loaded(45, Base.NOTES)

    def test_the_owner_is_answered_whenever_the_file_was_loaded(self):
        self.assertTrue(all(tn.Note(*n[:1], 0)[1] > n[1] for n in self.NOTES), "the class's own are old")
        self.started()
        self.say(T1, "@Claude-丁 看")
        self.poll()
        self.assertEqual(len(self.replies(T1)), 1)

    def test_and_nine_minutes_after_the_message(self):
        self.started()
        self.say(T1, "@Claude-丁 看")
        with later(540):
            self.poll()
        self.assertEqual(len(self.replies(T1)), 1)


class R6NotNames(Base):
    def test_full_width_everyone_and_the_owners_name_get_no_reply(self):
        self.started()
        for text in ("@ｅｖｅｒｙｏｎｅ 看", "@ＨＥＲＥ 看", "@JJ幫我記", "@ｊｊ 記一下"):
            self.say(T1, text)
        self.poll()
        self.assertEqual(self.replies(T1), [])


if __name__ == "__main__":
    import unittest
    unittest.main()
