# 验收：TX-03.1、TX-14.4。
"""Scrollback write ordering, recovery, and queue bounds."""
import os
import queue
import threading
import types
import uuid as uuidlib

import pytest

from terminatorlib import scrollback as sb


@pytest.fixture
def cache(tmp_path, monkeypatch):
    monkeypatch.setitem(sb.Borg._Borg__shared_state, 'ScrollbackCache', {})
    c = sb.ScrollbackCache()
    c._dir = str(tmp_path)
    # Preferences tests exercise disabling the cache in the shared Config.
    # These ordering checks require a writer regardless of those settings.
    c._config = {'scrollback_cache': True, 'scrollback_infinite': False}
    monkeypatch.setattr(sb.GLib, 'idle_add', lambda fn, *a: fn(*a))
    return c


def _run_worker(c, items):
    q = queue.Queue()
    for it in items:
        q.put(it)
    q.put(('stop',))
    c._worker_loop(q)


def _register_write(cache, uuid_str):
    token = object()
    with cache._intent_lock:
        cache._seq[uuid_str] = token
    return token


def test_superseded_async_write_is_dropped(cache):
    u = str(uuidlib.uuid4())
    old = _register_write(cache, u)  # async write queued
    cache._seq.pop(u)                # later sync write wins
    path = cache.path_for(u)
    with open(path, 'wb') as fh:
        fh.write(b'NEW')
    cache._last_hash[u] = 'h-new'
    _run_worker(cache, [('write', u, b'OLD', 'h-old', old)])
    assert open(path, 'rb').read() == b'NEW'
    assert cache._last_hash[u] == 'h-new'
    assert u not in cache._seq


def test_current_async_write_lands(cache):
    u = str(uuidlib.uuid4())
    s = _register_write(cache, u)
    _run_worker(cache, [('write', u, b'DATA', 'h', s)])
    assert open(cache.path_for(u), 'rb').read() == b'DATA'
    assert cache._last_hash[u] == 'h'
    assert u not in cache._seq


def test_delete_supersedes_queued_write(cache):
    u = str(uuidlib.uuid4())
    s = _register_write(cache, u)
    cache.delete_uuid(u)
    _run_worker(cache, [('write', u, b'LATE', 'h', s)])
    assert not os.path.exists(cache.path_for(u))
    assert u not in cache._seq


class _Vte(object):
    def __init__(self):
        self.fed = b''

    def feed(self, data):
        self.fed += data


class _Term(object):
    def __init__(self, u):
        self.uuid = u
        self.vte = _Vte()


def test_restore_keeps_newest_tail(cache, monkeypatch):
    u = str(uuidlib.uuid4())
    monkeypatch.setattr(sb, '_sm_restored_this_run', lambda: True)
    monkeypatch.setattr(sb, '_terminal_uuid_str', lambda t: t.uuid)
    monkeypatch.setattr(cache, '_max_kb', lambda: 1)
    cache._enabled = True
    lines = ['line%05d' % i for i in range(1000)]
    with open(cache.path_for(u), 'w') as fh:
        fh.write('\n'.join(lines) + '\n')
    t = _Term(u)
    assert cache.restore_into(t)
    out = t.vte.fed.decode('utf-8')
    assert 'line00999' in out
    assert 'line00000' not in out
    first = out.replace('\r', '').split('\n')[0]
    assert first in lines           # starts on a whole line


def _silence_flush_guards(monkeypatch):
    monkeypatch.setattr(sb, '_sm_safe_keep', lambda _u: False)
    monkeypatch.setattr(sb, '_sm_display_lost', lambda: False)
    monkeypatch.setattr(sb, 'cache_exclusion', lambda _t, _c: False)
    monkeypatch.setattr(sb, '_terminal_window_excluded', lambda _t: False)
    monkeypatch.setattr(sb, 'in_alt_screen', lambda _t: False)


class _RaisingVte(object):
    def get_cursor_position(self):
        raise RuntimeError('no cursor')


class _FlushTerm(object):
    def __init__(self, vte):
        self.vte = vte


