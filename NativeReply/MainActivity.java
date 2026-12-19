package local.picodesk.reply;

import android.app.*;
import android.content.*;
import android.graphics.*;
import android.graphics.drawable.GradientDrawable;
import android.net.Uri;
import android.os.*;
import android.provider.Settings;
import android.view.*;
import android.widget.*;
import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.*;

public final class MainActivity extends Activity {
    private static final int WHITE=0xfff6f9ff, MUTED=0xffb6c8d9, INK=0xff0b1623, AQUA=0xff71e0c5;
    private String key;
    private TextView info;
    private Button overlay;
    private Caption panel;
    private boolean visible;
    private static boolean valid(String s){ return s!=null && s.matches("[!-~]{1,256}"); }
    private static int dp(Context c,int n){return Math.round(c.getResources().getDisplayMetrics().density*n);}
    private static GradientDrawable card(Context c,int color){
        GradientDrawable d=new GradientDrawable(); d.setColor(color); d.setCornerRadius(dp(c,18)); return d;
    }
    private static TextView label(Context c,String value,int sp,int color){
        TextView v=new TextView(c); v.setText(value); v.setTextSize(sp); v.setTextColor(color);
        v.setGravity(Gravity.CENTER); v.setLineSpacing(0,1.12f); return v;
    }
    private void button(LinearLayout l,String name,boolean accent,View.OnClickListener fn){
        Button b=new Button(this); b.setText(name); b.setTextSize(17); b.setAllCaps(false);
        b.setTextColor(accent?INK:WHITE); b.setBackground(card(this,accent?AQUA:0xff25364b));
        b.setOnClickListener(fn); b.setFilterTouchesWhenObscured(true);
        LinearLayout.LayoutParams p=new LinearLayout.LayoutParams(-1,dp(this,54)); p.topMargin=dp(this,12);
        l.addView(b,p);
    }
    @Override public void onCreate(Bundle state){
        super.onCreate(state);
        if(Build.VERSION.SDK_INT>=33) getOnBackInvokedDispatcher().registerOnBackInvokedCallback(
            android.window.OnBackInvokedDispatcher.PRIORITY_DEFAULT,this::end);
        receive(getIntent());
    }
    @Override protected void onNewIntent(Intent intent){super.onNewIntent(intent);setIntent(intent);receive(intent);}
    private void receive(Intent intent){
        String token=intent.getStringExtra("viewkey");
        intent.removeExtra("viewkey");
        if(valid(token)){key=token;}
        if(panel!=null){panel.stop();panel=null;}
        screen();
    }
    private LinearLayout page(){
        ScrollView scroll=new ScrollView(this); scroll.setFillViewport(true); scroll.setBackgroundColor(INK);
        LinearLayout l=new LinearLayout(this); l.setOrientation(LinearLayout.VERTICAL);l.setGravity(Gravity.CENTER);
        int pad=dp(this,24);
        l.setPadding(pad,dp(this,46),pad,dp(this,44));scroll.addView(l,new ScrollView.LayoutParams(-1,-2));
        setContentView(scroll);return l;
    }
    private void screen(){
        LinearLayout l=page();
        l.addView(label(this,"随行字幕",27,WHITE));
        info=label(this,"",16,MUTED); int m=dp(this,16);info.setPadding(m,m,m,m);l.addView(info);
        overlay=null;
        if(HudService.active) info.setText("悬浮字幕已开启。如未看见字幕，可切换到原生面板。");
        else if(!valid(key)) info.setText("请在电脑控制台重新连接头显，再从电脑启动随行字幕。");
        else info.setText("仅显示本次连接的 Skydive 窗口与电脑发来的文字。悬浮字幕不接收点击。重新打开此应用即可停止。");
        if(valid(key)){
            button(l,"在原生面板中显示",true,v->showPanel());
            button(l,"悬浮字幕",false,v->requestOverlay());
            overlay=(Button)l.getChildAt(l.getChildCount()-1);
            update();
        }
        button(l,"停止并退出",false,v->end());
    }
    private void update(){
        if(overlay!=null)overlay.setText(Settings.canDrawOverlays(this)?"显示悬浮字幕":"申请悬浮窗权限");
    }
    private void requestOverlay(){
        if(!Settings.canDrawOverlays(this)){
            try{
                startActivity(new Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION,Uri.parse("package:"+getPackageName())));
                info.setText("授权后请返回本页，再点「显示悬浮字幕」。");
            }catch(RuntimeException e){info.setText("此系统未开放悬浮窗授权入口，请使用原生面板。");}
            return;
        }
        if(!valid(key))return;
        overlay.setEnabled(false);
        ResultReceiver ready=new ResultReceiver(new Handler(Looper.getMainLooper())){
            @Override protected void onReceiveResult(int status,Bundle b){
                if(isFinishing() || isDestroyed())return;
                if(overlay!=null)overlay.setEnabled(true);
                if(status==1){
                    info.setText("悬浮字幕已开启。如未看见字幕，可切换到原生面板。");
                    if(visible)moveTaskToBack(true);
                }else{info.setText("系统拒绝显示悬浮字幕，请改用原生面板。");}
            }
        };
        try{startForegroundService(new Intent(this,HudService.class).putExtra("viewkey",key).putExtra("ready",ready));}
        catch(RuntimeException e){ready.send(0,null);}
    }
    private void showPanel(){
        stopService(new Intent(this,HudService.class));
        LinearLayout l=page();overlay=null;
        panel=new Caption(this,false);l.addView(panel,new LinearLayout.LayoutParams(-1,-2));panel.start(key);
        button(l,"返回选项",false,v->{panel.stop();panel=null;screen();});
        button(l,"停止并退出",false,v->end());
    }
    private void end(){
        if(panel!=null)panel.stop();
        key=null;stopService(new Intent(this,HudService.class));finishAndRemoveTask();
    }
    @Override protected void onStart(){super.onStart();visible=true;if(panel!=null)panel.start(key);}
    @Override protected void onStop(){visible=false;if(panel!=null)panel.stop();super.onStop();}
    @Override protected void onResume(){
        super.onResume();update();
        if(panel==null && info!=null && !HudService.active && !valid(key))info.setText("请从电脑控制台启动本次连接。");
    }
    @Override protected void onDestroy(){if(panel!=null)panel.stop();super.onDestroy();}
    @Override public void onBackPressed(){end();}

    public static final class HudService extends Service {
        static boolean active;
        private Caption hud;
        private WindowManager wm;
        @Override public IBinder onBind(Intent intent){return null;}
        @Override public int onStartCommand(Intent intent,int flags,int startId){
            if(intent==null || "stop".equals(intent.getAction())){stopSelf();return START_NOT_STICKY;}
            ResultReceiver ready=intent.getParcelableExtra("ready");
            String key=intent.getStringExtra("viewkey");intent.removeExtra("viewkey");
            try{
                if(!Settings.canDrawOverlays(this) || !valid(key))throw new SecurityException();
                NotificationManager nm=getSystemService(NotificationManager.class);
                nm.createNotificationChannel(new NotificationChannel("caption","随行字幕",NotificationManager.IMPORTANCE_LOW));
                int f=PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT;
                PendingIntent open=PendingIntent.getActivity(this,0,new Intent(this,MainActivity.class),f);
                PendingIntent quit=PendingIntent.getService(this,1,new Intent(this,HudService.class).setAction("stop"),f);
                Notification n=new Notification.Builder(this,"caption").setSmallIcon(android.R.drawable.ic_dialog_info)
                    .setContentTitle("随行字幕正在显示").setContentText("点按管理字幕或停止显示")
                    .setContentIntent(open).setOngoing(true).addAction(android.R.drawable.ic_menu_close_clear_cancel,"停止",quit).build();
                startForeground(12,n);
                remove();
                int type=WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY;
                Context c=this;
                if(Build.VERSION.SDK_INT>=30){
                    Display display=getSystemService(android.hardware.display.DisplayManager.class).getDisplay(Display.DEFAULT_DISPLAY);
                    c=createDisplayContext(display).createWindowContext(type,null);
                }
                wm=c.getSystemService(WindowManager.class);
                hud=new Caption(c,true);hud.quit=this::stopSelf;
                int width=Math.min(dp(c,490),Math.round(c.getResources().getDisplayMetrics().widthPixels*.86f));
                WindowManager.LayoutParams lp=new WindowManager.LayoutParams(width,-2,type,
                    WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE|WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE,
                    PixelFormat.TRANSLUCENT);
                lp.gravity=Gravity.TOP|Gravity.CENTER_HORIZONTAL;lp.y=dp(c,32);lp.alpha=.78f;
                lp.setTitle("随行字幕");wm.addView(hud,lp);active=true;hud.start(key);
                if(ready!=null)ready.send(1,null);
            }catch(RuntimeException e){
                remove();if(ready!=null)ready.send(0,null);stopSelf();
            }
            return START_NOT_STICKY;
        }
        void remove(){
            active=false;
            if(hud!=null){
                hud.stop();
                try{wm.removeViewImmediate(hud);}catch(RuntimeException ignored){}
                hud=null;
            }
        }
        @Override public void onDestroy(){remove();stopForeground(STOP_FOREGROUND_REMOVE);super.onDestroy();}
    }

    private static final class Caption extends LinearLayout {
        final ImageView image;
        final TextView message;
        final boolean floating;
        volatile ScheduledExecutorService executor;
        Runnable quit;
        Caption(Context c,boolean floating){
            super(c);this.floating=floating;
            setOrientation(VERTICAL);setGravity(Gravity.CENTER);setBackground(card(c,0xff101e30));
            int p=dp(c,13);setPadding(p,p,p,p);
            TextView title=label(c,"Skydive",14,AQUA);title.setPadding(0,0,0,dp(c,6));addView(title);
            image=new ImageView(c);image.setAdjustViewBounds(true);image.setScaleType(ImageView.ScaleType.FIT_CENTER);
            image.setMaxHeight(dp(c,floating?215:620));image.setVisibility(GONE);addView(image,new LinearLayout.LayoutParams(-1,-2));
            message=label(c,"等待电脑连接…",19,WHITE);
            if(floating){message.setMaxLines(5);message.setEllipsize(android.text.TextUtils.TruncateAt.END);}
            addView(message);
        }
        void start(String key){
            if(executor!=null || !valid(key))return;
            final ScheduledExecutorService run=Executors.newSingleThreadScheduledExecutor();
            executor=run;
            run.scheduleWithFixedDelay(new Runnable(){
                int errors;
                public void run(){
                    if(executor!=run)return;
                    try{
                        byte[] data=read("/view/native",key,6*1024*1024);
                        if(executor!=run)return;
                        String text=new String(read("/view/message",key,65536),StandardCharsets.UTF_8).trim();
                        Bitmap result=decode(data);errors=0;
                        post(()->{if(executor==run)show(result,text);});
                    }catch(Exception e){
                        boolean ended=e instanceof SecurityException || ++errors>=10;
                        post(()->{
                            if(executor!=run)return;
                            show(null,ended?"连接已结束，请从电脑重新启动。":"等待电脑重新连接…");
                            if(ended){stop();if(quit!=null)quit.run();}
                        });
                    }
                }
            },0,350,TimeUnit.MILLISECONDS);
        }
        void show(Bitmap bitmap,String text){
            if(floating && !Settings.canDrawOverlays(getContext())){if(quit!=null)quit.run();return;}
            image.setImageBitmap(bitmap);image.setVisibility(bitmap==null?GONE:VISIBLE);
            message.setText(text.isEmpty()?"等待 Skydive 回复…":text);
            message.setVisibility(text.isEmpty() && bitmap!=null?GONE:VISIBLE);
        }
        void stop(){
            ScheduledExecutorService run=executor;executor=null;if(run!=null)run.shutdownNow();
            image.setImageDrawable(null);message.setText("");
        }
        static Bitmap decode(byte[] data){
            if(data.length==0)return null;
            BitmapFactory.Options opts=new BitmapFactory.Options();opts.inJustDecodeBounds=true;
            BitmapFactory.decodeByteArray(data,0,data.length,opts);
            if(!"image/jpeg".equals(opts.outMimeType) || opts.outWidth<=0 || opts.outHeight<=0 ||
                    opts.outWidth>4096 || opts.outHeight>4096)return null;
            opts.inJustDecodeBounds=false;opts.inSampleSize=Math.max(opts.outWidth,opts.outHeight)>1920?2:1;
            return BitmapFactory.decodeByteArray(data,0,data.length,opts);
        }
        static byte[] read(String path,String key,int limit) throws IOException {
            HttpURLConnection h=(HttpURLConnection)new URL("http://127.0.0.1:8788"+path).openConnection(Proxy.NO_PROXY);
            try{
                h.setConnectTimeout(1100);h.setReadTimeout(1600);h.setUseCaches(false);h.setInstanceFollowRedirects(false);
                h.setRequestProperty("X-View-Key",key);
                int code=h.getResponseCode();
                if(code==204)return new byte[0];
                if(code==401 || code==403)throw new SecurityException();
                if(code!=200 || h.getContentLength()>limit)throw new IOException();
                try(InputStream stream=h.getInputStream();ByteArrayOutputStream bytes=new ByteArrayOutputStream()){
                    byte[] buffer=new byte[8192];int count;
                    while((count=stream.read(buffer))!=-1){
                        if(count+bytes.size()>limit || Thread.currentThread().isInterrupted())throw new IOException();
                        bytes.write(buffer,0,count);
                    }
                    return bytes.toByteArray();
                }
            }finally{h.disconnect();}
        }
    }
}
