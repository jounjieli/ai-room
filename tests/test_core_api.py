"""The core (core/ai_room.py) is shared by both sides and replaced by whichever side has the newer
one. The Codex program and the manager of the other side may be older, so what they use of the
core only grows: a name in the list below stays, and keeps doing what it did.

- A program here starts using a new name: add it to the list of the current CORE_API.
- A name is removed or changes what it takes or returns: raise CORE_API in core/ai_room.py and start
  a new list; the plugins then hold the swap until the other side can use it.

The Codex program also replaces some core functions on the module (it binds the room to its own
Discord connection); those only work while the core still calls them by these names.

    python -m unittest tests.test_core_api -v
"""
import ast
import importlib.util
import io
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

REPO = Path(__file__).resolve().parent.parent
# Shaped like a real bot token (bot ID in base64, a time part, an HMAC part), so a leak scan means something.
FAKE_TOKEN = "MTQwMDAwMDAwMDAwMDAwMDAy" + ".GhT3xR." + "w2Kd9bLmZr4TnWy7KpXe2sJcAo9uHf1iNg6DvBtQ"
OTHER_TOKEN = "MTQwMDAwMDAwMDAwMDAwMDAz" + ".GhT3xS." + "e5Rt1bLmZr4TnWy7KpXe2sJcAo9uHf1iNg6DvBtZ"

API = {
    1: {
        "ALL", "CONFIG", "FILES", "Gateway", "Host", "MAIN", "REGISTRY", "ROOT", "RateLimited", "STATE", "UA", "WAKE",
        "__file__", "_check_label", "_guild_roles", "_list", "_msg_time", "added_bots",
        "api", "check_channel", "codex_app_candidates", "cmd_join_room", "cmd_leave_room", "cmd_read", "cmd_roster", "cmd_serve",
        "cmd_sync", "cmd_threads", "cmd_wait", "cmd_who", "collector_log", "config", "find", "idle_path",
        "inbox_gate", "inbox_path", "load", "loaded_core", "lookup", "message_files", "plugin_check", "poke", "poll_once", "read_event",
        "read_json", "read_token_file", "receiver_alive", "registry_now", "resolve_channel", "serve", "settle_kept", "side_removed",
        "summary", "sync_roles", "take_inbox", "token_for", "try_lock", "unjoined_lines", "waiter_alive", "write_json",
    },
}
USERS = ("codex/ai_room_codex.py", "manager/ai_room_manager.py")  # both import the core as `room`
REPLACED = {"config", "token_for", "check_channel", "api", "poll_once", "read_event", "write_json", "Host",
            "take_inbox", "summary", "sync_roles"}  # assigned onto the module by codex/ai_room_codex.py


def used(path, alias="room"):
    tree = ast.parse((REPO / path).read_text("utf-8"))
    return {n.attr for n in ast.walk(tree)
            if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == alias}


def core_constant(name):
    for node in ast.parse((REPO / "core" / "ai_room.py").read_text("utf-8")).body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == name for t in node.targets):
            return ast.literal_eval(node.value)
    raise AssertionError(f"{name} is not in core/ai_room.py")


class CoreApi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ["AI_ROOM_HOME"] = tempfile.mkdtemp(prefix="airoom-api-")
        sys.path.insert(0, str(REPO / "core"))
        import ai_room
        cls.core = ai_room

    def test_there_is_a_list_for_the_current_api(self):
        self.assertIn(core_constant("CORE_API"), API, "CORE_API was raised: write the new list here")

    def test_every_listed_name_is_still_in_the_core(self):
        missing = sorted(n for n in API[core_constant("CORE_API")] if not hasattr(self.core, n))
        self.assertEqual(missing, [], "removed from the core: older Codex programs or managers break")

    def test_programs_use_only_listed_names(self):
        for path in USERS:
            extra = sorted(used(path) - API[core_constant("CORE_API")])
            self.assertEqual(extra, [], f"{path} uses names not on the list: add them (they then stay)")

    def test_replaced_names_are_still_called_by_the_core(self):
        tree = ast.parse((REPO / "core" / "ai_room.py").read_text("utf-8"))
        called = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)}
        self.assertEqual(sorted(REPLACED - called), [], "the Codex program's replacement would no longer be used")
        replaced = set()
        for node in ast.walk(ast.parse((REPO / "codex" / "ai_room_codex.py").read_text("utf-8"))):
            if isinstance(node, ast.Assign):
                for t in node.targets:
                    if isinstance(t, ast.Attribute) and isinstance(t.value, ast.Name) and t.value.id == "room":
                        replaced.add(t.attr)
        self.assertEqual(sorted(replaced - REPLACED), [], "the Codex program replaces more: list it in REPLACED")


