package com.airshare.tv;

import android.Manifest;
import android.app.Activity;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.graphics.Typeface;
import android.os.Build;
import android.os.Bundle;
import android.view.Gravity;
import android.view.View;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.TextView;

/** Minimal television screen; day-to-day controls live in the computer UI. */
public final class MainActivity extends Activity {
    private static final int REQUEST_NOTIFICATIONS = 4103;
    private TextView urlView;
    private TextView stateView;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        TvControlService.start(this);
        if (Build.VERSION.SDK_INT >= 33
                && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, REQUEST_NOTIFICATIONS);
        }
        setContentView(buildContent());
        refresh();
    }

    @Override
    protected void onResume() {
        super.onResume();
        refresh();
    }

    private View buildContent() {
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setGravity(Gravity.CENTER_VERTICAL);
        root.setPadding(96, 64, 96, 64);
        root.setBackgroundColor(Color.rgb(12, 25, 21));

        TextView title = new TextView(this);
        title.setText("纸飞机 TV");
        title.setTextColor(Color.rgb(248, 242, 231));
        title.setTextSize(54f);
        title.setTypeface(null, Typeface.BOLD);
        root.addView(title);

        TextView subtitle = new TextView(this);
        subtitle.setText("电视端已就绪。请在电脑上的纸飞机里选择这台电视，或打开下面的地址。");
        subtitle.setTextColor(Color.rgb(191, 201, 193));
        subtitle.setTextSize(22f);
        subtitle.setPadding(0, 24, 0, 24);
        root.addView(subtitle);

        urlView = new TextView(this);
        urlView.setTextColor(Color.rgb(242, 163, 118));
        urlView.setTextSize(26f);
        urlView.setPadding(0, 8, 0, 24);
        root.addView(urlView);

        stateView = new TextView(this);
        stateView.setTextColor(Color.rgb(175, 196, 186));
        stateView.setTextSize(20f);
        stateView.setText("截屏/录屏：等待电脑请求\nAPK 安装：由电视系统确认");
        stateView.setPadding(0, 0, 0, 32);
        root.addView(stateView);

        LinearLayout actions = new LinearLayout(this);
        actions.setOrientation(LinearLayout.HORIZONTAL);

        Button returnButton = new Button(this);
        returnButton.setText("返回电视");
        returnButton.setTextSize(20f);
        returnButton.setOnClickListener(view -> finish());
        actions.addView(returnButton);

        Button captureButton = new Button(this);
        captureButton.setText("允许屏幕捕获");
        captureButton.setTextSize(20f);
        captureButton.setPadding(24, 0, 24, 0);
        captureButton.setOnClickListener(view -> {
            TvControlService.requestProjection(getApplicationContext());
            finish();
        });
        actions.addView(captureButton);

        Button refreshButton = new Button(this);
        refreshButton.setText("刷新地址");
        refreshButton.setTextSize(20f);
        refreshButton.setPadding(24, 0, 24, 0);
        refreshButton.setOnClickListener(view -> refresh());
        actions.addView(refreshButton);
        root.addView(actions);

        TextView note = new TextView(this);
        note.setText("截屏/录屏需要电视遥控器先确认系统授权；电视重启后可能需要重新确认。");
        note.setTextColor(Color.rgb(122, 143, 133));
        note.setTextSize(17f);
        note.setPadding(0, 32, 0, 0);
        root.addView(note);
        return root;
    }

    private void refresh() {
        if (urlView == null) {
            return;
        }
        urlView.setText("http://" + localIpv4() + ":" + ControlHttpServer.PORT + "/");
        stateView.setText("截屏/录屏：等待电脑请求\nAPK 安装：由电视系统确认");
    }

    private String localIpv4() {
        try {
            for (java.net.NetworkInterface network : java.util.Collections.list(java.net.NetworkInterface.getNetworkInterfaces())) {
                if (network.isLoopback() || !network.isUp()) {
                    continue;
                }
                for (java.net.InetAddress address : java.util.Collections.list(network.getInetAddresses())) {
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
