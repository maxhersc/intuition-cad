import Foundation
import Testing
@testable import AthenaApp

/// Settings > Models and the message box's menu over the pipeline's provider
/// list (`ProviderSettings.swift`, `ComposerControls.swift`, PROVIDERS.md).
@MainActor
struct ProviderSettingsTests {
    static func provider(active: String = "anthropic", model: String = "claude-sonnet-5-5") -> [String: Any] {
        ["name": active, "host": active == "anthropic" ? "Anthropic" : "OpenAI", "short": "x", "model": model,
         "key_ok": true, "effort": active == "anthropic" ? "medium" : "", "pinned": false,
         "efforts": [["effort": "low", "model": "claude-haiku-5-5"],
                     ["effort": "medium", "model": "claude-sonnet-5-5"],
                     ["effort": "high", "model": "claude-opus-5-5"]],
         "active": ["provider": active, "model": model],
         "providers": [
            ["id": "anthropic", "name": "Anthropic", "kind": "anthropic", "base_url": "", "builtin": true,
             "needs_key": true, "key": "env", "ready": true,
             "models": [["id": "claude-haiku-5-5", "effort": "low"], ["id": "claude-sonnet-5-5", "effort": "medium"],
                        ["id": "claude-opus-5-5", "effort": "high"]]],
            ["id": "openai", "name": "OpenAI", "kind": "openai", "base_url": "https://api.openai.com/v1",
             "builtin": false, "needs_key": true, "key": "set", "ready": true,
             "models": [["id": "model-a"], ["id": "model-b"]],
             "available": ["model-a", "model-b", "model-c"]],
            ["id": "openrouter", "name": "OpenRouter", "kind": "openai", "base_url": "https://openrouter.ai/api/v1",
             "builtin": false, "needs_key": true, "key": "none", "ready": false, "models": []],
            ["id": "ollama", "name": "Ollama", "kind": "openai", "base_url": "http://localhost:11434/v1",
             "builtin": false, "needs_key": false, "key": "not_needed", "ready": false, "models": []],
         ]]
    }

    @Test func theListComesFromThePipelineWithoutAnyKey() {
        let model = AppModel(live: false)
        model.apply(["kind": "provider", "provider": Self.provider()])
        #expect(model.providerList.map(\.id) == ["anthropic", "openai", "openrouter", "ollama"])
        #expect(model.providerList[1].baseURL == "https://api.openai.com/v1")
        #expect(model.providerList[1].keyDetail == "A key is saved.")
        #expect(model.providerList[2].keyDetail.hasPrefix("No key yet"))
        #expect(!model.providerList[2].hasKey)
        #expect(model.providerList[3].hasKey, "a host that needs none is not missing one")
        #expect(model.activeProviderID == "anthropic")
    }

    @Test func theChecklistIsWhatTheHostOffersWithTheTickedOnesMarked() {
        let model = AppModel(live: false)
        model.apply(["kind": "provider", "provider": Self.provider()])
        let openai = model.providerList[1]
        #expect(openai.available == ["model-a", "model-b", "model-c"])
        #expect(openai.choices == ["model-a", "model-b", "model-c"])
        #expect(openai.isChosen("model-a") && !openai.isChosen("model-c"))
        #expect(model.providerList[0].available.isEmpty, "Claude's levels are not ticked")
        var typed = openai
        typed.models.append(ProviderModel(id: "typed-by-hand", effort: nil))
        #expect(typed.choices.last == "typed-by-hand", "a ticked model the host does not list can still be unticked")
    }

    @Test func tickingAModelGivesTheWholeChoice() {
        let model = AppModel(live: false)
        model.apply(["kind": "provider", "provider": Self.provider()])
        let openai = model.providerList[1]
        #expect(openai.choice(toggling: "model-c", on: true) == ["model-a", "model-b", "model-c"])
        #expect(openai.choice(toggling: "model-a", on: false) == ["model-b"])
        #expect(openai.choice(toggling: "model-a", on: true) == ["model-b", "model-a"], "never twice")
    }