def test_failed_export_keeps_the_cache(cache, monkeypatch):
    u = str(uuidlib.uuid4())
    path = cache.path_for(u)
    with open(path, 'wb') as fh:
        fh.write(b'KEEP')
    cache._last_hash[u] = 'keep-hash'
    cache._dirty.add(u)
    cache._config = {'scrollback_infinite': False}
    _silence_flush_guards(monkeypatch)
    writes = []
    real = sb.sbt.atomic_write_txt

    def spy(p, data, mode=0o600):
        writes.append(data)
        real(p, data, mode=mode)

    monkeypatch.setattr(sb.sbt, 'atomic_write_txt', spy)
    cache._flush_uuid(_FlushTerm(_RaisingVte()), u, sync=True)
    assert open(path, 'rb').read() == b'KEEP'
    assert cache._last_hash[u] == 'keep-hash'
    assert u in cache._dirty
    assert writes == []

    monkeypatch.setattr(sb, 'read_last_n_lines_raw',
                        lambda *_a, **_k: ('hello', False))
    cache._flush_uuid(_FlushTerm(_RaisingVte()), u, sync=True)
    assert b'hello' in open(path, 'rb').read()
    assert writes


def test_empty_export_is_a_successful_write(cache, monkeypatch):
    u = str(uuidlib.uuid4())
    path = cache.path_for(u)
    with open(path, 'wb') as fh:
        fh.write(b'OLD')
    cache._last_hash[u] = 'old-hash'
    cache._dirty.add(u)
    cache._config = {'scrollback_infinite': False}
    _silence_flush_guards(monkeypatch)
    writes = []
    real = sb.sbt.atomic_write_txt
    real_read = sb.read_last_n_lines_raw

    def spy(p, data, mode=0o600):
        writes.append(bytes(data))
        real(p, data, mode=mode)

    monkeypatch.setattr(sb.sbt, 'atomic_write_txt', spy)
    monkeypatch.setattr(sb, 'read_last_n_lines_raw',
                        lambda *_a, **_k: ('', False))
    cache._flush_uuid(_FlushTerm(object()), u, sync=True)
    assert open(path, 'rb').read() == b''
    assert u not in cache._dirty
    assert writes == [b'']
    cache._dirty.add(u)
    cache._flush_uuid(_FlushTerm(object()), u, sync=True)
    assert writes == [b'']

    writes[:] = []
    monkeypatch.setattr(cache, '_lines', lambda: 0)
    monkeypatch.setattr(sb, 'read_last_n_lines_raw', real_read)
    cache._dirty.add(u)
    cache._last_hash.pop(u, None)
    cache._flush_uuid(_FlushTerm(object()), u, sync=True)
    assert writes == [b'']
    assert u not in cache._dirty


def test_sync_oserror_keeps_dirty_and_retries(cache, monkeypatch):
    u = str(uuidlib.uuid4())
    path = cache.path_for(u)
    with open(path, 'wb') as fh:
        fh.write(b'KEEP')
    cache._last_hash[u] = 'keep-hash'
    cache._dirty.add(u)
    cache._config = {'scrollback_infinite': False}
    cache._fail_count = 0
    _silence_flush_guards(monkeypatch)
    monkeypatch.setattr(sb, 'read_last_n_lines_raw',
                        lambda *_a, **_k: ('hello', False))
    real = sb.sbt.atomic_write_txt

    def boom(p, data, mode=0o600, publish=None):
        raise OSError('disk full')

    monkeypatch.setattr(sb.sbt, 'atomic_write_txt', boom)
    cache._flush_uuid(_FlushTerm(object()), u, sync=True)
    assert u in cache._dirty
    assert cache._last_hash[u] == 'keep-hash'
    assert open(path, 'rb').read() == b'KEEP'
    assert cache._disabled_by_error is not True

    monkeypatch.setattr(sb.sbt, 'atomic_write_txt', real)
    cache._flush_uuid(_FlushTerm(object()), u, sync=True)
    assert u not in cache._dirty
    assert b'hello' in open(path, 'rb').read()


def test_worker_oserror_restores_dirty(cache, monkeypatch):
    u = str(uuidlib.uuid4())
    seq = _register_write(cache, u)
    cache._last_hash[u] = 'old'
    cache._dirty.discard(u)
    cache._fail_count = 0

    def boom(p, data, mode=0o600, publish=None):
        raise OSError('disk full')

    monkeypatch.setattr(sb.sbt, 'atomic_write_txt', boom)
    _run_worker(cache, [('write', u, b'DATA', 'h-new', seq)])
    assert u in cache._dirty
    assert cache._last_hash[u] == 'old'
    assert cache._fail_count == 1


def test_worker_oserror_does_not_restore_after_new_intent(cache, monkeypatch):
    u = str(uuidlib.uuid4())
    seq = _register_write(cache, u)
    cache._dirty.discard(u)
    pending = []
    monkeypatch.setattr(sb.GLib, 'idle_add', lambda fn, *a: pending.append((fn, a)) or 1)

    def boom(p, data, mode=0o600, publish=None):
        raise OSError('disk full')

    monkeypatch.setattr(sb.sbt, 'atomic_write_txt', boom)
    _run_worker(cache, [('write', u, b'DATA', 'h-new', seq)])
    _register_write(cache, u)
    for fn, args in pending:
        fn(*args)
    assert u not in cache._dirty


