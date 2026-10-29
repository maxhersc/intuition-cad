import AppKit
import Foundation
import Testing
@testable import AthenaApp

/// A selected note is a note being typed in: letters are its words, never the
/// tools' keys, and an empty note looks one way.
@MainActor
struct BoardTypingTests {
    /// Notes A "Lid snaps on" at (100,100), B "USB-C on the short side" at (500,100).
    static func editor() -> (editor: BoardEditor, a: BoardItem, b: BoardItem) {
        BoardEditorTests.editor()
    }

    static func source(_ name: String) throws -> String {
        try String(contentsOf: URL(fileURLWithPath: #filePath).deletingLastPathComponent()
            .deletingLastPathComponent().deletingLastPathComponent()
            .appendingPathComponent("Sources/AthenaApp/\(name)"), encoding: .utf8)
    }

    /// A selection box dragged on the background, the button still down.
    static func box(_ editor: inout BoardEditor, from a: CGPoint, to b: CGPoint) {
        editor.press(at: a)
        editor.drag(to: CGPoint(x: (a.x + b.x) / 2, y: (a.y + b.y) / 2))
        editor.drag(to: b)
    }

    // MARK: selecting a note types in it

    @Test func aNoteSelectedAnyWayIsTypedIn() {
        // A click.
        var (editor, a, b) = Self.editor()
        BoardEditorTests.click(&editor, 150, 140)
        #expect(editor.editingNote == a.id)

        // A selection box that takes only it.
        (editor, a, b) = Self.editor()
        Self.box(&editor, from: CGPoint(x: 20, y: 20), to: CGPoint(x: 400, y: 150))
        #expect(editor.editing == nil, "not while the box is being dragged")
        editor.release()
        #expect(editor.editingNote == a.id)

        // A box that takes both: nobody types in two.
        (editor, a, b) = Self.editor()
        Self.box(&editor, from: CGPoint(x: 20, y: 20), to: CGPoint(x: 800, y: 150))
        editor.release()
        #expect(editor.editing == nil && editor.selectedIDs == [a.id, b.id])

        // A drag of the note, once let go.
        (editor, a, b) = Self.editor()
        editor.press(at: CGPoint(x: 150, y: 140))
        editor.drag(to: CGPoint(x: 200, y: 160))
        editor.drag(to: CGPoint(x: 250, y: 180))
        #expect(editor.editing == nil)
        editor.release()
        #expect(editor.editingNote == a.id)

        // A paste or a copy beside it.
        (editor, a, b) = Self.editor()
        BoardEditorTests.select(&editor, 150, 140)
        let clip = editor.copySelection()
        let pasted = editor.paste(clip!)
        #expect(pasted && editor.editingNote == editor.selectedItem?.id && editor.editingNote != a.id)
        editor.commitEditing()
        let duplicated = editor.duplicate()
        #expect(duplicated && editor.editingNote == editor.selectedItem?.id)
    }

    @Test func aNoteIsNotTypedInWhileAToolOrAConnectionIsUsingTheClick() {
        var (editor, a, _) = Self.editor()
        editor.setTool(.connect)
        BoardEditorTests.click(&editor, 150, 140)
        #expect(editor.editing == nil && editor.connectFrom == a.id, "the first end of a line is not a note to type in")
    }

    // MARK: keys are its words

    @Test func lettersDigitsAndSpacesOnASelectedNoteAreItsWordsAndPickNoTool() throws {
        var (editor, a, _) = Self.editor()
        BoardEditorTests.select(&editor, 150, 140)                       // selected, the caret not in it
        #expect(editor.editing == nil && editor.typingNote?.id == a.id)
        for key in ["R", "e", "c", "t", " ", "3", "-", "é"] {
            let typed = editor.type(key)
            #expect(typed)
        }
        #expect(editor.editText == "Lid snaps onRect 3-é", "case, digits and punctuation kept: \(editor.editText)")
        #expect(editor.tool == .select, "r, e, c and t did not pick the rectangle, ellipse, connect or text tool")
        editor.commitEditing()
        #expect(editor.board.item(a.id)?.text == "Lid snaps onRect 3-é")
    }

    @Test func nothingIsTypedWithNoNoteOrSeveralSelected() {
        var (editor, _, _) = Self.editor()
        let none = editor.type("x")
        #expect(!none && editor.typingNote == nil)
        editor.selectAll()
        let several = editor.type("x")
        let back = editor.backspace()
        #expect(!several && !back && editor.typingNote == nil)
        var (views, view) = BoardDrawingTests.editor()
        BoardEditorTests.click(&views, view.centre.x, view.centre.y)
        let onAView = views.type("x")
        #expect(!onAView, "a view is not typed in")
    }

    @Test func backspaceTakesTheLastCharacterAndOnAnEmptyNoteTheNote() {
        var (editor, a, _) = Self.editor()
        BoardEditorTests.select(&editor, 150, 140)
        let one = editor.backspace()
        #expect(one && editor.editText == "Lid snaps o" && editor.board.item(a.id) != nil)
        editor.editText = ""
        let two = editor.backspace()
        #expect(two && editor.board.item(a.id) == nil && editor.editing == nil && editor.selection == nil,
                "backspace on an empty note takes the note")
        editor.undo()
        #expect(editor.board.item(a.id)?.text == "Lid snaps on", "and is one undo step")
    }

