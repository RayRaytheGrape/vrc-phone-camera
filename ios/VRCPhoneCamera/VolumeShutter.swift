import AVFoundation
import MediaPlayer
import SwiftUI

/// Fallback shutter: watches the system volume and treats any change as a press,
/// then puts the volume back. Used only if the system camera-button API doesn't
/// fire while ARKit is running.
final class VolumeShutter: NSObject, ObservableObject {
    private var observation: NSKeyValueObservation?
    private var ignoreUntil = Date.distantPast
    private let baseline: Float = 0.5
    fileprivate weak var slider: UISlider?
    var onPress: (() -> Void)?

    func start() {
        let session = AVAudioSession.sharedInstance()
        try? session.setCategory(.ambient, options: [.mixWithOthers])
        try? session.setActive(true)
        setVolume(baseline)
        observation = session.observe(\.outputVolume, options: [.new]) { [weak self] _, change in
            guard let self, let v = change.newValue else { return }
            // Ignore the change we cause ourselves when putting the volume back.
            if Date() < self.ignoreUntil || abs(v - self.baseline) < 0.001 { return }
            DispatchQueue.main.async {
                self.onPress?()
                self.setVolume(self.baseline)
            }
        }
    }

    func stop() {
        observation = nil
    }

    private func setVolume(_ v: Float) {
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.05) { [weak self] in
            self?.ignoreUntil = Date().addingTimeInterval(0.3)
            self?.slider?.value = v
            self?.slider?.sendActions(for: .valueChanged)
        }
    }
}

/// A nearly invisible system volume view. Having one on screen also hides the
/// volume popup, and its slider lets us reset the volume.
struct HiddenVolumeView: UIViewRepresentable {
    let shutter: VolumeShutter

    func makeUIView(context: Context) -> MPVolumeView {
        let v = MPVolumeView(frame: CGRect(x: -100, y: -100, width: 10, height: 10))
        v.alpha = 0.01
        shutter.slider = v.subviews.compactMap { $0 as? UISlider }.first
        return v
    }

    func updateUIView(_ uiView: MPVolumeView, context: Context) {
        if shutter.slider == nil {
            shutter.slider = uiView.subviews.compactMap { $0 as? UISlider }.first
        }
    }
}
