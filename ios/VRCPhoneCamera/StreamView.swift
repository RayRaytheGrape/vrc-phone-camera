import SwiftUI
import WebKit

/// Plays the camera stream with a small built-in WebRTC (WHEP) player instead of
/// MediaMTX's page, so we can ask for the smallest playback buffer and show the delay.
struct StreamView: UIViewRepresentable {
    let host: String
    let path: String
    let showStats: Bool
    var mirrored = false

    func makeUIView(context: Context) -> WKWebView {
        let config = WKWebViewConfiguration()
        config.allowsInlineMediaPlayback = true
        config.mediaTypesRequiringUserActionForPlayback = []
        let view = WKWebView(frame: .zero, configuration: config)
        view.navigationDelegate = context.coordinator
        view.isOpaque = false
        view.backgroundColor = .black
        view.scrollView.isScrollEnabled = false
        return view
    }

    func updateUIView(_ view: WKWebView, context: Context) {
        context.coordinator.mirrored = mirrored
        context.coordinator.applyMirror(view)
        let key = "\(host)|\(path)|\(showStats)"
        guard !host.isEmpty, context.coordinator.loadedKey != key,
              let base = URL(string: "http://\(host):8889/") else { return }
        context.coordinator.loadedKey = key
        let html = Self.playerHTML
            .replacingOccurrences(of: "__PATH__", with: path)
            .replacingOccurrences(of: "__STATS__", with: showStats ? "true" : "false")
        view.loadHTMLString(html, baseURL: base)
    }

    func makeCoordinator() -> Coordinator { Coordinator() }

    final class Coordinator: NSObject, WKNavigationDelegate {
        var loadedKey = ""
        var mirrored = false

        /// Selfie preview is mirrored like the iPhone front camera. Photos are not.
        func applyMirror(_ view: WKWebView) {
            view.evaluateJavaScript("document.getElementById('v').style.transform='\(mirrored ? "scaleX(-1)" : "none")'")
        }

        func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) { applyMirror(webView) }
    }

    static let playerHTML = #"""
    <!DOCTYPE html>
    <html><head><meta name="viewport" content="width=device-width,initial-scale=1,user-scalable=no">
    <style>
      html,body{margin:0;height:100%;background:#000;overflow:hidden}
      video{width:100%;height:100%;object-fit:contain;background:#000}
      #s{position:fixed;left:50%;top:6px;transform:translateX(-50%);font:12px -apple-system;color:#fff;
         background:rgba(0,0,0,.5);padding:2px 8px;border-radius:6px}
    </style></head>
    <body><video id="v" autoplay playsinline muted></video><div id="s">connecting…</div>
    <script>
    const PATH = "__PATH__", STATS = __STATS__;
    const v = document.getElementById('v'), s = document.getElementById('s');
    if (!STATS) s.style.display = 'none';
    let pc;

    function lowLatency(r) {
      try { r.jitterBufferTarget = 0; } catch (e) {}
      try { r.playoutDelayHint = 0; } catch (e) {}
    }

    async function start() {
      if (pc) pc.close();
      pc = new RTCPeerConnection();
      pc.addTransceiver('video', { direction: 'recvonly' });
      pc.addTransceiver('audio', { direction: 'recvonly' });
      pc.ontrack = e => { lowLatency(e.receiver); if (e.streams[0]) v.srcObject = e.streams[0]; };
      pc.onconnectionstatechange = () => {
        if (['failed', 'disconnected', 'closed'].includes(pc.connectionState)) retry();
      };
      try {
        await pc.setLocalDescription(await pc.createOffer());
        await new Promise(res => {
          if (pc.iceGatheringState === 'complete') return res();
          pc.addEventListener('icegatheringstatechange', () => pc.iceGatheringState === 'complete' && res());
          setTimeout(res, 1000);
        });
        const r = await fetch(PATH + '/whep', { method: 'POST', headers: { 'Content-Type': 'application/sdp' },
                                                body: pc.localDescription.sdp });
        if (!r.ok) throw new Error('HTTP ' + r.status);
        await pc.setRemoteDescription({ type: 'answer', sdp: await r.text() });
        pc.getReceivers().forEach(lowLatency);
      } catch (e) { s.textContent = 'no stream (' + e.message + ')'; retry(); }
    }

    let retrying = false;
    function retry() {
      if (retrying) return; retrying = true;
      setTimeout(() => { retrying = false; start(); }, 2000);
    }

    // Small readout: phone-side buffer delay. Network + PC delay is not included.
    let last = null;
    setInterval(async () => {
      if (!STATS || !pc) return;
      const st = await pc.getStats();
      st.forEach(r => {
        if (r.type !== 'inbound-rtp' || r.kind !== 'video') return;
        if (last && r.jitterBufferEmittedCount > last.c) {
          const ms = 1000 * (r.jitterBufferDelay - last.d) / (r.jitterBufferEmittedCount - last.c);
          s.textContent = 'phone buffer ' + Math.round(ms) + ' ms · ' + Math.round(r.framesPerSecond || 0) + ' fps';
        }
        last = { d: r.jitterBufferDelay, c: r.jitterBufferEmittedCount };
      });
    }, 1000);

    document.addEventListener('visibilitychange', () => { if (!document.hidden) start(); });
    start();
    </script></body></html>
    """#
}
