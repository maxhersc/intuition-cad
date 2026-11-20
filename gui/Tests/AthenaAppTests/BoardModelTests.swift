import AppKit
import Foundation
import simd
import Testing
@testable import AthenaApp

/// The board as a place to lay out inspiration: 3D models of the project's
/// parts that turn with two fingers, and lines pulled side to side. What is
/// checked is what the agent and the board are left with; how the turn feels
/// is the owner's to judge.
@MainActor
struct BoardModelTests {
    static var mesh: String {
        get throws { try #require(Bundle.module.url(forResource: "part-mesh", withExtension: "json")).path }
    }

    /// A model of the fixture's part at (100, 100), selected, at 1:1.
    static func editor() throws -> (editor: BoardEditor, model: BoardItem) {
        var board = Board()
        let model = BoardModel(mesh: try mesh)
        let added = board.addView("3D model", at: CGPoint(x: 100, y: 100), size: BoardItem.modelSize,
                                  background: "/none.png", part: BoardPartRef(), model: model)
        let item = try #require(added)
        var editor = BoardEditor(board: board)
        BoardEditorTests.select(&editor, 260, 260)
        return (editor, item)
    }

    @Test func fingersAcrossTurnItAboutTheVerticalAndUpAndDownTipIt() {
        let start = SIMD3<Double>(PartMesh.reviewDirection)
        let across = BoardModel.turned(start, by: CGSize(width: 40, height: 0))
        #expect(abs(across.z - start.z) < 1e-9, "turning across keeps the height it is seen from")
        #expect(abs(atan2(across.y, across.x) - atan2(start.y, start.x) + 40 * BoardModel.turnPerPoint) < 1e-9)
        let tipped = BoardModel.turned(start, by: CGSize(width: 0, height: 30))
        #expect(tipped.z > start.z)
        var far = start
        for _ in 0..<50 { far = BoardModel.turned(far, by: CGSize(width: 0, height: 100)) }
        #expect(abs(asin(far.z) - BoardModel.steepest) < 1e-9, "never straight down on it")
        #expect(abs((far.x * far.x + far.y * far.y + far.z * far.z) - 1) < 1e-9)
    }

    @Test func onlyTheSelectedModelUnderThePointerTurnsAndATurnIsOneStep() throws {
        var (editor, model) = try Self.editor()
        #expect(editor.turnable(at: CGPoint(x: 260, y: 260))?.id == model.id)
        #expect(editor.turnable(at: CGPoint(x: 600, y: 600)) == nil, "off it, the board pans")
        let before = BoardEditorTests.steps(editor.board)
        let toward = BoardModel.turned(model.model!.direction, by: CGSize(width: 50, height: 10))
        editor.turn(model.id, toward: toward, picture: "live")
        #expect(editor.shown.item(model.id)?.sketch?.backgroundImage == "live", "drawn turned at once")
        #expect(editor.board.item(model.id)?.sketch?.backgroundImage == "/none.png", "not yet a step")
        let done = editor.finishTurn(picture: "/turned.png")
        #expect(done && BoardEditorTests.steps(editor.board) == before + 1)
        let turned = try #require(editor.board.item(model.id))
        #expect(turned.sketch?.backgroundImage == "/turned.png")
        #expect(simd_distance(turned.model!.direction, toward) < 1e-9)
        editor.undo()
        #expect(editor.board.item(model.id)?.sketch?.backgroundImage == "/none.png")

        // A turn whose picture could not be written leaves it as it was.
        editor.turn(model.id, toward: toward, picture: "live")
        #expect(!editor.finishTurn(picture: nil) && editor.board.item(model.id)?.sketch?.backgroundImage == "/none.png")
        #expect(editor.turning == nil)

        BoardEditorTests.click(&editor, 700, 700)
        #expect(editor.turnable(at: CGPoint(x: 260, y: 260)) == nil, "a model not selected is scrolled past")
    }

    @Test func zoomingASelectedModelIsOneStepAndLeavesTheBoardWhereItIs() throws {
        var (editor, model) = try Self.editor()
        let board = editor.viewport
        #expect(editor.zoomLevel(model) == 1)
        let before = BoardEditorTests.steps(editor.board)
        editor.turn(model.id, toward: model.model!.direction, zoom: 2.5, picture: "live")
        editor.turn(model.id, toward: model.model!.direction, zoom: BoardModel.clamped(2.5 * 100), picture: "live")
        #expect(editor.zoomLevel(editor.shown.item(model.id)!) == BoardModel.zoomRange.upperBound, "never past the limit")
        #expect(editor.board.item(model.id)?.model?.zoom == nil, "not yet a step")
        editor.turn(model.id, toward: model.model!.direction, zoom: 2.5, picture: "live")
        #expect(editor.finishTurn(picture: "/zoomed.png") && BoardEditorTests.steps(editor.board) == before + 1)
        #expect(editor.board.item(model.id)?.model?.zoomLevel == 2.5)
        #expect(editor.viewport == board, "the board did not zoom")
        editor.undo()
        #expect(editor.board.item(model.id)?.model?.zoomLevel == 1)
    }

    @Test func slidingASelectedModelIsOneStepAndLeavesTheBoardWhereItIs() throws {
        var (editor, model) = try Self.editor()
        let board = editor.viewport
        #expect(editor.panOffset(model) == .zero)
        let before = BoardEditorTests.steps(editor.board)
        editor.turn(model.id, toward: model.model!.direction, pan: SIMD2(0.25, -0.1), picture: "live")
        editor.turn(model.id, toward: model.model!.direction, pan: SIMD2(100, -100), picture: "live")
        #expect(editor.panOffset(editor.shown.item(model.id)!) == SIMD2(BoardModel.panLimit, -BoardModel.panLimit),
                "never off the frame")
        #expect(editor.board.item(model.id)?.model?.pan == nil, "not yet a step")
        editor.turn(model.id, toward: model.model!.direction, pan: SIMD2(0.25, -0.1), picture: "live")
        #expect(editor.finishTurn(picture: "/slid.png") && BoardEditorTests.steps(editor.board) == before + 1)
        #expect(editor.board.item(model.id)?.model?.panOffset == SIMD2(0.25, -0.1))
        #expect(editor.viewport == board, "the board did not pan")
        editor.undo()
        #expect(editor.board.item(model.id)?.model?.panOffset == .zero)
    }

