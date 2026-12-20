"""Bounded PICO frame production. One latest JPEG per requested surface, no recordings."""
from contextlib import contextmanager
import secrets, threading, time
from dataclasses import dataclass
from collections import OrderedDict
from device import Problem

@dataclass(frozen=True)
class Shot:
    fid:str
    start:float
    end:float
    jpeg:bytes
    window:object

class Preview:
    def __init__(self,device,period=None):
        self.device=device
        self.cv=threading.Condition()
        self.adapt=period is None
        self.period=.105 if self.adapt else period
        self.epoch=0
        self.current=None
        self.last=None
        self.nextStart=0.
        self.previousStart=-1.
        self.defer=0.
        self.outstanding=0
        self.count=0
        self.errors=0
        self.closed=False
        self.waiter=OrderedDict()
        self.workers=[]
        self.gap=self.period
        self.skips=0
    def _usable(self,w):
        snapshot=self.device.cache
        if not self.device.connected or not snapshot or not snapshot.get('awake'):return False
        return w is None or any(item['sig']==w['sig'] for item in snapshot['windows'])
    def _workers(self):
        if not self.workers:
            self.workers=[threading.Thread(target=self._pump,name='preview-'+str(i),daemon=True) for i in range(2)]
            for thread in self.workers:thread.start()
    def idle(self):
        with self.cv:return not self.waiter and not self.outstanding
    def reset(self,close=False):
        with self.cv:
            self.epoch+=1;self.current=None;self.last=None;self.defer=0
            self.waiter.clear();self.closed|=close;self.cv.notify_all()
    @contextmanager
    def input_priority(self,enabled=True):
        # Do not start speculative captures during validation + injection.
        # Keep existing jobs valid, and never block a stream on a slow swipe.
        if not enabled:
            yield
            return
        with self.cv:
            self.defer=time.monotonic()+.32
        try:
            yield
        finally:
            with self.cv:
                self.defer=0
                # Start the first post-input capture immediately if a slot is
                # free, without colliding with a recently started capture.
                if self.outstanding<2 and self.current!='fov':
                    earliest=self.previousStart+.065 if self.outstanding else 0.
                    self.nextStart=min(self.nextStart,max(time.monotonic(),earliest))
                self.cv.notify_all()
    def _choose(self,now):
        for k,entry in list(self.waiter.items()):
            if entry['until']<now:
                del self.waiter[k]
        if not self.waiter:
            self.last=None;self.current=None
            return
        # Two clients on different surfaces share the device serially. No
        # simultaneous layer and FOV capture, and never two FOV jobs.
        ready=[(k,v) for k,v in self.waiter.items() if v['waiting']>0]
        if self.outstanding and any(k!=self.current for k,_ in ready):return
        selection=next(((k,v) for k,v in ready if k!=self.current and not self.outstanding),None)
        if self.current not in self.waiter or selection:
            if self.outstanding:return
            self.current=(selection or (ready or list(self.waiter.items()))[0])[0]
            self.nextStart=now;self.gap=self.period
            if self.adapt:
                surface=self.waiter[self.current]['w']
                self.gap=.145 if surface and surface['w']>=surface['h'] else .123
        k=self.current;entry=self.waiter[k]
        if self.outstanding>=(1 if k=='fov' or len(ready)>1 else 2):return
        if now<self.nextStart or (k!="fov" and now<self.defer):return
        w=entry['w']
        if not self._usable(w):
            entry['error']='窗口不可用或设备已休眠。';entry['until']=0;self.cv.notify_all()
            return
        self.previousStart=now
        self.nextStart=now+(self.gap if w else 0)
        self.outstanding+=1
        return k,entry,self.epoch
    def _pump(self):
        while True:
            with self.cv:
                while not self.closed:
                    now=time.monotonic()
                    job=self._choose(now)
                    if job:break
                    self.cv.wait(timeout=max(.003,min(.2,self.nextStart-now)) if self.nextStart>now else .2)
                if self.closed:return
            self._capture(*job)
            del job
    def _capture(self,k,entry,epoch):
        w=entry['w'];start=time.monotonic()
        try:jpeg=self.device.screen(w)
        except (Problem,OSError,RuntimeError):jpeg=None
        end=time.monotonic()
        with self.cv:
            self.outstanding-=1;self.cv.notify_all()
            if epoch!=self.epoch or self.waiter.get(k) is not entry or self.closed:return
            if not jpeg:
                self.errors+=1;entry['fail']+=1
                if w:self.gap=min(.30,self.gap+.018)
                self.nextStart=max(self.nextStart,end+.024)
                if entry['fail']>=3:
                    entry['error']='采集暂时失败，正在重试。';entry['until']=0
                return
            if not self._usable(w) or end-start>1.65:
                entry['error']='窗口已变化或画面超时。';entry['until']=0;return
            entry['fail']=0
            if w:
                # Two captures in flight. Aim for about half the recent single
                # capture time, retaining a margin for late or empty responses.
                duration=end-start
                entry['mean']=.78*entry.get('mean',duration)+.22*duration
                floor=max(self.period,min(.168,entry['mean']*.49)) if self.adapt else self.period
                self.gap=max(floor,self.gap-.002)
            old=entry.get('last')
            if old and old.start>=start:self.skips+=1;return
            entry['last']=Shot(secrets.token_hex(10),start,end,jpeg,w)
            self.count+=1
        del jpeg
    def get(self,w,after):
        with self.cv:
            self._workers()
            if self.closed:raise Problem('预览已结束。')
            t=time.monotonic()
            k=w['sig'] if w else 'fov'
            epoch=self.epoch
            entry=self.waiter.get(k)
            if not entry or entry.get('error') or entry['until']<t:
                entry=dict(w=w,until=0,waiting=0,last=None,fail=0)
                self.waiter[k]=entry
            entry['waiting']+=1;entry['until']=max(entry['until'],t+3.3)
            self.cv.notify_all()
            try:
                while True:
                    if self.epoch!=epoch or self.closed:raise Problem('画面已过期。')
                    if entry.get('error'):raise Problem(entry['error'])
                    last=entry['last'];now=time.monotonic()
                    if not self._usable(w):raise Problem('窗口不可用或设备已休眠。')
                    if last and last.fid!=after and (now-last.end<.32 or last.end>t) and (after or last.start>=t):
                        return last
                    if now-t>=3.2:raise Problem('采集超时。',504)
                    self.cv.wait(timeout=max(.001,3.2-(now-t)))
            finally:
                entry['waiting']-=1
                if not entry['waiting']:
                    entry['until']=min(entry['until'],time.monotonic()+(.42 if w else .54))
                self.cv.notify_all()
