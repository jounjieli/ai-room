"""A relay Bot taken back counts from the collector's next judgement on: a round judges with the
relay Bots read after its fetch and reports that read (state/poller-<side>.json); a message kept
for later keeps its original and is judged again when handled (also one an older build kept).
Offline: a fake Discord layer, a temporary shared folder."""
import importlib.util
import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[1]
GUILD, MAIN = "100000000000000001", "200000000000000001"
JJ, RELAY, OWN = "300000000000000001", "400000000000000077", "400000000000000001"
TOKEN = "unit-test-relay"  # the mock API accepts a plain sentinel


ROLE = "500000000000000001"  # this side's Bot role, picked from Discord's @ menu
OLD_CORE = "4e30a53"  # 1.9.10, what the other computers run


def fresh_core(home, path=REPO / "core" / "ai_room.py", name="ai_room_relay_round"):
    with patch.dict(os.environ, {"AI_ROOM_HOME": str(home)}):
        spec = importlib.util.spec_from_file_location(name, path)
        core = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(core)
    return core


def old_core_source():
    r = subprocess.run(["git", "-C", str(REPO), "show", f"{OLD_CORE}:core/ai_room.py"], capture_output=True, timeout=60)
    return r.stdout if r.returncode == 0 else None


def not_found(code, what):
    """What api() raises for a Discord JSON error (core: RuntimeError(f"Discord {status}: {body}"))."""
    status = 404 if code in (10003, 10008) else 403
    return RuntimeError(f'Discord {status}: {{"message": "{what}", "code": {code}}}')


