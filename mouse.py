"""A temporary external mouse. Android unregisters it at EOF."""
import json,subprocess,threading,time,math,os
from device import Problem,adb
REGISTER=dict(id=1,command='register',name='PicoDesk Mouse',vid=55,pid=41,bus='usb',
 configuration=[dict(type='UI_SET_EVBIT',data=['EV_KEY','EV_REL']),dict(type='UI_SET_KEYBIT',data=['BTN_LEFT','BTN_RIGHT','BTN_MIDDLE']),dict(type='UI_SET_RELBIT',data=['REL_X','REL_Y','REL_WHEEL'])])
class Mouse:
    def __init__(self):
        self.lock=threading.RLock();self.p=None;self.ts=-10;self.lastMove=-100;self.active=False
    def send(self,msg):
        if self.p is None or self.p.poll() is not None:raise Problem('系统鼠标没有连接。')
        try:
            packet=(json.dumps(msg)+'\n').encode()
            if self.p.stdin.write(packet)!=len(packet):raise OSError('Mouse transport busy')
        except (OSError,ValueError):self.close();raise Problem('鼠标连接中断。')
    def connect(self,dev):
        with self.lock:
            if self.p and self.p.poll() is None:return self.active
            if time.monotonic()-self.ts<6:return False
            self.ts=time.monotonic();self.active=False
            self.p=subprocess.Popen([adb,'-s',dev.serial,'shell','-T','uinput','-'],stdin=subprocess.PIPE,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,bufsize=0)
            os.set_blocking(self.p.stdin.fileno(),False)
            self.send(REGISTER)
            for _ in range(7):
                time.sleep(.1)
                if 'PicoDesk Mouse' in dev.call('shell',"dumpsys input | grep 'PicoDesk Mouse' | head -2"):
                    self.active=True;break
            if not self.active:self.close()
            return self.active
    def close(self):
        with self.lock:
            p=self.p;self.p=None;self.active=False;self.lastMove=-100
            if p:
                try:p.stdin.close();p.wait(.65)
                except Exception:
                    try:p.terminate()
                    except OSError:pass
    def event(self,*values):
        self.send(dict(id=1,command='inject',events=[*values,0,0,0]))
    def handle(self,d):
        with self.lock:
            if not self.active:raise Problem('请等待系统鼠标连接')
            if d['op']=='mouseClick':
                self.event(1,272,1)
                time.sleep(.045)
                self.event(1,272,0)
                return '已按头显中的鼠标位置单击'
            if d['op']=='mouseWheel':
                v=d.get('dy')
                if v not in (-1,1):raise Problem('滚动方向无效')
                self.event(2,8,int(v));return ''
            dx,dy=d.get('dx'),d.get('dy')
            if not all(type(x) in (int,float) and math.isfinite(x) and abs(x)<=250 for x in (dx,dy)):raise Problem('位移过大。')
            count=max(1,min(5,math.ceil(max(abs(dx),abs(dy))/30)))
            x=y=0
            for i in range(1,count+1):
                nx=round(dx*i/count);ny=round(dy*i/count)
                self.event(2,0,nx-x,2,1,ny-y);x,y=nx,ny
                if i<count:time.sleep(.005)
            self.lastMove=time.monotonic()
            return ''
