import AppKit
import Foundation
import SwiftUI
import Testing
@testable import AthenaApp

/// The one registry every key comes from (`Shortcuts.swift`): that every
/// command is in it and nowhere else, the keys it starts with, recording a
/// new one, refusing a key that is taken or the system's, putting keys back,
/// and keeping the user's keys across launches.
@MainActor
struct ShortcutTests {
    static func suite() -> UserDefaults {
        let name = "athena-shortcut-tests-\(UUID().uuidString)"
        let defaults = UserDefaults(suiteName: name)!
        defaults.removePersistentDomain(forName: name)
        return defaults
    }

    static var sources: URL {
        URL(fileURLWithPath: #filePath).deletingLastPathComponent()
            .deletingLastPathComponent().deletingLastPathComponent().appendingPathComponent("Sources/AthenaApp")
    }

    static func sourceFiles() throws -> [(name: String, text: String)] {
        try FileManager.default.contentsOfDirectory(atPath: sources.path)
            .filter { $0.hasSuffix(".swift") }.sorted()
            .map { ($0, try String(contentsOf: sources.appendingPathComponent($0), encoding: .utf8)) }
    }

    // MARK: Every command, once

    @Test func everyCommandHasOneRowUnderAHeading() {
        let ids = AppCommand.all.map(\.id)
        #expect(Set(ids).count == ids.count, "no command listed twice")
        #expect(AppCommand.all.count >= 30)
        let listed = AppCommand.sections.flatMap { s in AppCommand.all.filter { $0.section == s } }
        #expect(listed.map(\.id) == ids, "Settings lists every command, in the registry's order")
        for command in AppCommand.all {
            #expect(AppCommand.ID(rawValue: command.id.rawValue) == command.id,
                    "\(command.id.rawValue) survives being stored")
            #expect(!command.title.isEmpty)
        }
        #expect(AppCommand.sections == ["File", "View", "Design", "Go", "Window", "Help", "Message Box", "Board"])
    }

    /// The part's toggle and Commit are commands with keys of their own, shown in
    /// their buttons' tooltips and changeable like the rest.
    @Test func thePartToggleAndCommitHaveKeys() throws {
        #expect(AppCommand.find(.togglePart).defaultCombo != nil)
        #expect(AppCommand.find(.commit).defaultCombo != nil)
        let store = ShortcutStore(defaults: nil)
        #expect(store.conflict(for: AppCommand.find(.togglePart).defaultCombo!, assigningTo: .commit)?.id == .togglePart)
        let view = try Self.sourceFiles().first { $0.name == "DesignView.swift" }!.text
        #expect(view.contains("model.shortcuts.hint(.togglePart)"))
        let project = try Self.sourceFiles().first { $0.name == "ProjectView.swift" }!.text
        #expect(project.contains("model.shortcuts.hint(.commit)") && project.contains("model.commitRequest"))
    }

    /// Every menu, button and toolbar key is read from the registry: no
    /// `.keyboardShortcut("x")` literal anywhere else. The exceptions are the
    /// system's own: Esc and Return in sheets, ⌘, for Settings, and ⌘Z / ⇧⌘Z on the board and
    /// the mark-up canvas.
    @Test func noCommandHardcodesItsKey() throws {
        var found: [String] = []
        for (name, text) in try Self.sourceFiles() {
            for line in text.components(separatedBy: "\n") where line.contains(".keyboardShortcut(") {
                let trimmed = line.trimmingCharacters(in: .whitespaces)
                if trimmed.hasPrefix("//") { continue }
                let allowed = trimmed.contains(".keyboardShortcut(.cancelAction)")
                    || trimmed.contains(".keyboardShortcut(.defaultAction)")
                    || trimmed.contains(".keyboardShortcut(\",\")")     // ⌘, is the Mac's own, and reserved
                    || trimmed.contains(".keyboardShortcut(\"z\", modifiers: .command)")
                    || trimmed.contains(".keyboardShortcut(\"z\", modifiers: [.command, .shift])")
                    || (name == "Shortcuts.swift" && trimmed.contains("keyboardShortcut(store.shortcut(id))"))
                if !allowed { found.append("\(name): \(trimmed)") }
            }
        }
        #expect(found.isEmpty, "keys outside the registry: \(found)")
    }

    /// The other half: every registered command is actually wired to a menu
    /// or a button somewhere, so no row in Settings records a key that does nothing.
    @Test func everyRegisteredCommandIsWired() throws {
        let all = try Self.sourceFiles().filter { $0.name != "Shortcuts.swift" }.map(\.text).joined()
        for command in AppCommand.all {
            let wired: Bool
            switch command.id {
            case .export: wired = all.contains(".shortcut(.export(format), in: keys)")
            case .goTo: wired = all.contains(".shortcut(.goTo(index + 1), in: keys)")
            case .designHidden, .designSide, .designFull, .designWindow:
                wired = all.contains(".shortcut(placement.command, in: keys)")
            default: wired = all.contains(".shortcut(.\(command.id.rawValue), in:")
            }
            #expect(wired, "\(command.title) has no menu item or button reading its key")
        }
    }

