package com.airshare.tv;

import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageInstaller;
import android.os.Build;
import android.provider.Settings;
import android.net.Uri;

import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;

/** Starts a PackageInstaller session. Android TV asks the user to confirm. */
public final class InstallManager {
    public static final String ACTION_INSTALL_RESULT = "com.airshare.tv.INSTALL_RESULT";
    private Context context;
    private static volatile String status = "idle";
    private static volatile String message = "尚未安装";

    public InstallManager(Context context) {
        this.context = context.getApplicationContext();
    }

    public static void setResult(String value, String detail) {
        status = value;
        message = detail == null ? "" : detail;
    }

    public static String getStatus() {
        return status;
    }

    public static String getMessage() {
        return message;
    }

    public void startInstall(InputStream input, long length) throws IOException {
        if (length <= 0) {
            throw new IOException("APK 文件为空");
        }
        if (length > 500L * 1024 * 1024) {
            throw new IOException("APK 文件过大");
        }
        if (Build.VERSION.SDK_INT >= 26 && !context.getPackageManager().canRequestPackageInstalls()) {
            Intent settings = new Intent(
                    Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                    Uri.parse("package:" + context.getPackageName())
            );
            settings.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            try {
                context.startActivity(settings);
            } catch (Exception ignored) {
            }
            setResult("needs_permission", "请先在电视上允许“纸飞机 TV”安装未知应用");
            throw new IOException("请先在电视上允许“纸飞机 TV”安装未知应用");
        }

        PackageInstaller installer = context.getPackageManager().getPackageInstaller();
        PackageInstaller.SessionParams params =
                new PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL);
        params.setSize(length);
        int sessionId = installer.createSession(params);
        PackageInstaller.Session session = installer.openSession(sessionId);
        long remaining = length;
        try (OutputStream output = session.openWrite("airshare.apk", 0, length)) {
            byte[] buffer = new byte[64 * 1024];
            while (remaining > 0) {
                int read = input.read(buffer, 0, (int) Math.min(buffer.length, remaining));
                if (read < 0) {
                    throw new IOException("APK 上传中断");
                }
                output.write(buffer, 0, read);
                remaining -= read;
            }
        } catch (IOException error) {
            try {
                session.abandon();
            } catch (Exception ignored) {
            }
            throw error;
        }

        Intent result = new Intent(context, InstallResultReceiver.class)
                .setAction(ACTION_INSTALL_RESULT)
                .putExtra("session", sessionId);
        int flags = PendingIntent.FLAG_UPDATE_CURRENT;
        if (Build.VERSION.SDK_INT >= 31) {
            flags |= PendingIntent.FLAG_MUTABLE;
        }
        PendingIntent pendingIntent = PendingIntent.getBroadcast(context, sessionId, result, flags);
        setResult("pending", "等待电视确认安装");
        session.commit(pendingIntent.getIntentSender());
    }
}
