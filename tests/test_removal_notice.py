"""THE NOTICE BEFORE (the owner, 12-26:「甲：拆前先通知」).

The cleaner takes a side away once its plugin looked removed from its App (seen gone twice, ten
minutes apart). When that look is wrong the owner used to find out days later. Now the cleaner says
so in the room's main channel right before it takes anything: which side of which computer, why,
what goes, how to bring it back, with a real @ of the owner. The removal itself is as it was: a
notice that cannot be sent never holds it back, a removal that is called off says nothing, and a
removal by hand says nothing. Offline (Discord is a stand-in), in isolated folders.

    python -m unittest tests.test_removal_notice -v
"""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_plugins as t  # noqa: E402

OWNER, MAIN, ROSTER = "300000000000000009", "200000000000000001", "200000000000000002"
POST = f"/channels/{MAIN}/messages"


class RemovalNotice(unittest.TestCase):
    setUp, tearDown = t.Plugins.setUp, t.Plugins.tearDown
    plugin, life, setup_room, rec, py_in = (t.Plugins.plugin, t.Plugins.life, t.Plugins.setup_room,
                                            t.Plugins.rec, t.Plugins.py_in)
    claude_app, codex_app_version, cleaner_claim = (t.Plugins.claude_app, t.Plugins.codex_app_version,
                                                    t.Plugins.cleaner_claim)

    def gone(self, side, main=MAIN, humans=(OWNER,)):
        """This side set up in a room with a main channel and an owner, then its plugin taken out of
        its App and judged removed by an always-on program (the cleaner's claim). Its plugin folder."""
        root = self.plugin("a", side)
        self.setup_room(root, side)
        cfg = {"machine": "TEST", "guild": "100000000000000001", "roster_thread": ROSTER, "humans": list(humans),
               "sides": {side: {"bot_id": "400000000000000001"}}}
        if main:
            cfg["main"] = main
        (self.room / "config.json").write_text(json.dumps(cfg), "utf-8")
        (self.room / "state" / f"roster-msg-{side}.json").write_text(json.dumps({"id": "500000000000000001"}), "utf-8")
        if side == "claude":
            self.claude_app(installed=False)
        else:
            self.codex_app_version(None)
        self.cleaner_claim(side)
        return root

    def run_with_discord(self, root, entry, fail=(), token=True, note="own", gone=False):
        """`entry` run with Discord answered by a stand-in. Its report, and every call with whether
        the side was still on the install record when the call was made. `note`: what a look at the
        roster note shows ("own": this side's Bot's, under this computer's header); `gone`: no such
        message."""
        return self.py_in(
            self.env, root,
            f"calls, fail, token, note, gone = [], {list(fail)!r}, {token!r}, {note!r}, {gone!r}",
            "def call(side, tok, method, path, body=None):",
            "    calls.append({'side': side, 'token': tok, 'method': method, 'path': path, 'body': body,",
            "                  'still': bool(p.mine_of(p.record(), side))})",
            "    if any(f in path for f in fail): raise RuntimeError('Discord 403: Missing Permissions')",
            "    if method == 'GET' and '/messages/' in path:",
            "        if gone: raise RuntimeError('Discord 404: {\"message\": \"Unknown Message\", \"code\": 10008}')",
            "        return note if note != 'own' else {'id': path.rsplit('/', 1)[1], 'channel_id': path.split('/')[2],",
            "            'author': {'id': '400000000000000001'}, 'content': '[TEST-' + side + '-名冊]→[JJ]：TEST 的對話'}",
            "p.discord_call = call; p.side_token = lambda side: ('token-' + side) if token else ''",
            f"print(json.dumps({{'report': {entry}, 'calls': calls}}, ensure_ascii=False))")

    def assert_taken(self, side, report):
        self.assertFalse(report.get("stopped") or report.get("abandoned"), report)
        self.assertNotIn(side, (self.rec() or {}).get("sides", {}) if (self.room / "plugins.json").exists() else {})

    def test_the_cleaner_says_so_before_it_takes_anything(self):
        root = self.gone("claude")
        out = self.run_with_discord(root, "p.cleanup('claude', retry_for=0)")
        report, calls = out["report"], out["calls"]
        posts = [c for c in calls if c["method"] == "POST"]
        self.assertEqual(len(posts), 1, "said once")
        first = calls[0]
        self.assertEqual((first["method"], first["path"], first["side"], first["token"]),
                         ("POST", POST, "claude", "token-claude"), "first of all, by this side's own Bot")
        self.assertTrue(first["still"], "nothing of the side was taken yet")
        said = first["body"]["content"]
        self.assertTrue(said.startswith("[TEST-系統]→[JJ]："), said)
        for part in ("Claude 外掛看起來被移除了", "相隔 10 分鐘以上連兩次", "`/dcroom-setup`", "救得回來", f"<@{OWNER}>"):
            self.assertIn(part, said)
        self.assertIn(str(self.tmp / "claude-home").replace("\\", "/"), said, "where it looked")
        self.assertIn(str(self.room / "trash").replace("\\", "/"), said, "where the token goes")
        self.assertNotIn("\\", said, "Discord eats backslashes: forward slashes, in backticks")
        self.assertEqual(first["body"]["allowed_mentions"], {"parse": [], "users": [OWNER]}, "his phone rings")
        self.assertIn(("DELETE", f"/channels/{ROSTER}/messages/500000000000000001"),
                      [(c["method"], c["path"]) for c in calls[1:]], "then the removal, as before")
        self.assertEqual(report["notice"], {"sent": True, "pinged": 1})
        self.assert_taken("claude", report)
        kept = json.loads(next((self.room / "trash").rglob("removed-claude-*.json")).read_text("utf-8"))
        self.assertEqual(kept["notice"], {"sent": True, "pinged": 1}, "the report in trash/ says it too")

    def test_the_codex_side_says_it_by_its_own_bot(self):
        root = self.gone("codex")
        out = self.run_with_discord(root, "p.cleanup('codex', retry_for=0)")
        first = out["calls"][0]
        self.assertEqual((first["method"], first["path"], first["side"], first["token"]),
                         ("POST", POST, "codex", "token-codex"))
        for part in ("Codex 外掛看起來被移除了", "「DC 平台設定」", "`$dcroom-setup`"):
            self.assertIn(part, first["body"]["content"])
        self.assertEqual(out["report"]["notice"], {"sent": True, "pinged": 1})
        self.assert_taken("codex", out["report"])

    def test_a_line_posted_that_rang_nobodys_phone_is_told_apart(self):
        """A config.json from before the owner was written down, or with what is no account id: the
        line is posted with no @, and the report says nobody was @-ed. Several owners: each is."""
        for humans, pinged in (((), 0), (("JJ", "12"), 0), ((OWNER, "300000000000000002", "not-an-id"), 2)):
            with self.subTest(humans=humans):
                root = self.gone("claude", humans=humans)
                out = self.run_with_discord(root, "p.cleanup('claude', retry_for=0)")
                first = out["calls"][0]
                self.assertEqual(out["report"]["notice"], {"sent": True, "pinged": pinged})
                self.assertEqual(first["body"]["content"].count("<@"), pinged)
                self.assertEqual(len(first["body"]["allowed_mentions"]["users"]), pinged)
                self.assert_taken("claude", out["report"])
            self.tearDown()
            self.setUp()

    def test_a_notice_discord_refuses_never_holds_the_removal_back(self):
        root = self.gone("claude")
        out = self.run_with_discord(root, "p.cleanup('claude', retry_for=0)", fail=(POST,))
        notice = out["report"]["notice"]
        self.assertFalse(notice["sent"])
        self.assertIn("Discord 403", notice["why"])
        self.assert_taken("claude", out["report"])

    def test_a_token_that_cannot_be_read_never_holds_the_removal_back(self):
        root = self.gone("claude")
        out = self.run_with_discord(root, "p.cleanup('claude', retry_for=0)", token=False)
        self.assertEqual(out["report"]["notice"], {"sent": False, "why": "讀不到這一邊的金鑰"})
        self.assertEqual(out["calls"], [], "nothing is sent without a token")
        self.assert_taken("claude", out["report"])

    def test_a_room_with_no_main_channel_on_record_is_taken_all_the_same(self):
        root = self.gone("claude", main=None)
        out = self.run_with_discord(root, "p.cleanup('claude', retry_for=0)")
        self.assertEqual(out["report"]["notice"], {"sent": False, "why": "config.json 沒有寫主頻道"})
        self.assertEqual([c for c in out["calls"] if c["method"] == "POST"], [])
        self.assert_taken("claude", out["report"])

    def test_a_cleaner_that_is_called_off_says_nothing(self):
        root = self.gone("claude")
        self.claude_app(installed=True)  # back in its App before the cleaner got to it
        out = self.run_with_discord(root, "p.cleanup('claude', retry_for=0)")
        self.assertTrue(out["report"].get("abandoned"), out["report"])
        self.assertEqual(out["calls"], [], "nothing is taken, so nothing is said")
        self.assertNotIn("notice", out["report"])
        self.assertIn("claude", self.rec()["sides"])

    # -- the roster note: deleted only once Discord shows it is this side's own (roster_note_ours)

    NOTE = f"/channels/{ROSTER}/messages/500000000000000001"
    TAKE = "p.discord_cleanup('claude', False, {}, False)"

    def note_calls(self, out):
        return [(c["method"], c["path"]) for c in out["calls"] if "/messages/" in c["path"]]

    def test_the_roster_note_is_looked_at_before_it_is_deleted(self):
        out = self.run_with_discord(self.gone("claude"), self.TAKE)
        self.assertEqual(self.note_calls(out), [("GET", self.NOTE), ("DELETE", self.NOTE)])
        self.assertEqual(out["report"]["done"], ["名冊串裡這台這一邊的那則"])
        self.assertEqual((out["report"]["failed"], out["report"]["kept"]), ([], []))

    def test_a_note_that_is_not_this_sides_own_is_never_deleted(self):
        """The id written down may be another computer's (the shared folder copied here, a backup
        restored): it used to be deleted as it stood."""
        own = {"id": "500000000000000001", "channel_id": ROSTER, "author": {"id": "400000000000000001"},
               "content": "[TEST-claude-名冊]→[JJ]：TEST 的 Claude 對話"}
        for name, note, why in (
                ("another computer's", dict(own, content="[PC2-claude-名冊]→[JJ]：PC2 的 Claude 對話"), "開頭不是這台這一邊"),
                ("the other side's", dict(own, content="[TEST-codex-名冊]→[JJ]：TEST 的 Codex 對話"), "開頭不是這台這一邊"),
                ("a header cut short", dict(own, content="[TEST-claude-名"), "開頭不是這台這一邊"),
                ("another Bot's", dict(own, author={"id": "400000000000000009"}), "不是這一邊的機器人貼的"),
                ("nobody's", {k: v for k, v in own.items() if k != "author"}, "不是這一邊的機器人貼的"),
                ("in another channel", dict(own, channel_id="200000000000000009"), "不是名冊串裡記下的那一則"),
                ("in no channel it names", {k: v for k, v in own.items() if k != "channel_id"}, "不是名冊串裡記下的那一則"),
                ("without its id", {k: v for k, v in own.items() if k != "id"}, "不是名冊串裡記下的那一則"),
                ("another message", dict(own, id="500000000000000009"), "不是名冊串裡記下的那一則"),
                ("no message at all", None, "不是一則訊息"), ("a list", [own], "不是一則訊息")):
            with self.subTest(name):
                out = self.run_with_discord(self.gone("claude"), self.TAKE, note=note)
                self.assertEqual(self.note_calls(out), [("GET", self.NOTE)], "looked at, and left")
                kept, = out["report"]["kept"]
                self.assertIn(why, kept)
                self.assertIn("手動", kept, "the owner is told it is his to delete")
                self.assertEqual((out["report"]["done"], out["report"]["failed"]), ([], []))
            self.tearDown()
            self.setUp()

    def test_a_note_that_cannot_be_looked_at_now_is_left(self):
        out = self.run_with_discord(self.gone("claude"), self.TAKE, fail=(self.NOTE,))
        self.assertEqual(self.note_calls(out), [("GET", self.NOTE)])
        failed, = out["report"]["failed"]
        self.assertIn("核對不了", failed)
        self.assertIn("沒刪", failed)
        self.assertEqual(out["report"]["done"], [])

    def test_a_note_discord_no_longer_has_counts_as_gone(self):
        out = self.run_with_discord(self.gone("claude"), self.TAKE, gone=True)
        self.assertEqual(self.note_calls(out), [("GET", self.NOTE)])
        self.assertEqual(out["report"]["done"], ["名冊串裡這台這一邊的那則（已經不在）"])

    def test_a_side_whose_bot_cannot_be_told_deletes_no_note(self):
        out = self.run_with_discord(self.gone("claude"), f"(setattr(p, 'side_bot', lambda side: ''), {self.TAKE})[1]")
        self.assertEqual(self.note_calls(out), [], "nothing to tell its own note by: not even looked at")
        kept, = out["report"]["kept"]
        self.assertIn("機器人的編號", kept)
        self.assertIn("手動", kept)

    def test_the_codex_sides_bot_is_the_one_its_own_program_has(self):
        """Where the shared settings do not give the Codex Bot (the Codex program takes it from its
        connector), the removal asks that program, as it does for the token."""
        root = self.gone("codex")
        cfg = json.loads((self.room / "config.json").read_text("utf-8"))
        cfg["sides"] = {}
        (self.room / "config.json").write_text(json.dumps(cfg), "utf-8")
        out = self.py_in(
            self.env, root,
            "class Program:",
            "    @staticmethod",
            "    def config(): return {'sides': {'codex': {'bot_id': '400000000000000007'}}}",
            "p.side_entry = lambda side: {}",
            "p._room_module = lambda name: Program",
            "print(json.dumps({'codex': p.side_bot('codex'), 'claude': p.side_bot('claude')}))")
        self.assertEqual(out, {"codex": "400000000000000007", "claude": ""})

    def test_a_removal_by_hand_says_nothing(self):
        root = self.gone("claude")
        out = self.run_with_discord(root, "p.uninstall('claude')")
        self.assertEqual([c for c in out["calls"] if c["method"] == "POST"], [], "the owner asked for it himself")
        self.assertNotIn("notice", out["report"])
        self.assert_taken("claude", out["report"])


if __name__ == "__main__":
    unittest.main()
