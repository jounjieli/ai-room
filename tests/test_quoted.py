"""Forwards and replies: the words, pictures and files they carry are read and fetched like a
message's own, and two files with one name never overwrite each other. Fake Discord, fake ids."""

import contextlib
import io
import os
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

os.environ.setdefault("AI_ROOM_HOME", tempfile.mkdtemp(prefix="airoom-quoted-"))
REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO / "core"), str(REPO / "codex")]

import ai_room as room
import ai_room_codex as bridge

THREAD = "200000000000000003"
OTHER = "200000000000000005"
JJ = "300000000000000001"
BOT = "400000000000000001"


def att(aid, name, channel=THREAD, size=3):
    return {"id": aid, "filename": name, "size": size,
            "url": f"https://cdn.discordapp.com/attachments/{channel}/{aid}/{name}?ex=1"}


def msg(mid, content="", attachments=(), author=JJ, **extra):
    m = {"id": mid, "channel_id": THREAD, "type": 0, "content": content, "timestamp": "2025-02-03T04:05:06Z",
         "author": {"id": author, "username": "jj" if author == JJ else "bot"},
         "attachments": list(attachments)}
    m.update(extra)
    return m


def forward(mid, text, attachments):
    """What Discord sends for a forward: no words of its own, the copy in a snapshot, and the
    copied files already uploaded again into the thread the forward is in."""
    return msg(mid, flags=16384,
               message_reference={"type": 1, "channel_id": OTHER, "message_id": "500000000000000900"},
               message_snapshots=[{"message": {"content": text, "attachments": list(attachments)}}])


def reply(mid, text, original):
    return msg(mid, text, type=19, referenced_message=original,
               message_reference={"type": 0, "channel_id": THREAD,
                                  "message_id": original["id"] if original else "500000000000000777"})


FWD = forward("500000000000000010", "這張有問題", [att("600000000000000001", "image.png"),
                                                    att("600000000000000002", "image.png")])
ORIGINAL = msg("500000000000000020", "[Bot]→[JJ]：結果在這", [att("600000000000000003", "report.html")], author=BOT)
REPLY = reply("500000000000000021", "這張不對", ORIGINAL)
GONE = reply("500000000000000022", "這張呢", None)
REPLY_TO_FWD = reply("500000000000000023", "看這個", FWD)


def read(page):
    out = io.StringIO()
    with contextlib.ExitStack() as ctx:
        ctx.enter_context(patch.object(room, "token_for", return_value="t"))
        ctx.enter_context(patch.object(room, "check_channel"))
        ctx.enter_context(patch.object(room, "_mark_read"))
        ctx.enter_context(patch.object(room, "config", return_value={"main": THREAD}))
        ctx.enter_context(patch.object(room, "api", return_value=list(reversed(page))))
        ctx.enter_context(contextlib.redirect_stdout(out))
        room.cmd_read(types.SimpleNamespace(side="claude", thread=THREAD, limit=20, session=None))
    return out.getvalue()


class Read(unittest.TestCase):
    def test_a_forward_shows_its_words_files_and_where_from(self):
        shown = read([FWD])
        self.assertIn("轉發自 <#200000000000000005>", shown)
        self.assertIn("這張有問題", shown)
        self.assertIn("+2附件", shown)
        self.assertIn(f"download --message {FWD['id']}", shown)

    def test_a_reply_shows_the_whole_original_when_it_is_not_on_the_page(self):
        shown = read([REPLY])
        self.assertIn("回覆 bot 的 500000000000000020 +1附件：[Bot]→[JJ]：結果在這", shown)

    def test_a_reply_points_up_when_the_original_is_on_the_page(self):
        shown = read([ORIGINAL, REPLY])
        self.assertIn("回覆上面 500000000000000020（bot +1附件）", shown)
        self.assertEqual(shown.count("結果在這"), 1)

    def test_a_reply_to_a_deleted_message_says_so(self):
        self.assertIn("原訊息已刪除或讀不到", read([GONE]))

    def test_a_reply_to_a_forward_shows_the_forwarded_copy(self):
        shown = read([REPLY_TO_FWD])
        self.assertIn("回覆的轉發自 <#200000000000000005>", shown)
        self.assertIn("這張有問題", shown)

    def test_a_plain_message_is_shown_as_before(self):
        shown = read([msg("500000000000000030", "hello", [att("600000000000000009", "a.txt")])])
        self.assertNotIn("↳", shown)
        self.assertIn("(id: 500000000000000030 +1附件): hello", shown)


