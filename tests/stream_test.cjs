// node tests/stream_test.cjs
// Synthetic packets, promises and a manual clock. No fetch, sockets, real video or timers.
'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {join} = require('node:path');
const vm = require('node:vm');
const {Blob} = require('node:buffer');
const {TextDecoder} = require('node:util');

function load(name, mocks = {}) {
  const env = vm.createContext({TextDecoder, Blob, DOMException, ...mocks});
  vm.runInContext(readFileSync(join(__dirname, '..', name), 'utf8'), env, {filename:name});
  return env;
}
const {Parser, Latest} = load('fastview.js').PicoFrames;
const {Packets} = load('orbvideo.js').OrbVideo;
const settle = () => new Promise(resolve => setImmediate(resolve));
function u32(value) {
  const buf = Buffer.alloc(4);
  buf.writeUInt32BE(value);
  return buf;
}
const id = n => n.toString(16).padStart(20, '0');
const image = n => Buffer.from([255, 216, 0, n, 128, 255, 217]);
function jpeg(n, extra = {}, body = image(n)) {
  const meta = Buffer.from(JSON.stringify({
    'X-Frame-Id':id(n), 'X-Capture-Ms':'180', 'X-Ready-Ms':'2',
    'X-Frame-Start':String(n + 0.25), fixture:'测试', ...extra
  }));
  return Buffer.concat([u32(meta.length), u32(body.length), meta, body]);
}
function split(packet, size, feed) {
  const values = [];
  for (let pos = 0; pos < packet.length; pos += size)
    values.push(...feed(packet.subarray(pos, pos + size)));
  return values;
}

test('JPEG parser handles fragmented headers, UTF-8, multiple images and partial tails', async () => {
  const wire = Buffer.concat([jpeg(1), jpeg(2), jpeg(3)]);
  for (const size of [1, 3, 8, 23, wire.length]) {
    const parser = new Parser();
    const frames = split(wire, size, part => parser.read(part));
    assert.equal(frames.length, 3);
    for (const [i, frame] of frames.entries()) {
      assert.equal(frame.headers.get('X-Frame-Id'), id(i+1));
      assert.equal(frame.headers.get('X-Frame-Start'), String(i+1.25));
      assert.equal(frame.headers.get('fixture'), '测试');
      const blob = frame.blob();
      assert.equal(blob.type, 'image/jpeg');
      assert.equal(frame.headers.get('Content-Length'), blob.size);
      assert.deepEqual(Buffer.from(await blob.arrayBuffer()), image(i+1));
    }
  }
  const parser = new Parser();
  assert.equal([...parser.read(jpeg(7).subarray(0, -1))].length, 0);
  assert.equal([...parser.read(Buffer.from([217]))][0].headers.get('X-Frame-Id'), id(7));
});

test('JPEG parser rejects oversized lengths, bad metadata, invalid UTF-8 and missing JPEG markers', () => {
  for (const [meta, bytes] of [[1, 4], [1025, 4], [4, 3], [4, 12000001]])
    assert.throws(() => [...new Parser().read(Buffer.concat([u32(meta), u32(bytes)]))], /长度/);
  for (const bad of [
    jpeg(1, {'X-Frame-Id':'invalid'}), jpeg(1, {'X-Ready-Ms':'NaN'}),
    jpeg(1, {'X-Capture-Ms':'Infinity'}), jpeg(1, {'X-Frame-Start':undefined}),
    jpeg(1, {}, image(1).subarray(1)), jpeg(1, {}, image(1).subarray(0,-1)),
    Buffer.concat([u32(2), u32(7), Buffer.from([255, 0]), image(1)])
  ]) assert.throws(() => [...new Parser().read(bad)]);
});

// Feed one read at a time, failing on unexpected concurrent reads.
class Reader {
  constructor() { this.cancelled = this.released = 0; }
  read() {
    assert.equal(this.pending, undefined);
    return new Promise(resolve => { this.pending = resolve; });
  }
  push(value) {
    const next = this.pending;
    this.pending = undefined;
    assert.ok(next);
    next({done:value === undefined, value});
  }
  async cancel() { this.cancelled++; if (this.pending) this.push(); }
  releaseLock() { this.released++; }
}

test('Latest gives one frame to its waiter, drops superseded frames, and cancels once', async () => {
  const reader = new Reader(), ctrl = new AbortController();
  const latest = new Latest(reader, ctrl);
  const first = latest.next();
  await assert.rejects(latest.next(), /重复/);
  reader.push(Buffer.concat([jpeg(1), jpeg(2), jpeg(3), jpeg(4)]));
  assert.equal((await first).headers.get('X-Frame-Id'), id(1));
  assert.equal((await latest.next()).headers.get('X-Frame-Id'), id(4));
  assert.equal(latest.dropped, 2);
  const pending = assert.rejects(latest.next(), /停止/);
  latest.stop();
  latest.stop();
  await pending;
  assert.equal(reader.cancelled, 1);
  assert.equal(ctrl.signal.aborted, true);
  await assert.rejects(latest.next(), /停止/);
});

