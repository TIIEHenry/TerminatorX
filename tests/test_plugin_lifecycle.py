"""TX-14.5: terminal close and plugin disable release plugin resources."""

import io
import os
import signal
import sys
import threading
from types import SimpleNamespace

import pytest
from gi.repository import GLib, GObject, Gtk, Vte

from terminatorlib.plugin import PluginRegistry
from terminatorlib.plugins import activitywatch, command_notify, custom_commands, dir_open
from terminatorlib.plugins import logger, mousefree_url_handler, remote
from terminatorlib.plugins import save_last_session_layout


class _Vte(GObject.GObject):
    __gsignals__ = {'contents-changed': (GObject.SignalFlags.RUN_LAST, None, ())}

    def get_cursor_position(self):
        return 1, 2


class _Terminal(GObject.GObject):
    __gsignals__ = {
        name: (GObject.SignalFlags.RUN_LAST, None, ())
        for name in ('focus-in', 'pre-close-term')
    }

    def __init__(self, cwd='/tmp'):
        super().__init__()
        self.vte = _Vte()
        self.pid = os.getpid()
        self.cwd = cwd
        self.opened = []

    def get_vte(self):
        return self.vte

    def get_cwd(self):
        return self.cwd

    def open_url(self, url):
        self.opened.append(url)

    def set_profile(self, _widget, *, profile):
        self.profile = profile


def test_detach_continues_after_plugin_error(monkeypatch):
    registry = PluginRegistry()
    watching = {_Terminal()}

    def fail(_terminal):
        raise RuntimeError('test exception')

    monkeypatch.setattr(registry, 'instances', {
        'broken': SimpleNamespace(detach_terminal=fail, unload=lambda: fail(None)),
        'legacy': object(),
        'watching': SimpleNamespace(detach_terminal=watching.discard),
    })
    terminal, = watching
    registry.detach_terminal(terminal)
    registry.detach_terminal(terminal)
    registry.disable('broken')
    registry.disable('broken')
    assert not watching
    assert 'broken' not in registry.instances


@pytest.mark.parametrize('cls,timestamps', [
    (activitywatch.ActivityWatch, 'last_notifies'),
    (activitywatch.InactivityWatch, 'last_activities'),
])
def test_watch_disconnects_and_releases_terminal_on_close_and_unload(cls, timestamps):
    if not hasattr(activitywatch, 'Notify'):
        pytest.skip('libnotify typelib unavailable')
    plugin = cls()
    context = GLib.MainContext.default()
    for cleanup in (plugin.detach_terminal, lambda _terminal: plugin.unload()):
        term = _Terminal()
        plugin.watch(None, term)
        handler = plugin.watches[term]
        timer = plugin.timers.get(term)
        getattr(plugin, timestamps)[term] = 0
        plugin.watch(None, term)
        assert plugin.watches[term] == handler
        assert plugin.timers.get(term) == timer
        if timer is not None:
            assert context.find_source_by_id(timer) is not None
        cleanup(term)
        cleanup(term)
        assert not term.vte.handler_is_connected(handler)
        assert not plugin.watches and not plugin.timers and not getattr(plugin, timestamps)
        if timer is not None:
            assert context.find_source_by_id(timer) is None


def test_logger_close_releases_file_and_signal_even_if_flush_fails(monkeypatch):
    plugin = logger.Logger()
    term = _Terminal()
    fd = io.StringIO()
    handler = term.vte.connect('contents-changed', plugin.save)
    plugin.loggers[term.vte] = {'fd': fd, 'handler_id': handler, 'col': 0, 'row': 0}

    def fail(*_args):
        raise OSError('write failed')

    monkeypatch.setattr(plugin, 'write_content', fail)
    with pytest.raises(OSError, match='write failed'):
        plugin.detach_terminal(term)
    plugin.detach_terminal(term)
    assert not term.vte.handler_is_connected(handler)
    assert fd.closed and not plugin.loggers


