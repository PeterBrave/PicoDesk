"""PICO Desk. Local control and headset display use separate loopback ports."""
from http.server import ThreadingHTTPServer,BaseHTTPRequestHandler
from urllib.parse import urlsplit,parse_qs
from pathlib import Path
from collections import OrderedDict
from time import monotonic as now
import base64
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
    def stop(self):
        with mutex:
            self.enabled=False;launcher.stop()
            p=self.job;self.job=None;self.data=None;self.clear_reply();self.state='回复同步未开启'
            if p and p.poll() is None:
                try:p.terminate()
                except OSError:pass
    def enable(self,ask=False):
        with mutex:
            if self.enabled and self.job:return
            tool=ROOT/'SkydiveCapture'
            if not tool.is_file():raise Problem('缺少 Skydive 回复采集组件。')
            self.enabled=True;self.state='正在检测 Skydive 窗口…'
            try:
                p=subprocess.Popen([str(tool)]+(['--request'] if ask else []),stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
            except OSError:
                self.enabled=False;self.state='Mac 无法运行回复采集组件。';raise Problem(self.state)
            self.job=p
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
                        if self.data!=payload:self.counter+=1
                        self.data=payload;self.last=now();self.state='正在同步 Skydive 窗口'
                        if (not paused and dev.connected and (dev.cache or {}).get('awake')
                            and self.last-remote['lastMac']<10 and self.last-remote['seen']<3):
                            self.prepare(payload,self.last)
                    else:
                        self.state=payload.decode('utf8','ignore')[:200];self.data=None
                        self.clear_reply(warm=self.state.startswith('等待 Skydive 在 Mac 上显示文字回复'))
        finally:
            if p.poll() is None:
                try:p.wait(timeout=.2)
                except subprocess.TimeoutExpired:p.terminate()
            with mutex:
                if self.job is p:
                    self.job=None;self.enabled=False;self.clear_reply();launcher.stop()
                    if self.state.startswith('正在'):self.state='回复同步已停止'
caps=Captions()

def clear_feed():
    frames.clear()
    remote.update(image=None,point=None,focus='',title='',stamp=0)
def publish_status():
    with mutex:
        remote['lastMac']=now()
        if paused:
            return dict(online=False,awake=False,paused=True,windows=[],apps=[],message='控制已暂停')
    try:
        d=dev.inspect()
        out=dict(d,windows=[{k:w[k] for k in ('id','w','h','pkg','name','focused')} for w in d['windows']])
    except Problem as e:
        out=dict(online=False,awake=False,apps=[],windows=[],message=str(e))
    out['mouseReady']=False
    out['nativeInstalled']=bool(out['online'] and dev.caption_package())
    out['orbInstalled']=bool(out['online'] and ORB in dev.apps)
    if out['awake'] and not paused:
        try:out['mouseReady']=mouse.connect(dev)
        except Problem:pass
    elif mouse.active:mouse.close()
    with mutex:
        if not out['awake']:
            clear_feed();preview.reset();caps.clear_reply();launcher.stop();sky.pause()
        out['orbMode']=next((mode for mode in ('full','overlay','shared')
                             if now()-remote['orb'+mode.title()]<1.6),'')
        out['skydive']=sky.metadata()
        out['castAvailable']=True
        out.update(captions=caps.enabled,captionStatus=caps.state,viewConnected=now()-remote['seen']<3,paused=paused)
        return out

def get_frame(target,after=''):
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
        if paused or generation!=stamp or not preview._usable(w):raise Problem('画面已过期。')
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
def perform(data):
    global paused,generation
    if type(data)!=dict:fail('请求无效')
    op=data.get('op')
    if type(op)!=str:fail('请选择操作')
    with mutex:
        if op=='pause':
            paused=True;generation+=1;clear_feed();preview.reset();sky.pause();caps.stop();mouse.close();dev.close_channels();remote['note']=''
            return '已停止同步和控制。'
        if op=='resume':
            paused=False;generation+=1;dev.last=0
            return '已恢复控制。'
        if paused:raise Problem('已暂停。')
        stamp=generation
        if op=='castFrame':
            if remote['focus']!='fov' or not dev.connected or not (dev.cache or {}).get('awake') or now()-dev.checked>3:
                raise Problem('请先返回 USB 视野。')
            remote['stamp']=now()
            return ''
        if op in ('mouse','mouseClick','mouseWheel'):
            if remote['focus']!='fov' or now()-remote['stamp']>1.8 or not dev.connected:raise Problem('请等待新的头显视野。')
            z=mouse.handle(data)
            if op=='mouseClick':sky.indicate('已点按 · PICO 系统指针')
            return z
        if op=='power':
            choice=data.get('choice')
            if choice not in ('start','confirm','stop','status'):fail('无效开关')
            if choice in ('start','confirm') and (not dev.connected or not (dev.cache or {}).get('awake')):raise Problem('请先戴上头显。')
            return sky.command(choice,'mac')
        if op=='aim':
            w=check_frame(data)
            if not w or w['pkg']==ORB or remote['focus']!=str(w['id']):fail('请使用有效窗口画面。')
            if not isinstance(data.get('jpeg'),str) or type(data.get('click'))!=bool:fail('缺少目标')
            if data['click'] and (data['frame']!=remote.get('lastTap') or now()-remote['click']>2):fail('点按未确认')
            jpg=base64.b64decode(data['jpeg'],validate=True)
            if not (jpg.startswith(b'\xff\xd8') and jpg.endswith(b'\xff\xd9') and len(jpg)<=85000):fail('图片无效')
            sky.point(jpg,point(data,'x'),point(data,'y'),data['click'])
            return ''
        if op=='note':
            remote['note']=text_arg(data,1000);remote['noteTime']=now();remote['noteRevision']=caps.counter
            return '已送到原生字幕' if now()-remote['seen']<3 else '留言已就绪，请打开原生字幕。'
        if op=='captions':
            if data.get('enabled') is True:caps.enable(True)
            else:caps.stop()
            return caps.state
    queued=now()
    with action_lock,preview.input_priority(op in ('swipe','tap')):
        if paused or generation!=stamp:raise Problem('操作取消。')
        checked_at=now()
        d=dev.inspect(force=True)
        validated=now()
        if not d['awake'] and op!='companion' and not (op=='key' and data.get('key')=='WAKEUP'):
            raise Problem('请先唤醒 PICO。')
        if paused or generation!=stamp:raise Problem('操作取消。')
        if op in ('tap','swipe'):
            with mutex:
                w=check_frame(data)
                if not w:raise Problem('空间视野供观察，请先选择应用窗口。')
                actual=next((v for v in d['windows'] if v['id']==w['id']),None)
                if not actual or actual['sig']!=w['sig']:raise Problem('目标窗口已变化，请等待新画面。')
                x,y=point(data,'x'),point(data,'y')
                if op=='swipe':x,y=point(data,'x2'),point(data,'y2')
                if not actual['focused']:
                    raise Problem('请先在头显激活该窗口，或从「启动应用」打开它，再点按。')
            dispatched=now()
            dev.touch(data,w)
            returned=now()
            input_timing.reply=dict(ackMs=round(returned*1000,2),
                queueMs=round((checked_at-queued)*1000,1),
                gestureMs=max(80,min(1500,data.get('ms',360))) if op=='swipe' else 0,
                gateMs=round((dispatched-validated)*1000,1),
                validationMs=round((validated-checked_at)*1000,1),
                adbMs=round((returned-dispatched)*1000,1))
            with mutex:
                if not paused and stamp==generation:
                    if op=='tap':remote.update(lastTap=data['frame'],click=now())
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
    def route(self):
        port=self.server.server_port
        view=port==VIEW
        host=self.headers.get('Host','')
        if host not in (f'localhost:{port}',f'127.0.0.1:{port}') or self.headers.get('Origin') not in (None,'http://'+host):
            raise Problem('只接受本机同源请求',403)
        u=urlsplit(self.path)
        path=u.path
        if view:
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
            return self.reply(html.replace('__TOKEN__',secret).encode(),kind='text/html; charset=utf-8')
        if path=='/favicon.ico':return self.reply(b'',204)
        if self.headers.get('Sec-Fetch-Site','same-origin') not in ('same-origin','none'):raise Problem('跨站请求已拒绝',403)
        if self.headers.get('X-Pico-Token')!=secret:raise Problem('会话已变化，请刷新控制台。',403)
        if self.command=='GET':
            if path=='/api/status':return self.reply(publish_status())
            if path=='/api/frame':
                q=parse_qs(u.query)
                jpg,h=get_frame(q.get('id',[''])[0],q.get('after',[''])[0])
                return self.reply(jpg,kind='image/jpeg',headers=h)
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

def main():
    try:
        control=Server(('127.0.0.1',PORT),Handler)
        display=Server(('127.0.0.1',VIEW),Handler)
    except OSError:sys.exit('本机端口 8787 或 8788 已占用。请检查是否已启动控制台。')
    stop=threading.Event()
    signal.signal(signal.SIGINT,lambda *_:stop.set())
    signal.signal(signal.SIGTERM,lambda *_:stop.set())
    for s in [control,display]:
        threading.Thread(target=s.serve_forever,daemon=True).start()
    print('Mac 控制台 http://127.0.0.1:8787/  ·  PICO 通过 USB 连接',flush=True)
    try:
        if (ROOT/'SkyStatus').is_file() and (ROOT/'Orbit Voice Bridge.app/Contents/MacOS/Orbit Voice Bridge').is_file():
            sky.start()
        else:
            print('仅使用 USB 控制台。需要 Skydive 集成时，请先运行 ./build-mac.sh。',flush=True)
        dev.voice='--commands' in sys.argv;sky.voice(dev.voice)
        publish_status()
        if '--open' in sys.argv:webbrowser.open('http://127.0.0.1:8787/')
        if '--captions' in sys.argv and dev.caption_package():caps.enable()
        if '--native' in sys.argv and dev.caption_package():
            try:dev.native_caption(view_secret)
            except Problem:print('请在控制台打开原生字幕。',flush=True)
        while not stop.wait(1):
            if preview.idle():dev.close_capture()
            with mutex:
                if now()-remote['lastMac']>10:
                    caps.clear_reply();launcher.stop()
                    sky.pause()
                if now()-remote['lastMac']>90:
                    clear_feed()
                    if caps.enabled:caps.stop()
                if now()-remote['lastMac']>12 and mouse.active:mouse.close()
                if now()-remote['seen']>4:launcher.stop()
                if now()-remote['noteTime']>120:remote['note']=''
    finally:
        preview.reset(close=True);sky.shutdown();caps.stop();mouse.close()
        for s in [control,display]:s.shutdown();s.server_close()
        dev.close()
if __name__=='__main__':main()
