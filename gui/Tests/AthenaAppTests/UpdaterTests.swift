import Foundation
import Testing
@testable import AthenaApp

/// Automatic updates stay off until a build names a feed and a key, so a
/// development build and an unconfigured release never look anything up.
struct UpdaterTests {
    @Test func aBuildWithNoFeedOrKeyDoesNotUpdateItself() {
        // The test bundle's Info.plist has neither SUFeedURL nor SUPublicEDKey.
        let updater = UpdaterModel(bundle: Bundle(for: BundleToken.self))
        #expect(!updater.isConfigured)
        #expect(!updater.canCheck)
        #expect(!updater.automatic)
    }

    @Test func theSettingsSearchFindsTheUpdatesRow() {
        #expect(SettingsIndex.results("update").map(\.title) == ["Software updates"])
        #expect(SettingsIndex.results("upgrade").map(\.title) == ["Software updates"])
        #expect(SettingsIndex.panes("update") == [.general])
    }

    @Test func theVersionIsShownWithItsBuildNumber() {
        #expect(UpdaterModel.versionText.contains("("))
    }

    private final class BundleToken {}
}
