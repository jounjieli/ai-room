"""THE REGISTRY, CHANGED (core/ai_room.py): the registry is changed only on what was read for certain,
in the registry lock; nothing is taken away, here or in Discord, on a registry that could not be read.

load() read a registry that could not be read for a moment (another program had it open; it was being
replaced), or that was not JSON, as an empty one. A command that added its own entry to that and wrote
it back took every other conversation off the registry; the roster note told every other computer
that nobody was here; the roles of this computer's tags were deleted. new-thread changed the registry
with no lock at all, and the collector's round stopped with the lock's message when it could not get
it. Real commands against a fake Discord, each test in a shared folder of its own.

    python -m unittest tests.test_registry_changed -v
"""
import ast
import importlib.util
import io
import json
import os
import shutil
import tempfile
import unittest
from contextlib import contextmanager, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from tests.test_delivery_rules import Fixture, A, B, MAIN, T1, T2

REPO = Path(__file__).resolve().parent.parent
for name in ("CLAUDE_CODE_SESSION_ID", "CLAUDE_CODE_HOST_SESSION_ID", "CODEX_THREAD_ID"):
    os.environ.pop(name, None)  # where the tests run must not decide them

ROSTER = "200000000000000002"
BOT = "400000000000000001"  # this computer's Claude Bot; another computer may run the same one
ME = "33333333-aaaa-4bbb-8ccc-00000000000a"
OTHER = "33333333-aaaa-4bbb-8ccc-00000000000b"


@contextmanager
def unreadable(after=0):
    """registry.json cannot be read, as while another program has it open: every read of it after
    the first `after` ones."""
    real, reads = Path.read_text, []

    def read_text(path, *args, **kwargs):
        if path.name == "registry.json":
            reads.append(1)
            if len(reads) > after:
                raise PermissionError(13, "The process cannot access the file because it is being used")
        return real(path, *args, **kwargs)

    with patch.object(Path, "read_text", read_text):
        yield


