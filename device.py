"""PICO OS 6. Window coordinates use the layer shared by screencap and input."""
import re, shlex, select, subprocess, shutil, os, threading, time, math, secrets
from collections import OrderedDict
from pathlib import Path
from framepipe import FramePipe
from inputpipe import InputPipe

class Problem(Exception):
    def __init__(self,message,code=409):
        super().__init__(message)
        self.code=code

os.environ['PATH']='/opt/homebrew/bin:/usr/local/bin:'+os.environ.get('PATH','')+':'+os.path.expanduser('~/Library/Android/sdk/platform-tools')
os.environ['PICO_CLI_NO_TELEMETRY']='1'
adb=shutil.which('adb') or 'adb'
cli=shutil.which('pico-cli')
ORB='local.picodesk.orb'
LEGACY='local.picodesk.reply'
names={
 ORB:'Orbit 随行',
 'local.picodesk.reply':'随行字幕','com.picovr.settings':'PICO 设置','com.picovr.updatesystem':'系统更新','com.android.settings':'Android 设置',
 'com.picoxr.browser':'PICO 浏览器','com.picoxr.systemui':'系统面板','com.picoxr.launcher':'主屏幕',
 'com.picoxr.files':'文件管理','com.picovr.store':'PICO 商店','com.picoxr.gallery':'相册','com.picoxr.camera':'相机',
 'com.picoxr.guide':'使用指南','com.picoxr.systemenv':'空间环境','com.picoxr.viewer':'查看器','com.picoxr.videoplayer':'播放器',
 'com.picovr.picostreamassistant':'PICO 互联','com.picovr.vibelab':'Vibe Lab','com.android.documentsui':'文件',
 'com.android.deskclock':'时钟','com.pico.assistant':'智能助手','com.android.inputmethod.latin':'键盘',
 'com.picoxr.system.inputmethod':'输入法'
}
def label(pkg):
    return names.get(pkg,pkg)
def run(args,timeout=4,raw=False):
    try:
        p=subprocess.run(args,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=timeout)
    except FileNotFoundError: raise Problem('缺少工具，请检查 Android Platform Tools 或 PICO CLI。',503)
    except subprocess.TimeoutExpired: raise Problem('设备响应超时，请检查连接。',504)
    if p.returncode:
        s=(p.stderr+p.stdout[:200]).decode('utf-8','ignore')
        if 'unauthorized' in s: raise Problem('请在头显内同意这台 Mac 的 USB 调试。',503)
        if 'offline' in s or 'not found' in s or 'no devices' in s: raise Problem('头显已断开，请重新连接 USB。',503)
        if 'more than one' in s: raise Problem('请仅连接一台 USB 调试设备。',503)
        raise Problem('设备未接受操作，请检查头显状态和窗口。',502)
    return p.stdout if raw else p.stdout.decode('utf-8','replace').strip()

