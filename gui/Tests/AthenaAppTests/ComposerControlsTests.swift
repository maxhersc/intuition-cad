import Foundation
import Testing
@testable import AthenaApp

/// The model switcher and the branch row at the message box
/// (`ComposerControls.swift`).
@MainActor
struct ComposerControlsTests {
    static let provider: [String: Any] = [
        "name": "anthropic", "host": "Anthropic", "short": "claude-sonnet-5-5 via Anthropic",
        "model": "claude-sonnet-5-5", "effort": "medium", "pinned": false,
        "efforts": [["effort": "low", "model": "claude-haiku-5-5"],
                    ["effort": "medium", "model": "claude-sonnet-5-5"],
                    ["effort": "high", "model": "claude-opus-5-5"]],
    ]

    @Test func modelIdsAreNamedForAPerson() {
        #expect(ModelLevel.title("claude-opus-5-5") == "Opus 5.5")
        #expect(ModelLevel.title("claude-haiku-5-5") == "Haiku 5.5")
        #expect(ModelLevel.title("claude-sonnet-4") == "Sonnet 4")
        #expect(ModelLevel.title("meta/llama-3.1-70b") == "meta/llama-3.1-70b", "an id it cannot read is shown as it is")
    }

    @Test func theLevelsComeFromThePipelineAndTheOneOnIsShown() {
        let model = AppModel(live: false)
        #expect(!model.canChooseModel, "no switcher before the pipeline has said what it has")
        model.apply(["kind": "provider", "provider": Self.provider])
        #expect(model.providerLevels.map(\.effort) == ["low", "medium", "high"])
        #expect(model.canChooseModel && model.providerLevelTitle == "Sonnet 5.5")
        model.apply(["kind": "provider", "provider": Self.provider.merging(["effort": "high",
                     "model": "claude-opus-5-5"]) { $1 }])
        #expect(model.providerLevelTitle == "Opus 5.5", "the answer to a choice moves the label")
    }

    @Test func aPinnedModelOrAHostWithoutLevelsHasNoSwitcher() {
        let model = AppModel(live: false)
        model.apply(["kind": "provider", "provider": Self.provider.merging(["pinned": true]) { $1 }])
        #expect(!model.canChooseModel, "AI_CAD_MODEL pins it: the box does not pretend otherwise")
        model.apply(["kind": "provider", "provider": ["name": "cloud", "model": "some/model", "host": "NVIDIA"]])
        #expect(!model.canChooseModel)
        #expect(model.providerLevelTitle == "some/model")
    }
}
