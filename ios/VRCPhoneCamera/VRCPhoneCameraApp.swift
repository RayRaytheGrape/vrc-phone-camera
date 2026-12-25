import SwiftUI
import UIKit

@main
struct VRCPhoneCameraApp: App {
    @UIApplicationDelegateAdaptor(AppDelegate.self) private var appDelegate

    var body: some Scene {
        WindowGroup {
            ContentView()
                .statusBarHidden()
                .persistentSystemOverlays(.hidden)
        }
    }
}

/// The app holds one orientation at a time (chosen with the rotate button), so
/// tilting the phone mid-shot never flips the layout.
final class AppDelegate: NSObject, UIApplicationDelegate {
    static var mask: UIInterfaceOrientationMask = .landscapeRight

    func application(_ application: UIApplication,
                     supportedInterfaceOrientationsFor window: UIWindow?) -> UIInterfaceOrientationMask {
        Self.mask
    }
}

enum Orientation {
    @MainActor
    static func set(portrait: Bool) {
        AppDelegate.mask = portrait ? .portrait : .landscapeRight
        guard let scene = UIApplication.shared.connectedScenes.first as? UIWindowScene else { return }
        scene.windows.first?.rootViewController?.setNeedsUpdateOfSupportedInterfaceOrientations()
        scene.requestGeometryUpdate(.iOS(interfaceOrientations: AppDelegate.mask)) { _ in }
    }
}
