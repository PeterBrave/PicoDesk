"""Fake pipes only, including read, write, timers and executable launch."""
import io
import re
import sys
import unittest
from pathlib import Path
from unittest.mock import patch, Mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import inputpipe as m


class FakeProcess:
    def __init__(self, index):
        self.stdin, self.stdout = Mock(), Mock()
        self.stdin.fileno.return_value = 100 + 2 * index
        self.stdout.fileno.return_value = 101 + 2 * index
        self.writes, self.queue = [], []
        self.exited = False
        self.stdin.write.side_effect = self.write
        self.kill = Mock(side_effect=self.terminate)
        self.wait = Mock(return_value=0)

    def poll(self):
        return -1 if self.exited else None

    def terminate(self):
        self.exited = True

    def write(self, payload):
        self.writes.append(payload)
        tag = re.search(rb'__PICO_INPUT_[0-9a-f]{32}__:', payload)[0]
        self.queue.extend(self.respond(b'\n'+tag+b'0\n'))
        return len(payload)

    @staticmethod
    def respond(ack):
        return [b'normal status\n'+ack[:5], ack[5:-1], ack[-1:]]


class PipeTests(unittest.TestCase):
    def setUp(self):
        self.peers = []
        def spawn(*args, **kwargs):
            self.peers.append(FakeProcess(len(self.peers)))
            return self.peers[-1]
        def receive(fd, size):
            peer = self.peers[-1]
            self.assertEqual(fd, peer.stdout.fileno())
            return peer.queue.pop(0)
        for method, handler in [
            ('subprocess.Popen', spawn),
            ('os.set_blocking', lambda *a: None),
            ('os.read', receive),
            ('select.select', lambda r, w, x, t: (r, [], [])),
        ]:
            patcher = patch('inputpipe.'+method, side_effect=handler)
            fake = patcher.start()
            self.addCleanup(patcher.stop)
            if method == 'subprocess.Popen':
                self.spawn = fake
            if method == 'select.select':
                self.select = fake
        self.pipe = m.InputPipe('/mock/adb')
        self.addCleanup(self.pipe.close)

    def send(self, serial='PICO001', layer=71, args=None):
        return self.pipe.send(serial, layer, ['tap', 2, 3] if args is None else args)

    def test_reuse_and_close(self):
        self.assertIsNone(self.send())
        self.assertIsNone(self.send(args=['swipe',0,10,15999,99,1500]))
        self.spawn.assert_called_once()
        self.assertEqual(self.spawn.call_args.args[0], ['/mock/adb','-s','PICO001','shell','-T','sh'])
        peer = self.peers[0]
        self.assertEqual(len(peer.writes), 2)
        for line, cmd in zip(peer.writes, [b'input tap 2 3', b'input swipe 0 10 15999 99 1500']):
            self.assertTrue(line.startswith(cmd + b' --layerid 71 </dev/null; printf '))
            self.assertEqual(line.count(b'\n'), 1)
            self.assertTrue(line.endswith(b'"$?"\n'))
        self.assertNotEqual(peer.writes[0].split(b'printf')[1],peer.writes[1].split(b'printf')[1])
        self.pipe.close()
        self.pipe.close()
        peer.kill.assert_called_once()
        peer.stdin.close.assert_called_once()
        peer.stdout.close.assert_called_once()
        self.send()
        self.assertEqual(len(self.peers), 2)

    def test_new_device_replaces_session(self):
        self.send()
        self.send('PICO002')
        self.assertEqual(len(self.peers), 2)
        self.assertTrue(self.peers[0].exited)
        self.assertEqual(self.spawn.call_args.args[0][2], 'PICO002')

    def test_reject_bad_data_before_starting(self):
        for layer in (False,0,-1,'10',0.1,2**31):
            with self.assertRaises(OSError): self.send(layer=layer)
        for serial in ('','-s','x\ny','x;y','pip e',14,None):
            with self.assertRaises(OSError): self.send(serial=serial)
        for args in ([],{},['tap'],['tap',1,-1],['tap',0,16000],['tap','1',2],['tap',True,0],
                     ['tap',1,2,3],['tap',2.0,3],['tap',0,';id'],['tap\n',2,3],
                     ['swipe',0,0,0,0,79],['swipe',0,0,0,0,1501],['swipe',0,0,0,0,False],
                     ['shell','id'],['keyevent',2,3], ('tap',0,1)):
            with self.assertRaises(OSError): self.send(args=args)
        with self.assertRaises(OSError): m.InputPipe('adb')
        self.spawn.assert_not_called()

    def test_failure_never_retried(self):
        for transform in (lambda a:[a[:-2]+b'1\n'], lambda a:[b'Error: private-data'+a],
                          lambda a:[b'java.lang.Exception'+a],lambda a:[b'FAILURE'+a],
                          lambda a:[b'private-data',b''],lambda a:[b'A'*4096]*3,
                          lambda a:[b'\n__PICO_INPUT_wrong__:0\n',b''],lambda a:[a+b'x']):
            self.send()
            peer = self.peers[-1]
            before = self.spawn.call_count
            peer.respond = transform
            with self.assertRaises(OSError) as e: self.send()
            self.assertNotIn('private-data', str(e.exception))
            self.assertEqual(len(peer.writes), 2)
            self.assertEqual(self.spawn.call_count, before)
            self.assertTrue(peer.exited)

    def test_short_write_and_eof(self):
        for outcome in (None, 1, BrokenPipeError()):
            self.send()
            peer = self.peers[-1]
            peer.stdin.write.side_effect = [outcome]
            with self.assertRaises(OSError): self.send()
            self.assertEqual(peer.stdin.write.call_count, 2)
            self.assertTrue(peer.exited)

    def test_timeout_does_not_replay(self):
        self.select.side_effect = lambda *args: ([], [], [])
        with patch('inputpipe.time.monotonic', side_effect=[20.,20.1,24.]):
            with self.assertRaises(OSError): self.send()
        self.assertEqual(len(self.peers),1)
        self.assertEqual(len(self.peers[0].writes),1)
        self.assertTrue(self.peers[0].exited)

    def test_pause_before_write_never_reopens_or_sends(self):
        with self.assertRaises(OSError):
            self.pipe.send('PICO001',71,['tap',2,3],current=lambda:False)
        self.assertEqual(self.peers,[])
        check=iter([True,False])
        with self.assertRaises(OSError):
            self.pipe.send('PICO001',71,['tap',2,3],current=lambda:next(check))
        self.assertEqual(len(self.peers[0].writes),0)

    def test_cancel_during_ack_and_no_queued_touch(self):
        def cancel(*args):
            with self.assertRaises(OSError): self.send()
            self.pipe.close()
            return ([],[],[])
        self.select.side_effect = cancel
        with self.assertRaises(OSError): self.send()
        self.assertEqual(len(self.peers[0].writes),1)
        self.assertTrue(self.peers[0].exited)

    def test_dead_shell_is_not_restarted_in_same_send(self):
        self.send()
        self.peers[0].exited = True
        with self.assertRaises(OSError): self.send()
        self.assertEqual(len(self.peers),1)
        self.assertEqual(len(self.peers[0].writes),1)


if __name__=='__main__':
    unittest.main()
