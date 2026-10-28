import CoreGraphics
import Foundation

// MARK: - The board, as data
//
// A whiteboard for a design (CANVAS_BOARD.md): sticky notes, lines between
// things, and room for photos, parts of the design, library parts and sketches.
// Like `CanvasDocument` it is plain `Codable` values with no view in them, so it
// tests without a window and the same board draws the same pixels on screen and
// in the PNG that goes to the pipeline (`BoardRender`).
//
// The Codable keys ARE the JSON of CANVAS_BOARD.md section 3 and are sent to the
// pipeline as `input.board`, so a key renamed here is a key `board.py` silently
// does not read. Coordinates are board points: origin top-left, y down, as on
// the canvas. Array order is stacking order.

struct BoardItem: Identifiable, Codable, Hashable {
    /// `note` and `drawing` (a view of the design, sketched on the board) are
    /// drawn and edited; the others decode and round-trip so a board that holds
    /// them is not damaged by saving it.
    enum Kind: String, Codable, CaseIterable {
        case note, photo, part, library, drawing
    }

    /// The four a note can be. Colour is for the user: it carries no meaning for
    /// the agent, and the agent is not told it does.
    enum Colour: String, Codable, CaseIterable {
        case yellow, pink, green, blue
    }

    static let noteSize = CGSize(width: 200, height: 120)
    /// A new view of the design: the size of a canvas page at half scale, so a
    /// stroke is as thick on the board as it was on the old sketch sheet.
    static let viewSize = CGSize(width: 400, height: 300)
    /// Smaller than this is not an item anyone can find again on the board.
    static let minimumSide = 24.0

    /// A string, as in the JSON: `board.py` de-duplicates ids and a `drawing`
    /// item names a `CanvasDocument` by its id.
    var id: String
    var kind: Kind
    var x: Double
    var y: Double
    var w: Double
    var h: Double
    var text: String?
    var colour: Colour?
    /// A photo's file NAME in the board's folder, never a path.
    var file: String?
    var caption: String?
    var source: String?
    var researched: Bool?
    /// A `part` item: a body of the design, by the name the app keeps.
    var name: String?
    /// A `library` item: the library id and nothing else (no dimension is stored
    /// on the board).
    var partID: String?
    /// A `drawing` item: the `CanvasDocument` id.
    var canvas: String?
    /// A `drawing` item: which view of the design it is ("Top", "Front"). It is
    /// what the agent is told the sketch is (`board.py` reads `title`).
    var viewTitle: String?
    /// A `drawing` item: the strokes themselves. Kept in the app's store with the
    /// board so ONE undo history covers notes and strokes; never sent as words
    /// (`Board.wire` takes it out), only drawn into the picture.
    var sketch: CanvasDocument?

    private enum CodingKeys: String, CodingKey {
        case id, kind, x, y, w, h, text, colour, file, caption, source, researched, name
        case partID = "part_id"
        case canvas
        case viewTitle = "title"
        case sketch
    }

    init(id: String = UUID().uuidString, kind: Kind, x: Double, y: Double, w: Double, h: Double) {
        self.id = id
        self.kind = kind
        self.x = x
        self.y = y
        self.w = w
        self.h = h
    }

    static func note(_ text: String, at origin: CGPoint, colour: Colour = .yellow) -> BoardItem {
        var item = BoardItem(kind: .note, x: origin.x, y: origin.y,
                             w: noteSize.width, h: noteSize.height)
        item.text = text
        item.colour = colour
        return item
    }

    /// A view of the design to sketch in, *size* board points, with *background*
    /// (a render of the part, to draw over) underneath when given.
    static func view(_ title: String, at origin: CGPoint, size: CGSize = viewSize,
                     background: String? = nil) -> BoardItem {
        let sketch = CanvasDocument(mode: .sketch, title: title, width: size.width,
                                    height: size.height, backgroundImage: background)
        var item = BoardItem(kind: .drawing, x: origin.x, y: origin.y, w: size.width, h: size.height)
        item.canvas = sketch.id.uuidString
        item.viewTitle = title
        item.sketch = sketch
        return item
    }

    var isView: Bool { kind == .drawing && sketch != nil }

