package local.picodesk.orb;

import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.os.SystemClock;
import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.*;

/** USB loopback only. Aim is a Mac-supplied thumbnail, never a headset capture. */
public final class OrbFeed {
    public static volatile String control="";
    private final String commandKey=control;
    private final OrbView parent;
    private final boolean full;
    private final String key;
    private final OrbLink link=new OrbLink();
    private final PicoMic mic;
    private volatile ScheduledExecutorService worker;
    private boolean confirmPanel,missingMic;
    private volatile boolean powerBusy;
    private String version="",windowTag="";
    private long windowEpoch=-1;
    OrbFeed(String key,boolean full,OrbView parent){
        this.parent=parent;
        this.key=key;this.full=full;
        mic=full?PinService.mic:null;
    }
    private HttpURLConnection connect(String route)throws IOException{
        HttpURLConnection h=(HttpURLConnection)new URL("http://127.0.0.1:8788/view/"+route).openConnection(Proxy.NO_PROXY);
        h.setRequestProperty("X-View-Key",key);h.setRequestProperty("X-Orb-Command",commandKey);
        h.setInstanceFollowRedirects(false);h.setConnectTimeout(1100);h.setReadTimeout(1500);h.setUseCaches(false);
        return h;
    }
    void requestVoice(){power(confirmPanel?"confirm":"start");}
    void power(String choice){
        if(powerBusy || worker==null || !link.live() || commandKey.isEmpty())return;
        long ticket=link.epoch();
        powerBusy=true;
        new Thread(()->{
            HttpURLConnection h=null;
            try{
                if(worker==null||!link.current(ticket))return;
                h=connect("power");h.setRequestMethod("POST");h.setDoOutput(true);
                byte[] msg=choice.getBytes(StandardCharsets.US_ASCII);
                h.setFixedLengthStreamingMode(msg.length);
                try(OutputStream out=h.getOutputStream()){
                    if(worker!=null&&link.current(ticket))out.write(msg);
                }
                h.getResponseCode();
            }catch(IOException ignored){}finally{if(h!=null)h.disconnect();powerBusy=false;}
        },"OrbPower").start();
    }
    void start(){
        if(worker!=null)return;
        if(key==null || !key.matches("[a-f0-9]{48}") || !commandKey.matches("[a-f0-9]{48}")){
            parent.linkLost(this,"请在 Mac 上重新打开悬浮球",true);
            return;
        }
        final ScheduledExecutorService run=Executors.newScheduledThreadPool(3);
        worker=run;
        run.scheduleWithFixedDelay(()->window(run),0,94,TimeUnit.MILLISECONDS);
        run.scheduleWithFixedDelay(()->poll(run),0,160,TimeUnit.MILLISECONDS);
    }
    void stop(){
        ScheduledExecutorService old=worker;worker=null;
        link.finish();
        if(mic!=null)mic.stop();
        if(old!=null)old.shutdownNow();
    }
    private void window(ScheduledExecutorService run){
        long ticket=link.epoch();
        if(worker!=run||!link.current(ticket))return;
        if(windowEpoch!=ticket){windowTag="";windowEpoch=ticket;}
        HttpURLConnection h=null;
        try{
            h=connect("window");
            if(!windowTag.isEmpty())h.setRequestProperty("If-None-Match",windowTag);
            int code=h.getResponseCode();
            if(code==304)return;
            if(code!=200)throw new IOException();
            Bitmap image=decode(h,1500000,2200,1360,"image/png");
            windowTag=etag(h);
            parent.post(()->{if(worker==run&&link.current(ticket))parent.setMacWindow(image);});
        }catch(IOException | RuntimeException e){
            if(!windowTag.isEmpty())parent.post(()->{if(worker==run&&link.current(ticket))parent.setMacWindow(null);});
            windowTag="";
        }finally{if(h!=null)h.disconnect();}
    }
    private void aim(ScheduledExecutorService run,long id,float x,float y,boolean click,long expires){
        if(worker!=run || !link.currentAim(id,expires,SystemClock.elapsedRealtime()))return;
        HttpURLConnection h=null;
        Bitmap frame=null;
        try{
            h=connect("aim?id="+id);
            h.setConnectTimeout(260);h.setReadTimeout(320);
            if(h.getResponseCode()==200)frame=decode(h,85000,1280,1280,"image/jpeg");
        }catch(IOException | RuntimeException ignored){
            // A thumbnail is optional. Never interrupt captions or replay an input.
        }finally{if(h!=null)h.disconnect();}
        Bitmap image=frame;
        parent.post(()->{
            if(worker==run && link.currentAim(id,expires,SystemClock.elapsedRealtime()))
                parent.receiveAim(this,image,x,y,click,expires);
        });
    }
    private void poll(ScheduledExecutorService run){
        long sent=SystemClock.elapsedRealtime();
        if(worker!=run || !link.due(sent))return;
        HttpURLConnection h=null;
        try{
            h=connect("orb");
            h.setRequestProperty("X-Orb-Mic",mic==null?(missingMic?"blocked":"off"):mic.status());
            h.setRequestProperty("X-Orb-Mode",full?"overlay":"shared");
            if(!version.isEmpty())h.setRequestProperty("If-None-Match",version);
            int code=h.getResponseCode();
            if(code==401 || code==403)throw new SecurityException();
            if(code!=200 && code!=204 && code!=304)throw new IOException();
            String encoded=h.getHeaderField("X-Orb-Session");
            if(encoded==null)throw new SecurityException();
            if(encoded.length()>5000)throw new IOException();
            org.json.JSONObject obj=new org.json.JSONObject(new String(android.util.Base64.decode(encoded,android.util.Base64.NO_WRAP),StandardCharsets.UTF_8));
            String state=obj.optString("state","unknown"),hint=obj.optString("hint",""),task=obj.optString("task","");
            boolean live=!"offline".equals(state);
            boolean pending="pending".equals(state) && "panel".equals(obj.optString("pendingSource"));
            boolean wanted=obj.optBoolean("wanted",false);
            String voiceState=obj.optString("voiceState","");
            boolean canListen=wanted && !"retry".equals(voiceState) && !"error".equals(voiceState);
            boolean ready=obj.optBoolean("listening",false);
            String kind=h.getHeaderField("X-Orb-Kind");
            Bitmap image=null;
            String text="";
            if(code!=304 && live){
                if("jpeg".equals(kind))image=decode(h,12582912,4096,4096,"image/jpeg");
                else if("text".equals(kind) || "status".equals(kind))
                    text=new String(read(h,16384), StandardCharsets.UTF_8).trim();
                else if(!"idle".equals(kind))throw new IOException();
            }
            if(worker!=run)return;
            missingMic=full && live && wanted && mic==null;
            version=!live?"":code==304?version:etag(h);
            link.respond(live);
            long ticket=link.epoch();
            long id=obj.optLong("aim",0);
            boolean click=obj.optBoolean("click",false);
            double x=obj.optDouble("x",Double.NaN),y=obj.optDouble("y",Double.NaN);
            boolean fetch=link.accept(id,x,y,click,obj.optLong("aimMs",click?1000:460),sent,SystemClock.elapsedRealtime());
            boolean hide=!link.hasAim();
            final Bitmap current=image;
            final String body=text;
            parent.post(()->{
                if(worker!=run || link.epoch()!=ticket)return;
                confirmPanel=live && pending;
                if(mic!=null){
                    if(live && canListen && parent.allowMic())mic.start();
                    else mic.stop();
                }
                parent.receiveState(this,state,hint,task,ready);
                if(hide)parent.receiveAim(this,null,0,0,false,0);
                if(live && code!=304)parent.receiveReply(this,current,body,"status".equals(kind));
            });
            if(fetch){
                long expires=link.deadline();
                run.execute(()->aim(run,id,(float)x,(float)y,click,expires));
            }
        }catch(Exception e){
            if(worker!=run)return;
            boolean expired=e instanceof SecurityException;
            version="";link.failed(SystemClock.elapsedRealtime(),expired);
            long ticket=link.epoch();
            boolean terminal=link.done();
            if(mic!=null)mic.stop();
            String reason=expired?"配对已过期，请从 Mac 重新打开":terminal?"连接已断开，请从 Mac 重新打开":"USB 连接中断，正在重连…";
            parent.post(()->{
                if(worker!=run || ticket!=link.epoch())return;
                confirmPanel=false;
                parent.linkLost(this,reason,terminal);
            });
            if(terminal)run.shutdownNow();
        }finally{if(h!=null)h.disconnect();}
    }
    private static String etag(HttpURLConnection h){
        String id=h.getHeaderField("ETag");
        return id!=null && id.matches("\"[0-9a-f]{16,64}\"")?id:"";
    }
    private static Bitmap decode(HttpURLConnection h,int max,int width,int height,String mime)throws IOException{
        byte[] b=read(h,max);
        BitmapFactory.Options o=new BitmapFactory.Options();
        o.inJustDecodeBounds=true;BitmapFactory.decodeByteArray(b,0,b.length,o);
        if(!mime.equals(o.outMimeType) || o.outWidth<1 || o.outHeight<1 ||
                o.outWidth>width || o.outHeight>height)throw new IOException();
        o.inJustDecodeBounds=false;o.inSampleSize=Math.max(o.outWidth,o.outHeight)>2600?2:1;
        Bitmap image=BitmapFactory.decodeByteArray(b,0,b.length,o);
        if(image==null)throw new IOException();
        return image;
    }
    private static byte[] read(HttpURLConnection h,int max)throws IOException{
        if(h.getContentLengthLong()>max)throw new IOException();
        try(InputStream in=h.getInputStream();ByteArrayOutputStream out=new ByteArrayOutputStream()){
            byte[] buffer=new byte[8192];int n;
            while((n=in.read(buffer))!=-1){
                if(out.size()+n>max || Thread.currentThread().isInterrupted())throw new IOException();
                out.write(buffer,0,n);
            }
            return out.toByteArray();
        }
    }
}
