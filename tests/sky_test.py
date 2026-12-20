"""State transitions without launching or touching the real Skydive."""
import sys,time,unittest
from pathlib import Path
from unittest.mock import Mock,patch
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
import sky
class Session(unittest.TestCase):
    def setUp(self):
        self.actions=[]
        def dispatch(op):
            self.actions.append(op)
            if op=='listen':self.observe(True,True)
            if op=='quit':self.observe(False,False)
            return 'requested'
        self.s=sky.Sky(dispatch)
        self.observe(False,False)
    def tearDown(self):self.s.shutdown()
    def observe(self,live,active):
        self.s.observe(dict(running=live,input=active,output=False))
    def cmd(self,s,who='voice'):self.s.command(s,who)
    def verify(self,state):
        for _ in range(70):
            if not self.s.changing:break
            time.sleep(.01)
        self.assertEqual(self.s.metadata()['state'],state)
    def test_independent(self):
        self.verify('off')
        self.observe(True,False);self.verify('idle')
        self.observe(True,True);self.verify('on')
        self.observe(True,None);self.verify('unknown')
        self.observe(False,True);self.verify('unknown')
        self.observe(True,True);self.s.observed-=10;self.verify('unknown')
        self.assertFalse(self.s.metadata()['listening'])
    def test_explicit_listening_is_authoritative(self):
        self.s.axTime=time.monotonic()
        self.s.ax={'pid':22,'trusted':True,'state':'on','title':'整理示例清单'}
        self.s.observe({'pid':22,'input':False,'running':True})
        self.verify('on')
        self.assertEqual(self.s.metadata()['task'],'整理示例清单')
        self.s.ax['title']='Weekly limit · 65% left'
        self.s.combine()
        self.assertEqual(self.s.metadata()['task'],'')
        self.s.ax['state']='muted';self.s.combine();self.verify('muted')
        self.s.axTime-=4;self.s.combine();self.verify('unknown')
    def test_double(self):
        self.cmd('confirm');self.cmd('start');self.verify('pending');self.cmd('confirm')
        self.s.earliest-=1;self.cmd('confirm','mac')
        self.assertFalse(self.actions)
        self.cmd('confirm');self.verify('on')
        self.cmd('start');self.cmd('confirm')
        self.assertEqual(self.actions,['listen'])
        self.cmd('stop');self.verify('off')
        self.cmd('stop');self.assertEqual(self.actions,['listen','quit'])
    def test_expire_disconnect(self):
        self.cmd('start');self.s.earliest-=1;self.s.pending-=20;self.cmd('confirm');self.verify('off')
        self.cmd('start');self.s.earliest-=1;self.s.cut();self.cmd('confirm')
        self.cmd('start','panel');self.s.earliest-=1;self.s.pause();self.cmd('confirm','panel')
        self.s.observed-=10;self.cmd('start');self.cmd('confirm');self.verify('unknown')
        self.assertFalse(self.actions)
    def test_pointer(self):
        self.s.point(b'jpeg',.1,.2,True);self.s.point(b'to ignore',.5,.5,False)
        self.assertEqual(self.s.target(self.s.metadata()['aim']),b'jpeg')
        self.s.pause();self.assertFalse(self.s.metadata().get('aim'))
    def test_pointer_remaining_and_clear(self):
        self.cmd('start','panel')
        with patch.object(sky,'now',return_value=self.s.observed) as clock:
            self.s.point(b'click',.2,.8,True)
            meta=self.s.metadata()
            self.assertEqual(meta['aimMs'],1000)
            clock.return_value+=.75
            self.assertEqual(self.s.metadata()['aimMs'],250)
            self.s.clear_aim()
            self.assertIsNone(self.s.target(meta['aim']))
            self.assertNotIn('aimMs',self.s.metadata())
            self.assertEqual(self.s.metadata()['pendingSource'],'panel')
            self.s.point(b'hover',.1,.1,False)
            self.assertEqual(self.s.metadata()['aimMs'],460)
            clock.return_value+=.5
            self.assertNotIn('aim',self.s.metadata())


