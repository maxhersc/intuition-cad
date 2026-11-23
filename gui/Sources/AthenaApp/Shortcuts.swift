import AppKit
import Observation
import SwiftUI

// MARK: - Keyboard shortcuts, in one registry
//
// Every command the app has a key for is listed here ONCE, with the key it
// starts with. The menus, the message box and the board read their key from
// `ShortcutStore`, never from a literal of their own, so a command gets a row
// in Settings > Shortcuts by being added to `AppCommand.all`, and the user's
// own key reaches the menu the moment it is recorded. `ShortcutTests` scans the
// sources for a `.keyboardShortcut("…")` literal to keep it that way.
//
// Not listed: Esc and Return in sheets (`.cancelAction`, `.defaultAction`, the
// system's own meaning for those keys), and Undo/Redo on the board and the
// mark-up canvas (⌘Z, ⇧⌘Z: the keys every Mac text field shares).

/// A key and the modifiers held with it. `key` is one lower-case character, or
/// the name of a key that has none (`return`, `escape`, `delete`, `tab`,
/// `space`, `up`, `down`, `left`, `right`, `f1`…`f12`).
struct KeyCombo: Codable, Hashable {
    enum Modifier: String, Codable, CaseIterable, Comparable {
        // In the order the Mac draws them: ⌃⌥⇧⌘.
        case control, option, shift, command

        var symbol: String {
            switch self {
            case .control: "⌃"
            case .option: "⌥"
            case .shift: "⇧"
            case .command: "⌘"
            }
        }

        static func < (a: Modifier, b: Modifier) -> Bool {
            allCases.firstIndex(of: a)! < allCases.firstIndex(of: b)!
        }
    }

    var key: String
    var modifiers: Set<Modifier>

    init(_ key: String, _ modifiers: Set<Modifier> = [.command]) {
        self.key = key.count == 1 ? key.lowercased() : key
        self.modifiers = modifiers
    }

    static let named: [String: String] = [
        "return": "↩", "escape": "⎋", "delete": "⌫", "tab": "⇥", "space": "Space",
        "up": "↑", "down": "↓", "left": "←", "right": "→",
    ]

    /// "⇧⌘B", as menus draw it.
    var display: String {
        let mods = modifiers.sorted().map(\.symbol).joined()
        let shown = Self.named[key] ?? (key.hasPrefix("f") && key.count > 1 ? key.uppercased() : key.uppercased())
        return mods + shown
    }

    /// The same combination as SwiftUI takes it.
    var shortcut: KeyboardShortcut? {
        let equivalent: KeyEquivalent
        switch key {
        case "return": equivalent = .return
        case "escape": equivalent = .escape
        case "delete": equivalent = .delete
        case "tab": equivalent = .tab
        case "space": equivalent = .space
        case "up": equivalent = .upArrow
        case "down": equivalent = .downArrow
        case "left": equivalent = .leftArrow
        case "right": equivalent = .rightArrow
        default:
            if key.count == 1, let c = key.first {
                equivalent = KeyEquivalent(c)
            } else if let n = Int(key.dropFirst()), key.hasPrefix("f"), (1...12).contains(n),
                      let scalar = UnicodeScalar(NSF1FunctionKey + n - 1) {
                equivalent = KeyEquivalent(Character(scalar))
            } else {
                return nil
            }
        }
        var mods: EventModifiers = []
        if modifiers.contains(.command) { mods.insert(.command) }
        if modifiers.contains(.shift) { mods.insert(.shift) }
        if modifiers.contains(.option) { mods.insert(.option) }
        if modifiers.contains(.control) { mods.insert(.control) }
        return KeyboardShortcut(equivalent, modifiers: mods)
    }

    /// Stored as text: "shift+command+b".
    var stored: String { (modifiers.sorted().map(\.rawValue) + [key]).joined(separator: "+") }

    init?(stored: String) {
        let parts = stored.split(separator: "+", omittingEmptySubsequences: false).map(String.init)
        guard let key = parts.last, !key.isEmpty else { return nil }
        var mods: Set<Modifier> = []
        for part in parts.dropLast() {
            guard let m = Modifier(rawValue: part) else { return nil }
            mods.insert(m)
        }
        self.init(key, mods)
    }

    static let functionKeyCodes: [UInt16: Int] = [
        122: 1, 120: 2, 99: 3, 118: 4, 96: 5, 97: 6, 98: 7, 100: 8, 101: 9, 109: 10, 103: 11, 111: 12,
    ]

