import SwiftUI

/// "Studio" look: a night-sky purple backdrop, the live view in a rounded dark
/// frame, a status readout and vertical zoom inside the view, and a row of
/// labelled teal tiles underneath. Inspired by in-game camera UIs, not a copy.
/// Switch back to the old look in Settings > Look > Classic.
enum Studio {
    static let bgTop = Color(red: 0.17, green: 0.11, blue: 0.38)
    static let bgBottom = Color(red: 0.06, green: 0.05, blue: 0.18)
    static let tile = Color(red: 0.10, green: 0.23, blue: 0.24)
    static let tileHot = Color(red: 0.15, green: 0.37, blue: 0.38)
    static let tileBorder = Color(red: 0.22, green: 0.45, blue: 0.44)
    static let rim = Color(red: 0.08, green: 0.06, blue: 0.07)
    static let accent = Color(red: 0.40, green: 0.85, blue: 0.82)

    static func font(_ size: CGFloat, _ weight: Font.Weight = .medium) -> Font {
        .system(size: size, weight: weight).width(.condensed)
    }

    static let modeNames = [0: "CAMERA OFF", 1: "PHOTO", 2: "STREAM", 3: "EMOJI", 4: "MULTILAYER", 5: "PRINT", 6: "DRONE"]
}

extension ContentView {
    var studioLayout: some View {
        GeometryReader { geo in
            Group {
                if portrait {
                    VStack(spacing: 12) {
                        studioHint
                        studioViewfinder
                        studioTiles.frame(height: 88)
                    }
                    .padding(.horizontal, 12)
                    .padding(.vertical, 8)
                } else {
                    // Landscape phones are wider than 16:9, so the spare width goes to a
                    // slim button column and the camera view gets the full height.
                    HStack(spacing: 8) {
                        studioViewfinder
                            .overlay(alignment: .top) { studioHint.frame(maxWidth: 420).padding(.top, 10) }
                        studioTiles.frame(width: 92)
                    }
                    .padding(.vertical, 4)
                    .padding(.horizontal, 4)
                }
            }
            .frame(width: geo.size.width, height: geo.size.height)
        }
        .background(StudioBackground().ignoresSafeArea())
    }

    // MARK: Top hint pill

    private var studioHint: some View {
        Group {
            if let mode = link.cameraMode, mode != 0, mode != 2 {
                Button { link.setMode(2) } label: {
                    pill(icon: "video.badge.exclamationmark", text: "Camera isn't in Stream mode · Tap to switch", tint: .orange)
                }
            } else {
                pill(icon: "info.circle.fill", text: hintText, tint: .white)
            }
        }
        .animation(.easeInOut(duration: 0.2), value: hintText)
    }

    private var hintText: String {
        if !link.note.isEmpty { return link.note }
        if !link.connected { return link.host.isEmpty ? "Looking for the PC app…" : "Connecting to your PC…" }
        if !link.vrchatSeen || link.cameraMode == 0 { return "Open the camera in VRChat" }
        if !link.calibrated { return "Hold the phone at eye level, then tap Bring to Me" }
        if link.recording { return "Recording a move · tap Stop when done" }
        return "Volume buttons take photos · pinch to zoom"
    }

    private func pill(icon: String, text: String, tint: Color) -> some View {
        HStack(spacing: 8) {
            Image(systemName: icon).foregroundStyle(tint)
            Text(text).lineLimit(1).minimumScaleFactor(0.7)
        }
        .font(Studio.font(portrait ? 16 : 15))
        .padding(.horizontal, 14).padding(.vertical, 6)
        .background(Capsule().fill(Color.black.opacity(0.45)))
        .overlay(Capsule().strokeBorder(Color.white.opacity(0.18), lineWidth: 1))
    }

    // MARK: Viewfinder

