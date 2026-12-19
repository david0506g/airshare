package com.airshare.tv;

import android.content.Context;
import android.net.wifi.WifiManager;
import android.provider.Settings;

import org.json.JSONObject;

import java.net.DatagramPacket;
import java.net.DatagramSocket;
import java.net.InetAddress;
import java.nio.charset.StandardCharsets;

/** Sends the same UDP discovery message as the desktop and phone AirShare nodes. */
public final class DiscoveryAdvertiser {
    private static final String GROUP = "239.255.77.77";
    private static final int PORT = 47823;
    private final Context context;
    private final String id;
    private final String name;
    private final int httpPort;
    private Thread thread;
    private volatile boolean running;
    private WifiManager.MulticastLock multicastLock;

    public DiscoveryAdvertiser(Context context, String name, int httpPort) {
        this.context = context.getApplicationContext();
        this.name = name;
        this.httpPort = httpPort;
        String androidId = Settings.Secure.getString(context.getContentResolver(), Settings.Secure.ANDROID_ID);
        this.id = "tv-" + (androidId == null || androidId.isEmpty() ? "airshare" : androidId);
    }

    public void start() {
        if (running) {
            return;
        }
        running = true;
        try {
            WifiManager wifi = (WifiManager) context.getApplicationContext().getSystemService(Context.WIFI_SERVICE);
            if (wifi != null) {
                multicastLock = wifi.createMulticastLock("AirShareTV");
                multicastLock.setReferenceCounted(false);
                multicastLock.acquire();
            }
        } catch (Exception ignored) {
        }
        thread = new Thread(this::loop, "AirShareTV-Discovery");
        thread.setDaemon(true);
        thread.start();
    }

    public void stop() {
        running = false;
        sendGoodbye();
        if (thread != null) {
            thread.interrupt();
            thread = null;
        }
        if (multicastLock != null) {
            try {
                if (multicastLock.isHeld()) {
                    multicastLock.release();
                }
            } catch (Exception ignored) {
            }
            multicastLock = null;
        }
    }

    private void loop() {
        while (running) {
            sendAnnouncement();
            try {
                Thread.sleep(3000L);
            } catch (InterruptedException ignored) {
                break;
            }
        }
    }

    private void sendAnnouncement() {
        try {
            JSONObject packet = new JSONObject();
            packet.put("v", 1);
            packet.put("type", "announce");
            packet.put("id", id);
            packet.put("name", name);
            packet.put("platform", "tv");
            packet.put("version", "0.1.0");
            packet.put("http", httpPort);
            packet.put("ts", System.currentTimeMillis() / 1000L);
            send(packet.toString());
        } catch (Exception ignored) {
        }
    }

    private void sendGoodbye() {
        try {
            JSONObject packet = new JSONObject();
            packet.put("v", 1);
            packet.put("type", "bye");
            packet.put("id", id);
            packet.put("ts", System.currentTimeMillis() / 1000L);
            send(packet.toString());
        } catch (Exception ignored) {
        }
    }

    private void send(String text) {
        byte[] bytes = text.getBytes(StandardCharsets.UTF_8);
        try (DatagramSocket socket = new DatagramSocket()) {
            socket.setBroadcast(true);
            DatagramPacket packet = new DatagramPacket(bytes, bytes.length, InetAddress.getByName(GROUP), PORT);
            socket.send(packet);
            try {
                DatagramPacket broadcast = new DatagramPacket(
                        bytes, bytes.length, InetAddress.getByName("255.255.255.255"), PORT);
                socket.send(broadcast);
            } catch (Exception ignored) {
            }
        } catch (Exception ignored) {
        }
    }
}