    /// What a key press was, or nil for a press that cannot be a shortcut (a
    /// modifier alone, a dead key).
    init?(keyCode: UInt16, characters: String?, flags: NSEvent.ModifierFlags) {
        var mods: Set<Modifier> = []
        if flags.contains(.command) { mods.insert(.command) }
        if flags.contains(.shift) { mods.insert(.shift) }
        if flags.contains(.option) { mods.insert(.option) }
        if flags.contains(.control) { mods.insert(.control) }
        let special: [UInt16: String] = [36: "return", 76: "return", 53: "escape", 51: "delete",
                                         48: "tab", 49: "space", 126: "up", 125: "down",
                                         123: "left", 124: "right"]
        if let name = special[keyCode] {
            self.init(name, mods)
        } else if let n = Self.functionKeyCodes[keyCode] {
            self.init("f\(n)", mods)
        } else if let c = characters?.lowercased(), c.count == 1, let s = c.unicodeScalars.first,
                  !CharacterSet.controlCharacters.contains(s) {
            self.init(c, mods)
        } else {
            return nil
        }
    }

    init?(event: NSEvent) {
        // The key itself, not what shift or option turn it into ("1", not "!").
        let base = event.characters(byApplyingModifiers: []) ?? event.charactersIgnoringModifiers
        self.init(keyCode: event.keyCode, characters: base, flags: event.modifierFlags)
    }
}

/// Where a command's key works, which decides what it can collide with. A
/// menu command's key works in every window, so it collides with everything;
/// the message box's and the board's work only where they are.
enum ShortcutScope: String {
    case menu, composer, board
}

/// One command a key can be bound to.
struct AppCommand: Identifiable, Hashable {
    enum ID: Hashable, RawRepresentable {
        case newDesign, newFolder, attach, removePhoto, openBoard, showRunFolder, commit, export(ExportFormat)
        case toggleSidebar, project
        case togglePart, designHidden, designSide, designFull, designWindow
        case markUp, commentOnPart, resetPartView
        case pause, stop, keepAwake, demo
        case goTo(Int)
        case pipelineLog, restartPipeline, welcome
        case send
        case boardZoomOut, boardFit, boardZoomIn, boardNewTab

        var rawValue: String {
            switch self {
            case .export(let format): "export.\(format.rawValue)"
            case .goTo(let n): "go.\(n)"
            default: String(describing: self)
            }
        }

        init?(rawValue: String) {
            if rawValue.hasPrefix("export."), let f = ExportFormat(rawValue: String(rawValue.dropFirst(7))) {
                self = .export(f)
                return
            }
            if rawValue.hasPrefix("go."), let n = Int(rawValue.dropFirst(3)) {
                self = .goTo(n)
                return
            }
            guard let found = AppCommand.all.first(where: { $0.id.rawValue == rawValue }) else { return nil }
            self = found.id
        }
    }

    let id: ID
    let title: String
    /// The heading it is listed under in Settings: the menu it lives in.
    let section: String
    let scope: ShortcutScope
    let defaultCombo: KeyCombo?

    init(_ id: ID, _ title: String, _ section: String, _ scope: ShortcutScope = .menu,
         _ combo: KeyCombo? = nil) {
        self.id = id
        self.title = title
        self.section = section
        self.scope = scope
        self.defaultCombo = combo
    }