def fresh_core(home):
    """A copy of the core of its own, with its shared folder at `home`."""
    with patch.dict(os.environ, {"AI_ROOM_HOME": str(home)}):
        spec = importlib.util.spec_from_file_location("ai_room_fresh", REPO / "core" / "ai_room.py")
        core = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(core)
    return core


class SidesFile(unittest.TestCase):
    """sides.json (written by setup) is read under config.json's sides; the owner's entry wins whole."""

    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="airoom-sides-"))
        self.core = fresh_core(self.home)

    def tearDown(self):
        shutil.rmtree(self.home, ignore_errors=True)

    def write(self, name, data):
        (self.home / name).write_bytes((data if isinstance(data, str) else json.dumps(data)).encode("utf-8"))

    def test_the_owners_entry_wins_and_setups_fill_in(self):
        self.write("config.json", {"guild": "1", "allow": ["5"],
                                   "sides": {"claude": {"bot_id": "100000000000000001", "token_file": ""}}})
        self.write("sides.json", {"sides": {"claude": {"bot_id": "100000000000000009", "token_file": "x.dpapi"},
                                            "codex": {"bot_id": "100000000000000002"}}})
        sides = self.core.config()["sides"]
        self.assertEqual(sides["claude"], {"bot_id": "100000000000000001", "token_file": ""}, "his, whole")
        self.assertEqual(sides["codex"], {"bot_id": "100000000000000002"})
        self.assertEqual(self.core.config()["allow"], ["5"], "sides.json does not let anyone in")
        on_disk = json.loads((self.home / "config.json").read_text("utf-8"))
        self.assertNotIn("codex", on_disk["sides"], "config.json is never written")

    def test_without_config_or_its_sides_setups_are_used(self):
        self.write("sides.json", {"sides": {"claude": {"bot_id": "100000000000000003"}}})
        self.assertEqual(self.core.config()["sides"], {"claude": {"bot_id": "100000000000000003"}})
        self.write("config.json", {"guild": "1"})
        self.assertEqual(self.core.config()["sides"]["claude"]["bot_id"], "100000000000000003")

    def test_a_damaged_sides_file_changes_nothing(self):
        own = {"guild": "1", "sides": {"claude": {"bot_id": "100000000000000001"}}}
        self.write("config.json", own)
        for junk in ("{not json", "[]", json.dumps({"sides": []}), json.dumps({"sides": {"codex": "x"}})):
            with self.subTest(junk=junk):
                self.write("sides.json", junk)
                self.assertEqual(self.core.config(), own)

    # revoked_relays() (relay-revoked.json) never left the plugin branch, so it was taken out, not kept.
    def test_relay_bots_are_config_json_and_allow_json_only(self):
        self.write("config.json", {"guild": "1", "relay_bots": ["100000000000000001", "100000000000000002"]})
        self.write("allow.json", {"bots": {"claude": "100000000000000004"}, "relay": ["claude"]})
        want = ["100000000000000001", "100000000000000002", "100000000000000004"]
        self.assertEqual(self.core.config()["relay_bots"], want)
        for stray in ("{not json", json.dumps({"ids": {"100000000000000001": {"state": "revoked"},
                                                        "100000000000000004": {"state": "suspended"}}})):
            with self.subTest(stray=stray):
                self.write("relay-revoked.json", stray)
                self.assertEqual(self.core.config()["relay_bots"], want, "a stray relay-revoked.json is ignored")

    def test_token_from_the_side_setup_wrote(self):
        plain = self.home / "plain.env"
        plain.write_bytes(f"DISCORD_BOT_TOKEN={OTHER_TOKEN}\n".encode())
        self.write("sides.json", {"sides": {"claude": {"token_file": str(plain)}}})
        self.assertEqual(self.core.token_for("claude"), OTHER_TOKEN)
        self.assertEqual(self.core.token_for("codex"), "")


