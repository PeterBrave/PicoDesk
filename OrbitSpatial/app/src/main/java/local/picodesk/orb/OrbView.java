package local.picodesk.orb;

import android.animation.ValueAnimator;
import android.content.Context;
import android.graphics.*;
import android.graphics.drawable.GradientDrawable;
import android.os.SystemClock;
import android.provider.Settings;
import android.text.Layout;
import android.util.TypedValue;
import android.view.*;
import android.widget.*;
import java.util.function.IntConsumer;

/**
 * One native scrollable caption above the companion. Geometry is expressed in
 * a 430-unit column. The host may grow the window upwards using setSizeListener.
 */
public final class OrbView extends ViewGroup {
    private static final int FLAGS = Paint.ANTI_ALIAS_FLAG | Paint.FILTER_BITMAP_FLAG;
    private static final int FOOT = 190;
    private enum Session {
        ON("聆听中"), OFF("已关闭"), PENDING("待确认"), OFFLINE("未连接"),
        UNKNOWN("状态未知"), MUTED("已静音"), IDLE("待命"), WORKING("处理中");
        final String label;
        Session(String s) { label=s; }
        static Session parse(String s) {
            if (s==null) return UNKNOWN;
            switch(s) {
                case "on": return ON;
                case "off": return OFF;
                case "pending": return PENDING;
                case "offline": return OFFLINE;
                case "muted": return MUTED;
                case "idle": return IDLE;
                case "working": return WORKING;
                default: return UNKNOWN;
            }
        }
    }

    private final String key;
    private final boolean pinned;
    private final Flow scroll;
    private final LinearLayout stack;
    private final TextView heading;
    private final Copy text;
    private final ImageView bubbleImage;
    private final Flower flower;
    private final AimPreview preview;
    private final Control voiceButton, closeButton, recenterButton;
    private final GradientDrawable sheet;
    private Session session=Session.UNKNOWN;
    private String hint="",task="",reply="",displayed="";
    private Bitmap replyImage, displayedImage;
    private boolean hasCaption;
    private int targetHeight,lastReported=-1,scrollAfterLayout=-1;
    private int columnWidth,footerHeight,gap;
    private float densityScale=1f;
    private OrbFeed feed;
    private IntConsumer sizes;
    private Runnable voice,close,recenter;
    Runnable quit;

    private final Runnable report = () -> {
        if (sizes!=null && targetHeight>0 && targetHeight!=lastReported && isAttachedToWindow()) {
            lastReported=targetHeight;
            sizes.accept(targetHeight);
        }
    };

    public OrbView(Context ctx,String key,boolean pinned,boolean left) {
        super(ctx);
        this.key=key;
        this.pinned=pinned;
        // The containing window owns left/right placement. Everything within it is centered.
        setBackgroundColor(Color.TRANSPARENT);
        setDefaultFocusHighlightEnabled(false);
        setFocusable(false);
        setClickable(false);
        setClipChildren(true);
        setMotionEventSplittingEnabled(false);
        scroll=new Flow(ctx);
        sheet=new GradientDrawable(GradientDrawable.Orientation.TL_BR,
                new int[]{0xfaffffff,0xf9f1f4fc,0xf8f6f6fb});
        scroll.setBackground(sheet);
        scroll.setClipToOutline(true);
        scroll.setFillViewport(false);
        scroll.setPadding(0,0,0,0);
        scroll.setVisibility(GONE);
        stack=new LinearLayout(ctx);
        stack.setOrientation(LinearLayout.VERTICAL);
        stack.setGravity(Gravity.CENTER_HORIZONTAL);
        stack.setBaselineAligned(false);
        heading=new TextView(ctx);
        heading.setTypeface(Typeface.create("sans-serif-medium",Typeface.NORMAL));
        heading.setTextColor(0xff435784);
        heading.setIncludeFontPadding(true);
        heading.setVisibility(GONE);
        heading.setBreakStrategy(Layout.BREAK_STRATEGY_SIMPLE);
        heading.setHyphenationFrequency(Layout.HYPHENATION_FREQUENCY_NONE);
        text=new Copy(ctx);
        bubbleImage=new ImageView(ctx);
        bubbleImage.setVisibility(GONE);
        bubbleImage.setScaleType(ImageView.ScaleType.FIT_CENTER);
        bubbleImage.setAdjustViewBounds(true);
        bubbleImage.setContentDescription("Skydive 当前回复");
        stack.addView(heading,new LinearLayout.LayoutParams(-1,-2));
        stack.addView(text,new LinearLayout.LayoutParams(-1,-2));
        stack.addView(bubbleImage,new LinearLayout.LayoutParams(-1,-2));
        scroll.addView(stack,new ScrollView.LayoutParams(-1,-2));
        addView(scroll);
        flower=new Flower(ctx);
        addView(flower);
        preview=new AimPreview(ctx);
        addView(preview);
        voiceButton=new Control(ctx,0,"麦克风");
        closeButton=new Control(ctx,1,"关闭");
        recenterButton=new Control(ctx,2,"重新定位");
        addView(voiceButton);addView(closeButton);addView(recenterButton);
        voiceButton.setOnClickListener(v->{ if(voice!=null)voice.run(); });
        closeButton.setOnClickListener(v->{
            Runnable action=close!=null?close:quit;
            if(action!=null)action.run();
        });
        recenterButton.setOnClickListener(v->{ if(recenter!=null)recenter.run(); });
        describe();
        setControls(()->{if(feed!=null)feed.requestVoice();},
                    ()->{if(feed!=null)feed.power("stop");},
                    ()->scroll.smoothScrollTo(0,0));
        closeButton.setContentDescription("退出 Mac 上的 Skydive");
        if(!pinned)recenterButton.setContentDescription("回到顶部");
    }
    private Runnable recenterWindow;
    public void onRecenter(Runnable action){
        recenterWindow=action;
        recenter=action;
    }