def test_worker_render_error_restores_without_counting_failure(cache, monkeypatch):
    u = str(uuidlib.uuid4())
    seq = _register_write(cache, u)
    cache._dirty.discard(u)
    cache._fail_count = 0

    def boom(*_a, **_k):
        raise RuntimeError('bad payload')

    monkeypatch.setattr(sb, 'render_cache_text', boom)
    _run_worker(cache, [('write', u, ('src', True, 10, 1), 'h', seq)])
    assert u in cache._dirty
    assert (cache._fail_count or 0) == 0


def test_worker_seq_check_and_write_are_atomic_vs_sync(cache, monkeypatch):
    """A synchronous save can finish while a superseded worker stages data."""
    _silence_flush_guards(monkeypatch)
    u = str(uuidlib.uuid4())
    path = cache.path_for(u)
    old = _register_write(cache, u)
    real = sb.sbt.atomic_write_txt
    entered = threading.Event()
    release = threading.Event()

    def slow_write(p, data, mode=0o600, publish=None):
        if data != b'OLD':
            return real(p, data, mode=mode)

        def slow_publish(temp, dest):
            entered.set()
            assert release.wait(5)
            return publish(temp, dest)

        return real(p, data, mode=mode, publish=slow_publish)

    monkeypatch.setattr(sb.sbt, 'atomic_write_txt', slow_write)
    monkeypatch.setattr(sb, 'read_last_n_lines_raw', lambda *_a, **_k: ('NEW', False))
    t = threading.Thread(target=_run_worker,
                         args=(cache, [('write', u, b'OLD', 'h-old', old)]),
                         daemon=True)
    t.start()
    done = threading.Event()

    def sync_writer():
        cache._flush_uuid(_FlushTerm(object()), u, sync=True)
        done.set()

    s = threading.Thread(target=sync_writer, daemon=True)
    try:
        assert entered.wait(2)
        s.start()
        assert done.wait(2)
        assert open(path, 'rb').read() == b'NEW'
    finally:
        release.set()
        t.join(2)
        if s.ident is not None:
            s.join(2)
    assert open(path, 'rb').read() == b'NEW'


def test_closed_uuid_intents_are_reclaimed(cache, monkeypatch):
    q = sb._WriteQueue()
    cache._queue = q
    monkeypatch.setattr(cache, '_worker', types.SimpleNamespace(is_alive=lambda: True))
    monkeypatch.setattr(cache, '_started', True)
    monkeypatch.setattr(cache, '_enabled', True)
    monkeypatch.setattr(sb, '_sm_will_persist', lambda _t: False)
    monkeypatch.setattr(sb, '_sm_safe_keep', lambda _u: False)
    monkeypatch.setattr(sb, '_sm_display_lost', lambda: False)
    for _ in range(256):
        term = _Term(uuidlib.uuid4())
        cache.mark_dirty(term)
        cache.on_terminal_close(term)

    q.put(('stop',))
    cache._worker_loop(q)
    assert not cache._seq
    assert not cache._deletes
    assert not cache._dirty
    assert q.qsize() == 0


def test_async_admission_coalesces_while_disk_lock_is_held(cache, monkeypatch):
    _silence_flush_guards(monkeypatch)
    q = sb._WriteQueue()
    cache._queue = q
    u = str(uuidlib.uuid4())
    term = _FlushTerm(object())
    monkeypatch.setattr(sb, 'read_last_n_lines_raw',
                        lambda *_a, **_kw: (term.history, False))
    completed = threading.Event()

    def enqueue_snapshots():
        for index in range(60):
            term.history = f'output {index}'
            cache._flush_uuid(term, u)
        completed.set()

    with cache._io_lock:
        producer = threading.Thread(target=enqueue_snapshots)
        producer.start()
        admitted = completed.wait(2)
    producer.join(2)
    assert admitted
    assert q.qsize() == 1
    q.put(('stop',))
    cache._worker_loop(q)
    assert open(cache.path_for(u), 'rb').read() == b'output 59'
    assert q.pending_bytes == 0
    assert not cache._seq


