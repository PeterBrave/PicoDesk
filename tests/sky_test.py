"""State transitions without launching or touching the real Skydive."""
import sys,time,unittest
from pathlib import Path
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
if __name__=='__main__':unittest.main()