test('Latest rejects a truncated EOF, invalid packet or cancelled cached frame', async () => {
  for (const bad of [true, false]) {
    const reader = new Reader(), ctrl = new AbortController();
    const latest = new Latest(reader, ctrl);
    const result = assert.rejects(latest.next(), bad ? /格式/ : /结束/);
    reader.push(bad ? jpeg(1, {'X-Frame-Id':'x'}) : jpeg(1).subarray(0, 5));
    if (!bad) { await settle(); reader.push(); }
    await result;
    assert.ok(ctrl.signal.aborted);
    assert.equal(reader.cancelled, 1);
  }
  const reader = new Reader(), latest = new Latest(reader, new AbortController());
  reader.push(jpeg(5));
  await settle();
  latest.stop();
  await assert.rejects(latest.next(), /停止/);
});

const beat = u32(0);
function video(n, key = false) {
  const codec = Buffer.from('avc1.42001f'), fid = Buffer.from(String(n));
  const payload = Buffer.concat([Buffer.from([Number(key), codec.length, fid.length]), codec,
    fid, Buffer.from([0, 0, 0, 1, key ? 0x65 : 0x41, n])]);
  return Buffer.concat([u32(payload.length), payload]);
}

test('USB heartbeat is a zero-length packet, including across byte boundaries', () => {
  const wire = Buffer.concat([beat, video(1,true), beat, beat, video(2), beat]);
  for (const size of [1, 3, 4, 13, wire.length]) {
    const packets = new Packets();
    const frames = split(wire, size, part => packets.feed(part));
    assert.deepEqual(frames.map(x => x && x.frameId), [null, '1', null, null, '2', null]);
    assert.equal(frames[1].key, true);
    assert.equal(frames[4].key, false);
    assert.equal(frames[4].codec, 'avc1.42001f');
    assert.deepEqual([...frames[4].data], [0,0,0,1,0x41,2]);
  }
  for (const n of [1, 9, 0xffffffff]) assert.throws(() => [...new Packets().feed(u32(n))], /长度/);
  const broken = video(1, true);
  broken[broken.length-3] = 0;
  assert.throws(() => [...new Packets().feed(broken)], /起始码/);
});

function playback() {
  let time = 0, tick, draw, decoded = 0, released = 0, stall = false;
  const reader = new Reader(), frames = [];
  class Decoder {
    static async isConfigSupported() { return {supported:true}; }
    constructor(callbacks) { this.callbacks = callbacks; this.decodeQueueSize = 0; }
    configure() {}
    decode({timestamp}) {
      decoded++;
      if (!stall) this.callbacks.output({timestamp, displayWidth:32, displayHeight:18, close(){released++;}});
    }
    close() { this.state = 'closed'; }
  }
  const {OrbVideo} = load('orbvideo.js', {
    VideoDecoder:Decoder, EncodedVideoChunk:class { constructor(v) { Object.assign(this, v); } },
    performance:{now:() => time}, setInterval(fn){tick=fn;return 1;}, clearInterval(){tick=null;},
    requestAnimationFrame(fn){draw=fn;return 1;}, cancelAnimationFrame(){draw=null;}
  });
  const response = {ok:true, body:{getReader:() => reader}};
  const canvas = {getContext:() => ({drawImage(){}})};
  const done = OrbVideo.play(response, canvas, {firstMs:1000, stallMs:500, onFrame:f => frames.push(f)});
  return {
    reader, frames, done, check(t){time=t;tick();}, stall(){stall=true;},
    async feed(t, bytes) {time=t;reader.push(bytes);await settle();if(draw){const f=draw;draw=null;f();}},
    counts:() => [decoded, released]
  };
}

test('heartbeat cannot replace the first picture, inflate FPS or conceal a stalled decoder', async () => {
  const empty = playback();
  await empty.feed(900, beat);
  const first = assert.rejects(empty.done, /关键帧/);
  empty.check(1001);
  await first;
  assert.deepEqual(empty.counts(), [0, 0]);
  const active = playback();
  await active.feed(10, video(1,true));
  await active.feed(400, beat);
  active.check(800); // Static image with a live sender.
  await active.feed(810, beat);
  assert.deepEqual(active.frames.map(f => f.count), [1]);
  assert.deepEqual(active.counts(), [1, 1]);
  active.stall();
  await active.feed(820, video(2));
  await active.feed(1200, beat);
  const end = assert.rejects(active.done, /停滞/);
  active.check(1311);
  await end;
  assert.equal(active.reader.released, 1);
  assert.deepEqual(active.counts(), [2, 1]);
  assert.equal(active.frames.length, 1);
});

