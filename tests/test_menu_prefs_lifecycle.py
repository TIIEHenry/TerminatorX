# 验收：TX-14.2。
"""GTK regression tests for transient menus and preferences."""

import gc
import weakref
from types import SimpleNamespace

import pytest
from configobj import ConfigObj
from gi.repository import Gtk, Gdk, GLib

from terminatorlib import optionparse
from terminatorlib.borg import Borg
from terminatorlib.config import Config
from terminatorlib.prefseditor import PrefsEditor
from terminatorlib.terminal_popup_menu import TerminalPopupMenu
from terminatorlib.terminator import Terminator


@pytest.fixture
def config_path(tmp_path, monkeypatch):
    # If this fixture creates the first Terminator, it must not keep the
    # test's ConfigBase after the shared configuration has been restored.
    app = Terminator()
    config_dir = tmp_path / 'config' / 'terminator'
    config_dir.mkdir(parents=True)
    monkeypatch.setenv('XDG_CONFIG_HOME', str(config_dir.parent))
    monkeypatch.setenv('XDG_STATE_HOME', str(tmp_path / 'state'))
    monkeypatch.setenv('XDG_CACHE_HOME', str(tmp_path / 'cache'))
    config = config_dir / 'config'
    config.write_text('[global_config]\n  pane_animation_expand_ms = 210\n')
    monkeypatch.setattr(optionparse, 'options', SimpleNamespace(
        config=str(config), profile=None, layout=None, command=None,
        execute=None, working_directory=None, forcedtitle=None,
        forcedicon=None, role=None, geometry=None))
    monkeypatch.setitem(Borg._Borg__shared_state, 'ConfigBase', {})
    monkeypatch.setattr(app, 'config', Config())
    return config


@pytest.fixture
def window():
    window = Gtk.Window()
    window.show_all()
    yield window
    window.destroy()
    settle_gtk()


def settle_gtk():
    context = GLib.MainContext.default()
    while context.pending():
        context.iteration(False)
    gc.collect()


@pytest.mark.parametrize('activate', [False, True], ids=['cancel', 'activate'])
def test_popup_releases_menu_and_accel_group(config_path, window, activate):
    events = []

    def paste_clipboard():
        # Modal menu actions can process events before their callback returns.
        settle_gtk()
        events.append('paste')

    term = SimpleNamespace(
        get_profile=lambda: 'default', get_toplevel=lambda: window,
        is_zoomed=lambda: True, is_held_open=False,
        vte=SimpleNamespace(get_has_selection=lambda: False,
                            get_input_enabled=lambda: True),
        unzoom=lambda *_args: None, do_readonly_toggle=lambda: None,
        scrollbar=Gtk.Scrollbar(),
        populate_group_menu=Gtk.Menu, paste_clipboard=paste_clipboard)

    popup = TerminalPopupMenu(term)
    event = Gdk.Event.new(Gdk.EventType.BUTTON_PRESS)
    event.window = window.get_window()
    event.button = 3
    event.set_device(window.get_display().get_default_seat().get_pointer())
    popup.show(window, event, anchor=window, skip_link_check=True)
    menu = popup.popup_menu
    refs = [weakref.ref(obj) for obj in (popup, menu, popup.accelgrp)]
    refs.extend((menu.weak_ref(), popup.accelgrp.weak_ref()))
    menu.connect('destroy', lambda *_args: events.append('destroy'))
    assert menu.get_visible()

    # The caller drops the controller as soon as show() returns.
    del popup
    if activate:
        paste = next(item for item in menu.get_children()
                     if item.get_name() == 'paste')
        menu.activate_item(paste, True)
        del paste
    else:
        menu.cancel()

    assert events == (['paste'] if activate else [])
    assert refs[0]() is not None and refs[2]() is not None
    del menu
    settle_gtk()

    assert events == (['paste', 'destroy'] if activate else ['destroy'])
    assert all(ref() is None for ref in refs)


@pytest.mark.parametrize('close_mode', ['button', 'wm', 'discard'])
def test_preferences_close_releases_widgets_and_resolves_pending_save(
        config_path, window, monkeypatch, close_mode):
    applied = []
    monkeypatch.setattr(Terminator, 'reconfigure', lambda _app: applied.append(1))
    editor = PrefsEditor(SimpleNamespace(get_toplevel=lambda: window,
                                         vte=SimpleNamespace()))
    applied.clear()
    refs = [weakref.ref(obj) for obj in (
        editor, editor.window, editor.builder, editor.treemodelfilter)]
    refs.extend((editor.window.weak_ref(), editor.builder.weak_ref(),
                 editor.treemodelfilter.weak_ref()))
    backup = config_path.with_name('config_cur')
    assert backup.exists()
    assert window.preventHide

    editor.builder.get_object('pane_anim_expand_spinbutton').set_value(445)
    assert editor._spin_save_id
    if close_mode == 'wm':
        editor.window.close()
    else:
        button_id = 'restoreconfigbutton' if close_mode == 'discard' else 'okbutton'
        editor.builder.get_object(button_id).clicked()

    del editor
    settle_gtk()

    assert applied == ([] if close_mode == 'wm' else [1])
    assert not window.preventHide
    assert not backup.exists()
    config = ConfigObj(str(config_path))
    expected = 210 if close_mode == 'discard' else 445
    assert config['global_config'].as_int('pane_animation_expand_ms') == expected
    assert all(ref() is None for ref in refs)