    /// Every command, in the order Settings lists them.
    static let all: [AppCommand] = {
        var list: [AppCommand] = [
            AppCommand(.newDesign, "New Design", "File", .menu, KeyCombo("n")),
            AppCommand(.newFolder, "New Folder…", "File", .menu, KeyCombo("n", [.command, .shift])),
            AppCommand(.attach, "Attach a Photo or File…", "File", .menu, KeyCombo("a", [.command, .shift])),
            AppCommand(.removePhoto, "Remove Reference Photo", "File"),
            AppCommand(.openBoard, "Open Board", "File", .menu, KeyCombo("b", [.command, .shift])),
            AppCommand(.showRunFolder, "Show Run Folder in Finder", "File"),
            AppCommand(.commit, "Show Git Status", "File", .menu, KeyCombo("c", [.command, .option])),
        ]
        list += ExportFormat.allCases.map { AppCommand(.export($0), "Export \($0.title)", "File") }
        list += [
            AppCommand(.toggleSidebar, "Show or Hide Sidebar", "View", .menu, KeyCombo("b")),
            AppCommand(.project, "Git", "View", .menu, KeyCombo("l", [.command, .shift])),
            AppCommand(.togglePart, "Show or Hide the Part", "View", .menu, KeyCombo("b", [.command, .option])),
            AppCommand(.designHidden, "Hide the Part", "View", .menu, KeyCombo("0", [.command, .option])),
            AppCommand(.designSide, "Part Beside the Chat", "View", .menu, KeyCombo("1", [.command, .option])),
            AppCommand(.designFull, "Part Fills the Window", "View", .menu, KeyCombo("2", [.command, .option])),
            AppCommand(.designWindow, "Part in Its Own Window", "View", .menu, KeyCombo("3", [.command, .option])),
            AppCommand(.markUp, "Draw on the Part", "View", .menu, KeyCombo("m", [.command, .shift])),
            AppCommand(.commentOnPart, "Comment on the Part", "View", .menu, KeyCombo("k", [.command, .option])),
            AppCommand(.resetPartView, "Reset the Part's View", "View", .menu, KeyCombo("r", [.command, .option])),
            AppCommand(.pause, "Pause or Resume", "Design", .menu, KeyCombo("p", [.command, .option])),
            AppCommand(.stop, "Stop", "Design", .menu, KeyCombo(".")),
            AppCommand(.keepAwake, "Keep Mac Awake During Runs", "Design"),
            AppCommand(.demo, "Run a Demo Design", "Design"),
        ]
        list += (1...9).map { AppCommand(.goTo($0), "Design \($0) in the Sidebar", "Go", .menu, KeyCombo("\($0)")) }
        list += [
            AppCommand(.pipelineLog, "Pipeline Log", "Window", .menu, KeyCombo("l", [.command, .option])),
            AppCommand(.restartPipeline, "Restart Pipeline", "Window"),
            AppCommand(.welcome, "Welcome to Intuition CAD", "Help"),
            AppCommand(.send, "Send the Message", "Message Box", .composer, KeyCombo("return")),
            AppCommand(.boardZoomOut, "Zoom Out", "Board", .board, KeyCombo("-")),
            AppCommand(.boardFit, "Show the Whole Board", "Board", .board, KeyCombo("0")),
            AppCommand(.boardZoomIn, "Zoom In", "Board", .board, KeyCombo("=")),
            AppCommand(.boardNewTab, "New Board", "Board", .board, KeyCombo("t")),
        ]
        return list
    }()

    static func find(_ id: ID) -> AppCommand {
        all.first { $0.id == id }!
    }

    /// The headings, in order.
    static var sections: [String] {
        var seen: [String] = []
        for command in all where !seen.contains(command.section) { seen.append(command.section) }
        return seen
    }
}

/// Keys macOS or every Mac app already means something by. Refused, so a
/// recorded key can never take over Quit or Copy.
enum ReservedShortcuts {
    static let combos: [KeyCombo: String] = {
        var out: [KeyCombo: String] = [
            KeyCombo("q"): "Quit", KeyCombo("w"): "Close Window", KeyCombo("h"): "Hide Intuition CAD",
            KeyCombo("h", [.command, .option]): "Hide Others", KeyCombo("m"): "Minimise",
            KeyCombo(","): "Settings", KeyCombo("tab"): "the app switcher",
            KeyCombo("space"): "Spotlight", KeyCombo("space", [.control]): "the input source switcher",
            KeyCombo("`"): "Cycle Windows", KeyCombo("escape", [.command, .option]): "Force Quit",
            KeyCombo("q", [.command, .control]): "Lock Screen",
            KeyCombo("f", [.command, .control]): "Enter Full Screen",
            KeyCombo("/", [.command, .shift]): "Help",
            KeyCombo("c"): "Copy", KeyCombo("v"): "Paste", KeyCombo("x"): "Cut",
            KeyCombo("a"): "Select All", KeyCombo("z"): "Undo", KeyCombo("z", [.command, .shift]): "Redo",
        ]
        for n in 3...5 { out[KeyCombo("\(n)", [.command, .shift])] = "screenshots" }
        return out
    }()
}

/// The keys in use: each command's default unless the user recorded another,
/// or none. Only the user's changes are stored (`shortcuts` in UserDefaults,
/// command id to "shift+command+b", or "" for none), so a new default reaches
/// everyone who never changed that command.
@Observable
final class ShortcutStore {
    static let defaultsKey = "shortcuts"

