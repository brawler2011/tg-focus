#!/usr/bin/python3
"""User-session Telegram focus barrier. No privileged operations."""
import fcntl
import json
import logging
import math
import os
from pathlib import Path
import secrets
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import time

APP_DIR = Path(__file__).resolve().parent
STATE_DIR = Path(os.environ.get('XDG_STATE_HOME', Path.home() / '.local/state')) / 'tg-focus'
RUNTIME = Path(os.environ.get('XDG_RUNTIME_DIR', f'/run/user/{os.getuid()}')) / 'tg-focus'
SOCKET = RUNTIME / 'control.sock'
# Executable names of Telegram Desktop across distros (Arch/Fedora/Flatpak: Telegram,
# Debian/Ubuntu/Snap: telegram-desktop). Processes are matched by this basename.
TELEGRAM_NAMES = {'Telegram', 'telegram-desktop'}
FLATPAK_ID = 'org.telegram.desktop'
DURATION = 8 * 3600
WAIT = 30


def boottime():
    return time.clock_gettime(time.CLOCK_BOOTTIME)


def equation():
    values = [n for n in range(-12, 13) if n]
    a = secrets.choice(values)
    b = secrets.choice([n for n in values if n != a])
    linear, constant = -(a + b), a * b
    text = 'x²'
    if linear:
        text += f' {"+" if linear > 0 else "−"} {abs(linear)}x'
    text += f' {"+" if constant > 0 else "−"} {abs(constant)} = 0'
    return (a, b), text


class Focus:
    def __init__(self, directory=STATE_DIR):
        self.path = directory / 'state.json'
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.until = 0
        self.challenge = None
        if self.path.exists():
            self.until = float(json.loads(self.path.read_text())['until'])
            if not math.isfinite(self.until):
                raise ValueError('Invalid focus deadline')
        self.status()

    def save(self):
        temp = self.path.with_suffix('.tmp')
        with temp.open('w') as file:
            os.chmod(temp, 0o600)
            json.dump({'until': self.until}, file)
            file.flush()
            os.fsync(file.fileno())
        temp.replace(self.path)

    def status(self):
        if self.until and self.until <= time.time():
            self.until = 0
            self.challenge = None
            self.save()
        return {'active': bool(self.until), 'until': self.until,
                'remaining': max(0, math.ceil(self.until - time.time()))}

    def request(self, req):
        state = self.status()
        action = req.get('action')
        if action == 'status':
            return state
        if action == 'start':
            if not state['active']:
                self.until = time.time() + DURATION
                self.challenge = None
                self.save()
            return self.status()
        if action == 'challenge':
            if not state['active']:
                return state
            roots, text = equation()
            self.challenge = {'token': secrets.token_hex(24), 'roots': roots,
                              'text': text, 'ready': boottime() + WAIT}
            return {**state, 'token': self.challenge['token'], 'equation': text, 'wait': WAIT}
        if action == 'cancel':
            if self.challenge and req.get('token') == self.challenge['token']:
                self.challenge = None
            return state
        if action == 'answer':
            if not state['active']:
                return state
            c = self.challenge
            if not c or req.get('token') != c['token']:
                return {'error': 'Задание устарело. Открой окно заново.'}
            if boottime() < c['ready']:
                return {'error': 'Сначала дождись окончания паузы.'}
            roots = req.get('roots')
            if (not isinstance(roots, list) or len(roots) != 2
                    or any(type(n) is not int for n in roots)
                    or sorted(roots) != sorted(c['roots'])):
                return {'error': 'Корни не подошли. Попробуй ещё раз.'}
            self.until = 0
            self.challenge = None
            self.save()
            return self.status()
        return {'error': 'Неизвестная команда'}


def telegram_command():
    """Command that launches Telegram on this system, or None."""
    custom = os.environ.get('TG_FOCUS_TELEGRAM')
    if custom:
        return shlex.split(custom)
    for name in ('Telegram', 'telegram-desktop'):
        path = shutil.which(name)
        if path:
            return [path]
    if shutil.which('flatpak') and subprocess.run(
            ['flatpak', 'info', FLATPAK_ID], capture_output=True).returncode == 0:
        return ['flatpak', 'run', FLATPAK_ID]
    return None


def is_telegram(exe):
    if exe.endswith(' (deleted)'):
        exe = exe[:-len(' (deleted)')]
    return os.path.basename(exe) in TELEGRAM_NAMES


