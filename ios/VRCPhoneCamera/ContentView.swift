import AVKit
import SwiftUI

struct ContentView: View {
    @StateObject private var link = HelperLink()
    @State private var tracker: PoseTracker?
    @AppStorage("pcHost") private var pcHost = ""
    @AppStorage("streamPath") private var streamPath = "vrc"
    @State private var zoom = 45.0
    @State private var tracking = true
    @State private var showSettings = false
    @AppStorage("showStats") private var showStats = true
    @AppStorage("volumeFallback") private var volumeFallback = false
    @AppStorage("chatbox") private var chatbox = true
    @AppStorage("timerSeconds") private var timerSeconds = 0
    @StateObject private var volumeShutter = VolumeShutter()
    @State private var countdown = 0

    var body: some View {
        ZStack {
            Color.black.ignoresSafeArea()
            StreamView(host: pcHost, path: streamPath, showStats: showStats).ignoresSafeArea()
            if volumeFallback { HiddenVolumeView(shutter: volumeShutter).frame(width: 1, height: 1) }
            if countdown > 0 {
                Text("\(countdown)").font(.system(size: 120, weight: .bold)).foregroundStyle(.white.opacity(0.8))
            }

            HStack {
                // Left column: status and settings
                VStack(alignment: .leading, spacing: 8) {
                    statusBadge
                    if !link.note.isEmpty {
                        Text(link.note).font(.caption).padding(6).background(.black.opacity(0.5)).clipShape(RoundedRectangle(cornerRadius: 6))
                    }
                    Spacer()
                    Button { showSettings = true } label: { Image(systemName: "gearshape.fill") }
                        .buttonStyle(.bordered)
                }
                Spacer()
                // Right column: camera controls
                VStack(spacing: 16) {
                    Button("Calibrate") { link.calibrate() }.buttonStyle(.borderedProminent)
                    Button {
                        tracking.toggle()
                        link.setTracking(tracking)
                    } label: { Image(systemName: tracking ? "location.fill" : "location.slash") }
                        .buttonStyle(.bordered)
                    Button { shoot() } label: {
                        Circle().fill(.white).frame(width: 64, height: 64)
                            .overlay(Circle().stroke(.black.opacity(0.3), lineWidth: 3).padding(4))
                            .overlay(timerSeconds > 0 ? Text("\(timerSeconds)s").font(.caption.bold()).foregroundStyle(.black) : nil)
                    }
                    Button { timerSeconds = [0, 3, 5, 10][([0, 3, 5, 10].firstIndex(of: timerSeconds).map { $0 + 1 } ?? 0) % 4] } label: {
                        Label(timerSeconds == 0 ? "Off" : "\(timerSeconds)s", systemImage: "timer")
                    }.buttonStyle(.bordered).font(.caption)
                    Slider(value: $zoom, in: 20...150) { _ in link.setZoom(zoom) }
                        .frame(width: 120)
                    Text("Zoom \(Int(zoom))").font(.caption2)
                }
            }
            .padding()
            .foregroundStyle(.white)
        }
        .sheet(isPresented: $showSettings) { settings }
        .modifier(CameraButtonShutter(enabled: !volumeFallback) { shoot() })
        .onChange(of: volumeFallback) { _, on in on ? volumeShutter.start() : volumeShutter.stop() }
        .onAppear {
            if pcHost.isEmpty { showSettings = true } else { link.connect(to: pcHost) }
            let t = PoseTracker(link: link)
            t.start()
            tracker = t
            volumeShutter.onPress = { shoot() }
            if volumeFallback { volumeShutter.start() }
        }
    }

    /// Takes a photo now, or after the timer. The PC helper runs the countdown so
    /// it can also show it in the VRChat chatbox.
    private func shoot() {
        guard countdown == 0 else { return }
        UIImpactFeedbackGenerator(style: .medium).impactOccurred()
        link.capture(delay: timerSeconds, chatbox: chatbox)
        guard timerSeconds > 0 else { return }
        countdown = timerSeconds
        Timer.scheduledTimer(withTimeInterval: 1, repeats: true) { t in
            countdown -= 1
            UIImpactFeedbackGenerator(style: countdown == 0 ? .heavy : .light).impactOccurred()
            if countdown <= 0 { t.invalidate() }
        }
    }

    private var statusBadge: some View {
        let (text, color): (String, Color) =
            !link.connected ? ("Not connected", .red)
            : !link.vrchatSeen ? ("Waiting for VRChat camera", .orange)
            : !link.calibrated ? ("Tap Calibrate", .yellow)
            : ("Live", .green)
        return Label(text, systemImage: "circle.fill")
            .font(.caption).foregroundStyle(color)
            .padding(6).background(.black.opacity(0.5)).clipShape(RoundedRectangle(cornerRadius: 6))
    }

    private var settings: some View {
        NavigationStack {
            Form {
                Section("PC") {
                    TextField("PC IP address, e.g. 192.168.1.20", text: $pcHost)
                        .keyboardType(.numbersAndPunctuation).autocorrectionDisabled().textInputAutocapitalization(.never)
                    TextField("Stream name", text: $streamPath)
                        .autocorrectionDisabled().textInputAutocapitalization(.never)
                }
                Section("Shutter") {
                    Toggle("Show countdown in VRChat chatbox", isOn: $chatbox)
                    Toggle("Volume buttons: compatibility mode", isOn: $volumeFallback)
                    Text("Volume buttons take photos. If they change the volume instead, turn on compatibility mode.")
                        .font(.footnote).foregroundStyle(.secondary)
                }
                Section("Video") {
                    Toggle("Show delay readout", isOn: $showStats)
                }
                Section {
                    Text("Run the helper on your PC, keep the VRChat camera open, then tap Calibrate while holding the phone where you want the camera to start.")
                        .font(.footnote)
                }
            }
            .navigationTitle("Settings")
            .toolbar {
                Button("Done") {
                    showSettings = false
                    link.connect(to: pcHost)
                }
            }
        }
    }
}

/// Volume buttons (and the Camera Control button on newer iPhones) take photos,
/// using Apple's capture-event API on iOS 18+.
struct CameraButtonShutter: ViewModifier {
    let enabled: Bool
    let action: () -> Void

    func body(content: Content) -> some View {
        if #available(iOS 18.0, *) {
            content.onCameraCaptureEvent(isEnabled: enabled) { event in
                if event.phase == .ended { action() }
            }
        } else {
            content
        }
    }
}
