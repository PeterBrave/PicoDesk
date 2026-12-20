"""PICO Desk. Local control and headset display use separate loopback ports."""
from http.server import ThreadingHTTPServer,BaseHTTPRequestHandler
from urllib.parse import urlsplit,parse_qs
from pathlib import Path
from collections import OrderedDict
from contextlib import contextmanager
from time import monotonic as now
import base64, struct, socket, re
import spatialmap
from usbvideo import USBVideo, PACKAGE as VIDEO_PACKAGE
video=USBVideo()
from sky import Sky
sky=Sky()
import os,sys,json,subprocess,threading,secrets,signal,time,webbrowser
from device import Device, Problem, point, ORB, LEGACY
from hashlib import sha256

ROOT=Path(__file__).resolve().parent
PORT=8787
VIEW=8788
secret=secrets.token_hex(24)
view_secret=secrets.token_hex(24)
from mouse import Mouse
mouse=Mouse()
dev=Device()
mutex=threading.RLock()
action_lock=threading.Lock()
input_timing=threading.local()
from preview import Preview
preview=Preview(dev)
frames=OrderedDict()
paused=False
generation=0
remote=dict(image=None,number=0,title='',focus='',seen=-100,stamp=-100,point=None,click=0,motion=0,note='',noteTime=0,top='',lastMac=0,watch=False,orbFull=-100,orbOverlay=-100,orbShared=-100,noteRevision=-1)
def fail(msg):raise Problem(msg,400)
def text_arg(data,limit):
    s=data.get('text')
    if not isinstance(s,str) or len(s)>limit:fail('文字格式或长度不符合要求。')
    return s

class OrbOCR:
    """One local Vision process, one pending image. Called only by the paired orb.
    The capture reader and HTTP threads never wait for Vision. Resetting the feed
    discards the worker and all cached text, including late answers.
    """
    def __init__(self,tool='OrbText'):
        self.tool=tool
        self.epoch=0
        self.wake=threading.Condition(mutex)
        self.closed=False
        self.proc=None
        self.pending=self.busy=None
        self.cache=OrderedDict()
        threading.Thread(target=self.run,daemon=True,name='orb-'+tool).start()

    def discard(self):
        # Per-bubble generations fence late Vision replies, even if the new
        # bubble has the same bytes. Keep the expensive Vision model warm.
        self.epoch+=1
        self.pending=None
        self.cache.clear()

    def get(self,jpg,t):
        key=(self.epoch,sha256(jpg).digest())
        if key in self.cache:
            self.pending=None
            return self.cache[key]
        if self.busy==key:
            self.pending=None
        elif not self.pending or self.pending[0]!=key:
            self.pending=(key,jpg)
            self.wake.notify()
        return None

    def close(self):
        self.closed=True
        self.pending=None
        self.cache.clear()
        self.wake.notify_all()
        if self.proc is not None:self.terminate(self.proc)

    @staticmethod
    def terminate(p):
        try:p.kill()
        except OSError:pass

    def dispose(self,p):
        self.terminate(p)
        try:p.wait(timeout=1)
        except subprocess.TimeoutExpired:pass
        for pipe in (p.stdin,p.stdout):
            try:pipe.close()
            except OSError:pass

    def read(self,jpg):
        p=self.proc
        cold=p is None
        if cold:
            p=subprocess.Popen([str(ROOT/self.tool)],stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL)
            with mutex:
                self.proc=p
                if self.closed:raise OSError('closed')
        # First-time macOS Vision model preparation can be much slower than inference.
        # Bound both pipe writes and reads if Vision stops replying.
        timer=threading.Timer(60 if cold else 5,self.terminate,args=(p,))
        timer.daemon=True
        timer.start()
        try:
            p.stdin.write(str(len(jpg)).encode()+b'\n')
            p.stdin.write(jpg)
            p.stdin.flush()
            line=p.stdout.readline(16)
            if not line.endswith(b'\n') or not line[:-1].isdigit():raise ValueError()
            n=int(line)
            if n>(12582912 if self.tool=='OrbGlyph' else 16384):raise ValueError()
            data=p.stdout.read(n)
            if len(data)!=n:raise EOFError()
            if self.tool=='OrbGlyph':
                return data if data.startswith(b'\xff\xd8') and data.endswith(b'\xff\xd9') else b''
            return data.decode('utf8').strip().encode('utf8')
        finally:
            timer.cancel()

    def run(self):
        try:
            while True:
                with self.wake:
                    self.wake.wait_for(lambda:self.closed or self.pending is not None)
                    if self.closed:return
                    key,jpg=self.pending
                    self.pending=None
                    self.busy=key
                try:
                    result=self.read(jpg)
                except (OSError,ValueError,EOFError,subprocess.SubprocessError):
                    result=b''
                    if self.proc is not None:
                        self.dispose(self.proc)
                        self.proc=None
                with mutex:
                    if self.closed:return
                    self.busy=None
                    if key[0]==self.epoch:
                        self.cache[key]=result
                        if len(self.cache)>5:self.cache.popitem(last=False)
                    del jpg,result
        finally:
            if self.proc is not None:self.dispose(self.proc)