@unittest.skipUnless(os.name == "nt", "DPAPI is Windows only")
class DpapiToken(unittest.TestCase):
    """The token setup stores: encrypted for this Windows user, written whole or not at all."""

    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="airoom-dpapi-"))
        self.core = fresh_core(self.home)
        self.path = self.home / "claude-bot.dpapi"

    def tearDown(self):
        shutil.rmtree(self.home, ignore_errors=True)

    def test_round_trip(self):
        self.assertEqual(self.core.write_token(self.path, FAKE_TOKEN + "\n"), self.path)
        data = self.path.read_bytes()
        for form in (FAKE_TOKEN.encode(), FAKE_TOKEN.encode("utf-16-le"), FAKE_TOKEN.split(".")[2].encode()):
            self.assertNotIn(form, data, "only ciphertext on disk")
        self.assertEqual(self.core.read_token_file(self.path), FAKE_TOKEN)
        self.assertEqual(sorted(p.name for p in self.home.iterdir()), ["claude-bot.dpapi"], "no temp file left")
        self.core.write_token(self.path, OTHER_TOKEN)
        self.assertEqual(self.core.read_token_file(self.path), OTHER_TOKEN, "replaced")

    def test_token_for_reads_it_and_the_owners_plain_file_wins(self):
        self.core.write_token(self.path, FAKE_TOKEN)
        (self.home / "sides.json").write_text(json.dumps(
            {"sides": {"claude": {"bot_id": "100000000000000001", "token_file": str(self.path)}}}), "utf-8")
        self.assertEqual(self.core.token_for("claude"), FAKE_TOKEN)
        plain = self.home / "mine.env"
        plain.write_bytes(f"DISCORD_BOT_TOKEN={OTHER_TOKEN}\r\n".encode())
        (self.home / "config.json").write_text(json.dumps(
            {"sides": {"claude": {"bot_id": "100000000000000001", "token_file": str(plain)}}}), "utf-8")
        self.assertEqual(self.core.token_for("claude"), OTHER_TOKEN)

    def test_damaged_or_foreign_gives_nothing(self):
        self.core.write_token(self.path, FAKE_TOKEN)
        good = self.path.read_bytes()
        for bad in (good[:-8] + b"\0" * 8, b"", f"DISCORD_BOT_TOKEN={FAKE_TOKEN}\n".encode()):
            self.path.write_bytes(bad)
            self.assertEqual(self.core.read_token_file(self.path), "")
        with patch.object(self.core, "DPAPI_ENTROPY", b"something else"):
            self.path.write_bytes(good)
            self.assertEqual(self.core.read_token_file(self.path), "", "sealed for this program only")
        self.assertEqual(self.core.read_token_file(self.home / "none.dpapi"), "")

    def test_nothing_replaced_when_it_cannot_be_written_whole(self):
        self.core.write_token(self.path, FAKE_TOKEN)
        before = self.path.read_bytes()
        for bad in ("", "  ", "two parts.and space"):
            with self.assertRaises(ValueError):
                self.core.write_token(self.path, bad)
        with patch.object(self.core.os, "replace", side_effect=PermissionError("held")):
            with self.assertRaises(PermissionError):
                self.core.write_token(self.path, OTHER_TOKEN)
        real = self.core._dpapi
        with patch.object(self.core, "_dpapi", lambda data, encrypt: real(data, encrypt) if encrypt else b"x"):
            with self.assertRaises(OSError, msg="what was sealed must read back the same"):
                self.core.write_token(self.path, OTHER_TOKEN)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(sorted(p.name for p in self.home.iterdir()), ["claude-bot.dpapi"], "temp file taken away")


class DpapiElsewhere(unittest.TestCase):
    def test_other_systems_are_told_plainly_and_nothing_is_written(self):
        home = Path(tempfile.mkdtemp(prefix="airoom-dpapi-"))
        try:
            core = fresh_core(home)
            elsewhere = type("os", (), {"name": "posix"})  # the core's own `os` only, not this process's
            with patch.object(core, "os", elsewhere):
                with self.assertRaises(OSError) as caught:
                    core.write_token(home / "claude-bot.dpapi", FAKE_TOKEN)
                self.assertIn("只支援 Windows", str(caught.exception))
                self.assertNotIn(FAKE_TOKEN, str(caught.exception))
                (home / "x.dpapi").write_bytes(b"\1\0\0\0")
                self.assertEqual(core.read_token_file(home / "x.dpapi"), "")
            self.assertEqual(sorted(p.name for p in home.iterdir()), ["x.dpapi"])
        finally:
            shutil.rmtree(home, ignore_errors=True)