    // MARK: The keys it starts with

    @Test func theDefaultKeysAreTheOnesTheAppAlwaysHad() {
        let keys = ShortcutStore(defaults: nil)
        #expect(keys.combo(.newDesign)?.display == "⌘N")
        #expect(keys.combo(.toggleSidebar)?.display == "⌘B")
        #expect(keys.combo(.openBoard)?.display == "⇧⌘B")
        #expect(keys.combo(.attach)?.display == "⇧⌘A")
        #expect(keys.combo(.pause)?.display == "⌥⌘P")
        #expect(keys.combo(.stop)?.display == "⌘.")
        #expect(keys.combo(.pipelineLog)?.display == "⌥⌘L")
        #expect(keys.combo(.send)?.display == "⌘↩")
        #expect(keys.combo(.goTo(3))?.display == "⌘3")
        #expect(keys.combo(.boardFit)?.display == "⌘0")
        #expect(keys.combo(.designSide)?.display == "⌥⌘1")
        #expect(keys.combo(.designFull)?.display == "⌥⌘2")
        #expect(keys.combo(.designWindow)?.display == "⌥⌘3")
        #expect(keys.combo(.designHidden)?.display == "⌥⌘0")
        #expect(keys.combo(.demo) == nil, "a command can start with no key and still have a row")
        #expect(keys.shortcut(.newDesign) == KeyboardShortcut("n"))
        #expect(keys.shortcut(.send) == KeyboardShortcut(.return, modifiers: .command))
        #expect(keys.hint(.stop) == " (⌘.)" && keys.hint(.demo) == "")
    }

