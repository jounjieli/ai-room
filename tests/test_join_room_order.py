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

    def join(self, label=None, threads="", new=("12-17 新任務",), quiet=False):
        """(what it was refused with or None, what it printed)."""
        out = io.StringIO()
        try:
            with redirect_stdout(out):
                self.core.cmd_join_room(SimpleNamespace(side="claude", session=ME, threads=threads,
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
