import CoreGraphics

// How an arrow between two dots is drawn, as Figma draws a connector: it leaves
// a side straight out, turns only at right angles, and comes into the other
// side straight in, with its corners rounded. Pure geometry, no board and no
// window; `Board.route(of:)` says which points to join.

enum BoardRoute {
    /// How far a line goes straight out of a side before it may turn, when it
    /// has to go round.
    static let stub = 24.0
    /// The most a corner is rounded.
    static let corner = 10.0

    /// The corners of the path from *start*, leaving through *leaving*, to
    /// *end*, arriving through *arriving* (the side of the item it comes into).
    /// A free end, one not yet over anything, is *arriving* nil: the line then
    /// comes in whichever way is shortest.
    static func elbow(from start: CGPoint, leaving: BoardSide, to end: CGPoint,
                      arriving: BoardSide?) -> [CGPoint] {
        if leaving == .top || leaving == .bottom {
            // The same shapes turned a quarter: swap x and y, solve, swap back.
            let turned = horizontalFirst(from: flip(start), leaving: flip(leaving), to: flip(end),
                                         arriving: arriving.map(flip))
            return tidy(turned.map(flip))
        }
        return tidy(horizontalFirst(from: start, leaving: leaving, to: end, arriving: arriving))
    }

    /// The straight-line distance from *point* to *path*.
    static func distance(from point: CGPoint, to path: [CGPoint]) -> Double {
        guard path.count > 1 else { return path.first.map { CanvasElement.gap(point, $0) } ?? .infinity }
        return zip(path, path.dropFirst()).map { BoardGeometry.distance(from: point, toSegment: $0, $1) }.min()
            ?? .infinity
    }

    /// The point half way along *path*, by length: where a label sits.
    static func middle(of path: [CGPoint]) -> CGPoint {
        guard path.count > 1 else { return path.first ?? .zero }
        let lengths = zip(path, path.dropFirst()).map { CanvasElement.gap($0, $1) }
        var left = lengths.reduce(0, +) / 2
        for (i, length) in lengths.enumerated() {
            if left <= length, length > 0 {
                let t = left / length
                return CGPoint(x: path[i].x + (path[i + 1].x - path[i].x) * t,
                               y: path[i].y + (path[i + 1].y - path[i].y) * t)
            }
            left -= length
        }
        return path[path.count - 1]
    }

    /// *path* as a line whose corners are rounded.
    static func rounded(_ path: [CGPoint], radius: Double = corner) -> CGPath {
        let shape = CGMutablePath()
        guard let first = path.first else { return shape }
        shape.move(to: first)
        for i in 1..<max(path.count, 1) {
            if i < path.count - 1 {
                let r = min(radius, CanvasElement.gap(path[i - 1], path[i]) / 2,
                            CanvasElement.gap(path[i], path[i + 1]) / 2)
                shape.addArc(tangent1End: path[i], tangent2End: path[i + 1], radius: r)
            } else {
                shape.addLine(to: path[i])
            }
        }
        return shape
    }

    // MARK: shapes

    /// Leaving through the left or right.
    private static func horizontalFirst(from start: CGPoint, leaving: BoardSide, to end: CGPoint,
                                        arriving: BoardSide?) -> [CGPoint] {
        let dx = leaving.outward.dx
        let ahead = (end.x - start.x) * dx > 0
        let out = CGPoint(x: start.x + dx * stub, y: start.y)
        guard let arriving else {
            // Not over anything: a step across when there is room, else round the end.
            if ahead {
                let x = (start.x + end.x) / 2
                return [start, CGPoint(x: x, y: start.y), CGPoint(x: x, y: end.y), end]
            }
            return [start, out, CGPoint(x: out.x, y: end.y), end]
        }
        let into = arriving.outward
        if arriving == .left || arriving == .right {
            if arriving == leaving {
                // Both on the same side: a bracket round the outer one.
                let x = dx > 0 ? max(start.x, end.x) + stub : min(start.x, end.x) - stub
                return [start, CGPoint(x: x, y: start.y), CGPoint(x: x, y: end.y), end]
            }
            if ahead {
                // Facing each other: a step across, half way.
                let x = (start.x + end.x) / 2
                return [start, CGPoint(x: x, y: start.y), CGPoint(x: x, y: end.y), end]
            }
            // The far end is behind: out, across, and in the other way.
            let y = (start.y + end.y) / 2
            let x1 = end.x + into.dx * stub
            return [start, out, CGPoint(x: out.x, y: y), CGPoint(x: x1, y: y), CGPoint(x: x1, y: end.y), end]
        }
        // Out of a side, into the top or bottom: one corner when it can.
        if ahead, (start.y - end.y) * into.dy > 0 {
            return [start, CGPoint(x: end.x, y: start.y), end]
        }
        let into2 = CGPoint(x: end.x, y: end.y + into.dy * stub)
        return [start, out, CGPoint(x: out.x, y: into2.y), into2, end]
    }

    /// Swap x and y: a side's turned quarter, a point's mirror in the diagonal.
    private static func flip(_ p: CGPoint) -> CGPoint { CGPoint(x: p.y, y: p.x) }
    private static func flip(_ side: BoardSide) -> BoardSide {
        switch side {
        case .top: .left
        case .left: .top
        case .bottom: .right
        case .right: .bottom
        }
    }

    /// Without repeated points, or middle points on a straight run.
    private static func tidy(_ path: [CGPoint]) -> [CGPoint] {
        var out: [CGPoint] = []
        for p in path {
            if let last = out.last, CanvasElement.gap(last, p) < 0.5 { continue }
            while out.count >= 2, straight(out[out.count - 2], out[out.count - 1], p) { out.removeLast() }
            out.append(p)
        }
        return out
    }

    private static func straight(_ a: CGPoint, _ b: CGPoint, _ c: CGPoint) -> Bool {
        (abs(a.x - b.x) < 0.5 && abs(b.x - c.x) < 0.5) || (abs(a.y - b.y) < 0.5 && abs(b.y - c.y) < 0.5)
    }
}
