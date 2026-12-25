package io.github.rayraythegrape.vrcphonecamera;

import android.content.Context;
import android.net.nsd.NsdManager;
import android.net.nsd.NsdServiceInfo;
import java.net.Inet4Address;
import java.nio.charset.StandardCharsets;

/** Finds the PC app on the Wi-Fi. */
final class PcFinder implements NsdManager.DiscoveryListener {
    interface Listener {
        void onFound(String host, int webPort, int posePort);
    }

    private final NsdManager nsd;
    private final Listener listener;
    private boolean searching;

    PcFinder(Context context, Listener listener) {
        nsd = context.getSystemService(NsdManager.class);
        this.listener = listener;
    }

    void start() {
        if (searching) return;
        searching = true;
        nsd.discoverServices("_vrcphonecam._udp", NsdManager.PROTOCOL_DNS_SD, this);
    }

    void stop() {
        if (!searching) return;
        searching = false;
        try {
            nsd.stopServiceDiscovery(this);
        } catch (IllegalArgumentException e) { /* it never got started */ }
    }

    @Override
    @SuppressWarnings("deprecation")  // the replacement needs Android 14
    public void onServiceFound(NsdServiceInfo service) {
        nsd.resolveService(service, new NsdManager.ResolveListener() {
            @Override
            public void onServiceResolved(NsdServiceInfo pc) {
                if (!(pc.getHost() instanceof Inet4Address)) return;
                byte[] web = pc.getAttributes().get("video");
                int port = web == null ? MainActivity.WEB_PORT : Integer.parseInt(new String(web, StandardCharsets.UTF_8));
                listener.onFound(pc.getHost().getHostAddress(), port, pc.getPort());
            }

            @Override
            public void onResolveFailed(NsdServiceInfo pc, int error) {}
        });
    }

    @Override
    public void onStartDiscoveryFailed(String type, int error) {
        searching = false;
    }

    @Override public void onStopDiscoveryFailed(String type, int error) {}
    @Override public void onDiscoveryStarted(String type) {}
    @Override public void onDiscoveryStopped(String type) {}
    @Override public void onServiceLost(NsdServiceInfo service) {}
}
