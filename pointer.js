// A paired headset can see a reduced copy of the selected app window and an
// image-relative pointer. This is not a raycast or a global spatial cursor.
globalThis.makeAim=({eligible,current,transmit,visibleId,clock=()=>performance.now()})=>{
  let epoch=0, latest=0, last=-Infinity, busy=false, lastPos, queued, timer;
  const valid=(v,t)=>epoch===v&&current()===t&&eligible();
  function cancel(){
    epoch++;latest++;busy=false;lastPos=queued=null;
    clearTimeout(timer);timer=0;last=-Infinity;
  }
  function snapshot(image,p,id){
    const w=image.naturalWidth,h=image.naturalHeight;
    if(!w||!h||!image.complete)return;
    try{
      const k=Math.min(1,376/w,248/h);
      const canvas=document.createElement('canvas');
      canvas.width=Math.max(1,Math.round(w*k));canvas.height=Math.max(1,Math.round(h*k));
      const ctx=canvas.getContext('2d',{alpha:false});
      ctx.drawImage(image,0,0,canvas.width,canvas.height);
      return {canvas,x:p.x,y:p.y,frame:id,v:epoch,t:current(),time:clock()};
    }catch{return null}
  }
  function deliver(s,click){
    if(!s||!valid(s.v,s.t))return;
    const serial=++latest;
    busy=true;
    const release=()=>{if(serial===latest)busy=false};
    try{
      s.canvas.toBlob(async b=>{
        s.canvas.width=s.canvas.height=0;
        try{
          if(!b||b.size>85000||serial!==latest||!valid(s.v,s.t))return;
          const bytes=new Uint8Array(await b.arrayBuffer());
          if(serial!==latest||!valid(s.v,s.t)||clock()-s.time>(click?2200:380))return;
          let raw='';
          for(let i=0;i<bytes.length;i+=8192)raw+=String.fromCharCode(...bytes.subarray(i,i+8192));
          await transmit({op:'aim',x:s.x,y:s.y,frame:s.frame,jpeg:btoa(raw),click});
        }catch{}finally{release()}
      },'image/jpeg',.67);
    }catch{release()}
  }
  function flush(){
    timer=0;
    if(!queued||!eligible()){queued=null;return}
    if(busy){timer=setTimeout(flush,40);return}
    const {image,p,id}=queued;queued=null;
    last=clock();deliver(snapshot(image,p,visibleId?visibleId():id),false);
  }
  return {
    cancel,
    hover(image,p,id){
      if(!eligible()||!id)return;
      if(lastPos&&Math.abs(p.x-lastPos.x)+Math.abs(p.y-lastPos.y)<.008)return;
      lastPos=p;
      queued={image,p,id};
      if(!timer)timer=setTimeout(flush,Math.max(0,145-(clock()-last)));
    },
    tap(image,p,id){
      if(!eligible())return;
      clearTimeout(timer);timer=0;queued=null;lastPos=null;
      return snapshot(image,p,id);
    },
    confirm(s){
      if(s&&valid(s.v,s.t))deliver(s,true);
    }
  };
};
