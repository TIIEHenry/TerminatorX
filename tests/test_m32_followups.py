"""m32: scrollback timers/worker honour display loss; delete is frozen too."""
import types

import pytest

from terminatorlib import scrollback as sb
from tests.test_m29_displaylost_cache import (  # noqa: F401
    cache, lost, FakeTerm)


def test_interval_timer_stops_and_cancels_pending(cache, lost, monkeypatch):
    removed = []
    monkeypatch.setattr(sb.GLib, 'source_remove', lambda sid: removed.append(sid))
    cache._timer_id = 7
    cache._snap_pending = {'u1': 42}
    lost['lost'] = True
    assert cache._on_interval() is False
    assert cache._timer_id == 0
    assert removed == [42] and cache._snap_pending == {}


def test_interval_stops_even_when_clean(cache, lost):
    cache._dirty = set()
    lost['lost'] = True
    assert cache._on_interval() is False


def test_delete_uuid_skipped_when_display_lost(monkeypatch, tmp_path):
    c = sb.ScrollbackCache()
    f = tmp_path / 'x.txt'
    f.write_text('keep')
    monkeypatch.setattr(c, 'path_for', lambda u: str(f))
    monkeypatch.setattr(sb, '_session_manager', lambda: types.SimpleNamespace(
        _check_display_lost=lambda: True, _display_lost=True))
    c.delete_uuid('u1')
    assert f.read_text() == 'keep'


@pytest.mark.parametrize('display_lost', [False, True])
def test_worker_honours_display_loss_for_writes_and_deletes(monkeypatch, tmp_path,
                                                            display_lost):
    c = sb.ScrollbackCache()
    sm = types.SimpleNamespace(_display_lost=False)
    monkeypatch.setattr(sb, '_session_manager', lambda: sm)
    write_path, delete_path = tmp_path / 'write', tmp_path / 'delete'
    write_path.write_text('old write')
    delete_path.write_text('old delete')
    monkeypatch.setattr(c, 'path_for', lambda u: str(tmp_path / u))
    monkeypatch.setattr(c, '_last_hash', {})
    monkeypatch.setattr(c, '_bytes_since_gc', 0)
    monkeypatch.setattr(sb.GLib, 'idle_add', lambda fn, *args: fn(*args))
    write_token, delete_token = object(), object()
    monkeypatch.setattr(c, '_seq', {'write': write_token})
    monkeypatch.setattr(c, '_deletes', {'delete': delete_token})
    q = sb._WriteQueue()
    q.put_write(('write', 'write', b'new write', 'hash', write_token))
    q.put(('delete', 'delete', delete_token))
    q.put(('stop',))
    sm._display_lost = display_lost  # state may change after queuing
    c._worker_loop(q)
    assert not c._seq and not c._deletes
    if display_lost:
        assert write_path.read_text() == 'old write'
        assert delete_path.read_text() == 'old delete'
    else:
        assert write_path.read_text() == 'new write'
        assert not delete_path.exists()
