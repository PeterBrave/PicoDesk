package local.picodesk.orb;

import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.Canvas;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.util.Log;
import android.view.InputDevice;
import android.view.MotionEvent;
import android.view.View;
import android.view.ViewGroup;
import android.widget.ScrollView;
import android.widget.TextView;

import java.io.FileOutputStream;
import java.lang.reflect.Method;

/** Temporary debug-only proof. Nothing is attached to an Activity or WindowManager. */
public final class ScrollProof {
    private static final String TAG="PicoDeskProof";
    private static final String FILE="scroll-proof.png";
    private static final String EXAMPLE="沿着湖边向西走，就能看到雪山。";
    private static final String STORY=
        "湖畔的清晨很安静。太阳刚越过山脊，岸边的水草还挂着透明的露珠。\n"+
        "沿着浅色石板路往北走，会经过一座小木桥。桥下的溪水从松林里流出来，在湖边汇成一道弯弯的浅滩。\n"+
        "走到第三张长椅时，回头看看来时的路。山坡上的白色小屋藏在树梢后面，只能看见一截红色屋顶。\n"+
        "如果想停下来画一张速写，可以坐在岸边的石阶上。先用几根简洁的线条勾出远山，再慢慢添上近处的树枝。\n"+
        "午后常有一阵短雨。雨点经过湖面时，小小的波纹从四面八方碰到一起，很快又平静下来。\n"+
        "穿过芦苇荡，前面有两条小径。左边通向旧码头，右边绕过一片开满野花的草地。\n"+
        "傍晚的光落在船帆上，湖面闪着金色的亮点。沿着来时的石板路散步，就能回到出发的地方。";
    private static final String MORE="\n等夜色降临，还可以在桥上数一数水里的星星。";
    private static final int W=860, H=900;

    private final OrbView root;
    private final Method receive;
    private final ScrollView scroll;

    private ScrollProof(Context context) throws Exception {
        // Empty pairing key, no pinned service, no onAttachedToWindow. Invoke only
        // our own normal caption-receive method, without making it public in production.
        root=new OrbView(context,"",false,false);
        receive=OrbView.class.getDeclaredMethod("update",Bitmap.class,String.class,boolean.class);
        receive.setAccessible(true);
        scroll=findScroll(root);
        if(scroll==null)throw new IllegalStateException();
    }

    public static void run(Context c) {
        if(Looper.myLooper()!=Looper.getMainLooper()){
            new Handler(Looper.getMainLooper()).post(()->run(c));
            return;
        }
        try { new ScrollProof(c).exercise(c); }
        catch(Exception | AssertionError e){failure("setup",e);}
    }

