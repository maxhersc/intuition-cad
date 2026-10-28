import AppKit
import Foundation
import SwiftUI
import Testing
@testable import AthenaApp

/// The board sheet's behaviour (CANVAS_BOARD.md, slice 3): what a pointer does
/// to the board, which picture a message carries, and that the board the app
/// SENDS is one `board.py` accepts. The gestures themselves (drag feel, the
/// text field) are the owner's to judge; every rule under them is a fact about
/// values and is checked here without a window.
@MainActor
struct BoardEditorTests {
    // MARK: helpers

    /// Two notes: A at (100,100) and B at (500,100), both 200 x 120, at 1:1 with
    /// the viewport's origin at the board's, so a screen point IS a board point.
    static func editor() -> (editor: BoardEditor, a: BoardItem, b: BoardItem) {
        var board = Board()
        let a = board.addNote("Lid snaps on", at: CGPoint(x: 100, y: 100))!
        let b = board.addNote("USB-C on the short side", at: CGPoint(x: 500, y: 100), colour: .blue)!
        return (BoardEditor(board: board), a, b)
    }

    static func steps(_ board: Board) -> Int {
        var copy = board
        var n = 0
        while copy.undo() { n += 1 }
        return n
    }

    static func click(_ editor: inout BoardEditor, _ x: Double, _ y: Double, count: Int = 1) {
        editor.press(at: CGPoint(x: x, y: y), clickCount: count)
        editor.release()
    }

    // MARK: dragging

    @Test func aDragMovesTheNoteAsItGoesAndIsOneUndoStepWhereItIsLetGo() {
        var (editor, a, _) = Self.editor()
        let before = Self.steps(editor.board)
        editor.press(at: CGPoint(x: 150, y: 140))
        #expect(editor.selection == .item(a.id))
        editor.drag(to: CGPoint(x: 200, y: 190))
        editor.drag(to: CGPoint(x: 250, y: 240))
        #expect(editor.shown.item(a.id)?.x == 200, "drawn at the pointer as it moves")
        #expect(editor.board.item(a.id)?.x == 100, "but the board itself has not changed yet")
        #expect(Self.steps(editor.board) == before, "and no step was taken on the way")
        editor.release()
        #expect(editor.board.item(a.id)?.x == 200 && editor.board.item(a.id)?.y == 200)
        #expect(Self.steps(editor.board) == before + 1, "ONE step for the whole drag")
        editor.undo()
        #expect(editor.board.item(a.id)?.x == 100 && editor.board.item(a.id)?.y == 100)
    }

    @Test func aWobbleIsAClickNotAMove() {
        var (editor, a, _) = Self.editor()
        let before = Self.steps(editor.board)
        editor.press(at: CGPoint(x: 150, y: 140))
        editor.drag(to: CGPoint(x: 151, y: 141))
        editor.release()
        #expect(editor.board.item(a.id)?.x == 100)
        #expect(Self.steps(editor.board) == before, "a click that wobbled is no undo step")
        #expect(editor.selection == .item(a.id), "it selected the note")
    }

    @Test func aDragIsInBoardPointsWhateverTheZoom() {
        var (editor, a, _) = Self.editor()
        editor.viewport.scale = 2                  // origin (0,0): board (100,100) is at screen (200,200)
        editor.press(at: CGPoint(x: 300, y: 300))  // board (150,150), inside A
        editor.drag(to: CGPoint(x: 400, y: 300))   // 100 screen = 50 board
        editor.release()
        #expect(editor.board.item(a.id)?.x == 150 && editor.board.item(a.id)?.y == 100)
    }

    @Test func theNoteKeepsTheSpotItWasGrabbedBy() {
        var (editor, a, _) = Self.editor()
        editor.press(at: CGPoint(x: 290, y: 210))     // near A's bottom-right
        editor.drag(to: CGPoint(x: 590, y: 410))
        editor.release()
        let moved = editor.board.item(a.id)!
        #expect(moved.x == 400 && moved.y == 300, "the corner it was held by follows the pointer")
    }

    @Test func draggingTheBackgroundPansAndChangesNothingElse() {
        var (editor, a, _) = Self.editor()
        let before = Self.steps(editor.board)
        editor.press(at: CGPoint(x: 20, y: 20))
        editor.drag(to: CGPoint(x: 70, y: 50))
        editor.release()
        #expect(editor.viewport.origin == CGPoint(x: -50, y: -30), "the board follows the hand")
        #expect(editor.board.item(a.id)?.x == 100 && Self.steps(editor.board) == before)
        #expect(editor.selection == nil)
    }

    @Test func anItemOnTopIsGrabbedBeforeOneUnderIt() {
        var board = Board()
        let under = board.addNote("under", at: CGPoint(x: 0, y: 0))!
        let over = board.addNote("over", at: CGPoint(x: 100, y: 50))!
        var editor = BoardEditor(board: board)
        Self.click(&editor, 150, 100)              // inside both
        #expect(editor.selection == .item(over.id) && editor.selection != .item(under.id))
    }

    // MARK: resizing

    @Test func theHandleOfTheSelectedNoteResizesItInOneStep() {
        var (editor, a, _) = Self.editor()
        Self.click(&editor, 150, 140)              // select A
        let before = Self.steps(editor.board)
        editor.press(at: CGPoint(x: 300, y: 220))  // A's bottom-right corner
        editor.drag(to: CGPoint(x: 360, y: 280))
        #expect(editor.shown.item(a.id)?.w == 260 && editor.board.item(a.id)?.w == 200)
        editor.release()
        let resized = editor.board.item(a.id)!
        #expect(resized.x == 100 && resized.y == 100, "the top-left corner stays")
        #expect(resized.w == 260 && resized.h == 180)
        #expect(Self.steps(editor.board) == before + 1)
    }

    @Test func aNoteCannotBeResizedToNothing() {
        var (editor, a, _) = Self.editor()
        Self.click(&editor, 150, 140)
        editor.press(at: CGPoint(x: 300, y: 220))
        editor.drag(to: CGPoint(x: 0, y: 0))       // far up and left of the corner
        editor.release()
        let small = editor.board.item(a.id)!
        #expect(small.w == BoardItem.minimumSide && small.h == BoardItem.minimumSide)
    }

    @Test func theHandleBelongsToTheSelectedNoteOnly() {
        var (editor, a, _) = Self.editor()
        // Nothing selected: a press at A's corner (inside it) moves it, not resizes it.
        editor.press(at: CGPoint(x: 298, y: 218))
        editor.drag(to: CGPoint(x: 398, y: 218))
        editor.release()
        #expect(editor.board.item(a.id)?.w == 200 && editor.board.item(a.id)?.x == 200)
    }

    // MARK: connect mode

