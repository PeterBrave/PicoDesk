package local.picodesk.video;

import android.app.Activity;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.graphics.drawable.Icon;
import android.hardware.display.DisplayManager;
import android.hardware.display.VirtualDisplay;
import android.media.MediaCodec;
import android.media.MediaCodecInfo;
import android.media.MediaCodecList;
import android.media.MediaFormat;
import android.media.projection.MediaProjection;
import android.media.projection.MediaProjectionManager;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.os.SystemClock;
import android.util.Size;
import android.view.Surface;
import android.widget.Toast;
import java.io.IOException;
import java.nio.ByteBuffer;

public final class ProjectionService extends Service {
    private static final String CHANNEL = "video-share";
    private static final String STOP = "local.picodesk.video.STOP";
    static volatile boolean running;
    private final Handler main = new Handler(Looper.getMainLooper());
    private Session current;

    @Override public IBinder onBind(Intent intent) { return null; }

    private Notification notification() {
        NotificationChannel channel = new NotificationChannel(CHANNEL, "视频共享", NotificationManager.IMPORTANCE_LOW);
        channel.setShowBadge(false);
        getSystemService(NotificationManager.class).createNotificationChannel(channel);
        PendingIntent stop = PendingIntent.getService(this, 1, new Intent(this, ProjectionService.class)
                .setAction(STOP), PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
        PendingIntent manage = PendingIntent.getActivity(this, 2, new Intent(this, ProjectionActivity.class),
                PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
        return new Notification.Builder(this, CHANNEL)
                .setSmallIcon(R.drawable.ic_share).setOngoing(true).setOnlyAlertOnce(true)
                .setCategory(Notification.CATEGORY_SERVICE)
                .setForegroundServiceBehavior(Notification.FOREGROUND_SERVICE_IMMEDIATE)
                .setContentTitle("正在共享到 PicoDesk")
                .setContentText("仅视频 · USB 连接 · 点此管理")
                .setContentIntent(manage)
                .addAction(new Notification.Action.Builder(Icon.createWithResource(this, R.drawable.ic_share),
                        "停止共享", stop).build()).build();
    }

    @Override public int onStartCommand(Intent cmd, int flags, int id) {
        if (cmd == null || STOP.equals(cmd.getAction())) {
            if (current != null) current.cancel();
            stopSelf();
            return START_NOT_STICKY;
        }
        if (current != null) return START_NOT_STICKY;
        String ticket = cmd.getStringExtra("ticket");
        Intent grant = cmd.getParcelableExtra("grant", Intent.class);
        cmd.removeExtra("ticket");
        cmd.removeExtra("grant");
        if (grant == null || !Bridge.validTicket(ticket)) {
            stopSelf();
            return START_NOT_STICKY;
        }
        try {
            startForeground(78, notification(), ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PROJECTION);
            current = new Session(ticket, grant, new Size(cmd.getIntExtra("width", 0),
                    cmd.getIntExtra("height", 0)), cmd.getIntExtra("dpi", 0));
            running = true;
            new Thread(current, "PicoDesk-AVC").start();
        } catch (RuntimeException e) {
            Toast.makeText(this, "无法开启系统视频共享，已停止。", Toast.LENGTH_LONG).show();
            stopSelf();
        }
        return START_NOT_STICKY;
    }

    @Override public void onDestroy() {
        if (current != null) current.cancel();
        current = null;
        running = false;
        stopForeground(STOP_FOREGROUND_REMOVE);
        super.onDestroy();
    }

    private final class Session implements Runnable {
        private final Bridge link = new Bridge();
        private String ticket;
        private Intent grant;
        private final int dpi;
        private volatile Size requested;
        private volatile boolean cancelled;
        private MediaProjection projection;
        private VirtualDisplay display;
        private Encoder encoder;
        private final MediaProjection.Callback callback = new MediaProjection.Callback() {
            @Override public void onStop() { cancel(); }
            @Override public void onCapturedContentResize(int width, int height) {
                if (width > 0 && height > 0) requested = new Size(width, height);
            }
        };

        Session(String ticket, Intent grant, Size initial, int density) {
            this.ticket = ticket;
            this.grant = grant;
            requested = initial;
            dpi = density;
        }

        void cancel() {
            cancelled = true;
            link.close();
        }

        @Override public void run() {
            String reason = "未连接到 PicoDesk。请检查 USB 并重新发起共享。";
            try {
                // Avoid even creating a projection for a rejected or expired ticket.
                link.open(ticket);
                ticket = null;
                if (cancelled || link.ended()) return;
                reason = "系统不支持此次视频共享，请使用 USB 截图或官方投屏。";
                MediaProjectionManager manager = getSystemService(MediaProjectionManager.class);
                projection = manager.getMediaProjection(Activity.RESULT_OK, grant);
                grant = null;
                if (projection == null || dpi <= 0) return;
                projection.registerCallback(callback, main);
                Size size = null;
                while (!cancelled && !link.ended()) {
                    Size next = requested;
                    if (!next.equals(size)) {
                        reason = "系统未能建立视频画面或 AVC 编码器，请切回 USB 截图。";
                        configure(next);
                        size = next;
                    }
                    reason = "此设备未输出可用的 AVC 视频，请切回 USB 截图。";
                    Avc.Frame frame = encoder.poll();
                    if (cancelled || link.ended()) break;
                    reason = "视频连接已结束。";
                    if (frame == null || !size.equals(requested)) {
                        link.heartbeatIfIdle();
                        continue;
                    }
                    link.send(frame, encoder.ptsUs);
                }
                reason = null; // Normal Mac disconnect.
            } catch (IOException | RuntimeException e) {
                // Show only a fixed, local diagnosis. Never report Intent data, images or tokens.
            } finally {
                ticket = null;
                grant = null;
                link.close();
                if (display != null) try { display.release(); } catch (RuntimeException ignored) {}
                if (encoder != null) encoder.release();
                if (projection != null) {
                    try { projection.unregisterCallback(callback); } catch (RuntimeException ignored) {}
                    try { projection.stop(); } catch (RuntimeException ignored) {}
                }
                final String message = reason;
                main.post(() -> {
                    if (current != this) return;
                    if (!cancelled && message != null)
                        Toast.makeText(ProjectionService.this, message, Toast.LENGTH_LONG).show();
                    stopSelf();
                });
            }
        }

        private void configure(Size input) throws IOException {
            Plan plan = Plan.choose(input);
            if (encoder != null) {
                if (encoder.width == plan.w && encoder.height == plan.h) return;
                // A projection grant permits one VirtualDisplay. Resize that display in place.
                display.setSurface(null);
                encoder.release();
            }
            encoder = new Encoder(plan);
            encoder.start(plan);
            if (display == null) {
                display = projection.createVirtualDisplay("PicoDesk", plan.w, plan.h, dpi,
                        DisplayManager.VIRTUAL_DISPLAY_FLAG_AUTO_MIRROR, encoder.surface, null, main);
                if (display == null) throw new IOException();
            } else {
                display.resize(plan.w, plan.h, dpi);
                display.setSurface(encoder.surface);
            }
        }
    }

    private static final class Plan {
        final String codec;
        final int w, h, bitrate, profile;
        Plan(String name, int w, int h, int bitrate, int profile) {
            codec = name;
            this.w = w;
            this.h = h;
            this.bitrate = bitrate;
            this.profile = profile;
        }

        static Plan choose(Size input) throws IOException {
            int sw = input.getWidth(), sh = input.getHeight();
            if (sw < 2 || sh < 2) throw new IOException();
            MediaCodecInfo[] codecs = new MediaCodecList(MediaCodecList.REGULAR_CODECS).getCodecInfos();
            for (boolean hardware : new boolean[]{true, false}) {
                for (int edge : new int[]{1440, 1280, 1080, 960, 720, 640}) {
                    double scale = Math.min(1., (double)edge / Math.max(sw, sh));
                    for (MediaCodecInfo info : codecs) {
                        if (!info.isEncoder() || info.isHardwareAccelerated() != hardware || info.isAlias()) continue;
                        try {
                            MediaCodecInfo.CodecCapabilities caps =
                                    info.getCapabilitiesForType(MediaFormat.MIMETYPE_VIDEO_AVC);
                            boolean surface = false;
                            for (int color : caps.colorFormats)
                                if (color == MediaCodecInfo.CodecCapabilities.COLOR_FormatSurface) surface = true;
                            if (!surface) continue;
                            MediaCodecInfo.VideoCapabilities v = caps.getVideoCapabilities();
                            int aw = Math.max(2, v.getWidthAlignment()), ah = Math.max(2, v.getHeightAlignment());
                            int w = (int)(sw * scale / aw + 1e-6) * aw;
                            int h = (int)(sh * scale / ah + 1e-6) * ah;
                            if (w < 2 || h < 2 || !v.areSizeAndRateSupported(w, h, 30.0)) continue;
                            int profile = 0;
                            for (MediaCodecInfo.CodecProfileLevel p : caps.profileLevels) {
                                if (p.profile == MediaCodecInfo.CodecProfileLevel.AVCProfileBaseline) {
                                    profile = p.profile;
                                    break;
                                }
                                if (p.profile == MediaCodecInfo.CodecProfileLevel.AVCProfileConstrainedBaseline)
                                    profile = p.profile;
                            }
                            int bitrate = v.getBitrateRange().clamp(Math.max(1_800_000, Math.min(8_000_000, w * h * 5)));
                            return new Plan(info.getName(), w, h, bitrate, profile);
                        } catch (IllegalArgumentException ignored) { /* not AVC */ }
                    }
                }
            }
            throw new IOException();
        }
    }

    private static final class Encoder {
        final int width, height;
        private final MediaCodec.BufferInfo info = new MediaCodec.BufferInfo();
        private final Avc avc = new Avc();
        private MediaCodec codec;
        private Surface surface;
        private long ptsUs, firstDeadlineMs;

        Encoder(Plan plan) { width = plan.w; height = plan.h; }

        void start(Plan plan) throws IOException {
            MediaFormat f = MediaFormat.createVideoFormat(MediaFormat.MIMETYPE_VIDEO_AVC, width, height);
            f.setInteger(MediaFormat.KEY_COLOR_FORMAT, MediaCodecInfo.CodecCapabilities.COLOR_FormatSurface);
            f.setInteger(MediaFormat.KEY_BIT_RATE, plan.bitrate);
            f.setInteger(MediaFormat.KEY_FRAME_RATE, 30);
            f.setFloat(MediaFormat.KEY_MAX_FPS_TO_ENCODER, 30f);
            // Ask the surface encoder to refresh once after 500 ms of idle input.
            // Codec output may repeat content and is not a count of source updates.
            f.setLong(MediaFormat.KEY_REPEAT_PREVIOUS_FRAME_AFTER, 500_000L);
            f.setInteger(MediaFormat.KEY_I_FRAME_INTERVAL, 1);
            f.setInteger(MediaFormat.KEY_MAX_B_FRAMES, 0);
            f.setInteger(MediaFormat.KEY_PRIORITY, 0);
            if (plan.profile != 0) f.setInteger(MediaFormat.KEY_PROFILE, plan.profile);
            codec = MediaCodec.createByCodecName(plan.codec);
            codec.configure(f, null, null, MediaCodec.CONFIGURE_FLAG_ENCODE);
            surface = codec.createInputSurface();
            codec.start();
            firstDeadlineMs = SystemClock.elapsedRealtime() + 4000;
        }

        Avc.Frame poll() throws IOException {
            if (firstDeadlineMs != 0 && SystemClock.elapsedRealtime() > firstDeadlineMs) throw new IOException();
            int id = codec.dequeueOutputBuffer(info, 20000L);
            if (id == MediaCodec.INFO_OUTPUT_FORMAT_CHANGED) {
                MediaFormat f = codec.getOutputFormat();
                avc.config(f.getByteBuffer("csd-0"));
                avc.config(f.getByteBuffer("csd-1"));
            }
            if (id < 0) return null;
            try {
                if ((info.flags & MediaCodec.BUFFER_FLAG_END_OF_STREAM) != 0) throw new IOException();
                if (info.size == 0) return null;
                ByteBuffer buffer = codec.getOutputBuffer(id);
                if (buffer == null || info.size > Avc.MAX) throw new IOException();
                buffer.position(info.offset);
                buffer.limit(info.offset + info.size);
                Avc.Frame result = avc.take(buffer,
                        (info.flags & MediaCodec.BUFFER_FLAG_CODEC_CONFIG) != 0,
                        (info.flags & MediaCodec.BUFFER_FLAG_PARTIAL_FRAME) != 0);
                if (result != null) {
                    firstDeadlineMs = 0;
                    ptsUs = info.presentationTimeUs;
                }
                return result;
            } finally {
                codec.releaseOutputBuffer(id, false);
            }
        }

        void release() {
            if (codec != null) {
                try { codec.stop(); } catch (RuntimeException ignored) {}
                try { codec.release(); } catch (RuntimeException ignored) {}
                codec = null;
            }
            if (surface != null) {
                try { surface.release(); } catch (RuntimeException ignored) {}
                surface = null;
            }
        }
    }
}
