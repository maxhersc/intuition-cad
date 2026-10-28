import CoreGraphics
import Foundation

// MARK: - What a pointer does on the board
//
// The board sheet's behaviour as a pure value (CANVAS_BOARD.md section 7: "the
// viewport ... is a small pure struct with unit tests; the gestures on top of
// it I cannot test"). The view only turns pointer events into these calls, so
// the rules that matter are tested without a window: what a press hits, how a
// drag becomes ONE undo step, how connect mode pairs two clicks, when a note
// that was never typed in is taken back.
//
// Points handed in are SCREEN points in the board view (origin top-left); the
// editor maps them through its `viewport`.

struct BoardEditor {
    enum Mode: Equatable { case select, connect }

    enum Selection: Equatable {
        case item(String)
        case link(String)
    }

    /// The square at a selected note's bottom-right corner that resizes it, and
    /// how far (screen points) from the corner a press still takes it.
    static let handleReach = 9.0
    /// A drag shorter than this is a click that wobbled, not a move.
    static let clickSlop = 3.0
    /// Where a note added by the button goes when another is already there.
    static let stagger = 24.0

    var board: Board
    var viewport = BoardViewport()
    private(set) var mode: Mode = .select
    private(set) var selection: Selection?
    /// Connect mode: the first note clicked, waiting for the second.
    private(set) var connectFrom: String?
    /// The note whose words are being typed, and the words so far. Not in the
    /// board until `commitEditing`, so a whole edit is ONE undo step.
    private(set) var editing: String?
    var editText = ""
    /// A note just made and not yet typed in: taken back if it stays blank.
    private var fresh: String?

    private enum Gesture {
        case pan(startOrigin: CGPoint, startScreen: CGPoint)
        case move(id: String, grab: CGSize, moved: Bool)
        case resize(id: String, frame: CGRect, moved: Bool)
    }
    private var gesture: Gesture?
    /// The board with the drag in progress applied: what is drawn while the
    /// pointer is down. It joins `board` (as one step) only where it is let go.
    private var preview: Board?

    init(board: Board = Board()) {
        self.board = board
    }

    /// What to draw.
    var shown: Board { preview ?? board }
    var isDragging: Bool { gesture != nil }

    var selectedItem: BoardItem? {
        if case .item(let id) = selection { return shown.item(id) }
        return nil
    }

    var selectedLink: BoardLink? {
        if case .link(let id) = selection { return board.links.first { $0.id == id } }
        return nil
    }

    // MARK: modes

    mutating func setMode(_ next: Mode) {
        commitEditing()
        mode = next
        connectFrom = nil
    }

    /// Escape: the innermost thing first. Typing is thrown away, then a
    /// half-made connection, then connect mode, then the selection.
    mutating func escape() {
        if editing != nil {
            cancelEditing()
        } else if connectFrom != nil {
            connectFrom = nil
        } else if mode == .connect {
            mode = .select
        } else {
            selection = nil
        }
    }

    // MARK: pointer

    /// A press at *screen*. `clickCount` 2 on a note edits it; 2 on the
    /// background makes a note there.
    mutating func press(at screen: CGPoint, clickCount: Int = 1) {
        commitEditing()
        let point = viewport.toBoard(screen)
        switch mode {
        case .connect:
            pressInConnectMode(at: point)
        case .select:
            pressInSelectMode(at: point, screen: screen, clickCount: clickCount)
        }
    }

    private mutating func pressInConnectMode(at point: CGPoint) {
        guard let item = board.item(at: point) else {
            connectFrom = nil
            selection = nil
            return
        }
        guard let first = connectFrom else {
            connectFrom = item.id
            selection = .item(item.id)
            return
        }
        connectFrom = nil
        if first == item.id {
            selection = .item(item.id)     // the same note again: let go of it
        } else if let link = board.connect(first, item.id) {
            selection = .link(link.id)
        } else {
            // Already joined, or the board is full: say nothing new, show where.
            selection = .item(item.id)
        }
    }

    private mutating func pressInSelectMode(at point: CGPoint, screen: CGPoint, clickCount: Int) {
        if let item = selectedItem, handleHit(item, screen: screen) {
            gesture = .resize(id: item.id, frame: item.frame, moved: false)
            return
        }
        if let item = board.item(at: point) {
            selection = .item(item.id)
            if clickCount >= 2, item.kind == .note {
                beginEditing(item.id)
            } else {
                gesture = .move(id: item.id,
                                grab: CGSize(width: point.x - item.x, height: point.y - item.y),
                                moved: false)
            }
            return
        }
        if let link = board.link(near: point, reach: Board.linkReach / viewport.scale) {
            selection = .link(link.id)
            return
        }
        selection = nil
        if clickCount >= 2 {
            let origin = CGPoint(x: point.x - BoardItem.noteSize.width / 2,
                                 y: point.y - BoardItem.noteSize.height / 2)
            addNote(at: origin)
        } else {
            gesture = .pan(startOrigin: viewport.origin, startScreen: screen)
        }
    }

    private func handleHit(_ item: BoardItem, screen: CGPoint) -> Bool {
        guard item.kind == .note else { return false }
        let corner = viewport.toScreen(CGPoint(x: item.frame.maxX, y: item.frame.maxY))
        return abs(screen.x - corner.x) <= Self.handleReach && abs(screen.y - corner.y) <= Self.handleReach
    }

