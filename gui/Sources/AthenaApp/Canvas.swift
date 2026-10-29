import CoreGraphics
import Foundation

// MARK: - The canvas, as data
//
// A drawing the user makes to show what they want (CANVAS.md). It is plain
// `Codable` values with no view in them, so it tests without a window and the
// same document draws the same pixels on screen and in the PNG that goes to the
// pipeline (`CanvasRender`).
//
// Coordinates are canvas points: origin top-left, y down, one unit per point of
// the document's own `width` x `height`. Nothing here knows a screen scale.

struct CanvasPoint: Codable, Hashable {
    var x: Double
    var y: Double

    init(_ x: Double, _ y: Double) { self.x = x; self.y = y }
    init(_ point: CGPoint) { x = point.x; y = point.y }
    var cg: CGPoint { CGPoint(x: x, y: y) }
}

/// What the canvas is for. It decides the pipeline's wording (`imageKind`),
/// what is underneath, and the ink colour.
enum CanvasMode: String, Codable, CaseIterable {
    /// A blank page: the drawing IS the brief.
    case sketch
    /// The part's own render underneath, with marks that say where a change goes.
    case annotate

    /// The `image_kind` the bridge sends (`pipeline.IMAGE_KINDS`).
    var imageKind: String { self == .sketch ? "sketch" : "annotation" }
}

enum CanvasTool: String, Codable, CaseIterable, Identifiable {
    case pen, line, rectangle, ellipse, arrow, text, dimension, eraser
    var id: String { rawValue }
}

/// The colours a mark can be given: Apple's system colours, by name. A
/// colour says WHICH PART a mark is: marks of the same colour are the same part
/// of the design, in every view (`BoardModel.wire` sends it so, and the agent is
/// told). The values are fixed, not the system's (which shift with the
/// appearance), so a board is the same picture on every Mac and in the PNG the
/// agent is sent.
enum MarkColour: String, Codable, CaseIterable, Identifiable {
    case red, orange, yellow, green, mint, teal, cyan, blue, indigo, purple, pink, brown, gray

    var id: String { rawValue }

    /// Apple's light-appearance system colour of that name (sRGB, 0...255).
    private var rgb: (Double, Double, Double) {
        switch self {
        case .red: (255, 59, 48)
        case .orange: (255, 149, 0)
        case .yellow: (255, 204, 0)
        case .green: (52, 199, 89)
        case .mint: (0, 199, 190)
        case .teal: (48, 176, 199)
        case .cyan: (50, 173, 230)
        case .blue: (0, 122, 255)
        case .indigo: (88, 86, 214)
        case .purple: (175, 82, 222)
        case .pink: (255, 45, 85)
        case .brown: (162, 132, 94)
        case .gray: (142, 142, 147)
        }
    }

    var cgColor: CGColor {
        CGColor(srgbRed: rgb.0 / 255, green: rgb.1 / 255, blue: rgb.2 / 255, alpha: 1)
    }
}

/// How a coloured mark is drawn. `filled` is the part as you would see it: a
/// solid line, and a shape filled in. `lines` is something INTERNAL (inside the
/// part, not seen from outside in that view): a dashed line, and a shape
/// hatched with lines instead of filled.
enum MarkFill: String, Codable, CaseIterable, Identifiable {
    case filled = "fill"
    case lines

    var id: String { rawValue }

    var title: String { self == .filled ? "Filled" : "Lines" }
}

struct CanvasElement: Identifiable, Codable, Hashable {
    enum Kind: String, Codable {
        /// `dimension`: a measured distance between its two points, with
        /// `text` the value the user gave it (empty: the measurement, when
        /// the page has a scale, else a question).
        case pen, line, rectangle, ellipse, arrow, text, dimension
    }

    var id = UUID()
    var kind: Kind
    /// A pen's whole path; a shape's two corners (or ends); a label's origin.
    var points: [CanvasPoint]
    var text: String = ""
    /// Which part this mark is (marks of one colour are one part), or none.
    var colour: MarkColour?
    /// Filled in (nil too) or drawn as lines (internal); see `MarkFill`.
    var fill: MarkFill?

