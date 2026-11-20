import CoreGraphics
import Foundation

// MARK: - What a pointer does on the board
//
// The board's behaviour as a pure value (CANVAS_BOARD.md section 7: "the
// viewport ... is a small pure struct with unit tests; the gestures on top of
// it I cannot test"). The window only turns pointer events into these calls,
// so the rules that matter are tested without a window: what a press hits, how
// a drag becomes ONE undo step, what dragging an item's side dot joins or
// makes, what a selection box takes, where an arrow lands, how a 3D model
// turns, and how a stroke lands in a view.
//
// The board and the sketch are one surface: a VIEW of the design ("Top",
// "Front") is an item on the board with its strokes inside it, drawn with the
// canvas's own tools, and one undo history covers notes, lines and strokes.
//
// Points handed in are SCREEN points in the board view (origin top-left); the
// editor maps them through its `viewport`.

enum BoardTool: String, CaseIterable, Identifiable {
    case select, note, section, comment, pen, line, rectangle, ellipse, arrow, text, dimension, eraser

    var id: String { rawValue }

    /// The canvas tool this is, for the ones that draw inside a view.
    var canvasTool: CanvasTool? { CanvasTool(rawValue: rawValue) }
    var draws: Bool { canvasTool != nil }

    var title: String {
        switch self {
        case .select: "Select"
        case .note: "Note"
        case .section: "Section"
        case .comment: "Comment"
        case .pen: "Pen"
        case .line: "Line"
        case .rectangle: "Rectangle"
        case .ellipse: "Ellipse"
        case .arrow: "Arrow"
        case .text: "Text"
        case .dimension: "Dimension"
        case .eraser: "Eraser"
        }
    }

    var symbol: String {
        switch self {
        case .select: "pointer.arrow.ipad"
        case .note: "note.text"
        case .section: "square.dashed"
        case .comment: "bubble.left"
        default: canvasTool?.symbol ?? "questionmark"
        }
    }

    /// The tools the board offers: the board is for laying out what the part
    /// should be like, not for drawing it. The drawing tools stay for views
    /// sketched before, and for nothing new.
    static let offered: [BoardTool] = [.select, .note, .section, .comment, .arrow]

    /// The single key that picks it, as in most drawing apps.
    var key: Character {
        switch self {
        case .select: "v"
        case .note: "n"
        case .section: "s"
        case .comment: "c"
        case .pen: "p"
        case .line: "l"
        case .rectangle: "r"
        case .ellipse: "o"
        case .arrow: "a"
        case .text: "t"
        case .dimension: "d"
        case .eraser: "e"
        }
    }
}

/// The views of a design a sketch can be, in the order the Add View menu offers
/// them. A view's name is what the agent is told the drawing shows.
enum DesignView {
    static let names = ["Top", "Front", "Side", "Back", "Bottom", "Isometric", "Section", "Detail"]
    /// What a view drawn over the part's latest picture is called.
    static let overPart = "Current part"
}

/// The edges of the board's view that the window's controls cover (the glass
/// toolbar above, the tool palette below), in screen points. The board runs
/// under them, but nothing is fitted, revealed or placed there.
struct BoardInsets: Equatable {
    var top = 0.0, left = 0.0, bottom = 0.0, right = 0.0

    /// What is left of a view of *size* once the controls are taken off.
    func open(_ size: CGSize) -> CGRect {
        CGRect(x: left, y: top, width: max(size.width - left - right, 1),
               height: max(size.height - top - bottom, 1))
    }
}

struct BoardEditor {
    enum Selection: Equatable {
        case item(String)
        /// Two or more items, in the order they were taken.
        case items([String])
        case link(String)
        /// One mark drawn inside a view: a stroke, shape, text or dimension.
        case element(view: String, id: UUID)

        /// Nothing, one item, or several.
        static func of(_ ids: [String]) -> Selection? {
            switch ids.count {
            case 0: nil
            case 1: .item(ids[0])
            default: .items(ids)
            }
        }
    }

    /// What is being typed: a note's words, or a mark's in a view (a text
    /// box, or a dimension's value). A new text box is not in the view until
    /// it has words (`isNew`).
    enum Editing: Equatable {
        case note(String)
        case element(view: String, element: CanvasElement, isNew: Bool)
        /// The name of the part that mark *element* of *view* is, being typed in
        /// on the tag that shows it.
        case partName(view: String, element: UUID)
        /// A section's name, or a comment's words.
        case words(String)
        /// A comment being written, pinned at *at* (to item *on*): on the board
        /// only once it has words.
        case newComment(at: CGPoint, on: String?)
    }

    enum Corner: CaseIterable, Equatable {
        case topLeft, topRight, bottomLeft, bottomRight

        func point(of frame: CGRect) -> CGPoint {
            switch self {
            case .topLeft: CGPoint(x: frame.minX, y: frame.minY)
            case .topRight: CGPoint(x: frame.maxX, y: frame.minY)
            case .bottomLeft: CGPoint(x: frame.minX, y: frame.maxY)
            case .bottomRight: CGPoint(x: frame.maxX, y: frame.maxY)
            }
        }

        var opposite: Corner {
            switch self {
            case .topLeft: .bottomRight
            case .topRight: .bottomLeft
            case .bottomLeft: .topRight
            case .bottomRight: .topLeft
            }
        }
    }

    /// What is under the pointer, for its shape.
    enum Hover: Equatable {
        case background, item, handle(Corner), link, draw
    }

    /// How far (screen points) from a selected item's corner a press still
    /// takes the corner's handle.
    static let handleReach = 9.0
    /// A drag shorter than this is a click that wobbled, not a move.
    static let clickSlop = 3.0
    /// Where a note added by the button goes when another is already there.
    static let stagger = 24.0
    /// The room left between views laid out in a row.
    static let viewGap = 60.0

    var board: Board
    var viewport = BoardViewport()
    var insets = BoardInsets()
    private(set) var tool: BoardTool = .select
    private(set) var selection: Selection?
    /// A 3D model being turned, not yet a step: the way it faces and the
    /// picture of it drawn that way (a `CanvasRender.livePictures` key).
    struct Turn: Equatable {
        var id: String
        var toward: SIMD3<Double>
        var zoom: Double
        var picture: String
    }
    private(set) var turning: Turn?
    /// What is being typed, and the words so far. Not in the board until
    /// `commitEditing`, so a whole edit is ONE undo step.
    private(set) var editing: Editing?
    var editText = ""
    /// The space bar is held: a drag anywhere moves the board, whatever the
    /// tool (a drag on the background draws a selection box).
    var holdingSpace = false
    /// Items snap to each other's edges and centres while dragged; the view
    /// turns it off while Command is held.
    var snapping = true
    /// Where what is being dragged lines up with something else, to draw.
    private(set) var guides: [BoardGuide] = []
    /// Where a dimension's end being placed has caught on something (a mark's
    /// corner, an edge of the picture, a locked direction), to draw.
    private(set) var snapMark: CGPoint?
    /// The view opened to fill the window, and how the board
    /// was framed before, to go back to. While it is open only that view is
    /// shown and touched: the drawing tools draw in it, and nothing else on
    /// the board can be reached.
    /// How the next mark drawn is drawn (filled, or as lines for something
    /// internal); what the palette sets when no mark is selected.
    private(set) var markFill: MarkFill = .filled
    /// The mark in each view whose name or measurement was clicked: it is drawn
    /// on top of the other words there (`CanvasDocument.raisedLabel`).
    private(set) var raised: [String: UUID] = [:]
    /// A mark waiting to be linked: the next press on another mark makes the two
    /// one part (`link`). Escape lets it go.
    private(set) var linkingFrom: (view: String, id: UUID)?
    /// A part was just named by a link: the name field takes the focus.
    var namingPart = false
    private(set) var focused: String?
    private var framedBefore: BoardViewport?
    /// The size of the board's window, as last fitted to (for opening a view).
    var canvasSize = CGSize.zero

    /// A photo being cropped: the whole picture lies at `full` (fixed while
    /// cropping) and `rect` is the part kept, both in board points.
    struct Cropping: Equatable {
        var id: String
        var full: CGRect
        var rect: CGRect
    }
    private(set) var cropping: Cropping?
    /// How many times the same clipboard has been pasted in a row: each paste
    /// lands a little further on, so it does not hide the one before.
    private var pasteRun = 0

    private enum Gesture {
        case pan(startOrigin: CGPoint, startScreen: CGPoint)
        /// *ids* dragged from *start*; *delta* once it is a move, not a click.
        /// With *duplicate* (Option held) copies move and the originals stay.
        case move(ids: [String], start: CGPoint, delta: CGSize?, duplicate: Bool)
        case cropResize(corner: Corner, start: CGRect)
        case cropMove(start: CGPoint, rect: CGRect)
        /// A mark in a view dragged from *start*; *moved* once it is a move.
        case elementMove(view: String, element: CanvasElement, start: CGPoint, moved: Bool)
        /// One end (or corner) of a two-point mark dragged.
        case elementHandle(view: String, element: CanvasElement, index: Int)
        case resize(id: String, frame: CGRect, corner: Corner, moved: Bool)
        case stroke(view: String, element: CanvasElement)
        case erase(view: String, path: [CGPoint])
        /// A selection box from *start*, adding to *base* (Shift held).
        case marquee(start: CGPoint, base: [String])
        /// The arrow tool, from *start*.
        case point(start: CGPoint)
        /// A line pulled out of *side*'s dot of item *from*.
        case connector(from: String, side: BoardSide)
        /// The arrow tool begun on *side*'s dot of item *from*: it leaves the
        /// side and points at a spot of whatever it is let go on.
        case pointFromDot(from: String, side: BoardSide)
        /// The section tool, dragged from *start*.
        case section(start: CGPoint)
    }
    private var gesture: Gesture?
    /// The note a press began on when it was already the only thing selected:
    /// let go without a drag, it is typed in.
    private var editOnClick: String?
    /// The board with the drag in progress applied: what is drawn while the
    /// pointer is down. It joins `board` (as one step) only where it is let go.
    private var preview: Board?
    /// The selection box being dragged, in board points.
    private(set) var marquee: CGRect?
    /// The arrow being drawn, in board points: it becomes a line, a note or a
    /// mark when it is let go (`finishArrow`).
    private(set) var pendingArrow: (from: CGPoint, to: CGPoint)?
    /// The section being drawn with the section tool, in board points.
    private(set) var sectionDraft: CGRect?
    /// The section a press landed in the open space of: picked if it is let go
    /// without turning into a selection box.
    private var clickedSection: String?
    /// The corners of the line being pulled out of a dot, drawn as it will be
    /// once let go: out of the side, round at right angles.
    var pendingRoute: [CGPoint]? {
        guard let arrow = pendingArrow else { return nil }
        switch gesture {
        case .connector(_, let side)?:
            let path = BoardRoute.elbow(from: arrow.from, leaving: side, to: arrow.to, arriving: connectorTarget?.side)
            return path.count > 1 ? path : nil
        case .pointFromDot(_, let side)?:
            let path = BoardRoute.elbow(from: arrow.from, leaving: side, to: arrow.to, arriving: nil)
            return path.count > 1 ? path : nil
        default:
            return nil
        }
    }

