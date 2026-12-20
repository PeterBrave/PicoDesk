package local.picodesk.orb.platform;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Typeface;
import android.net.Uri;
import android.os.Bundle;
import android.os.Handler;
import android.os.ResultReceiver;
import android.provider.Settings;
import android.util.Base64;
import android.view.Gravity;
import android.view.View;
import android.widget.*;
import java.net.HttpURLConnection;
import java.net.Proxy;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import local.picodesk.orb.OrbFeed;
import local.picodesk.orb.OrbView;
import local.picodesk.orb.PinService;
import org.json.JSONObject;

/** Android-only host for the same overlay, renderer and USB protocol as OrbitSpatial. */
public final class LaunchActivity extends Activity {
    private static final int RECORD = 786;
    private static final String PAIR = "用 USB 连接 Mac，在 PicoDesk 控制台点「悬浮球」→「打开悬浮球」。";
    private static final String OVERLAY = "允许「显示在其他应用上层」后可悬浮显示。也可用普通窗口看字幕。";
    private Request pending, asking;
    private boolean resumed, checking, window, launching;
    private AlertDialog consent;

    private static final class Request {
        final String key, command;
        final boolean pin, left;
        boolean voice, approved;
        Request(Intent i) {
            key=i.getStringExtra("viewkey");
            command=i.getStringExtra("commandkey");
            pin="pin".equals(i.getStringExtra("presentation"));
            left="left".equals(i.getStringExtra("side"));
            voice="yes".equals(i.getStringExtra("voice"));
        }
    }

    @Override protected void onCreate(Bundle b) {
        super.onCreate(b);
        accept(getIntent());
    }
    @Override protected void onNewIntent(Intent i) {
        super.onNewIntent(i);
        setIntent(i);
        accept(i);
    }
    private void accept(Intent i) {
        if(consent!=null){consent.dismiss();consent=null;}
        pending=null;checking=window=launching=false;
        try {
            if(i!=null && (i.getFlags() & Intent.FLAG_ACTIVITY_LAUNCHED_FROM_HISTORY)==0){
                Request q=new Request(i);
                String mode=i.getStringExtra("presentation");
                if(q.key!=null && q.key.matches("[0-9a-f]{48}") && q.command!=null
                        && q.command.matches("[0-9a-f]{48}") && (q.pin || "window".equals(mode)))
                    pending=q;
            }
        }catch(RuntimeException ignored){
            // An arbitrary launcher intent cannot grant a session.
        }finally{
            if(i!=null)i.replaceExtras((Bundle)null);
        }
        panel(pending==null?PAIR:"正在核对 Mac 配对…",null);
        proceed();
    }
    @Override protected void onResume(){super.onResume();resumed=true;proceed();}
    @Override protected void onPause(){resumed=false;super.onPause();}
    @Override protected void onDestroy(){
        pending=null;
        if(consent!=null)consent.dismiss();
        super.onDestroy();
    }