class CollectorLog(unittest.TestCase):
    """A collector whose side was removed says so only in a log that is still there: it makes neither
    state/ nor its log again after the removal and the last tidy took them (plugin_life.py)."""

    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="airoom-log-"))
        self.core = fresh_core(self.home)

    def tearDown(self):
        shutil.rmtree(self.home, ignore_errors=True)

    def test_after_its_side_was_removed_it_makes_neither_state_nor_its_log(self):
        state = self.home / "state"
        path = state / "collector-claude.log"
        log = self.core.collector_log("claude")
        with patch.object(sys, "stderr", io.StringIO()):
            log("collector for claude started")
            self.assertTrue(path.is_file(), "made as before")
            self.core.write_json(state / "removed-claude.json", {"when": time.time() + 1, "at": "now"})
            log("claude was taken off this computer: this program ends")
            lines = path.read_bytes().splitlines(keepends=True)
            self.assertEqual(len(lines), 2, "still there: added to")
            self.assertTrue(lines[1].endswith(b" this program ends" + os.linesep.encode()), lines)
            path.unlink()  # the removal took it
            log("presence for claude: connection ended")
            self.assertFalse(path.exists(), "not made again")
            (state / "removed-claude.json").unlink()  # the last tidy: the removal's note and state/ too
            state.rmdir()
            log("claude was taken off this computer: this program ends")
            self.assertFalse(state.exists(), "seen once, for good")
            other = self.core.collector_log("codex")
            other("collector for codex started")
            self.assertTrue((state / "collector-codex.log").is_file(), "the other side's, not removed, as before")


MAIN, T1, T2 = "200000000000000001", "200000000000000003", "200000000000000004"
JJ, CL = "300000000000000001", "400000000000000001"
TALK = "56565656-7878-9090-1212-343434343434"
JOINED = "%Y-%m-%dT%H:%M:%S%z"