    /// The item and side a line pulled from a dot would land on if let go now.
    private(set) var connectorTarget: (id: String, side: BoardSide)?

    init(board: Board = Board()) {
        self.board = board
    }

    /// What to draw: the drag in progress, and the crop being made.
    var shown: Board {
        var shown = preview ?? board
        if let turning { shown.turn(turning.id, toward: turning.toward, zoom: turning.zoom, picture: turning.picture) }
        if let cropping {
            shown.reframe(cropping.id, frame: cropping.rect,
                          crop: BoardItem.crop(showing: cropping.rect, of: cropping.full))
        }
        var hidden: (view: String, mark: UUID)?
        if case .partName(let view, let mark) = editing { hidden = (view, mark) }
        for item in shown.items where item.isView {
            shown.setLabelState(item.id, raised: raised[item.id], hidden: hidden?.view == item.id ? hidden?.mark : nil)
        }
        return shown
    }
    var isDragging: Bool { gesture != nil }

    var editingNote: String? {
        if case .note(let id) = editing { return id }
        return nil
    }

    var selectedItem: BoardItem? {
        if case .item(let id) = selection { return shown.item(id) }
        return nil
    }

    var selectedLink: BoardLink? {
        if case .link(let id) = selection { return board.links.first { $0.id == id } }
        return nil
    }

    /// The items selected: one, several, or none (a line, or nothing).
    var selectedIDs: [String] {
        switch selection {
        case .item(let id): [id]
        case .items(let ids): ids
        default: []
        }
    }

    var views: [BoardItem] { board.items.filter(\.isView) }

    /// The view that fills the window, if one does.
    var focusedView: BoardItem? {
        guard let focused, let view = shown.item(focused), view.isView else { return nil }
        return view
    }

    /// Open *id*, a view, to fill the window: only it is shown, fitted to the
    /// open space, and the way the board was framed is kept for `unfocus`.
    mutating func focus(_ id: String) {
        guard let view = board.item(id), view.isView else { return }
        commitEditing()
        finishCrop()
        if focused == nil { framedBefore = viewport }
        focused = id
        selection = nil
        tool = .select
        if canvasSize.width > 0 { fit(in: canvasSize) }
    }

    /// Close the view that fills the window: the board as it was framed, the
    /// view selected.
    mutating func unfocus() {
        guard let id = focused else { return }
        commitEditing()
        focused = nil
        if let framedBefore { viewport = framedBefore }
        framedBefore = nil
        selection = board.item(id) == nil ? nil : .item(id)
    }

    // MARK: tools

    mutating func setTool(_ next: BoardTool) {
        // Notes, sections and comments are the board's, not a view's.
        if focused != nil, [.note, .section, .comment].contains(next) { return }
        commitEditing()
        finishCrop()
        // With things selected, Section puts them in one, as in Figma.
        if next == .section, !selectedIDs.isEmpty {
            sectionAroundSelection()
            return
        }
        tool = next
    }

    /// Escape: the innermost thing first. Typing is thrown away, then the tool
    /// goes back to Select, then the selection is let go.
    mutating func escape() {
        if linkingFrom != nil {
            linkingFrom = nil              // the link not made
        } else if cropping != nil {
            cropping = nil                 // the crop as it was
        } else if editingNote != nil {
            // Done typing: the words stay, and the note stays selected (a
            // second Escape lets it go).
            commitEditing()
        } else if editing != nil {
            cancelEditing()
        } else if tool != .select {
            tool = .select
        } else if case .element(let view, _) = selection {
            selection = onView(view)       // out of the mark, onto its view
        } else if focused != nil {
            unfocus()
        } else {
            selection = nil
        }
    }

    /// What *view* is when a mark in it is let go of: selected, unless it fills
    /// the window (then nothing is, and Escape closes it).
    private func onView(_ view: String) -> Selection? {
        focused == nil ? .item(view) : nil
    }

    // MARK: pointer

    /// What the pointer at *screen* is over, for the shape it takes.
    func hover(at screen: CGPoint) -> Hover {
        if holdingSpace { return .background }
        if let cropping {
            if let corner = Corner.allCases.first(where: { near(screen, $0.point(of: cropping.rect)) }) {
                return .handle(corner)
            }
            if cropping.rect.contains(viewport.toBoard(screen)) { return .item }
        }
        if tool.draws { return .draw }
        if connectorDot(near: screen) != nil { return .item }
        if tool == .select, elementHandle(near: screen) != nil { return .handle(.topLeft) }
        if tool == .select, elementHit(at: viewport.toBoard(screen)) != nil { return .item }
        if tool == .select, let item = selectedItem,
           let corner = handle(of: item, near: screen) { return .handle(corner) }
        let point = viewport.toBoard(screen)
        if tool == .select, board.link(near: point, reach: Board.linkReach / viewport.scale, pointed: true) != nil {
            return .link
        }
        if board.item(at: point) != nil || sectionHit(at: point) != nil { return .item }
        if tool == .select, board.link(near: point, reach: Board.linkReach / viewport.scale) != nil {
            return .link
        }
        return .background
    }

    /// A press at *screen*. A click on a note types in it (when let go without
    /// a drag), `clickCount` 2 on a view opens it to fill the window, and on the
    /// background makes a note there. *extend* (Shift held) adds to the
    /// selection, or takes an item out of it.
    mutating func press(at screen: CGPoint, clickCount: Int = 1, extend: Bool = false, duplicate: Bool = false) {
        commitEditing()
        let point = viewport.toBoard(screen)
        if holdingSpace {
            gesture = .pan(startOrigin: viewport.origin, startScreen: screen)
            return
        }
        if let cropping {
            // A corner resizes the part kept, inside it moves it over the
            // picture; anywhere else the crop is done and the press goes on.
            if let corner = Corner.allCases.first(where: { near(screen, $0.point(of: cropping.rect)) }) {
                gesture = .cropResize(corner: corner, start: cropping.rect)
                return
            }
            if cropping.rect.contains(point) {
                gesture = .cropMove(start: point, rect: cropping.rect)
                return
            }
            finishCrop()
        }
        if linkingFrom != nil {
            pressToLink(at: point)
            return
        }
        if focused != nil {
            pressFocused(at: point, screen: screen, clickCount: clickCount, extend: extend)
            return
        }
        switch tool {
        case .section:
            gesture = .section(start: lined(point))
        case .comment:
            pressToComment(at: point, screen: screen, clickCount: clickCount, extend: extend)
        case .select:
            pressToSelect(at: point, screen: screen, clickCount: clickCount, extend: extend, duplicate: duplicate)
        case .note:
            if board.item(at: point) == nil {
                addNote(at: CGPoint(x: point.x - BoardItem.noteSize.width / 2,
                                    y: point.y - BoardItem.noteSize.height / 2))
                tool = .select
            } else {
                pressToSelect(at: point, screen: screen, clickCount: clickCount, extend: extend)
            }
        case .arrow:
            // From a dot the arrow leaves that side; from anywhere else on an
            // item, or the open board, it starts where it is pressed.
            if let (item, side) = connectorDot(near: screen) {
                gesture = .pointFromDot(from: item.id, side: side)
                let start = side.point(of: item.frame)
                pendingArrow = (start, start)
            } else {
                gesture = .point(start: point)
                pendingArrow = (point, point)
            }
        case .text:
            pressToWrite(at: point)
        case .pen, .line, .rectangle, .ellipse, .dimension, .eraser:
            pressToDraw(at: point)
        }
    }

    /// A press while a view fills the window: the marks in it can be selected,
    /// moved and drawn on; a press anywhere else is nothing.
    private mutating func pressFocused(at point: CGPoint, screen: CGPoint, clickCount: Int, extend: Bool) {
        guard let view = focusedView else { return }
        switch tool {
        case .select:
            if !extend, let (v, element, index) = elementHandle(near: screen), v.id == view.id {
                gesture = .elementHandle(view: view.id, element: element, index: index)
            } else if !extend, pressOnLabel(at: point, clickCount: clickCount) {
                // a name or a measurement: brought on top, or typed in
            } else if !extend, let (v, element) = elementHit(at: point), v.id == view.id {
                pressOnMark(element, in: view, at: point, clickCount: clickCount)
            } else {
                selection = nil
            }
        case .arrow:
            let here = Self.canvasPoint(point, in: view)
            gesture = .stroke(view: view.id, element: newMark(.arrow, [here, here]))
        case .text:
            pressToWrite(at: point)
        case .pen, .line, .rectangle, .ellipse, .dimension, .eraser:
            pressToDraw(at: point)
        case .note, .section, .comment:
            break
        }
    }

    /// The text tool: a text box where it was pressed, in the view there (or a
    /// new one), open to be typed in. It joins the view when it has words.
    private mutating func pressToWrite(at point: CGPoint) {
        let view: BoardItem
        if let target = drawTarget(at: point) {
            view = target
        } else if focused != nil {
            return
        } else {
            let size = BoardItem.viewSize
            guard let made = board.addView("", at: CGPoint(x: point.x - size.width / 2,
                                                           y: point.y - size.height / 2)) else { return }
            view = made
        }
        // The box's top-left corner a little above the pointer, so the words
        // sit where it was pressed.
        var here = Self.canvasPoint(point, in: view)
        here.y = max(here.y - CanvasStyle.textHeight / 2, 0)
        selection = onView(view.id)
        editing = .element(view: view.id, element: newMark(.text, [here]), isNew: true)
        editText = ""
        tool = .select
    }

