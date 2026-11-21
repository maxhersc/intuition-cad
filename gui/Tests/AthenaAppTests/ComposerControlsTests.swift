import AppKit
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

    @Test func eachLevelNamesItsMaker() {
        let model = AppModel(live: false)
        model.apply(["kind": "provider", "provider": Self.provider])
        #expect(model.providerLevels.allSatisfy { $0.host == "Anthropic" }, "from the provider's host")
        var mixed = Self.provider
        mixed["efforts"] = [["effort": "low", "model": "gpt-x", "host": "OpenAI"],
                            ["effort": "high", "model": "claude-opus-5-5"]]
        model.apply(["kind": "provider", "provider": mixed])
        #expect(model.providerLevels.map(\.host) == ["OpenAI", "Anthropic"],
                "a level's own host wins; one without falls back to the provider's")
    }

    @Test func aMarkIsFoundByTheHostsNameAndAHostWithoutOneGetsAMonogram() throws {
        #expect(ProviderBrand.key("OpenAI") == "openai")
        #expect(ProviderBrand.key(" Open-Router ") == "openrouter")
        #expect(ProviderBrand.key("") == "")

        let folder = FileManager.default.temporaryDirectory
            .appendingPathComponent("athena-logos-\(UUID().uuidString)")
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: folder) }
        #expect(ProviderBrand.logo(forHost: "Anthropic", in: folder) == nil, "no file, no logo")

        // A real PNG standing in for a vendor's file: 28 x 14 px, so the
        // longer side is what is fitted to the switcher's size.
        let bitmap = try #require(NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: 28, pixelsHigh: 14,
                                                   bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true,
                                                   isPlanar: false, colorSpaceName: .deviceRGB,
                                                   bytesPerRow: 0, bitsPerPixel: 0))
        let png = try #require(bitmap.representation(using: .png, properties: [:]))
        try png.write(to: folder.appendingPathComponent("anthropic.png"))
        let logo = try #require(ProviderBrand.logo(forHost: "Anthropic", in: folder))
        #expect(logo.isTemplate, "drawn in the menu's colour, light or dark")
        #expect(logo.size.width == ProviderBrand.size && logo.size.height == ProviderBrand.size / 2,
                "fitted by its longer side, proportions kept")

        let stand = ProviderBrand.mark(forHost: "Ollama", in: folder)
        #expect(stand.isTemplate && stand.size == NSSize(width: ProviderBrand.size, height: ProviderBrand.size),
                "a host with no file gets the monogram")
        #expect(ProviderBrand.monogram("").size.width == ProviderBrand.size, "a nameless host still draws")
    }

    /// The alpha of the pixel at the top left corner of *image*.
    private func cornerAlpha(_ image: NSImage) -> CGFloat? {
        guard let tiff = image.tiffRepresentation, let rep = NSBitmapImageRep(data: tiff) else { return nil }
        return rep.colorAt(x: 0, y: 0)?.alphaComponent
    }

    @Test func aMarkNeverHasABackground() throws {
        #expect(cornerAlpha(ProviderBrand.monogram("Ollama")) == 0, "the monogram is a letter, not a tile")
        #expect(ProviderBrand.mark(forHost: "").size == NSSize(width: ProviderBrand.size, height: ProviderBrand.size),
                "a host with no name is a blank of the same size, not a stray letter")
        #expect(cornerAlpha(ProviderBrand.mark(forHost: "")) == 0)

        // The Anthropic file the app ships, read from the source folder.
        let folder = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
            .deletingLastPathComponent().deletingLastPathComponent()
            .appendingPathComponent("Resources/Logos")
        let logo = try #require(ProviderBrand.logo(forHost: "Anthropic", in: folder),
                                "gui/Resources/Logos/anthropic.svg is not there or does not load")
        #expect(logo.isTemplate)
        #expect(cornerAlpha(logo) == 0, "no square or tile behind the mark")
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