    @Test func twoClicksInConnectModeDrawALineFromTheFirstToTheSecond() throws {
        var (editor, a, b) = Self.editor()
        editor.setTool(.connect)
        Self.click(&editor, 150, 140)
        #expect(editor.connectFrom == a.id && editor.board.links.isEmpty)
        let before = Self.steps(editor.board)
        Self.click(&editor, 550, 140)
        let link = try #require(editor.board.links.first)
        #expect(link.from == a.id && link.to == b.id && link.arrow, "an arrow, from the first click to the second")
        #expect(editor.connectFrom == nil && editor.selection == .link(link.id))
        #expect(editor.tool == .connect, "stays in connect mode for the next line")
        #expect(Self.steps(editor.board) == before + 1)
        editor.undo()
        #expect(editor.board.links.isEmpty && editor.selection == nil)
    }

    @Test func connectModeRefusesWhatTheBoardRefusesAndLetsGoOfAHalfMadeLine() {
        var (editor, a, _) = Self.editor()
        editor.setTool(.connect)
        Self.click(&editor, 150, 140)
        Self.click(&editor, 160, 150)                          // the same note again
        #expect(editor.connectFrom == nil && editor.board.links.isEmpty, "a note is not joined to itself")
        Self.click(&editor, 150, 140)
        Self.click(&editor, 700, 700)                          // the background
        #expect(editor.connectFrom == nil && editor.board.links.isEmpty && editor.selection == nil)

        Self.click(&editor, 150, 140)
        Self.click(&editor, 550, 140)
        let joined = Self.steps(editor.board)
        Self.click(&editor, 550, 140)                          // B first this time
        Self.click(&editor, 150, 140)                          // ... then A: already joined
        #expect(editor.board.links.count == 1 && Self.steps(editor.board) == joined,
                "a pair is joined once, in either direction, and the refusal took no step")
        #expect(editor.board.item(a.id) != nil)
    }

    @Test func connectModeDoesNotMoveNotes() {
        var (editor, a, _) = Self.editor()
        editor.setTool(.connect)
        editor.press(at: CGPoint(x: 150, y: 140))
        editor.drag(to: CGPoint(x: 400, y: 400))
        editor.release()
        #expect(editor.board.item(a.id)?.x == 100)
    }

    @Test func escapeUnwindsOneThingAtATime() {
        var (editor, _, _) = Self.editor()
        editor.setTool(.connect)
        Self.click(&editor, 150, 140)
        editor.escape()
        #expect(editor.connectFrom == nil && editor.tool == .connect, "first the half-made line")
        editor.escape()
        #expect(editor.tool == .select, "then connect mode")
        Self.click(&editor, 150, 140)
        #expect(editor.selection != nil)
        editor.escape()
        #expect(editor.selection == nil, "then the selection")
    }

    @Test func aLineIsPickedNearItAndNotByAnItemOnTopOfIt() throws {
        var (editor, _, _) = Self.editor()
        editor.setTool(.connect)
        Self.click(&editor, 150, 140)
        Self.click(&editor, 550, 140)
        editor.setTool(.select)
        let link = try #require(editor.board.links.first)
        Self.click(&editor, 400, 160)              // on the line y = 160, between the notes
        #expect(editor.selection == .link(link.id))
        Self.click(&editor, 400, 200)              // 40 off it: the background
        #expect(editor.selection == nil)
        editor.viewport.scale = 4                  // zoomed in, the reach in board points is smaller
        Self.click(&editor, 1600, 160 * 4 + 20)    // 5 board points off the line, 20 screen points
        #expect(editor.selection == nil, "reach is in screen points, not board points")
    }

    // MARK: adding and typing

    @Test func doubleClickingTheBackgroundMakesANoteThereReadyToType() {
        var (editor, _, _) = Self.editor()
        Self.click(&editor, 400, 500, count: 2)
        let id = try! #require(editor.editingNote)
        let note = try! #require(editor.board.item(id))
        #expect(note.kind == .note && note.frame.midX == 400 && note.frame.midY == 500, "centred on the click")
        #expect(editor.selection == .item(id))
        editor.editText = "Pi 5 inside"
        editor.commitEditing()
        #expect(editor.editingNote == nil && editor.board.item(id)?.text == "Pi 5 inside")
    }

    @Test func aNoteNeverTypedInStaysOnTheBoard() {
        var (editor, _, _) = Self.editor()
        let steps = Self.steps(editor.board)
        Self.click(&editor, 400, 500, count: 2)
        let id = try! #require(editor.editingNote)
        Self.click(&editor, 700, 700)                          // click away without typing
        #expect(editor.editingNote == nil && editor.board.items.count == 3, "the blank note is kept")
        #expect(editor.board.item(id)?.text == "")
        #expect(Self.steps(editor.board) == steps + 1, "the add, and nothing for the words never typed")
        editor.undo()
        #expect(editor.board.item(id) == nil, "undo takes it away, like any add")
    }

    @Test func doubleClickingANoteEditsItAndOneEditIsOneStep() {
        var (editor, a, _) = Self.editor()
        Self.click(&editor, 150, 140, count: 2)
        #expect(editor.editingNote == a.id && editor.editText == "Lid snaps on")
        let before = Self.steps(editor.board)
        editor.editText = "Lid snaps on, no screws showing"
        editor.editText = "Lid snaps on, no screws showing!"       // every keystroke lands here
        editor.commitEditing()
        #expect(editor.board.item(a.id)?.text == "Lid snaps on, no screws showing!")
        #expect(Self.steps(editor.board) == before + 1, "the whole edit is one step")
    }

    @Test func escapeWhileTypingThrowsTheWordsAwayAndKeepsTheOldOnes() {
        var (editor, a, _) = Self.editor()
        editor.beginEditing(a.id)
        editor.editText = "something else entirely"
        editor.escape()
        #expect(editor.editingNote == nil && editor.board.item(a.id)?.text == "Lid snaps on")
        var fresh = BoardEditor()
        let note = fresh.addNote(at: .zero)!
        fresh.editText = "typed"
        fresh.escape()
        #expect(fresh.board.item(note.id)?.text == "" && fresh.editingNote == nil,
                "a new note escaped from stays, blank")
    }

    @Test func aNotesWordsAreWhatTheAgentIsSent() {
        var (editor, a, _) = Self.editor()
        editor.beginEditing(a.id)
        editor.editText = "first line\nsecond line " + String(repeating: "x", count: 300)
        editor.commitEditing()
        let kept = editor.board.item(a.id)!.text!
        #expect(kept.count == Board.maxNoteCharacters, "clipped where board.py clips")
        #expect(!kept.contains("\n") && kept.hasPrefix("first line second line"))
    }

    @Test func pressingElsewhereWhileTypingKeepsTheWords() {
        var (editor, a, _) = Self.editor()
        editor.beginEditing(a.id)
        editor.editText = "keep me"
        Self.click(&editor, 700, 700)
        #expect(editor.board.item(a.id)?.text == "keep me")
    }

    @Test func theAddButtonPutsANoteInViewAndASecondOneBesideTheFirst() {
        var editor = BoardEditor()
        editor.viewport.origin = CGPoint(x: 1000, y: 500)
        let view = CGSize(width: 800, height: 400)
        let first = editor.addNoteAtCentre(of: view)!
        editor.editText = "one"
        editor.commitEditing()
        #expect(first.centre == CGPoint(x: 1400, y: 700), "the middle of what is on screen")
        let second = editor.addNoteAtCentre(of: view)!
        #expect(second.frame != first.frame && second.x == first.x + BoardEditor.stagger,
                "not hidden under the first")
    }

    @Test func aFullBoardAddsNoMoreNotes() {
        var editor = BoardEditor()
        for i in 0..<Board.maxItems {
            editor.addNote(at: CGPoint(x: Double(i) * 10, y: 0))
            editor.editText = "n\(i)"
            editor.commitEditing()
        }
        #expect(editor.board.items.count == Board.maxItems)
        let extra = editor.addNote(at: .zero)
        let centred = editor.addNoteAtCentre(of: CGSize(width: 100, height: 100))
        #expect(extra == nil && editor.editingNote == nil && centred == nil)
    }

    // MARK: delete, undo, colour

    @Test func deletingANoteTakesItsLinesAndUndoBringsBothBack() {
        var (editor, a, b) = Self.editor()
        editor.setTool(.connect)
        Self.click(&editor, 150, 140)
        Self.click(&editor, 550, 140)
        editor.setTool(.select)
        Self.click(&editor, 150, 140)
        let deleted = editor.deleteSelection()
        #expect(deleted)
        #expect(editor.board.items.map(\.id) == [b.id] && editor.board.links.isEmpty && editor.selection == nil)
        editor.undo()
        #expect(editor.board.items.map(\.id) == [a.id, b.id] && editor.board.links.count == 1)
        editor.redo()
        #expect(editor.board.items.count == 1)
    }

    @Test func deletingALineLeavesItsNotes() {
        var (editor, _, _) = Self.editor()
        editor.setTool(.connect)
        Self.click(&editor, 150, 140)
        Self.click(&editor, 550, 140)                          // the new line is selected
        let deleted = editor.deleteSelection()
        #expect(deleted)
        #expect(editor.board.links.isEmpty && editor.board.items.count == 2)
    }

    @Test func deleteDoesNothingWithNothingSelectedOrWhileTyping() {
        var (editor, a, _) = Self.editor()
        let nothing = editor.deleteSelection()
        #expect(!nothing)
        editor.beginEditing(a.id)
        let whileTyping = editor.deleteSelection()
        #expect(!whileTyping, "Delete in the text field deletes a letter, not the note")
        #expect(editor.board.item(a.id) != nil)
    }

    @Test func undoWhileTypingTakesTheEditJustMadeBack() {
        var (editor, a, _) = Self.editor()
        editor.beginEditing(a.id)
        editor.editText = "typed"
        editor.undo()                                          // takes the edit it just committed
        #expect(editor.board.item(a.id)?.text == "Lid snaps on" && editor.editingNote == nil)
    }

    @Test func paintingANoteIsOneStepAndOnlyForANote() {
        var (editor, a, _) = Self.editor()
        let none = editor.setColour(.pink)
        #expect(!none, "nothing selected")
        Self.click(&editor, 150, 140)
        let painted = editor.setColour(.pink)
        #expect(painted && editor.board.item(a.id)?.colour == .pink)
        let again = editor.setColour(.pink)
        #expect(!again, "already pink")
    }

    @Test func fittingShowsEveryNoteAndABlankBoardCentresItsOrigin() {
        var (editor, _, _) = Self.editor()
        editor.fit(in: CGSize(width: 600, height: 300))
        let clip = editor.board.clip!
        for corner in [CGPoint(x: clip.minX, y: clip.minY), CGPoint(x: clip.maxX, y: clip.maxY)] {
            let s = editor.viewport.toScreen(corner)
            #expect(s.x >= -0.001 && s.x <= 600.001 && s.y >= -0.001 && s.y <= 300.001)
        }
        var blank = BoardEditor()
        blank.viewport.origin = CGPoint(x: 99, y: 99)
        blank.fit(in: CGSize(width: 600, height: 300))
        #expect(blank.viewport.scale == 1 && blank.viewport.origin == CGPoint(x: -300, y: -150),
                "the board's origin in the middle, where the first note or view lands")
    }
}

