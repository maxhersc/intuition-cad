import AppKit
import Foundation
import Testing
@testable import AthenaApp

/// The drawing tools' marks line up: ends take other marks' corners and the
/// picture's edges, lock to across, up, a diagonal or a square, line up with
/// other marks along guides, and a mark moved lines up by its edges and middle.
@MainActor
struct BoardMarkSnapTests {
    static let page = CGSize(width: 400, height: 300)
    /// A rectangle from (50,50) to (150,120): corners (50|150, 50|120), middles x 100 / y 85.
    static let box = CanvasElement(kind: .rectangle, points: [CanvasPoint(50, 50), CanvasPoint(150, 120)])

    static func place(_ point: CGPoint, from start: CGPoint? = nil, kind: CanvasElement.Kind,
                      marks: [CanvasElement] = [box], map: EdgeMap? = nil) -> (point: CGPoint, held: Bool, guides: [BoardGuide]) {
        MarkSnap.place(point, from: start, kind: kind, marks: marks, map: map, page: page, reach: 9)
    }

    // MARK: the rules

    @Test func aPointTakesAnotherMarksCornerOrMiddle() {
        for kind in [CanvasElement.Kind.line, .arrow, .rectangle, .ellipse] {
            let corner = Self.place(CGPoint(x: 153, y: 122), kind: kind)
            #expect(corner.point == CGPoint(x: 150, y: 120) && corner.held && corner.guides.isEmpty, "\(kind)")
        }
        let middle = Self.place(CGPoint(x: 103, y: 117), kind: .line)
        #expect(middle.point == CGPoint(x: 100, y: 120) && middle.held, "the middle of the bottom edge")
        let far = Self.place(CGPoint(x: 300, y: 250), kind: .line)
        #expect(far.point == CGPoint(x: 300, y: 250) && !far.held && far.guides.isEmpty)
    }