def test_byte_limit_retries_oversized_snapshot_first(cache, monkeypatch):
    from terminatorlib import terminator

    _silence_flush_guards(monkeypatch)
    q = sb._WriteQueue()
    cache._queue = q
    monkeypatch.setattr(cache, '_enabled', True)
    monkeypatch.setattr(cache, '_disabled_by_error', False)
    monkeypatch.setattr(sb, 'MAX_PENDING_WRITE_BYTES', 128)
    monkeypatch.setattr(sb, 'read_last_n_lines_raw',
                        lambda source, *_a, **_kw: (source, False))
    small = _FlushTerm('small')
    large = _FlushTerm('large' * 100)
    other = _FlushTerm('other')
    for term in (small, large, other):
        term.uuid = uuidlib.uuid4()
    monkeypatch.setattr(terminator, 'Terminator',
                        lambda: types.SimpleNamespace(terminals=[small, large, other]))
    cache._flush_uuid(small, str(small.uuid))
    cache._flush_uuid(large, str(large.uuid))
    assert q.pending_bytes <= 128
    assert str(large.uuid) in cache._dirty
    assert str(large.uuid) not in cache._seq
    q.put(('stop',))
    cache._worker_loop(q)

    cache._dirty.add(str(other.uuid))
    cache._on_interval()
    assert q.qsize() == 1
    assert q.pending_bytes > 128
    assert str(other.uuid) in cache._dirty
    q.put(('stop',))
    cache._worker_loop(q)
    assert open(cache.path_for(str(large.uuid)), 'rb').read() == b'large' * 100

    cache._on_interval()
    q.put(('stop',))
    cache._worker_loop(q)
    assert open(cache.path_for(str(other.uuid)), 'rb').read() == b'other'


def test_retry_reservation_allows_pre_command_and_retries_when_drained(
        cache, monkeypatch):
    from terminatorlib import terminator

    _silence_flush_guards(monkeypatch)
    q = sb._WriteQueue()
    cache._queue = q
    for attr, value in {'_enabled': True, '_disabled_by_error': False,
                        '_snap_at': {}, '_snap_tokens': {}}.items():
        monkeypatch.setattr(cache, attr, value)
    monkeypatch.setattr(sb, 'MAX_PENDING_WRITE_BYTES', 200)
    monkeypatch.setattr(sb, 'read_last_n_lines_raw',
                        lambda source, *_a, **_kw: (source, False))
    small, large, command, extra = (
        _FlushTerm(s) for s in ('small', 'large'*100, 'prompt', 'extra'))
    for term in (small, large, command, extra):
        term.uuid = uuidlib.uuid4()
    monkeypatch.setattr(terminator, 'Terminator',
                        lambda: types.SimpleNamespace(terminals=[small, large, command, extra]))

    cache._flush_uuid(small, str(small.uuid))
    cache._flush_uuid(large, str(large.uuid))
    cache.mark_dirty(command)
    assert cache.snapshot_before_command(command) is True
    assert q.qsize() == 2
    assert str(command.uuid) not in cache._dirty
    assert str(large.uuid) in cache._dirty
    command.vte = 'updated prompt'
    cache.mark_dirty(command)
    assert cache.snapshot_before_command(command) is True
    assert str(command.uuid) not in cache._dirty
    cache.mark_dirty(extra)
    for _ in range(3):
        cache._on_interval()
        cache._flush_uuid(extra, str(extra.uuid), pre_command=True)
        assert q.qsize() == 2
        assert str(extra.uuid) in cache._dirty
    assert not q.schedule_retry()

    for _ in range(2):
        cache._write_job(*q.get()[1:])
    assert q.schedule_retry()
    assert not q.schedule_retry()
    assert cache._retry_after_drain(q) is False
    assert q.qsize() == 1
    cache._write_job(*q.get()[1:])
    assert open(cache.path_for(str(large.uuid)), 'rb').read() == b'large'*100
    assert open(cache.path_for(str(command.uuid)), 'rb').read() == b'updated prompt'


def test_old_callback_cannot_reactivate_deleted_uuid(cache, monkeypatch):
    _silence_flush_guards(monkeypatch)
    q = sb._WriteQueue()
    cache._queue = q
    u = str(uuidlib.uuid4())
    old = _register_write(cache, u)
    cache.delete_uuid(u)
    assert u not in cache._seq
    monkeypatch.setattr(sb, 'read_last_n_lines_raw', lambda *_a, **_kw: ('new', False))
    cache._flush_uuid(_FlushTerm(object()), u)

    cache._on_write_ok(u, 'old', old)
    cache._restore_dirty(u, old)
    assert u not in cache._last_hash
    assert u not in cache._dirty
    q.put(('stop',))
    cache._worker_loop(q)
    assert open(cache.path_for(u), 'rb').read() == b'new'