// MARK: - Drawing views of the design on the board

@MainActor
struct BoardDrawingTests {
    /// One view, "Top", 400 x 300 board points at (100,100) over a 400 x 300
    /// page, at 1:1: a board point is a page point plus (100,100).
    static func editor() -> (editor: BoardEditor, view: BoardItem) {
        var board = Board()
        let view = board.addView("Top", at: CGPoint(x: 100, y: 100))!
        return (BoardEditor(board: board), view)
    }

    static func stroke(_ editor: inout BoardEditor, from a: CGPoint, to b: CGPoint) {
        editor.press(at: a)
        editor.drag(to: CGPoint(x: (a.x + b.x) / 2, y: (a.y + b.y) / 2))
        editor.drag(to: b)
        editor.release()
    }

    @Test func aPenStrokeInAViewIsOneUndoStepOnTheBoard() throws {
        var (editor, view) = Self.editor()
        editor.setTool(.pen)
        let before = BoardEditorTests.steps(editor.board)
        editor.press(at: CGPoint(x: 150, y: 150))
        editor.drag(to: CGPoint(x: 250, y: 200))
        #expect(editor.shown.item(view.id)?.sketch?.elements.count == 1, "drawn as it goes")
        #expect(editor.board.item(view.id)?.sketch?.isBlank == true, "and only kept when let go")
        editor.drag(to: CGPoint(x: 300, y: 260))
        editor.release()
        let element = try #require(editor.board.item(view.id)?.sketch?.elements.first)
        #expect(element.kind == .pen && element.points.first == CanvasPoint(50, 50), "in the page's own points")
        #expect(element.points.last == CanvasPoint(200, 160))
        #expect(BoardEditorTests.steps(editor.board) == before + 1)
        editor.undo()
        #expect(editor.board.item(view.id)?.sketch?.isBlank == true, "the board's undo takes a stroke back")
    }