class Shared(unittest.TestCase):
    """One shared folder and a fake Discord for each test; the commands as a conversation runs them."""

    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="airoom-regchg-"))
        self.addCleanup(shutil.rmtree, self.home, True)
        with patch.dict(os.environ, {"AI_ROOM_HOME": str(self.home)}):
            spec = importlib.util.spec_from_file_location("ai_room_regchg", REPO / "core" / "ai_room.py")
            self.core = c = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(c)
        (self.home / "config.json").write_text(json.dumps({
            "guild": "1", "main": MAIN, "humans": ["300000000000000001"], "machine": "T", "roster_thread": ROSTER,
            "manage_roles": "claude", "sides": {"claude": {"bot_id": BOT, "token_file": ""}}}), "utf-8")
        self.file = self.home / "registry.json"
        self.file.write_text(json.dumps({"version": 1, "sessions": [
            {"side": "claude", "session": OTHER, "label": "Claude-乙", "threads": ["main", T1], "reg": "rb"}]},
            ensure_ascii=False), "utf-8")
        self.calls, self.made, self.roles = [], [], []
        self.notes, self.down = {}, False  # the roster thread: id -> message; Discord not answering for it
        self.no_edit = None  # what Discord answers an edit there with, when it will not take one
        self.no_post = None  # and a post
        self.no_look = None  # and a look at one note
        self.me = BOT  # whose token Discord says this is; None: it cannot be asked (the Codex program)
        self.noted = c.STATE / "roster-msg-claude.json"  # the id of its own note, as it wrote it down
        c.token_for = lambda side: "tok"
        c.api = self.api
        c.sync_roles = lambda side, force=False: None
        self.publish = c.publish_roster
        c.publish_roster = lambda side: None

    # -- a fake Discord ------------------------------------------------------------------------

    def api(self, token, method, path, body=None, files=None):
        self.calls.append((method, path, body))
        if method == "POST" and path == f"/channels/{MAIN}/threads":
            self.made.append(f"20000000000000010{len(self.made) + 1}")
            return {"id": self.made[-1], "name": body["name"]}
        if path.startswith(f"/channels/{ROSTER}/messages"):
            return self.roster_thread(method, path[len(f"/channels/{ROSTER}/messages"):], body)
        if method != "GET":
            return {"id": "999"}
        if path == "/users/@me":
            if not self.me:
                raise ValueError("Discord API 路徑超出這個工具的使用範圍。")
            return {"id": self.me, "bot": True}
        if path.startswith("/guilds/1/threads/active"):
            return {"threads": []}
        if path == "/guilds/1/roles":
            return self.roles
        channel = path.split("/")[2]
        if path == f"/channels/{channel}" and channel in {T1, *self.made}:
            return {"id": channel, "parent_id": MAIN, "name": "串"}
        raise RuntimeError('Discord 404: {"message": "Unknown Channel", "code": 10003}')

    def roster_thread(self, method, rest, body):
        if self.down:
            raise RuntimeError("Discord 503: upstream connect error")
        if method == "POST" and not rest:
            if self.no_post:
                raise RuntimeError(self.no_post)
            mid = f"5000000000000001{len(self.notes):02d}"
            self.notes[mid] = {"id": mid, "author": {"id": BOT}, "content": body["content"]}
            return self.notes[mid]
        if method == "GET" and rest.startswith("?"):
            return sorted(self.notes.values(), key=lambda m: int(m["id"]), reverse=True)  # the newest first
        mid = rest.lstrip("/")
        if mid not in self.notes:
            raise RuntimeError('Discord 404: {"message": "Unknown Message", "code": 10008}')
        if method == "GET" and self.no_look:
            raise RuntimeError(self.no_look)
        if method == "PATCH":
            if self.no_edit:
                raise RuntimeError(self.no_edit)
            self.notes[mid]["content"] = body["content"]
        return self.notes[mid]

    def note(self, mid, machine, row="- 呼叫 @Claude-別台｜參加 主頻道"):
        """A roster note already in the thread, by the same Bot."""
        self.notes[mid] = {"id": mid, "author": {"id": BOT},
                           "content": f"[{machine}-claude-名冊]→[JJ]：{machine} 的 Claude 對話\n{row}"}
        return self.notes[mid]["content"]

    def settings(self, **claude):
        """config.json with this for the Claude side (no bot_id unless given)."""
        cfg = json.loads((self.home / "config.json").read_text("utf-8"))
        cfg["sides"] = {"claude": {"token_file": "", **claude}}
        (self.home / "config.json").write_text(json.dumps(cfg), "utf-8")

    def own_notes(self):
        return [m["id"] for m in self.notes.values() if m["content"].startswith("[T-claude-名冊]→")]

    def written(self):
        """What was written to Discord: everything that is not a read."""
        return [(method, path) for method, path, _ in self.calls if method != "GET"]

    def run_it(self, command, **args):
        """(what it was refused with or None, what it printed)."""
        out = io.StringIO()
        try:
            with redirect_stdout(out):
                command(SimpleNamespace(side="claude", **args))
        except SystemExit as refused:
            return str(refused.code), out.getvalue()
        return None, out.getvalue()

    def join_room(self, label="Claude-甲", new=("12-27 新串",)):
        return self.run_it(self.core.cmd_join_room, session=ME, threads="", new_thread=list(new) if new else None,
                           label=label, note="", quiet=True)

    def roster(self, action, session=OTHER, label=None, threads=""):
        return self.run_it(self.core.cmd_roster, action=action, session=session, label=label, threads=threads, note="")

    def entry(self, session=OTHER):
        return next((s for s in json.loads(self.file.read_text("utf-8"))["sessions"] if s["session"] == session), None)

    def untouched(self, before, why):
        """The command stopped saying the registry cannot be read, and changed nothing anywhere."""
        self.assertIsNotNone(why, "the command stops")
        self.assertIn("讀不到", why)
        self.assertEqual(self.file.read_bytes(), before, "the registry is as it was")
        self.assertEqual(self.written(), [], "and nothing was made in Discord")


