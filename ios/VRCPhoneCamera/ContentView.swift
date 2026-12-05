import SwiftUI

struct ContentView: View {
    @StateObject private var link = HelperLink()
    @State private var tracker: PoseTracker?
    @AppStorage("pcHost") private var pcHost = ""
    @AppStorage("streamPath") private var streamPath = "vrc"
    @State private var zoom = 45.0
    @State private var tracking = true
    @State private var showSettings = false

    private var streamURL: URL? {
        pcHost.isEmpty ? nil : URL(string: "http://\(pcHost):8889/\(streamPath)?controls=false&muted=true&autoplay=true&playsinline=true")
    }

    var body: some View {
        ZStack {
            Color.black.ignoresSafeArea()
            StreamView(url: streamURL).ignoresSafeArea()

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
                    Button { link.capture() } label: {
                        Circle().fill(.white).frame(width: 64, height: 64)
                            .overlay(Circle().stroke(.black.opacity(0.3), lineWidth: 3).padding(4))
                    }
                    Slider(value: $zoom, in: 20...150) { _ in link.setZoom(zoom) }
                        .frame(width: 120)
                    Text("Zoom \(Int(zoom))").font(.caption2)
                }
            }
            .padding()
            .foregroundStyle(.white)
        }
        .sheet(isPresented: $showSettings) { settings }
        .onAppear {
            if pcHost.isEmpty { showSettings = true } else { link.connect(to: pcHost) }
            let t = PoseTracker(link: link)
            t.start()
            tracker = t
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
