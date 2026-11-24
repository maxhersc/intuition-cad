import Combine
import Foundation
import SwiftUI
import Sparkle

/// Automatic updates, by Sparkle (https://sparkle-project.org, MIT).
///
/// A build updates itself only when its Info.plist names where to look
/// (`SUFeedURL`) and the key an update must be signed with (`SUPublicEDKey`).
/// `gui/build-app.sh --release` writes both from `gui/update.conf`; a
/// development build and a release with nothing configured carry neither, so
/// Sparkle is never started and nothing is looked up. That is the state until
/// the update address and key are set (gui/RELEASE.md, "Updates").
///
/// Sparkle does the rest: it checks about once a day, shows its own window
/// when there is something new, downloads the disk image, verifies the key's
/// signature on it, replaces the app and relaunches it. An update it installs
/// is not quarantined, so macOS does not ask again.
final class UpdaterModel: ObservableObject {
    static let shared = UpdaterModel()

    /// Nil when this build has no feed or no key.
    private let controller: SPUStandardUpdaterController?

    @Published private(set) var canCheck = false
    @Published var automatic: Bool {
        didSet { controller?.updater.automaticallyChecksForUpdates = automatic }
    }

    var isConfigured: Bool { controller != nil }

    init(bundle: Bundle = .main) {
        let feed = bundle.object(forInfoDictionaryKey: "SUFeedURL") as? String ?? ""
        let key = bundle.object(forInfoDictionaryKey: "SUPublicEDKey") as? String ?? ""
        guard !feed.isEmpty, !key.isEmpty else {
            controller = nil
            automatic = false
            return
        }
        let controller = SPUStandardUpdaterController(startingUpdater: true,
                                                      updaterDelegate: nil,
                                                      userDriverDelegate: nil)
        self.controller = controller
        automatic = controller.updater.automaticallyChecksForUpdates
        controller.updater.publisher(for: \.canCheckForUpdates).assign(to: &$canCheck)
    }

    func checkNow() {
        controller?.checkForUpdates(nil)
    }

    /// "0.2 (2)": the version a person sees and the build number Sparkle compares.
    static var versionText: String {
        let short = Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "?"
        let build = Bundle.main.object(forInfoDictionaryKey: "CFBundleVersion") as? String ?? "?"
        return "\(short) (\(build))"
    }
}

/// "Check for Updates…" under the app's About item. Disabled while a check is
/// running, and in a build with no update feed.
struct CheckForUpdatesButton: View {
    @ObservedObject private var updater = UpdaterModel.shared

    var body: some View {
        Button("Check for Updates…") { updater.checkNow() }
            .disabled(!updater.canCheck)
    }
}