    /// A photo the user put on the board: a file NAME in the board's photo
    /// folder (`BoardPhotos`), never a path, shown *size* board points.
    static func photo(_ file: String, at origin: CGPoint, size: CGSize) -> BoardItem {
        var item = BoardItem(kind: .photo, x: origin.x, y: origin.y, w: size.width, h: size.height)
        item.file = file
        return item
    }

    /// Resized by its corner, it keeps its proportions: a view's sketch and a
    /// photo are never stretched.
    var keepsProportions: Bool { isView || kind == .photo }

    /// A view with nothing drawn in it and nothing underneath says nothing.
    var isEmptyView: Bool {
        guard kind == .drawing, let sketch else { return false }
        return sketch.isBlank && sketch.backgroundImage == nil
    }

    var frame: CGRect { CGRect(x: x, y: y, width: w, height: h) }
    var centre: CGPoint { CGPoint(x: x + w / 2, y: y + h / 2) }

    /// What the item says, for the picture and for a hit test's sake: a note's
    /// words, else the caption or name the user gave it.
    var title: String {
        switch kind {
        case .note: return text ?? ""
        case .photo: return caption ?? ""
        case .part: return name ?? ""
        case .library: return partID ?? ""
        case .drawing: return viewTitle ?? ""
        }
    }
}

/// A line between two items. `arrow` says direction (from to to); `label` is
/// optional text on the line.
struct BoardLink: Identifiable, Codable, Hashable {
    var id: String
    var from: String
    var to: String
    var label: String
    var arrow: Bool

    init(id: String = UUID().uuidString, from: String, to: String, label: String = "", arrow: Bool = true) {
        self.id = id
        self.from = from
        self.to = to
        self.label = label
        self.arrow = arrow
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decode(String.self, forKey: .id)
        from = try c.decode(String.self, forKey: .from)
        to = try c.decode(String.self, forKey: .to)
        label = try c.decodeIfPresent(String.self, forKey: .label) ?? ""
        arrow = try c.decodeIfPresent(Bool.self, forKey: .arrow) ?? true
    }
}

struct Board: Codable, Hashable {
    static let currentFormat = 1
    /// The caps of CANVAS_BOARD.md section 6.1, which `board.normalize` applies
    /// too: one board cannot make a message unbounded. Adding past them is
    /// refused here so the user is never told about a note the model did not see.
    static let maxItems = 40
    static let maxLinks = 60
    /// Room kept around the items in the picture.
    static let margin = 40.0
    /// How close, in board points, a click must be to a line to pick it.
    static let linkReach = 8.0
    /// What `board.normalize` keeps of a note (`NOTE_CHARS`): one line, this
    /// long. Clipped here too, so the user never types words the agent is not
    /// sent.
    static let maxNoteCharacters = 160

    var format = Board.currentFormat
    private(set) var items: [BoardItem] = []
    private(set) var links: [BoardLink] = []

    // History is deliberately not saved, as for a canvas: a reopened board
    // starts with a clean undo.
    private struct Snapshot: Hashable {
        var items: [BoardItem]
        var links: [BoardLink]
    }
    private var undoStack: [Snapshot] = []
    private var redoStack: [Snapshot] = []

    private enum CodingKeys: String, CodingKey {
        case format, items, links
    }

    init() {}