    // Confirm both credentials before changing an existing service or asking for audio.
    // Never follow redirects or retain the caption body.
    private static Boolean verify(Request q) {
        HttpURLConnection c=null;
        try {
            c=(HttpURLConnection)new URL("http://127.0.0.1:8788/view/orb").openConnection(Proxy.NO_PROXY);
            c.setUseCaches(false);c.setInstanceFollowRedirects(false);
            c.setConnectTimeout(1500);c.setReadTimeout(1500);
            c.setRequestProperty("X-View-Key",q.key);
            c.setRequestProperty("X-Orb-Command",q.command);
            c.setRequestProperty("X-Orb-Mode",q.pin?"overlay":"shared");
            int code=c.getResponseCode();
            String meta=c.getHeaderField("X-Orb-Session");
            if((code!=200 && code!=204) || meta==null || meta.length()>5000)return null;
            JSONObject info=new JSONObject(new String(Base64.decode(meta,Base64.NO_WRAP),StandardCharsets.UTF_8));
            if("offline".equals(info.getString("state")) || !(info.get("wanted") instanceof Boolean))return null;
            return info.getBoolean("wanted");
        }catch(Exception ignored){return null;}
        finally{if(c!=null)c.disconnect();}
    }
    private void proceed() {
        Request q=pending;
        if(q==null || !resumed || checking || launching || asking!=null || consent!=null)return;
        if(window && (!q.pin || !Settings.canDrawOverlays(this)))return;
        checking=true;
        new Thread(()->{
            Boolean wanted=verify(q);
            runOnUiThread(()->{
                if(pending!=q || isFinishing() || isDestroyed())return;
                checking=false;
                if(!resumed)return;
                if(wanted==null){
                    pending=null;
                    panel("未能确认配对。请检查 USB、唤醒头显并恢复控制台。"+PAIR,null);
                }else if(!q.pin || !Settings.canDrawOverlays(this)){
                    showWindow(q,q.pin?OVERLAY:"普通窗口 · 仅显示字幕，不采集麦克风");
                }else if(q.voice && wanted && !q.approved){
                    confirmVoice(q);
                }else launch(q,q.voice && wanted && q.approved && hasAudio());
            });
        },"OrbitPair").start();
    }
    private boolean hasAudio(){
        return checkSelfPermission(Manifest.permission.RECORD_AUDIO)==PackageManager.PERMISSION_GRANTED;
    }
    private void confirmVoice(Request q){
        // Even a previously granted Android permission is not consent for a new connection.
        consent=new AlertDialog.Builder(this).setTitle("开启本地口令？")
            .setMessage("仅在你刚从 Mac 主动开启口令时允许。PICO 麦克风音频将持续经 USB 传到 Mac 识别，断线停麦。")
            .setPositiveButton("开启口令",(d,id)->{
                consent=null;
                if(q!=pending)return;
                if(hasAudio()){q.approved=true;proceed();}
                else{asking=q;requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO},RECORD);}
            })
            .setNegativeButton("仅看字幕",(d,id)->{consent=null;q.voice=false;proceed();})
            .setOnCancelListener(d->{consent=null;q.voice=false;proceed();}).show();
    }
    @Override public void onRequestPermissionsResult(int code,String[] names,int[] results){
        super.onRequestPermissionsResult(code,names,results);
        if(code!=RECORD)return;
        Request q=asking;asking=null;
        if(q!=null && pending==q){
            q.approved=results.length==1 && results[0]==PackageManager.PERMISSION_GRANTED && hasAudio();
            if(!q.approved)q.voice=false;
        }
        proceed();
    }
    private void launch(Request q,boolean voice){
        launching=true;
        OrbFeed.control=q.command;
        ResultReceiver ready=new ResultReceiver(new Handler(getMainLooper())){
            @Override protected void onReceiveResult(int result,Bundle data){
                if(pending!=q || isFinishing() || isDestroyed())return;
                if(result==1)finishAndRemoveTask();
                else showWindow(q,"暂时无法启动悬浮服务，已切回普通窗口。");
            }
        };
        try{
            startForegroundService(new Intent(this,PinService.class).putExtra("viewkey",q.key)
                .putExtra("ready",ready).putExtra("left",q.left).putExtra("voice",voice));
        }catch(RuntimeException denied){showWindow(q,"悬浮服务不可用，已切回普通窗口。");}
    }
    private void showWindow(Request q,String message){
        stopService(new Intent(this,PinService.class));
        OrbFeed.control=q.command;
        window=true;launching=false;
        panel(message,new OrbView(this,q.key,false,q.left));
    }

    private int dp(int value){return Math.round(value*getResources().getDisplayMetrics().density);}
    private Button button(String title,View.OnClickListener click){
        Button b=new Button(this);b.setText(title);b.setTextColor(0xff2356b7);
        b.setOnClickListener(click);b.setFilterTouchesWhenObscured(true);
        return b;
    }
    private void panel(String message,OrbView orb){
        LinearLayout col=new LinearLayout(this);
        col.setOrientation(LinearLayout.VERTICAL);col.setGravity(Gravity.CENTER);
        col.setPadding(dp(22),dp(18),dp(22),dp(18));col.setBackgroundColor(0xffeef3fa);
        TextView title=new TextView(this);title.setText("Orbit 随行");title.setTextSize(22);
        title.setTypeface(Typeface.DEFAULT_BOLD);title.setTextColor(0xff132542);col.addView(title);
        boolean overlay=Settings.canDrawOverlays(this);
        TextView info=new TextView(this);info.setGravity(Gravity.CENTER);info.setMaxWidth(dp(460));
        info.setTextColor(0xff354969);info.setTextSize(15);info.setPadding(0,dp(10),0,dp(12));
        info.setText(message+(orb==null?(overlay?"\n已允许悬浮显示。":"\n"+OVERLAY):""));
        col.addView(info);
        if(orb!=null)col.addView(orb,new LinearLayout.LayoutParams(-2,0,1));
        if(!overlay)col.addView(button("打开悬浮权限设置",v->{
            try{startActivity(new Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, Uri.parse("package:"+getPackageName())));}
            catch(RuntimeException unavailable){info.setText("请在头显的应用设置中为 Orbit 随行允许「显示在其他应用上层」。");}
        }));
        col.addView(button("停止随行并关闭",v->{
            pending=null;OrbFeed.control="";
            stopService(new Intent(this,PinService.class));finishAndRemoveTask();
        }));
        setContentView(col);
    }
}
