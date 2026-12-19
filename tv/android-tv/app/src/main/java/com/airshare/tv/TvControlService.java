package com.airshare.tv;

import android.app.Activity;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.os.Build;
import android.os.IBinder;
import android.provider.Settings;

import java.net.NetworkInterface;
import java.util.Collections;

/** Foreground TV agent: starts the HTTP server and UDP advertisement. */
public final class TvControlService extends Service {
    public static final String ACTION_START = "com.airshare.tv.START";
    public static final String ACTION_REQUEST_PROJECTION = "com.airshare.tv.REQUEST_PROJECTION";
    public static final String ACTION_PROJECTION_RESULT = "com.airshare.tv.PROJECTION_RESULT";
    private static final String CHANNEL_ID = "airshare_tv";
    private static final int NOTIFICATION_ID = 4101;

    private CaptureManager captureManager;
    private InstallManager installManager;
    private ControlHttpServer httpServer;
    private DiscoveryAdvertiser discovery;

    public static void start(Context context) {
        Intent intent = new Intent(context, TvControlService.class).setAction(ACTION_START);
        if (Build.VERSION.SDK_INT >= 26) {
            context.startForegroundService(intent);
        } else {
            context.startService(intent);
        }
    }

    public static void requestProjection(Context context) {
        Intent intent = new Intent(context, TvControlService.class).setAction(ACTION_REQUEST_PROJECTION);
        if (Build.VERSION.SDK_INT >= 26) {
            context.startForegroundService(intent);
        } else {
            context.startService(intent);
        }
    }

    public static void deliverProjectionResult(Context context, int resultCode, Intent data) {
        Intent intent = new Intent(context, TvControlService.class)
                .setAction(ACTION_PROJECTION_RESULT)
                .putExtra("resultCode", resultCode)
                .putExtra("data", data);
        if (Build.VERSION.SDK_INT >= 26) {
            context.startForegroundService(intent);
        } else {
            context.startService(intent);
        }
    }

    @Override
    public void onCreate() {
        super.onCreate();
        captureManager = new CaptureManager(this);
        installManager = new InstallManager(this);
        startForegroundNow();
        try {
            httpServer = new ControlHttpServer(this, this);
            httpServer.start();
        } catch (Exception error) {
            // The UI still stays alive so the user can see what went wrong.
            android.util.Log.e("AirShareTV", "HTTP server failed", error);
        }
        discovery = new DiscoveryAdvertiser(this, getDeviceName(), ControlHttpServer.PORT);
        discovery.start();
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        String action = intent == null ? "" : intent.getAction();
        startForegroundNow();
        if (ACTION_REQUEST_PROJECTION.equals(action)) {
            requestProjectionNow();
        } else if (ACTION_PROJECTION_RESULT.equals(action)) {
            int resultCode = intent.getIntExtra("resultCode", Activity.RESULT_CANCELED);
            Intent data = intent.getParcelableExtra("data");
            captureManager.deliverResult(resultCode, data);
        }
        return START_STICKY;
    }

    @Override
    public void onDestroy() {
        if (httpServer != null) {
            httpServer.stop();
        }
        if (discovery != null) {
            discovery.stop();
        }
        if (captureManager != null) {
            captureManager.releaseProjection();
        }
        super.onDestroy();
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }

    public void requestProjection() {
        requestProjectionNow();
    }

    private void requestProjectionNow() {
        new android.os.Handler(android.os.Looper.getMainLooper()).post(() -> {
            try {
                Intent consent = new Intent(this, CaptureConsentActivity.class)
                        .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK
                                | Intent.FLAG_ACTIVITY_NO_HISTORY
                                | Intent.FLAG_ACTIVITY_CLEAR_TOP);
                startActivity(consent);
            } catch (Exception error) {
                android.util.Log.e("AirShareTV", "Unable to request projection", error);
            }
        });
    }

    private void startForegroundNow() {
        if (Build.VERSION.SDK_INT >= 26) {
            NotificationManager manager = (NotificationManager) getSystemService(NOTIFICATION_SERVICE);
            if (manager.getNotificationChannel(CHANNEL_ID) == null) {
                NotificationChannel channel = new NotificationChannel(
                        CHANNEL_ID,
                        "纸飞机 TV",
                        NotificationManager.IMPORTANCE_LOW
                );
                channel.setDescription("等待电脑控制电视");
                manager.createNotificationChannel(channel);
            }
        }
        Intent open = new Intent(this, MainActivity.class);
        int pendingFlags = PendingIntent.FLAG_UPDATE_CURRENT;
        if (Build.VERSION.SDK_INT >= 23) {
            pendingFlags |= PendingIntent.FLAG_IMMUTABLE;
        }
        PendingIntent pendingIntent = PendingIntent.getActivity(this, 0, open, pendingFlags);
        Notification.Builder builder = Build.VERSION.SDK_INT >= 26
                ? new Notification.Builder(this, CHANNEL_ID)
                : new Notification.Builder(this);
        builder.setSmallIcon(android.R.drawable.stat_sys_upload)
                .setContentTitle("纸飞机 TV")
                .setContentText("等待电脑控制 · 截屏 / 录屏 / 安装 APK")
                .setContentIntent(pendingIntent)
                .setOngoing(true);
        startForeground(NOTIFICATION_ID, builder.build());
    }

    public String getDeviceName() {
        String model = Build.MODEL == null ? "Android TV" : Build.MODEL;
        return model.startsWith("AirShare") ? model : "AirShare TV · " + model;
    }

    public String getControlUrl() {
        return "http://" + localIpv4() + ":" + ControlHttpServer.PORT + "/";
    }

    public CaptureManager getCaptureManager() {
        return captureManager;
    }

    public InstallManager getInstallManager() {
        return installManager;
    }

    private static String localIpv4() {
        try {
            for (NetworkInterface network : Collections.list(NetworkInterface.getNetworkInterfaces())) {
                if (network.isLoopback() || !network.isUp()) {
                    continue;
                }
                for (java.net.InetAddress address : Collections.list(network.getInetAddresses())) {
                    if (address instanceof java.net.Inet4Address && !address.isLoopbackAddress()) {
                        String host = address.getHostAddress();
                        if (host != null && !host.startsWith("169.254.")) {
                            return host;
                        }
                    }
                }
            }
        } catch (Exception ignored) {
        }
        return "127.0.0.1";
    }
}
