package com.airshare.tv;

import android.content.Context;

import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.InetAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.net.URLDecoder;
import java.nio.charset.StandardCharsets;
import java.util.HashMap;
import java.util.Locale;
import java.util.Map;

/** Small HTTP control endpoint used by the computer-side TV control page. */
public final class ControlHttpServer {
    public static final int PORT = 47825;
    private final Context context;
    private final TvControlService service;
    private ServerSocket server;
    private Thread acceptThread;
    private volatile boolean running;

    public ControlHttpServer(Context context, TvControlService service) {
        this.context = context.getApplicationContext();
        this.service = service;
    }

    public void start() throws IOException {
        running = true;
        server = new ServerSocket(PORT, 16, InetAddress.getByName("0.0.0.0"));
        acceptThread = new Thread(this::acceptLoop, "AirShareTV-HTTP");
        acceptThread.setDaemon(true);
        acceptThread.start();
    }

    public void stop() {
        running = false;
        try {
            if (server != null) {
                server.close();
            }
        } catch (IOException ignored) {
        }
        server = null;
    }

    private void acceptLoop() {
        while (running) {
            try {
                Socket client = server.accept();
                client.setSoTimeout(120000);
                Thread handler = new Thread(() -> handle(client), "AirShareTV-HTTP-Client");
                handler.setDaemon(true);
                handler.start();
            } catch (IOException error) {
                if (running) {
                    // A transient accept error should not kill the whole service.
                    try {
                        Thread.sleep(200L);
                    } catch (InterruptedException ignored) {
                        break;
                    }
                }
            }
        }
    }

    private void handle(Socket socket) {
        try (Socket client = socket) {
            client.setSoTimeout(300000);
            InputStream input = client.getInputStream();
            OutputStream output = client.getOutputStream();
            String requestLine = readLine(input);
            if (requestLine == null || requestLine.isEmpty()) {
                return;
            }
            String[] parts = requestLine.split(" ");
            if (parts.length < 2) {
                sendJson(output, 400, error("请求格式不正确"));
                return;
            }
            String method = parts[0].toUpperCase(Locale.ROOT);
            String target = parts[1];
            Map<String, String> headers = new HashMap<>();
            String line;
            while ((line = readLine(input)) != null && !line.isEmpty()) {
                int colon = line.indexOf(':');
                if (colon > 0) {
                    headers.put(line.substring(0, colon).trim().toLowerCase(Locale.ROOT),
                            line.substring(colon + 1).trim());
                }
            }
            String rawPath = target;
            String query = "";
            int question = target.indexOf('?');
            if (question >= 0) {
                rawPath = target.substring(0, question);
                query = target.substring(question + 1);
            }
            long contentLength = 0;
            String lengthHeader = headers.get("content-length");
            if (lengthHeader != null) {
                try {
                    contentLength = Long.parseLong(lengthHeader);
                } catch (NumberFormatException error) {
                    sendJson(output, 400, error("Content-Length 不正确"));
                    return;
                }
            }
            if (method.equals("GET") && (rawPath.equals("/") || rawPath.equals("/index.html"))) {
                send(output, 200, "text/html; charset=utf-8", readAsset("control.html"), null);
                return;
            }
            if (method.equals("GET") && rawPath.equals("/api/status")) {
                sendJson(output, 200, statusJson());
                return;
            }
            if (method.equals("POST") && rawPath.equals("/api/capture/request")) {
                service.requestProjection();
                JSONObject body = new JSONObject();
                body.put("ok", true);
                body.put("captureReady", service.getCaptureManager().hasPermission());
                body.put("message", "请在电视屏幕上确认屏幕捕获授权");
                sendJson(output, 200, body);
                return;
            }
            if (method.equals("GET") && rawPath.equals("/api/screenshot")) {
                if (!service.getCaptureManager().hasPermission()) {
                    service.requestProjection();
                    sendJson(output, 409, permissionNeeded("需要先在电视上允许屏幕捕获"));
                    return;
                }
                try {
                    byte[] png = service.getCaptureManager().screenshot();
                    send(output, 200, "image/png", png, "inline; filename=\"airshare-screenshot.png\"");
                } catch (Exception error) {
                    sendJson(output, 409, error(error.getMessage() == null ? "截屏失败" : error.getMessage()));
                }
                return;
            }
            if (method.equals("POST") && rawPath.equals("/api/record/start")) {
                if (!service.getCaptureManager().hasPermission()) {
                    service.requestProjection();
                    sendJson(output, 409, permissionNeeded("需要先在电视上允许屏幕捕获"));
                    return;
                }
                try {
                    service.getCaptureManager().startRecording();
                    JSONObject body = new JSONObject();
                    body.put("ok", true);
                    body.put("recording", true);
                    sendJson(output, 200, body);
                } catch (Exception error) {
                    sendJson(output, 409, error(error.getMessage() == null ? "开始录屏失败" : error.getMessage()));
                }
                return;
            }
            if (method.equals("POST") && rawPath.equals("/api/record/stop")) {
                try {
                    File file = service.getCaptureManager().stopRecording();
                    JSONObject body = new JSONObject();
                    body.put("ok", true);
                    body.put("recording", false);
                    body.put("url", "/api/record/latest");
                    body.put("size", file.length());
                    sendJson(output, 200, body);
                } catch (Exception error) {
                    sendJson(output, 409, error(error.getMessage() == null ? "停止录屏失败" : error.getMessage()));
                }
                return;
            }
            if (method.equals("GET") && rawPath.equals("/api/record/latest")) {
                File file = service.getCaptureManager().getLastRecording();
                if (file == null || !file.isFile() || file.length() == 0) {
                    sendJson(output, 404, error("还没有录屏文件"));
                    return;
                }
                send(output, 200, "video/mp4", readFile(file), "attachment; filename=\"airshare-tv-record.mp4\"");
                return;
            }
            if (method.equals("GET") && rawPath.equals("/api/install/status")) {
                JSONObject body = new JSONObject();
                body.put("status", InstallManager.getStatus());
                body.put("message", InstallManager.getMessage());
                sendJson(output, 200, body);
                return;
            }
            if (method.equals("POST") && rawPath.equals("/api/install")) {
                if (contentLength <= 0) {
                    sendJson(output, 411, error("需要 Content-Length 上传 APK"));
                    return;
                }
                try {
                    service.getInstallManager().startInstall(input, contentLength);
                    JSONObject body = new JSONObject();
                    body.put("ok", true);
                    body.put("status", InstallManager.getStatus());
                    body.put("message", InstallManager.getMessage());
                    sendJson(output, 202, body);
                } catch (Exception error) {
                    sendJson(output, 400, error(error.getMessage() == null ? "安装请求失败" : error.getMessage()));
                }
                return;
            }
            sendJson(output, 404, error("接口不存在"));
        } catch (Exception ignored) {
        }
    }

