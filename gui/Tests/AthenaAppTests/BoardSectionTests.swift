import CoreGraphics
import Foundation
import Testing
@testable import AthenaApp

/// Sections and comments, as in Figma: a section is a named area under
/// everything that carries what lies in it, picked by its name; a comment is a
/// numbered pin over everything, on the item it was put on and moving with it.
@MainActor
struct BoardSectionTests {
    /// Notes A (100,100) and B (500,100) at 1:1, as `BoardEditorTests.editor`.
    static func editor() -> (editor: BoardEditor, a: BoardItem, b: BoardItem) { BoardEditorTests.editor() }

    @Test func theSectionToolDragsOutANamedAreaUnderEverything() throws {
        var (editor, a, _) = Self.editor()
        editor.setTool(.section)
        let before = BoardEditorTests.steps(editor.board)
        editor.press(at: CGPoint(x: 50, y: 50))
        editor.drag(to: CGPoint(x: 200, y: 200))
        #expect(editor.sectionDraft == CGRect(x: 50, y: 50, width: 150, height: 150), "drawn as it is dragged")
        editor.drag(to: CGPoint(x: 400, y: 300))
        editor.release()
        let section = try #require(editor.board.items.first)
        #expect(section.isSection && section.frame == CGRect(x: 50, y: 50, width: 350, height: 250))
        #expect(section.title == "Section 1" && editor.editing == .words(section.id), "its name open to type")
        #expect(editor.tool == .select && BoardEditorTests.steps(editor.board) == before + 1)
        editor.editText = "How it feels"
        editor.commitEditing()
        #expect(editor.board.item(section.id)?.title == "How it feels")
        #expect(editor.board.items.last?.id != section.id && editor.board.item(at: CGPoint(x: 60, y: 60)) == nil,
                "under the notes, and its open space is the board's")
        #expect(editor.board.contents(of: section.id) == [a.id])
    }

    @Test func aClickWithTheToolMakesOneOfTheUsualSizeAndSectionWrapsWhatIsSelected() throws {
        var (editor, a, b) = Self.editor()
        editor.setTool(.section)
        BoardEditorTests.click(&editor, 1000, 1000)
        let made = try #require(editor.board.items.first { $0.isSection })
        #expect(made.frame.size == BoardItem.sectionSize && made.centre == CGPoint(x: 1000, y: 1000))
        editor.commitEditing()
        editor.selectAll()
        editor.setTool(.section)                       // with things selected: put them in one
        let wrap = try #require(editor.board.items.filter(\.isSection).first { $0.id != made.id })
        #expect(editor.board.contents(of: wrap.id).sorted() == [a.id, b.id, made.id].sorted())
        #expect(wrap.title == "Section 2" && editor.tool == .select)
    }

    @Test func aSectionIsPickedByItsNameAndCarriesWhatIsInIt() throws {
        var (editor, a, b) = Self.editor()
        let frame = CGRect(x: 60, y: 20, width: 300, height: 260)
        let added = editor.addSection(frame)
        let section = try #require(added)
        editor.commitEditing()
        BoardEditorTests.click(&editor, 700, 700)
        let label = BoardRender.sectionLabel(section)
        #expect(editor.sectionLabel(at: CGPoint(x: label.midX, y: label.midY))?.id == section.id)
        let before = BoardEditorTests.steps(editor.board)
        editor.press(at: CGPoint(x: label.midX, y: label.midY))
        #expect(editor.selection == .item(section.id))
        editor.drag(to: CGPoint(x: label.midX + 50, y: label.midY + 300))
        editor.release()
        #expect(editor.board.item(section.id)?.y == 320 && editor.board.item(a.id)?.y == 400, "A moved with it")
        #expect(editor.board.item(b.id)?.y == 100, "B was not in it")
        #expect(BoardEditorTests.steps(editor.board) == before + 1, "ONE step")
        // A press in its open space is the board's: a selection box.
        BoardEditorTests.click(&editor, 300, 590)
        #expect(editor.selection == nil)
        // Arrow keys carry what is in it too.
        BoardEditorTests.click(&editor, label.midX + 50, label.midY + 300)
        editor.nudge(10, 0)
        #expect(editor.board.item(a.id)?.x == 160)
    }

    @Test func aCommentIsPinnedToWhatItIsPutOnAndMovesWithIt() throws {
        var (editor, a, b) = Self.editor()
        editor.setTool(.comment)
        BoardEditorTests.click(&editor, 150, 150)
        #expect(editor.editing == .newComment(at: CGPoint(x: 150, y: 150), on: a.id), "begun, not yet on the board")
        #expect(editor.board.items.count == 2 && editor.tool == .select)
        let before = BoardEditorTests.steps(editor.board)
        editor.editText = "softer than this"
        editor.commitEditing()
        let comment = try #require(editor.board.items.last)
        #expect(comment.isComment && comment.on == a.id && comment.pin == CGPoint(x: 150, y: 150))
        #expect(BoardEditorTests.steps(editor.board) == before + 1 && editor.selection == .item(comment.id))
        #expect(editor.board.commentNumbers[comment.id] == 1)

        // A moved: its comment goes with it.
        BoardEditorTests.click(&editor, 700, 700)
        editor.press(at: CGPoint(x: 250, y: 200))
        editor.drag(to: CGPoint(x: 250, y: 400))
        editor.release()
        #expect(editor.board.item(comment.id)?.pin == CGPoint(x: 150, y: 350))

        // The comment dragged onto B is B's.
        let pin = try #require(editor.board.item(comment.id))
        editor.press(at: pin.centre)
        editor.drag(to: CGPoint(x: pin.centre.x + 400, y: pin.centre.y - 200))
        editor.release()
        #expect(editor.board.item(comment.id)?.on == b.id)

        // B deleted: the comment stays, on the board.
        BoardEditorTests.select(&editor, 600, 200)
        editor.deleteSelection()
        #expect(editor.board.item(comment.id)?.on == nil)
    }

    @Test func aCommentWithNoWordsIsNotMadeAndEmptiedItIsResolved() throws {
        var (editor, _, _) = Self.editor()
        editor.setTool(.comment)
        BoardEditorTests.click(&editor, 800, 600)
        editor.commitEditing()
        #expect(!editor.board.items.contains { $0.isComment }, "nothing said, nothing posted")
        editor.setTool(.comment)
        BoardEditorTests.click(&editor, 800, 600)
        editor.editText = "room for a cable"
        editor.commitEditing()
        let comment = try #require(editor.board.items.first { $0.isComment })
        #expect(comment.on == nil)
        BoardEditorTests.click(&editor, comment.centre.x, comment.centre.y, count: 2)
        #expect(editor.editing == .words(comment.id) && editor.editText == "room for a cable")
        editor.editText = ""
        editor.commitEditing()
        #expect(editor.board.item(comment.id) == nil)
    }

    @Test func commentsAreOverEverythingAndNumberedAsTheAgentReadsThem() throws {
        var board = Board()
        let low = BoardItem.comment("second", at: CGPoint(x: 0, y: 300), on: nil)
        let high = BoardItem.comment("first", at: CGPoint(x: 400, y: 100), on: nil)
        board.add(low)
        board.add(high)
        let addedNote = board.addNote("n", at: CGPoint(x: 0, y: 0))
        let note = try #require(addedNote)
        let section = BoardItem.section("S", frame: CGRect(x: -50, y: -50, width: 900, height: 600))
        board.add(section)
        #expect(board.items.map(\.id) == [section.id, note.id, low.id, high.id])
        #expect(board.commentNumbers == [high.id: 1, low.id: 2])
        let data = try JSONEncoder().encode(board)
        let back = try JSONDecoder().decode(Board.self, from: data)
        #expect(back.items == board.items)
        #expect(board.summary == "1 note, 1 section, 2 comments")
    }

    @Test func aPastedCommentIsOnTheCopyOfWhatItWasOn() throws {
        var (editor, a, _) = Self.editor()
        let comment = BoardItem.comment("this", at: CGPoint(x: 150, y: 150), on: a.id)
        editor.board.add(comment)
        let pasted = editor.board.paste(editor.board.clip([a.id, comment.id]), offset: CGSize(width: 0, height: 300))
        let copies = try #require(pasted)
        let copiedNote = try #require(copies.first { editor.board.item($0)?.kind == .note })
        let copiedComment = try #require(copies.first { editor.board.item($0)?.isComment == true })
        #expect(editor.board.item(copiedComment)?.on == copiedNote)
        let pastedAlone = editor.board.paste(editor.board.clip([comment.id]), offset: CGSize(width: 10, height: 10))
        let alone = try #require(pastedAlone)
        #expect(editor.board.item(alone[0])?.on == nil)
    }

    // MARK: lining up, and picking one again

    @Test func aSectionBeingDrawnCatchesOnTheOtherItemsEdges() throws {
        var (editor, a, _) = Self.editor()
        editor.setTool(.section)
        editor.press(at: CGPoint(x: 50, y: 50))
        editor.drag(to: CGPoint(x: a.frame.maxX + 4, y: a.frame.maxY + 3))      // near A's right and bottom
        let draft = try #require(editor.sectionDraft)
        #expect(draft.maxX == a.frame.maxX && draft.maxY == a.frame.maxY, "its corner lines up with the note")
        #expect(!editor.guides.isEmpty, "and the lines it caught on are drawn")
        editor.release()
        #expect(try #require(editor.board.items.first { $0.isSection }).frame.maxX == a.frame.maxX)
    }

    @Test func commandHeldDrawsWhereThePointerIs() throws {
        var (editor, a, _) = Self.editor()
        editor.snapping = false
        editor.setTool(.section)
        editor.press(at: CGPoint(x: 50, y: 50))
        editor.drag(to: CGPoint(x: a.frame.maxX + 4, y: a.frame.maxY + 3))
        #expect(editor.sectionDraft?.maxX == a.frame.maxX + 4 && editor.guides.isEmpty)
    }

    @Test func resizingASectionCatchesOnEdgesToo() throws {
        var (editor, a, _) = Self.editor()
        let added = editor.addSection(CGRect(x: 40, y: 20, width: 200, height: 150))
        let section = try #require(added)
        editor.commitEditing()
        let corner = BoardEditor.Corner.bottomRight.point(of: section.frame)
        editor.press(at: corner)
        editor.drag(to: CGPoint(x: a.frame.maxX + 3, y: a.frame.maxY + 40))
        #expect(editor.shown.item(section.id)?.frame.maxX == a.frame.maxX, "the dragged corner lines up with the note")
        editor.release()
        #expect(editor.board.item(section.id)?.frame.maxX == a.frame.maxX)
    }

    @Test func aSectionCanBePickedAgainByItsNameItsEdgeOrAClickInside() throws {
        var (editor, _, _) = Self.editor()
        let frame = CGRect(x: 40, y: 400, width: 300, height: 220)
        let added = editor.addSection(frame)
        let section = try #require(added)
        editor.commitEditing()
        let label = BoardRender.sectionLabel(section)
        for (what, point) in [("name", CGPoint(x: label.midX, y: label.midY)),
                              ("edge", CGPoint(x: frame.midX, y: frame.minY + 1)),
                              ("side", CGPoint(x: frame.maxX - 2, y: frame.midY)),
                              ("open space", CGPoint(x: frame.midX, y: frame.maxY - 40))] {
            BoardEditorTests.click(&editor, 900, 900)                          // let go of it
            #expect(editor.selection == nil, "nothing is selected before the \(what)")
            BoardEditorTests.click(&editor, point.x, point.y)
            #expect(editor.selection == .item(section.id), "picked by its \(what)")
        }
    }

    @Test func draggingInsideASectionStillMakesASelectionBox() throws {
        var (editor, _, _) = Self.editor()
        let frame = CGRect(x: 40, y: 400, width: 300, height: 220)
        let added = editor.addSection(frame)
        let section = try #require(added)
        editor.commitEditing()
        BoardEditorTests.click(&editor, 900, 900)
        let before = editor.board.item(section.id)?.frame
        editor.press(at: CGPoint(x: 100, y: 500))
        editor.drag(to: CGPoint(x: 200, y: 560))
        #expect(editor.marquee != nil, "a drag from open space is a selection box")
        editor.release()
        #expect(editor.board.item(section.id)?.frame == before && editor.selection != .item(section.id))
    }

    @Test func theSelectToolIsTheSystemPointer() {
        #expect(BoardTool.select.symbol == "pointer.arrow.ipad")
    }
}