    private var studioViewfinder: some View {
        GeometryReader { vf in
            ZStack {
                Color.black
                StreamView(host: link.host, path: streamPath, showStats: showStats, mirrored: selfie)
                    .gesture(pinchToZoom)
                if showGrid { GridOverlay().allowsHitTesting(false) }
                if showLevel { LevelIndicator(roll: link.roll).allowsHitTesting(false) }

                // Top: settings (left) and selfie flip (centre)
                VStack {
                    ZStack {
                        HStack(spacing: 8) {
                            circleButton("gearshape.fill") { showSettings = true }
                            if !portrait {
                                circleButton("arrow.triangle.2.circlepath.camera", tint: selfie ? .yellow : .white) { toggleSelfie() }
                            }
                            Spacer()
                        }
                        if portrait {
                            circleButton("arrow.triangle.2.circlepath.camera", size: 50, tint: selfie ? .yellow : .white) {
                                toggleSelfie()
                            }
                        }
                    }
                    Spacer()
                }
                .padding(10)

                // Left: status readout
                VStack(alignment: .leading, spacing: 4) {
                    Spacer()
                    statusRow("camera.fill", Studio.modeNames[link.cameraMode ?? -1] ?? (link.connected ? "CAMERA" : "NO PC"))
                    statusRow("mappin.circle.fill", trackingWord)
                    statusRow("plus.magnifyingglass", "ZOOM \(Int(zoom))")
                    if scale != 1 { statusRow("arrow.up.left.and.arrow.down.right", scale == 0 ? "MOVE AUTO" : "MOVE \(scale.formatted())×") }
                    if heightOffset != 0 { statusRow("arrow.up.and.down", String(format: "HEIGHT %+.1f M", heightOffset)) }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.leading, 14).padding(.bottom, 12)
                .allowsHitTesting(false)

                // Right: vertical zoom with a recalibrate button beside it
                HStack(spacing: 10) {
                    Spacer()
                    circleButton("scope", tint: link.calibrated ? .white : .yellow) { calibrate() }
                    VerticalZoom(value: $zoom, range: 20...150) { v in
                        lastTouch = Date()
                        sendZoom(v)
                    }
                    .frame(width: 40)
                    .padding(.vertical, 10)
                }
                .padding(.trailing, 8)

                // Bottom centre: tab that opens the adjustments panel
                VStack {
                    Spacer()
                    if showControls {
                        controlsPanelStudio(maxHeight: vf.size.height - 70)
                            .transition(.move(edge: .bottom).combined(with: .opacity))
                    }
                    Button { withAnimation(.spring(duration: 0.3)) { showControls.toggle() } } label: {
                        Image(systemName: showControls ? "chevron.down" : "chevron.up")
                            .font(.system(size: 22, weight: .bold))
                            .frame(width: 110, height: 28)
                            .background(UnevenRoundedRectangle(topLeadingRadius: 14, topTrailingRadius: 14)
                                .fill(Color.black.opacity(0.55)))
                    }
                }
            }
            .clipShape(RoundedRectangle(cornerRadius: portrait ? 24 : 20, style: .continuous))
            .padding(portrait ? 7 : 4)
            .background(RoundedRectangle(cornerRadius: portrait ? 30 : 24, style: .continuous).fill(Studio.rim))
            .overlay(RoundedRectangle(cornerRadius: portrait ? 30 : 24, style: .continuous)
                .strokeBorder(Color.white.opacity(0.08), lineWidth: 1))
            .shadow(color: .black.opacity(0.5), radius: 12, y: 6)
        }
    }

    private var trackingWord: String {
        if !link.calibrated { return "NOT CALIBRATED" }
        if link.playing { return "PLAYING MOVE" }
        if link.recording { return "RECORDING" }
        if !tracking { return "PAUSED" }
        return selfie ? "LIVE · SELFIE" : "LIVE"
    }

    private func statusRow(_ icon: String, _ text: String) -> some View {
        HStack(spacing: 8) {
            Image(systemName: icon).font(.system(size: 17, weight: .semibold)).frame(width: 22)
            Text(text).font(Studio.font(portrait ? 20 : 19))
        }
        .shadow(color: .black.opacity(0.8), radius: 3)
    }