def telegram_processes():
    for proc in Path('/proc').iterdir():
        if not proc.name.isdigit():
            continue
        try:
            if proc.stat().st_uid == os.getuid() and is_telegram(os.readlink(proc / 'exe')):
                # starttime distinguishes processes when a PID is reused.
                start = (proc / 'stat').read_text().rsplit(')', 1)[1].split()[19]
                yield int(proc.name), start
        except (OSError, ValueError):
            continue


class Guard:
    def __init__(self):
        self.pending = {}

    def tick(self, active):
        if not active:
            self.pending.clear()
            return
        current = dict(telegram_processes())
        for pid, start in current.items():
            key = (pid, start)
            try:
                if key not in self.pending:
                    os.kill(pid, signal.SIGTERM)
                    self.pending[key] = boottime()
                elif boottime() - self.pending[key] >= 3:
                    os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        self.pending = {k: t for k, t in self.pending.items() if current.get(k[0]) == k[1]}


def serve():
    RUNTIME.mkdir(mode=0o700, parents=True, exist_ok=True)
    lock = (RUNTIME / 'daemon.lock').open('w')
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    focus = Focus()
    guard = Guard()
    SOCKET.unlink(missing_ok=True)
    with socket.socket(socket.AF_UNIX) as server:
        server.bind(str(SOCKET))
        os.chmod(SOCKET, 0o600)
        server.listen(8)
        server.settimeout(0.5)
        while True:
            guard.tick(focus.status()['active'])
            try:
                conn, _ = server.accept()
            except TimeoutError:
                continue
            with conn:
                conn.settimeout(0.5)
                try:
                    with conn.makefile('rb') as stream:
                        line = stream.readline(4097)
                    if len(line) > 4096:
                        raise ValueError('Request too long')
                    req = json.loads(line)
                    if not isinstance(req, dict):
                        raise ValueError('Expected an object')
                    result = focus.request(req)
                    conn.sendall((json.dumps(result) + '\n').encode())
                except (OSError, ValueError, TypeError, KeyError):
                    logging.exception('Control request failed')


def rpc(action, **kwargs):
    for attempt in range(2):
        try:
            with socket.socket(socket.AF_UNIX) as client:
                client.settimeout(3)
                client.connect(str(SOCKET))
                client.sendall((json.dumps({'action': action, **kwargs}) + '\n').encode())
                with client.makefile('rb') as stream:
                    return json.loads(stream.readline(8192))
        except (ConnectionError, FileNotFoundError):
            if attempt:
                raise
            subprocess.run(['systemctl', '--user', 'start', 'tg-focus.service'], check=True)
            time.sleep(0.15)


def format_time(seconds):
    hours, rest = divmod(max(0, seconds), 3600)
    minutes, seconds = divmod(rest, 60)
    return f'{hours:02}:{minutes:02}:{seconds:02}'