def test_logger_unload_flushes_every_open_terminal(monkeypatch):
    plugin = logger.Logger()
    terms = [_Terminal(), _Terminal()]
    files = [io.StringIO(), io.StringIO()]
    handlers = [term.vte.connect('contents-changed', plugin.save) for term in terms]
    for term, fd, handler in zip(terms, files, handlers):
        plugin.loggers[term.vte] = {'fd': fd, 'handler_id': handler, 'col': 0, 'row': 0}
    pending = []
    monkeypatch.setattr(plugin, 'write_content', lambda *args: pending.append(args))
    plugin.unload()
    plugin.unload()
    assert pending == [(term.vte, 0, 0, 2, 1) for term in terms]
    assert all(fd.closed for fd in files)
    assert all(not term.vte.handler_is_connected(handler)
               for term, handler in zip(terms, handlers))


@pytest.mark.parametrize('module,cls', [
    (custom_commands, custom_commands.CustomCommandsMenu),
    (mousefree_url_handler, mousefree_url_handler.MouseFreeURLHandler),
])
def test_window_plugins_disconnect_on_close_and_unload(monkeypatch, module, cls):
    term = _Terminal()
    registry = PluginRegistry()
    monkeypatch.setattr(registry, 'available_plugins', {'window_plugin': cls})
    monkeypatch.setattr(registry, 'instances', {})
    for close_window_first in (True, False):
        window = Gtk.Window()
        app = SimpleNamespace(terminals=[term], get_windows=lambda: [window])
        monkeypatch.setattr(module, 'Terminator', lambda: app)
        registry.enable('window_plugin')
        plugin = registry.get_plugin_instance('window_plugin')
        for _ in range(2):
            plugin.attach_terminal(term)
        handler = plugin.windows[window]
        assert len(plugin.windows) == 1
        assert window.handler_is_connected(handler)
        if isinstance(plugin, mousefree_url_handler.MouseFreeURLHandler):
            focus_handler = plugin._attached_terms[term]
            plugin.cur_term = term
            registry.detach_terminal(term)
            registry.detach_terminal(term)
            assert not term.handler_is_connected(focus_handler)
            assert plugin.cur_term is None and not plugin._attached_terms
        if close_window_first:
            registry.detach_window(window)
            registry.detach_window(window)
            assert not plugin.windows and not window.handler_is_connected(handler)
        registry.disable('window_plugin')
        assert not plugin.windows
        assert not window.handler_is_connected(handler)
        window.destroy()


def test_layout_plugin_restores_signal_handlers_it_still_owns(monkeypatch):
    term = _Terminal()
    app = SimpleNamespace(terminals=[term])
    monkeypatch.setattr(save_last_session_layout, 'Terminator', lambda: app)
    watched_signals = (signal.SIGTERM, signal.SIGCHLD, signal.SIGHUP)
    current = {num: signal.SIG_DFL for num in watched_signals}

    def set_signal(num, handler):
        previous = current[num]
        current[num] = handler
        return previous

    monkeypatch.setattr(signal, 'signal', set_signal)
    monkeypatch.setattr(signal, 'getsignal', current.get)
    plugin = save_last_session_layout.SaveLastSessionLayout()
    handler = plugin._attached_terms[term]
    assert all(current[num] == plugin.signal_handler for num in watched_signals)
    current[signal.SIGHUP] = signal.SIG_IGN
    plugin.detach_terminal(term)
    assert not term.handler_is_connected(handler) and not plugin._attached_terms
    plugin.attach_terminal(term)
    handler = plugin._attached_terms[term]
    plugin.unload()
    assert not term.handler_is_connected(handler) and not plugin._attached_terms
    assert current == {signal.SIGTERM: signal.SIG_DFL, signal.SIGCHLD: signal.SIG_DFL,
                       signal.SIGHUP: signal.SIG_IGN}


def test_curr_dir_menu_item_uses_its_own_terminal():
    plugin = dir_open.CurrDirOpen()
    first = _Terminal('/first')
    second = _Terminal('/second')
    items = []
    plugin.callback(items, None, first)
    plugin.callback(items, None, second)
    items[0].activate()
    assert first.opened == ['file:///first'] and not second.opened
    for item in items:
        item.destroy()


