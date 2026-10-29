import AppKit
import CoreGraphics
import Foundation

// MARK: - Where a dimension snaps
//
// A dimension is only as good as where its ends are, so with Auto Align on
// they find what is there: the corner or end of a mark already in the view,
// else an edge of the picture under it (the part as built, a photo), found in
// the picture's own pixels. And its direction locks to across, up, or a
// diagonal when it is drawn close to one, the way a drawing's dimensions run.
// All of it is arithmetic on values and on an edge map, so it is tested
// without a window.

/// How sharply a picture changes at each of its pixels (a Sobel gradient,
/// 0...1): where its edges are. Built once per picture and kept.
struct EdgeMap {
    /// The longest side the map is made at; larger pictures are scaled down.
    static let maxSide = 1000
    /// Weaker than this is texture or shading, not an edge.
    static let threshold: Float = 0.2

    let width: Int
    let height: Int
    let strength: [Float]

    init?(_ image: CGImage) {
        let scale = min(1, Double(Self.maxSide) / Double(max(image.width, image.height)))
        let w = max(Int(Double(image.width) * scale), 3), h = max(Int(Double(image.height) * scale), 3)
        var grey = [UInt8](repeating: 0, count: w * h)
        guard let context = CGContext(data: &grey, width: w, height: h, bitsPerComponent: 8, bytesPerRow: w,
                                      space: CGColorSpaceCreateDeviceGray(),
                                      bitmapInfo: CGImageAlphaInfo.none.rawValue) else { return nil }
        context.setFillColor(CGColor(gray: 1, alpha: 1))
        context.fill(CGRect(x: 0, y: 0, width: w, height: h))
        context.draw(image, in: CGRect(x: 0, y: 0, width: w, height: h))
        // A bitmap context's first row in memory is the picture's top, so y
        // grows downward, as on the page.
        func g(_ x: Int, _ y: Int) -> Float { Float(grey[y * w + x]) / 255 }
        var out = [Float](repeating: 0, count: w * h)
        var top: Float = 0
        for y in 1..<(h - 1) {
            for x in 1..<(w - 1) {
                let gx = (g(x + 1, y - 1) + 2 * g(x + 1, y) + g(x + 1, y + 1))
                    - (g(x - 1, y - 1) + 2 * g(x - 1, y) + g(x - 1, y + 1))
                let gy = (g(x - 1, y + 1) + 2 * g(x, y + 1) + g(x + 1, y + 1))
                    - (g(x - 1, y - 1) + 2 * g(x, y - 1) + g(x + 1, y - 1))
                let m = (gx * gx + gy * gy).squareRoot()
                out[y * w + x] = m
                top = max(top, m)
            }
        }
        if top > 0 { for i in out.indices { out[i] /= top } }
        width = w
        height = h
        strength = out
    }

    func strength(_ x: Int, _ y: Int) -> Float {
        guard x >= 0, y >= 0, x < width, y < height else { return 0 }
        return strength[y * width + x]
    }

    private static var cache: [String: EdgeMap?] = [:]

    /// The map of the picture at *path*, made once; nil when there is none.
    static func of(_ path: String) -> EdgeMap? {
        if let hit = cache[path] { return hit }
        let made = NSImage(contentsOfFile: path)?.cgImage(forProposedRect: nil, context: nil, hints: nil)
            .flatMap(EdgeMap.init)
        if cache.count > 16 { cache.removeAll() }
        cache[path] = made
        return made
    }
}

enum DimensionSnap {
    /// A direction within this many degrees of across, up or a diagonal locks to it.
    static let angleReach = 4.0

    /// The points a mark offers to snap to: ends, corners and middles.
    static func keypoints(_ element: CanvasElement) -> [CGPoint] {
        let p = element.points.map(\.cg)
        switch element.kind {
        case .pen:
            return [p.first, p.last].compactMap { $0 }
        case .line, .arrow, .dimension:
            guard p.count == 2 else { return p }
            return p + [CGPoint(x: (p[0].x + p[1].x) / 2, y: (p[0].y + p[1].y) / 2)]
        case .rectangle:
            guard p.count == 2 else { return p }
            let r = CGRect(x: min(p[0].x, p[1].x), y: min(p[0].y, p[1].y),
                           width: abs(p[1].x - p[0].x), height: abs(p[1].y - p[0].y))
            return [CGPoint(x: r.minX, y: r.minY), CGPoint(x: r.maxX, y: r.minY), CGPoint(x: r.minX, y: r.maxY),
                    CGPoint(x: r.maxX, y: r.maxY), CGPoint(x: r.midX, y: r.midY),
                    CGPoint(x: r.midX, y: r.minY), CGPoint(x: r.midX, y: r.maxY),
                    CGPoint(x: r.minX, y: r.midY), CGPoint(x: r.maxX, y: r.midY)]
        case .ellipse:
            guard p.count == 2 else { return p }
            let r = CGRect(x: min(p[0].x, p[1].x), y: min(p[0].y, p[1].y),
                           width: abs(p[1].x - p[0].x), height: abs(p[1].y - p[0].y))
            return [CGPoint(x: r.midX, y: r.midY), CGPoint(x: r.midX, y: r.minY), CGPoint(x: r.midX, y: r.maxY),
                    CGPoint(x: r.minX, y: r.midY), CGPoint(x: r.maxX, y: r.midY)]
        case .text:
            return []
        }
    }

