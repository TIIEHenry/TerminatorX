"""TX-14.1 to TX-14.3 and TX-14.5. Pane ownership and desktop subscriptions."""

import gc
from types import SimpleNamespace
import weakref

import pytest
from gi.repository import Gdk, Gio, GLib, Gtk

from terminatorlib import config
from terminatorlib.borg import Borg
from terminatorlib.close_confirm import request_close_terminal
from terminatorlib.factory import Factory
from terminatorlib.plugin import PluginRegistry
from terminatorlib.session import SessionManager
from terminatorlib.terminal import Terminal
from terminatorlib.terminal_popup_menu import TerminalPopupMenu
from terminatorlib.terminator import Terminator


def _drain():
    while Gtk.events_pending():
        Gtk.main_iteration_do(False)


@pytest.fixture
def panes(monkeypatch):
    app = Terminator()
    monkeypatch.setattr(app, 'windows', [])
    monkeypatch.setattr(app, 'terminals', [])
    monkeypatch.setattr(app, 'last_focused_term', None)
    monkeypatch.setattr(Gtk, 'main_quit', lambda: None)
    monkeypatch.setattr(Terminal, 'spawn_child', lambda *a, **kw: True)
    monkeypatch.setitem(app.config.base.global_config, 'ask_before_closing', 'never')
    monkeypatch.setitem(Borg._Borg__shared_state, 'SessionManager', {})
    window = Factory().make('Window')
    first = Factory().make('Terminal')
    window.add(first)
    window.show_all()
    window.split_axis(first, vertical=False)
    _drain()
    yield window
    window.destroy()
    _drain()


@pytest.mark.parametrize('how', ['find-visible', 'find-hidden', 'shell-exit',
                                 'overlay', 'legacy-zoom', 'group', 'open-menu'])
def test_pane_close_releases_only_the_departing_pane(panes, how, monkeypatch):
    app = Terminator()
    first, closing = app.terminals
    # A Python wrapper can disappear while GTK still owns the native widget.
    refs = [ref for obj in (closing, closing.titlebar, closing.vte,
                            closing.searchbar, closing._scale_popover)
            for ref in (weakref.ref(obj), obj.weak_ref())]
    if how.startswith('find'):
        closing.key_search()
        _drain()
        dialog = weakref.ref(closing.searchbar.dialog)
        closing.searchbar.end_search()
        assert not dialog().get_visible()
        if how == 'find-visible':
            closing.key_search()
            assert closing.searchbar.dialog is dialog()
        refs.extend((dialog, dialog().weak_ref()))
    elif how == 'overlay':
        assert panes.overlay_maximise(closing, animate=False)
    elif how == 'legacy-zoom':
        panes.zoom(closing, font_scale=True)
        assert panes.is_zoomed()
    elif how in ('group', 'open-menu'):
        monkeypatch.setattr(Gtk.Menu, 'popup_at_widget', lambda *args: None)
        if how == 'group':
            closing.create_popup_group_menu(closing.titlebar.ebox)
            refs.append(weakref.ref(closing.group_menu))
            closing.group_menu.emit('selection-done')
        else:
            popup = TerminalPopupMenu(closing)
            popup.show(closing.vte, anchor=closing.titlebar.ebox)
            refs.extend((weakref.ref(popup), weakref.ref(popup.popup_menu)))
            del popup  # closing the pane must work without selection-done
    _drain()
    if how == 'group':
        assert closing.group_menu is None

    events = []

    def detach(term):
        events.append((term is closing, term.vte is not None))

    monkeypatch.setitem(PluginRegistry().instances, 'close-probe',
                        SimpleNamespace(detach_terminal=detach))
    app.last_focused_term = panes.title.owner = closing
    closing.deferred_on_vte_size_allocate(closing.vte, None)
    source = closing.pending_on_vte_size_allocate
    if how == 'shell-exit':
        closing._on_child_exited_close(closing.vte, 0)
    else:
        assert request_close_terminal(closing)
    closing.close()
    assert events == [(True, True)]
    assert GLib.MainContext.default().find_source_by_id(source) is None
    assert app.terminals == [first]
    assert panes.get_child() is first
    assert first.vte is not None
    assert app.last_focused_term is not closing
    assert panes.title.owner is not closing
    del closing
    _drain()
    gc.collect()
    assert all(ref() is None for ref in refs)