    private mutating func pressToSelect(at point: CGPoint, screen: CGPoint, clickCount: Int, extend: Bool,
                                        duplicate: Bool = false) {
        if !extend, let item = selectedItem, let corner = handle(of: item, near: screen) {
            gesture = .resize(id: item.id, frame: item.frame, corner: corner, moved: false)
            return
        }
        if !extend, let (item, side) = connectorDot(near: screen) {
            gesture = .connector(from: item.id, side: side)
            let start = side.point(of: item.frame)
            pendingArrow = (start, start)
            return
        }
        let reach = Board.linkReach / viewport.scale
        // A pointed arrow lies over the items, so it is under the pointer first.
        if !extend, let link = board.link(near: point, reach: reach, pointed: true) {
            selection = .link(link.id)
            return
        }
        // Then a mark in a view: a stroke, shape, text box or dimension (its
        // ends first, when it is selected); the view's empty paper is the view.
        if !extend, let (view, element, index) = elementHandle(near: screen) {
            gesture = .elementHandle(view: view.id, element: element, index: index)
            return
        }
        if !extend, pressOnLabel(at: point, clickCount: clickCount) { return }
        if !extend, let (view, element) = elementHit(at: point) {
            pressOnMark(element, in: view, at: point, clickCount: clickCount)
            return
        }
        // Double-click the name above a view to rename it.
        if !extend, clickCount >= 2, let view = viewTitleHit(at: point) {
            beginWords(view.id)
            return
        }
        if let item = board.item(at: point) {
            let taken = selectedIDs
            if extend {
                selection = .of(taken.contains(item.id) ? taken.filter { $0 != item.id } : taken + [item.id])
            } else if clickCount >= 2, item.kind == .note {
                beginEditing(item.id)
            } else if clickCount >= 2, item.kind == .photo {
                beginCrop(item.id)
            } else if clickCount >= 2, item.isComment {
                beginWords(item.id)
            } else {
                // Grabbing one of several selected moves them all; with Option
                // held, copies of them, leaving them where they were.
                editOnClick = item.kind == .note && taken == [item.id] && !duplicate ? item.id : nil
                if !taken.contains(item.id) { selection = .item(item.id) }
                gesture = .move(ids: board.moving(taken.contains(item.id) ? taken : [item.id]), start: point,
                                delta: nil, duplicate: duplicate)
            }
            return
        }
        // A section is picked by its name; its open space is the board's.
        if let section = sectionHit(at: point) {
            let taken = selectedIDs
            if extend {
                selection = .of(taken.contains(section.id) ? taken.filter { $0 != section.id } : taken + [section.id])
            } else if clickCount >= 2 {
                beginWords(section.id)
            } else {
                if !taken.contains(section.id) { selection = .item(section.id) }
                gesture = .move(ids: board.moving(taken.contains(section.id) ? taken : [section.id]), start: point,
                                delta: nil, duplicate: duplicate)
            }
            return
        }
        if !extend, let link = board.link(near: point, reach: reach, pointed: false) {
            selection = .link(link.id)
            return
        }
        // Let go without a drag, a click in a section's open space picks the
        // section; dragged, it is a selection box.
        clickedSection = extend ? nil : sectionBody(at: point)?.id
        if clickCount >= 2, !extend {
            selection = nil
            addNote(at: CGPoint(x: point.x - BoardItem.noteSize.width / 2,
                                y: point.y - BoardItem.noteSize.height / 2))
            return
        }
        // The background: a selection box (the space bar, or two fingers, pan).
        let base = extend ? selectedIDs : []
        selection = .of(base)
        gesture = .marquee(start: point, base: base)
    }

    /// A drawing tool pressed on the board: into the view under the pointer, or
    /// into a new view made there (drawing outside any view starts one).
    private mutating func pressToDraw(at point: CGPoint) {
        guard let tool = tool.canvasTool else { return }
        let target = drawTarget(at: point)
        let view: BoardItem
        if let target {
            view = target
        } else {
            guard tool != .eraser, focused == nil else { return }
            let size = BoardItem.viewSize
            guard let made = board.addView("", at: CGPoint(x: point.x - size.width / 2,
                                                           y: point.y - size.height / 2)) else { return }
            view = made
        }
        selection = onView(view.id)
        let here = Self.canvasPoint(point, in: view)
        switch tool {
        case .eraser:
            gesture = .erase(view: view.id, path: [here.cg])
        case .pen:
            gesture = .stroke(view: view.id, element: newMark(.pen, [here]))
        default:
            guard let kind = tool.shape else { return }
            let start = snapEnd(here, from: nil, kind: kind, in: view, excluding: nil)
            gesture = .stroke(view: view.id, element: newMark(kind, [start, start]))
        }
    }

    // MARK: marks inside a view

    /// A mark about to be drawn, as it is to be drawn.
    private func newMark(_ kind: CanvasElement.Kind, _ points: [CanvasPoint]) -> CanvasElement {
        var mark = CanvasElement(kind: kind, points: points)
        mark.fill = markFill == .filled ? nil : markFill
        return mark
    }

    /// What the palette shows: the selected mark's fill, else the one in hand.
    var shownFill: MarkFill { selectedElement.map { $0.element.fill ?? .filled } ?? markFill }

    /// Choose filled or lines (internal): the selected mark is drawn so, ONE
    /// undo step, and it is how the next marks are drawn. True when a mark changed.
    @discardableResult
    mutating func setMarkFill(_ fill: MarkFill) -> Bool {
        markFill = fill
        guard editing == nil, let (view, element) = selectedElement, (element.fill ?? .filled) != fill else { return false }
        var changed = element
        changed.fill = fill == .filled ? nil : fill
        return board.sketch(view.id) { $0.replace(changed) }
    }

    // MARK: words on a page that can lie over each other

    /// A press on a mark: selected and ready to be moved, or a text box or a
    /// dimension typed in on a double-click. A dimension's value comes to the top.
    private mutating func pressOnMark(_ element: CanvasElement, in view: BoardItem, at point: CGPoint, clickCount: Int) {
        if element.kind == .dimension { raised[view.id] = element.id }
        if clickCount >= 2, element.kind == .text || element.kind == .dimension {
            beginEditing(element: element.id, in: view.id)
        } else {
            selection = .element(view: view.id, id: element.id)
            gesture = .elementMove(view: view.id, element: element, start: point, moved: false)
        }
    }

    /// The label on top at *point* of the board, and its view: the value of a
    /// dimension or the name of a part, the last drawn winning where they lie
    /// over each other (only the open view while one fills the window).
    func labelHit(at point: CGPoint) -> (view: BoardItem, label: CanvasRender.Label)? {
        for view in shown.items.reversed() where view.isView && view.frame.contains(point)
            && (focused == nil || view.id == focused) {
            guard let sketch = view.sketch else { continue }
            if let label = CanvasRender.labelAt(Self.canvasPoint(point, in: view).cg, in: sketch) { return (view, label) }
            return nil                       // the topmost view there has none
        }
        return nil
    }

    /// A press on a name or a measurement: the one pressed comes to the top and
    /// its mark is selected. A name typed in on a double-click; a measurement as
    /// any mark (moved by dragging, typed in on a double-click). False when no
    /// label is there.
    private mutating func pressOnLabel(at point: CGPoint, clickCount: Int) -> Bool {
        guard let (view, label) = labelHit(at: point) else { return false }
        switch label {
        case .dimension(let id):
            guard let element = view.sketch?.element(id) else { return false }
            pressOnMark(element, in: view, at: point, clickCount: clickCount)
        case .tag(let id):
            raised[view.id] = id
            if clickCount >= 2 {
                beginEditingPartName(element: id, in: view.id)
            } else {
                selection = .element(view: view.id, id: id)
            }
        }
        return true
    }

    /// Type the name of the part that mark *id* of *view* is, on its tag.
    mutating func beginEditingPartName(element id: UUID, in view: String) {
        commitEditing()
        guard let name = board.item(view)?.sketch?.element(id)?.partName else { return }
        editing = .partName(view: view, element: id)
        editText = name
        selection = .element(view: view, id: id)
        raised[view] = id
        tool = .select
    }

    /// The tag being typed in: its view, its mark and where it is on the page.
    var editingTag: (view: BoardItem, element: CanvasElement, frame: CGRect)? {
        guard case .partName(let viewID, let id) = editing, let view = board.item(viewID),
              let sketch = view.sketch, let element = sketch.element(id),
              let frame = CanvasRender.partTags(sketch)[id]?.frame else { return nil }
        return (view, element, frame)
    }

    // MARK: parts: marks in different views that are one thing

    /// Every part name on the board, in the order the marks are met.
    var partNames: [String] {
        var seen: [String] = []
        for view in board.items where view.isView {
            for element in view.sketch?.elements ?? [] {
                if let name = element.partName, !seen.contains(name) { seen.append(name) }
            }
        }
        return seen
    }

    /// The marks named *name*, in every view that has some (only the open one
    /// while a view fills the window).
    func marks(ofPart name: String) -> [(view: BoardItem, element: CanvasElement)] {
        shown.items.filter { $0.isView && (focused == nil || $0.id == focused) }.flatMap { view in
            (view.sketch?.elements ?? []).filter { $0.partName == name }.map { (view, $0) }
        }
    }

    /// The first "Part 1", "Part 2"... not yet a part on the board.
    var nextPartName: String {
        let taken = Set(partNames)
        var n = 1
        while taken.contains("Part \(n)") { n += 1 }
        return "Part \(n)"
    }

    /// A name as a part's: one line, no stray spaces, no longer than a label.
    static func cleanPartName(_ name: String) -> String {
        String(Board.oneLine(name).trimmingCharacters(in: .whitespacesAndNewlines).prefix(24))
    }

    /// Wait for another mark: the selected mark is the first of two to be
    /// linked. False unless a mark is selected.
    @discardableResult
    mutating func startLinking() -> Bool {
        guard editing == nil, let (view, element) = selectedElement else { return false }
        linkingFrom = (view.id, element.id)
        return true
    }

    /// Make marks *a* and *b* one part, ONE undo step: the name either already
    /// has (a's first), else a new "Part N"; every mark of either's part joins.
    /// Returns the name, or nil when they are not two marks.
    @discardableResult
    mutating func link(_ a: (view: String, id: UUID), _ b: (view: String, id: UUID)) -> String? {
        guard a.id != b.id, let first = board.item(a.view)?.sketch?.element(a.id),
              let second = board.item(b.view)?.sketch?.element(b.id) else { return nil }
        let name = first.partName ?? second.partName ?? nextPartName
        var joining: [(view: String, id: UUID)] = []
        for view in board.items where view.isView {
            for element in view.sketch?.elements ?? [] {
                let same = (first.partName != nil && element.partName == first.partName)
                    || (second.partName != nil && element.partName == second.partName)
                if same || element.id == first.id || element.id == second.id { joining.append((view.id, element.id)) }
            }
        }
        board.together { b in
            for mark in joining {
                b.sketch(mark.view) { page in
                    guard var element = page.element(mark.id) else { return false }
                    element.part = name
                    return page.replace(element)
                }
            }
        }
        return name
    }

    /// The press that finishes a link: on a mark it is made, anywhere else the
    /// link is let go. The name field then takes the focus.
    private mutating func pressToLink(at point: CGPoint) {
        guard let from = linkingFrom else { return }
        linkingFrom = nil
        guard let (view, element) = elementHit(at: point), element.id != from.id,
              link(from, (view.id, element.id)) != nil else { return }
        selection = .element(view: view.id, id: element.id)
        namingPart = true
    }

    /// Name the selected mark's part: a part's name changes on every mark that
    /// has it (ONE undo step); a mark with no part joins the part of that name,
    /// or makes it. An empty name lets this mark go. True when something changed.
    @discardableResult
    mutating func namePart(_ name: String) -> Bool {
        guard editing == nil, let (view, element) = selectedElement else { return false }
        let clean = Self.cleanPartName(name)
        guard !clean.isEmpty else { return unlinkSelectedMark() }
        guard clean != element.partName else { return false }
        var targets: [(String, UUID)] = [(view.id, element.id)]
        if let old = element.partName {
            targets = marks(ofPartIncludingHidden: old).map { ($0.view.id, $0.element.id) }
        }
        return board.together { b in
            for (viewID, id) in targets {
                b.sketch(viewID) { page in
                    guard var mark = page.element(id) else { return false }
                    mark.part = clean
                    return page.replace(mark)
                }
            }
        }
    }

