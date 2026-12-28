"""THE LOST MARK (build 117): a Codex conversation whose turn ended without leaving its idle mark is
woken all the same, by what Codex's own records say. All ids and paths here are made up."""
import json
import os
import sqlite3
import time
import unittest

from tests.test_codex_wake import CHANNEL, HOME, MID, MID2, SID, Args, Fixture, bridge, room

MID3 = "500000000000000003"
APP = HOME / "codex-home"


class Lost(Fixture):
    def setUp(self):
        super().setUp()
        bridge.thread_busy = self.saved["thread_busy"]  # the real one, on the files made here
        self.home = os.environ.get("CODEX_HOME")
        os.environ["CODEX_HOME"] = str(APP)
        APP.mkdir()
        self.log = APP / "rollout-1.jsonl"
        self.threads()
        bridge.LOOKED.clear()
        bridge.HELD.clear()
        self.logs = []
        # its hooks have run before, and hooks run in Codex now (another conversation's, at least)
        room.write_json(bridge.window_path(SID), {"turn_id": "turn-0", "notified": {}})
        self.seen = room.STATE / "hook-seen-codex.txt"
        self.seen.write_text("check\n", "ascii")

    def tearDown(self):
        os.environ.pop("CODEX_HOME") if self.home is None else os.environ.update(CODEX_HOME=self.home)
        super().tearDown()

    def threads(self, **more):
        """Codex's thread list, with this conversation as the app keeps one."""
        row = {"id": SID, "rollout_path": str(self.log), "source": "vscode", "originator": "Codex Desktop",
               "archived": 0, "updated_at": int(time.time()) - 100, **more}
        with_db(APP / "state_5.sqlite", "threads", [row])

    def says(self, *events):
        """The conversation's event file: ("task_started", "turn-1"), ("task_complete", "turn-1", {...})..."""
        with open(self.log, "a", encoding="utf-8") as f:
            for kind, turn, *more in events:
                f.write(json.dumps({"type": "event_msg", "payload": {
                    "type": kind, "turn_id": turn, "started_at": time.time() - 200, "completed_at": time.time() - 100, **(more[0] if more else {})}},
                    separators=(",", ":")) + "\n")

    def round(self):
        bridge.LOOKED.clear()  # as if LOST_EVERY had passed
        bridge.wake_idle(self.logs.append)

    def nothing(self, why):
        self.round()
        self.assertEqual((self.queued, self.linked, self.idle()), ([], [], None), why)


def with_db(path, table, rows):
    path.unlink(missing_ok=True)
    con = sqlite3.connect(path)
    keys = list(rows[0])
    con.execute(f"create table {table} ({', '.join(keys)})")
    con.executemany(f"insert into {table} values ({', '.join('?' * len(keys))})", [[r[k] for k in keys] for r in rows])
    con.commit()
    con.close()


