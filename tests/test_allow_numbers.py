"""config.json may hold Discord ids as numbers or as text (core/ai_room.py: _allowed, poll_once).

"allow" was compared as written: with numbers there, and no allow.json to turn them into text on
the way, every message was refused, the owner's own included. Read like "humans" now (_humans):
always as text. Real rounds (poll_once) against the fake Discord of tests/test_registration_time.py.

Also here, as they already were and must stay: "relay_bots" as numbers (the core's _as_owner), and
the Codex side's own reading of "allow" (ai_room_codex.setup_config).

    python -m unittest tests.test_allow_numbers -v
"""
import importlib
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_registration_time as trt  # noqa: E402

MAIN, JJ, OWN, PEER_BOT, DAY = trt.MAIN, trt.JJ, trt.OWN, trt.PEER_BOT, trt.DAY
SID = trt.OLD
STRANGER, RELAY = "400000000000000009", "400000000000000007"


class Fixture(trt.Fixture):
    def setUp(self):
        super().setUp()
        self.register(SID, "甲", ago=2 * DAY)
        self.collected_until(600)

    def round_with(self, **config):
        """One round with this config.json: (the owner's message, an AI's, a stranger's), what was queued."""
        self.config(**config)
        mine = self.say(300, "大家注意一下")
        theirs = self.ai(290, "[Codex-丙]→[全部]：進度更新")
        other = self.say(280, "[誰]→[全部]：路過", author=STRANGER)
        self.poll()
        return (mine, theirs, other), self.ids(SID)


class Allow(Fixture):
    def test_numbers(self):
        (mine, theirs, other), got = self.round_with(allow=[int(JJ), int(OWN), int(PEER_BOT)])
        self.assertEqual(got, [mine, theirs], "the owner and the Bot it lists are let in; nobody else")

    def test_text(self):
        (mine, theirs, other), got = self.round_with(allow=[JJ, OWN, PEER_BOT])
        self.assertEqual(got, [mine, theirs])

    def test_a_mix(self):
        (mine, theirs, other), got = self.round_with(allow=[int(JJ), OWN, int(PEER_BOT)])
        self.assertEqual(got, [mine, theirs])

    def test_numbers_everywhere(self):
        (mine, theirs, other), got = self.round_with(allow=[int(JJ), int(PEER_BOT)], humans=[int(JJ)])
        self.assertEqual(got, [mine, theirs])
        self.assertTrue(self.queued(SID)[0]["human"], "and the owner is still the owner")

    def test_a_number_that_is_not_listed_is_still_refused(self):
        (mine, theirs, other), got = self.round_with(allow=[int(JJ)])
        self.assertEqual(got, [mine])

    def test_an_empty_list_lets_everyone_in_as_before(self):
        (mine, theirs, other), got = self.round_with(allow=[])
        self.assertEqual(got, [mine, theirs, other])

    def test_a_peer_that_says_it_joined_is_seen_with_numbers(self):
        forced = []
        self.core.sync_roles = lambda side, force=False: forced.append(force)
        self.config(allow=[int(JJ), int(PEER_BOT)], humans=[int(JJ)])
        self.say(300, "[我]→[全部]：加入討論，名牌 不是 AI 說的")
        self.poll()
        self.assertEqual(len(forced), 1, "the round's usual look; the owner's own words ask for no more")
        self.ai(200, "[Codex-丙]→[全部]：加入討論，名牌 Codex-丙")
        self.poll()
        self.assertEqual(len(forced), 3, "and once more at once: an allowed AI said it joined")

    def test_allow_json_still_adds_its_bots(self):
        self.core.write_json(self.home / "allow.json", {"bots": {"codex": PEER_BOT}})
        (mine, theirs, other), got = self.round_with(allow=[int(JJ)])
        self.assertEqual(got, [mine, theirs])


class AlreadyRead(Fixture):
    def test_relay_bots_as_numbers(self):
        self.config(relay_bots=[int(RELAY)])
        answer = {"id": "5", "type": 20, "content": "!停", "author": {"id": RELAY, "username": "relay"},
                  "interaction_metadata": {"user": {"id": JJ, "username": "jj"}}}
        cfg = self.core._read_relays("claude", self.core.config())
        self.assertEqual(self.core._as_owner(answer, cfg)["author"]["id"], JJ, "the relay's answer counts as his")
        self.config(relay_bots=[int(RELAY)], humans=[int(JJ)])
        self.assertEqual(self.core._as_owner(answer, self.core.config())["author"]["id"], JJ)

    def test_the_codex_side_reads_allow_as_text(self):
        home = Path(tempfile.mkdtemp(prefix="airoom-allow-codex-"))
        self.addCleanup(__import__("shutil").rmtree, home, True)
        saved = {name: sys.modules.pop(name, None) for name in ("ai_room", "ai_room_codex")}
        paths = [str(trt.REPO / "codex"), str(trt.REPO / "core")]
        try:
            with patch.dict(os.environ, {"AI_ROOM_HOME": str(home)}), patch.object(sys, "path", paths + sys.path):
                bridge = importlib.import_module("ai_room_codex")
        finally:
            for name, module in saved.items():
                sys.modules.pop(name, None)
                if module is not None:
                    sys.modules[name] = module
        common = {"guild": "100000000000000001", "main": MAIN, "allow": [int(JJ), PEER_BOT, int(STRANGER)]}
        cfg = bridge.setup_config(common, {"bot_id": OWN, "token_file": "codex-bot.dpapi"})
        self.assertEqual(cfg["allow"], sorted([JJ, PEER_BOT, STRANGER, OWN]))
        self.assertEqual(bridge.room._allowed(cfg), {JJ, PEER_BOT, STRANGER, OWN})


if __name__ == "__main__":
    import unittest
    unittest.main()
