"""The opt-in affects AI rate stops only, both readers share it via the room config."""
import json
import unittest
from unittest.mock import patch

from tests.test_delivery_rules import Fixture, A, MAIN, T1, T3


class NotifyMode(Fixture):
    def set_mode(self, mode):
        path = self.home / "config.json"
        data = json.loads(path.read_text("utf-8"))
        data["limits"] = {"mode": mode, "per_30min": 1, "day_warn": 2, "day_pause": 3}
        path.write_text(json.dumps(data), "utf-8")

    def test_no_limits_for_1001_messages(self):
        c = self.core
        reg = c.load()["sessions"][0]
        cfg = {**c.config(), "limits": {"mode": "notify"}}
        messages = [self.ai(T1, "test") for _ in range(1001)]
        ctl = {}
        with patch.object(c, "_notice") as notice:
            for i in range(len(messages)):
                self.assertTrue(c._allow_ai("tok", cfg, ctl, reg, T1, self.msgs[T1][i]))
            self.assertFalse(ctl.get("paused") or ctl.get("missed"))
            self.assertEqual(notice.call_count, 3)
            self.assertEqual([call.args[4].split("-")[-1] for call in notice.call_args_list],
                             [messages[40], messages[300], messages[600]])
        self.assertEqual(1001, len(ctl["wakes"][A]))

    def test_stock_remains_automatic(self):
        self.started()
        self.assertNotIn("limits", self.core.config())
        for i in range(41):
            self.ai(T1, "[Bot]→[Claude-甲]：test")
        self.poll()
        self.assertEqual(len(self.ids(A)), 40)
        self.assertIn(A, self.control()["paused"])

    def test_switch_is_live_and_gives_back_paused_messages(self):
        self.set_mode("auto")
        self.started()
        ids = [self.ai(T1, "[Bot]→[Claude-甲]：hello") for _ in range(4)]
        self.poll()
        self.assertEqual(self.ids(A), [(T1, ids[0])])
        self.set_mode("notify")
        with patch.object(self.core, "deliver", side_effect=PermissionError):
            self.poll()
        self.assertIn(A, self.control()["paused"])
        self.poll()
        self.assertNotIn(A, self.control()["paused"])
        self.assertEqual(self.core._told_ids(A, T1), ids[1:])
        self.assertEqual([it["ids"] for it in self.inbox(A)], [ids[1:]])
        self.poll()
        self.assertEqual(self.ids(A), [])

    def test_owner_stop_and_resume_survive_switch(self):
        self.started()
        self.say(MAIN, "!停")
        self.poll()
        self.set_mode("notify")
        m = self.ai(T1, "[Bot]→[Claude-甲]：held")
        self.poll()
        self.assertEqual(self.ids(A), [])
        self.assertTrue(self.control()["stop"])
        self.say(MAIN, "!繼續")
        self.poll()
        self.assertEqual(self.core._told_ids(A, T1), [m])

    def test_stop_which_is_waiting_at_the_switch_wins(self):
        self.set_mode("auto")
        self.started()
        for i in range(4):
            self.ai(T1, "[Bot]→[Claude-甲]：test")
        self.poll()
        self.assertEqual(len(self.ids(A)), 1)
        self.set_mode("notify")
        self.say(MAIN, "!停")
        self.poll()
        self.assertTrue(self.control()["stop"])
        self.assertIn(A, self.control()["paused"])
        self.assertEqual(self.ids(A), [])
        self.assertEqual(len(self.control()["missed"][A][T1]["ids"]), 3)

    def test_legacy_unsubscribed_direct_still_recovered(self):
        self.started()
        ctl = self.control()
        ids = [str(n) for n in range(1, 202)]
        slot = dict(ids=ids[1:], id=ids[-1], n=201, reg="ra", direct={"1": ["Claude-甲"]})
        ctl.update(paused={A: {"at": ids[0]}}, missed={A: {T3: slot}})
        self.core.write_json(self.core.STATE / "control-claude.json", ctl)
        self.set_mode("notify")
        self.poll()
        self.assertEqual(self.core._told_ids(A, T3), ["1"])
        self.assertNotIn(A, self.control()["paused"])

    def test_unknown_setting_preserves_stop(self):
        self.set_mode("unexpected")
        self.started()
        for i in range(2):
            self.ai(T1, "[Bot]→[Claude-甲]：hello")
        self.poll()
        self.assertIn(A, self.control()["paused"])


if __name__ == "__main__":
    unittest.main()
