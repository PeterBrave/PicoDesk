"""Local Skydive status and an explicit, two-step on switch. No stored speech."""
from pathlib import Path
import time,subprocess,os,select,threading,queue,tempfile,json,secrets,re,math
from time import monotonic as now
ROOT=Path(__file__).resolve().parent
LABEL={'muted':'已静音','on':'正在聆听','off':'已关闭','idle':'应用已开，麦克风未使用','unknown':'状态未知','offline':'未连接','working':'正在处理','pending':'等待确认'}
VOICE_ERRORS={
    'NO_HELPER':'请在 Mac 编译 VoiceCommands 组件',
    'NO_ZH_MODEL':'请在 Mac 检查是否已安装中文语音识别模型',
    'LOCALE_LIMIT':'Mac 本地语音识别的语言名额已满',
    'LOCALE_UNAVAILABLE':'Mac 无法为本地口令分配中文语音资源',
    'PCM_FORMAT':'本机中文模型不支持头显音频格式',
    'MODEL_UNAVAILABLE':'Mac 中文语音模型暂不可用',
    'START_TIMEOUT':'本地口令识别启动超时',
    'PCM_INPUT':'本地口令音频中断',
    'PCM_ODD_BYTE':'本地口令音频格式异常',
    'BACKPRESSURE':'本地口令识别未及时处理音频',
    'ANALYSIS':'本地口令识别中断',
}
VOICE_MANUAL={'NO_HELPER','NO_ZH_MODEL','LOCALE_LIMIT','LOCALE_UNAVAILABLE','PCM_FORMAT'}
VOICE_DELAYS=(5,20,60)
def bridge(action):
    if action not in ('listen','quit','access','probe','ask','launch'):raise ValueError()
    # For LaunchServices --stdout the file must not exist at invocation time.
    # Only one fixed result code can be written to this private temporary file.
    try:
        with tempfile.TemporaryDirectory() as d:
            response=Path(d)/'result'
            p=subprocess.run(['/usr/bin/open','-n','-g','--stdout',str(response),str(ROOT/'Orbit Voice Bridge.app'),'--args','--'+action],
                capture_output=True,timeout=3)
            end=now()+11
            while now()<end:
                if response.exists():
                    out=response.read_text().strip()
                    if re.fullmatch('[A-Za-z]{2,20}',out):return out
                if p.returncode:break
                time.sleep(.08)
    except Exception:pass
    return 'unavailable'