function pointer() {
  const timers = new Map(), encodes = [], sent = [], draws = [];
  let time = 0, next = 0;
  const state = {enabled:true, stream:1, fid:id(1)};
  const img = {complete:true,naturalWidth:1920,naturalHeight:1080};
  const {makeAim} = load('pointer.js', {
    setTimeout(fn, ms){timers.set(++next,{fn, due:time+ms});return next;},
    clearTimeout(n){timers.delete(n);},
    btoa:s => Buffer.from(s,'latin1').toString('base64'),
    document:{createElement(kind){
      assert.equal(kind, 'canvas');
      return {
        getContext:() => ({drawImage(source,x,y,w,h){draws.push([source,x,y,w,h]);}}),
        toBlob(fn,type){assert.equal(type,'image/jpeg');encodes.push(fn);}
      };
    }}
  });
  const aim = makeAim({clock:() => time, eligible:() => state.enabled, current:() => state.stream,
    visibleId:() => state.fid, transmit:data => sent.push({...data})});
  function advance(ms) {
    const until = time + ms;
    for (;;) {
      const entry = [...timers].sort((a,b) => a[1].due - b[1].due)[0];
      if (!entry || entry[1].due > until) break;
      const [key,{due,fn}] = entry;
      timers.delete(key);time=due;fn();
    }
    time=until;
  }
  return {aim,img,state,sent,draws,encodes,advance,
    encode:(blob = new Blob([image(3)])) => encodes.shift()(blob)};
}

test('pointer throttle coalesces motion, tracks the drawn frame and preserves image coordinates', async () => {
  const p = pointer();
  const hover = (x,y) => p.aim.hover(p.img, {x,y}, p.state.fid);
  hover(0,1);
  p.advance(0);
  assert.deepEqual(p.draws[0], [p.img,0,0,376,212]);
  await p.encode();
  assert.deepEqual(p.sent[0], {op:'aim',x:0,y:1,frame:id(1),jpeg:image(3).toString('base64'),click:false});
  hover(.001,.999);
  p.advance(25);
  assert.equal(p.encodes.length, 0);
  hover(.2,.5);
  hover(.7,.1);
  p.state.fid=id(2);
  p.advance(119);
  assert.equal(p.encodes.length, 0);
  p.advance(1);
  await p.encode();
  assert.deepEqual(p.sent.map(v => [v.frame,v.x,v.y]), [[id(1),0,1],[id(2),.7,.1]]);
  hover(.8,.4);
  p.aim.cancel();
  p.advance(500);
  assert.equal(p.encodes.length, 0);
});

test('tap waits for explicit confirmation, keeps its captured coordinates and supersedes hover', async () => {
  const p = pointer();
  p.aim.hover(p.img, {x:.4,y:.5}, id(1));
  p.advance(0);
  p.img.naturalWidth = 540;
  p.img.naturalHeight = 1080;
  const pos = {x:1,y:0}, click = p.aim.tap(p.img, pos, id(2));
  pos.x = .2;
  p.state.fid=id(3);
  assert.deepEqual(p.draws[1], [p.img,0,0,124,248]);
  assert.equal(p.encodes.length, 1);
  assert.equal(p.sent.length, 0);
  p.aim.confirm(click);
  assert.equal(p.encodes.length, 2);
  await p.encode(); // Late hover completion cannot overwrite the click.
  assert.equal(p.sent.length, 0);
  await p.encode();
  assert.deepEqual(p.sent.map(v => [v.click,v.frame,v.x,v.y]), [[true,id(2),1,0]]);
});

test('cancel, new stream, hidden source, late encoding and oversized blobs discard pending pointers', async () => {
  const p = pointer();
  const tap = () => p.aim.tap(p.img, {x:.1,y:.9}, id(1));
  const old = tap();
  p.aim.cancel();
  p.aim.confirm(old);
  const changed = tap();
  p.state.stream++;
  p.aim.confirm(changed);
  p.state.enabled = false;
  assert.equal(tap(), undefined);
  p.state.enabled = true;
  p.img.complete = false;
  assert.equal(tap(), undefined);
  p.img.complete = true;
  assert.equal(p.encodes.length, 0);
  p.aim.confirm(tap());
  await p.encode(new Blob([Buffer.alloc(85001)]));
  p.aim.confirm(tap());
  p.advance(2201);
  await p.encode();
  p.aim.hover(p.img, {x:.4,y:.6}, id(1));
  p.advance(381);
  await p.encode();
  p.aim.confirm(tap());
  let finish;
  const pending = p.encode({size:5, arrayBuffer:() => new Promise(r => {finish=r;})});
  p.aim.cancel();
  finish(new ArrayBuffer(5));
  await pending;
  assert.equal(p.sent.length, 0);
});