    public void setControls(Runnable voice,Runnable close,Runnable recenter) {
        this.voice=voice;this.close=close;this.recenter=recenter;
    }
    public void setPowerAction(Runnable action) { voice=action; }
    public void setSizeListener(IntConsumer listener) {
        sizes=listener;lastReported=-1;
        removeCallbacks(report);
        if(listener!=null && targetHeight>0)post(report);
    }
    /** Native artwork resumes immediately when the Mac sends null. */
    public void setMacWindow(Bitmap image) {
        flower.mac=image!=null&&!image.isRecycled()?image:null;
        flower.invalidate();
    }
    public void setLevel(float value) {
        if(!Float.isFinite(value))return;
        flower.level=Math.min(1f,Math.max(0f,value));
        flower.lastLevel=SystemClock.uptimeMillis();
        if(session==Session.ON)flower.invalidate();
    }
    public void setSession(String state,String message) {
        Session next=Session.parse(state);
        String note=clean(message);
        boolean disconnected=next==Session.OFFLINE;
        boolean changed=next!=session;
        if(changed){
            session=next;flower.entered=SystemClock.uptimeMillis();
            for(Control button:new Control[]{voiceButton,closeButton,recenterButton}){
                button.setEnabled(!disconnected);button.setAlpha(disconnected?.54f:1f);
            }
            if(next!=Session.ON)flower.level=flower.smoothed=0;
            flower.invalidate();voiceButton.invalidate();describe();
        }
        if(disconnected){
            reply="";replyImage=null;task="";setMacWindow(null);preview.clear();
        }
        if(disconnected||!hint.equals(note)){
            hint=note;
            renderCaption();
        }
    }
    public void setTask(String label) {
        String next=clean(label);
        if(task.equals(next))return;
        task=next;renderCaption();
    }
    private static String clean(String s) {
        return s==null?"":s.replace("\r\n","\n").replace('\r','\n').trim();
    }
    private void describe() {
        flower.setContentDescription("Skydive，"+session.label);
        voiceButton.setContentDescription("麦克风，"+session.label);
    }