def gui():
    import gi
    gi.require_version('Gtk', '3.0')
    from gi.repository import Gtk, Gio, GLib

    class Application(Gtk.Application):
        def __init__(self):
            super().__init__(application_id='io.github.brawler2011.TgFocus',
                             flags=Gio.ApplicationFlags.FLAGS_NONE)
            self.window = None
            self.token = None
            self.deadline = 0
            self.last_wait = None
            self.was_active = None

        def do_activate(self):
            if self.window:
                self.window.present()
                return
            self.window = Gtk.ApplicationWindow(application=self, title='Фокус — Telegram')
            self.window.set_default_size(440, 260)
            self.window.set_resizable(False)
            self.window.connect('destroy', self.closed)
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14, margin=24)
            self.window.add(box)
            title = Gtk.Label()
            title.set_markup('<big><b>Время для своих дел</b></big>')
            box.pack_start(title, False, False, 0)
            self.status_label = Gtk.Label()
            box.pack_start(self.status_label, False, False, 0)
            self.message = Gtk.Label(label='Разблокировка завершит режим полностью.')
            self.message.set_line_wrap(True)
            box.pack_start(self.message, False, False, 0)
            self.button = Gtk.Button(label='Завершить режим')
            self.button.connect('clicked', self.begin)
            box.pack_start(self.button, False, False, 0)
            self.task = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
            self.task.set_no_show_all(True)
            self.equation_label = Gtk.Label()
            self.task.pack_start(self.equation_label, False, False, 0)
            row = Gtk.Box(spacing=10)
            self.entries = [Gtk.Entry(), Gtk.Entry()]
            for index, entry in enumerate(self.entries, 1):
                entry.set_placeholder_text(f'Корень {index}')
                entry.set_width_chars(10)
                entry.connect('activate', self.answer)
                row.pack_start(entry, True, True, 0)
            self.task.pack_start(row, False, False, 0)
            self.submit = Gtk.Button(label='Разблокировать')
            self.submit.connect('clicked', self.answer)
            self.task.pack_start(self.submit, False, False, 0)
            box.pack_start(self.task, False, False, 0)
            self.window.show_all()
            self.timer = GLib.timeout_add(250, self.update)
            self.update()
            self.window.present()

        def closed(self, *_):
            if self.token:
                try:
                    rpc('cancel', token=self.token)
                except Exception:
                    pass
            self.window = None
            self.quit()

        def begin(self, *_):
            try:
                result = rpc('challenge')
                if not result.get('active'):
                    self.update()
                    return
                self.token = result['token']
                self.deadline = boottime() + result['wait']
                self.equation_label.set_text(result['equation'])
                self.button.hide()
                self.task.set_no_show_all(False)
                self.task.show_all()
                self.update()
            except Exception as error:
                self.message.set_text(f'Ошибка службы: {error}')

        def answer(self, *_):
            if not self.token or boottime() < self.deadline:
                return
            try:
                roots = [int(entry.get_text().strip().replace('−', '-')) for entry in self.entries]
            except ValueError:
                self.message.set_text('Введи два целых корня, каждый в своём поле.')
                return
            try:
                result = rpc('answer', token=self.token, roots=roots)
                if 'error' in result:
                    self.message.set_text(result['error'])
                else:
                    self.update()
            except Exception as error:
                self.message.set_text(f'Ошибка службы: {error}')

        def update(self):
            if not self.window:
                return False
            try:
                state = rpc('status')
                if not state['active']:
                    self.status_label.set_text('Режим завершён. Telegram доступен без ограничений.')
                    self.message.set_text('Новая блокировка включается только вручную.')
                    self.button.hide()
                    self.task.hide()
                    self.token = None
                    self.was_active = False
                    return True
                if self.was_active is False:
                    self.button.show()
                    self.message.set_text('Разблокировка завершит режим полностью.')
                self.was_active = True
                self.status_label.set_text('До окончания: ' + format_time(state['remaining']))
                if self.token:
                    wait = max(0, math.ceil(self.deadline - boottime()))
                    self.task.set_sensitive(wait == 0)
                    if wait != self.last_wait:
                        self.message.set_text(f'Пауза: {wait} сек.' if wait else 'Реши уравнение и введи оба корня.')
                    self.last_wait = wait
            except Exception as error:
                self.status_label.set_text(f'Ошибка службы: {error}')
                self.task.set_sensitive(False)
            return True

    return Application().run([sys.argv[0]])


def main():
    command = sys.argv[1] if len(sys.argv) > 1 else 'start'
    if command == 'daemon':
        serve()
        return 0
    if command == 'window':
        return gui()
    if command == 'status':
        print(json.dumps(rpc('status'), ensure_ascii=False))
        return 0
    if command == 'start':
        before = rpc('status')
        rpc('start')
        if before['active']:
            return gui()
        subprocess.run(['notify-send', '-a', 'Фокус', 'Фокус включён на 8 часов',
                        'Telegram закрыт. Для досрочного выхода — пауза и уравнение.'], check=False)
        return 0
    if command == 'unlock':
        return gui()
    if command == 'launch-telegram':
        if rpc('status')['active']:
            return gui()
        command = telegram_command()
        if not command:
            raise RuntimeError('Telegram не найден. Укажи команду в TG_FOCUS_TELEGRAM.')
        os.execvp(command[0], [*command, *sys.argv[2:]])
    raise SystemExit('Использование: tg-focus start|status|unlock|launch-telegram')


if __name__ == '__main__':
    try:
        sys.exit(main())
    except Exception as error:
        logging.exception('tg-focus failed')
        subprocess.run(['notify-send', '-u', 'critical', 'Ошибка режима фокуса', str(error)], check=False)
        sys.exit(1)
