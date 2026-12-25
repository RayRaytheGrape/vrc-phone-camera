import AVKit
import SwiftUI

struct ContentView: View {
    @StateObject var link = HelperLink()
    @StateObject var volumeShutter = VolumeShutter()
    @State var tracker: PoseTracker?

    // Saved settings
    @AppStorage("pcHost") var pcHost = ""          // empty = find the PC automatically
    @AppStorage("streamPath") var streamPath = "vrc"
    @AppStorage("showStats") var showStats = false
    @AppStorage("volumeFallback") var volumeFallback = false
    @AppStorage("chatbox") var chatbox = true
    @AppStorage("chatboxStatus") var chatboxStatus = false
    @AppStorage("timerSeconds") var timerSeconds = 0
    @AppStorage("showGrid") var showGrid = false
    @AppStorage("showLevel") var showLevel = true
    @AppStorage("smoothing") var smoothing = 0.3
    @AppStorage("scale") var scale = 1.0
    @AppStorage("selfie") var selfie = false
    @AppStorage("selfieZoom") var selfieZoom = 28.0
    @AppStorage("portrait") var portrait = false
    @AppStorage("vrVideoOff") var vrVideoOff = true
    @AppStorage("burst") var burst = 1
    @AppStorage("levelHorizon") var levelHorizon = false
    @AppStorage("heightLock") var heightLock = false
    @AppStorage("heightOffset") var heightOffset = 0.0
    @AppStorage("theme") var theme = "studio"
    @AppStorage("autoSetup") var autoSetup = true
    @AppStorage("followAvatar") var followAvatar = false
    @AppStorage("videoQuality") var videoQuality = "fast"
    @Environment(\.scenePhase) var scenePhase   // "studio" (VRChat-style) or "classic"

    // Camera values (VRChat defaults)
    @State var zoom = 45.0
    @State var zoomBeforeSelfie = 45.0
    @State var sentZoom = 45.0
    @State var pinchStartZoom: Double?
    @State var exposure = 0.0
    @State var aperture = 15.0
    @State var focus = 1.5

    @State var tracking = true
    @State var pcSession = ""           // changes when the PC app restarts
    @State var lastSettingsPush = Date.distantPast
    @State var wasCalibrated = false
    @State var showSettings = false
    @State var showControls = false
    @State var showPhoto = false
    @State var vrMode = false
    @State var countdown = 0
    @State var flash = false
    @State var lastTouch = Date.distantPast   // when the user last moved a camera control

