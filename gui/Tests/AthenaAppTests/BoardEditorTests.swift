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
        editor.setMode(.connect)
        Self.click(&editor, 150, 140)
        #expect(editor.connectFrom == a.id && editor.board.links.isEmpty)
        let before = Self.steps(editor.board)
        Self.click(&editor, 550, 140)
        let link = try #require(editor.board.links.first)
        #expect(link.from == a.id && link.to == b.id && link.arrow, "an arrow, from the first click to the second")
        #expect(editor.connectFrom == nil && editor.selection == .link(link.id))
        #expect(editor.mode == .connect, "stays in connect mode for the next line")
        #expect(Self.steps(editor.board) == before + 1)
        editor.undo()
        #expect(editor.board.links.isEmpty && editor.selection == nil)
    }

    @Test func connectModeRefusesWhatTheBoardRefusesAndLetsGoOfAHalfMadeLine() {
        var (editor, a, _) = Self.editor()
        editor.setMode(.connect)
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
        editor.setMode(.connect)
        editor.press(at: CGPoint(x: 150, y: 140))
        editor.drag(to: CGPoint(x: 400, y: 400))
        editor.release()
        #expect(editor.board.item(a.id)?.x == 100)
    }

    @Test func escapeUnwindsOneThingAtATime() {
        var (editor, _, _) = Self.editor()
        editor.setMode(.connect)
        Self.click(&editor, 150, 140)
        editor.escape()
        #expect(editor.connectFrom == nil && editor.mode == .connect, "first the half-made line")
        editor.escape()
        #expect(editor.mode == .select, "then connect mode")
        Self.click(&editor, 150, 140)
        #expect(editor.selection != nil)
        editor.escape()
        #expect(editor.selection == nil, "then the selection")
    }

    @Test func aLineIsPickedNearItAndNotByAnItemOnTopOfIt() throws {
        var (editor, _, _) = Self.editor()
        editor.setMode(.connect)
        Self.click(&editor, 150, 140)
        Self.click(&editor, 550, 140)
        editor.setMode(.select)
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
        let id = try! #require(editor.editing)
        let note = try! #require(editor.board.item(id))
        #expect(note.kind == .note && note.frame.midX == 400 && note.frame.midY == 500, "centred on the click")
        #expect(editor.selection == .item(id))
        editor.editText = "Pi 5 inside"
        editor.commitEditing()
        #expect(editor.editing == nil && editor.board.item(id)?.text == "Pi 5 inside")
    }

    @Test func aNoteNeverTypedInIsTakenBackAndLeavesNoHistory() {
        var (editor, _, _) = Self.editor()
        let steps = Self.steps(editor.board)
        Self.click(&editor, 400, 500, count: 2)
        #expect(editor.board.items.count == 3)
        Self.click(&editor, 700, 700)                          // click away without typing
        #expect(editor.editing == nil && editor.board.items.count == 2, "blank note dropped")
        #expect(Self.steps(editor.board) == steps, "its add was undone, not stacked under a delete")
        #expect(editor.selection == nil)
    }

    @Test func doubleClickingANoteEditsItAndOneEditIsOneStep() {
        var (editor, a, _) = Self.editor()
        Self.click(&editor, 150, 140, count: 2)
        #expect(editor.editing == a.id && editor.editText == "Lid snaps on")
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
        #expect(editor.editing == nil && editor.board.item(a.id)?.text == "Lid snaps on")
        var fresh = BoardEditor()
        fresh.addNote(at: .zero)
        fresh.editText = "typed"
        fresh.escape()
        #expect(fresh.board.isBlank && !fresh.board.canUndo, "a new note escaped from is not kept")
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
        #expect(extra == nil && editor.editing == nil && centred == nil)
    }

    // MARK: delete, undo, colour

    @Test func deletingANoteTakesItsLinesAndUndoBringsBothBack() {
        var (editor, a, b) = Self.editor()
        editor.setMode(.connect)
        Self.click(&editor, 150, 140)
        Self.click(&editor, 550, 140)
        editor.setMode(.select)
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
        editor.setMode(.connect)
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
        #expect(editor.board.item(a.id)?.text == "Lid snaps on" && editor.editing == nil)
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

    @Test func fittingShowsEveryNoteAndABlankBoardStartsAtItsOrigin() {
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
        #expect(blank.viewport == BoardViewport())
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

    @Test func aBoardBeatsASketchSheetAndASketchBeatsAPhoto() throws {
        let (model, i) = Self.modelWithDesign(board: Self.board())
        model.designs[i].canvases = [CanvasModelTests.drawn()]
        #expect(model.reference(forDesignAt: i)?.kind == "board")
        model.designs[i].board = nil
        #expect(model.reference(forDesignAt: i)?.kind == "sketch")
        model.designs[i].canvases = nil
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

    @Test func theBoardAndAPhotoOrASketchAreNotOpenedTogether() {
        let (model, i) = Self.modelWithDesign()
        model.designs[i].attachment = "/tmp/photo.png"
        model.openBoard()
        #expect(model.boardEditing == nil && model.composerNotice?.contains("reference photo") == true)

        model.designs[i].attachment = nil
        model.designs[i].canvases = [CanvasModelTests.drawn()]
        model.openBoard()
        #expect(model.boardEditing == nil && model.composerNotice?.contains("sketch") == true)

        model.designs[i].canvases = nil
        model.designs[i].board = Self.board()
        model.setAttachment("/tmp/photo.png")
        #expect(model.designs[i].attachment == nil && model.composerNotice?.contains("board") == true)
        model.openCanvas()
        #expect(model.canvasEditing == nil, "a sketch cannot be added beside a board yet")
    }

    // MARK: opening, closing, the draft

    @Test func openingAndClosingTheBoardChangesNothing() {
        let (model, i) = Self.modelWithDesign()
        model.openBoard()
        #expect(model.boardEditing?.board.isBlank == true)
        model.finishBoardEditing(Board())                       // Done on a blank board
        #expect(model.designs[i].board == nil && model.boardEditing == nil)
        model.openBoard()
        model.boardEditing = nil                                // Cancel
        #expect(model.designs[i].board == nil)
    }

    @Test func doneKeepsTheBoardAndReopeningShowsIt() {
        let (model, i) = Self.modelWithDesign()
        model.openBoard()
        model.finishBoardEditing(Self.board())
        #expect(model.designs[i].board?.items.count == 2 && model.currentBoard?.items.count == 2)
        model.openBoard()
        #expect(model.boardEditing?.board.items.count == 2)
        model.removeBoard()
        #expect(model.designs[i].board == nil && model.currentBoard == nil)
    }

    @Test func aBoardMadeBeforeTheFirstMessageBelongsToTheDesignItStarts() {
        let model = AppModel(live: false)
        model.newDesign()
        model.openBoard()
        model.finishBoardEditing(Self.board())
        #expect(model.draftBoard?.items.count == 2 && model.currentBoard != nil)
        model.send("A case for a Raspberry Pi 5")
        #expect(model.designs.first?.board?.items.count == 2)
        #expect(model.draftBoard == nil, "the next new design starts with a clean board")
        let bubble = model.designs.first?.items.first { $0.kind == .user }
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

// MARK: - The sheet itself

/// The whole sheet, drawn by SwiftUI into a window that is never shown, so the
/// toolbar, the footer and the board are looked at together. Writes the pictures
/// to the folder in `ATHENA_BOARD_PNG` when that is set (that is how they are
/// looked at by eye); either way it checks they are not blank, which a view that
/// failed to draw would be.
@MainActor
struct BoardSheetRenderTests {
    static func board() -> (Board, [BoardItem]) {
        var board = Board()
        let lid = board.addNote("Lid snaps on, no screws showing", at: CGPoint(x: 80, y: 60))!
        let usb = board.addNote("USB-C on the short side", at: CGPoint(x: 420, y: 40), colour: .blue)!
        let pi = board.addNote("Pi 5 inside, 85 x 56 mm", at: CGPoint(x: 80, y: 300), colour: .green)!
        let opening = board.addNote("The opening goes on the short side", at: CGPoint(x: 420, y: 280), colour: .pink)!
        board.connect(lid.id, usb.id)
        board.connect(pi.id, lid.id)
        return (board, [lid, usb, pi, opening])
    }

    static func render(_ editor: BoardEditor, as name: String) -> NSBitmapImageRep? {
        let host = NSHostingView(rootView: BoardEditorView(editor: editor) { _ in }
            .environment(AppModel(live: false)))
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 960, height: 680),
                              styleMask: [.titled], backing: .buffered, defer: false)
        window.contentView = host
        host.frame = NSRect(x: 0, y: 0, width: 960, height: 680)
        host.layoutSubtreeIfNeeded()
        RunLoop.current.run(until: Date().addingTimeInterval(0.5))   // .onAppear fits the view
        host.layoutSubtreeIfNeeded()
        guard let rep = host.bitmapImageRepForCachingDisplay(in: host.bounds) else { return nil }
        host.cacheDisplay(in: host.bounds, to: rep)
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

    @Test func theSheetDrawsItsToolbarFooterAndNotes() throws {
        let (board, _) = Self.board()
        let rep = try #require(Self.render(BoardEditor(board: board), as: "board-sheet"))
        #expect(Self.colours(in: rep) == ["yellow", "blue", "green", "pink"])
        // The picture the pipeline is sent, of the same board.
        let export = try #require(BoardRender.png(board))
        if let dir = ProcessInfo.processInfo.environment["ATHENA_BOARD_PNG"] {
            try export.write(to: URL(fileURLWithPath: dir).appendingPathComponent("board-export.png"))
            // What the app puts in `input.board`: the live probe sends this very file.
            let wire = try JSONSerialization.data(withJSONObject: BoardSendTests.sent(board), options: [.sortedKeys])
            try wire.write(to: URL(fileURLWithPath: dir).appendingPathComponent("board-wire.json"))
        }
    }

    @Test func theSheetMidwayThroughConnectingAndTyping() throws {
        let (board, notes) = Self.board()
        var connecting = BoardEditor(board: board)
        connecting.setMode(.connect)
        connecting.press(at: CGPoint(x: notes[3].centre.x, y: notes[3].centre.y))   // note 4, half joined
        connecting.release()
        let a = try #require(Self.render(connecting, as: "board-sheet-connecting"))
        #expect(Self.colours(in: a).count == 4)

        var typing = BoardEditor(board: board)
        typing.beginEditing(notes[1].id)
        typing.editText = "USB-C on the short side, facing the cable run"
        let b = try #require(Self.render(typing, as: "board-sheet-typing"))
        #expect(Self.colours(in: b).contains("blue"))

        var selected = BoardEditor(board: board)
        selected.press(at: notes[0].centre)
        selected.release()
        let c = try #require(Self.render(selected, as: "board-sheet-selected"))
        #expect(Self.colours(in: c).count == 4)
    }
}
