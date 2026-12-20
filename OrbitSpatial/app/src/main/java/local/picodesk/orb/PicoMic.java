package local.picodesk.orb;

import android.Manifest;
import android.content.Context;
import android.content.pm.PackageManager;
import android.media.AudioFormat;
import android.media.AudioRecord;
import android.media.MediaRecorder;
import android.os.PowerManager;
import android.os.SystemClock;

import java.io.IOException;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.Proxy;
import java.net.URL;
import java.util.Arrays;

/**
 * Loopback-only USB microphone source. The visible host is responsible for
 * consent, the runtime permission and its foreground-service lifecycle.
 * Each new recording requires a successful zero-byte preflight.
 */
public final class PicoMic {
    private static final String ENDPOINT = "http://127.0.0.1:8788/view/mic";
    private static final int RATE = 16000;
    private static final int SAMPLES = 2400; // 150 ms of one-channel PCM
    private static final int BYTES = SAMPLES * 2;
    private static final int TIMEOUT = 1500;
    private static final byte[] EMPTY = new byte[0];

    private final Context context;
    private final String key;
    private final String commandKey=OrbFeed.control;
    private final PowerManager power;
    private volatile Session session;
    private volatile boolean rejected;

    public PicoMic(Context context, String key) {
        this.context = context.getApplicationContext();
        this.key = key;
        this.power = this.context.getSystemService(PowerManager.class);
        rejected = key == null || !key.matches("[a-f0-9]{48}") || !commandKey.matches("[a-f0-9]{48}");
    }

    /** Called by the host on the main thread. No Android permission dialog is started here. */
    public synchronized void start() {
        if (rejected || session != null || !permitted() || !awake()) return;
        Session next = new Session();
        session = next;
        next.guard.start();
        next.worker.start();
    }

    /** Revoke the session immediately. Network teardown and recorder release run off the UI thread. */
    public synchronized void stop() {
        Session previous = session;
        session = null;
        if (previous != null) {
            previous.worker.interrupt();
            previous.guard.interrupt();
        }
    }

    public String status() {
        Session current = session;
        if (rejected || !permitted()) return "blocked";
        return current == null ? "idle" : current.state;
    }

    /** RMS of the last complete 150 ms frame, scaled from -58 dBFS to -12 dBFS. */
    public float level() {
        Session current = session;
        if (current == null || !"listening".equals(current.state)
                || SystemClock.elapsedRealtime() - current.levelAt > 300) return 0f;
        return current.amplitude;
    }

    private boolean permitted() {
        return context.checkSelfPermission(Manifest.permission.RECORD_AUDIO)
                == PackageManager.PERMISSION_GRANTED;
    }

    private boolean awake() {
        return power != null && power.isInteractive();
    }

    private final class Session {
        private final Thread worker = new Thread(this::run, "PicoMic-USB");
        private final Thread guard = new Thread(this::monitor, "PicoMic-Guard");
        private final Object audioLock = new Object();
        private final short[] samples = new short[SAMPLES];
        private final byte[] pcm = new byte[BYTES];
        private volatile AudioRecord recorder;
        private volatile HttpURLConnection activeConnection;
        private volatile long deadline;
        private volatile boolean interrupted;
        private volatile String state = "idle";
        private volatile float amplitude;
        private volatile long levelAt;

        private boolean active() { return session == this && !rejected; }
        private boolean ready() { return active() && !interrupted && awake() && permitted(); }

        // A stalled request must not keep the microphone running across sleep,
        // a permission change, a host stop or the end-to-end POST deadline.
        private void monitor() {
            try {
                while (active()) {
                    long until = deadline;
                    if (!interrupted && (recorder != null || activeConnection != null)
                            && (!awake() || !permitted() ||
                                (until != 0 && SystemClock.elapsedRealtime() >= until))) {
                        interrupted = true;
                        dropRecorder();
                        state = !permitted() ? "blocked" : !awake() ? "idle" : "error";
                        disconnect();
                    }
                    Thread.sleep(50);
                }
            } catch (InterruptedException ignored) {
                // Host stopped or the worker already exited.
            } finally {
                dropRecorder();
                disconnect();
            }
        }

        private void disconnect() {
            HttpURLConnection current = activeConnection;
            if (current != null) {
                try { current.disconnect(); } catch (RuntimeException ignored) {}
            }
        }

        private void dropRecorder() {
            synchronized (audioLock) {
                AudioRecord current = recorder;
                recorder = null;
                if (current != null) {
                    try { current.stop(); } catch (RuntimeException ignored) {}
                    try { current.release(); } catch (RuntimeException ignored) {}
                }
                amplitude = 0;
                levelAt = 0;
                if ("listening".equals(state)) state = "idle";
            }
        }

