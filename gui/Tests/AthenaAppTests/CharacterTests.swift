import AppKit
import SwiftUI
import Testing
@testable import AthenaApp

/// The mascot loader (MAX-21): facts about the outline, the pose table and the
/// pixels the view really draws. The pictures go to the temp folder to be
/// looked at: `athena-character-sheet.png` (six frames of the loop at 64 pt,
/// light above, dark below), `athena-character-16.png` (the same six at 16 pt)
/// and `athena-character-512.png` (the figure at rest, large, to compare with
/// the picture it was traced from).
@MainActor
struct CharacterTests {
    // MARK: helpers

    /// A pose drawn by the real view on a transparent ground, at *points*
    /// square and *scale* pixels to the point.
    static func render(_ pose: CharacterPose, points: CGFloat, scheme: ColorScheme = .light,
                       scale: CGFloat = 1) -> NSBitmapImageRep? {
        let view = CharacterFigure(pose: pose)
            .foregroundStyle(.primary)
            .environment(\.colorScheme, scheme)
            .frame(width: points, height: points)
        let renderer = ImageRenderer(content: view)
        renderer.scale = scale
        return renderer.cgImage.map { NSBitmapImageRep(cgImage: $0) }
    }

    static func alpha(_ rep: NSBitmapImageRep, _ x: Int, _ y: Int) -> Double {
        Double(rep.colorAt(x: x, y: y)?.usingColorSpace(.sRGB)?.alphaComponent ?? 0)
    }

    static func inkedPixels(_ rep: NSBitmapImageRep) -> Int {
        var n = 0
        for y in 0..<rep.pixelsHigh { for x in 0..<rep.pixelsWide where alpha(rep, x, y) > 0.5 { n += 1 } }
        return n
    }

    /// Every pixel's alpha, row by row, quantised so two renders can be compared.
    static func alphas(_ rep: NSBitmapImageRep) -> [UInt8] {
        var out: [UInt8] = []
        for y in 0..<rep.pixelsHigh {
            for x in 0..<rep.pixelsWide { out.append(UInt8(alpha(rep, x, y) * 255)) }
        }
        return out
    }

    static func differing(_ a: [UInt8], _ b: [UInt8]) -> Int {
        zip(a, b).filter { abs(Int($0) - Int($1)) > 40 }.count
    }

    static func save(_ view: some View, named name: String, scale: CGFloat = 1) {
        let renderer = ImageRenderer(content: view)
        renderer.scale = scale
        if let image = renderer.cgImage,
           let png = NSBitmapImageRep(cgImage: image).representation(using: .png, properties: [:]) {
            try? png.write(to: FileManager.default.temporaryDirectory.appendingPathComponent(name))
        }
    }

    // MARK: the outline

    @Test func theOutlineIsThreePiecesOfClosedCurves() {
        #expect(CharacterGeometry.body.count == 1 && CharacterGeometry.hammer.count == 1)
        #expect(CharacterGeometry.eyes.count == 2, "two eyes, each its own loop so each can blink")
        for loop in CharacterGeometry.body + CharacterGeometry.hammer + CharacterGeometry.eyes {
            #expect(loop.count > 8, "a loop of \(loop.count) curves is not a figure")
            #expect(loop.allSatisfy { $0.count == 8 && $0.allSatisfy(\.isFinite) })
            // Each curve starts where the one before it ended, and the last
            // ends where the first began: a closed loop, with no gap.
            for (i, c) in loop.enumerated() {
                let next = loop[(i + 1) % loop.count]
                #expect(abs(c[6] - next[0]) < 1e-4 && abs(c[7] - next[1]) < 1e-4, "gap after curve \(i)")
            }
        }
    }

    @Test func theSilhouetteHasABoxInsideItsFrame() {
        let frame = CGRect(x: 0, y: 0, width: 100, height: 100)
        let box = CharacterSilhouette().path(in: frame).boundingRect
        #expect(!box.isEmpty && box.width > 60 && box.height > 50, "box \(box)")
        #expect(frame.contains(box), "\(box) is not inside \(frame)")
        // A wide frame: the figure keeps its proportions rather than stretching.
        let wide = CGRect(x: 0, y: 0, width: 300, height: 100)
        let b = CharacterSilhouette().path(in: wide).boundingRect
        #expect(abs(b.width / b.height - 1 / CharacterGeometry.aspect) < 0.05, "box \(b)")
        #expect(wide.contains(b) && abs(b.midX - wide.midX) < 1)
    }

