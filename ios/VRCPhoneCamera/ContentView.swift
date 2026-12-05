import AVKit
import SwiftUI

struct ContentView: View {
    @StateObject private var link = HelperLink()
    @StateObject private var volumeShutter = VolumeShutter()
    @State private var tracker: PoseTracker?

    // Saved settings
    @AppStorage("pcHost") private var pcHost = ""
    @AppStorage("streamPath") private var streamPath = "vrc"
    @AppStorage("showStats") private var showStats = true
    @AppStorage("volumeFallback") private var volumeFallback = false
    @AppStorage("chatbox") private var chatbox = true
    @AppStorage("chatboxStatus") private var chatboxStatus = false
    @AppStorage("timerSeconds") private var timerSeconds = 0
    @AppStorage("showGrid") private var showGrid = false
    @AppStorage("showLevel") private var showLevel = true
    @AppStorage("smoothing") private var smoothing = 0.3
    @AppStorage("scale") private var scale = 1.0

    // Camera values (VRChat defaults)
    @State private var zoom = 45.0
    @State private var sentZoom = 45.0
    @State private var pinchStartZoom: Double?
    @AppStorage("selfie") private var selfie = false
    @State private var exposure = 0.0
    @State private var aperture = 15.0
    @State private var focus = 1.5

    @State private var tracking = true
    @State private var showSettings = false
    @State private var showControls = false
    @State private var countdown = 0

    var body: some View {
        ZStack {
            Color.black.ignoresSafeArea()
            StreamView(host: pcHost, path: streamPath, showStats: showStats)
                .ignoresSafeArea()
                .gesture(pinchToZoom)
            if showGrid { GridOverlay().allowsHitTesting(false).ignoresSafeArea() }
            if showLevel { LevelIndicator(roll: link.roll).allowsHitTesting(false) }
            if volumeFallback { HiddenVolumeView(shutter: volumeShutter).frame(width: 1, height: 1) }
            if countdown > 0 {
                Text("\(countdown)").font(.system(size: 120, weight: .bold)).foregroundStyle(.white.opacity(0.8))
                    .allowsHitTesting(false)
            }

            HStack(alignment: .top) {
                leftColumn
                Spacer()
                rightColumn
            }
            .padding()
            .foregroundStyle(.white)
        }
        .sheet(isPresented: $showSettings) { settings }
        .modifier(CameraButtonShutter(enabled: !volumeFallback) { shoot() })
        .onChange(of: volumeFallback) { _, on in on ? volumeShutter.start() : volumeShutter.stop() }
        .onChange(of: link.connected) { _, connected in if connected { pushSettings() } }
        .onAppear {
            if pcHost.isEmpty { showSettings = true } else { link.connect(to: pcHost) }
            let t = PoseTracker(link: link)
            t.start()
            tracker = t
            volumeShutter.onPress = { shoot() }
            if volumeFallback { volumeShutter.start() }
        }
    }

    // MARK: - Layout

    private var leftColumn: some View {
        VStack(alignment: .leading, spacing: 8) {
            statusBadge
            if !link.note.isEmpty {
                Text(link.note).font(.caption).padding(6).background(.black.opacity(0.5))
                    .clipShape(RoundedRectangle(cornerRadius: 6))
            }
            Spacer()
            if showControls { controlsPanel.transition(.move(edge: .leading).combined(with: .opacity)) }
            HStack {
                Button { showSettings = true } label: { Image(systemName: "gearshape.fill") }
                Button { withAnimation { showControls.toggle() } } label: {
                    Image(systemName: showControls ? "xmark" : "slider.horizontal.3")
                }
                Button { showGrid.toggle() } label: { Image(systemName: showGrid ? "grid.circle.fill" : "grid.circle") }
            }
            .buttonStyle(.bordered)
        }
    }

