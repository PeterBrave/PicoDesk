package local.picodesk.video;

import java.io.BufferedInputStream;
import java.io.BufferedOutputStream;
import java.io.Closeable;
import java.io.DataOutputStream;
import java.io.EOFException;
import java.io.IOException;
import java.io.InputStream;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.Proxy;
import java.net.Socket;
import java.net.SocketTimeoutException;
import java.nio.charset.StandardCharsets;

/** Private loopback protocol. No proxy, DNS, redirects, reconnects or HTTP body buffering. */
final class Bridge implements Closeable {
    private final Socket socket = new Socket(Proxy.NO_PROXY);
    private volatile boolean closed;
    private volatile long writingSince;
    private DataOutputStream out;
    private final Publisher publisher = new Publisher();

    static boolean validTicket(String ticket) {
        return ticket != null && ticket.length() == 48 && ticket.matches("[0-9a-f]{48}");
    }

    void open(String ticket) throws IOException {
        if (!validTicket(ticket) || closed) throw new IOException();
        socket.setTcpNoDelay(true);
        socket.setSendBufferSize(128 * 1024);
        InetAddress loopback = InetAddress.getByAddress(new byte[]{127, 0, 0, 1});
        socket.connect(new InetSocketAddress(loopback, 8788), 3000);
        socket.setSoTimeout(3500);
        out = new DataOutputStream(new BufferedOutputStream(socket.getOutputStream(), 16384));
        out.write(("POST /view/video HTTP/1.1\r\nHost: 127.0.0.1:8788\r\n"
                + "Content-Type: application/octet-stream\r\nX-Video-Ticket: " + ticket
                + "\r\nConnection: keep-alive\r\n\r\n").getBytes(StandardCharsets.US_ASCII));
        out.flush();
        BufferedInputStream in = new BufferedInputStream(socket.getInputStream());
        accept(in);
        socket.setSoTimeout(300);
        Thread watch = new Thread(() -> watch(in), "PicoDesk-link");
        watch.setDaemon(true);
        watch.start();
    }

    static void accept(InputStream in) throws IOException {
        long deadline = System.nanoTime() + 3_500_000_000L;
        StringBuilder status = new StringBuilder();
        int suffix = 0;
        boolean firstLine = true;
        for (int n = 0; n < 8192 && System.nanoTime() < deadline; ++n) {
            int c = in.read();
            if (c < 0) throw new EOFException();
            if (firstLine) {
                if (c == '\n') {
                    if (!status.toString().matches("HTTP/1\\.1 200( [\\x20-\\x7e]*)?\\r"))
                        throw new IOException();
                    firstLine = false;
                } else if (status.length() >= 512) throw new IOException();
                else status.append((char)c);
            }
            suffix = suffix << 8 | c;
            if (suffix == 0x0d0a0d0a) return;
        }
        throw new IOException();
    }

    private void watch(InputStream in) {
        try {
            while (!closed) {
                try {
                    // After the handshake, EOF and unexpected response data both terminate sharing.
                    in.read();
                    break;
                } catch (SocketTimeoutException e) {
                    long start = writingSince;
                    if (start != 0L && System.nanoTime() - start > 2_000_000_000L) break;
                }
            }
        } catch (IOException ignored) {
        } finally {
            close();
        }
    }

    static void writeFrame(DataOutputStream target, Avc.Frame frame, long pts) throws IOException {
        if (frame.data.length == 0 || frame.data.length > Avc.MAX || pts <= 0) throw new IOException();
        target.writeInt(frame.data.length);
        target.writeByte(frame.key ? 1 : 0);
        target.writeLong(pts);
        target.write(frame.data);
        target.flush();
    }

    /** Used by the capture thread only. Heartbeats carry no image, PTS or frame count. */
    static final class Publisher {
        private static final long IDLE_NS = 1_500_000_000L;
        private static final byte[] HEARTBEAT = new byte[13];
        private long lastPts, lastWriteNs;

        boolean due(long nowNs) {
            return lastPts > 0 && nowNs - lastWriteNs >= IDLE_NS;
        }

        void write(DataOutputStream target, Avc.Frame frame, long ptsUs, long nowNs) throws IOException {
            if (frame == null) {
                if (!due(nowNs)) return;
                target.write(HEARTBEAT);
                target.flush();
            } else {
                long pts = Math.max(lastPts + 1, ptsUs);
                writeFrame(target, frame, pts);
                lastPts = pts;
            }
            lastWriteNs = nowNs;
        }
    }

    void heartbeatIfIdle() throws IOException {
        if (publisher.due(System.nanoTime())) send(null, 0L);
    }

    void send(Avc.Frame frame, long ptsUs) throws IOException {
        if (closed) throw new EOFException();
        writingSince = System.nanoTime();
        try {
            publisher.write(out, frame, ptsUs, writingSince);
        } finally {
            writingSince = 0;
        }
    }

    boolean ended() { return closed; }

    @Override public void close() {
        closed = true;
        try { socket.close(); } catch (IOException ignored) {}
    }
}
