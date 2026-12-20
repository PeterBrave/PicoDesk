package local.picodesk.orb;

/** Only serials and monotonic times. No frames, credentials, or audio. */
final class OrbLink {
    static final long GIVE_UP_MS=60_000;
    private long failedSince=-1, nextPoll, serial, until;
    private int errors;
    private volatile long epoch;
    private volatile boolean active, done;
    private volatile long aim;
    boolean live(){return active && !done;}
    boolean done(){return done;}
    long epoch(){return epoch;}
    boolean current(long ticket){return live() && ticket==epoch;}
    boolean due(long now){return !done && now>=nextPoll;}

    // Transitions are serialized by the caption poller. Other lanes can
    // only consult the published generation, never restore a connection.
    void respond(boolean available){
        if(done)return;
        failedSince=-1;errors=0;nextPoll=0;
        if(available!=active){
            active=false;aim=0;epoch++;
            active=available;
        }
    }
    void failed(long now,boolean expired){
        if(done)return;
        if(active){active=false;aim=0;epoch++;}
        if(failedSince<0)failedSince=now;
        if(expired || now-failedSince>=GIVE_UP_MS){finish();return;}
        nextPoll=now+Math.min(2400,200L<<Math.min(4,errors++));
    }
    void finish(){done=true;active=false;aim=0;epoch++;}

    static boolean valid(double x,double y){
        return x>=0 && x<=1 && y>=0 && y<=1;
    }
    // The same id in a 304 never extends the lifetime or generates a second request.
    boolean accept(long id, double x, double y, boolean click, long ms, long sent, long now){
        if(!live() || id<=0 || ms<=0 || !valid(x,y)){aim=0;return false;}
        if(id<=serial)return false;
        serial=id;
        until=sent+Math.min(click?1000:460,ms);
        aim=until>now?id:0;
        return aim!=0;
    }
    long deadline(){return until;}
    boolean currentAim(long id,long expires,long now){
        return live() && id>0 && id==aim && now<expires;
    }
    boolean hasAim(){return live() && aim!=0;}
}