class Found(Lost):
    def test_a_turn_that_ended_while_no_hook_ran_is_woken_when_mail_comes(self):
        self.says(("task_started", "turn-1"), ("task_complete", "turn-1"))
        self.nothing("no mail: nothing is looked up or written")
        self.mail()
        self.round()
        self.assertEqual((len(self.queued), self.linked), (1, [SID]))
        self.assertIn("without leaving its idle mark", self.logs[0])
        self.assertIn("woke", self.logs[-1])

    def test_a_wake_that_outlasts_the_turn_it_started(self):
        """2026-12-28: the PC was busy, queuing took 77 seconds and held the conversation's lock; the
        woken turn read, answered and ended in 72, and its Stop hook gave up on the lock."""
        real = bridge.wake_lock
        bridge.wake_lock = lambda sid, tries=50: real(sid, tries=min(tries, 2))  # not five seconds
        self.event("turn-1")
        bridge.wait(Args())
        self.says(("task_started", "turn-1"), ("task_complete", "turn-1"))
        self.mail()

        def slow(exe, sid, text):
            self.queued.append(text)
            self.says(("task_started", "turn-2"))
            room.take_inbox(SID)  # it reads its mail
            self.event("turn-2")
            bridge.wait(Args())  # its Stop hook, while the notice is still being queued
            self.says(("task_complete", "turn-2"))
        bridge.queue_notice = slow
        self.round()
        self.assertEqual((len(self.queued), self.idle()), (1, None))  # answered, and no mark left
        bridge.queue_notice = lambda exe, sid, text: self.queued.append(text)
        self.mail(MID2)
        self.round()
        self.assertEqual((len(self.queued), self.linked), (2, [SID, SID]))

    def test_a_wake_of_an_earlier_build_whose_turn_has_ended(self):
        self.says(("task_started", "turn-2"), ("task_complete", "turn-2"))
        room.write_json(bridge.window_path(SID), {"turn_id": "", "pending": True, "notified": {}})
        room.write_json(room.STATE / "woke" / f"{SID}.json", {"wakes": [{"t": 1, "via": "app", "turn": "turn-1"}]})
        self.mail()
        self.round()
        self.assertEqual(self.linked, [SID])

    def test_what_the_wake_told_is_not_said_again(self):
        self.says(("task_started", "turn-1"), ("task_complete", "turn-1"))
        self.mail()
        self.round()
        self.says(("task_started", "turn-2"), ("task_complete", "turn-2"))  # left the mail unread
        self.round()
        self.assertEqual(len(self.queued), 1)
        self.assertEqual(self.idle()["turn_id"], "turn-2")
        self.mail(MID2)
        self.round()
        self.assertEqual(len(self.queued), 2)

    def test_a_packed_event_file_is_answered_by_the_list_of_turns(self):
        self.log.with_name(self.log.name + ".zst").write_bytes(b"packed")
        turns = [{"thread_id": SID, "turn_id": "turn-old", "rollout_ordinal": 900, "status": "interrupted",
                  "error_json": None, "started_at": 100, "completed_at": 110},
                 {"thread_id": SID, "turn_id": "turn-9", "rollout_ordinal": 5, "status": "completed",
                  "error_json": None, "started_at": int(time.time()) - 200, "completed_at": int(time.time()) - 100}]
        with_db(APP / "thread_history_1.sqlite", "thread_turns", turns)
        self.assertEqual(bridge.ended_turn(SID)[0], "turn-9")  # by when it began, not by its number
        self.threads(updated_at=int(time.time()))
        self.assertIsNone(bridge.ended_turn(SID))  # the list of turns is behind the conversation
        self.threads()
        for change in ({"status": "inProgress"}, {"status": "failed"}, {"error_json": "{}"}, {"completed_at": None}):
            with_db(APP / "thread_history_1.sqlite", "thread_turns", [turns[0], {**turns[1], **change}])
            self.assertIsNone(bridge.ended_turn(SID), change)
        twin = {**turns[1], "turn_id": "turn-10", "rollout_ordinal": 6, "status": "interrupted"}
        for rows in ([*turns, twin], [turns[0], twin, turns[1]]):  # which of the two is the last?
            with_db(APP / "thread_history_1.sqlite", "thread_turns", rows)
            self.assertIsNone(bridge.ended_turn(SID), "two turns began in the same second")
        with_db(APP / "thread_history_1.sqlite", "thread_turns", turns)
        self.mail()
        self.round()
        self.assertEqual(self.linked, [SID])