    /// A saved board is repaired rather than refused: a link to an item that is
    /// not there, a link from an item to itself, a second link joining the same
    /// pair, and an item whose id is already taken are dropped, as `board.py`
    /// drops them on its side.
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        format = try c.decodeIfPresent(Int.self, forKey: .format) ?? Board.currentFormat
        var seen = Set<String>()
        items = (try c.decodeIfPresent([BoardItem].self, forKey: .items) ?? [])
            .filter { seen.insert($0.id).inserted }
        var joined = Set<Set<String>>()
        links = (try c.decodeIfPresent([BoardLink].self, forKey: .links) ?? []).filter {
            seen.contains($0.from) && seen.contains($0.to) && $0.from != $0.to
                && joined.insert([$0.from, $0.to]).inserted
        }
    }

    /// Nothing on it. A board with no items sends nothing, and opening and
    /// closing one changes nothing (CANVAS.md's cancel rule).
    var isBlank: Bool { items.isEmpty }
    var canUndo: Bool { !undoStack.isEmpty }
    var canRedo: Bool { !redoStack.isEmpty }

    func item(_ id: String) -> BoardItem? { items.first { $0.id == id } }

    // MARK: changing it (each is ONE undo step, or none when it changed nothing)

    /// Add *item*; false (and no undo step) when the board is full, the id is
    /// taken, or the item has no size to speak of.
    @discardableResult
    mutating func add(_ item: BoardItem) -> Bool {
        guard items.count < Board.maxItems, self.item(item.id) == nil,
              item.w >= BoardItem.minimumSide, item.h >= BoardItem.minimumSide,
              item.x.isFinite, item.y.isFinite else { return false }
        commit { $0.items.append(item) }
        return true
    }

    /// A new note with *text* whose top-left corner is at *origin*.
    @discardableResult
    mutating func addNote(_ text: String = "", at origin: CGPoint,
                          colour: BoardItem.Colour = .yellow) -> BoardItem? {
        let note = BoardItem.note(text, at: origin, colour: colour)
        return add(note) ? note : nil
    }

    /// Move *id* so its top-left corner is at *origin*. A drag is ONE step: the
    /// view moves the item as it goes and commits once, where it was let go.
    @discardableResult
    mutating func move(_ id: String, to origin: CGPoint) -> Bool {
        guard let i = items.firstIndex(where: { $0.id == id }), origin.x.isFinite, origin.y.isFinite,
              items[i].x != origin.x || items[i].y != origin.y else { return false }
        commit { $0.items[i].x = origin.x; $0.items[i].y = origin.y }
        return true
    }

    /// Change a note's words; false for an item that is not a note or says the
    /// same already. The words are what the agent reads: one line (a newline is
    /// a space) and at most `maxNoteCharacters`, as `board.normalize` keeps them.
    @discardableResult
    mutating func setText(_ id: String, _ text: String) -> Bool {
        let kept = Board.oneLine(text)
        guard let i = items.firstIndex(where: { $0.id == id }), items[i].kind == .note,
              items[i].text != kept else { return false }
        commit { $0.items[i].text = kept }
        return true
    }

    static func oneLine(_ text: String) -> String {
        String(text.components(separatedBy: .newlines).joined(separator: " ")
            .prefix(maxNoteCharacters))
    }

    /// Give *id* a new rectangle (a resize, or a move and resize in one). Refused,
    /// with no undo step, when it is smaller than `BoardItem.minimumSide` on a
    /// side, not a number, or the same as it was.
    @discardableResult
    mutating func resize(_ id: String, to frame: CGRect) -> Bool {
        guard let i = items.firstIndex(where: { $0.id == id }),
              [frame.minX, frame.minY, frame.width, frame.height].allSatisfy(\.isFinite),
              frame.width >= BoardItem.minimumSide, frame.height >= BoardItem.minimumSide,
              items[i].frame != frame else { return false }
        commit {
            $0.items[i].x = frame.minX
            $0.items[i].y = frame.minY
            $0.items[i].w = frame.width
            $0.items[i].h = frame.height
        }
        return true
    }

    /// Add a view of the design whose top-left corner is at *origin*.
    @discardableResult
    mutating func addView(_ title: String, at origin: CGPoint, size: CGSize = BoardItem.viewSize,
                          background: String? = nil) -> BoardItem? {
        let view = BoardItem.view(title, at: origin, size: size, background: background)
        return add(view) ? view : nil
    }

    /// Change the strokes of view *id*: ONE undo step of the board's, or none
    /// when *change* changed nothing (a click that drew nothing, an eraser that
    /// touched nothing).
    @discardableResult
    mutating func sketch(_ id: String, _ change: (inout CanvasDocument) -> Bool) -> Bool {
        guard let i = items.firstIndex(where: { $0.id == id }), var document = items[i].sketch,
              change(&document) else { return false }
        commit { $0.items[i].sketch = document }
        return true
    }

    /// Say which view of the design *id* is.
    @discardableResult
    mutating func setViewTitle(_ id: String, _ title: String) -> Bool {
        let kept = String(title.trimmingCharacters(in: .whitespacesAndNewlines).prefix(40))
        guard let i = items.firstIndex(where: { $0.id == id }), items[i].isView,
              items[i].viewTitle != kept else { return false }
        commit {
            $0.items[i].viewTitle = kept
            $0.items[i].sketch?.title = kept
        }
        return true
    }

    /// Whether line *id* points from its first item to its second.
    @discardableResult
    mutating func setArrow(_ id: String, _ arrow: Bool) -> Bool {
        guard let i = links.firstIndex(where: { $0.id == id }), links[i].arrow != arrow else { return false }
        commit { $0.links[i].arrow = arrow }
        return true
    }

    /// The board as it is kept: without the views nobody drew in (and their
    /// lines), as a sketch page with nothing on it was never kept. No history.
    var withoutEmptyViews: Board {
        var kept = Board()
        let empty = Set(items.filter(\.isEmptyView).map(\.id))
        kept.items = items.filter { !empty.contains($0.id) }
        kept.links = links.filter { !empty.contains($0.from) && !empty.contains($0.to) }
        return kept
    }

    @discardableResult
    mutating func setColour(_ id: String, _ colour: BoardItem.Colour) -> Bool {
        guard let i = items.firstIndex(where: { $0.id == id }), items[i].kind == .note,
              items[i].colour != colour else { return false }
        commit { $0.items[i].colour = colour }
        return true
    }

    /// Take *id* off the board, and every line that joined it.
    @discardableResult
    mutating func delete(_ id: String) -> Bool {
        guard item(id) != nil else { return false }
        commit {
            $0.items.removeAll { $0.id == id }
            $0.links.removeAll { $0.from == id || $0.to == id }
        }
        return true
    }

    /// Join two items. Refused (nil, no undo step) for an item to itself, an
    /// item that is not there, a pair already joined (in either direction: a
    /// link says THESE TWO go together), and a full board.
    @discardableResult
    mutating func connect(_ from: String, _ to: String, label: String = "",
                          arrow: Bool = true) -> BoardLink? {
        guard from != to, item(from) != nil, item(to) != nil, links.count < Board.maxLinks,
              !links.contains(where: { Set([$0.from, $0.to]) == [from, to] }) else { return nil }
        let link = BoardLink(from: from, to: to, label: label, arrow: arrow)
        commit { $0.links.append(link) }
        return link
    }

    @discardableResult
    mutating func disconnect(_ id: String) -> Bool {
        guard links.contains(where: { $0.id == id }) else { return false }
        commit { $0.links.removeAll { $0.id == id } }
        return true
    }

    @discardableResult
    mutating func undo() -> Bool {
        guard let before = undoStack.popLast() else { return false }
        redoStack.append(snapshot)
        restore(before)
        return true
    }

    @discardableResult
    mutating func redo() -> Bool {
        guard let after = redoStack.popLast() else { return false }
        undoStack.append(snapshot)
        restore(after)
        return true
    }

    private var snapshot: Snapshot { Snapshot(items: items, links: links) }

    private mutating func restore(_ snapshot: Snapshot) {
        items = snapshot.items
        links = snapshot.links
    }

    private mutating func commit(_ change: (inout Snapshot) -> Void) {
        undoStack.append(snapshot)
        redoStack.removeAll()
        var next = snapshot
        change(&next)
        restore(next)
    }

    // MARK: where things are

    /// The topmost item under *point* (the last in the array), or nil.
    func item(at point: CGPoint) -> BoardItem? {
        items.last { $0.frame.contains(point) }
    }

    /// The line nearest *point* within `linkReach`, or nil. An item is picked
    /// before a line by whoever calls both, so a line drawn under a note does not
    /// take the click.
    func link(near point: CGPoint, reach: Double = Board.linkReach) -> BoardLink? {
        links.compactMap { link -> (BoardLink, Double)? in
            guard let (a, b) = ends(of: link) else { return nil }
            let d = BoardGeometry.distance(from: point, toSegment: a, b)
            return d <= reach ? (link, d) : nil
        }.min { $0.1 < $1.1 }?.0
    }

    /// Where *link* is drawn: from where the line between the two centres leaves
    /// the first item to where it enters the second. Computed from the items as
    /// they are NOW, so a line follows its notes when they move. Nil when an end
    /// is missing, or the two overlap (or all but touch): there is no line to draw.
    func ends(of link: BoardLink) -> (CGPoint, CGPoint)? {
        guard let a = item(link.from), let b = item(link.to), !a.frame.intersects(b.frame) else { return nil }
        let start = BoardGeometry.edge(of: a.frame, toward: b.centre)
        let end = BoardGeometry.edge(of: b.frame, toward: a.centre)
        return CanvasElement.gap(start, end) >= CanvasElement.minimumExtent ? (start, end) : nil
    }

    /// The items' bounding box plus a margin: the part of the board the picture
    /// shows. Nil for a blank board.
    var clip: CGRect? {
        guard let first = items.first else { return nil }
        return items.dropFirst().reduce(first.frame) { $0.union($1.frame) }
            .insetBy(dx: -Board.margin, dy: -Board.margin)
    }
}

