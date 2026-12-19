package com.airshare.tv;

import android.app.Activity;
import android.content.Context;
import android.content.Intent;
import android.graphics.Bitmap;
import android.graphics.PixelFormat;
import android.graphics.Rect;
import android.hardware.display.DisplayManager;
import android.hardware.display.VirtualDisplay;
import android.media.Image;
import android.media.ImageReader;
import android.media.MediaRecorder;
import android.media.projection.MediaProjection;
import android.media.projection.MediaProjectionManager;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.util.DisplayMetrics;
import android.view.WindowManager;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.FutureTask;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;

/** Owns the single MediaProjection session and exposes blocking capture operations. */
public final class CaptureManager {
    private final Context context;
    private final Handler mainHandler;
    private MediaProjection projection;
    private MediaProjection.Callback projectionCallback;
    private MediaRecorder recorder;
    private VirtualDisplay recordingDisplay;
    private File recordingFile;
    private File lastRecording;
    private boolean recording;
    private String lastError = "";

    public CaptureManager(Context context) {
        this.context = context.getApplicationContext();
        this.mainHandler = new Handler(Looper.getMainLooper());
    }

    public synchronized boolean hasPermission() {
        return projection != null;
    }

    public synchronized boolean isRecording() {
        return recording;
    }

    public synchronized String getLastError() {
        return lastError;
    }

    public synchronized File getLastRecording() {
        return lastRecording;
    }

    public void deliverResult(final int resultCode, final Intent data) {
        try {
        runOnMain(() -> {
            synchronized (CaptureManager.this) {
                releaseProjectionLocked();
                if (resultCode != Activity.RESULT_OK || data == null) {
                    lastError = "电视上没有允许屏幕捕获";
                    return null;
                }
                MediaProjectionManager manager =
                        (MediaProjectionManager) context.getSystemService(Context.MEDIA_PROJECTION_SERVICE);
                MediaProjection created = manager.getMediaProjection(resultCode, data);
                if (created == null) {
                    lastError = "无法创建屏幕捕获会话";
                    return null;
                }
                projection = created;
                projectionCallback = new MediaProjection.Callback() {
                    @Override
                    public void onStop() {
                        synchronized (CaptureManager.this) {
                            stopRecordingLocked(true);
                            projection = null;
                        }
                    }
                };
                projection.registerCallback(projectionCallback, mainHandler);
                lastError = "";
                return null;
            }
        }, 10);
        } catch (Exception ignored) {
        }
    }

    public byte[] screenshot() throws Exception {
        return runOnMain(() -> {
            synchronized (CaptureManager.this) {
                if (projection == null) {
                    throw new IllegalStateException("需要先在电视上允许屏幕捕获");
                }
                if (recording) {
                    throw new IllegalStateException("录屏中不能截屏，请先停止录屏");
                }
                return screenshotLocked();
            }
        }, 30);
    }

    public void startRecording() throws Exception {
        runOnMain(() -> {
            synchronized (CaptureManager.this) {
                if (projection == null) {
                    throw new IllegalStateException("需要先在电视上允许屏幕捕获");
                }
                if (recording) {
                    throw new IllegalStateException("已经在录屏");
                }
                startRecordingLocked();
                return null;
            }
        }, 30);
    }

    public File stopRecording() throws Exception {
        return runOnMain(() -> {
            synchronized (CaptureManager.this) {
                if (!recording) {
                    throw new IllegalStateException("当前没有在录屏");
                }
                stopRecordingLocked(false);
                if (lastRecording != null && lastRecording.length() > 0) {
                    return lastRecording;
                }
                throw new IllegalStateException("录制失败，没有生成视频");
            }
        }, 30);
    }

    public void releaseProjection() {
        try {
            runOnMain(() -> {
                synchronized (CaptureManager.this) {
                    releaseProjectionLocked();
                }
                return null;
            }, 10);
        } catch (Exception ignored) {
        }
    }

    private byte[] screenshotLocked() throws Exception {
        int[] metrics = screenMetrics();
        int width = metrics[0];
        int height = metrics[1];
        int density = metrics[2];
        ImageReader reader = null;
        VirtualDisplay display = null;
        Image image = null;
        try {
            reader = ImageReader.newInstance(width, height, PixelFormat.RGBA_8888, 2);
            display = projection.createVirtualDisplay(
                    "AirShareScreenshot",
                    width,
                    height,
                    density,
                    DisplayManager.VIRTUAL_DISPLAY_FLAG_AUTO_MIRROR,
                    reader.getSurface(),
                    null,
                    mainHandler
            );
            for (int attempt = 0; attempt < 40 && image == null; attempt++) {
                image = reader.acquireLatestImage();
                if (image == null) {
                    Thread.sleep(50);
                }
            }
            if (image == null) {
                throw new IllegalStateException("电视没有返回屏幕画面");
            }
            Bitmap bitmap = Bitmap.createBitmap(width, height, Bitmap.Config.ARGB_8888);
            bitmap.copyPixelsFromBuffer(image.getPlanes()[0].getBuffer());
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            bitmap.compress(Bitmap.CompressFormat.PNG, 100, out);
            bitmap.recycle();
            return out.toByteArray();
        } finally {
            if (image != null) {
                image.close();
            }
            if (display != null) {
                display.release();
            }
            if (reader != null) {
                reader.close();
            }
        }
    }

