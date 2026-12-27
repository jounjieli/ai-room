"""End-to-end desktop actions on disposable registrations. No keys or live Discord."""
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

MAIN, ROSTER, TOPIC, SECOND, OUT = [str(200000000000000001+i) for i in range(5)]
GUILD, ONE, TWO, PEER, JJ = [str(300000000000000001+i) for i in range(5)]


class Desktop(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        src = Path(__file__).resolve().parents[1] / "tools/room_roster.py"
        spec = importlib.util.spec_from_file_location("roster_under_test", src)
        r = self.r = importlib.util.module_from_spec(spec)
        with patch.dict(os.environ, {"AI_ROOM_HOME": str(self.root)}), patch.dict(sys.modules), \
                patch.object(sys, "path", sys.path[:]):
            for mod in ("ai_room", "ai_room_codex"):
                sys.modules.pop(mod, None)
            spec.loader.exec_module(r)
        c = self.c = r.core
        c.write_json(c.CONFIG, dict(main=MAIN, guild=GUILD, roster_thread=ROSTER, machine="A", humans=[JJ],
                                    allow=[PEER, ONE, TWO, JJ], sides={
                                        "codex": dict(bot_id=ONE, token_file="fake"),
                                        "claude": dict(bot_id=TWO, token_file="fake")}))
        c.save(dict(other=9, sessions=[
            dict(side="codex", session="sid-c", label="C-甲", reg="original", note="note",
                 threads=["main", TOPIC], aliases=["C-A"]),
            dict(side="claude", session="sid-b", label="B-乙", reg="second", threads=[TOPIC])]))
        self.publish = True
        self.actions = []
        self.items = [dict(author=dict(bot=True, id=PEER), id="400000000000000001",
                           content=f"[D-codex-名冊]→[JJ]：D\n- 呼叫 @D-丙（別名 @D-C）｜參加 <#{MAIN}>、<#{TOPIC}>")]
        c.api = r.codex.discord_api = self.api
        c.token_for = r.codex.token_for = lambda side: "synthetic"
        self.original = self.r.registry()
        self.data = self.r.view()

    def api(self, token, method, path, body=None, files=None):
        if method == "GET":
            if path == "/users/@me":
                return dict(id=TWO, bot=True)
            if "/threads/active" in path:
                return {"threads": [dict(id=t, name="thread"+t[-1], type=11, parent_id=MAIN if t != OUT else JJ)
                                    for t in (TOPIC, SECOND, OUT, ROSTER)]}
            if "/messages?" in path:
                return self.items
            if path.startswith(f"/channels/{ROSTER}/messages/"):  # one message, as Discord gives it
                found = [m for m in self.items if m["id"] == path.rsplit("/", 1)[-1]]
                if not found:
                    raise RuntimeError('Discord 404: {"message": "Unknown Message", "code": 10008}')
                return found[0]
            if path == f"/channels/{MAIN}":
                return dict(id=MAIN, guild_id=GUILD, type=0,
                            permission_overwrites=[dict(id=GUILD, type=0, deny=1024)])
            if path in (f"/channels/{t}" for t in (ROSTER, TOPIC, SECOND)):
                return dict(id=path.split("/")[-1], type=11, parent_id=MAIN, guild_id=GUILD)
        self.actions.append((method, path, body))
        if method == "POST" and path == f"/channels/{MAIN}/threads":
            return dict(id=SECOND, parent_id=MAIN)
        if path.startswith(f"/channels/{ROSTER}/messages") and method in ("PATCH", "POST"):
            if not self.publish:
                raise OSError("offline")
            author = ONE if "-codex-" in body["content"] else TWO
            m = dict(id=str(410000000000000000+len(self.actions)), author=dict(id=author, bot=True),
                     content=body["content"])
            self.items.insert(0, m)
            return m
        raise AssertionError((method, path))

    def request(self, action, who=0, **kwargs):
        return self.r.update(dict(action=action, entry=self.data["rows"][who]["entry"],
                                  revision=self.data["revision"], **kwargs))

    def test_view_no_secrets_and_scope(self):
        data = self.data
        self.assertEqual(len(data["rows"]), 3, data)
        self.assertEqual({r["id"] for r in data["topics"]}, {"main", TOPIC, SECOND})
        self.assertEqual(data["rows"][2]["threads"], ["main", TOPIC])
        for private in ("sid-c", "fake", "synthetic", "original", "note"):
            self.assertNotIn(private, json.dumps(data))
        self.assertFalse(self.actions)

    def test_history_with_unknown_subscriptions(self):
        self.items[0]["content"] = self.items[0]["content"].split("｜參加")[0]
        self.assertTrue(self.r.view()["rows"][2]["unknown"])

    def test_ignore_webhook_and_unlisted_authors(self):
        for attrs in [dict(author=dict(id=JJ)), dict(author=dict(bot=True, id="other")), dict(webhook_id="x")]:
            self.items.append({**self.items[0], "content": "[Y-codex-名冊]→[JJ]：\n- 呼叫 @E", **attrs})
        self.assertEqual(len(self.r.view()["rows"]), 3)

    def test_claude_rejects_public_or_wrong_bot(self):
        for path, bad in [(f"/channels/{MAIN}", dict(id=MAIN, guild_id=GUILD, type=0)),
                          ("/users/@me", dict(id=PEER, bot=True))]:
            def incorrect(token, method, requested, *args):
                return bad if path == requested else self.api(token, method, requested, *args)
            with patch.object(self.c, "api", side_effect=incorrect), self.assertRaises(self.r.Problem):
                self.request("create", 1, text="private")
        self.assertFalse(self.actions)

    def test_remote_read_only_and_wrong_thread(self):
        for action in ("part", "rename", "publish", "create", "join"):
            with self.assertRaises(self.r.Problem):
                self.request(action, 2, topic=TOPIC, text="abc")
        for invalid in [ROSTER, OUT, "", "main", "999", None]:
            with self.assertRaises(self.r.Problem):
                self.request("join", topic=invalid)
        self.assertEqual(self.original, self.r.registry())
        self.assertFalse(self.actions)

    def test_join_part_readback_and_identity(self):
        for action in ("join", "part"):
            self.assertIn("已讀回", self.request(action, topic=SECOND))
            self.data = self.r.view()
            self.assertEqual(SECOND in self.data["rows"][0]["threads"], action == "join")
        self.assertEqual(self.r.registry(), self.original)
        self.assertEqual([a[0] for a in self.actions], ["POST", "PATCH"])

    def test_both_clients_rename_preserves_alias_and_registration(self):
        for i in [0, 1]:
            self.assertIn("已讀回", self.request("rename", i, text="Name-"+str(i)))
            self.original["sessions"][i]["label"] = "Name-"+str(i)
            self.assertEqual(self.r.registry(), self.original)
            self.data = self.r.view()

    def test_collisions_and_format(self):
        with self.assertRaises(self.r.Problem):
            self.request("rename", 1, text="a；b")
        for name in ["B-乙", "C-A", "d-c", "Ｄ-丙", "@bad", "x\n", "a；b", "全部"]:
            with self.subTest(name=name), self.assertRaises(self.r.Problem):
                self.request("rename", text=name)
        self.assertEqual(self.r.registry(), self.original)

    def test_shared_bot_copied_message_id_never_patches_other_machine(self):
        self.items[0]["author"]["id"] = TWO
        original = self.items[0]["content"]
        self.c.write_json(self.c.STATE / "roster-msg-claude.json", {"id": self.items[0]["id"]})
        self.assertIn("已讀回", self.request("publish", 1))
        self.assertEqual([a[0] for a in self.actions], ["POST"])
        self.assertEqual(original, self.items[-1]["content"])
        self.assertTrue(self.items[0]["content"].startswith("[A-claude-名冊]"))

    def test_unknown_origin_with_empty_allow_blocks_rename(self):
        cfg = self.c.config()
        cfg["allow"] = []
        self.c.write_json(self.c.CONFIG, cfg)
        self.data = self.r.view()
        self.assertIn("無法確認", self.data["warning"])
        with self.assertRaises(self.r.Problem):
            self.request("rename", text="D-丙")
        self.assertFalse(self.actions)

    def test_create_separate_from_join_never_overwrite_registry(self):
        self.assertIn("已建立", self.request("create", text="新串"))
        self.assertEqual(self.original, self.r.registry())
        with self.assertRaises(self.r.Problem):
            self.request("create", text="thread"+TOPIC[-1])
        self.assertEqual(len(self.actions), 1)

    def test_failed_publication_does_not_roll_back_local(self):
        self.publish = False
        self.assertIn("未確認", self.request("join", topic=SECOND))
        self.assertIn(SECOND, self.r.registry()["sessions"][0]["threads"])
        self.publish = True
        self.data = self.r.view()
        self.assertIn("已讀回", self.request("publish"))

    def test_cut_or_conflicting_roster_blocks_rename(self):
        self.items[0]["content"] += "\n（還有 3 個對話列不下）"
        with self.assertRaises(self.r.Problem):
            self.request("rename", text="new")
        self.items.append({**self.items[0], "content": "[Z-claude-名冊]→[JJ]：\n- 呼叫 @D-丙"})
        self.items[0]["content"] = self.items[0]["content"].split("\n（還有")[0]
        with self.assertRaises(self.r.Problem):
            self.request("rename", text="new")
        self.assertFalse(self.actions)

    def test_stale_and_locked(self):
        with patch.object(self.c, "try_lock", return_value=None):
            with self.assertRaises(self.r.Problem):
                self.request("join", topic=SECOND)
        self.original["sessions"][0]["reg"] = "new"
        self.c.save(self.original)
        with self.assertRaises(self.r.Problem):
            self.request("join", topic=SECOND)
        self.assertEqual(self.r.registry(), self.original)
        self.assertFalse(self.actions)

    def test_race_on_lock_never_overwrites_or_recreates(self):
        other = self.original
        class Race:
            def __enter__(inner):
                other["sessions"].pop(0)
                self.c.save(other)
            def __exit__(inner, *exc):
                return False
        with patch.object(self.c, "_RegistryLock", Race):
            with self.assertRaises(self.r.Problem):
                self.request("join", topic=SECOND)
        self.assertEqual(self.r.registry(), other)
        self.assertFalse(self.actions)

    def test_corrupt_registry_never_empty_publishes(self):
        self.c.REGISTRY.write_text("{", encoding="utf8")
        with self.assertRaises(OSError):
            self.request("publish")
        self.assertFalse(self.actions)


if __name__ == "__main__":
    unittest.main()