    @Test func theMenuHasASectionForEveryProviderThatIsReady() {
        let model = AppModel(live: false)
        model.apply(["kind": "provider", "provider": Self.provider()])
        #expect(model.modelSections.map(\.name) == ["Anthropic", "OpenAI"],
                "OpenRouter has no key and Ollama no models: neither is offered")
        #expect(model.modelSections[0].choices.map(\.title) == ["Haiku 5.5", "Sonnet 5.5", "Opus 5.5"])
        #expect(model.modelSections[0].choices[0].detail == "Fastest and cheapest")
        #expect(model.modelSections[1].choices.map(\.title) == ["model-a", "model-b"], "another provider's ids as it lists them")
        #expect(model.canChooseModel)
    }

    @Test func theChosenModelIsMarkedAndTheLabelNamesIt() {
        let model = AppModel(live: false)
        model.apply(["kind": "provider", "provider": Self.provider(active: "openai", model: "model-b")])
        #expect(model.selectedModelID == "openai\u{1F}model-b")
        #expect(model.modelSections[1].choices.contains { $0.id == model.selectedModelID })
        #expect(model.providerLevelTitle == "model-b", "an id that is not Claude's is shown as it is")
        #expect(model.providerHost == "OpenAI")
        let claude = AppModel(live: false)
        claude.apply(["kind": "provider", "provider": Self.provider()])
        #expect(claude.selectedModelID == "anthropic\u{1F}claude-sonnet-5-5")
        #expect(claude.providerLevelTitle == "Sonnet 5.5")
    }

    @Test func aPipelineThatHasNoListStillOffersClaudesLevels() {
        let model = AppModel(live: false)
        model.apply(["kind": "provider", "provider": ComposerControlsTests.provider])
        #expect(model.providerList.isEmpty)
        #expect(model.modelSections.map(\.name) == ["Anthropic"])
        #expect(model.modelSections[0].choices.map(\.effort) == ["low", "medium", "high"])
        #expect(model.canChooseModel)
    }

    @Test func aPinnedModelHidesTheMenuWhateverTheList() {
        let model = AppModel(live: false)
        model.apply(["kind": "provider", "provider": Self.provider().merging(["pinned": true]) { $1 }])
        #expect(!model.canChooseModel)
    }

    @Test func theKeyStateAndTheAnswersCome_from_theProviderEvents() {
        let model = AppModel(live: false)
        model.apply(["kind": "provider", "provider": Self.provider().merging(["key_ok": false]) { $1 }])
        #expect(!model.keyOK, "the first-launch screen waits on this")
        model.apply(["kind": "provider", "provider": Self.provider()])
        #expect(model.keyOK)
        model.apply(["kind": "provider_result", "ok": false, "message": "OpenAI rejected the key (HTTP 401).", "id": "openai"])
        #expect(model.providerResult == ProviderResult(ok: false, message: "OpenAI rejected the key (HTTP 401).", id: "openai"))
        #expect(model.saveAPIKey("   ") == "Nothing to save.")
    }

    @Test func theMenuAndTheSettingsPaneDrawTheMarkAndTheCards() throws {
        let sources = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
            .deletingLastPathComponent().deletingLastPathComponent().appendingPathComponent("Sources/AthenaApp")
        let menu = try String(contentsOf: sources.appendingPathComponent("ComposerControls.swift"), encoding: .utf8)
        #expect(menu.contains("ForEach(model.modelSections)"), "a section per provider")
        #expect(menu.contains("ProviderBrand.mark(forHost: choice.providerName)"), "each row carries its maker's mark")
        let settings = try String(contentsOf: sources.appendingPathComponent("SettingsView.swift"), encoding: .utf8)
        #expect(settings.contains("ProviderCard(provider: provider)") && settings.contains("AddProviderCard("),
                "the pane is the providers and a way to add one")
        #expect(!settings.contains("Reads renders"), "nothing else is on the pane")
    }
}
