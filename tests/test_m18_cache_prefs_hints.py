# 验收：TX-14.4。
"""m18: prefs hints (0 = off, live files bounded per-file) and GC/intent locking."""
import queue
import threading
import types
import uuid

import pytest

from terminatorlib import scrollback as sb

gi = pytest.importorskip('gi')
gi.require_version('Gtk', '3.0')
gi.require_version('Vte', '2.91')
from terminatorlib.prefseditor import scrollback_cache_info_text  # noqa: E402


def _off_hint():
    """Static '0 = off' sentence inside the translated cache label."""
    from terminatorlib.translation import _
    fmt = _('Cache: %s (%d file(s), %d KiB); %s; %s. '
            '0 = off. Open terminals are never pruned at runtime; they are '
            'limited only by %s.')
    return fmt.split('%s')[3]


def test_info_text_values():
    from terminatorlib.translation import _
    t = scrollback_cache_info_text('/c', 2, 2048, 7, 20, 512)
    assert (_('older than %d days is pruned') % 7) in t
    assert (_('total above %d MiB is pruned') % 20) in t
    assert (_('the per-file size limit (%d KiB)') % 512) in t
    assert '2 KiB' in t and _off_hint() in t
    # m26: no raw config keys in the UI
    assert '_' not in t.replace('/c', '')


def test_info_text_zero_is_off():
    from terminatorlib.translation import _
    t = scrollback_cache_info_text('/c', 0, 0, 0, 0)
    assert _('age pruning off') in t and _('total size cap off') in t
    assert (_('older than %d days is pruned') % 0) not in t
    assert (_('total above %d MiB is pruned') % 0) not in t


def test_info_text_bad_values():
    from terminatorlib.translation import _
    t = scrollback_cache_info_text('/c', 0, 0, 'x', None)
    assert _('age pruning off') in t and _('total size cap off') in t


@pytest.fixture
def cache(monkeypatch):
    c = sb.ScrollbackCache()
    for attr, value in {'_queue': sb._WriteQueue(), '_started': False,
                        '_last_gc': None, '_bytes_since_gc': 0, '_seq': {},
                        '_deletes': {}, '_last_hash': {}, '_dirty': set()}.items():
        monkeypatch.setattr(c, attr, value)
    return c


class _Spy(object):
    def __init__(self, real, log):
        self.real, self.log = real, log
    def __enter__(self):
        self.real.acquire(); self.log.append('in'); return self
    def __exit__(self, *a):
        self.log.append('out'); self.real.release()


def test_gc_check_reads_counter_under_lock(cache):
    cache._started = True
    cache._queue = queue.Queue()
    real, log = cache._intent_lock, []

    class C(object):
        """counter whose truthiness records whether the lock is held"""
        def __bool__(self):
            log.append(('read', real.locked())); return True
    cache._bytes_since_gc = C()
    cache._intent_lock = _Spy(real, log)
    try:
        assert cache._maybe_queue_gc(set(), now=9000) is True
    finally:
        cache._intent_lock = real
    assert ('read', True) in log and cache._bytes_since_gc == 0


def test_gc_check_zero_counter_does_not_set_last_gc(cache):
    cache._started = True
    cache._queue = queue.Queue()
    cache._bytes_since_gc = 0
    assert cache._maybe_queue_gc(set(), now=9000) is False
    assert cache._last_gc is None


@pytest.fixture
def flush(cache, monkeypatch, tmp_path):
    monkeypatch.setattr(cache, '_dir', str(tmp_path))
    monkeypatch.setattr(sb, '_sm_safe_keep', lambda _u: False)
    monkeypatch.setattr(sb, '_sm_display_lost', lambda: False)
    monkeypatch.setattr(sb, 'cache_exclusion', lambda _t, _c: False)
    monkeypatch.setattr(sb, '_terminal_window_excluded', lambda _t: False)
    monkeypatch.setattr(sb, 'in_alt_screen', lambda _t: False)
    monkeypatch.setattr(sb, 'read_last_n_lines_raw',
                        lambda *_a, **_kw: ('content', False))
    uid = str(uuid.uuid4())
    term = types.SimpleNamespace(vte=object())
    return uid, lambda: cache._flush_uuid(term, uid)


def test_flush_publishes_matching_fresh_token_under_intent_lock(cache, flush, monkeypatch):
    uid, admit = flush
    entered = []
    original = cache._queue.put_write

    def put_write(item, *args, **kwargs):
        assert cache._intent_lock.locked()
        entered.append(item[4])
        return original(item, *args, **kwargs)

    monkeypatch.setattr(cache._queue, 'put_write', put_write)
    admit()
    assert cache._is_current(uid, entered[0])
    admit()
    assert len(entered) == 2
    assert not cache._is_current(uid, entered[0])
    assert cache._is_current(uid, entered[1])
    assert cache._queue.qsize() == 1


def test_flush_can_admit_on_thread_already_holding_io_lock(cache, flush):
    uid, admit = flush
    done = threading.Event()

    def same_thread():
        with cache._io_lock:
            admit()
        done.set()

    thread = threading.Thread(target=same_thread, daemon=True)
    thread.start()
    assert done.wait(2)
    thread.join(2)
    assert uid in cache._seq


def test_io_lock_is_reentrant():
    assert isinstance(sb.ScrollbackCache()._io_lock, type(threading.RLock()))


def test_flush_waits_for_intent_lock_held_by_other_thread(cache, flush):
    uid, admit = flush
    started, done = threading.Event(), threading.Event()

    def other():
        started.set()
        admit()
        done.set()

    with cache._intent_lock:
        t = threading.Thread(target=other, daemon=True)
        t.start()
        assert started.wait(2)
        assert not done.wait(0.2)
        assert cache._queue.qsize() == 0
        previous = cache._seq[uid] = object()
    assert done.wait(2)
    t.join(2)
    assert not cache._is_current(uid, previous)
    assert cache._seq[uid] is cache._queue.get()[4]
