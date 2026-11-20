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

    /// A click on a note selects it and opens it to type in; this is a click
    /// that then leaves it selected and not being typed in, for the tests that
    /// are about what selected items do.
    static func select(_ editor: inout BoardEditor, _ x: Double, _ y: Double) {
        click(&editor, x, y)
        editor.commitEditing()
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

    @Test func withTheSpaceBarHeldADragPansAndChangesNothingElse() {
        var (editor, a, _) = Self.editor()
        let before = Self.steps(editor.board)
        editor.holdingSpace = true
        editor.press(at: CGPoint(x: 150, y: 140))   // on A, even: the space bar wins
        editor.drag(to: CGPoint(x: 200, y: 170))
        editor.release()
        #expect(editor.viewport.origin == CGPoint(x: -50, y: -30), "the board follows the hand")
        #expect(editor.board.item(a.id)?.x == 100 && Self.steps(editor.board) == before)
        #expect(editor.selection == nil && editor.hover(at: CGPoint(x: 150, y: 140)) == .background)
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

    // MARK: the dots on an item's sides

    /// Pull a line out of *side*'s dot of *item* and let go at *point*.
    static func pull(_ editor: inout BoardEditor, from item: BoardItem, _ side: BoardSide, to point: CGPoint) {
        let dot = editor.viewport.toScreen(side.dot(of: item.frame, gap: BoardEditor.dotGap / editor.viewport.scale))
        editor.press(at: dot)
        editor.drag(to: CGPoint(x: (dot.x + point.x) / 2, y: (dot.y + point.y) / 2))
        editor.drag(to: point)
        editor.release()
    }

    /// A line from A's right side to B's left, drawn as the user would.
    static func join(_ editor: inout BoardEditor, _ a: BoardItem, _ b: BoardItem) {
        pull(&editor, from: a, .right, to: CGPoint(x: b.frame.minX + 30, y: b.frame.midY))
    }

    @Test func pullingADotOntoAnotherItemJoinsThemSideToSide() throws {
        var (editor, a, b) = Self.editor()
        let before = Self.steps(editor.board)
        Self.pull(&editor, from: a, .right, to: CGPoint(x: 540, y: 150))
        let link = try #require(editor.board.links.first)
        #expect(link.from == a.id && link.to == b.id && link.arrow, "an arrow, from the dot's item to the other")
        #expect(link.fromSide == .right && link.toSide == .left, "the side nearest where it was let go")
        #expect(!link.isPointed, "it points at the item, not at a spot in it")
        #expect(editor.selection == .link(link.id) && editor.tool == .select)
        #expect(Self.steps(editor.board) == before + 1, "ONE step")
        let (start, end) = try #require(editor.board.ends(of: link))
        #expect(start == CGPoint(x: 300, y: 160) && end == CGPoint(x: 500, y: 160), "middle of side to middle of side")
        editor.undo()
        #expect(editor.board.links.isEmpty && editor.selection == nil)
    }

    @Test func aLineFollowsTheSidesItJoinsWhenTheItemsMove() throws {
        var (editor, a, b) = Self.editor()
        Self.pull(&editor, from: a, .bottom, to: CGPoint(x: 600, y: 105))       // onto B's top
        let link = try #require(editor.board.links.first)
        #expect(link.fromSide == .bottom && link.toSide == .top)
        editor.board.move([b.id], by: CGSize(width: 0, height: 400))
        let (start, end) = try #require(editor.board.ends(of: link))
        #expect(start == CGPoint(x: 200, y: 220) && end == CGPoint(x: 600, y: 500))
        #expect(editor.board.item(a.id) != nil)
    }

    @Test func pullingADotOntoTheOpenBoardMakesANoteThereToTypeIn() throws {
        var (editor, a, _) = Self.editor()
        let before = Self.steps(editor.board)
        Self.pull(&editor, from: a, .bottom, to: CGPoint(x: 200, y: 500))
        let id = try #require(editor.editingNote, "the new note is open to be typed in")
        let note = try #require(editor.board.item(id))
        #expect(note.kind == .note && editor.board.items.count == 3)
        #expect(note.frame.midX == 200 && note.frame.minY == 500, "its top, facing the line, is where it was let go")
        let link = try #require(editor.board.links.first)
        #expect(link.from == a.id && link.to == id && link.fromSide == .bottom && link.toSide == .top)
        #expect(Self.steps(editor.board) == before + 1, "the note and its arrow are ONE step")
        editor.commitEditing()
        editor.undo()
        #expect(editor.board.items.count == 2 && editor.board.links.isEmpty)
    }

    @Test func aDotLetGoOnItsOwnItemOrHardlyPulledIsNothing() {
        var (editor, a, _) = Self.editor()
        let before = Self.steps(editor.board)
        Self.pull(&editor, from: a, .right, to: CGPoint(x: 200, y: 160))       // back onto A
        #expect(editor.board.links.isEmpty && editor.board.items.count == 2)
        Self.pull(&editor, from: a, .right, to: CGPoint(x: 318, y: 162))       // a click on the dot
        #expect(editor.board.links.isEmpty && editor.board.items.count == 2 && editor.editing == nil)
        #expect(Self.steps(editor.board) == before)
        #expect(editor.board.item(a.id)?.x == 100, "and the note did not move")
    }

    @Test func aPairIsJoinedOnceInEitherDirection() {
        var (editor, a, b) = Self.editor()
        Self.join(&editor, a, b)
        let joined = Self.steps(editor.board)
        Self.pull(&editor, from: b, .left, to: CGPoint(x: 280, y: 160))         // B back to A
        #expect(editor.board.links.count == 1 && Self.steps(editor.board) == joined,
                "a pair is joined once, in either direction, and the refusal took no step")
    }

    @Test func dotsShowOnTheItemUnderThePointerAndTheSelectedOne() {
        var (editor, a, b) = Self.editor()
        #expect(editor.dotted(hover: nil).isEmpty)
        #expect(editor.dotted(hover: CGPoint(x: 150, y: 140)).map(\.id) == [a.id])
        #expect(editor.dotted(hover: CGPoint(x: 318, y: 160)).map(\.id) == [a.id], "just outside, on its dot")
        #expect(editor.dotted(hover: CGPoint(x: 400, y: 400)).isEmpty)
        Self.select(&editor, 550, 140)
        #expect(editor.dotted(hover: CGPoint(x: 150, y: 140)).map(\.id) == [b.id, a.id])
        editor.setTool(.note)
        #expect(editor.dotted(hover: CGPoint(x: 150, y: 140)).isEmpty, "only with the cursor in hand")
    }

    @Test func escapeUnwindsOneThingAtATime() {
        var (editor, _, _) = Self.editor()
        editor.setTool(.note)
        editor.escape()
        #expect(editor.tool == .select, "first the tool")
        Self.click(&editor, 150, 140)
        #expect(editor.selection != nil, "a click on a note selects it")
        editor.escape()                                       // done typing, still selected
        editor.escape()
        #expect(editor.selection == nil, "then the selection")
    }

    @Test func aLineIsPickedNearItAndNotByAnItemOnTopOfIt() throws {
        var (editor, a, b) = Self.editor()
        Self.join(&editor, a, b)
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

    @Test func escapeWhileTypingKeepsTheWordsAndTheNoteSelected() {
        var (editor, a, _) = Self.editor()
        editor.beginEditing(a.id)
        editor.editText = "something else entirely"
        editor.escape()
        #expect(editor.editingNote == nil && editor.selection == .item(a.id))
        #expect(editor.board.item(a.id)?.text == "something else entirely", "Escape is done, not undo")
        var fresh = BoardEditor()
        let note = fresh.addNote(at: .zero)!
        fresh.escape()
        #expect(fresh.board.item(note.id)?.text == "" && fresh.editingNote == nil, "a new note escaped from stays, blank")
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
        Self.join(&editor, a, b)
        Self.select(&editor, 150, 140)
        let deleted = editor.deleteSelection()
        #expect(deleted)
        #expect(editor.board.items.map(\.id) == [b.id] && editor.board.links.isEmpty && editor.selection == nil)
        editor.undo()
        #expect(editor.board.items.map(\.id) == [a.id, b.id] && editor.board.links.count == 1)
        editor.redo()
        #expect(editor.board.items.count == 1)
    }

    @Test func deletingALineLeavesItsNotes() {
        var (editor, a, b) = Self.editor()
        Self.join(&editor, a, b)                               // the new line is selected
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

// MARK: - Selecting several

@MainActor
struct BoardSelectionTests {
    /// A at (100,100), B at (500,100), C at (100,400): notes 200 x 120, at 1:1.
    static func editor() -> (editor: BoardEditor, a: BoardItem, b: BoardItem, c: BoardItem) {
        var (editor, a, b) = BoardEditorTests.editor()
        let c = editor.board.addNote("Pi 5 inside", at: CGPoint(x: 100, y: 400), colour: .green)!
        return (editor, a, b, c)
    }

    static func box(_ editor: inout BoardEditor, from a: CGPoint, to b: CGPoint, extend: Bool = false) {
        editor.press(at: a, extend: extend)
        editor.drag(to: CGPoint(x: (a.x + b.x) / 2, y: (a.y + b.y) / 2))
        editor.drag(to: b)
    }

    @Test func draggingTheBackgroundDrawsABoxThatSelectsWhatItTouches() {
        var (editor, a, b, c) = Self.editor()
        let before = BoardEditorTests.steps(editor.board)
        let origin = editor.viewport.origin
        Self.box(&editor, from: CGPoint(x: 20, y: 20), to: CGPoint(x: 560, y: 150))
        #expect(editor.marquee == CGRect(x: 20, y: 20, width: 540, height: 130), "drawn as it goes")
        #expect(editor.selection == .items([a.id, b.id]), "selected as it goes, touching is enough")
        editor.release()
        #expect(editor.marquee == nil && editor.selectedIDs == [a.id, b.id] && !editor.selectedIDs.contains(c.id))
        #expect(editor.viewport.origin == origin, "the board did not move")
        #expect(BoardEditorTests.steps(editor.board) == before, "selecting changes nothing")
    }

    @Test func aBoxAroundOneItemIsThatItemAndAClickOnTheBackgroundLetsGo() {
        var (editor, a, _, _) = Self.editor()
        Self.box(&editor, from: CGPoint(x: 20, y: 20), to: CGPoint(x: 120, y: 120))
        editor.release()
        #expect(editor.selection == .item(a.id), "one is a plain selection, with its handles")
        BoardEditorTests.click(&editor, 1000, 1000)
        #expect(editor.selection == nil && editor.marquee == nil)
    }

    @Test func shiftAddsToTheSelectionAndTakesAnItemOutOfIt() {
        var (editor, a, b, c) = Self.editor()
        BoardEditorTests.click(&editor, 150, 140)
        editor.press(at: CGPoint(x: 550, y: 140), extend: true)
        editor.release()
        #expect(editor.selection == .items([a.id, b.id]))
        editor.press(at: CGPoint(x: 150, y: 140), extend: true)
        editor.release()
        #expect(editor.selection == .item(b.id), "shift-clicking a selected item lets go of it")
        Self.box(&editor, from: CGPoint(x: 20, y: 380), to: CGPoint(x: 130, y: 430), extend: true)
        editor.release()
        #expect(editor.selection == .items([b.id, c.id]), "a box with Shift adds what it touches")
    }

    @Test func grabbingOneOfSeveralMovesThemAllInOneStep() {
        var (editor, a, b, c) = Self.editor()
        Self.box(&editor, from: CGPoint(x: 20, y: 20), to: CGPoint(x: 560, y: 150))
        editor.release()
        let before = BoardEditorTests.steps(editor.board)
        editor.press(at: CGPoint(x: 550, y: 140))       // on B
        editor.drag(to: CGPoint(x: 580, y: 180))
        editor.drag(to: CGPoint(x: 600, y: 200))
        #expect(editor.shown.item(a.id)?.x == 150 && editor.board.item(a.id)?.x == 100)
        editor.release()
        #expect(editor.board.item(a.id)?.frame.origin == CGPoint(x: 150, y: 160))
        #expect(editor.board.item(b.id)?.frame.origin == CGPoint(x: 550, y: 160))
        #expect(editor.board.item(c.id)?.frame.origin == CGPoint(x: 100, y: 400), "not selected, not moved")
        #expect(BoardEditorTests.steps(editor.board) == before + 1, "ONE step for all of them")
        #expect(editor.selection == .items([a.id, b.id]), "and they stay selected")
        editor.undo()
        #expect(editor.board.item(a.id)?.x == 100 && editor.board.item(b.id)?.x == 500)
    }

    @Test func clickingAnItemOutsideTheSelectionSelectsOnlyIt() {
        var (editor, _, b, c) = Self.editor()
        Self.box(&editor, from: CGPoint(x: 20, y: 20), to: CGPoint(x: 560, y: 150))
        editor.release()
        editor.press(at: CGPoint(x: 150, y: 440))       // on C
        editor.drag(to: CGPoint(x: 160, y: 460))
        editor.release()
        #expect(editor.selection == .item(c.id) && editor.board.item(b.id)?.x == 500)
    }

    @Test func deleteTakesEverythingSelectedAndTheirLinesInOneStep() {
        var (editor, a, b, c) = Self.editor()
        editor.board.connect(a.id, c.id)
        editor.board.connect(b.id, c.id)
        Self.box(&editor, from: CGPoint(x: 20, y: 20), to: CGPoint(x: 560, y: 150))
        editor.release()
        let before = BoardEditorTests.steps(editor.board)
        let deleted = editor.deleteSelection()
        #expect(deleted)
        #expect(editor.board.items.map(\.id) == [c.id] && editor.board.links.isEmpty && editor.selection == nil)
        #expect(BoardEditorTests.steps(editor.board) == before + 1)
        editor.undo()
        #expect(editor.board.items.count == 3 && editor.board.links.count == 2, "one undo brings all back")
    }

    @Test func colouringSeveralNotesIsOneStep() {
        var (editor, a, b, _) = Self.editor()
        Self.box(&editor, from: CGPoint(x: 20, y: 20), to: CGPoint(x: 560, y: 150))
        editor.release()
        let before = BoardEditorTests.steps(editor.board)
        let painted = editor.setColour(.pink)
        #expect(painted)
        #expect(editor.board.item(a.id)?.colour == .pink && editor.board.item(b.id)?.colour == .pink)
        #expect(BoardEditorTests.steps(editor.board) == before + 1)
        let again = editor.setColour(.pink)
        #expect(!again, "the same again changes nothing")
    }

    @Test func commandASelectsEverythingAndUndoForgetsWhatIsGone() {
        var (editor, a, b, c) = Self.editor()
        #expect(BoardKey.from(keyCode: 0, characters: "a", modifiers: .command) == .selectAll)
        #expect(BoardKey.from(keyCode: 0, characters: "a", modifiers: [.command, .shift]) == nil)
        editor.selectAll()
        #expect(editor.selection == .items([a.id, b.id, c.id]))
        editor.board.addNote("late", at: CGPoint(x: 900, y: 900))
        editor.undo()
        editor.undo()                                      // takes C back off the board
        #expect(editor.selection == .items([a.id, b.id]), "the selection keeps what is still there")
    }

    @Test func aDoubleClickOnANoteTypesInItWithNoButtonAndAClickElsewhereKeepsTheWords() {
        var (editor, a, _, _) = Self.editor()
        BoardEditorTests.click(&editor, 150, 140)
        #expect(editor.editing == nil && editor.selection == .item(a.id), "one click selects")
        BoardEditorTests.click(&editor, 1000, 1000)
        #expect(editor.selection == nil)
        BoardEditorTests.click(&editor, 150, 140, count: 2)
        #expect(editor.editingNote == a.id && editor.editText == "Lid snaps on", "a double-click types in it")
        editor.editText = "Lid snaps on, firmly"
        BoardEditorTests.click(&editor, 1000, 1000)
        #expect(editor.board.item(a.id)?.text == "Lid snaps on, firmly", "a click elsewhere keeps the words")
        let source = try! String(contentsOf: URL(fileURLWithPath: #filePath).deletingLastPathComponent()
            .deletingLastPathComponent().deletingLastPathComponent()
            .appendingPathComponent("Sources/AthenaApp/BoardView.swift"), encoding: .utf8)
        #expect(!source.contains("Button(\"Edit\")"), "the inspector has no Edit button")
        #expect(source.contains("selection: $caret") && source.contains("TextSelection(insertionPoint: text.endIndex)"),
                "the field opens with the caret after the words, not all of them selected")
    }
}

// MARK: - Arrows that point at a spot

@MainActor
struct BoardArrowTests {
    /// A note at (0,0) 200 x 120, and the view "Top" at (400,0) 400 x 300, at 1:1.
    static func editor() -> (editor: BoardEditor, note: BoardItem, view: BoardItem) {
        var board = Board()
        let note = board.addNote("Chamfer this edge", at: .zero)!
        let view = board.addView("Top", at: CGPoint(x: 400, y: 0))!
        var editor = BoardEditor(board: board)
        editor.setTool(.arrow)
        return (editor, note, view)
    }

    static func close(_ a: CGPoint, _ b: CGPoint) -> Bool { hypot(a.x - b.x, a.y - b.y) < 1e-6 }

    @Test func anArrowFromANoteToAViewIsPinnedToTheSpotItWasLetGoOn() throws {
        var (editor, note, view) = Self.editor()
        let before = BoardEditorTests.steps(editor.board)
        BoardDrawingTests.stroke(&editor, from: CGPoint(x: 100, y: 60), to: CGPoint(x: 440, y: 30))
        let link = try #require(editor.board.links.first)
        #expect(link.from == note.id && link.to == view.id && link.arrow)
        #expect(link.toAt == CGPoint(x: 0.1, y: 0.1) && link.fromAt == nil, "the head at the spot, the tail free")
        #expect(editor.selection == .link(link.id) && editor.tool == .select, "the arrow made, the cursor is back")
        #expect(BoardEditorTests.steps(editor.board) == before + 1)
        #expect(editor.board.item(view.id)?.sketch?.isBlank == true, "a line of the board's, not a mark in the view")
        let (start, end) = try #require(editor.board.ends(of: link))
        #expect(Self.close(end, CGPoint(x: 440, y: 30)), "it points exactly there: \(end)")
        #expect(note.frame.insetBy(dx: -0.01, dy: -0.01).contains(start) && !note.frame.insetBy(dx: 1, dy: 1).contains(start),
                "and leaves the note from its edge")
    }

    @Test func theArrowToolIsInTheBarAndItsKeyPicksIt() {
        #expect(BoardTool.offered.contains(.arrow) && BoardTool.arrow.key == "a")
    }

    @Test func anArrowStartedOnADotLeavesThatSideAndPointsAtASpot() throws {
        var (editor, note, view) = Self.editor()
        let before = BoardEditorTests.steps(editor.board)
        let dot = editor.viewport.toScreen(BoardSide.right.dot(of: note.frame, gap: BoardEditor.dotGap))
        let spot = CGPoint(x: 700, y: 220)
        editor.press(at: dot)
        editor.drag(to: CGPoint(x: (dot.x + spot.x) / 2, y: (dot.y + spot.y) / 2))
        editor.drag(to: spot)
        #expect(editor.pendingRoute != nil, "drawn as it is pulled")
        editor.release()
        let link = try #require(editor.board.links.first)
        #expect(link.from == note.id && link.to == view.id && link.arrow)
        #expect(link.fromSide == .right && link.fromAt == nil, "out of the dot")
        #expect(link.toAt == CGPoint(x: 0.75, y: 220.0 / 300), "at the spot, not at a side")
        #expect(link.toSide == nil && link.isPointed)
        #expect(editor.tool == .select && editor.selection == .link(link.id))
        #expect(BoardEditorTests.steps(editor.board) == before + 1, "ONE step")
        let path = try #require(editor.board.route(of: link))
        #expect(Self.close(path[0], BoardSide.right.point(of: note.frame)), "it starts at the side's middle")
        #expect(path[1].x > path[0].x && path[1].y == path[0].y, "and goes straight out of it")
        #expect(Self.close(path[path.count - 1], spot), "and ends exactly on the spot")
        // The same two items can be pointed at again, somewhere else.
        editor.setTool(.arrow)
        let again = editor.viewport.toScreen(BoardSide.right.dot(of: note.frame, gap: BoardEditor.dotGap))
        editor.press(at: again)
        editor.drag(to: CGPoint(x: 500, y: 100))
        editor.drag(to: CGPoint(x: 450, y: 40))
        editor.release()
        #expect(editor.board.links.count == 2)
        // It lies over the view, so a click on the line picks it.
        editor.setTool(.select)
        #expect(editor.hover(at: CGPoint(x: path[path.count - 1].x - 0.5, y: path[path.count - 1].y)) != .background)
    }

    @Test func anArrowFromADotOntoANoteJoinsItAsAPulledLineDoes() throws {
        var (editor, note, _) = Self.editor()
        var board = editor.board
        let madeOther = board.addNote("Fillet it", at: CGPoint(x: 0, y: 400))
        let other = try #require(madeOther)
        editor = BoardEditor(board: board)
        editor.setTool(.arrow)
        let dot = editor.viewport.toScreen(BoardSide.bottom.dot(of: note.frame, gap: BoardEditor.dotGap))
        editor.press(at: dot)
        editor.drag(to: CGPoint(x: 90, y: 300))
        editor.drag(to: CGPoint(x: 100, y: 440))
        editor.release()
        let link = try #require(editor.board.links.first)
        #expect(link.to == other.id && link.fromSide == .bottom && link.toSide == .top && !link.isPointed)
    }

    @Test func anArrowStartedOnAViewPointsFromAnySpotOfItToAnySpotOfAnother() throws {
        var board = Board()
        let madeA = board.addView("Top", at: .zero)
        let madeB = board.addView("Front", at: CGPoint(x: 600, y: 0))
        let a = try #require(madeA), b = try #require(madeB)
        var editor = BoardEditor(board: board)
        editor.setTool(.arrow)
        BoardDrawingTests.stroke(&editor, from: CGPoint(x: 100, y: 150), to: CGPoint(x: 900, y: 60))
        let link = try #require(editor.board.links.first)
        #expect(link.from == a.id && link.to == b.id)
        #expect(link.fromAt == CGPoint(x: 0.25, y: 0.5) && link.toAt == CGPoint(x: 0.75, y: 0.2),
                "pinned at both ends, one head")
        #expect(link.arrow)
        let (start, end) = try #require(editor.board.ends(of: link))
        #expect(Self.close(start, CGPoint(x: 100, y: 150)) && Self.close(end, CGPoint(x: 900, y: 60)))
    }

    @Test func thePinFollowsTheViewWhenItMovesOrGrows() throws {
        var (editor, note, view) = Self.editor()
        BoardDrawingTests.stroke(&editor, from: CGPoint(x: 100, y: 60), to: CGPoint(x: 440, y: 30))
        editor.board.resize(view.id, to: CGRect(x: 1000, y: 500, width: 800, height: 600))
        let link = try #require(editor.board.links.first)
        let (_, end) = try #require(editor.board.ends(of: link))
        #expect(Self.close(end, CGPoint(x: 1080, y: 560)), "the same detail of the view: a tenth across, a tenth down")
        editor.board.move(note.id, to: CGPoint(x: 1100, y: 520))     // over the view, even
        #expect(editor.board.ends(of: link) != nil, "an arrow lies over the view it points into")
    }

    @Test func aPointedArrowIsOverTheViewSoItIsPickedBeforeIt() throws {
        var (editor, _, view) = Self.editor()
        BoardDrawingTests.stroke(&editor, from: CGPoint(x: 100, y: 60), to: CGPoint(x: 700, y: 150))
        let link = try #require(editor.board.links.first)
        editor.setTool(.select)
        let (start, end) = try #require(editor.board.ends(of: link))
        let onTheLineInsideTheView = CGPoint(x: start.x + (end.x - start.x) * 0.8, y: start.y + (end.y - start.y) * 0.8)
        #expect(view.frame.contains(onTheLineInsideTheView))
        #expect(editor.hover(at: onTheLineInsideTheView) == .link)
        BoardEditorTests.click(&editor, onTheLineInsideTheView.x, onTheLineInsideTheView.y)
        #expect(editor.selection == .link(link.id))
        BoardEditorTests.click(&editor, 790, 290)                   // the view, away from the line
        #expect(editor.selection == .item(view.id))
    }

    @Test func fromTheOpenBoardToASpotAnArrowBringsANoteToTypeInOneStep() throws {
        var (editor, _, view) = Self.editor()
        let before = BoardEditorTests.steps(editor.board)
        BoardDrawingTests.stroke(&editor, from: CGPoint(x: 600, y: 500), to: CGPoint(x: 600, y: 150))
        let made = try #require(editor.board.items.last)
        #expect(made.kind == .note && editor.editingNote == made.id, "a new note, being typed in")
        #expect(abs(made.frame.minY - 500) < 0.001 && made.centre.x == 600,
                "its edge is where the arrow started, the note beyond it")
        #expect(!made.frame.contains(CGPoint(x: 600, y: 150)), "it never covers the spot")
        let link = try #require(editor.board.links.last)
        #expect(link.from == made.id && link.to == view.id && link.toAt == CGPoint(x: 0.5, y: 0.5))
        #expect(BoardEditorTests.steps(editor.board) == before + 1, "the note and its arrow: ONE step")
        editor.editText = "Fillet 2 mm"
        editor.commitEditing()
        editor.undo()
        editor.undo()
        #expect(editor.board.items.count == 2 && editor.board.links.isEmpty, "two undos: the words, then both")
    }

    @Test func fromASpotToTheOpenBoardTheNoteIsAtTheHead() throws {
        var (editor, _, view) = Self.editor()
        BoardDrawingTests.stroke(&editor, from: CGPoint(x: 700, y: 250), to: CGPoint(x: 1000, y: 250))
        let made = try #require(editor.board.items.last)
        #expect(made.kind == .note && made.frame.minX == 1000)
        let link = try #require(editor.board.links.last)
        #expect(link.from == view.id && link.to == made.id)
        #expect(Self.close(link.fromAt ?? .zero, CGPoint(x: 0.75, y: 250.0 / 300)))
        let (start, _) = try #require(editor.board.ends(of: link))
        #expect(Self.close(start, CGPoint(x: 700, y: 250)), "from the very spot: \(start)")
    }

    @Test func insideOneViewItIsAMarkAndBetweenTwoEmptyPlacesANewView() throws {
        var (editor, _, view) = Self.editor()
        BoardDrawingTests.stroke(&editor, from: CGPoint(x: 450, y: 50), to: CGPoint(x: 600, y: 200))
        let mark = try #require(editor.board.item(view.id)?.sketch?.elements.first)
        #expect(mark.kind == .arrow && mark.points == [CanvasPoint(50, 50), CanvasPoint(200, 200)])
        #expect(editor.board.links.isEmpty)
        let before = BoardEditorTests.steps(editor.board)
        editor.setTool(.arrow)
        BoardDrawingTests.stroke(&editor, from: CGPoint(x: 1500, y: 1500), to: CGPoint(x: 1600, y: 1550))
        let made = try #require(editor.views.last)
        #expect(editor.views.count == 2 && made.sketch?.elements.first?.kind == .arrow)
        #expect(made.centre == CGPoint(x: 1550, y: 1525), "centred on the arrow")
        #expect(BoardEditorTests.steps(editor.board) == before + 1, "the view and its arrow: ONE step")
        editor.setTool(.arrow)
        BoardDrawingTests.stroke(&editor, from: CGPoint(x: 1500, y: 0), to: CGPoint(x: 1502, y: 1))
        #expect(editor.views.count == 2, "a drag too short to point is nothing")
        #expect(editor.tool == .arrow, "and does not use the tool up")
    }

    @Test func oneNoteCanPointAtTwoSpotsOfOneViewButPlainLinesStayOnePerPair() {
        var (editor, note, view) = Self.editor()
        BoardDrawingTests.stroke(&editor, from: CGPoint(x: 100, y: 60), to: CGPoint(x: 440, y: 30))
        editor.setTool(.arrow)
        BoardDrawingTests.stroke(&editor, from: CGPoint(x: 100, y: 60), to: CGPoint(x: 760, y: 270))
        #expect(editor.board.links.count == 2 && Set(editor.board.links.map(\.to)) == [view.id])
        let plain = editor.board.connect(note.id, view.id)
        #expect(plain != nil, "a plain line beside the pointed ones")
        let second = editor.board.connect(view.id, note.id)
        #expect(second == nil, "but only one plain line per pair")
    }

    @Test func spotsSurviveSavingAndAreRepairedWhenTheyAreNotNumbers() throws {
        var (editor, _, _) = Self.editor()
        BoardDrawingTests.stroke(&editor, from: CGPoint(x: 100, y: 60), to: CGPoint(x: 440, y: 30))
        let data = try JSONEncoder().encode(editor.board)
        let back = try JSONDecoder().decode(Board.self, from: data)
        #expect(back.links == editor.board.links)
        var raw = try #require(try JSONSerialization.jsonObject(with: data) as? [String: Any])
        var links = try #require(raw["links"] as? [[String: Any]])
        #expect(links[0]["to_at"] as? [Double] == [0.1, 0.1] && links[0]["from_at"] == nil)
        links[0]["to_at"] = [3, -1]
        links.append(links[0].merging(["id": "second", "to_at": "nowhere"]) { $1 })
        raw["links"] = links
        let repaired = try JSONDecoder().decode(Board.self, from: JSONSerialization.data(withJSONObject: raw))
        #expect(repaired.links.first?.toAt == CGPoint(x: 1, y: 0), "held inside the item")
        #expect(repaired.links.count == 2 && repaired.links[1].toAt == nil,
                "a spot that is not one is dropped, and the line kept")
    }

    @Test func pointedArrowsAreDrawnOverTheViewInThePicture() throws {
        var board = Board()
        let view = board.addView("Top", at: CGPoint(x: 300, y: 0))!
        let note = board.addNote("here", at: .zero)!
        board.connect(note.id, view.id, toAt: CGPoint(x: 0.5, y: 0.5))
        let pixels = try #require(CanvasTests.Pixels(BoardRender.png(board, maxEdge: 1400)))
        let scale = Double(pixels.width) / board.clip!.width
        // On the line, well inside the view: the line, not the view's paper.
        let (start, end) = try #require(board.ends(of: board.links[0]))
        let p = CGPoint(x: start.x + (end.x - start.x) * 0.7, y: start.y + (end.y - start.y) * 0.7)
        #expect(view.frame.contains(p))
        let seen = pixels.rgb(Int((p.x - board.clip!.minX) * scale), Int((p.y - board.clip!.minY) * scale))
        #expect(seen.r < 0.5 && seen.g < 0.5, "the arrow is on top of the view: \(seen)")
    }

    @Test func whatTheArrowSaysReachesTheAgentInWords() throws {
        var (editor, _, _) = Self.editor()
        BoardDrawingTests.stroke(&editor, from: CGPoint(x: 100, y: 60), to: CGPoint(x: 440, y: 30))
        let wire = try BoardSendTests.sent(editor.board)
        let result = try BoardSendTests.python(wire)
        #expect(result["problem"] as? String == "")
        let kept = try #require((result["kept"] as? [String: Any])?["links"] as? [[String: Any]])
        #expect(kept.first?["to_at"] as? [Double] == [0.1, 0.1], "board.py keeps the spot")
        let digest = try #require(result["digest"] as? String)
        #expect(digest.contains("N1 → D1, pointing at the top left of D1"), "\(digest)")
    }
}