class NotLost(Lost):
    def setUp(self):
        super().setUp()
        self.mail()

    def test_between_a_wake_and_its_turn_nothing_is_queued_twice(self):
        self.says(("task_started", "turn-1"), ("task_complete", "turn-1"))
        self.round()
        self.mail(MID2)
        self.round()
        self.round()
        self.assertEqual((len(self.queued), self.linked, self.idle()), (1, [SID], None))
        room.write_json(bridge.window_path(SID), {"turn_id": "", "pending": True, "notified": {}})
        self.round()  # an earlier build's wake: its own record names the turn
        self.assertEqual(len(self.queued), 1)
        (room.STATE / "woke" / f"{SID}.json").unlink()
        self.round()  # and when nothing names it, it is left alone
        self.assertEqual(len(self.queued), 1)

    def test_only_a_turn_that_ended_by_itself(self):
        self.nothing("no event file")
        self.says(("task_started", "turn-1"))
        self.nothing("running")
        self.says(("turn_aborted", "turn-1"))
        self.nothing("stopped by hand")
        self.says(("task_started", "turn-2"), ("task_complete", "turn-2", {"error": {"message": "502"}}))
        self.nothing("failed")
        self.says(("task_started", "turn-3"), ("task_complete", "turn-3", {"completed_at": time.time()}))
        self.nothing("ended just now")
        with open(self.log, "a", encoding="utf-8") as f:
            f.write('{"type":"event_msg","payload":{"type":"task_complete","turn_id":"tur')
        self.nothing("half a line")

    def test_only_where_the_hooks_are_at_work(self):
        """Never trusted: mail waits until they are, which is how setup's last step finds it out."""
        self.says(("task_started", "turn-1"), ("task_complete", "turn-1"))
        os.utime(self.seen, (time.time() - 300,) * 2)
        self.nothing("no hook has run since that turn began: they are waiting to be trusted")
        self.seen.unlink()
        self.nothing("no hook has ever run here")
        self.seen.write_text("check\n", "ascii")
        os.utime(self.seen, (time.time() - 150,) * 2)  # that turn's own steps: enough, its end was lost
        bridge.window_path(SID).unlink()
        self.nothing("none has ever run for this conversation (switched off for its project)")
        room.write_json(bridge.window_path(SID), {"turn_id": "turn-0", "notified": {}})
        self.round()
        self.assertEqual(self.linked, [SID])

    def test_a_turn_told_to_stop_is_not_woken_whatever_the_log_says(self):
        self.says(("task_started", "turn-1"), ("task_complete", "turn-1"))
        self.event("turn-1")
        bridge.interrupt(Args())
        self.nothing("the Interrupt hook wrote it down")

    def test_conversations_the_wake_link_is_not_for(self):
        self.says(("task_started", "turn-1"), ("task_complete", "turn-1"))
        for change in ({"archived": 1}, {"source": "cli"}, {"source": '{"subagent":{"thread_spawn":{}}}'},
                       {"originator": "codex_vscode"}, {"id": "another"}):
            self.threads(**change)
            self.nothing(change)
        (APP / "state_5.sqlite").write_bytes(b"not a database")
        self.nothing("the thread list cannot be read")

    def test_one_that_waits_by_itself_left_the_room_or_waking_is_off(self):
        self.says(("task_started", "turn-1"), ("task_complete", "turn-1"))
        room.waiter_alive = lambda sid: True
        self.nothing("it waits by itself")
        room.waiter_alive = self.room_saved["waiter_alive"]
        bridge.config = lambda: {"main": CHANNEL, "codex_wake": False}
        self.nothing("waking is turned off")
        bridge.config = lambda: {"main": CHANNEL}
        room.REGISTRY.write_text(json.dumps({"version": 1, "sessions": []}), "utf-8")
        self.nothing("left the room")
        room.REGISTRY.write_text("{", "utf-8")
        self.nothing("the registry cannot be read")

    def test_a_turn_that_begins_before_the_lock_is_left_alone(self):
        self.says(("task_started", "turn-1"), ("task_complete", "turn-1"))
        real = bridge.wake_lock

        def lock(sid, tries=50):
            self.says(("task_started", "turn-2"))
            return real(sid, tries)
        bridge.wake_lock = lock
        self.nothing("the owner typed something meanwhile")

    def test_a_long_log_is_not_read_in_every_round(self):
        self.says(("task_started", "turn-1"))
        looks, real = [], bridge.ended_turn
        bridge.ended_turn = lambda sid: looks.append(sid)
        try:
            bridge.wake_idle()
            bridge.wake_idle()
        finally:
            bridge.ended_turn = real
        self.assertEqual(looks, [SID])


class Settled(Lost):
    def test_an_unknown_result_whose_mail_was_read_is_settled_once(self):
        """2026-12-28: such a mark was written about in the log every round, hours on end."""
        self.says(("task_started", "turn-1"), ("task_complete", "turn-1"))
        room.write_json(room.idle_path(SID), {"side": "codex", "turn_id": "turn-1", "since": 1, "queuing": {
            "at": 1, "told": {CHANNEL: int(MID)}, "digest": "0"}})
        self.round()
        self.round()
        self.assertEqual(len(self.logs), 1)
        self.assertNotIn("queuing", self.idle())
        self.mail(MID3)
        self.round()
        self.assertEqual(self.linked, [SID])