class LocalCommands(unittest.TestCase):
    """Synthetic helper protocol only. No process, microphone or system bridge."""
    def setUp(self):
        self.t=100.
        self.execute=Mock()
        self.s=sky.Sky(self.execute)
        self.s.thread=Mock()
        clock=patch.object(sky,'now',side_effect=lambda:self.t)
        spawn=patch.object(sky.subprocess,'Popen',side_effect=lambda *a,**k:Mock(poll=Mock(return_value=None)))
        clock.start()
        self.spawn=spawn.start()
        self.addCleanup(clock.stop)
        self.addCleanup(spawn.stop)
        self.s.observe(dict(running=False,input=False))
        self.s.voice(True)

    def tearDown(self):
        self.s.shutdown()
        self.execute.assert_not_called()
        for call in self.s.thread.call_args_list:
            self.assertNotEqual(call.args[0],self.s.switch)

    def helper(self):
        self.assertFalse(self.s.receive(b''))
        self.assertIsNotNone(self.s.rec)
        return self.s.rec

    def run_lines(self,p,*lines):
        # Callables can simulate simultaneous packets or probes between responses.
        it=iter(lines)
        def read(size):
            line=next(it,b'')
            while callable(line):
                line()
                line=next(it,b'')
            return line
        p.stdout.readline.side_effect=read
        self.s.listen(p)

    def test_missing_model_and_locale_errors_require_manual_retry(self):
        for cause in ('NO_ZH_MODEL','LOCALE_LIMIT','LOCALE_UNAVAILABLE','PCM_FORMAT'):
            p=self.helper()
            p.poll.return_value=1
            self.assertFalse(self.s.receive(b'')) # helper exited before stdout was drained
            self.run_lines(p,b'error:'+cause.encode()+b'\n')
            meta=self.s.metadata()
            self.assertEqual((meta['voiceState'],meta['voiceError'],meta['voiceRetryMs']),('error',cause,0))
            self.assertTrue(meta['audioError'])
            self.assertFalse(meta['listening'])
            self.s.pause()
            self.s.voice(True)
            for _ in range(300):
                self.t+=1
                self.assertFalse(self.s.receive(b''))
            self.s.voice(False)
            self.assertFalse(self.s.metadata()['audioError'])
            self.s.voice(True)
        self.assertEqual(self.spawn.call_count,4)

    def test_repeated_crashes_even_after_ready_are_bounded(self):
        for delay in (5,20,60,0):
            p=self.helper()
            self.run_lines(p,b'ready\n',b'error:ANALYSIS\n')
            meta=self.s.metadata()
            self.assertEqual(meta['voiceRetryMs'],delay*1000)
            self.assertEqual(meta['voiceState'],'retry' if delay else 'error')
            for _ in range(delay or 300):
                self.assertFalse(self.s.receive(b''))
                self.t+=1
        self.assertEqual(self.spawn.call_count,4)
        self.assertFalse(self.s.receive(bytes(4800)))

    def test_ready_is_separate_from_mac_and_requires_fresh_audio(self):
        self.assertFalse(self.s.receive(bytes(4800)))
        self.spawn.assert_not_called()
        self.assertEqual(self.s.metadata()['voiceState'],'waiting')
        p=self.helper()
        self.assertEqual(self.s.metadata()['voiceState'],'starting')
        def audio():
            self.assertEqual(self.s.metadata()['voiceState'],'ready')
            self.assertTrue(self.s.receive(b''))
            self.assertTrue(self.s.receive(bytes(4800)))
            self.assertFalse(self.s.metadata()['listening'])
        def check():
            meta=self.s.metadata()
            self.assertTrue(meta['listening'])
            self.assertEqual((meta['voiceState'],meta['actual']),('listening','off'))
            self.assertEqual(meta['pendingSource'],'voice')
            self.t+=1.3
            self.assertFalse(self.s.metadata()['listening'])
        self.run_lines(p,b'ready\n',audio,b'level:0.05\n',b'start\n',check,b'confirm\n')
        self.assertFalse(self.s.metadata()['pendingSource'])
        self.s.observe(dict(running=True,input=True))
        self.s.voice(False)
        meta=self.s.metadata()
        self.assertEqual((meta['voiceState'],meta['actual']),('off','on'))

    def test_timeout_and_stale_helper_ignore_commands(self):
        p=self.helper()
        for _ in range(16):
            self.t+=1
            self.assertFalse(self.s.receive(b''))
            self.s._voice_health(self.t)
        self.assertEqual(self.s.metadata()['voiceError'],'START_TIMEOUT')
        self.t+=5
        current=self.helper()
        self.s.observe(dict(running=True,input=True))
        self.run_lines(p,b'ready\n',b'stop\n')
        self.assertIs(self.s.rec,current)
        self.run_lines(current,b'ready\n',b'stop\n',b'error:unexpected details\n')
        self.assertEqual(self.s.metadata()['voiceError'],'ANALYSIS')
        self.assertNotIn('unexpected',str(self.s.metadata()))

    def test_healthy_stream_clears_retry_budget(self):
        self.run_lines(self.helper(),b'')
        self.t+=5
        p=self.helper()
        def first():
            self.assertTrue(self.s.receive(bytes(4800)))
        def packet():
            self.t+=.15
            self.s.q.get_nowait()
            first()
        self.run_lines(p,b'ready\n',first,b'level:0.00\n',*([packet,b'level:0.01\n']*105))
        self.assertEqual(self.s.metadata()['voiceRetryMs'],5000)

    def test_fresh_recorder_preflight_drops_pending_confirmation(self):
        p=self.helper()
        def first():
            self.assertTrue(self.s.receive(bytes(4800)))
        def new_recorder():
            self.assertEqual(self.s.metadata()['pendingSource'],'voice')
            self.t+=.8
            self.assertFalse(self.s.receive(b''))
        self.run_lines(p,b'ready\n',first,b'level:0.05\n',b'start\n',new_recorder,b'confirm\n')
        meta=self.s.metadata()
        self.assertEqual(meta['pendingSource'],'')
        self.assertEqual(meta['voiceError'],'PCM_INPUT')
        self.assertEqual(meta['voiceRetryMs'],5000)

    def test_missing_helper_does_not_relaunch(self):
        self.spawn.side_effect=FileNotFoundError
        for _ in range(50):
            self.assertFalse(self.s.receive(b''))
            self.t+=1
        self.spawn.assert_called_once()
        self.assertEqual(self.s.metadata()['voiceError'],'NO_HELPER')

    def test_silence_or_backpressure_does_not_switch_skydive(self):
        p=self.helper()
        self.s.observe(dict(running=True,input=True))
        def flood():
            for _ in range(7):self.assertTrue(self.s.receive(bytes(4800)))
            self.assertFalse(self.s.receive(bytes(4800)))
        self.run_lines(p,b'ready\n',flood,b'stop\n')
        self.assertEqual(self.s.metadata()['voiceError'],'BACKPRESSURE')
        self.assertEqual(self.s.metadata()['actual'],'on')
if __name__=='__main__':unittest.main()