KEYS={'BACK','HOME','APP_SWITCH','DPAD_UP','DPAD_LEFT','DPAD_RIGHT','DPAD_DOWN','DPAD_CENTER','ENTER','TAB','WAKEUP','DEL'}
STATUS="""getprop ro.product.model; getprop ro.product.manufacturer; dumpsys power | grep 'mWakefulness='; dumpsys battery | grep '  level:'; dumpsys window displays | grep -E 'mCurrentFocus=|mFocusedApp='; dumpsys window windows | grep -E '  Window #|taskId .*.layerId|Frames: parent=|isOnScreen=|mHasSurface=|mViewVisibility='"""
# Read-only probes can share one USB transport. Keep the window and
# focus sections distinct, even if one command finishes out of order.
FAST_STATUS=r"""getprop ro.product.model; getprop ro.product.manufacturer; dumpsys power | grep 'mWakefulness=' & dumpsys battery | grep '  level:' & dumpsys window displays | awk '/mCurrentFocus=|mFocusedApp=/ {
  if (match($0,/mCurrentFocus=Window\{[^ ]+/))print substr($0,RSTART,RLENGTH)
  if (match($0,/mFocusedApp=ActivityRecord\{[^ ]+ u[0-9]+ [a-zA-Z0-9_.]+\//))print substr($0,RSTART,RLENGTH)
}
' & dumpsys window windows | awk '/Window #|taskId |Frames: parent=|isOnScreen=|mHasSurface=/ {
  if ($0~/^  Window #[0-9]+ /) {
    if (match($0,/^  Window #[0-9]+ Window\{[^ ]+ u[0-9]+ [^}]+\}/))print substr($0,RSTART,RLENGTH)
    else print "  Window #0 UNEXPECTED_HEADER"
    next
  }
  if (match($0,/taskId \[[0-9]+\], layerId \[[0-9]+\], containerId \[[0-9]+\]/))print substr($0,RSTART,RLENGTH)
  if (match($0,/ frame=\[-?[0-9]+,-?[0-9]+\]\[-?[0-9]+,-?[0-9]+\]/))print substr($0,RSTART,RLENGTH)
  if ($0~/isOnScreen=true/)print "isOnScreen=true"
  if ($0~/mHasSurface=true/)print "mHasSurface=true"
}'; wait"""
# The input path has its own pipe. Never queue behind app enumeration, USB
# mapping maintenance or an unrelated status poll. Re-read wake, focus and
# geometry on every dispatch; do not use the last displayed snapshot.
INPUT_STATUS=FAST_STATUS.replace("dumpsys battery | grep '  level:' & ","")
class StatusReader:
    def __init__(self):
        self.p=None
        self.lock=threading.RLock()
    def close(self):
        with self.lock:
            p=self.p;self.p=None
            if p:
                try:
                    p.stdin.close()
                    p.wait(.22)
                except (OSError,subprocess.TimeoutExpired):
                    p.kill();p.wait()
                p.stdout.close()
    def sample(self,serial,*,input_check=False):
        with self.lock:
            if not self.p or self.p.poll() is not None:
                self.close()
                self.p=subprocess.Popen([adb,'-s',serial,'shell','-T','sh'],stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,bufsize=0)
            p=self.p
            tag=secrets.token_hex(20)
            finish=(tag+'\n').encode()
            # There is deliberately no arbitrary command argument.
            query=INPUT_STATUS if input_check else FAST_STATUS
            payload=(query+'; echo '+tag+'\n').encode()
            if p.stdin.write(payload)!=len(payload):raise OSError('status write interrupted')
            until=time.monotonic()+(.65 if input_check else 2.6);packet=bytearray()
            while not packet.endswith(finish):
                left=until-time.monotonic()
                if left<=0 or not select.select([p.stdout],[],[],left)[0]:raise TimeoutError()
                chunk=os.read(p.stdout.fileno(),65536)
                if not chunk or len(packet)>1200000:raise IOError('closed status channel')
                packet.extend(chunk)
            body=packet[:-len(finish)].decode('utf8','replace')
            if 'UNEXPECTED_HEADER' in body or not ('mWakefulness=' in body and (input_check or 'level:' in body) and 'Window #' in body and
                    len(body.splitlines())>2 and body.splitlines()[1].strip().lower()=='pico'):
                raise IOError('incomplete status sample')
            return body
APPQUERY='cmd package query-activities --brief --components -a android.intent.action.MAIN -c android.intent.category.LAUNCHER'
def parse(s):
    focus=re.search(r'mCurrentFocus=Window\{(\S+)',s)
    focus=focus[1] if focus else ''
    top=re.search(r'mFocusedApp=ActivityRecord\{\S+ u\d+ ([\w.]+)/',s)
    top=top[1] if top else ''
    groups={}
    for part in re.split(r'(?m)^\s*Window #\d+ ',s)[1:]:
        header=re.search(r'^Window\{(\S+) u\d+ ([a-zA-Z0-9_.]+)([^}]*)\}',part)
        layer=re.search(r'taskId \[(\d+)\], layerId \[(\d+)\], containerId \[(\d+)\]',part)
        box=re.search(r' frame=\[(-?\d+),(-?\d+)\]\[(-?\d+),(-?\d+)\]',part)
        if not header or not layer or not box or 'isOnScreen=true' not in part or 'mHasSurface=true' not in part: continue
        token,pkg,activity=header.groups()
        task,idx,container=map(int,layer.groups())
        if not idx or not container or '.' not in pkg or 'XrHostActivity' in activity: continue
        l,t,r,b=map(int,box.groups())
        if r<30 or b<30 or r>16000 or b>16000: continue
        v=groups.setdefault(idx,dict(id=idx,task=task,container=container,pkg=pkg,w=0,h=0,focused=False,parts=[]))
        if l==0 and t==0: v['pkg']=pkg
        v['parts'].append((token,pkg,activity,l,t,r,b))
        v['w']=max(v['w'],r);v['h']=max(v['h'],b)
        v['focused'] |= token==focus or (not focus and pkg==top)
    out=[]
    for v in groups.values():
        act=v['parts'][0][2]
        v['name']=label(v['pkg'])
        if '.dock.' in act: v['name']='程序坞'
        if '.taskcenter.' in act: v['name']='任务中心'
        if v['pkg']=='com.picoxr.systemui' and not v['task']: v['name']='系统浮窗'
        v['sig']=(v['id'],v['task'],v['container'],v['w'],v['h'],tuple(v['parts']))
        out.append(v)
    if sum(w['focused'] for w in out)>1:
        # A package alone cannot distinguish several windows of the same app.
        for w in out:w['focused']=False
    return sorted(out,key=lambda w:(not w['focused'],w['pkg'] in ('com.picoxr.launcher','com.picoxr.systemui')))