class UnknownAndLost(Lost):
    """codex.exe timed out (the notice may be in the app's queue or not) and the idle mark, which said
    so, is gone: a step of the turn that ran meanwhile took it, and that turn's end left none."""

    def setUp(self):
        super().setUp()
        bridge.app_queue_has = self.saved["app_queue_has"]  # the real one, on the file made here
        self.in_queue()
        self.says(("task_started", "turn-1"), ("task_complete", "turn-1"))
        self.mail()

    def in_queue(self, *texts):
        with_db(APP / "queue_1.sqlite", "queued_items", [
            {"thread_id": SID if text else "another", "created_at_ms": int(time.time() * 1000),
             "payload_json": json.dumps({"message": text})} for text in texts or [""]])

    def times_out(self, reads=False, arrives=True):
        """The round in which it happens: queued once, no mark left."""
        def slow(exe, sid, text):
            self.queued.append(text)
            if arrives:
                self.in_queue(text)
            self.says(("task_started", "turn-2"))
            self.event("turn-2")
            bridge.check(Args())  # a step of the turn that runs meanwhile
            if reads:
                room.take_inbox(SID)
            self.says(("task_complete", "turn-2"))
            raise bridge.QueueUnknown("codex queue TimeoutExpired")
        bridge.queue_notice = slow
        self.round()
        bridge.queue_notice = lambda exe, sid, text: self.queued.append(text)
        self.assertEqual((len(self.queued), self.linked, self.idle()), (1, [], None))

    def attempt(self):
        return room.read_json(bridge.window_path(SID), {}).get("queuing")

    def later(self, seconds=150):
        """As if so many seconds had passed (more than SETTLE_SECONDS), wherever the attempt is written."""
        for path in (bridge.window_path(SID), room.idle_path(SID)):
            note = room.read_json(path, {})
            if "queuing" in note:
                room.write_json(path, {**note, "queuing": {**note["queuing"], "at": time.time() - seconds}})

    def test_a_notice_waiting_in_the_app_queue_is_not_queued_a_second_time(self):
        self.times_out()
        self.round()
        self.assertEqual((len(self.queued), self.linked), (1, [SID]))
        self.assertIsNone(self.attempt())
        window = room.read_json(bridge.window_path(SID), {})
        self.assertEqual((window["pending"], window["after"], window["notified"][CHANNEL]), (True, "turn-2", int(MID)))
        [woke] = room.read_json(room.STATE / "woke" / f"{SID}.json", {})["wakes"]
        self.assertEqual(woke["ids"], [f"{CHANNEL}:{MID}"])

    def test_losing_the_mark_twice_does_not_lose_the_attempt(self):
        self.times_out(arrives=False)
        self.round()  # not in the app's queue, but it may be on its way
        self.assertIn("queuing", self.idle())
        self.says(("task_started", "turn-3"))
        self.event("turn-3")
        bridge.check(Args())
        self.says(("task_complete", "turn-3"))
        self.assertIsNone(self.idle())
        self.in_queue(self.queued[0])
        self.round()
        self.assertEqual((len(self.queued), self.linked), (1, [SID]))

    def test_one_that_never_arrived_is_queued_again_once_that_is_settled(self):
        self.times_out(arrives=False)
        self.round()
        self.assertEqual((len(self.queued), self.linked), (1, []))
        self.later()
        self.round()
        self.assertEqual((len(self.queued), self.linked), (2, [SID]))
        self.assertIsNone(self.attempt())

    def test_a_queue_that_cannot_be_read_for_a_moment_is_not_an_empty_one(self):
        self.times_out()
        self.later()
        db = sqlite3.connect(APP / "queue_1.sqlite", isolation_level=None)
        db.execute("pragma locking_mode = exclusive")
        db.execute("begin exclusive")
        connect = sqlite3.connect
        sqlite3.connect = lambda *a, **k: connect(*a, **{**k, "timeout": 0.05})
        try:
            self.assertIsNone(bridge.app_queue_has(SID, "0", 0))
            self.round()
        finally:
            sqlite3.connect = connect
            db.close()
        self.assertEqual((len(self.queued), self.linked), (1, []))  # not known: looked at again later
        self.round()
        self.assertEqual((len(self.queued), self.linked), (1, [SID]))  # it was there all along

    def never_known(self):
        """Every try times out, no turn begins, and the app's queue cannot be read."""
        def lost(exe, sid, text):
            self.queued.append(text)
            raise bridge.QueueUnknown("codex queue TimeoutExpired")
        bridge.queue_notice, bridge.app_queue_has = lost, lambda sid, digest, since: None
        self.round()
        counts = [len(self.queued)]
        for seconds in (121, 599, 601, 601, 601, 90000):
            self.later(seconds)
            self.round()
            counts.append(len(self.queued))
        self.assertEqual(counts, [1, 1, 1, 2, 2, 2, 2])
        self.assertEqual(len([x for x in self.logs if "not known whether" in x]), 1, self.logs)

    def test_the_same_mail_is_queued_twice_at_the_most_when_nothing_can_be_known(self):
        self.never_known()
        bridge.app_queue_has = lambda sid, digest, since: True  # it can be read again: it was there
        self.round()
        self.assertEqual((len(self.queued), self.linked), (2, [SID]))

    def test_new_mail_does_not_wait_for_what_cannot_be_known(self):
        self.never_known()
        self.mail(MID2)
        self.later(100)
        self.round()
        self.assertEqual(len(self.queued), 2)  # as always, a notice gets its two minutes
        self.later(121)
        self.round()
        self.assertEqual(len(self.queued), 3)
        self.later(601)
        self.round()
        self.later(601)
        self.round()
        self.assertEqual(len(self.queued), 4)  # the new mail has its own second try

    def test_mail_read_after_all_ends_it(self):
        self.never_known()
        room.take_inbox(SID)
        self.later(601)
        self.round()
        self.assertEqual(len(self.queued), 2)
        self.assertNotIn("queuing", self.idle())
        self.assertIsNone(self.attempt())

    def test_mail_that_was_read_leaves_nothing_to_settle(self):
        """The next message makes a notice of the very same words, and is told at once."""
        self.times_out(reads=True, arrives=False)
        self.mail(MID2)
        self.round()
        self.assertEqual((len(self.queued), self.linked), (2, [SID]))
        self.assertEqual(self.queued[0], self.queued[1])
        self.assertIsNone(self.attempt())

    def test_a_refusal_and_the_end_of_a_turn_settle_it(self):
        def refused(exe, sid, text):
            raise bridge.QueueRefused("codex queue 1: no such thread")
        self.times_out(arrives=False)
        self.assertIsNotNone(self.attempt())
        self.round()
        self.later()
        bridge.queue_notice = refused
        self.round()
        self.assertIsNone(self.attempt())
        self.assertNotIn("queuing", self.idle())
        room.write_json(bridge.window_path(SID), {"turn_id": "turn-2", "notified": {}, "queuing": {
            "at": 1, "told": {CHANNEL: int(MID)}, "digest": "0", "ids": []}})
        self.event("turn-3")
        bridge.wait(Args())  # it says the mail itself
        self.assertIsNone(self.attempt())


