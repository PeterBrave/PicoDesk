package local.picodesk.orb;
import android.app.*;
import android.content.*;
import android.graphics.PixelFormat;
import android.hardware.display.DisplayManager;
import android.os.*;
import android.provider.Settings;
import android.view.*;

public final class PinService extends Service {
    WindowManager wm; OrbView orb;
    public static volatile PicoMic mic;
    private int generation;
    private final Handler guard=new Handler(Looper.getMainLooper());
    private final Runnable checkOverlay=new Runnable(){
        @Override public void run(){
            if(!Settings.canDrawOverlays(PinService.this)){remove();stopSelf();return;}
            guard.postDelayed(this,1000);
        }
    };
    @Override public IBinder onBind(Intent intent){return null;}
    @Override public int onStartCommand(Intent intent,int flags,int startId){
        if(intent==null || "close".equals(intent.getAction())){stopSelf();return START_NOT_STICKY;}
        ResultReceiver ready=intent.getParcelableExtra("ready",ResultReceiver.class);
        String key=intent.getStringExtra("viewkey");intent.removeExtra("viewkey");
        try{
            if(!Settings.canDrawOverlays(this)||key==null||!key.matches("[0-9a-f]{48}"))throw new SecurityException();
            NotificationManager nm=getSystemService(NotificationManager.class);
            nm.createNotificationChannel(new NotificationChannel("captions","随行字幕",NotificationManager.IMPORTANCE_LOW));
            PendingIntent quit=PendingIntent.getService(this,1,new Intent(this,PinService.class).setAction("close"),
                PendingIntent.FLAG_IMMUTABLE|PendingIntent.FLAG_UPDATE_CURRENT);
            boolean listen=intent.getBooleanExtra("voice",false) && !OrbFeed.control.isEmpty()
                && checkSelfPermission(android.Manifest.permission.RECORD_AUDIO)==android.content.pm.PackageManager.PERMISSION_GRANTED;
            Notification n=new Notification.Builder(this,"captions").setSmallIcon(R.drawable.signal)
                .setContentTitle("Orbit 随行").setContentText(listen?"USB 本地语音口令 · 断线停麦，点按停止":"通过 USB 接收字幕，点按停止")
                .setContentIntent(quit).setOngoing(true).setOnlyAlertOnce(true).build();
            remove();
            int type=android.content.pm.ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE;
            if(listen){
                try {
                    startForeground(42,n,type|android.content.pm.ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE);
                    // Wait for this exact feed to confirm a live, opted-in session.
                    mic=new PicoMic(this,key);
                } catch (SecurityException denied) {
                    Notification silent=new Notification.Builder(this,"captions").setSmallIcon(R.drawable.signal)
                        .setContentTitle("Orbit 随行").setContentText("麦克风不可用 · 仅接收字幕，点按停止")
                        .setContentIntent(quit).setOngoing(true).setOnlyAlertOnce(true).build();
                    startForeground(42,silent,type);
                }
            } else startForeground(42,n,type);
            guard.postDelayed(checkOverlay,1000);
            // The PICO compositor links a new overlay to a transient parent if the
            // launcher still has a container. Let that container go away first.
            int ticket=++generation;
            boolean left=intent.getBooleanExtra("left",false);
            if(ready!=null)ready.send(1,null);
            new Handler(getMainLooper()).postDelayed(()->{
                if(ticket==generation) attach(key,left);
            },780);
        }catch(RuntimeException ex){
            android.util.Log.w("PicoDeskPin",ex.getClass().getSimpleName());
            remove();if(ready!=null)ready.send(0,null);stopSelf();
        }
        return START_NOT_STICKY;
    }
    private void attach(String key,boolean left){
        try{
            if(!Settings.canDrawOverlays(this)){stopSelf();return;}
            int type=WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY;
            Display d=getSystemService(DisplayManager.class).getDisplay(Display.DEFAULT_DISPLAY);
            Context context=createDisplayContext(d).createWindowContext(type,null);
            wm=context.getSystemService(WindowManager.class);
            orb=new OrbView(context,key,true,left);
            orb.quit=this::stopSelf;
            float scale=context.getResources().getDisplayMetrics().density;
            int width=Math.min((int)(430*scale),Math.round(context.getResources().getDisplayMetrics().widthPixels*.62f));
            WindowManager.LayoutParams p=new WindowManager.LayoutParams(width,Math.round(width*190f/430f),type,
                WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE|
                WindowManager.LayoutParams.FLAG_NOT_TOUCH_MODAL,PixelFormat.TRANSLUCENT);
            p.gravity=Gravity.TOP|(left?Gravity.LEFT:Gravity.RIGHT);
            p.alpha=.80f;
            int anchor=Math.round(width*450f/430f)+(int)(scale*24);
            p.y=anchor-p.height;p.x=(int)(scale*40);
            OrbView view=orb;
            view.setSizeListener(height->{
                if(orb!=view||p.height==height||!view.isAttachedToWindow())return;
                p.height=height;p.y=anchor-height;
                try{wm.updateViewLayout(view,p);}catch(IllegalArgumentException ignored){}
            });
            // Re-create only our own overlay. Do not move another app or
            // reset the user's tracking origin, audio, or foreground task.
            view.onRecenter(()->{
                if(orb!=view||!view.isAttachedToWindow())return;
                int ticket=++generation;
                try{wm.removeViewImmediate(view);}catch(IllegalArgumentException ignored){return;}
                orb=null;
                new Handler(getMainLooper()).postDelayed(()->{
                    if(ticket==generation)attach(key,left);
                },160);
            });
            p.setTitle("PicoDeskCaptions");wm.addView(orb,p);
        }catch(RuntimeException ex){
            android.util.Log.w("PicoDeskPin",ex.getClass().getSimpleName());
            remove();stopSelf();
        }
    }
    private void remove(){
        generation++;
        guard.removeCallbacks(checkOverlay);
        PicoMic current=mic;mic=null;if(current!=null)current.stop();
        if(orb!=null){try{wm.removeViewImmediate(orb);}catch(RuntimeException ignored){}orb=null;}
    }
    @Override public void onDestroy(){remove();stopForeground(STOP_FOREGROUND_REMOVE);super.onDestroy();}
}
