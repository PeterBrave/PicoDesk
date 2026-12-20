"""One explicit MediaProjection session. Nothing is written to disk.

The browser is authenticated separately on the control port. The app can only
publish to an already requested session with its single-use pairing ticket.
"""
import re
import secrets
import socket
import select
import struct
import threading
from collections import deque
from time import monotonic
from device import Problem

PACKAGE = 'local.picodesk.video'
LIMIT = 4 * 1024 * 1024
HEADER = struct.Struct('>IBQ')
NAL = re.compile(b'\x00\x00\x00?\x01')
KEY_WAIT = 45
STALL = 5


def packet(data, key, codec, seq):
    """Convert one MediaCodec output to a length-prefixed WebCodecs chunk."""
    if not data.startswith(b'\x00\x00\x00\x01'):
        if data.startswith(b'\x00\x00\x01'):
            data=b'\x00'+data
        else:raise ValueError('invalid start code')
    if key:
        nalus = {data[m.end()] & 31: m.end() for m in NAL.finditer(data) if m.end()<len(data)}
        if not {7,8,5} <= nalus.keys():raise ValueError('missing parameter set or IDR')
        at=nalus[7]+1
        if at+3>len(data):raise ValueError('incomplete SPS')
        codec=b'avc1.'+data[at:at+3].hex().encode('ascii')
    if not codec:return None,None
    fid=str(seq).encode('ascii')
    meta=bytes((key,len(codec),len(fid)))+codec+fid
    return codec,struct.pack('>I',len(data)+len(meta))+meta+data


class Session:
    def __init__(self,owner):
        self.owner=owner
        self.ticket=secrets.token_hex(24)
        self.consumer=False
        self.peer=None
        self.started=monotonic()
        self.last=0.
        self.frames=deque()
        self.recent=deque(maxlen=48)
        self.actions=deque(maxlen=96)
        self.size=0
        self.needs_key=True


class USBVideo:
    def __init__(self):
        self.cv=threading.Condition()
        self.active=None
        self.cancelled=deque(maxlen=64)

    def stop(self,s=None,owner=None):
        with self.cv:
            if owner is not None:
                if not re.fullmatch('[0-9a-f]{32}',owner):raise Problem('视频会话编号无效',400)
                self.cancelled.append(owner)
            if s is None:s=self.active
            if s is None or s is not self.active:return
            if owner is not None and s.owner!=owner:return
            self.active=None
            s.frames.clear()
            s.ticket=None
            self.cv.notify_all()
            if s.peer:
                try:s.peer.shutdown(socket.SHUT_RDWR)
                except OSError:pass

    def expire(self,live):
        with self.cv:
            s=self.active
            if not s:return
            if not live or self._stale(s):self.stop(s)

    @staticmethod
    def _stale(s):
        t=monotonic()
        return (t-s.last>STALL if s.last else t-s.started>KEY_WAIT) or (not s.consumer and t-s.started>12)

    def reserve(self,owner):
        if not isinstance(owner,str) or not re.fullmatch('[0-9a-f]{32}',owner):
            raise Problem('视频会话编号无效',400)
        with self.cv:
            if owner in self.cancelled:raise Problem('共享已取消。',409)
            if self.active:raise Problem('已有共享会话，请先结束。')
            self.active=Session(owner)
            return self.active

    def fresh(self,owner,fid):
        with self.cv:
            s=self.active
            if not s or s.owner!=owner or not s.consumer or not s.peer:return False
            return any(fid==ident and monotonic()-when<1.1 for ident,when in reversed(s.recent))

    def publish(self,h):
        ticket=h.headers.get('X-Video-Ticket','')
        if (h.command!='POST' or h.headers.get('Content-Type')!='application/octet-stream'
                or h.headers.get('Transfer-Encoding') or h.headers.get('Content-Length')
                or not re.fullmatch('[0-9a-f]{48}',ticket)):
            raise Problem('视频连接请求无效',403)
        with self.cv:
            s=self.active
            if not s or not s.ticket or not secrets.compare_digest(s.ticket,ticket) or self._stale(s):
                raise Problem('视频配对无效',403)
            s.ticket=None
            s.peer=h.connection
        h.close_connection=True
        try:
            h.connection.settimeout(STALL)
            h.wfile.write(b'HTTP/1.1 200 OK\r\nCache-Control: no-store\r\nConnection: close\r\n\r\n')
            codec=None
            seq=0
            while True:
                header=h.rfile.read(HEADER.size)
                if len(header)!=HEADER.size:return
                n,key,_pts=HEADER.unpack(header)
                if n==key==_pts==0 and codec:
                    with self.cv:
                        if self.active is not s:return
                        s.last=monotonic()
                        if not s.frames and not s.needs_key:
                            s.frames.append(b'\0'*4)
                            s.size+=4
                            self.cv.notify_all()
                    continue
                if not 4<=n<=LIMIT or key not in (0,1):return
                data=h.rfile.read(n)
                if len(data)!=n:return
                seq+=1
                codec,body=packet(data,key,codec,seq)
                if body is None:continue
                with self.cv:
                    if self.active is not s:return
                    s.last=monotonic()
                    # Drop a complete GOP on backpressure. Never send a delta
                    # frame whose reference was lost to a slow browser.
                    if key or len(s.frames)>=4 or s.size+len(body)>2*LIMIT:
                        s.frames.clear()
                        s.size=0
                        s.needs_key=True
                    if key:s.needs_key=False
                    if not s.needs_key:
                        s.recent.append((str(seq),s.last))
                        s.frames.append(body)
                        s.size+=len(body)
                        self.cv.notify_all()
        except (ValueError,OSError):pass
        finally:self.stop(s)

    def watch(self,h):
        owner=h.headers.get('X-Video-Session')
        with self.cv:
            s=self.active
            if not s or s.owner!=owner or s.consumer or self._stale(s):
                raise Problem('请重新请求 USB 视频。',409)
            s.consumer=True
        try:
            h.begin_stream()
            while not select.select([h.connection],[],[],0)[0]:
                with self.cv:
                    if self.active is not s or self._stale(s):return
                    if not s.frames:
                        self.cv.wait(.3)
                        continue
                    body=s.frames.popleft()
                    s.size-=len(body)
                h.wfile.write(body)
        except OSError:pass
        finally:self.stop(s)
