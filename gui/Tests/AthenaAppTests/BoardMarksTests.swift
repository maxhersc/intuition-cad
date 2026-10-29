import AppKit
import Foundation
import Testing
@testable import AthenaApp

/// What is drawn INSIDE a view: text boxes, dimensions, and every mark being
/// selectable, movable, reshapeable, editable and deletable on its own.
@MainActor
struct BoardMarksTests {
    /// The view "Top", 400 x 300 at (100,100) over a 400 x 300 page, at 1:1: a
    /// board point is a page point plus (100,100).
    static func editor() -> (editor: BoardEditor, view: BoardItem) {
        BoardDrawingTests.editor()
    }

    static func stroke(_ editor: inout BoardEditor, from a: CGPoint, to b: CGPoint) {
        BoardDrawingTests.stroke(&editor, from: a, to: b)
    }

    static func marks(_ editor: BoardEditor, _ view: BoardItem) -> [CanvasElement] {
        editor.board.item(view.id)?.sketch?.elements ?? []
    }

    // MARK: text boxes

    @Test func theTextToolOpensABoxThatJoinsTheViewWithItsWordsInOneStep() throws {
        var (editor, view) = Self.editor()
        editor.setTool(.text)
        let before = BoardEditorTests.steps(editor.board)
        BoardEditorTests.click(&editor, 200, 200)
        #expect(editor.editingElement != nil && editor.tool == .select, "open to type, the cursor back")
        #expect(Self.marks(editor, view).isEmpty, "not in the view until it has words")
        editor.editText = "vent slots here"
        editor.commitEditing()
        let text = try #require(Self.marks(editor, view).first)
        #expect(text.kind == .text && text.text == "vent slots here")
        #expect(abs(text.points[0].x - 100) < 0.001, "where it was clicked, in the page's own points")
        #expect(editor.selection == .element(view: view.id, id: text.id))
        #expect(BoardEditorTests.steps(editor.board) == before + 1)

        editor.setTool(.text)
        BoardEditorTests.click(&editor, 300, 300)
        editor.editText = "   "
        editor.commitEditing()
        #expect(Self.marks(editor, view).count == 1, "a box left empty is not kept")
        editor.setTool(.text)
        BoardEditorTests.click(&editor, 300, 300)
        editor.editText = "gone"
        editor.escape()
        #expect(Self.marks(editor, view).count == 1, "Escape throws the words away")
    }

    @Test func doubleClickingATextBoxEditsItAndEmptyingItRemovesIt() throws {
        var (editor, view) = Self.editor()
        editor.board.sketch(view.id) { $0.add(CanvasElement(kind: .text, points: [CanvasPoint(50, 50)], text: "vent")) }
        let text = try #require(Self.marks(editor, view).first)
        BoardEditorTests.click(&editor, 160, 160, count: 2)
        #expect(editor.editingElement?.element.id == text.id && editor.editText == "vent")
        editor.editText = "vent slots"
        editor.commitEditing()
        #expect(Self.marks(editor, view).first?.text == "vent slots")
        BoardEditorTests.click(&editor, 160, 160)
        let opened = editor.editSelectedNote()
        #expect(opened && editor.editingElement != nil, "Return on a selected text box types in it too")
        editor.editText = ""
        editor.commitEditing()
        #expect(Self.marks(editor, view).isEmpty && editor.selection == .item(view.id))
    }

    // MARK: dimensions

    @Test func aDimensionOnASketchAsksForItsValue() throws {
        var (editor, view) = Self.editor()
        editor.setTool(.dimension)
        Self.stroke(&editor, from: CGPoint(x: 150, y: 350), to: CGPoint(x: 450, y: 350))
        let dimension = try #require(Self.marks(editor, view).first)
        #expect(dimension.kind == .dimension && dimension.points == [CanvasPoint(50, 250), CanvasPoint(350, 250)])
        #expect(editor.editingElement?.element.id == dimension.id, "a sketch has no scale: it asks for the size")
        #expect(dimension.dimensionLabel(nil) == "?", "a distance wanted and not given")
        editor.editText = "120 mm"
        editor.commitEditing()
        #expect(Self.marks(editor, view).first?.text == "120 mm" && editor.tool == .select)
        #expect(Self.marks(editor, view).first?.dimensionLabel(nil) == "120 mm")
    }

