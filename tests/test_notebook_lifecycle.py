# 验收：TX-01.4、TX-09.1、TX-09.2、TX-14.1、TX-14.3。
"""Lifecycle checks with real Gtk notebook and tab widgets."""

import gc
import weakref

import pytest
from gi.repository import Gtk

from terminatorlib.borg import Borg
from terminatorlib.close_confirm import request_close_terminal
from terminatorlib.config import Config
from terminatorlib.factory import Factory
from terminatorlib.notebook import Notebook
from terminatorlib.terminal import Terminal
from terminatorlib.terminator import Terminator


def _pump():
    while Gtk.events_pending():
        Gtk.main_iteration_do(False)


@pytest.fixture
def make_window(monkeypatch):
    app = Terminator()
    monkeypatch.setattr(app, 'windows', [])
    monkeypatch.setattr(app, 'terminals', [])
    monkeypatch.setattr(app, 'last_focused_term', None)
    monkeypatch.setitem(Borg._Borg__shared_state, 'SessionManager', {})
    monkeypatch.setattr(Gtk, 'main_quit', lambda: None)
    monkeypatch.setattr(Terminal, 'spawn_child', lambda self, *a, **k: True)
    config = Config().base.global_config
    monkeypatch.setitem(config, 'close_button_on_tab', True)
    monkeypatch.setitem(config, 'ask_before_closing', 'never')
    monkeypatch.setitem(config, 'tab_position', 'left')
    factory = Factory()

    def build():
        window = factory.make('Window')
        window.add(factory.make('Terminal'))
        window.show_all()
        _pump()
        return window

    yield build

    for window in list(app.windows):
        window.destroy()
    _pump()


def test_reconfigure_keeps_one_reorder_handler(make_window, monkeypatch):
    from terminatorlib import session

    calls = []
    monkeypatch.setattr(session, 'try_mark_dirty', calls.append)
    window = make_window()
    first = window.get_child()
    window.tab_new(first)
    notebook = window.get_child()
    for _ in range(12):
        notebook.configure()

    notebook.reorder_child(first, 1)

    assert calls.count('page-reordered') == 1


def test_background_shell_exit_after_reconfigure_preserves_first_tab(make_window):
    window = make_window()
    first = window.get_child()
    window.tab_new(first)
    notebook = window.get_child()
    second = notebook.get_nth_page(1)
    notebook.split_axis(second, vertical=False)
    _pump()
    closing = Terminator().terminals[-1]
    split = notebook.get_nth_page(1)
    notebook.set_current_page(0)
    _pump()
    active = notebook.last_active_term[split]
    notebook.configure()
    assert notebook.last_active_term[split] == active

    closing._on_child_exited_close(closing.vte, 0)
    _pump()

    assert notebook.get_nth_page(1) is second
    assert notebook.get_current_page() == 0
    assert split not in notebook.last_active_term
    assert split not in notebook.last_maximised_term


@pytest.mark.parametrize('rotate', [False, True])
def test_close_inside_split_keeps_surviving_tab_lock_and_title(make_window, rotate):
    window = make_window()
    first = window.get_child()
    window.tab_new(first)
    notebook = window.get_child()
    second = notebook.get_nth_page(1)
    label = notebook.get_tab_label(second)
    label.set_custom_label('kept')
    label.set_locked(True)
    old_label = weakref.ref(label)
    notebook.split_axis(second, vertical=False)
    _pump()
    closing = Terminator().terminals[-1]
    assert notebook.get_tab_label(closing.get_parent()) is label
    if rotate:
        window.rotate(closing, clockwise=True)
        _pump()
    assert request_close_terminal(closing)
    del label, closing
    _pump()
    gc.collect()

    assert old_label() is None
    assert notebook.get_nth_page(1) is second
    label = notebook.get_tab_label(second)
    assert label.get_locked() and label.get_custom_label() == 'kept'


def test_scaled_zoom_reuses_left_tab_shell_and_can_close(make_window):
    window = make_window()
    first = window.get_child()
    window.tab_new(first)
    notebook = window.get_child()
    shell = notebook._tab_shell
    second = notebook.get_nth_page(1)
    label = notebook.get_tab_label(second)
    label.set_custom_label('kept')
    label.set_locked(True)
    refs = [weakref.ref(obj) for obj in (second, notebook, shell, label)]

    window.zoom(second, font_scale=True)
    _pump()
    assert window.is_zoomed()
    window.unzoom()
    _pump()
    assert Gtk.Window.get_child(window) is shell
    assert notebook.get_toplevel() is window
    assert notebook.get_nth_page(1) is second
    label = notebook.get_tab_label(second)
    assert label.get_locked() and label.get_custom_label() == 'kept'

    window.zoom(second, font_scale=True)
    _pump()
    assert request_close_terminal(second)
    del second, label, notebook, shell
    _pump()
    gc.collect()
    assert window.get_child() is first
    assert all(ref() is None for ref in refs)


