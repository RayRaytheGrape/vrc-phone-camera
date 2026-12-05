import ARKit

/// Runs ARKit world tracking and forwards the phone's pose every frame.
/// The app is locked to landscape right, which matches ARKit's camera axes.
final class PoseTracker: NSObject, ARSessionDelegate {
    private let session = ARSession()
    private let link: HelperLink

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
    }
}
