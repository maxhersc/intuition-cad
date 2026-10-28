import SwiftUI

// MARK: - What the mascot holds (MAX-21)
//
// One thing in the mascot's hands per activity, drawn in the figure's own unit
// (its width is 1, its height `CharacterGeometry.aspect`) so it scales and
// follows the colour with the figure. Each is a bold solid shape in the same
// style as the hammer: a gap (`halo`) is cut round it so it does not merge into
// the black body, and what is written or shown on it (`cuts`) is cut out of it.
// Each is turned to face the CHARACTER, who faces us: the laptop is in profile
// with its screen toward the character and the fist on its keys, the sheet lies
// where the pencil in the fist can write on it, the magnifier is held up before
// the character's own eyes. The fist is at about (0.74, 0.42); the props stay
// on the ground while the body squashes and leans.

nonisolated enum CharacterProps {
    static let fist = CGPoint(x: 0.74, y: 0.42)

    /// One thing held: filled in the foreground colour after a gap `halo` has
    /// been cut out of everything beneath it, with `cuts` then cut out of it.
    struct Layer {
        var solid = Path()
        var halo = Path()
        var cuts = Path()
    }

    static func layers(_ pose: CharacterPose) -> [Layer] {
        switch pose.activity {
        case .building: []
        case .thinking: thought(pose.phase)
        case .researching: laptop(pose.phase)
        case .planning: pad(pose.phase)
        case .inspecting: lens(pose.phase)
        }
    }

    // MARK: shapes

    private static func stroked(_ p: Path, _ width: Double) -> Path {
        p.strokedPath(StrokeStyle(lineWidth: width, lineCap: .round, lineJoin: .round))
    }

    private static func line(_ a: CGPoint, _ b: CGPoint) -> Path {
        var p = Path()
        p.move(to: a)
        p.addLine(to: b)
        return p
    }

    private static func disc(_ c: CGPoint, _ r: Double) -> Path {
        Path(ellipseIn: CGRect(x: c.x - r, y: c.y - r, width: 2 * r, height: 2 * r))
    }

    private static func block(_ x: Double, _ y: Double, _ w: Double, _ h: Double, _ r: Double) -> Path {
        Path(roundedRect: CGRect(x: x, y: y, width: w, height: h), cornerRadius: r)
    }

    private static func clamp(_ v: Double) -> Double { min(max(v, 0), 1) }

    /// A layer with a gap of *gap* all round its solid.
    private static func layer(_ solid: Path, gap: Double = 0.07, cuts: Path = Path()) -> Layer {
        Layer(solid: solid, halo: solid.union(stroked(solid, gap)), cuts: cuts)
    }

    /// Lines written one after another, as cut-outs: *rows* are (y, longest
    /// width), written from x over the first `end` of the loop. Returns the cuts
    /// and the point the writing has reached.
    private static func written(_ rows: [(y: Double, width: Double)], from x: Double, weight: Double,
                                at p: Double, end: Double) -> (path: Path, reach: CGPoint) {
        var path = Path()
        let progress = clamp(p / end) * Double(rows.count)
        var reach = CGPoint(x: x, y: rows[0].y)
        for (i, row) in rows.enumerated() {
            let share = clamp(progress - Double(i))
            guard share > 0.03 else { continue }
            let to = CGPoint(x: x + row.width * share, y: row.y)
            path.addPath(stroked(line(CGPoint(x: x, y: row.y), to), weight))
            if share < 1 || i == rows.count - 1 { reach = to }
        }
        return (path, reach)
    }

    // MARK: thinking

    /// A thought bubble up where the hammer was, with its two small trailing
    /// bubbles, and "..." cut out of it that fills in dot by dot.
    static func thought(_ p: Double) -> [Layer] {
        var solid = disc(CGPoint(x: 0.86, y: 0.13), 0.135)
        solid.addPath(disc(CGPoint(x: 0.755, y: 0.285), 0.032))
        solid.addPath(disc(CGPoint(x: 0.785, y: 0.215), 0.048))
        var cuts = Path()
        for i in 0..<3 {
            let swell = 0.5 + 0.5 * sin(2 * .pi * (p - Double(i) / 6))
            cuts.addPath(disc(CGPoint(x: 0.79 + 0.07 * Double(i), y: 0.13), 0.012 + 0.024 * swell))
        }
        return [Layer(solid: solid, halo: Path(), cuts: cuts)]
    }

    // MARK: researching

    /// A laptop in profile at the right, its screen turned toward the character
    /// (the lid leans back from the keyboard's far end and its face fills with
    /// light lines as it is typed), the fist on the keys and a second hand
    /// tapping beside it.
    static func laptop(_ p: Double) -> [Layer] {
        let keyboard = block(0.58, 0.50, 0.41, 0.085, 0.04)
        let lid = stroked(line(CGPoint(x: 0.94, y: 0.54), CGPoint(x: 0.965, y: 0.12)), 0.095)
        // The screen is the lid's face: a light channel up it, longer as the typing goes.
        let typed = clamp(p / 0.85)
        var cuts = Path()
        if typed > 0.04 {
            cuts = stroked(line(CGPoint(x: 0.94, y: 0.50),
                                CGPoint(x: 0.94 + 0.024 * typed, y: 0.50 - 0.34 * typed)), 0.03)
        }
        let tap = max(0, sin(2 * .pi * 6 * p))
        let hand = disc(CGPoint(x: 0.865, y: 0.468 - 0.04 * tap), 0.046)
        return [layer(keyboard.union(lid), gap: 0.045, cuts: cuts), layer(hand, gap: 0.03)]
    }

    // MARK: planning

    /// A sheet lying on the desk below the fist, and the pencil in the fist
    /// writing on it, line after line.
    static func pad(_ p: Double) -> [Layer] {
        var sheet = Path()
        sheet.move(to: CGPoint(x: 0.62, y: 0.635))
        sheet.addLine(to: CGPoint(x: 0.99, y: 0.635))
        sheet.addLine(to: CGPoint(x: 0.94, y: 0.78))
        sheet.addLine(to: CGPoint(x: 0.56, y: 0.78))
        sheet.closeSubpath()
        let text = written([(0.675, 0.28), (0.715, 0.20), (0.755, 0.26)], from: 0.66, weight: 0.026, at: p, end: 0.9)
        let tip = CGPoint(x: text.reach.x + 0.01, y: text.reach.y + 0.008 * sin(2 * .pi * 14 * p))
        // The pencil runs on past the fist, so it reads as gripped rather than touching.
        let dx = fist.x - tip.x, dy = fist.y - tip.y
        let d = (dx * dx + dy * dy).squareRoot()
        let end = CGPoint(x: fist.x + dx / d * 0.07, y: fist.y + dy / d * 0.07)
        let nibStart = CGPoint(x: tip.x + dx / d * 0.07, y: tip.y + dy / d * 0.07)
        let side = CGPoint(x: -dy / d * 0.03, y: dx / d * 0.03)
        var nib = Path()
        nib.move(to: tip)
        nib.addLine(to: CGPoint(x: nibStart.x + side.x, y: nibStart.y + side.y))
        nib.addLine(to: CGPoint(x: nibStart.x - side.x, y: nibStart.y - side.y))
        nib.closeSubpath()
        let pencil = stroked(line(nibStart, end), 0.06).union(nib)
        return [layer(sheet, gap: 0.05, cuts: text.path), layer(pencil, gap: 0.04)]
    }

    // MARK: inspecting

    /// A magnifier held up before the character's own eyes, sweeping slowly
    /// across them; the glass is a gap in the body round the eyes.
    static func lens(_ p: Double) -> [Layer] {
        let c = CGPoint(x: 0.36 + 0.03 * sin(2 * .pi * p), y: 0.335), r = 0.17
        let dx = fist.x - c.x, dy = fist.y - c.y
        let d = (dx * dx + dy * dy).squareRoot()
        let frame = stroked(Path(ellipseIn: CGRect(x: c.x - r, y: c.y - r, width: 2 * r, height: 2 * r)), 0.05)
            .union(stroked(line(CGPoint(x: c.x + dx / d * r, y: c.y + dy / d * r),
                                CGPoint(x: fist.x + dx / d * 0.04, y: fist.y + dy / d * 0.04)), 0.05))
        // The glint on the glass.
        let glint = stroked(line(CGPoint(x: c.x - 0.1, y: c.y - 0.07), CGPoint(x: c.x - 0.07, y: c.y - 0.11)), 0.018)
        return [Layer(solid: frame, halo: frame.union(stroked(frame, 0.05)), cuts: glint)]
    }
}
