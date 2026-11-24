import SwiftUI

// MARK: - The mascot as a thinking loader (MAX-21)
//
// The logo's character: a black cloud of a body, two pill eyes cut out of it,
// two stubby feet and an arm with a hammer. `CharacterGeometry` holds its
// outline as cubic Beziers, traced from the picture by tools/trace_character.py
// (so it is a Path, not a bitmap, and is as crisp at 16 pt as at 160).
//
// Three pieces, because they move apart: the BODY (feet and fist included), the
// HAMMER (head and handle, turning about the fist) and the EYES (which blink).
// A `CharacterPose` is the three numbers that say where they are; `CharacterPhases`
// is the loop as a table of poses; the drawing is one routine, `paths`, that
// the view and the tests both call.

/// Where the moving parts are. `rest` is the logo exactly.
nonisolated struct CharacterPose: Equatable {
    /// What it is doing, which says which prop is drawn and whether it holds the hammer.
    var activity: CharacterActivity = .building
    /// How far round the activity's loop this is, 0...1: what the props animate by.
    var phase: Double = 0
    /// The hammer's turn about the fist, in degrees; positive is clockwise on screen.
    var hammer: Double = 0
    /// Squash and stretch of the body about the soles of its feet: negative is
    /// squat and wide, positive is tall and narrow.
    var squash: Double = 0
    /// 1 is eyes as drawn, 0 is shut.
    var eyes: Double = 1
    /// The body leaning about its soles, in degrees; positive is clockwise.
    var lean: Double = 0
    /// Where the eyes look, as a shift in the figure's own unit (its width is 1).
    var lookX: Double = 0
    var lookY: Double = 0

    static let rest = CharacterPose()
}

/// The loops. Building is a keyframe table (two hammer blows and a blink); the
/// other activities are waves, in `CharacterMotion`.
nonisolated enum CharacterPhases {
    /// Seconds for one trip round the building loop.
    static let period = CharacterActivity.building.period

    /// Each keyframe is where the pose is at its phase; `snap` makes the move
    /// INTO it fast at the end (a blow lands, it does not drift). The hammer
    /// is raised and held back a moment, comes down hard with the body
    /// squatting under it, and bounces; then again; then a blink.
    static let keyframes: [(phase: Double, pose: CharacterPose, snap: Bool)] = [
        (0.00, CharacterPose(), false),
        (0.12, CharacterPose(hammer: -26, squash: 0.05, eyes: 1), false),
        (0.20, CharacterPose(hammer: 20, squash: -0.09, eyes: 1), true),
        (0.27, CharacterPose(hammer: -6, squash: 0.03, eyes: 1), false),
        (0.40, CharacterPose(hammer: -26, squash: 0.05, eyes: 1), false),
        (0.48, CharacterPose(hammer: 20, squash: -0.09, eyes: 1), true),
        (0.55, CharacterPose(hammer: -6, squash: 0.03, eyes: 1), false),
        (0.78, CharacterPose(hammer: 0, squash: 0, eyes: 1), false),
        (0.84, CharacterPose(hammer: 0, squash: 0, eyes: 0.1), false),
        (0.92, CharacterPose(hammer: 0, squash: 0, eyes: 1), false),
        (1.00, CharacterPose(hammer: 0, squash: 0, eyes: 1), false),
    ]

    /// The pose at *phase* (any real; only the fraction counts) of *activity*'s loop.
    static func pose(at phase: Double, activity: CharacterActivity = .building) -> CharacterPose {
        let p = phase - phase.rounded(.down)
        guard activity == .building else { return CharacterMotion.pose(activity, at: p) }
        var pose = CharacterPose.rest
        pose.phase = p
        guard let after = keyframes.firstIndex(where: { $0.phase >= p }), after > 0 else {
            return pose
        }
        let a = keyframes[after - 1], b = keyframes[after]
        let t = (p - a.phase) / (b.phase - a.phase)
        let e = b.snap ? t * t * t : t * t * (3 - 2 * t)
        func mix(_ x: Double, _ y: Double) -> Double { x + (y - x) * e }
        pose.hammer = mix(a.pose.hammer, b.pose.hammer)
        pose.squash = mix(a.pose.squash, b.pose.squash)
        pose.eyes = mix(a.pose.eyes, b.pose.eyes)
        return pose
    }

    /// *count* poses spread round the loop, for the tests and for looking at.
    static func frames(_ count: Int, activity: CharacterActivity = .building) -> [CharacterPose] {
        (0..<count).map { pose(at: Double($0) / Double(count), activity: activity) }
    }

    /// What Reduce Motion shows: the logo standing still for building, and for
    /// the others the moment in the loop where the prop says the most.
    static func still(for activity: CharacterActivity = .building) -> CharacterPose {
        activity == .building ? .rest : pose(at: 0.7, activity: activity)
    }
}

