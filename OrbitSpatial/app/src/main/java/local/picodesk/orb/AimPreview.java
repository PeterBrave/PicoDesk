package local.picodesk.orb;

import android.animation.ValueAnimator;
import android.content.Context;
import android.graphics.*;
import android.os.SystemClock;
import android.view.View;

/** A non-interactive window thumbnail. Its coordinates have no spatial meaning. */
final class AimPreview extends View {
    private final Paint ink=new Paint(Paint.ANTI_ALIAS_FLAG|Paint.FILTER_BITMAP_FLAG);
    private final Path cursor=new Path();
    private final RectF image=new RectF();
    private final Typeface medium=Typeface.create("sans-serif-medium",Typeface.NORMAL);
    private final Runnable expire=this::clear;
    private Bitmap snapshot;
    private float x,y;
    private boolean clicked;
    private long since,until;
    AimPreview(Context context){
        super(context);
        setClickable(false);setFocusable(false);setVisibility(GONE);
        setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_NO);
        cursor.moveTo(0,0);cursor.lineTo(2.4f,17.3f);cursor.lineTo(6.8f,13.2f);
        cursor.lineTo(10.1f,19.6f);cursor.lineTo(13.9f,17.6f);cursor.lineTo(10.3f,11.4f);
        cursor.lineTo(16.8f,10.7f);cursor.close();
        ink.setStrokeJoin(Paint.Join.ROUND);
    }
    void clear(){
        removeCallbacks(expire);
        snapshot=null;until=0;
        setVisibility(GONE);invalidate();
    }
    void show(Bitmap frame,float nx,float ny,boolean click,long expires){
        long now=SystemClock.elapsedRealtime();
        if(frame==null || frame.isRecycled() || !OrbLink.valid(nx,ny) || expires<=now){
            clear();return;
        }
        removeCallbacks(expire);
        snapshot=frame;x=nx;y=ny;clicked=click;since=now;until=expires;
        setVisibility(VISIBLE);invalidate();
        postDelayed(expire,expires-now);
    }
    @Override protected void onDetachedFromWindow(){clear();super.onDetachedFromWindow();}
    @Override protected void onDraw(Canvas c){
        long now=SystemClock.elapsedRealtime();
        if(snapshot==null || snapshot.isRecycled() || now>=until){post(expire);return;}
        boolean animate=ValueAnimator.areAnimatorsEnabled();
        float u=getHeight()/114f;
        if(u<=0)return;
        c.save();c.scale(u,u);
        float width=getWidth()/u;
        float fit=Math.min((width-20)/snapshot.getWidth(),82f/snapshot.getHeight());
        if(fit<=0){c.restore();return;}
        float w=fit*snapshot.getWidth(),h=fit*snapshot.getHeight(),mid=width/2;
        float half=Math.min(mid-1,Math.max(49,w/2+8));
        image.set(mid-w/2,63-h/2,mid+w/2,63+h/2);
        ink.setStyle(Paint.Style.FILL);ink.setColor(0xf8152139);
        c.drawRoundRect(mid-half,1,mid+half,112,14,14,ink);
        ink.setStyle(Paint.Style.STROKE);ink.setStrokeWidth(1.1f);ink.setColor(0xd5cde2ff);
        c.drawRoundRect(mid-half,1,mid+half,112,14,14,ink);
        ink.setStyle(Paint.Style.FILL);ink.setColor(0xfff0f6ff);
        ink.setTypeface(medium);ink.setTextSize(12.6f);ink.setTextAlign(Paint.Align.CENTER);
        c.drawText(clicked?"窗口 · 已点按":"窗口 · 指针",mid+5,16,ink);
        ink.setColor(clicked?0xff52efc6:0xff82beff);c.drawCircle(mid-36,11.2f,3.2f,ink);
        ink.setColor(Color.WHITE);c.drawBitmap(snapshot,null,image,ink);
        c.translate(image.left+x*w,image.top+y*h);
        if(clicked){
            float phase=animate?Math.min(1,(now-since)/390f):1;
            float r=9+9*phase;
            ink.setStyle(Paint.Style.STROKE);ink.setStrokeWidth(4.2f);ink.setColor(0xc9093051);
            c.drawCircle(0,0,r,ink);
            ink.setStrokeWidth(2.3f);ink.setColor(0xff61ffe0);c.drawCircle(0,0,r,ink);
            if(phase<1)postInvalidateDelayed(24);
        }
        // Flip only the arrow body near an edge. Its tip stays at the true point.
        c.scale(x>.68f?-.86f:.86f,y>.68f?-.86f:.86f);
        ink.setStyle(Paint.Style.STROKE);ink.setStrokeWidth(4.6f);ink.setColor(0x92081c3f);c.drawPath(cursor,ink);
        ink.setStrokeWidth(3.0f);ink.setColor(Color.WHITE);c.drawPath(cursor,ink);
        ink.setStyle(Paint.Style.FILL);ink.setColor(clicked?0xff007467:0xff185be3);c.drawPath(cursor,ink);
        c.restore();
    }
}
