import Foundation
import Network
import Photos
import simd
import UIKit

/// UDP link to the PC app. Finds the PC on the network (Bonjour), sends JSON
/// messages, and receives status and photo notices.
@MainActor
final class HelperLink: ObservableObject {
    @Published var connected = false
    @Published var calibrated = false
    @Published var vrchatSeen = false
    @Published var note = ""
    @Published var lastPhoto: UIImage?
    @Published var photoCount = 0
    @Published var recording = false
    @Published var playing = false
    @Published var clipSeconds = 0.0
    /// VRChat keeps the camera pointed at you; the phone only moves it.
    @Published var frameMe = false
    @Published var roll: Double = 0  // degrees, for the level indicator
    /// The PC's address in use (typed in, or found automatically).
    @Published var host = ""
    @Published var foundPCName = ""
    /// Live VRChat camera settings (Mode, Zoom, Exposure, ...), as the PC reads them.
    @Published var cam: [String: Any] = [:]
    @Published var camRevision = 0
    var cameraMode: Int? { cam["Mode"] as? Int }
    /// Called with every status from the PC, so the app can check its settings match.
    var onStatus: (([String: Any]) -> Void)?
    /// Called when Bring to Me or Zero height is done (true) or couldn't find you (false).
    var onPlaced: ((Bool) -> Void)?

    private var conn: NWConnection?
    private var browser: NWBrowser?
    private var resolver: NWConnection?
    private var lastStatus = Date.distantPast
    private var heartbeat: Timer?
    private var noteClear: Task<Void, Never>?
    private let queue = DispatchQueue(label: "helper-link")
    static let port: UInt16 = 9100

    // MARK: Connecting

    /// Connect to a typed-in address, or search the network when it's empty.
    func start(manualHost: String) {
        self.manualHost = manualHost
        lastReconnect = Date()
        if manualHost.isEmpty { discover() } else { stopDiscovery(); connect(to: manualHost) }
        heartbeat?.invalidate()
        heartbeat = Timer.scheduledTimer(withTimeInterval: 2, repeats: true) { [weak self] _ in
            Task { @MainActor in self?.tick() }
        }
    }

    private var lastReconnect = Date.distantPast
    private var manualHost = ""

    private func tick() {
        send(["t": "ping"])
        let silent = Date().timeIntervalSince(lastStatus)
        if connected && silent > 5 {
            connected = false  // PC app closed or Wi-Fi dropped
        }
        // The connection can die for good (app in background, Wi-Fi change, PC
        // restarted with a new address). Rebuild it every few seconds until it answers.
        if !connected && Date().timeIntervalSince(lastReconnect) > 6 {
            lastReconnect = Date()
            if manualHost.isEmpty {
                stopDiscovery()
                host = ""
                discover()
            } else {
                connect(to: manualHost)
            }
        }
    }

    /// Called when the app comes back to the foreground.
    func wake() {
        lastReconnect = .distantPast
        // Coming back from the background: ARKit may have restarted, so let the PC
        // re-anchor where the camera is now instead of jumping.
        send(["t": "hello"])
        tick()
    }

    func connect(to host: String) {
        guard !host.isEmpty else { return }
        conn?.cancel()
        self.host = host
        // Camera-control packets get Wi-Fi's "voice" priority, so the video stream
        // filling the link doesn't delay them (delayed packets = camera stutter).
        let params = NWParameters.udp
        params.serviceClass = .interactiveVoice
        let c = NWConnection(host: NWEndpoint.Host(host), port: NWEndpoint.Port(rawValue: Self.port)!, using: params)
        c.stateUpdateHandler = { [weak self] state in
            Task { @MainActor in
                guard let self else { return }
                if case .ready = state { self.send(["t": "hello"]) }
                if case .failed = state { self.connected = false }
            }
        }
        c.start(queue: queue)
        conn = c
        receive(on: c)
    }

    private func discover() {
        guard browser == nil else { return }
        let b = NWBrowser(for: .bonjour(type: "_vrcphonecam._udp", domain: nil), using: .udp)
        b.browseResultsChangedHandler = { [weak self] results, _ in
            guard let first = results.first else { return }
            Task { @MainActor in self?.resolve(first.endpoint) }
        }
        b.start(queue: queue)
        browser = b
    }

    private func stopDiscovery() {
        browser?.cancel()
        browser = nil
    }

    /// Turn a Bonjour result into a plain IPv4 address, which the video player needs too.
    private func resolve(_ endpoint: NWEndpoint) {
        if case let .service(name, _, _, _) = endpoint { foundPCName = name }
        let params = NWParameters.udp
        if let ip = params.defaultProtocolStack.internetProtocol as? NWProtocolIP.Options { ip.version = .v4 }
        let r = NWConnection(to: endpoint, using: params)
        r.stateUpdateHandler = { [weak self] state in
            guard case .ready = state, case let .hostPort(host, _)? = r.currentPath?.remoteEndpoint else { return }
            let text = "\(host)".split(separator: "%").first.map(String.init) ?? "\(host)"
            r.cancel()
            Task { @MainActor in
                guard let self, self.host != text else { return }
                self.connect(to: text)
            }
        }
        r.start(queue: queue)
        resolver = r
    }

    // MARK: Sending