    boolean allowMic(){
        return pinned && isAttachedToWindow() && Settings.canDrawOverlays(getContext());
    }
    void receiveAim(OrbFeed source,Bitmap bitmap,float x,float y,boolean click,long expires){
        if(source!=feed)return;
        if(bitmap==null || session==Session.OFFLINE){
            if(preview.getVisibility()==VISIBLE)preview.clear();
        }else preview.show(bitmap,x,y,click,expires);
    }
    void linkLost(OrbFeed source,String reason,boolean terminal){
        if(source!=feed)return;
        setSession("offline",reason);
        if(terminal && pinned)postDelayed(()->{if(source==feed && quit!=null)quit.run();},2600);
    }
    void receiveReply(OrbFeed source,Bitmap image,String body,boolean status){
        if(source==feed && session!=Session.OFFLINE)update(image,body,status);
    }
    void receiveState(OrbFeed source,String state,String message,String label,boolean ready) {
        if(source!=feed)return;
        boolean summon=session==Session.OFF && ("pending".equals(state)||"on".equals(state));
        setSession(state,message);
        if(summon && recenterWindow!=null)post(recenterWindow);
        setTask(session==Session.OFFLINE?"":label);
        PicoMic mic=PinService.mic;
        setLevel(ready && pinned && mic!=null?mic.level():0);
    }
    private void update(Bitmap image,String value,boolean status) {
        String next=clean(value);
        if(pinned && !Settings.canDrawOverlays(getContext())){
            if(quit!=null)quit.run();
            return;
        }
        // Status/sync messages are not transcripts. A missing Mac reply clears
        // the whole previous reply; no local transcript history is appended.
        if(status){next="";image=null;}
        if(image!=null && image.isRecycled())image=null;
        if(next.equals(reply) && replyImage==image)return;
        reply=next;replyImage=image;renderCaption();
    }
    private void renderCaption() {
        String copy=reply;
        Bitmap bitmap=copy.isEmpty()?replyImage:null;
        String note=hint.equals(copy)||hint.equals(task)?"":hint;
        if(copy.isEmpty() && bitmap==null && !note.isEmpty()){copy=note;note="";}
        String title=task.equals(copy)?"":task;
        if(!note.isEmpty())title=title.isEmpty()?note:title+"\n"+note;
        if(displayed.equals(copy) && displayedImage==bitmap && title.contentEquals(heading.getText()))return;
        boolean show=!copy.isEmpty() || !title.isEmpty() || bitmap!=null;
        boolean sameBody=displayed.equals(copy) && ((displayedImage==null)==(bitmap==null));
        boolean growing=!displayed.isEmpty() && copy.length()>displayed.length() && copy.startsWith(displayed);
        int previousY=scroll.getScrollY();
        if(!show || !hasCaption){
            scrollAfterLayout=0;
            scroll.scrollTo(0,0);
        }else if(scroll.dragging){
            scrollAfterLayout=-1;
        }else if(growing){
            boolean atEnd=previousY+scroll.getHeight()>=stack.getHeight()-px(10);
            scrollAfterLayout=atEnd?Integer.MAX_VALUE:previousY;
        }else if(!sameBody){
            int n=Math.min(18,Math.min(copy.length(),displayed.length()));
            scrollAfterLayout=n>=8 && copy.regionMatches(0,displayed,0,n)?previousY:0;
        }
        hasCaption=show;
        displayed=copy;displayedImage=bitmap;
        if(!title.contentEquals(heading.getText()))heading.setText(title);
        heading.setVisibility(title.isEmpty()?GONE:VISIBLE);
        if(!copy.contentEquals(text.getText()))text.setText(copy);
        text.setVisibility(copy.isEmpty()?GONE:VISIBLE);
        bubbleImage.setImageBitmap(bitmap);
        bubbleImage.setVisibility(bitmap!=null?VISIBLE:GONE);
        scroll.setVisibility(show?VISIBLE:GONE);
        requestLayout();invalidate();
    }

