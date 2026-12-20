package local.picodesk.orb;

/** Plain Java, no device, sockets, clock sleeps or Android framework. Run with -ea. */
public final class OrbLinkTest {
    public static void main(String[] args){
        OrbLink l=new OrbLink();
        assert !l.live();
        assert !l.accept(1,.5,.5,false,100,0,1);
        l.respond(true);
        long initial=l.epoch();
        assert l.accept(1,0,1,false,10000,100,102);
        assert l.deadline()==560;
        assert !l.accept(1,0,1,false,10000,200,202);
        assert l.deadline()==560;
        assert l.currentAim(1,560,559) && !l.currentAim(1,560,560);
        assert l.accept(2,.6,.9,true,2000,500,502);
        assert l.deadline()==1500;
        assert !l.currentAim(1,560,505);
        assert !l.accept(0,0,0,false,0,510,512);
        assert !l.hasAim();
        assert !l.accept(2,.6,.9,true,2000,520,521);
        assert !l.accept(3,.6,.9,true,30,520,550);
        assert !l.accept(4,Double.NaN,0,true,50,600,602);
        assert !OrbLink.valid(-.01,0) && !OrbLink.valid(1,Double.POSITIVE_INFINITY);
        assert l.accept(5,.5,.5,true,800,610,620);
        l.failed(665,false);
        assert !l.current(initial) && !l.live() && !l.hasAim() && !l.done();
        assert !l.due(666) && l.due(865);
        l.respond(true);
        assert l.live() && !l.current(initial) && !l.currentAim(5,1410,890);
        assert l.accept(6,.5,.5,false,220,890,900);
        l.respond(false);
        assert !l.hasAim() && !l.live();
        l.failed(1500,false);l.failed(60000,false);
        assert !l.done();
        l.respond(false);
        l.failed(63000,false);
        assert !l.done();
        l.failed(123000,false);
        assert l.done() && !l.due(199000);
        l.respond(true);assert !l.live();
        OrbLink expired=new OrbLink();
        expired.respond(true);
        expired.failed(0,true);
        expired.respond(true);
        assert expired.done() && !expired.live() && !expired.due(3000);
        System.out.println("PASS aim lifetime, supersession, recovery, pause, expiry and shutdown");
    }
}