    private JSONObject statusJson() throws Exception {
        JSONObject status = new JSONObject();
        status.put("name", service.getDeviceName());
        status.put("version", "0.1.0");
        status.put("captureReady", service.getCaptureManager().hasPermission());
        status.put("recording", service.getCaptureManager().isRecording());
        status.put("captureError", service.getCaptureManager().getLastError());
        status.put("recordReady", service.getCaptureManager().getLastRecording() != null);
        status.put("installStatus", InstallManager.getStatus());
        status.put("installMessage", InstallManager.getMessage());
        status.put("url", service.getControlUrl());
        return status;
    }

    private static JSONObject permissionNeeded(String message) throws Exception {
        JSONObject body = error(message);
        body.put("needPermission", true);
        return body;
    }

    private static JSONObject error(String message) throws Exception {
        JSONObject body = new JSONObject();
        body.put("ok", false);
        body.put("error", message);
        return body;
    }

    private void sendJson(OutputStream output, int code, JSONObject body) throws IOException {
        send(output, code, "application/json; charset=utf-8",
                body.toString().getBytes(StandardCharsets.UTF_8), null);
    }

    private void send(OutputStream output, int code, String type, byte[] body, String disposition) throws IOException {
        String headers = "HTTP/1.1 " + code + " " + reason(code) + "\r\n"
                + "Server: AirShareTV\r\n"
                + "Content-Type: " + type + "\r\n"
                + "Content-Length: " + body.length + "\r\n"
                + "Cache-Control: no-store\r\n"
                + "Connection: close\r\n"
                + (disposition == null ? "" : "Content-Disposition: " + disposition + "\r\n")
                + "\r\n";
        output.write(headers.getBytes(StandardCharsets.US_ASCII));
        output.write(body);
        output.flush();
    }

    private static String reason(int code) {
        switch (code) {
            case 200:
                return "OK";
            case 202:
                return "Accepted";
            case 400:
                return "Bad Request";
            case 404:
                return "Not Found";
            case 409:
                return "Conflict";
            case 411:
                return "Length Required";
            default:
                return "Error";
        }
    }

    private byte[] readAsset(String name) throws IOException {
        try (InputStream input = context.getAssets().open(name)) {
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            byte[] buffer = new byte[8192];
            int read;
            while ((read = input.read(buffer)) >= 0) {
                out.write(buffer, 0, read);
            }
            return out.toByteArray();
        }
    }

    private byte[] readFile(File file) throws IOException {
        try (InputStream input = new java.io.FileInputStream(file)) {
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            byte[] buffer = new byte[64 * 1024];
            int read;
            while ((read = input.read(buffer)) >= 0) {
                out.write(buffer, 0, read);
            }
            return out.toByteArray();
        }
    }

    private static String readLine(InputStream input) throws IOException {
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        int value;
        while ((value = input.read()) >= 0) {
            if (value == '\n') {
                break;
            }
            if (value != '\r') {
                out.write(value);
            }
            if (out.size() > 16 * 1024) {
                throw new IOException("HTTP header too long");
            }
        }
        if (value < 0 && out.size() == 0) {
            return null;
        }
        return out.toString("UTF-8");
    }
}