    /// The user's own choices, by command. `.some(nil)` is "no key".
    private(set) var overrides: [AppCommand.ID: KeyCombo?] = [:]
    @ObservationIgnored private let defaults: UserDefaults?

    init(defaults: UserDefaults? = .standard) {
        self.defaults = defaults
        guard let stored = defaults?.dictionary(forKey: Self.defaultsKey) as? [String: String] else { return }
        for (raw, value) in stored {
            guard let id = AppCommand.ID(rawValue: raw) else { continue }
            overrides[id] = value.isEmpty ? .some(nil) : KeyCombo(stored: value).map { .some($0) }
        }
    }

    /// The key a command answers to now, or nil.
    func combo(_ id: AppCommand.ID) -> KeyCombo? {
        if let chosen = overrides[id] { return chosen }
        return AppCommand.find(id).defaultCombo
    }

    /// The key as SwiftUI takes it; nil makes `.keyboardShortcut` a no-op.
    func shortcut(_ id: AppCommand.ID) -> KeyboardShortcut? { combo(id)?.shortcut }

    /// " (⇧⌘B)" for a tooltip, or "" when the command has no key.
    func hint(_ id: AppCommand.ID) -> String { combo(id).map { " (\($0.display))" } ?? "" }

    func isChanged(_ id: AppCommand.ID) -> Bool { overrides[id] != nil }

    /// The command that *combo* would collide with if *id* took it: one whose
    /// key works in the same place. Menu keys work everywhere.
    func conflict(for combo: KeyCombo, assigningTo id: AppCommand.ID) -> AppCommand? {
        let scope = AppCommand.find(id).scope
        return AppCommand.all.first { other in
            other.id != id && self.combo(other.id) == combo
                && (other.scope == .menu || scope == .menu || other.scope == scope)
        }
    }

    enum Refusal: Equatable {
        case reserved(String)
        case taken(by: String)
        case needsModifier
    }

    /// Why *combo* cannot be bound to *id*, or nil when it can.
    func refusal(for combo: KeyCombo, assigningTo id: AppCommand.ID) -> Refusal? {
        if let system = ReservedShortcuts.combos[combo] { return .reserved(system) }
        // A bare letter would be typed into the message box instead.
        let bareFunctionKey = combo.key.hasPrefix("f") && combo.key.count > 1
        if !combo.modifiers.contains(.command) && !combo.modifiers.contains(.control) && !bareFunctionKey {
            return .needsModifier
        }
        if let other = conflict(for: combo, assigningTo: id) { return .taken(by: other.title) }
        return nil
    }

    static func message(_ refusal: Refusal, _ combo: KeyCombo) -> String {
        switch refusal {
        case .reserved(let what): "\(combo.display) is macOS's \(what), so it stays that."
        case .taken(let title): "\(combo.display) is already \(title). Change that one first."
        case .needsModifier: "A shortcut needs ⌘ or ⌃, or it would be typed into the message box."
        }
    }

    /// Bind *combo* (nil: no key) to *id*. Returns the refusal and changes
    /// nothing when it cannot be bound.
    @discardableResult
    func set(_ combo: KeyCombo?, for id: AppCommand.ID) -> Refusal? {
        if let combo, let refusal = refusal(for: combo, assigningTo: id) { return refusal }
        if combo == AppCommand.find(id).defaultCombo {
            overrides[id] = nil
        } else {
            overrides[id] = .some(combo)
        }
        save()
        return nil
    }

    /// Put one command back to its own key. Refused when another command has
    /// since taken that key; returns what it collides with.
    @discardableResult
    func reset(_ id: AppCommand.ID) -> Refusal? {
        if let original = AppCommand.find(id).defaultCombo,
           let other = conflict(for: original, assigningTo: id) {
            return .taken(by: other.title)
        }
        overrides[id] = nil
        save()
        return nil
    }

    func resetAll() {
        overrides = [:]
        save()
    }

    private func save() {
        guard let defaults else { return }
        if overrides.isEmpty {
            defaults.removeObject(forKey: Self.defaultsKey)
            return
        }
        var out: [String: String] = [:]
        for (id, combo) in overrides { out[id.rawValue] = combo?.stored ?? "" }
        defaults.set(out, forKey: Self.defaultsKey)
    }
}

extension View {
    /// The registry's key for *id*, or none.
    func shortcut(_ id: AppCommand.ID, in store: ShortcutStore) -> some View {
        keyboardShortcut(store.shortcut(id))
    }
}