    /// The marks of part *name* in every view, whatever is open.
    private func marks(ofPartIncludingHidden name: String) -> [(view: BoardItem, element: CanvasElement)] {
        board.items.filter(\.isView).flatMap { view in
            (view.sketch?.elements ?? []).filter { $0.partName == name }.map { (view, $0) }
        }
    }

    /// The selected mark stops being part of anything (the others stay linked).
    @discardableResult
    mutating func unlinkSelectedMark() -> Bool {
        guard editing == nil, let (view, element) = selectedElement, element.part != nil else { return false }
        var plain = element
        plain.part = nil
        return board.sketch(view.id) { $0.replace(plain) }
    }

    /// The view a drawing tool pressed at *point* draws in: the topmost view
    /// there, or only the one that fills the window.
    private func drawTarget(at point: CGPoint) -> BoardItem? {
        if focused != nil { return focusedView }
        return board.items.last { $0.isView && $0.frame.contains(point) }
    }

    /// Where a point of a mark of *kind* at *point* (page points of *view*)
    /// goes: with snapping on, onto another mark's end or an edge of the picture,
    /// locked to across, up, a diagonal or a square from *start*, and lined up
    /// with other marks along guides (`MarkSnap`); else exactly where it is.
    /// Notes where it caught, and the guides it lined up on.
    private mutating func snapEnd(_ point: CanvasPoint, from start: CanvasPoint?, kind: CanvasElement.Kind,
                                  in view: BoardItem, excluding id: UUID?) -> CanvasPoint {
        snapMark = nil
        guides = []
        guard snapping, let sketch = view.sketch else { return point }
        let reach = BoardSnap.reach * 1.5 / viewport.scale / Self.pageScale(of: view)
        let (placed, held, lined) = MarkSnap.place(
            point.cg, from: start?.cg, kind: kind, marks: sketch.elements.filter { $0.id != id },
            map: sketch.backgroundImage.flatMap(EdgeMap.of),
            page: CGSize(width: sketch.width, height: sketch.height), reach: reach)
        let kept = CanvasPoint(min(max(placed.x, 0), sketch.width), min(max(placed.y, 0), sketch.height))
        if held { snapMark = Self.boardPoint(kept, in: view) }
        guides = lined.map { Self.onBoard($0, in: view) }
        return kept
    }

    /// A guide in *view*'s page points, as it lies on the board.
    static func onBoard(_ guide: BoardGuide, in view: BoardItem) -> BoardGuide {
        switch guide.axis {
        case .vertical:
            let a = boardPoint(CanvasPoint(guide.position, guide.from), in: view)
            let b = boardPoint(CanvasPoint(guide.position, guide.to), in: view)
            return BoardGuide(axis: .vertical, position: a.x, from: a.y, to: b.y)
        case .horizontal:
            let a = boardPoint(CanvasPoint(guide.from, guide.position), in: view)
            let b = boardPoint(CanvasPoint(guide.to, guide.position), in: view)
            return BoardGuide(axis: .horizontal, position: a.y, from: a.x, to: b.x)
        }
    }

    /// Board points per page point of *view*'s sketch.
    static func pageScale(of view: BoardItem) -> Double {
        guard let sketch = view.sketch else { return 1 }
        return min(view.w / sketch.width, view.h / sketch.height)
    }

    /// The mark under *point* in the view there: the nearest within reach of
    /// the pointer, the topmost of equals. Nil off every view, or on a view's
    /// empty paper (which picks the view).
    func elementHit(at point: CGPoint) -> (view: BoardItem, element: CanvasElement)? {
        let found = focused == nil ? shown.item(at: point) : focusedView
        guard let view = found, view.isView, let sketch = view.sketch else { return nil }
        let here = Self.canvasPoint(point, in: view).cg
        let reach = Self.handleReach / viewport.scale / Self.pageScale(of: view)
        var best: (CanvasElement, Double)?
        for element in sketch.elements.reversed() {
            let d = element.distance(to: here)
            if d <= reach, best == nil || d < best!.1 { best = (element, d) }
        }
        return best.map { (view, $0.0) }
    }

    /// The selected mark, and its view, as drawn.
    var selectedElement: (view: BoardItem, element: CanvasElement)? {
        guard case .element(let viewID, let id) = selection, let view = shown.item(viewID),
              let element = view.sketch?.element(id) else { return nil }
        return (view, element)
    }

    /// An end or corner of the selected two-point mark near *screen*.
    func elementHandle(near screen: CGPoint) -> (view: BoardItem, element: CanvasElement, index: Int)? {
        guard let (view, element) = selectedElement, element.points.count == 2, element.kind != .pen else { return nil }
        for (i, p) in element.points.enumerated() where near(screen, Self.boardPoint(p, in: view)) {
            return (view, element, i)
        }
        return nil
    }

    /// *element* moved by *delta* page points, held on *view*'s page.
    static func moved(_ element: CanvasElement, by delta: CGSize, in view: BoardItem) -> CanvasElement {
        guard let sketch = view.sketch, !element.points.isEmpty else { return element }
        let xs = element.points.map(\.x), ys = element.points.map(\.y)
        let dx = min(max(delta.width, -xs.min()!), sketch.width - xs.max()!)
        let dy = min(max(delta.height, -ys.min()!), sketch.height - ys.max()!)
        var moved = element
        moved.points = element.points.map { CanvasPoint($0.x + dx, $0.y + dy) }
        return moved
    }

    /// A dimension on the part as built goes back to saying what it measures.
    @discardableResult
    mutating func useMeasurement() -> Bool {
        guard let (view, element) = selectedElement, element.kind == .dimension, !element.text.isEmpty else { return false }
        var plain = element
        plain.text = ""
        return board.sketch(view.id) { $0.replace(plain) }
    }

    /// Type in mark *id* of *view*: a text box's words, a dimension's value.
    mutating func beginEditing(element id: UUID, in view: String) {
        commitEditing()
        guard let element = board.item(view)?.sketch?.element(id),
              element.kind == .text || element.kind == .dimension else { return }
        editing = .element(view: view, element: element, isNew: false)
        editText = element.text
        selection = .element(view: view, id: id)
        tool = .select
    }

    /// The mark being typed in, where it is drawn: its view and the mark.
    var editingElement: (view: BoardItem, element: CanvasElement)? {
        guard case .element(let viewID, let element, _) = editing, let view = shown.item(viewID) else { return nil }
        return (view, element)
    }

    /// *point* on the board as a point of *view*'s own page, held inside it.
    static func canvasPoint(_ point: CGPoint, in view: BoardItem) -> CanvasPoint {
        guard let sketch = view.sketch else { return CanvasPoint(point) }
        let frame = view.frame
        let scale = min(frame.width / sketch.width, frame.height / sketch.height)
        let left = frame.midX - sketch.width * scale / 2, top = frame.midY - sketch.height * scale / 2
        return CanvasPoint(min(max((point.x - left) / scale, 0), sketch.width),
                           min(max((point.y - top) / scale, 0), sketch.height))
    }

    /// Where a point of *view*'s page is on the board.
    static func boardPoint(_ point: CanvasPoint, in view: BoardItem) -> CGPoint {
        guard let sketch = view.sketch else { return point.cg }
        let frame = view.frame
        let scale = min(frame.width / sketch.width, frame.height / sketch.height)
        return CGPoint(x: frame.midX - sketch.width * scale / 2 + point.x * scale,
                       y: frame.midY - sketch.height * scale / 2 + point.y * scale)
    }

    /// Whether *screen* is within reach of the board point *point*'s handle.
    private func near(_ screen: CGPoint, _ point: CGPoint) -> Bool {
        let p = viewport.toScreen(point)
        return abs(screen.x - p.x) <= Self.handleReach && abs(screen.y - p.y) <= Self.handleReach
    }

    private func handle(of item: BoardItem, near screen: CGPoint) -> Corner? {
        guard item.kind == .note || item.isSection || item.keepsProportions else { return nil }
        return Corner.allCases.first { corner in
            let p = viewport.toScreen(corner.point(of: item.frame))
            return abs(screen.x - p.x) <= Self.handleReach && abs(screen.y - p.y) <= Self.handleReach
        }
    }