class Names(unittest.TestCase):
    def test_two_pictures_with_one_name_get_two_names(self):
        names = [f["name"] for f in room.message_files(FWD, THREAD)]
        self.assertEqual(names, ["fwd-image.png", "fwd-2-image.png"])

    def test_names_differ_only_in_case_still_count_as_the_same(self):
        m = msg("500000000000000040", attachments=[att("600000000000000011", "IMAGE.png"),
                                                   att("600000000000000012", "image.png")])
        self.assertEqual([f["name"] for f in room.message_files(m, THREAD)], ["IMAGE.png", "2-image.png"])

    def test_a_message_s_own_files_keep_their_old_names(self):
        self.assertEqual([f["name"] for f in room.message_files(ORIGINAL, THREAD)], ["report.html"])

    def test_a_reply_brings_the_original_s_files_marked_as_such(self):
        files = room.message_files(REPLY_TO_FWD, THREAD)
        self.assertEqual([f["name"] for f in files], ["re-fwd-image.png", "re-fwd-2-image.png"])
        self.assertEqual(room.message_files(REPLY_TO_FWD, THREAD), files)  # same names every time


class _Body:
    def __init__(self, data):
        self.data = data

    def read(self, n=-1):
        return self.data

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class Download(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="airoom-quoted-files-"))
        self.files = patch.object(room, "FILES", self.dir)
        self.files.start()
        self.addCleanup(self.files.stop)

    def test_claude_fetches_both_forwarded_pictures_without_overwriting(self):
        bodies = {a["url"]: a["id"].encode()[-3:] for a in FWD["message_snapshots"][0]["message"]["attachments"]}
        with contextlib.ExitStack() as ctx:
            ctx.enter_context(patch.object(room, "token_for", return_value="t"))
            ctx.enter_context(patch.object(room, "check_channel"))
            ctx.enter_context(patch.object(room, "api", return_value=FWD))
            ctx.enter_context(patch("urllib.request.urlopen", side_effect=lambda req, timeout: _Body(bodies[req.full_url])))
            ctx.enter_context(contextlib.redirect_stdout(io.StringIO()))
            room.cmd_download(types.SimpleNamespace(side="claude", thread=THREAD, message=FWD["id"], session=None))
        got = sorted(p.name for p in (self.dir / THREAD).iterdir())
        self.assertEqual(got, [f"{FWD['id']}-fwd-2-image.png", f"{FWD['id']}-fwd-image.png"])
        self.assertNotEqual((self.dir / THREAD / got[0]).read_bytes(), (self.dir / THREAD / got[1]).read_bytes())

    def codex(self, message, attachment):
        opener = types.SimpleNamespace(open=lambda req, timeout: _Body(b"abc"))
        with contextlib.ExitStack() as ctx:
            ctx.enter_context(patch.object(room, "api", return_value=message))
            ctx.enter_context(patch.object(bridge, "build_opener", return_value=opener))
            ctx.enter_context(contextlib.redirect_stdout(io.StringIO()))
            return bridge.download(types.SimpleNamespace(message=message["id"], attachment=attachment), "t", THREAD)

    def test_codex_lists_the_choices_when_a_forward_has_several(self):
        with self.assertRaises(ValueError) as caught:
            self.codex(FWD, None)
        self.assertIn("600000000000000001 fwd-image.png", str(caught.exception))
        self.assertIn("600000000000000002 fwd-2-image.png", str(caught.exception))

    def test_codex_fetches_each_forwarded_picture_to_its_own_file(self):
        self.codex(FWD, "600000000000000001")
        self.codex(FWD, "600000000000000002")
        got = sorted(p.name for p in (self.dir / "codex" / THREAD / FWD["id"]).iterdir())
        self.assertEqual(got, ["fwd-2-image.png", "fwd-image.png"])

    def test_codex_fetches_the_file_of_the_message_replied_to(self):
        self.codex(REPLY, None)
        self.assertTrue((self.dir / "codex" / THREAD / REPLY["id"] / "re-report.html").exists())

    def test_codex_still_refuses_a_url_that_is_not_that_file(self):
        odd = forward("500000000000000050", "x", [dict(att("600000000000000021", "a.png"),
                                                       url=att("600000000000000099", "a.png")["url"])])
        with self.assertRaises(ValueError):
            self.codex(odd, None)


if __name__ == "__main__":
    unittest.main()