    /// Drawn as lines: something inside the part, not seen from outside.
    var isInternal: Bool { fill == .lines }

    /// A pen stroke is long enough to see, a shape has two distinct corners, a
    /// label has words. A click that moved nothing draws nothing, so it is not
    /// an undo step either.
    var isDrawable: Bool {
        switch kind {
        case .pen:
            return !points.isEmpty
        case .line, .arrow, .rectangle, .ellipse, .dimension:
            guard points.count == 2 else { return false }
            return Self.gap(points[0].cg, points[1].cg) >= Self.minimumExtent
        case .text:
            return points.count == 1
                && !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
        }
    }

    static let minimumExtent = 3.0

    /// How far *point* is from the drawn element, in canvas points; 0 on it.
    /// The eraser uses it, so a thin line is as easy to hit as a filled one.
    func distance(to point: CGPoint) -> Double {
        let p = points.map(\.cg)
        switch kind {
        case .pen:
            if p.count == 1 { return Self.gap(point, p[0]) }
            return Self.nearest(point, along: p)
        case .line, .arrow:
            guard p.count == 2 else { return .infinity }
            return Self.distance(from: point, toSegment: p[0], p[1])
        case .dimension:
            guard p.count == 2 else { return .infinity }
            // The line, or the value written beside it.
            let label = dimensionLabelCentre
            let box = CGRect(x: label.x - CanvasStyle.textWidth(text.isEmpty ? "00 mm" : text) / 2,
                             y: label.y - CanvasStyle.textHeight / 2,
                             width: CanvasStyle.textWidth(text.isEmpty ? "00 mm" : text),
                             height: CanvasStyle.textHeight)
            let dx = max(box.minX - point.x, 0, point.x - box.maxX)
            let dy = max(box.minY - point.y, 0, point.y - box.maxY)
            return min(Self.distance(from: point, toSegment: p[0], p[1]), (dx * dx + dy * dy).squareRoot())
        case .rectangle:
            guard p.count == 2 else { return .infinity }
            let (a, b) = (p[0], p[1])
            let corners = [a, CGPoint(x: b.x, y: a.y), b, CGPoint(x: a.x, y: b.y), a]
            return Self.nearest(point, along: corners)
        case .ellipse:
            guard p.count == 2 else { return .infinity }
            let centre = CGPoint(x: (p[0].x + p[1].x) / 2, y: (p[0].y + p[1].y) / 2)
            let rx = abs(p[1].x - p[0].x) / 2, ry = abs(p[1].y - p[0].y) / 2
            let steps = 48
            let ring = (0...steps).map { i -> CGPoint in
                let t = Double(i) / Double(steps) * 2 * .pi
                return CGPoint(x: centre.x + rx * cos(t), y: centre.y + ry * sin(t))
            }
            return Self.nearest(point, along: ring)
        case .text:
            guard let origin = p.first else { return .infinity }
            let box = CGRect(x: origin.x, y: origin.y,
                             width: CanvasStyle.textWidth(text),
                             height: CanvasStyle.textHeight)
            let dx = max(box.minX - point.x, 0, point.x - box.maxX)
            let dy = max(box.minY - point.y, 0, point.y - box.maxY)
            return (dx * dx + dy * dy).squareRoot()
        }
    }

    // MARK: dimensions

    /// How far the value is written from a dimension's line, beside its middle.
    static let dimensionLabelOffset = 16.0

    /// Where a dimension's value is written: beside the middle of its line, on
    /// the side above it (or left of a vertical one).
    var dimensionLabelCentre: CGPoint {
        guard points.count == 2 else { return points.first?.cg ?? .zero }
        let a = points[0].cg, b = points[1].cg
        let length = max(Self.gap(a, b), 0.001)
        var nx = -(b.y - a.y) / length, ny = (b.x - a.x) / length
        if ny > 0 || (ny == 0 && nx > 0) { nx = -nx; ny = -ny }       // up, or to the left
        return CGPoint(x: (a.x + b.x) / 2 + nx * Self.dimensionLabelOffset,
                       y: (a.y + b.y) / 2 + ny * Self.dimensionLabelOffset)
    }

