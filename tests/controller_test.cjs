// Controller unit test. No browser or network. Feed only simulated local events.
'use strict';
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const file=n=>fs.readFileSync(require('node:path').join(__dirname,'..',n),'utf8');
const html=file('index.html');
const src=html.split('<script>')[1].split('</script>')[0].replace(/\/\*([A-Z]+)_MODULE\*\//g,(_,n)=>file(n.toLowerCase().replace(/^cast$/,'cast')+'.js')).replace(/poll\(\);\s*$/,'');
let ts=25,posts=[],last;
const el=()=>({classList:{add(){},remove(){},toggle(){}},style:{},setAttribute(){},removeAttribute(){},append(){},addEventListener(){},
  setPointerCapture(){},replaceChildren(){},getBoundingClientRect(){return {left:0,top:0,width:100,height:100,right:100,bottom:100}},
  querySelectorAll(){return []},querySelector(){return el()},hidden:false,showModal(){this.open=true},close(){this.open=false}});
const elements=Object.fromEntries([...html.matchAll(/ id="(\w+)"/g)].map(m=>[m[1],el()]));
const ctx=vm.createContext({
  document:{hidden:false,getElementById:id=>elements[id],querySelectorAll:()=>[],querySelector:()=>el(),createElement:el,addEventListener(){}},
  window:{addEventListener(){}},ResizeObserver:class{observe(){}},performance:{now:()=>ts},
  URL,URLSearchParams,location:{search:''},AbortController,setTimeout:()=>0,clearTimeout(){},matchMedia:()=>({matches:false}),
  fetch:async (url,opt)=>{
    assert.equal(url,'/api/action');
    const data=JSON.parse(opt.body);posts.push(data);
    ts+=data.ms+76;
    last={ok:true,ackMs:ts,queueMs:2,validationMs:54,gateMs:0,gestureMs:data.ms,adbMs:20+data.ms};
    return {ok:true,json:async()=>last}
  }
});
const run=s=>vm.runInContext(s,ctx);
run(src);
const e={isPrimary:true,pointerId:1,button:0,preventDefault(){},clientX:50,clientY:74};
ctx.e=e;
(async()=>{
  run('target=70;mode=70;device={online:true,windows:[{id:70,focused:true}]};frameId="synthetic";updateSwipeButtons()');
  assert.equal(elements.swipeUp.disabled,false);
  await elements.swipeUp.onclick();await elements.swipeDown.onclick();
  assert.deepEqual(posts.map(x=>[x.y,x.y2,x.ms]),[[.74,.26,160],[.26,.74,160]]);
  assert.equal(run('lastReport.adb'),180);
  assert.match(elements.latency.textContent,/236 ms/);
  run('frame.onpointerdown(e)');ts+=1500;run('frame.onpointerup({...e,clientY:26})');await new Promise(setImmediate);
  assert.equal(posts[2].ms,160);assert.equal(run('lastReport.hold'),1500);
  run('device.windows[0].focused=false;updateSwipeButtons()');await elements.swipeUp.onclick();
  assert.equal(elements.swipeUp.disabled,true);
  run("target='fov';updateSwipeButtons()");await elements.swipeDown.onclick();
  assert.equal(posts.length,3);assert.equal(elements.swipes.hidden,true);
  run("device.mouseReady=true;frame.onpointerdown(e);frame.onpointerup(e)");
  assert.equal(run('frozen'),true);assert.equal(posts.length,3);
  run("reportTiming(lastReport,{start:lastReport.ack+28,at:lastReport.reply+370,cap:334,decode:7,paint:1})");
  assert.match(elements.latency.textContent,/370 ms/);
  run('target=70;mode=70;device.windows[0].focused=true;frameId="new";frame.onpointerdown(e)');
  ts+=1500;run('frame.onpointerup({...e,clientY:26,shiftKey:true})');await new Promise(setImmediate);
  assert.equal(posts.at(-1).ms,1200);
  elements.fastSwipe.onclick();
  run('frame.onpointerdown(e)');ts+=670;run('frame.onpointerup({...e,clientY:26})');await new Promise(setImmediate);
  assert.equal(posts.at(-1).ms,670);
  run("target='fov';castStarted=true;usb={session:'a'.repeat(32),fid:'17'};device.mouseReady=true;castAt=performance.now();mouseEnabled=false");
  assert.equal(run('mouseActive()'),false);
  elements.mouse.onclick();
  assert.equal(run('mouseActive()'),true);
  assert.equal(run("tagMouse({op:'mouse'}).videoFrame"),'17');
  assert.equal(await run("send({op:'key',key:'HOME'})"),false);
  ts+=1200;
  assert.equal(run('mouseActive()'),false);
  // A picture by itself does not imply that its layer can take input.
  run("usb=null;castStarted=false;mode=target=70;device.windows[0].focused=false;frame.hidden=false;frameId='target';$('dot').hidden=true;drag=null;hints()");
  const n=posts.length;
  assert.match(elements.hint.textContent,/仅预览/);
  run("frame.onpointerdown(e);frame.onpointerup(e)");
  assert.equal(posts.length,n);assert.equal(run('drag'),null);
  run("device.windows[0].focused=true;hints()");
  assert.match(elements.hint.textContent,/可点按/);
  ctx.fetch=async(url,opts)=>({ok:false,json:async()=>({error:'校验失败'})});
  run('frame.onpointerdown(e);frame.onpointerup(e)');
  await new Promise(setImmediate);
  assert.equal(elements.dot.hidden,true);
  assert.match(elements.hint.textContent,/校验失败/);
  ctx.fetch=async(url,opts)=>{posts.push(JSON.parse(opts.body));return {ok:true,json:async()=>({ok:true,ackMs:10})}};
  run('frame.onpointerdown(e);frame.onpointerup(e)');
  assert.equal(elements.dot.hidden,true);
  await new Promise(setImmediate);
  assert.equal(elements.dot.hidden,false);
  assert.equal(posts.length,n+1);
  assert.equal(posts.at(-1).op,'tap');
  console.log('PASS unfocused preview, failed tap, single confirmed tap');
  console.log('PASS 160 ms fast swipe, Shift original drag, toggle, focus, FOV, timings')
})().catch(e=>{console.error(e);process.exitCode=1});