    /// *end* turned about *start* onto across, up or a diagonal when it is
    /// within `angleReach` of one, its length kept; else *end* itself.
    static func lockAngle(_ end: CGPoint, from start: CGPoint) -> CGPoint {
        let dx = end.x - start.x, dy = end.y - start.y
        let length = (dx * dx + dy * dy).squareRoot()
        guard length > 0 else { return end }
        let angle = atan2(dy, dx) * 180 / .pi
        let nearest = (angle / 45).rounded() * 45
        guard abs(angle - nearest) <= angleReach else { return end }
        let r = nearest * .pi / 180
        return CGPoint(x: start.x + length * cos(r), y: start.y + length * sin(r))
    }

    /// Where *point* (page points) lies in an edge map of a picture drawn
    /// fitted into a page of *page* size, and back.
    struct Fit {
        let origin: CGPoint
        /// Page points per edge-map pixel.
        let scale: Double

        init(map: EdgeMap, page: CGSize) {
            scale = min(page.width / Double(map.width), page.height / Double(map.height))
            origin = CGPoint(x: (page.width - Double(map.width) * scale) / 2,
                             y: (page.height - Double(map.height) * scale) / 2)
        }

        func pixel(_ p: CGPoint) -> (Double, Double) { ((p.x - origin.x) / scale, (p.y - origin.y) / scale) }
        func page(_ x: Double, _ y: Double) -> CGPoint { CGPoint(x: origin.x + x * scale, y: origin.y + y * scale) }
    }

    /// The edge of the picture nearest *point* within *reach* (page points):
    /// along *direction* only when one is given (the dimension's own line, so
    /// its end slides onto the edge it is pointing at), else anywhere around.
    /// The strongest edge wins, a nearer one breaking a near tie. Nil when
    /// there is no edge in reach.
    static func edge(near point: CGPoint, in map: EdgeMap, page: CGSize, reach: Double,
                     direction: CGVector? = nil) -> CGPoint? {
        let fit = Fit(map: map, page: page)
        let (px, py) = fit.pixel(point)
        let r = reach / fit.scale
        var best: (score: Double, x: Double, y: Double)?
        func consider(_ x: Double, _ y: Double) {
            let s = Double(map.strength(Int(x.rounded()), Int(y.rounded())))
            guard s >= Double(EdgeMap.threshold) else { return }
            let d = ((x - px) * (x - px) + (y - py) * (y - py)).squareRoot()
            let score = s - 0.15 * d / max(r, 1)
            if best == nil || score > best!.score { best = (score, x, y) }
        }
        if let direction {
            let length = (direction.dx * direction.dx + direction.dy * direction.dy).squareRoot()
            guard length > 0 else { return nil }
            let ux = direction.dx / length, uy = direction.dy / length
            var t = -r
            while t <= r {
                consider(px + ux * t, py + uy * t)
                t += 0.5
            }
        } else {
            let n = Int(r.rounded(.up))
            for dy in -n...n {
                for dx in -n...n where Double(dx * dx + dy * dy) <= r * r {
                    consider(px + Double(dx), py + Double(dy))
                }
            }
        }
        return best.map { fit.page($0.x, $0.y) }
    }

    /// Where an end of a dimension goes, with Auto Align on: onto a mark's
    /// end or corner in reach; else (the far end) locked to across, up or a
    /// diagonal and slid along that line onto an edge of the picture; else
    /// onto the nearest edge. *start* is the other end, for the far one.
    /// Returns the point and whether it caught on something there (a mark or
    /// an edge; a locked direction alone is not shown as a catch).
    static func snap(_ point: CGPoint, from start: CGPoint?, marks: [CanvasElement], map: EdgeMap?,
                     page: CGSize, reach: Double) -> (point: CGPoint, held: Bool) {
        let nearestMark = marks.flatMap(keypoints)
            .map { ($0, CanvasElement.gap($0, point)) }
            .filter { $0.1 <= reach }
            .min { $0.1 < $1.1 }?.0
        if let nearestMark { return (nearestMark, true) }
        var placed = point
        var direction: CGVector?
        if let start {
            placed = lockAngle(point, from: start)
            if placed != point { direction = CGVector(dx: placed.x - start.x, dy: placed.y - start.y) }
        }
        if let map, let edge = edge(near: placed, in: map, page: page, reach: reach, direction: direction) {
            return (edge, true)
        }
        return (placed, false)
    }
}

