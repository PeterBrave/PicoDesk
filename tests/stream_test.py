"""Offline loopback tests for the headset publisher, WebCodecs and JPEG streams.

Run with python3 -B tests/stream_test.py. Only ephemeral 127.0.0.1 listeners
are used. No device, app, encoder, browser or persistent PicoDesk service.
"""
from collections import OrderedDict
from contextlib import ExitStack
from http.client import HTTPResponse
import json
from pathlib import Path
import select
import socket
import struct
import sys
import threading
from time import monotonic
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
NO_PROCESS = AssertionError("unexpected external process")
with patch("shutil.which", return_value="/simulated/missing"), \
     patch("subprocess.Popen", side_effect=NO_PROCESS), \
     patch("subprocess.run", side_effect=NO_PROCESS):
    import server as api
    import usbvideo
    from preview import Shot

HOST = "127.0.0.1"
OWNER = "a" * 32
OTHER = "b" * 32
ZERO = bytes(13)
# Synthetic NAL headers and payloads. Test framing, not codec decoding.
START = b"\x00\x00\x00\x01"
KEY = START + b"\x67\x42\xc0\x1f\xef" + START + b"\x68\xff" + START + b"\x65\x88"
DELTA = START + b"\x41\x81"
JPEG = b"\xff\xd8" + b"synthetic\x00\r\n" * 5 + b"\xff\xd9"


def unit(payload=KEY, key=1, pts=123456789012):
    return struct.pack(">IBQ", len(payload), key, pts) + payload


class Client:
    """Keep both directions open after HTTP headers, like the Android socket."""
    def __init__(self, port):
        self.sock = socket.create_connection((HOST, port), timeout=3)
        self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.response = HTTPResponse(self.sock)
        self.port = port

    def request(self, method, path, headers, body):
        fields = {"Host": f"{HOST}:{self.port}", **headers}
        lines = [f"{method} {path} HTTP/1.1"] + [f"{k}: {v}" for k, v in fields.items()]
        self.sock.sendall(("\r\n".join(lines) + "\r\n\r\n").encode("ascii") + body)
        self.response.begin()
        return self.response.status

    def read(self, size):
        data = self.response.read(size)
        if len(data) != size:
            raise AssertionError(f"short stream read: {len(data)} of {size}")
        return data

    def close(self):
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.response.close()
        self.sock.close()


class StreamTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch("subprocess.Popen", side_effect=NO_PROCESS))
        stack.enter_context(patch("subprocess.run", side_effect=NO_PROCESS))
        self.window = dict(id=71, sig="w71", pkg="test.app", name="示例", w=800, h=600, focused=True)
        fake = SimpleNamespace(connected=True, checked=monotonic(),
                               cache=dict(awake=True, windows=[self.window]))
        self.video = usbvideo.USBVideo()
        stack.enter_context(patch.multiple(
            api, dev=fake, sky=Mock(), mouse=Mock(), video=self.video, paused=False,
            remote=dict(api.remote, lastMac=monotonic(), focus="", stamp=0),
            frames=OrderedDict(), preview=Mock(), secret="local-test-token"))
        # Join every request on teardown. A stranded stream must not outlive its test.
        class LocalServer(api.Server):
            daemon_threads = False

        def listen(handler):
            server = LocalServer((HOST, 0), handler)
            thread = threading.Thread(target=server.serve_forever, args=(.01,), daemon=True)
            thread.start()
            stack.callback(server.server_close)
            stack.callback(thread.join, 2)
            stack.callback(server.shutdown)
            return server.server_port

        finished = self.finished = threading.Event()
        case = self
        class Control(api.Handler):
            def frames(self, *args):
                case.server_socket = self.connection
                try:
                    return super().frames(*args)
                finally:
                    finished.set()

        self.control = listen(Control)
        self.view = listen(api.Handler)
        stack.enter_context(patch.multiple(api, PORT=self.control, VIEW=self.view))
        stack.callback(self.video.stop)
        self.session = self.video.reserve(OWNER)
        self.ticket = self.session.ticket

    def request(self, port, path, headers, code=200, method="GET", body=b""):
        client = Client(port)
        self.addCleanup(client.close)
        self.assertEqual(client.request(method, path, headers, body), code)
        if code != 200:
            self.assertIn("error", json.loads(client.response.read()))
            client.close()
        return client

    def publish(self, code=200, **extra):
        headers = {"Content-Type": "application/octet-stream", "X-Video-Ticket": self.ticket}
        headers.update(extra)
        return self.request(self.view, "/view/video", headers, code, "POST")

    def watch(self, code=200, **extra):
        headers = {"X-Pico-Token": api.secret, "X-Video-Session": OWNER}
        headers.update(extra)
        return self.request(self.control, "/api/video", headers, code)

    def cancel(self, owner):
        body = json.dumps(dict(op="videoStop", session=owner)).encode()
        headers = {"X-Pico-Token": api.secret, "Content-Type": "application/json",
                   "Content-Length": str(len(body))}
        client = self.request(self.control, "/api/action", headers, method="POST", body=body)
        self.assertTrue(json.loads(client.response.read())["ok"])
        client.close()

    def until(self, predicate):
        # Drops need not notify the condition, so recheck those transitions too.
        deadline = monotonic() + 2
        with self.video.cv:
            while not predicate():
                remaining = deadline - monotonic()
                if remaining <= 0:
                    self.fail("timed out waiting for stream state")
                self.video.cv.wait(min(.01, remaining))

    def frame(self, viewer, seq, payload=KEY, key=1, codec=b"avc1.42c01f"):
        length, = struct.unpack(">I", viewer.read(4))
        expected_id = str(seq).encode("ascii")
        expected = bytes([key, len(codec), len(expected_id)]) + codec + expected_id + payload
        self.assertEqual(length, len(expected))
        self.assertEqual(viewer.read(length), expected)

    def test_authentication_and_one_use(self):
        self.watch(403, **{"X-Pico-Token": "wrong"})
        self.watch(409, **{"X-Video-Session": OTHER})
        self.watch(403, Origin="https://wrong.invalid")
        self.request(self.view, "/api/video", {"X-Pico-Token": api.secret}, 403)
        self.request(self.control, "/view/video", {"X-Video-Ticket": self.ticket}, 403, "POST")
        for invalid in ({"X-Video-Ticket": "x"}, {"X-Video-Ticket": "0" * 48},
                        {"Content-Type": "application/json"}, {"Content-Length": "0"},
                        {"Transfer-Encoding": "chunked"}):
            self.publish(403, **invalid)
        self.assertEqual(self.session.ticket, self.ticket)
        self.publish()
        self.assertIsNone(self.session.ticket)
        self.publish(403)
        self.watch()
        self.watch(409)

    def test_fragmented_units_coalescing_and_heartbeat(self):
        viewer, sender = self.watch(), self.publish()
        self.assertIn("no-store", viewer.response.getheader("Cache-Control"))
        packet = unit(KEY[1:])  # Three-byte first start code normalized at reception.
        for piece in (packet[:1], packet[1:5], packet[5:12], packet[12:16], packet[16:]):
            sender.sock.sendall(piece)
        self.frame(viewer, 1)
        previous = self.session.last
        sender.sock.sendall(ZERO[:7])
        sender.sock.sendall(ZERO[7:])
        self.assertEqual(viewer.read(4), bytes(4))
        self.assertGreater(self.session.last, previous)
        sender.sock.sendall(unit(DELTA, 0, 123456789013) + unit(DELTA, 0, 123456789014))
        self.frame(viewer, 2, DELTA, 0)
        self.frame(viewer, 3, DELTA, 0)
        sender.close()
        self.assertEqual(viewer.response.read(1), b"")
        self.until(lambda: self.video.active is None)

    def test_cancel_owner_and_late_start(self):
        viewer, sender = self.watch(), self.publish()
        self.cancel(OTHER)
        self.assertIs(self.video.active, self.session)
        sender.sock.sendall(unit())
        self.frame(viewer, 1)
        self.cancel(OWNER)
        self.assertEqual(viewer.response.read(1), b"")
        self.assertEqual(sender.response.read(1), b"")
        self.assertIsNone(self.video.active)
        for owner in (OWNER, OTHER):
            with self.assertRaises(api.Problem) as error:
                self.video.reserve(owner)
            self.assertEqual(error.exception.code, 409)
        replacement = self.video.reserve("c" * 32)
        self.video.stop(self.session)
        self.assertIs(self.video.active, replacement)

    def test_viewer_disconnect_while_idle_closes_publisher(self):
        viewer, sender = self.watch(), self.publish()
        viewer.close()
        self.until(lambda: self.video.active is None)
        self.assertEqual(sender.response.read(1), b"")

    def test_queue_overflow_discards_gop_until_new_idr(self):
        # Withhold the browser so TCP scheduling cannot mask a queue overflow.
        sender = self.publish()
        s = self.session
        delta = unit(DELTA, 0)
        sender.sock.sendall(unit() + delta * 3)
        self.until(lambda: len(s.frames) == 4)
        self.assertEqual(s.size, sum(map(len, s.frames)))
        sender.sock.sendall(delta)
        self.until(lambda: s.needs_key and not s.frames and s.size == 0)
        for data in (delta, ZERO):
            before = s.last
            sender.sock.sendall(data)
            self.until(lambda: s.last > before)
            self.assertTrue(s.needs_key)
            self.assertFalse(s.frames)
        replacement = KEY.replace(b"\x42\xc0\x1f", b"\x64\x00\x28")
        sender.sock.sendall(unit(replacement))
        viewer = self.watch()
        self.frame(viewer, 7, replacement, codec=b"avc1.640028")
        sender.sock.sendall(delta)
        self.frame(viewer, 8, DELTA, 0, b"avc1.640028")

    def test_byte_limit_and_replacement_key(self):
        with patch.object(usbvideo, "LIMIT", 80):
            sender = self.publish()
            s = self.session
            big = KEY.ljust(76, b"\x81")
            sender.sock.sendall(unit(big) + unit(big))
            self.until(lambda: len(s.frames) == 1 and b"avc1.42c01f2" in s.frames[0])
            sender.sock.sendall(unit(DELTA.ljust(75, b"\x81"), 0))
            self.until(lambda: s.needs_key and not s.frames and s.size == 0)
            sender.sock.sendall(unit())
            self.frame(self.watch(), 4)

    def test_reject_invalid_headers_or_keyframes(self):
        bad = [ZERO, struct.pack(">IBQ", usbvideo.LIMIT + 1, 1, 55),
               struct.pack(">IBQ", 0, 0, 1), unit(KEY, 2), unit(DELTA, 1), unit(b"not-avc")]
        for i, payload in enumerate(bad):
            with self.subTest(case=i):
                if i:
                    self.session = self.video.reserve(OWNER)
                    self.ticket = self.session.ticket
                sender = self.publish()
                sender.sock.sendall(payload)
                self.until(lambda: self.video.active is None)
                self.assertEqual(sender.response.read(1), b"")
                sender.close()

    def test_expiry_without_waiting_real_seconds(self):
        self.session.started -= 13
        self.video.expire(True)
        self.assertIsNone(self.video.active)
        self.session = self.video.reserve(OWNER)
        self.ticket = self.session.ticket
        viewer, sender = self.watch(), self.publish()
        sender.sock.sendall(unit())
        self.frame(viewer, 1)
        with self.video.cv:
            self.session.last -= usbvideo.STALL + 1
            self.video.expire(True)
        self.assertEqual(viewer.response.read(1), b"")
        self.assertEqual(sender.response.read(1), b"")

    def check_jpeg(self, target, window):
        self.video.stop()
        path = "/api/stream?id=" + target
        self.request(self.control, path, {}, 403)
        api.preview.get.assert_not_called()
        pending, disconnected = threading.Event(), threading.Event()
        # Hold the second simulated capture until the browser closes. The real
        # get_frame() must then discard it instead of registering a stale target.
        def shot(selected, after):
            if after:
                pending.set()
                peer = self.server_socket
                if not select.select([peer], [], [], 2)[0]:
                    raise AssertionError("stream did not disconnect")
                disconnected.set()
            end = monotonic()
            return Shot("second" if after else "first", end - .037, end, JPEG, selected)

        api.preview.get.side_effect = shot
        api.preview._usable.return_value = True
        client = self.request(self.control, path, {"X-Pico-Token": api.secret})
        self.assertEqual(client.response.getheader("Content-Type"), "application/octet-stream")
        m, n = struct.unpack(">II", client.read(8))
        self.assertTrue(0 < m < 1024)
        self.assertEqual(n, len(JPEG))
        headers = json.loads(client.read(m))
        self.assertEqual(headers["X-Frame-Id"], "first")
        self.assertEqual(headers["X-Capture-Ms"], "37")
        self.assertEqual(client.read(n), JPEG)
        self.assertTrue(pending.wait(2))
        client.close()
        self.assertTrue(self.finished.wait(2))
        self.assertTrue(disconnected.is_set())
        self.assertEqual(list(api.frames), ["first"])
        self.assertIs(api.frames["first"][1], window)
        self.assertEqual([c.args for c in api.preview.get.call_args_list], [(window, ""), (window, "first")])

    def test_jpeg_window_frame_then_abort(self):
        self.check_jpeg("71", self.window)

    def test_jpeg_fov_frame_then_abort(self):
        self.check_jpeg("fov", None)


if __name__ == "__main__":
    unittest.main(verbosity=2)
