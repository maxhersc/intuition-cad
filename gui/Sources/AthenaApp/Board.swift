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
        /// A named area drawn round things that go together, as in Figma: under
        /// everything, and what lies in it moves with it.
        case section
        /// A remark pinned to a place on the board, or to the item there, as
        /// in Figma: over everything.
        case comment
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
    /// The part of a photo shown, as fractions of the picture (x, y, width,
    /// height in 0...1); nil for all of it. Only the picture shows it: the
    /// words never mention a crop.
    var crop: CGRect?
    var caption: String?
    var source: String?
    var researched: Bool?
    /// A `part` item: a body of the design, by the name the app keeps. A view
    /// of the part as built: the one body it shows, nil for the whole part.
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
    /// A `drawing` item that is a 3D model of a part in the project: the mesh
    /// it is drawn from and the way it is turned. The app's alone, never sent
    /// (`Board.wire` takes it out): the agent is sent the picture.
    var model: BoardModel?
    /// A `comment`: the item it is pinned to, which it moves with; nil for one
    /// on the open board.
    var on: String?

    private enum CodingKeys: String, CodingKey {
        case id, kind, x, y, w, h, text, colour, file, crop, caption, source, researched, name
        case partID = "part_id"
        case canvas
        case viewTitle = "title"
        case sketch, model, on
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
    /// (a picture of the part, to draw over) underneath when given. Over a
    /// picture the strokes are marks, in the mark's red, as on a render marked
    /// up; *part* says which part the picture is of.
    static func view(_ title: String, at origin: CGPoint, size: CGSize = viewSize,
                     background: String? = nil, part: BoardPartRef? = nil, model: BoardModel? = nil) -> BoardItem {
        let sketch = CanvasDocument(mode: background == nil ? .sketch : .annotate, title: title,
                                    width: size.width, height: size.height, backgroundImage: background)
        var item = BoardItem(kind: .drawing, x: origin.x, y: origin.y, w: size.width, h: size.height)
        item.canvas = sketch.id.uuidString
        item.viewTitle = title
        item.sketch = sketch
        if let part {
            item.sketch?.millimetresPerPoint = part.millimetresPerPoint
            item.source = part.design == nil ? BoardPartRef.session : BoardPartRef.project
            item.caption = part.design
            item.name = part.body
        }
        item.model = model
        return item
    }

    var isView: Bool { kind == .drawing && sketch != nil }

    /// A new section, and the side of a comment's pin.
    static let sectionSize = CGSize(width: 480, height: 320)
    static let commentSide = 28.0
    /// Room left round what a section is drawn round, and above it for its name.
    static let sectionMargin = 40.0
    static let sectionTop = 64.0

    /// A section called *title*, filling *frame*.
    static func section(_ title: String, frame: CGRect) -> BoardItem {
        var item = BoardItem(kind: .section, x: frame.minX, y: frame.minY, w: frame.width, h: frame.height)
        item.viewTitle = title
        return item
    }

    /// A comment saying *text* whose pin points at *point*, pinned to item *on*.
    static func comment(_ text: String, at point: CGPoint, on: String?) -> BoardItem {
        var item = BoardItem(kind: .comment, x: point.x, y: point.y - commentSide,
                             w: commentSide, h: commentSide)
        item.text = text
        item.on = on
        return item
    }

    var isSection: Bool { kind == .section }
    var isComment: Bool { kind == .comment }
    /// Where a comment points: the bottom left corner of its pin.
    var pin: CGPoint { CGPoint(x: x, y: y + h) }

    /// Sections lie under everything and comments over everything, whatever
    /// order the rest are stacked in.
    var layer: Int { isSection ? 0 : isComment ? 2 : 1 }

    /// A 3D model of a part, turned with two fingers.
    var isModel: Bool { isView && model != nil }

    /// A new 3D model: square, so the part fits whichever way it is turned.
    static let modelSize = CGSize(width: 320, height: 320)

    /// A view whose picture is the real part (this design's, or another
    /// design's in the project), not a sketch: its name is the direction it
    /// was drawn from, so the "View of the design" menu does not rename it.
    var showsPart: Bool {
        kind == .drawing && (source == BoardPartRef.session || source == BoardPartRef.project)
    }

    /// What is written above a view: its name, then the body or the other
    /// design it shows ("Top · Lid", "Front · Bracket").
    var heading: String {
        guard showsPart else { return title }
        // A model is named after its design: its body is all there is to add.
        if isModel { return ([title] + [name].compactMap { $0 }.filter { !$0.isEmpty }).joined(separator: " · ") }
        return ([title] + [name, caption].compactMap { $0 }.filter { !$0.isEmpty }).joined(separator: " · ")
    }

    /// Where a pointed arrow lands on this item can be pinned: a spot on a view
    /// or a photo. A note is pointed at as a whole, from its edge.
    var takesPin: Bool { isView || kind == .photo || kind == .part || kind == .library }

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
        case .note, .comment: return text ?? ""
        case .section: return viewTitle ?? ""
        case .photo: return caption ?? ""
        case .part: return name ?? ""
        case .library: return partID ?? ""
        case .drawing: return viewTitle ?? ""
        }
    }
}

