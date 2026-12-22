"""Codex `download` of an attachment whose file is already there (codex/ai_room_codex.py: download).

It used to fail with [WinError 183] and print no path. The same content there already is a normal
success with that file's path; a different file of that name stays, and the new one is kept beside
it under the next free name. Fake Discord, fake ids.

    python -m unittest tests.test_codex_download_again -v
"""
import contextlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

os.environ.setdefault("AI_ROOM_HOME", tempfile.mkdtemp(prefix="airoom-again-"))
REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO / "core"), str(REPO / "codex")]

import ai_room as room  # noqa: E402
import ai_room_codex as bridge  # noqa: E402

THREAD = "200000000000000003"
MESSAGE = {"id": "500000000000000071", "channel_id": THREAD, "type": 0, "content": "", "timestamp": "2025-02-03T04:05:06Z",
           "author": {"id": "300000000000000001", "username": "jj"},
           "attachments": [{"id": "600000000000000041", "filename": "report.html", "size": 3,
                            "url": f"https://cdn.discordapp.com/attachments/{THREAD}/600000000000000041/report.html?ex=1"}]}


class _Body:
    def __init__(self, data):
        self.data, self.headers = data, {}

    def read(self, n=-1):
        return self.data if n < 0 else self.data[:n]

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class DownloadAgain(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="airoom-again-files-"))
        self.files = patch.object(room, "FILES", self.dir)
        self.files.start()
        self.addCleanup(self.files.stop)
        self.folder = self.dir / "codex" / THREAD / MESSAGE["id"]

    def download(self, content):
        """What the command printed (its one JSON object), the attachment's file holding `content`."""
        opener = types.SimpleNamespace(open=lambda req, timeout: _Body(content))
        out = io.StringIO()
        with contextlib.ExitStack() as ctx:
            ctx.enter_context(patch.object(room, "api", side_effect=lambda t, method, path, *x: MESSAGE))
            ctx.enter_context(patch.object(bridge, "build_opener", return_value=opener))
            ctx.enter_context(contextlib.redirect_stdout(out))
            code = bridge.download(types.SimpleNamespace(message=MESSAGE["id"], attachment=None), "t", THREAD)
        self.assertEqual(code, 0)
        return json.loads(out.getvalue())

    def kept(self):
        return {p.name: p.read_bytes() for p in self.folder.iterdir()}

    def test_downloaded_before_is_a_normal_success_with_the_same_path(self):
        first = self.download(b"abc")
        self.assertEqual(first["path"], str(self.folder / "report.html"))
        again = self.download(b"abc")
        self.assertEqual(again, first, "the same path, size and SHA-256 as the first time")
        self.assertEqual(self.kept(), {"report.html": b"abc"}, "one file, nothing left beside it")

    def test_a_different_file_of_that_name_stays_and_the_new_one_is_kept_beside_it(self):
        first = self.download(b"abc")
        (self.folder / "report.html").write_bytes(b"edited here since")  # the conversation worked on its copy
        second = self.download(b"abc")
        self.assertEqual(second["path"], str(self.folder / "report (2).html"), "the new path is the one printed")
        self.assertEqual((second["size"], second["sha256"]), (first["size"], first["sha256"]))
        self.assertEqual(self.kept(), {"report.html": b"edited here since", "report (2).html": b"abc"},
                         "neither is overwritten")
        third = self.download(b"abc")
        self.assertEqual(third["path"], second["path"], "downloaded again: the copy that is the same, no third file")
        other = self.download(b"something else again")
        self.assertEqual(other["path"], str(self.folder / "report (3).html"))
        self.assertEqual(sorted(self.kept()), ["report (2).html", "report (3).html", "report.html"])

    def test_a_folder_of_that_name_is_left_alone(self):
        (self.folder / "report.html").mkdir(parents=True)
        got = self.download(b"abc")
        self.assertEqual(got["path"], str(self.folder / "report (2).html"))
        self.assertTrue((self.folder / "report.html").is_dir())


if __name__ == "__main__":
    unittest.main()
