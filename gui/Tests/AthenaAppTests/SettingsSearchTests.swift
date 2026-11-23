import Foundation
import Testing
@testable import AthenaApp

/// Settings' search: every word typed must begin a word of a setting's name,
/// its keywords or its pane's name. The side lists only panes with a match.
struct SettingsSearchTests {
    static func titles(_ query: String) -> [String] { SettingsIndex.results(query).map(\.title) }

    @Test func nothingTypedShowsEverything() {
        #expect(SettingsIndex.panes("") == SettingsPane.allCases)
        #expect(SettingsIndex.panes("   ") == SettingsPane.allCases)
        #expect(SettingsIndex.results("").count == SettingsIndex.entries.count)
    }

    @Test func wordsFindTheSettingsTheyName() {
        #expect(Self.titles("anth key") == ["Model providers"], "the keys are on the providers")
        #expect(Self.titles("openai") == ["Model providers", "Add a model provider"], "OpenAI is a provider, and what Add takes")
        #expect(Self.titles("python") == ["Python"])
        #expect(Self.titles("PYTHÖN") == ["Python"], "case and accents do not matter")
        #expect(Self.titles("sleep") == ["Keep the Mac awake while a design runs"])
        #expect(Self.titles("kernel") == ["Intuition CAD's CAD"])
        let zoom = Self.titles("zoom")
        #expect(zoom == ["Zoom Out", "Zoom In"], "the board's zoom shortcuts")
        #expect(SettingsIndex.panes("zoom") == [.shortcuts])
    }

    @Test func aWordFoundInTwoPanesListsBoth() {
        #expect(SettingsIndex.panes("awake") == [.general, .shortcuts],
                "the keep-awake switch, and its shortcut")
        #expect(SettingsIndex.panes("restart") == [.general, .shortcuts])
    }

    @Test func aPanesNameFindsAllOfIt() {
        let models = SettingsIndex.results("models")
        #expect(Set(models.map(\.pane)) == [.models])
        #expect(models.count == SettingsIndex.entries.filter { $0.pane == .models }.count)
        #expect(SettingsIndex.results("keyboard").count >= AppCommand.all.count,
                "every command is a row of Keyboard Shortcuts")
    }

    @Test func everyWordHasToMatch() {
        #expect(Self.titles("python zoom").isEmpty)
        #expect(Self.titles("xyzzy").isEmpty)
        #expect(SettingsIndex.panes("xyzzy").isEmpty)
        #expect(Self.titles("pyt") == ["Python"], "a word's beginning is enough")
        #expect(Self.titles("ython").isEmpty, "but not its middle")
    }

    @Test func everyCommandAndEveryPaneCanBeFound() {
        for command in AppCommand.all {
            #expect(SettingsIndex.results(command.title).contains { $0.title == command.title && $0.pane == .shortcuts },
                    "\(command.title) is found by its own name")
        }
        for pane in SettingsPane.allCases {
            #expect(SettingsIndex.entries.contains { $0.pane == pane }, "\(pane) has rows to find")
        }
    }

    /// The rows draw their titles from the index, so what is on screen and
    /// what the search finds cannot drift apart, and every pane is drawn.
    @Test func thePanesDrawTheIndexesTitles() throws {
        let source = try String(contentsOf: ShortcutTests.sources.appendingPathComponent("SettingsView.swift"),
                                encoding: .utf8)
        for name in ["projectFolder", "python", "restart", "keepAwake", "providers", "addProvider", "kernel"] {
            #expect(source.contains("SettingsIndex.\(name).title"), "\(name)'s row is drawn from the index")
            #expect(source.contains(".\(name)]") || source.contains(".\(name),") || source.contains("entry: .\(name)"),
                    "\(name)'s row is hidden by the search")
        }
        for pane in SettingsPane.allCases {
            #expect(source.contains("case .\(pane.rawValue):"), "\(pane) is drawn")
        }
        #expect(source.contains("SettingsSearchField(text: $query)"), "the search is at the top of the side")
        #expect(!source.contains("TabView"), "panes are down the side, not tabs along the top")
        let shortcuts = try String(contentsOf: ShortcutTests.sources.appendingPathComponent("ShortcutSettings.swift"),
                                   encoding: .utf8)
        #expect(shortcuts.contains("SettingsIndex.matches(SettingsIndex.shortcut($0), query)"))
    }

    /// Settings is in the ink colour: no accent anywhere in its sources, no
    /// green status marks, and no pane whose only content is a read-out.
    @Test func settingsHasNoAccentColourAndNoCADPane() throws {
        let dir = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
            .deletingLastPathComponent().deletingLastPathComponent()
            .appendingPathComponent("Sources/AthenaApp")
        for name in ["SettingsView.swift", "ShortcutSettings.swift"] {
            let text = try String(contentsOf: dir.appendingPathComponent(name), encoding: .utf8)
            for accent in ["accentColor", ".green", ".blue", ".searchable", "selection: $pane"] {
                #expect(!text.contains(accent), "\(name) uses \(accent)")
            }
        }
        let view = try String(contentsOf: dir.appendingPathComponent("SettingsView.swift"), encoding: .utf8)
        #expect(view.contains(".tint(.primary)"))
        #expect(SettingsPane.allCases.map(\.rawValue) == ["general", "appearance", "models", "shortcuts"])
        #expect(SettingsIndex.results("kernel").map(\.pane) == [.general], "the CAD status is in General")
    }

    /// No source draws in the system's accent colour: not `Color.accentColor`,
    /// not `NSColor.controlAccentColor`. (The mention blue and the picked
    /// face's blue are fixed colours, and are not the accent.)
    @Test func nothingUsesTheSystemAccentColour() throws {
        let dir = ShortcutTests.sources
        let files = try FileManager.default.contentsOfDirectory(at: dir, includingPropertiesForKeys: nil)
            .filter { $0.pathExtension == "swift" }
        #expect(files.count > 20)
        for file in files {
            let text = try String(contentsOf: file, encoding: .utf8)
            for line in text.components(separatedBy: "\n") where !line.trimmingCharacters(in: .whitespaces).hasPrefix("//") {
                #expect(!line.contains("accentColor") && !line.contains("AccentColor"),
                        "\(file.lastPathComponent) draws in the accent colour: \(line)")
            }
        }
    }
}
