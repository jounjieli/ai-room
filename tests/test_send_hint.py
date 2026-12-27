"""After `send` posted a message: one extra line for each named recipient that is registered on this
computer and has not joined that channel or thread (core/ai_room.py: unjoined_lines), on stdout after
the receipt on the Claude side, on stderr on the Codex side (its stdout stays one JSON object). Each
test in a shared folder of its own, against a fake Discord.

    python -m unittest tests.test_send_hint -v
"""
import importlib.util
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

REPO = Path(__file__).resolve().parent.parent
for name in ("CLAUDE_CODE_SESSION_ID", "CLAUDE_CODE_HOST_SESSION_ID", "CODEX_THREAD_ID"):
    os.environ.pop(name, None)  # where the tests run must not decide them

GUILD, MAIN, T1, T2 = "100000000000000001", "200000000000000001", "200000000000000003", "200000000000000006"
JJ, CL, CX = "300000000000000001", "400000000000000001", "400000000000000002"
ME = "11111111-aaaa-4bbb-8ccc-00000000000a"
PEER = "11111111-aaaa-4bbb-8ccc-00000000000b"
CODEX = "22222222-aaaa-4bbb-8ccc-000000000001"


def line(label, where="這個串"):
    """What the sender is told of a conversation of this computer its message names exactly, where
    that conversation has not joined (THE DIRECT NAME: it is woken by this one message)."""
    return f"{label} 沒有加入{where}：這一則寫了它的名牌，會叫醒它；之後沒寫它名牌的訊息它收不到，要它一直跟，請它加入。"


def near(label, where="這個串"):
    return f"{label} 沒有加入{where}，訊息裡寫的又不是它完整的名牌，不會被叫醒；要叫它，把名牌寫完整再發一次。"


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Fixture(unittest.TestCase):
    """The core and the Codex program, loaded for this test alone, with their shared folder in a
    temporary one; Discord is `self.api`, which records every call."""

    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="airoom-hint-"))
        self.addCleanup(shutil.rmtree, self.home, True)
        path = list(sys.path)
        with patch.dict(os.environ, {"AI_ROOM_HOME": str(self.home)}):
            self.core = load_module("ai_room_hint", REPO / "core" / "ai_room.py")
            with patch.dict(sys.modules, {"ai_room": self.core}):
                self.codex = load_module("ai_room_codex_hint", REPO / "codex" / "ai_room_codex.py")
        sys.path[:] = path  # the Codex program put the shared folder on it
        self.cfg = {"guild": GUILD, "main": MAIN, "humans": [JJ], "allow": [JJ, CL, CX], "machine": "T",
                    "sides": {"claude": {"bot_id": CL, "token_file": ""}, "codex": {"bot_id": CX, "token_file": ""}}}
        (self.home / "config.json").write_text(json.dumps(self.cfg), "utf-8")
        self.calls = []
        self.core.token_for = lambda side: "tok"
        self.core.api = self.api
        self.registry([
            {"side": "claude", "session": ME, "label": "Claude-甲", "threads": ["main", T1, T2]},
            {"side": "claude", "session": PEER, "label": "Claude-乙", "aliases": ["審查"], "threads": ["main", T1]},
            {"side": "codex", "session": CODEX, "label": "Codex-丙", "threads": [T2]},
        ])

    def registry(self, sessions):
        (self.home / "registry.json").write_text(json.dumps({"version": 1, "sessions": sessions},
                                                            ensure_ascii=False), "utf-8")

    def api(self, token, method, path, body=None, files=None):
        self.calls.append((method, path, (body or {}).get("content")))
        if method == "POST":
            return {"id": "900000000000000001"}
        channel = path.split("/")[2]
        return ({"id": MAIN, "guild_id": GUILD, "type": 0} if channel == MAIN
                else {"id": channel, "guild_id": GUILD, "parent_id": MAIN, "type": 11})

    def posted(self):
        return [(path, content) for method, path, content in self.calls if method == "POST"]

    def send(self, *argv, sid=ME):
        """`send` typed in a Claude conversation: (exit code, stdout lines, stderr)."""
        out, err = io.StringIO(), io.StringIO()
        with patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": sid}), \
                patch.object(sys, "argv", ["ai_room.py", "send", *argv]), redirect_stdout(out), redirect_stderr(err):
            try:
                code = self.core.main()
            except SystemExit as stop:
                code = stop.code
        return code, out.getvalue().splitlines(), err.getvalue()

    def codex_send(self, *argv, sid=CODEX):
        """`send` typed in a Codex conversation: (exit code, stdout, stderr lines)."""
        out, err = io.StringIO(), io.StringIO()
        # main() sets its streams to UTF-8: these stand in for them
        out.reconfigure = err.reconfigure = lambda **kw: None
        with patch.dict(os.environ, {"CODEX_THREAD_ID": sid}), \
                patch.object(sys, "argv", ["ai_room_codex.py", "send", *argv]), \
                patch.object(self.codex, "config", lambda: self.cfg), \
                patch.object(self.codex, "identity", lambda: ("tok", {"id": CX})), \
                patch.object(self.codex, "check_channel", lambda token, channel: None), \
                patch.object(self.codex, "discord_api", self.api), \
                patch.object(sys, "stdout", out), patch.object(sys, "stderr", err):
            code = self.codex.main()
        return code, out.getvalue(), err.getvalue().splitlines()