enum BoardGeometry {
    /// Where the ray from *rect*'s centre toward *target* leaves *rect*.
    static func edge(of rect: CGRect, toward target: CGPoint) -> CGPoint {
        let centre = CGPoint(x: rect.midX, y: rect.midY)
        let dx = target.x - centre.x, dy = target.y - centre.y
        guard dx != 0 || dy != 0 else { return centre }
        let sx = dx == 0 ? Double.infinity : (rect.width / 2) / abs(dx)
        let sy = dy == 0 ? Double.infinity : (rect.height / 2) / abs(dy)
        let t = min(sx, sy)
        return CGPoint(x: centre.x + dx * t, y: centre.y + dy * t)
    }

    static func distance(from p: CGPoint, toSegment a: CGPoint, _ b: CGPoint) -> Double {
        let dx = b.x - a.x, dy = b.y - a.y
        let lengthSquared = dx * dx + dy * dy
        guard lengthSquared > 0 else { return CanvasElement.gap(p, a) }
        let t = max(0, min(1, ((p.x - a.x) * dx + (p.y - a.y) * dy) / lengthSquared))
        return CanvasElement.gap(p, CGPoint(x: a.x + t * dx, y: a.y + t * dy))
    }
}

// MARK: - What part of the board is on screen

/// The window onto the board: which board point is at the view's top-left
/// corner, and how many screen points one board point takes. A pure value, so
/// pan, zoom and "which board point did the user click" are tested without a
/// window; the gestures that drive it are slice 3.
struct BoardViewport: Equatable {
    static let minimumScale = 0.25
    static let maximumScale = 4.0

