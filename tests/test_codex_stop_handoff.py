"""A desktop turn must not wait for a failed app probe, collector restart, or a busy lock."""
import os
import time
import unittest
from unittest.mock import patch
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_codex_wake import Args, SID, Fixture, bridge, room  # noqa: E402


class DesktopStop(Fixture):
    def setUp(self):
        super().setUp()
        verified = patch.object(bridge, '_verified_app', None, create=True)
        verified.start()
        self.addCleanup(verified.stop)
        bridge.app_wake = self.saved['app_wake']
        env = patch.dict(os.environ, CODEX_INTERNAL_ORIGINATOR_OVERRIDE='Codex Desktop')
        env.start()
        self.addCleanup(env.stop)
        self.event()
        self.cache = room.STATE / 'codex-app.json'

    def test_probe_failure_during_stop_then_collector_recovers(self):
        room.write_json(self.cache, dict(exe='codex.exe', runs=False, checked=time.time()))
        with patch.object(room, 'receiver_alive', return_value=True):
            self.assertEqual(bridge.wait(Args()), 0)
        self.assertEqual(self.idle()['turn_id'], 'turn-1')
        self.mail()
        bridge.wake_idle()
        self.assertFalse(self.queued)
        self.assertTrue(self.idle())
        room.write_json(self.cache, dict(exe='codex.exe', runs=True, checked=time.time()))
        with patch.object(time, 'time', return_value=time.time()+65):
            bridge.wake_idle()
            bridge.wake_idle()
        self.assertEqual([x[1] for x in self.queued], [SID])
        self.assertEqual(self.linked, [SID])

    def test_desktop_no_cached_exe_no_collector_does_not_probe_or_block(self):
        with patch.object(room, 'receiver_alive', return_value=False), \
                patch.object(bridge, 'app_codex', side_effect=AssertionError('looked for app')):
            self.assertEqual(bridge.wait(Args()), 0)
        self.assertEqual(self.idle()['turn_id'], 'turn-1')
        self.mail()
        bridge.wake_idle()
        self.assertEqual(self.linked, [SID])

    def test_explicit_legacy_mode_keeps_waiter(self):
        bridge.config = lambda: {'codex_wake': False}
        self.assertEqual(bridge.wait(Args()), 'blocking')

    def test_running_collector_does_not_need_a_second_network_check(self):
        with patch.object(room, 'receiver_alive', return_value=True), \
                patch.object(bridge, 'token_for', side_effect=AssertionError('credential helper')), \
                patch.object(bridge, 'check_channel', side_effect=AssertionError('HTTP')):
            self.assertEqual(bridge.wait(Args()), 0)
        self.assertEqual(self.idle()['turn_id'], 'turn-1')

    def test_empty_lookup_keeps_only_the_unchanged_verified_executable(self):
        exe = room.STATE / 'codex.exe'
        exe.parent.mkdir(parents=True, exist_ok=True)
        exe.write_bytes(b'verified')
        probe = self.saved['check_app']
        now = time.time()
        with patch.object(bridge, 'app_candidates', side_effect=[[str(exe)], [], []]), \
                patch.object(bridge.subprocess, 'run', return_value=bridge.subprocess.CompletedProcess(
                    [], 0, stdout='codex', stderr='')) as run:
            self.assertEqual(probe(force=True), str(exe))
            with patch.object(time, 'time', return_value=now + 610):
                self.assertEqual(probe(), str(exe))
                self.assertTrue(room.read_json(self.cache, {})['runs'])
            exe.write_bytes(b'replaced')
            with patch.object(time, 'time', return_value=now + 1220):
                self.assertIsNone(probe())
                self.assertFalse(room.read_json(self.cache, {})['runs'])
            run.assert_called_once()

    def test_empty_lookup_never_trusts_a_cache_path_alone(self):
        room.write_json(self.cache, dict(exe=str(Path(__file__)), runs=True, checked=0))
        with patch.object(bridge, 'app_candidates', return_value=[]), \
                patch.object(bridge.subprocess, 'run', side_effect=AssertionError('cached path')):
            self.assertIsNone(self.saved['check_app']())
            self.assertFalse(room.read_json(self.cache, {})['runs'])

    def test_failed_discovery_is_retried_before_ten_minutes(self):
        room.write_json(self.cache, dict(exe='codex.exe', runs=False, checked=time.time()-61))
        probe = self.saved['check_app']
        with patch.object(bridge, 'app_candidates', return_value=['codex.exe']) as candidates, \
                patch.object(bridge.subprocess, 'run', return_value=bridge.subprocess.CompletedProcess(
                    [], 0, stdout='codex', stderr='')):
            self.assertEqual(probe(), 'codex.exe')
            self.assertEqual(probe(), 'codex.exe')
            candidates.assert_called_once()

    def test_busy_lock_never_enters_the_long_wait_or_overwrites_queue(self):
        mark = dict(side='codex', turn_id='previous', queued=True, since=time.time())
        room.write_json(room.idle_path(SID), mark)
        with patch.object(bridge, 'wake_lock', return_value=None):
            self.assertEqual(bridge.wait(Args()), 0)
        self.assertEqual(self.idle(), mark)
        self.assertFalse(self.queued)

    def test_already_delivered_mail_is_still_said_once_if_app_down(self):
        room.write_json(self.cache, dict(exe='codex.exe', runs=False, checked=time.time()))
        self.mail()
        with patch.object(room, 'receiver_alive', return_value=True):
            self.assertEqual(bridge.wait(Args()), 0)
            self.assertEqual(self.printed()['decision'], 'block')
            self.out.truncate(0)
            self.out.seek(0)
            self.assertEqual(bridge.wait(Args()), 0)
            self.assertIsNone(self.printed())
            self.assertTrue(self.idle())

    def test_no_launcher_environment_but_last_desktop_copy_was_known(self):
        for key in ('CODEX_INTERNAL_ORIGINATOR_OVERRIDE', 'CODEX_APP_RUNTIME_CLI_PATH', 'CODEX_APP_TOOLS_PIPE_PATH'):
            os.environ.pop(key, None)
        room.write_json(self.cache, dict(exe='codex.exe', runs=False, checked=time.time()))
        with patch.object(room, 'receiver_alive', return_value=True):
            self.assertEqual(bridge.wait(Args()), 0)
        self.assertEqual(self.idle()['turn_id'], 'turn-1')


if __name__ == '__main__':
    unittest.main()