    /// The pointer moved with the button down.
    mutating func drag(to screen: CGPoint) {
        guard let gesture else { return }
        let point = viewport.toBoard(screen)
        switch gesture {
        case .pan(let startOrigin, let startScreen):
            viewport.origin = CGPoint(x: startOrigin.x - (screen.x - startScreen.x) / viewport.scale,
                                      y: startOrigin.y - (screen.y - startScreen.y) / viewport.scale)
        case .move(let ids, let start, let delta, let duplicate):
            var now = CGSize(width: point.x - start.x, height: point.y - start.y)
            guard delta != nil || hypot(now.width, now.height) * viewport.scale > Self.clickSlop else { return }
            let moving = Set(ids)
            let frames = board.items.filter { moving.contains($0.id) }.map(\.frame)
            if snapping, let first = frames.first {
                // What stays put is what it lines up with: everything else, and
                // the originals too when copies are being dragged off them.
                let others = board.items.filter { duplicate || !moving.contains($0.id) }.map(\.frame)
                let box = frames.dropFirst().reduce(first) { $0.union($1) }
                    .offsetBy(dx: now.width, dy: now.height)
                let (offset, lined) = BoardSnap.snap(box, to: others, reach: BoardSnap.reach / viewport.scale)
                now.width += offset.width
                now.height += offset.height
                guides = lined
            } else {
                guides = []
            }
            self.gesture = .move(ids: ids, start: start, delta: now, duplicate: duplicate)
            var next = board
            if duplicate {
                next.paste(board.clip(ids), offset: now)
            } else {
                next.move(ids, by: now)
            }
            preview = next
        case .cropResize(let corner, let start):
            guard var c = cropping else { return }
            let resized = Self.resize(start, corner: corner, to: point, keepingAspect: false).intersection(c.full)
            guard resized.width >= BoardItem.minimumSide, resized.height >= BoardItem.minimumSide else { return }
            c.rect = resized
            cropping = c
        case .elementMove(let viewID, let element, let start, let moved):
            guard let view = board.item(viewID) else { return }
            let travelled = hypot(point.x - start.x, point.y - start.y) * viewport.scale
            guard moved || travelled > Self.clickSlop else { return }
            self.gesture = .elementMove(view: viewID, element: element, start: start, moved: true)
            let a = Self.canvasPoint(start, in: view), b = Self.canvasPoint(point, in: view)
            var delta = CGSize(width: b.x - a.x, height: b.y - a.y)
            guides = []
            if snapping, let sketch = view.sketch {
                // Its edges and middle line up with the other marks' and the page's.
                let box = Self.moved(element, by: delta, in: view).alignmentBounds
                let reach = BoardSnap.reach / viewport.scale / Self.pageScale(of: view)
                let (offset, lined) = MarkSnap.align(box, among: sketch.elements.filter { $0.id != element.id },
                                                     page: CGSize(width: sketch.width, height: sketch.height),
                                                     reach: reach)
                delta.width += offset.width
                delta.height += offset.height
                guides = lined.map { Self.onBoard($0, in: view) }
            }
            let moving = Self.moved(element, by: delta, in: view)
            var next = board
            next.sketch(viewID) { $0.replace(moving) }
            preview = next
        case .elementHandle(let viewID, let element, let index):
            guard let view = board.item(viewID), index < element.points.count else { return }
            var reshaped = element
            let here = Self.canvasPoint(point, in: view)
            reshaped.points[index] = element.points.count == 2
                ? snapEnd(here, from: element.points[1 - index], kind: element.kind, in: view, excluding: element.id)
                : here
            var next = board
            next.sketch(viewID) { $0.replace(reshaped) }
            preview = next
        case .cropMove(let start, let rect):
            guard var c = cropping else { return }
            let x = min(max(rect.minX + point.x - start.x, c.full.minX), c.full.maxX - rect.width)
            let y = min(max(rect.minY + point.y - start.y, c.full.minY), c.full.maxY - rect.height)
            c.rect = CGRect(x: x, y: y, width: rect.width, height: rect.height)
            cropping = c
        case .marquee(let start, let base):
            guard marquee != nil || hypot(point.x - start.x, point.y - start.y) * viewport.scale > Self.clickSlop
            else { return }
            let box = CGRect(x: min(start.x, point.x), y: min(start.y, point.y),
                             width: abs(point.x - start.x), height: abs(point.y - start.y))
            marquee = box
            let touched = board.items(touching: box).map(\.id).filter { !base.contains($0) }
            selection = .of(base + touched)
        case .point(let start):
            pendingArrow = (start, point)
        case .section(let start):
            guard sectionDraft != nil || hypot(point.x - start.x, point.y - start.y) * viewport.scale > Self.clickSlop
            else { return }
            // Its far corner lines up with the other items' edges and middles.
            let end = lined(point)
            sectionDraft = CGRect(x: min(start.x, end.x), y: min(start.y, end.y),
                                  width: abs(end.x - start.x), height: abs(end.y - start.y))
        case .pointFromDot(let from, let side):
            guard let item = board.item(from) else { return }
            pendingArrow = (side.point(of: item.frame), point)
        case .connector(let from, let side):
            guard let item = board.item(from) else { return }
            let start = side.point(of: item.frame)
            if let target = board.item(at: point), !target.isComment, target.id != from {
                let landing = BoardSide.nearest(to: point, of: target.frame)
                connectorTarget = (target.id, landing)
                pendingArrow = (start, landing.point(of: target.frame))
            } else {
                connectorTarget = nil
                pendingArrow = (start, point)
            }
        case .resize(let id, let frame, let corner, let moved):
            guard let item = board.item(id) else { return }
            // The corner being dragged lines up with the other items (a photo or
            // model keeps its proportions, so it is not nudged off them).
            let target = item.keepsProportions ? point : lined(point, excluding: [id])
            if item.keepsProportions { guides = [] }
            let resized = Self.resize(frame, corner: corner, to: target, keepingAspect: item.keepsProportions)
            guard moved || hypot(resized.width - frame.width, resized.height - frame.height)
                    * viewport.scale > Self.clickSlop else { return }
            self.gesture = .resize(id: id, frame: frame, corner: corner, moved: true)
            var next = board
            next.resize(id, to: resized)
            preview = next
        case .stroke(let viewID, var element):
            guard let view = board.item(viewID) else { return }
            let here = Self.canvasPoint(point, in: view)
            if element.kind == .pen {
                guard let last = element.points.last, CanvasElement.gap(last.cg, here.cg) >= 1.5 else { return }
                element.points.append(here)
            } else {
                element.points[1] = snapEnd(here, from: element.points[0], kind: element.kind, in: view,
                                            excluding: element.id)
            }
            self.gesture = .stroke(view: viewID, element: element)
            var next = board
            next.sketch(viewID) { $0.add(element) }
            preview = next
        case .erase(let viewID, var path):
            guard let view = board.item(viewID) else { return }
            path.append(Self.canvasPoint(point, in: view).cg)
            self.gesture = .erase(view: viewID, path: path)
            var next = board
            next.sketch(viewID) { $0.erase(along: path) }
            preview = next
        }
    }

    /// *frame* with *corner* dragged to *point*, the opposite corner held still.
    /// A view keeps its proportions, so its sketch is never stretched.
    static func resize(_ frame: CGRect, corner: Corner, to point: CGPoint, keepingAspect: Bool) -> CGRect {
        let anchor = corner.opposite.point(of: frame)
        let leftward = [Corner.topLeft, .bottomLeft].contains(corner)
        let upward = [Corner.topLeft, .topRight].contains(corner)
        // Dragged past the corner held still, an item stops at its smallest; it
        // does not turn inside out.
        var width = max(leftward ? anchor.x - point.x : point.x - anchor.x, BoardItem.minimumSide)
        var height = max(upward ? anchor.y - point.y : point.y - anchor.y, BoardItem.minimumSide)
        if keepingAspect, frame.width > 0, frame.height > 0 {
            let scale = max(width / frame.width, height / frame.height,
                            BoardItem.minimumSide / min(frame.width, frame.height))
            width = frame.width * scale
            height = frame.height * scale
        }
        let left = leftward ? anchor.x - width : anchor.x
        let top = upward ? anchor.y - height : anchor.y
        return CGRect(x: left, y: top, width: width, height: height)
    }

    /// The pointer lifted. A move, a resize or a stroke that really happened
    /// becomes ONE undo step, as it was where it was let go.
    mutating func release() {
        let arrow = pendingArrow
        defer {
            editOnClick = nil
            clickedSection = nil
            gesture = nil
            preview = nil
            marquee = nil
            pendingArrow = nil
            connectorTarget = nil
            sectionDraft = nil
            guides = []
            snapMark = nil
        }
        guard let gesture else { return }
        let before = (board.items, board.links)
        switch gesture {
        case .move(let ids, _, let delta?, let duplicate):
            if duplicate {
                if let copies = board.paste(board.clip(ids), offset: delta) { selection = .of(copies) }
            } else {
                // A comment moved on its own is pinned to what it is let go on;
                // one carried by its item stays on it.
                let moved = Set(ids)
                let free = board.items.filter { $0.isComment && moved.contains($0.id)
                    && !($0.on.map(moved.contains) ?? false) }.map(\.id)
                board.together { b in
                    b.move(ids, by: delta)
                    b.repin(free)
                }
            }
        case .move(let ids, _, nil, false):
            // A second click on a note that was already selected, let go
            // without a drag: type in it (the first click only selects).
            if let first = ids.first, first == editOnClick { beginEditing(first) }
        case .point(let start):
            if let arrow { finishArrow(from: start, to: arrow.to) }
        case .marquee:
            if marquee == nil, let id = clickedSection { selection = .item(id) }
        case .connector(let from, let side):
            if let arrow { finishConnector(from: from, side: side, to: arrow.to, landing: connectorTarget) }
        case .pointFromDot(let from, let side):
            if let arrow { finishPointFromDot(from: from, side: side, to: arrow.to) }
        case .section(let start):
            let size = BoardItem.sectionSize
            let frame = sectionDraft.flatMap { $0.width >= 60 && $0.height >= 60 ? $0 : nil }
                ?? CGRect(x: start.x - size.width / 2, y: start.y - size.height / 2,
                          width: size.width, height: size.height)
            addSection(frame)
        case .resize(let id, _, _, true):
            if let item = preview?.item(id) { board.resize(id, to: item.frame) }
        case .stroke(let view, let element):
            if board.sketch(view, { $0.add(element) }), element.kind == .dimension {
                // A dimension on a page with no scale has no value until it is
                // given one: it opens to be typed in. On the part as built it
                // measures itself, and is selected.
                selection = .element(view: view, id: element.id)
                if board.item(view)?.sketch?.millimetresPerPoint == nil {
                    beginEditing(element: element.id, in: view)
                }
            }
        case .elementMove(let view, let element, _, true), .elementHandle(let view, let element, _):
            if let moved = preview?.item(view)?.sketch?.element(element.id) {
                board.sketch(view) { $0.replace(moved) }
            }
        case .erase(let view, let path):
            board.sketch(view) { $0.erase(along: path) }
        default:
            break
        }
        // A tool is used once and puts itself down: once a stroke, a shape, an
        // arrow or an erasure has changed the board, the cursor is the tool
        // again. A press that changed nothing leaves the tool in hand.
        switch gesture {
        case .point, .pointFromDot, .stroke, .erase:
            if board.items != before.0 || board.links != before.1 { tool = .select }
        default:
            break
        }
    }

    // MARK: the dots on an item's sides

    /// How far out from the middle of a side its dot sits, and how big it is,
    /// in screen points: just off the edge, as in FigJam, so a press on the
    /// item itself still moves it.
    static let dotGap = 14.0
    static let dotRadius = 4.5
    static let dotReach = 9.0

    /// The items whose dots are shown with the pointer at *screen*: the one
    /// selected, and the one the pointer is over or just outside. None while
    /// a view fills the window, something is typed, a photo is cropped or
    /// another tool is in hand.
    func dotted(hover screen: CGPoint?) -> [BoardItem] {
        guard tool == .select || tool == .arrow, focused == nil, editing == nil, cropping == nil, !holdingSpace
        else { return [] }
        if case .pointFromDot(let from, _) = gesture { return [shown.item(from)].compactMap { $0 } }
        if case .connector(let from, _) = gesture {
            // While a line is pulled: the item it comes from, and where it lands.
            return [from, connectorTarget?.id].compactMap { $0 }.compactMap { shown.item($0) }
        }
        guard gesture == nil else { return [] }
        var items: [BoardItem] = []
        if let selected = selectedItem, !selected.isSection, !selected.isComment { items.append(selected) }
        if let screen {
            let point = viewport.toBoard(screen)
            let margin = (Self.dotGap + Self.dotReach) / viewport.scale
            if let near = shown.items.last(where: { !$0.isSection && !$0.isComment
                && $0.frame.insetBy(dx: -margin, dy: -margin).contains(point) }),
               !items.contains(where: { $0.id == near.id }) {
                items.append(near)
            }
        }
        return items
    }

    /// The dot within reach of *screen*, on an item `dotted` shows there.
    func connectorDot(near screen: CGPoint) -> (item: BoardItem, side: BoardSide)? {
        for item in dotted(hover: screen).reversed() {
            for side in BoardSide.allCases {
                let dot = viewport.toScreen(side.dot(of: item.frame, gap: Self.dotGap / viewport.scale))
                if CanvasElement.gap(dot, screen) <= Self.dotReach { return (item, side) }
            }
        }
        return nil
    }