/// The figure's paths for a pose, in a rect.
nonisolated enum CharacterRender {
    struct Paths {
        var body: Path
        /// Empty unless the pose is building: the other activities put it down.
        var hammer: Path
        var eyes: Path
        /// What it holds for its activity, in the order it is laid on; none for building.
        var layers: [CharacterProps.Layer]

        /// Everything it holds, as one path, for measuring.
        var props: Path {
            layers.reduce(into: Path()) { $0.addPath($1.solid) }
        }
    }

    /// Margin round the figure, as a fraction of the rect, so the hammer's
    /// swing and the stretch of the body stay inside the frame.
    static let margin = 0.10

    static func paths(_ pose: CharacterPose, in rect: CGRect) -> Paths {
        let aspect = CharacterGeometry.aspect
        let scale = min(rect.width, rect.height / aspect) * (1 - 2 * margin)
        let origin = CGPoint(x: rect.midX - scale / 2, y: rect.midY - scale * aspect / 2)
        // Unit coordinates to the rect, then the squash and lean about the soles.
        let place = CGAffineTransform(translationX: origin.x, y: origin.y).scaledBy(x: scale, y: scale)
        let sole = CGPoint(x: origin.x + scale * 0.5, y: origin.y + scale * aspect)
        let squash = CGAffineTransform(translationX: sole.x, y: sole.y)
            .rotated(by: pose.lean * .pi / 180)
            .scaledBy(x: 1 - 0.5 * pose.squash, y: 1 + pose.squash)
            .translatedBy(x: -sole.x, y: -sole.y)
        let whole = place.concatenating(squash)

        let pivot = CGPoint(x: CharacterGeometry.pivot.x, y: CharacterGeometry.pivot.y)
        let turn = CGAffineTransform(translationX: pivot.x, y: pivot.y)
            .rotated(by: pose.hammer * .pi / 180)
            .translatedBy(x: -pivot.x, y: -pivot.y)

        var eyes = Path()
        for loop in CharacterGeometry.eyes {
            let shape = path(loop)
            let box = shape.boundingRect
            // Shut by flattening about the eye's own middle, after looking.
            let blink = CGAffineTransform(translationX: box.midX + pose.lookX, y: box.midY + pose.lookY)
                .scaledBy(x: 1, y: max(pose.eyes, 0.02))
                .translatedBy(x: -box.midX, y: -box.midY)
            eyes.addPath(shape.applying(blink).applying(whole))
        }
        let holds = pose.activity == .building
        let held = CharacterProps.layers(pose).map { layer in
            CharacterProps.Layer(solid: layer.solid.applying(place), halo: layer.halo.applying(place),
                                 cuts: layer.cuts.applying(place))
        }
        return Paths(body: path(CharacterGeometry.body[0]).applying(whole),
                     hammer: holds ? path(CharacterGeometry.hammer[0]).applying(turn.concatenating(whole)) : Path(),
                     eyes: eyes,
                     layers: held)
    }

    /// One closed loop of cubic segments (eight numbers each) as a Path.
    static func path(_ loop: [[Double]]) -> Path {
        var p = Path()
        guard let first = loop.first else { return p }
        p.move(to: CGPoint(x: first[0], y: first[1]))
        for c in loop {
            p.addCurve(to: CGPoint(x: c[6], y: c[7]),
                       control1: CGPoint(x: c[2], y: c[3]), control2: CGPoint(x: c[4], y: c[5]))
        }
        p.closeSubpath()
        return p
    }

    /// Draw a pose with whatever the context's foreground style is: the body
    /// and hammer filled, the eyes cut out of them so the background shows.
    @MainActor static func draw(_ pose: CharacterPose, in context: inout GraphicsContext, size: CGSize) {
        let p = paths(pose, in: CGRect(origin: .zero, size: size))
        context.drawLayer { layer in
            // One fill, so where the hammer overlaps the fist the colour is
            // not laid on twice (the system's primary is a little translucent).
            var figure = p.body
            figure.addPath(p.hammer)
            layer.fill(figure, with: .foreground)
            layer.blendMode = .destinationOut
            layer.fill(p.eyes, with: .color(.black))
            // What it holds, one thing at a time: a gap round it, the thing, what is cut from it.
            for held in p.layers {
                layer.blendMode = .destinationOut
                layer.fill(held.halo, with: .color(.black))
                layer.blendMode = .normal
                layer.fill(held.solid, with: .foreground)
                layer.blendMode = .destinationOut
                layer.fill(held.cuts, with: .color(.black))
            }
        }
    }
}