    private int px(float units){return Math.round(units*densityScale);}
    private static int exactly(int n){return MeasureSpec.makeMeasureSpec(Math.max(0,n),MeasureSpec.EXACTLY);}
    private void scaleCopy(float u) {
        densityScale=u;
        text.setTextSize(TypedValue.COMPLEX_UNIT_PX,20.5f*u);
        text.setLineSpacing(2.1f*u,1.065f);
        heading.setTextSize(TypedValue.COMPLEX_UNIT_PX,17.4f*u);
        heading.setLineSpacing(1.6f*u,1.04f);
        sheet.setCornerRadius(30*u);
        sheet.setStroke(Math.max(1,px(.95f)),0xbaffffff);
        scroll.setScrollBarSize(Math.max(2,px(3)));
    }
    @Override protected void onMeasure(int widthSpec,int heightSpec) {
        int naturalWidth=Math.round(430*getResources().getDisplayMetrics().density);
        int w=Math.max(1,resolveSize(naturalWidth,widthSpec));
        if(columnWidth!=w){columnWidth=w;scaleCopy(w/430f);}
        int idealSheet=0,sheetWidth=0;
        if(hasCaption){
            boolean withTitle=heading.getVisibility()==VISIBLE;
            boolean withBody=!displayed.isEmpty()||displayedImage!=null;
            int inset=px(displayedImage!=null&&!withTitle?10:22);
            int pad=px(displayedImage!=null&&!withTitle?10:14);
            stack.setPadding(inset,pad,inset,pad);
            heading.setPadding(0,0,0,withTitle&&withBody?px(6):0);
            float lineWidth=Math.max(Layout.getDesiredWidth(displayed,text.getPaint()),
                Layout.getDesiredWidth(heading.getText(),heading.getPaint()));
            int maxWidth=Math.max(1,px(410));
            sheetWidth=displayedImage!=null?maxWidth:
                Math.min(maxWidth,Math.max(px(126),(int)Math.ceil(lineWidth)+inset*2+px(4)));
            // Multiple lines form one unbroken column in natural reading order.
            boolean centered=displayed.indexOf('\n')<0 && lineWidth<sheetWidth-2*inset;
            text.setGravity(centered?Gravity.CENTER_HORIZONTAL:Gravity.START);
            heading.setGravity(withBody?Gravity.START:Gravity.CENTER_HORIZONTAL);
            if(displayedImage!=null){
                int imageWidth=Math.max(1,sheetWidth-2*inset);
                int imageHeight=Math.max(1,Math.round(imageWidth*(float)displayedImage.getHeight()/displayedImage.getWidth()));
                ViewGroup.LayoutParams lp=bubbleImage.getLayoutParams();
                lp.width=imageWidth;lp.height=imageHeight;
            }
            stack.measure(exactly(sheetWidth),MeasureSpec.makeMeasureSpec(0,MeasureSpec.UNSPECIFIED));
            idealSheet=Math.max(px(58),stack.getMeasuredHeight());
        }
        targetHeight=Math.min(px(450),Math.max(px(150),px(FOOT)+(hasCaption?idealSheet+px(22):0)));
        int h=Math.max(1,resolveSize(targetHeight,heightSpec));
        setMeasuredDimension(w,h);
        if(sizes!=null && targetHeight!=lastReported){removeCallbacks(report);post(report);}
        // An overlay resize may arrive a frame later. Keep the controls and
        // caption in separate bands even during that transition or a short panel.
        int top=hasCaption?Math.min(px(7),h/24):0;
        gap=hasCaption?Math.min(px(15),h/15):0;
        int room=Math.max(1,h-top-gap);
        int reserve=hasCaption?Math.min(idealSheet,Math.min(px(82),room*2/5)):0;
        footerHeight=Math.min(px(FOOT),Math.max(1,room-reserve));
        if(hasCaption){
            int available=Math.max(1,room-footerHeight);
            scroll.measure(exactly(sheetWidth),exactly(Math.min(idealSheet,available)));
        }
        int avatar=Math.max(1,Math.round(footerHeight*128f/FOOT));
        // The Mac Launcher can widen while a command is in progress.
        if(preview.getVisibility()==VISIBLE){
            // Reserve only footer space. A preview never changes the caption
            // viewport, the overlay size, scroll position or the touch mask.
            float u=footerHeight/(float)FOOT;
            flower.measure(exactly(Math.round(148*u)),exactly(avatar));
            preview.measure(exactly(Math.round(232*u)),exactly(Math.round(114*u)));
        }else flower.measure(exactly(Math.max(avatar,w-px(18))),exactly(avatar));
        int hitSize=Math.max(1,Math.round(footerHeight*50f/FOOT));
        voiceButton.measure(exactly(hitSize),exactly(hitSize));
        closeButton.measure(exactly(hitSize),exactly(hitSize));
        recenterButton.measure(exactly(hitSize),exactly(hitSize));
    }
    private static void centered(View child,int x,int y){
        int w=child.getMeasuredWidth(),h=child.getMeasuredHeight();
        child.layout(x-w/2,y-h/2,x-w/2+w,y-h/2+h);
    }
    @Override protected void onLayout(boolean changed,int l,int t,int r,int b){
        int mid=(r-l)/2, base=(b-t)-footerHeight;
        if(hasCaption){
            int x=((r-l)-scroll.getMeasuredWidth())/2;
            int bottom=base-gap;
            scroll.layout(x,bottom-scroll.getMeasuredHeight(),x+scroll.getMeasuredWidth(),bottom);
            if(scrollAfterLayout>=0&&!scroll.dragging){
                int limit=Math.max(0,stack.getHeight()-scroll.getHeight());
                scroll.scrollTo(0,Math.min(limit,scrollAfterLayout));
            }
            scrollAfterLayout=-1;
        }
        float u=footerHeight/(float)FOOT;
        if(preview.getVisibility()==VISIBLE){
            centered(flower,mid-Math.round(123*u),base+Math.round(64*u));
            centered(preview,mid+Math.round(80*u),base+Math.round(61*u));
        }else centered(flower,mid,base+Math.round(64*u));
        centered(voiceButton,mid-Math.round(54*u),base+Math.round(147*u));
        centered(closeButton,mid,base+Math.round(160*u));
        centered(recenterButton,mid+Math.round(54*u),base+Math.round(147*u));
        if(pinned && getRootSurfaceControl()!=null){
            Region mask=new Region();
            getTouchRegion(mask);
            getRootSurfaceControl().setTouchableRegion(mask);
        }
    }
    /** Optional host-side hit mask in local pixels. The flower is decorative. */
    public void getTouchRegion(Region out){
        out.setEmpty();
        if(hasCaption && (scroll.canScrollVertically(-1)||scroll.canScrollVertically(1)))union(out,scroll);
        union(out,voiceButton);union(out,closeButton);union(out,recenterButton);
    }
    private static void union(Region out,View v){
        if(v.getVisibility()==VISIBLE)out.op(v.getLeft(),v.getTop(),v.getRight(),v.getBottom(),Region.Op.UNION);
    }
    @Override public boolean onTouchEvent(MotionEvent e){return false;}