    @Test func aPointLinesUpWithAnotherMarksPointsAlongAGuide() {
        let across = Self.place(CGPoint(x: 152, y: 250), kind: .rectangle)
        #expect(across.point == CGPoint(x: 150, y: 250) && !across.held)
        #expect(across.guides == [BoardGuide(axis: .vertical, position: 150, from: 50, to: 250)],
                "a guide from the box's top corner to the point: \(across.guides)")
        let level = Self.place(CGPoint(x: 300, y: 118), kind: .ellipse)
        #expect(level.point == CGPoint(x: 300, y: 120) && level.guides.first?.axis == .horizontal)
        #expect(level.guides.first?.from == 50 && level.guides.first?.to == 300)
        let above = Self.place(CGPoint(x: 152, y: 10), kind: .rectangle)
        #expect(above.guides == [BoardGuide(axis: .vertical, position: 150, from: 10, to: 120)],
                "from the point down to the far end of the box's side: \(above.guides)")
        let left = Self.place(CGPoint(x: 20, y: 118), kind: .line)
        #expect(left.guides == [BoardGuide(axis: .horizontal, position: 120, from: 20, to: 150)],
                "from the point to the far end of the box's side: \(left.guides)")
        let both = Self.place(CGPoint(x: 152, y: 123), kind: .line, marks: [Self.box, CanvasElement(
            kind: .line, points: [CanvasPoint(150, 400), CanvasPoint(10, 400)])])
        #expect(both.point == CGPoint(x: 150, y: 120), "a corner outright, not two guides")
    }

    @Test func aLineLocksToAcrossUpOrADiagonalAndStillLinesUpAlongItsFreeAxis() {
        let start = CGPoint(x: 0, y: 200)
        let lock = Self.place(CGPoint(x: 300, y: 203), from: start, kind: .line)
        #expect(lock.point.y == 200 && !lock.held && lock.guides.isEmpty, "locked level, nothing to catch")
        let lined = Self.place(CGPoint(x: 152, y: 203), from: start, kind: .arrow)
        #expect(lined.point == CGPoint(x: 150, y: 200), "level, and its end lined up with the box's side")
        #expect(lined.guides.map(\.axis) == [.vertical])
        let upright = Self.place(CGPoint(x: 203, y: 118), from: CGPoint(x: 200, y: 300), kind: .line)
        #expect(upright.point == CGPoint(x: 200, y: 120), "upright, lined up with the box's bottom")
        #expect(upright.guides.map(\.axis) == [.horizontal])
        // A diagonal is fixed both ways: lining up would turn it.
        let diagonal = Self.place(CGPoint(x: 151, y: 149), from: .zero, kind: .line)
        let side = (151.0 * 151 + 149 * 149).squareRoot() / 2.0.squareRoot()
        #expect(abs(diagonal.point.x - side) < 1e-6 && abs(diagonal.point.y - side) < 1e-6 && diagonal.guides.isEmpty)
        let free = Self.place(CGPoint(x: 300, y: 250), from: .zero, kind: .line)
        #expect(free.point == CGPoint(x: 300, y: 250), "40° stays 40°")
    }

    @Test func aRectangleOrEllipseLocksToASquareWhenCloseToOne() {
        for kind in [CanvasElement.Kind.rectangle, .ellipse] {
            let square = Self.place(CGPoint(x: 290, y: 296), from: CGPoint(x: 200, y: 200), kind: kind, marks: [])
            #expect(square.point == CGPoint(x: 296, y: 296), "\(kind): the larger side")
            let wide = Self.place(CGPoint(x: 350, y: 250), from: CGPoint(x: 200, y: 200), kind: kind, marks: [])
            #expect(wide.point == CGPoint(x: 350, y: 250), "\(kind): a rectangle stays a rectangle")
        }
        let left = Self.place(CGPoint(x: 110, y: 104), from: CGPoint(x: 200, y: 200), kind: .rectangle, marks: [])
        #expect(left.point == CGPoint(x: 104, y: 104), "dragged up and left, the larger side: \(left.point)")
    }

    @Test func aPointSlidesOntoAnEdgeOfThePictureWhenNothingElseCaught() throws {
        let map = try #require(EdgeMap.of(try BoardDimensionSnapTests.block()))
        let edge = Self.place(CGPoint(x: 94, y: 150), kind: .rectangle, marks: [], map: map)
        #expect(abs(edge.point.x - 100) <= 1.5 && edge.held)
        // A line up with a mark wins over an edge.
        let lined = MarkSnap.place(CGPoint(x: 98, y: 150), from: nil, kind: .line, marks: [CanvasElement(
            kind: .rectangle, points: [CanvasPoint(96, 10), CanvasPoint(150, 20)])], map: map, page: Self.page, reach: 9)
        #expect(lined.point.x == 96 && !lined.held && lined.guides.count == 1)
    }

    @Test func aMovedMarkLinesUpByItsEdgesAndMiddleWithTheOthersAndThePage() {
        let moving = CGRect(x: 200, y: 53, width: 60, height: 50)
        let result = MarkSnap.align(moving, among: [Self.box], page: Self.page, reach: 6)
        #expect(result.offset == CGSize(width: 0, height: -3), "its top onto the box's top")
        #expect(result.guides.contains { $0.axis == .horizontal && $0.position == 50 })
        let toPage = MarkSnap.align(CGRect(x: 4, y: 150, width: 60, height: 50), among: [], page: Self.page, reach: 6)
        #expect(toPage.offset == CGSize(width: -4, height: 0), "its left onto the page's edge")
        let centre = MarkSnap.align(CGRect(x: 172, y: 140, width: 60, height: 20), among: [], page: Self.page, reach: 6)
        #expect(centre.offset.width == -2 && centre.offset.height == 0, "its middle onto the page's: \(centre.offset)")
        let none = MarkSnap.align(CGRect(x: 300, y: 200, width: 30, height: 30), among: [Self.box], page: Self.page, reach: 6)
        #expect(none.offset == .zero && none.guides.isEmpty)
    }

    // MARK: in the editor

    /// A view at (100,100): a board point is a page point plus (100,100).
    static func editor(tool: BoardTool? = nil, marks: [CanvasElement] = [box]) -> (editor: BoardEditor, view: BoardItem) {
        var board = Board()
        let view = board.addView("Top", at: CGPoint(x: 100, y: 100))!
        board.sketch(view.id) { page in
            marks.forEach { page.add($0) }
            return true
        }
        var editor = BoardEditor(board: board)
        if let tool { editor.setTool(tool) }
        return (editor, view)
    }

    static func at(_ x: Double, _ y: Double) -> CGPoint { CGPoint(x: 100 + x, y: 100 + y) }

    @Test func drawingALineLocksLevelLinesUpAndShowsItsGuideWhileItIsDrawn() throws {
        var (editor, view) = Self.editor(tool: .line)
        editor.press(at: Self.at(10, 200))
        editor.drag(to: Self.at(80, 201))
        editor.drag(to: Self.at(152, 203))
        #expect(!editor.guides.isEmpty, "the guide shows while the line is placed")
        #expect(editor.guides.first?.axis == .vertical && editor.guides.first?.position == 250,
                "on the board: page x 150 is board x 250 (\(editor.guides))")
        editor.drag(to: Self.at(200, 262))
        #expect(editor.guides.isEmpty, "and goes when the end moves on to a place that lines up with nothing")
        editor.drag(to: Self.at(152, 203))
        editor.snapping = false                                 // Command pressed mid-drag
        editor.drag(to: Self.at(153, 205))
        #expect(editor.guides.isEmpty, "none once Auto Align is off")
        editor.snapping = true
        editor.drag(to: Self.at(152, 203))
        editor.release()
        #expect(editor.guides.isEmpty && editor.snapMark == nil)
        let line = try #require(editor.board.item(view.id)?.sketch?.elements.last)
        #expect(line.kind == .line && line.points[0] == CanvasPoint(10, 200) && line.points[1] == CanvasPoint(150, 200))
    }

    @Test func aRectangleStartsOnAMarksCornerAndSquaresUp() throws {
        var (editor, view) = Self.editor(tool: .rectangle)
        editor.press(at: Self.at(153, 123))
        editor.drag(to: Self.at(200, 180))
        editor.drag(to: Self.at(244, 215))
        editor.release()
        let drawn = try #require(editor.board.item(view.id)?.sketch?.elements.last)
        #expect(drawn.points[0] == CanvasPoint(150, 120), "its first corner on the box's")
        let b = drawn.points[1]
        #expect(abs((b.x - 150) - (b.y - 120)) < 1e-9, "a square: \(b)")
    }

    @Test func autoAlignOffDrawsExactlyWhereYouPutIt() throws {
        var (editor, view) = Self.editor(tool: .rectangle)
        editor.snapping = false
        BoardDrawingTests.stroke(&editor, from: Self.at(153, 123), to: Self.at(244, 262))
        let drawn = try #require(editor.board.item(view.id)?.sketch?.elements.last)
        #expect(drawn.points == [CanvasPoint(153, 123), CanvasPoint(244, 262)] && editor.guides.isEmpty)
    }

    @Test func aPenStrokeIsFreehandAndNeverSnaps() throws {
        var (editor, view) = Self.editor(tool: .pen)
        BoardDrawingTests.stroke(&editor, from: Self.at(153, 123), to: Self.at(244, 262))
        let stroke = try #require(editor.board.item(view.id)?.sketch?.elements.last)
        #expect(stroke.kind == .pen && stroke.points.first == CanvasPoint(153, 123) && stroke.points.last == CanvasPoint(244, 262))
    }

    @Test func movingAMarkLinesItUpAndShowsTheGuideAndReleaseKeepsIt() throws {
        let other = CanvasElement(kind: .rectangle, points: [CanvasPoint(200, 53), CanvasPoint(260, 103)])
        var (editor, view) = Self.editor(marks: [Self.box, other])
        BoardEditorTests.click(&editor, Self.at(230, 53).x, Self.at(230, 53).y)          // select it by its top edge
        #expect(editor.selectedElement?.element.id == other.id)
        editor.press(at: Self.at(230, 53))
        editor.drag(to: Self.at(233, 50))
        editor.drag(to: Self.at(236, 48))
        #expect(editor.guides.contains { $0.axis == .horizontal && $0.position == 150 }, "the box's top, on the board: \(editor.guides)")
        editor.release()
        #expect(editor.guides.isEmpty)
        let moved = try #require(editor.board.item(view.id)?.sketch?.element(other.id))
        #expect(moved.points[0] == CanvasPoint(200, 50) && moved.points[1] == CanvasPoint(260, 100),
                "top onto the box's top, and (at 206) its left onto the page's middle at 200: \(moved.points)")

        var (exact, exactView) = Self.editor(marks: [Self.box, other])
        exact.snapping = false
        BoardEditorTests.click(&exact, Self.at(230, 53).x, Self.at(230, 53).y)
        exact.press(at: Self.at(230, 53))
        exact.drag(to: Self.at(233, 50))
        exact.drag(to: Self.at(236, 48))
        exact.release()
        #expect(exact.board.item(exactView.id)?.sketch?.element(other.id)?.points[0] == CanvasPoint(206, 48))
    }

    @Test func reshapingAnEndOfALineOrAShapeSnapsToo() throws {
        let line = CanvasElement(kind: .line, points: [CanvasPoint(250, 200), CanvasPoint(300, 200)])
        var (editor, view) = Self.editor(marks: [Self.box, line])
        BoardEditorTests.click(&editor, Self.at(275, 200).x, Self.at(275, 200).y)
        editor.press(at: Self.at(300, 200))
        editor.drag(to: Self.at(210, 190))
        editor.drag(to: Self.at(153, 123))
        editor.release()
        let end = try #require(editor.board.item(view.id)?.sketch?.element(line.id)?.points[1])
        #expect(end == CanvasPoint(150, 120), "the end onto the box's corner")
    }
}
