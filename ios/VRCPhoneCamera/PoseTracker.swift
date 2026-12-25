import ARKit

/// Runs ARKit world tracking and forwards the phone's pose every frame.
/// ARKit's camera axes match landscape right; in portrait we turn them a
/// quarter turn so "up" on screen is "up" for the VRChat camera.
final class PoseTracker: NSObject, ARSessionDelegate {
    private let session = ARSession()
    private let link: HelperLink
    private var lastRollUpdate = 0.0
    private var seq = 0
    /// Set from the UI. A plain Bool read on the AR thread is fine here.
    var portrait = false
    private static let quarterTurn = simd_quatf(angle: .pi / 2, axis: SIMD3<Float>(0, 0, 1))

    init(link: HelperLink) {
        self.link = link
        super.init()
        session.delegate = self
        session.delegateQueue = DispatchQueue(label: "ar-pose")
    }

    func start() {
        let config = ARWorldTrackingConfiguration()
        config.worldAlignment = .gravity
        session.run(config, options: [.resetTracking])
    }

    func stop() { session.pause() }

    func session(_ session: ARSession, didUpdate frame: ARFrame) {
        guard case .normal = frame.camera.trackingState else { return }
        let m = frame.camera.transform
        var q = simd_quatf(m)
        if portrait { q = q * Self.quarterTurn }
        seq += 1
        link.sendPose(position: SIMD3(m.columns.3.x, m.columns.3.y, m.columns.3.z), rotation: q, seq: seq)
        // Roll for the level indicator: how far the camera's "right" axis tips up.
        if frame.timestamp - lastRollUpdate > 0.1 {
            lastRollUpdate = frame.timestamp
            let right = q.act(SIMD3<Float>(1, 0, 0))
            let roll = atan2(Double(right.y), Double(hypot(right.x, right.z))) * 180 / .pi
            let link = self.link
            Task { @MainActor in link.roll = roll }
        }
    }
}