class Sky:
    def __init__(self,executor=bridge):
        self.lock=threading.RLock()
        self.ax={};self.axTime=-100;self.pid=None;self.raw={}
        self.alive=True;self.execute=executor;self.started=False
        self.trusted=False;self.wanted=False
        self.state='unknown';self.observed=-100;self.pending=0;self.source='';self.changing=''
        self.feedback='';self.expire=0;self.output=False;self.lastChange=-100
        self.mic='off';self.lastAudio=-100;self.probe=-100;self.rec=None;self.ready=False
        self.q=None;self.audioError=False;self.meter=0.
        self.voiceError='';self.retryAt=0;self.failures=0
        self.spawned=-100;self.audioSince=None;self.lastLevel=-100
        self.scopes=[];self.stopAfterStart=False
        self.task='';self.taskTime=-100;self.actionTitle='';self.actionTime=-100
        self.aim=None;self.aimSeq=0;self.aimUntil=0
    @staticmethod
    def thread(f,*args):
        threading.Thread(target=f,args=args,daemon=True).start()
    def start(self):
        if self.started:return
        self.started=True
        self.thread(self.watch,'SkyStatus','--watch')
        self.thread(self.track)
        self.thread(self.health)
        self.thread(self.checkaccess)
    def checkaccess(self):
        self.trusted=self.execute('access')=='trusted'
    def track(self):
        # Stdout never contains the task label. A private, short-lived FIFO
        # transports noneditable controls to this Mac process in memory.
        while self.alive:
            try:
                with tempfile.TemporaryDirectory() as d:
                    pipe=Path(d)/'states'
                    os.mkfifo(pipe,0o600)
                    with open(pipe,'rb',buffering=0,opener=lambda path,flags:os.open(path,flags|os.O_NONBLOCK)) as f:
                        launched=subprocess.run(['/usr/bin/open','-g','-n',str(ROOT/'Orbit Voice Bridge.app'),'--args','--track',str(pipe)],
                                stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=3)
                        if launched.returncode:raise OSError('monitor unavailable')
                        last=now();buf=b''
                        while self.alive and now()-last<5:
                            if not select.select([f],[],[],.55)[0]:continue
                            chunk=f.read(8192)
                            if not chunk:time.sleep(.06);continue
                            last=now();buf+=chunk
                            while b'\n' in buf:
                                line,buf=buf.split(b'\n',1)
                                o=json.loads(line)
                                with self.lock:
                                    self.ax=o;self.axTime=now();self.trusted=o.get('trusted') is True
                                    self.combine()
            except (OSError,ValueError,subprocess.SubprocessError):pass
            if self.alive:time.sleep(1)
    def observe(self,o):
        with self.lock:
            self.observed=now();self.raw=o
            self.output=o.get('output') is True
            self.combine()
    def combine(self):
        o=self.raw
        was=self.state;self.pid=o.get('pid')
        view=self.ax if now()-self.axTime<1.9 else {}
        self.task=''
        self.state='unknown'
        if o.get('running') is False and o.get('input') is False and not view.get('pid'):
            self.state='off'
        if o.get('running') is True:
            valid=view.get('pid')==self.pid and self.pid and view.get('trusted')
            if valid:
                state=view.get('state')
                if state in ('on','muted','idle'):self.state=state
                candidate=str(view.get('title','')).strip()[:72]
                # The same noneditable field can hold a usage notice.
                self.task='' if re.search(r'(?i)(weekly limit|daily limit|usage limit|credits left|[0-9]% +left|remaining credits|额度|用量上限|剩余积分)',candidate) else candidate
                self.taskTime=now()
            # A negative CoreAudio signal must never override Skydive's own
            # Listening state. Unknown is preferable to a false idle state.
            if o.get('input') is True and self.state!='muted':self.state='on'
            if not self.started and self.pid is None and o.get('input') is False:self.state='idle'
        if self.state!=was:
            self.lastChange=now()
            if self.state in ('on','unknown','off') or was=='on':self.pending=0
            if self.state=='off':self.task='';self.actionTitle='';self.aim=None
    def watch(self,name,*args):
        while self.alive:
            p=None
            try:
                p=subprocess.Popen([str(ROOT/name),*args],stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
                self.scopes.append(p)
                while self.alive:
                    line=p.stdout.readline(2048)
                    if not line:break
                    o=json.loads(line)
                    self.observe(o)
            except (OSError,ValueError,TypeError):pass
            finally:
                if p is not None:
                    if p in self.scopes:self.scopes.remove(p)
                    if p.poll() is None:p.terminate()
            time.sleep(1)
    def health(self):
        while self.alive:
            with self.lock:
                self._voice_health(now())
                if self.aim and now()>self.aimUntil:self.aim=None
                if self.task and now()-self.taskTime>3:self.task=''
            time.sleep(.25)
    def say(self,msg,seconds=4):
        self.feedback=msg;self.expire=now()+seconds
        return msg
    def actual(self):
        return self.state if now()-self.observed<2.5 else 'unknown'
    def _voice_status(self,t):
        # This channel reflects only the local command recognizer. It cannot
        # establish an active Mac conversation, task, or account usage.
        if not self.wanted:return 'off','本地口令已关闭'
        if self.voiceError:
            reason=VOICE_ERRORS[self.voiceError]
            if not self.retryAt:return 'error',reason+'。处理后请关闭再开启本地口令'
            if t<self.retryAt:return 'retry',reason+'，%d 秒后可重试'%math.ceil(self.retryAt-t)
            return 'waiting',reason+'，等待头显重新连接'
        if not self.rec:
            if self.mic=='blocked':return 'waiting','请检查头显麦克风权限和配对状态'
            return 'waiting','等待头显麦克风连接'
        if not self.ready:return 'starting','正在准备 Mac 本地口令识别'
        if t-min(self.lastAudio,self.lastLevel)<1.25:
            return 'listening','本地口令已就绪，正在接收头显音频'
        return 'ready','本地识别组件已就绪，等待头显音频'
    def metadata(self):
        with self.lock:
            t=now();state=self.actual()
            voiceState,voiceHint=self._voice_status(t)
            hint=self.feedback if t<self.expire else ''
            if self.pending>t:
                state='pending'
                hint=('请在 12 秒内说「确认启动」' if self.source=='voice' else '再次点按确认启动，可能消耗用量')
            elif self.changing:hint='正在退出 Skydive…' if self.changing=='stop' else '正在启动，等待麦克风状态…'
            title=self.task if t-self.taskTime<3 and state in ('on','idle','muted') else ''
            if title and state=='idle':state='working'
            data={'state':state,'actual':self.actual(),'hint':hint,'task':title or (self.actionTitle if t-self.actionTime<3 else ''),
                  'listening':voiceState=='listening','microphone':self.mic,'wanted':self.wanted,'trusted':self.trusted,
                  'voiceState':voiceState,'voiceHint':voiceHint,'voiceError':self.voiceError,
                  'voiceRetryMs':max(0,math.ceil((self.retryAt-t)*1000)),
                  'audioError':self.audioError,'pendingSource':self.source if self.pending>t else ''}
            if self.aim and t<self.aimUntil:
                seq,jpg,x,y,click=self.aim
                remaining=min(1000 if click else 460,math.ceil((self.aimUntil-t)*1000))
                data.update(aim=seq,x=x,y=y,click=click,aimMs=remaining)
            return data
    def indicate(self,text):
        with self.lock:self.actionTitle=text[:52];self.actionTime=now()
    def point(self,jpg,x,y,click):
        with self.lock:
            if self.aim and self.aim[4] and not click and now()<self.aimUntil:return
            self.aimSeq+=1;self.aim=(self.aimSeq,jpg,x,y,click);self.aimUntil=now()+(1.0 if click else .46)
    def clear_aim(self):
        with self.lock:self.aim=None
    def target(self,i):
        with self.lock:
            if self.aim and self.aim[0]==i and now()<self.aimUntil:return self.aim[1]
            return None
    def command(self,event,source):
        with self.lock:
            t=now();actual=self.actual()
            if not self.alive:return '控制已停止'
            if event=='status':
                return self.say('Skydive · '+LABEL.get(actual,'状态未知'))
            if event=='stop':
                self.pending=0
                if self.changing=='start':self.stopAfterStart=True;return self.say('已请求退出')
                if self.changing=='stop':return '正在退出'
                if actual=='off':return self.say('Skydive 已关闭')
                self.changing='stop';self.thread(self.switch,'stop')
                return '正在退出 Skydive'
            if self.started and not self.trusted:return self.say('请在 Mac 授权 Orbit Voice Bridge')
            if actual=='muted':return self.say('已静音。请先说「小花退出」再启动')
            if event not in ('start','confirm') or self.changing:return '请等待开关完成'
            if actual=='unknown':return self.say('状态未知，已阻止启动')
            if actual=='on':return self.say('Skydive 已在聆听')
            if self.output and source=='voice':return self.say('播放期间暂不开启')
            if event=='start':
                self.source=source;self.pending=t+12;self.earliest=t+.48
                return '请确认启动'
            if self.source!=source or t>=self.pending or t<self.earliest:return self.say('没有待确认的启动请求')
            self.pending=0;self.stopAfterStart=False;self.changing='start'
            self.thread(self.switch,'start')
            return '正在启动 Skydive'
    def switch(self,op):
        want='on' if op=='start' else 'off'
        try:
            response=self.execute('listen' if op=='start' else 'quit')
            deadline=now()+(4 if response in ('requested','already','opened','exited','absent') else 1)
            while now()<deadline and self.alive:
                if self.actual()==want and (want=='on' or now()-self.lastChange>.9):break
                if op=='start' and self.stopAfterStart:break
                time.sleep(.12)
            with self.lock:
                if response=='needsAccess':self.trusted=False
                if self.actual()==want:
                    self.say('Skydive 正在聆听' if want=='on' else 'Skydive 已退出',2.3)
                elif want=='off':self.say('未确认退出，请在 Mac 检查',8)
                else:self.say({'needsAccess':'请在 Mac 授权 Orbit Voice Bridge','missing':'未找到受信任的 Skydive','launchFailed':'请在 ChatGPT 中检查 Skydive'}.get(response,'尚未确认聆听，请检查 Mac 上的 Skydive'),7)
        except Exception:
            with self.lock:self.say('操作未确认，请检查 Mac',6)
        finally:
            with self.lock:
                self.changing=''
                if op=='start' and self.stopAfterStart:
                    self.stopAfterStart=False;self.changing='stop';self.thread(self.switch,'stop')
    def voice(self,enabled):
        with self.lock:
            self.wanted=enabled
            if not enabled:
                self.cut()
                self.failures=0;self.retryAt=0;self.audioError=False;self.voiceError=''
                self.mic='off'
    def _voice_failure(self,reason):
        # Called under lock. Neither a reader EOF nor the next headset probe
        # may bypass the retry budget or carry a confirmation across helpers.
        self.cut()
        self.voiceError=reason if reason in VOICE_ERRORS else 'ANALYSIS'
        self.audioError=True;self.failures+=1;self.retryAt=0
        if self.voiceError not in VOICE_MANUAL and self.failures<=len(VOICE_DELAYS):
            self.retryAt=now()+VOICE_DELAYS[self.failures-1]
    def _voice_health(self,t):
        if not self.rec:return
        if t-max(self.lastAudio,self.probe)>2.3:
            self.cut()
        elif not self.ready and t-self.spawned>15:
            self._voice_failure('START_TIMEOUT')
        elif self.audioSince is not None and t-max(self.audioSince,self.lastLevel)>3:
            self._voice_failure('BACKPRESSURE')
    @staticmethod
    def _reap(p):
        try:
            try:p.wait(timeout=1)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait(timeout=1)
        except (OSError,subprocess.TimeoutExpired):pass
    def cut(self):
        with self.lock:
            if self.source=='voice':self.pending=0
            proc=self.rec;self.rec=None;self.ready=False;self.lastAudio=-100;self.probe=-100
            self.q=None;self.meter=0;self.audioSince=None;self.lastLevel=-100
            if proc:
                if proc.poll() is None:
                    try:proc.terminate()
                    except OSError:pass
                self.thread(self._reap,proc)
    def pause(self):
        with self.lock:
            self.pending=0;self.aim=None;self.task='';self.actionTitle='';self.feedback='';self.cut()
    def receive(self,b):
        with self.lock:
            if not self.alive or not self.wanted:return False
            t=now()
            # Let the reader drain any final error code before a new probe.
            if self.rec is not None and self.rec.poll() is not None:return False
            self._voice_health(t)
            # A zero-byte preflight after PCM starts denotes a new recorder.
            # Discard the previous stream and its pending voice confirmation.
            if self.audioSince is not None and (not b or t-self.lastAudio>=1.25):
                self._voice_failure('PCM_INPUT')
                return False
            if not b:
                if self.voiceError and (not self.retryAt or t<self.retryAt):return False
                self.probe=t
                if not self.rec:
                    try:
                        self.rec=subprocess.Popen([str(ROOT/'VoiceCommands')],stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                                           stderr=subprocess.DEVNULL,bufsize=0)
                    except (FileNotFoundError,PermissionError):
                        self._voice_failure('NO_HELPER');return False
                    except OSError:
                        self._voice_failure('ANALYSIS');return False
                    self.spawned=t;self.retryAt=0;self.voiceError=''
                    self.q=queue.Queue(7);self.ready=False;self.audioError=False
                    self.thread(self.pipe,self.rec,self.q);self.thread(self.listen,self.rec)
                return self.ready
            if not self.ready or not self.rec or len(b)!=4800:return False
            try:self.q.put_nowait(b)
            except queue.Full:self._voice_failure('BACKPRESSURE');return False
            if self.audioSince is None:self.audioSince=t
            self.lastAudio=t
            return True
    def pipe(self,p,q):
        try:
            while self.alive and p is self.rec:
                try:b=q.get(timeout=.5)
                except queue.Empty:continue
                if p is not self.rec:break
                view=memoryview(b)
                while view:
                    n=p.stdin.write(view)
                    if not n:raise OSError('short write')
                    view=view[n:]
                del view
                del b
        except (OSError,ValueError):pass
        finally:
            try:p.stdin.close()
            except OSError:pass
    def listen(self,p):
        reason='ANALYSIS'
        try:
            while self.alive and self.rec is p:
                raw=p.stdout.readline(80)
                if not raw.endswith(b'\n'):break
                line=raw[:-1].decode('ascii')
                with self.lock:
                    if p is not self.rec or not self.wanted:return
                    if line.startswith('error:'):
                        reason=line[6:];break
                    if line=='ready':
                        self.ready=True
                    elif line.startswith('level:') and self.ready and self.audioSince is not None:
                        value=float(line[6:])
                        if not 0<=value<=1:break
                        self.meter=value;self.lastLevel=now()
                        # A helper that announces ready then dies is still a failure.
                        if self.lastLevel-self.audioSince>=15:self.failures=0
                    elif (line in ('start','stop','confirm','status') and self.ready
                          and now()-min(self.lastAudio,self.lastLevel)<1 and p.poll() is None):
                        self.command(line,'voice')
        except (OSError,ValueError):pass
        finally:
            with self.lock:
                if p is self.rec:self._voice_failure(reason)
            try:p.stdout.close()
            except OSError:pass
    def shutdown(self):
        with self.lock:
            self.alive=False;self.voice(False)
            for p in self.scopes:
                if p.poll() is None:p.terminate()
