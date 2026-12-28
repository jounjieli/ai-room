"""A helper (subagent) has no tag of its own, and never reads or speaks as the main conversation (build 121).

- Codex: a helper has a conversation id of its own but cannot be woken once it is done. Seen 12-17 to
  12-28: one was registered, its mail lay unread for eleven days and the owner was told so twice. So
  register, join and join-room refuse it before anything is made or said in Discord; leaving still works,
  and `list` names the ones registered before.
- Claude: a helper runs with the main conversation's id. Seen 12-17: one read 33 messages, nine of
  which the main conversation never saw. `read --peek` looks without counting as read; the panel's
  guard (tests/mod/panel.test.tsx) holds helpers to it.

All ids are made up; nothing goes to Discord.

    python -m unittest tests.test_helper_tags -v
"""
import io
import json
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_read_backlog as backlog  # noqa: E402

from tests.test_codex_lost_mark import Lost  # noqa: E402
from tests.test_codex_wake import CHANNEL, SID, Args, bridge, room  # noqa: E402

SPAWNED = json.dumps({"subagent": {"thread_spawn": {"parent_thread_id": "p", "depth": 1, "agent_nickname": "N"}}})
OTHER_KIND = json.dumps({"subagent": {"other": "review"}})


class CodexHelper(Lost):
    def setUp(self):
        super().setUp()
        self.kept = {n: getattr(bridge, n) for n in ("token_for", "seed_cursors", "check_channel", "join_room")}
        self.kept_room = {n: getattr(room, n) for n in ("cmd_roster", "cmd_leave_room")}
        self.did = []

        def did(what):
            return lambda *a, **k: self.did.append(what) or 0
        for name in self.kept:
            setattr(bridge, name, did(name))
        for name in self.kept_room:
            setattr(room, name, did(name))

    def tearDown(self):
        for name, was in self.kept.items():
            setattr(bridge, name, was)
        for name, was in self.kept_room.items():
            setattr(room, name, was)
        super().tearDown()

    def ask(self, action):
        return bridge.roster(SimpleNamespace(action=action, side="codex", session=SID, label="Codex-新", threads=CHANNEL,
                                             new_thread=["新的串"], note="", quiet=True))

    def test_only_what_codex_says_is_a_helper_is_one(self):
        for source, is_one in ((SPAWNED, True), (OTHER_KIND, True), ("vscode", False), ("exec", False), (None, False),
                               ("{broken", False), ("[]", False), ('{"custom": 1}', False)):
            self.threads(source=source)
            self.assertIs(bridge.helper(SID), is_one, source)
        for kind, is_one in (("subagent", True), ("user", False), (None, False)):  # newer versions say it here
            self.threads(source="vscode", thread_source=kind)
            self.assertIs(bridge.helper(SID), is_one, kind)
        self.threads(source=SPAWNED, id="another")
        self.assertFalse(bridge.helper(SID), "not in the list: not known, never refused")
        self.assertFalse(bridge.helper(""))

    def test_a_helper_gets_no_tag_and_nothing_is_done_in_discord(self):
        self.threads(source=SPAWNED)
        before = (room.ROOT / "registry.json").read_text("utf-8")
        for action in ("register", "join", "join-room"):
            with self.assertRaisesRegex(ValueError, "子代理.*交回開你的那個對話"):
                self.ask(action)
        self.assertEqual(self.did, [], "refused before a thread is made or a token is read")
        self.assertEqual((room.ROOT / "registry.json").read_text("utf-8"), before)

    def test_a_helper_registered_before_can_still_leave(self):
        self.threads(source=SPAWNED)
        self.assertEqual(self.ask("leave-room"), 0)
        self.assertEqual(self.ask("part"), 0)
        self.assertEqual(self.did, ["cmd_leave_room", "cmd_roster"])

    def test_an_ordinary_conversation_registers_as_before(self):
        self.ask("join-room")
        self.assertIn("join_room", self.did)

    def test_the_list_names_the_helpers_registered_before(self):
        def said():
            out = io.StringIO()
            with redirect_stdout(out):
                bridge.listed(SimpleNamespace(action="list"))
            return out.getvalue()
        self.assertEqual(said(), "")
        self.threads(source=SPAWNED)
        self.assertRegex(said(), r"\[Codex\] 是另一個對話開的子代理，叫不醒。.*先問擁有者.*leave-room --session " + SID)

    def test_a_helpers_step_is_not_the_main_conversations(self):
        self.event("turn-1")
        self.assertIsNotNone(bridge.registered_event(Args()))
        read = room.read_event
        room.read_event = lambda: {**read(), "agent_id": "agent-1"}
        self.assertIsNone(bridge.registered_event(Args()), "it carries the id of the conversation that started it")


class Peek(backlog.Fixture):
    def look(self, *more):
        """`read` as a command of the conversation backlog.TALK."""
        out = io.StringIO()
        argv, sys.argv = sys.argv, ["ai_room.py", "read", "--thread", backlog.T1, *more]
        env = backlog.patch.dict(backlog.os.environ, {"CLAUDE_CODE_SESSION_ID": backlog.TALK})
        try:
            with env, redirect_stdout(out):
                self.assertIn(self.core.main(), (0, None))
        finally:
            sys.argv = argv
        return out.getvalue()

    def marks(self):
        folder = self.home / "state" / "read"
        return sorted(p.read_text("utf-8") for p in folder.glob("*.json")) if folder.is_dir() else []

    def test_a_look_shows_the_messages_and_marks_nothing(self):
        self.say(backlog.T1, "給主對話的")
        before = self.marks()
        self.assertIn("給主對話的", self.look("--peek"))
        self.assertEqual(self.marks(), before)
        self.assertFalse((self.home / "state" / "acks-claude.jsonl").exists(), "the hourglass stays")
        self.assertIn("給主對話的", self.look())
        self.assertNotEqual(self.marks(), before, "without --peek it counts, as before")
        self.assertTrue((self.home / "state" / "acks-claude.jsonl").exists())


if __name__ == "__main__":
    unittest.main()