    /// The pointer moved with the button down.
    mutating func drag(to screen: CGPoint) {
        guard let gesture else { return }
        let point = viewport.toBoard(screen)
        switch gesture {
        case .pan(let startOrigin, let startScreen):
            viewport.origin = CGPoint(x: startOrigin.x - (screen.x - startScreen.x) / viewport.scale,
                                      y: startOrigin.y - (screen.y - startScreen.y) / viewport.scale)
        case .move(let id, let grab, let moved):
            guard let item = board.item(id) else { return }
            let origin = CGPoint(x: point.x - grab.width, y: point.y - grab.height)
            let travelled = hypot(origin.x - item.x, origin.y - item.y) * viewport.scale
            guard moved || travelled > Self.clickSlop else { return }
            self.gesture = .move(id: id, grab: grab, moved: true)
            var next = board
            next.move(id, to: origin)
            preview = next
        case .resize(let id, let frame, let moved):
            let size = CGSize(width: max(point.x - frame.minX, BoardItem.minimumSide),
                              height: max(point.y - frame.minY, BoardItem.minimumSide))
            let resized = CGRect(origin: frame.origin, size: size)
            guard moved || hypot(resized.width - frame.width, resized.height - frame.height)
                    * viewport.scale > Self.clickSlop else { return }
            self.gesture = .resize(id: id, frame: frame, moved: true)
            var next = board
            next.resize(id, to: resized)
            preview = next
        }
    }

    /// The pointer lifted. A move or resize that really happened becomes ONE
    /// undo step, at the place it was let go.
    mutating func release() {
        defer {
            gesture = nil
            preview = nil
        }
        guard let preview, let gesture else { return }
        switch gesture {
        case .move(let id, _, true):
            if let item = preview.item(id) { board.move(id, to: CGPoint(x: item.x, y: item.y)) }
        case .resize(let id, _, true):
            if let item = preview.item(id) { board.resize(id, to: item.frame) }
        default:
            break
        }
    }

    // MARK: viewport

    mutating func zoom(by factor: Double, about anchor: CGPoint) {
        viewport.zoom(by: factor, about: anchor)
    }

    mutating func pan(by delta: CGSize) {
        viewport.pan(by: delta)
    }

    /// Show the whole board in a view of *size*; a blank one is shown from its
    /// origin.
    mutating func fit(in size: CGSize) {
        guard let clip = board.clip else {
            viewport = BoardViewport()
            return
        }
        viewport = .fitting(clip, in: size)
    }

    // MARK: changing the board

    /// A new note whose top-left corner is at *origin*, selected and ready to be
    /// typed in. Nil when the board is full.
    @discardableResult
    mutating func addNote(at origin: CGPoint) -> BoardItem? {
        commitEditing()
        guard let note = board.addNote("", at: origin) else { return nil }
        selection = .item(note.id)
        fresh = note.id
        beginEditing(note.id)
        return note
    }

    /// The Add button: a note at the middle of what is on screen (a view of
    /// *visible* points), moved down and across while another sits exactly there,
    /// so a second press does not hide the first.
    @discardableResult
    mutating func addNoteAtCentre(of visible: CGSize) -> BoardItem? {
        let centre = viewport.toBoard(CGPoint(x: visible.width / 2, y: visible.height / 2))
        var origin = CGPoint(x: centre.x - BoardItem.noteSize.width / 2,
                             y: centre.y - BoardItem.noteSize.height / 2)
        while board.items.contains(where: { $0.x == origin.x && $0.y == origin.y }) {
            origin.x += Self.stagger
            origin.y += Self.stagger
        }
        return addNote(at: origin)
    }

    mutating func beginEditing(_ id: String) {
        commitEditing()
        guard let note = board.item(id), note.kind == .note else { return }
        editing = id
        editText = note.text ?? ""
        selection = .item(id)
    }

    /// Take the typed words into the board: one undo step. A note that was just
    /// made and is still blank is not kept (its add is undone, so it leaves no
    /// history either).
    mutating func commitEditing() {
        guard let id = editing else { return }
        editing = nil
        let blank = editText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
        if fresh == id, blank {
            fresh = nil
            if board.canUndo { board.undo() }
            if board.item(id) == nil { selection = nil }
            return
        }
        fresh = nil
        board.setText(id, editText)
    }

    /// Escape while typing: the words are thrown away.
    mutating func cancelEditing() {
        guard editing != nil else { return }
        editText = ""
        // A fresh note is blank by definition; an old one keeps what it said,
        // which `commitEditing` would overwrite with nothing, so restore first.
        if let id = editing, let note = board.item(id), fresh != id { editText = note.text ?? "" }
        commitEditing()
    }

    /// Delete: the selected note and its lines, or the selected line.
    @discardableResult
    mutating func deleteSelection() -> Bool {
        guard editing == nil, let selection else { return false }
        let done: Bool
        switch selection {
        case .item(let id):
            done = board.delete(id)
            if connectFrom == id { connectFrom = nil }
        case .link(let id):
            done = board.disconnect(id)
        }
        if done { self.selection = nil }
        return done
    }

    mutating func undo() {
        commitEditing()
        guard board.undo() else { return }
        repairSelection()
    }

    mutating func redo() {
        commitEditing()
        guard board.redo() else { return }
        repairSelection()
    }

    /// The selection, the connection under way, after a change that may have
    /// taken what they pointed at.
    private mutating func repairSelection() {
        switch selection {
        case .item(let id) where board.item(id) == nil: selection = nil
        case .link(let id) where !board.links.contains { $0.id == id }: selection = nil
        default: break
        }
        if let from = connectFrom, board.item(from) == nil { connectFrom = nil }
    }

    /// Paint the selected note.
    @discardableResult
    mutating func setColour(_ colour: BoardItem.Colour) -> Bool {
        guard case .item(let id) = selection else { return false }
        return board.setColour(id, colour)
    }
}