    private var rightColumn: some View {
        VStack(spacing: 12) {
            Button("Calibrate") { link.calibrate() }.buttonStyle(.borderedProminent)
            Button { shoot() } label: {
                Circle().fill(.white).frame(width: 64, height: 64)
                    .overlay(Circle().stroke(.black.opacity(0.3), lineWidth: 3).padding(4))
                    .overlay(timerSeconds > 0 ? Text("\(timerSeconds)s").font(.caption.bold()).foregroundStyle(.black) : nil)
            }
            HStack {
                Button { cycleTimer() } label: {
                    Label(timerSeconds == 0 ? "Off" : "\(timerSeconds)s", systemImage: "timer")
                }
                Button {
                    tracking.toggle()
                    link.setTracking(tracking)
                } label: { Image(systemName: tracking ? "location.fill" : "location.slash") }
                Button {
                    selfie.toggle()
                    link.setSelfie(selfie)
                    UIImpactFeedbackGenerator(style: .light).impactOccurred()
                } label: {
                    Image(systemName: "arrow.triangle.2.circlepath.camera")
                        .foregroundStyle(selfie ? .yellow : .white)
                }
            }
            .buttonStyle(.bordered).font(.caption)
            moveButtons
            Text("Zoom \(Int(zoom))").font(.caption2)
        }
    }

    /// Record a move with the phone, then replay it smoothly from the PC.
    private var moveButtons: some View {
        HStack {
            Button { link.rec(link.recording ? "stop" : "start") } label: {
                Image(systemName: link.recording ? "stop.circle.fill" : "record.circle")
                    .foregroundStyle(link.recording ? .red : .white)
            }
            Button { link.rec(link.playing ? "stop_play" : "play") } label: {
                Image(systemName: link.playing ? "stop.fill" : "play.fill")
            }
            .disabled(link.clipSeconds == 0 && !link.playing)
            if link.clipSeconds > 0 { Text(String(format: "%.1fs", link.clipSeconds)).font(.caption2) }
        }
        .buttonStyle(.bordered)
    }

    private var controlsPanel: some View {
        VStack(alignment: .leading, spacing: 6) {
            slider("Brightness", $exposure, -10...4) { link.set("Exposure", $0) }
            slider("Blur (lower = more)", $aperture, 1.4...32) { link.set("Aperture", $0) }
            slider("Focus distance", $focus, 0...10) { link.set("FocalDistance", $0) }
            slider("Zoom", $zoom, 20...150) { sendZoom($0) }
            slider("Steadiness", $smoothing, 0...1) { link.setSmoothing($0) }
            HStack {
                Text("Move scale").font(.caption2)
                Picker("Scale", selection: $scale) {
                    Text("Tiny 0.1×").tag(0.1)
                    Text("1×").tag(1.0)
                    Text("3×").tag(3.0)
                    Text("Giant 10×").tag(10.0)
                }
                .pickerStyle(.segmented)
                .onChange(of: scale) { _, v in link.setScale(v) }
            }
        }
        .padding(8)
        .frame(width: 300)
        .background(.black.opacity(0.55))
        .clipShape(RoundedRectangle(cornerRadius: 10))
    }

