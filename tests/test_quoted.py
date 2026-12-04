"""Forwards and replies: the words, pictures and files they carry are read and fetched like a
message's own, and two files with one name never overwrite each other. Fake Discord, fake ids."""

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


def forward(mid, text, attachments, embeds=()):
    """What Discord sends for a forward: no words of its own, the copy in a snapshot, and the
    copied files already uploaded again into the thread the forward is in."""
    return msg(mid, flags=16384,
               message_reference={"type": 1, "channel_id": OTHER, "message_id": "500000000000000900"},
               message_snapshots=[{"message": {"content": text, "attachments": list(attachments),
                                               "embeds": list(embeds)}}])


LEFT_OUT = object()


def reply(mid, text, original, to=None):
    """`original` None: Discord says it is deleted. LEFT_OUT: Discord did not look it up (the
    field is missing), which it may do; `to` is then the id replied to."""
    m = msg(mid, text, type=19, message_reference={"type": 0, "channel_id": THREAD, "message_id": (
        to or (original["id"] if isinstance(original, dict) else "500000000000000777"))})
    if original is not LEFT_OUT:
        m["referenced_message"] = original
    return m


FWD = forward("500000000000000010", "這張有問題", [att("600000000000000001", "image.png"),
                                                    att("600000000000000002", "image.png")])
ORIGINAL = msg("500000000000000020", "[Bot]→[JJ]：結果在這", [att("600000000000000003", "report.html")], author=BOT)
REPLY = reply("500000000000000021", "這張不對", ORIGINAL)
GONE = reply("500000000000000022", "這張呢", None)
REPLY_TO_FWD = reply("500000000000000023", "看這個", FWD)
SKIPPED = reply("500000000000000024", "這則呢", LEFT_OUT, to=ORIGINAL["id"])
CARD = {"type": "image", "url": "https://example.com/p.png", "title": "示意圖",
        "image": {"url": "https://example.com/p.png", "proxy_url": "https://media.discordapp.net/x/p.png"}}
FWD_CARD = forward("500000000000000030", "看圖", [], [CARD])
CARD_ONLY = msg("500000000000000032", "", embeds=[CARD], author=BOT)
CUT_A = "x" * 120 + ".abcdefghijklmnopqr z"   # its extension, cut to 20, ends in a space
CUT_B = "x" * 80 + ".abcdefghijklmnopqr"      # what Windows makes of the cut A


def fake_api(page, others=None):
    """Discord's answers: the page for a list, a single message from `others` (an exception in
    there is raised, as a failed call would)."""
    others = others or {}

    def api(token, method, path, body=None, files=None):
        assert method == "GET", (method, path)
        if "?limit=" in path:
            return list(reversed(page))
        got = others[path.rsplit("/", 1)[1]]
        if isinstance(got, Exception):
            raise got
        return got
    return api


