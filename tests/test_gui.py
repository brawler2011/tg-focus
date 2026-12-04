"""Exercise actual GTK widgets against an isolated focus state."""
import sys
import tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import tg_focus as m
import gi
gi.require_version('Gtk', '3.0')
from gi.repository import GLib, Gtk

with tempfile.TemporaryDirectory() as directory:
    focus = m.Focus(Path(directory))
    m.WAIT = 0.3
    focus.request({'action': 'start'})
    m.rpc = lambda action, **kw: focus.request({'action': action, **kw})
    errors = []
    def widgets(widget):
        result = [widget]
        if isinstance(widget, Gtk.Container):
            for child in widget.get_children():
                result.extend(widgets(child))
        return result
    def run_step(step):
        try:
            step()
        except Exception as error:
            errors.append(error)
            for window in Gtk.Window.list_toplevels():
                window.destroy()
        return False
    def begin():
        window = next(w for w in Gtk.Window.list_toplevels() if w.get_title() == 'Фокус — Telegram')
        assert window.get_visible()
        next(w for w in widgets(window) if isinstance(w, Gtk.Button) and w.get_label() == 'Завершить режим').clicked()
        assert focus.challenge
    def answer():
        window = next(w for w in Gtk.Window.list_toplevels() if w.get_title() == 'Фокус — Telegram')
        entries = [w for w in widgets(window) if isinstance(w, Gtk.Entry)]
        assert len(entries) == 2
        for entry, root in zip(entries, focus.challenge['roots']):
            entry.set_text(str(root))
        button = next(w for w in widgets(window) if isinstance(w, Gtk.Button) and w.get_label() == 'Разблокировать')
        assert button.is_sensitive()
        button.clicked()
        assert not focus.status()['active']
        labels = [w.get_text() for w in widgets(window) if isinstance(w, Gtk.Label)]
        assert any('без ограничений' in text for text in labels)
        window.destroy()
    GLib.timeout_add(150, lambda: run_step(begin))
    GLib.timeout_add(900, lambda: run_step(answer))
    result = m.gui()
    if errors:
        raise errors[0]
    assert result == 0
    print('GTK window, pause, roots input and full unlock: OK (isolated state)')
