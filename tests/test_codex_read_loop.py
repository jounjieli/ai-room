"""A Codex conversation told 「有 N 則新訊息」 at the end of a turn is not told again after one
`read`, whatever kept that message off the newest page: more than 100 newer messages, a small
--limit, or the message was deleted (C4, X1). Through the Codex program's own `read` and its Stop
hook (`wait`), against a fake Discord. All ids are made up.

    python -m unittest tests.test_codex_read_loop -v
"""
import io
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

REPO = Path(__file__).resolve().parents[1]
HOME = Path(tempfile.mkdtemp(prefix="codex-read-loop-"))
os.environ["AI_ROOM_HOME"] = str(HOME)
sys.path.insert(0, str(REPO / "codex"))
sys.path.insert(0, str(REPO / "core"))
import ai_room as room  # noqa: E402
import ai_room_codex as bridge  # noqa: E402

SID = "00000000-0000-4000-8000-0000000000b1"
CHANNEL = "200000000000000003"
OTHERS = "300000000000000009"


class Args:
    lifetime = 604800.0
    bound_thread = None


class Loop(unittest.TestCase):
    def setUp(self):
        shutil.rmtree(HOME, ignore_errors=True)
        HOME.mkdir(parents=True)
        (HOME / "registry.json").write_text(json.dumps({"version": 1, "sessions": [
            {"side": "codex", "session": SID, "label": "Codex", "threads": [CHANNEL]}]}), "utf-8")
        os.environ["CODEX_THREAD_ID"] = SID
        self.saved = {name: getattr(bridge, name) for name in
                      ("app_wake", "config", "check_channel", "token_for", "wake_lock")}
        self.room_saved = {name: getattr(room, name) for name in
                           ("config", "api", "check_channel", "token_for", "poke", "read_event")}
        self.paths = {name: getattr(room, name) for name in ("ROOT", "REGISTRY", "CONFIG", "STATE", "FILES")}
        room.ROOT, room.REGISTRY, room.CONFIG = HOME, HOME / "registry.json", HOME / "config.json"
        room.STATE, room.FILES = HOME / "state", HOME / "files"
        bridge.config = room.config = lambda: {"main": CHANNEL, "guild": "1"}
        bridge.check_channel = room.check_channel = lambda *args: None
        bridge.token_for = room.token_for = lambda side: "fixture.test.credential"
        bridge.app_wake = lambda: "codex.exe"
        room.api = self.fake_api
        room.poke = lambda side: None
        self.msgs, self.n = [], 0
        self.out = io.StringIO()
        self.out.reconfigure = lambda **kwargs: None  # main() sets UTF-8 on its streams
        self.stdout, sys.stdout = sys.stdout, self.out

    def tearDown(self):
        sys.stdout = self.stdout
        for name, value in self.saved.items():
            setattr(bridge, name, value)
        for name, value in list(self.paths.items()) + list(self.room_saved.items()):
            setattr(room, name, value)

    def fake_api(self, token, method, path, body=None, files=None):
        one = re.fullmatch(r"/channels/(\d+)/messages/(\d+)", path)
        if one:
            for m in self.msgs:
                if m["id"] == one[2]:
                    return m
            raise RuntimeError('Discord 404: {"message": "Unknown Message", "code": 10008}')
        q = parse_qs(urlsplit(path).query)
        newest = sorted(self.msgs, key=lambda m: -int(m["id"]))
        if "before" in q:
            newest = [m for m in newest if int(m["id"]) < int(q["before"][0])]
        return newest[:min(100, int(q["limit"][0]))]

    def say(self, text, author=OTHERS):
        self.n += 1
        mid = str(int(room._snowflake_at(time.time())) + 1000 + self.n)
        self.msgs.append({"id": mid, "author": {"id": author, "username": "x"}, "content": text, "type": 0,
                          "timestamp": "2026-12-17T10:00:00+00:00"})
        return mid

    def end_turn(self, turn):
        room.read_event = lambda: {"session_id": SID, "turn_id": turn, "hook_event_name": "Stop"}
        self.out.truncate(0), self.out.seek(0)
        bridge.wait(Args())
        text = self.out.getvalue().strip()
        return json.loads(text) if text else None

    def read(self, limit):
        argv = ["ai_room_codex.py", "read", "--thread", CHANNEL, "--limit", str(limit)]
        with patch.object(sys, "argv", argv), patch.object(bridge, "bind_room", lambda: None), \
                patch.object(bridge, "identity", lambda: ("fixture.test.credential", {"id": "1"})):
            self.out.truncate(0), self.out.seek(0)
            self.assertEqual(bridge.main(), 0)
        return self.out.getvalue()

    def loop(self, newer, limit, delete=False):
        mid = self.say("[Claude]→[Codex]：for you", "400000000000000001")
        room.deliver(SID, {"channel": CHANNEL, "id": mid, "from": "claude", "tag": "Claude"})
        for i in range(newer):
            self.say(f"chatter {i}")
        if delete:
            self.msgs = [m for m in self.msgs if m["id"] != mid]
        said = self.end_turn("turn-1")
        self.assertIn("1 則新訊息", said["reason"])
        out = self.read(limit)
        self.assertIn("已被刪除" if delete else mid, out)
        for turn in ("turn-2", "turn-3"):
            self.assertIsNone(self.end_turn(turn), "not announced again")
        self.assertFalse(room.inbox_path(SID).exists() and room.inbox_path(SID).read_text("utf-8").strip())

    def test_more_than_100_newer(self):
        self.loop(newer=150, limit=100)

    def test_a_small_limit(self):
        self.loop(newer=12, limit=10)

    def test_deleted(self):
        self.loop(newer=3, limit=20, delete=True)


def tearDownModule():
    shutil.rmtree(HOME, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