    @Test func onThePartAsBuiltADimensionMeasuresItself() throws {
        var board = Board()
        let view = board.addView("Top", at: CGPoint(x: 100, y: 100), background: "/no/picture.png",
                                 part: BoardPartRef(millimetresPerPoint: 0.25))!
        var editor = BoardEditor(board: board)
        editor.setTool(.dimension)
        Self.stroke(&editor, from: CGPoint(x: 150, y: 150), to: CGPoint(x: 310, y: 150))
        let dimension = try #require(Self.marks(editor, view).first)
        #expect(editor.editing == nil && editor.selection == .element(view: view.id, id: dimension.id),
                "it says its own value, so it is selected, not opened")
        #expect(dimension.measuredMillimetres(0.25) == 40 && dimension.dimensionLabel(0.25) == "40 mm")
        BoardEditorTests.click(&editor, 230, 150 - 16, count: 2)
        editor.editText = "50 mm"
        editor.commitEditing()
        #expect(Self.marks(editor, view).first?.dimensionLabel(0.25) == "50 mm", "the size wanted wins on the page")
        editor.press(at: CGPoint(x: 230, y: 150))
        editor.release()
        let back = editor.useMeasurement()
        #expect(back && Self.marks(editor, view).first?.dimensionLabel(0.25) == "40 mm")
        #expect(CanvasElement.millimetres(12.34) == "12.3 mm" && CanvasElement.millimetres(40.02) == "40 mm")
    }

    @Test func aPartViewKnowsHowManyMillimetresAPointIs() throws {
        let bodies = try PartTests.bodies()
        let (low, high) = PartMesh.bounds(bodies)
        let (path, size, scale) = try #require(BoardParts.importPicture(bodies, from: .front))
        let perPoint = try #require(scale)
        // Measure the part in its own picture: its leftmost and rightmost
        // pixels, in page points, in millimetres.
        let image = try #require(NSImage(contentsOfFile: path))
        let tiff = try #require(image.tiffRepresentation)
        let bitmap = try #require(NSBitmapImageRep(data: tiff))
        var (left, right) = (bitmap.pixelsWide, 0)
        for y in stride(from: 0, to: bitmap.pixelsHigh, by: 3) {
            for x in 0..<bitmap.pixelsWide where !BoardPartViewTests.paper(bitmap, x, y) {
                left = min(left, x)
                right = max(right, x)
            }
        }
        let fit = min(size.width / image.size.width, size.height / image.size.height)
        let points = Double(right - left + 1) * (image.size.width / Double(bitmap.pixelsWide)) * fit
        let measured = points * perPoint
        let actual = Double(high.x - low.x)
        #expect(abs(measured - actual) / actual < 0.02, "the picture says \(measured) mm, the part is \(actual) mm")
        let corner = try #require(BoardParts.importPicture(bodies, from: .isometric))
        #expect(corner.millimetresPerPoint == nil, "from the corner lengths shrink: no scale")
    }

    // MARK: selecting, moving, reshaping, deleting

    @Test func aClickOnAMarkSelectsItAndOnTheViewsPaperTheView() throws {
        var (editor, view) = Self.editor()
        editor.board.sketch(view.id) { $0.add(CanvasTests.line(50, 50, 250, 50)) }
        let line = try #require(Self.marks(editor, view).first)
        BoardEditorTests.click(&editor, 200, 152)
        #expect(editor.selection == .element(view: view.id, id: line.id))
        #expect(editor.hover(at: CGPoint(x: 200, y: 152)) == .item)
        BoardEditorTests.click(&editor, 400, 350)
        #expect(editor.selection == .item(view.id), "empty paper picks the view, which still moves as a whole")
        editor.press(at: CGPoint(x: 400, y: 350))
        editor.drag(to: CGPoint(x: 450, y: 350))
        editor.release()
        #expect(editor.board.item(view.id)?.x == 150)
    }

    @Test func aMarkMovesInsideItsPageAsOneStep() throws {
        var (editor, view) = Self.editor()
        editor.board.sketch(view.id) {
            $0.add(CanvasElement(kind: .rectangle, points: [CanvasPoint(50, 50), CanvasPoint(150, 100)]))
        }
        let before = BoardEditorTests.steps(editor.board)
        editor.press(at: CGPoint(x: 150, y: 175))         // on its left edge
        editor.drag(to: CGPoint(x: 200, y: 200))
        #expect(Self.marks(editor, view).first?.points.first == CanvasPoint(50, 50), "not kept until let go")
        editor.drag(to: CGPoint(x: 250, y: 225))
        editor.release()
        #expect(Self.marks(editor, view).first?.points == [CanvasPoint(150, 100), CanvasPoint(250, 150)])
        #expect(BoardEditorTests.steps(editor.board) == before + 1)
        #expect(editor.board.item(view.id)?.x == 100, "the view did not move")
        editor.press(at: CGPoint(x: 250, y: 225))
        editor.drag(to: CGPoint(x: 2000, y: 2000))
        editor.release()
        let held = try #require(Self.marks(editor, view).first)
        #expect(held.points == [CanvasPoint(300, 250), CanvasPoint(400, 300)], "held on the page")
        editor.undo()
        editor.undo()
        #expect(Self.marks(editor, view).first?.points.first == CanvasPoint(50, 50))
    }

    @Test func theEndsOfASelectedLineOrDimensionReshapeIt() throws {
        var (editor, view) = Self.editor()
        editor.board.sketch(view.id) {
            $0.add(CanvasElement(kind: .dimension, points: [CanvasPoint(50, 200), CanvasPoint(250, 200)], text: "40"))
        }
        BoardEditorTests.click(&editor, 250, 300)          // select it
        let selected = try #require(editor.selectedElement)
        #expect(editor.hover(at: CGPoint(x: 350, y: 300)) == .handle(.topLeft), "its far end has a handle")
        editor.press(at: CGPoint(x: 350, y: 300))
        editor.drag(to: CGPoint(x: 400, y: 330))
        editor.release()
        let reshaped = try #require(Self.marks(editor, view).first)
        #expect(reshaped.id == selected.element.id && reshaped.points == [CanvasPoint(50, 200), CanvasPoint(300, 230)])
        #expect(reshaped.text == "40", "its value stays")
    }

    @Test func deleteNudgeAndEscapeActOnTheMark() throws {
        var (editor, view) = Self.editor()
        editor.board.sketch(view.id) { $0.add(CanvasTests.line(50, 50, 250, 50)) }
        editor.board.sketch(view.id) { $0.add(CanvasTests.line(50, 200, 250, 200)) }
        BoardEditorTests.click(&editor, 200, 150)
        let nudged = editor.nudge(10, 0)
        #expect(nudged && Self.marks(editor, view).first?.points.first == CanvasPoint(60, 50))
        editor.escape()
        #expect(editor.selection == .item(view.id), "Escape steps out of the mark onto its view")
        BoardEditorTests.click(&editor, 200, 150)
        let before = BoardEditorTests.steps(editor.board)
        let deleted = editor.deleteSelection()
        #expect(deleted && Self.marks(editor, view).count == 1 && editor.board.item(view.id) != nil,
                "only the mark goes, not its view")
        #expect(editor.selection == .item(view.id) && BoardEditorTests.steps(editor.board) == before + 1)
        editor.undo()
        #expect(Self.marks(editor, view).count == 2)
    }

    // MARK: what the agent is told

    @Test func whatIsWrittenInAViewIsSentAsWords() throws {
        var board = Board()
        let view = board.addView("Top", at: .zero, background: "/no/picture.png",
                                 part: BoardPartRef(millimetresPerPoint: 0.25))!
        board.sketch(view.id) { page in
            page.add(CanvasElement(kind: .text, points: [CanvasPoint(10, 10)], text: "vent slots here"))
            page.add(CanvasElement(kind: .dimension, points: [CanvasPoint(0, 100), CanvasPoint(160, 100)],
                                   text: "50 mm"))
            return page.add(CanvasElement(kind: .dimension, points: [CanvasPoint(0, 200), CanvasPoint(0, 248)]))
        }
        let wire = try BoardSendTests.sent(board)
        let item = try #require((wire["items"] as? [[String: Any]])?.first)
        #expect(item["sketch"] == nil && item["texts"] as? [String] == ["vent slots here"])
        let dimensions = try #require(item["dimensions"] as? [[String: Any]])
        #expect(dimensions.count == 2 && dimensions[0]["text"] as? String == "50 mm"
                && dimensions[0]["measured_mm"] as? Double == 40 && dimensions[1]["measured_mm"] as? Double == 12)
        let digest = try #require(try BoardSendTests.python(wire)["digest"] as? String)
        #expect(digest.contains("written on it: \"vent slots here\""), "\(digest)")
        #expect(digest.contains("\"50 mm\" (where it measures 40 mm now)"), "\(digest)")
        #expect(digest.contains("12 mm, as built"), "\(digest)")

        var plain = Board()
        plain.addView("Side", at: .zero)
        let bare = try #require((try BoardSendTests.sent(plain)["items"] as? [[String: Any]])?.first)
        #expect(bare["texts"] == nil && bare["dimensions"] == nil, "nothing written, nothing sent")
    }

    @Test func theWindowShowsTextAndDimensions() throws {
        let bodies = try PartTests.bodies()
        let (path, size, scale) = try #require(BoardParts.importPicture(bodies, from: .front))
        var board = Board()
        let view = board.addView("Front", at: CGPoint(x: 300, y: 40), size: size, background: path,
                                 part: BoardPartRef(millimetresPerPoint: scale))!
        board.sketch(view.id) { page in
            page.add(CanvasElement(kind: .dimension, points: [CanvasPoint(60, size.height - 30),
                                                              CanvasPoint(340, size.height - 30)]))
            page.add(CanvasElement(kind: .dimension, points: [CanvasPoint(370, 40), CanvasPoint(370, size.height - 60)],
                                   text: "90 mm"))
            return page.add(CanvasElement(kind: .text, points: [CanvasPoint(20, 20)], text: "taller here"))
        }
        let sketch = board.addView("Side", at: CGPoint(x: 300, y: 500))!
        board.sketch(sketch.id) { page in
            page.add(CanvasElement(kind: .rectangle, points: [CanvasPoint(60, 60), CanvasPoint(340, 220)]))
            return page.add(CanvasElement(kind: .dimension, points: [CanvasPoint(60, 250), CanvasPoint(340, 250)]))
        }
        var editor = BoardEditor(board: board)
        editor.fit(in: CGSize(width: 1180, height: 780))
        let mark = try #require(editor.board.item(view.id)?.sketch?.elements.first)
        editor.press(at: editor.viewport.toScreen(BoardEditor.boardPoint(mark.points[0], in: view)))
        editor.release()
        _ = try #require(BoardWindowRenderTests.render(editor, as: "board-marks"))
        if let dir = ProcessInfo.processInfo.environment["ATHENA_BOARD_PNG"], let png = BoardRender.png(board) {
            try png.write(to: URL(fileURLWithPath: dir).appendingPathComponent("board-marks-export.png"))
        }
    }
}