def test_remote_stops_worker_sources_and_reenables(monkeypatch):
    term = _Terminal()
    app = SimpleNamespace(terminals=[term])
    monkeypatch.setattr(remote, 'Terminator', lambda: app)
    context = GLib.MainContext.default()
    for _ in range(2):
        polled = threading.Event()

        def poll(_watch, _pid):
            polled.set()

        monkeypatch.setattr(remote.RemoteProcWatch, '_has_remote_session', poll)
        plugin = remote.Remote()
        watch_id = plugin.watch_id
        clone_id = GLib.idle_add(lambda: GLib.SOURCE_CONTINUE)
        plugin.timeout_id = clone_id
        try:
            plugin._update_watches(None)
            assert polled.wait(timeout=2)
            thread = plugin.remote_proc_watch.thread
            assert thread.is_alive()
            assert context.find_source_by_id(watch_id) is not None
            plugin.currRemoteTerminals[term] = 'default'
            plugin.detach_terminal(term)
            assert not plugin.currRemoteTerminals and not plugin.remote_proc_watch.watches
            plugin.currRemoteTerminals[term] = 'original'
        finally:
            plugin.unload()
        assert term.profile == 'original'
        assert not thread.is_alive()
        assert context.find_source_by_id(watch_id) is None
        assert context.find_source_by_id(clone_id) is None
        assert not plugin.currRemoteTerminals and not plugin.remote_proc_watch.watches


def test_slow_remote_lookup_cannot_block_disable_or_repopulate_watches(monkeypatch):
    watch = remote.RemoteProcWatch([])
    started = threading.Event()
    release = threading.Event()

    def slow_lookup(_pid):
        started.set()
        release.wait(5)
        return object()

    monkeypatch.setattr(watch, '_has_remote_session', slow_lookup)
    watch.set_pids({os.getpid()})
    try:
        assert started.wait(2)
        watch.stop()
        assert watch.thread.is_alive() and not watch.watches
    finally:
        release.set()
        watch.thread.join(2)
    assert not watch.thread.is_alive() and not watch.watches


def test_command_notify_requires_vte_signal_and_libnotify():
    available = (command_notify.Notify is not None and
                 GObject.signal_lookup('notification-received', Vte.Terminal))
    assert command_notify.AVAILABLE == (['CommandNotify'] if available else [])


def test_command_notify_detaches_vte_signal_and_still_checks_focus(monkeypatch):
    class NotifyVte(_Vte):
        __gsignals__ = {
            'notification-received': (GObject.SignalFlags.RUN_LAST, None, (str, str)),
        }

        focused = False

        def has_focus(self):
            return self.focused

    def new_notification(summary, body, icon):
        return SimpleNamespace(show=lambda: messages.append((summary, body, icon)))

    messages = []
    notify = SimpleNamespace(init=lambda _name: None,
                             Notification=SimpleNamespace(new=new_notification))
    monkeypatch.setattr(command_notify, 'Notify', notify)
    first, second = _Terminal(), _Terminal()
    first.vte, second.vte = NotifyVte(), NotifyVte()
    app = SimpleNamespace(terminals=[first])
    monkeypatch.setattr(command_notify, 'Terminator', lambda: app)
    registry = PluginRegistry()
    monkeypatch.setattr(registry, 'available_plugins', {'CommandNotify': command_notify.CommandNotify})
    monkeypatch.setattr(registry, 'instances', {})

    registry.enable('CommandNotify')
    plugin = registry.get_plugin_instance('CommandNotify')
    first_id = plugin.watched[first][1]
    registry.attach_terminal(first)
    registry.attach_terminal(second)
    second_id = plugin.watched[second][1]
    assert plugin.watched[first][1] == first_id
    first.vte.emit('notification-received', 'First', 'background')
    second.vte.focused = True
    second.vte.emit('notification-received', 'Second', 'foreground')
    assert messages == [('First', 'background', 'terminator')]
    registry.detach_terminal(first)
    registry.detach_terminal(first)
    assert not first.vte.handler_is_connected(first_id)
    assert list(plugin.watched) == [second]
    registry.disable('CommandNotify')
    assert not plugin.watched and not second.vte.handler_is_connected(second_id)


