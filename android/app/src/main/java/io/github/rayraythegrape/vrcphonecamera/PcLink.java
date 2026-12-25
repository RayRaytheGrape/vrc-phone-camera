package io.github.rayraythegrape.vrcphonecamera;

import android.os.Handler;
import android.os.HandlerThread;
import java.net.DatagramPacket;
import java.net.DatagramSocket;
import java.net.InetAddress;
import java.nio.charset.StandardCharsets;
import java.util.Locale;
import java.util.concurrent.atomic.AtomicInteger;

/** Sends the phone's movement to the PC app over UDP, as the iPhone app does. */
final class PcLink {
    private final HandlerThread thread = new HandlerThread("pc-link");
    private final Handler handler;
    private final String host, id;
    private final int port;
    // Far from the web page's own counter, so the PC never takes one for a late copy of the other.
    private static final AtomicInteger count = new AtomicInteger(1_000_000);
    private DatagramSocket socket;
    private InetAddress address;

    PcLink(String host, int port, String id) {
        this.host = host;
        this.port = port;
        this.id = id;
        thread.start();
        handler = new Handler(thread.getLooper());
    }

    /** Tells the PC that positions start over, so it carries on from where the camera is. */
    void hello() {
        send("{\"t\":\"hello\"" + who() + "}");
    }

    void pose(float x, float y, float z, float qx, float qy, float qz, float qw) {
        send(poseMessage(count.incrementAndGet(), who(), x, y, z, qx, qy, qz, qw));
    }

    static String poseMessage(int n, String who, float x, float y, float z, float qx, float qy, float qz, float qw) {
        return String.format(Locale.ROOT, "{\"t\":\"pose\",\"n\":%d%s,\"p\":[%.5f,%.5f,%.5f],\"q\":[%.6f,%.6f,%.6f,%.6f]}",
                n, who, x, y, z, qx, qy, qz, qw);
    }

    private String who() {
        return ",\"id\":\"" + id + "\",\"name\":\"Android app\"";
    }

    private void send(String text) {
        handler.post(() -> {
            try {
                if (socket == null) {
                    socket = new DatagramSocket();
                    socket.setTrafficClass(0xB8);  // Wi-Fi's voice priority: the video must not delay it
                    address = InetAddress.getByName(host);
                }
                byte[] data = text.getBytes(StandardCharsets.UTF_8);
                socket.send(new DatagramPacket(data, data.length, address, port));
            } catch (Exception e) {  // Wi-Fi is changing: try again with the next one
                if (socket != null) socket.close();
                socket = null;
            }
        });
    }

    void close() {
        handler.post(() -> {
            if (socket != null) socket.close();
            thread.quitSafely();
        });
    }
}