/// Which real part a view's picture shows: this design's (`design` nil) or
/// another design's in the project, whole or one body. Said to the agent as the
/// item's `source`, `caption` and `name` (`board.py`).
struct BoardPartRef: Equatable, Hashable {
    static let session = "session"
    static let project = "project"

    /// Another design's name; nil for this design.
    var design: String?
    /// One body; nil for the whole part.
    var body: String?
    /// Millimetres of the part per point of the view's page, for a picture
    /// taken square on an axis: what lets a dimension on it measure itself.
    var millimetresPerPoint: Double?
}

/// Where on an item a line drawn from one of its dots meets it: the middle of
/// one of its sides, as in Figma and FigJam. Only how the line is DRAWN; the
/// agent is told what points at what, not which side.
enum BoardSide: String, Codable, CaseIterable {
    case top, right, bottom, left

    /// The middle of this side of *frame*.
    func point(of frame: CGRect) -> CGPoint {
        switch self {
        case .top: CGPoint(x: frame.midX, y: frame.minY)
        case .right: CGPoint(x: frame.maxX, y: frame.midY)
        case .bottom: CGPoint(x: frame.midX, y: frame.maxY)
        case .left: CGPoint(x: frame.minX, y: frame.midY)
        }
    }

    /// Out of the item, one unit.
    var outward: CGVector {
        switch self {
        case .top: CGVector(dx: 0, dy: -1)
        case .right: CGVector(dx: 1, dy: 0)
        case .bottom: CGVector(dx: 0, dy: 1)
        case .left: CGVector(dx: -1, dy: 0)
        }
    }

    /// Where this side's dot sits: *gap* out from the middle of the side.
    func dot(of frame: CGRect, gap: Double) -> CGPoint {
        let p = point(of: frame)
        return CGPoint(x: p.x + outward.dx * gap, y: p.y + outward.dy * gap)
    }

    /// The side of *frame* whose middle is nearest *point*.
    static func nearest(to point: CGPoint, of frame: CGRect) -> BoardSide {
        allCases.min { CanvasElement.gap($0.point(of: frame), point) < CanvasElement.gap($1.point(of: frame), point) }!
    }

    /// The side of an item that faces *point* from its middle *centre*: the way
    /// a line toward *point* would leave it.
    static func facing(_ point: CGPoint, from centre: CGPoint) -> BoardSide {
        let dx = point.x - centre.x, dy = point.y - centre.y
        if abs(dx) >= abs(dy) { return dx >= 0 ? .right : .left }
        return dy >= 0 ? .bottom : .top
    }

    var opposite: BoardSide {
        switch self {
        case .top: .bottom
        case .right: .left
        case .bottom: .top
        case .left: .right
        }
    }
}

/// A line between two items. `arrow` says direction (from to to); `label` is
/// optional text on the line. A line drawn from an item's dot runs from the
/// middle of one side (`fromSide`) to the middle of a side of the other
/// (`toSide`), and follows them when they move. A POINTED line (drawn with the arrow tool) also
/// says where on an item it lands: `fromAt` and `toAt` are a spot as a
/// fraction of the item's frame (0...1 across and down), so the arrow keeps
/// pointing at the same detail of a view when the view is moved or resized.
/// A pointed line is drawn over the items, never under them.
struct BoardLink: Identifiable, Codable, Hashable {
    var id: String
    var from: String
    var to: String
    var label: String
    var arrow: Bool
    var fromAt: CGPoint?
    var toAt: CGPoint?
    var fromSide: BoardSide?
    var toSide: BoardSide?

