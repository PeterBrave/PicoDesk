import time,threading,os,subprocess,secrets,select


class FramePipe:
    """One reader per worker. This shell accepts a fixed screencap command only.
    A random end marker delimits the PICO JPEG and any trailing status text.
    """
    def __init__(self,adb):
        self.adb=adb
        self.job=None
        self.lock=threading.Lock()
    def close(self):
        with self.lock:self._close()
    def _close(self):
        p=self.job;self.job=None
        if p:
            try:
                p.stdin.close()
                p.wait(.15)
            except (OSError,subprocess.TimeoutExpired):p.kill();p.wait()
            p.stdout.close()
    def _request(self,serial,line,limit,timeout):
        with self.lock:
            if not self.job or self.job.poll()!=None or self.serial!=serial:
                self._close()
                self.job=subprocess.Popen([self.adb,'-s',serial,'shell','-T','sh'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,bufsize=0)
                self.serial=serial
            p=self.job
            try:
                tag=secrets.token_hex(18).encode()+b'\n'
                msg=line.encode('ascii')+b'; echo '+tag
                if p.stdin.write(msg)!=len(msg):raise IOError()
                buf=bytearray()
                end=time.monotonic()+timeout
                while not buf.endswith(tag):
                    t=end-time.monotonic()
                    if t<=0 or not select.select([p.stdout],[],[],t)[0]:raise TimeoutError()
                    chunk=os.read(p.stdout.fileno(),128*1024)
                    if not chunk or len(buf)>limit:raise IOError()
                    buf.extend(chunk)
                return bytes(memoryview(buf)[:-len(tag)])
            except (OSError,ValueError):
                self._close()
                raise IOError('USB capture stream interrupted')
    def grab(self,serial,w,h,layer=None):
        size=f'{int(w)}x{int(h)}'
        which=f' --layer-id {int(layer)}' if layer else ''
        r=self._request(serial,'screencap --spatial --size '+size+which+' -j',12_000_000,2)
        stop=r.rfind(b'\xff\xd9')
        if not r.startswith(b'\xff\xd8') or stop<32 or len(r)-stop>2048:raise ValueError('no JPEG in spatial capture')
        return r[:stop+2]
