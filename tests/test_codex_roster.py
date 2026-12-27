"""Exercise the packaged shared core and bridge against a private Discord fixture."""

import contextlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO / "core"), str(REPO / "codex")]

import ai_room as room
import ai_room_codex as bridge

GUILD = "100000000000000001"
MAIN = "200000000000000001"
ROSTER = "200000000000000002"
TASK = "200000000000000003"
NEW = "200000000000000004"
FOREIGN = "200000000000000005"
BOT = "400000000000000002"
PEER_BOT = "400000000000000003"
JJ = "300000000000000001"
SID = "00000000-0000-4000-8000-000000000001"
OTHER = "00000000-0000-4000-8000-000000000002"


class RosterCheck(unittest.TestCase):
    def test_bot_identity_comes_from_connector(self):
        common = {"guild": GUILD, "main": MAIN, "sides": {"codex": {"bot_id": PEER_BOT}}}
        target = {"guildId": GUILD, "channelId": MAIN, "wakeAllowFrom": [JJ]}
        for cached in (bridge.connector, bridge.identity):
            cached.cache_clear()
            self.addCleanup(cached.cache_clear)

        with tempfile.TemporaryDirectory(prefix="discord-connector-test-") as name, contextlib.ExitStack() as ctx:
            directory = Path(name).resolve()
            assert directory.is_relative_to(Path(tempfile.gettempdir()).resolve())
            settings = directory / "channel.json"
            ctx.enter_context(patch.object(bridge, "CONNECTOR", directory))
            ctx.enter_context(patch.object(bridge, "shared_config", return_value=common))
            ctx.enter_context(patch.object(bridge.subprocess, "CREATE_NO_WINDOW", 0, create=True))
            read_token = ctx.enter_context(patch.object(
                bridge.subprocess, "run",
                return_value=subprocess.CompletedProcess([], 0, stdout=b"fixture.test.credential"),
            ))
            api = ctx.enter_context(patch.object(bridge, "discord_api"))

            settings.write_text(json.dumps(target), "utf-8")
            with self.assertRaisesRegex(ValueError, "expectedBotId"):
                bridge.identity()
            read_token.assert_not_called()
            api.assert_not_called()

            settings.write_text(json.dumps({**target, "expectedBotId": "<Bot ID>"}), "utf-8")
            bridge.connector.cache_clear()
            with self.assertRaisesRegex(ValueError, "expectedBotId"):
                bridge.identity()
            read_token.assert_not_called()

            settings.write_text(json.dumps({**target, "expectedBotId": BOT}), "utf-8")
            bridge.connector.cache_clear()
            self.assertEqual(bridge.config()["sides"]["codex"]["bot_id"], BOT)
            self.assertEqual(set(bridge.config()["allow"]), {BOT, JJ})
            (directory / "allow.json").write_text(json.dumps({"bots": {"claude": PEER_BOT}}), "utf-8")
            with patch.object(room, "ALLOW_FILE", directory / "allow.json"):
                self.assertEqual(set(bridge.config()["allow"]), {BOT, JJ, PEER_BOT},
                                 "the Bot the other side added when it was set up here")
            api.return_value = {"bot": True, "id": PEER_BOT}
            with self.assertRaisesRegex(ValueError, "身分.*不符"):
                bridge.identity()
            api.return_value = {"bot": True, "id": BOT}
            self.assertEqual(bridge.identity()[1]["id"], BOT)

    def test_a_side_set_up_by_the_plugin_uses_the_shared_config_and_its_token_file(self):
        """No channel.json: the Codex entry the core reads names setup's encrypted token file. Its Bot,
        the shared allow (with the Bots allow.json added) and that file are used; Discord must say
        the token is that Bot. An entry without a token file is the 1.9 way (channel.json) as before."""
        token_file = "C:/fixture/codex-bot.dpapi"
        common = {"guild": GUILD, "main": MAIN, "roster_thread": ROSTER, "humans": [JJ], "allow": [JJ, PEER_BOT],
                  "sides": {"codex": {"bot_id": BOT, "token_file": token_file}}}
        bridge.identity.cache_clear()
        self.addCleanup(bridge.identity.cache_clear)
        with tempfile.TemporaryDirectory(prefix="discord-connector-test-") as name, contextlib.ExitStack() as ctx:
            ctx.enter_context(patch.object(bridge, "CONNECTOR", Path(name) / "none"))  # no channel.json at all
            shared = ctx.enter_context(patch.object(bridge, "shared_config", return_value=common))
            read = ctx.enter_context(patch.object(room, "read_token_file", return_value="fixture.test.credential"))
            ran = ctx.enter_context(patch.object(bridge.subprocess, "run"))
            api = ctx.enter_context(patch.object(bridge, "discord_api", return_value={"bot": True, "id": BOT}))
            cfg = bridge.config()
            self.assertEqual(cfg["sides"]["codex"], {"bot_id": BOT, "token_file": token_file})
            self.assertEqual(set(cfg["allow"]), {BOT, JJ, PEER_BOT})
            self.assertEqual(bridge.identity(), ("fixture.test.credential", {"bot": True, "id": BOT}))
            read.assert_called_once_with(token_file)
            ran.assert_not_called()  # the 1.9 credential reader is not used
            api.assert_called_once_with("fixture.test.credential", "GET", "/users/@me")

            bridge.identity.cache_clear()
            api.return_value = {"bot": True, "id": PEER_BOT}
            with self.assertRaisesRegex(ValueError, "身分.*不符"):
                bridge.identity()
            bridge.identity.cache_clear()
            read.return_value = ""  # not readable for this Windows user
            with self.assertRaisesRegex(ValueError, "金鑰"):
                bridge.identity()
            shared.return_value = {**common, "allow": []}  # the core's rule: empty lets everyone in
            self.assertEqual(bridge.config()["allow"], [])
            shared.return_value = {**common, "sides": {"codex": {"bot_id": "<Bot ID>", "token_file": token_file}}}
            with self.assertRaisesRegex(ValueError, "第 4 步"):
                bridge.config()
            shared.return_value = {**common, "sides": {"codex": {"bot_id": BOT}}}
            with self.assertRaises(OSError):  # no token file named: channel.json, which is not there
                bridge.config()

    def test_channel_settings_update_without_restarting(self):
        """Another computer joining adds its Bot to wakeAllowFrom; the running collector must take it.
        Taking one off must work too, and nothing else in channel.json changes under it."""
        target = {"guildId": GUILD, "channelId": MAIN, "expectedBotId": BOT, "wakeAllowFrom": [JJ]}
        common = {"guild": GUILD, "main": MAIN}
        bridge.connector.cache_clear()
        self.addCleanup(bridge.connector.cache_clear)
        with tempfile.TemporaryDirectory(prefix="discord-connector-test-") as name, contextlib.ExitStack() as ctx:
            directory = Path(name).resolve()
            assert directory.is_relative_to(Path(tempfile.gettempdir()).resolve())
            settings = directory / "channel.json"
            ctx.enter_context(patch.object(bridge, "CONNECTOR", directory))
            ctx.enter_context(patch.object(bridge, "shared_config", return_value=common))

            def allowed():
                return set(bridge.config()["allow"])

            def write(data):
                settings.write_text(data if isinstance(data, str) else json.dumps(data), "utf-8")

            with self.assertRaises(OSError):  # no file yet
                allowed()
            write({**target, "expectedBotId": "<Bot ID>"})
            with self.assertRaisesRegex(ValueError, "expectedBotId"):
                allowed()
            write(target)  # filling it in needs no restart
            self.assertEqual(allowed(), {BOT, JJ})

            write({**target, "wakeAllowFrom": [JJ, PEER_BOT]})
            self.assertEqual(allowed(), {BOT, JJ, PEER_BOT})
            write(target)  # taken off again: no longer wakes anyone
            self.assertEqual(allowed(), {BOT, JJ})

            write({**target, "wakeAllowFrom": [JJ, PEER_BOT]})
            self.assertEqual(allowed(), {BOT, JJ, PEER_BOT})
            for broken in ('{"guildId": ', "[]", {**target, "wakeAllowFrom": PEER_BOT},
                           {**target, "wakeAllowFrom": [JJ, "peer"]}):
                write(broken)  # nothing collected while it is wrong, not the old list
                with self.assertRaises(ValueError):
                    allowed()
            settings.unlink()
            with self.assertRaises(OSError):
                allowed()
            write(target)
            self.assertEqual(allowed(), {BOT, JJ})

            for name_, value in (("expectedBotId", PEER_BOT), ("channelId", TASK), ("guildId", MAIN)):
                write({**target, name_: value})
                with self.assertRaisesRegex(ValueError, "重開"):
                    allowed()
            write({**target, "wakeAllowFrom": [JJ, PEER_BOT]})  # back to what it started with
            self.assertEqual(allowed(), {BOT, JJ, PEER_BOT})

    def test_shared_authorization_updates_without_restarting(self):
        target = {
            "guildId": GUILD,
            "channelId": MAIN,
            "expectedBotId": BOT,
            "wakeAllowFrom": [JJ],
        }
        common = {"guild": GUILD, "main": MAIN, "humans": [JJ], "relay_bots": [PEER_BOT]}
        with contextlib.ExitStack() as ctx:
            ctx.enter_context(patch.object(bridge, "connector", return_value=target))
            read_config = ctx.enter_context(patch.object(bridge, "shared_config", return_value=common))
            current = bridge.config()
            self.assertEqual(current["humans"], [JJ])
            self.assertEqual(current["relay_bots"], [PEER_BOT])

            read_config.return_value = {**common, "humans": [], "relay_bots": []}
            current = bridge.config()
            self.assertEqual(current["humans"], [])
            self.assertEqual(current["relay_bots"], [])
            self.assertEqual(current["sides"]["codex"]["bot_id"], BOT)

    def test_targeted_names_do_not_wake_their_prefix(self):
        names = ("Claude", "Claude-品牌", "Codex", "Codex-產品")
        self.assertFalse(room.wakes("@Claude-品牌 請檢查", "human", BOT, "Claude", known=names))
        self.assertTrue(room.wakes("@Claude-品牌 請檢查", "human", BOT, "Claude-品牌", known=names))
        self.assertFalse(room.wakes("@Codex-產品 請檢查", "human", BOT, "Codex", known=names))
        self.assertTrue(room.wakes("@Codex-產品 請檢查", "human", BOT, "Codex-產品", known=names))


    def test_reactions_allow_only_queue_and_read_on_scoped_channels(self):
        token = "fixture.test.credential"
        mid = "500000000000000001"
        prefix = f"/channels/{TASK}/messages/{mid}/reactions"
        queued = f"{prefix}/%E2%8F%B3/@me"
        outside = queued.replace(f"/channels/{TASK}/", f"/channels/{FOREIGN}/")

        def check_channel(_token, channel):
            if channel == FOREIGN:
                raise ValueError("outside configured channel")

        with contextlib.ExitStack() as ctx:
            ctx.enter_context(patch.object(bridge, "config", return_value={"guild": GUILD, "main": MAIN}))
            check = ctx.enter_context(patch.object(bridge, "check_channel", side_effect=check_channel))
            api = ctx.enter_context(patch.object(bridge, "discord_api"))
            for emoji in ("%E2%8F%B3", "%F0%9F%91%80"):
                for method in ("PUT", "DELETE"):
                    path = f"{prefix}/{emoji}/@me"
                    bridge.scoped_api(token, method, path)
                    check.assert_called_with(token, TASK)
                    api.assert_called_with(token, method, path, None, None)
            api.reset_mock()
            for method, path in (
                ("GET", queued),
                ("POST", queued),
                ("PUT", f"{prefix}/%E2%9C%85/@me"),
                ("DELETE", f"{prefix}/%E2%8F%B3/{PEER_BOT}"),
                ("PUT", f"{queued}?other=true"),
            ):
                with self.subTest(method=method, path=path), self.assertRaises(ValueError):
                    bridge.scoped_api(token, method, path)
            with self.assertRaisesRegex(ValueError, "outside configured channel"):
                bridge.scoped_api(token, "PUT", outside)
            api.assert_not_called()

    def test_serve_runs_under_pythonw_without_a_codex_thread(self):
        with contextlib.ExitStack() as ctx:
            ctx.enter_context(patch.object(sys, "argv", ["ai_room_codex.py", "serve"]))
            ctx.enter_context(patch.dict(os.environ, {"CODEX_THREAD_ID": ""}))
            ctx.enter_context(patch.object(sys, "stdout", None))
            ctx.enter_context(patch.object(sys, "stderr", None))
            bind = ctx.enter_context(patch.object(bridge, "bind_room"))
            serve = ctx.enter_context(patch.object(room, "cmd_serve", create=True))

            def run_receiver(args):
                bind.assert_called_once_with()
                self.assertEqual((args.side, args.session), ("codex", ""))
                return 0

            serve.side_effect = run_receiver
            self.assertEqual(bridge.main(), 0)
            serve.assert_called_once()

    def test_new_commands_reuse_the_core_and_stay_in_the_private_ai_room(self):
        children = {
            ROSTER: {"id": ROSTER, "name": "名冊", "parent_id": MAIN, "guild_id": GUILD, "type": 11},
            TASK: {"id": TASK, "name": "現有任務", "parent_id": MAIN, "guild_id": GUILD, "type": 11},
            FOREIGN: {"id": FOREIGN, "name": "別的頻道", "parent_id": TASK, "guild_id": GUILD, "type": 11},
        }
        main = {
            "id": MAIN, "guild_id": GUILD, "type": 0,
            "permission_overwrites": [{"id": GUILD, "type": 0, "deny": "1024"}],
        }
        messages = {}
        requests = []
        cfg = {"guild": GUILD, "main": MAIN, "roster_thread": ROSTER, "machine": "PC1", "humans": [JJ],
               "sides": {"codex": {"bot_id": BOT}}}  # as config() gives it, from the connector

        def api(token, method, path, body=None, files=None):
            self.assertEqual(token, "fake.test.credential")
            requests.append((method, path))
            if path == f"/guilds/{GUILD}/threads/active":
                return {"threads": [thread for thread in children.values()
                                    if not thread.get("thread_metadata", {}).get("archived")]}
            if path == f"/channels/{MAIN}/threads" and method == "POST":
                children[NEW] = {"id": NEW, "name": body["name"], "parent_id": MAIN,
                                 "guild_id": GUILD, "type": 11}
                return children[NEW]
            parts = path.split("?", 1)[0].split("/")
            self.assertEqual(parts[1], "channels")
            channel = parts[2]
            if len(parts) == 3 and method == "GET":
                return main if channel == MAIN else children[channel]
            self.assertIn(channel, (MAIN, TASK, ROSTER, NEW))
            self.assertEqual(parts[3], "messages")
            if method == "GET" and len(parts) == 5:  # one message, as Discord gives it
                if (channel, parts[4]) not in messages:
                    raise RuntimeError('Discord 404: {"message": "Unknown Message", "code": 10008}')
                return messages[channel, parts[4]]
            if method == "GET":
                return [msg for (ch, _), msg in messages.items() if ch == channel]
            mid = parts[4] if method == "PATCH" else str(500000000000001000 + len(messages))
            messages[channel, mid] = {"id": mid, "author": {"id": BOT}, **body}
            return messages[channel, mid]

        def invoke(*args, sid=SID):
            with patch.dict(os.environ, {"CODEX_THREAD_ID": sid}), patch.object(sys, "argv", [__file__, *args]):
                self.assertEqual(bridge.main(), 0)

        with tempfile.TemporaryDirectory(prefix="discord-roster-test-") as directory, contextlib.ExitStack() as ctx:
            root = Path(directory)
            for module, attr, value in (
                (room, "STATE", root / "state"),
                (room, "REGISTRY", root / "registry.json"),
                (bridge, "config", lambda: cfg),
                (bridge, "identity", lambda: ("fake.test.credential", {"id": BOT})),
                (bridge, "discord_api", api),
            ):
                ctx.enter_context(patch.object(module, attr, value))
            bridge.check_channel.cache_clear()
            self.addCleanup(bridge.check_channel.cache_clear)
            room.save({"version": 1, "sessions": [
                {"side": "codex", "session": OTHER, "label": "Peer", "threads": [TASK]},
            ]})

            with self.assertRaisesRegex(ValueError, "底下的討論串"):
                bridge.scoped_api("fake.test.credential", "GET", f"/channels/{FOREIGN}")
            with self.assertRaisesRegex(ValueError, "使用範圍"):
                bridge.scoped_api("fake.test.credential", "POST", f"/channels/{FOREIGN}/threads")
            with self.assertRaises(SystemExit):
                invoke("join-room", "--label", "Peer", "--new-thread", "新任務")
            self.assertNotIn(("POST", f"/channels/{MAIN}/threads"), requests)

            invoke("join-room", "--label", "Current", "--threads", TASK, "--new-thread", "新任務")
            self.assertEqual(room.find("codex", SID)["threads"], [TASK, NEW])
            invoke("join-room", "--threads", TASK, "--new-thread", "新任務", "--quiet")
            self.assertEqual(requests.count(("POST", f"/channels/{MAIN}/threads")), 1)
            self.assertEqual(room.find("codex", SID)["threads"], [TASK, NEW])
            self.assertEqual(len([entry for entry in messages if entry[0] == ROSTER]), 1)
            invoke("who")
            self.assertIn(("GET", f"/channels/{ROSTER}/messages?limit=50"), requests)
            invoke("send", f"@everyone <@{BOT}>", "--to", "Peer", "--thread", TASK)
            ordinary = next(reversed(messages.values()))
            self.assertEqual(ordinary["allowed_mentions"], {"parse": [], "replied_user": False})
            invoke("send", f"@everyone <@{BOT}>請確認", "--to", "JJ", "--thread", TASK,
                   "--reply", ordinary["id"], "--ping")
            reminder = next(reversed(messages.values()))
            self.assertTrue(reminder["content"].endswith(f" <@{JJ}>"))
            self.assertEqual(reminder["allowed_mentions"], {"parse": [], "replied_user": False, "users": [JJ]})
            self.assertEqual(reminder["message_reference"], {"message_id": ordinary["id"], "channel_id": TASK})
            with self.assertRaisesRegex(ValueError, "2000"):
                invoke("send", "😀" * 990, "--to", "JJ", "--thread", TASK, "--ping")
            invoke("leave-room")
            self.assertIsNone(room.find("codex", SID))
            self.assertEqual(room.find("codex", OTHER)["threads"], [TASK])
            roster_text = next(msg["content"] for (ch, _), msg in messages.items() if ch == ROSTER)
            self.assertIn("呼叫 @Peer", roster_text)
            self.assertNotIn("呼叫 @Current", roster_text)
            children[TASK] = {**children[TASK], "thread_metadata": {"archived": True}}
            current = bridge.scoped_api("fake.test.credential", "GET", f"/channels/{TASK}")
            self.assertTrue(current["thread_metadata"]["archived"])
            invoke("sync")
            self.assertEqual(room.find("codex", OTHER)["threads"], [])
            self.assertIn("名冊已同步", next(msg["content"] for (ch, _), msg in reversed(messages.items())
                                              if ch == MAIN))


if __name__ == "__main__":
    unittest.main()