    @Test func aStrokeIsHeldInsideItsViewAndScaledWithIt() throws {
        var (editor, view) = Self.editor()
        editor.board.resize(view.id, to: CGRect(x: 100, y: 100, width: 800, height: 600))   // 2x
        editor.setTool(.line)
        Self.stroke(&editor, from: CGPoint(x: 300, y: 300), to: CGPoint(x: 2000, y: 2000))
        let line = try #require(editor.board.item(view.id)?.sketch?.elements.first)
        #expect(line.points == [CanvasPoint(100, 100), CanvasPoint(400, 300)],
                "board (300,300) is page (100,100) at 2x; the far end is held at the page's corner")
        let back = BoardEditor.boardPoint(CanvasPoint(100, 100), in: editor.board.item(view.id)!)
        #expect(back == CGPoint(x: 300, y: 300))
    }

    @Test func drawingOutsideAnyViewStartsOneThere() throws {
        var (editor, _) = Self.editor()
        editor.setTool(.rectangle)
        let before = BoardEditorTests.steps(editor.board)
        Self.stroke(&editor, from: CGPoint(x: 1200, y: 900), to: CGPoint(x: 1260, y: 940))
        let made = try #require(editor.views.last)
        #expect(editor.views.count == 2 && made.frame.contains(CGPoint(x: 1200, y: 900)))
        #expect(made.centre == CGPoint(x: 1200, y: 900), "centred where the pen came down")
        #expect(made.title.isEmpty, "unnamed: the user says which view it is")
        #expect(made.sketch?.elements.first?.kind == .rectangle)
        #expect(editor.selection == .item(made.id))
        #expect(BoardEditorTests.steps(editor.board) == before + 2, "the view, then the stroke")
    }

    @Test func theEraserTakesAStrokeInOneStepAndOutsideAViewDoesNothing() {
        var (editor, view) = Self.editor()
        editor.setTool(.line)
        Self.stroke(&editor, from: CGPoint(x: 150, y: 150), to: CGPoint(x: 350, y: 150))
        editor.setTool(.eraser)
        let before = BoardEditorTests.steps(editor.board)
        Self.stroke(&editor, from: CGPoint(x: 1500, y: 1500), to: CGPoint(x: 1600, y: 1600))
        #expect(editor.views.count == 1 && BoardEditorTests.steps(editor.board) == before,
                "an eraser off every view neither erases nor makes a view")
        Self.stroke(&editor, from: CGPoint(x: 250, y: 120), to: CGPoint(x: 250, y: 180))
        #expect(editor.board.item(view.id)?.sketch?.isBlank == true)
        #expect(BoardEditorTests.steps(editor.board) == before + 1)
    }

    @Test func aViewKeepsItsProportionsWhenResizedFromAnyCorner() {
        var (editor, view) = Self.editor()
        BoardEditorTests.click(&editor, 300, 250)                     // select it
        editor.press(at: CGPoint(x: 500, y: 400))                     // bottom-right
        editor.drag(to: CGPoint(x: 600, y: 400))                      // wider only
        editor.release()
        var frame = editor.board.item(view.id)!.frame
        #expect(frame == CGRect(x: 100, y: 100, width: 500, height: 375), "taller too, never stretched")
        editor.press(at: CGPoint(x: 100, y: 100))                     // top-left
        editor.drag(to: CGPoint(x: 300, y: 250))
        editor.release()
        frame = editor.board.item(view.id)!.frame
        #expect(frame == CGRect(x: 300, y: 250, width: 300, height: 225), "the opposite corner stays put")
    }

    @Test func aNoteResizesFreelyFromItsTopLeftCorner() {
        var (editor, _) = Self.editor()
        let note = editor.board.addNote("x", at: CGPoint(x: 700, y: 100))!
        BoardEditorTests.click(&editor, 750, 150)
        editor.press(at: CGPoint(x: 700, y: 100))
        editor.drag(to: CGPoint(x: 650, y: 100))
        editor.release()
        #expect(editor.board.item(note.id)?.frame == CGRect(x: 650, y: 100, width: 250, height: 120))
    }

    @Test func addViewPutsViewsInARowAndKeepsTheCursor() throws {
        var editor = BoardEditor()
        editor.fit(in: CGSize(width: 1000, height: 700))
        let addedTop = editor.addView("Top", visible: CGSize(width: 1000, height: 700))
        let top = try #require(addedTop)
        #expect(top.centre == CGPoint(x: 0, y: 0), "the first in the middle of the screen")
        #expect(editor.tool == .select && editor.selection == .item(top.id), "the cursor stays the tool")
        let addedFront = editor.addView("Front", visible: CGSize(width: 1000, height: 700))
        let front = try #require(addedFront)
        #expect(front.x == top.frame.maxX + BoardEditor.viewGap && front.y == top.y, "beside the last")
        let shown = CGRect(origin: editor.viewport.origin, size: CGSize(width: 1000 / editor.viewport.scale,
                                                                       height: 700 / editor.viewport.scale))
        #expect(shown.contains(front.frame), "and brought on screen")
    }

    @Test func namingAViewNamesItsPageTooAndIsOneStep() {
        var (editor, view) = Self.editor()
        BoardEditorTests.click(&editor, 300, 250)
        let before = BoardEditorTests.steps(editor.board)
        let named = editor.setViewTitle("  Front ")
        #expect(named && editor.board.item(view.id)?.viewTitle == "Front")
        #expect(editor.board.item(view.id)?.sketch?.title == "Front")
        #expect(BoardEditorTests.steps(editor.board) == before + 1)
    }

    @Test func aDoubleClickOnAViewTakesUpThePenAndEscapePutsItDown() {
        var (editor, _) = Self.editor()
        BoardEditorTests.click(&editor, 300, 250, count: 2)
        #expect(editor.tool == .pen)
        editor.escape()
        #expect(editor.tool == .select)
    }

    @Test func theNoteToolPlacesOneNoteAndGoesBackToSelect() {
        var editor = BoardEditor()
        editor.setTool(.note)
        BoardEditorTests.click(&editor, 50, 60)
        #expect(editor.board.items.count == 1 && editor.editingNote != nil && editor.tool == .select)
    }

    @Test func aLineCanBeMadeToPointOneWayOrNeither() throws {
        var (editor, a, _) = BoardEditorTests.editor()
        _ = a
        editor.setTool(.connect)
        BoardEditorTests.click(&editor, 150, 140)
        BoardEditorTests.click(&editor, 550, 140)
        let link = try #require(editor.board.links.first)
        let steps = BoardEditorTests.steps(editor.board)
        let flat = editor.setArrow(false)
        #expect(flat && editor.board.links.first?.arrow == false && editor.board.links.first?.id == link.id)
        #expect(BoardEditorTests.steps(editor.board) == steps + 1)
    }

    @Test func thePointerSaysWhatAPressWillDo() {
        var (editor, _) = Self.editor()
        #expect(editor.hover(at: CGPoint(x: 50, y: 50)) == .background)
        #expect(editor.hover(at: CGPoint(x: 300, y: 250)) == .item)
        BoardEditorTests.click(&editor, 300, 250)
        #expect(editor.hover(at: CGPoint(x: 101, y: 399)) == .handle(.bottomLeft))
        editor.setTool(.pen)
        #expect(editor.hover(at: CGPoint(x: 50, y: 50)) == .draw)
    }

    @Test func nothingIsFittedOrAddedUnderTheControls() {
        var (editor, _) = Self.editor()
        editor.insets = BoardInsets(top: 100, left: 20, bottom: 80, right: 20)
        let size = CGSize(width: 1000, height: 700)
        editor.fit(in: size)
        let open = editor.insets.open(size)
        let clip = editor.board.clip!
        for corner in [CGPoint(x: clip.minX, y: clip.minY), CGPoint(x: clip.maxX, y: clip.maxY)] {
            let s = editor.viewport.toScreen(corner)
            #expect(open.insetBy(dx: -0.01, dy: -0.01).contains(s), "\(s) is clear of the toolbar and palette")
        }
        let note = editor.addNoteAtCentre(of: size)!
        #expect(editor.viewport.toScreen(note.centre) == CGPoint(x: open.midX, y: open.midY))
        var far = BoardEditor()
        far.insets = editor.insets
        far.fit(in: size)
        let view = far.addView("Top", visible: size)!
        let next = far.addView("Front", visible: size)!
        for frame in [view.frame, next.frame] {
            let a = far.viewport.toScreen(CGPoint(x: frame.minX, y: frame.minY))
            let b = far.viewport.toScreen(CGPoint(x: frame.maxX, y: frame.maxY))
            #expect(a.y >= open.minY && b.y <= open.maxY, "a view added is revealed clear of the controls")
        }
    }

    @Test func everyToolHasItsOwnKey() {
        let keys = BoardTool.allCases.map(\.key)
        #expect(Set(keys).count == keys.count)
        #expect(BoardTool.allCases.filter(\.draws).map(\.rawValue)
                    == CanvasTool.allCases.filter { $0 != .text }.map(\.rawValue),
                "every canvas tool but the label is on the board: notes are the words")
    }
}