@pytest.mark.parametrize('position', ['left', 'top'])
def test_collapsed_notebooks_and_both_labels_are_collectible(
        make_window, monkeypatch, position):
    monkeypatch.setitem(Config().base.global_config, 'tab_position', position)
    window = make_window()
    first = window.get_child()
    refs = []

    for _ in range(3):
        window.tab_new(first)
        _pump()
        notebook = window.get_child()
        assert isinstance(notebook, Notebook)
        handler = notebook._maximise_changed_handler
        assert window.handler_is_connected(handler)
        second = notebook.get_nth_page(1)
        refs.extend((weakref.ref(notebook),
                     weakref.ref(notebook.get_tab_label(first)),
                     weakref.ref(notebook.get_tab_label(second))))

        notebook.get_tab_label(second).button.clicked()
        _pump()

        assert window.get_child() is first
        assert not window.handler_is_connected(handler)
        del notebook, second

    gc.collect()
    assert all(ref() is None for ref in refs)


def test_dropping_last_tab_reuses_label_in_destination(make_window):
    source_window = make_window()
    page = source_window.get_child()
    source = Factory().make('Notebook', window=source_window)
    label = source.get_tab_label(page)
    label.set_custom_label('moved-tab')
    label.set_locked(True)
    handler = source._maximise_changed_handler

    destination_window = make_window()
    first = destination_window.get_child()
    destination = Factory().make('Notebook', window=destination_window)
    assert destination._take_dropped_tab(source, page, 1)
    _pump()

    assert source_window.isDestroyed
    assert not source_window.handler_is_connected(handler)
    assert destination.get_tab_label(page) is label
    assert label.get_locked()
    assert label.get_custom_label() == 'moved-tab'
    label.button.clicked()
    _pump()
    assert destination_window.get_child() is first


def test_find_moves_with_split_and_releases_empty_source_window(make_window):
    old_window = make_window()
    pane = old_window.get_child()
    source = Factory().make('Notebook', window=old_window)
    source.split_axis(pane, vertical=False)
    _pump()
    split = source.get_nth_page(0)
    pane.key_search()
    search = pane.searchbar
    search.entry.set_text('keep this query')
    search.end_search()
    refs = (weakref.ref(old_window), weakref.ref(source),
            old_window.weak_ref(), source.weak_ref())

    window = make_window()
    destination = Factory().make('Notebook', window=window)
    assert destination._take_dropped_tab(source, split, 1)
    del source, old_window
    _pump()
    gc.collect()

    assert all(ref() is None for ref in refs)
    assert search.dialog.get_transient_for() is window
    pane.key_search()
    _pump()
    assert search.dialog.get_visible()
    assert search.entry.get_toplevel() is search.dialog
    assert search.entry.get_text() == 'keep this query'
    search.end_search()


def test_closing_only_tab_disposes_of_notebook_and_window(make_window):
    window = make_window()
    notebook = Factory().make('Notebook', window=window)
    label = notebook.get_tab_label(notebook.get_nth_page(0))
    refs = weakref.ref(notebook), weakref.ref(label)

    label.button.clicked()
    _pump()

    assert window.isDestroyed
    del notebook, label
    gc.collect()
    assert all(ref() is None for ref in refs)


def test_tab_menu_releases_notebook_and_label_after_close(make_window,
                                                           monkeypatch):
    monkeypatch.setattr(Gtk.Menu, 'popup_at_pointer', lambda *args: None)
    window = make_window()
    first = window.get_child()
    window.tab_new(first)
    notebook = window.get_child()
    second = notebook.get_nth_page(1)
    label = notebook.get_tab_label(second)
    assert label.popup_tab_menu(None)
    menu = label._tab_menu
    refs = weakref.ref(notebook), weakref.ref(label), weakref.ref(menu)

    menu.get_children()[-1].activate()
    menu.emit('selection-done')
    _pump()

    assert window.get_child() is first
    del menu, label, notebook
    gc.collect()
    assert all(ref() is None for ref in refs)
