"""Exercise video input without a headset, sockets, ADB, OpenCV or image files.

Run python3 -B tests/video_input_test.py, or supply the source directory.
"""
from contextlib import ExitStack
from pathlib import Path
import sys
import threading
import time
import unittest
from unittest.mock import Mock, patch

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__" and len(sys.argv) > 1 and not sys.argv[1].startswith("-"):
    ROOT = Path(sys.argv.pop(1)).resolve()


def forbidden(*args, **kwargs):
    raise AssertionError("No device commands, sockets or mouse fallback allowed")


sys.path.insert(0, str(ROOT))
try:
    with patch.dict(sys.modules, {"cv2": None, "numpy": None}), \
            patch("shutil.which", return_value="/simulated/adb"), \
            patch("subprocess.Popen", forbidden), patch("subprocess.run", forbidden), \
            patch("socket.socket.connect", forbidden), patch("socket.socket.bind", forbidden):
        import server as api
finally:
    sys.path.pop(0)


def window(token="one", focused=True):
    parts = [(token, "example.app", "/.Main", 0, 0, 1280, 720)]
    return dict(id=70, task=10, container=90, w=1280, h=720, name="Example",
                pkg="example.app", parts=parts, focused=focused,
                sig=(70, 10, 90, 1280, 720, tuple(parts)))


# Distinct sentinels, consumed exclusively by the mocked visual matcher.
LAYER = b"\xff\xd8" + b"L" * 2048 + b"\xff\xd9"
VIDEO = b"\xff\xd8" + b"V" * 2048 + b"\xff\xd9"
OWNER = "a" * 32
POINT = (.62, .41)
END = (.57, .17)


