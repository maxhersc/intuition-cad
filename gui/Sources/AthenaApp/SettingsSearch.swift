import Foundation

/// The panes of Settings, listed down its side the way Codex's, Claude Code's
/// and System Settings' are.
enum SettingsPane: String, CaseIterable, Identifiable, Hashable {
    case general, models, cad, shortcuts

    var id: String { rawValue }

    var title: String {
        switch self {
        case .general: "General"
        case .models: "Models"
        case .cad: "CAD"
        case .shortcuts: "Keyboard Shortcuts"
        }
    }

    var symbol: String {
        switch self {
        case .general: "gearshape"
        case .models: "sparkles"
        case .cad: "cube"
        case .shortcuts: "keyboard"
        }
    }
}

/// One setting, as the search finds it: the pane it is in, the words on its
/// row, and other words a person might type for it. The panes draw their rows
/// from these titles, so a row and what finds it cannot drift apart.
struct SettingsEntry: Identifiable, Hashable {
    static let projectFolder = SettingsIndex.projectFolder
    static let python = SettingsIndex.python
    static let restart = SettingsIndex.restart
    static let keepAwake = SettingsIndex.keepAwake
    static let modelsInUse = SettingsIndex.modelsInUse
    static let apiKey = SettingsIndex.apiKey
    static let kernel = SettingsIndex.kernel
    static let fusion = SettingsIndex.fusion

    let pane: SettingsPane
    let title: String
    var keywords: [String] = []

    var id: String { pane.rawValue + "/" + title }
}

/// Every setting the search can find, and the matching.
///
/// A query matches an entry when EVERY word of it begins a word of the entry's
/// title, its keywords or its pane's name, ignoring case and accents: "nvid
/// key" finds the API key, "awake" the keep-awake switch, "zoom" the board's
/// three zoom shortcuts. No model, no fuzzy guessing.
enum SettingsIndex {
    static let projectFolder = SettingsEntry(pane: .general, title: "Project folder",
                                             keywords: ["directory", "path", "repository", "checkout", "root"])
    static let python = SettingsEntry(pane: .general, title: "Python",
                                      keywords: ["interpreter", "path", "executable"])
    static let restart = SettingsEntry(pane: .general, title: "Restart Pipeline",
                                       keywords: ["reload", "bridge", "defaults"])
    static let keepAwake = SettingsEntry(pane: .general, title: "Keep the Mac awake while a design runs",
                                         keywords: ["sleep", "caffeinate", "lid", "battery"])
    static let modelsInUse = SettingsEntry(pane: .models, title: "Models in use",
                                           keywords: ["provider", "llm", "nvidia", "nemotron", "vision"])
    static let apiKey = SettingsEntry(pane: .models, title: "NVIDIA API key",
                                      keywords: ["token", "nvapi", "secret", "credentials", "env"])
    static let kernel = SettingsEntry(pane: .cad, title: "Athena's CAD",
                                      keywords: ["kernel", "freecad", "installed", "backend", "build"])
    static let fusion = SettingsEntry(pane: .cad, title: "Fusion add-in",
                                      keywords: ["autodesk", "fusion 360", "install", "watching"])

    /// One entry per command in the shortcut registry, found by its name, its
    /// menu section and its key as drawn.
    static func shortcut(_ command: AppCommand) -> SettingsEntry {
        SettingsEntry(pane: .shortcuts, title: command.title,
                      keywords: ["shortcut", "key", "keyboard", command.section]
                          + (command.defaultCombo.map { [$0.display] } ?? []))
    }

    static var entries: [SettingsEntry] {
        [projectFolder, python, restart, keepAwake, modelsInUse, apiKey, kernel, fusion]
            + AppCommand.all.map(shortcut)
    }

    /// The query's words, folded: lower case, no accents, split on anything
    /// that is not a letter, a digit or a key symbol.
    static func words(_ text: String) -> [String] {
        text.folding(options: [.caseInsensitive, .diacriticInsensitive], locale: nil)
            .lowercased()
            .split(whereSeparator: { !($0.isLetter || $0.isNumber || "⌘⌥⌃⇧↩'".contains($0)) })
            .map(String.init)
    }

    static func matches(_ entry: SettingsEntry, _ query: String) -> Bool {
        let wanted = words(query)
        guard !wanted.isEmpty else { return true }
        let have = words(([entry.title, entry.pane.title] + entry.keywords).joined(separator: " "))
        return wanted.allSatisfy { word in have.contains { $0.hasPrefix(word) } }
    }

    /// Whether any of *entries* is found: a section with none is left out
    /// whole, heading and footer too.
    static func any(_ entries: [SettingsEntry], _ query: String) -> Bool {
        entries.contains { matches($0, query) }
    }

    static func results(_ query: String) -> [SettingsEntry] {
        entries.filter { matches($0, query) }
    }

    /// The panes listed down the side: all of them, or while searching only
    /// those with something that matches, in their usual order.
    static func panes(_ query: String) -> [SettingsPane] {
        let found = Set(results(query).map(\.pane))
        return SettingsPane.allCases.filter { found.contains($0) }
    }
}