    /// The real distance a dimension spans on a page whose points are
    /// *millimetresPerPoint* each; nil without a scale or for another kind.
    func measuredMillimetres(_ millimetresPerPoint: Double?) -> Double? {
        guard kind == .dimension, points.count == 2, let millimetresPerPoint else { return nil }
        return Self.gap(points[0].cg, points[1].cg) * millimetresPerPoint
    }

    /// The angle a dimension's line makes with the page's horizontal, in
    /// degrees, 0 up to (not including) 180 and counter-clockwise as on paper
    /// (the page's y runs down): a dimension has no direction, so 0 and 180
    /// are one. Nil for another kind.
    var dimensionAngle: Double? {
        guard kind == .dimension, points.count == 2 else { return nil }
        let degrees = atan2(-(points[1].y - points[0].y), points[1].x - points[0].x) * 180 / .pi
        let folded = (degrees.truncatingRemainder(dividingBy: 180) + 180).truncatingRemainder(dividingBy: 180)
        return abs(folded - 180) < 0.05 ? 0 : folded
    }

    /// A dimension that runs neither across nor up: its angle is part of
    /// what it says.
    var isOblique: Bool {
        guard let angle = dimensionAngle else { return false }
        return min(angle, abs(angle - 90), 180 - angle) > 0.5
    }

    /// "30°": a tenth of a degree, no trailing zero.
    static func degrees(_ value: Double) -> String {
        let rounded = (value * 10).rounded() / 10
        return rounded == rounded.rounded() ? "\(Int(rounded))°" : String(format: "%.1f°", rounded)
    }

    /// What a dimension says: the value the user gave it, else what it
    /// measures, else a question mark (a distance the user wants and has not
    /// given); and, when it runs at a slant, its angle ("40 mm ∠ 30°").
    func dimensionLabel(_ millimetresPerPoint: Double?) -> String {
        let given = text.trimmingCharacters(in: .whitespacesAndNewlines)
        let value = !given.isEmpty ? given
            : measuredMillimetres(millimetresPerPoint).map(Self.millimetres) ?? "?"
        guard isOblique, let angle = dimensionAngle else { return value }
        return "\(value) ∠ \(Self.degrees(angle))"
    }

    /// "40 mm", "12.5 mm": a tenth of a millimetre, no trailing zero.
    static func millimetres(_ value: Double) -> String {
        let rounded = (value * 10).rounded() / 10
        return rounded == rounded.rounded() ? "\(Int(rounded)) mm" : String(format: "%.1f mm", rounded)
    }

    static func gap(_ a: CGPoint, _ b: CGPoint) -> Double {
        ((a.x - b.x) * (a.x - b.x) + (a.y - b.y) * (a.y - b.y)).squareRoot()
    }

    private static func nearest(_ point: CGPoint, along path: [CGPoint]) -> Double {
        guard path.count > 1 else { return path.first.map { gap(point, $0) } ?? .infinity }
        return zip(path, path.dropFirst())
            .map { distance(from: point, toSegment: $0, $1) }.min() ?? .infinity
    }

    private static func distance(from p: CGPoint, toSegment a: CGPoint, _ b: CGPoint) -> Double {
        let dx = b.x - a.x, dy = b.y - a.y
        let lengthSquared = dx * dx + dy * dy
        guard lengthSquared > 0 else { return gap(p, a) }
        let t = max(0, min(1, ((p.x - a.x) * dx + (p.y - a.y) * dy) / lengthSquared))
        return gap(p, CGPoint(x: a.x + t * dx, y: a.y + t * dy))
    }
}

/// One drawing. A design can hold several (a top view, a side view); the app
/// composes them into one labelled sheet before they reach the pipeline
/// (`CanvasSheet`).
struct CanvasDocument: Identifiable, Codable, Hashable {
    static let defaultWidth = 800.0
    static let defaultHeight = 600.0
    /// How close, in points, the eraser must pass to take an element.
    static let eraserRadius = 10.0

