// Streaming WebCodecs receiver for usbvideo.packet(). No fetches of its own.
// await OrbVideo.play(response, canvas, {signal, onFrame({frameId,width,height}){...}})
// Rejects on decode failure, a stalled stream or EOF. AbortError = deliberate stop.
globalThis.OrbVideo = (() => {
  'use strict';
  const canPlay = () => globalThis.isSecureContext !== false &&
    typeof VideoDecoder === 'function' && typeof VideoDecoder.isConfigSupported === 'function' &&
    typeof EncodedVideoChunk === 'function';

  class Packets {
    constructor() {
      this.header = new Uint8Array(4);
      this.bytes = this.header;
      this.used = 0;
      this.text = new TextDecoder('utf-8', {fatal: true});
    }
    *feed(chunk) {
      let pos = 0;
      while (pos < chunk.length) {
        const take = Math.min(chunk.length - pos, this.bytes.length - this.used);
        this.bytes.set(chunk.subarray(pos, pos + take), this.used);
        this.used += take;
        pos += take;
        if (this.used !== this.bytes.length) continue;
        this.used = 0;
        if (this.bytes === this.header) {
          const n = new DataView(this.header.buffer).getUint32(0, false);
          if (!n) { yield null; continue; } // liveness only, never count as a frame
          if (n < 10 || n > 8388608 + 227) throw Error('视频帧长度无效');
          this.bytes = new Uint8Array(n);
          continue;
        }
        const b = this.bytes;
        this.bytes = this.header;
        const endCodec = 3 + b[1], endId = endCodec + b[2];
        if (b[0] > 1 || b[1] > 96 || b[2] > 128 || endId + 5 > b.length)
          throw Error('视频帧头无效');
        const codec = this.text.decode(b.subarray(3, endCodec));
        if (!/^(?:avc1\.[0-9a-f]{6}|hvc1\.[a-z0-9.]{5,80})$/i.test(codec))
          throw Error('视频编码标识无效');
        const frameId = this.text.decode(b.subarray(endCodec, endId));
        const data = b.subarray(endId);
        if (data[0] || data[1] || data[2] || data[3] !== 1) throw Error('视频起始码无效');
        yield {key: !!b[0], data, codec, frameId};
      }
    }
  }

  async function play(response, canvas, opts = {}) {
    const {signal, onFrame, firstMs = 3200, stallMs = 2400, maxQueue = 10} = opts;
    let reader, decoder, error, latest, raf = 0, tick, stopped = false;
    let codec = '', pts = -1, count = 0, last = performance.now();
    const ids = new Map();
    const packets = new Packets();
    const cancel = () => { if (reader) reader.cancel().catch(() => {}); };
    function fail(reason) {
      if (stopped || error) return;
      error = reason instanceof Error ? reason : Error('视频解码失败');
      cancel();
    }
    const abort = () => fail(new DOMException('已停止视频', 'AbortError'));
    try {
      if (signal?.aborted) throw new DOMException('已停止视频','AbortError');
      if (!canPlay()) throw Error('浏览器未提供视频解码接口');
      if (!response?.ok || !response.body) throw Error('未收到视频流');
      const ctx = canvas.getContext('2d', {alpha:false, desynchronized:true});
      if (!ctx) throw Error('无法建立视频画布');
      reader = response.body.getReader();
      signal?.addEventListener('abort', abort, {once:true});
      function draw() {
        raf = 0;
        const frame = latest;
        latest = null;
        if (!frame) return;
        try {
          if (stopped || error) return;
          const {pic, meta} = frame;
          const width = pic.displayWidth, height = pic.displayHeight;
          if (!width || !height || width > 8192 || height > 8192) throw Error('画面尺寸无效');
          if (canvas.width !== width) canvas.width = width;
          if (canvas.height !== height) canvas.height = height;
          ctx.drawImage(pic,0,0,width,height);
          last = performance.now();
          count++;
          if (onFrame) onFrame({...meta,width,height,count});
        } catch (e) { fail(e); }
        finally { frame.pic.close(); }
      }
      function output(pic) {
        const meta = ids.get(pic.timestamp);
        ids.delete(pic.timestamp);
        if (!meta || stopped || error) { pic.close(); return; }
        // Decode every dependency, then keep only the newest presentation frame.
        if (latest) latest.pic.close();
        latest = {pic,meta};
        if (!raf) raf = requestAnimationFrame(draw);
      }
      decoder = new VideoDecoder({output,error:fail});
      tick = setInterval(() => {
        if (performance.now()-last > (count ? stallMs : firstMs))
          fail(Error(count ? '视频流停滞' : '未收到可解码关键帧'));
      }, 200);
      for (;;) {
        const part = await reader.read();
        if (error) throw error;
        if (part.done) throw Error('视频流已结束');
        for (const u of packets.feed(part.value)) {
          if (error) throw error;
          if (u === null) {
            if (count && !ids.size && !latest) last = performance.now();
            continue;
          }
          if (u.codec !== codec) {
            if (!u.key) continue;
            // No description: both H.264 and HEVC chunks are Annex B, not MP4.
            const config = {codec:u.codec, optimizeForLatency:true};
            const support = await VideoDecoder.isConfigSupported(config);
            if (error) throw error;
            if (!support.supported) throw Error('浏览器不支持当前视频编码');
            if (codec) {
              decoder.reset();
              ids.clear();
              if (latest) { latest.pic.close(); latest=null; }
            }
            decoder.configure(config);
            codec=u.codec;
          }
          if (decoder.decodeQueueSize >= maxQueue || ids.size > maxQueue+8)
            throw Error('解码积压，需要新关键帧');
          pts = Math.max(pts + 1,Math.round(performance.now()*1000));
          ids.set(pts,{frameId:u.frameId,id:u.frameId,codec,key:u.key,timestamp:pts});
          decoder.decode(new EncodedVideoChunk({type:u.key?'key':'delta',timestamp:pts,data:u.data}));
        }
      }
    } finally {
      stopped = true;
      clearInterval(tick);
      signal?.removeEventListener('abort',abort);
      if (raf) cancelAnimationFrame(raf);
      if (latest) latest.pic.close();
      if (decoder && decoder.state !== 'closed') decoder.close();
      ids.clear();
      if (reader) { cancel(); reader.releaseLock(); }
      else if (response?.body && !response.body.locked) response.body.cancel().catch(() => {});
    }
  }
  return {canPlay,play,Packets};
})();
