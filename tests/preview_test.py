"""Isolated preview ordering tests. No Android subprocesses, network, or screen access.
Run with python3 -B tests/preview_test.py. The only clock deadlines are safety bounds.
"""
import sys
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from preview import Preview, Shot
from device import Problem


def window(version):
    return dict(id=73, sig=(73, version, 640, 480), w=640, h=480)


class DeviceStub:
    """Each simulated capture blocks until explicitly released. No real JPEGs."""
    def __init__(self, *windows):
        self.connected = True
        self.cache = dict(awake=True, windows=list(windows))
        self.cv = threading.Condition()
        self.calls, self.active, self.overlaps = [], {}, []
        self.allowed, self.faults = set(), {}
        self.finishing = False

    def screen(self, w):
        surface = w['sig'] if w else 'fov'
        with self.cv:
            n = len(self.calls) + 1
            self.calls.append(surface)
            self.active[n] = surface
            self.overlaps.append(tuple(self.active.values()))
            self.cv.notify_all()
            try:
                ok = self.cv.wait_for(lambda: self.finishing or n in self.allowed, timeout=4)
                if not ok or self.finishing:
                    raise Problem('mock cancelled')
                if n in self.faults:
                    raise self.faults[n]
                return ('image-%d' % n).encode()
            finally:
                self.active.pop(n)
                self.cv.notify_all()

    def wait_call(self, n):
        with self.cv:
            if not self.cv.wait_for(lambda: len(self.calls) >= n, timeout=2):
                raise AssertionError('No simulated capture #%d' % n)
            return self.calls[n-1]

    def allow(self, *indices):
        with self.cv:
            self.allowed.update(indices)
            self.cv.notify_all()

    def release_all(self):
        with self.cv:
            self.finishing = True
            self.cv.notify_all()