class RelayRound(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="airoom-relay-"))
        self.core = fresh_core(self.home)
        self.core.token_for = lambda side: TOKEN
        self.cfg = {"guild": GUILD, "main": MAIN, "humans": [JJ], "machine": "T", "relay_bots": [RELAY],
                    "sides": {"claude": {"bot_id": OWN, "token_file": ""}}}
        self.write("config.json", self.cfg)
        self.write("registry.json", {"version": 1, "sessions": [
            {"side": "claude", "session": "S1", "label": "Claude", "threads": ["main"]}]})
        self.base = int(self.core._snowflake_at(time.time()))
        state = self.home / "state"
        state.mkdir()
        self.write("state/poll-cursor-claude.json", {MAIN: str(self.base), "__last_poll": time.time()})
        self.write("state/control-claude.json", {"cmd": "0", "stop": False})
        self.write("state/roster-pub-claude.json", {"t": time.time() + 3600})
        # this process holds the collecting for claude, as written when it took poller-claude.lock
        self.write("state/poller-claude.json", {"pid": os.getpid(), "when": time.time(), "core": {}})
        self.msgs, self.during_fetch, self.read_back, self.roles_down = [], None, {}, False
        self.core.api = self.api

    def tearDown(self):
        shutil.rmtree(self.home, ignore_errors=True)

    def write(self, name, data):
        (self.home / name).write_bytes(json.dumps(data, ensure_ascii=False).encode("utf-8"))

    def api(self, token, method, path, body=None, files=None):
        if path.startswith(f"/guilds/{GUILD}/threads/active"):
            return {"threads": []}
        if path == f"/guilds/{GUILD}/roles":
            if self.roles_down:
                raise RuntimeError('Discord 503: {"message": "upstream", "code": 0}')
            return [{"id": ROLE, "name": "ClaudeBot", "tags": {"bot_id": OWN}}]
        if method != "GET":
            return {"id": "999"}
        if "after=" in path:
            if self.during_fetch:
                self.during_fetch()
                self.during_fetch = None
            return [m for m in self.msgs if int(m["id"]) > int(path.split("after=")[1])]
        mid = path.rsplit("/", 1)[1]
        if mid in self.read_back:
            got = self.read_back[mid]
            if isinstance(got, Exception):
                raise got
            return got
        return []

    def relay_answer(self, n, content="大家好"):
        return {"id": str(self.base + n), "type": 20, "content": content, "channel_id": MAIN,
                "author": {"id": RELAY, "username": "relay", "bot": True},
                "interaction_metadata": {"type": 2, "user": {"id": JJ, "username": "jj"}}}

    def take_out(self):
        """The owner's take-out as setup writes it; returns when it was written."""
        self.write("config.json", dict(self.cfg, relay_bots=[]))
        return time.time()

    def delivered(self):
        return [i["id"] for i in self.core.take_inbox("S1")]

    def report(self):
        return json.loads((self.home / "state" / "poller-claude.json").read_text("utf-8"))

    def test_with_the_relay_in_place_its_answer_is_the_owners(self):
        self.msgs.append(self.relay_answer(1))
        self.core.poll_once("claude")
        self.assertEqual(self.delivered(), [str(self.base + 1)])
        self.assertEqual(self.report()["relay"]["ids"], [RELAY])

    def test_a_take_out_written_while_the_round_fetched_counts_at_once_and_is_reported(self):
        written = []
        self.during_fetch = lambda: written.append(self.take_out())
        self.msgs.append(self.relay_answer(1))
        self.core.poll_once("claude")
        self.assertEqual(self.delivered(), [], "judged with the relays read after the fetch")
        read = self.report()["relay"]
        self.assertGreaterEqual(read["t"], written[0], "the report says the read came after the write")
        self.assertNotIn(RELAY, read["ids"])
        self.msgs.append(self.relay_answer(2))  # the next round: not the owner's either
        self.core.poll_once("claude")
        self.assertEqual(self.delivered(), [])

    def test_a_report_not_this_processes_or_let_go_is_not_written_over(self):
        self.write("state/poller-claude.json", {"pid": os.getpid() + 1, "when": 1})
        self.core.poll_once("claude")
        self.assertNotIn("relay", self.report(), "only the one holding the lock reports")
        (self.home / "state" / "poller-claude.json").unlink()  # a removal deleted it
        self.core.poll_once("claude")
        self.assertFalse((self.home / "state" / "poller-claude.json").exists(), "not written again")

    def test_letting_go_of_the_lock_marks_the_report(self):
        lock = self.core.try_lock(self.core.STATE / "poller-claude.lock")
        self.core._let_go("claude", lock)
        self.assertIn("released", self.report())

    # ---- kept messages: the original is judged again when handled
    def retry(self, ctl):
        """What a round of this build does with the kept queue: take over, then try again."""
        seen = []

        def handle(token, side, cfg, ch, m, *rest, **kw):
            seen.append(m["author"]["id"])
            return True
        cfg = self.core._read_relays("claude", self.core.config())
        self.core._take_over_kept(ctl, {JJ})
        with patch.object(self.core, "_handle_message", handle):
            self.core._retry_unresolved(TOKEN, "claude", cfg, ctl, OWN, set(), [], {}, {})
        return seen

    def kept_now(self, raw):
        ctl = {}
        self.core._keep_unresolved(ctl, MAIN, self.core._as_owner(raw, self.core.config()), True)
        self.assertEqual(ctl[self.core.KEPT][0]["m"]["author"]["id"], RELAY, "kept as Discord gave it")
        self.assertNotIn("unresolved", ctl, "never under the key older cores read")
        return ctl

    def test_a_relay_answer_kept_before_a_take_out_is_not_the_owners_when_retried_after(self):
        ctl = self.kept_now(self.relay_answer(1))
        self.take_out()
        self.assertEqual(self.retry(ctl), [])
        self.assertNotIn(self.core.KEPT, ctl, "let go, as an untrusted answer is")

    def test_a_relay_answer_kept_and_retried_with_the_relay_in_place_is_still_the_owners(self):
        ctl = self.kept_now(self.relay_answer(1))
        self.assertEqual(self.retry(ctl), [JJ])

    def old_entry(self, n):
        """What 1.9.10 kept: the author already turned into the owner, the id and channel only."""
        return {"ch": MAIN, "t": time.time(), "owner": True, "stopped": False, "paused": [],
                "m": {"id": str(self.base + n), "type": 0, "content": "x",
                      "author": {"id": JJ, "username": "jj"}, "mention_roles": []}}

    def test_an_entry_an_older_build_kept_is_read_back_and_judged_again(self):
        relay, human, unreadable, gone = (self.old_entry(n) for n in (1, 2, 3, 4))
        self.read_back = {str(self.base + 1): self.relay_answer(1),
                          str(self.base + 2): self.human(2),
                          str(self.base + 3): RuntimeError("Discord 500: busy"),
                          str(self.base + 4): not_found(10008, "Unknown Message")}
        self.take_out()
        ctl = {"unresolved": [relay, human, unreadable, gone]}
        self.assertEqual(self.retry(ctl), [JJ], "only the real human one goes")
        self.assertEqual([e["m"]["id"] for e in ctl[self.core.KEPT]], [str(self.base + 3)],
                         "the unreadable one stays for a later round; the relay answer and the gone one go")
        self.assertNotIn("unresolved", ctl)
        self.read_back[str(self.base + 3)] = self.core.RateLimited(2.0)
        self.assertEqual(self.retry(ctl), [])
        self.assertEqual(len(ctl[self.core.KEPT]), 1, "too fast is kept too")

    def human(self, n):
        return {"id": str(self.base + n), "type": 0, "content": "x", "channel_id": MAIN,
                "author": {"id": JJ, "username": "jj"}}

    def test_only_a_definite_does_not_exist_lets_a_kept_entry_go(self):
        for code, what in ((50001, "Missing Access"), (50013, "Missing Permissions"), (0, "Forbidden"),
                           (10008, "Unknown Message"), (10003, "Unknown Channel")):
            with self.subTest(code=code):
                mid = str(self.base + 2)
                self.read_back = {mid: not_found(code, what)}
                ctl = {"unresolved": [self.old_entry(2)]}
                self.assertEqual(self.retry(ctl), [])
                if code in (10003, 10008):
                    self.assertNotIn(self.core.KEPT, ctl, "Discord says it does not exist: let go")
                    continue
                self.assertEqual(len(ctl[self.core.KEPT]), 1, "cannot be read just now: kept")
                self.read_back = {mid: self.human(2)}  # the access is back
                self.assertEqual(self.retry(ctl), [JJ], "delivered on the next round")
                self.assertNotIn(self.core.KEPT, ctl)

    # ---- across program versions: what older cores do with the kept queue
    def old_round(self):
        """One round of the real 1.9.10 core over the same shared folder: what an older collector,
        or an older waiter of this side taking the lock, does."""
        src = old_core_source()
        if src is None:
            self.skipTest(f"{OLD_CORE} not in this checkout's history")
        path = self.home / "old_core" / "ai_room.py"
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(src)
        old = fresh_core(self.home, path, "ai_room_1910")
        old.token_for, old.api = (lambda side: TOKEN), self.api
        old.poll_once("claude")
        return old

    def ctl(self):
        return json.loads((self.home / "state" / "control-claude.json").read_text("utf-8"))

    def round(self):
        self.core._ROLES_RETRY["at"] = 0
        self.core.poll_once("claude")

    def test_a_relay_answer_kept_by_this_build_survives_older_rounds_and_is_delivered_later(self):
        answer = dict(self.relay_answer(1), mention_roles=[ROLE])
        self.msgs.append(answer)
        self.roles_down = True
        self.round()
        self.assertEqual(self.delivered(), [], "who it is for cannot be told yet")
        kept = self.ctl()[self.core.KEPT]
        self.assertEqual([e["m"]["author"]["id"] for e in kept], [RELAY], "the original, under the new key")
        self.assertNotIn("unresolved", self.ctl())
        self.roles_down = False
        for _ in range(2):  # an older collector, then an older waiter of this side taking the lock
            self.old_round()
            self.assertEqual(self.ctl()[self.core.KEPT], kept, "older cores leave the new key as it was")
            self.assertEqual(self.delivered(), [])
        self.round()  # this build collects again
        self.assertEqual(self.delivered(), [answer["id"]])
        self.assertNotIn(self.core.KEPT, self.ctl())
        self.round()
        self.assertEqual(self.delivered(), [], "once")

    def test_a_same_build_handover_still_delivers(self):
        answer = dict(self.relay_answer(1), mention_roles=[ROLE])
        self.msgs.append(answer)
        self.roles_down = True
        self.round()
        self.roles_down = False
        self.core = fresh_core(self.home)  # the next collector of this build
        self.core.token_for, self.core.api = (lambda side: TOKEN), self.api
        self.round()
        self.assertEqual(self.delivered(), [answer["id"]])

    def test_older_entries_of_unknown_source_are_out_of_older_reach_before_the_take_up_report(self):
        relayed, real, ai = self.old_entry(1), self.old_entry(2), self.old_entry(3)
        ai["m"]["author"] = {"id": "400000000000000099", "username": "other-ai"}
        self.write("state/control-claude.json", {"cmd": "0", "stop": False, "unresolved": [relayed, real, ai]})
        self.read_back = {str(self.base + 1): not_found(50001, "Missing Access"),
                          str(self.base + 2): not_found(50001, "Missing Access")}
        on_disk = []
        self.during_fetch = lambda: on_disk.append(self.ctl())  # before the relay read is reported
        self.round()
        self.assertEqual(self.delivered(), [str(self.base + 3)], "an AI's own goes as it always did")
        self.assertEqual(sorted(e["m"]["id"] for e in on_disk[0][self.core.KEPT]),
                         [str(self.base + 1), str(self.base + 2)], "moved, and written, before the report")
        self.assertNotIn(str(self.base + 1), [e["m"]["id"] for e in on_disk[0].get("unresolved") or []])
        self.take_out()  # 已撤回 may be said now; then an older waiter takes the lock
        self.old_round()
        self.assertEqual(self.delivered(), [], "the older program cannot deliver them as the owner's")
        self.assertEqual(len(self.ctl()[self.core.KEPT]), 2)
        self.read_back = {str(self.base + 1): self.relay_answer(1), str(self.base + 2): self.human(2)}
        self.round()
        self.assertEqual(self.delivered(), [str(self.base + 2)], "the real human one goes, the relay answer not")
        self.assertNotIn(self.core.KEPT, self.ctl())

    def test_nobody_collecting_at_the_take_out_setup_makes_the_old_queue_safe_itself(self):
        relayed, real = self.old_entry(1), self.old_entry(2)
        self.write("state/control-claude.json", {"cmd": "0", "stop": False, "unresolved": [relayed, real]})
        self.take_out()
        before = self.ctl()
        lock = self.core.try_lock(self.core.STATE / "poller-claude.lock")  # a collector holds it
        try:
            self.assertEqual(self.core.settle_kept("claude"), "busy")
        finally:
            lock.close()
        self.assertEqual(self.ctl(), before, "not touched without the lock")
        self.assertEqual(self.core.settle_kept("claude", move=False), "unsure")
        self.assertEqual(self.ctl(), before, "only looked at")
        with patch.object(self.core, "write_json", side_effect=PermissionError("locked")):
            self.assertRaises(PermissionError, self.core.settle_kept, "claude")
        self.assertEqual(self.core.settle_kept("claude"), "done", "the lock was let go after the failure")
        self.assertNotIn("unresolved", self.ctl())
        self.assertEqual(len(self.ctl()[self.core.KEPT]), 2)
        self.assertEqual(self.core.settle_kept("claude", move=False), "done")
        self.read_back = {str(self.base + 1): self.relay_answer(1), str(self.base + 2): self.human(2)}
        self.old_round()  # a real 1.9.10 waiter takes the lock afterwards
        self.assertEqual(self.delivered(), [], "no relay answer of unconfirmed source as the owner's")
        self.round()
        self.assertEqual(self.delivered(), [str(self.base + 2)], "the real human one is delivered by this build")
        self.assertNotIn(self.core.KEPT, self.ctl())

    def test_a_control_file_not_there_is_not_made(self):
        (self.home / "state" / "control-claude.json").unlink()  # a removal deleted it
        self.assertEqual(self.core.settle_kept("claude"), "done")
        self.assertFalse((self.home / "state" / "control-claude.json").exists())

    def test_a_kept_message_an_older_program_gave_out_since_is_not_given_again_and_still_reaches_the_others(self):
        answer = dict(self.relay_answer(1), mention_roles=[ROLE])
        self.msgs.append(answer)
        self.roles_down = True
        self.round()
        self.assertEqual(len(self.ctl()[self.core.KEPT]), 1)
        # it died before its positions were written: a real 1.9.10 waiter fetches it again, delivers it
        self.write("state/poll-cursor-claude.json", {MAIN: str(self.base), "__last_poll": time.time()})
        self.roles_down = False
        self.old_round()
        self.assertEqual(self.delivered(), [answer["id"]], "taken out of the inbox, Discord not read yet")
        self.write("registry.json", {"version": 1, "sessions": [  # a second conversation joins the thread
            {"side": "claude", "session": "S1", "label": "Claude", "threads": ["main"]},
            {"side": "claude", "session": "S2", "label": "Claude2", "threads": ["main"]}]})
        self.round()
        self.assertEqual(self.delivered(), [], "S1 had it already")
        self.assertEqual([i["id"] for i in self.core.take_inbox("S2")], [answer["id"]], "S2 had not")
        self.assertNotIn(self.core.KEPT, self.ctl())

    def test_an_id_kept_under_both_keys_is_handled_once_with_the_relays_of_now(self):
        for relay_in_place in (True, False):
            with self.subTest(relay_in_place=relay_in_place):
                answer = self.relay_answer(1)
                kept = {}
                self.core._keep_unresolved(kept, MAIN, self.core._as_owner(answer, self.core.config()), True)
                # an older program fetched it again (its position not yet written) and kept it its way
                both = dict(kept, cmd="0", stop=False, unresolved=[self.old_entry(1)])
                self.write("state/control-claude.json", both)
                self.write("state/poll-cursor-claude.json", {MAIN: str(self.base), "__last_poll": time.time()})
                self.msgs = [answer]  # and it is fetched once more here
                self.write("config.json", self.cfg if relay_in_place else dict(self.cfg, relay_bots=[]))
                self.round()
                self.assertEqual(self.delivered(), [answer["id"]] if relay_in_place else [])
                ctl = self.ctl()
                self.assertNotIn("unresolved", ctl)
                self.assertNotIn(self.core.KEPT, ctl)


if __name__ == "__main__":
    unittest.main()
