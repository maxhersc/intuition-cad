import Foundation
import SwiftUI
import Observation

// MARK: - Where the part is shown
//
// The chat is the main view; the part is the second one, and there is ONE of
// it. It is hidden, beside the chat (trailing, its left edge dragged to
// resize), filling the main window with the chat out of the way until it is
// left (Esc, or the same command again), or in a window of its own. Moving it
// to its own window takes it out of the main window; closing that window puts
// it back BESIDE the chat, so closing the window never loses sight of the part.
//
// Remembered per app, not per design: it is how the person likes to work, and
// switching designs keeps it where it is. Full is the one place a launch does
// not reopen: the app opens on the chat, with the part where full was entered from.

enum DesignPlacement: String, CaseIterable, Codable {
    case hidden, side, full, window

    var title: String {
        switch self {
        case .hidden: "Hidden"
        case .side: "Beside the Chat"
        case .full: "Fill the Window"
        case .window: "In Its Own Window"
        }
    }

    var symbol: String {
        switch self {
        case .hidden: "eye.slash"
        case .side: "sidebar.trailing"
        case .full: "rectangle.inset.filled"
        case .window: "macwindow.on.rectangle"
        }
    }

    var command: AppCommand.ID {
        switch self {
        case .hidden: .designHidden
        case .side: .designSide
        case .full: .designFull
        case .window: .designWindow
        }
    }

    /// Whether the part is in the main window at all.
    var inMainWindow: Bool { self == .side || self == .full }
}

/// The placement as a value, every move a pure function of it. `previous` is
/// where to go back to from full or from the own window: never `.full` or
/// `.window` itself.
struct PlacementState: Equatable {
    var placement: DesignPlacement = .side
    var previous: DesignPlacement = .side

    /// The narrowest the part is drawn beside the chat, and the narrowest the
    /// chat is left beside it.
    static let minWidth: Double = 300
    static let maxWidth: Double = 1000
    static let chatMinWidth: Double = 460
    static let defaultWidth: Double = 440
    /// How far the panel stands in from the window's edges: not at all, now
    /// that it is a line and not a floating card. Kept, at zero, so the
    /// width arithmetic below says what it counts.
    static let inset: Double = 0

    /// A width for the side panel that fits: between the minimum and the
    /// maximum, and leaving the chat its own minimum in an area *window* wide.
    /// The grip and the inset on the panel's far side are counted: leaving
    /// them out let a panel dragged wide run past the window's edge.
    static func clamp(_ width: Double, window: Double? = nil) -> Double {
        var upper = maxWidth
        if let window { upper = min(upper, window - chatMinWidth - 2 * inset) }
        upper = max(upper, minWidth)
        guard width.isFinite else { return defaultWidth }
        return min(max(width, minWidth), upper)
    }

    /// The width the panel is DRAWN at in an area *window* wide: the stored
    /// width, clamped, and never more than the area has. In an area too
    /// narrow for both the chat's minimum and the panel's, the two share it,
    /// so nothing is pushed out of the window (the sidebar included).
    static func drawnWidth(_ width: Double, window: Double) -> Double {
        let room = window - 2 * inset
        if room - chatMinWidth >= minWidth { return clamp(width, window: window) }
        return max(0, min(clamp(width), room / 2))
    }

    /// How the panel moves between placements: a spring with no bounce, long
    /// enough to see the panel grow to the left over the chat and come back.
    static let animation = Animation.spring(duration: 0.42, bounce: 0)

    /// The chat's width in an area *window* wide with the panel *panel* wide
    /// beside it. While the part fills the window the chat keeps the width
    /// it had in the placement full was entered from, under the panel, so it
    /// does not reflow while the panel grows over it.
    static func chatWidth(placement: DesignPlacement, previous: DesignPlacement,
                          panel: Double, window: Double) -> Double {
        let beside = window - panel - 2 * inset
        switch placement {
        case .side: return beside
        case .full: return previous == .side ? beside : window
        case .hidden, .window: return window
        }
    }

