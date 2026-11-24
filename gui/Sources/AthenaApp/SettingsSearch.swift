import Foundation

/// The panes of Settings, listed down its side the way Codex's, Claude Code's
/// and System Settings' are.
enum SettingsPane: String, CaseIterable, Identifiable, Hashable {
    case general, appearance, models, shortcuts

    var id: String { rawValue }

    var title: String {
        switch self {
        case .general: "General"
        case .appearance: "Appearance"
        case .models: "Models"
        case .shortcuts: "Keyboard Shortcuts"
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
    static let providers = SettingsIndex.providers
    static let addProvider = SettingsIndex.addProvider
    static let kernel = SettingsIndex.kernel
    static let updates = SettingsIndex.updates
    static let theme = SettingsIndex.theme
    static let background = SettingsIndex.background
    static let textColor = SettingsIndex.textColor
    static let bubbleColor = SettingsIndex.bubbleColor
    static let boardDots = SettingsIndex.boardDots
    static let sidebarUnderWindow = SettingsIndex.sidebarUnderWindow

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
    static let providers = SettingsEntry(pane: .models, title: "Model providers",
                                         keywords: ["provider", "llm", "model", "key", "api", "token", "secret", "credentials",
                                                    "anthropic", "claude", "openai", "gpt", "ollama", "local", "openrouter",
                                                    "gemini", "google", "haiku", "sonnet", "opus"])
    static let addProvider = SettingsEntry(pane: .models, title: "Add a model provider",
                                           keywords: ["new", "custom", "server", "address", "url", "base", "openai",
                                                      "compatible", "lm studio", "vllm", "gateway", "endpoint"])
    static let kernel = SettingsEntry(pane: .general, title: "CAD kernel",
                                      keywords: ["kernel", "freecad", "installed", "backend", "build", "cad"])

    static let updates = SettingsEntry(pane: .general, title: "Software updates",
                                       keywords: ["update", "upgrade", "version", "release", "download", "automatic", "check"])

    static let theme = SettingsEntry(pane: .appearance, title: "Theme",
                                     keywords: ["light", "dark", "system", "mode", "appearance", "night", "day", "automatic"])
    static let background = SettingsEntry(pane: .appearance, title: "Background colour",
                                          keywords: ["color", "window", "chat", "main", "app", "custom"])
    static let textColor = SettingsEntry(pane: .appearance, title: "Text colour",
                                         keywords: ["color", "font", "foreground", "custom"])
    static let bubbleColor = SettingsEntry(pane: .appearance, title: "Message bubble colour",
                                           keywords: ["color", "messages", "chat", "bubbles", "custom"])

    static let boardDots = SettingsEntry(pane: .appearance, title: "Dots on the board",
                                         keywords: ["grid", "canvas", "sketch", "background", "dotted", "hide", "show"])

    static let sidebarUnderWindow = SettingsEntry(pane: .appearance, title: "Sidebar under the window",
                                                  keywords: ["layer", "panel", "inset", "window", "frame", "margin", "border",
                                                             "rounded", "corners", "flush", "style", "layout"])

    /// One entry per command in the shortcut registry, found by its name, its
    /// menu section and its key as drawn.
    static func shortcut(_ command: AppCommand) -> SettingsEntry {
        SettingsEntry(pane: .shortcuts, title: command.title,
                      keywords: ["shortcut", "key", "keyboard", command.section]
                          + (command.defaultCombo.map { [$0.display] } ?? []))
    }

    static var entries: [SettingsEntry] {
        [projectFolder, python, restart, keepAwake, providers, addProvider, kernel, updates,
         theme, background, textColor, bubbleColor, sidebarUnderWindow, boardDots]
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