    @Test func theEyesAreCutOutOfTheSilhouette() {
        let frame = CGRect(x: 0, y: 0, width: 100, height: 100)
        let body = CharacterRender.paths(.rest, in: frame).body
        let silhouette = CharacterSilhouette().path(in: frame)
        let centres = Self.eyeCentres(in: frame)
        #expect(centres.count == 2)
        for p in centres {
            #expect(body.contains(p), "the eye sits inside the body at \(p)")
            #expect(!silhouette.contains(p), "and is cut out of the silhouette")
        }
    }

    /// The middle of each eye as the frame places it, found from the outline's
    /// own numbers rather than from the code under test.
    static func eyeCentres(in frame: CGRect) -> [CGPoint] {
        let scale = min(frame.width, frame.height / CharacterGeometry.aspect) * (1 - 2 * CharacterRender.margin)
        let origin = CGPoint(x: frame.midX - scale / 2, y: frame.midY - scale * CharacterGeometry.aspect / 2)
        return CharacterGeometry.eyes.map { loop in
            let c = CharacterRender.path(loop).boundingRect
            return CGPoint(x: origin.x + c.midX * scale, y: origin.y + c.midY * scale)
        }
    }

    // MARK: the loop

    @Test func theLoopStartsAndEndsAtTheLogo() {
        #expect(CharacterPhases.pose(at: 0) == .rest)
        #expect(CharacterPhases.pose(at: 1) == .rest)
        #expect(CharacterPhases.pose(at: 7.0) == .rest, "only the fraction of the phase counts")
        #expect(CharacterPhases.pose(at: -0.5) == CharacterPhases.pose(at: 0.5))
        let phases = CharacterPhases.keyframes.map(\.phase)
        #expect(phases == phases.sorted() && phases.first == 0 && phases.last == 1)
        // Two blows a loop: the hammer comes down hard (past 15 degrees) twice.
        let poses = (0..<400).map { CharacterPhases.pose(at: Double($0) / 400).hammer }
        let blows = zip(poses, poses.dropFirst()).filter { $0 < 15 && $1 >= 15 }.count
        #expect(blows == 2, "\(blows) blows to a loop")
    }

    @Test func theTapSwingsBothWaysAndTheBlinkShutsTheEyes() {
        let poses = (0..<200).map { CharacterPhases.pose(at: Double($0) / 200) }
        #expect(poses.map(\.hammer).min()! < -20 && poses.map(\.hammer).max()! > 15, "up, then down")
        #expect(poses.map(\.squash).min()! < -0.05, "the body squats as the hammer lands")
        #expect(poses.map(\.eyes).min()! < 0.2, "the eyes shut")
        #expect(poses.map(\.eyes).max()! <= 1)
    }

    @Test func reduceMotionHasAStaticFrameAndAGentleFade() {
        #expect(CharacterPhases.still == .rest)
        let fades = (0..<240).map { ThinkingCharacter.fade(at: Double($0) / 10) }
        #expect(fades.min()! > 0.4 && fades.max()! <= 1.0, "a fade, never out of sight")
        #expect(fades.max()! - fades.min()! > 0.3, "and one that can be seen")
        let a = Self.render(CharacterPhases.still, points: 64)
        let b = Self.render(CharacterPhases.still, points: 64)
        #expect(a != nil && b != nil)
        #expect(Self.differing(Self.alphas(a!), Self.alphas(b!)) == 0, "still means still")
    }

