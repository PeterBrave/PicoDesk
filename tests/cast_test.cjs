'use strict';
const assert=require('node:assert/strict');
const env=new EventTarget();
let at=10,nextId=0,intervals=new Map(),canvasClears=0;
Object.defineProperties(globalThis,{
  navigator:{configurable:true,value:{userActivation:{isActive:true},mediaDevices:{}}},
  isSecureContext:{value:true,writable:true},
  performance:{value:{now:()=>at},configurable:true},
  innerWidth:{value:800},innerHeight:{value:600},
  location:{value:{origin:'http://127.0.0.1'}},
  window:{value:env}
});
globalThis.setInterval=fn=>{intervals.set(++nextId,fn);return nextId};
globalThis.clearInterval=id=>intervals.delete(id);
const tick=ms=>{at+=ms;for(const fn of intervals.values())fn()};
globalThis.document=Object.assign(new EventTarget(),{hidden:false,createElement(type){
  assert.equal(type,'canvas');
  let level;
  return {getContext(){return {drawImage(v){level=v.brightness},getImageData(){return {data:Uint8Array.of(level,level,level,255)}},clearRect(){canvasClears++;level=0}}}};
}});
let config,pending=[];
navigator.mediaDevices.setCaptureHandleConfig=c=>config=c;
navigator.mediaDevices.getDisplayMedia=opts=>{
  assert.equal(opts.audio,false);
  for (const key of ['systemAudio','windowAudio','monitorTypeSurfaces','selfBrowserSurface','surfaceSwitching'])
    assert.equal(opts[key],'exclude');
  return new Promise((resolve,reject)=>pending.push({resolve,reject}));
};
function mockStream(surface,audio=false,own=false) {
  const video=Object.assign(new EventTarget(),{readyState:'live',muted:false,
    stop(){this.readyState='ended'},getSettings:()=>({displaySurface:surface}),
    getCaptureHandle:()=>own?{handle:config.handle}:null});
  const mic={stop(){this.stopped=true}};
  return Object.assign(new EventTarget(), {video,mic,active:true,getVideoTracks:()=>[video],
    getAudioTracks:()=>audio?[mic]:[],getTracks:()=>audio?[video,mic]:[video]});
}
require('../cast.js');
const flush=()=>new Promise(resolve=>setImmediate(resolve));
const run=async()=>{
  const v=Object.assign(new EventTarget(),{
    visible:true,paused:true,brightness:200,srcObject:null,
    requestVideoFrameCallback(fn){this.callback=fn;return 1},
    cancelVideoFrameCallback(){this.callback=null},
    play(){this.paused=false;return Promise.resolve()},
    pause(){this.paused=true}, checkVisibility(){return this.visible},
    getBoundingClientRect(){return {left:0,top:0,right:100,bottom:100,height:100,width:100}},
    frame(n){at+=40;this.callback(at,{presentedFrames:n,width:1200,height:700})}
  });
  const stops=[],frames=[];
  let ready=0;
  const x=makeCast(v,{onReady:()=>ready++,onFrame:(...info)=>frames.push(info),onStop:m=>stops.push(m)});
  async function choose(stream) {
    x.start();assert.equal(pending.length,1);pending.shift().resolve(stream);await flush();
  }
  function ended(s){
    assert.equal(s.video.readyState,'ended');assert.equal(v.srcObject,null);assert.equal(intervals.size,0);
    assert.equal(config.handle,'');
  }
  navigator.userActivation.isActive=false;x.start();assert.equal(pending.length,0);assert.match(stops.pop(),/点击/);
  navigator.userActivation.isActive=true;isSecureContext=false;x.start();assert.equal(pending.length,0);assert.match(stops.pop(),/不支持/);isSecureContext=true;
  x.start();x.start();assert.equal(pending.length,1);pending.shift().reject({name:'NotAllowedError'});await flush();
  assert.match(stops.pop(),/取消/);
  for (const s of [mockStream('monitor'),mockStream(undefined),mockStream('browser',false,true),mockStream('window',true)]){
    await choose(s);ended(s);assert.match(stops.pop(),/请选择/);if(s.getAudioTracks().length)assert(s.mic.stopped);
  }
  assert.equal(ready,0);
  let s=mockStream('window');await choose(s);assert.equal(ready,1);assert.equal(v.srcObject,s);
  v.frame(1);assert.deepEqual(frames[0],[1200,700,at]);v.frame(1);assert.equal(frames.length,1);
  document.hidden=true;v.frame(2);tick(6000);assert.equal(frames.length,1);assert.equal(stops.length,0);
  document.hidden=false;document.dispatchEvent(new Event('visibilitychange'));
  v.visible=false;v.frame(3);v.visible=true;s.video.muted=true;v.frame(4);assert.equal(frames.length,1);s.video.muted=false;
  v.frame(5);assert.equal(frames.length,2);assert(canvasClears>0);
  x.stop();ended(s);assert.equal(stops.length,0);
  x.start();const outdated=pending.shift();x.stop();
  const next=mockStream('browser');await choose(next);assert.equal(ready,2);
  const previous=mockStream('window');outdated.resolve(previous);await flush();assert.equal(previous.video.readyState,'ended');
  assert.equal(v.srcObject,next);assert.equal(stops.length,0);
  next.video.dispatchEvent(new Event('ended'));ended(next);assert.match(stops.pop(),/结束/);
  x.start();x.stop();pending.shift().reject({name:'NotAllowedError'});await flush();assert.equal(stops.length,0);
  s=mockStream('window');await choose(s);tick(3999);assert.equal(stops.length,0);tick(2);ended(s);assert.match(stops.pop(),/4 秒/);
  s=mockStream('window');v.brightness=0;await choose(s);
  for(let i=0;i<101;i++){v.frame(i);tick(0);if(!v.srcObject)break}
  ended(s);assert.equal(frames.length,2);assert.match(stops.pop(),/黑屏/);
  s=mockStream('window');await choose(s);s.video.getSettings=()=>({displaySurface:'monitor'});tick(200);
  ended(s);assert.match(stops.pop(),/请选择/);
  s=mockStream('window');await choose(s);env.dispatchEvent(new Event('pagehide'));ended(s);
  assert.equal(stops.length,0);assert.equal(pending.length,0);
  console.log('PASS gesture, no-audio, surface allowlist, self-tab exclusion, cancellation, visible-frame accounting, stale picker, user stop, stall, black frames, source swap, pagehide');
};
run().catch(e=>{console.error(e);process.exitCode=1});
