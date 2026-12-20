// The byte stream is read independently from image decode. Only keep the newest
// complete JPEG if the renderer falls behind. No media is stored on disk.
globalThis.PicoFrames=(()=>{
  class Parser {
    constructor() {
      this.head=new Uint8Array(8);
      this.dst=this.head;
      this.pos=0;
      this.decode=new TextDecoder('utf-8',{fatal:true});
    }
    *read(data){
      for(let at=0;at<data.length;){
        const n=Math.min(this.dst.length-this.pos,data.length-at);
        this.dst.set(data.subarray(at,at+n),this.pos);this.pos+=n;at+=n;
        if(this.pos!==this.dst.length)continue;
        this.pos=0;
        if(this.dst===this.head){
          const h=new DataView(this.head.buffer);
          this.meta=h.getUint32(0);
          this.size=h.getUint32(4);
          if(this.meta<2||this.meta>1024||this.size<4||this.size>12000000)throw Error('预览包长度无效');
          this.dst=new Uint8Array(this.meta+this.size);
          continue;
        }
        const fields=JSON.parse(this.decode.decode(this.dst.subarray(0,this.meta)));
        const bytes=this.dst.subarray(this.meta);
        if(!/^[a-f0-9]{20}$/.test(fields['X-Frame-Id']) ||
           !['X-Frame-Start','X-Capture-Ms','X-Ready-Ms'].every(k=>Number.isFinite(Number(fields[k]))) ||
           bytes[0]!==255 || bytes[1]!==216 || bytes.at(-2)!==255 || bytes.at(-1)!==217)
          throw Error('预览包格式无效');
        this.dst=this.head;
        fields['Content-Length']=bytes.length;
        yield {headers:{get:k=>fields[k]},blob:()=>new Blob([bytes],{type:'image/jpeg'})};
      }
    }
  }
  class Latest {
    constructor(reader,controller){
      this.reader=reader;this.controller=controller;
      this.dropped=0;
      this.pump();
    }
    async pump(){
      const parser=new Parser();
      try{
        while(!this.closed){
          const {done,value}=await this.reader.read();
          if(done)throw Error('连续预览已结束');
          for(const frame of parser.read(value)){
            if(this.closed)return;
            if(this.wait){
              const w=this.wait;this.wait=null;w.resolve(frame);
            }else{
              if(this.last)this.dropped++;
              this.last=frame;
            }
          }
        }
      }catch(e){this.stop(e)}
    }
    next(){
      if(this.closed)return Promise.reject(this.closed);
      if(this.last){const v=this.last;this.last=null;return Promise.resolve(v)}
      if(this.wait)return Promise.reject(Error('重复读取'));
      return new Promise((resolve,reject)=>{this.wait={resolve,reject}});
    }
    stop(error=Error('已停止预览')){
      if(this.closed)return;
      this.closed=error;
      this.wait?.reject(error);this.wait=null;this.last=null;
      this.controller.abort();
      this.reader.cancel().catch(()=>{});
    }
  }
  return {Parser,Latest};
})();