class Commands(Shared):
    # -- a registry that cannot be read for a moment -------------------------------------------------

    def test_join_room_adds_nobody_to_a_registry_it_could_not_read(self):
        before = self.file.read_bytes()
        with unreadable():
            why, _ = self.join_room()
        self.untouched(before, why)  # it used to write a registry with this conversation alone on it

    def test_register_join_part_and_leave_change_nothing_on_one_either(self):
        before = self.file.read_bytes()
        for how in (dict(action="register", session=ME, label="Claude-新"), dict(action="join", threads=T1),
                    dict(action="part", threads="main"), dict(action="leave")):
            with self.subTest(how["action"]), unreadable():
                why, _ = self.roster(**how)
                self.untouched(before, why)

    def test_leave_room_does_not_say_a_conversation_is_not_on_it(self):
        before = self.file.read_bytes()
        with unreadable():
            why, out = self.run_it(self.core.cmd_leave_room, session=OTHER, quiet=True)
        self.untouched(before, why)
        self.assertNotIn("不在名冊上", out)

    def test_list_does_not_say_it_is_empty(self):
        with unreadable():
            why, out = self.roster("list")
        self.assertIn("讀不到", why or "")
        self.assertNotIn("名冊是空的", out)

    def test_what_is_there_but_is_not_a_registry_is_left_as_it_is(self):
        for damaged in (b"{ this is not JSON", json.dumps({"version": 1, "sessions": "x"}).encode()):
            with self.subTest(damaged):
                self.file.write_bytes(damaged)
                self.calls.clear()
                why, _ = self.join_room()
                self.untouched(damaged, why)

    def test_a_registry_not_there_yet_is_an_empty_one(self):
        self.file.unlink()
        why, _ = self.join_room(new=None)
        self.assertIsNone(why)
        self.assertEqual(self.entry(ME)["label"], "Claude-甲")

    def test_the_readers_try_again_before_they_take_it_for_empty(self):
        real, reads = Path.read_text, []

        def twice_refused(path, *args, **kwargs):  # read while it is being replaced, then readable
            if path.name == "registry.json":
                reads.append(1)
                if len(reads) <= 2:
                    raise PermissionError(13, "in use")
            return real(path, *args, **kwargs)

        with patch.object(Path, "read_text", twice_refused):
            self.assertEqual([s["label"] for s in self.core.load()["sessions"]], ["Claude-乙"])

    # -- a replace refused for a moment --------------------------------------------------------------

    def test_a_replace_refused_for_a_moment_does_not_lose_the_thread_just_made(self):
        real, refused = os.replace, []

        def replace(src, dst):  # Windows, while another program has the registry open to read
            if Path(dst).name == "registry.json" and not refused:
                refused.append(1)
                raise PermissionError(13, "Access is denied")
            return real(src, dst)

        with patch.object(self.core.os, "replace", replace):
            why, _ = self.join_room()
        self.assertIsNone(why)
        self.assertEqual(refused, [1], "the replace was refused once")
        self.assertEqual(len(self.made), 1, "one thread")
        self.assertIn(self.made[0], self.entry(ME)["threads"], "and the conversation follows it")
        self.assertIsNotNone(self.entry(OTHER), "the others are still there")

    # -- new-thread ----------------------------------------------------------------------------------

    def new_thread(self, session=OTHER):
        env = {"CLAUDE_CODE_SESSION_ID": session} if session else {}
        with patch.dict(os.environ, env), patch.object(self.core.time, "sleep", lambda seconds: None):
            return self.run_it(self.core.cmd_new_thread, name="12-27 新串", from_msg=None)

    def test_new_thread_joins_the_conversation_it_runs_in(self):
        why, out = self.new_thread()
        self.assertIsNone(why)
        self.assertEqual(self.entry()["threads"], ["main", T1, self.made[0]])
        self.assertIn("已加入這個串", out)

    def test_new_thread_changes_the_registry_only_in_its_lock(self):
        before = self.file.read_bytes()
        held = self.core.try_lock(self.core.STATE / "registry.lock")  # another program is changing it
        try:
            why, out = self.new_thread()
        finally:
            held.close()
        self.assertIsNone(why, "the thread is made: never a stop that reads as 'try again'")
        self.assertEqual(len(self.made), 1)
        self.assertEqual(self.file.read_bytes(), before, "it used to write over what the other was changing")
        self.assertIn(f"join --threads {self.made[0]}", out, "and it says how to join the thread")

    def test_new_thread_on_a_registry_it_could_not_read_says_how_to_join(self):
        before = self.file.read_bytes()
        with unreadable():
            why, out = self.new_thread()
        self.assertIsNone(why)
        self.assertEqual(len(self.made), 1)
        self.assertEqual(self.file.read_bytes(), before)
        self.assertIn(f"join --threads {self.made[0]}", out)
        self.assertIn("不要再開一次", out)

    def test_new_thread_outside_a_conversation_does_not_need_the_registry(self):
        held = self.core.try_lock(self.core.STATE / "registry.lock")
        try:
            with unreadable():
                why, out = self.new_thread(session=None)
        finally:
            held.close()
        self.assertIsNone(why)
        self.assertEqual(len(self.made), 1)
        self.assertNotIn("join --threads", out)

    # -- what other computers and Discord are told ---------------------------------------------------

    def test_the_roster_note_does_not_say_nobody_is_here(self):
        with unreadable():
            self.assertIs(self.publish("claude"), False, "not published: the round tries again")
        self.assertEqual(self.written(), [], "the note in the roster thread stays as it is")
        self.assertIsNot(self.publish("claude"), False)
        self.assertNotEqual(self.written(), [], "readable again: it is published")

    def test_no_role_is_deleted_on_a_registry_it_could_not_read(self):
        c = self.core
        stamp = c.STATE / "roles-sync.json"
        c.write_json(stamp, {"t": 0, "made": {"900": "Claude-乙"}})
        self.roles = [{"id": "900", "name": "Claude-乙", "permissions": "0", "mentionable": True}]
        with unreadable():
            c._sync_roles_locked("claude", c.config(), stamp)
        self.assertEqual(self.written(), [], "it used to delete the role of every tag registered here")
        self.assertEqual(json.loads(stamp.read_text("utf-8"))["made"], {"900": "Claude-乙"})
        c._sync_roles_locked("claude", c.config(), stamp)  # readable again: the tag is still wanted
        self.assertEqual(self.written(), [])


