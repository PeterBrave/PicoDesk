package local.picodesk.video;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.nio.ByteBuffer;
import java.util.Arrays;

/** One MediaCodec output picture per packet. Accept Annex B or length-prefixed AVC. */
final class Avc {
    static final int MAX = 4 * 1024 * 1024;
    private static final byte[] START = {0, 0, 0, 1};
    private byte[] sps, pps;
    private int lengthBytes = 4;
    private boolean needIdr = true;
    private ByteArrayOutputStream parts;
    private final ByteArrayOutputStream body = new ByteArrayOutputStream(32768);
    private boolean picture, idr;

    static final class Frame {
        final byte[] data;
        final boolean key;
        Frame(byte[] data, boolean key) { this.data = data; this.key = key; }
    }

    void config(ByteBuffer src) throws IOException {
        if (src != null && src.hasRemaining()) take(src.duplicate(), true, false);
    }

    Frame take(ByteBuffer src, boolean config, boolean partial) throws IOException {
        int size = src.remaining();
        if (size > MAX) throw new IOException();
        byte[] bytes = new byte[size];
        src.get(bytes);
        if (partial || parts != null) {
            if (parts == null) parts = new ByteArrayOutputStream();
            if (parts.size() + size > MAX) throw new IOException();
            parts.write(bytes, 0, size);
            if (partial) return null;
            bytes = parts.toByteArray();
            parts = null;
        }
        if (bytes.length == 0) return null;
        body.reset();
        picture = idr = false;
        if (config && bytes.length >= 7 && bytes[0] == 1 && (bytes[4] & 0xfc) == 0xfc) {
            decoderConfig(bytes);
        } else if (validLengths(bytes, lengthBytes)) {
            for (int i = 0; i < bytes.length;) {
                int n = length(bytes, i, lengthBytes);
                i += lengthBytes;
                nal(bytes, i, i + n);
                i += n;
            }
        } else {
            int start = marker(bytes, 0);
            if (start < 0) {
                // Some encoders emit a raw SPS or PPS in csd-0 / csd-1.
                if (!config) throw new IOException();
                nal(bytes, 0, bytes.length);
            } else {
                for (int i = 0; i < start; i++) if (bytes[i] != 0) throw new IOException();
                while (start >= 0) {
                    int at = start + 3;
                    start = marker(bytes, at);
                    int end = start < 0 ? bytes.length : start;
                    while (end > at && bytes[end - 1] == 0) end--;
                    if (end > at) nal(bytes, at, end);
                }
            }
        }
        if (!picture || (needIdr && !idr)) return null;
        if (!idr) return new Frame(body.toByteArray(), false);
        if (sps == null || pps == null) return null;
        int n = 8 + sps.length + pps.length + body.size();
        if (n > MAX) throw new IOException();
        ByteArrayOutputStream sync = new ByteArrayOutputStream(n);
        sync.write(START);
        sync.write(sps);
        sync.write(START);
        sync.write(pps);
        body.writeTo(sync);
        needIdr = false;
        return new Frame(sync.toByteArray(), true);
    }

    private void decoderConfig(byte[] b) throws IOException {
        lengthBytes = 1 + (b[4] & 3);
        int i = 5;
        for (int group = 0; group < 2; group++) {
            if (i >= b.length) throw new IOException();
            int count = b[i++] & (group == 0 ? 31 : 255);
            for (int k = 0; k < count; k++) {
                if (i + 2 > b.length) throw new IOException();
                int n = length(b, i, 2);
                i += 2;
                if (n <= 0 || i + n > b.length || (b[i] & 31) != 7 + group)
                    throw new IOException();
                nal(b, i, i + n);
                i += n;
            }
        }
    }

    private static boolean validLengths(byte[] b, int width) {
        for (int i = 0; i < b.length;) {
            if (i + width >= b.length) return false;
            int n = length(b, i, width);
            i += width;
            if (n <= 0 || n > b.length - i || (b[i] & 0x80) != 0 || (b[i] & 31) == 0)
                return false;
            i += n;
        }
        return true;
    }

    private static int length(byte[] b, int i, int width) {
        int n = 0;
        for (int k = 0; k < width; k++) n = (n << 8) | (b[i + k] & 255);
        return n;
    }

    // Find the 00 00 01 suffix of both three- and four-byte start codes.
    private static int marker(byte[] b, int from) {
        for (int i = from; i + 2 < b.length; i++)
            if (b[i] == 0 && b[i + 1] == 0 && b[i + 2] == 1) return i;
        return -1;
    }

    private void nal(byte[] b, int from, int end) throws IOException {
        int type = b[from] & 31;
        int n = end - from;
        if ((b[from] & 0x80) != 0 || type == 0 || type >= 24) throw new IOException();
        if (type == 7 || type == 8) {
            if (n > 65535 || n < (type == 7 ? 4 : 2)) throw new IOException();
            byte[] value = Arrays.copyOfRange(b, from, end);
            if (!Arrays.equals(type == 7 ? sps : pps, value)) needIdr = true;
            if (type == 7) sps = value;
            else pps = value;
            return;
        }
        if (type == 9 || type == 10 || type == 11 || type == 12) return;
        if (type >= 1 && type <= 5) picture = true;
        if (type == 5) idr = true;
        if (body.size() + 4 + n > MAX) throw new IOException();
        body.write(START);
        body.write(b, from, n);
    }
}