    private final class Flow extends ScrollView {
        boolean dragging;
        Flow(Context ctx){
            super(ctx);
            setVerticalScrollBarEnabled(true);setScrollbarFadingEnabled(true);
            setVerticalFadingEdgeEnabled(false);setOverScrollMode(OVER_SCROLL_NEVER);
            setScrollBarStyle(SCROLLBARS_INSIDE_OVERLAY);
            setDefaultFocusHighlightEnabled(false);setFocusable(false);
        }
        @Override public boolean dispatchTouchEvent(MotionEvent e){
            int action=e.getActionMasked();
            if(action==MotionEvent.ACTION_DOWN){
                if(!canScrollVertically(-1)&&!canScrollVertically(1))return false;
                dragging=true;scrollAfterLayout=-1;
                getParent().requestDisallowInterceptTouchEvent(true);
            }
            boolean handled=super.dispatchTouchEvent(e);
            if(action==MotionEvent.ACTION_CANCEL || action==MotionEvent.ACTION_UP ||
                    (action==MotionEvent.ACTION_DOWN && !handled)){
                dragging=false;getParent().requestDisallowInterceptTouchEvent(false);
            }
            return handled;
        }
        @Override public boolean onGenericMotionEvent(MotionEvent event){
            if(event.getActionMasked()==MotionEvent.ACTION_SCROLL){
                float dy=event.getAxisValue(MotionEvent.AXIS_VSCROLL);
                if(dy!=0 && canScrollVertically(dy>0?-1:1)){
                    scrollAfterLayout=-1;
                    scrollBy(0,-Math.round(px(38)*dy));return true;
                }
            }
            return super.onGenericMotionEvent(event);
        }
    }

    private static final class Copy extends TextView {
        Copy(Context ctx){
            super(ctx);
            setTypeface(Typeface.create("sans-serif-medium",Typeface.NORMAL));
            setTextColor(0xff1b2535);
            setIncludeFontPadding(true);
            setBreakStrategy(Layout.BREAK_STRATEGY_SIMPLE);
            setHyphenationFrequency(Layout.HYPHENATION_FREQUENCY_NONE);
            setFallbackLineSpacing(true);
            setVisibility(GONE);
        }
        @Override protected void onLayout(boolean changed,int l,int t,int r,int b){
            super.onLayout(changed,l,t,r,b);
            if(getLineCount()==1 && getWidth()>0){
                getPaint().setShader(new LinearGradient(0,0,getWidth(),0,
                    new int[]{0xff3157b7,0xff5343b5,0xff23304c},
                    new float[]{0,.46f,1},Shader.TileMode.CLAMP));
            }else getPaint().setShader(null);
        }
    }