    /// A line pulled from *side* of item *from* let go at *end*: onto another
    /// item it joins the two, side to side (the side nearest where it was let
    /// go); onto the open board it makes a note there, the arrow pointing at
    /// it, ready to be typed in. Let go on the item it came from, or hardly
    /// pulled, it is nothing. ONE step either way.
    private mutating func finishConnector(from: String, side: BoardSide, to end: CGPoint,
                                          landing: (id: String, side: BoardSide)?) {
        guard let source = board.item(from) else { return }
        let start = side.point(of: source.frame)
        // A press on the dot that hardly moved is a click, not a line.
        let dot = side.dot(of: source.frame, gap: Self.dotGap / viewport.scale)
        guard CanvasElement.gap(dot, end) * viewport.scale > Self.clickSlop * 2 else { return }
        if let landing {
            if let link = board.connect(from, landing.id, fromSide: side, toSide: landing.side) {
                selection = .link(link.id)
            }
            return
        }
        if board.item(at: end) != nil { return }       // back on the item it came from
        let facing = BoardSide.facing(start, from: end)
        let size = BoardItem.noteSize
        // The note's side toward the line's tail lies where it was let go.
        let middle = CGPoint(x: end.x - facing.outward.dx * size.width / 2,
                             y: end.y - facing.outward.dy * size.height / 2)
        var made: String?
        board.together { b in
            guard let note = b.addNote("", at: CGPoint(x: middle.x - size.width / 2, y: middle.y - size.height / 2))
            else { return }
            made = note.id
            if b.connect(from, note.id, fromSide: side, toSide: facing) == nil { made = nil }
        }
        if let made { beginEditing(made) }
    }

    /// The arrow tool let go after a start on *side*'s dot of item *from*:
    /// - on a view, photo or part: a line that leaves the side and ends at the
    ///   spot it was let go on (a detail of it), whatever side is nearest;
    /// - on a note (which is pointed at as a whole): side to side, as a line
    ///   pulled from the dot lands;
    /// - on the open board: a new note there, as a pulled line makes.
    /// ONE step. Hardly pulled, or let go on the item it came from, nothing.
    private mutating func finishPointFromDot(from: String, side: BoardSide, to end: CGPoint) {
        guard let source = board.item(from) else { return }
        guard let target = board.item(at: end), !target.isComment, target.id != from else {
            finishConnector(from: from, side: side, to: end, landing: nil)
            return
        }
        let dot = side.dot(of: source.frame, gap: Self.dotGap / viewport.scale)
        guard CanvasElement.gap(dot, end) * viewport.scale > Self.clickSlop * 2 else { return }
        let link: BoardLink?
        if target.takesPin {
            link = board.connect(from, target.id, toAt: BoardLink.spot(end, in: target.frame), fromSide: side)
        } else {
            link = board.connect(from, target.id, fromSide: side,
                                 toSide: BoardSide.facing(side.point(of: source.frame), from: target.centre))
        }
        if let link { selection = .link(link.id) }
    }

    // MARK: sections

    /// The section whose name is under *point*, the topmost; nil while a
    /// view fills the window.
    func sectionLabel(at point: CGPoint) -> BoardItem? {
        guard focused == nil else { return nil }
        return shown.items.last { $0.isSection && BoardRender.sectionLabel($0).contains(point) }
    }

    /// What a press picks a section by: its name, or its edge. A click inside
    /// is the board's, unless nothing is there (`sectionBody`).
    func sectionHit(at point: CGPoint) -> BoardItem? {
        guard focused == nil else { return nil }
        let slop = 5 / viewport.scale
        return shown.items.last { section in
            guard section.isSection else { return false }
            if BoardRender.sectionLabel(section).insetBy(dx: -slop, dy: -slop).contains(point) { return true }
            return section.frame.insetBy(dx: -slop, dy: -slop).contains(point)
                && !section.frame.insetBy(dx: slop, dy: slop).contains(point)
        }
    }

    /// The view whose name, written above it, is under *point*.
    func viewTitleHit(at point: CGPoint) -> BoardItem? {
        guard focused == nil else { return nil }
        let slop = 3 / viewport.scale
        return shown.items.last { $0.isView && BoardRender.viewTitleRect($0).insetBy(dx: -slop, dy: -slop).contains(point) }
    }

    /// The topmost section with *point* anywhere inside it.
    func sectionBody(at point: CGPoint) -> BoardItem? {
        guard focused == nil else { return nil }
        return shown.items.last { $0.isSection && $0.frame.contains(point) }
    }

    /// *point* moved onto the lines of the other items it is near, as the edge of
    /// something being moved is; the guides it lines up on are noted. Unmoved
    /// while Command is held.
    private mutating func lined(_ point: CGPoint, excluding: Set<String> = []) -> CGPoint {
        guard snapping else { guides = []; return point }
        let others = board.items.filter { !$0.isComment && !excluding.contains($0.id) }.map(\.frame)
        let (offset, found) = BoardSnap.snap(CGRect(origin: point, size: .zero), to: others,
                                             reach: BoardSnap.reach / viewport.scale)
        guides = found
        return CGPoint(x: point.x + offset.width, y: point.y + offset.height)
    }

    /// The first "Section 1", "Section 2"... not yet on the board.
    var nextSectionName: String {
        let taken = Set(board.items.filter(\.isSection).map(\.title))
        var n = 1
        while taken.contains("Section \(n)") { n += 1 }
        return "Section \(n)"
    }

    /// A new section filling *frame*, its name open to be typed. Nil when the
    /// board is full.
    @discardableResult
    mutating func addSection(_ frame: CGRect) -> BoardItem? {
        guard focused == nil else { return nil }
        commitEditing()
        let section = BoardItem.section(nextSectionName, frame: frame)
        guard board.add(section) else { return nil }
        tool = .select
        selection = .item(section.id)
        beginWords(section.id)
        return section
    }

    /// What is selected put in a new section drawn round it, with room for
    /// its name: ONE step, the name open to be typed.
    @discardableResult
    mutating func sectionAroundSelection() -> BoardItem? {
        let frames = selectedIDs.compactMap { board.item($0)?.frame }
        guard let first = frames.first else { return nil }
        let box = frames.dropFirst().reduce(first) { $0.union($1) }
        let m = BoardItem.sectionMargin
        return addSection(CGRect(x: box.minX - m, y: box.minY - BoardItem.sectionTop,
                                 width: box.width + 2 * m, height: box.height + m + BoardItem.sectionTop))
    }

    // MARK: comments

    /// The comment tool: a press on a comment picks it as the cursor would;
    /// anywhere else a comment is begun there, pinned to what is under it,
    /// and the tool is put down.
    private mutating func pressToComment(at point: CGPoint, screen: CGPoint, clickCount: Int, extend: Bool) {
        tool = .select
        if let item = board.item(at: point), item.isComment {
            pressToSelect(at: point, screen: screen, clickCount: clickCount, extend: extend)
            return
        }
        selection = nil
        editing = .newComment(at: point, on: board.pinTarget(at: point))
        editText = ""
    }

    /// Type a section's name or a comment's words.
    mutating func beginWords(_ id: String) {
        commitEditing()
        guard let item = board.item(id), item.isSection || item.isComment || item.isView else { return }
        editing = .words(id)
        editText = item.title
        selection = .item(id)
        tool = .select
    }

    /// The section or comment being typed in, and for a new comment where it
    /// will be pinned.
    var editingWords: (item: BoardItem?, pin: CGPoint)? {
        switch editing {
        case .words(let id):
            guard let item = shown.item(id) else { return nil }
            return (item, item.pin)
        case .newComment(let at, _):
            return (nil, at)
        default:
            return nil
        }
    }

    /// The comment whose words are shown beside it: the one selected, else the
    /// one under the pointer at *screen*.
    func commentShown(hover screen: CGPoint?) -> BoardItem? {
        guard editing == nil, gesture == nil || isMovingComment else { return nil }
        if let item = selectedItem, item.isComment { return item }
        guard let screen, let item = shown.item(at: viewport.toBoard(screen)), item.isComment else { return nil }
        return item
    }

    private var isMovingComment: Bool {
        if case .move(let ids, _, _, _) = gesture { return ids.count == 1 && board.item(ids[0])?.isComment == true }
        return false
    }

    // MARK: 3D models

    /// The 3D model two fingers at *screen* would turn: the one that fills the
    /// window, or the selected one under the pointer. A model not selected is
    /// scrolled past, so the board still pans over it.
    func turnable(at screen: CGPoint) -> BoardItem? {
        guard editing == nil, gesture == nil else { return nil }
        if let view = focusedView { return view.isModel ? view : nil }
        guard let item = selectedItem, item.isModel, item.frame.contains(viewport.toBoard(screen)) else { return nil }
        return item
    }

    /// Model *id* turned to face *toward*, drawn as *picture*: shown at once,
    /// not yet a step (`finishTurn`).
    mutating func turn(_ id: String, toward: SIMD3<Double>, zoom: Double? = nil, picture: String) {
        guard let model = board.item(id)?.model else { return }
        turning = Turn(id: id, toward: toward, zoom: BoardModel.clamped(zoom ?? zooming(id) ?? model.zoomLevel),
                       picture: picture)
    }

    /// The zoom model *id* is being drawn at now, while it changes.
    func zooming(_ id: String) -> Double? {
        guard let turning, turning.id == id else { return nil }
        return turning.zoom
    }

    /// How close the model is drawn now (or as it was left).
    func zoomLevel(_ item: BoardItem) -> Double { zooming(item.id) ?? item.model?.zoomLevel ?? 1 }

    /// The way the model being turned faces now (or as it was left).
    func facing(_ item: BoardItem) -> SIMD3<Double>? {
        if let turning, turning.id == item.id { return turning.toward }
        return item.model?.direction
    }

    /// The turn is over: the model faces where it was left and *picture* (a
    /// file) is its picture, ONE step. Nil *picture* puts it back as it was.
    @discardableResult
    mutating func finishTurn(picture: String?) -> Bool {
        guard let done = turning else { return false }
        turning = nil
        guard let picture else { return false }
        return board.turnModel(done.id, toward: done.toward, zoom: done.zoom, picture: picture)
    }

    // MARK: arrows