    private enum CodingKeys: String, CodingKey {
        case id, from, to, label, arrow
        case fromAt = "from_at"
        case toAt = "to_at"
        case fromSide = "from_side"
        case toSide = "to_side"
    }

    init(id: String = UUID().uuidString, from: String, to: String, label: String = "", arrow: Bool = true,
         fromAt: CGPoint? = nil, toAt: CGPoint? = nil, fromSide: BoardSide? = nil, toSide: BoardSide? = nil) {
        self.id = id
        self.from = from
        self.to = to
        self.label = label
        self.arrow = arrow
        self.fromAt = fromAt.flatMap(Self.spot)
        self.toAt = toAt.flatMap(Self.spot)
        self.fromSide = fromSide
        self.toSide = toSide
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decode(String.self, forKey: .id)
        from = try c.decode(String.self, forKey: .from)
        to = try c.decode(String.self, forKey: .to)
        label = try c.decodeIfPresent(String.self, forKey: .label) ?? ""
        arrow = try c.decodeIfPresent(Bool.self, forKey: .arrow) ?? true
        fromAt = (try? c.decodeIfPresent(CGPoint.self, forKey: .fromAt)).flatMap { $0 }.flatMap(Self.spot)
        toAt = (try? c.decodeIfPresent(CGPoint.self, forKey: .toAt)).flatMap { $0 }.flatMap(Self.spot)
        fromSide = (try? c.decodeIfPresent(BoardSide.self, forKey: .fromSide)).flatMap { $0 }
        toSide = (try? c.decodeIfPresent(BoardSide.self, forKey: .toSide)).flatMap { $0 }
    }

    var isPointed: Bool { fromAt != nil || toAt != nil }

    /// A spot inside an item, or nil for one that is not a number.
    static func spot(_ p: CGPoint) -> CGPoint? {
        guard p.x.isFinite, p.y.isFinite else { return nil }
        return CGPoint(x: min(max(p.x, 0), 1), y: min(max(p.y, 0), 1))
    }

    /// *point* on the board as a spot of *frame*.
    static func spot(_ point: CGPoint, in frame: CGRect) -> CGPoint? {
        guard frame.width > 0, frame.height > 0 else { return nil }
        return spot(CGPoint(x: (point.x - frame.minX) / frame.width, y: (point.y - frame.minY) / frame.height))
    }

    /// Where spot *s* of *frame* is on the board.
    static func point(_ s: CGPoint, in frame: CGRect) -> CGPoint {
        CGPoint(x: frame.minX + s.x * frame.width, y: frame.minY + s.y * frame.height)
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
    /// Which board of the design this is: 1 for the first, 2 for the second.
    /// The default name is "Board" and this number, and it never changes, so
    /// deleting a board does not rename the others. The model owns it (the
    /// window's editor never sets it).
    var number = 1
    /// A name the user typed; nil is the default, "Board <number>". Never sent
    /// to the agent.
    var name: String?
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
        case format, items, links, number, name
    }

    init() {}

    init(number: Int, name: String? = nil) {
        self.number = number
        self.name = name
    }

    /// What the title bar shows: the typed name, else "Board 2".
    var displayName: String {
        let typed = name?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        return typed.isEmpty ? "Board \(number)" : typed
    }