// MARK: - Where the drawing tools' marks snap and line up
//
// What a dimension's ends do (`DimensionSnap`) every mark drawn or moved in a
// view does too, with Auto Align on: a line, arrow, rectangle or ellipse takes
// the corner or end of another mark, an edge of the picture, lines up with
// another mark's ends and corners along a guide, and locks to across, up, a
// diagonal (a line) or a square (a rectangle, an ellipse). A mark moved is
// lined up by its edges and middle with the others' and with the page's.

extension CanvasElement {
    /// The box a mark lines up by, in page points: its points (a text box, its
    /// words).
    var alignmentBounds: CGRect {
        let p = points.map(\.cg)
        guard let first = p.first else { return .null }
        var box = p.reduce(CGRect(origin: first, size: .zero)) { $0.union(CGRect(origin: $1, size: .zero)) }
        if kind == .text {
            box = box.union(CGRect(x: first.x, y: first.y, width: CanvasStyle.textWidth(text),
                                   height: CanvasStyle.textHeight))
        }
        return box
    }
}

enum MarkSnap {
    /// Where a point of a mark of *kind* goes, with Auto Align on. In order: onto
    /// another mark's end, corner or middle in reach; else locked to across, up
    /// or a diagonal from *start* (a line, arrow or dimension), or to a square
    /// (a rectangle, an ellipse), and lined up with another mark's points on
    /// whichever axis the lock left free (a guide for each); else slid onto an
    /// edge of the picture. *held* is a catch on a mark or an edge (a ring is
    /// drawn); a lock or a line-up alone is not one. All in page points.
    static func place(_ point: CGPoint, from start: CGPoint?, kind: CanvasElement.Kind, marks: [CanvasElement],
                      map: EdgeMap?, page: CGSize, reach: Double)
        -> (point: CGPoint, held: Bool, guides: [BoardGuide]) {
        let keypoints = marks.flatMap(DimensionSnap.keypoints)
        if let caught = keypoints.map({ ($0, CanvasElement.gap($0, point)) })
            .filter({ $0.1 <= reach }).min(by: { $0.1 < $1.1 })?.0 {
            return (caught, true, [])
        }
        var placed = point
        var freeX = true, freeY = true
        var direction: CGVector?
        if let start {
            switch kind {
            case .line, .arrow, .dimension:
                let locked = DimensionSnap.lockAngle(point, from: start)
                if locked != point {
                    placed = locked
                    direction = CGVector(dx: locked.x - start.x, dy: locked.y - start.y)
                    let level = abs(locked.y - start.y) < 1e-6, upright = abs(locked.x - start.x) < 1e-6
                    // Across keeps its y and may line up in x; up the other way; a diagonal neither.
                    freeX = level
                    freeY = upright
                }
            case .rectangle, .ellipse:
                let dx = point.x - start.x, dy = point.y - start.y
                if dx != 0, dy != 0, abs(abs(dx) - abs(dy)) <= reach {
                    let side = max(abs(dx), abs(dy))
                    placed = CGPoint(x: start.x + (dx < 0 ? -side : side), y: start.y + (dy < 0 ? -side : side))
                    freeX = false
                    freeY = false
                }
            default:
                break
            }
        }
        var guides: [BoardGuide] = []
        // A guide for each axis a point lines up on, spanning every point of the
        // marks that share the line and the placed point.
        if freeX, let near = keypoints.filter({ abs($0.x - placed.x) <= reach })
            .min(by: { abs($0.x - placed.x) < abs($1.x - placed.x) }) {
            placed.x = near.x
            let along = keypoints.filter { abs($0.x - near.x) < 0.001 }.map(\.y) + [placed.y]
            guides.append(BoardGuide(axis: .vertical, position: near.x, from: along.min()!, to: along.max()!))
        }
        if freeY, let near = keypoints.filter({ abs($0.y - placed.y) <= reach })
            .min(by: { abs($0.y - placed.y) < abs($1.y - placed.y) }) {
            placed.y = near.y
            let along = keypoints.filter { abs($0.y - near.y) < 0.001 }.map(\.x) + [placed.x]
            guides.append(BoardGuide(axis: .horizontal, position: near.y, from: along.min()!, to: along.max()!))
        }
        if guides.isEmpty, let map,
           let edge = DimensionSnap.edge(near: placed, in: map, page: page, reach: reach, direction: direction) {
            return (edge, true, [])
        }
        return (placed, false, guides)
    }

    /// The nudge, in page points, that puts *moving*'s edges or middle on those
    /// of the other marks' boxes or of the page, and the guides along which
    /// they then line up.
    static func align(_ moving: CGRect, among marks: [CanvasElement], page: CGSize, reach: Double)
        -> (offset: CGSize, guides: [BoardGuide]) {
        let others = marks.map(\.alignmentBounds).filter { !$0.isNull } + [CGRect(origin: .zero, size: page)]
        return BoardSnap.snap(moving, to: others, reach: reach)
    }
}
