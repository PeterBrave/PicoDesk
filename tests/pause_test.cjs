// Controller unit test. No browser or network. Feed only simulated local events.
'use strict';
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const file=n=>fs.readFileSync(require('node:path').join(__dirname,'..',n),'utf8');
const html=file('index.html');
const src=html.split('<script>')[1].split('</script>')[0].replace(/\/\*([A-Z]+)_MODULE\*\//g,(_,n)=>file(n.toLowerCase().replace(/^cast$/,'cast')+'.js')).replace(/poll\(\);\s*$/,'');
let ts=25,posts=[],last;
const keys=[];
const el=()=>({classList:{add(){},remove(){},toggle(){}},style:{},setAttribute(){},removeAttribute(){},append(){},addEventListener(){},
  getContext(){return {}},setPointerCapture(){},replaceChildren(){},getBoundingClientRect(){return {left:0,top:0,width:100,height:100,right:100,bottom:100}},
  querySelectorAll(){return []},querySelector(){return el()},hidden:false,showModal(){this.open=true},close(){this.open=false}});
const elements=Object.fromEntries([...html.matchAll(/ id="(\w+)"/g)].map(m=>[m[1],el()]));
const ctx=vm.createContext({
  document:{hidden:false,getElementById:id=>elements[id],querySelectorAll:()=>[],
    querySelector:q=>q==='dialog[open]'?Object.values(elements).find(x=>x.open):el(),
    createElement:el,addEventListener(type,fn){if(type==='keydown')keys.push(fn)}},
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

// Keep the actual pause handler and network payload. Skip unrelated layout work.
run('render=()=>{}; resetFeed=()=>{}; placeholder=()=>{}; live=()=>{}; poll=async()=>{}');
function esc(extra={}) {
  const e={key:'Escape',preventDefault(){this.defaultPrevented=true},...extra};
  keys.forEach(fn=>fn(e));
  return !!e.defaultPrevented;
}
(async()=>{
  for(const id of ['launcher','metrics','companion']){
    elements[id].showModal();
    assert.equal(esc(),false,'Escape must reach the dialog');
    elements[id].close();
    assert.equal(esc({repeat:true}),false);
  }
  assert.equal(esc({isComposing:true}),false);
  assert.equal(run('paused'),false);
  assert.equal(posts.length,0);
  assert.equal(esc(),true);
  await run('control');
  assert.deepEqual(posts,[{op:'pause',source:'escape'}]);
  await run('resume()');
  assert.equal(run('paused'),false);
  assert.equal(posts[1].op,'resume');
  run("halt('remote')");
  assert.equal(posts.length,2,'another tab must not send a duplicate pause');
  await run('resume()');
  run('device={online:false,captionWanted:true,captions:false,nativeInstalled:false};companionStatus(false)');
  assert.equal(elements.captions.disabled,false);
  assert.equal(elements.captions.textContent,'停止回复同步');
  await elements.captions.onclick();
  assert.deepEqual(posts.at(-1),{op:'captions',enabled:false});
  assert.equal(run('device.captionWanted'),false);
  run('device={online:true,nativeInstalled:true,orbInstalled:false,skyControl:false,captureInstalled:false};companionStatus(true)');
  assert.equal(elements.readerTip.hidden,false);
  assert.equal(elements.followTitle.textContent,'原生字幕');
  assert.equal(elements.skyControls.hidden,true);
  assert.equal(elements.captions.disabled,true);
  assert.match(elements.replyTip.textContent,/--captions/);
  assert.equal(elements.note.disabled,false);
  run('device.captureInstalled=true;companionStatus(true)');
  assert.equal(elements.captions.disabled,false);
  run('device.orbInstalled=true;companionStatus(true)');
  assert.equal(elements.skyControls.hidden,true);
  assert.match(elements.replyTip.textContent,/--orbit/);
  run('device.skyControl=true;companionStatus(true)');
  assert.equal(elements.readerTip.hidden,true);
  assert.equal(elements.followTitle.textContent,'Orbit 随行');
  assert.equal(elements.skyControls.hidden,false);
  run('device.awake=true;device.commandHelper=false;companionStatus(true)');
  assert.equal(elements.voiceArm.disabled,true);
  run('device.commandHelper=true;companionStatus(true)');
  assert.equal(elements.voiceArm.disabled,false);
  console.log('PASS dialogs, Escape, key repeat, remote pause, offline switch');
})().catch(e=>{console.error(e);process.exitCode=1});