class RosterNote(Shared):
    """The note that is edited in the roster thread is this computer's own (_own_roster_note)."""

    def test_its_own_note_is_edited_where_it_is(self):
        self.note("500000000000000002", "T", "- 舊的")
        self.core.write_json(self.noted, {"id": "500000000000000002"})
        self.publish("claude")
        self.assertEqual(self.own_notes(), ["500000000000000002"])
        self.assertIn("Claude-乙", self.notes["500000000000000002"]["content"])
        self.assertEqual([w[0] for w in self.written()], ["PATCH"])

    def test_another_computers_note_is_never_edited(self):
        theirs = self.note("500000000000000001", "PC2")
        self.core.write_json(self.noted, {"id": "500000000000000001"})  # its folder was copied to this computer
        self.publish("claude")
        self.assertEqual(self.notes["500000000000000001"]["content"], theirs, "it used to become this computer's")
        self.assertEqual(len(self.own_notes()), 1, "this computer posts its own")
        self.assertEqual(json.loads(self.noted.read_text("utf-8"))["id"], self.own_notes()[0], "and writes that id down")

    def test_its_own_note_is_found_again_when_the_id_is_lost(self):
        self.note("500000000000000002", "T", "- 舊的")
        self.note("500000000000000001", "PC2")
        self.publish("claude")  # nothing written down: it used to post a second note, never taken away
        self.assertEqual(self.own_notes(), ["500000000000000002"])
        self.assertIn("Claude-乙", self.notes["500000000000000002"]["content"])
        self.assertEqual(json.loads(self.noted.read_text("utf-8"))["id"], "500000000000000002")

    def test_a_note_that_cannot_be_checked_now_is_left_alone(self):
        self.note("500000000000000001", "PC2")
        self.core.write_json(self.noted, {"id": "500000000000000001"})
        self.down = True
        self.assertIs(self.publish("claude"), False, "not published: the round tries again")
        self.assertEqual(self.written(), [], "nothing was sent to change it")

    def test_a_note_in_a_thread_closed_for_want_of_posts_is_posted_again(self):
        old = self.note("500000000000000002", "T", "- 舊的")
        self.core.write_json(self.noted, {"id": "500000000000000002"})
        self.no_edit = 'Discord 400: {"message": "Thread is archived", "code": 50083}'
        self.publish("claude")  # an edit does not open the thread again; a post does
        self.assertEqual(len(self.own_notes()), 2)
        self.assertEqual(self.notes["500000000000000002"]["content"], old)
        self.assertNotEqual(json.loads(self.noted.read_text("utf-8"))["id"], "500000000000000002", "the new one is written down")

    def test_an_edit_discord_could_not_answer_posts_no_second_note(self):
        self.note("500000000000000002", "T", "- 舊的")
        self.core.write_json(self.noted, {"id": "500000000000000002"})
        self.no_edit = "Discord 503: upstream connect error"
        self.assertIs(self.publish("claude"), False, "not published: the round tries again")
        self.assertEqual(self.own_notes(), ["500000000000000002"], "it used to post a second note here")

    def test_a_note_deleted_since_is_posted_again(self):
        self.core.write_json(self.noted, {"id": "500000000000000009"})
        self.publish("claude")
        self.assertEqual(len(self.own_notes()), 1)
        self.assertEqual(json.loads(self.noted.read_text("utf-8"))["id"], self.own_notes()[0])


