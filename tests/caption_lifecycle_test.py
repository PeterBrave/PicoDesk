"""Synthetic caption lifecycle. No services, real processes, screen or device."""
from contextlib import ExitStack
from io import BytesIO, StringIO
import os
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import server as api


class Lifecycle(unittest.TestCase):
    def setUp(self):
        scope=ExitStack()
        self.addCleanup(scope.close)
        self.t=1000.
        self.c=api.Captions()
        self.dev=Mock(mapping=True,lastmap=self.t,connected=True,cache={'awake':True},commandkey='test')
        self.dev.inspect.return_value=dict(online=True,awake=True,windows=[],apps=[])
        self.dev.apps={api.ORB:'demo'}
        scope.enter_context(patch.multiple(
            api,dev=self.dev,mouse=Mock(active=False),preview=Mock(),
            caps=self.c,launcher=Mock(png=None),sky=Mock(started=False),
            now=lambda:self.t,paused=False,generation=0,
            remote=dict(api.remote,lastMac=self.t,seen=self.t)))
        self.log=scope.enter_context(patch('sys.stderr',new_callable=StringIO))
        scope.enter_context(patch.object(Path,'is_file',return_value=True))
        self.thread_start=patch('threading.Thread.start')
        self.thread_start.start()
        scope.callback(self.thread_start.stop)
        scope.enter_context(patch('subprocess.run',side_effect=AssertionError('external action')))
        self.spawn=scope.enter_context(patch('subprocess.Popen',side_effect=self.create))

    def create(self,cmd,**kw):
        self.assertEqual(Path(cmd[0]).name,'SkydiveCapture')
        self.assertIn(cmd[1:],([],['--request']))
        p=Mock(stdout=BytesIO())
        p.poll.return_value=None
        return p

    def poll(self,valid=True,route='/view/orb'):
        h=object.__new__(api.Handler)
        h.server=SimpleNamespace(server_port=api.VIEW)
        h.path=route
        h.command='GET'
        h.headers={'Host':f'127.0.0.1:{api.VIEW}',
                   'X-View-Key':api.view_secret if valid else 'invalid'}
        h.reply=lambda body,status=200,kind=None,headers=None: (status,body)
        return h.route()

    def switch(self,value):
        api.perform(dict(op='captions',enabled=value))

    def reconnect(self):
        api.perform(dict(op='resume'))
        api.publish_status()
        self.poll()

    def exit(self,p,code):
        p.poll.return_value=code
        self.c.receive(p)

    def test_pause_resume(self):
        self.switch(True)
        old=self.c.job
        self.c.data=b'private-example'
        self.c.visibleReply=('text',b'private-example')
        api.perform(dict(op='pause'))
        old.terminate.assert_called_once()
        self.assertIsNone(self.c.visibleReply)
        self.assertIsNone(self.c.data)
        self.poll()
        self.assertEqual(self.spawn.call_count,1)
        self.reconnect()
        self.assertTrue(self.c.enabled,self.c.state)
        self.assertIsNot(self.c.job,old)
        self.assertEqual(len(self.spawn.call_args.args[0]),1)  # No --request
        self.reconnect()
        self.assertEqual(self.spawn.call_count,2)
        self.assertNotIn('private-example',self.log.getvalue())
        api.sky.command.assert_not_called()
        api.sky.voice.assert_not_called()

    def test_user_stop_persists(self):
        self.switch(True)
        self.switch(False)
        api.perform(dict(op='pause'))
        self.reconnect()
        self.t+=95
        api.expire_idle()
        self.reconnect()
        self.assertFalse(self.c.wanted)
        self.assertEqual(self.spawn.call_count,1)

    def test_timeout_requires_both_clients(self):
        self.switch(True)
        self.t+=91
        api.expire_idle()
        self.assertFalse(self.c.enabled)
        self.assertTrue(self.c.wanted)
        self.poll()
        self.assertEqual(self.spawn.call_count,1)
        status=api.publish_status()
        self.assertTrue(status['captionWanted'])
        self.assertFalse(status['captions'])
        with self.assertRaises(api.Problem):self.poll(False)
        self.assertEqual(self.spawn.call_count,1)
        self.poll(route='/view/native')
        self.assertEqual(self.spawn.call_count,2)
        self.assertTrue(self.c.enabled)

    def test_sleep_and_disconnect(self):
        self.switch(True)
        self.dev.cache['awake']=False
        self.dev.inspect.return_value['awake']=False
        self.assertFalse(api.publish_status()['captions'])
        self.poll()
        self.dev.connected=False
        self.dev.inspect.side_effect=api.Problem('USB')
        self.assertTrue(api.publish_status()['captionWanted'])
        self.poll()
        self.assertEqual(self.spawn.call_count,1)
        self.dev.connected=True
        self.dev.cache['awake']=True
        self.dev.inspect.return_value['awake']=True
        self.dev.inspect.side_effect=None
        self.reconnect()
        self.assertEqual(self.spawn.call_count,2)

    def test_cannot_resume_while_paused(self):
        self.switch(True)
        for _ in range(2):api.perform(dict(op='pause',source='escape'))
        api.publish_status()
        self.poll()
        self.assertFalse(self.c.enabled)
        self.assertIn('pause-esc',self.log.getvalue())
        api.perform(dict(op='resume'))
        self.poll()
        self.assertFalse(self.c.enabled)
        api.publish_status()
        self.poll()
        self.assertTrue(self.c.enabled)

    def test_old_reader_and_stale_status(self):
        self.switch(True)
        old=self.c.job
        def delayed():
            api.perform(dict(op='pause'))
            api.perform(dict(op='resume'))
            return dict(online=True,awake=True,apps=[],windows=[])
        self.dev.inspect.side_effect=delayed
        api.publish_status()
        self.poll()
        self.assertFalse(self.c.enabled)
        self.dev.inspect.side_effect=None
        self.reconnect()
        new=self.c.job
        self.assertIsNotNone(new)
        old.stdout=BytesIO(b'J 4\nlate')
        self.exit(old,77)
        self.assertIs(new,self.c.job)
        self.assertIsNone(self.c.data)
        self.assertTrue(self.c.enabled)

    def test_no_reprompt_when_permission_denied(self):
        self.c.arm()
        self.poll()
        self.exit(self.c.job,77)
        self.assertIn('权限',self.c.state)
        self.t+=30
        self.reconnect()
        self.assertFalse(self.c.wanted)
        self.assertEqual(self.spawn.call_count,1)
        self.switch(True)
        self.assertIn('--request',self.spawn.call_args.args[0])

    def test_retry_budget_and_manual_cancel(self):
        self.switch(True)
        for delay in (2,5,15):
            self.exit(self.c.job,1)
            self.t+=delay-.1
            self.reconnect()
            self.assertFalse(self.c.enabled)
            self.t+=.2
            self.reconnect()
            self.assertTrue(self.c.enabled)
        self.exit(self.c.job,1)
        self.t+=60
        self.reconnect()
        self.assertFalse(self.c.wanted)
        self.assertEqual(self.spawn.call_count,4)
        self.switch(True)
        self.exit(self.c.job,1)
        self.switch(False)
        self.t+=30
        self.reconnect()
        self.assertEqual(self.spawn.call_count,5)

    def test_missing_helper_does_not_break_feed(self):
        self.c.arm()
        self.spawn.side_effect=FileNotFoundError()
        status,body=self.poll()
        self.assertEqual(status,200)
        self.assertIn('缺少',body.decode())
        self.assertFalse(self.c.wanted)

    def test_reply_after_resume_and_clear(self):
        # Run the real packet reader and HTTP handler in memory. The only
        # producers are synthetic pipes and a deterministic OCR result.
        self.thread_start.stop()
        pipes=[]
        def helper(cmd,**kw):
            self.assertEqual(Path(cmd[0]).name,'SkydiveCapture')
            rd,wr=os.pipe()
            source=os.fdopen(rd,'rb')
            sink=os.fdopen(wr,'wb',buffering=0)
            pipes.append((source,sink))
            proc=Mock(stdout=source)
            proc.poll.return_value=None
            def terminate():
                proc.poll.return_value=-15
                sink.close()
            proc.terminate.side_effect=terminate
            return proc
        def until(fn):
            limit=time.monotonic()+2
            while not fn():
                if time.monotonic()>limit:self.fail('synthetic caption timeout')
                time.sleep(.005)
        self.spawn.side_effect=helper
        with patch.object(api.OrbOCR,'read',lambda _,jpg: b'first' if jpg.endswith(b'A') else b'second'):
            try:
                self.c.arm()
                self.poll()
                pipes[-1][1].write(b'J 3\n\xff\xd8A')
                until(lambda:self.poll()==(200,b'first'))
                api.perform(dict(op='pause'))
                self.assertNotEqual(self.poll()[1],b'first')
                self.reconnect()
                self.assertEqual(self.poll(),(204,b''))
                pipes[-1][1].write(b'J 3\n\xff\xd8B')
                until(lambda:self.poll()==(200,b'second'))
                pipes[-1][1].write(b'S 4\nidle')
                until(lambda:self.poll()==(204,b''))
                self.assertEqual(len(pipes),2)
                self.assertNotIn('second',self.log.getvalue())
            finally:
                self.switch(False)
                for source,sink in pipes:
                    sink.close()
                    until(lambda:source.closed)

    def test_start_disabled(self):
        self.poll()
        api.perform(dict(op='pause'))
        self.reconnect()
        self.spawn.assert_not_called()


if __name__=='__main__':unittest.main()