    /// The arrow tool let go. An arrow says THIS points at THAT, so where its
    /// ends are decides what it becomes:
    /// - from one item to another: a pointed line, on top of both, whose end on
    ///   a view or a photo is pinned to the spot it was let go on (a detail of
    ///   the view), and whose end on a note starts at the note's edge;
    /// - from the open board to an item: a new note at the tail, pointing
    ///   there, ready to be typed in (a note about that detail); from an item
    ///   to the open board, a note at the head;
    /// - within one view: a mark in it, as the pen draws;
    /// - between two empty places: a new view with the arrow in it, as any
    ///   drawing tool starts one off every view.
    /// A drag too short to point anywhere is nothing.
    private mutating func finishArrow(from start: CGPoint, to end: CGPoint) {
        guard CanvasElement.gap(start, end) * viewport.scale > Self.clickSlop * 2 else { return }
        let tail = board.item(at: start), head = board.item(at: end)
        func pin(_ item: BoardItem, _ point: CGPoint) -> CGPoint? {
            item.takesPin ? BoardLink.spot(point, in: item.frame) : nil
        }
        let fill = markFill
        func mark(in view: BoardItem, from a: CGPoint, to b: CGPoint) -> CanvasElement {
            var arrow = CanvasElement(kind: .arrow, points: [Self.canvasPoint(a, in: view), Self.canvasPoint(b, in: view)])
            arrow.fill = fill == .filled ? nil : fill
            return arrow
        }
        switch (tail, head) {
        case let (tail?, head?) where tail.id == head.id:
            guard tail.isView else { return }
            selection = .item(tail.id)
            board.sketch(tail.id) { $0.add(mark(in: tail, from: start, to: end)) }
        case let (tail?, head?):
            if let link = board.connect(tail.id, head.id, fromAt: pin(tail, start), toAt: pin(head, end)) {
                selection = .link(link.id)
            }
        case (nil, let head?):
            note(pointing: head, at: end, from: start)
        case (let tail?, nil):
            note(pointedAtBy: tail, at: start, toward: end)
        case (nil, nil):
            let size = BoardItem.viewSize
            let middle = CGPoint(x: (start.x + end.x) / 2, y: (start.y + end.y) / 2)
            var made: String?
            board.together { b in
                guard let view = b.addView("", at: CGPoint(x: middle.x - size.width / 2,
                                                           y: middle.y - size.height / 2)) else { return }
                made = view.id
                b.sketch(view.id) { $0.add(mark(in: view, from: start, to: end)) }
            }
            if let made { selection = .item(made) }
        }
    }

    /// A note at *tail* with an arrow from it to *spot* on *target*: ONE step,
    /// and the note is opened to be typed in.
    private mutating func note(pointing target: BoardItem, at spot: CGPoint, from tail: CGPoint) {
        var made: String?
        board.together { b in
            guard let note = b.addNote("", at: Self.noteOrigin(touching: tail, awayFrom: spot)) else { return }
            made = note.id
            if b.connect(note.id, target.id,
                         toAt: target.takesPin ? BoardLink.spot(spot, in: target.frame) : nil) == nil {
                made = nil
            }
        }
        if let made { beginEditing(made) }
    }

    /// An arrow from *spot* on *source* to a new note at *head*: ONE step.
    private mutating func note(pointedAtBy source: BoardItem, at spot: CGPoint, toward head: CGPoint) {
        var made: String?
        board.together { b in
            guard let note = b.addNote("", at: Self.noteOrigin(touching: head, awayFrom: spot)) else { return }
            made = note.id
            if b.connect(source.id, note.id,
                         fromAt: source.takesPin ? BoardLink.spot(spot, in: source.frame) : nil) == nil {
                made = nil
            }
        }
        if let made { beginEditing(made) }
    }

    /// Where a new note goes so that *tip* is on its edge, the note lying on the
    /// far side from *other*: the arrow meets the note where it was let go, and
    /// the note never covers what the arrow points at.
    static func noteOrigin(touching tip: CGPoint, awayFrom other: CGPoint) -> CGPoint {
        let size = BoardItem.noteSize
        let length = hypot(tip.x - other.x, tip.y - other.y)
        guard length > 0 else { return CGPoint(x: tip.x - size.width / 2, y: tip.y - size.height / 2) }
        let dx = (tip.x - other.x) / length, dy = (tip.y - other.y) / length
        let reach = min(dx == 0 ? .infinity : size.width / 2 / abs(dx),
                        dy == 0 ? .infinity : size.height / 2 / abs(dy))
        return CGPoint(x: tip.x + dx * reach - size.width / 2, y: tip.y + dy * reach - size.height / 2)
    }

    // MARK: viewport

    mutating func zoom(by factor: Double, about anchor: CGPoint) {
        viewport.zoom(by: factor, about: anchor)
    }

    mutating func pan(by delta: CGSize) {
        viewport.pan(by: delta)
    }

    /// Show the whole board in a view of *size*; a blank one is shown with its
    /// origin in the middle, where a first note or view lands.
    mutating func fit(in size: CGSize) {
        canvasSize = size
        if let view = focusedView {
            // The whole window, under the controls: the view is the window.
            viewport = .fitting(view.frame, in: size, maximum: BoardViewport.maximumScale)
            return
        }
        let open = insets.open(size)
        guard let clip = board.clip else {
            viewport = BoardViewport()
            viewport.origin = CGPoint(x: -open.midX, y: -open.midY)
            return
        }
        viewport = .fitting(clip, in: open.size)
        viewport.origin.x -= open.minX / viewport.scale
        viewport.origin.y -= open.minY / viewport.scale
    }

    /// The middle of the part of the board not under the controls, in board points.
    func openCentre(of size: CGSize) -> CGPoint {
        let open = insets.open(size)
        return viewport.toBoard(CGPoint(x: open.midX, y: open.midY))
    }

    /// Move the view, if it has to, so all of *frame* is on screen in a view of
    /// *size*: what was just added is never added out of sight.
    mutating func reveal(_ frame: CGRect, in size: CGSize) {
        let open = insets.open(size)
        let shown = CGRect(x: viewport.origin.x + open.minX / viewport.scale,
                           y: viewport.origin.y + open.minY / viewport.scale,
                           width: open.width / viewport.scale, height: open.height / viewport.scale)
        guard !shown.contains(frame.insetBy(dx: -20, dy: -40)) else { return }
        if frame.width > shown.width * 0.9 || frame.height > shown.height * 0.9 {
            viewport = .fitting(frame.insetBy(dx: -40, dy: -60), in: open.size)
            viewport.origin.x -= open.minX / viewport.scale
            viewport.origin.y -= open.minY / viewport.scale
        } else {
            viewport.origin = CGPoint(x: frame.midX - shown.width / 2 - open.minX / viewport.scale,
                                      y: frame.midY - shown.height / 2 - open.minY / viewport.scale)
        }
    }

    // MARK: changing the board

    /// A new note whose top-left corner is at *origin*, selected and ready to be
    /// typed in. A note left blank stays on the board (it is the user's, to
    /// fill in later); it is only not sent, as it states nothing. Nil when the
    /// board is full.
    @discardableResult
    mutating func addNote(at origin: CGPoint) -> BoardItem? {
        guard focused == nil else { return nil }
        commitEditing()
        guard let note = board.addNote("", at: origin) else { return nil }
        selection = .item(note.id)
        beginEditing(note.id)
        return note
    }

    /// The first free place for something of *size* in the middle of the open
    /// part of the screen: moved down and across while another item sits
    /// exactly there, so a second add does not hide the first.
    private func freeOrigin(for size: CGSize, visible: CGSize) -> CGPoint {
        let centre = openCentre(of: visible)
        var origin = CGPoint(x: centre.x - size.width / 2, y: centre.y - size.height / 2)
        while board.items.contains(where: { $0.x == origin.x && $0.y == origin.y }) {
            origin.x += Self.stagger
            origin.y += Self.stagger
        }
        return origin
    }

    /// A photo already copied into the board's folder (`BoardPhotos`), centred on
    /// *point* (a drop) or in the middle of the screen, selected. Nil when the
    /// board is full.
    @discardableResult
    mutating func addPhoto(_ file: String, size: CGSize, at point: CGPoint? = nil,
                           visible: CGSize) -> BoardItem? {
        guard focused == nil else { return nil }
        commitEditing()
        let origin = point.map { CGPoint(x: $0.x - size.width / 2, y: $0.y - size.height / 2) }
            ?? freeOrigin(for: size, visible: visible)
        let photo = BoardItem.photo(file, at: origin, size: size)
        guard board.add(photo) else { return nil }
        tool = .select
        selection = .item(photo.id)
        return photo
    }

    /// The Note button: a note at the middle of what is on screen (a view of
    /// *visible* points), moved down and across while another sits exactly there,
    /// so a second press does not hide the first.
    @discardableResult
    mutating func addNoteAtCentre(of visible: CGSize) -> BoardItem? {
        guard focused == nil else { return nil }
        let origin = freeOrigin(for: BoardItem.noteSize, visible: visible)
        tool = .select
        return addNote(at: origin)
    }

    /// Add View: a view of the design called *title*, beside the last view (so
    /// views line up like the views on a drawing), or in the middle of the
    /// screen for the first; selected and on screen. The cursor stays the tool:
    /// double-click the view, or choose the pen, to draw in it.
    @discardableResult
    mutating func addView(_ title: String, background: String? = nil, part: BoardPartRef? = nil,
                          model: BoardModel? = nil,
                          size: CGSize = BoardItem.viewSize, visible: CGSize) -> BoardItem? {
        guard focused == nil else { return nil }
        commitEditing()
        let origin: CGPoint
        if let last = views.last {
            origin = CGPoint(x: last.frame.maxX + Self.viewGap, y: last.y)
        } else {
            let centre = openCentre(of: visible)
            origin = CGPoint(x: centre.x - size.width / 2, y: centre.y - size.height / 2)
        }
        guard let view = board.addView(title, at: origin, size: size, background: background, part: part,
                                       model: model)
        else { return nil }
        selection = .item(view.id)
        tool = .select
        reveal(view.frame, in: visible)
        return view
    }

    /// ⌘N in the board window: a note in the middle of the screen, open to
    /// type in. A view that fills the window is put back first, so it is seen.
    @discardableResult
    mutating func newNote(visible: CGSize) -> BoardItem? {
        unfocus()
        return addNoteAtCentre(of: visible)
    }

    /// Name the selected view.
    @discardableResult
    mutating func setViewTitle(_ title: String) -> Bool {
        guard case .item(let id) = selection else { return false }
        return board.setViewTitle(id, title)
    }

    /// Return on a selected note: type in it, as a double-click does. False
    /// when what is selected is not one note.
    @discardableResult
    mutating func editSelectedNote() -> Bool {
        if cropping != nil {
            finishCrop()                   // Return keeps the crop
            return true
        }
        if editing == nil, let (view, element) = selectedElement, element.kind == .text || element.kind == .dimension {
            beginEditing(element: element.id, in: view.id)
            return true
        }
        if editing == nil, let item = selectedItem, item.isSection || item.isComment {
            beginWords(item.id)
            return true
        }
        guard editing == nil, let note = selectedItem, note.kind == .note else { return false }
        beginEditing(note.id)
        return true
    }

    // MARK: typing on a selected note

    /// The note that typing goes to: the one being typed in, else the one
    /// selected on its own (typing on it opens it). Keys are its words, never
    /// the tools' letters.
    var typingNote: BoardItem? {
        if case .note(let id) = editing { return shown.item(id) }
        if editing == nil, case .item(let id) = selection, let note = shown.item(id), note.kind == .note {
            return note
        }
        return nil
    }