    @Test func framesFromTheTableDifferFromEachOther() throws {
        let poses = CharacterPhases.frames(6)
        for i in poses.indices {
            for j in poses.indices where j > i {
                #expect(poses[i] != poses[j], "poses \(i) and \(j) are the same")
            }
        }
        let drawn = try poses.map { try #require(Self.render($0, points: 64)) }.map(Self.alphas)
        for i in drawn.indices {
            for j in drawn.indices where j > i {
                let n = Self.differing(drawn[i], drawn[j])
                #expect(n >= 8, "frames \(i) and \(j) differ in \(n) pixels")
            }
        }
    }

    // MARK: the pixels

    @Test(arguments: [16, 64]) func itDrawsSomethingAtThatSize(_ points: Int) throws {
        let frame = CGRect(x: 0, y: 0, width: points, height: points)
        for scheme in [ColorScheme.light, .dark] {
            let rep = try #require(Self.render(.rest, points: CGFloat(points), scheme: scheme))
            #expect(rep.pixelsWide == points && rep.pixelsHigh == points)
            let share = Double(Self.inkedPixels(rep)) / Double(points * points)
            #expect(share > 0.2 && share < 0.75, "\(scheme): \(share) of a \(points) pt frame is ink")
            // Ink takes the foreground colour: dark on light, light on dark.
            let eyes = Self.eyeCentres(in: frame)
            let belly = CGPoint(x: (eyes[0].x + eyes[1].x) / 2, y: max(eyes[0].y, eyes[1].y) + Double(points) * 0.18)
            #expect(CharacterRender.paths(.rest, in: frame).body.contains(belly), "the probe is in the body")
            let x = Int(belly.x), y = Int(belly.y)
            let c = try #require(rep.colorAt(x: x, y: y)?.usingColorSpace(.sRGB))
            #expect(c.alphaComponent > 0.8, "\(scheme): the body at \(x),\(y)")
            if scheme == .light { #expect(c.redComponent < 0.35, "\(scheme) body is dark") }
            else { #expect(c.redComponent > 0.65, "\(scheme) body is light") }
            // Eyes are holes: the middle of each is clearer than the body next to it.
            for p in Self.eyeCentres(in: frame) {
                let hole = Self.alpha(rep, Int(p.x), Int(p.y))
                #expect(hole < 0.7, "\(scheme): the eye at \(p) has alpha \(hole)")
            }
        }
    }

    @Test func everyPhaseStaysInsideTheFrame() {
        let frame = CGRect(x: 0, y: 0, width: 64, height: 64)
        for i in 0..<60 {
            let p = CharacterRender.paths(CharacterPhases.pose(at: Double(i) / 60), in: frame)
            let box = p.body.boundingRect.union(p.hammer.boundingRect)
            #expect(frame.insetBy(dx: 1, dy: 1).contains(box), "phase \(i)/60 reaches \(box)")
        }
    }

    // MARK: the pictures

    @Test func leavesTheSheetsToBeLookedAt() throws {
        let poses = CharacterPhases.frames(6)
        func row(_ points: CGFloat, _ scheme: ColorScheme) -> some View {
            HStack(spacing: points / 4) {
                ForEach(poses.indices, id: \.self) { CharacterFigure(pose: poses[$0]).frame(width: points, height: points) }
            }
            .foregroundStyle(.primary)
            .padding(points / 4)
            .background(scheme == .light ? Color(white: 0.97) : Color(white: 0.13))
            .environment(\.colorScheme, scheme)
        }
        Self.save(VStack(spacing: 0) { row(64, .light); row(64, .dark) }, named: "athena-character-sheet.png")
        Self.save(VStack(spacing: 0) { row(16, .light); row(16, .dark) }, named: "athena-character-16.png")
        Self.save(row(128, .light), named: "athena-character-128.png")
        let dense = CharacterPhases.frames(24)
        Self.save(VStack(spacing: 0) {
            ForEach(0..<3, id: \.self) { r in
                HStack(spacing: 0) { ForEach(0..<8, id: \.self) { CharacterFigure(pose: dense[r * 8 + $0]).frame(width: 96, height: 96) } }
            }
        }.foregroundStyle(.primary).background(Color(white: 0.97)).environment(\.colorScheme, .light), named: "athena-character-loop.png")
        let big = try #require(Self.render(.rest, points: 512, scale: 1))
        #expect(Self.inkedPixels(big) > 60_000)
        if let png = big.representation(using: .png, properties: [:]) {
            try png.write(to: FileManager.default.temporaryDirectory.appendingPathComponent("athena-character-512.png"))
        }
    }

    // MARK: where the app uses it

    /// The conversation's thinking row is the loader beside the word, and the
    /// word is still there: ink in the first 26 pt, then the text after it.
    @Test func theThinkingRowShowsTheMascotAndKeepsItsWord() throws {
        let renderer = ImageRenderer(content: ThinkingRow().frame(width: 200, height: 40))
        renderer.scale = 1
        let rep = NSBitmapImageRep(cgImage: try #require(renderer.cgImage))
        func ink(_ xs: Range<Int>) -> Int {
            var n = 0
            for y in 0..<rep.pixelsHigh { for x in xs where Self.alpha(rep, x, y) > 0.3 { n += 1 } }
            return n
        }
        #expect(ink(0..<26) > 150, "the mascot, \(ink(0..<26)) pixels")
        #expect(ink(34..<100) > 100, "and the word \"Thinking\" after it, \(ink(34..<100)) pixels")
    }
}