        private boolean openRecorder() {
            int min = AudioRecord.getMinBufferSize(RATE, AudioFormat.CHANNEL_IN_MONO,
                    AudioFormat.ENCODING_PCM_16BIT);
            if (min <= 0) return false;
            int buffer = Math.max(4 * BYTES, 2 * min);
            int[] sources = {MediaRecorder.AudioSource.VOICE_RECOGNITION, MediaRecorder.AudioSource.MIC};
            for (int source : sources) {
                synchronized (audioLock) {
                    if (!ready()) return false;
                    try {
                        recorder = new AudioRecord(source, RATE, AudioFormat.CHANNEL_IN_MONO,
                                AudioFormat.ENCODING_PCM_16BIT, buffer);
                        if (recorder.getState() == AudioRecord.STATE_INITIALIZED && ready()) {
                            recorder.startRecording();
                            if (recorder.getRecordingState() == AudioRecord.RECORDSTATE_RECORDING && ready()) {
                                state = "listening";
                                return true;
                            }
                        }
                    } catch (SecurityException denied) {
                        dropRecorder();
                        return false;
                    } catch (IllegalArgumentException | IllegalStateException unavailable) {
                        // Some headsets only expose the standard MIC source.
                    }
                    dropRecorder();
                }
            }
            return false;
        }

        private boolean readPacket() throws InterruptedException {
            int offset = 0;
            long limit = SystemClock.elapsedRealtime() + TIMEOUT;
            while (offset < SAMPLES) {
                if (!ready() || SystemClock.elapsedRealtime() >= limit) return false;
                int count;
                synchronized (audioLock) {
                    if (recorder == null || !ready()) return false;
                    count = recorder.read(samples, offset, SAMPLES - offset, AudioRecord.READ_NON_BLOCKING);
                }
                if (count < 0) return false;
                if (count == 0) Thread.sleep(8);
                offset += count;
            }
            long sum = 0;
            for (int i = 0; i < SAMPLES; i++) {
                int s = samples[i];
                sum += (long)s * s;
                pcm[2*i] = (byte) s;
                pcm[2*i+1] = (byte) (s >>> 8);
            }
            double db = 10 * Math.log10(Math.max(1d, (double)sum / SAMPLES) / (32768d * 32768d));
            amplitude = (float)Math.max(0, Math.min(1, (db + 58) / 46));
            levelAt = SystemClock.elapsedRealtime();
            return ready();
        }

        private boolean post(byte[] payload) throws IOException {
            if (!ready()) return false;
            HttpURLConnection h = (HttpURLConnection)new URL(ENDPOINT).openConnection(Proxy.NO_PROXY);
            final long limit = SystemClock.elapsedRealtime() + TIMEOUT;
            deadline = limit;
            activeConnection = h;
            try {
                h.setInstanceFollowRedirects(false);
                h.setUseCaches(false);
                h.setConnectTimeout(TIMEOUT);
                h.setReadTimeout(TIMEOUT);
                h.setRequestMethod("POST");
                h.setDoOutput(true);
                h.setFixedLengthStreamingMode(payload.length);
                h.setRequestProperty("Content-Type", "application/octet-stream");
                h.setRequestProperty("X-View-Key", key);h.setRequestProperty("X-Orb-Command",commandKey);
                if (!ready()) return false;
                try (OutputStream stream = h.getOutputStream()) {
                    if (!ready()) return false;
                    if (payload.length > 0) stream.write(payload);
                }
                int status = h.getResponseCode();
                if (active() && (status == HttpURLConnection.HTTP_FORBIDDEN
                        || status == HttpURLConnection.HTTP_UNAUTHORIZED)) rejected = true;
                return status == HttpURLConnection.HTTP_NO_CONTENT
                        && SystemClock.elapsedRealtime() < limit && ready();
            } finally {
                activeConnection = null;
                deadline = 0;
                try { h.disconnect(); } catch (RuntimeException ignored) {}
            }
        }

        private void run() {
            try {
                while (active()) {
                    interrupted = false;
                    try {
                        if (ready() && post(EMPTY) && ready() && openRecorder()) {
                            while (ready() && readPacket() && post(pcm)) {
                                // Never queue old audio or retry a nonempty packet.
                                Arrays.fill(samples, (short)0);
                                Arrays.fill(pcm, (byte)0);
                            }
                        }
                    } catch (IOException | RuntimeException ignored) {
                        // Neither connection details nor recordings are logged.
                    } finally {
                        dropRecorder();
                        Arrays.fill(samples, (short)0);
                        Arrays.fill(pcm, (byte)0);
                    }
                    if (!active()) break;
                    state = !permitted() ? "blocked" : !awake() ? "idle" : "error";
                    Thread.sleep(1000);
                }
            } catch (InterruptedException ignored) {
                // Explicit host stop.
            } finally {
                dropRecorder();
                guard.interrupt();
                state = rejected ? "blocked" : "idle";
            }
        }
    }
}