// MARK: - Views of the real part

@MainActor
struct BoardPartViewTests {
    @Test func eachDirectionLooksDownItsOwnAxis() {
        #expect(PartDirection.top.right == SIMD3(1, 0, 0) && PartDirection.top.up == SIMD3(0, 1, 0),
                "the top view: X across, the front at the bottom")
        #expect(PartDirection.front.right == SIMD3(1, 0, 0) && PartDirection.front.up == SIMD3(0, 0, 1))
        #expect(PartDirection.side.right == SIMD3(0, 1, 0), "the right side: the front on the left")
        #expect(PartDirection.allCases.allSatisfy { DesignView.names.contains($0.title) })
    }

    @Test func aPictureOfThePartFillsItsOwnShape() throws {
        let bodies = try PartTests.bodies()
        let (low, high) = PartMesh.bounds(bodies)
        let (top, aspect, _) = try #require(BoardParts.picture(bodies, from: .top))
        let expected = Double((high.x - low.x) / (high.y - low.y))
        #expect(abs(aspect - min(max(expected, 0.5), 2.5)) < 0.01, "the part's own width / depth seen from above")
        let (seen, bitmap) = try PartTests.look(at: top)
        let total = bitmap.pixelsWide * bitmap.pixelsHigh
        #expect(max(bitmap.pixelsWide, bitmap.pixelsHigh) == Int(BoardParts.maxEdge))
        #expect(seen.mug + seen.coaster > total / 5, "the part is drawn, and fills the picture: \(seen)")
        let corner = bitmap.colorAt(x: 2, y: 2)?.usingColorSpace(.deviceRGB)
        #expect((corner?.redComponent ?? 0) > 0.9, "with paper round it")
    }

    /// Nothing of the part is cut off at the picture's edge, from any side:
    /// every border pixel is paper.
    @Test func noDirectionCutsThePartOff() throws {
        let bodies = try PartTests.bodies()
        for direction in PartDirection.allCases {
            let (image, _, _) = try #require(BoardParts.picture(bodies, from: direction))
            let (_, bitmap) = try PartTests.look(at: image)
            let w = bitmap.pixelsWide, h = bitmap.pixelsHigh
            var cut = 0
            for x in stride(from: 0, to: w, by: 4) {
                for y in [1, h - 2] where !Self.paper(bitmap, x, y) { cut += 1 }
            }
            for y in stride(from: 0, to: h, by: 4) {
                for x in [1, w - 2] where !Self.paper(bitmap, x, y) { cut += 1 }
            }
            #expect(cut == 0, "\(direction.title): \(cut) border pixels are the part")
            // And centred: as much paper on the left as on the right, above as below.
            var (minX, maxX, minY, maxY) = (w, 0, h, 0)
            for y in stride(from: 0, to: h, by: 2) {
                for x in stride(from: 0, to: w, by: 2) where !Self.paper(bitmap, x, y) {
                    (minX, maxX, minY, maxY) = (min(minX, x), max(maxX, x), min(minY, y), max(maxY, y))
                }
            }
            #expect(abs(minX - (w - 1 - maxX)) <= w / 50 && abs(minY - (h - 1 - maxY)) <= h / 50,
                    "\(direction.title): the part is centred (\(minX)...\(maxX) of \(w), \(minY)...\(maxY) of \(h))")
        }
    }

    static func paper(_ bitmap: NSBitmapImageRep, _ x: Int, _ y: Int) -> Bool {
        guard let c = bitmap.colorAt(x: x, y: y)?.usingColorSpace(.deviceRGB) else { return false }
        return c.redComponent > 0.9 && c.greenComponent > 0.9 && c.blueComponent > 0.9
    }

    @Test func oneBodyCanBeDrawnAlone() throws {
        let bodies = try PartTests.bodies()
        #expect(bodies.count >= 2)
        let (both, _, _) = try #require(BoardParts.picture(bodies, from: .front))
        let (alone, _, _) = try #require(BoardParts.picture(bodies, body: bodies[0].name, from: .front))
        let (seenBoth, _) = try PartTests.look(at: both)
        let (seenAlone, _) = try PartTests.look(at: alone)
        #expect(seenBoth.coaster > 100 && seenAlone.coaster < seenBoth.coaster / 10,
                "only the body asked for: \(seenAlone) against \(seenBoth)")
        #expect(BoardParts.picture(bodies, body: "no such body", from: .front) == nil)
    }

    @Test func aViewOfThePartIsMarkedUpInRedAndSaysWhatItShows() throws {
        let bodies = try PartTests.bodies()
        let (path, size, _) = try #require(BoardParts.importPicture(bodies, from: .top))
        #expect(path.hasPrefix(BoardPhotos.folder.path) && FileManager.default.fileExists(atPath: path))
        #expect(size.width == BoardItem.viewSize.width)
        var editor = BoardEditor()
        let added = editor.addView("Top", background: path, part: BoardPartRef(), size: size,
                                   visible: CGSize(width: 1000, height: 700))
        let view = try #require(added)
        #expect(view.showsPart && view.sketch?.mode == .annotate && !view.isEmptyView,
                "kept even before a mark is made: the picture says something")
        let renamed = editor.setViewTitle("Front")
        #expect(!renamed, "a picture from the top is not renamed the front")
        editor.setTool(.pen)
        let at = editor.viewport.toScreen(view.centre)
        BoardDrawingTests.stroke(&editor, from: at, to: CGPoint(x: at.x + 60, y: at.y + 30))
        #expect(editor.board.item(view.id)?.sketch?.elements.count == 1, "every drawing tool works on it")
        #expect(CanvasRender.colour(for: editor.board.item(view.id)!.sketch!.mode) == CanvasRender.mark)

        let other = BoardItem.view("Side", at: .zero, background: path,
                                   part: BoardPartRef(design: "Bracket", body: nil))
        #expect(other.heading == "Side · Bracket" && view.heading == "Top")
        var board = editor.board
        board.add(BoardItem.view("Front", at: CGPoint(x: 0, y: 900), background: path,
                                 part: BoardPartRef(design: nil, body: "Lid")))
        board.add(other)
        let wire = try BoardSendTests.sent(board)
        let items = try #require(wire["items"] as? [[String: Any]])
        #expect(items.allSatisfy { $0["sketch"] == nil }, "no picture's path leaves the Mac")
        #expect(items[0]["source"] as? String == "session" && items[2]["caption"] as? String == "Bracket")
        let digest = try #require(try BoardSendTests.python(wire)["digest"] as? String)
        #expect(digest.contains("\"Top\" view of this design's part as built: a picture of the real part"), "\(digest)")
        #expect(digest.contains("only the body \"Lid\""), "\(digest)")
        #expect(digest.contains("\"Side\" view of \"Bracket\", another design in this project"), "\(digest)")
        #expect(!digest.contains("sketch the user drew"), "none of them is told as a sketch")
        #expect(!digest.contains(BoardPhotos.folder.path))
    }

    @Test func thePartsOnOfferAreThisDesignsThenItsProjects() throws {
        let mesh = try PartTests.fixture()
        let model = AppModel(live: false)
        let project = Project(name: "Kitchen", path: "/tmp")
        func design(_ name: String, mesh: String?, in project: Project?, imported: Bool = false) -> Design {
            var d = Design(name: name)
            d.projectID = project?.id
            d.imported = imported
            if let mesh { d.items = [Item(kind: .render, mesh: mesh)] }
            return d
        }
        let mine = design("Mug", mesh: mesh, in: project)
        let coaster = design("Coaster", mesh: mesh, in: project)
        model.projects = [project]
        model.designs = [mine, coaster, design("Sketch only", mesh: nil, in: project),
                         design("Gone", mesh: "/no/such.mesh.json", in: project),
                         design("Elsewhere", mesh: mesh, in: nil),
                         design("Old run", mesh: mesh, in: project, imported: true)]
        model.selection = mine.id
        let offered = model.partSources(for: BoardTarget(project: project.id))
        #expect(offered.map(\.name) == ["Mug", "Coaster"] && offered.map(\.current) == [true, false])
        model.selection = nil
        model.draftProject = project.id
        #expect(model.partSources(for: BoardTarget(project: project.id)).map(\.name).sorted() == ["Coaster", "Mug"],
                "a new design's board offers its project's parts")
    }

    @Test func theWindowShowsAViewOfThePartWithAnArrowOnIt() throws {
        let bodies = try PartTests.bodies()
        let (path, size, _) = try #require(BoardParts.importPicture(bodies, from: .isometric))
        var board = Board()
        let view = board.addView("Isometric", at: CGPoint(x: 360, y: 40), size: size, background: path,
                                 part: BoardPartRef())!
        board.sketch(view.id) { $0.add(CanvasElement(kind: .ellipse, points: [CanvasPoint(150, 120), CanvasPoint(230, 190)])) }
        let note = board.addNote("Make the handle thicker", at: CGPoint(x: 0, y: 80))!
        board.connect(note.id, view.id, toAt: CGPoint(x: 0.8, y: 0.45))
        var editor = BoardEditor(board: board)
        editor.selectAll()
        _ = try #require(BoardWindowRenderTests.render(editor, as: "board-part-view"))
        if let dir = ProcessInfo.processInfo.environment["ATHENA_BOARD_PNG"], let png = BoardRender.png(board) {
            try png.write(to: URL(fileURLWithPath: dir).appendingPathComponent("board-part-export.png"))
        }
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

    @Test func aDoubleClickOnAViewDoesNotTakeUpThePenOrMakeAViewWhereYouClick() {
        var (editor, view) = Self.editor()
        BoardEditorTests.click(&editor, 300, 250, count: 2)
        #expect(editor.tool == .select, "the cursor stays the cursor")
        BoardEditorTests.click(&editor, 300, 250)
        #expect(editor.board.items.count == 1 && editor.board.item(view.id)?.sketch?.isBlank == true,
                "and a click in it draws nothing, makes no other view")
    }

    @Test func everyDrawingToolPutsItselfDownOnceItHasDrawn() {
        for tool in BoardTool.allCases where tool.draws && tool != .eraser && tool != .text {
            var (editor, view) = Self.editor()
            editor.setTool(tool)
            editor.press(at: CGPoint(x: 150, y: 150))
            #expect(editor.tool == tool, "\(tool): in hand while drawing")
            editor.drag(to: CGPoint(x: 200, y: 190))
            editor.drag(to: CGPoint(x: 250, y: 240))
            editor.release()
            #expect(editor.tool == .select, "\(tool): the cursor once it has drawn")
            #expect(editor.board.item(view.id)?.sketch?.elements.count == 1, "\(tool) drew")
        }
        var (editor, view) = Self.editor()
        editor.setTool(.line)
        Self.stroke(&editor, from: CGPoint(x: 150, y: 150), to: CGPoint(x: 350, y: 150))
        editor.setTool(.eraser)
        Self.stroke(&editor, from: CGPoint(x: 150, y: 300), to: CGPoint(x: 160, y: 310))
        #expect(editor.tool == .eraser, "an eraser that touched nothing stays in hand")
        Self.stroke(&editor, from: CGPoint(x: 250, y: 120), to: CGPoint(x: 250, y: 180))
        #expect(editor.board.item(view.id)?.sketch?.isBlank == true && editor.tool == .select)
        editor.setTool(.line)
        BoardEditorTests.click(&editor, 150, 150)
        #expect(editor.tool == .line, "a click that drew nothing (a line with no length) does not use it up")
    }

    @Test func returnOnASelectedNoteTypesInIt() {
        var (editor, a, _) = BoardEditorTests.editor()
        #expect(BoardKey.from(keyCode: 36, characters: "\r", modifiers: []) == .enter)
        #expect(BoardKey.from(keyCode: 76, characters: "\u{3}", modifiers: []) == .enter, "the keypad's Enter too")
        let none = editor.editSelectedNote()
        #expect(!none, "nothing selected, nothing to type in")
        BoardEditorTests.select(&editor, 150, 140)
        let typing = editor.editSelectedNote()
        #expect(typing && editor.editingNote == a.id && editor.editText == "Lid snaps on")
        var (views, view) = Self.editor()
        BoardEditorTests.click(&views, view.centre.x, view.centre.y)
        let onAView = views.editSelectedNote()
        #expect(!onAView && views.editing == nil, "a view is not typed in")
    }

    @Test func theNoteToolPlacesOneNoteAndGoesBackToSelect() {
        var editor = BoardEditor()
        editor.setTool(.note)
        BoardEditorTests.click(&editor, 50, 60)
        #expect(editor.board.items.count == 1 && editor.editingNote != nil && editor.tool == .select)
    }

    @Test func aLineCanBeMadeToPointOneWayOrNeither() throws {
        var (editor, a, b) = BoardEditorTests.editor()
        BoardEditorTests.join(&editor, a, b)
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
        #expect(BoardTool.allCases.filter(\.draws).map(\.rawValue) == CanvasTool.allCases.map(\.rawValue),
                "every canvas tool is on the board, text box and dimension included")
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
        model.projects = []     // the new-design screen falls back to the first project, so none is left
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
        #expect(BoardTool.allCases.first { $0.key == "t" } == .text && BoardTool.allCases.first { $0.key == "d" } == .dimension)
    }
}