// MARK: - Photos on the board, and the composer's +

@MainActor
struct BoardPhotoTests {
    /// A grey picture, 400 x 200, imported: its name and size on the board.
    static func imported() throws -> (file: String, size: CGSize) {
        let path = try CanvasTests.greyRender(width: 400, height: 200)
        return try #require(BoardPhotos.importImage(at: URL(fileURLWithPath: path)))
    }

    @Test func aPhotoIsCopiedInAsAFileNameAtTheBoardsWidthAndItsOwnShape() throws {
        let (file, size) = try Self.imported()
        #expect(!file.contains("/"), "a name, never a path")
        #expect(FileManager.default.fileExists(atPath: BoardPhotos.folder.appendingPathComponent(file).path))
        #expect(size == CGSize(width: BoardPhotos.width, height: 140), "400 x 200 is 2:1")
        #expect(BoardPhotos.importImage(at: URL(fileURLWithPath: "/no/such.png")) == nil)
        #expect(BoardPhotos.isImage(URL(fileURLWithPath: "/x/ref.JPG")) && !BoardPhotos.isImage(URL(fileURLWithPath: "/x/spec.md")))
    }

    @Test func aPhotoGoesOnTheBoardSelectedAndKeepsItsShapeWhenResized() throws {
        let (file, size) = try Self.imported()
        var editor = BoardEditor()
        let added = editor.addPhoto(file, size: size, at: CGPoint(x: 300, y: 200),
                                    visible: CGSize(width: 1000, height: 700))
        let photo = try #require(added)
        #expect(photo.centre == CGPoint(x: 300, y: 200) && photo.kind == .photo && photo.file == file)
        #expect(editor.selection == .item(photo.id) && editor.tool == .select)
        editor.press(at: CGPoint(x: photo.frame.maxX, y: photo.frame.maxY))     // its corner
        editor.drag(to: CGPoint(x: photo.frame.maxX + 140, y: photo.frame.maxY))
        editor.release()
        let resized = try #require(editor.board.item(photo.id))
        #expect(resized.w == 420 && resized.h == 210, "never stretched")
        let deleted = editor.deleteSelection()
        #expect(deleted && editor.board.item(photo.id) == nil)
    }

    @Test func aPhotoIsInThePictureAndTheWordsSayOnlyThatItIsTheUsersOwn() throws {
        let (file, size) = try Self.imported()
        var board = Board()
        let photo = BoardItem.photo(file, at: CGPoint(x: 0, y: 0), size: size)
        board.add(photo)
        board.addNote("Like this one, but taller", at: CGPoint(x: 340, y: 0))
        let pixels = try #require(CanvasTests.Pixels(BoardRender.png(board, maxEdge: 700)))
        let scale = Double(pixels.width) / board.clip!.width
        let centre = pixels.rgb(Int((photo.centre.x + Board.margin) * scale), Int((photo.centre.y + Board.margin) * scale))
        #expect(abs(centre.r - centre.g) < 0.02 && centre.r > 0.5 && centre.r < 0.85, "the grey photo, drawn: \(centre)")

        let wire = try BoardSendTests.sent(board)
        let item = try #require((wire["items"] as? [[String: Any]])?.first)
        #expect(item["kind"] as? String == "photo" && item["file"] as? String == file)
        let result = try BoardSendTests.python(wire)
        let digest = try #require(result["digest"] as? String)
        #expect(digest.contains("the user's own photo"), "board.py says whose it is: \(digest)")
        #expect(!digest.contains(BoardPhotos.folder.path), "no place on this Mac is sent")
    }

    @Test func thePlusTakesAPictureAsThePhotoAndAProjectFileAsAPill() throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent("athena-project-\(UUID().uuidString)")
        try FileManager.default.createDirectory(at: root.appendingPathComponent("notes"), withIntermediateDirectories: true)
        try "Pi 5".write(to: root.appendingPathComponent("notes/spec.md"), atomically: true, encoding: .utf8)
        let model = AppModel(live: false)
        let project = Project(name: "Kitchen", path: root.path)
        var design = Design(name: "Case")
        design.projectID = project.id
        model.projects = [project]
        model.designs = [design]
        model.selection = design.id

        #expect(model.picked(URL(fileURLWithPath: "/somewhere/ref.png")) == .photo("/somewhere/ref.png"))
        #expect(model.picked(root.appendingPathComponent("notes/spec.md"))
                == .mention(Mention(kind: .file, name: "notes/spec.md")))
        #expect(model.picked(root.appendingPathComponent("notes")) == .mention(Mention(kind: .folder, name: "notes")))
        guard case .refused(let outside) = model.picked(URL(fileURLWithPath: "/etc/hosts")) else {
            Issue.record("a file outside the project was taken")
            return
        }
        #expect(outside.contains("Kitchen"))
        model.selection = nil
        model.draftProject = nil
        guard case .refused = model.picked(root.appendingPathComponent("notes/spec.md")) else {
            Issue.record("a file was taken with no project to read it from")
            return
        }
    }

    @Test func theBoardsKeysAreDeleteEscapeAndALetterWithNoCommand() {
        #expect(BoardKey.from(keyCode: 51, characters: "\u{7f}", modifiers: []) == .delete)
        #expect(BoardKey.from(keyCode: 117, characters: nil, modifiers: []) == .delete, "forward delete too")
        #expect(BoardKey.from(keyCode: 53, characters: "\u{1b}", modifiers: []) == .escape)
        #expect(BoardKey.from(keyCode: 35, characters: "P", modifiers: .shift) == .character("p"))
        #expect(BoardKey.from(keyCode: 35, characters: "p", modifiers: .command) == nil, "⌘P is the menu's")
        #expect(BoardKey.from(keyCode: 51, characters: nil, modifiers: .command) == nil, "⌘⌫ is the menu's")
        #expect(BoardKey.from(keyCode: 18, characters: "1", modifiers: []) == nil)
        #expect(!BoardTool.allCases.contains { $0.key == "t" }, "no label tool: notes are the words")
    }
}

// MARK: - The board and the message