/// The silhouette as a plain `Shape`: body and hammer at rest with the eyes cut
/// out, for anywhere a shape is wanted rather than a loader.
nonisolated struct CharacterSilhouette: Shape {
    var pose: CharacterPose = .rest

    func path(in rect: CGRect) -> Path {
        let p = CharacterRender.paths(pose, in: rect)
        var shape = p.body.union(p.hammer).subtracting(p.eyes)
        for held in p.layers {
            shape = shape.subtracting(held.halo).union(held.solid).subtracting(held.cuts)
        }
        return shape
    }
}

/// A single pose, drawn. No clock in it: the loader, the tests and a Reduce
/// Motion fallback all show a `CharacterFigure`.
struct CharacterFigure: View {
    var pose: CharacterPose = .rest

    var body: some View {
        Canvas { context, size in
            CharacterRender.draw(pose, in: &context, size: size)
        }
        .accessibilityHidden(true)
    }
}

/// "Intuition CAD is working on it", as the thing it is doing: hammering away while it
/// builds (two blows and a blink a loop), typing on a laptop while it researches,
/// writing on a pad while it plans, sweeping a magnifier while it inspects,
/// and thinking (dots, a sway, eyes up) otherwise. Takes the foreground colour,
/// so it follows light and dark. With Reduce Motion on it stands still, the
/// activity's prop in view, and fades slowly in and out instead.
struct ThinkingCharacter: View {
    var size: CGFloat = 28
    var activity: CharacterActivity = .thinking
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.scenePhase) private var scenePhase

    var body: some View {
        Group {
            if reduceMotion {
                TimelineView(.animation(minimumInterval: 0.1, paused: scenePhase == .background)) { context in
                    CharacterFigure(pose: CharacterPhases.still(for: activity))
                        .opacity(Self.fade(at: context.date.timeIntervalSinceReferenceDate))
                }
            } else {
                TimelineView(.animation(minimumInterval: 1.0 / 30, paused: scenePhase == .background)) { context in
                    CharacterFigure(pose: CharacterPhases.pose(
                        at: context.date.timeIntervalSinceReferenceDate / activity.period,
                        activity: activity))
                }
            }
        }
        .frame(width: size, height: size)
    }

    /// Opacity for the Reduce Motion fade: 0.45...1 over 2.4 s.
    static func fade(at seconds: Double) -> Double {
        0.725 + 0.275 * sin(seconds * 2 * .pi / 2.4)
    }
}
