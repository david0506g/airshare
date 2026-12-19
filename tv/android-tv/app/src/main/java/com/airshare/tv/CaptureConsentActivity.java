package com.airshare.tv;

import android.app.Activity;
import android.content.Intent;
import android.media.projection.MediaProjectionManager;
import android.os.Bundle;

/** System MediaProjection consent dialog; finishes back to the TV content. */
public final class CaptureConsentActivity extends Activity {
    private static final int REQUEST_CAPTURE = 4102;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        if (savedInstanceState == null) {
            try {
                MediaProjectionManager manager =
                        (MediaProjectionManager) getSystemService(MEDIA_PROJECTION_SERVICE);
                startActivityForResult(manager.createScreenCaptureIntent(), REQUEST_CAPTURE);
            } catch (Exception error) {
                TvControlService.deliverProjectionResult(this, Activity.RESULT_CANCELED, null);
                finish();
            }
        }
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode == REQUEST_CAPTURE) {
            TvControlService.deliverProjectionResult(this, resultCode, data);
            finish();
        }
    }
}