@MainActor
struct BoardSendTests {
    static func modelWithDesign(board: Board? = nil) -> (AppModel, Int) {
        let model = AppModel(live: false)
        var design = Design(name: "Case")
        design.board = board
        model.designs = [design]
        model.selection = design.id
        return (model, 0)
    }

    static func board() -> Board { BoardEditorTests.editor().editor.board }

    static func data(_ path: String) throws -> Data { try Data(contentsOf: URL(fileURLWithPath: path)) }

    // MARK: which picture

    @Test func aBoardIsThePictureOfAMessageAndItIsAPNG() throws {
        let (model, i) = Self.modelWithDesign(board: Self.board())
        let reference = try #require(model.reference(forDesignAt: i))
        #expect(reference.kind == "board")
        let png = try Self.data(reference.path)
        #expect(png.starts(with: [0x89, 0x50, 0x4E, 0x47]))
        #expect(model.designs[i].board != nil, "a board stays, like a sketch: it is still what the user wants")
    }

    @Test func anAnnotationWinsThePictureAndIsSpentButTheBoardKeepsItsWordsAndItself() throws {
        let (model, i) = Self.modelWithDesign(board: Self.board())
        model.designs[i].canvases = [CanvasModelTests.drawn(.annotate, background: nil)]
        let reference = try #require(model.reference(forDesignAt: i))
        #expect(reference.kind == "annotation")
        #expect(model.designs[i].canvases == nil, "spent by being sent")
        let command = model.inputCommand(text: "move it here", history: [], demo: false,
                                         session: UUID(), reference: reference, picked: [],
                                         board: model.designs[i].board)
        #expect(command["image_kind"] as? String == "annotation")
        #expect((command["board"] as? [String: Any])?["items"] as? [[String: Any]] != nil,
                "the notes travel anyway")
        let next = try #require(model.reference(forDesignAt: i))
        #expect(next.kind == "board", "and with the annotation gone, the board is the picture again")
    }

    @Test func theBoardHoldsTheSketchAndBeatsAPhoto() throws {
        let (model, i) = Self.modelWithDesign(board: Self.board())
        model.designs[i].canvases = [CanvasModelTests.drawn()]
        #expect(model.reference(forDesignAt: i)?.kind == "board")
        #expect(model.designs[i].canvases == nil && model.designs[i].board?.items.count == 3,
                "the sketch went onto the board beside the notes, not lost under it")
        model.designs[i].board = nil
        model.designs[i].attachment = "/tmp/photo.png"
        #expect(model.reference(forDesignAt: i)?.kind == "photo")
        model.designs[i].attachment = nil
        #expect(model.reference(forDesignAt: i) == nil)
    }

    @Test func aBlankBoardSendsNothing() {
        let (model, i) = Self.modelWithDesign(board: Board())
        #expect(model.reference(forDesignAt: i) == nil)
        let command = model.inputCommand(text: "hi", history: [], demo: false, session: UUID(),
                                         reference: nil, picked: [], board: Board())
        #expect(command["board"] == nil)
    }

    // MARK: one reference at a time

    @Test func aPhotoAndTheBoardAreNeverBothAttached() {
        let (model, i) = Self.modelWithDesign()
        model.designs[i].attachment = "/tmp/photo.png"
        model.openBoard()
        #expect(model.boardRequest == nil && model.composerNotice?.contains("reference photo") == true)

        model.designs[i].attachment = nil
        model.designs[i].board = Self.board()
        model.setAttachment("/tmp/photo.png")
        #expect(model.designs[i].attachment == nil && model.composerNotice?.contains("Remove the board") == true)
    }

    // MARK: the window, and what it keeps

    @Test func theBoardButtonAsksForTheWindowAndAddsNothing() {
        let (model, i) = Self.modelWithDesign()
        model.openBoard()
        #expect(model.boardRequest?.target == .design(model.designs[i].id))
        #expect(model.designs[i].board == nil, "opening it puts nothing on it")
        let draft = AppModel(live: false)
        draft.openBoard()
        #expect(draft.boardRequest?.target == .draft, "the new-design screen has a board too")
    }

    @Test func sketchesDrawnBeforeTheBoardBecomeViewsOnIt() throws {
        let (model, i) = Self.modelWithDesign(board: Self.board())
        let top = CanvasModelTests.drawn(title: "Top")
        let marks = CanvasModelTests.drawn(.annotate)
        model.designs[i].canvases = [top, marks]
        model.openBoard()
        let board = try #require(model.designs[i].board)
        let firstView = board.items.first(where: \.isView)
        let view = try #require(firstView)
        #expect(view.viewTitle == "Top" && view.sketch?.elements == top.elements, "the same strokes")
        #expect(view.canvas == top.id.uuidString)
        #expect(board.items.count == 3, "beside the two notes, not instead of them")
        let notes = board.items.filter { $0.kind == .note }
        #expect(notes.allSatisfy { !$0.frame.intersects(view.frame) }, "laid out clear of what was there")
        #expect(model.designs[i].canvases?.map(\.id) == [marks.id], "a mark-up is not a sketch: it stays")

        // A design never opened since: its sketch still travels, as the board.
        let (other, j) = Self.modelWithDesign()
        other.designs[j].canvases = [CanvasModelTests.drawn(title: "Side")]
        #expect(other.reference(forDesignAt: j)?.kind == "board")
        #expect(other.designs[j].canvases == nil && other.designs[j].board?.items.first?.viewTitle == "Side")
    }

    @Test func aBoardWithNothingOnItIsKeptAsNothing() {
        let (model, i) = Self.modelWithDesign()
        let target = BoardTarget.design(model.designs[i].id)
        var board = Board()
        board.addView("Top", at: .zero)
        model.store(board, for: target)
        #expect(model.designs[i].board == nil, "a view nobody drew in says nothing")
        board.addNote("Pi 5 inside", at: CGPoint(x: 600, y: 0))
        model.store(board, for: target)
        #expect(model.designs[i].board?.items.map(\.kind) == [.note], "the note is kept, the empty view is not")
        model.store(Board(), for: target)
        #expect(model.designs[i].board == nil)
    }

    @Test func editingASketchOpensTheBoardAndAMarkUpItsOwnEditor() {
        let (model, i) = Self.modelWithDesign()
        let sketch = CanvasModelTests.drawn(title: "Top"), marks = CanvasModelTests.drawn(.annotate)
        model.designs[i].canvases = [sketch, marks]
        model.editCanvas(marks.id)
        #expect(model.canvasEditing?.active == marks.id && model.boardRequest == nil)
        model.canvasEditing = nil
        model.editCanvas(sketch.id)
        #expect(model.boardRequest != nil && model.canvasEditing == nil)
    }

    @Test func doneKeepsTheBoardAndRemovingItTakesItAway() {
        let (model, i) = Self.modelWithDesign()
        model.store(Self.board(), for: .design(model.designs[i].id))
        #expect(model.designs[i].board?.items.count == 2 && model.currentBoard?.items.count == 2)
        model.removeBoard()
        #expect(model.designs[i].board == nil && model.currentBoard == nil)
    }

    @Test func aBoardMadeBeforeTheFirstMessageBelongsToTheDesignItStarts() {
        let model = AppModel(live: false)
        model.newDesign()
        model.store(Self.board(), for: .draft)
        #expect(model.draftBoard?.items.count == 2 && model.currentBoard != nil)
        model.send("A case for a Raspberry Pi 5")
        let design = try! #require(model.designs.first)
        #expect(design.board?.items.count == 2)
        #expect(model.draftBoard == nil, "the next new design starts with a clean board")
        #expect(model.draftBoardAdoptedBy == design.id, "an open window on the draft follows it")
        let bubble = design.items.first { $0.kind == .user }
        #expect(bubble?.image?.hasSuffix(".png") == true, "the message shows the picture that was sent")
    }

    @Test func theBoardIsSavedWithTheDesign() throws {
        let (model, i) = Self.modelWithDesign(board: Self.board())
        let data = try JSONEncoder().encode(model.designs[i])
        let back = try JSONDecoder().decode(Design.self, from: data)
        #expect(back.board?.items.map(\.text) == model.designs[i].board?.items.map(\.text))
    }

    // MARK: the wire, against the real board.py

    /// The JSON the app sends, as the dictionary the command carries.
    static func sent(_ board: Board) throws -> [String: Any] {
        let model = AppModel(live: false)
        let command = model.inputCommand(text: "x", history: [], demo: false, session: UUID(),
                                         reference: nil, picked: [], board: board)
        return try #require(command["board"] as? [String: Any])
    }

    /// Run `board.normalize`, `board.problem` and `board.digest` from this very
    /// checkout on *board*, and return what they say.
    static func python(_ board: [String: Any]) throws -> [String: Any] {
        let root = URL(fileURLWithPath: #filePath)
            .deletingLastPathComponent().deletingLastPathComponent()
            .deletingLastPathComponent().deletingLastPathComponent().path
        let script = """
        import json, sys
        sys.path.insert(0, sys.argv[1])
        import board
        raw = json.load(sys.stdin)
        kept = board.normalize(raw)
        print(json.dumps({"problem": board.problem(raw), "kept": kept,
                          "not_shown": board.not_shown_note(kept), "digest": board.digest(kept)}))
        """
        let process = Process()
        process.executableURL = URL(fileURLWithPath: "/usr/bin/env")
        process.arguments = ["python3", "-I", "-c", script, root]
        let input = Pipe(), output = Pipe(), failure = Pipe()
        process.standardInput = input
        process.standardOutput = output
        process.standardError = failure
        try process.run()
        input.fileHandleForWriting.write(try JSONSerialization.data(withJSONObject: board))
        input.fileHandleForWriting.closeFile()
        let out = output.fileHandleForReading.readDataToEndOfFile()
        let err = String(decoding: failure.fileHandleForReading.readDataToEndOfFile(), as: UTF8.self)
        process.waitUntilExit()
        #expect(process.terminationStatus == 0, "python said: \(err)")
        return try #require(JSONSerialization.jsonObject(with: out) as? [String: Any])
    }

    @Test func whatTheAppSendsIsWhatBoardPyKeepsAndSays() throws {
        var board = Board()
        let a = board.addNote("Lid snaps on, no screws showing", at: CGPoint(x: 100, y: 100))!
        let b = board.addNote("USB-C on the short side", at: CGPoint(x: 500, y: 100), colour: .blue)!
        let c = board.addNote("Pi 5 inside", at: CGPoint(x: 100, y: 400), colour: .green)!
        board.connect(a.id, b.id)
        board.connect(b.id, c.id, label: "", arrow: false)
        board.addNote("The opening goes on the short side", at: CGPoint(x: 900, y: 900), colour: .pink)

        let result = try Self.python(try Self.sent(board))
        #expect(result["problem"] as? String == "", "board.py refuses nothing the app sends")
        #expect(result["not_shown"] as? String == "")
        let kept = try #require(result["kept"] as? [String: Any])
        let items = try #require(kept["items"] as? [[String: Any]])
        #expect(items.count == 4, "every note arrived")
        #expect(items.map { $0["text"] as? String } == board.items.map(\.text))
        #expect(items.map { $0["id"] as? String } == board.items.map(\.id), "ids survive, in order")
        #expect(items.map { $0["colour"] as? String } == ["yellow", "blue", "green", "pink"])
        let links = try #require(kept["links"] as? [[String: Any]])
        #expect(links.count == 2)
        #expect(links.first?["from"] as? String == a.id && links.first?["to"] as? String == b.id)
        #expect(links.map { $0["arrow"] as? Bool } == [true, false], "direction arrives as sent")
        let digest = try #require(result["digest"] as? String)
        #expect(digest.contains("USB-C on the short side"))
        #expect(digest.contains("The opening goes on the short side"))
        #expect(digest.contains("Pi 5 inside"))
    }

    @Test func aViewIsSentAsWhichViewItIsAndNotItsStrokes() throws {
        var board = Board()
        let view = board.addView("Top", at: CGPoint(x: 0, y: 0))!
        board.sketch(view.id) { $0.add(CanvasTests.line(10, 10, 300, 200)) }
        let note = board.addNote("USB-C here", at: CGPoint(x: 500, y: 0))!
        board.connect(note.id, view.id)
        let wire = try Self.sent(board)
        let items = try #require(wire["items"] as? [[String: Any]])
        #expect(items[0]["sketch"] == nil, "strokes go in the picture, never in the words")
        #expect(items[0]["title"] as? String == "Top" && items[0]["canvas"] as? String == view.canvas)
        let result = try Self.python(wire)
        #expect(result["problem"] as? String == "")
        let digest = try #require(result["digest"] as? String)
        #expect(digest.contains("\"Top\" sketch the user drew"), "board.py names the view: \(digest)")
        #expect(digest.contains("USB-C here"))
    }

    @Test func aLongestPossibleNoteAndAFullBoardAreNotTrimmedByBoardPy() throws {
        var board = Board()
        let long = String(repeating: "w", count: Board.maxNoteCharacters)
        for i in 0..<Board.maxItems {
            board.addNote(i == 0 ? long : "note \(i)", at: CGPoint(x: Double(i % 8) * 220, y: Double(i / 8) * 140))
        }
        let ids = board.items.map(\.id)
        for i in 1..<ids.count where i % 2 == 1 { board.connect(ids[i - 1], ids[i]) }
        let result = try Self.python(try Self.sent(board))
        let kept = try #require(result["kept"] as? [String: Any])
        let items = try #require(kept["items"] as? [[String: Any]])
        #expect(items.count == Board.maxItems && result["not_shown"] as? String == "",
                "the app's caps are board.py's, so nothing is dropped unsaid")
        #expect(items.first?["text"] as? String == long, "the app's limit on a note is board.py's")
        #expect((kept["links"] as? [Any])?.count == board.links.count)
    }
}

