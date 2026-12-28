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


if __name__ == "__main__":
    unittest.main()