def test_auto_theme_cancels_and_replaces_idle_without_duplicate_apply(monkeypatch, tmp_path):
    from terminatorlib import plugin as registry_module
    from terminatorlib.plugins import auto_theme

    if not hasattr(auto_theme, 'Handy'):
        pytest.skip('libhandy typelib unavailable')
    settings = Gtk.Settings.get_default()
    if settings is None:
        pytest.skip('GTK display unavailable')
    cls = auto_theme.AutoTheme
    for name, value in {
        'conn_handle': None, '_theme_settings': None, '_enabled': False,
        '_apply_source': None, '_applied_once': False, 'change_cb': None,
        'mode': 'Dark', 'variant': 'dark',
    }.items():
        monkeypatch.setattr(cls, name, value)
    applied = []
    schemes = []
    monkeypatch.setattr(cls, 'load_config', classmethod(lambda _cls: None))
    monkeypatch.setattr(cls, 'change_theme', staticmethod(applied.append))
    style = SimpleNamespace(set_color_scheme=schemes.append)
    monkeypatch.setattr(auto_theme.Handy.StyleManager, 'get_default', staticmethod(lambda: style))
    registry = PluginRegistry()
    source_module = 'tx_autotheme_lifecycle_fixture'
    (tmp_path / f'{source_module}.py').touch()
    monkeypatch.setitem(sys.modules, source_module, SimpleNamespace(
        AVAILABLE=['AutoTheme'], AutoTheme=cls,
    ))
    monkeypatch.setattr(registry, 'path', [str(tmp_path)])
    monkeypatch.setattr(registry, 'instances', {})
    monkeypatch.setattr(registry, 'available_plugins', {})
    monkeypatch.setattr(registry, 'done', False)
    monkeypatch.setattr(registry_module, 'Config', lambda: {'enabled_plugins': ['AutoTheme']})
    context = GLib.MainContext.default()
    try:
        registry.load_plugins()
        monitor, source = cls.conn_handle, cls._apply_source
        assert settings.handler_is_connected(monitor)
        assert context.find_source_by_id(source) is not None
        cls.change_cb = lambda _dark: None
        registry.disable('AutoTheme')
        cls.setup_theme_monitor()
        assert cls.conn_handle is None and cls.change_cb is None
        assert not settings.handler_is_connected(monitor)
        assert context.find_source_by_id(source) is None
        assert not applied and not cls._applied_once

        registry.enable('AutoTheme')
        monitor, source = cls.conn_handle, cls._apply_source
        registry.load_plugins(force=True)
        assert not settings.handler_is_connected(monitor)
        assert context.find_source_by_id(source) is None
        source = cls._apply_source
        assert context.find_source_by_id(source) is not None
        while context.find_source_by_id(source) is not None:
            assert context.iteration(False)
        assert applied == [True]
        assert schemes == [auto_theme.Handy.ColorScheme.FORCE_DARK]

        monitor = cls.conn_handle
        registry.load_plugins(force=True)
        assert not settings.handler_is_connected(monitor)
        assert settings.handler_is_connected(cls.conn_handle)
        assert cls._apply_source is None and cls._applied_once
        registry.disable('AutoTheme')
        assert cls.conn_handle is None and applied == [True]
    finally:
        registry.disable('AutoTheme')


def test_auto_theme_dialog_removes_its_screen_css_provider(monkeypatch):
    from terminatorlib.plugins import auto_theme

    if not hasattr(auto_theme, 'Handy'):
        pytest.skip('libhandy typelib unavailable')
    if Gtk.Settings.get_default() is None:
        pytest.skip('GTK display unavailable')
    added, removed = [], []
    add_provider = Gtk.StyleContext.add_provider_for_screen
    remove_provider = Gtk.StyleContext.remove_provider_for_screen

    def add(screen, provider, priority):
        added.append((screen, provider))
        add_provider(screen, provider, priority)

    def remove(screen, provider):
        removed.append((screen, provider))
        remove_provider(screen, provider)

    monkeypatch.setattr(Gtk.StyleContext, 'add_provider_for_screen', staticmethod(add))
    monkeypatch.setattr(Gtk.StyleContext, 'remove_provider_for_screen', staticmethod(remove))
    manager = SimpleNamespace(mode='Light', variant='light', list=['default'],
                              light='default', dark='default', change_cb=None)
    for _ in range(3):
        dialog = auto_theme.MySettingDialog(None, manager)
        try:
            dialog.add_css()
            assert manager.change_cb == dialog.change_cb
        finally:
            dialog.destroy()
        assert manager.change_cb is None
        assert added == removed
    assert len(added) == 3