def read(page, others=None):
    out = io.StringIO()
    with contextlib.ExitStack() as ctx:
        ctx.enter_context(patch.object(room, "token_for", return_value="t"))
        ctx.enter_context(patch.object(room, "check_channel"))
        ctx.enter_context(patch.object(room, "_mark_read"))
        ctx.enter_context(patch.object(room, "config", return_value={"main": THREAD}))
        ctx.enter_context(patch.object(room, "api", side_effect=fake_api(page, others)))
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
        self.assertIn("原訊息已刪除", read([GONE]))

    def test_a_left_out_original_on_the_page_is_pointed_to(self):
        shown = read([ORIGINAL, SKIPPED])
        self.assertIn("回覆上面 500000000000000020（bot +1附件）", shown)

    def test_a_left_out_original_off_the_page_is_fetched(self):
        shown = read([SKIPPED], {ORIGINAL["id"]: ORIGINAL})
        self.assertIn("回覆 bot 的 500000000000000020 +1附件：[Bot]→[JJ]：結果在這", shown)

    def test_a_left_out_original_discord_cannot_find_is_deleted(self):
        shown = read([SKIPPED], {ORIGINAL["id"]: RuntimeError("Discord 404: Unknown Message")})
        self.assertIn("原訊息已刪除", shown)

    def test_a_left_out_original_that_fails_to_load_is_not_called_deleted(self):
        shown = read([SKIPPED], {ORIGINAL["id"]: RuntimeError("Discord 503: busy")})
        self.assertIn("原訊息現在讀不到", shown)
        self.assertNotIn("已刪除", shown)

    def test_a_picture_shown_as_an_embed_is_described_with_its_link(self):
        shown = read([FWD_CARD])
        self.assertIn("嵌入：示意圖（圖：https://example.com/p.png）", shown)
        shown = read([reply("500000000000000031", "這張", FWD_CARD)])
        self.assertIn("嵌入：示意圖", shown)

    def test_an_embedded_picture_is_seen_when_the_original_is_on_the_same_page(self):
        alone = read([reply("500000000000000033", "這張", CARD_ONLY)])
        together = read([CARD_ONLY, reply("500000000000000033", "這張", CARD_ONLY)])
        self.assertIn("https://example.com/p.png", alone)
        self.assertIn("回覆上面 500000000000000032", together)
        self.assertIn("https://example.com/p.png", together)

    def test_a_message_s_own_link_preview_without_a_picture_adds_no_line(self):
        card = {"type": "link", "url": "https://example.com/a", "title": "A page"}
        shown = read([msg("500000000000000034", "see https://example.com/a", embeds=[card])])
        self.assertNotIn("嵌入", shown)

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

    def test_names_windows_would_fold_together_are_kept_apart(self):
        m = msg("500000000000000041", attachments=[att("600000000000000013", "same.png"),
                                                   att("600000000000000014", "same.png."),
                                                   att("600000000000000015", "same.png ")])
        self.assertEqual([f["name"] for f in room.message_files(m, THREAD)],
                         ["same.png", "2-same.png", "3-same.png"])

    def test_device_names_and_empty_or_long_names_are_made_writable(self):
        m = msg("500000000000000042", attachments=[att("600000000000000016", "con.txt"),
                                                   att("600000000000000017", " . "),
                                                   att("600000000000000018", "x" * 300 + ".png")])
        names = [f["name"] for f in room.message_files(m, THREAD)]
        self.assertEqual(names[:2], ["_con.txt", "600000000000000017"])
        self.assertTrue(len(names[2]) <= 100 and names[2].endswith(".png"))
        for name in names:
            bridge.file_name(name)  # what the Codex side would refuse, it no longer gets

    def test_a_cut_extension_ending_in_a_space_is_cleaned_before_names_are_compared(self):
        m = msg("500000000000000043", attachments=[att("600000000000000019", CUT_A),
                                                   att("600000000000000020", CUT_B)])
        names = [f["name"] for f in room.message_files(m, THREAD)]
        self.assertTrue(all(not n.endswith((" ", ".")) for n in names))
        self.assertEqual(len({n.casefold() for n in names}), 2)
        for name in names:
            bridge.file_name(name)

    def test_a_reply_brings_the_original_s_files_marked_as_such(self):
        files = room.message_files(REPLY_TO_FWD, THREAD)
        self.assertEqual([f["name"] for f in files], ["re-fwd-image.png", "re-fwd-2-image.png"])
        self.assertEqual(room.message_files(REPLY_TO_FWD, THREAD), files)  # same names every time


