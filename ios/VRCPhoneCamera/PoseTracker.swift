import ARKit

/// Runs ARKit world tracking and forwards the phone's pose every frame.
/// The app is locked to landscape right, which matches ARKit's camera axes.
final class PoseTracker: NSObject, ARSessionDelegate {
    private let session = ARSession()
    private let link: HelperLink
    private var lastRollUpdate = 0.0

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
        link.sendPose(position: SIMD3(m.columns.3.x, m.columns.3.y, m.columns.3.z), rotation: simd_quatf(m))
        // Roll for the level indicator: how far the camera's "right" axis tips up.
        if frame.timestamp - lastRollUpdate > 0.1 {
            lastRollUpdate = frame.timestamp
            let right = m.columns.0
            let roll = atan2(Double(right.y), Double(hypot(right.x, right.z))) * 180 / .pi
            Task { @MainActor in self.link.roll = roll }
        }
    }
}
