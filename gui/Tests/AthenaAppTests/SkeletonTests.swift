import SwiftUI
import Testing
@testable import AthenaApp

/// Nothing in the app waits behind a spinner: what is still arriving is a
/// skeleton the size of what will come (`Skeleton.swift`).
@MainActor
struct SkeletonTests {
    @Test func noSpinnerIsDrawnAnywhere() throws {
        for (name, text) in try ShortcutTests.sourceFiles() where name != "Skeleton.swift" {
            #expect(!text.contains("ProgressView("), "\(name) draws no ProgressView")
            #expect(!text.contains("RunSpinner") && !text.contains("MiniSpinner"), "\(name) names no spinner")
        }
    }

    @Test func theSkeletonsDraw() throws {
        let model = AppModel(live: false)
        for dark in [false, true] {
            let column = VStack(alignment: .leading, spacing: 24) {
                SkeletonRows(count: 3)
                SkeletonLines(count: 4)
                HStack(spacing: 16) {
                    SkeletonPill()
                    SkeletonDisc()
                    RunLoader(activity: .building)
                    Skeleton(radius: 8).frame(width: 90, height: 60)
                }
            }
            .padding(24)
            .frame(width: 420, alignment: .leading)
            _ = try #require(DesignWindowRenderTests.render(model, as: "skeleton\(dark ? "-dark" : "")", dark: dark,
                                                            size: CGSize(width: 420, height: 360),
                                                            root: AnyView(column)))
        }
    }
}
