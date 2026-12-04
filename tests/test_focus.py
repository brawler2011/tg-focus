import importlib.util
import json
import os
from pathlib import Path
import shutil
import signal
import socket
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location('focus', HERE / 'tg_focus.py')
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


class FocusTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.focus = m.Focus(self.directory)

    def test_start_does_not_extend_and_restores(self):
        first = self.focus.request({'action': 'start'})
        self.assertTrue(first['active'])
        self.assertAlmostEqual(first['remaining'], 28800, delta=1)
        self.assertEqual(first['until'], self.focus.request({'action': 'start'})['until'])
        self.assertEqual(first['until'], m.Focus(self.directory).until)

    def test_expiration_and_restart(self):
        self.focus.until = time.time() - 1
        self.focus.save()
        self.assertFalse(m.Focus(self.directory).status()['active'])

    def challenge(self):
        self.focus.request({'action': 'start'})
        return self.focus.request({'action': 'challenge'})['token']

    def test_wait_enforced_server_side(self):
        token = self.challenge()
        roots = list(self.focus.challenge['roots'])
        self.assertIn('error', self.focus.request({'action': 'answer', 'token': token, 'roots': roots}))
        self.assertTrue(self.focus.status()['active'])

    def test_wrong_answer_and_full_unlock_persisted(self):
        token = self.challenge()
        self.focus.challenge['ready'] = 0
        self.assertIn('error', self.focus.request({'action': 'answer', 'token': token, 'roots': [99, 98]}))
        roots = list(reversed(self.focus.challenge['roots']))
        self.assertFalse(self.focus.request({'action': 'answer', 'token': token, 'roots': roots})['active'])
        self.assertFalse(m.Focus(self.directory).status()['active'])
        self.assertIsNone(self.focus.challenge)

    def test_cancel_and_restart_invalidate_challenge(self):
        token = self.challenge()
        self.focus.request({'action': 'cancel', 'token': token})
        self.assertIsNone(self.focus.challenge)
        self.assertIn('error', self.focus.request({'action': 'answer', 'token': token, 'roots': [1, 2]}))
        self.assertIsNone(m.Focus(self.directory).challenge)
        self.assertTrue(m.Focus(self.directory).status()['active'])

    def test_reopening_resets_wait_and_token(self):
        token = self.challenge()
        self.focus.challenge['ready'] = 0
        newer = self.focus.request({'action': 'challenge'})
        self.assertNotEqual(token, newer['token'])
        self.assertGreater(self.focus.challenge['ready'], m.boottime())

    def test_is_telegram_matches_known_names(self):
        self.assertTrue(m.is_telegram('/usr/bin/Telegram'))
        self.assertTrue(m.is_telegram('/app/bin/Telegram'))
        self.assertTrue(m.is_telegram('/snap/telegram-desktop/1/usr/bin/telegram-desktop'))
        self.assertTrue(m.is_telegram('/usr/bin/telegram-desktop (deleted)'))
        self.assertFalse(m.is_telegram('/usr/bin/python3'))

    def test_equations_have_small_distinct_integer_roots(self):
        for _ in range(200):
            roots, text = m.equation()
            a, b = roots
            self.assertNotEqual(a, b)
            self.assertTrue(all(0 < abs(x) <= 12 for x in roots))
            self.assertIn('x²', text)
            self.assertEqual(a*a - (a+b)*a + a*b, 0)

    def test_guard_only_targets_telegram_executable(self):
        fake = self.directory / 'Telegram'
        shutil.copy('/usr/bin/sleep', fake)
        with subprocess.Popen([str(fake), '60']) as target, subprocess.Popen(['/usr/bin/sleep', '60']) as other:
            try:
                with patch.object(m, 'TELEGRAM_NAMES', {'Telegram'}):
                    guard = m.Guard()
                    guard.tick(False)
                    self.assertIsNone(target.poll())
                    guard.tick(True)
                    target.wait(timeout=3)
                    self.assertEqual(target.returncode, -signal.SIGTERM)
                    self.assertIsNone(other.poll())
            finally:
                target.terminate() if target.poll() is None else None
                other.terminate()

    def test_guard_escalates_after_three_seconds(self):
        guard = m.Guard()
        with patch.object(m, 'telegram_processes', return_value=[(12345, 'start')]), patch.object(m.os, 'kill') as kill, patch.object(m, 'boottime', return_value=10):
            guard.tick(True)
            kill.assert_called_once_with(12345, signal.SIGTERM)
        with patch.object(m, 'telegram_processes', return_value=[(12345, 'start')]), patch.object(m.os, 'kill') as kill, patch.object(m, 'boottime', return_value=14):
            guard.tick(True)
            kill.assert_called_once_with(12345, signal.SIGKILL)
        guard.tick(False)
        self.assertEqual(guard.pending, {})

    def test_daemon_socket_and_restart(self):
        env = dict(os.environ, XDG_STATE_HOME=str(self.directory / 'state'), XDG_RUNTIME_DIR=str(self.directory))
        code = "import tg_focus as m; m.DURATION=2; m.TELEGRAM_NAMES=set(); m.serve()"
        sockpath = self.directory / 'tg-focus/control.sock'
        def start():
            proc = subprocess.Popen(['/usr/bin/python3', '-c', code], cwd=HERE, env=env)
            self.addCleanup(lambda: proc.poll() is None and (proc.terminate(), proc.wait(timeout=3)))
            for _ in range(100):
                try:
                    return proc, call('status')
                except (OSError, ValueError):
                    time.sleep(.02)
            self.fail('Daemon not ready')
        def call(action):
            with socket.socket(socket.AF_UNIX) as client:
                client.connect(str(sockpath))
                client.sendall((json.dumps({'action': action}) + '\n').encode())
                return json.loads(client.recv(4096))
        proc, state = start()
        self.assertFalse(state['active'])
        state = call('start')
        self.assertTrue(state['active'])
        proc.terminate()
        proc.wait(timeout=3)
        proc, restored = start()
        self.assertEqual(state['until'], restored['until'])
        time.sleep(2.1)
        self.assertFalse(call('status')['active'])
        self.assertEqual(sockpath.stat().st_mode & 0o777, 0o600)


if __name__ == '__main__':
    unittest.main()