    /// The board point shown at the view's top-left corner.
    var origin = CGPoint.zero
    var scale = 1.0 {
        didSet { scale = min(max(scale, Self.minimumScale), Self.maximumScale) }
    }

    func toBoard(_ screen: CGPoint) -> CGPoint {
        CGPoint(x: origin.x + screen.x / scale, y: origin.y + screen.y / scale)
    }

    func toScreen(_ board: CGPoint) -> CGPoint {
        CGPoint(x: (board.x - origin.x) * scale, y: (board.y - origin.y) * scale)
    }

    /// Drag the background by *delta* screen points: the board follows the hand.
    mutating func pan(by delta: CGSize) {
        origin.x -= delta.width / scale
        origin.y -= delta.height / scale
    }

    /// Scale by *factor* about the screen point *anchor*, which stays over the
    /// same board point (the pointer, for pinch and scroll).
    mutating func zoom(by factor: Double, about anchor: CGPoint) {
        let before = toBoard(anchor)
        scale *= factor
        origin = CGPoint(x: before.x - anchor.x / scale, y: before.y - anchor.y / scale)
    }

    /// The viewport that shows all of *rect* centred in a view of *size*, never
    /// above 1:1 (a lone note is not blown up to fill the window).
    static func fitting(_ rect: CGRect, in size: CGSize) -> BoardViewport {
        var viewport = BoardViewport()
        guard rect.width > 0, rect.height > 0, size.width > 0, size.height > 0 else { return viewport }
        viewport.scale = min(1, size.width / rect.width, size.height / rect.height)
        viewport.origin = CGPoint(x: rect.midX - size.width / viewport.scale / 2,
                                  y: rect.midY - size.height / viewport.scale / 2)
        return viewport
    }
}