class Launcher:
    """Only the current visible Skydive Launcher PNG. No desktop, audio or frame queue."""
    def __init__(self):
        self.job=None
        self.png=None
        self.etag=''
        self.retry=0
    def start(self):
        if self.job or now()<self.retry:return
        self.retry=now()+6
        try:
            p=subprocess.Popen([str(ROOT/'SkyWindow')],stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
        except OSError:return
        self.job=p
        threading.Thread(target=self.read,args=(p,),daemon=True,name='launcher').start()
    def stop(self):
        p=self.job;self.job=None;self.png=None;self.etag=''
        if p and p.poll() is None:
            try:p.terminate()
            except OSError:pass
    def read(self,p):
        try:
            while True:
                h=p.stdout.readline(32).split()
                if len(h)!=2:break
                tag,n=h[0],int(h[1])
                if tag==b'C' and n==0:png=None
                elif tag==b'P' and 8<n<=1500000:
                    png=p.stdout.read(n)
                    if len(png)!=n or not png.startswith(b'\x89PNG\r\n\x1a\n'):break
                else:break
                with mutex:
                    if self.job is not p:return
                    self.png=png
                    self.etag='"'+secrets.token_hex(10)+'"' if png else ''
                del png
        except (OSError,ValueError):pass
        finally:
            with mutex:
                if self.job is p:self.stop()
            try:p.wait(timeout=.8)
            except subprocess.TimeoutExpired:p.kill();p.wait()
            p.stdout.close()
launcher=Launcher()

class Captions:
    def __init__(self):
        self.enabled=False;self.job=None;self.data=None;self.counter=0;self.last=0;self.state='回复同步未开启'
        # wanted is the user's switch. enabled describes only the current helper.
        self.wanted=False
        self.failures=0
        self.retry_at=0
        self.ocr=None;self.glyph=None;self.visibleReply=None
        self.pendingAt=0
    def clear_reply(self,warm=False):
        self.data=None;self.visibleReply=None;self.pendingAt=0
        for name in ('ocr','glyph'):
            worker=getattr(self,name)
            if worker is None:continue
            if warm:worker.discard()
            else:
                worker.close()
                setattr(self,name,None)
    def prepare(self,jpg,t):
        if self.ocr is None:self.ocr=OrbOCR()
        if self.glyph is None:self.glyph=OrbOCR('OrbGlyph')
        text=self.ocr.get(jpg,t)
        if not text:self.glyph.get(jpg,t)
        if not self.pendingAt:self.pendingAt=t
        return text
    def orb_reply(self,jpg,t):
        # Never nest a scaled dark Mac screenshot in the light PICO card.
        # Text is authoritative. Raster fallback is typeset from the visible
        # strokes at the same reading size, never the unprocessed source.
        if not jpg.startswith(b'\xff\xd8'):return 'idle',b''
        text=self.prepare(jpg,t)
        if text:
            self.pendingAt=0
            self.visibleReply=('text',text)
            return self.visibleReply
        if text is None and t-self.pendingAt<.16:
            return self.visibleReply or ('idle',b'')
        page=self.glyph.get(jpg,t)
        if page and page!=jpg:
            self.visibleReply=('jpeg',page)
            return self.visibleReply
        if page is None and t-self.pendingAt<.65:
            return self.visibleReply or ('idle',b'')
        return 'idle',b''
    def event(self,reason,code=None):
        # Never record a title, a screenshot, a transcript or pairing values.
        age=round(now()-self.last,1) if self.last else None
        try:
            print(time.strftime('%H:%M:%S'), 'captions',reason,'wanted=',self.wanted,
                  'exit=',code,'last_frame_age_s=',age,file=sys.stderr,flush=True)
        except OSError:pass

    def suspend(self,reason):
        """Stop capture, the mirrored launcher and OCR without changing consent."""
        with mutex:
            p=self.job
            self.job=None   # Fence both late packets and the old reader's finally block.
            self.enabled=False
            launcher.stop()
            self.clear_reply()
            if self.wanted:self.state='回复同步已暂停，等待控制台和头显重新连接。'
            if p is not None:
                self.event(reason)
                if p.poll() is None:
                    try:p.terminate()
                    except OSError:pass
            self.last=0

    def stop(self,reason='manual-off'):
        with mutex:
            self.wanted=False
            self.failures=self.retry_at=0
            if self.job is None:self.event(reason)
            self.suspend(reason)
            self.state='回复同步未开启'

    def arm(self):
        with mutex:
            self.wanted=True
            self.failures=self.retry_at=0
            if not self.enabled:self.state='已开启回复同步，等待配对的字幕端。'

    def enable(self,ask=False):
        with mutex:
            self.arm()
            if not self.enabled:self._start(ask)

    def on_view(self,t):
        # Called under mutex only for a paired /view request, with a fresh Mac
        # heartbeat and an awake headset. No timer can restart capture on its own.
        if not self.wanted or self.enabled or paused or t<self.retry_at:return
        try:self._start(False)
        except Problem:pass  # Keep the caption channel and console available.

    def _start(self,ask):
        tool=ROOT/'SkydiveCapture'
        try:
            if not tool.is_file():raise FileNotFoundError()
            p=subprocess.Popen([str(tool)]+(['--request'] if ask else []),stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
        except OSError as exc:
            self.wanted=False
            self.state='缺少 Skydive 回复采集组件。' if isinstance(exc,FileNotFoundError) else 'Mac 无法运行回复采集组件。'
            self.event('launch-failed')
            raise Problem(self.state) from exc
        self.job=p
        self.enabled=True
        self.state='正在检测 Skydive 窗口…'
        self.event('manual-on' if ask else 'start')
        threading.Thread(target=self.receive,args=(p,),daemon=True).start()

    def receive(self,p):
        try:
            while True:
                h=p.stdout.readline(64).split()
                if len(h)!=2:break
                tag,size=h[0],int(h[1])
                if size<1 or size>12_000_000:break
                payload=p.stdout.read(size)
                if len(payload)!=size:break
                with mutex:
                    if self.job is not p:return
                    if tag==b'J':
                        if paused or not dev.connected or not (dev.cache or {}).get('awake') or now()-remote['lastMac']>=10:
                            self.clear_reply()
                            continue
                        self.failures=self.retry_at=0
                        if self.data!=payload:self.counter+=1
                        self.data=payload;self.last=now();self.state='正在同步 Skydive 窗口'
                        if self.last-remote['seen']<3:
                            self.prepare(payload,self.last)
                    else:
                        self.state=payload.decode('utf8','ignore')[:200];self.data=None
                        self.clear_reply(warm=self.state.startswith('等待 Skydive 在 Mac 上显示文字回复'))
        except (OSError,ValueError):
            pass
        finally:
            if p.poll() is None:
                try:p.wait(timeout=.2)
                except subprocess.TimeoutExpired:
                    try:p.terminate()
                    except OSError:pass
            p.stdout.close()
            with mutex:
                if self.job is not p:return
                self.job=None;self.enabled=False;self.clear_reply();launcher.stop()
                code=p.poll()
                self.event('helper-exit',code)
                self.last=0
                delays=(2,5,15)
                if code==77:
                    self.wanted=False
                    self.state='缺少屏幕录制权限，授权后请重新开启回复同步。'
                elif self.wanted and self.failures<len(delays):
                    delay=delays[self.failures]
                    self.retry_at=now()+delay
                    self.failures+=1
                    self.state=f'采集已停止，保持连接将在 {delay} 秒后重试。'
                else:
                    self.wanted=False
                    self.state='回复采集已停止，请手动重新开启。'
caps=Captions()

def clear_feed():
    sky.clear_aim()
    remote['lastTap']=None
    frames.clear()
    remote.update(image=None,point=None,focus='',title='',stamp=0)
def publish_status():
    with mutex:
        if paused:
            return dict(online=False,awake=False,paused=True,windows=[],apps=[],message='控制已暂停')
        stamp=generation
    try:
        d=dev.inspect()
        out=dict(d,windows=[{k:w[k] for k in ('id','w','h','pkg','name','focused')} for w in d['windows']])
    except Problem as e:
        out=dict(online=False,awake=False,apps=[],windows=[],message=str(e))
    out['videoPointing']=spatialmap.available
    out['videoInstalled']=bool(out['online'] and VIDEO_PACKAGE in dev.apps)
    out['mouseReady']=False
    out['nativeInstalled']=bool(out['online'] and dev.caption_package())
    out['orbInstalled']=bool(out['online'] and ORB in dev.apps)
    out['captureInstalled']=(ROOT/'SkydiveCapture').is_file()
    out['skyControl']=sky.started
    out['commandHelper']=(ROOT/'VoiceCommands').is_file()
    if out['awake'] and not paused:
        try:out['mouseReady']=mouse.connect(dev)
        except Problem:pass
    elif mouse.active:mouse.close()
    with mutex:
        if stamp!=generation or paused:
            return dict(online=False,awake=False,paused=paused,windows=[],apps=[],message='控制状态已变化')
        remote['lastMac']=now()
        if not out['awake']:
            video.stop();clear_feed();preview.reset();caps.suspend('headset-offline');sky.pause()
        out['orbMode']=next((mode for mode in ('full','overlay','shared')
                             if now()-remote['orb'+mode.title()]<1.6),'')
        if not any(str(v['id'])==remote['focus'] and v['focused'] for v in out['windows']):
            sky.clear_aim()
        out['skydive']=sky.metadata()
        sent=remote.get('output') if now()-remote['seen']<3 and caps.enabled else ''
        out['captionOutput']={'text':'已发送文字','jpeg':'已发送字形','idle':'暂无可见回复'}.get(sent,'')
        out['castAvailable']=True
        out.update(captions=caps.enabled,captionWanted=caps.wanted,captionStatus=caps.state,viewConnected=now()-remote['seen']<3,paused=paused)
        return out

def get_frame(target,after='',current=None):
    with mutex:
        if paused:raise Problem('控制已暂停。')
        stamp=generation
    # The regular status poll refreshes expensive window data independently.
    # The input path always validates the live target, never this snapshot.
    d=dev.cache
    if not dev.connected or not d or now()-dev.checked>2.8:d=dev.inspect()
    if not d['awake']:raise Problem('请戴上头显并唤醒屏幕。')
    w=next((u for u in d['windows'] if str(u['id'])==target),None)
    if target!='fov' and not w:raise Problem('窗口已经切换，正在刷新列表。')
    shot=preview.get(w,after)
    with mutex:
        t=now()
        if paused or generation!=stamp or (current and not current()) or not preview._usable(w):raise Problem('画面已过期。')
        if target!=remote['focus']:clear_feed()
        if shot.end>=remote['stamp']:
            remote.update(title=w['name'] if w else '空间视野',focus=target,top=w['pkg'] if w else '',stamp=shot.end,lastMac=t)
        frames[shot.fid]=(shot.start,shot.window)
        while frames and (len(frames)>160 or t-next(iter(frames.values()))[0]>3.2):frames.popitem(last=False)
        return shot.jpeg,{'X-Frame-Id':shot.fid,'X-Capture-Ms':str(round((shot.end-shot.start)*1000)),
                         'X-Ready-Ms':str(round((t-shot.end)*1000)),'X-Frame-Start':str(round(shot.start*1000,2))}
def check_frame(data):
    tok=data.get('frame')
    if type(tok)!=str or tok not in frames or now()-frames[tok][0]>3.2:
        raise Problem('画面已过期，请等待最新画面再点击。')
    return frames[tok][1]
@contextmanager
def dispatch_slot(touching):
    if not action_lock.acquire(timeout=.24 if touching else 5):
        raise Problem('前一个操作尚未完成，未重复发送。')
    try:yield
    finally:action_lock.release()

def video_touch(meta,jpeg):
    """Single-use touch on a recent image. Never forward video coordinates directly."""
    if not spatialmap.available:raise Problem('请安装本地点按组件后重启控制台。')
    if type(meta)!=dict:fail('请重新选择点位')
    owner=meta.get('session')
    fid=meta.get('frame')
    event=meta.get('event')
    layer=meta.get('layer')
    action=meta.get('action')
    if (any(not isinstance(x,str) or not re.fullmatch('[0-9a-f]{32}',x) for x in (owner,event))
        or not isinstance(fid,str) or not re.fullmatch('[1-9][0-9]{0,14}',fid)
        or type(layer)!=int or layer<1 or action not in ('tap','swipe')):
        fail('无效的画面点按参数')
    points=[(point(meta,'x'),point(meta,'y'))]
    if action=='swipe':points.append((point(meta,'x2'),point(meta,'y2')))
    ms=meta.get('ms',160)
    if type(ms)!=int or not 80<=ms<=1200:fail('滑动时间无效')
    if not isinstance(jpeg,bytes) or not 16<=len(jpeg)<=1800000:fail('视频帧无效')
    start=now()
    def selected(d):
        if not d or not d.get('awake'):raise Problem('请先唤醒头显。')
        focused=[w for w in d['windows'] if w['focused']]
        if len(focused)!=1 or focused[0]['id']!=layer:
            raise Problem('焦点已切换，请在头显中激活要操作的窗口。')
        w=focused[0]
        if w['pkg'] in (ORB,LEGACY,VIDEO_PACKAGE,'com.picoxr.systemui','com.android.systemui',
                         'com.android.permissioncontroller','com.google.android.permissioncontroller'):
            raise Problem('共享授权、系统浮层与随行不能用视频点按。')
        return w
    with mutex:
        if paused or not dev.connected or not video.fresh(owner,fid):raise Problem('视频帧已过期，请重新点按。')
        session=video.active
        if not session or session.owner!=owner:raise Problem('共享会话已结束。')
        stamp=generation
        serial=dev.serial
        if now()-dev.checked>3:raise Problem('正在更新设备状态，请稍后点按。')
        ref=selected(dev.cache)
        with video.cv:
            if event in session.actions:raise Problem('该操作已处理，未重发。')
            session.actions.append(event)
    def live():
        return (not paused and generation==stamp and dev.connected and dev.serial==serial
                and video.active is session and video.fresh(owner,fid)
                and now()-start<1.05)
    def check():
        if not live():raise Problem('画面或连接已变化，未发送操作。')
    def same(w):
        if w['sig']!=ref['sig']:raise Problem('窗口已变化，请重新选择点位。')
    # No video I/O, image processing or device calls under the global mutex.
    with dispatch_slot(True),preview.input_priority():
        check()
        w=selected(dev.validate_target())
        same(w)
        check()
        seen=now()
        reference=dev.screen(w)
        captured=now()
        check()
        try:
            mapped=spatialmap.locate(reference,jpeg,points)
        except spatialmap.Unmatched as exc:
            raise Problem(str(exc)+'，未发送操作。') from None
        aligned=now()
        check()
        same(selected(dev.validate_target()))
        check()
        if len(mapped)!=len(points):fail('映射结果无效')
        data=dict(op=action,x=mapped[0][0],y=mapped[0][1])
        if action=='swipe':
            data.update(x2=mapped[1][0],y2=mapped[1][1],ms=ms)
        for k in ('x','y','x2','y2'):
            if k in data:point(data,k)
        with mutex:
            same(selected(dev.cache))
            check()
        sent=now()
        dev.touch(data,w,current=live)
        ack=now()
        with mutex:
            if not paused and generation==stamp and video.active is session:
                sky.indicate(('点按' if action=='tap' else '滑动')+' · '+w['name'])
        dev.last=0
        return dict(ok=True,ackMs=round(ack*1000,2),gestureMs=ms if action=='swipe' else 0,
                    validationMs=round(1000*((seen-start)+(sent-aligned)),1),
                    matchMs=round(1000*(aligned-captured),1),referenceMs=round(1000*(captured-seen),1),
                    adbMs=round(1000*(ack-sent),1))

def perform(data):
    global paused,generation
    if type(data)!=dict:fail('请求无效')
    op=data.get('op')
    if type(op)!=str:fail('请选择操作')
    with mutex:
        if op=='pause':
            if paused:return '已暂停。'
            paused=True;generation+=1;video.stop();clear_feed();preview.reset();sky.pause()
            remote['lastMac']=-100
            caps.suspend('pause-esc' if data.get('source')=='escape' else 'pause')
            mouse.close();dev.close_channels();remote['note']=''
            return '已停止同步和控制。'
        if op=='resume':
            if paused:
                paused=False;generation+=1;dev.last=0
                if caps.wanted:caps.event('resume-waiting-for-pair')
            return '已恢复控制。'
        if paused:raise Problem('已暂停。')
        stamp=generation
        if op=='videoStop':
            owner=data.get('session')
            if not isinstance(owner,str):fail('缺少视频会话')
            video.stop(owner=owner)
            return ''
        if video.active and op in ('castFrame','tap','swipe','launch','text','key','aim'):
            raise Problem('请先停止共享，再操作应用窗口。')
        if op=='castFrame':
            if remote['focus']!='fov' or not dev.connected or not (dev.cache or {}).get('awake') or now()-dev.checked>3:
                raise Problem('请先返回 USB 视野。')
            remote['stamp']=now()
            return ''
        if op in ('mouse','mouseClick','mouseWheel'):
            if video.active or 'videoSession' in data:
                if (not dev.connected or not (dev.cache or {}).get('awake') or now()-dev.checked>3
                        or not video.fresh(data.get('videoSession'),data.get('videoFrame'))):
                    raise Problem('共享画面已变化，未发送鼠标操作。')
            elif remote['focus']!='fov' or now()-remote['stamp']>1.8 or not dev.connected:raise Problem('请等待新的头显视野。')
            z=mouse.handle(data)
            if op=='mouseClick':sky.indicate('已点按 · PICO 系统指针')
            return z
        if op=='power':
            choice=data.get('choice')
            if choice not in ('start','confirm','stop','status'):fail('无效开关')
            if choice in ('start','confirm') and (not dev.connected or not (dev.cache or {}).get('awake')):raise Problem('请先戴上头显。')
            return sky.command(choice,'mac')
        if op=='clearAim':
            sky.clear_aim()
            return ''
        if op=='aim':
            w=check_frame(data)
            if (not w or w['pkg'] in (ORB,LEGACY,VIDEO_PACKAGE) or remote['focus']!=str(w['id'])
                    or not preview._usable(w) or now()-dev.checked>2.8
                    or not any(v['focused'] and v['sig']==w['sig'] for v in dev.cache['windows'])):fail('请使用有效窗口画面。')
            if not isinstance(data.get('jpeg'),str) or type(data.get('click'))!=bool:fail('缺少目标')
            at=(data['frame'],point(data,'x'),point(data,'y'))
            if data['click'] and (at!=remote.get('lastTap') or now()-remote['click']>1):fail('点按未确认')
            jpg=base64.b64decode(data['jpeg'],validate=True)
            if not (jpg.startswith(b'\xff\xd8') and jpg.endswith(b'\xff\xd9') and len(jpg)<=85000):fail('图片无效')
            if data['click']:remote['lastTap']=None
            sky.point(jpg,at[1],at[2],data['click'])
            return ''
        if op=='note':
            remote['note']=text_arg(data,1000);remote['noteTime']=now();remote['noteRevision']=caps.counter
            return '已送到原生字幕' if now()-remote['seen']<3 else '留言已就绪，请打开原生字幕。'
        if op=='captions':
            if data.get('enabled') is True:caps.enable(True)
            else:caps.stop()
            return caps.state
    queued=now()
    touching=op in ('swipe','tap')
    with dispatch_slot(touching),preview.input_priority(touching):
        if video.active and op in ('tap','swipe','launch','text','key'):raise Problem('请先停止共享，再操作应用窗口。')
        if paused or generation!=stamp:raise Problem('操作取消。')
        checked_at=now()
        if touching and checked_at-queued>.30:raise Problem('前一个操作尚未完成，未重复发送。')
        d=dev.validate_target() if touching else dev.inspect(force=True)
        validated=now()
        if not d['awake'] and op!='companion' and not (op=='key' and data.get('key')=='WAKEUP'):
            raise Problem('请先唤醒 PICO。')
        if paused or generation!=stamp:raise Problem('操作取消。')
        if op=='videoStart':
            with mutex:
                if paused or generation!=stamp:raise Problem('操作取消。')
                if VIDEO_PACKAGE not in dev.apps:raise Problem('请先安装 USB 视频组件。')
                session=video.reserve(data.get('session'))
                ticket=session.ticket
                clear_feed()
            try:
                dev.forward()
                if paused or generation!=stamp or video.active is not session:raise Problem('操作取消。')
                result=dev.call('shell','am','start','-n',VIDEO_PACKAGE+'/.ProjectionActivity',
                                '--es','ticket',ticket,timeout=6)
                if 'Error:' in result or 'Exception' in result:raise Problem('无法请求屏幕共享。')
                return '请在头显中选择共享内容。'
            except Exception:
                video.stop(session)
                raise
        if op in ('tap','swipe'):
            with mutex:
                if paused or generation!=stamp:raise Problem('操作取消。')
                w=check_frame(data)
                if not w:raise Problem('空间视野供观察，请先选择应用窗口。')
                actual=next((v for v in d['windows'] if v['id']==w['id']),None)
                if not actual or actual['sig']!=w['sig']:raise Problem('目标窗口已变化，请等待新画面。')
                x,y=point(data,'x'),point(data,'y')
                if op=='swipe':x,y=point(data,'x2'),point(data,'y2')
                if not actual['focused']:
                    raise Problem('请先在头显激活该窗口，或从「启动应用」打开它，再点按。')
            dispatched=now()
            dev.touch(data,w,current=lambda:not paused and stamp==generation and dev.connected)
            returned=now()
            input_timing.reply=dict(ackMs=round(returned*1000,2),
                queueMs=round((checked_at-queued)*1000,1),
                gestureMs=max(80,min(1500,data.get('ms',360))) if op=='swipe' else 0,
                gateMs=round((dispatched-validated)*1000,1),
                validationMs=round((validated-checked_at)*1000,1),
                adbMs=round((returned-dispatched)*1000,1))
            with mutex:
                if not paused and stamp==generation:
                    if op=='tap':remote.update(lastTap=(data['frame'],x,y),click=now())
                    sky.indicate(('点按' if op=='tap' else '滑动')+' · '+w['name'])
            dev.last=0
            return ''
        if op=='key':
            k=data.get('key')
            if not isinstance(k,str):fail('按键无效')
            dev.key(k);dev.last=0
            return '按键已发送'
        if op=='launch':
            pkg=data.get('pkg')
            if type(pkg)!=str:fail('应用无效')
            if pkg in (ORB,LEGACY):dev.native_caption(view_secret,pkg)
            else:
                dev.launch(pkg)
                sky.indicate('打开 · '+next((a['name'] for a in d['apps'] if a['pkg']==pkg),pkg))
            return '已请求打开应用'
        if op=='text':
            if not any(w['focused'] for w in d['windows']):raise Problem('请先点选目标输入框。')
            dev.type_text(text_arg(data,500));return '已发送到头显的当前输入框。'
        if op=='commands':
            flag=data.get('enabled')
            if type(flag)!=bool or ORB not in dev.apps:fail('缺少语音组件')
            dev.voice=flag;sky.voice(flag)
            dev.native_caption(view_secret,ORB)
            return '请在 PICO 确认麦克风授权。语音口令只在本机识别。' if flag else '本地口令已关闭，不会退出 Skydive。'
        if op=='companion':
            side=data.get('side','right');mode=data.get('mode','pin')
            if side not in ('left','right') or mode not in ('pin','window','stop'):fail('请选择字幕位置。')
            if mode=='stop':
                if ORB in dev.apps:
                    dev.voice=False;sky.voice(False);dev.call('shell','am','force-stop',ORB)
                else:raise Problem('尚未安装 Orbit 随行。')
                return '已关闭悬浮球。'
            dev.native_caption(view_secret,mode=mode,side=side)
            if ORB not in dev.apps:return '请在头显里选择原生面板。'
            return '已请求显示系统悬浮字幕。' if mode=='pin' else '已打开可拖动的多任务窗口。'
        fail('未知操作')

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def reply(self,content,status=200,kind='application/json; charset=utf-8',headers=None):
        if not isinstance(content,bytes):content=json.dumps(content,ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header('Content-Type',kind)
        self.send_header('Cache-Control','no-store')
        self.send_header('Content-Length',str(len(content)))
        self.send_header('Content-Security-Policy',"default-src 'none'; media-src 'self' blob:; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.send_header('Cross-Origin-Resource-Policy','same-origin')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('X-Content-Type-Options','nosniff')
        for k,v in (headers or {}).items():self.send_header(k,v)
        self.end_headers()
        self.wfile.write(content)
    def begin_stream(self):
        self.close_connection=True
        self.connection.settimeout(1.5)
        self.connection.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
        self.send_response(200)
        self.send_header('Content-Type','application/octet-stream')
        self.send_header('Cache-Control','no-store, no-transform')
        self.send_header('Connection','close')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Cross-Origin-Resource-Policy','same-origin')
        self.end_headers()

    def frames(self,target,after):
        import select
        def current():
            # Requests have no body. EOF means an aborted or superseded stream.
            return not select.select([self.connection],[],[],0)[0]
        # HTTP/1.0 close-delimited stream. Each packet is header length, body
        # length, UTF-8 metadata and one independent JPEG. The worker pool holds
        # one latest image per surface; slow clients never accumulate a backlog.
        epoch=generation
        first=True
        try:
            while not paused and epoch==generation and current():
                jpg,headers=get_frame(target,after,current)
                if paused or epoch!=generation:break
                if first:self.begin_stream();first=False
                after=headers['X-Frame-Id']
                meta=json.dumps(headers,separators=(',',':')).encode()
                self.wfile.write(struct.pack('>II',len(meta),len(jpg))+meta+jpg)
        except Problem:
            if first and current():raise
        except OSError:pass

    def route(self):
        port=self.server.server_port
        view=port==VIEW
        host=self.headers.get('Host','')
        if host not in (f'localhost:{port}',f'127.0.0.1:{port}') or self.headers.get('Origin') not in (None,'http://'+host):
            raise Problem('只接受本机同源请求',403)
        u=urlsplit(self.path)
        path=u.path
        if view:
            if path=='/view/video':
                if paused or not dev.connected or now()-remote['lastMac']>=10:raise Problem('视频已断开',409)
                return video.publish(self)
            if self.headers.get('X-View-Key')!=view_secret:raise Problem('配对无效',403)
            trusted=secrets.compare_digest(self.headers.get('X-Orb-Command','').encode('utf8'),dev.commandkey.encode())
            if path in ('/view/mic','/view/power','/view/aim','/view/window'):
                if not trusted:raise Problem('需要新的控制配对',403)
                with mutex:
                    live=not paused and dev.connected and now()-remote['lastMac']<10 and (dev.cache or {}).get('awake',False)
                if not live:raise Problem('未唤醒或已暂停',409)
                if path=='/view/window' and self.command=='GET':
                    with mutex:
                        if caps.enabled and not paused:
                            launcher.start()
                            png,tag=launcher.png,launcher.etag
                        else:png,tag=None,''
                    if not png:return self.reply(b'',204)
                    if self.headers.get('If-None-Match')==tag:return self.reply(b'',304,headers={'ETag':tag})
                    return self.reply(png,200,'image/png',{'ETag':tag})
                if path=='/view/aim' and self.command=='GET':
                    jpg=sky.target(int(parse_qs(u.query).get('id',['0'])[0]))
                    return self.reply(jpg or b'',200 if jpg else 204,'image/jpeg')
                if self.command!='POST' or self.headers.get('Transfer-Encoding'):raise Problem('请求无效',403)
                n=int(self.headers.get('Content-Length','-1'))
                self.connection.settimeout(1)
                if path=='/view/mic' and n in (0,4800) and self.headers.get_content_type()=='application/octet-stream':
                    body=self.rfile.read(n)
                    if len(body)!=n:raise Problem('输入无效',400)
                    with mutex:
                        if paused or not dev.voice or not sky.receive(body):return self.reply(b'',409)
                    return self.reply(b'',204)
                if path=='/view/power' and 0<n<16:
                    choice=self.rfile.read(n).decode('ascii')
                    if choice not in ('start','confirm','stop'):raise Problem('口令无效',400)
                    with mutex:
                        if not paused:sky.command(choice,'panel')
                    return self.reply(b'',204)
                raise Problem('无效请求',400)
            if self.command!='GET' or path not in ('/view/native','/view/message','/view/orb'):
                raise Problem('该端口只供已配对的原生字幕使用。',403)
            with mutex:
                t=now();remote['seen']=t
                active=not paused and dev.connected and t-remote['lastMac']<10 and (dev.cache or {}).get('awake',False)
                if active:caps.on_view(t)
                jpeg=caps.data if active and t-caps.last<2.2 else None
                text=remote['note'] if active and t-remote['noteTime']<120 else ''
                if path=='/view/orb':
                    mode=self.headers.get('X-Orb-Mode')
                    if trusted:sky.mic=self.headers.get('X-Orb-Mic','off')[:16]
                    remote[{'full':'orbFull','overlay':'orbOverlay'}.get(mode,'orbShared')]=t
                    image=jpeg
                    if not image and caps.data:caps.clear_reply()
                    if not active:
                        caps.clear_reply()
                        kind,payload='status','同步已暂停'.encode()
                    elif text and (caps.counter==remote['noteRevision'] or t-remote['noteTime']<3):
                        kind,payload='text',text.encode()
                    elif sky.started and sky.actual()=='off':kind,payload='idle',b''
                    elif image:kind,payload=caps.orb_reply(image,t)
                    elif not caps.enabled or '权限' in caps.state or '无法' in caps.state:
                        kind,payload='status',caps.state.encode()
                    else:kind,payload='idle',b''
                if not active:text='同步已暂停'
                elif not text and not jpeg:text=caps.state
            if path=='/view/orb':
                with mutex:
                    remote['output']=kind if active and not text else ''
                etag='"'+sha256(kind.encode()+payload).hexdigest()[:24]+'"'
                headers={'X-Orb-Kind':kind,'ETag':etag}
                if trusted:
                    meta=sky.metadata() if active else {'state':'offline','hint':'同步已暂停，无法确认聆听状态'}
                    # The mirrored launcher already draws its native task. Never
                    # convert a local click or a stale task into a new caption.
                    if launcher.png or meta.get('task')!=sky.task:meta['task']=''
                    headers['X-Orb-Session']=base64.b64encode(json.dumps(meta,ensure_ascii=False,separators=(',',':')).encode()).decode()
                if self.headers.get('If-None-Match')==etag:return self.reply(b'',304,headers=headers)
                return self.reply(payload,200 if payload else 204,'image/jpeg' if kind=='jpeg' else 'text/plain; charset=utf-8',headers)
            if path=='/view/native':
                return self.reply(jpeg or b'',200 if jpeg else 204,'image/jpeg')
            return self.reply(text.encode(),kind='text/plain; charset=utf-8')
        if self.command=='GET' and path in ('/','/index.html','/control'):
            html=(ROOT/'index.html').read_text().replace('/*CAST_MODULE*/',(ROOT/'cast.js').read_text())
            for name in ('orbvideo','fastview','pointer'):
                html=html.replace('/*'+name.upper()+'_MODULE*/',(ROOT/(name+'.js')).read_text())
            return self.reply(html.replace('__TOKEN__',secret).encode(),kind='text/html; charset=utf-8')
        if path=='/favicon.ico':return self.reply(b'',204)
        if self.headers.get('Sec-Fetch-Site','same-origin') not in ('same-origin','none'):raise Problem('跨站请求已拒绝',403)
        if self.headers.get('X-Pico-Token')!=secret:raise Problem('会话已变化，请刷新控制台。',403)
        if self.command=='GET':
            if path=='/api/status':return self.reply(publish_status())
            if path=='/api/video':return video.watch(self)
            if path=='/api/stream':
                q=parse_qs(u.query)
                return self.frames(q.get('id',[''])[0],q.get('after',[''])[0])
            if path=='/api/frame':
                q=parse_qs(u.query)
                jpg,h=get_frame(q.get('id',[''])[0],q.get('after',[''])[0])
                return self.reply(jpg,kind='image/jpeg',headers=h)
        if self.command=='POST' and path=='/api/video/touch':
            n=int(self.headers.get('Content-Length',0))
            raw=self.headers.get('X-Pico-Point','')
            if (not 16<=n<=1800000 or len(raw)>700 or self.headers.get('Transfer-Encoding')
                    or self.headers.get_content_type()!='image/jpeg'):fail('点按画面格式无效。')
            self.connection.settimeout(2)
            buf=self.rfile.read(n)
            if len(buf)!=n:fail('点按画面不完整。')
            return self.reply(video_touch(json.loads(raw),buf))
        if self.command=='POST' and path=='/api/action':
            n=int(self.headers.get('Content-Length',0))
            if not (0<n<=120000) or self.headers.get_content_type()!='application/json':fail('格式无效。')
            data=json.loads(self.rfile.read(n))
            input_timing.reply={}
            result=perform(data)
            payload=dict(ok=True,message=result)
            if data.get('op') in ('tap','swipe','mouseClick','key','launch'):
                payload.update(input_timing.reply or dict(ackMs=round(now()*1000,2)))
            return self.reply(payload)
        raise Problem('未找到页面',404)
    def do_GET(self):
        try:self.route()
        except Problem as e:self.reply({'error':str(e)},e.code)
        except (ConnectionError,TimeoutError):pass
        except (ValueError,TypeError,RecursionError):self.reply({'error':'数据格式错误。'},400)
        except Exception as e:
            print('error:',type(e).__name__,file=sys.stderr,flush=True)
            self.reply({'error':'服务暂不可用，请重试。'},500)
    do_POST=do_GET
class Server(ThreadingHTTPServer):
    request_queue_size=32
    def handle_error(self,*args):pass

def expire_idle():
    with mutex:
        video.expire(not paused and dev.connected and now()-remote['lastMac']<10)
        if now()-remote['lastMac']>10:
            caps.clear_reply();launcher.stop()
            sky.pause()
        if now()-remote['lastMac']>90:
            clear_feed()
            if caps.enabled:caps.suspend('heartbeat-timeout')
        if now()-remote['lastMac']>12 and mouse.active:mouse.close()
        if now()-remote['seen']>4:
            launcher.stop()
            if dev.mapping and dev.caption_package() and now()-dev.lastmap>3:
                # Recheck sooner after a lost reverse mapping without launching any UI.
                dev.lastmap=0
        if now()-remote['noteTime']>120:remote['note']=''

def main():
    try:
        control=Server(('127.0.0.1',PORT),Handler)
        display=Server(('127.0.0.1',VIEW),Handler)
    except OSError:sys.exit('本机端口 8787 或 8788 已占用。请检查是否已启动控制台。')
    stop=threading.Event()
    signal.signal(signal.SIGINT,lambda *_:stop.set())
    signal.signal(signal.SIGTERM,lambda *_:stop.set())
    if '--captions' in sys.argv:caps.arm()
    for s in [control,display]:
        threading.Thread(target=s.serve_forever,daemon=True).start()
    print('Mac 控制台 http://127.0.0.1:8787/  ·  PICO 通过 USB 连接',flush=True)
    try:
        if (ROOT/'SkyStatus').is_file() and (ROOT/'Orbit Voice Bridge.app/Contents/MacOS/Orbit Voice Bridge').is_file():
            sky.start()
        elif not (ROOT/'SkydiveCapture').is_file():
            print('投屏和留言可独立使用。要使用悬浮小花，请先停止服务，再用 bash start.command --orbit 启动。',flush=True)
        dev.voice='--commands' in sys.argv;sky.voice(dev.voice)
        publish_status()
        if '--open' in sys.argv:webbrowser.open('http://127.0.0.1:8787/')
        if '--native' in sys.argv and dev.caption_package():
            try:dev.native_caption(view_secret)
            except Problem:print('请在控制台打开原生字幕。',flush=True)
        while not stop.wait(1):
            if preview.idle():dev.close_capture()
            expire_idle()
    finally:
        video.stop();preview.reset(close=True);sky.shutdown();caps.stop('shutdown');mouse.close()
        for s in [control,display]:s.shutdown();s.server_close()
        dev.close()
if __name__=='__main__':main()
