# Isolated tests for the read-only USB caption channel. No device, Skydive or camera required.
import sys,threading,http.client,base64,json
from unittest.mock import patch
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import server as m
s=m.Server(('127.0.0.1',0),m.Handler)
m.VIEW=s.server_port
threading.Thread(target=s.serve_forever,daemon=True).start()
def view(kind,body=None,etag=None,valid=True,route='/view/orb',status=200,trusted=False):
 c=http.client.HTTPConnection('127.0.0.1',m.VIEW,timeout=3)
 h={'X-View-Key':m.view_secret if valid else '_','X-Orb-Mode':'full'}
 if trusted:h['X-Orb-Command']=m.dev.commandkey
 if etag:h['If-None-Match']=etag
 c.request('GET',route,headers=h)
 r=c.getresponse();data=r.read()
 assert r.status==status,(r.status,status)
 if kind:assert kind==r.getheader('X-Orb-Kind'),(kind,r.getheader('X-Orb-Kind'))
 if body is not None:assert data==body,(data,body)
 c.close()
 return r.getheader('ETag')
def check_pairing(*,trusted=True):
 c=http.client.HTTPConnection('127.0.0.1',m.VIEW,timeout=3)
 try:
  # The standalone Activity confirms pairing using the response headers, including on 204.
  c.request('GET','/view/orb',headers={'X-View-Key':m.view_secret,'X-Orb-Mode':'overlay',
      'X-Orb-Command':m.dev.commandkey if trusted else '0'*48})
  r=c.getresponse();r.read()
  assert r.status in (200,204)
  data=r.getheader('X-Orb-Session')
  if not trusted:
   assert data is None
   return
  return json.loads(base64.b64decode(data,validate=True))
 finally:c.close()
try:
 view(None,valid=False,status=403)
 view(None,route='/api/status',status=403)
 view('status','同步已暂停'.encode())
 assert check_pairing()['state']=='offline'
 m.dev.connected=True;m.dev.cache={'awake':True};m.remote['lastMac']=m.now();m.caps.enabled=True
 m.launcher.retry=m.now()+60
 view(None,route='/view/window',status=403)
 view(None,route='/view/window',status=204,trusted=True)
 m.launcher.png=b'test';m.launcher.etag='"probe"'
 tag=view(None,b'test',route='/view/window',trusted=True)
 view(None,b'',route='/view/window',trusted=True,etag=tag,status=304)
 m.launcher.stop()
 view(None,b'',route='/view/window',trusted=True,etag=tag,status=204)
 m.caps.state='等待 Skydive 在 Mac 上显示文字回复。'
 view('idle',b'',status=204)
 check_pairing(trusted=False)
 meta=check_pairing()
 assert meta['wanted'] is False and meta['state']!='offline'
 # No actual ADB processes or voice helpers are allowed here.
 m.dev.apps[m.ORB]='Orbit'
 with patch.object(m.dev,'forward'), patch.object(m.dev,'call',return_value='') as adb:
  m.dev.native_caption(m.view_secret,side='left')
  cmd=list(adb.call_args.args)
  assert 'local.picodesk.orb/.platform.LaunchActivity' in cmd
  for field,value in [('viewkey',m.view_secret),('commandkey',m.dev.commandkey),
                      ('presentation','pin'),('side','left'),('voice','no')]:
   assert cmd[cmd.index(field)+1]==value
  m.dev.voice=True;m.sky.voice(True)
  m.dev.native_caption(m.view_secret)
  cmd=list(adb.call_args.args)
  assert cmd[cmd.index('voice')+1]=='yes'
  assert check_pairing()['wanted'] is True
  m.dev.voice=False;m.sky.voice(False)
  assert check_pairing()['wanted'] is False
 print('PASS Android Orbit launcher intent, session headers, offline, rejected command key and opt-in voice')
 # This route test uses a synthetic formatter, never invokes Vision on a real screen.
 original=m.caps.orb_reply
 m.caps.orb_reply=lambda jpg,t:('text',b'formatted-'+jpg)
 m.caps.data=b'frame1';m.caps.last=m.now();m.caps.counter=1
 v=view('text',b'formatted-frame1')
 view('text',b'',etag=v,status=304)
 view(None,b'frame1',route='/view/native')
 assert m.now()-m.remote['orbFull']<2
 m.perform({'op':'note','text':'看看这个'})
 view('text','看看这个'.encode())
 m.remote['noteTime']-=5
 view('text','看看这个'.encode())
 m.caps.counter+=1;m.caps.data=b'frame2'
 view('text',b'formatted-frame2')
 m.remote['note']=''
 m.caps.orb_reply=original
 m.caps.data=None
 view('idle',b'',status=204)
 m.remote['lastMac']-=20
 view('status','同步已暂停'.encode())
 m.remote['lastMac']=m.now()
 view('idle',b'',status=204)
 m.perform({'op':'pause'})
 assert m.caps.visibleReply is None
 view('status','同步已暂停'.encode())
 print('PASS isolation, pairing, idle, ETag, legacy APK, notes, reply, hide with Mac, disconnect, pause')
finally:s.shutdown();s.server_close()