    private func circleButton(_ icon: String, size: CGFloat = 40, tint: Color = .white,
                              action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Image(systemName: icon)
                .font(.system(size: size * 0.45, weight: .semibold))
                .foregroundStyle(tint)
                .frame(width: size, height: size)
                .background(Circle().fill(Color.black.opacity(0.45)))
                .overlay(Circle().strokeBorder(Color.white.opacity(0.12), lineWidth: 1))
        }
        .buttonStyle(PressScale())
    }

    private func controlsPanelStudio(maxHeight: CGFloat) -> some View {
        ScrollView(showsIndicators: true) { controlsContent }
            .scrollBounceBehavior(.basedOnSize)
            .frame(width: min(340, 320))
            .frame(maxHeight: max(140, maxHeight))
            .fixedSize(horizontal: false, vertical: true)
            .background(RoundedRectangle(cornerRadius: 16).fill(Studio.tile.opacity(0.94)))
            .overlay(RoundedRectangle(cornerRadius: 16).strokeBorder(Studio.tileBorder, lineWidth: 1))
            .tint(Studio.accent)
            .padding(.bottom, 4)
    }

    // MARK: Tile row

    @ViewBuilder private var studioTileButtons: some View {
                        tile("camera.fill", burst > 1 ? "Photo ×\(burst)" : "Take Photo", hot: true) { shoot() }
                            .id("first")
                        tile("timer", timerSeconds == 0 ? "Timer Off" : "Timed (\(timerSeconds)s)", on: timerSeconds > 0) { cycleTimer() }
                        tile("person.fill.viewfinder", "Bring to Me", on: !link.calibrated) { bringToMe() }
                        tile("arrow.up.and.down.circle", "Zero Height") { zeroHeight() }
                        tile("scope", "Calibrate", on: !link.calibrated) { calibrate() }
                        tile("square.stack.3d.up", burst == 1 ? "Single" : "Burst ×\(burst)", on: burst > 1) {
                            burst = burst == 1 ? 3 : burst == 3 ? 5 : 1
                        }
                        tile("arrow.triangle.2.circlepath.camera", "Selfie", on: selfie) { toggleSelfie() }
                        // Shows what tapping switches TO, not the current mode.
                        tile(portrait ? "rectangle.landscape.rotate" : "rectangle.portrait.rotate",
                             portrait ? "Landscape" : "Portrait") { togglePortrait() }
                        tile(link.recording ? "stop.fill" : "record.circle", link.recording ? "Stop" : "Record Move",
                             on: link.recording) { link.rec(link.recording ? "stop" : "start") }
                        tile(link.playing ? "stop.fill" : "play.fill",
                             link.clipSeconds > 0 ? String(format: "Replay %.0fs", link.clipSeconds) : "Replay",
                             on: link.playing) { link.rec(link.playing ? "stop_play" : "play") }
                            .opacity(link.clipSeconds == 0 && !link.playing ? 0.45 : 1)
                        tile(tracking ? "location.fill" : "location.slash", tracking ? "Tracking" : "Paused", on: !tracking) {
                            tracking.toggle()
                            link.setTracking(tracking)
                        }
                        tile("slider.horizontal.3", "Adjust", on: showControls) {
                            withAnimation(.spring(duration: 0.3)) { showControls.toggle() }
                        }
                        lastPhotoTile
                        tile("visionpro", "VR Mode") { vrMode = true }
                            .id("last")
    }

    private var studioTiles: some View {
        ScrollViewReader { proxy in
            if portrait {
                HStack(spacing: 6) {
                    ScrollView(.horizontal, showsIndicators: false) {
                        // Padding gives the borders and the press animation room,
                        // so the scroll view doesn't shave the tops off.
                        HStack(spacing: 8) { studioTileButtons }.padding(.vertical, 4).padding(.horizontal, 2)
                    }
                    .scrollBounceBehavior(.basedOnSize)
                    Button { withAnimation { proxy.scrollTo("last", anchor: .trailing) } } label: {
                        Image(systemName: "chevron.right").font(.system(size: 26, weight: .bold)).frame(width: 22)
                    }
                }
            } else {
                ScrollView(.vertical, showsIndicators: false) {
                    VStack(spacing: 6) { studioTileButtons }.padding(.vertical, 4).padding(.horizontal, 3)
                }
                .scrollBounceBehavior(.basedOnSize)
            }
        }
    }

    private func tile(_ icon: String, _ title: String, on: Bool = false, hot: Bool = false,
                      action: @escaping () -> Void) -> some View {
        Button(action: action) {
            VStack(spacing: 4) {
                Image(systemName: icon).font(.system(size: portrait ? 26 : 20, weight: .semibold))
                    .frame(height: portrait ? 30 : 22)
                Text(title).font(Studio.font(portrait ? 15 : 13)).lineLimit(1).minimumScaleFactor(0.6)
            }
            .foregroundStyle(on ? Studio.accent : .white)
            .modifier(TileSize(portrait: portrait))
            .background(RoundedRectangle(cornerRadius: 12, style: .continuous).fill(hot ? Studio.tileHot : Studio.tile))
            .overlay(RoundedRectangle(cornerRadius: 12, style: .continuous)
                .strokeBorder(on ? Studio.accent.opacity(0.8) : Studio.tileBorder, lineWidth: on ? 2 : 1.5))
        }
        .buttonStyle(PressScale())
    }

    private var lastPhotoTile: some View {
        Button { if link.lastPhoto != nil { showPhoto = true } } label: {
            ZStack(alignment: .bottom) {
                if let img = link.lastPhoto {
                    Image(uiImage: img).resizable().scaledToFill()
                } else {
                    Studio.tile
                    Image(systemName: "photo").font(.system(size: 24, weight: .semibold)).padding(.bottom, 26)
                }
                Text("Last Photo").font(Studio.font(14)).padding(.vertical, 3).frame(maxWidth: .infinity)
                    .background(Color.black.opacity(0.5))
            }
            .modifier(TileSize(portrait: portrait))
            .clipShape(RoundedRectangle(cornerRadius: 12, style: .continuous))
            .overlay(RoundedRectangle(cornerRadius: 12, style: .continuous).strokeBorder(Studio.tileBorder, lineWidth: 1.5))
        }
        .buttonStyle(PressScale())
    }
}

