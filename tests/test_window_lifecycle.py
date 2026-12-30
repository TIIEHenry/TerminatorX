"""TX-14.1: closing a window releases its global hide shortcut and widget."""

import gc
import weakref
from unittest.mock import Mock

import pytest
from gi.repository import Gtk

from terminatorlib import window as window_module
from terminatorlib.config import Config
from terminatorlib.factory import Factory
from terminatorlib.terminator import Terminator


@pytest.fixture
def make_window(monkeypatch):
    app = Terminator()
    monkeypatch.setattr(app, 'windows', [])
    monkeypatch.setattr(Gtk, 'main_quit', lambda: None)
    keybindings = Config()['keybindings']
    original_key = keybindings['hide_window']

    def make(key):
        keybindings['hide_window'] = key
        window = Factory().make('Window')
        window.show_all()
        return window

    yield make

    for window in tuple(app.windows):
        window.destroy()
    keybindings['hide_window'] = original_key


def test_hide_key_remains_bound_for_other_windows(monkeypatch, make_window):
    keybinder = Mock()
    keybinder.bind.return_value = True
    monkeypatch.setattr(window_module, 'Keybinder', keybinder)
    first = make_window('<Control><Alt>F7')
    second = make_window('<Alt><Ctrl>F7')
    separate = make_window('<Control><Alt>F8')

    assert first.hidebound and second.hidebound and separate.hidebound
    assert keybinder.bind.call_count == 2
    shared_key, dispatch = keybinder.bind.call_args_list[0].args
    separate_key = keybinder.bind.call_args_list[1].args[0]

    dispatch(shared_key)
    assert not first.get_visible() and not second.get_visible()
    assert separate.get_visible()
    dispatch(shared_key)
    assert first.get_visible() and second.get_visible()

    first.destroy()
    keybinder.unbind.assert_not_called()
    dispatch(shared_key)
    assert not second.get_visible()
    dispatch(shared_key)
    assert second.get_visible()

    second.destroy()
    keybinder.unbind.assert_called_once_with(shared_key)
    dispatch(separate_key)
    assert not separate.get_visible()
    separate.destroy()
    assert [call.args for call in keybinder.unbind.call_args_list] == [
        (shared_key,), (separate_key,),
    ]


def test_failed_hide_key_iconifies_and_does_not_unbind(monkeypatch, make_window):
    keybinder = Mock()
    keybinder.bind.return_value = False
    monkeypatch.setattr(window_module, 'Keybinder', keybinder)
    window = make_window('<Control><Alt>F7')
    iconify = Mock()
    monkeypatch.setattr(window, 'iconify', iconify)

    assert not window.hidebound
    window.on_hide_window()
    iconify.assert_called_once_with()
    assert window.get_visible()
    window.destroy()
    keybinder.unbind.assert_not_called()


@pytest.mark.parametrize('key', ['', '<Control><Alt>F7'])
def test_destroyed_window_is_collectable(make_window, key):
    if key and window_module.Keybinder is None:
        pytest.skip('native X11 Keybinder is unavailable')

    # Keep one window with the same configuration alive while a peer closes.
    anchor = make_window(key)
    window = make_window(key)
    assert window.hidebound == bool(key)
    reference = weakref.ref(window)
    if not key:
        window.on_hide_window()
        assert not window.get_visible()
    window.destroy()
    del window

    while Gtk.events_pending():
        Gtk.main_iteration_do(False)
    gc.collect()
    assert reference() is None
    assert anchor.get_visible()