    /// Go to *target*. Asking for the placement already in use goes back:
    /// full and the own window return to where they came from, side hides.
    mutating func choose(_ target: DesignPlacement) {
        if target == placement {
            switch target {
            case .hidden: placement = .side
            case .side: placement = .hidden
            case .full, .window: placement = previous
            }
            return
        }
        if placement == .hidden || placement == .side { previous = placement }
        // From full to the own window and back: the way back is still to
        // where full was entered from.
        placement = target
    }

    /// The toolbar's one button, as Codex's and Claude Code's panel toggles
    /// work: show the part beside the chat, or put it away. From full it puts
    /// the part away and the chat comes back; its own window is left open
    /// (the button brings that window forward instead).
    mutating func toggle() {
        switch placement {
        case .hidden: placement = .side
        case .side, .full: placement = .hidden
        case .window: break
        }
    }

    /// Esc: out of full, back to where it was. Nothing anywhere else.
    mutating func escape() -> Bool {
        guard placement == .full else { return false }
        placement = previous
        return true
    }

    /// The own window was closed (by its close button or ⌘W): the part goes
    /// back beside the chat.
    mutating func windowClosed() {
        guard placement == .window else { return }
        placement = .side
    }

    /// The own window appeared, however it was opened (the menu, or the system
    /// restoring it). It IS the one instance now, so the main window lets go.
    mutating func windowOpened() {
        guard placement != .window else { return }
        if placement == .hidden || placement == .side { previous = placement }
        placement = .window
    }

    /// "Part updated" in the chat was clicked: make sure the part is in sight.
    mutating func reveal() {
        if placement == .hidden { placement = .side }
    }

    /// Back into the main window from the own one: beside the chat, or full
    /// if that is where it came from... which `previous` never is, so: beside.
    mutating func returnToMainWindow() {
        guard placement == .window else { return }
        placement = .side
    }
}

/// The placement and the side panel's width, kept in UserDefaults.
@Observable
final class DesignPlacementStore {
    static let placementKey = "designView.placement"
    static let previousKey = "designView.previous"
    static let widthKey = "designView.width"

    private(set) var state: PlacementState {
        didSet { save() }
    }
    /// The side panel's width, already clamped.
    private(set) var width: Double

    @ObservationIgnored private let defaults: UserDefaults?

    init(defaults: UserDefaults? = .standard) {
        self.defaults = defaults
        var state = PlacementState()
        if let raw = defaults?.string(forKey: Self.placementKey), let p = DesignPlacement(rawValue: raw) {
            state.placement = p
        }
        if let raw = defaults?.string(forKey: Self.previousKey), let p = DesignPlacement(rawValue: raw),
           p == .hidden || p == .side {
            state.previous = p
        }
        // The chat is the main view: a launch never opens on the part filling
        // the window with the chat out of sight, but where full was entered from.
        if state.placement == .full { state.placement = state.previous }
        self.state = state
        let stored = defaults?.object(forKey: Self.widthKey) as? Double
        width = PlacementState.clamp(stored ?? PlacementState.defaultWidth)
    }

    var placement: DesignPlacement { state.placement }

    func choose(_ target: DesignPlacement) { state.choose(target) }
    func toggle() { state.toggle() }
    @discardableResult func escape() -> Bool { state.escape() }
    func windowClosed() { state.windowClosed() }
    func windowOpened() { state.windowOpened() }
    func reveal() { state.reveal() }
    func returnToMainWindow() { state.returnToMainWindow() }

    /// The side panel was dragged to *width* in a window *window* wide.
    func setWidth(_ width: Double, window: Double? = nil) {
        let clamped = PlacementState.clamp(width, window: window)
        guard abs(clamped - self.width) >= 0.5 else { return }
        self.width = clamped
        defaults?.set(clamped, forKey: Self.widthKey)
    }

    private func save() {
        defaults?.set(state.placement.rawValue, forKey: Self.placementKey)
        defaults?.set(state.previous.rawValue, forKey: Self.previousKey)
    }
}