def test_session_dirty_bursts_install_one_theme_callback(monkeypatch):
    subscriptions, reconfigured = [], []
    settings = SimpleNamespace(
        get_property=lambda key: 'initial',
        connect=lambda name, callback: subscriptions.append((name, callback)))
    monkeypatch.setattr(Gtk, 'Settings', SimpleNamespace(get_default=lambda: settings))
    monkeypatch.setitem(Borg._Borg__shared_state, 'Terminator', {})
    monkeypatch.setitem(Borg._Borg__shared_state, 'SessionManager', {})
    monkeypatch.setattr(Terminator, 'reconfigure', lambda self: reconfigured.append(1))
    session = SessionManager()
    session._timer = 1
    monkeypatch.setattr(session, 'is_writer', lambda: True)
    monkeypatch.setattr(session, '_check_display_lost', lambda: False)
    for _ in range(100):
        session.mark_dirty('configure-event')
    assert [name for name, callback in subscriptions] == ['notify::gtk-theme-name']
    settings.get_property = lambda key: 'new'
    subscriptions[0][1](settings, SimpleNamespace(name='gtk-theme-name'))
    assert reconfigured == [1]


def test_group_editor_does_not_hold_a_closed_sibling(panes):
    app = Terminator()
    first, closing = app.terminals
    event = SimpleNamespace(
        button=1, type=Gdk.EventType.BUTTON_PRESS,
        get_state=lambda: Gdk.ModifierType.SHIFT_MASK | Gdk.ModifierType.MOD4_MASK)
    assert first.on_group_button_press(None, event)
    assert first.targets_for_new_group == {first.uuid, closing.uuid}
    first.titlebar.groupentry_cancel(None, None)
    assert first.targets_for_new_group is None
    assert first.on_group_button_press(None, event)
    reference = weakref.ref(closing)
    assert request_close_terminal(closing)
    del closing
    _drain()
    gc.collect()
    assert reference() is None
    # Losing focus can cancel the entry as the split collapses.
    if first.targets_for_new_group is None:
        first.on_group_button_press(None, event)
    first.titlebar.groupentry.set_text('remaining')
    app.last_focused_term = None
    first.titlebar.groupentry_activate(None)
    assert first.group == 'remaining'
    assert first.targets_for_new_group is None


def test_desktop_settings_reconfigure_once_and_all_profiles_see_changes(monkeypatch):
    # A private backend keeps the user's desktop settings untouched.
    backend = Gio.memory_settings_backend_new()
    settings = SimpleNamespace(new=lambda schema: Gio.Settings.new_with_backend(
        schema, backend))
    monkeypatch.setattr(config, 'Gio', SimpleNamespace(
        Settings=settings, SettingsSchemaSource=Gio.SettingsSchemaSource))
    monkeypatch.setattr(config.Config, '_gsettings_connected', False)
    monkeypatch.setattr(config.Config, 'gsettings_interface', None)
    monkeypatch.setattr(config.Config, 'gsettings_wm', None)
    calls = []
    monkeypatch.setattr(Terminator, 'reconfigure', lambda self: calls.append(1))
    views = [config.Config() for _ in range(12)]
    for schema, key, getter, new_value in (
            ('interface', 'font-name', 'get_system_prop_font', 'Sans 21'),
            ('interface', 'monospace-font-name', 'get_system_mono_font', 'Mono 22'),
            ('wm.preferences', 'focus-mode', 'get_system_focus', 'sloppy')):
        calls.clear()
        for view in views:
            getattr(view, getter)()
        other = settings.new('org.gnome.desktop.' + schema)
        assert other.set_string(key, new_value)
        _drain()
        assert calls == [1]
        assert all(getattr(view, getter)() == new_value for view in views)
    fonts = settings.new('org.gnome.desktop.interface')
    assert fonts.set_string('font-name', '')
    assert fonts.set_string('monospace-font-name', '')
    assert views[0].get_system_prop_font() == 'Sans 10'
    assert views[0].get_system_mono_font() == 'Mono 10'