    /// Called from the ARKit thread at ~60 Hz, so it skips the main actor.
    /// `seq` counts up so the PC can drop packets that arrive late or out of order.
    nonisolated func sendPose(position p: SIMD3<Float>, rotation q: simd_quatf, seq: Int) {
        let msg: [String: Any] = ["t": "pose", "n": seq, "p": [p.x, p.y, p.z], "q": [q.imag.x, q.imag.y, q.imag.z, q.real]]
        guard let data = try? JSONSerialization.data(withJSONObject: msg) else { return }
        Task { @MainActor in self.conn?.send(content: data, completion: .idempotent) }
    }

    func send(_ msg: [String: Any]) {
        guard let data = try? JSONSerialization.data(withJSONObject: msg) else { return }
        conn?.send(content: data, completion: .idempotent)
    }

    func calibrate() { send(["t": "calibrate"]) }
    /// Move the VRChat camera to the phone, wherever it is now.
    func bringToMe() { send(["t": "recall"]) }
    /// Put the camera at your avatar's eye level.
    func zeroHeight() { send(["t": "zero_height"]) }
    /// Turn the view, in degrees (+ = right).
    func turn(_ degrees: Double) { send(["t": "turn", "v": degrees]) }
    func capture(delay: Int = 0, chatbox: Bool = false, burst: Int = 1) {
        send(["t": "capture", "delay": delay, "chatbox": chatbox, "burst": burst])
    }
    func setLevelHorizon(_ on: Bool) { send(["t": "level", "v": on]) }
    func setHeightLock(_ on: Bool) { send(["t": "height_lock", "v": on]) }
    func setMode(_ mode: Int) { send(["t": "mode", "v": mode]) }
    func setHeightOffset(_ v: Double) { send(["t": "height", "v": v]) }
    func setAutoSetup(_ on: Bool) { send(["t": "auto_setup", "v": on]) }
    func setFollow(_ on: Bool) { send(["t": "follow", "v": on]) }
    func setVideoQuality(_ v: String) { send(["t": "video_quality", "v": v]) }
    func setZoom(_ v: Double) { send(["t": "zoom", "v": v]) }
    func setTracking(_ on: Bool) { send(["t": "tracking", "v": on]) }
    func set(_ key: String, _ v: Double) { send(["t": "set", "key": key, "v": v]) }
    func setScale(_ v: Double) { send(["t": "scale", "v": v]) }
    func setSmoothing(_ v: Double) { send(["t": "smooth", "v": v]) }
    func setChatboxStatus(_ on: Bool) { send(["t": "chatbox_status", "v": on]) }
    func setSelfie(_ on: Bool) { send(["t": "selfie", "v": on]) }
    func setLandscape(_ on: Bool) { send(["t": "orientation", "landscape": on]) }
    func setFrameMe(_ on: Bool) { send(["t": "frame_me", "v": on]) }
    /// Fly the camera once around you.
    func orbit() { send(["t": "orbit"]) }
    /// Show or hide something in the picture: LocalPlayer, RemotePlayer, ...
    func show(_ key: String, _ on: Bool) { send(["t": "show", "key": key, "v": on]) }
    func rec(_ cmd: String) { send(["t": "rec", "v": cmd]) }

    // MARK: Receiving

    private func receive(on c: NWConnection) {
        c.receiveMessage { [weak self] data, _, _, error in
            Task { @MainActor in
                guard let self, c === self.conn else { return }
                if let data, let msg = try? JSONSerialization.jsonObject(with: data) as? [String: Any] {
                    self.handle(msg)
                }
                if error == nil { self.receive(on: c) }
            }
        }
    }

    func show(_ text: String) {
        note = text
        noteClear?.cancel()
        noteClear = Task { [weak self] in
            try? await Task.sleep(for: .seconds(4))
            if !Task.isCancelled { self?.note = "" }
        }
    }

    private func handle(_ msg: [String: Any]) {
        switch msg["t"] as? String {
        case "status":
            connected = true
            lastStatus = Date()
            calibrated = msg["calibrated"] as? Bool ?? false
            vrchatSeen = msg["vrchat"] as? Bool ?? false
            recording = msg["recording"] as? Bool ?? false
            playing = msg["playing"] as? Bool ?? false
            clipSeconds = msg["clip"] as? Double ?? 0
            frameMe = msg["frame_me"] as? Bool ?? false
            if let n = msg["note"] as? String, !n.isEmpty { show(n) }
            onStatus?(msg)
        case "cam":
            if let state = msg["state"] as? [String: Any] {
                cam.merge(state) { _, new in new }
                camRevision += 1
            }
        case "placed":
            onPlaced?(msg["ok"] as? Bool ?? false)
        case "photo":
            if let path = msg["path"] as? String, let port = msg["port"] as? Int {
                Task { await self.downloadPhoto(path: path, port: port) }
            }
        default: break
        }
    }

    private func downloadPhoto(path: String, port: Int) async {
        guard let url = URL(string: "http://\(host):\(port)\(path)"),
              let (data, _) = try? await URLSession.shared.data(from: url),
              let image = UIImage(data: data) else {
            show("Couldn't download the photo")
            return
        }
        lastPhoto = image
        photoCount += 1
        let status = await PHPhotoLibrary.requestAuthorization(for: .addOnly)
        guard status == .authorized || status == .limited else {
            show("Allow Photos access to save pictures")
            return
        }
        do {
            try await PHPhotoLibrary.shared().performChanges {
                PHAssetCreationRequest.forAsset().addResource(with: .photo, data: data, options: nil)
            }
            show("Saved to Photos")
            UINotificationFeedbackGenerator().notificationOccurred(.success)
        } catch {
            show("Couldn't save the photo")
        }
    }
}