// MARK: - The board and the message

@MainActor
struct BoardSendTests {
    /// A chat in a project; with *board*, the project's board 1, attached.
    static func modelWithDesign(board: Board? = nil) -> (AppModel, Int) {
        let model = AppModel(live: false)
        let project = Project(name: "Cases", path: NSTemporaryDirectory())
        model.projects = [project]
        var design = Design(name: "Case")
        design.projectID = project.id
        model.designs = [design]
        model.selection = design.id
        if let board { attach(board, in: model, 0) }
        return (model, 0)
    }

    static func target(_ model: AppModel, _ i: Int) -> BoardTarget {
        BoardTarget(project: model.designs[i].projectID!)
    }

    /// Put *board* on the chat's attached board (a new one when it has none).
    static func attach(_ board: Board, in model: AppModel, _ i: Int) {
        let target = target(model, i)
        let n = model.designs[i].boardNumber ?? model.newBoard(for: target)!
        model.designs[i].boardNumber = n
        model.store(board, number: n, for: target)
    }

    static func attached(_ model: AppModel, _ i: Int) -> Board? {
        model.attachedBoard(of: .design(model.designs[i].id))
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
        #expect(Self.attached(model, i) != nil, "a board stays, like a sketch: it is still what the user wants")
    }

    @Test func anAnnotationWinsThePictureAndIsSpentButTheBoardKeepsItsWordsAndItself() throws {
        let (model, i) = Self.modelWithDesign(board: Self.board())
        model.designs[i].canvases = [CanvasModelTests.drawn(.annotate, background: nil)]
        let reference = try #require(model.reference(forDesignAt: i))
        #expect(reference.kind == "annotation")
        #expect(model.designs[i].canvases == nil, "spent by being sent")
        let command = model.inputCommand(text: "move it here", history: [], demo: false,
                                         session: UUID(), reference: reference,
                                         board: Self.attached(model, i))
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
        #expect(model.designs[i].canvases == nil && Self.attached(model, i)?.items.count == 3,
                "the sketch went onto the board beside the notes, not lost under it")
        model.removeBoard()
        model.designs[i].attachment = "/tmp/photo.png"
        #expect(model.reference(forDesignAt: i)?.kind == "photo")
        model.designs[i].attachment = nil
        #expect(model.reference(forDesignAt: i) == nil)
    }

    @Test func aBlankBoardSendsNothing() {
        let (model, i) = Self.modelWithDesign(board: Board())
        #expect(model.reference(forDesignAt: i) == nil)
        let command = model.inputCommand(text: "hi", history: [], demo: false, session: UUID(),
                                         reference: nil, board: Board())
        #expect(command["board"] == nil)
    }

    // MARK: one reference at a time

    @Test func aPhotoAndTheBoardAreNeverBothAttached() {
        let (model, i) = Self.modelWithDesign()
        model.designs[i].attachment = "/tmp/photo.png"
        model.openBoard()
        #expect(model.boardRequest == nil && model.composerNotice?.contains("reference photo") == true)

        model.designs[i].attachment = nil
        Self.attach(Self.board(), in: model, i)
        model.setAttachment("/tmp/photo.png")
        #expect(model.designs[i].attachment == nil && model.composerNotice?.contains("Remove the board") == true)
    }

    // MARK: the window, and what it keeps

    @Test func theBoardButtonAsksForTheWindowAndAddsNothing() {
        let (model, i) = Self.modelWithDesign()
        model.openBoard()
        #expect(model.boardRequest?.target == Self.target(model, i))
        #expect(Self.attached(model, i)?.isBlank == true, "opening it puts nothing on it")
        let draft = AppModel(live: false)
        draft.addProject(URL(fileURLWithPath: NSTemporaryDirectory()))
        draft.openBoard()
        #expect(draft.boardRequest?.target == draft.currentBoardTarget && draft.boardRequest != nil,
                "the new-design screen has a board too")
    }

    @Test func sketchesDrawnBeforeTheBoardBecomeViewsOnIt() throws {
        let (model, i) = Self.modelWithDesign(board: Self.board())
        let top = CanvasModelTests.drawn(title: "Top")
        let marks = CanvasModelTests.drawn(.annotate)
        model.designs[i].canvases = [top, marks]
        model.openBoard()
        let board = try #require(Self.attached(model, i))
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
        #expect(other.designs[j].canvases == nil && Self.attached(other, j)?.items.first?.viewTitle == "Side")
    }

    @Test func aBoardWithNothingOnItIsKeptAsNothing() {
        let (model, i) = Self.modelWithDesign()
        let target = Self.target(model, i)
        model.openBoard()
        let n = try! #require(model.designs[i].boardNumber)
        var board = Board()
        board.addView("Top", at: .zero)
        model.store(board, number: n, for: target)
        #expect(Self.attached(model, i)?.isBlank == true, "a view nobody drew in says nothing")
        board.addNote("Pi 5 inside", at: CGPoint(x: 600, y: 0))
        model.store(board, number: n, for: target)
        #expect(Self.attached(model, i)?.items.map(\.kind) == [.note], "the note is kept, the empty view is not")
        model.store(Board(), number: n, for: target)
        model.pruneBlankBoards(for: target)
        #expect(Self.attached(model, i) == nil && model.boards(in: target).isEmpty)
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
        Self.attach(Self.board(), in: model, i)
        #expect(Self.attached(model, i)?.items.count == 2 && model.currentBoard?.items.count == 2)
        model.removeBoard()
        #expect(Self.attached(model, i) == nil && model.currentBoard == nil)
        #expect(model.boards(in: Self.target(model, i)).first?.items.count == 2, "the board stays in the project")
    }

    @Test func aBoardMadeBeforeTheFirstMessageBelongsToTheDesignItStarts() {
        let model = AppModel(live: false)
        model.addProject(URL(fileURLWithPath: NSTemporaryDirectory()))   // every design is in a project
        model.newDesign()
        model.openBoard()
        let target = try! #require(model.currentBoardTarget)
        model.store(Self.board(), number: model.draftBoardNumber!, for: target)
        #expect(model.currentBoard?.items.count == 2)
        model.send("A case for a Raspberry Pi 5")
        let design = try! #require(model.designs.first)
        #expect(model.attachedBoard(of: .design(design.id))?.items.count == 2)
        #expect(model.draftBoardNumber == nil, "the next new design starts with no board attached")
        let bubble = design.items.first { $0.kind == .user }
        #expect(bubble?.image?.hasSuffix(".png") == true, "the message shows the picture that was sent")
    }

    @Test func theBoardIsSavedWithTheProject() throws {
        let (model, i) = Self.modelWithDesign(board: Self.board())
        let data = try JSONEncoder().encode(model.projects[0])
        let back = try JSONDecoder().decode(Project.self, from: data)
        #expect(back.boards?.first?.items.map(\.text) == Self.attached(model, i)?.items.map(\.text))
        let chat = try JSONDecoder().decode(Design.self, from: JSONEncoder().encode(model.designs[i]))
        #expect(chat.boardNumber == model.designs[i].boardNumber)
    }

    // MARK: the wire, against the real board.py

    /// The JSON the app sends, as the dictionary the command carries.
    static func sent(_ board: Board) throws -> [String: Any] {
        let model = AppModel(live: false)
        let command = model.inputCommand(text: "x", history: [], demo: false, session: UUID(),
                                         reference: nil, board: board)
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
        let project = Project(name: "Raspberry Pi 5 case", path: NSTemporaryDirectory())
        model.projects = [project]
        var design = Design(name: "Raspberry Pi 5 case")
        design.projectID = project.id
        model.designs = [design]
        model.selection = design.id
        var target = BoardTarget(project: project.id)
        // Three tabs, the middle one on screen, as a project grows them.
        let number = model.newBoard(for: target)
        model.renameBoard(model.newBoard(for: target)!, to: "Ports and cut-outs", for: target)
        model.newBoard(for: target)
        if let number { model.switchBoard(to: number, for: target) }
        model.moveTab(number ?? 1, to: 1, for: target)
        let window = NSWindow(contentRect: NSRect(origin: .zero, size: size),
                              styleMask: [.titled, .closable, .resizable, .fullSizeContentView],
                              backing: .buffered, defer: false)
        window.appearance = NSAppearance(named: dark ? .darkAqua : .aqua)
        // As `.hiddenTitleBar` makes the board's window: the tab strip is its top.
        window.titlebarAppearsTransparent = true
        window.titleVisibility = .hidden
        let root = NavigationStack {
            BoardWindow(target: Binding(get: { target }, set: { target = $0 }), editor: editor ?? BoardEditor(),
                        number: number)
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