    private final class Control extends View {
        final int kind;
        final Paint p=new Paint(FLAGS);
        final Path path=new Path();
        final Shader finish=new LinearGradient(0,-21,0,21,0xebfcfcff,0xcbd9dee9,Shader.TileMode.CLAMP);
        Control(Context ctx,int kind,String description){
            super(ctx);this.kind=kind;
            setContentDescription(description);setClickable(true);setFocusable(true);
            setDefaultFocusHighlightEnabled(false);setBackgroundColor(Color.TRANSPARENT);
            p.setStrokeJoin(Paint.Join.ROUND);p.setStrokeCap(Paint.Cap.ROUND);
        }
        @Override public CharSequence getAccessibilityClassName(){return "android.widget.Button";}
        @Override protected void drawableStateChanged(){super.drawableStateChanged();invalidate();}
        @Override protected void onDraw(Canvas c){
            float u=getWidth()/50f;
            c.save();c.translate(getWidth()*.5f,getHeight()*.5f);
            float s=isPressed()?.92f:(isHovered()||isFocused()?1.06f:1f);
            c.scale(u*s,u*s);
            p.setStyle(Paint.Style.FILL);
            p.setColor(0x24121e36);c.drawCircle(0,1.35f,20.2f,p);
            p.setShader(finish);p.setAlpha(255);c.drawCircle(0,0,19.7f,p);p.setShader(null);
            p.setStyle(Paint.Style.STROKE);p.setStrokeWidth(.95f);
            p.setColor(isHovered()||isFocused()?0xffefffff:0x80ffffff);c.drawCircle(0,0,19.45f,p);
            p.setColor(0xff152031);p.setStrokeWidth(1.9f);
            if(kind==0){
                boolean muted=session==Session.OFF || session==Session.MUTED;
                if(session==Session.ON)p.setColor(0xff204d87);
                if(session==Session.OFFLINE||session==Session.UNKNOWN)p.setColor(0xff556175);
                p.setStyle(Paint.Style.FILL);c.drawRoundRect(-3.05f,-8,3.05f,2.4f,3.05f,3.05f,p);
                p.setStyle(Paint.Style.STROKE);p.setStrokeWidth(1.65f);
                c.drawArc(-5.7f,-5.9f,5.7f,5.3f,0,180,false,p);
                c.drawLine(0,5.2f,0,8,p);
                if(muted){
                    p.setColor(0xffe3e9ef);p.setStrokeWidth(3.9f);c.drawLine(-7,-7,7,7,p);
                    p.setColor(0xff344055);p.setStrokeWidth(1.8f);c.drawLine(-7,-7,7,7,p);
                }
            }else if(kind==1){
                c.drawLine(-5.7f,-5.7f,5.7f,5.7f,p);
                c.drawLine(-5.7f,5.7f,5.7f,-5.7f,p);
            }else{
                p.setStrokeWidth(1.6f);
                path.rewind();path.moveTo(-7.6f,-4.5f);path.lineTo(-7.6f,-5.6f);
                path.quadTo(-7.6f,-7.6f,-5.6f,-7.6f);path.lineTo(-4.5f,-7.6f);
                for(int i=0;i<4;i++){c.drawPath(path,p);c.rotate(90);}
                c.drawCircle(0,0,3.45f,p);p.setStyle(Paint.Style.FILL);c.drawCircle(0,0,.9f,p);
            }
            c.restore();
        }
    }

    /** Animate just the small optical layer. An actual Mac frame takes priority. */
    private final class Flower extends View {
        private final RectF fitted=new RectF();
        private final Paint ink=new Paint(FLAGS),halo=new Paint(FLAGS),ring=new Paint(FLAGS);
        private final Paint pulse=new Paint(FLAGS);
        private final Shader core=new RadialGradient(-7,-12,42,
                new int[]{0xff227ea4,0xff163b6e,0xff0d1843},null,Shader.TileMode.CLAMP);
        private Bitmap mac;
        private float level,smoothed;
        private long lastLevel,lastDraw,entered=SystemClock.uptimeMillis();