    var body: some View {
        ZStack {
            if theme == "studio" && !vrMode {
                studioLayout
            } else {
                classicBody
            }
            if volumeFallback { HiddenVolumeView(shutter: volumeShutter).frame(width: 1, height: 1) }
            if countdown > 0 {
                Text("\(countdown)").font(.system(size: 120, weight: .bold, design: .rounded))
                    .foregroundStyle(.white.opacity(0.85)).shadow(radius: 8).allowsHitTesting(false)
            }
            Color.white.opacity(flash ? 0.6 : 0).ignoresSafeArea().allowsHitTesting(false)
        }
        .foregroundStyle(.white)
        .sheet(isPresented: $showSettings) { settings }
        .fullScreenCover(isPresented: $showPhoto) { PhotoViewer(image: link.lastPhoto) }
        .modifier(CameraButtonShutter(enabled: !volumeFallback) { shoot() })
        .onChange(of: volumeFallback) { _, on in on ? volumeShutter.start() : volumeShutter.stop() }
        .onChange(of: link.connected) { _, connected in
            if connected { pushSettings(); haptic(.success) } else { haptic(.warning) }
        }
        .onChange(of: link.photoCount) { _, _ in if vrMode { haptic(.success) } }
        .onChange(of: link.camRevision) { _, _ in syncFromCamera() }
        .onChange(of: scenePhase) { _, phase in
            guard phase == .active else { return }
            UIApplication.shared.isIdleTimerDisabled = true
            link.wake()
            if volumeFallback { volumeShutter.start() }  // iOS drops the audio session in the background
        }
        .onAppear {
            guard tracker == nil else { return }  // only set up once
            UIApplication.shared.isIdleTimerDisabled = true  // keep the screen on while filming
            Orientation.set(portrait: portrait)
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.4) { Orientation.set(portrait: portrait) }
            link.start(manualHost: pcHost)
            let t = PoseTracker(link: link)
            t.portrait = portrait
            t.start()
            tracker = t
            volumeShutter.onPress = { shoot() }
            if volumeFallback { volumeShutter.start() }
            link.onStatus = { checkStatus($0) }
            link.onPlaced = { haptic($0 ? .success : .error) }
        }
    }

    /// The original full-screen look ("Classic" in Settings), plus VR mode.
    @ViewBuilder var classicBody: some View {
        Color.black.ignoresSafeArea()
        if !(vrMode && vrVideoOff) {
            StreamView(host: link.host, path: streamPath, showStats: showStats, mirrored: selfie)
                .ignoresSafeArea()
                .gesture(pinchToZoom)
        }
        if showGrid && !vrMode { GridOverlay().allowsHitTesting(false).ignoresSafeArea() }
        if showLevel && !vrMode { LevelIndicator(roll: link.roll).allowsHitTesting(false) }
        if vrMode {
            VRModeView(link: link, onBringToMe: bringToMe, onCalibrate: calibrate, onTurn: turnView,
                       onShoot: shoot, onExit: { vrMode = false })
        } else if portrait {
            portraitLayout
        } else {
            landscapeLayout
        }
    }

    // MARK: - Layouts

    /// Landscape: status top-left, tools bottom-left, shutter column on the right
    /// with an icon rail beside it. Panels scroll instead of pushing things off screen.
    var landscapeLayout: some View {
        GeometryReader { geo in
            ZStack {
                VStack(alignment: .leading, spacing: 8) {
                    statusBadge
                    noteView
                    Spacer(minLength: 0)
                    if showControls {
                        controlsPanel(maxHeight: geo.size.height - 110)
                            .transition(.move(edge: .leading).combined(with: .opacity))
                    }
                    toolButtons
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .leading)

                HStack(spacing: 10) {
                    iconRail(vertical: true).frame(maxHeight: geo.size.height)
                    VStack(spacing: 16) {
                        calibrateButton
                        shutterButton
                        thumbnail
                    }
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .trailing)
            }
        }
        .padding(12)
    }

    /// Portrait: status and Calibrate on top, icon row and shutter bar at the bottom.
    var portraitLayout: some View {
        GeometryReader { geo in
            VStack(spacing: 10) {
                HStack(alignment: .top) {
                    VStack(alignment: .leading, spacing: 8) { statusBadge; noteView }
                    Spacer(minLength: 8)
                    calibrateButton
                }
                Spacer(minLength: 0)
                if showControls {
                    controlsPanel(maxHeight: geo.size.height * 0.45)
                        .transition(.move(edge: .bottom).combined(with: .opacity))
                }
                iconRail(vertical: false)
                HStack(alignment: .center) {
                    thumbnail.frame(width: 56)
                    Spacer()
                    shutterButton
                    Spacer()
                    toolButtons.frame(width: 56)
                }
            }
        }
        .padding(12)
    }

    var calibrateButton: some View {
        Button(action: calibrate) {
            Label("Calibrate", systemImage: "scope")
                .font(.caption.weight(.semibold))
                .padding(.horizontal, 12).padding(.vertical, 8)
                .background(.ultraThinMaterial, in: Capsule())
        }
        .buttonStyle(PressScale())
    }

    /// All the small toggles in one strip. It scrolls if the screen is too small,
    /// so buttons never end up off screen.
    func iconRail(vertical: Bool) -> some View {
        let icons = Group { modeButtonsContent; moveButtonsContent }
        return Group {
            if vertical {
                ScrollView(.vertical, showsIndicators: false) {
                    VStack(spacing: 8) { icons }.padding(.vertical, 4)
                }
                .fixedSize(horizontal: true, vertical: false)
                .scrollBounceBehavior(.basedOnSize)
            } else {
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack(spacing: 8) { icons }.padding(.horizontal, 4)
                }
                .scrollBounceBehavior(.basedOnSize)
            }
        }
    }

    // MARK: - Pieces

    var noteView: some View {
        Group {
            if let mode = link.cameraMode, mode != 0, mode != 2 {
                // Video only comes through in Stream mode.
                Button { link.setMode(2) } label: {
                    Label("Camera isn't in Stream mode. Tap to switch", systemImage: "video.badge.exclamationmark")
                        .font(.caption)
                }
                .buttonStyle(.borderedProminent).tint(.orange)
            }
            if !link.note.isEmpty {
                Text(link.note).font(.caption).padding(.horizontal, 10).padding(.vertical, 6)
                    .background(.ultraThinMaterial, in: Capsule())
                    .transition(.opacity)
            }
        }
        .animation(.easeInOut, value: link.note)
    }

    var shutterButton: some View {
        Button(action: shoot) {
            ZStack {
                Circle().stroke(.white, lineWidth: 4).frame(width: 74, height: 74)
                Circle().fill(link.recording ? Color.red : Color.white).frame(width: 60, height: 60)
                if timerSeconds > 0 {
                    Text("\(timerSeconds)s").font(.caption.bold()).foregroundStyle(.black)
                }
            }
        }
        .buttonStyle(PressScale())
    }

    var toolButtons: some View {
        let layout = portrait ? AnyLayout(VStackLayout(spacing: 8)) : AnyLayout(HStackLayout(spacing: 8))
        return layout {
            RoundIcon(system: "gearshape.fill") { showSettings = true }
            RoundIcon(system: showControls ? "xmark" : "slider.horizontal.3") { withAnimation { showControls.toggle() } }
            RoundIcon(system: "visionpro") { vrMode = true }
        }
    }

    @ViewBuilder private var modeButtonsContent: some View {
        Group {
            RoundIcon(system: "person.fill.viewfinder") { bringToMe() }
            RoundIcon(system: "timer", label: timerSeconds == 0 ? nil : "\(timerSeconds)", tint: timerSeconds == 0 ? .white : .yellow) { cycleTimer() }
            RoundIcon(system: "square.stack.3d.up", label: burst == 1 ? nil : "×\(burst)", tint: burst == 1 ? .white : .yellow) {
                burst = burst == 1 ? 3 : burst == 3 ? 5 : 1
            }
            RoundIcon(system: "arrow.triangle.2.circlepath.camera", tint: selfie ? .yellow : .white) { toggleSelfie() }
            // Shows what tapping switches TO, not the current mode.
            RoundIcon(system: portrait ? "rectangle.landscape.rotate" : "rectangle.portrait.rotate") { togglePortrait() }
            RoundIcon(system: tracking ? "location.fill" : "location.slash", tint: tracking ? .white : .orange) {
                tracking.toggle()
                link.setTracking(tracking)
            }
        }
    }

    /// Record a move with the phone, then replay it smoothly from the PC.
    @ViewBuilder private var moveButtonsContent: some View {
        Group {
            RoundIcon(system: link.recording ? "stop.fill" : "record.circle", tint: link.recording ? .red : .white) {
                link.rec(link.recording ? "stop" : "start")
            }
            RoundIcon(system: link.playing ? "stop.fill" : "play.fill",
                      label: link.clipSeconds > 0 ? String(format: "%.0fs", link.clipSeconds) : nil) {
                link.rec(link.playing ? "stop_play" : "play")
            }
            .opacity(link.clipSeconds == 0 && !link.playing ? 0.4 : 1)
        }
    }

    var thumbnail: some View {
        Button { if link.lastPhoto != nil { showPhoto = true } } label: {
            Group {
                if let img = link.lastPhoto {
                    Image(uiImage: img).resizable().scaledToFill()
                } else {
                    Color.white.opacity(0.15)
                }
            }
            .frame(width: 48, height: 48)
            .clipShape(RoundedRectangle(cornerRadius: 8))
            .overlay(RoundedRectangle(cornerRadius: 8).strokeBorder(.white.opacity(0.6), lineWidth: 1))
        }
    }

    func controlsPanel(maxHeight: CGFloat) -> some View {
        ScrollView(showsIndicators: true) { controlsContent }
            .scrollBounceBehavior(.basedOnSize)
            .frame(width: 300)
            .frame(maxHeight: max(160, maxHeight))
            .fixedSize(horizontal: false, vertical: true)
            .background(.ultraThinMaterial, in: RoundedRectangle(cornerRadius: 14))
    }

    var controlsContent: some View {
        VStack(alignment: .leading, spacing: 6) {
            slider("Zoom", $zoom, 20...150, "%.0f") { sendZoom($0) }
            slider("Camera height", $heightOffset, -1...2, "%+.2f m") { link.setHeightOffset($0) }
            placementButtons
            slider("Brightness", $exposure, -10...4, "%.1f") { link.set("Exposure", $0) }
            slider("Background blur", $aperture, 1.4...32, "f/%.1f", reversed: true) { link.set("Aperture", $0) }
            slider("Focus distance", $focus, 0...10, "%.1f m") { link.set("FocalDistance", $0) }
            Text("Blur and focus only work with Focus set to Manual in the VRChat camera menu. VRChat doesn't let apps change that setting.")
                .font(.caption2).foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
            slider("Steadiness", $smoothing, 0...1, "%.0f%%", scaleLabel: 100) { link.setSmoothing($0) }
            HStack {
                Toggle("Level horizon", isOn: $levelHorizon)
                    .onChange(of: levelHorizon) { _, v in link.setLevelHorizon(v) }
                Toggle("Lock height", isOn: $heightLock)
                    .onChange(of: heightLock) { _, v in link.setHeightLock(v) }
            }
            .font(.caption2)
            .toggleStyle(.button)
            Picker("Move scale", selection: $scale) {
                Text("Tiny").tag(0.1)
                Text("Auto").tag(0.0)  // matches your avatar's size
                Text("1×").tag(1.0)
                Text("3×").tag(3.0)
                Text("Giant").tag(10.0)
            }
            .pickerStyle(.segmented)
            .onChange(of: scale) { _, v in link.setScale(v) }
        }
        .padding(10)
    }

    /// Get the camera back to you, at your height, facing your way.
    private var placementButtons: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack {
                Button { bringToMe() } label: { Label("Bring to Me", systemImage: "person.fill.viewfinder") }
                Button { zeroHeight() } label: { Label("Zero height", systemImage: "arrow.up.and.down.circle") }
            }
            HStack {
                Text("Turn view")
                Spacer()
                Button("←90°") { turnView(-90) }
                Button("←15°") { turnView(-15) }
                Button("15°→") { turnView(15) }
                Button("90°→") { turnView(90) }
            }
            HStack {
                Button(link.frameMe ? "✓ Keep me in frame" : "Keep me in frame") { link.setFrameMe(!link.frameMe) }
                Button(link.playing ? "Stop" : "Fly around me") {
                    if link.playing { link.rec("stop_play") } else { link.orbit() }
                }
            }
            HStack {
                Button(shows("LocalPlayer") ? "Hide me" : "Show me") { link.show("LocalPlayer", !shows("LocalPlayer")) }
                Button(shows("RemotePlayer") ? "Hide others" : "Show others") { link.show("RemotePlayer", !shows("RemotePlayer")) }
            }
            Text("Hold the phone at eye level first. The view swings around for a second or two while the PC app finds you.")
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
        }
        .font(.caption2)
        .buttonStyle(.bordered)
        .controlSize(.mini)
    }

    /// Is this in the picture? VRChat's camera starts with everyone visible.
    private func shows(_ key: String) -> Bool { link.cam[key] as? Bool ?? true }

    /// A labelled slider. `reversed` flips the direction (for blur: more blur = lower f-number).
    func slider(_ title: String, _ value: Binding<Double>, _ range: ClosedRange<Double>, _ format: String,
                        reversed: Bool = false, scaleLabel: Double = 1,
                        send: @escaping (Double) -> Void) -> some View {
        let shown = reversed
            ? Binding(get: { range.upperBound + range.lowerBound - value.wrappedValue },
                      set: { value.wrappedValue = range.upperBound + range.lowerBound - $0 })
            : value
        return VStack(alignment: .leading, spacing: 0) {
            HStack {
                Text(title)
                Spacer()
                Text(String(format: format, value.wrappedValue * scaleLabel)).monospacedDigit()
            }
            .font(.caption2)
            Slider(value: shown, in: range) { editing in if editing { lastTouch = Date() } }
                .onChange(of: value.wrappedValue) { _, v in
                    // Values coming from VRChat shouldn't be echoed back.
                    if Date().timeIntervalSince(lastTouch) < 1.5 { lastTouch = Date(); send(v) }
                }
        }
    }

    /// Pinch out to zoom in, like the iPhone camera (higher VRChat zoom = closer).
    /// At the limits the starting point follows the fingers, so reversing responds at once.
    var pinchToZoom: some Gesture {
        MagnifyGesture()
            .onChanged { g in
                lastTouch = Date()
                let m = max(g.magnification, 0.01)
                let start = pinchStartZoom ?? zoom
                let raw = start * m
                let clamped = min(150, max(20, raw))
                pinchStartZoom = raw != clamped ? clamped / m : start
                if clamped != zoom { zoom = clamped }
                sendZoom(clamped)
            }
            .onEnded { _ in pinchStartZoom = nil }
    }

    /// Only send a zoom value when it really changed, so holding at a limit
    /// doesn't flood VRChat with the same value.
    func sendZoom(_ v: Double) {
        guard abs(v - sentZoom) >= 0.25 || (v != sentZoom && (v == 20 || v == 150)) else { return }
        sentZoom = v
        link.setZoom(v)
        if selfie { selfieZoom = v }
    }

    var statusBadge: some View {
        let (text, color): (String, Color) =
            !link.connected ? (link.host.isEmpty ? "Looking for your PC…" : "Connecting…", .red)
            : (!link.vrchatSeen || link.cameraMode == 0) ? ("Open the VRChat camera", .orange)
            : !link.calibrated ? ("Tap Calibrate", .yellow)
            : link.playing ? ("Playing move", .blue)
            : link.recording ? ("Recording move", .red)
            : ("Live", .green)
        return HStack(spacing: 6) {
            Circle().fill(color).frame(width: 8, height: 8)
            Text(text)
            if selfie && link.calibrated { Text("· Selfie").foregroundStyle(.yellow) }
        }
        .font(.caption.weight(.semibold))
        .padding(.horizontal, 10).padding(.vertical, 6)
        .background(.ultraThinMaterial, in: Capsule())
    }

    // MARK: - Actions

    var appVersion: String {
        let info = Bundle.main.infoDictionary
        let v = info?["CFBundleShortVersionString"] as? String ?? "1.0"
        let b = info?["CFBundleVersion"] as? String
        return b.map { "\(v) (\($0))" } ?? v
    }

    /// Keep the PC's settings in step with the phone's. If the PC app restarted,
    /// send everything again (and re-calibrate if we were calibrated). If a setting
    /// got lost on the way (Wi-Fi), the next status shows it and we resend.
    func checkStatus(_ msg: [String: Any]) {
        let pcCalibrated = msg["calibrated"] as? Bool ?? false
        if let session = msg["session"] as? String, session != pcSession {
            let restarted = !pcSession.isEmpty
            pcSession = session
            pushSettings()
            lastSettingsPush = Date()
            if restarted && wasCalibrated && !pcCalibrated {
                link.calibrate()
                link.show("PC app restarted: re-calibrated")
            }
            return
        }
        wasCalibrated = pcCalibrated
        guard msg["driving"] as? Bool ?? true else { return }  // another device's settings count now
        if Date().timeIntervalSince(lastSettingsPush) > 3 && settingsDiffer(msg) {
            pushSettings()
            lastSettingsPush = Date()
        }
    }

    func settingsDiffer(_ m: [String: Any]) -> Bool {
        func num(_ k: String, _ v: Double) -> Bool { (m[k] as? Double).map { abs($0 - v) > 0.001 } ?? false }
        func flag(_ k: String, _ v: Bool) -> Bool { (m[k] as? Bool).map { $0 != v } ?? false }
        return num("scale", scale) || num("smooth", smoothing) || num("height", heightOffset)
            || flag("selfie", selfie) || flag("level", levelHorizon) || flag("height_lock", heightLock)
            || flag("follow", followAvatar) || flag("tracking", tracking)
            || flag("chatbox_status", chatboxStatus) || flag("auto_setup", autoSetup)
            || flag("landscape", !portrait)
            || ((m["video_quality"] as? String).map { $0 != videoQuality } ?? false)
    }

    func pushSettings() {
        link.setSmoothing(smoothing)
        link.setScale(scale)
        link.setChatboxStatus(chatboxStatus)
        link.setSelfie(selfie)
        link.setLandscape(!portrait)
        link.setLevelHorizon(levelHorizon)
        link.setHeightLock(heightLock)
        link.setHeightOffset(heightOffset)
        link.setAutoSetup(autoSetup)
        link.setFollow(followAvatar)
        link.setVideoQuality(videoQuality)
        link.setTracking(tracking)
    }

    /// Show VRChat's real camera values on the phone's controls, unless the
    /// user is adjusting them right now.
    func syncFromCamera() {
        guard Date().timeIntervalSince(lastTouch) > 1.5 else { return }
        func num(_ key: String) -> Double? {
            if let d = link.cam[key] as? Double { return d }
            if let i = link.cam[key] as? Int { return Double(i) }
            return nil
        }
        if let z = num("Zoom") { zoom = z; sentZoom = z }
        if let e = num("Exposure") { exposure = e }
        if let a = num("Aperture") { aperture = a }
        if let f = num("FocalDistance") { focus = f }
        // Follow VRChat's orientation if it was changed in game.
        if let landscape = link.cam["OrientationIsLandscape"] as? Bool, landscape == portrait {
            portrait = !landscape
            tracker?.portrait = portrait
            Orientation.set(portrait: portrait)
        }
    }

    func calibrate() {
        tracking = true  // also ends a pause, on the PC too
        link.calibrate()
        haptic(.success)
    }

    /// Bring the VRChat camera to the phone. The PC reports back when it's there.
    func bringToMe() {
        tracking = true
        heightOffset = 0  // the PC zeroes it too, so the camera really is at the phone
        link.bringToMe()
        UIImpactFeedbackGenerator(style: .medium).impactOccurred()
    }

    func zeroHeight() {
        tracking = true
        heightOffset = 0
        link.zeroHeight()
        UIImpactFeedbackGenerator(style: .medium).impactOccurred()
    }

    func turnView(_ degrees: Double) {
        link.turn(degrees)
        UIImpactFeedbackGenerator(style: .light).impactOccurred()
    }

    func cycleTimer() {
        let options = [0, 3, 5, 10]
        timerSeconds = options[((options.firstIndex(of: timerSeconds) ?? 0) + 1) % options.count]
    }

    /// Like the iPhone front camera: turn around, mirror the preview, and go a bit wider.
    func toggleSelfie() {
        selfie.toggle()
        link.setSelfie(selfie)
        if selfie {
            zoomBeforeSelfie = zoom
            zoom = selfieZoom
        } else {
            zoom = zoomBeforeSelfie
        }
        sendZoom(zoom)
        UIImpactFeedbackGenerator(style: .light).impactOccurred()
    }

    func togglePortrait() {
        portrait.toggle()
        tracker?.portrait = portrait
        Orientation.set(portrait: portrait)
        link.setLandscape(!portrait)
    }

    /// Takes a photo now, or after the timer. The PC app runs the countdown so
    /// it can also show it in the VRChat chatbox.
    func shoot() {
        guard countdown == 0 else { return }
        UIImpactFeedbackGenerator(style: .medium).impactOccurred()
        link.capture(delay: timerSeconds, chatbox: chatbox, burst: burst)
        guard timerSeconds > 0 else { return blink() }
        countdown = timerSeconds
        Timer.scheduledTimer(withTimeInterval: 1, repeats: true) { t in
            countdown -= 1
            UIImpactFeedbackGenerator(style: countdown == 0 ? .heavy : .light).impactOccurred()
            if countdown <= 0 { t.invalidate(); blink() }
        }
    }

    /// Quick white blink on screen when the photo is taken.
    func blink() {
        withAnimation(.easeOut(duration: 0.05)) { flash = true }
        withAnimation(.easeIn(duration: 0.25).delay(0.08)) { flash = false }
    }

    func haptic(_ type: UINotificationFeedbackGenerator.FeedbackType) {
        UINotificationFeedbackGenerator().notificationOccurred(type)
    }

    // MARK: - Settings

    var settings: some View {
        NavigationStack {
            Form {
                Section {
                    TextField("Automatic", text: $pcHost)
                        .keyboardType(.numbersAndPunctuation).autocorrectionDisabled().textInputAutocapitalization(.never)
                    if pcHost.isEmpty {
                        Text(link.foundPCName.isEmpty ? "Searching the network for the PC app…" : "Found: \(link.foundPCName)")
                            .font(.footnote).foregroundStyle(.secondary)
                    }
                } header: { Text("PC address") } footer: {
                    Text("Leave empty to find the PC automatically. Type its IP if that doesn't work.")
                }
                Section {
                    Toggle("Set up the VRChat camera automatically", isOn: $autoSetup)
                        .onChange(of: autoSetup) { _, v in link.setAutoSetup(v) }
                } header: { Text("VRChat camera") } footer: {
                    Text("Switches the camera to Stream mode, turns on its video feed, and turns off Look-At-Me, Auto Level, Fly mode and Smoothing so they don't fight the phone. Keep the camera menu open in game.")
                }
                Section {
                    Toggle("Follow my avi (beta)", isOn: $followAvatar)
                        .onChange(of: followAvatar) { _, v in link.setFollow(v) }
                } header: { Text("Moving with the joystick") } footer: {
                    Text("In the VRChat camera menu, set Anchor to Local. The camera then keeps up when you move or turn with the joystick. Walking for real already works without this. If the camera ends up off, tap Bring to Me.")
                }
                Section("In game") {
                    Toggle("Photo countdown in chatbox", isOn: $chatbox)
                    Toggle("Show \"filming\" in chatbox", isOn: $chatboxStatus)
                        .onChange(of: chatboxStatus) { _, v in link.setChatboxStatus(v) }
                }
                Section {
                    Toggle("Volume buttons: compatibility mode", isOn: $volumeFallback)
                } header: { Text("Shutter") } footer: {
                    Text("Volume buttons take photos. If they change the volume instead, turn this on.")
                }
                Section {
                    Picker("Stream quality", selection: $videoQuality) {
                        Text("Fastest (720p)").tag("fast")
                        Text("Sharpest (1080p)").tag("sharp")
                    }
                    .onChange(of: videoQuality) { _, v in link.setVideoQuality(v) }
                } header: { Text("Stream") } footer: {
                    Text("Fastest has less delay and holds up better on weak Wi-Fi. Photos are always full quality either way.")
                }
                Section("VR mode") {
                    Toggle("Turn off video in VR mode (saves battery)", isOn: $vrVideoOff)
                }
                Section("Look") {
                    Picker("Theme", selection: $theme) {
                        Text("Studio").tag("studio")
                        Text("Classic").tag("classic")
                    }
                    .pickerStyle(.segmented)
                }
                Section("Screen") {
                    Toggle("Level indicator", isOn: $showLevel)
                    Toggle("Grid", isOn: $showGrid)
                    Toggle("Show delay readout", isOn: $showStats)
                }
                Section("Advanced") {
                    TextField("Stream name", text: $streamPath)
                        .autocorrectionDisabled().textInputAutocapitalization(.never)
                }
                Section("About") {
                    VStack(spacing: 6) {
                        Text("VRC Cam")
                            .font(.headline)
                        Text("Version \(appVersion)")
                            .font(.caption).foregroundStyle(.secondary)
                        Image("CreatorAvatar")
                            .resizable()
                            .scaledToFit()
                            .frame(width: 60, height: 60)
                            .padding(.top, 6)
                            .accessibilityHidden(true)
                        Text("Created by RayRay with love <3")
                            .font(.subheadline)
                        Text("@rayraythefur")
                            .font(.caption).foregroundStyle(.secondary)
                        Text("December 2026")
                            .font(.caption).foregroundStyle(.secondary)
                        Text("Special thanks to Claude Opus 5.5")
                            .font(.caption).foregroundStyle(.secondary)
                            .padding(.top, 4)
                    }
                    .frame(maxWidth: .infinity)
                    .multilineTextAlignment(.center)
                    .padding(.vertical, 6)
                }
            }
            .navigationTitle("Settings")
            .toolbar {
                Button("Done") {
                    showSettings = false
                    link.start(manualHost: pcHost)
                }
            }
        }
    }
}