    private static void failure(String step,Throwable e) {
        // Never print text, credentials, context identifiers or stack traces.
        Log.i(TAG,"FAIL step="+step+" kind="+e.getClass().getSimpleName());
    }
    private static ScrollView findScroll(View v){
        if(v instanceof ScrollView)return (ScrollView)v;
        if(v instanceof ViewGroup){
            ViewGroup group=(ViewGroup)v;
            for(int i=0;i<group.getChildCount();i++){
                ScrollView found=findScroll(group.getChildAt(i));
                if(found!=null)return found;
            }
        }
        return null;
    }
    private static boolean contains(View v,String sample){
        if(v instanceof TextView && sample.contentEquals(((TextView)v).getText()))return true;
        if(v instanceof ViewGroup){
            ViewGroup group=(ViewGroup)v;
            for(int i=0;i<group.getChildCount();i++)if(contains(group.getChildAt(i),sample))return true;
        }
        return false;
    }
    private void layout(){
        if(root.isAttachedToWindow()||root.getParent()!=null)throw new IllegalStateException();
        root.measure(View.MeasureSpec.makeMeasureSpec(W, View.MeasureSpec.EXACTLY),
                     View.MeasureSpec.makeMeasureSpec(H, View.MeasureSpec.AT_MOST));
        root.layout(0,0,root.getMeasuredWidth(),root.getMeasuredHeight());
    }
    private void caption(String sample) throws Exception {
        receive.invoke(root,null,sample,false);
        layout();
    }
    private boolean touch(long down,long time,int action,float x,float y){
        MotionEvent event=MotionEvent.obtain(down,time,action,x,y,0);
        event.setSource(InputDevice.SOURCE_TOUCHSCREEN);
        try { return scroll.dispatchTouchEvent(event); }
        finally { event.recycle(); }
    }
    private int drag(float start,float end){
        // Synthetic time includes a stationary tail so velocity is zero at lift.
        // Count distinct intermediate offsets, not just a single end position.
        long down=SystemClock.uptimeMillis()-640;
        float x=scroll.getWidth()*.5f,y=scroll.getHeight()*start;
        if(!touch(down,down,MotionEvent.ACTION_DOWN,x,y))return 0;
        int count=0,last=scroll.getScrollY();
        for(int i=1;i<=14;i++){
            y=scroll.getHeight()*(start+(end-start)*i/14f);
            touch(down,down+i*24,MotionEvent.ACTION_MOVE,x,y);
            int offset=scroll.getScrollY();
            if(offset!=last)count++;
            last=offset;
        }
        touch(down,down+540,MotionEvent.ACTION_MOVE,x,y);
        touch(down,down+575,MotionEvent.ACTION_MOVE,x,y);
        touch(down,down+610,MotionEvent.ACTION_UP,x,y);
        return count;
    }
    private boolean saveExample(Context context){
        Bitmap b=null;
        try {
            // This canvas contains only the detached test view and the short synthetic example.
            if(root.isAttachedToWindow()||!contains(scroll,EXAMPLE))return false;
            b=Bitmap.createBitmap(root.getWidth(),root.getHeight(),Bitmap.Config.ARGB_8888);
            Canvas canvas=new Canvas(b);
            canvas.drawColor(0xff303644);
            root.draw(canvas);
            try(FileOutputStream out=context.openFileOutput(FILE,Context.MODE_PRIVATE)){
                return b.compress(Bitmap.CompressFormat.PNG,100,out);
            }
        }catch(Exception ignored){return false;}
        finally{if(b!=null)b.recycle();}
    }

    private void exercise(Context c) throws Exception {
        root.setSession("on","");
        root.setTask("");
        caption(EXAMPLE);
        final int shortHeight=root.getHeight();
        final boolean sample=saveExample(c);
        caption(STORY);
        final int longHeight=root.getHeight();
        final boolean continuous=scroll.getVisibility()==View.VISIBLE && contains(scroll,STORY)
            && scroll.getChildAt(0).getHeight()>scroll.getHeight() && scroll.canScrollVertically(1);
        int before=scroll.getScrollY();
        int forward=drag(.90f,.11f);
        int after=scroll.getScrollY();
        int reverse=drag(.20f,.61f);
        final int reading=scroll.getScrollY();
        final boolean moved=forward>=3 && reverse>=2 && after>before && reading<after &&
                reading>0 && scroll.canScrollVertically(1) && scroll.canScrollVertically(-1);
        caption(STORY);
        final boolean repeat=scroll.getScrollY()==reading;
        caption(STORY+MORE);
        final boolean append=scroll.getScrollY()==reading && contains(scroll,STORY+MORE);
        final int frozen=scroll.getScrollY();
        final long start=SystemClock.uptimeMillis();
        // A detached View.postDelayed is queued until attachment. Use the main
        // looper directly for the independent wall-clock observation.
        new Handler(Looper.getMainLooper()).postDelayed(()->{
            try{
                layout();
                final boolean stable=SystemClock.uptimeMillis()-start>=8500 &&
                    !root.isAttachedToWindow() && scroll.getScrollY()==frozen &&
                    contains(scroll,STORY+MORE) && scroll.getVisibility()==View.VISIBLE;
                caption("");
                boolean cleared=scroll.getVisibility()==View.GONE &&
                    !contains(scroll,STORY+MORE) && root.getHeight()<shortHeight;
                boolean resized=shortHeight<longHeight && longHeight<=H;
                boolean pass=continuous&&moved&&repeat&&append&&stable&&cleared&&resized;
                Log.i(TAG,(pass?"PASS":"FAIL")+" detached=true continuous="+continuous+
                    " drag="+moved+" same="+repeat+" append="+append+" stable8500="+stable+
                    " cleared="+cleared+" resized="+resized+" sample="+sample);
            }catch(Exception | AssertionError e){failure("settled",e);}
        },8500L);
    }
}