class _Body:
    def __init__(self, data, headers=None):
        self.data = data
        self.headers = headers or {}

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

    def test_claude_keeps_names_windows_would_fold_together_in_separate_files(self):
        m = msg("500000000000000041", attachments=[att("600000000000000013", "same.png"),
                                                   att("600000000000000014", "same.png."),
                                                   att("600000000000000015", "same.png ")])
        with contextlib.ExitStack() as ctx:
            ctx.enter_context(patch.object(room, "token_for", return_value="t"))
            ctx.enter_context(patch.object(room, "check_channel"))
            ctx.enter_context(patch.object(room, "api", return_value=m))
            ctx.enter_context(patch("urllib.request.urlopen",
                                    side_effect=lambda req, timeout: _Body(req.full_url.split("/")[5].encode())))
            ctx.enter_context(contextlib.redirect_stdout(io.StringIO()))
            room.cmd_download(types.SimpleNamespace(side="claude", thread=THREAD, message=m["id"], session=None))
        got = {p.name: p.read_bytes() for p in (self.dir / THREAD).iterdir()}
        self.assertEqual(len(got), 3)
        self.assertEqual(len(set(got.values())), 3)

    def codex(self, message, attachment, others=None, body=None, out=None):
        opener = types.SimpleNamespace(open=lambda req, timeout: body or _Body(b"abc"))
        with contextlib.ExitStack() as ctx:
            ctx.enter_context(patch.object(room, "api", side_effect=lambda t, method, path, *x: (
                message if path.endswith(message["id"]) else (others or {})[path.rsplit("/", 1)[1]])))
            ctx.enter_context(patch.object(bridge, "build_opener", return_value=opener))
            ctx.enter_context(contextlib.redirect_stdout(out or io.StringIO()))
            return bridge.download(types.SimpleNamespace(message=message["id"], attachment=attachment), "t", THREAD)

    def test_codex_takes_a_picture_bigger_than_the_size_discord_lists(self):
        # Discord lists the size of a smaller copy; the link gives the whole original back
        m = msg("500000000000000061", attachments=[att("600000000000000031", "image.png", size=3)])
        out = io.StringIO()
        self.codex(m, None, body=_Body(b"original", {"Content-Length": "8"}), out=out)
        self.assertEqual((self.dir / "codex" / THREAD / m["id"] / "image.png").read_bytes(), b"original")
        self.assertEqual(json.loads(out.getvalue())["size"], 8)

    def test_codex_refuses_a_file_cut_short(self):
        m = msg("500000000000000062", attachments=[att("600000000000000032", "image.png", size=3)])
        with self.assertRaises(ValueError):
            self.codex(m, None, body=_Body(b"orig", {"Content-Length": "8"}))
        self.assertFalse((self.dir / "codex" / THREAD / m["id"] / "image.png").exists())

    def test_codex_refuses_a_file_over_the_limit(self):
        m = msg("500000000000000063", attachments=[att("600000000000000033", "big.bin", size=3)])
        with patch.object(bridge, "MAX_FILE", 4), self.assertRaises(ValueError):
            self.codex(m, None, body=_Body(b"12345"))

    def test_claude_reports_the_bytes_that_came(self):
        m = msg("500000000000000064", attachments=[att("600000000000000034", "image.png", size=3)])
        out = io.StringIO()
        with contextlib.ExitStack() as ctx:
            ctx.enter_context(patch.object(room, "token_for", return_value="t"))
            ctx.enter_context(patch.object(room, "check_channel"))
            ctx.enter_context(patch.object(room, "api", return_value=m))
            ctx.enter_context(patch("urllib.request.urlopen", side_effect=lambda req, timeout: _Body(b"original")))
            ctx.enter_context(contextlib.redirect_stdout(out))
            room.cmd_download(types.SimpleNamespace(side="claude", thread=THREAD, message=m["id"], session=None))
        self.assertIn("(8 bytes)", out.getvalue())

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

    def test_codex_keeps_names_windows_would_fold_together_in_separate_files(self):
        m = msg("500000000000000041", attachments=[att("600000000000000013", "same.png"),
                                                   att("600000000000000014", "same.png."),
                                                   att("600000000000000015", "same.png ")])
        for aid in ("600000000000000013", "600000000000000014", "600000000000000015"):
            self.codex(m, aid)
        got = sorted(p.name for p in (self.dir / "codex" / THREAD / m["id"]).iterdir())
        self.assertEqual(got, ["2-same.png", "3-same.png", "same.png"])

    def test_codex_writes_a_cut_name_and_the_name_windows_makes_of_it_apart(self):
        m = msg("500000000000000043", attachments=[att("600000000000000019", CUT_A),
                                                   att("600000000000000020", CUT_B)])
        for aid in ("600000000000000019", "600000000000000020"):
            self.codex(m, aid)
        self.assertEqual(len(list((self.dir / "codex" / THREAD / m["id"]).iterdir())), 2)

    def test_codex_fetches_the_file_of_a_left_out_original(self):
        self.codex(SKIPPED, None, {ORIGINAL["id"]: ORIGINAL})
        self.assertTrue((self.dir / "codex" / THREAD / SKIPPED["id"] / "re-report.html").exists())

    def test_codex_still_refuses_a_url_that_is_not_that_file(self):
        odd = forward("500000000000000050", "x", [dict(att("600000000000000021", "a.png"),
                                                       url=att("600000000000000099", "a.png")["url"])])
        with self.assertRaises(ValueError):
            self.codex(odd, None)


class TokenFile(unittest.TestCase):
    """The owner writes the Claude side's token file by hand: Notepad, or PowerShell's ">"."""

    @classmethod
    def setUpClass(cls):
        # the Codex bridge puts its own token_for into the core it binds: read the core's own
        import importlib.util
        spec = importlib.util.spec_from_file_location("ai_room_own", REPO / "core" / "ai_room.py")
        cls.core = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.core)

    def token(self, data):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "token.env"
            path.write_bytes(data)
            with patch.object(self.core, "config", return_value={"sides": {"claude": {"token_file": str(path)}}}):
                return self.core.token_for("claude")

    def test_plain_with_a_byte_order_mark_and_utf16(self):
        line = "DISCORD_BOT_TOKEN=fixture.test.credential\r\n"
        for data in (line.encode("ascii"), b"\xef\xbb\xbf" + line.encode("ascii"), line.encode("utf-16")):
            with self.subTest(data=data[:4]):
                self.assertEqual(self.token(data), "fixture.test.credential")

    def test_settings_saved_with_a_byte_order_mark_are_read(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "config.json"
            path.write_bytes(json.dumps({"guild": "1"}).encode("utf-8-sig"))
            self.assertEqual(self.core.read_json(path, {}), {"guild": "1"})

    def test_missing_or_without_the_line_gives_nothing(self):
        self.assertEqual(self.token(b"something else\n"), "")
        with patch.object(self.core, "config", return_value={"sides": {"claude": {"token_file": "C:/no/such/file"}}}):
            self.assertEqual(self.core.token_for("claude"), "")


if __name__ == "__main__":
    unittest.main()