// MARK: - The window itself

/// The whole sketch window, drawn by SwiftUI into a window that is never shown,
/// so the toolbar, the glass controls and the board are looked at together, in
/// light and in dark. Writes the pictures to the folder in `ATHENA_BOARD_PNG`
/// when that is set (that is how they are looked at by eye); either way it
/// checks they are not blank, which a view that failed to draw would be.
@MainActor
struct BoardWindowRenderTests {
    static func board() -> (Board, [BoardItem]) {
        var board = Board()
        let top = board.addView("Top", at: CGPoint(x: 60, y: 60))!
        board.sketch(top.id) { page in
            page.add(CanvasElement(kind: .rectangle, points: [CanvasPoint(40, 50), CanvasPoint(360, 250)]))
            page.add(CanvasElement(kind: .ellipse, points: [CanvasPoint(70, 80), CanvasPoint(110, 120)]))
            return page.add(CanvasElement(kind: .text, points: [CanvasPoint(150, 140)], text: "Pi 5"))
        }
        let front = board.addView("Front", at: CGPoint(x: 520, y: 60))!
        board.sketch(front.id) { page in
            page.add(CanvasElement(kind: .rectangle, points: [CanvasPoint(40, 100), CanvasPoint(360, 200)]))
            return page.add(CanvasElement(kind: .rectangle, points: [CanvasPoint(20, 130), CanvasPoint(50, 160)]))
        }
        let usb = board.addNote("USB-C on the short side", at: CGPoint(x: 60, y: 440), colour: .blue)!
        let lid = board.addNote("Lid snaps on, no screws showing", at: CGPoint(x: 320, y: 440))!
        board.addNote("Pi 5 inside, 85 x 56 mm", at: CGPoint(x: 580, y: 440), colour: .green)
        board.connect(usb.id, front.id)
        board.connect(lid.id, top.id, arrow: false)
        if let (file, size) = try? BoardPhotoTests.imported() {
            board.add(BoardItem.photo(file, at: CGPoint(x: 980, y: 120), size: size))
        }
        board.addNote("", at: CGPoint(x: 840, y: 440), colour: .pink)
        return (board, [top, front, usb, lid])
    }