class VideoTouch(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        for fn in ("subprocess.run", "subprocess.Popen", "socket.socket", "os.system"):
            stack.enter_context(patch(fn, forbidden))
        self.meta = dict(session=OWNER, frame="12", event="b"*32, layer=70, action="tap", x=.3, y=.5)
        now = time.monotonic()
        self.live = window()
        self.dev = Mock(connected=True, serial="SIMULATED", checked=now,
                        cache={"awake": True, "windows": [window()]})
        self.dev.validate_target.side_effect = lambda: dict(awake=True, windows=[self.live])
        self.dev.screen.return_value = LAYER
        self.dev.call.side_effect = self.dev.inspect.side_effect = forbidden
        self.dev.touch.side_effect = self.dispatch
        self.mouse = Mock()
        self.mouse.handle.side_effect = forbidden
        stack.enter_context(patch.multiple(
            api, dev=self.dev, mouse=self.mouse, sky=Mock(), video=api.USBVideo(),
            paused=False, generation=7, input_timing=threading.local(),
            remote=dict(api.remote, lastMac=now, focus="fov", stamp=now)))
        stack.enter_context(patch.object(api.spatialmap, "available", True))
        self.locate = stack.enter_context(patch.object(api.spatialmap, "locate", return_value=[POINT]))
        self.session = api.video.reserve(OWNER)
        self.session.consumer = True
        self.session.peer = Mock()
        self.session.last = now
        self.session.recent.append(("12", now))
        stack.callback(api.video.stop)

    def tearDown(self):
        self.assertEqual(self.mouse.method_calls, [])
        self.dev.call.assert_not_called()

    def dispatch(self, data, w, current):
        self.assertTrue(current())
        self.assertEqual(w["sig"], window()["sig"])

    def submit(self, **fields):
        return api.video_touch(dict(self.meta, **fields), VIDEO)

    def rejected(self, **fields):
        with self.assertRaises(api.Problem):
            self.submit(**fields)
        self.dev.touch.assert_not_called()

    def expire(self):
        self.session.recent.clear()
        self.session.recent.append(("12", time.monotonic()-30))

    def test_tap_uses_only_mapped_coordinates_once(self):
        result = self.submit()
        self.assertTrue(result["ok"])
        self.assertEqual(result["gestureMs"], 0)
        self.assertEqual(self.dev.validate_target.call_count, 2)
        self.dev.screen.assert_called_once()
        self.locate.assert_called_once_with(LAYER, VIDEO, [(.3, .5)])
        self.dev.touch.assert_called_once()
        data = self.dev.touch.call_args.args[0]
        self.assertEqual((data["op"], data["x"], data["y"]), ("tap", *POINT))
        with self.assertRaises(api.Problem):
            self.submit()
        self.dev.touch.assert_called_once()
        self.locate.assert_called_once()

    def test_swipe_maps_both_endpoints_in_one_pass(self):
        self.locate.return_value = [POINT, END]
        result = self.submit(action="swipe", x2=.3, y2=.2, ms=160)
        self.assertTrue(result["ok"])
        self.assertEqual(result["gestureMs"], 160)
        self.locate.assert_called_once_with(LAYER, VIDEO, [(.3, .5), (.3, .2)])
        self.dev.touch.assert_called_once()
        data = self.dev.touch.call_args.args[0]
        self.assertEqual(tuple(data[k] for k in ("op", "x", "y", "x2", "y2", "ms")),
                         ("swipe", *POINT, *END, 160))

    def test_other_session(self):
        self.rejected(session="c"*32)
        self.dev.screen.assert_not_called()

    def test_invalid_video_sizes_never_start_reference_capture(self):
        for body in (b"X"*15, b"X"*1800001):
            with self.subTest(size=len(body)), self.assertRaises(api.Problem):
                api.video_touch(self.meta.copy(), body)
        self.dev.screen.assert_not_called()
        self.dev.touch.assert_not_called()

    def test_synthetic_video_session_without_consumer(self):
        self.session.consumer = False
        self.rejected()

    def test_system_permission_dialog(self):
        self.live["pkg"] = "com.android.permissioncontroller"
        self.dev.cache["windows"] = [self.live]
        self.rejected()
        self.dev.screen.assert_not_called()

    def test_no_session(self):
        api.video.stop()
        self.rejected()

    def test_unseen_frame(self):
        self.rejected(frame="99")

    def test_stale_frame(self):
        self.expire()
        self.rejected()
        self.dev.screen.assert_not_called()

    def test_wrong_layer(self):
        self.rejected(layer=71)

    def test_focus_lost_despite_cached_focus(self):
        self.live = window(focused=False)
        self.rejected()

    def test_match_failed(self):
        self.locate.side_effect = api.spatialmap.Unmatched("synthetic occlusion")
        self.rejected()
        self.locate.assert_called_once()

    def test_match_outside_window(self):
        self.locate.return_value = [(1.01, .5)]
        self.rejected()
        self.locate.assert_called_once()

    def test_incomplete_swipe_mapping(self):
        self.locate.return_value = [POINT]
        self.rejected(action="swipe", x2=.3, y2=.2, ms=160)
        self.locate.assert_called_once()

    def test_matcher_unavailable(self):
        api.spatialmap.available = False
        self.rejected()
        self.locate.assert_not_called()

    def test_interrupted_while_matching(self):
        def stopped(*args):
            api.video.stop()
            return [POINT]
        self.locate.side_effect = stopped
        self.rejected()
        self.locate.assert_called_once()

    def test_pause_resume_during_match_invalidates_request(self):
        def resumed(*args):
            api.generation += 2
            return [POINT]
        self.locate.side_effect = resumed
        self.rejected()
        self.locate.assert_called_once()

    def test_frame_expires_while_matching(self):
        def expired(*args):
            self.expire()
            return [POINT]
        self.locate.side_effect = expired
        self.rejected()
        self.locate.assert_called_once()

    def test_focus_changes_while_matching(self):
        def unfocused(*args):
            self.live = window(focused=False)
            return [POINT]
        self.locate.side_effect = unfocused
        self.rejected()
        self.locate.assert_called_once()

    def test_same_id_but_window_replaced(self):
        def replaced(*args):
            self.live = window(token="replacement")
            return [POINT]
        self.locate.side_effect = replaced
        self.rejected()
        self.locate.assert_called_once()

    def test_last_guard_rechecks_session_before_write(self):
        def cancel(data, w, current):
            api.video.stop()
            self.assertFalse(current())
            raise api.Problem("simulated cancellation")
        self.dev.touch.side_effect = cancel
        with self.assertRaises(api.Problem):
            self.submit()
        self.dev.touch.assert_called_once()

    def test_lost_ack_is_never_repeated(self):
        self.dev.touch.side_effect = api.Problem("simulated lost ack")
        for _ in range(2):
            with self.assertRaises(api.Problem):
                self.submit()
        self.dev.touch.assert_called_once()


if __name__ == "__main__":
    unittest.main()
