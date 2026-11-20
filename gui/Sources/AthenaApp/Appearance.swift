import AppKit
import Observation
import SwiftUI

/// Light, dark, or whatever the Mac is set to.
enum AppearanceMode: String, CaseIterable, Identifiable {
    case system, light, dark

    var id: String { rawValue }

    var title: String {
        switch self {
        case .system: "System"
        case .light: "Light"
        case .dark: "Dark"
        }
    }

    /// What the app's appearance is forced to; nil follows the Mac.
    var nsAppearance: NSAppearance? {
        switch self {
        case .system: nil
        case .light: NSAppearance(named: .aqua)
        case .dark: NSAppearance(named: .darkAqua)
        }
    }
}

/// The colours a person can change. Each is optional: nil keeps the app's own.
enum AppearanceColor: String, CaseIterable, Identifiable {
    case background, text, bubble

    var id: String { rawValue }

    var title: String {
        switch self {
        case .background: "Background"
        case .text: "Text"
        case .bubble: "Message bubbles"
        }
    }

    var detail: String {
        switch self {
        case .background: "The main window: the chat and the pages. The sidebar and cards are shaded from it."
        case .text: "Messages, names and labels."
        case .bubble: "What your own messages sit on."
        }
    }
}

/// The appearance the person chose, kept in UserDefaults and read by `Ground`,
/// the message bubble and the root of every window. It is `@Observable`, so a
/// view that draws from `Ground` while building its body redraws when a colour
/// changes.
@Observable
final class AppearanceStore {
    static let shared = AppearanceStore()

    private let defaults: UserDefaults
    private static let modeKey = "appearance.mode"
    private static func key(_ color: AppearanceColor) -> String { "appearance.color.\(color.rawValue)" }

    var mode: AppearanceMode {
        didSet {
            defaults.set(mode.rawValue, forKey: Self.modeKey)
            apply()
        }
    }

    /// `#RRGGBB` for each colour that has been changed.
    private(set) var colors: [AppearanceColor: String]

    init(defaults: UserDefaults = .standard) {
        self.defaults = defaults
        mode = AppearanceMode(rawValue: defaults.string(forKey: Self.modeKey) ?? "") ?? .system
        var found: [AppearanceColor: String] = [:]
        for color in AppearanceColor.allCases {
            if let hex = defaults.string(forKey: Self.key(color)), Self.parse(hex) != nil { found[color] = hex }
        }
        colors = found
    }

    /// Puts the mode on the whole app: every window, sheet and menu.
    func apply() {
        NSApp?.appearance = mode.nsAppearance
    }

    func color(_ color: AppearanceColor) -> Color? {
        colors[color].flatMap(Self.parse).map { Color(nsColor: $0) }
    }

    func nsColor(_ color: AppearanceColor) -> NSColor? {
        colors[color].flatMap(Self.parse)
    }

    func set(_ color: AppearanceColor, to value: Color) {
        let hex = Self.hex(NSColor(value))
        colors[color] = hex
        defaults.set(hex, forKey: Self.key(color))
    }

    func reset(_ color: AppearanceColor) {
        colors[color] = nil
        defaults.removeObject(forKey: Self.key(color))
    }

    func resetAll() {
        for color in AppearanceColor.allCases { reset(color) }
        mode = .system
    }

    var isDefault: Bool { colors.isEmpty && mode == .system }

    // MARK: - Hex

    static func hex(_ color: NSColor) -> String {
        let c = color.usingColorSpace(.sRGB) ?? color
        func byte(_ x: CGFloat) -> Int { Int((min(max(x, 0), 1) * 255).rounded()) }
        return String(format: "#%02X%02X%02X", byte(c.redComponent), byte(c.greenComponent), byte(c.blueComponent))
    }

    static func parse(_ hex: String) -> NSColor? {
        var s = hex.trimmingCharacters(in: .whitespaces)
        if s.hasPrefix("#") { s.removeFirst() }
        guard s.count == 6, let n = UInt32(s, radix: 16) else { return nil }
        return NSColor(srgbRed: CGFloat((n >> 16) & 255) / 255, green: CGFloat((n >> 8) & 255) / 255,
                       blue: CGFloat(n & 255) / 255, alpha: 1)
    }

    /// Whether a colour reads as dark (its perceived brightness is under half).
    static func isDark(_ color: NSColor) -> Bool {
        let c = color.usingColorSpace(.sRGB) ?? color
        return 0.299 * c.redComponent + 0.587 * c.greenComponent + 0.114 * c.blueComponent < 0.5
    }

    /// *base* moved *fraction* of the way towards *other*.
    static func mix(_ base: NSColor, toward other: NSColor, _ fraction: CGFloat) -> NSColor {
        base.blended(withFraction: fraction, of: other) ?? base
    }
}

extension View {
    /// The chosen mode and text colour, for the root of a window.
    func appearanceApplied() -> some View {
        modifier(AppearanceRoot())
    }
}

private struct AppearanceRoot: ViewModifier {
    func body(content: Content) -> some View {
        let store = AppearanceStore.shared
        let text = store.color(.text)
        content
            .onAppear { store.apply() }
            .foregroundStyle(text.map { AnyShapeStyle($0) } ?? AnyShapeStyle(.primary))
    }
}