ONE = {"side": "claude", "session": OTHER, "label": "Claude-乙", "threads": ["main"]}
NOT_ONE = {  # what registry.json may hold that is not a registry
    "no list of conversations": {"sessions": "wrong"},
    "no conversations at all": {"v": 1},
    "an entry that is nothing": {"sessions": [None]},
    "one whole entry and one that is nothing": {"sessions": [ONE, None]},
    "one whole entry and one of no side": {"sessions": [ONE, {"session": ME, "label": "Claude-甲"}]},
    "not even an object": [ONE],
    "an entry without its tag": {"sessions": [ONE, {"side": "claude", "session": ME, "threads": []}]},
    "threads that are no list": {"sessions": [dict(ONE, threads=123)]},
    "a thread that is no text": {"sessions": [dict(ONE, threads=["main", 5])]},
    "another name that is no text": {"sessions": [dict(ONE, aliases=[1])]},
}


class NotARegistry(Shared):
    """What is in registry.json but is not a registry is neither nobody registered nor the part of
    it that can be read (registry_now, NotARegistry)."""

    def hold(self, what):
        self.file.write_text(json.dumps(what, ensure_ascii=False), "utf-8")
        return self.file.read_bytes()

    def test_it_is_never_published_as_nobody_here_nor_by_halves(self):
        for name, what in NOT_ONE.items():  # the last ones used to stop it with a TypeError
            with self.subTest(name):
                self.notes.clear(), self.calls.clear()
                old = self.note("500000000000000002", "T", "- 呼叫 @Claude-乙｜參加 主頻道")
                self.core.write_json(self.noted, {"id": "500000000000000002"})
                self.hold(what)
                self.assertIs(self.publish("claude"), False, "not published")
                self.assertEqual(self.notes["500000000000000002"]["content"], old, "it used to read 目前沒有, or one name of two")
                self.assertEqual(self.written(), [], "nothing was sent")
                self.assertTrue(self.core.ROSTER_HELD.get("claude"), "and it says why")

    def test_a_registry_with_nobody_on_it_is_published_as_that(self):
        self.note("500000000000000002", "T", "- 呼叫 @Claude-乙｜參加 主頻道")
        self.core.write_json(self.noted, {"id": "500000000000000002"})
        self.hold({"version": 1, "sessions": []})
        self.assertIsNot(self.publish("claude"), False)
        self.assertIn("（目前沒有）", self.notes["500000000000000002"]["content"])
        self.assertNotIn("claude", self.core.ROSTER_HELD)

    def test_no_command_changes_it(self):
        for name, what in NOT_ONE.items():
            with self.subTest(name):
                self.calls.clear()
                before = self.hold(what)
                for why, _ in (self.join_room(), self.roster("register", session=ME, label="Claude-新"),
                               self.roster("join", threads=T1), self.roster("leave"), self.roster("list")):
                    self.assertIn("不是名冊", str(why), "it says what is wrong; trying again later mends nothing")
                    self.assertNotIn("稍後再試", str(why))
                self.assertEqual(self.file.read_bytes(), before, "the file is as it was")
                self.assertEqual(self.written(), [], "and nothing was made in Discord")

    def test_what_only_reads_takes_it_for_unreadable(self):
        self.hold(NOT_ONE["one whole entry and one that is nothing"])
        with self.assertRaises(OSError):
            self.core._side_sessions("claude")  # the round reads nothing for anybody, and says so
        self.assertEqual(self.core.load()["sessions"], [])
        self.assertIsNone(self.core._drop_threads({T1}), "and nothing is taken off it")

    def test_no_role_is_deleted_on_it(self):
        c = self.core
        stamp = c.STATE / "roles-sync.json"
        c.write_json(stamp, {"t": 0, "made": {"900": "Claude-乙"}})
        self.roles = [{"id": "900", "name": "Claude-乙", "permissions": "0", "mentionable": True}]
        self.hold(NOT_ONE["no list of conversations"])
        c._sync_roles_locked("claude", c.config(), stamp)
        self.assertEqual(self.written(), [], "nobody on the list is not what it says")
        self.assertEqual(json.loads(stamp.read_text("utf-8"))["made"], {"900": "Claude-乙"})


