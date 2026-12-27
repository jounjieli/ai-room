"""Local UI backend checks with synthetic collector notes and a temporary config."""
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch


class Control(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = self.root = Path(temp.name)
        source = Path(__file__).resolve().parents[1] / "tools/room_control.py"
        spec = importlib.util.spec_from_file_location("room_control_test", source)
        m = self.m = importlib.util.module_from_spec(spec)
        with patch.dict(os.environ, {"AI_ROOM_HOME": str(root)}), patch.dict(sys.modules), patch.object(sys, "path", sys.path[:]):
            sys.modules.pop("plugin_life", None)
            spec.loader.exec_module(m)
        self.assertEqual(root, m.CONFIG.parent)
        self.data = dict(main="1", guild="2", sides={}, extra=[1], limits={"other": 99})
        m.CONFIG.write_text(json.dumps(self.data), encoding="utf8")

    def test_save_retains_fields_and_rejects_stale_form(self):
        m = self.m
        old = m.read_config()[1]
        m.save("notify", [5, 8, 20], old)
        saved, new = m.read_config()
        self.assertNotEqual(old, new)
        self.assertEqual(saved["limits"], dict(other=99, per_30min=5, day_warn=8, day_pause=20, mode="notify"))
        self.assertEqual(saved["extra"], [1])
        with self.assertRaises(ValueError):
            m.save("auto", [5, 8, 20], old)
        for vals in ([0, 4, 5], [1, 1, 1], [1, 5, 4], [1, 2, 1000000]):
            with self.assertRaises(ValueError):
                m.save("auto", vals, new)
        self.assertEqual(m.read_config()[1], new)
        m.save("auto", [40, 300, 600], new)
        self.assertEqual(m.read_config()[0]["limits"]["mode"], "auto")
        m.CONFIG.write_text("{}", encoding="utf8")
        with self.assertRaises(ValueError):
            m.save("notify", [5, 8, 20], m.read_config()[1])

    def test_offline_and_skipped_cannot_look_like_receiving(self):
        m, ts = self.m, time.time()
        poll = dict(pid=10, whole=dict(t=ts, began=ts-4), round=dict(t=ts, read=["1"]))
        recv = dict(pid=10, started=ts-4, core=dict(build=108))
        notes = {"poller-codex.json": poll, "receiver-codex.json": recv}
        with patch.object(m, "installed", return_value=None), patch.object(m.life, "app_presence", return_value="installed"), \
                patch.object(m.life, "lock_in_use", return_value=True), \
                patch.object(m.life, "read_json", side_effect=lambda path, default: notes.get(path.name, default)):
            self.assertTrue(m.state("codex", [])["effective"])
            for change in [dict(skipped="token"), dict(failed=["1"]), dict(held=True), dict(t=ts-241), dict(read=[])]:
                with patch.dict(poll["round"], change):
                    self.assertFalse(m.state("codex", [])["receiving"])
            for change in [dict(pid=5), dict(released=True), dict(whole={})]:
                with patch.dict(poll, change):
                    self.assertFalse(m.state("codex", [])["receiving"])
            recv["core"]["build"] = 106
            self.assertFalse(m.state("codex", [])["effective"])

    def test_failed_cli_is_never_success(self):
        m = self.m
        with patch.object(m, "installed", return_value=self.root), \
                patch.object(m, "bundle", return_value=dict(side="codex", build=108)), \
                patch.object(m, "same_package", side_effect=[False, True]), \
                patch.object(m.life, "app_presence", return_value="installed"), \
                patch.object(m.life, "app_cli", return_value=("tool", "")), \
                patch.object(m.life, "_app_run", return_value=(1, "", "err")):
            with self.assertRaises(ValueError):
                m.install("codex")


if __name__ == "__main__":
    unittest.main()
