package local.picodesk.video;

import java.io.*;
import java.nio.*;
import java.nio.charset.StandardCharsets;
import java.util.Arrays;

/** Offline framing and handshake checks. Does not open sockets, access devices, or capture media. */
public final class VideoTests {
    private static void check(boolean ok) { if (!ok) throw new AssertionError(); }
    private static ByteBuffer b(int... numbers) {
        ByteBuffer buf = ByteBuffer.allocate(numbers.length);
        for (int n : numbers) buf.put((byte)n);
        buf.flip();
        return buf;
    }
    private static void response(String response, boolean expected) throws Exception {
        boolean success;
        try {
            Bridge.accept(new ByteArrayInputStream(response.getBytes(StandardCharsets.US_ASCII)));
            success = true;
        } catch (IOException e) { success = false; }
        check(success == expected);
    }
    public static void main(String[] args) throws Exception {
        String valid = "0123456789abcdef0123456789abcdef0123456789abcdef";
        check(Bridge.validTicket(valid) && !Bridge.validTicket(valid.toUpperCase()) &&
                !Bridge.validTicket(valid + "\n") && !Bridge.validTicket(null));
        response("HTTP/1.1 200 OK\r\nConnection: keep-alive\r\n\r\n", true);
        response("HTTP/1.1 403 No\r\n\r\n", false);
        response("HTTP/1.1 302 Found\r\n\r\n", false);
        response("HTTP/1.1 200 OK\r\n", false);
        response("HTTP/1.1 2000\r\n\r\n", false);
        Avc a = new Avc();
        check(a.take(b(0,0,1,65,33), false, false) == null);
        a.config(b(0,0,0,1,103,66,0,31));
        a.config(b(0,0,1,104,8));
        Avc.Frame key = a.take(b(0,0,1,9,1,0,0,0,1,101,89,0,0,1,101,53), false, false);
        check(key.key && Arrays.equals(key.data, b(0,0,0,1,103,66,0,31,0,0,0,1,104,8,
                0,0,0,1,101,89,0,0,0,1,101,53).array()));
        check(a.take(b(0,0,0), false, true) == null);
        Avc.Frame delta = a.take(b(2,65,33), false, false);
        check(!delta.key && Arrays.equals(delta.data, b(0,0,0,1,65,33).array()));
        Avc.Frame next = a.take(b(0,0,1,101,88), false, false);
        check(next.key && next.data.length == 20 && next.data[4] == 103 && next.data[12] == 104);
        a.config(b(0,0,1,103,66,0,32));
        check(a.take(b(0,0,1,65,33), false, false) == null);
        Avc second = new Avc();
        second.config(b(1,66,0,31,253,225,0,4,103,66,0,31,1,0,2,104,8));
        check(Arrays.equals(next.data, second.take(b(0,2,101,88),false,false).data));
        ByteArrayOutputStream wire = new ByteArrayOutputStream();
        DataOutputStream stream = new DataOutputStream(wire);
        Bridge.writeFrame(stream, key, 123456789123L);
        Bridge.writeFrame(stream, delta, 123456789124L);
        ByteBuffer framed = ByteBuffer.wrap(wire.toByteArray());
        check(framed.getInt() == key.data.length && framed.get() == 1 && framed.getLong() == 123456789123L);
        framed.position(13 + key.data.length);
        check(framed.getInt() == delta.data.length && framed.get() == 0 && framed.getLong() == 123456789124L);
        check(framed.remaining() == delta.data.length);
        // No handshake-only heartbeat, no premature pulse, then a pulse every 1.5 s
        // for sixty seconds of simulated inactivity. Video PTS must not advance on a pulse.
        wire.reset();
        Bridge.Publisher tx = new Bridge.Publisher();
        long now = 10_000_000_000L;
        tx.write(stream, null, 0, now);
        check(wire.size() == 0);
        tx.write(stream, key, 400000, now);
        check(wire.size() == 13 + key.data.length);
        wire.reset();
        for (int i = 0; i < 40; ++i) {
            tx.write(stream, null, 0, now + 1_499_999_999L);
            check(wire.size() == 0);
            now += 1_500_000_000L;
            tx.write(stream, null, 0, now);
            tx.write(stream, null, 0, now);
            check(Arrays.equals(new byte[13], wire.toByteArray()));
            wire.reset();
        }
        tx.write(stream, delta, 300000, now + 1_000_000_000L);
        tx.write(stream, null, 0, now + 1_500_000_000L);
        check(wire.size() == 13 + delta.data.length);
        check(ByteBuffer.wrap(wire.toByteArray()).getLong(5) == 400001L);
        try {
            second.take(ByteBuffer.allocate(Avc.MAX + 1), false, false);
            throw new AssertionError();
        } catch (IOException expected) {}
        System.out.println("PASS offline ticket, response, Annex B, AVCC, partial, key, delta, framing, size, 60s simulated heartbeat and PTS checks");
    }
}