    @Test func noTwoDefaultsCollideAndNoneIsTheSystems() {
        let keys = ShortcutStore(defaults: nil)
        for command in AppCommand.all {
            guard let combo = command.defaultCombo else { continue }
            #expect(ReservedShortcuts.combos[combo] == nil, "\(command.title) starts on a system key")
            #expect(keys.conflict(for: combo, assigningTo: command.id) == nil,
                    "\(command.title)'s default collides")
            #expect(combo.shortcut != nil, "\(command.title)'s key can be given to SwiftUI")
        }
    }

    // MARK: Recording

    @Test func aRecordedKeyReplacesTheDefault() {
        let keys = ShortcutStore(defaults: nil)
        let combo = KeyCombo("k", [.command, .shift])
        #expect(keys.set(combo, for: .openBoard) == nil)
        #expect(keys.combo(.openBoard) == combo)
        #expect(keys.shortcut(.openBoard) == KeyboardShortcut("k", modifiers: [.command, .shift]))
        #expect(keys.isChanged(.openBoard))
        #expect(keys.set(nil, for: .openBoard) == nil, "Delete leaves it with no key")
        #expect(keys.combo(.openBoard) == nil && keys.shortcut(.openBoard) == nil)
        // The old key is free for another command now.
        #expect(keys.set(KeyCombo("b", [.command, .shift]), for: .demo) == nil)
    }

    @Test func aKeyAnotherCommandHasIsRefusedAndNothingChanges() {
        let keys = ShortcutStore(defaults: nil)
        let refusal = keys.set(KeyCombo("b"), for: .openBoard)
        #expect(refusal == .taken(by: "Show or Hide Sidebar"))
        #expect(keys.combo(.openBoard)?.display == "⇧⌘B", "unchanged")
        #expect(ShortcutStore.message(refusal!, KeyCombo("b")).contains("already Show or Hide Sidebar"))
        // A menu key works in every window: it collides with the board's.
        #expect(keys.set(KeyCombo("0"), for: .designHidden) == .taken(by: "Show the Whole Board"))
        // The board's keys and the message box's never meet: both may have one.
        #expect(keys.set(KeyCombo("0"), for: .send) == nil)
        #expect(keys.combo(.send) == KeyCombo("0") && keys.combo(.boardFit) == KeyCombo("0"))
    }

    @Test func theSystemsKeysAreRefused() {
        let keys = ShortcutStore(defaults: nil)
        #expect(keys.set(KeyCombo("q"), for: .demo) == .reserved("Quit"))
        #expect(keys.set(KeyCombo("c"), for: .demo) == .reserved("Copy"))
        #expect(keys.set(KeyCombo("4", [.command, .shift]), for: .demo) == .reserved("screenshots"))
        #expect(keys.set(KeyCombo(","), for: .demo) == .reserved("Settings"))
        #expect(keys.combo(.demo) == nil)
        #expect(ShortcutStore.message(.reserved("Quit"), KeyCombo("q")).contains("⌘Q is macOS's Quit"))
    }

    @Test func aKeyWithoutCommandOrControlIsRefusedExceptAFunctionKey() {
        let keys = ShortcutStore(defaults: nil)
        #expect(keys.set(KeyCombo("k", []), for: .demo) == .needsModifier)
        #expect(keys.set(KeyCombo("k", [.option, .shift]), for: .demo) == .needsModifier)
        #expect(keys.set(KeyCombo("f5", []), for: .demo) == nil)
        #expect(keys.combo(.demo)?.display == "F5")
        #expect(keys.set(KeyCombo("k", [.control]), for: .welcome) == nil)
    }

    // MARK: Putting keys back

    @Test func resetOneAndResetAll() {
        let keys = ShortcutStore(defaults: nil)
        keys.set(KeyCombo("j"), for: .newDesign)
        keys.set(KeyCombo("k"), for: .stop)
        #expect(keys.reset(.newDesign) == nil)
        #expect(keys.combo(.newDesign)?.display == "⌘N" && !keys.isChanged(.newDesign))
        #expect(keys.isChanged(.stop))
        keys.resetAll()
        #expect(keys.combo(.stop)?.display == "⌘.")
        #expect(AppCommand.all.allSatisfy { !keys.isChanged($0.id) })
    }

    @Test func resettingToAKeyAnotherCommandTookIsRefused() {
        let keys = ShortcutStore(defaults: nil)
        keys.set(nil, for: .openBoard)                      // frees ⇧⌘B
        #expect(keys.set(KeyCombo("b", [.command, .shift]), for: .demo) == nil)
        #expect(keys.reset(.openBoard) == .taken(by: "Run a Demo Design"))
        #expect(keys.combo(.openBoard) == nil, "unchanged")
    }

    @Test func setToTheDefaultStoresNothing() {
        let defaults = Self.suite()
        let keys = ShortcutStore(defaults: defaults)
        keys.set(KeyCombo("j"), for: .newDesign)
        keys.set(KeyCombo("n"), for: .newDesign)
        #expect(!keys.isChanged(.newDesign))
        #expect(defaults.dictionary(forKey: ShortcutStore.defaultsKey) == nil)
    }

    // MARK: Kept across launches

    @Test func theUsersKeysSurviveARelaunch() {
        let defaults = Self.suite()
        let first = ShortcutStore(defaults: defaults)
        first.set(KeyCombo("k", [.command, .control]), for: .openBoard)
        first.set(nil, for: .stop)
        first.set(KeyCombo("e", [.command, .option]), for: .export(.stl))
        first.set(KeyCombo("y", [.command, .option]), for: .goTo(2))
        let stored = defaults.dictionary(forKey: ShortcutStore.defaultsKey) as? [String: String]
        #expect(stored?["openBoard"] == "control+command+k")
        #expect(stored?["stop"] == "", "no key is stored as no key, not as the default")
        #expect(stored?["export.stl"] == "option+command+e")

        let second = ShortcutStore(defaults: defaults)
        #expect(second.combo(.openBoard)?.display == "⌃⌘K")
        #expect(second.combo(.stop) == nil)
        #expect(second.combo(.export(.stl))?.display == "⌥⌘E")
        #expect(second.combo(.goTo(2))?.display == "⌥⌘Y")
        #expect(second.combo(.newDesign)?.display == "⌘N")

        second.resetAll()
        #expect(defaults.dictionary(forKey: ShortcutStore.defaultsKey) == nil)
        #expect(ShortcutStore(defaults: defaults).combo(.stop)?.display == "⌘.")
    }

    @Test func aStoredEntryForACommandThatNoLongerExistsIsIgnored() {
        let defaults = Self.suite()
        defaults.set(["gone": "command+k", "stop": "nonsense+k", "demo": "command+j"],
                     forKey: ShortcutStore.defaultsKey)
        let keys = ShortcutStore(defaults: defaults)
        #expect(keys.combo(.stop)?.display == "⌘.", "an unreadable key leaves the default")
        #expect(keys.combo(.demo)?.display == "⌘J")
    }

    // MARK: The keys themselves

    @Test func aKeyPressBecomesACombination() {
        let b = KeyCombo(keyCode: 11, characters: "b", flags: [.command, .shift])
        #expect(b == KeyCombo("b", [.command, .shift]))
        #expect(b?.display == "⇧⌘B")
        // The key, not what shift makes of it.
        #expect(KeyCombo(keyCode: 18, characters: "1", flags: [.command, .shift])?.key == "1")
        #expect(KeyCombo(keyCode: 36, characters: "\r", flags: .command)?.display == "⌘↩")
        #expect(KeyCombo(keyCode: 96, characters: nil, flags: [])?.display == "F5")
        #expect(KeyCombo(keyCode: 56, characters: "", flags: .shift) == nil, "a modifier alone")
        #expect(KeyCombo("x", [.command, .shift, .option, .control]).display == "⌃⌥⇧⌘X")
        #expect(KeyCombo(stored: "shift+command+b") == KeyCombo("b", [.command, .shift]))
        #expect(KeyCombo(stored: "hyper+b") == nil)
        #expect(KeyCombo("f5", []).shortcut != nil)
    }
}