class ClaudeSide(Fixture):
    RECEIPT = "已送出（channel {}，id 900000000000000001）"

    def test_a_recipient_that_joined_gets_no_line(self):
        code, out, err = self.send("請看", "--to", "Claude-乙", "--thread", T1)
        self.assertEqual((code, out, err), (0, [self.RECEIPT.format(T1)], ""))

    def test_a_recipient_that_has_not_joined_gets_one_line(self):
        code, out, err = self.send("請看", "--to", "Claude-乙", "--thread", T2)
        self.assertEqual((code, out, err), (0, [self.RECEIPT.format(T2), line("Claude-乙")], ""))
        self.assertEqual(self.posted(), [(f"/channels/{T2}/messages", "[Claude-甲]→[Claude-乙]：請看")],
                         "the message was posted all the same")

    def test_an_alias_names_it_too(self):
        code, out, _ = self.send("請看", "--to", "審查", "--thread", T2)
        self.assertEqual((code, out), (0, [self.RECEIPT.format(T2), line("Claude-乙")]))
        self.assertEqual(self.send("請看", "--to", "審查", "--thread", T1)[1], [self.RECEIPT.format(T1)])

    def test_named_twice_it_is_said_once(self):
        code, out, _ = self.send("請看", "--to", "Claude-乙,審查,Claude-乙", "--thread", T2)
        self.assertEqual(out, [self.RECEIPT.format(T2), line("Claude-乙")])

    def test_everyone_gets_no_line(self):
        for to in (("--to", "全部"), ()):
            with self.subTest(to=to):
                code, out, err = self.send("大家看", *to, "--thread", T2)
                self.assertEqual((code, out, err), (0, [self.RECEIPT.format(T2)], ""))

    def test_each_named_recipient_is_judged_alone(self):
        code, out, _ = self.send("請看", "--to", "Claude-乙,Codex-丙,全部", "--thread", T1)
        self.assertEqual(out, [self.RECEIPT.format(T1), line("Codex-丙")], "the other side's, on this computer")
        code, out, _ = self.send("請看", "--to", "Claude-乙,Codex-丙", "--thread", "main")
        self.assertEqual(out, [self.RECEIPT.format(MAIN), line("Codex-丙", "這個頻道")])

    def test_a_recipient_of_another_computer_gets_no_line_and_no_network(self):
        code, out, err = self.send("請看", "--to", "Claude-別台", "--thread", T2)
        self.assertEqual((code, out, err), (0, [self.RECEIPT.format(T2)], ""))
        self.assertEqual(self.calls[-1][:2], ("POST", f"/channels/{T2}/messages"), "nothing asked after the post")
        before = len(self.calls)
        with patch.object(self.core, "api", lambda *a, **k: self.fail("the network was used")):
            self.assertEqual(self.core.unjoined_lines("[Claude-甲]→[Claude-別台,Claude-乙]：請看", T2),
                             [line("Claude-乙")])
        self.assertEqual(len(self.calls), before)

    def test_the_owner_gets_no_line(self):
        code, out, err = self.send("請決定", "--to", "JJ", "--thread", T2, "--ping")
        self.assertEqual((code, out, err), (0, [self.RECEIPT.format(T2)], ""))

    def test_the_sender_itself_gets_no_line(self):
        self.registry([{"side": "claude", "session": ME, "label": "Claude-甲", "threads": ["main"]}])
        code, out, _ = self.send("記一下", "--to", "Claude-甲", "--thread", T2)
        self.assertEqual(out, [self.RECEIPT.format(T2)])

    def test_a_name_written_only_nearly_is_told_apart(self):
        """The "@" form in other letters reads as its name for the owner; an Agent's does not wake a
        conversation that has not joined, and the sender is told so, not that it was woken."""
        self.assertEqual(self.core.unjoined_lines("@claude-乙 請看", T2), [near("Claude-乙")])
        self.assertEqual(self.core.unjoined_lines("@Claude-乙 請看", T2), [line("Claude-乙")])
        self.assertEqual(self.core.unjoined_lines("@claude-乙 請看", T1), [], "where it has joined: nothing to say")

    def test_a_tag_that_only_begins_like_another_is_not_it(self):
        code, out, _ = self.send("請看", "--to", "Claude", "--thread", T2)
        self.assertEqual(out, [self.RECEIPT.format(T2)], "Claude is not Claude-乙")

    def test_a_registry_that_will_not_read_after_the_post_says_nothing(self):
        real = self.core.api

        def post_then_break(token, method, path, body=None, files=None):
            sent = real(token, method, path, body, files)
            if method == "POST":
                (self.home / "registry.json").write_text("{ not json", "utf-8")
            return sent
        self.core.api = post_then_break
        code, out, err = self.send("請看", "--to", "Claude-乙", "--thread", T2)
        self.assertEqual((code, out, err), (0, [self.RECEIPT.format(T2)], ""))
        self.assertEqual(len(self.posted()), 1)

    def test_an_error_in_the_look_does_not_fail_the_send(self):
        for error in (OSError("held"), ValueError("bad"), SystemExit("stop")):
            with self.subTest(error=error), patch.object(self.core, "load", side_effect=error):
                code, out, err = self.send("請看", "--to", "Claude-乙", "--thread", T2, "--as", "Claude-甲")
                self.assertEqual((code, out, err), (0, [self.RECEIPT.format(T2)], ""))

    def test_the_line_comes_after_the_attachments(self):
        doc = self.home / "note.txt"
        doc.write_text("x", "utf-8")
        code, out, _ = self.send("請看", "--to", "Claude-乙", "--thread", T2, "--file", str(doc))
        self.assertEqual((code, len(out), out[0], out[2]), (0, 3, self.RECEIPT.format(T2), line("Claude-乙")))
        self.assertTrue(out[1].startswith("  附件 note.txt  SHA-256 "))