        Flower(Context c) {
            super(c);
            setClickable(false);
            setFocusable(false);
            setDefaultFocusHighlightEnabled(false);
            pulse.setStrokeCap(Paint.Cap.ROUND);
            pulse.setStrokeWidth(5.5f);
            halo.setShader(new RadialGradient(0,0,63,new int[]{0x037487fd,0x064973f7,0x876d72fa,
                0xcbcbddff,0x616c9cfe,0x001e7aff},new float[]{0,.48f,.64f,.69f,.78f,1f},Shader.TileMode.CLAMP));
            ring.setStyle(Paint.Style.STROKE);ring.setStrokeWidth(2.25f);
            ring.setShader(new SweepGradient(0,0,new int[]{0xfffff2e9,0xfffcfcff,0xff99d1ff,
                0xfffafaff,0xffbbc1ff,0xfffff2e9},null));
        }
        // Independent fallback mark shared with the launcher icon. No image assets.
        private void drawSignal(Canvas c,float t,boolean live,float burst) {
            ink.setShader(core);
            c.drawCircle(0,0,30f,ink);
            ink.setShader(null);
            for(int i=-1;i<=1;i++) {
                float h=i==0?13f:6f;
                if(live) h+=(float)(.5+.5*Math.sin(t*5.4+i*1.9))*(3f+8f*smoothed);
                else h+=2f*burst;
                pulse.setColor(live?0xff85ffe3:0xffcedcf0);
                c.drawLine(10f*i,-h,10f*i,h,pulse);
            }
        }
        @Override protected void onDraw(Canvas c){
            long now=SystemClock.uptimeMillis();
            boolean animate=ValueAnimator.areAnimatorsEnabled()&&isShown()&&getWindowVisibility()==VISIBLE;
            boolean live=animate&&session==Session.ON;
            boolean actual=mac!=null&&!mac.isRecycled();
            float seconds=((now-entered)%540000L)*.001f;
            float burst=animate?Math.max(0,1-(now-entered)/480f):0;
            float dt=Math.min(110,now-lastDraw)*.001f;lastDraw=now;
            float target=live&&now-lastLevel<275?level:0;
            smoothed+=(target-smoothed)*(1f-(float)Math.exp(-dt*(target>smoothed?14:6)));
            float size=getHeight()/128f;
            c.save();c.translate(getWidth()*.5f,getHeight()*.5f);c.scale(size,size);
            float glow=live?(float)Math.sin(seconds*2.3f)*.08f+.83f+smoothed*.09f:.58f;
            halo.setAlpha((int)((actual?139:240)*glow));
            c.drawCircle(0,0,63,halo);
            if(actual){
                int w=mac.getWidth(), h=mac.getHeight();
                float fit=Math.min(124f/h,(getWidth()/size-4)/w);
                float halfW=w*fit/2, halfH=h*fit/2;
                fitted.set(-halfW,-halfH,halfW,halfH);
                ink.setShader(null);ink.setColor(Color.WHITE);
                c.drawBitmap(mac,null,fitted,ink);
            }else{
                c.save();
                if(live)c.rotate(seconds*28f);
                ring.setAlpha(session==Session.ON?250:193);
                c.drawCircle(0,0,43.4f,ring);
                c.restore();
                c.scale(1.31f,1.31f);
                drawSignal(c,seconds,live,burst);
            }
            c.restore();
            if(animate && (live||burst>0))postInvalidateDelayed(actual?48:25);
        }
    }

    @Override protected void onAttachedToWindow(){
        super.onAttachedToWindow();
        feed=new OrbFeed(key,pinned,this);
        feed.start();
        if(sizes!=null&&targetHeight>0)post(report);
    }
    @Override protected void onDetachedFromWindow(){
        removeCallbacks(report);lastReported=-1;
        if(feed!=null)feed.stop();
        preview.clear();
        feed=null;session=Session.UNKNOWN;hint=task=reply="";replyImage=null;
        flower.mac=null;flower.level=flower.smoothed=0;
        renderCaption();
        super.onDetachedFromWindow();
    }
}