class Held(Shared):
    """A roster note that was not published: nothing is posted in its place, and it is said why."""

    def setUp(self):
        super().setUp()
        self.note("500000000000000002", "T", "- 舊的")
        self.core.write_json(self.noted, {"id": "500000000000000002"})
        self.stamp = self.core.STATE / "roster-pub-claude.json"

    # -- whose Bot this side is ---------------------------------------------------------------------

    def test_settings_without_the_bots_id_ask_discord_who_it_is(self):
        self.settings()
        self.assertIsNot(self.publish("claude"), False)
        self.assertIsNot(self.publish("claude"), False)
        self.assertEqual([w[0] for w in self.written()], ["PATCH", "PATCH"], "its own note, edited where it is")
        self.assertEqual([c[1] for c in self.calls].count("/users/@me"), 1, "asked once in a run")

    def test_a_bot_that_cannot_be_told_publishes_nothing(self):
        self.settings()
        self.me = None  # as in the Codex program, kept to the room's channels
        self.assertIs(self.publish("claude"), False)
        self.assertEqual(self.written(), [], "it used to take the note for its own by the header alone")
        self.assertIn("bot_id", self.core.ROSTER_HELD["claude"])

    def test_another_bots_note_under_this_computers_header_is_left_alone(self):
        self.notes["500000000000000002"]["author"] = {"id": "400000000000000009"}
        self.assertIs(self.publish("claude"), False)
        self.assertEqual(self.written(), [], "no edit, and no note of its own beside it at every publishing")
        self.assertIn("bot_id", self.core.ROSTER_HELD["claude"])

    def test_in_the_thread_only_its_own_bots_note_is_found_again(self):
        self.noted.unlink()
        self.notes["500000000000000002"]["author"] = {"id": "400000000000000009"}
        self.publish("claude")
        self.assertEqual([w[0] for w in self.written()], ["POST"], "the other Bot's is not taken for its own")

    # -- an edit Discord will not take ---------------------------------------------------------------

    def test_an_edit_refused_for_want_of_a_permission_posts_no_second_note(self):
        self.no_edit = 'Discord 403: {"message": "Missing Permissions", "code": 50013}'
        self.assertIs(self.publish("claude"), False)
        self.assertEqual(self.own_notes(), ["500000000000000002"], "it used to post a new note at every publishing")
        self.assertIn("50013", self.core.ROSTER_HELD["claude"])

    def test_discords_error_code_is_read_as_the_number_it_is(self):
        self.no_edit = 'Discord 403: {"message": "Missing Permissions", "code": 500830}'  # not 50083
        self.assertIs(self.publish("claude"), False)
        self.assertEqual(self.own_notes(), ["500000000000000002"], "no second note")
        self.no_edit = None
        self.no_look = 'Discord 403: {"message": "Missing Access (404 elsewhere)", "code": 50001}'  # not a 404
        self.assertIs(self.publish("claude"), False)
        self.assertEqual(self.own_notes(), ["500000000000000002"], "it is not looked for anew, nor posted")
        self.assertEqual([w[0] for w in self.written()], ["PATCH"], "the one edit Discord refused, and no post")

    def test_a_note_deleted_as_it_was_edited_is_posted_again(self):
        self.no_edit = 'Discord 404: {"message": "Unknown Message", "code": 10008}'
        self.assertIsNot(self.publish("claude"), False)
        self.assertEqual([w[0] for w in self.written()], ["PATCH", "POST"])
        self.assertNotEqual(json.loads(self.noted.read_text("utf-8"))["id"], "500000000000000002")

    def test_a_post_discord_refused_is_not_a_published_note(self):
        self.notes.clear()
        self.no_post = 'Discord 403: {"message": "Missing Access", "code": 50001}'
        self.assertIs(self.publish("claude"), False, "it used to count as published")
        self.assertIn("50001", self.core.ROSTER_HELD["claude"])

    # -- in the round, and in a command --------------------------------------------------------------

    def test_the_round_does_not_try_a_held_note_again_in_every_round(self):
        self.core.publish_roster = self.publish
        self.no_edit = 'Discord 403: {"message": "Missing Permissions", "code": 50013}'
        self.core._roster_round("claude")
        held = json.loads(self.stamp.read_text("utf-8"))
        self.assertIn("50013", held["why"])
        self.assertEqual(held["t"], 0, "not counted as published")
        sent = len(self.calls)
        self.core._roster_round("claude")
        self.assertEqual(len(self.calls), sent, "nothing is asked of Discord again so soon")
        # by the clock, not by the constant: another one of the same name made it 120 seconds (build 110)
        with patch.object(self.core.time, "time", lambda: held["held"] + 299):
            self.core._roster_round("claude")
        self.assertEqual(len(self.calls), sent, "nor 299 seconds after")
        with patch.object(self.core.time, "time", lambda: held["held"] + 301):
            self.core._roster_round("claude")
        self.assertGreater(len(self.calls), sent, "tried again after 301")
        self.core.write_json(self.stamp, {**held, "held": held["held"] - 301})
        self.no_edit = None
        self.core._roster_round("claude")
        self.assertEqual(set(json.loads(self.stamp.read_text("utf-8"))), {"t"}, "published, when Discord takes it again")
        self.assertIn("Claude-乙", self.notes["500000000000000002"]["content"])

    def test_no_name_of_a_program_is_set_twice_to_different_things(self):
        """A constant set again further down took the place of the first for all of the program."""
        root = Path(__file__).resolve().parents[1]
        for path in [p for d in ("core", "plugin", "codex", "manager", "tools") for p in sorted((root / d).glob("*.py"))]:
            seen = {}
            for node in ast.parse(path.read_text("utf-8")).body:
                if isinstance(node, ast.Assign):
                    found = [(t.id, ast.dump(node.value)) for t in node.targets if isinstance(t, ast.Name)]
                elif isinstance(node, (ast.FunctionDef, ast.ClassDef)):
                    found = [(node.name, ast.dump(node))]
                else:
                    continue
                for name, what in found:
                    self.assertEqual(seen.setdefault(name, what), what, f"{path.name}: {name}, line {node.lineno}")

    def test_the_round_tries_again_at_once_when_only_the_registry_could_not_be_read(self):
        self.core.publish_roster = self.publish
        with unreadable():
            try:
                self.core._roster_round("claude")
            except OSError:
                pass  # the round goes on (it catches what this raises)
        self.assertFalse(self.stamp.exists(), "nothing held, nothing published")
        self.core._roster_round("claude")
        self.assertIn("Claude-乙", self.notes["500000000000000002"]["content"])

    def test_a_command_says_when_the_roster_thread_was_not_updated(self):
        self.core.publish_roster = self.publish
        self.down = True
        why, said = self.join_room(new=())
        self.assertIsNone(why)
        self.assertIn("名冊串這次沒有更新", said)
        self.assertEqual(self.entry(ME)["label"], "Claude-甲", "the registration itself is kept")