class NotAnyMore(Lost):
    """The mark is there, but what happened since speaks against waking: neither queued nor opened."""

    def setUp(self):
        super().setUp()
        self.says(("task_started", "turn-1"), ("task_complete", "turn-1"))
        self.mail()
        self.queue = bridge.queue_notice

    def events(self):
        yield "archived", lambda: self.threads(archived=1)
        yield "waiting", lambda: setattr(room, "waiter_alive", lambda sid: True)
        yield "stopped", lambda: self.says(("task_started", "turn-2"), ("turn_aborted", "turn-2"))

    def each(self, check):
        """Every one of them from the same beginning: check(name, what makes it happen)."""
        for name, happens in self.events():
            with self.subTest(name):
                self.tearDown()
                self.setUp()
                check(name, happens)

    def test_before_a_failed_attempt_is_tried_again(self):
        def refused(exe, sid, text):
            raise bridge.QueueRefused("codex queue 1: not now")

        def check(name, happens):
            bridge.queue_notice = refused
            self.round()
            room.write_json(room.idle_path(SID), {**self.idle(), "retry_after": 0})
            bridge.queue_notice = self.queue
            happens()
            self.round()
            self.round()
            self.assertEqual((self.queued, self.linked), ([], []))
            self.assertEqual(self.idle() is None, name == "stopped")  # as after the Interrupt hook
            self.assertEqual(len([x for x in self.logs if bridge.HELD_WORDS[name] in x]), 1, self.logs)
        self.each(check)

    def test_a_turn_that_failed_since_leaves_an_existing_mark_good(self):
        """No network or no quota for one turn: the next message wakes it, as before this build."""
        room.write_json(bridge.window_path(SID), {"turn_id": "turn-1", "notified": {}})
        room.write_json(room.idle_path(SID), {"side": "codex", "turn_id": "turn-1", "since": 1})
        self.says(("task_started", "turn-2"), ("task_complete", "turn-2", {"error": {"message": "502"}}))
        self.round()
        self.assertEqual((len(self.queued), self.linked), (1, [SID]))

    def test_between_finding_the_mark_and_taking_its_turn(self):
        real = bridge.wake_lock

        def check(name, happens):
            def lock(sid, tries=50):
                if self.idle():
                    happens()
                return real(sid, tries)
            bridge.wake_lock = lock
            self.round()
            self.assertEqual((self.queued, self.linked), ([], []))
        self.each(check)

    def test_while_another_copy_of_codex_is_looked_for(self):
        def check(name, happens):
            def gone(exe, sid, text):
                self.queued.append(exe)
                raise bridge.QueueRefused("codex queue did not start: OSError: gone")

            def look(log=None, force=False):
                if force:  # the first copy did not start
                    happens()
                return "another codex.exe" if force else "codex.exe"
            bridge.queue_notice, bridge.check_app = gone, look
            self.round()
            self.assertEqual((len(self.queued), self.linked), (1, []))
            self.assertEqual(self.idle() is None, name == "stopped")
            self.assertNotIn("queuing", self.idle() or {})
        self.each(check)

    def test_while_the_notice_is_being_queued(self):
        def check(name, happens):
            def slow(exe, sid, text):
                self.queued.append(text)
                happens()
            bridge.queue_notice = slow
            self.round()
            self.round()
            self.assertEqual((len(self.queued), self.linked), (1, []))
            self.assertEqual(room.read_json(bridge.window_path(SID), {})["notified"][CHANNEL], int(MID))
        self.each(check)

    def test_before_the_link_is_tried_again_and_after_it_is_over(self):
        def no_link(sid):
            raise OSError("no handler for the link")
        bridge.wake_link = no_link
        self.round()
        room.write_json(room.idle_path(SID), {**self.idle(), "retry_after": 0})
        bridge.wake_link = lambda sid: self.linked.append(sid)
        self.threads(archived=1)
        self.round()
        self.assertEqual((len(self.queued), self.linked), (1, []))
        self.threads()  # out of the archive: only the link is left
        self.round()
        self.assertEqual((len(self.queued), self.linked), (1, [SID]))

    def test_a_turn_after_the_stopped_one_makes_it_wakeable_again(self):
        self.says(("task_started", "turn-2"))
        room.write_json(room.idle_path(SID), {"side": "codex", "turn_id": "turn-1", "since": 1})
        self.says(("turn_aborted", "turn-2"))
        self.nothing("stopped by hand, and its Interrupt hook did not run")
        self.says(("task_started", "turn-3"), ("task_complete", "turn-3"))
        self.round()
        self.assertEqual((len(self.queued), self.linked), (1, [SID]))

    def test_when_the_records_do_not_say_a_mark_is_enough(self):
        """As before build 117: only what is plain holds a wake back."""
        now = int(time.time())
        row = {"thread_id": SID, "turn_id": "turn-1", "rollout_ordinal": 1, "status": "interrupted",
               "error_json": None, "started_at": now - 200, "completed_at": now - 100}

        def packed():
            self.log.rename(self.log.with_name(self.log.name + ".zst"))
            with_db(APP / "thread_history_1.sqlite", "thread_turns", [row])
        for name, unknown in (("no event file", lambda: self.log.unlink()),
                              ("no thread list", lambda: (APP / "state_5.sqlite").unlink()),
                              ("another program's", lambda: self.threads(source="cli")),
                              ("a packed file, whose list of turns is often behind", packed)):
            with self.subTest(name):
                self.tearDown()
                self.setUp()
                room.write_json(room.idle_path(SID), {"side": "codex", "turn_id": "turn-1", "since": 1})
                unknown()
                self.round()
                self.assertEqual((len(self.queued), self.linked), (1, [SID]))


if __name__ == "__main__":
    unittest.main()