    var id = UUID()
    /// What the view is called on the sheet: "TOP", "SIDE". Empty falls back to
    /// its number.
    var title = ""
    var mode: CanvasMode
    var width: Double
    var height: Double
    /// The render underneath, for `.annotate`. A path rather than pixels: the
    /// app already keeps its own copy of every render.
    var backgroundImage: String?
    /// How many millimetres of the real part one page point is, when the
    /// background is the part seen square on an axis (a board view of the part
    /// as built): what lets a dimension measure itself. Nil otherwise.
    var millimetresPerPoint: Double?
    private(set) var elements: [CanvasElement] = []

    // History is deliberately not saved: a reopened drawing starts with a
    // clean undo, and a saved file does not grow with every stroke ever made.
    private var undoStack: [[CanvasElement]] = []
    private var redoStack: [[CanvasElement]] = []

    private enum CodingKeys: String, CodingKey {
        case id, title, mode, width, height, backgroundImage, millimetresPerPoint, elements
    }

    init(mode: CanvasMode = .sketch, title: String = "",
         width: Double = CanvasDocument.defaultWidth,
         height: Double = CanvasDocument.defaultHeight,
         backgroundImage: String? = nil) {
        self.mode = mode
        self.title = title
        self.width = max(width, 1)
        self.height = max(height, 1)
        self.backgroundImage = backgroundImage
    }

    /// Nothing drawn. An annotation with no marks is just the render again, so
    /// it must not be sent as though the user had said something.
    var isBlank: Bool { elements.isEmpty }
    var canUndo: Bool { !undoStack.isEmpty }
    var canRedo: Bool { !redoStack.isEmpty }

    /// Add *element*; false (and no undo step) when it would draw nothing.
    @discardableResult
    mutating func add(_ element: CanvasElement) -> Bool {
        guard element.isDrawable else { return false }
        commit { $0.append(element) }
        return true
    }

    func element(_ id: UUID) -> CanvasElement? { elements.first { $0.id == id } }

    /// Put *element* in place of the one with its id: ONE undo step, or none
    /// when it is not there, would draw nothing, or is unchanged.
    @discardableResult
    mutating func replace(_ element: CanvasElement) -> Bool {
        guard let i = elements.firstIndex(where: { $0.id == element.id }), element.isDrawable,
              elements[i] != element else { return false }
        commit { $0[i] = element }
        return true
    }

    /// Take element *id* away: ONE undo step.
    @discardableResult
    mutating func remove(_ id: UUID) -> Bool {
        guard elements.contains(where: { $0.id == id }) else { return false }
        commit { $0.removeAll { $0.id == id } }
        return true
    }

    /// Take every element that any of *path*'s points passes within *radius*
    /// of — a whole drag of the eraser, as ONE undo step. True when it removed
    /// anything.
    @discardableResult
    mutating func erase(along path: [CGPoint], radius: Double = CanvasDocument.eraserRadius) -> Bool {
        let hit = Set(elements.filter { element in
            path.contains { element.distance(to: $0) <= radius }
        }.map(\.id))
        guard !hit.isEmpty else { return false }
        commit { $0.removeAll { hit.contains($0.id) } }
        return true
    }

    @discardableResult
    mutating func clear() -> Bool {
        guard !elements.isEmpty else { return false }
        commit { $0.removeAll() }
        return true
    }

    @discardableResult
    mutating func undo() -> Bool {
        guard let before = undoStack.popLast() else { return false }
        redoStack.append(elements)
        elements = before
        return true
    }

    @discardableResult
    mutating func redo() -> Bool {
        guard let after = redoStack.popLast() else { return false }
        undoStack.append(elements)
        elements = after
        return true
    }

    private mutating func commit(_ change: (inout [CanvasElement]) -> Void) {
        undoStack.append(elements)
        redoStack.removeAll()
        change(&elements)
    }
}

/// The few measurements the model and the renderer must agree on.
enum CanvasStyle {
    static let lineWidth = 3.0
    static let textSize = 20.0
    static let textHeight = textSize * 1.3
    /// An estimate, used only to hit-test a label: the real width is the font's.
    static func textWidth(_ text: String) -> Double { Double(text.count) * textSize * 0.6 }
}