/// Vertical zoom slider with + at the top (closer) and − at the bottom.
struct VerticalZoom: View {
    @Binding var value: Double
    let range: ClosedRange<Double>
    let onChange: (Double) -> Void

    var body: some View {
        VStack(spacing: 6) {
            step("plus", +10)
            GeometryReader { geo in
                let h = geo.size.height
                let t = (value - range.lowerBound) / (range.upperBound - range.lowerBound)
                ZStack {
                    Capsule().fill(Color.white.opacity(0.18)).frame(width: 4)
                    RoundedRectangle(cornerRadius: 4).fill(.white)
                        .frame(width: 18, height: 28)
                        .shadow(color: .black.opacity(0.5), radius: 3)
                        .position(x: geo.size.width / 2, y: h - CGFloat(t) * h)
                }
                .frame(maxWidth: .infinity)
                .contentShape(Rectangle())
                .gesture(DragGesture(minimumDistance: 0).onChanged { g in
                    let f = 1 - min(1, max(0, g.location.y / max(h, 1)))
                    set(range.lowerBound + f * (range.upperBound - range.lowerBound))
                })
            }
            step("minus", -10)
        }
    }

    private func step(_ icon: String, _ delta: Double) -> some View {
        Button { set(value + delta) } label: {
            Image(systemName: icon).font(.system(size: 16, weight: .bold))
                .frame(width: 34, height: 34)
                .background(Circle().fill(Color.black.opacity(0.45)))
        }
    }

    private func set(_ v: Double) {
        let c = min(range.upperBound, max(range.lowerBound, v))
        guard c != value else { return }
        value = c
        onChange(c)
    }
}

/// Purple night-sky gradient with a sprinkle of stars.
struct StudioBackground: View {
    var body: some View {
        ZStack {
            LinearGradient(colors: [Studio.bgTop, Studio.bgBottom], startPoint: .top, endPoint: .bottom)
            Canvas { ctx, size in
                var rng = SeededRandom(seed: 42)
                for _ in 0..<90 {
                    let x = rng.next() * size.width, y = rng.next() * size.height
                    let r = 0.6 + rng.next() * 1.4
                    ctx.fill(Path(ellipseIn: CGRect(x: x, y: y, width: r, height: r)),
                             with: .color(.white.opacity(0.15 + rng.next() * 0.35)))
                }
            }
        }
    }
}

/// Tiny deterministic random numbers so the stars don't jump around on redraw.
struct SeededRandom {
    private var state: UInt64
    init(seed: UInt64) { state = seed }
    mutating func next() -> CGFloat {
        state = state &* 6364136223846793005 &+ 1442695040888963407
        return CGFloat(Double(state >> 11) / Double(1 << 53))
    }
}

/// Tiles are wide-and-tall in the bottom row (portrait) and short in the side
/// column (landscape).
struct TileSize: ViewModifier {
    let portrait: Bool
    func body(content: Content) -> some View {
        if portrait {
            content.frame(width: 92).frame(maxHeight: .infinity)
        } else {
            content.frame(width: 84, height: 58)
        }
    }
}
