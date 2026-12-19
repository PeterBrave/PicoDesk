// Local, one-way preview. Call start() directly from the trusted button handler.
// Assign no capture streams or handlers outside this instance. stop() is silent.
globalThis.makeCast = function makeCast(videoDOM, {
  onReady = () => {}, onFrame = () => {}, onStop = () => {}
} = {}) {
  const v = videoDOM;
  const wrongSource = '请选择单独的 PICO 投屏窗口或投屏标签页，不能共享整个屏幕或本页。';
  const unsupported = '浏览器不支持安全窗口预览，请改用原来的画面模式。';
  const noPicture = '投屏已黑屏或停滞 4 秒，请检查投屏窗口或切回原来的画面模式。';
  const ended = '窗口共享已结束，已停止预览。';
  let active = null;

  function drop(stream) {
    for (const t of stream?.getTracks() || []) {
      try { t.stop(); } catch (_) {}
    }
  }
  function stop() {
    const s = active;
    if (!s) return;
    active = null;
    clearInterval(s.timer);
    if (s.frame != null) v.cancelVideoFrameCallback(s.frame);
    for (const remove of s.cleanup) remove();
    if (s.stream && v.srcObject === s.stream) {
      v.pause();
      v.srcObject = null;
    }
    drop(s.stream);
    if (s.marker) {
      try { s.devices.setCaptureHandleConfig({exposeOrigin:false,handle:'',permittedOrigins:[]}); } catch (_) {}
    }
    s.stream = s.probe = s.track = null;
  }
  function fail(s,message) {
    if (active !== s) return;
    stop();
    onStop(message);
  }
  function listen(s,target,type,fn) {
    target.addEventListener(type,fn);
    s.cleanup.push(() => target.removeEventListener(type,fn));
  }
  function visible() {
    if (document.hidden || v.hidden || v.isConnected === false) return false;
    if (v.checkVisibility && !v.checkVisibility({opacityProperty:true,visibilityProperty:true,contentVisibilityAuto:true}))
      return false;
    const box = v.getBoundingClientRect();
    return box.width > 0 && box.height > 0 && box.bottom > 0 && box.right > 0 &&
      box.left < innerWidth && box.top < innerHeight;
  }
  function valid(s) {
    let type;
    try {
      type = s.track.getSettings().displaySurface;
      if (type === 'window') return true;
      if (type !== 'browser') return false;
      // Some browsers silently ignore the selfBrowserSurface hint. Require a
      // same-origin capture-handle check before allowing a tab in those cases.
      if (!s.marker || typeof s.track.getCaptureHandle !== 'function') return false;
      return s.track.getCaptureHandle()?.handle !== s.marker;
    } catch (_) { return false; }
  }

  function black(s,now) {
    // Probe only luminance, four times per second. Immediately clear the tiny
    // private drawing surface; never retain pixels, encode them or export them.
    if (now < s.checkAt) return s.dark;
    s.checkAt = now + 250;
    const c = s.probe;
    try {
      c.drawImage(v,0,0,24,14);
      const bytes = c.getImageData(0,0,24,14).data;
      let bright = 0;
      for (let i=0;i<bytes.length;i+=4) {
        const l = (bytes[i]*54 + bytes[i+1]*183 + bytes[i+2]*19) / 256;
        bright = Math.max(bright,l);
      }
      s.dark = bright < 12;
      return s.dark;
    } finally { c.clearRect(0,0,24,14); }
  }

  function install(s,stream) {
    if (s !== active) { drop(stream); return; }
    s.stream = stream;
    const tracks = stream.getVideoTracks();
    if (tracks.length !== 1 || stream.getAudioTracks().length) return fail(s,wrongSource);
    s.track = tracks[0];
    if (s.track.readyState !== 'live') return fail(s,ended);
    if (!valid(s)) return fail(s,wrongSource);
    const probe = document.createElement('canvas');
    probe.width = 24;
    probe.height = 14;
    s.probe = probe.getContext('2d',{willReadFrequently:true});
    if (!s.probe) return fail(s,unsupported);
    listen(s,s.track,'ended',() => fail(s,ended));
    listen(s,stream,'inactive',() => fail(s,ended));
    listen(s,stream,'addtrack',() => fail(s,wrongSource));
    listen(s,s.track,'capturehandlechange',() => { if (!valid(s)) fail(s,wrongSource); });
    listen(s,v,'error',() => fail(s,'无法显示投屏，请切回原来的画面模式。'));
    listen(s,document,'visibilitychange',() => { s.goodAt=performance.now(); s.checkAt=0; });
    v.muted = true;
    v.playsInline = true;
    v.srcObject = stream;
    s.goodAt=performance.now();
    s.checkAt=0;
    // The caller may need to show a previously hidden video before playback.
    onReady();
    if (active !== s) return;
    function frame(now,metadata) {
      if (active !== s) return;
      s.frame = null;
      try {
        const w = metadata.width || v.videoWidth, h = metadata.height || v.videoHeight;
        const seq = metadata.presentedFrames;
        if (visible() && w>0 && h>0 && !v.paused && !s.track.muted &&
            (seq == null || seq !== s.lastSeq) && !black(s,now)) {
          s.goodAt=now;
          s.lastSeq=seq;
          onFrame(w,h,now);
        }
      } catch (_) { return fail(s,unsupported); }
      if (active === s) s.frame = v.requestVideoFrameCallback(frame);
    }
    s.frame = v.requestVideoFrameCallback(frame);
    s.timer = setInterval(() => {
      if (active !== s) return;
      if (s.track.readyState !== 'live' || !stream.active || v.srcObject !== stream) return fail(s,ended);
      if (!valid(s)) return fail(s,wrongSource);
      if (!document.hidden && performance.now()-s.goodAt >= 4000) fail(s,noPicture);
    },200);
    Promise.resolve(v.play()).catch(() => fail(s,'浏览器阻止了投屏播放，请重新选择窗口。'));
  }

  function start() {
    if (active) return;
    const devices=navigator.mediaDevices;
    if (!globalThis.isSecureContext || !devices?.getDisplayMedia ||
        !v?.requestVideoFrameCallback || !v.cancelVideoFrameCallback) return onStop(unsupported);
    if (!navigator.userActivation?.isActive) return onStop('请直接点击按钮选择 PICO 投屏窗口。');
    const s = {devices,cleanup:[]};
    active = s;
    listen(s,window,'pagehide',stop);
    // Limit the temporary, random self-capture marker to this origin only.
    try {
      if (devices.setCaptureHandleConfig && location.origin !== 'null') {
        const marker = crypto.randomUUID();
        devices.setCaptureHandleConfig({exposeOrigin:false,handle:marker,permittedOrigins:[location.origin]});
        s.marker=marker;
      }
    } catch (_) { /* Standalone application windows remain available. */ }
    let request;
    try {
      // No await before getDisplayMedia. The picker consumes transient activation.
      request = devices.getDisplayMedia({
        video:{displaySurface:'window',frameRate:{ideal:30,max:60}},
        audio:false,systemAudio:'exclude',windowAudio:'exclude',
        monitorTypeSurfaces:'exclude',selfBrowserSurface:'exclude',
        preferCurrentTab:false,surfaceSwitching:'exclude'
      });
    } catch (_) { return fail(s,unsupported); }
    Promise.resolve(request).then(
      stream => install(s,stream),
      err => fail(s, ['NotAllowedError','AbortError'].includes(err?.name)
        ? '已取消或未允许窗口共享。' : '无法共享窗口，请检查 Mac 投屏和浏览器权限。')
    ).catch(() => fail(s,unsupported));
  }
  return {start, stop};
};