    @Test func escapeLeavesTheNoteSoTheToolKeysWorkAgain() {
        var (editor, a, _) = Self.editor()
        BoardEditorTests.click(&editor, 150, 140)
        editor.editText = "Lid snaps on tight"
        editor.escape()
        #expect(editor.typingNote == nil && editor.board.item(a.id)?.text == "Lid snaps on tight")
        let typed = editor.type("r")
        #expect(!typed, "nothing selected: r is the rectangle's key again")
    }

    @Test func theKeysThatTypeAreTheOnesThatAreText() {
        #expect(BoardKey.printable("r", modifiers: []) == "r")
        #expect(BoardKey.printable("R", modifiers: .shift) == "R")
        #expect(BoardKey.printable("7", modifiers: []) == "7")
        #expect(BoardKey.printable("é", modifiers: .option) == "é")
        #expect(BoardKey.printable("c", modifiers: .command) == nil, "a menu's")
        #expect(BoardKey.printable("c", modifiers: .control) == nil)
        #expect(BoardKey.printable("\r", modifiers: []) == nil && BoardKey.printable("\u{1B}", modifiers: []) == nil)
        #expect(BoardKey.printable("\u{7F}", modifiers: []) == nil, "delete")
        #expect(BoardKey.printable("\u{F700}", modifiers: []) == nil, "an arrow key")
        #expect(BoardKey.printable(nil, modifiers: []) == nil && BoardKey.printable("", modifiers: []) == nil)
    }

    @Test func theBoardsKeyHandlerGivesTextToTheNoteBeforeTheToolsAndTheHand() throws {
        let board = try Self.source("BoardView.swift")
        #expect(board.contains("onType: { editor.type($0) }"))
        let typed = try #require(board.range(of: "if let typed, onType?(typed) == true { return true }"))
        let tool = try #require(board.range(of: "return onKey?(key) ?? false"))
        #expect(typed.lowerBound < tool.lowerBound, "text first, then the tools' keys")
        #expect(board.contains("if onType?(\" \") == true { return true }"), "a space is a space, not the hand")
        #expect(board.contains("case .delete: return editor.backspace() || editor.deleteSelection()"))
    }

    // MARK: one look for an empty note

    @Test func anEmptyNoteSaysTheSameWhetherOrNotItIsBeingTypedIn() throws {
        let board = try Self.source("BoardView.swift")
        #expect(!board.contains("Empty note\"") && !board.contains("TextField(\"Type a note\""),
                "the field has no prompt of its own, and there is no second wording")
        #expect(board.contains("TextField(\"\", text: Binding(get: { editor.editText }"))
        #expect(board.contains("static let notePlaceholder = \"Type a note\""))

        // Painted: not typed in, and typed in with nothing yet, are the same words in
        // the same place; the first letter takes them away.
        var board0 = Board()
        let note = board0.addNote("", at: CGPoint(x: 100, y: 100))!
        let resting = BoardEditor(board: board0)
        var typing = BoardEditor(board: board0)
        typing.beginEditing(note.id)
        var typed = typing
        typed.editText = "x"
        let words = CGRect(x: 100 + 14, y: 100 + 12, width: 110, height: 24)
        let a = Self.pixels(resting, in: words), b = Self.pixels(typing, in: words), c = Self.pixels(typed, in: words)
        #expect(a == b, "one look")
        #expect(a != c, "and the first letter replaces it (the field draws the letter)")
        let blank = Self.pixels(BoardEditor(board: Board()), in: words)
        #expect(a != blank, "and it really is drawn")
    }

    /// The board painted at 1:1, top-left origin, as the bytes of *region*.
    static func pixels(_ editor: BoardEditor, in region: CGRect) -> [UInt8] {
        let size = CGSize(width: 600, height: 400)
        let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: Int(size.width), pixelsHigh: Int(size.height),
                                   bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
                                   colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
        let context = NSGraphicsContext(bitmapImageRep: rep)!
        let before = NSGraphicsContext.current
        NSGraphicsContext.current = context
        let cg = context.cgContext
        cg.translateBy(x: 0, y: size.height)                  // y down, as the board's canvas
        cg.scaleBy(x: 1, y: -1)
        BoardSurface.paint(editor, size: size, in: cg)
        NSGraphicsContext.current = before
        var out: [UInt8] = []
        for y in Int(region.minY)..<Int(region.maxY) {
            for x in Int(region.minX)..<Int(region.maxX) {
                guard let c = rep.colorAt(x: x, y: y)?.usingColorSpace(.sRGB) else { continue }
                out += [UInt8(c.redComponent * 255), UInt8(c.greenComponent * 255), UInt8(c.blueComponent * 255)]
            }
        }
        return out
    }
}