    /// A saved board is repaired rather than refused: a link to an item that is
    /// not there, a link from an item to itself, a second plain link joining the
    /// same pair, and an item whose id is already taken are dropped, as `board.py`
    /// drops them on its side. Pointed lines may join one pair more than once:
    /// a note can point at two holes in the same view.
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        format = try c.decodeIfPresent(Int.self, forKey: .format) ?? Board.currentFormat
        number = max(1, try c.decodeIfPresent(Int.self, forKey: .number) ?? 1)
        name = try c.decodeIfPresent(String.self, forKey: .name)
        var seen = Set<String>()
        items = Board.layered((try c.decodeIfPresent([BoardItem].self, forKey: .items) ?? [])
            .filter { seen.insert($0.id).inserted })
        var joined = Set<Set<String>>()
        var ids = Set<String>()
        links = (try c.decodeIfPresent([BoardLink].self, forKey: .links) ?? []).filter {
            seen.contains($0.from) && seen.contains($0.to) && $0.from != $0.to
                && ids.insert($0.id).inserted
                && ($0.isPointed || joined.insert([$0.from, $0.to]).inserted)
        }
    }

    /// `number` and `name` are written only when they are not the defaults, so
    /// the keys of CANVAS_BOARD.md section 3 are unchanged for a first board.
    func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: CodingKeys.self)
        try c.encode(format, forKey: .format)
        try c.encode(items, forKey: .items)
        try c.encode(links, forKey: .links)
        if number != 1 { try c.encode(number, forKey: .number) }
        try c.encodeIfPresent(name, forKey: .name)
    }

    /// Nothing on it. A board with no items sends nothing, and opening and
    /// closing one changes nothing (CANVAS.md's cancel rule).
    var isBlank: Bool { items.isEmpty }
    var canUndo: Bool { !undoStack.isEmpty }
    var canRedo: Bool { !redoStack.isEmpty }

    func item(_ id: String) -> BoardItem? { items.first { $0.id == id } }

    /// Only item *id*, with no lines: what a view opened to fill the window draws.
    func showing(only id: String) -> Board {
        var only = self
        only.items = items.filter { $0.id == id }
        only.links = []
        return only
    }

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

    /// Move every item in *ids* by *delta* together: ONE step, as one drag.
    @discardableResult
    mutating func move(_ ids: [String], by delta: CGSize) -> Bool {
        let moving = Set(ids)
        guard delta.width.isFinite, delta.height.isFinite, delta != .zero,
              items.contains(where: { moving.contains($0.id) }) else { return false }
        commit {
            for i in $0.items.indices where moving.contains($0.items[i].id) {
                $0.items[i].x += delta.width
                $0.items[i].y += delta.height
            }
        }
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
                          background: String? = nil, part: BoardPartRef? = nil,
                          model: BoardModel? = nil) -> BoardItem? {
        let view = BoardItem.view(title, at: origin, size: size, background: background, part: part, model: model)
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

    /// Model *id* drawn facing *toward*, as *picture*: how it is DRAWN while it
    /// turns, so it is no undo step.
    mutating func turn(_ id: String, toward: SIMD3<Double>, zoom: Double? = nil, pan: SIMD2<Double>? = nil,
                       picture: String) {
        guard let i = items.firstIndex(where: { $0.id == id }), items[i].isModel else { return }
        items[i].model?.toward = [toward.x, toward.y, toward.z]
        if let zoom { items[i].model?.zoom = zoom }
        if let pan { items[i].model?.pan = [pan.x, pan.y] }
        items[i].sketch?.backgroundImage = picture
    }

    /// Model *id* left facing *toward*, drawn *zoom* times closer (nil: as it
    /// was), with *picture* its picture: ONE step.
    @discardableResult
    mutating func turnModel(_ id: String, toward: SIMD3<Double>, zoom: Double? = nil, pan: SIMD2<Double>? = nil,
                            picture: String) -> Bool {
        guard let i = items.firstIndex(where: { $0.id == id }), items[i].isModel else { return false }
        var next = items[i]
        next.model?.toward = [toward.x, toward.y, toward.z]
        if let zoom { next.model?.zoom = zoom }
        if let pan { next.model?.pan = [pan.x, pan.y] }
        next.sketch?.backgroundImage = picture
        guard next != items[i] else { return false }
        commit { $0.items[i] = next }
        return true
    }

    /// Which labels of view *id* are drawn on top and left out (`CanvasDocument.raisedLabel`,
    /// `hiddenTag`): how it is DRAWN, so it is no undo step and no change to the board.
    mutating func setLabelState(_ id: String, raised: UUID?, hidden: UUID?) {
        guard let i = items.firstIndex(where: { $0.id == id }), items[i].sketch != nil else { return }
        items[i].sketch?.raisedLabel = raised
        items[i].sketch?.hiddenTag = hidden
    }

    /// Say which view of the design *id* is.
    @discardableResult
    mutating func setViewTitle(_ id: String, _ title: String) -> Bool {
        let kept = String(title.trimmingCharacters(in: .whitespacesAndNewlines).prefix(40))
        guard let i = items.firstIndex(where: { $0.id == id }), items[i].isView, !items[i].showsPart,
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
        delete([id])
    }

    /// Take every item in *ids* off the board, with their lines: ONE step.
    @discardableResult
    mutating func delete(_ ids: [String]) -> Bool {
        let gone = Set(ids)
        guard items.contains(where: { gone.contains($0.id) }) else { return false }
        commit {
            $0.items.removeAll { gone.contains($0.id) }
            $0.links.removeAll { gone.contains($0.from) || gone.contains($0.to) }
            // A comment on something taken away stays where it was, on the board.
            for i in $0.items.indices where $0.items[i].on.map(gone.contains) == true { $0.items[i].on = nil }
        }
        return true
    }

    /// Join two items. Refused (nil, no undo step) for an item to itself, an
    /// item that is not there, a full board, and a plain line between a pair
    /// already joined plainly (in either direction: a link says THESE TWO go
    /// together). A pointed line (*fromAt* or *toAt*, spots of the items' frames)
    /// says WHERE, so two of them may join one pair.
    @discardableResult
    mutating func connect(_ from: String, _ to: String, label: String = "", arrow: Bool = true,
                          fromAt: CGPoint? = nil, toAt: CGPoint? = nil,
                          fromSide: BoardSide? = nil, toSide: BoardSide? = nil) -> BoardLink? {
        let link = BoardLink(from: from, to: to, label: label, arrow: arrow, fromAt: fromAt, toAt: toAt,
                             fromSide: fromSide, toSide: toSide)
        guard from != to, item(from) != nil, item(to) != nil, links.count < Board.maxLinks,
              link.isPointed || !links.contains(where: { !$0.isPointed && Set([$0.from, $0.to]) == [from, to] })
        else { return nil }
        commit { $0.links.append(link) }
        return link
    }

    @discardableResult
    mutating func disconnect(_ id: String) -> Bool {
        guard links.contains(where: { $0.id == id }) else { return false }
        commit { $0.links.removeAll { $0.id == id } }
        return true
    }

    /// *ids* first, in that order, then the rest as they were: the stacking
    /// order changed in one step. Ids not on the board are ignored.
    @discardableResult
    mutating func reorder(_ ids: [String]) -> Bool {
        let order = ids.compactMap { id in items.first { $0.id == id } }
        let next = order + items.filter { item in !order.contains { $0.id == item.id } }
        guard next.map(\.id) != items.map(\.id) else { return false }
        commit { $0.items = next }
        return true
    }

    /// Photo *id*'s frame and crop together, as one step.
    @discardableResult
    mutating func reframe(_ id: String, frame: CGRect, crop: CGRect?) -> Bool {
        guard let i = items.firstIndex(where: { $0.id == id }),
              [frame.minX, frame.minY, frame.width, frame.height].allSatisfy(\.isFinite) else { return false }
        commit {
            $0.items[i].x = frame.minX
            $0.items[i].y = frame.minY
            $0.items[i].w = frame.width
            $0.items[i].h = frame.height
            $0.items[i].crop = crop
        }
        return true
    }

    /// Several changes as ONE undo step: *body* changes a copy, and what it
    /// made of the items and lines is taken in one commit. False, and no step,
    /// when it changed nothing.
    @discardableResult
    mutating func together(_ body: (inout Board) -> Void) -> Bool {
        var copy = self
        body(&copy)
        guard copy.items != items || copy.links != links else { return false }
        commit { $0 = Snapshot(items: copy.items, links: copy.links) }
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
        next.items = Board.layered(next.items)
        restore(next)
    }

    /// *items* with the sections first and the comments last, each kind in the
    /// order it had: what is drawn under and over, and picked last and first.
    static func layered(_ items: [BoardItem]) -> [BoardItem] {
        items.enumerated().sorted { ($0.element.layer, $0.offset) < ($1.element.layer, $1.offset) }.map(\.element)
    }

    // MARK: where things are

    /// The topmost item under *point* (the last in the array), or nil. A
    /// section is not: its open space is the board's, as in Figma (it is
    /// picked by its name, `BoardEditor.sectionLabel(at:)`).
    func item(at point: CGPoint) -> BoardItem? {
        items.last { !$0.isSection && $0.frame.contains(point) }
    }

    /// Every item *rect* touches, in stacking order: what a selection box
    /// takes. A section only when the box takes all of it.
    func items(touching rect: CGRect) -> [BoardItem] {
        items.filter { $0.isSection ? rect.contains($0.frame) : $0.frame.intersects(rect) }
    }

    /// Each comment's number, 1 up, top to bottom then left to right: the order
    /// `board.py` labels them C1, C2..., so the pin and the words agree.
    var commentNumbers: [String: Int] {
        let comments = items.enumerated().filter { $0.element.isComment }
            .sorted { ($0.element.y, $0.element.x, $0.offset) < ($1.element.y, $1.element.x, $1.offset) }
        return Dictionary(uniqueKeysWithValues: comments.enumerated().map { ($0.element.element.id, $0.offset + 1) })
    }

    /// What lies in section *id*: every other item whose middle is inside it
    /// (a section, all of it), and the comments pinned to those.
    func contents(of id: String) -> [String] {
        guard let section = item(id), section.isSection else { return [] }
        return items.filter { other in
            other.id != id && (other.isSection ? section.frame.contains(other.frame)
                                                : section.frame.contains(other.centre))
        }.map(\.id)
    }

    /// *ids* and everything that goes where they go: what lies in each section
    /// among them, and every comment pinned to one of them.
    func moving(_ ids: [String]) -> [String] {
        var all = ids
        for id in ids where item(id)?.isSection == true {
            for inside in contents(of: id) where !all.contains(inside) { all.append(inside) }
        }
        let set = Set(all)
        for comment in items where comment.isComment && !set.contains(comment.id) {
            if let on = comment.on, set.contains(on) { all.append(comment.id) }
        }
        return all
    }

    /// The item a comment whose pin points at *point* is pinned to: the topmost
    /// there that is not a section or a comment.
    func pinTarget(at point: CGPoint) -> String? {
        items.last { !$0.isSection && !$0.isComment && $0.frame.contains(point) }?.id
    }

    /// Pin each comment in *ids* to what is under its pin now: ONE step, or
    /// none when nothing changed.
    @discardableResult
    mutating func repin(_ ids: [String]) -> Bool {
        let changes = ids.compactMap { id -> (Int, String?)? in
            guard let i = items.firstIndex(where: { $0.id == id }), items[i].isComment else { return nil }
            let target = pinTarget(at: items[i].pin)
            return target == items[i].on ? nil : (i, target)
        }
        guard !changes.isEmpty else { return false }
        commit { for (i, target) in changes { $0.items[i].on = target } }
        return true
    }

    /// A section's name or a comment's words: ONE step, or none when they say
    /// the same already. One line, as a note's.
    @discardableResult
    mutating func setWords(_ id: String, _ words: String) -> Bool {
        let kept = Board.oneLine(words)
        guard let i = items.firstIndex(where: { $0.id == id }), items[i].isSection || items[i].isComment,
              items[i].title != kept else { return false }
        commit {
            if $0.items[i].isSection { $0.items[i].viewTitle = kept } else { $0.items[i].text = kept }
        }
        return true
    }

    /// The line nearest *point* within `linkReach`, or nil; with *pointed*, only
    /// the lines of that kind. A pointed line is drawn over the items and is
    /// picked before them; a plain one is drawn under them and an item is picked
    /// first, so a line under a note does not take the click.
    func link(near point: CGPoint, reach: Double = Board.linkReach, pointed: Bool? = nil) -> BoardLink? {
        links.compactMap { link -> (BoardLink, Double)? in
            guard pointed == nil || link.isPointed == pointed, let path = route(of: link) else { return nil }
            let d = BoardRoute.distance(from: point, to: path)
            return d <= reach ? (link, d) : nil
        }.min { $0.1 < $1.1 }?.0
    }

    /// Where *link* is drawn: from where the line between the two centres leaves
    /// the first item to where it enters the second. Computed from the items as
    /// they are NOW, so a line follows its notes when they move. Nil when an end
    /// is missing, or the two overlap (or all but touch): there is no line to draw.
    /// A pinned end is the spot itself, and an end that is not pinned is where
    /// the line toward the other end leaves its item; the two may overlap, as an
    /// arrow lies over the view it points into.
    func ends(of link: BoardLink) -> (CGPoint, CGPoint)? {
        guard let a = item(link.from), let b = item(link.to) else { return nil }
        if link.fromSide != nil || link.toSide != nil, !link.isPointed {
            // Drawn from a dot: side to side, wherever the two are.
            let start = link.fromSide?.point(of: a.frame)
                ?? BoardGeometry.edge(of: a.frame, toward: link.toSide?.point(of: b.frame) ?? b.centre)
            let end = link.toSide?.point(of: b.frame) ?? BoardGeometry.edge(of: b.frame, toward: start)
            return CanvasElement.gap(start, end) >= CanvasElement.minimumExtent ? (start, end) : nil
        }
        guard link.isPointed else {
            guard !a.frame.intersects(b.frame) else { return nil }
            let start = BoardGeometry.edge(of: a.frame, toward: b.centre)
            let end = BoardGeometry.edge(of: b.frame, toward: a.centre)
            return CanvasElement.gap(start, end) >= CanvasElement.minimumExtent ? (start, end) : nil
        }
        // A tail from a dot starts at that side's middle; either end may be a
        // spot, and the line is not drawn through an end that is neither.
        let pinA = link.fromAt.map { BoardLink.point($0, in: a.frame) } ?? link.fromSide?.point(of: a.frame)
        let pinB = link.toAt.map { BoardLink.point($0, in: b.frame) } ?? link.toSide?.point(of: b.frame)
        let start = pinA ?? BoardGeometry.edge(of: a.frame, toward: pinB ?? b.centre)
        let end = pinB ?? BoardGeometry.edge(of: b.frame, toward: pinA ?? a.centre)
        return CanvasElement.gap(start, end) >= CanvasElement.minimumExtent ? (start, end) : nil
    }

    /// The corners of the line drawn for *link*. One that came out of a dot goes
    /// as Figma's connectors do: straight out of its side, round at right
    /// angles, straight into the side it lands on (a side not chosen is the one
    /// facing the other end). Any other is the straight line `ends(of:)` gives.
    func route(of link: BoardLink) -> [CGPoint]? {
        guard let (first, last) = ends(of: link) else { return nil }
        // Out of a dot, pointing at a spot: straight out of the side, then over to it.
        if link.isPointed, let side = link.fromSide, link.fromAt == nil, link.toAt != nil {
            let path = BoardRoute.elbow(from: first, leaving: side, to: last, arriving: nil)
            return path.count > 1 ? path : [first, last]
        }
        guard !link.isPointed, link.fromSide != nil || link.toSide != nil,
              let a = item(link.from), let b = item(link.to) else { return [first, last] }
        let leaving = link.fromSide ?? BoardSide.facing(link.toSide?.point(of: b.frame) ?? b.centre, from: a.centre)
        let start = leaving.point(of: a.frame)
        let arriving = link.toSide ?? BoardSide.facing(start, from: b.centre)
        let path = BoardRoute.elbow(from: start, leaving: leaving, to: arriving.point(of: b.frame),
                                    arriving: arriving)
        return path.count > 1 ? path : [first, last]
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
    /// above 1:1 (a lone note is not blown up to fill the window) unless a
    /// larger *maximum* is given (a view opened to fill the window).
    static func fitting(_ rect: CGRect, in size: CGSize, maximum: Double = 1) -> BoardViewport {
        var viewport = BoardViewport()
        guard rect.width > 0, rect.height > 0, size.width > 0, size.height > 0 else { return viewport }
        viewport.scale = min(maximum, size.width / rect.width, size.height / rect.height)
        viewport.origin = CGPoint(x: rect.midX - size.width / viewport.scale / 2,
                                  y: rect.midY - size.height / viewport.scale / 2)
        return viewport
    }
}