class Rounds(Fixture):
    """What the collector's round does to the registry: threads closed or deleted (sync_threads)."""

    def setUp(self):
        super().setUp()
        self.file = self.home / "registry.json"
        real = self.core.api

        def api(token, method, path, body=None, files=None):
            if method == "GET" and path == f"/channels/{T2}":
                return {"id": T2, "name": "舊串", "thread_metadata": {"archived": True}}  # closed since
            return real(token, method, path, body, files)

        self.core.api = api

    def sync(self, force=False):
        with patch.object(self.core.time, "sleep", lambda seconds: None):
            return self.core.sync_threads("tok", "claude", {T1}, force=force)

    def threads(self, sid):
        return next(s["threads"] for s in json.loads(self.file.read_text("utf-8"))["sessions"] if s["session"] == sid)

    def test_a_thread_closed_since_is_taken_off_everyones_list(self):
        self.assertEqual([g[0] for g in self.sync()], [T2])
        self.assertEqual(self.threads(B), ["main", T1])
        self.assertEqual(self.threads(A), ["main", T1])
        self.assertTrue(any("舊串" in text for _, text in self.posts), "and the owner is told")

    def test_nothing_is_taken_off_a_registry_it_could_not_read(self):
        before = self.file.read_bytes()
        with unreadable(after=1):  # read to see what is followed; unreadable once it holds the lock
            self.assertEqual(self.sync(), [])
        self.assertEqual(self.file.read_bytes(), before, "it used to write an empty registry back")
        self.assertEqual(self.posts, [], "and nothing is said")
        self.assertEqual([g[0] for g in self.sync(force=True)], [T2], "the next check finds it again")

    def test_the_sync_command_says_why_it_changed_nothing(self):
        before = self.file.read_bytes()
        with unreadable(after=1), self.assertRaises(SystemExit) as stopped:
            self.sync(force=True)
        self.assertIn("沒有改動", str(stopped.exception.code))  # not "the registry and Discord agree"
        self.assertEqual(self.file.read_bytes(), before)

    def test_the_round_does_not_stop_while_another_program_changes_the_registry(self):
        before = self.file.read_bytes()
        held = self.core.try_lock(self.core.STATE / "registry.lock")
        try:
            self.assertEqual(self.sync(), [])  # it used to stop the round with the lock's message
        finally:
            held.close()
        self.assertEqual(self.file.read_bytes(), before)
        self.assertEqual(self.posts, [])

    def test_a_damaged_pause_slot_does_not_stop_the_round(self):
        c = self.core
        cfg = {**c.config(), "limits": {"mode": "notify"}}
        ctl = {"paused": {A: {"t": 1}}, "missed": {A: {
            MAIN: {}, T2: "damaged", T1: {"id": "5", "n": 1, "ids": ["5"], "reg": "ra"}}}}
        c._lift_automatic_pauses(cfg, c.load()["sessions"], ctl)  # it used to stop here: ids[-1] of none
        self.assertNotIn(A, ctl["paused"], "the pause ends")
        self.assertNotIn(A, ctl["missed"])
        self.assertEqual([(it["channel"], it["ids"]) for it in self.inbox(A)], [(T1, ["5"])],
                         "what the whole slot held is handed over")


class NoChangeOnWhatLoadRead(unittest.TestCase):
    """So it does not grow back: no function of the core both reads the registry with load() and
    writes it."""

    def test_nothing_that_writes_the_registry_reads_it_with_load(self):
        tree = ast.parse((REPO / "core" / "ai_room.py").read_text("utf-8"))
        offenders = []
        for fn in ast.walk(tree):
            if not isinstance(fn, ast.FunctionDef) or fn.name in ("save", "_save_soon"):
                continue
            called = {n.func.id for n in ast.walk(fn) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
            if called & {"save", "_save_soon"} and "load" in called:
                offenders.append(fn.name)
        self.assertEqual(offenders, [], "these change the registry on what load() read")


if __name__ == "__main__":
    unittest.main()