@pytest.mark.parametrize('sync', [False, True])
def test_delete_then_new_save_respects_file_order(cache, monkeypatch, sync):
    _silence_flush_guards(monkeypatch)
    q = sb._WriteQueue()
    cache._queue = q
    monkeypatch.setattr(cache, '_worker', types.SimpleNamespace(is_alive=lambda: True))
    monkeypatch.setattr(cache, '_started', True)
    monkeypatch.setattr(sb, 'read_last_n_lines_raw', lambda *_a, **_kw: ('new', False))
    u = str(uuidlib.uuid4())
    path = cache.path_for(u)
    with open(path, 'wb') as handle:
        handle.write(b'old')
    cache.delete_uuid(u)
    if not sync:
        # The worker must unlink the old file before trying the newer write.
        def fail_write(*_args, **_kwargs):
            assert not os.path.exists(path)
            raise OSError('write failed')

        monkeypatch.setattr(sb.sbt, 'atomic_write_txt', fail_write)
    cache._flush_uuid(_FlushTerm(object()), u, sync=sync)
    q.put(('stop',))
    cache._worker_loop(q)
    if sync:
        assert open(path, 'rb').read() == b'new'
    else:
        assert not os.path.exists(path)
        assert u in cache._dirty
    assert not cache._deletes


@pytest.mark.parametrize('restart', [False, True])
def test_cleared_cache_rejects_a_staged_write_and_old_delete(
        cache, monkeypatch, tmp_path, restart):
    _silence_flush_guards(monkeypatch)
    cache_dir = tmp_path / 'scrollback'
    cache_dir.mkdir()
    monkeypatch.setattr(cache, '_dir', str(cache_dir))
    monkeypatch.setattr(cache, '_started', False)
    monkeypatch.setattr(cache, '_worker', None)
    monkeypatch.setattr(cache, '_timer_id', 0)
    monkeypatch.setattr(cache, '_enabled', False)
    monkeypatch.setattr(sb, 'get_cache_dir', lambda: str(tmp_path))
    monkeypatch.setattr(sb, '_sm_writes_suspended', lambda: False)
    monkeypatch.setattr(sb, '_sm_is_owner', lambda: True)
    monkeypatch.setattr(sb, '_sm_session_uuids', lambda: None)
    monkeypatch.setattr(sb.GLib, 'timeout_add', lambda *_a: 7)
    monkeypatch.setattr(sb.GLib, 'source_remove', lambda _id: True)
    monkeypatch.setattr(sb, 'read_last_n_lines_raw',
                        lambda source, *_a, **_kw: (source, False))
    original = sb.sbt.atomic_write_txt
    staged, resume, new_published = (threading.Event() for _ in range(3))

    def atomic_write(path, data, mode=0o600, publish=None):
        if publish is not None:
            original_publish = publish

            def publish(temp, dest):
                if data == b'old':
                    staged.set()
                    assert resume.wait(5)
                published = original_publish(temp, dest)
                if data == b'keep' and published:
                    new_published.set()
                return published

        return original(path, data, mode=mode, publish=publish)

    monkeypatch.setattr(sb.sbt, 'atomic_write_txt', atomic_write)
    cache.start()
    original_worker = cache._worker
    original_epoch = cache._epoch
    old_uuid, delete_uuid = map(str, (uuidlib.uuid4(), uuidlib.uuid4()))
    try:
        assert cache._enabled and original_worker.is_alive()
        cache._flush_uuid(_FlushTerm('old'), old_uuid)
        assert staged.wait(2)
        cache.delete_uuid(delete_uuid)
        if restart:
            cache.stop(join_timeout=0.01)
            assert original_worker.is_alive()
        cache.clear_all()
        if restart:
            cache.start()
        else:
            assert cache._ensure_dir()

        cache._flush_uuid(_FlushTerm('new'), old_uuid, sync=not restart)
        cache._flush_uuid(_FlushTerm('keep'), delete_uuid, sync=not restart)
        if restart:
            assert new_published.wait(2)
        assert not cache._is_epoch_current(original_epoch)
        resume.set()
        if restart:
            original_worker.join(2)
            assert not original_worker.is_alive()
        else:
            cache.stop()
        assert open(cache.path_for(old_uuid), 'rb').read() == b'new'
        assert open(cache.path_for(delete_uuid), 'rb').read() == b'keep'
        assert not list(cache_dir.glob('.*.tmp'))
    finally:
        resume.set()
        cache.stop()