    @Test func aSlidModelIsDrawnWhereItWasSlidTo() throws {
        let renderer = try #require(BoardModelRenderer.shared(mesh: try Self.mesh, body: nil))
        let size = CGSize(width: 120, height: 120)
        let toward = SIMD3<Double>(PartMesh.reviewDirection)
        let centred = try #require(renderer.image(toward: toward, size: size).tiffRepresentation)
        let slid = try #require(renderer.image(toward: toward, pan: SIMD2(0.3, 0), size: size).tiffRepresentation)
        let back = try #require(renderer.image(toward: toward, pan: SIMD2<Double>.zero, size: size).tiffRepresentation)
        #expect(centred != slid)
        #expect(centred == back, "the same picture when put back")
    }

    @Test func aZoomedModelIsDrawnCloser() throws {
        let renderer = try #require(BoardModelRenderer.shared(mesh: try Self.mesh, body: nil))
        let size = CGSize(width: 120, height: 120)
        let whole = try #require(renderer.image(toward: SIMD3(PartMesh.reviewDirection), size: size).tiffRepresentation)
        let close = try #require(renderer.image(toward: SIMD3(PartMesh.reviewDirection), zoom: 3, size: size).tiffRepresentation)
        #expect(whole != close)
        let again = try #require(renderer.image(toward: SIMD3(PartMesh.reviewDirection), zoom: 1, size: size).tiffRepresentation)
        #expect(whole == again, "zooming back gives the first picture")
    }

    @Test func aModelIsDrawnFromItsMeshWhicheverWayItFaces() throws {
        let renderer = try #require(BoardModelRenderer.shared(mesh: try Self.mesh, body: nil))
        let size = CGSize(width: 120, height: 120)
        let front = renderer.image(toward: SIMD3(PartMesh.reviewDirection), size: size)
        let turned = renderer.image(toward: BoardModel.turned(SIMD3(PartMesh.reviewDirection),
                                                              by: CGSize(width: 150, height: 0)), size: size)
        let a = try #require(front.tiffRepresentation), b = try #require(turned.tiffRepresentation)
        #expect(a != b, "turned, it is a different picture")
        #expect(BoardModelRenderer.shared(mesh: "/no/such/mesh.json", body: nil) == nil)
    }

    @Test func theAgentIsSentThePictureNotTheMeshAndNoSides() throws {
        var (editor, model) = try Self.editor()
        let added = editor.board.addNote("Like this, but taller", at: CGPoint(x: 600, y: 100))
        let note = try #require(added)
        editor.board.connect(note.id, model.id, fromSide: .left, toSide: .right)
        let wire = try #require(editor.board.wire)
        let items = try #require(wire["items"] as? [[String: Any]])
        let sent = try #require(items.first { $0["id"] as? String == model.id })
        #expect(sent["model"] == nil && sent["sketch"] == nil && sent["source"] as? String == BoardPartRef.session)
        #expect(sent["kind"] as? String == "drawing", "board.py reads it as a view of the part as built")
        let links = try #require(wire["links"] as? [[String: Any]])
        // The sides travel in the JSON (board.py's whitelist drops them) and
        // round-trip in the app's store.
        let data = try JSONEncoder().encode(editor.board)
        let back = try JSONDecoder().decode(Board.self, from: data)
        #expect(back.links.first?.fromSide == .left && back.links.first?.toSide == .right)
        #expect(back.item(model.id)?.model == model.model)
        #expect(links.count == 1 && editor.board.summary == "1 model, 1 note, 1 line")
    }

    @Test func aSideFacesWhereALineGoes() {
        let frame = CGRect(x: 0, y: 0, width: 200, height: 100)
        #expect(BoardSide.facing(CGPoint(x: 500, y: 60), from: CGPoint(x: 100, y: 50)) == .right)
        #expect(BoardSide.facing(CGPoint(x: 100, y: -300), from: CGPoint(x: 100, y: 50)) == .top)
        #expect(BoardSide.nearest(to: CGPoint(x: 190, y: 55), of: frame) == .right)
        #expect(BoardSide.nearest(to: CGPoint(x: 100, y: 95), of: frame) == .bottom)
        #expect(BoardSide.bottom.dot(of: frame, gap: 14) == CGPoint(x: 100, y: 114))
    }
}
