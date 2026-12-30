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
            sys.modules.pop("plugin_setup", None)
            spec.loader.exec_module(m)
        self.assertEqual(root, m.CONFIG.parent)
        self.data = dict(main="1", guild="2", sides={}, extra=[1], limits={"other": 99})
        m.CONFIG.write_text(json.dumps(self.data), encoding="utf8")

    def test_wizard_keeps_sides_in_its_own_file(self):
        m = self.m
        self.data.pop("sides")
        m.CONFIG.write_text(json.dumps(self.data), encoding="utf8")
        self.assertFalse(m.configured(self.data))
        side = self.root / "sides.json"
        side.write_text(json.dumps({"sides": {"codex": {"bot_id": "1", "token_file": "private"}}}), "utf8")
        before = side.read_bytes()
        self.assertTrue(m.configured(self.data))
        m.save("notify", [7, 11, 20], m.read_config()[1])
        self.assertNotIn("sides", m.read_config()[0])
        self.assertEqual(side.read_bytes(), before)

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

    def test_bad_registry_does_not_break_status_or_count_as_empty(self):
        m = self.m
        with patch.object(m, "installed", return_value=None), patch.object(m.life, "app_presence", return_value="installed"):
            for text in ('{', '[]', '{}', '{"sessions": 1}', '{"sessions": [null]}'):
                with self.subTest(text=text):
                    (self.root / 'registry.json').write_text(text, encoding='utf8')
                    self.assertIsNone(m.overview()["codex"]["sessions"])
            (self.root / 'registry.json').write_text('{"sessions": []}', encoding='utf8')
            self.assertEqual(m.overview()["claude"]["sessions"], 0)
            (self.root / 'registry.json').write_text('{"sessions": [{"side":"claude"},{"side":"codex"}]}', encoding='utf8')
            self.assertEqual(m.overview()["codex"]["sessions"], 1)

    def test_registry_reasons_are_separate_and_bounded(self):
        warning = self.m.registry_warning
        self.assertEqual(warning(dict(skipped="token", wrong=["bad"])), "")
        self.assertIn("讀不到", warning(dict(skipped="registry")))
        self.assertIn("格式", warning(dict(skipped="registry", wrong=[])))
        detail = warning(dict(skipped="registry", wrong=["測試\n組", "", "b", "c", "d", "ignored"]))
        self.assertIn("測試組", detail)
        self.assertIn("未填名牌", detail)
        self.assertNotIn("ignored", detail)
        for report in ({}, {"wrong": []}, {"wrong": ["測試組"]}):
            message = warning(dict(skipped="registry", **report))
            self.assertIn("截圖", message)
            self.assertIn("不要刪除 registry.json", message)

    def test_only_current_collector_can_report_a_blocked_registry(self):
        m, ts = self.m, time.time()
        last = dict(t=ts, skipped="registry", wrong=["測試組"])
        poll = dict(pid=10, round=last)
        notes = {"receiver-codex.json": dict(pid=10, started=ts-10, core={"build":111}), "poller-codex.json": poll}
        with patch.object(m, "installed", return_value=None), patch.object(m.life, "app_presence", return_value="installed"), \
                patch.object(m.life, "lock_in_use", return_value=True), \
                patch.object(m.life, "read_json", side_effect=lambda path, default: notes.get(path.name, default)):
            status = lambda: m.state("codex", [])
            self.assertIn("測試組", status()["registry_warning"])
            self.assertFalse(status()["receiving"])
            for change in (dict(released=True), dict(pid=92)):
                with patch.dict(poll, change):
                    self.assertEqual(status()["registry_warning"], "")
            for t in (ts - 241, ts - 15, ts + 60):
                with patch.dict(last, t=t):
                    self.assertEqual(status()["registry_warning"], "")
            poll.update(round=dict(t=ts, read=["1"]), whole=dict(t=ts, began=ts-10))
            self.assertEqual(status()["registry_warning"], "")
            self.assertTrue(status()["receiving"])

    def test_claude_remote_market_refresh(self):
        m = self.m
        for source, code in (("directory", 0), ("github", 0), ("git", 1)):
            market = {"ai-room": {"source": {"source": source}}}
            with self.subTest(source=source), patch.object(m, "installed", return_value=self.root), \
                    patch.object(m, "bundle", return_value=dict(side="claude", build=108)), \
                    patch.object(m, "same_package", side_effect=[False, True]), \
                    patch.object(m.life, "read_json", return_value=market), \
                    patch.object(m.life, "app_presence", return_value="installed"), \
                    patch.object(m.life, "app_cli", return_value=("tool", "")), \
                    patch.object(m.life, "_app_run", return_value=(code, "")) as cli:
                if code:
                    with self.assertRaisesRegex(ValueError, "市集"):
                        m.install("claude")
                else:
                    m.install("claude")
                expected = [] if source == "directory" else [["plugin", "marketplace", "update", "ai-room"]]
                if not code:
                    expected.append(["plugin", "update", m.ID, "--scope", "user"])
                self.assertEqual(expected, [call.args[3] for call in cli.call_args_list])

    def test_first_install_and_second_check_show_platform_next_step(self):
        m = self.m
        for side, hint in (("codex", "掛勾"), ("claude", "/reload-plugins")):
            for again in (True, False):
                present = ["installed"] if again else ["absent", "installed"]
                with self.subTest(side=side, again=again), patch.object(m, "installed", return_value=self.root), \
                        patch.object(m, "same_package", return_value=True), \
                        patch.object(m.life, "app_presence", side_effect=present), \
                        patch.object(m.life, "app_cli", return_value=("tool","")), \
                        patch.object(m.life, "_app_run", return_value=(0,"")):
                    message = m.install(side)
                    self.assertIn("讀取設定進度", message)
                    self.assertIn(hint, message)
                    self.assertNotIn("啟用新版收件", message)

    def test_enable_requires_selected_platform_to_have_finished(self):
        m = self.m
        with patch.object(m, "installed", side_effect=lambda s: m.ROOT / "plugins" / s), \
                patch.object(m.life, "app_presence", return_value="installed"), \
                patch.object(m.life, "side_bot", return_value="1234"), \
                patch.object(m.life, "record", return_value={"sides":{s:{"path":"ok"} for s in ("claude","codex")}}), \
                patch.object(m.wizard, "progress_now", side_effect=lambda s: {"joined":True,"wake_ok":s=="codex"}), \
                patch.object(m.wizard, "status_from", side_effect=lambda s,p,r: None if p["wake_ok"] else 8):
            view = m.overview()
            self.assertTrue(view["ready"])
            self.assertTrue(view["codex"]["can_activate"])
            self.assertFalse(view["claude"]["can_activate"])
            self.assertIn("啟用新版收件", m.install("codex"))
            self.assertNotIn("啟用新版收件", m.install("claude"))
            with self.assertRaisesRegex(ValueError,"讀取設定進度"):
                m.activate("claude")
            with patch.object(m.wizard, "progress_now", side_effect=OSError()):
                self.assertFalse(m.setup_finished("codex"))
            with patch.object(m.wizard, "status_from", side_effect=RuntimeError()):
                self.assertFalse(m.overview()["codex"]["can_activate"])
            with patch.object(m.life, "side_bot", return_value=""):
                self.assertFalse(m.setup_finished("codex"))
            # Existing Codex connector may own the bot outside either room config.
            m.CONFIG.write_text(json.dumps(dict(guild="1", main="2")), encoding="utf8")
            self.assertFalse(m.configured(m.read_config()[0]))
            self.assertTrue(m.setup_finished("codex"))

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