def point(data,key):
    n=data.get(key)
    if type(n) not in (int,float) or not math.isfinite(n) or not 0<=n<=1: raise Problem('坐标超出窗口',400)
    return n
def device_coords(w,x,y):
    return min(w['w']-1,round(x*w['w'])),min(w['h']-1,round(y*w['h']))

class Device:
    def __init__(self):
        self._pipe_lock=threading.Lock()
        self._pipes={}
        self.input_pipe=InputPipe(adb)
        self.input_status=StatusReader()
        self.status_reader=StatusReader();self.checked=0;self.commandkey=secrets.token_hex(24);self.voice=False;self.serial=None;self.apps={};self.appTime=0;self.cache=None;self.last=0;self.lock=threading.Lock()
        self.connected=False;self.owns=False;self.mapping=False;self.lastmap=0
    def call(self,*args,**kw):
        if not self.serial: raise Problem('请先连接头显',503)
        return run([adb,'-s',self.serial,*map(str,args)],**kw)
    def attach(self):
        candidates=[x.split()[0] for x in run([adb,'devices','-l']).splitlines() if ' usb:' in x and len(x.split())>1 and x.split()[1]=='device']
        if self.serial:
            if self.serial not in candidates: raise Problem('请重新连接原来的 PICO 头显。',503)
            return
        if len(candidates)>1:raise Problem('请只连接一台已授权的 USB 调试设备。',503)
        for sn in candidates:
            if run([adb,'-s',sn,'shell','getprop ro.product.manufacturer']).lower()=='pico':
                self.serial=sn;return
        raise Problem('未检测到已授权的 PICO。请连接 USB 数据线并在头显中确认调试。',503)
    def forward(self):
        if self.mapping and time.monotonic()-self.lastmap<10:return
        self.lastmap=time.monotonic()
        existing=self.call('reverse','--list')
        if re.search(r'tcp:8788\s+tcp:8788\b',existing):
            self.mapping=True;return
        self.call('reverse','--no-rebind','tcp:8788','tcp:8788')
        self.owns=self.mapping=True
    def close_channels(self):
        self.status_reader.close()
        self.input_status.close()
        self.input_pipe.close()
        self.close_capture()
    def close_capture(self):
        with self._pipe_lock:
            old=self._pipes
            self._pipes={}
        for pipe in old.values():pipe.close()
    def close(self):
        self.close_channels()
        if self.owns:
            try:
                if re.search(r'tcp:8788\s+tcp:8788\b',self.call('reverse','--list')):
                    self.call('reverse','--remove','tcp:8788')
            except Problem:pass
    def validate_target(self):
        serial=self.serial
        if not serial or not self.connected:raise Problem('请先连接头显。')
        try:
            s=self.input_status.sample(serial,input_check=True)
        except (OSError,ValueError):
            self.input_status.close()
            if not self.connected or self.serial!=serial:raise Problem('头显连接已变化。')
            # A vendor window or slow metadata query can invalidate a compact
            # sample. Re-query metadata only, before any touch is submitted.
            try:
                s=self.call('shell',STATUS,timeout=1.25)
            except (Problem,OSError,ValueError):
                raise Problem('窗口校验未完成，未发送操作。请检查最新画面。') from None
            lines=s.splitlines()
            if (len(lines)<3 or lines[1].strip().lower()!='pico' or
                    not re.search(r'(?m)^\s*mWakefulness=\w+',s) or 'Window #' not in s):
                raise Problem('窗口校验信息不完整，未发送操作。')
        if not self.connected or self.serial!=serial:raise Problem('头显连接已变化。')
        return dict(awake='mWakefulness=Awake' in s, windows=parse(s))

    def inspect(self,force=False):
        with self.lock:
            if not force and self.cache and time.monotonic()-self.last<.8: return self.cache
            if not self.connected:
                self.mapping=False
                self.attach()
            try:
                try:s=self.status_reader.sample(self.serial)
                except (OSError,ValueError):
                    self.status_reader.close()
                    s=self.call('shell',STATUS)
                if len(s.splitlines())<2 or s.splitlines()[1].strip().lower()!='pico':raise Problem('请检查 PICO 连接。')
                model=s.splitlines()[0].strip()
                awake='mWakefulness=Awake' in s
                batt=re.search(r'(?m)^\s*level: (\d+)',s)
                if not self.connected or (not force and time.monotonic()-self.appTime>60):
                    found=self.call('shell',APPQUERY)
                    self.apps={x.split('/')[0]:x for x in found.splitlines() if re.fullmatch(r'[\w.]+/[\w.$]+',x)}
                    self.appTime=time.monotonic()
                if self.caption_package() and (not force or not self.mapping):
                    try:self.forward()
                    except Problem:self.mapping=False
                self.connected=True
                self.cache=dict(model='PICO Space Pro' if model=='B3110' else 'PICO '+model,online=True,awake=awake,battery=int(batt[1]) if batt else -1,windows=parse(s) if awake else [],apps=[dict(pkg=p,name=label(p)) for p in sorted(self.apps,key=lambda p:(p not in names,label(p)))],message='' if awake else '请戴上头显唤醒屏幕。')
                self.last=self.checked=time.monotonic()
                if not awake:self.close_channels()
                return self.cache
            except Problem:
                self.close_channels()
                self.cache=None;self.connected=False;self.mapping=False;self.lastmap=0;raise
    def screen(self,w):
        if w:
            a,b=w['w'],w['h']
            ratio=min(1.,1440/a,1080/b)
            width,height=[max(32,round(n*ratio/2)*2) for n in (a,b)]
        else:width,height=1440,810
        with self._pipe_lock:
            ident=threading.get_ident()
            if ident not in self._pipes:self._pipes[ident]=FramePipe(adb)
            pipe=self._pipes[ident]
        try:
            return pipe.grab(self.serial,width,height,w['id'] if w else None)
        except ValueError:
            # An empty response usually means two captures collided. Let the
            # scheduler back off instead of launching another competing job.
            raise Problem('空间采集暂不可用。')
        except OSError:
            pipe.close()
        # Legacy adb clients may not support the binary-safe persistent shell.
        args=['exec-out','screencap','--spatial','--size',f'{width}x{height}']
        if w:args.extend(['--layer-id',str(w['id'])])
        jpg=self.call(*args,'-j',raw=True,timeout=3)
        # PICO OS 6 currently writes a human-readable status line after the binary JPEG.
        eoi=jpg.rfind(bytes([255,217]))
        if eoi>0:jpg=jpg[:eoi+2]
        if not (jpg.startswith(b'\xff\xd8') and jpg.endswith(b'\xff\xd9')):
            raise Problem('该窗口没有可用画面。请切到「空间视野」或选另一个应用窗口。',409)
        return jpg
    def key(self,key):
        if key not in KEYS:raise Problem('不支持这个按键',400)
        self.call('shell','input','keyevent','KEYCODE_'+key)
    def touch(self,d,w,current=None):
        x,y=device_coords(w,point(d,'x'),point(d,'y'))
        if d['op']=='tap':args=['tap',x,y]
        else:
            x2,y2=device_coords(w,point(d,'x2'),point(d,'y2'))
            ms=d.get('ms',360)
            if type(ms)!=int:raise Problem('滑动时间无效',400)
            args=['swipe',x,y,x2,y2,max(80,min(1500,ms))]
        try:
            self.input_pipe.send(self.serial,w['id'],args,current=current)
        except (OSError,ValueError):
            # A late acknowledgement does not prove a tap failed. Never repeat it.
            raise Problem('未收到点按或滑动回执，未重复发送。')
    def launch(self,pkg):
        activity=self.apps.get(pkg)
        if not activity:raise Problem('未找到此应用，请刷新列表。')
        output=self.call('shell','am start -a android.intent.action.MAIN -c android.intent.category.LAUNCHER -n '+shlex.quote(activity),timeout=6)
        if 'Error:' in output or 'Exception' in output:raise Problem('头显拒绝启动这个应用。')
        self.last=0
    def caption_package(self):
        return next((pkg for pkg in (ORB,LEGACY) if pkg in self.apps),None)
    def native_caption(self,token,pkg=None,mode='pin',side='right'):
        self.forward()
        pkg=pkg or self.caption_package()
        if pkg not in (ORB,LEGACY) or pkg not in self.apps:raise Problem('请先安装 Orbit 随行。')
        activity=pkg+('/.platform.LaunchActivity' if pkg==ORB else '/.MainActivity')
        extra=['--es','commandkey',self.commandkey,'--es','voice','yes' if self.voice else 'no','--es','presentation','pin' if mode=='pin' else 'window','--es','side','left' if side=='left' else 'right'] if pkg==ORB else []
        r=self.call('shell','am','start','-n',activity,'--es','viewkey',token,*extra,timeout=6)
        if 'Error:' in r or 'Exception' in r:raise Problem('字幕启动失败，请检查头显状态。')
        self.last=0
    def type_text(self,s):
        if not s or len(s)>500 or any(ord(c)<32 for c in s):raise Problem('请输入 1 到 500 个单行字符。',400)
        if s.isascii() and '%s' not in s and not s.startswith('-'):
            self.call('shell','input text '+shlex.quote(s.replace(' ','%s')),timeout=8)
        elif cli:
            if s.startswith('-'):raise Problem('请避免以短横线开头。')
            run([cli,'app-function','input','text',s,'-d',self.serial],timeout=9)
        else:raise Problem('发送中文需要在 Mac 安装 PICO CLI。')