// MARK: - Small views

struct RoundIcon: View {
    let system: String
    var label: String? = nil
    var tint: Color = .white
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            ZStack(alignment: .bottomTrailing) {
                Image(systemName: system)
                    .font(.system(size: 17, weight: .semibold))
                    .foregroundStyle(tint)
                    .frame(width: 42, height: 42)
                    .background(.ultraThinMaterial, in: Circle())
                if let label {
                    Text(label).font(.system(size: 9, weight: .bold)).padding(2)
                        .background(.black.opacity(0.6), in: Capsule()).offset(x: 2, y: 2)
                }
            }
        }
        .buttonStyle(PressScale())
    }
}

struct PressScale: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .scaleEffect(configuration.isPressed ? 0.9 : 1)
            .animation(.easeOut(duration: 0.12), value: configuration.isPressed)
    }
}

struct PhotoViewer: View {
    let image: UIImage?
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        ZStack(alignment: .topTrailing) {
            Color.black.ignoresSafeArea()
            if let image {
                Image(uiImage: image).resizable().scaledToFit().ignoresSafeArea()
            }
            HStack {
                if let image {
                    ShareLink(item: Image(uiImage: image), preview: SharePreview("VRChat photo", image: Image(uiImage: image))) {
                        Image(systemName: "square.and.arrow.up")
                    }
                }
                Button { dismiss() } label: { Image(systemName: "xmark") }
            }
            .font(.title3)
            .buttonStyle(.bordered)
            .padding()
        }
        .foregroundStyle(.white)
    }
}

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
