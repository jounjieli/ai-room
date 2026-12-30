"""Exercise the first-install guard in an empty room, offline."""
import importlib.util
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

APP = "123456789012345678"
SERVER = "222222222222222222"
TAG = "abcdef0123456789"
SAMPLE = "offline-placeholder"


class RoomPair(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.room = Path(folder.name)
        p = Path(__file__).resolve().parents[1] / "tools/room_pair.py"
        spec = importlib.util.spec_from_file_location("lab_pair", p)
        self.m = importlib.util.module_from_spec(spec)
        with patch.dict(os.environ, AI_ROOM_HOME=str(self.room)), patch.dict(sys.modules), \
                patch.object(sys, "path", sys.path[:]):
            for name in ("ai_room", "room_control", "plugin_life", "plugin_setup"):
                sys.modules.pop(name, None)
            spec.loader.exec_module(self.m)
        self.assertEqual(self.m.life.ROOM, self.room)
        self.check = self.m.PairCheck("codex", SERVER, APP, TAG)
        self.w = self.m.wizard
        self.target = self.room / "test-store"
        self.facts = dict(app_id=APP, bot_id=APP)
        self.ask = Mock(return_value=([], self.facts))
        self.save = Mock(side_effect=lambda side, value, since, facts, check: None if check() else "closed")
        self.note = Mock()
        for mod, fields in [
            (self.m.life, dict(side_bot=lambda side: None, side_bots_known=lambda side: [],
                               setup_token_paths=lambda side: [self.target])),
            (self.w, dict(still_installed=lambda side, since: True, room_guild=lambda *a: SERVER,
                          progress_now=lambda side: {}, id_in_token=lambda s: APP, token_shape=lambda s: [],
                          ask_discord=self.ask, keep_token=self.save, note_window=self.note))]:
            mock = patch.multiple(mod, **fields)
            mock.start()
            self.addCleanup(mock.stop)

    def finish(self, sample=SAMPLE, status=1):
        code, msg = self.check.give(sample)
        self.assertEqual(status, code)
        self.assertNotIn(SAMPLE, msg + str(self.note.call_args_list))
        self.assertFalse(self.check.token)

    def test_once_only_even_after_success(self):
        self.finish(status=0)
        self.finish()
        self.ask.assert_called_once()
        self.save.assert_called_once()

    def test_cross_app_no_network_no_retry(self):
        with patch.object(self.w, "id_in_token", return_value=SERVER):
            self.finish()
        self.finish()
        self.ask.assert_not_called()
        self.save.assert_not_called()

    def test_size_before_network(self):
        self.finish(SAMPLE * 30)
        self.ask.assert_not_called()

    def test_clipboard_cleanup_on_rejected_paste(self):
        for case in ("expired", "format", "other"):
            self.check = self.m.PairCheck("codex", SERVER, APP, TAG)
            self.check.pasted_at = 35
            if case == "expired":
                self.check.expires = 0
            with patch.object(self.m, "clear_current") as clear, \
                    patch.object(self.w, "id_in_token", return_value=SERVER if case == "other" else APP):
                self.finish(SAMPLE * 30 if case == "format" else SAMPLE)
                clear.assert_called_once_with(35)
        self.ask.assert_not_called()
        self.save.assert_not_called()

    def test_missing_or_conflicting_identity(self):
        for key in ("app_id", "bot_id"):
            for actual in ("", SERVER):
                with self.subTest(key=key, actual=actual):
                    self.check = self.m.PairCheck("codex", SERVER, APP, TAG)
                    self.ask.return_value = [], dict(self.facts, **{key: actual})
                    self.finish()
        self.save.assert_not_called()

    def test_expired(self):
        self.check.expires = 0
        self.finish()
        self.ask.assert_not_called()

    def test_existing_store_blocks(self):
        self.target.touch()
        self.finish()
        self.ask.assert_not_called()

    def test_other_bot_blocks(self):
        with patch.object(self.m.life, "side_bots_known", side_effect=lambda side: [APP] if side == "claude" else []):
            self.finish()
        self.ask.assert_not_called()

    def test_changed_guild_during_validation(self):
        with patch.object(self.w, "room_guild", side_effect=[SERVER, APP]):
            self.finish()
        self.save.assert_called_once()
        self.assertFalse(self.check.attempt.writing)

    def test_cancel_during_validation(self):
        self.ask.side_effect = lambda value: (self.check.stop() and ([], self.facts))
        self.finish()
        self.assertFalse(self.check.attempt.writing)

    def test_incomplete_results_are_distinct(self):
        for issue, status in [(self.w.READBACK, self.w.READ_BACK_OTHER),
                              (self.w.UNRECORDED, self.w.KEPT_UNRECORDED)]:
            self.check = self.m.PairCheck("claude", SERVER, APP, TAG)
            self.save.side_effect = None
            self.save.return_value = issue
            self.finish(status=status)
            self.finish()

    def test_refuse_bad_launch(self):
        for args in [("other", SERVER, APP, TAG), ("codex", SERVER, APP, "0"),
                     ("codex", "", APP, TAG), ("claude", SERVER, SAMPLE, TAG)]:
            self.assertEqual(2, self.m.main(*args))

    def test_clear_only_the_pasted_item_with_clipboard_locked(self):
        for sequence, current, opened, cleared in [(12, 12, True, True), (20, 21, True, False),
                                                   (0, 0, True, False), (2, 2, False, False)]:
            user = Mock()
            user.OpenClipboard.return_value = opened
            user.GetClipboardSequenceNumber.return_value = current
            self.assertEqual(cleared, self.m.clear_current(sequence, user))
            self.assertEqual(cleared, user.EmptyClipboard.called)
            self.assertEqual(bool(sequence and opened), user.CloseClipboard.called)

    def test_probe_does_not_expose_other_app_or_saved_metadata(self):
        info = {"state": "done", "facts": {"app_id": APP, "bot_id": APP, "side": "codex",
                "ok": True, "window_open": False, "token_saved": True, "sealed": SAMPLE}}
        with patch.object(self.w, "check_step4", return_value=info):
            self.assertTrue(self.m.probe("codex", SERVER, APP)["ok"])
            got = self.m.probe("codex", SERVER, SERVER)
            self.assertFalse(got["ok"])
            self.assertNotIn(APP, str(got))
            self.assertNotIn(SAMPLE, str(got))
