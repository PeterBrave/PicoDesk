"""Offline validation regressions. Run with python3 -B tests/validation_test.py [source-dir]."""
from pathlib import Path
import re
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__" and len(sys.argv) > 1 and not sys.argv[1].startswith("-"):
    ROOT = Path(sys.argv.pop(1)).resolve()
sys.path.insert(0, str(ROOT))


def forbidden(*args, **kwargs):
    raise AssertionError("No device commands, input or services in validation tests")


with patch("shutil.which", return_value="/simulated/adb"), patch("subprocess.Popen", forbidden):
    import device


def layer(index, token, title, ident, visible=True):
    flag = "true" if visible else "false"
    return (f"  Window #{index} Window{{{token} u0 {title}}}:\n"
            f"    taskId [{index+10}], layerId [{ident}], containerId [{index+30}]\n"
            f"    Frames: parent=[0,0][1440,960] frame=[0,0][{ident*10},600]\n"
            f"    mHasSurface={flag} isOnScreen={flag}\n")


def status(token="c3"):
    return ("B3110\nPICO\nmWakefulness=Awake\n  level: 80\n"
            f"  mCurrentFocus=Window{{{token} u0 example.two/.Panel}}\n"
            "  mFocusedApp=ActivityRecord{b2 u0 example.one/.Panel t10}\n"
            + layer(0, "a1", "example.one/.Panel", 70)
            + layer(2, "c3", "example.two/.Panel", 72))


class WindowBoundary(unittest.TestCase):
    def test_unusual_title_keeps_window_boundaries(self):
        # Invoke only the two AWK filters with synthetic stdin, never the shell
        # pipelines, Android programs or the surrounding status command.
        filters = re.findall(r"\|\s*awk\s+'([^']+)'", device.INPUT_STATUS)
        self.assertEqual(len(filters), 2)
        for title in ("overlay-item", "Floating window - 1", "提示：状态栏"):
            with self.subTest(title=title):
                windows = (layer(0, "a1", "example.one/.Hidden", 70, False)
                           + layer(1, "b2", title, 71)
                           + layer(2, "c3", "example.two/.Panel", 72))
                focus = ("  mCurrentFocus=Window{c3 u0 example.two/.Panel}\n"
                         "  mFocusedApp=ActivityRecord{b2 u0 example.one/.Hidden t10}\n")
                def filtered(program, body):
                    self.assertNotRegex(program, r"\b(?:system|getline)\b")
                    return subprocess.run(
                        ["/usr/bin/awk", program], input=body, encoding="utf-8",
                        env={"LC_ALL": "C"}, capture_output=True, check=True,
                        timeout=3, shell=False).stdout

                compact = ("B3110\nPICO\nmWakefulness=Awake\n"
                           + filtered(filters[1], windows) + filtered(filters[0], focus))
                self.assertNotIn("UNEXPECTED_HEADER", compact)
                parsed = device.parse(compact)
                # Dropping an unknown window's header would falsely expose #0
                # by appending the visible flag from #1 to its hidden geometry.
                self.assertNotIn(70, [w["id"] for w in parsed])
                self.assertEqual([w["id"] for w in parsed if w["focused"]], [72])
                expected = next(w for w in device.parse(status()) if w["id"] == 72)
                actual = next(w for w in parsed if w["id"] == 72)
                self.assertEqual(actual["sig"], expected["sig"])


class Validation(unittest.TestCase):
    def setUp(self):
        for name, value in (("subprocess.Popen", forbidden), ("device.run", forbidden),
                            ("device.adb", "/simulated/adb")):
            p = patch(name, value)
            p.start()
            self.addCleanup(p.stop)
        d = self.dev = device.Device()
        d.serial = "SIMULATED"
        d.connected = True
        d.cache = {"awake": True, "windows": device.parse(status("a1"))}
        d.input_status = Mock(sample=Mock(side_effect=OSError("malformed status")))
        d.input_pipe = Mock(send=Mock(side_effect=forbidden))
        d.touch = Mock(side_effect=forbidden)
        d.inspect = Mock(side_effect=forbidden)
        d.call = Mock(return_value=status())

    def tearDown(self):
        self.dev.input_pipe.send.assert_not_called()
        self.dev.touch.assert_not_called()
        self.dev.inspect.assert_not_called()

    def assert_one_query(self):
        d = self.dev
        d.input_status.sample.assert_called_once_with("SIMULATED", input_check=True)
        d.call.assert_called_once()
        args, kwargs = d.call.call_args
        self.assertEqual(args, ("shell", device.STATUS))
        self.assertEqual(set(kwargs), {"timeout"})
        self.assertGreater(kwargs["timeout"], 0)

    def test_fallback_reads_current_focus_once(self):
        result = self.dev.validate_target()
        self.assert_one_query()
        self.assertTrue(result["awake"])
        self.assertEqual([w["id"] for w in result["windows"] if w["focused"]], [72])

    def test_fast_path_needs_no_fallback(self):
        self.dev.input_status.sample.side_effect = None
        self.dev.input_status.sample.return_value = status()
        result = self.dev.validate_target()
        self.assertEqual([w["id"] for w in result["windows"] if w["focused"]], [72])
        self.dev.call.assert_not_called()

    def test_missing_manufacturer(self):
        self.dev.call.return_value = status().replace("PICO\n", "")
        with self.assertRaises(device.Problem):
            self.dev.validate_target()
        self.assert_one_query()

    def test_wrong_manufacturer(self):
        self.dev.call.return_value = status().replace("PICO\n", "Other\n")
        with self.assertRaises(device.Problem):
            self.dev.validate_target()
        self.assert_one_query()

    def test_missing_wakefulness(self):
        self.dev.call.return_value = status().replace("mWakefulness=Awake\n", "")
        with self.assertRaises(device.Problem):
            self.dev.validate_target()
        self.assert_one_query()

    def test_system_query_failed(self):
        self.dev.call.side_effect = device.Problem("simulated failure", 503)
        with self.assertRaises(device.Problem):
            self.dev.validate_target()
        self.assert_one_query()

    def test_device_changed_during_read(self):
        def switched(*args, **kwargs):
            self.dev.serial = "OTHER"
            return status()
        self.dev.call.side_effect = switched
        with self.assertRaises(device.Problem):
            self.dev.validate_target()
        self.assert_one_query()


if __name__ == "__main__":
    unittest.main()