    private void startRecordingLocked() throws Exception {
        int[] metrics = screenMetrics();
        int width = metrics[0];
        int height = metrics[1];
        int density = metrics[2];
        File file = new File(context.getFilesDir(), "record-" + System.currentTimeMillis() + ".mp4");
        MediaRecorder created;
        if (Build.VERSION.SDK_INT >= 31) {
            created = new MediaRecorder(context);
        } else {
            created = new MediaRecorder();
        }
        created.setVideoSource(MediaRecorder.VideoSource.SURFACE);
        created.setOutputFormat(MediaRecorder.OutputFormat.MPEG_4);
        created.setVideoEncoder(MediaRecorder.VideoEncoder.H264);
        created.setVideoSize(width, height);
        created.setVideoFrameRate(30);
        created.setVideoEncodingBitRate(8_000_000);
        created.setOutputFile(file.getAbsolutePath());
        created.prepare();
        VirtualDisplay display = projection.createVirtualDisplay(
                "AirShareRecord",
                width,
                height,
                density,
                DisplayManager.VIRTUAL_DISPLAY_FLAG_AUTO_MIRROR,
                created.getSurface(),
                null,
                mainHandler
        );
        created.start();
        recorder = created;
        recordingDisplay = display;
        recordingFile = file;
        lastRecording = null;
        recording = true;
    }

    private void stopRecordingLocked(boolean silent) {
        if (!recording) {
            return;
        }
        MediaRecorder current = recorder;
        VirtualDisplay display = recordingDisplay;
        File file = recordingFile;
        recording = false;
        recorder = null;
        recordingDisplay = null;
        recordingFile = null;
        try {
            if (current != null) {
                current.stop();
            }
        } catch (RuntimeException error) {
            lastError = "录屏停止失败：" + error.getMessage();
        }
        try {
            if (current != null) {
                current.reset();
                current.release();
            }
        } catch (Exception ignored) {
        }
        try {
            if (display != null) {
                display.release();
            }
        } catch (Exception ignored) {
        }
        if (file != null && file.exists() && file.length() > 0) {
            lastRecording = file;
        } else if (!silent) {
            lastError = "录制文件为空";
        }
    }

    private void releaseProjectionLocked() {
        stopRecordingLocked(true);
        if (projection != null) {
            try {
                if (projectionCallback != null) {
                    projection.unregisterCallback(projectionCallback);
                }
                projection.stop();
            } catch (Exception ignored) {
            }
        }
        projection = null;
        projectionCallback = null;
    }

    private int[] screenMetrics() {
        int width;
        int height;
        if (Build.VERSION.SDK_INT >= 30) {
            WindowManager manager = (WindowManager) context.getSystemService(Context.WINDOW_SERVICE);
            Rect bounds = manager.getMaximumWindowMetrics().getBounds();
            width = bounds.width();
            height = bounds.height();
        } else {
            DisplayMetrics metrics = new DisplayMetrics();
            WindowManager manager = (WindowManager) context.getSystemService(Context.WINDOW_SERVICE);
            manager.getDefaultDisplay().getRealMetrics(metrics);
            width = metrics.widthPixels;
            height = metrics.heightPixels;
        }
        return new int[]{width, height, context.getResources().getDisplayMetrics().densityDpi};
    }

    private interface MainTask<T> {
        T run() throws Exception;
    }

    private <T> T runOnMain(MainTask<T> task, int timeoutSeconds) throws Exception {
        if (Looper.myLooper() == Looper.getMainLooper()) {
            return task.run();
        }
        FutureTask<T> future = new FutureTask<>(task::run);
        mainHandler.post(future);
        try {
            return future.get(timeoutSeconds, TimeUnit.SECONDS);
        } catch (ExecutionException error) {
            Throwable cause = error.getCause();
            if (cause instanceof Exception) {
                throw (Exception) cause;
            }
            throw new IllegalStateException(cause);
        } catch (TimeoutException error) {
            throw new IllegalStateException("电视屏幕捕获超时");
        }
    }
}