    private func slider(_ title: String, _ value: Binding<Double>, _ range: ClosedRange<Double>,
                        send: @escaping (Double) -> Void) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            Text("\(title): \(String(format: "%.1f", value.wrappedValue))").font(.caption2)
            Slider(value: value, in: range).onChange(of: value.wrappedValue) { _, v in send(v) }
        }
    }

    /// Pinch out to zoom in, like the iPhone camera (higher VRChat zoom = closer).
    /// At the limits we move the starting point along with the fingers, so
    /// reversing the pinch responds right away instead of after a dead zone.
    private var pinchToZoom: some Gesture {
        MagnifyGesture()
            .onChanged { g in
                let m = max(g.magnification, 0.01)
                let start = pinchStartZoom ?? zoom
                let raw = start * m
                let clamped = min(150, max(20, raw))
                if raw != clamped { pinchStartZoom = clamped / m } else { pinchStartZoom = start }
                if clamped != zoom { zoom = clamped }
                sendZoom(clamped)
            }
            .onEnded { _ in pinchStartZoom = nil }
    }

    /// Only send a zoom value when it really changed, so holding at a limit
    /// doesn't flood VRChat with the same value.
    private func sendZoom(_ v: Double) {
        guard abs(v - sentZoom) >= 0.25 || (v != sentZoom && (v == 20 || v == 150)) else { return }
        sentZoom = v
        link.setZoom(v)
    }

    private var statusBadge: some View {
        let (text, color): (String, Color) =
            !link.connected ? ("Not connected", .red)
            : !link.vrchatSeen ? ("Waiting for VRChat camera", .orange)
            : !link.calibrated ? ("Tap Calibrate", .yellow)
            : link.playing ? ("Playing move", .blue)
            : link.recording ? ("Recording move", .red)
            : selfie ? ("Live · selfie", .green)
            : ("Live", .green)
        return Label(text, systemImage: "circle.fill")
            .font(.caption).foregroundStyle(color)
            .padding(6).background(.black.opacity(0.5)).clipShape(RoundedRectangle(cornerRadius: 6))
    }

    // MARK: - Actions

    private func pushSettings() {
        link.setSmoothing(smoothing)
        link.setScale(scale)
        link.setChatboxStatus(chatboxStatus)
        link.setSelfie(selfie)
    }

    private func cycleTimer() {
        let options = [0, 3, 5, 10]
        timerSeconds = options[((options.firstIndex(of: timerSeconds) ?? 0) + 1) % options.count]
    }

    /// Takes a photo now, or after the timer. The PC app runs the countdown so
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

    // MARK: - Settings

    private var settings: some View {
        NavigationStack {
            Form {
                Section("PC") {
                    TextField("PC IP address, e.g. 192.168.1.20", text: $pcHost)
                        .keyboardType(.numbersAndPunctuation).autocorrectionDisabled().textInputAutocapitalization(.never)
                    TextField("Stream name", text: $streamPath)
                        .autocorrectionDisabled().textInputAutocapitalization(.never)
                }
                Section("In game") {
                    Toggle("Photo countdown in chatbox", isOn: $chatbox)
                    Toggle("Show \"filming\" in chatbox", isOn: $chatboxStatus)
                        .onChange(of: chatboxStatus) { _, v in link.setChatboxStatus(v) }
                }
                Section("Shutter") {
                    Toggle("Volume buttons: compatibility mode", isOn: $volumeFallback)
                    Text("Volume buttons take photos. If they change the volume instead, turn on compatibility mode.")
                        .font(.footnote).foregroundStyle(.secondary)
                }
                Section("Screen") {
                    Toggle("Level indicator", isOn: $showLevel)
                    Toggle("Grid", isOn: $showGrid)
                    Toggle("Show delay readout", isOn: $showStats)
                }
                Section {
                    Text("Run the PC app, keep the VRChat camera open, then tap Calibrate while holding the phone where you want the camera to start.")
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

// MARK: - Overlays

struct GridOverlay: View {
    var body: some View {
        GeometryReader { geo in
            Path { p in
                for i in 1...2 {
                    let x = geo.size.width * CGFloat(i) / 3
                    let y = geo.size.height * CGFloat(i) / 3
                    p.move(to: CGPoint(x: x, y: 0)); p.addLine(to: CGPoint(x: x, y: geo.size.height))
                    p.move(to: CGPoint(x: 0, y: y)); p.addLine(to: CGPoint(x: geo.size.width, y: y))
                }
            }
            .stroke(.white.opacity(0.35), lineWidth: 1)
        }
    }
}

/// A line that stays level with the horizon; turns green when the phone is level.
struct LevelIndicator: View {
    let roll: Double

    var body: some View {
        let level = abs(roll) < 1
        Capsule()
            .fill(level ? Color.green : Color.white.opacity(0.7))
            .frame(width: 120, height: 2)
            .rotationEffect(.degrees(-roll))
            .overlay(Text(level ? "" : "\(Int(roll.rounded()))°").font(.caption2).foregroundStyle(.white).offset(y: 12))
            .animation(.easeOut(duration: 0.1), value: roll)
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
