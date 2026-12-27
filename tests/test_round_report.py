"""THE ROUND'S REPORT (build 94): the one collecting for a side writes into its own report
(state/poller-<side>.json) what the round it just made read, so setup's switch of Python can tell a
collector that took over from one that only holds its lock. The time of the last poll cannot: it
moves on after five minutes of nothing read (DW103's and Codex's review of dc5c7a2).
Offline: a fake Discord layer, a temporary shared folder."""
import contextlib
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

TESTS = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS))
import test_relay_round as rr  # noqa: E402

GUILD, MAIN, THREAD = rr.GUILD, rr.MAIN, "700000000000000001"
TIMED_OUT = RuntimeError("timed out")


@contextlib.contextmanager
def held(path):
    """Another program has the file open and lets nobody read it meanwhile (a scan, a backup, a
    copy): all of it locked, by another handle. Its content stays as it is."""
    import msvcrt
    f, size = open(path, "r+b"), os.path.getsize(path)
    msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, size)
    try:
        yield
    finally:
        f.seek(0)
        msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, size)
        f.close()


class RoundReport(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="airoom-round-"))
        self.core = rr.fresh_core(self.home, name="ai_room_round_report")
        self.core.token_for = lambda side: rr.TOKEN
        self.write("config.json", {"guild": GUILD, "main": MAIN, "humans": [rr.JJ], "machine": "T",
                                   "sides": {"claude": {"bot_id": rr.OWN, "token_file": ""}}})
        self.register(["main", THREAD])
        base = str(self.core._snowflake_at(time.time()))
        (self.home / "state").mkdir()
        self.write("state/poll-cursor-claude.json", {MAIN: base, THREAD: base, "__last_poll": time.time() - 30})
        self.write("state/control-claude.json", {"cmd": "0", "stop": False})
        self.write("state/roster-pub-claude.json", {"t": time.time() + 3600})
        # this process holds the collecting for claude, as written when it took poller-claude.lock
        self.write("state/poller-claude.json", {"pid": os.getpid(), "when": time.time(), "core": {}, "round": None})
        self.down = {}  # channel -> what reading it raises
        self.core.api = self.api

    def tearDown(self):
        shutil.rmtree(self.home, ignore_errors=True)

    def write(self, name, data):
        (self.home / name).write_bytes(json.dumps(data, ensure_ascii=False).encode("utf-8"))

    def register(self, threads):
        sessions = [{"side": "claude", "session": "S1", "label": "Claude", "threads": threads}] if threads else []
        self.write("registry.json", {"version": 1, "sessions": sessions})

    def api(self, token, method, path, body=None, files=None):
        if path.startswith(f"/guilds/{GUILD}/threads/active"):
            return {"threads": [{"id": THREAD, "parent_id": MAIN}]}
        if path == f"/guilds/{GUILD}/roles":
            return []
        if method != "GET":
            return {"id": "999"}
        for ch, exc in self.down.items():
            if path.startswith(f"/channels/{ch}/messages"):
                raise exc
        return []

    def report(self):
        return json.loads((self.home / "state" / "poller-claude.json").read_text("utf-8"))

    def round(self):
        before = time.time()
        self.core.poll_once("claude")
        got = self.report().get("round")
        if got is not None:
            self.assertGreaterEqual(got.pop("t"), before, "of this very round")
        return got

    def last_poll(self):
        return json.loads((self.home / "state" / "poll-cursor-claude.json").read_text("utf-8")).get("__last_poll")

    def test_channels_read_with_nothing_new_in_them_are_read(self):
        self.assertEqual(self.round(), {"read": [MAIN, THREAD], "failed": [], "gone": []})

    def test_a_channel_that_cannot_be_read_is_told_apart_from_one_that_is_gone(self):
        self.down = {THREAD: TIMED_OUT}
        self.assertEqual(self.round(), {"read": [MAIN], "failed": [THREAD], "gone": [], "held": True})
        self.down = {THREAD: rr.not_found(10003, "Unknown Channel")}
        self.assertEqual(self.round(), {"read": [MAIN], "failed": [], "gone": [THREAD]})
        # closed to the Bot (403, Missing Access): the round does not wait for it either, and nothing
        # of it is collected, so it is not "gone" (Codex's review of f601a8a)
        self.down = {THREAD: rr.not_found(50001, "Missing Access")}
        self.assertEqual(self.round(), {"read": [MAIN], "failed": [THREAD], "gone": []})
        self.down = {MAIN: TIMED_OUT}
        self.assertEqual(self.round()["failed"], [MAIN])

    def test_a_thread_first_seen_in_a_round_is_read_by_the_next(self):
        """A thread with no place kept yet is only given one (no call to Discord): that round has not
        read it (Codex's review of f601a8a: it was reported read, with no call made)."""
        cursors = json.loads((self.home / "state" / "poll-cursor-claude.json").read_text("utf-8"))
        del cursors[THREAD]
        self.write("state/poll-cursor-claude.json", cursors)
        asked = []
        real = self.core.api
        self.core.api = lambda token, method, path, body=None, files=None: (asked.append(path), real(token, method, path, body, files))[1]
        self.assertEqual(self.round(), {"read": [MAIN], "failed": [], "gone": []})
        self.assertFalse(any(path.startswith(f"/channels/{THREAD}/messages") for path in asked), asked)
        self.assertEqual(self.round(), {"read": [MAIN, THREAD], "failed": [], "gone": []})
        self.assertTrue(any(path.startswith(f"/channels/{THREAD}/messages") for path in asked))

    def test_the_time_of_the_last_poll_moves_on_while_nothing_is_read_and_the_report_says_so(self):
        """After five minutes of a channel not read the round goes on without it and writes the time
        of the last poll: with every channel down that time is fresh, and nothing was read."""
        self.down = {MAIN: TIMED_OUT, THREAD: TIMED_OUT}
        was = self.last_poll()
        self.assertEqual(self.round(), {"read": [], "failed": [MAIN, THREAD], "gone": [], "held": True})
        self.assertEqual(self.last_poll(), was, "held back for now")
        cursors = json.loads((self.home / "state" / "poll-cursor-claude.json").read_text("utf-8"))
        self.write("state/poll-cursor-claude.json", dict(cursors, __held_since=time.time() - 301))
        before = time.time()
        self.assertEqual(self.round(), {"read": [], "failed": [MAIN, THREAD], "gone": []})
        self.assertGreaterEqual(self.last_poll(), before, "the time of the last poll is of this moment all the same")

    def test_a_round_that_hands_out_nothing_of_what_it_read_says_so(self):
        """Build 101 (Codex's review of 9da87fe). A thread nobody of this side follows cannot be read
        just now: it may hold a stop, so the round hands out nothing, of the main channel either, and
        the time of the last poll stays. The channels it read are all this side needs: without
        "held", setup took that round for one that collects. After five minutes the round goes on
        without that thread: the mark of the wait is still in the positions, and the report no
        longer says "held". A thread closed to the Bot is not waited for at all."""
        self.register(["main"])
        mid = str(self.core._snowflake_at(time.time()))
        said = [{"id": mid, "content": "said in the main channel", "author": {"id": rr.JJ, "username": "jj"},
                 "mentions": [], "mention_roles": []}]
        real = self.core.api
        self.core.api = lambda token, method, path, body=None, files=None: \
            said if method == "GET" and path.startswith(f"/channels/{MAIN}/messages") else real(token, method, path, body, files)
        cursors = lambda: json.loads((self.home / "state" / "poll-cursor-claude.json").read_text("utf-8"))  # noqa: E731
        inbox = self.core.inbox_path("S1")
        self.down = {THREAD: TIMED_OUT}
        was = self.last_poll()
        self.assertEqual(self.round(), {"read": [MAIN], "failed": [THREAD], "gone": [], "held": True})
        self.assertEqual((self.last_poll(), "__held_since" in cursors(), inbox.exists()), (was, True, False),
                         "nothing handed out, the positions where they were")
        self.write("state/poll-cursor-claude.json", dict(cursors(), __held_since=time.time() - 301))
        before = time.time()
        self.assertEqual(self.round(), {"read": [MAIN], "failed": [THREAD], "gone": []}, "it went on without that thread")
        self.assertGreaterEqual(self.last_poll(), before)
        self.assertIn("__held_since", cursors(), "the mark of the wait alone does not say a round was held")
        self.assertEqual([it["id"] for it in self.core.take_inbox("S1")], [mid], "handed out by the round that went on")
        self.down = {THREAD: rr.not_found(50001, "Missing Access")}
        self.assertEqual(self.round(), {"read": [MAIN], "failed": [THREAD], "gone": []}, "closed to the Bot: not waited for")
        self.assertNotIn("__held_since", cursors())

    def whole(self):
        return self.report().get("whole")

    def test_the_take_overs_mark_is_the_always_on_programs_whole_round_and_it_stays(self):
        """Build 102 (Codex's review of 9bcd03e). "round" is the last round only. Setup's switch of
        Python read "has collected since the switch" off it, by another rule than the one it ends the
        other side's program by: a round that read the main channel and not a thread a conversation
        follows counted as a take-over, and a later round held back undid one that was made. The
        collector says it itself, when it happens, and it stays said: "whole", by the same rule as
        setup's collected() ("yes" or "none"), written only by the side's always-on program."""
        cursors = lambda: json.loads((self.home / "state" / "poll-cursor-claude.json").read_text("utf-8"))  # noqa: E731
        self.assertEqual(self.round(), {"read": [MAIN, THREAD], "failed": [], "gone": []})
        self.assertIsNone(self.whole(), "one that only waits for mail (a hook) is not the program the switch started")
        began = time.time() - 5
        self.write("state/receiver-claude.json", {"pid": os.getpid(), "started": began})  # this process is that program
        # rounds that take nothing over
        for down in ({THREAD: rr.not_found(50001, "Missing Access")},  # a thread a conversation follows, closed to the Bot
                     {MAIN: TIMED_OUT}, {THREAD: TIMED_OUT}):  # held back
            self.down = down
            self.round()
            self.assertIsNone(self.whole(), down)
        self.down = {}
        self.write("state/poll-cursor-claude.json", {k: v for k, v in cursors().items() if k != THREAD})
        self.assertEqual(self.round(), {"read": [MAIN], "failed": [], "gone": []})
        self.assertIsNone(self.whole(), "a thread first seen in a round is only given its place: not read by it")
        self.core.token_for = lambda side: ""
        self.assertEqual(self.round(), {"skipped": "token"})
        self.assertIsNone(self.whole(), "no token to read with")
        self.core.token_for = lambda side: rr.TOKEN
        before = time.time()
        self.assertEqual(self.round(), {"read": [MAIN, THREAD], "failed": [], "gone": []})
        mark = self.whole()
        self.assertEqual((mark["began"], mark["t"] >= before, sorted(mark)), (began, True, ["began", "t"]))
        # it stays: through rounds that are not whole, the program letting go, another one taking the lock
        for down in ({THREAD: TIMED_OUT}, {THREAD: rr.not_found(50001, "Missing Access")}, {MAIN: TIMED_OUT}):
            self.down = down
            self.round()
            self.assertEqual(self.whole(), mark, down)
        self.down = {}
        self.core._let_go("claude", open(self.home / "state" / "poller-claude.lock", "a+"))
        self.assertEqual((bool(self.report().get("released")), self.whole()), (True, mark))
        self.core._note_poller("claude")
        self.assertEqual((self.report()["round"], self.whole()), (None, mark), "the next one to collect keeps it")
        # and the next whole round is said anew, each by the rule collected() has: a thread that is
        # gone is not waited for; one nobody of this side follows may be closed to the Bot; nothing
        # is collected for a side with no conversation
        for what, ready in (("gone", lambda: self.down.update({THREAD: rr.not_found(10003, "Unknown Channel")})),
                            ("not followed", lambda: (self.register(["main"]), self.down.update({THREAD: rr.not_found(50001, "Missing Access")}))),
                            ("no conversation", lambda: self.register([]))):
            self.down = {}
            self.register(["main", THREAD])
            ready()
            was, before = self.whole(), time.time()
            self.round()
            self.assertEqual((self.whole()["began"], self.whole()["t"] >= before, self.whole() != was), (began, True, True), what)

    @unittest.skipUnless(os.name == "nt", "a file another handle holds")
    def test_a_registry_that_cannot_be_read_this_moment_is_not_nobody_registered(self):
        """Build 103 (Codex's review of 533a87e). load() reads a registry that another program
        holds for a moment as an empty one. The round held that nobody is registered: it read
        nothing, said "skipped none", and, being the always-on program's, wrote the take-over's
        mark. Setup's switch then took that program for one that had collected. Who is registered
        is read for certain: when it cannot be, the round says so, and no mark is made."""
        registry, before = self.home / "registry.json", (self.home / "registry.json").read_bytes()
        self.write("state/receiver-claude.json", {"pid": os.getpid(), "started": time.time() - 5})
        with held(registry):
            with self.assertRaises(OSError):
                registry.read_text("utf-8")  # it cannot be read now, in truth
            self.assertEqual(self.round(), {"skipped": "registry"})
        self.assertIsNone(self.whole(), "nothing was read: no take-over")
        self.assertEqual(registry.read_bytes(), before)
        self.assertEqual(self.round(), {"read": [MAIN, THREAD], "failed": [], "gone": []})
        mark = self.whole()
        self.assertTrue(mark, "read again by the next round")
        # the registry changed in a round (a thread went) and cannot be read again just then: the
        # round goes on by what it had, and is no whole one
        with contextlib.ExitStack() as stack:
            def synced(*a, **k):
                stack.enter_context(held(registry))
                return True
            self.core.sync_threads = synced
            self.assertEqual(self.round(), {"read": [MAIN, THREAD], "failed": [], "gone": []})
        self.assertEqual(self.whole(), mark, "the mark that was made stays; none is made anew")
        # nobody registered, read for certain, is still a round that takes over (nothing to collect)
        self.core.sync_threads = lambda *a, **k: []
        self.register([])
        self.assertEqual(self.round(), {"skipped": "none"})
        self.assertGreater(self.whole()["t"], mark["t"])
        registry.unlink()
        was = self.whole()
        self.assertEqual(self.round(), {"skipped": "none"})
        self.assertGreater(self.whole()["t"], was["t"], "no registry at all: nobody is registered, for certain")

    def test_a_registry_with_an_entry_that_is_not_one_says_which(self):
        """Build 111. Nothing is read for anyone then, and no later round mends it: the report has to
        say so, or all there is to see is that no message comes in."""
        registry = self.home / "registry.json"
        whole = registry.read_bytes()
        good = json.loads(whole.decode("utf-8-sig"))["sessions"]
        self.round()
        was = self.whole()
        for bad, wrong in ((dict(good[0], label="Claude-壞", threads=[5]), ["Claude-壞"]),
                           ({k: v for k, v in good[0].items() if k != "label"}, [""]), (None, [""])):
            self.write("registry.json", {"version": 1, "sessions": [*good, bad]})
            self.assertEqual(self.round(), {"skipped": "registry", "wrong": wrong})
        self.write("registry.json", {"version": 1})
        self.assertEqual(self.round(), {"skipped": "registry", "wrong": []})
        self.assertEqual(self.whole(), was, "not a whole round: the take-over's mark stays as it was")
        registry.write_bytes(whole)
        self.assertNotIn("skipped", self.round(), "mended: it reads again")

    # -- THE REGISTRY, NOT READ (build 112): the owner asked to be told ------------------------------

    def rounds(self, *ats, side="claude"):
        """A round at each of these seconds from now on; what was posted to Discord in them."""
        posts, api = [], self.core.api

        def heard(token, method, path, body=None, files=None):
            if method == "POST":
                posts.append((path, body))
                if self.refused:
                    raise self.refused
            return self.api(token, method, path, body, files)
        self.core.api = heard
        try:
            for at in ats:
                with mock.patch.object(self.core.time, "time", lambda at=at: self.t0 + at):
                    self.core.poll_once(side)
        finally:
            self.core.api = api
        return posts

    def broken(self, text=None):
        self.t0, self.refused = time.time(), None
        self.good = (self.home / "registry.json").read_bytes()
        entry = json.loads(self.good.decode("utf-8"))["sessions"][0]
        bad = json.dumps({"version": 1, "sessions": [entry, dict(entry, session="S2", label="Claude-壞", threads=[5])]})
        (self.home / "registry.json").write_text(bad if text is None else text, "utf-8")

    def test_the_owner_is_told_once_when_the_registry_stays_unread(self):
        self.broken()
        self.assertEqual(self.rounds(0, 30, 150, 299), [], "not before five minutes")
        (path, body), = self.rounds(301)
        self.assertEqual(path, f"/channels/{MAIN}/messages")
        self.assertEqual(body["allowed_mentions"], {"parse": [], "users": [rr.JJ]})
        for said in ("[T-系統]→[JJ]", "5 分鐘", "「Claude-壞」", "不要刪", f"<@{rr.JJ}>"):
            self.assertIn(said, body["content"])
        self.assertEqual(self.rounds(330, 480, 9000, 9100, 9250, 9400), [], "once, also after the computer slept")
        broken, now = (self.home / "registry.json").read_bytes(), 9430
        (self.home / "registry.json").write_bytes(self.good)
        self.assertEqual(self.rounds(now), [], "mended: nothing to say")
        (self.home / "registry.json").write_bytes(broken)
        self.assertEqual(self.rounds(now + 30, now + 200, now + 320), [], "the five minutes begin again")
        self.assertEqual(len(self.rounds(now + 335)), 1, "broken again is news")

    def test_what_is_wrong_is_said_as_far_as_it_can_be_told(self):
        for text, said in (('{"version": 1, "sess', "打不開，或內容不完整"), ("[]", "不是名冊"),
                           ('{"sessions": [null, {}]}', "沒有名牌的 2 筆"),
                           ('{"sessions": [{"label": "a`<@1>\\n b"}]}', "「a1 b」")):
            with self.subTest(text=text):
                self.broken(text)
                (_, body), = self.rounds(0, 150, 301)
                self.assertIn(said, body["content"])
                (self.home / "registry.json").write_bytes(self.good)
                self.rounds(310)

    def test_rounds_far_apart_are_not_one_stretch(self):
        """A read that failed for a moment, a night asleep, and one more: not a night unread."""
        self.broken()
        self.assertEqual(self.rounds(0, 30000, 60000, 60200), [])

    def test_one_side_tells_for_the_computer(self):
        self.broken()
        self.rounds(0, 150)
        self.assertEqual(len(self.rounds(301, side="codex") + self.rounds(302) + self.rounds(303, side="codex")), 1)

    def test_a_message_discord_refused_is_tried_again_later_not_in_every_round(self):
        self.broken()
        self.refused = RuntimeError('Discord 403: {"message": "Missing Access", "code": 50001}')
        self.assertEqual(len(self.rounds(0, 150, 301, 310, 340, 450, 600)), 1, "one try, then the wait again")
        self.refused = None
        self.assertEqual(len(self.rounds(605, 612, 640)), 1)

    def test_an_error_file_left_behind_does_not_colour_a_round_that_read(self):
        self.down = {THREAD: TIMED_OUT}
        self.round()
        self.assertTrue((self.home / "state" / "poll-error-claude.json").exists())
        self.down = {}
        self.assertEqual(self.round(), {"read": [MAIN, THREAD], "failed": [], "gone": []})

    def test_a_round_that_is_skipped_says_why(self):
        self.core.token_for = lambda side: ""
        self.assertEqual(self.round(), {"skipped": "token"}, "conversations registered, no token to read with")
        self.register([])
        self.assertEqual(self.round(), {"skipped": "none"}, "nothing to collect for: the token is not the reason")
        self.core.token_for = lambda side: rr.TOKEN
        self.assertEqual(self.round(), {"skipped": "none"})

    def test_only_the_one_collecting_writes_it(self):
        self.write("state/poller-claude.json", {"pid": os.getpid() + 1, "when": 1})
        self.assertIsNone(self.round(), "another process's report is not written into")
        self.write("state/poller-claude.json", {"pid": os.getpid(), "when": 1, "released": time.time()})
        self.assertIsNone(self.round(), "one that let go of the lock is not either")
        (self.home / "state" / "poller-claude.json").unlink()  # a removal deleted it
        self.core.poll_once("claude")
        self.assertFalse((self.home / "state" / "poller-claude.json").exists(), "not written again")

    def test_the_report_begins_with_no_round(self):
        self.core._note_poller("claude")
        got = self.report()
        self.assertEqual((got["pid"], got["round"]), (os.getpid(), None), "there, and none yet: a core before build 94 has no such key")


if __name__ == "__main__":
    unittest.main()
