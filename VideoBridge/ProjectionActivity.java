package local.picodesk.video;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.app.NotificationManager;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Rect;
import android.media.projection.MediaProjectionManager;
import android.os.Bundle;
import android.view.WindowManager;
import android.widget.Toast;

/** One explicit user decision, one system picker, one new projection grant. */
public final class ProjectionActivity extends Activity {
    private static final int NOTIFICATION = 10, PICKER = 11;
    private String ticket;
    private boolean awaitingPicker;

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        Intent source = getIntent();
        ticket = source.getStringExtra("ticket");
        source.removeExtra("ticket");
        if (ProjectionService.running) {
            ticket = null;
            dialog("正在共享视频", "停止后，电脑端将不再接收画面。", "停止共享", () -> {
                stopService(new Intent(this, ProjectionService.class));
                finish();
            });
        } else if (state != null || !Bridge.validTicket(ticket)) {
            ticket = null;
            dialog("从电脑发起共享", "请在已连接的 Mac 上打开 PicoDesk 并申请新的共享会话。", "知道了", this::finish);
        } else {
            dialog("共享到连接的 Mac", "仅在你刚刚从自己的 Mac 发起共享时继续。PicoDesk 将通过 USB 传送画面，不发送声音或保存录像。"
                    + "请在系统选择器中核对共享范围。若选择整个屏幕，其他窗口和通知也可能被看见。"
                    + "\n\n可从系统通知、此应用或 Mac 随时停止。", "选择共享内容", this::confirm);
        }
    }

    private void dialog(String title, String body, String button, Runnable accept) {
        AlertDialog.Builder d = new AlertDialog.Builder(this, android.R.style.Theme_Material_Light_Dialog_Alert)
                .setTitle(title).setMessage(body).setOnCancelListener(x -> finish())
                .setPositiveButton(button, (x, which) -> accept.run());
        if (ticket != null || ProjectionService.running)
            d.setNegativeButton("取消", (x, which) -> finish());
        AlertDialog shown = d.create();
        shown.getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        shown.show();
    }

    private void confirm() {
        if (checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, NOTIFICATION);
        } else pick();
    }

    @Override public void onRequestPermissionsResult(int code, String[] permissions, int[] values) {
        super.onRequestPermissionsResult(code, permissions, values);
        if (code == NOTIFICATION && !isFinishing()) pick();
    }

    @SuppressWarnings("deprecation")
    private void pick() {
        if (awaitingPicker || !Bridge.validTicket(ticket) || ProjectionService.running) {
            finish();
            return;
        }
        if (!getSystemService(NotificationManager.class).areNotificationsEnabled()) {
            Toast.makeText(this, "通知已关闭，可重新打开本应用或在 Mac 停止共享。", Toast.LENGTH_LONG).show();
        }
        try {
            MediaProjectionManager manager = getSystemService(MediaProjectionManager.class);
            Intent picker = manager.createScreenCaptureIntent();
            awaitingPicker = true;
            startActivityForResult(picker, PICKER);
        } catch (RuntimeException e) {
            fail("系统未提供可用的屏幕共享选择器，请使用 USB 截图或官方投屏。");
        }
    }

    @SuppressWarnings("deprecation")
    @Override protected void onActivityResult(int code, int result, Intent data) {
        super.onActivityResult(code, result, data);
        if (code != PICKER || !awaitingPicker) return;
        awaitingPicker = false;
        if (result != RESULT_OK || data == null || !Bridge.validTicket(ticket)) {
            fail("未授权共享，没有发送画面。");
            return;
        }
        try {
            Rect size = getWindowManager().getMaximumWindowMetrics().getBounds();
            Intent launch = new Intent(this, ProjectionService.class)
                    .putExtra("ticket", ticket).putExtra("grant", data)
                    .putExtra("width", size.width()).putExtra("height", size.height())
                    .putExtra("dpi", getResources().getConfiguration().densityDpi);
            ticket = null;
            startForegroundService(launch);
            finish();
        } catch (RuntimeException e) {
            fail("系统不允许启动视频服务，请使用 USB 截图或官方投屏。");
        }
    }

    private void fail(String message) {
        ticket = null;
        Toast.makeText(this, message, Toast.LENGTH_LONG).show();
        finish();
    }
}
