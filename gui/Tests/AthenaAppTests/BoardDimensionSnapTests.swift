import AppKit
import Foundation
import Testing
@testable import AthenaApp

/// A dimension's ends find what is there (a mark's corner, an edge of the
/// picture), its direction locks to across, up or a diagonal, it says its
/// angle, and Auto Align turns all of it off.
@MainActor
struct BoardDimensionSnapTests {
    /// A 400 x 300 picture, white with a black block from (100, 60) to
    /// (300, 220): edges at x 100 and 300, y 60 and 220 (not the same distance
    /// from the top as from the bottom, so a picture read upside down shows).
    static func block() throws -> String {
        let data = try #require(CanvasRender.bitmap(width: 400, height: 300) { context in
            context.setFillColor(CGColor(gray: 1, alpha: 1))
            context.fill(CGRect(x: 0, y: 0, width: 400, height: 300))
            context.setFillColor(CGColor(gray: 0, alpha: 1))
            context.fill(CGRect(x: 100, y: 60, width: 200, height: 160))
        })
        let url = FileManager.default.temporaryDirectory.appendingPathComponent("block-\(UUID().uuidString).png")
        try data.write(to: url)
        return url.path
    }

    /// The block as a view of the part at (100,100), its page 400 x 300 at 1:1
    /// on the board, half a millimetre a point.
    static func editor() throws -> (editor: BoardEditor, view: BoardItem) {
        var board = Board()
        let view = board.addView("Front", at: CGPoint(x: 100, y: 100), background: try block(),
                                 part: BoardPartRef(millimetresPerPoint: 0.5))!
        var editor = BoardEditor(board: board)
        editor.setTool(.dimension)
        return (editor, view)
    }

    static func near(_ a: CGPoint, _ b: CGPoint, _ within: Double = 1.5) -> Bool {
        CanvasElement.gap(a, b) <= within
    }

    // MARK: the rules

    @Test func aDirectionCloseToAcrossUpOrADiagonalLocksToIt() {
        let o = CGPoint(x: 0, y: 0)
        let level = DimensionSnap.lockAngle(CGPoint(x: 100, y: 5), from: o)
        #expect(abs(level.y) < 1e-9 && abs(level.x - (100 * 100 + 25).squareRoot()) < 1e-9, "3° locks level, length kept")
        let diagonal = DimensionSnap.lockAngle(CGPoint(x: 100, y: -93), from: o)
        #expect(abs(diagonal.x + diagonal.y) < 1e-9, "43° locks to 45°")
        let free = CGPoint(x: 100, y: 58)
        #expect(DimensionSnap.lockAngle(free, from: o) == free, "30° stays 30°")
    }

    @Test func theEdgesOfAPictureAreFoundInItsPixels() throws {
        let map = try #require(EdgeMap.of(try Self.block()))
        #expect(map.width == 400 && map.height == 300)
        #expect(map.strength(100, 150) > EdgeMap.threshold && map.strength(300, 150) > EdgeMap.threshold)
        #expect(map.strength(200, 60) > EdgeMap.threshold && map.strength(200, 220) > EdgeMap.threshold,
                "the top edge is at the top: rows are not upside down")
        #expect(map.strength(200, 79) < 0.05 && map.strength(200, 239) < 0.05, "and not where a flipped picture has them")
        #expect(map.strength(200, 150) < 0.05 && map.strength(30, 30) < 0.05, "flat paper and flat block are no edge")
        let page = CGSize(width: 400, height: 300)
        let found = try #require(DimensionSnap.edge(near: CGPoint(x: 94, y: 150), in: map, page: page, reach: 9))
        #expect(abs(found.x - 100) <= 1.5 && found.y == 150, "onto the left edge: \(found)")
        let along = try #require(DimensionSnap.edge(near: CGPoint(x: 293, y: 150), in: map, page: page, reach: 9,
                                                    direction: CGVector(dx: 1, dy: 0)))
        #expect(abs(along.x - 300) <= 1.5 && along.y == 150, "slid along its own line onto the right edge: \(along)")
        #expect(DimensionSnap.edge(near: CGPoint(x: 200, y: 150), in: map, page: page, reach: 9) == nil,
                "nothing in reach, nothing found")
        #expect(DimensionSnap.edge(near: CGPoint(x: 294, y: 150), in: map, page: page, reach: 9,
                                   direction: CGVector(dx: 0, dy: 1)) == nil,
                "an upright dimension's end looks up and down its own line, not sideways onto the right edge")
    }

    @Test func aMarksCornerWinsOverAnEdge() {
        let rect = CanvasElement(kind: .rectangle, points: [CanvasPoint(10, 10), CanvasPoint(60, 40)])
        #expect(DimensionSnap.keypoints(rect).contains(CGPoint(x: 60, y: 10)))
        let (placed, held) = DimensionSnap.snap(CGPoint(x: 57, y: 13), from: nil, marks: [rect], map: nil,
                                                page: CGSize(width: 400, height: 300), reach: 9)
        #expect(placed == CGPoint(x: 60, y: 10) && held)
        let (free, loose) = DimensionSnap.snap(CGPoint(x: 200, y: 200), from: nil, marks: [rect], map: nil,
                                               page: CGSize(width: 400, height: 300), reach: 9)
        #expect(free == CGPoint(x: 200, y: 200) && !loose)
        let (locked, caught) = DimensionSnap.snap(CGPoint(x: 300, y: 203), from: CGPoint(x: 100, y: 200), marks: [],
                                                  map: nil, page: CGSize(width: 400, height: 300), reach: 9)
        #expect(abs(locked.y - 200) < 1e-9 && !caught, "a direction locked is not a catch: no ring is drawn for it")
    }

    // MARK: drawing one

    @Test func aDimensionDrawnAcrossThePartLandsOnItsEdgesLevel() throws {
        var (editor, view) = try Self.editor()
        // Pressed a little left of the block's left edge, let go a little short
        // of its right edge and a hair low: it runs edge to edge, level.
        editor.press(at: CGPoint(x: 100 + 95, y: 100 + 150))
        editor.drag(to: CGPoint(x: 100 + 200, y: 100 + 151))
        editor.drag(to: CGPoint(x: 100 + 294, y: 100 + 153))
        #expect(editor.snapMark != nil, "where it caught is shown while it is placed")
        editor.release()
        #expect(editor.snapMark == nil)
        let dimension = try #require(editor.board.item(view.id)?.sketch?.elements.first)
        let a = dimension.points[0].cg, b = dimension.points[1].cg
        #expect(Self.near(a, CGPoint(x: 100, y: 150)) && Self.near(b, CGPoint(x: 300, y: 150)), "\(a) \(b)")
        #expect(abs(a.y - b.y) < 1e-9, "exactly level")
        let measured = try #require(dimension.measuredMillimetres(0.5))
        #expect(abs(measured - 100) <= 1, "the block is 200 points, 100 mm: \(measured)")
        #expect(!dimension.dimensionLabel(0.5).contains("∠"), "a level dimension says no angle")
    }

    @Test func withCommandHeldItGoesExactlyWhereItIsPut() throws {
        var (editor, view) = try Self.editor()
        editor.snapping = false
        BoardDrawingTests.stroke(&editor, from: CGPoint(x: 195, y: 250), to: CGPoint(x: 394, y: 253))
        let dimension = try #require(editor.board.item(view.id)?.sketch?.elements.first)
        #expect(dimension.points == [CanvasPoint(95, 150), CanvasPoint(294, 153)])
        let source = try String(contentsOf: URL(fileURLWithPath: #filePath).deletingLastPathComponent()
            .deletingLastPathComponent().deletingLastPathComponent()
            .appendingPathComponent("Sources/AthenaApp/BoardView.swift"), encoding: .utf8)
        #expect(source.contains("editor.snapping = !NSEvent.modifierFlags.contains(.command)"),
                "things always snap into line, and ⌘ alone puts them exactly where they are")
        #expect(!source.contains("AutoAlignToggle"), "there is no switch to turn it off")
    }

    @Test func reshapingAnEndSnapsItToo() throws {
        var (editor, view) = try Self.editor()
        editor.board.sketch(view.id) {
            $0.add(CanvasElement(kind: .dimension, points: [CanvasPoint(100, 150), CanvasPoint(250, 150)]))
        }
        editor.setTool(.select)
        BoardEditorTests.click(&editor, 270, 250)                   // select it, on its line
        editor.press(at: CGPoint(x: 350, y: 250))                   // its far end
        editor.drag(to: CGPoint(x: 396, y: 252))
        editor.release()
        let end = try #require(editor.board.item(view.id)?.sketch?.elements.first?.points[1])
        #expect(Self.near(end.cg, CGPoint(x: 300, y: 150)), "onto the right edge, level: \(end)")
    }

    // MARK: its angle

    @Test func aSlantedDimensionSaysItsAngle() throws {
        let up = CanvasElement(kind: .dimension, points: [CanvasPoint(0, 100), CanvasPoint(100, 0)])
        #expect(up.dimensionAngle == 45 && up.isOblique && up.dimensionLabel(0.5) == "70.7 mm ∠ 45°")
        let down = CanvasElement(kind: .dimension, points: [CanvasPoint(0, 0), CanvasPoint(100, 100)])
        #expect(down.dimensionAngle == 135, "measured counter-clockwise from the horizontal, as on paper")
        let level = CanvasElement(kind: .dimension, points: [CanvasPoint(100, 0), CanvasPoint(0, 0)])
        #expect(level.dimensionAngle == 0 && !level.isOblique, "a dimension has no direction: 180 is 0")
        let upright = CanvasElement(kind: .dimension, points: [CanvasPoint(0, 0), CanvasPoint(0, 80)], text: "40")
        #expect(upright.dimensionAngle == 90 && upright.dimensionLabel(nil) == "40")
        #expect(CanvasElement.degrees(33.33) == "33.3°" && CanvasElement.degrees(30.01) == "30°")

        var board = Board()
        let view = board.addView("Top", at: .zero, background: "/no/picture.png",
                                 part: BoardPartRef(millimetresPerPoint: 0.5))!
        board.sketch(view.id) { page in
            page.add(up)
            return page.add(level)
        }
        let wire = try BoardSendTests.sent(board)
        let dims = try #require((wire["items"] as? [[String: Any]])?.first?["dimensions"] as? [[String: Any]])
        #expect(dims[0]["angle_deg"] as? Double == 45 && dims[1]["angle_deg"] == nil, "only a slant sends an angle")
        let digest = try #require(try BoardSendTests.python(wire)["digest"] as? String)
        #expect(digest.contains("70.7 mm, as built (the user marked it, gave no other value) at 45° to the horizontal"),
                "\(digest)")
    }

    @Test func theWindowShowsWhereADimensionCaught() throws {
        let bodies = try PartTests.bodies()
        let (path, size, scale) = try #require(BoardParts.importPicture(bodies, from: .front))
        var board = Board()
        let view = board.addView("Front", at: CGPoint(x: 200, y: 60), size: size, background: path,
                                 part: BoardPartRef(millimetresPerPoint: scale))!
        board.sketch(view.id) {
            $0.add(CanvasElement(kind: .dimension, points: [CanvasPoint(120, 60), CanvasPoint(300, 200)]))
        }
        var editor = BoardEditor(board: board)
        editor.fit(in: CGSize(width: 1180, height: 780))
        editor.setTool(.dimension)
        let from = editor.viewport.toScreen(BoardEditor.boardPoint(CanvasPoint(60, size.height - 40), in: view))
        let to = editor.viewport.toScreen(BoardEditor.boardPoint(CanvasPoint(340, size.height - 37), in: view))
        editor.press(at: from)
        editor.drag(to: to)
        _ = try #require(BoardWindowRenderTests.render(editor, as: "board-dimension-snap"))
        editor.release()
        if let dir = ProcessInfo.processInfo.environment["ATHENA_BOARD_PNG"], let png = BoardRender.png(editor.board) {
            try png.write(to: URL(fileURLWithPath: dir).appendingPathComponent("board-dimension-snap-export.png"))
        }
    }
}
