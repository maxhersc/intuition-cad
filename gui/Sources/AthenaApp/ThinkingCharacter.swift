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
    /// The hammer's turn about the fist, in degrees; positive is clockwise on screen.
    var hammer: Double
    /// Squash and stretch of the body about the soles of its feet: negative is
    /// squat and wide, positive is tall and narrow.
    var squash: Double
    /// 1 is eyes as drawn, 0 is shut.
    var eyes: Double

    static let rest = CharacterPose(hammer: 0, squash: 0, eyes: 1)
}

/// The loop: two hammer blows and a blink, as keyframes over a phase of 0...1.
nonisolated enum CharacterPhases {
    /// Seconds for one trip round the table.
    static let period = 1.8

    /// Each keyframe is where the pose is at its phase; `snap` makes the move
    /// INTO it fast at the end (a blow lands, it does not drift). The hammer
    /// is raised and held back a moment, comes down hard with the body
    /// squatting under it, and bounces; then again; then a blink.
    static let keyframes: [(phase: Double, pose: CharacterPose, snap: Bool)] = [
        (0.00, CharacterPose(hammer: 0, squash: 0, eyes: 1), false),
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

    /// The pose at *phase* (any real; only the fraction counts), eased between keyframes.
    static func pose(at phase: Double) -> CharacterPose {
        let p = phase - phase.rounded(.down)
        guard let after = keyframes.firstIndex(where: { $0.phase >= p }), after > 0 else {
            return keyframes[0].pose
        }
        let a = keyframes[after - 1], b = keyframes[after]
        let t = (p - a.phase) / (b.phase - a.phase)
        let e = b.snap ? t * t * t : t * t * (3 - 2 * t)
        func mix(_ x: Double, _ y: Double) -> Double { x + (y - x) * e }
        return CharacterPose(hammer: mix(a.pose.hammer, b.pose.hammer),
                             squash: mix(a.pose.squash, b.pose.squash),
                             eyes: mix(a.pose.eyes, b.pose.eyes))
    }

    /// *count* poses spread round the loop, for the tests and for looking at.
    static func frames(_ count: Int) -> [CharacterPose] {
        (0..<count).map { pose(at: Double($0) / Double(count)) }
    }

    /// What Reduce Motion shows: the logo, standing still.
    static let still = CharacterPose.rest
}

/// The figure's three paths for a pose, in a rect.
nonisolated enum CharacterRender {
    struct Paths {
        var body: Path
        var hammer: Path
        var eyes: Path
    }

    /// Margin round the figure, as a fraction of the rect, so the hammer's
    /// swing and the stretch of the body stay inside the frame.
    static let margin = 0.10

    static func paths(_ pose: CharacterPose, in rect: CGRect) -> Paths {
        let aspect = CharacterGeometry.aspect
        let scale = min(rect.width, rect.height / aspect) * (1 - 2 * margin)
        let origin = CGPoint(x: rect.midX - scale / 2, y: rect.midY - scale * aspect / 2)
        // Unit coordinates to the rect, then the squash about the soles.
        let place = CGAffineTransform(translationX: origin.x, y: origin.y).scaledBy(x: scale, y: scale)
        let sole = CGPoint(x: origin.x + scale * 0.5, y: origin.y + scale * aspect)
        let squash = CGAffineTransform(translationX: sole.x, y: sole.y)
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
            // Shut by flattening about the eye's own middle.
            let blink = CGAffineTransform(translationX: box.midX, y: box.midY)
                .scaledBy(x: 1, y: max(pose.eyes, 0.02))
                .translatedBy(x: -box.midX, y: -box.midY)
            eyes.addPath(shape.applying(blink).applying(whole))
        }
        return Paths(body: path(CharacterGeometry.body[0]).applying(whole),
                     hammer: path(CharacterGeometry.hammer[0]).applying(turn.concatenating(whole)),
                     eyes: eyes)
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
        }
    }
}

/// The silhouette as a plain `Shape`: body and hammer at rest with the eyes cut
/// out, for anywhere a shape is wanted rather than a loader.
nonisolated struct CharacterSilhouette: Shape {
    var pose: CharacterPose = .rest

    func path(in rect: CGRect) -> Path {
        let p = CharacterRender.paths(pose, in: rect)
        return p.body.union(p.hammer).subtracting(p.eyes)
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

/// "Athena is working on it": the mascot hammers away, squashing as each blow
/// lands, with two blows and a blink every `CharacterPhases.period`. Takes the foreground colour,
/// so it follows light and dark. With Reduce Motion on it stands still and
/// fades slowly in and out instead.
struct ThinkingCharacter: View {
    var size: CGFloat = 28
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.scenePhase) private var scenePhase

    var body: some View {
        Group {
            if reduceMotion {
                TimelineView(.animation(minimumInterval: 0.1, paused: scenePhase == .background)) { context in
                    CharacterFigure(pose: CharacterPhases.still)
                        .opacity(Self.fade(at: context.date.timeIntervalSinceReferenceDate))
                }
            } else {
                TimelineView(.animation(minimumInterval: 1.0 / 30, paused: scenePhase == .background)) { context in
                    CharacterFigure(pose: CharacterPhases.pose(
                        at: context.date.timeIntervalSinceReferenceDate / CharacterPhases.period))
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