class PreviewTests(unittest.TestCase):
    def setUp(self):
        self.w = window(1)
        self.dev = DeviceStub(self.w)
        self.feed = Preview(self.dev, period=.7)
        self.pool = ThreadPoolExecutor(max_workers=4)

    def tearDown(self):
        self.feed.reset(close=True)
        self.dev.release_all()
        self.pool.shutdown(wait=True)
        for worker in self.feed.workers:
            worker.join(timeout=1)
            self.assertFalse(worker.is_alive(), 'preview worker leaked')
        self.assertEqual(self.feed.outstanding, 0)

    def get(self, w=None, after=''):
        return self.pool.submit(self.feed.get, w, after)

    def until(self, predicate):
        with self.feed.cv:
            self.assertTrue(self.feed.cv.wait_for(predicate, timeout=2), 'preview state timed out')

    def test_pause_discards_inflight_then_resume_recaptures(self):
        first = self.get()
        self.dev.wait_call(1)
        self.feed.reset()
        with self.assertRaises(Problem):
            first.result(timeout=1)
        self.assertFalse(self.feed.waiter)
        self.dev.allow(1)
        self.until(lambda: not self.feed.outstanding)
        self.assertEqual(self.feed.count, 0)
        resumed = self.get()
        self.dev.wait_call(2)
        self.dev.allow(2)
        self.assertEqual(resumed.result(timeout=1).jpeg, b'image-2')

    def test_shutdown_rejects_waiters_and_new_requests(self):
        requests = [self.get() for _ in range(2)]
        self.dev.wait_call(1)
        self.until(lambda: self.feed.waiter['fov']['waiting'] == 2)
        self.feed.reset(close=True)
        for request in requests:
            with self.assertRaises(Problem):
                request.result(timeout=1)
        with self.assertRaises(Problem):
            self.feed.get(self.w, '')
        self.dev.allow(1)
        self.until(lambda: not self.feed.outstanding)
        self.assertEqual(self.feed.count, 0)
        self.assertEqual(len(self.dev.calls), 1)

    def test_older_capture_finishing_last_cannot_clobber_newer(self):
        self.feed.period = .025
        request = self.get(self.w)
        self.dev.wait_call(1)
        before_second = time.monotonic()
        self.dev.wait_call(2)
        self.dev.allow(2)
        newer = request.result(timeout=1)
        self.assertIsInstance(newer, Shot)
        self.assertEqual(newer.jpeg, b'image-2')
        self.assertLessEqual(before_second, newer.end)
        self.assertLessEqual(newer.start, newer.end)
        self.dev.allow(1)
        self.until(lambda: self.feed.skips >= 1)
        with self.feed.cv:
            self.assertEqual(self.feed.waiter[self.w['sig']]['last'], newer)
        self.assertEqual(self.feed.count, 1)
        self.assertEqual(max(map(len, self.dev.overlaps)), 2)

    def test_reused_layer_number_with_new_signature_rejects_old_shot(self):
        old = self.get(self.w)
        self.dev.wait_call(1)
        replacement = window(2)
        self.dev.cache = dict(awake=True, windows=[replacement])
        self.dev.allow(1)
        with self.assertRaises(Problem):
            old.result(timeout=1)
        fresh = self.get(replacement)
        self.assertEqual(self.dev.wait_call(2), replacement['sig'])
        self.dev.allow(2)
        shot = fresh.result(timeout=1)
        self.assertEqual(shot.window['sig'], replacement['sig'])
        self.assertEqual(shot.jpeg, b'image-2')

    def test_sleep_and_disconnect_discard_valid_bytes(self):
        for state in ('sleep', 'disconnect'):
            with self.subTest(state=state):
                self.feed.reset()
                self.dev.connected = self.dev.cache['awake'] = True
                n = len(self.dev.calls) + 1
                pending = self.get()
                self.dev.wait_call(n)
                if state == 'sleep':
                    self.dev.cache['awake'] = False
                else:
                    self.dev.connected = False
                self.dev.allow(n)
                with self.assertRaises(Problem):
                    pending.result(timeout=1)
                self.assertEqual(self.feed.count, 0)

    def test_serializes_fov_and_layer_and_shares_identical_request(self):
        first, second = self.get(after='prior'), self.get(after='prior')
        self.assertEqual(self.dev.wait_call(1), 'fov')
        self.until(lambda: self.feed.waiter['fov']['waiting'] == 2)
        panel = self.get(self.w)
        self.until(lambda: self.w['sig'] in self.feed.waiter)
        self.dev.allow(1)
        one = first.result(timeout=1)
        self.assertEqual(one, second.result(timeout=1))
        self.assertIsNone(one.window)
        self.assertEqual(self.dev.wait_call(2), self.w['sig'])
        next_fov = self.get(after=one.fid)
        self.until(lambda: self.feed.waiter['fov']['waiting'] > 0)
        self.dev.allow(2)
        self.assertEqual(panel.result(timeout=1).window, self.w)
        self.assertEqual(self.dev.wait_call(3), 'fov')
        self.dev.allow(3)
        two = next_fov.result(timeout=1)
        self.assertNotEqual(one.fid, two.fid)
        self.assertGreater(two.start, one.start)
        self.assertTrue(all(len(surfaces) == 1 for surfaces in self.dev.overlaps))

    def test_after_and_age_preserve_original_capture_identity(self):
        first = self.get()
        self.dev.wait_call(1)
        self.dev.allow(1)
        original = first.result(timeout=1)
        self.dev.wait_call(2)
        # A different consumer can reuse a fresh completed frame, with immutable
        # timestamps and ID. A duplicate, expired, or initial request must wait.
        self.assertEqual(self.feed.get(None, 'different'), original)
        with self.feed.cv:
            self.feed.waiter['fov']['last'] = replace(original, start=original.start-1, end=original.end-1)
        requests = [self.get(after=tag) for tag in ('different', original.fid, '')]
        self.until(lambda: self.feed.waiter['fov']['waiting'] == 3)
        self.dev.allow(2)
        for request in requests[:2]:
            shot = request.result(timeout=1)
            self.assertNotEqual(shot.fid, original.fid)
            self.assertEqual(shot.jpeg, b'image-2')
        # First frame after a switch cannot reuse the already in-flight capture.
        self.assertFalse(requests[2].done())
        self.dev.wait_call(3)
        self.dev.allow(3)
        self.assertEqual(requests[2].result(timeout=1).jpeg, b'image-3')

    def test_repeated_failure_propagates_and_recovers(self):
        self.dev.faults = {1: OSError(), 2: Problem('mock'), 3: RuntimeError()}
        self.dev.allow(1, 2, 3)
        with self.assertRaises(Problem):
            self.get().result(timeout=2)
        self.assertEqual(self.feed.errors, 3)
        retry = self.get()
        self.dev.wait_call(4)
        self.dev.allow(4)
        self.assertEqual(retry.result(timeout=1).jpeg, b'image-4')


if __name__ == '__main__':
    unittest.main()
