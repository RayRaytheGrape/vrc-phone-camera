import Foundation
import Network
import Photos
import simd
import UIKit

/// UDP link to the PC helper. Sends JSON messages; receives status and photo notices.
@MainActor
final class HelperLink: ObservableObject {
    @Published var connected = false
    @Published var calibrated = false
    @Published var vrchatSeen = false
    @Published var note = ""
    @Published var lastPhoto: UIImage?
    @Published var recording = false
    @Published var playing = false
    @Published var clipSeconds = 0.0
    @Published var roll: Double = 0  // degrees, for the level indicator

    private var conn: NWConnection?
    private var host = ""
    private let queue = DispatchQueue(label: "helper-link")
    static let port: UInt16 = 9100

    func connect(to host: String) {
        guard !host.isEmpty else { return }
        conn?.cancel()
        self.host = host
        let c = NWConnection(host: NWEndpoint.Host(host), port: NWEndpoint.Port(rawValue: Self.port)!, using: .udp)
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

    /// Called from the ARKit thread at ~60 Hz, so it skips the main actor.
    nonisolated func sendPose(position p: SIMD3<Float>, rotation q: simd_quatf) {
        let msg: [String: Any] = ["t": "pose", "p": [p.x, p.y, p.z], "q": [q.imag.x, q.imag.y, q.imag.z, q.real]]
        guard let data = try? JSONSerialization.data(withJSONObject: msg) else { return }
        Task { @MainActor in self.conn?.send(content: data, completion: .idempotent) }
    }

    func send(_ msg: [String: Any]) {
        guard let data = try? JSONSerialization.data(withJSONObject: msg) else { return }
        conn?.send(content: data, completion: .idempotent)
    }

    func calibrate() { send(["t": "calibrate"]) }
    func capture(delay: Int = 0, chatbox: Bool = false) {
        send(["t": "capture", "delay": delay, "chatbox": chatbox])
    }
    func setZoom(_ v: Double) { send(["t": "zoom", "v": v]) }
    func setTracking(_ on: Bool) { send(["t": "tracking", "v": on]) }
    func set(_ key: String, _ v: Double) { send(["t": "set", "key": key, "v": v]) }
    func setScale(_ v: Double) { send(["t": "scale", "v": v]) }
    func setSmoothing(_ v: Double) { send(["t": "smooth", "v": v]) }
    func setChatboxStatus(_ on: Bool) { send(["t": "chatbox_status", "v": on]) }
    func setSelfie(_ on: Bool) { send(["t": "selfie", "v": on]) }
    func rec(_ cmd: String) { send(["t": "rec", "v": cmd]) }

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

    private func handle(_ msg: [String: Any]) {
        switch msg["t"] as? String {
        case "status":
            connected = true
            calibrated = msg["calibrated"] as? Bool ?? false
            vrchatSeen = msg["vrchat"] as? Bool ?? false
            note = msg["note"] as? String ?? ""
            recording = msg["recording"] as? Bool ?? false
            playing = msg["playing"] as? Bool ?? false
            clipSeconds = msg["clip"] as? Double ?? 0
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
            note = "Couldn't download the photo"
            return
        }
        lastPhoto = image
        let status = await PHPhotoLibrary.requestAuthorization(for: .addOnly)
        guard status == .authorized || status == .limited else {
            note = "Allow Photos access to save pictures"
            return
        }
        do {
            try await PHPhotoLibrary.shared().performChanges {
                PHAssetCreationRequest.forAsset().addResource(with: .photo, data: data, options: nil)
            }
            note = "Saved to Photos"
            UINotificationFeedbackGenerator().notificationOccurred(.success)
        } catch {
            note = "Couldn't save the photo"
        }
    }
}
