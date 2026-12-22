"""A Codex turn that ends while Discord cannot be reached for a moment (no network, 429, 5xx) still
leaves its idle mark when the collector runs, so the collector wakes it when mail comes. A missing
setup or credential still says so and leaves no mark. All ids, paths and tokens here are made up."""
import io
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
import urllib.error
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_codex_wake import Args, CHANNEL, SID, Fixture, bridge  # noqa: E402

GUILD = "100000000000000001"


def no_network(req, timeout=None):
    raise urllib.error.URLError(OSError(11001, "getaddrinfo failed"))


def http_error(code, body):
    def fail(req, timeout=None):
        raise urllib.error.HTTPError(req.full_url, code, "fixture", {}, io.BytesIO(body))
    return fail


FAILURES = {
    "no network": no_network,
    "HTTP 429": http_error(429, b'{"retry_after": 1.5}'),
    "HTTP 503": http_error(503, b"upstream trouble"),
}


class TransientCheck(Fixture):
    def setUp(self):
        super().setUp()
        # The real channel check and room.api, with only the network faked: the hook sees the
        # exceptions room.api really raises for each failure.
        self.check = self.saved["check_channel"]
        self.check.cache_clear()
        self.addCleanup(self.check.cache_clear)
        bridge.check_channel = self.check
        bridge.config = lambda: {"main": CHANNEL, "guild": GUILD}

    def end_turn_while(self, failure):
        self.event()
        with patch.object(urllib.request, "urlopen", failure):
            self.assertEqual(bridge.wait(Args()), 0)

    def leaves_the_mark_and_is_woken(self, name):
        self.end_turn_while(FAILURES[name])
        self.assertIsNone(self.printed())  # nothing said: it is not a setup problem
        self.assertEqual((self.idle() or {}).get("turn_id"), "turn-1")
        self.mail()
        bridge.wake_idle()  # the collector's next round
        self.assertEqual([sid for _, sid, _ in self.queued], [SID])
        self.assertIsNone(self.idle())

    def test_no_network(self):
        self.leaves_the_mark_and_is_woken("no network")

    def test_rate_limited(self):
        self.leaves_the_mark_and_is_woken("HTTP 429")

    def test_discord_trouble(self):
        self.leaves_the_mark_and_is_woken("HTTP 503")

    def test_no_credential_still_bails_out_without_a_mark(self):
        def unreadable():
            raise ValueError("test unreadable token")
        bridge.identity = unreadable
        self.event()
        self.assertEqual(bridge.wait(Args()), 0)
        self.assertIn("Discord 等待沒啟動", self.printed()["systemMessage"])
        self.assertIsNone(self.idle())

    def test_access_refused_still_bails_out_without_a_mark(self):
        self.end_turn_while(http_error(403, b'{"message": "Missing Access"}'))
        self.assertIn("Discord 等待沒啟動", self.printed()["systemMessage"])
        self.assertIsNone(self.idle())


if __name__ == "__main__":
    unittest.main()
