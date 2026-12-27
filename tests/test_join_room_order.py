"""join-room --new-thread makes its thread only once nothing can refuse the command any more
(core/ai_room.py: cmd_join_room).

The thread used to be created first and the tag and the threads checked after it: a refused command
left an empty thread in Discord, and the retry made a second one. Real commands against a fake
Discord, each test in a shared folder of its own.

    python -m unittest tests.test_join_room_order -v
"""
import importlib.util
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

REPO = Path(__file__).resolve().parent.parent
for name in ("CLAUDE_CODE_SESSION_ID", "CLAUDE_CODE_HOST_SESSION_ID", "CODEX_THREAD_ID"):
    os.environ.pop(name, None)  # where the tests run must not decide them

MAIN, ROSTER, T1, ELSEWHERE = "200000000000000001", "200000000000000002", "200000000000000003", "200000000000000009"
GONE = "200000000000000777"
ME = "33333333-aaaa-4bbb-8ccc-00000000000a"
OTHER = "33333333-aaaa-4bbb-8ccc-00000000000b"


class JoinRoom(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="airoom-joinorder-"))
        self.addCleanup(shutil.rmtree, self.home, True)
        with patch.dict(os.environ, {"AI_ROOM_HOME": str(self.home)}):
            spec = importlib.util.spec_from_file_location("ai_room_joinorder", REPO / "core" / "ai_room.py")
            self.core = c = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(c)
        (self.home / "config.json").write_text(json.dumps({
            "guild": "1", "main": MAIN, "humans": ["300000000000000001"], "machine": "T", "roster_thread": ROSTER,
            "sides": {"claude": {"bot_id": "400000000000000001", "token_file": ""}}}), "utf-8")
        self.registry([{"side": "claude", "session": OTHER, "label": "Claude-乙", "aliases": ["監督"], "threads": ["main"]}])
        self.calls, self.made = [], []
        c.token_for = lambda side: "tok"
        c.api = self.api
        c.sync_roles = lambda side, force=False: None

    def registry(self, sessions):
        (self.home / "registry.json").write_text(json.dumps({"version": 1, "sessions": sessions}, ensure_ascii=False), "utf-8")

    # -- a fake Discord ------------------------------------------------------------------------

    def api(self, token, method, path, body=None, files=None):
        self.calls.append((method, path, body))
        if method == "POST" and path == f"/channels/{MAIN}/threads":
            self.made.append(f"20000000000000010{len(self.made) + 1}")
            return {"id": self.made[-1], "name": body["name"]}
        if method != "GET":
            return {"id": "999"}
        if path == f"/channels/{ROSTER}/messages?limit=50":  # what another computer published
            return [{"id": "1", "content": "[PC2-claude-名冊]→[JJ]：PC2 的 Claude 對話\n- 呼叫 @Claude-別台｜參加 主頻道"}]
        if path.startswith("/guilds/1/threads/active"):
            return {"threads": []}
        under = {T1: MAIN, ELSEWHERE: "999", **{made: MAIN for made in self.made}}
        channel = path.split("/")[2]
        if path == f"/channels/{channel}" and channel in under:
            return {"id": channel, "parent_id": under[channel], "name": "串"}
        raise RuntimeError('Discord 404: {"message": "Unknown Channel", "code": 10003}')

    def threads_made(self):
        return [body["name"] for method, path, body in self.calls if method == "POST" and path.endswith("/threads")]

    def join(self, label=None, threads="", new=("12-17 新任務",), quiet=False, session=ME):
        """(what it was refused with or None, what it printed)."""
        out = io.StringIO()
        try:
            with redirect_stdout(out):
                self.core.cmd_join_room(SimpleNamespace(side="claude", session=session, threads=threads,
                                                        new_thread=list(new) if new else None, label=label,
                                                        note="", quiet=quiet))
        except SystemExit as refused:
            return str(refused.code), out.getvalue()
        return None, out.getvalue()

    def refused(self, word, **how):
        """The command is refused, saying `word`, and has made and written nothing."""
        self.calls.clear()
        why, _ = self.join(**how)
        self.assertIsNotNone(why, "the command is refused")
        self.assertIn(word, why)
        self.assertEqual(self.threads_made(), [], "a refused command creates no thread")
        self.assertEqual([c[:2] for c in self.calls if c[0] != "GET"], [], "and writes nothing else to Discord")

    # -- refused: each of these left a thread behind before ------------------------------------------

    def test_a_tag_someone_here_already_has(self):
        self.refused("已經有人用了", label="Claude-乙")
        self.refused("已經有人用了", label="監督")  # someone's alias
        self.assertIsNone(self.core.find("claude", ME))

    def test_a_tag_that_cannot_be_one(self):
        self.refused("名牌不能是", label="全部")
        self.refused("名牌不能是", label="有 空白")

    def test_a_tag_another_computer_already_uses(self):
        self.refused("別台電腦已經有人用了", label="Claude-別台")

    def test_a_thread_id_of_the_wrong_form(self):
        self.refused("討論串編號格式不對", label="Claude-甲", threads="main,12345")

    def test_a_thread_that_cannot_be_read(self):
        self.refused("讀不到討論串", label="Claude-甲", threads=GONE)

    def test_a_thread_that_is_not_under_the_room(self):
        self.refused("不是 #ai-room 底下的討論串", label="Claude-甲", threads=ELSEWHERE)

    def test_an_id_with_a_blank_around_it_or_of_blanks_alone(self):
        """Codex's review of cf364ea: an id pasted with a blank after it was taken and written, and the
        entry it made was no conversation's. Refused before anything is made, by join-room and register."""
        before = (self.home / "registry.json").read_bytes()
        for sid in (ME + " ", " " + ME, "   ", ME + "\t"):
            self.refused("前後帶了空白", label="Claude-甲", session=sid)
            with self.assertRaises(SystemExit) as refused:
                self.core.cmd_roster(SimpleNamespace(action="register", side="claude", session=sid,
                                                     label="Claude-甲", threads="", note=""))
            self.assertIn("前後帶了空白", str(refused.exception.code))
        self.assertEqual((self.home / "registry.json").read_bytes(), before, "nothing was written")

    def test_an_entry_put_on_with_a_blank_is_taken_off_by_its_id_as_written(self):
        """What an older build wrote can still be removed, and only that entry: leave-room finds a
        conversation by its id exactly, so the one registered without the blank stays."""
        self.registry([{"side": "claude", "session": ME, "label": "Claude-甲", "threads": ["main"]},
                       {"side": "claude", "session": ME + " ", "label": "Claude-貼錯", "threads": ["main"]}])
        with redirect_stdout(io.StringIO()) as out:
            self.core.cmd_leave_room(SimpleNamespace(side="claude", session=ME + " ", quiet=True))
        self.assertIn("[Claude-貼錯] 已離開", out.getvalue())
        left = json.loads((self.home / "registry.json").read_text("utf-8"))["sessions"]
        self.assertEqual([(e["session"], e["label"]) for e in left], [(ME, "Claude-甲")])

    def typed(self, *argv, here=ME):
        """The command as typed, through the parser, in a conversation whose id is `here`:
        (what it was refused with or None, what it printed)."""
        out = io.StringIO()
        with patch.object(sys, "argv", ["ai_room.py", *argv, "--side", "claude"]), \
                patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": here}), redirect_stdout(out):
            try:
                self.core.main()
            except SystemExit as refused:
                return str(refused.code), out.getvalue()
        return None, out.getvalue()

    def test_a_session_written_with_nothing_after_it_is_not_this_conversation(self):
        """Codex's review of 0191243: `--session=` (a script's variable that is empty) was read as
        left out, and the command went on with the conversation it ran in: register changed its tag
        and threads, join-room --new-thread made a thread, leave-room --quiet took its entry off, each
        ending with 0. Refused as typed, before Discord is asked or anything is written."""
        self.registry([{"side": "claude", "session": ME, "label": "Claude-甲", "threads": ["main", T1]}])
        before = (self.home / "registry.json").read_bytes()
        for argv in (["register", "--session=", "--label", "Claude-改"],
                     ["register", "--session", "", "--label", "Claude-改"],
                     ["join-room", "--session=", "--new-thread", "12-26 不該開"],
                     ["leave-room", "--session=", "--quiet"],
                     ["leave", "--session="], ["join", "--session=", "--threads", T1],
                     ["part", "--session=", "--threads", T1], ["list", "--session="]):
            self.calls.clear()
            why, said = self.typed(*argv)
            self.assertIsNotNone(why, argv)
            self.assertIn("--session 後面是空的", why, argv)
            self.assertEqual((self.calls, said), ([], ""), argv)
            self.assertEqual((self.home / "registry.json").read_bytes(), before, argv)

    def test_a_session_left_out_is_this_conversation_and_one_with_a_blank_is_for_the_command(self):
        """What the refusal above must not change. Left out: the conversation the command runs in,
        as before. Blanks only, or one around the id: not refused by the parser, so register and
        join-room say why themselves and leave-room still takes off what an older build wrote."""
        self.registry([{"side": "claude", "session": ME, "label": "Claude-甲", "threads": ["main"]},
                       {"side": "claude", "session": ME + " ", "label": "Claude-貼錯", "threads": ["main"]}])
        why, _ = self.typed("register", "--session", "   ", "--label", "Claude-改")
        self.assertIn("前後帶了空白", why)
        why, said = self.typed("leave-room", "--session", ME + " ", "--quiet")
        self.assertEqual((why, "[Claude-貼錯] 已離開" in said), (None, True), said)
        why, said = self.typed("leave-room", "--quiet")
        self.assertEqual((why, "[Claude-甲] 已離開" in said), (None, True), said)
        self.assertEqual(json.loads((self.home / "registry.json").read_text("utf-8"))["sessions"], [])

    def test_the_registry_being_updated_by_someone_else(self):
        held = self.core.try_lock(self.core.STATE / "registry.lock")
        self.addCleanup(held.close)
        with patch.object(self.core.time, "sleep", lambda seconds: None):
            self.refused("名冊正在被別的對話更新", label="Claude-甲")

    def test_a_registered_conversation_adding_a_thread_that_does_not_pass(self):
        self.registry([{"side": "claude", "session": ME, "label": "Claude-甲", "threads": ["main"]}])
        self.refused("討論串編號格式不對", threads="12345")
        self.assertEqual(self.core.find("claude", ME)["threads"], ["main"], "its entry is as it was")

    # -- and the command that passes ------------------------------------------------------------------

    def test_a_refused_command_tried_again_makes_one_thread(self):
        self.refused("已經有人用了", label="Claude-乙")
        self.calls.clear()
        why, said = self.join(label="Claude-甲", threads=f"main,{T1}")
        self.assertIsNone(why, said)
        self.assertEqual(self.threads_made(), ["12-17 新任務"], "one thread, made by the command that passed")
        entry = self.core.find("claude", ME)
        self.assertEqual((entry["label"], entry["threads"]), ("Claude-甲", ["main", T1, "200000000000000101"]))
        self.assertIn("已加入", said)
        told = [body["content"] for method, path, body in self.calls
                if method == "POST" and path == f"/channels/{MAIN}/messages"]
        self.assertEqual(len(told), 1)
        self.assertIn("開了新討論串「12-17 新任務」（200000000000000101）", told[0])
        made = [i for i, c in enumerate(self.calls) if c[0] == "POST" and c[1].endswith("/threads")][0]
        checked = [i for i, c in enumerate(self.calls) if c[:2] == ("GET", f"/channels/{T1}")][0]
        self.assertLess(checked, made, "the thread it asked to follow was looked at before anything was made")

    def test_a_registered_conversation_opens_threads_and_follows_them(self):
        self.registry([{"side": "claude", "session": ME, "label": "Claude-甲", "threads": ["main"], "note": "原本的"}])
        why, said = self.join(new=("甲", "乙"), quiet=True)
        self.assertIsNone(why, said)
        self.assertEqual(self.threads_made(), ["甲", "乙"])
        entry = self.core.find("claude", ME)
        self.assertEqual((entry["threads"], entry["note"]), (["main", "200000000000000101", "200000000000000102"], "原本的"))

    def test_without_a_new_thread_nothing_is_made(self):
        why, said = self.join(label="Claude-甲", new=None, quiet=True)
        self.assertIsNone(why, said)
        self.assertEqual((self.threads_made(), self.core.find("claude", ME)["threads"]), ([], ["main"]))


if __name__ == "__main__":
    unittest.main()