class CodexSide(Fixture):
    def test_not_joined_the_line_is_on_stderr_and_stdout_stays_one_json_object(self):
        code, out, err = self.codex_send("請看", "--to", "Claude-乙", "--thread", T2)
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out), {"channelId": T2, "id": "900000000000000001"})
        self.assertEqual(out.count("\n"), 1, "one line, one object")
        self.assertEqual(err, [line("Claude-乙")])
        self.assertEqual(self.posted(), [(f"/channels/{T2}/messages", "[Codex-丙]→[Claude-乙]：請看")])

    def test_joined_everyone_the_owner_and_another_computer_say_nothing(self):
        for to, thread in (("Claude-甲", T2), ("全部", T2), ("JJ", T2), ("Claude-別台", T2)):
            with self.subTest(to=to):
                code, out, err = self.codex_send("請看", "--to", to, "--thread", thread)
                self.assertEqual((code, err), (0, []))
                self.assertEqual(json.loads(out)["channelId"], thread)

    def test_an_alias_and_several_recipients(self):
        code, out, err = self.codex_send("請看", "--to", "審查,Claude-甲", "--thread", T2)
        self.assertEqual((code, err), (0, [line("Claude-乙")]))

    def test_a_registry_that_will_not_read_after_the_post_says_nothing(self):
        real = self.api

        def post_then_break(token, method, path, body=None, files=None):
            sent = real(token, method, path, body, files)
            if method == "POST":
                (self.home / "registry.json").write_text("{ not json", "utf-8")
            return sent
        self.api = post_then_break
        code, out, err = self.codex_send("請看", "--to", "Claude-乙", "--thread", T2)
        self.assertEqual((code, err), (0, []))
        self.assertEqual(json.loads(out), {"channelId": T2, "id": "900000000000000001"})

    def test_an_error_or_an_older_core_does_not_fail_the_send(self):
        for error in (OSError("held"), AttributeError("no such name in an older shared core"), SystemExit("stop")):
            with self.subTest(error=error), patch.object(self.core, "unjoined_lines", side_effect=error):
                code, out, err = self.codex_send("請看", "--to", "Claude-乙", "--thread", T2)
                self.assertEqual((code, err), (0, []))
                self.assertEqual(json.loads(out)["id"], "900000000000000001")
        real = self.core.unjoined_lines
        del self.core.unjoined_lines
        self.addCleanup(setattr, self.core, "unjoined_lines", real)
        code, out, err = self.codex_send("請看", "--to", "Claude-乙", "--thread", T2)
        self.assertEqual((code, err), (0, []))
        self.assertEqual(json.loads(out)["id"], "900000000000000001")


if __name__ == "__main__":
    unittest.main()
