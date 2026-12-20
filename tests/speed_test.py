"""In-memory USB/HTTP regression tests. No sockets, processes, or real input.

Run as python3 -B tests/speed_test.py. Preview scheduling has its own tests;
here the scheduler returns deterministic shots produced by the real FramePipe.
"""
import base64
from collections import OrderedDict
from contextlib import ExitStack
from email.message import Message
from io import BytesIO
import json
from pathlib import Path
import re
import sys
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
ADB = '/simulated/adb'
with patch('shutil.which', return_value=ADB), \
     patch('subprocess.Popen', side_effect=AssertionError('unexpected process at import')), \
     patch('subprocess.run', side_effect=AssertionError('unexpected command at import')):
    import device
    import server as api
    from preview import Preview, Shot


def status(token='w001', focus='w001', width=1920, task=12, awake=True):
    # Match the compact metadata format, including focus that arrives last.
    return ('B3110\nPICO\n  level: 80\n'
            f'mWakefulness={"Awake" if awake else "Asleep"}\n'
            f'  Window #0 Window{{{token} u0 example.one/.Panel}}\n'
            f'taskId [{task}], layerId [70], containerId [91]\n'
            f' frame=[0,0][{width},1080]\nmHasSurface=true\nisOnScreen=true\n'
            '  Window #1 Window{w002 u0 example.two/.Panel}\n'
            'taskId [13], layerId [71], containerId [92]\n'
            ' frame=[0,0][600,400]\nmHasSurface=true\nisOnScreen=true\n'
            f'mCurrentFocus=Window{{{focus}\n'
            'mFocusedApp=ActivityRecord{a1 u0 example.one/\n')


JPEG = b'\xff\xd8' + b'abc\n\x00\x80\r\n' * 10 + b'\xff\xd9'


class USB:
    """Only recognized, literal shell requests yield fixture bytes."""
    def __init__(self):
        self.snapshot = status()
        self.ack = 'ok'
        self.samples = 0
        self.jpeg = JPEG
        self.touches, self.captures, self.clients, self.queues = [], [], [], {}

    def spawn(self, argv, **kwargs):
        assert argv == [ADB, '-s', 'SIMULATED', 'shell', '-T', 'sh'], 'unmocked subprocess'
        fd = 50000 + 2 * len(self.clients)
        self.queues[fd] = []
        peer = Mock()
        peer.stdin.fileno.return_value = fd+1
        peer.stdout.fileno.return_value = fd
        peer.poll.return_value = None
        peer.stdin.write.side_effect = lambda line: self.feed(fd, line)
        self.clients.append(peer)
        return peer

    def feed(self, fd, line):
        if line.startswith(b'input '):
            self.touches.append(line.split(b' </dev/null')[0])
            marker = re.search(rb'__PICO_INPUT_[0-9a-f]{32}__:', line)[0]
            reply = {'ok': b'\n'+marker+b'0\n', 'missing': b'',
                     'nonzero': b'\n'+marker+b'1\n',
                     'error': b'Error: rejected\n'+marker+b'0\n'}[self.ack]
        else:
            instruction, end = line.rsplit(b'; echo ', 1)
            if instruction in (device.FAST_STATUS.encode(),device.INPUT_STATUS.encode()):
                self.samples += 1
                reply = self.snapshot.encode() + end
            elif instruction.startswith(b'screencap --spatial --size '):
                self.captures.append((fd, instruction))
                reply = self.jpeg + b'\nUSB spatial OK\n' + end
            else:
                raise AssertionError('unexpected shell command')
        # Deliberately split the JPEG and end marker across reads.
        self.queues[fd].extend([reply[:1], reply[1:-4], reply[-4:]] if reply else [b''])
        return len(line)

    def read(self, fd, count):
        return self.queues[fd].pop(0)


class FlowTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.usb = USB()
        self.clock = time.monotonic()
        def forbidden(*args, **kwargs):
            raise AssertionError('no services, fallback commands or real I/O allowed')
        for name, fun in [
            ('subprocess.Popen', self.usb.spawn), ('subprocess.run', forbidden),
            ('socket.socket', forbidden), ('webbrowser.open', forbidden),
            ('os.read', self.usb.read), ('os.set_blocking', lambda fd, value: None),
            ('select.select', lambda r, w, x, t: (r, [], [])),
            ('device.run', forbidden), ('server.now', lambda: self.clock),
        ]:
            stack.enter_context(patch(name, side_effect=fun))
        stack.enter_context(patch.object(device, 'adb', ADB))
        self.dev = device.Device()
        self.dev.serial = 'SIMULATED'
        self.dev.connected = True
        self.dev.appTime = self.clock
        stack.callback(self.dev.close_channels)
        self.dev.inspect(force=True)
        self.shots = {}
        self.preview = Preview(self.dev)
        self.preview.get = self.produce
        self.agent = Mock()
        self.agent.receive.return_value = True
        self.mouse = Mock()
        self.mouse.handle.return_value = ''
        stack.enter_context(patch.multiple(
            api, dev=self.dev, mouse=self.mouse, sky=self.agent,
            preview=self.preview, caps=Mock(counter=0), frames=OrderedDict(),
            remote=dict(api.remote, focus='', stamp=-100, lastMac=self.clock, lastTap=None),
            paused=False, generation=3, secret='mac-key', view_secret='view-key'))

    def produce(self, w, after):
        key = w['sig'] if w else 'fov'
        if key not in self.shots or not after or after == self.shots[key].fid:
            raw = self.dev.screen(w)
            n = len(self.usb.captures)
            self.shots[key] = Shot(f'fixture-{n}', self.clock-.105, self.clock-.025, raw, w)
        return self.shots[key]

    def route(self, path, body=None, port=None, headers=None):
        # Exercise authentication and real request parsing without a listening socket.
        req = object.__new__(api.Handler)
        port = api.PORT if port is None else port
        req.server = SimpleNamespace(server_port=port)
        req.connection = Mock()
        req.path, req.command = path, ('GET' if body is None else 'POST')
        req.headers = Message()
        req.headers['Host'] = f'127.0.0.1:{port}'
        for key, value in (headers or {}).items():
            req.headers[key] = value
        if body is not None:
            binary = isinstance(body, bytes)
            raw = body if binary else json.dumps(body).encode()
            req.headers['Content-Length'] = str(len(raw))
            req.headers['Content-Type'] = 'application/octet-stream' if binary else 'application/json'
            req.rfile = BytesIO(raw)
        req.reply = lambda content,status=200,kind=None,headers=None: (content,status,headers)
        return req.route()

    def action(self, op, **data):
        return self.route('/api/action', dict(op=op, **data),
                          headers={'X-Pico-Token':'mac-key'})[0]

    def frame(self, target='70', after=''):
        body, code, h = self.route('/api/frame?id='+target+'&after='+after,
                                   headers={'X-Pico-Token':'mac-key'})
        self.assertEqual((body, code), (JPEG, 200))
        return h

    def test_framepipe_reuses_shell_and_strips_trailer(self):
        first = self.frame()
        second = self.frame(after=first['X-Frame-Id'])
        self.assertNotEqual(first['X-Frame-Id'], second['X-Frame-Id'])
        self.frame('fov')
        self.assertEqual(len({fd for fd, _ in self.usb.captures}), 1)
        self.assertEqual(self.usb.captures[0][1], b'screencap --spatial --size 1440x810 --layer-id 70 -j')
        self.assertEqual(self.usb.captures[-1][1], b'screencap --spatial --size 1440x810 -j')
        self.usb.jpeg = b'bad'
        with self.assertRaises(device.Problem):
            self.frame('71')
        self.assertEqual(len(self.usb.captures), 4)

    def test_replayed_frame_preserves_timestamp_and_expires(self):
        h = self.frame()
        fid = h['X-Frame-Id']
        original = api.frames[fid][0]
        self.clock += .1
        same = self.frame(after='another-client')
        for name in ('X-Frame-Id','X-Capture-Ms','X-Frame-Start'):
            self.assertEqual(same[name], h[name])
        self.assertEqual(api.frames[fid][0], original)
        self.assertEqual(len(self.usb.captures), 1)
        self.clock = original + 3.21
        with self.assertRaises(device.Problem):
            self.action('tap',frame=fid,x=0,y=0)
        self.assertFalse(self.usb.touches)

    def test_current_layer_scaled_input_ack_and_aim(self):
        fid = self.frame()['X-Frame-Id']
        params = dict(frame=fid,x=.5,y=.25)
        aim = dict(params,click=True,jpeg=base64.b64encode(JPEG).decode())
        with self.assertRaises(device.Problem):
            self.action('aim',**aim)
        receipt = self.action('tap',**params)
        self.assertTrue(receipt['ok'])
        self.assertEqual(receipt['ackMs'],round(self.clock*1000,2))
        self.assertGreaterEqual(receipt['adbMs'],0)
        self.assertGreaterEqual(receipt['validationMs'],0)
        self.action('aim',**aim)
        self.agent.point.assert_called_once_with(JPEG,.5,.25,True)
        sw=self.action('swipe',**params,x2=1,y2=1,ms=260)
        self.assertEqual(sw['gestureMs'],260)
        self.assertEqual(receipt['gestureMs'],0)
        for key in ('gateMs','queueMs','validationMs','adbMs'):self.assertGreaterEqual(sw[key],0)
        self.assertEqual(self.usb.touches, [b'input tap 960 270 --layerid 70',
                         b'input swipe 960 270 1919 1079 260 --layerid 70'])
        self.assertEqual(self.usb.samples, 3)
        self.assertEqual(len(self.usb.clients), 4)  # status, frame, validation and input

    def test_aim_checks_latest_focus(self):
        fid=self.frame()['X-Frame-Id']
        aim=dict(frame=fid,x=.2,y=.3,click=False,jpeg=base64.b64encode(JPEG).decode())
        self.usb.snapshot=status(focus='w002')
        self.dev.inspect(force=True)
        with self.assertRaises(device.Problem):self.action('aim',**aim)
        self.agent.point.assert_not_called()
        self.usb.snapshot=status()
        self.dev.inspect(force=True)
        self.action('aim',**aim)
        self.agent.point.assert_called_once_with(JPEG,.2,.3,False)
        self.clock+=3
        with self.assertRaises(device.Problem):self.action('aim',**aim)

    def test_shared_video_mouse_uses_recent_frame_and_owner(self):
        video=api.USBVideo()
        with patch.object(api,'video',video):
            s=video.reserve('f'*32)
            s.consumer=True
            s.peer=Mock()
            s.recent.append(('5',time.monotonic()))
            params=dict(videoSession=s.owner,videoFrame='5')
            for op in ('tap','swipe','text','key','launch','mouseClick'):
                with self.assertRaises(device.Problem):self.action(op)
            with self.assertRaises(device.Problem):self.action('mouseClick',videoSession='0'*32,videoFrame='5')
            self.action('mouseClick',**params)
            s.recent.clear()
            s.recent.append(('5',time.monotonic()-2))
            with self.assertRaises(device.Problem):self.action('mouseClick',**params)
            video.stop()
            self.frame('fov')
            with self.assertRaises(device.Problem):self.action('mouseClick',**params)
            self.mouse.handle.assert_called_once()

    def test_ambiguous_package_is_not_a_focused_layer(self):
        raw=status().replace('example.two','example.one').replace('mCurrentFocus=','unavailable=')
        self.assertFalse(any(w['focused'] for w in device.parse(raw)))

    def test_live_validation_beats_fresh_cache(self):
        fid = self.frame()['X-Frame-Id']
        start = self.usb.samples
        for case in [dict(focus='w002'), dict(width=1280), dict(task=99),
                     dict(token='reused',focus='reused'),dict(awake=False)]:
            with self.subTest(case=case):
                self.usb.snapshot = status(**case)
                with self.assertRaises(device.Problem):
                    self.action('tap',frame=fid,x=.2,y=.3)
        self.assertEqual(self.usb.samples-start, 5)
        self.assertFalse(self.usb.touches)

    def test_target_switch_fov_age_and_pause(self):
        layer = self.frame()['X-Frame-Id']
        fov = self.frame('fov')['X-Frame-Id']
        for fid in (layer, fov):
            with self.assertRaises(device.Problem):
                self.action('tap',frame=fid,x=.5,y=.5)
        self.action('mouseClick')
        self.clock += 1.81
        with self.assertRaises(device.Problem):
            self.action('mouseClick')
        self.frame()
        with self.assertRaises(device.Problem):
            self.action('mouseClick')
        self.mouse.handle.assert_called_once()
        self.action('pause')
        self.assertFalse(api.frames)
        self.assertFalse(self.dev._pipes)
        with self.assertRaises(device.Problem):
            self.frame('fov')
        self.action('resume')
        with self.assertRaises(device.Problem):
            self.action('tap',frame=layer,x=.5,y=.5)
        self.assertFalse(self.usb.touches)

    def test_missing_or_negative_ack_never_replays_input(self):
        for i, ack in enumerate(('missing','nonzero','error'), 1):
            with self.subTest(ack=ack):
                fid = self.frame()['X-Frame-Id']
                self.usb.ack = ack
                with self.assertRaises(device.Problem):
                    self.action('tap',frame=fid,x=.5,y=.5)
                self.assertEqual(len(self.usb.touches), i)
                self.assertIsNone(api.remote['lastTap'])
                self.agent.indicate.assert_not_called()

    def test_separate_pairing_and_voice_gates(self):
        self.dev.voice = True
        peer = {'X-View-Key':'view-key','X-Orb-Command':self.dev.commandkey}
        block = bytes(4800)  # synthetic silence
        for bad in ({}, {'X-Pico-Token':'mac-key'}, {'X-View-Key':'view-key'}):
            with self.assertRaises(device.Problem) as e:
                self.route('/view/mic',block,api.VIEW,bad)
            self.assertEqual(e.exception.code,403)
        with self.assertRaises(device.Problem) as e:
            self.route('/api/frame?id=fov',headers=peer)
        self.assertEqual(e.exception.code,403)
        self.assertEqual(self.route('/view/mic',block,api.VIEW,peer)[1],204)
        self.agent.receive.assert_called_once_with(block)
        self.action('pause')
        with self.assertRaises(device.Problem):
            self.route('/view/mic',block,api.VIEW,peer)
        self.agent.receive.assert_called_once()
        self.assertFalse(self.usb.captures)


if __name__ == '__main__':
    unittest.main()