    /// *text* typed into the note that typing goes to, opening it first. For a
    /// key that reached the board because the field did not have the focus.
    /// False when no note is selected.
    @discardableResult
    mutating func type(_ text: String) -> Bool {
        guard let note = typingNote else { return false }
        if editingNote == nil { beginEditing(note.id) }
        editText = Board.oneLine(editText + text)
        return true
    }

    /// Backspace in a note being typed in, for a key the field did not get: the
    /// last character goes. False when no note is being typed in (then Delete
    /// is the board's: it takes what is selected).
    @discardableResult
    mutating func backspace() -> Bool {
        guard editingNote != nil else { return false }
        if !editText.isEmpty { editText.removeLast() }
        return true
    }

    mutating func beginEditing(_ id: String) {
        commitEditing()
        guard let note = board.item(id), note.kind == .note else { return }
        editing = .note(id)
        editText = note.text ?? ""
        selection = .item(id)
    }

    /// Take the typed words into the board: one undo step, or none when they
    /// are what the note already said (a note left blank stays blank, and stays).
    mutating func commitEditing() {
        if case .words(let id) = editing {
            editing = nil
            let words = Board.oneLine(editText).trimmingCharacters(in: .whitespaces)
            guard let item = board.item(id) else { return }
            if item.isComment, words.isEmpty {
                // A comment with nothing to say is resolved.
                board.delete(id)
                if selectedIDs.contains(id) { selection = nil }
            } else if item.isView {
                board.renameView(id, words)
            } else if !words.isEmpty {
                board.setWords(id, words)
            }
            return
        }
        if case .newComment(let at, let on) = editing {
            editing = nil
            let words = Board.oneLine(editText).trimmingCharacters(in: .whitespaces)
            let comment = BoardItem.comment(words, at: at, on: on)
            if !words.isEmpty, board.add(comment) { selection = .item(comment.id) }
            return
        }
        if case .partName(let view, let id) = editing {
            // The part is renamed on every mark of it; an empty name lets this mark go.
            editing = nil
            selection = .element(view: view, id: id)
            namePart(editText)
            return
        }
        if case .element(let view, var element, let isNew) = editing {
            editing = nil
            element.text = Board.oneLine(editText).trimmingCharacters(in: .whitespaces)
            if isNew {
                // A text box with no words is not kept.
                if board.sketch(view, { $0.add(element) }) { selection = .element(view: view, id: element.id) }
            } else if element.kind == .text, element.text.isEmpty {
                board.sketch(view) { $0.remove(element.id) }
                selection = onView(view)
            } else {
                board.sketch(view) { $0.replace(element) }
            }
            return
        }
        guard case .note(let id) = editing else { return }
        editing = nil
        let words = Board.oneLine(editText), frame = board.item(id)?.frame
        board.together { b in
            b.setText(id, words)
            // A note grows to show all its words; it never shrinks on its own.
            if let frame, let needed = Self.grown(frame, for: words) { b.resize(id, to: needed) }
        }
    }

    /// How a note's height is measured (`BoardRender.noteHeight`).
    static var measureNote: @MainActor (String, Double) -> Double = BoardRender.noteHeight

    /// *frame* made tall enough for *words*, or nil when it already is.
    static func grown(_ frame: CGRect, for words: String) -> CGRect? {
        let needed = measureNote(words, frame.width)
        guard needed > frame.height + 0.5 else { return nil }
        return CGRect(x: frame.minX, y: frame.minY, width: frame.width, height: needed)
    }

    /// The note being typed in as it is drawn: as tall as the words so far.
    var editingFrame: CGRect? {
        guard let id = editingNote, let frame = shown.item(id)?.frame else { return nil }
        return Self.grown(frame, for: Board.oneLine(editText)) ?? frame
    }

    /// Escape while typing: the words typed are thrown away and the note keeps
    /// what it said before.
    mutating func cancelEditing() {
        if case .words = editing {
            editing = nil
            return
        }
        if case .newComment = editing {
            editing = nil
            return
        }
        if case .element = editing {
            editing = nil
            return
        }
        if case .partName = editing {
            editing = nil
            return
        }
        guard case .note(let id) = editing else { return }
        editing = nil
        editText = board.item(id)?.text ?? ""
    }

    /// Delete: the selected items and their lines (ONE step), or the selected line.
    @discardableResult
    mutating func deleteSelection() -> Bool {
        finishCrop()
        guard editing == nil, let selection else { return false }
        let done: Bool
        switch selection {
        case .item, .items:
            let ids = selectedIDs
            done = board.delete(ids)
        case .link(let id):
            done = board.disconnect(id)
        case .element(let view, let id):
            done = board.sketch(view) { $0.remove(id) }
            if done { self.selection = onView(view) }
            return done
        }
        if done { self.selection = nil }
        return done
    }

    // MARK: cropping

    /// Crop photo *id*: the whole picture shows faintly around the part kept.
    mutating func beginCrop(_ id: String) {
        commitEditing()
        finishCrop()
        guard let photo = board.item(id), photo.kind == .photo else { return }
        tool = .select
        selection = .item(id)
        cropping = Cropping(id: id, full: photo.uncroppedFrame, rect: photo.frame)
    }

    /// Keep the crop: ONE step, or none when it did not change.
    mutating func finishCrop() {
        guard let c = cropping else { return }
        cropping = nil
        board.setCrop(c.id, frame: c.rect, crop: BoardItem.crop(showing: c.rect, of: c.full))
    }

    /// The whole picture again, while cropping.
    mutating func uncrop() {
        guard var c = cropping else { return }
        c.rect = c.full
        cropping = c
    }

    // MARK: arranging

    /// Move what is selected by (*dx*, *dy*) board points: an arrow key.
    @discardableResult
    mutating func nudge(_ dx: Double, _ dy: Double) -> Bool {
        if editing == nil, let (view, element) = selectedElement {
            let scale = Self.pageScale(of: view)
            let moved = Self.moved(element, by: CGSize(width: dx / scale, height: dy / scale), in: view)
            return board.sketch(view.id) { $0.replace(moved) }
        }
        guard editing == nil, cropping == nil, !selectedIDs.isEmpty else { return false }
        return board.move(board.moving(selectedIDs), by: CGSize(width: dx, height: dy))
    }

    /// What is selected, for the clipboard; nil when nothing is.
    func copySelection() -> BoardClip? {
        let ids = selectedIDs
        return ids.isEmpty ? nil : board.clip(ids)
    }

    /// A copy was made: the next paste lands just beside the originals.
    mutating func copied() {
        pasteRun = 0
    }

    /// Cut: the clipboard gets what is selected, and the board loses it. The
    /// next paste puts it back where it was.
    mutating func cut() -> BoardClip? {
        guard let clip = copySelection(), deleteSelection() else { return nil }
        pasteRun = -1
        return clip
    }

    /// Paste *clip*: copies a little further on each time, selected. False
    /// when the board has no room for all of it.
    @discardableResult
    mutating func paste(_ clip: BoardClip) -> Bool {
        guard focused == nil else { return false }
        commitEditing()
        finishCrop()
        pasteRun += 1
        let step = Self.stagger * Double(pasteRun)
        guard let copies = board.paste(clip, offset: CGSize(width: step, height: step)) else { return false }
        tool = .select
        selection = .of(copies)
        return true
    }

    /// ⌘D: copies of what is selected, just beside it, selected.
    @discardableResult
    mutating func duplicate() -> Bool {
        let ids = selectedIDs
        guard editing == nil, !ids.isEmpty,
              let copies = board.paste(board.clip(ids), offset: CGSize(width: Self.stagger, height: Self.stagger))
        else { return false }
        selection = .of(copies)
        return true
    }

    /// Text pasted onto the board: a note that says it, in the middle of the
    /// screen (a view of *visible* points). Nil for no words or a full board.
    @discardableResult
    mutating func pasteText(_ text: String, visible: CGSize) -> BoardItem? {
        let words = Board.oneLine(text.trimmingCharacters(in: .whitespacesAndNewlines))
        guard !words.isEmpty, focused == nil else { return nil }
        commitEditing()
        finishCrop()
        let origin = freeOrigin(for: BoardItem.noteSize, visible: visible)
        var made: BoardItem?
        board.together { b in
            guard let note = b.addNote(words, at: origin) else { return }
            made = note
            if let grown = Self.grown(note.frame, for: words) { b.resize(note.id, to: grown) }
        }
        if let made { selection = .item(made.id) }
        return made
    }

    @discardableResult
    mutating func bringToFront() -> Bool { board.bringToFront(selectedIDs) }

    @discardableResult
    mutating func sendToBack() -> Bool { board.sendToBack(selectedIDs) }

    @discardableResult
    mutating func align(_ edge: BoardAlignment) -> Bool { board.align(selectedIDs, edge) }

    @discardableResult
    mutating func distribute(horizontal: Bool) -> Bool { board.distribute(selectedIDs, horizontal: horizontal) }

    /// A right-click: what it is on becomes the selection (unless it is
    /// already part of it), so the menu acts on what was clicked.
    mutating func selectForMenu(at screen: CGPoint) {
        commitEditing()
        guard focused == nil else { return }
        let point = viewport.toBoard(screen)
        if let link = board.link(near: point, reach: Board.linkReach / viewport.scale, pointed: true) {
            selection = .link(link.id)
        } else if let item = board.item(at: point) {
            if !selectedIDs.contains(item.id) { selection = .item(item.id) }
        } else if let link = board.link(near: point, reach: Board.linkReach / viewport.scale) {
            selection = .link(link.id)
        }
    }

    mutating func undo() {
        finishCrop()
        commitEditing()
        guard board.undo() else { return }
        repairSelection()
    }

    mutating func redo() {
        finishCrop()
        commitEditing()
        guard board.redo() else { return }
        repairSelection()
    }

    /// The selection, the connection under way, after a change that may have
    /// taken what they pointed at.
    private mutating func repairSelection() {
        if focused != nil, focusedView == nil { unfocus() }
        switch selection {
        case .item(let id) where board.item(id) == nil: selection = nil
        case .items(let ids): selection = .of(ids.filter { board.item($0) != nil })
        case .link(let id) where !board.links.contains { $0.id == id }: selection = nil
        case .element(let view, let id) where board.item(view)?.sketch?.element(id) == nil:
            selection = board.item(view) == nil ? nil : .item(view)
        default: break
        }
    }

    /// Paint the selected notes: ONE step however many.
    @discardableResult
    mutating func setColour(_ colour: BoardItem.Colour) -> Bool {
        let ids = selectedIDs
        return board.together { b in
            for id in ids { b.setColour(id, colour) }
        }
    }

    /// Every item, selected: what ⌘A does.
    mutating func selectAll() {
        commitEditing()
        guard focused == nil else { return }
        selection = .of(board.items.map(\.id))
    }

    /// Point the selected line one way, or neither.
    @discardableResult
    mutating func setArrow(_ arrow: Bool) -> Bool {
        guard case .link(let id) = selection else { return false }
        return board.setArrow(id, arrow)
    }
}
