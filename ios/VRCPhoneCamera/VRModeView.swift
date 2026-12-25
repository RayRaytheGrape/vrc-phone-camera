import SwiftUI

/// Big, blind-friendly controls for when you're wearing a headset and can't
/// see the phone. The screen is split into three zones, and each action has
/// its own haptic so you can feel what happened:
///   left   – hold to bring the camera to you (success buzz when it's there, error
///            buzz if you couldn't be found), swipe left/right to turn the view 45°,
///            tap to calibrate where the camera is
///   middle – tap to take a photo (one heavy tap)
///   right  – tap to start/stop recording a move (two taps / one firm tap),
///            hold to replay it
/// Volume buttons still take photos too.
struct VRModeView: View {
    @ObservedObject var link: HelperLink
    let onBringToMe: () -> Void
    let onCalibrate: () -> Void
    let onTurn: (Double) -> Void
    let onShoot: () -> Void
    let onExit: () -> Void

    var body: some View {
        ZStack(alignment: .topLeading) {
            HStack(spacing: 2) {
                zone("Hold to bring\ncamera to me\n\nSwipe to turn\nTap to calibrate",
                     system: "person.fill.viewfinder", color: .blue)
                    .onTapGesture { onCalibrate() }
                    .onLongPressGesture(minimumDuration: 0.6) { onBringToMe() }
                    .simultaneousGesture(DragGesture(minimumDistance: 40).onEnded { g in
                        guard abs(g.translation.width) > abs(g.translation.height) else { return }
                        onTurn(g.translation.width > 0 ? 45 : -45)
                    })
                zone("Tap for\nphoto", system: "camera.fill", color: .white)
                    .onTapGesture {
                        UIImpactFeedbackGenerator(style: .heavy).impactOccurred()
                        onShoot()
                    }
                zone(link.recording ? "Tap to stop\nrecording" : "Tap to record\nhold to replay",
                     system: link.recording ? "stop.fill" : "record.circle", color: .red)
                    .onTapGesture { toggleRecording() }
                    .onLongPressGesture(minimumDuration: 0.6) {
                        UINotificationFeedbackGenerator().notificationOccurred(.success)
                        link.rec(link.playing ? "stop_play" : "play")
                    }
            }
            .ignoresSafeArea()

            Button(action: onExit) {
                Label("Exit VR mode", systemImage: "xmark")
                    .font(.caption.weight(.semibold))
                    .padding(.horizontal, 10).padding(.vertical, 6)
                    .background(.ultraThinMaterial, in: Capsule())
            }
            .padding()
        }
        .foregroundStyle(.white)
    }

    private func toggleRecording() {
        let gen = UIImpactFeedbackGenerator(style: .rigid)
        if link.recording {
            gen.impactOccurred()
            link.rec("stop")
        } else {
            gen.impactOccurred()
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.15) { gen.impactOccurred() }
            link.rec("start")
        }
    }

    private func zone(_ text: String, system: String, color: Color) -> some View {
        VStack(spacing: 10) {
            Image(systemName: system).font(.system(size: 40, weight: .semibold)).foregroundStyle(color)
            Text(text).font(.headline).multilineTextAlignment(.center).opacity(0.8)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(Color.white.opacity(0.06))
        .contentShape(Rectangle())
    }
}
