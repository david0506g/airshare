package com.airshare.tv;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageInstaller;

/** Receives the final status from the Android package installer. */
public final class InstallResultReceiver extends BroadcastReceiver {
    @Override
    public void onReceive(Context context, Intent intent) {
        int status = intent.getIntExtra(PackageInstaller.EXTRA_STATUS, PackageInstaller.STATUS_FAILURE);
        String message = intent.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE);
        if (status == PackageInstaller.STATUS_PENDING_USER_ACTION) {
            Object extra = intent.getParcelableExtra(Intent.EXTRA_INTENT);
            if (extra instanceof Intent) {
                Intent confirm = (Intent) extra;
                confirm.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                try {
                    context.startActivity(confirm);
                } catch (Exception ignored) {
                }
            }
            InstallManager.setResult("pending", "等待电视确认安装");
            return;
        }
        if (status == PackageInstaller.STATUS_SUCCESS) {
            InstallManager.setResult("success", "安装成功");
            return;
        }
        if (status == PackageInstaller.STATUS_FAILURE_ABORTED) {
            InstallManager.setResult("canceled", "电视上取消了安装");
            return;
        }
        if (status == PackageInstaller.STATUS_FAILURE_BLOCKED) {
            InstallManager.setResult("blocked", message == null ? "被系统阻止" : message);
            return;
        }
        InstallManager.setResult("failed", message == null ? "安装失败" : message);
    }
}
