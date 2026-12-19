package local.picodesk.orb;

import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.*;

/** Pull only the current paired session's caption. There is no camera, gaze or pointer upload. */
public final class OrbFeed {
    public static volatile String control="";
    private final String commandKey=control;
    private final OrbView parent;
    private boolean confirmPanel;
    void requestVoice(){
        power(confirmPanel?"confirm":"start");
    }
    private volatile boolean powerBusy;
    private void auth(HttpURLConnection c){
        c.setRequestProperty("X-View-Key",key);c.setRequestProperty("X-Orb-Command",commandKey);
        c.setInstanceFollowRedirects(false);c.setConnectTimeout(1100);c.setReadTimeout(1500);c.setUseCaches(false);
    }
    void power(String choice){
        if(powerBusy || worker==null || commandKey.isEmpty())return;
        powerBusy=true;
        new Thread(()->{
            HttpURLConnection h=null;
            try{
                h=(HttpURLConnection)new URL("http://127.0.0.1:8788/view/power").openConnection(Proxy.NO_PROXY);
                auth(h);h.setRequestMethod("POST");h.setDoOutput(true);
                byte[] msg=choice.getBytes(StandardCharsets.US_ASCII);
                h.setFixedLengthStreamingMode(msg.length);
                try(OutputStream out=h.getOutputStream()){out.write(msg);}
                h.getResponseCode();
            }catch(IOException ignored){}finally{if(h!=null)h.disconnect();powerBusy=false;}
        },"OrbPower").start();
    }
    private void disconnect(){
        parent.post(()->{if(worker!=null)parent.receiveState(this,"offline","连接中断，无法确认 Skydive 状态","",false);});
    }
    private void metadata(HttpURLConnection h) throws IOException{
        String encoded=h.getHeaderField("X-Orb-Session");
        if(encoded==null || encoded.length()>5000){disconnect();return;}
        try {
            org.json.JSONObject obj=new org.json.JSONObject(new String(android.util.Base64.decode(encoded,android.util.Base64.NO_WRAP),StandardCharsets.UTF_8));
            String state=obj.optString("state","unknown"),hint=obj.optString("hint",""),task=obj.optString("task","");
            boolean ready=obj.optBoolean("listening",false);
            boolean pending="pending".equals(state) && "panel".equals(obj.optString("pendingSource"));
            parent.post(()->{
                if(worker!=null){
                    confirmPanel=pending;
                    parent.receiveState(this,state,hint,task,ready);
                }
            });
        }catch(Exception ignored){disconnect();}
    }
    interface Receiver { void display(Bitmap image,String text,boolean status); }
    private final Receiver receiver;
    private final boolean full;
    private final String key;
    private volatile ScheduledExecutorService worker;
    OrbFeed(String key, boolean full, OrbView parent, Receiver receiver){
        this.parent=parent;
        this.key=key;this.full=full;this.receiver=receiver;
    }
    void start(){
        if(worker!=null)return;
        if(key==null || !key.matches("[a-f0-9]{48}")){
            receiver.display(null,"在 Mac 控制台点「打开悬浮球」配对",true);
            return;
        }
        final ScheduledExecutorService run=Executors.newScheduledThreadPool(2);
        worker=run;
        if(!commandKey.isEmpty())run.scheduleWithFixedDelay(new Runnable(){
            String etag="";
            @Override public void run(){
                if(worker!=run)return;
                HttpURLConnection h=null;
                try{
                    h=(HttpURLConnection)new URL("http://127.0.0.1:8788/view/window").openConnection(Proxy.NO_PROXY);
                    auth(h);
                    if(!etag.isEmpty())h.setRequestProperty("If-None-Match",etag);
                    int code=h.getResponseCode();
                    if(code==304)return;
                    if(code!=200)throw new IOException();
                    byte[] data=read(h,1500000);
                    BitmapFactory.Options opts=new BitmapFactory.Options();opts.inJustDecodeBounds=true;
                    BitmapFactory.decodeByteArray(data,0,data.length,opts);
                    if(!"image/png".equals(opts.outMimeType)||opts.outWidth<1||opts.outWidth>2200||
                            opts.outHeight<1||opts.outHeight>1360)throw new IOException();
                    Bitmap image=BitmapFactory.decodeByteArray(data,0,data.length);
                    if(image==null)throw new IOException();
                    etag=h.getHeaderField("ETag");
                    if(etag==null)etag="";
                    parent.post(()->{if(worker==run)parent.setMacWindow(image);});
                }catch(IOException e){
                    if(!etag.isEmpty())parent.post(()->{if(worker==run)parent.setMacWindow(null);});
                    etag="";
                }finally{if(h!=null)h.disconnect();}
            }
        },0,94,TimeUnit.MILLISECONDS);
        run.scheduleWithFixedDelay(new Runnable(){
            String version="";
            int errors;
            @Override public void run(){
                if(worker!=run)return;
                HttpURLConnection h=null;
                try{
                    h=(HttpURLConnection)new URL("http://127.0.0.1:8788/view/orb").openConnection(Proxy.NO_PROXY);
                    h.setConnectTimeout(1000);h.setReadTimeout(1400);h.setUseCaches(false);
                    h.setInstanceFollowRedirects(false);
                    auth(h);
                    PicoMic client=PinService.mic;
                    h.setRequestProperty("X-Orb-Mic",client==null?"off":client.status());
                    h.setRequestProperty("X-Orb-Mode",full?"overlay":"shared");
                    if(!version.isEmpty())h.setRequestProperty("If-None-Match",version);
                    int code=h.getResponseCode();
                    if(code==401 || code==403)throw new SecurityException();
                    if(code==200||code==204||code==304)metadata(h);
                    if(code==304){errors=0;return;}
                    if(code!=200 && code!=204)throw new IOException();
                    String kind=h.getHeaderField("X-Orb-Kind");
                    String id=h.getHeaderField("ETag");
                    Bitmap image=null;
                    String text="";
                    if("jpeg".equals(kind)){
                        byte[] b=read(h,12582912);
                        BitmapFactory.Options o=new BitmapFactory.Options();
                        o.inJustDecodeBounds=true;BitmapFactory.decodeByteArray(b,0,b.length,o);
                        if(!"image/jpeg".equals(o.outMimeType) || o.outWidth<1 || o.outHeight<1 ||
                            o.outWidth>4096 || o.outHeight>4096)throw new IOException();
                        o.inJustDecodeBounds=false;o.inSampleSize=Math.max(o.outWidth,o.outHeight)>2600?2:1;
                        image=BitmapFactory.decodeByteArray(b,0,b.length,o);
                        if(image==null)throw new IOException();
                    }else if("text".equals(kind) || "status".equals(kind)){
                        text=new String(read(h,16384), StandardCharsets.UTF_8).trim();
                    }else if(!"idle".equals(kind))throw new IOException();
                    errors=0;
                    version=id!=null && id.matches("\"[0-9a-f]{16,64}\"")?id:"";
                    if(worker==run)receiver.display(image,text,"status".equals(kind));
                }catch(Exception e){
                    if(worker!=run)return;
                    version="";disconnect();
                    boolean expired=e instanceof SecurityException;
                    if(++errors==1 || expired)receiver.display(null,expired?"请从 Mac 重新打开悬浮球":"等待 Mac 连接…",true);
                    if(expired || errors==12){if(full)receiver.display(null,"",true);if(expired)run.shutdownNow();}
                }finally{if(h!=null)h.disconnect();}
            }
        },0,205,TimeUnit.MILLISECONDS);
    }
    void stop(){
        ScheduledExecutorService old=worker;worker=null;
        if(old!=null)old.shutdownNow();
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