    static func render(_ editor: BoardEditor?, as name: String, dark: Bool = false,
                       size: CGSize = CGSize(width: 1180, height: 780)) -> NSBitmapImageRep? {
        let model = AppModel(live: false)
        let design = Design(name: "Raspberry Pi 5 case")
        model.designs = [design]
        var target = BoardTarget.design(design.id)
        let window = NSWindow(contentRect: NSRect(origin: .zero, size: size),
                              styleMask: [.titled, .closable, .resizable, .fullSizeContentView],
                              backing: .buffered, defer: false)
        window.appearance = NSAppearance(named: dark ? .darkAqua : .aqua)
        let root = NavigationStack {
            BoardWindow(target: Binding(get: { target }, set: { target = $0 }), editor: editor ?? BoardEditor())
        }
        .environment(model)
        .font(baseFont)
        window.contentViewController = NSHostingController(rootView: root)
        window.setContentSize(size)
        window.layoutIfNeeded()
        RunLoop.current.run(until: Date().addingTimeInterval(0.8))   // .onAppear fits the board
        guard let view = window.contentView?.superview ?? window.contentView,
              let rep = view.bitmapImageRepForCachingDisplay(in: view.bounds) else { return nil }
        view.cacheDisplay(in: view.bounds, to: rep)
        // Liquid Glass is composited by the window server, so a cached bitmap
        // leaves it out. With ATHENA_BOARD_SCREEN set, the window is also put on
        // screen and captured as the screen shows it (needs Screen Recording).
        if let dir = ProcessInfo.processInfo.environment["ATHENA_BOARD_SCREEN"] {
            window.setFrameOrigin(NSPoint(x: 40, y: 40))
            window.orderFrontRegardless()
            RunLoop.current.run(until: Date().addingTimeInterval(1.2))
            let capture = Process()
            capture.executableURL = URL(fileURLWithPath: "/usr/sbin/screencapture")
            capture.arguments = ["-x", "-o", "-l", "\(window.windowNumber)", "\(dir)/\(name).png"]
            try? capture.run()
            capture.waitUntilExit()
            window.orderOut(nil)
        }
        if let dir = ProcessInfo.processInfo.environment["ATHENA_BOARD_PNG"],
           let png = rep.representation(using: .png, properties: [:]) {
            try? png.write(to: URL(fileURLWithPath: dir).appendingPathComponent("\(name).png"))
        }
        return rep
    }

    /// Which of the four note colours appear on the picture (colour management
    /// moves every value a little, so the match is by a small distance).
    static func colours(in rep: NSBitmapImageRep) -> Set<String> {
        var found = Set<String>()
        let expected = BoardItem.Colour.allCases.compactMap { colour in
            NSColor(cgColor: BoardRender.fill(colour))?.usingColorSpace(.sRGB).map { (colour.rawValue, $0) }
        }
        for y in stride(from: 0, to: rep.pixelsHigh, by: 3) {
            for x in stride(from: 0, to: rep.pixelsWide, by: 3) {
                guard let c = rep.colorAt(x: x, y: y)?.usingColorSpace(.sRGB) else { continue }
                for (name, e) in expected
                where abs(c.redComponent - e.redComponent) < 0.04
                    && abs(c.greenComponent - e.greenComponent) < 0.04
                    && abs(c.blueComponent - e.blueComponent) < 0.04 {
                    found.insert(name)
                }
            }
        }
        return found
    }

    @Test func theWindowDrawsTheBoardWithItsViewsAndNotes() throws {
        let (board, notes) = Self.board()
        let light = try #require(Self.render(BoardEditor(board: board), as: "sketch-window"))
        #expect(Self.colours(in: light) == ["yellow", "blue", "green", "pink"])
        let dark = try #require(Self.render(BoardEditor(board: board), as: "sketch-window-dark", dark: true))
        #expect(Self.colours(in: dark) == ["yellow", "blue", "green", "pink"])

        var selected = BoardEditor(board: board)
        selected.fit(in: CGSize(width: 1180, height: 780))
        selected.press(at: selected.viewport.toScreen(notes[0].centre))
        selected.release()
        _ = try #require(Self.render(selected, as: "sketch-window-view-selected"))

        var drawing = BoardEditor(board: board)
        drawing.setTool(.pen)
        _ = try #require(Self.render(drawing, as: "sketch-window-pen"))

        var typing = BoardEditor(board: board)
        typing.beginEditing(notes[3].id)
        typing.editText = "Lid snaps on, no screws showing anywhere"
        _ = try #require(Self.render(typing, as: "sketch-window-typing"))

        // The picture the pipeline is sent, of the same board.
        let export = try #require(BoardRender.png(board))
        if let dir = ProcessInfo.processInfo.environment["ATHENA_BOARD_PNG"] {
            try export.write(to: URL(fileURLWithPath: dir).appendingPathComponent("sketch-export.png"))
        }
    }

    @Test func anEmptyWindowSaysWhatItIsFor() throws {
        let rep = try #require(Self.render(nil, as: "sketch-window-empty"))
        #expect(Self.colours(in: rep).isEmpty, "no notes on an empty board")
        _ = try #require(Self.render(nil, as: "sketch-window-empty-dark", dark: true))
    }
}
