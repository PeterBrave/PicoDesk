"""No capture or connection to the user's apps. Render four known lines in memory."""
import sys,time,threading,subprocess,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import server as m
class BubbleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'sample.jpg'
            sample=Path(folder)/'caption_sample'
            subprocess.run(['xcrun','swiftc',str(ROOT/'tests/caption_sample.swift'),'-o',str(sample)],check=True,timeout=120)
            subprocess.run([str(sample),str(path)],check=True,timeout=15)
            cls.dark=path.read_bytes()
    def setUp(self):
        self.c=m.Captions()
        self.gate=threading.Event()
        self.started=threading.Event()
    def tearDown(self):
        self.gate.set()
        with m.mutex:self.c.clear_reply()
    def wait(self,fn):
        until=time.monotonic()+4
        while time.monotonic()<until:
            with m.mutex:
                if fn():return
            time.sleep(.01)
        self.fail('timeout')
    def slow(self,jpg):
        self.started.set()
        self.gate.wait(3)
        return '迟到的识别'.encode()
    def test_timeout_clear_and_late_result(self):
        c=self.c
        with m.mutex:
            c.ocr=m.OrbOCR()
            c.ocr.read=self.slow
            self.assertEqual(c.orb_reply(self.dark,1),('idle',b''))
        self.assertTrue(self.started.wait(1))
        self.wait(lambda:bool(c.glyph.cache))
        with m.mutex:
            kind,page=c.orb_reply(self.dark,1.5)
            self.assertEqual(kind,'jpeg')
            self.assertNotEqual(page,self.dark)
            self.assertTrue(page.startswith(b'\xff\xd8'))
            c.clear_reply(warm=True)
            self.gate.set()
        self.wait(lambda:c.ocr.busy is None)
        with m.mutex:
            self.assertFalse(c.ocr.cache)
            self.assertFalse(c.glyph.cache)
            self.assertIsNone(c.visibleReply)
    def test_empty_or_bad_frame(self):
        c=self.c
        with m.mutex:
            c.ocr=m.OrbOCR()
            c.ocr.read=lambda _ : b''
            c.prepare(self.dark,1)
        self.wait(lambda:bool(c.glyph.cache and c.ocr.cache))
        with m.mutex:
            kind,page=c.orb_reply(self.dark,1.6)
            self.assertEqual(kind,'jpeg')
            self.assertNotEqual(page,self.dark)
            c.clear_reply(warm=True)
            self.assertEqual(c.orb_reply(b'bad',2),('idle',b''))
    def test_prefer_text(self):
        c=self.c
        with m.mutex:
            c.ocr=m.OrbOCR()
            c.ocr.read=lambda _ : '上方第一行\n向下堆叠'.encode()
            c.prepare(self.dark,1)
        self.wait(lambda:bool(c.ocr.cache))
        with m.mutex:
            self.assertEqual(c.orb_reply(self.dark,1.05),('text','上方第一行\n向下堆叠'.encode()))
    def test_never_reissue_raw_even_if_formatter_broken(self):
        c=self.c
        with m.mutex:
            c.ocr=m.OrbOCR()
            c.ocr.read=lambda _: b''
            c.glyph=m.OrbOCR('OrbGlyph')
            c.glyph.read=lambda j:j
            c.prepare(self.dark,1)
        self.wait(lambda:bool(c.glyph.cache and c.ocr.cache))
        with m.mutex:self.assertEqual(c.orb_reply(self.dark,2),('idle',b''))
if __name__=='__main__':unittest.main()