class InboxGate(unittest.TestCase):
    """B1F15, THE INBOX GATE: an event in a conversation's inbox goes only to the registration it was
    queued for. Real join, leave and collector rounds (poll_once) against a fake Discord."""

    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="airoom-gate-"))
        self.core = c = fresh_core(self.home)
        (self.home / "config.json").write_text(json.dumps({
            "guild": "1", "main": MAIN, "humans": [JJ], "allow": [JJ, CL], "machine": "T",
            "sides": {"claude": {"bot_id": CL, "token_file": ""}}}), "utf-8")
        self.msgs, self.n = {}, 0
        c.token_for = lambda side: "tok"
        c.api = self.fake_api
        c.publish_roster = lambda side: None
        c._sync_roles_quietly = lambda side: None
        c._labels_elsewhere = lambda side, strict=False: {}
        c._check_threads = lambda side, threads: None
        real = time.strftime
        same_second = patch.object(c.time, "strftime",  # every registration here begins in the same second
                                   lambda fmt, *t: "2026-12-09T10:00:00+0800" if fmt == JOINED else real(fmt, *t))
        same_second.start()
        self.addCleanup(same_second.stop)
        for ch in (MAIN, T1, T2):
            self.say(ch, "earlier")
        (self.home / "registry.json").write_text(json.dumps({"version": 1, "sessions": [  # someone else, all along
            {"side": "claude", "session": "S0", "label": "Claude-乙", "threads": ["main", T1, T2]}]}), "utf-8")
        c.poll_once("claude")  # the first look: where each channel is, nothing delivered

    def tearDown(self):
        shutil.rmtree(self.home, ignore_errors=True)

    def fake_api(self, token, method, path, body=None, files=None):
        if path.startswith("/guilds/1/threads/active"):
            return {"threads": [{"id": t, "parent_id": MAIN} for t in (T1, T2)]}
        if path.startswith("/guilds/1/roles"):
            return []
        if method != "GET":
            return {"id": "999"}
        listed = self.msgs.get(path.split("/")[2], [])
        if "after=" not in path:
            return sorted(listed, key=lambda m: -int(m["id"]))[:1]
        after = int(path.split("after=")[1].split("&")[0])
        return [m for m in listed if int(m["id"]) > after][:50]

    def say(self, channel, text):
        self.n += 1
        mid = str(int(self.core._snowflake_at(time.time())) + 1000 + self.n)
        self.msgs.setdefault(channel, []).append(
            {"id": mid, "author": {"id": JJ, "username": "jj"}, "content": text, "type": 0})
        return mid

    def join(self, threads):
        with redirect_stdout(io.StringIO()):
            self.core.cmd_join_room(SimpleNamespace(side="claude", session=TALK, threads=threads, new_thread=None,
                                                    label="Claude-甲", note="", quiet=True))
        return self.core.find("claude", TALK)

    def leave(self):
        with redirect_stdout(io.StringIO()):
            self.core.cmd_leave_room(SimpleNamespace(side="claude", session=TALK, quiet=True))

    def queued(self):
        box = self.core.inbox_path(TALK)
        return [json.loads(line) for line in box.read_text("utf-8").splitlines()] if box.exists() else []

    def taken(self):
        return [it["id"] for it in self.core.take_inbox(TALK)]

    def test_rejoining_the_same_thread_within_one_second_gets_nothing_from_before(self):
        first = self.join("main")
        m1 = self.say(MAIN, "for the first registration")
        self.core.poll_once("claude")
        self.assertEqual([(it["id"], it.get("reg")) for it in self.queued()], [(m1, first["reg"])], "stamped")
        self.core._note_notified(TALK, self.queued())  # told about it: a reminder would come later
        self.leave()
        again = self.join("main")
        self.assertEqual((again["joined"], again["threads"]), (first["joined"], first["threads"]),
                         "the same second, the same thread: only the registration id tells them apart")
        self.assertNotEqual(again["reg"], first["reg"])
        self.assertEqual(self.core._unread_notices(TALK, 0), [], "no reminder of the earlier registration's")
        self.assertEqual(self.taken(), [], "nothing queued for the earlier registration")
        self.assertFalse(self.core.inbox_path(TALK).exists(), "taken as before: the gate moves or keeps nothing")
        m2 = self.say(MAIN, "after the rejoin")
        self.core.poll_once("claude")
        self.assertEqual(self.taken(), [m2], "a new message after the rejoin comes as usual")

    def test_rejoining_another_thread_gets_nothing_from_the_old_one(self):
        first = self.join("main")
        m1 = self.say(MAIN, "for the first registration")
        self.core.poll_once("claude")
        self.leave()
        again = self.join(T1)
        # A collector round that read the registry before the leave still queues one for the old registration.
        self.core.deliver(TALK, {"channel": MAIN, "main": True, "id": m1 + "1", "from": "jj", "tag": "",
                                 "human": True}, first["reg"])
        m2 = self.say(T1, "in the new thread")
        self.say(MAIN, "in the old thread, now not this registration's")
        self.core.poll_once("claude")
        self.assertEqual([it.get("reg") for it in self.queued()], [first["reg"], first["reg"], again["reg"]])
        self.assertEqual(self.taken(), [m2])

    def test_events_without_a_stamp(self):
        older = {"channel": MAIN, "main": True, "id": "1", "from": "jj", "tag": "", "human": True}
        reg = self.home / "registry.json"
        # A registration by an older build (no id): an older collector's events and the new one's, as before.
        reg.write_text(json.dumps({"version": 1, "sessions": [
            {"side": "claude", "session": TALK, "label": "Claude-甲", "threads": ["main"]}]}), "utf-8")
        self.core.deliver(TALK, older)
        m = self.say(MAIN, "queued by this build for a registration without an id")
        self.core.poll_once("claude")
        self.assertNotIn("reg", self.queued()[-1], "no id, no stamp")
        self.assertEqual(self.taken(), [older["id"], m], "an older collector's events are not held back from it")
        # A registration with an id: an event without a stamp was queued before it (by an older build).
        self.leave()
        self.join("main")
        self.core.deliver(TALK, older)
        self.assertEqual(self.taken(), [])

    def test_a_registration_while_an_older_collector_runs_has_no_id(self):
        lock = self.core.try_lock(self.core.STATE / "receiver-claude.lock")  # the always-on collector, running
        self.addCleanup(lock.close)
        note = self.core.STATE / "receiver-claude.json"
        note.write_text(json.dumps({"pid": 1, "core": {"version": "2.0.2", "build": 51}}), "utf-8")  # no stamps
        self.assertNotIn("reg", self.join("main"), "its events carry no stamp: a registration without an id")
        self.core.deliver(TALK, {"channel": MAIN, "main": True, "id": self.say(MAIN, "x"), "from": "jj", "tag": ""})
        self.assertEqual(len(self.taken()), 1, "delivered as before")
        self.leave()
        note.write_text(json.dumps({"pid": 1, "stamps": self.core.INBOX_STAMPS}), "utf-8")
        self.assertIn("reg", self.join("main"), "a collector that stamps: an id")
        lock.close()
        self.core.STATE.joinpath("poller-claude.lock").write_text("", "utf-8")  # left, nobody holds it
        self.leave()
        self.assertIn("reg", self.join("main"))

    # What !停 holds (the AI messages said meanwhile, handed over on !繼續) is held for the registration
    # the conversation had when it was held: the reviewer's case, A = T1, B = T2, JJ's switches in MAIN.

    def ai(self, channel, text):
        mid = self.say(channel, f"[Claude-乙]→[全部]：{text}")
        self.msgs[channel][-1]["author"] = {"id": CL, "username": "claude-bot"}  # an AI's, not JJ's
        return mid

    def switch(self, text):
        self.say(MAIN, text)
        self.core.poll_once("claude")

    def pointers(self, items):
        return [(it["channel"], it["ids"]) for it in items if it.get("from") == "暫停期間的訊息"]

    def test_a_pause_held_for_an_earlier_registration_is_not_handed_to_one_on_another_thread(self):
        first = self.join(T1)
        self.switch("!停")
        held = self.ai(T1, "said while paused")
        self.core.poll_once("claude")
        self.assertEqual(self.queued(), [], "held, not delivered")
        missed = self.core.read_json(self.core.STATE / "control-claude.json", {})["missed"]
        self.assertEqual(missed[TALK][T1]["ids"], [held])
        self.leave()
        again = self.join(T2)
        self.switch("!繼續")
        self.assertEqual(self.queued(), [], "nothing from A for the new registration, nor a wake for it")
        m2 = self.ai(T2, "in B after the pause")
        self.core.poll_once("claude")
        self.assertEqual([(it["id"], it.get("reg")) for it in self.queued()], [(m2, again["reg"])])
        self.assertEqual(self.taken(), [m2], "a new message in B comes as usual")

    def test_a_pause_held_for_an_earlier_registration_is_not_handed_to_one_on_the_same_thread(self):
        first = self.join(T1)
        self.switch("!停")
        h1 = self.ai(T1, "held for the first registration")
        self.core.poll_once("claude")
        self.leave()
        again = self.join(T1)  # the same thread, the same second (setUp): only the id tells them apart
        self.assertEqual((again["joined"], again["threads"]), (first["joined"], first["threads"]))
        h2 = self.ai(T1, "held for the second registration, still paused")
        self.core.poll_once("claude")
        self.switch("!繼續")
        items = self.core.take_inbox(TALK)
        self.assertEqual(self.pointers(items), [(T1, [h2])], "only what was held for this registration")
        self.assertEqual({it.get("reg") for it in items}, {again["reg"]})
        m3 = self.ai(T1, "after the pause")
        self.core.poll_once("claude")
        self.assertEqual(self.taken(), [m3])

    def test_a_pause_hands_over_once_to_the_registration_it_held_for(self):
        entry = self.join(T1)
        self.switch("!停")
        held = self.ai(T1, "said while paused")
        self.core.poll_once("claude")
        self.switch("!繼續")
        items = self.core.take_inbox(TALK)
        self.assertEqual(self.pointers(items), [(T1, [held])], "what it missed, once")
        self.assertEqual(len(items), 2, "and JJ's !繼續, which wakes it")
        self.assertEqual({it.get("reg") for it in items}, {entry["reg"]})
        self.core.poll_once("claude")
        self.assertEqual(self.taken(), [], "not handed over again")

    def test_a_pause_held_for_a_registration_without_an_id(self):
        # A registration by an older build (or while an older collector runs): held and handed over as before.
        (self.home / "registry.json").write_text(json.dumps({"version": 1, "sessions": [
            {"side": "claude", "session": "S0", "label": "Claude-乙", "threads": ["main", T1, T2]},
            {"side": "claude", "session": TALK, "label": "Claude-甲", "threads": [T1]}]}), "utf-8")
        self.switch("!停")
        held = self.ai(T1, "said while paused")
        self.core.poll_once("claude")
        self.switch("!繼續")
        items = self.core.take_inbox(TALK)
        self.assertEqual(self.pointers(items), [(T1, [held])])
        self.assertFalse(any("reg" in it for it in items), "no id, no stamp")

    # Changing threads during a pause keeps the registration, but a resumed AI message still needs
    # that registration to follow its thread.

    def to(self, channel, label, text):
        mid = self.say(channel, f"[Claude-乙]→[{label}]：{text}")  # as `send --to <label>`
        self.msgs[channel][-1]["author"] = {"id": CL, "username": "claude-bot"}
        return mid

    def register(self, label, threads):
        argv = ["ai_room.py", "register", "--label", label, "--threads", threads]
        with patch.object(sys, "argv", argv), patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": TALK}), \
                redirect_stdout(io.StringIO()):
            self.assertEqual(self.core.main(), 0)
        return self.core.find("claude", TALK)

    def test_switching_threads_by_register_while_paused_drops_what_did_not_name_it(self):
        entry = self.join(T1)
        self.switch("!停")
        self.ai(T1, "said in A while paused, naming nobody")
        self.ai(T1, "and another")
        self.core.poll_once("claude")
        self.assertEqual(self.queued(), [], "held")
        now = self.register("Claude-甲", f"main,{T2}")
        self.assertEqual((now["reg"], now["threads"]), (entry["reg"], ["main", T2]),
                         "the same registration, now on main and B: the inbox gate alone lets it through")
        self.switch("!繼續")
        self.assertEqual(self.queued(), [], "nothing from A, and no wake for it")
        m = self.ai(T2, "in B after the pause")
        self.core.poll_once("claude")
        self.assertEqual(self.taken(), [m], "B works as usual")

    def test_switching_threads_by_register_while_paused_hands_back_what_named_it(self):
        # THE DIRECT NAME (the owner's decision of 12-26; before it this got nothing): what named it
        # is for it in a thread it no longer follows as well, and only that; what named nobody there
        # is dropped as before (the test above).
        self.join(T1)
        self.switch("!停")
        self.ai(T1, "said in A while paused, naming nobody")
        named = self.to(T1, "Claude-甲", "for you, said in A while paused")
        self.core.poll_once("claude")
        self.register("Claude-甲", f"main,{T2}")
        self.switch("!繼續")
        items = self.core.take_inbox(TALK)
        self.assertEqual(self.pointers(items), [(T1, [named])], "the one that named it, and only that one")
        self.assertEqual(len(items), 2, "and JJ's !繼續, which wakes it")

    def test_older_held_addresses_do_not_override_the_subscription(self):
        entry = self.join(T1)
        self.switch("!停")
        ctl_path = self.core.STATE / "control-claude.json"
        ctl = self.core.read_json(ctl_path, {})
        ids = [str(int(self.core._snowflake_at(time.time())) + offset) for offset in (1, 2, 3)]
        ctl["missed"] = {TALK: {T1: {"id": ids[-1], "n": 3, "ids": ids, "reg": entry["reg"],
                                     "to": {ids[1]: ["Claude-甲"]}}}}
        self.core.write_json(ctl_path, ctl)
        self.register("Claude-甲", f"main,{T2}")
        self.switch("!繼續")
        self.assertEqual(self.queued(), [])

    def test_already_queued_agent_mail_is_rechecked_when_the_threads_change(self):
        self.join(T1)
        unnamed = self.ai(T1, "said in A before you moved, naming nobody")
        named = self.to(T1, "Claude-甲", "for you before you moved")
        self.core.poll_once("claude")
        self.assertEqual([row["id"] for row in self.queued()], [unnamed, named])
        self.register("Claude-甲", f"main,{T2}")
        owner_mid = self.say(T1, "@Claude-甲 a message from the owner")
        self.core.poll_once("claude")
        self.assertEqual(self.taken(), [named, owner_mid],
                         "what named nobody is dropped; what named it is still for it (THE DIRECT NAME)")

    def test_already_queued_agent_mail_that_named_a_tag_given_up_since_is_dropped(self):
        self.join(T1)
        self.to(T1, "Claude-甲", "for the tag it had")
        self.core.poll_once("claude")
        self.register("Claude-丙", f"main,{T2}")  # the same registration, another tag, off that thread
        self.assertEqual(self.taken(), [], "it no longer goes by the name that message wrote")

    def test_one_held_batch_comes_whole_while_it_still_follows_the_thread(self):
        self.join(T1)
        self.switch("!停")
        held = [self.ai(T1, "first, naming nobody"), self.to(T1, "Claude-甲", "second, for 甲"),
                self.ai(T1, "third, naming nobody")]
        self.core.poll_once("claude")
        self.register("Claude-甲", f"main,{T1},{T2}")  # changed, but A is still one of them
        self.switch("!繼續")
        items = self.core.take_inbox(TALK)
        [p] = [it for it in items if it.get("from") == "暫停期間的訊息"]
        self.assertEqual((p["channel"], p["n"], p["id"], p["ids"]), (T1, 3, held[-1], held))
        self.assertEqual(len(items), 2)
        self.core.poll_once("claude")
        self.assertEqual(self.taken(), [], "once")

    def test_what_named_an_earlier_label_is_not_for_the_one_it_has_now(self):
        self.join(T1)
        self.switch("!停")
        self.to(T1, "Claude-甲", "for the label it had")
        self.core.poll_once("claude")
        self.register("Claude-丙", f"main,{T2}")
        self.switch("!繼續")
        self.assertEqual(self.queued(), [])

    def test_leaving_and_joining_another_thread_gets_nothing_even_what_named_it(self):
        self.join(T1)
        self.switch("!停")
        self.to(T1, "Claude-甲", "for 甲, held for the first registration")
        self.core.poll_once("claude")
        self.leave()
        self.join(T2)
        self.switch("!繼續")
        self.assertEqual(self.queued(), [], "the inbox gate, as before")

    def test_a_slot_from_an_older_build_counts_as_naming_nobody(self):
        entry = self.join(T2)
        self.switch("!停")
        ctl_file = self.core.STATE / "control-claude.json"
        ctl = self.core.read_json(ctl_file, {})
        ctl["missed"] = {TALK: {ch: {"id": mid, "n": 1, "ids": [mid], "reg": entry["reg"]}  # no "to"
                                for ch, mid in ((T1, self.to(T1, "Claude-甲", "a")), (T2, self.to(T2, "Claude-甲", "b")))}}
        self.core.write_json(ctl_file, ctl)
        cursors =self.core.read_json(self.core.STATE / "poll-cursor-claude.json", {})
        cursors.update({T1: self.msgs[T1][-1]["id"], T2: self.msgs[T2][-1]["id"]})  # already handled
        self.core.write_json(self.core.STATE / "poll-cursor-claude.json", cursors)
        self.switch("!繼續")
        items = self.core.take_inbox(TALK)
        self.assertEqual([c for c, _ in self.pointers(items)], [T2], "the thread it follows, as before; not A")

    def test_an_inbox_stays_whole_while_the_registry_cannot_be_read(self):
        entry = self.join("main")
        self.core.deliver(TALK, {"channel": MAIN, "main": True, "id": "1", "from": "jj", "tag": ""}, entry["reg"])
        reg = self.home / "registry.json"
        good = reg.read_bytes()
        reg.write_bytes(good[:-5])  # half written, as a reader may see it for a moment
        self.assertEqual(self.taken(), [])
        self.assertEqual(len(self.queued()), 1, "nothing taken: the next loop decides")
        reg.write_bytes(good)
        self.assertEqual(self.taken(), ["1"])


if __name__ == "__main__":
    unittest.main()
