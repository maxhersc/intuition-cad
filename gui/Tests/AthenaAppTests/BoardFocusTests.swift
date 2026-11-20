import AppKit
import Foundation
import Testing
@testable import AthenaApp

/// Double-clicking a view opens it to fill the window: only it is shown and
/// touched, the drawing tools draw in it, and Escape (or the X) puts it back.
@MainActor
struct BoardFocusTests {
    static let window = CGSize(width: 1180, height: 780)

    /// A view "Front" at (100, 100), 400 x 300, another "Top" beside it at
    /// (600, 100) and a note at (1100, 100), the board fitted to a window with
    /// the controls' insets.
    static func editor() -> (editor: BoardEditor, view: BoardItem, note: BoardItem, top: BoardItem) {
        var board = Board()
        let view = board.addView("Front", at: CGPoint(x: 100, y: 100))!
        let top = board.addView("Top", at: CGPoint(x: 600, y: 100))!
        let note = board.addNote("Lid snaps on", at: CGPoint(x: 1100, y: 100))!
        var editor = BoardEditor(board: board)
        editor.insets = BoardWindow.controlInsets
        editor.fit(in: window)
        return (editor, view, note, top)
    }

    static func screen(_ editor: BoardEditor, _ point: CGPoint) -> CGPoint { editor.viewport.toScreen(point) }

    static func open(_ editor: inout BoardEditor, _ view: BoardItem) {
        // Nothing opens a view by a double-click any more; the editor still can.
        editor.focus(view.id)
    }

    @Test func aDoubleClickOnAViewDoesNotOpenItButAnOpenedViewFillsTheWindow() {
        var (editor, view, _, _) = Self.editor()
        let at = Self.screen(editor, view.centre)
        BoardEditorTests.click(&editor, at.x, at.y, count: 2)
        #expect(editor.focused == nil && editor.editing == nil, "a double-click on a view does nothing more than pick it")
        #expect(editor.selection == .item(view.id))
        let before = editor.viewport
        Self.open(&editor, view)
        #expect(editor.focused == view.id && editor.focusedView?.id == view.id)
        #expect(editor.tool == .select, "the cursor stays the cursor: no pen taken up")
        #expect(editor.board.items.count == 3, "and no view made where it was clicked")
        // The whole window (not the space the controls leave), as big as fits.
        let open = CGRect(origin: .zero, size: Self.window)
        let a = Self.screen(editor, view.frame.origin), b = Self.screen(editor, CGPoint(x: view.frame.maxX, y: view.frame.maxY))
        let box = CGRect(x: a.x, y: a.y, width: b.x - a.x, height: b.y - a.y)
        #expect(open.insetBy(dx: -0.5, dy: -0.5).contains(box), "inside the window: \(box) in \(open)")
        #expect(abs(box.width - open.width) < 1 || abs(box.height - open.height) < 1, "touching two edges of it: \(box)")
        #expect(editor.viewport.scale > before.scale * 1.5, "much larger than it was on the board")
        #expect(abs(box.midX - open.midX) < 1 && abs(box.midY - open.midY) < 1, "in the middle")
    }

    @Test func theXPutsTheBoardBackAsItWasWithTheViewSelected() {
        var (editor, view, _, _) = Self.editor()
        let before = editor.viewport
        Self.open(&editor, view)
        editor.unfocus()
        #expect(editor.focused == nil && editor.viewport == before && editor.selection == .item(view.id))
    }

    @Test func escapeUnwindsTheMarkThenTheViewThenTheBoardIsBack() {
        var (editor, view, _, _) = Self.editor()
        let before = editor.viewport
        Self.open(&editor, view)
        editor.setTool(.line)
        BoardDrawingTests.stroke(&editor, from: Self.screen(editor, CGPoint(x: 150, y: 150)),
                                 to: Self.screen(editor, CGPoint(x: 350, y: 150)))
        #expect(editor.tool == .select && editor.focused == view.id, "drawn, the tool is put down and the view stays open")
        let mark = Self.screen(editor, CGPoint(x: 250, y: 150))
        BoardEditorTests.click(&editor, mark.x, mark.y)
        #expect(editor.selectedElement != nil)
        editor.escape()
        #expect(editor.selection == nil && editor.focused == view.id, "first the mark")
        editor.escape()
        #expect(editor.focused == nil && editor.viewport == before, "then the view goes back")
    }

    @Test func theDrawingToolsDrawInTheOpenViewAndNeverMakeAnotherOrReachTheBoard() throws {
        var (editor, view, note, top) = Self.editor()
        Self.open(&editor, view)
        let steps = BoardEditorTests.steps(editor.board)
        for tool in [BoardTool.pen, .line, .rectangle, .ellipse, .arrow, .dimension] {
            editor.setTool(tool)
            #expect(editor.tool == tool)
            BoardDrawingTests.stroke(&editor, from: Self.screen(editor, CGPoint(x: 150, y: 150)),
                                     to: Self.screen(editor, CGPoint(x: 400, y: 260)))
        }
        let sketch = try #require(editor.board.item(view.id)?.sketch)
        #expect(sketch.elements.map(\.kind) == [.pen, .line, .rectangle, .ellipse, .arrow, .dimension], "\(sketch.elements.map(\.kind))")
        #expect(editor.board.items.count == 3 && editor.board.links.isEmpty)
        #expect(BoardEditorTests.steps(editor.board) == steps + 6, "one step each")

        // Where the other view is on the board there is only this view: it
        // draws in the open one, and in the paper beside the page it holds to the page.
        editor.setTool(.rectangle)
        BoardDrawingTests.stroke(&editor, from: Self.screen(editor, CGPoint(x: 700, y: 150)),
                                 to: Self.screen(editor, CGPoint(x: 800, y: 250)))
        #expect(editor.board.items.count == 3 && editor.board.item(note.id)?.frame == note.frame)
        #expect(editor.board.item(top.id)?.sketch?.isBlank == true, "the other view was not drawn in")
        #expect(editor.board.item(view.id)?.sketch?.elements.count == 7)
        editor.setTool(.line)
        BoardDrawingTests.stroke(&editor, from: CGPoint(x: 10, y: 400), to: CGPoint(x: 300, y: 400))
        let line = try #require(editor.board.item(view.id)?.sketch?.elements.last)
        #expect(line.kind == .line && line.points[0].x == 0, "pressed in the strip beside the page: held to its edge")
    }

    @Test func nothingElseOnTheBoardCanBeTouchedWhileAViewIsOpen() {
        var (editor, view, note, _) = Self.editor()
        Self.open(&editor, view)
        let items = editor.board.items
        // The note is not shown, so its place is nothing: no selection, move or typing.
        let at = Self.screen(editor, note.centre)
        BoardEditorTests.click(&editor, at.x, at.y)
        #expect(editor.selection == nil && editor.editing == nil && editor.board.items == items)
        BoardEditorTests.click(&editor, at.x, at.y, count: 2)
        #expect(editor.editing == nil && editor.board.items == items && editor.focused == view.id,
                "a double-click on the empty place makes no note")
        editor.setTool(.note)
        #expect(editor.tool == .select, "notes are the board's")
        #expect(editor.dotted(hover: Self.screen(editor, view.centre)).isEmpty, "and so are lines")
        editor.selectAll()
        #expect(editor.selection == nil)
        let added = editor.addNoteAtCentre(of: Self.window)
        let addedView = editor.addView("Top", visible: Self.window)
        let addedPhoto = editor.addPhoto("/none.png", size: CGSize(width: 100, height: 100), visible: Self.window)
        let pasted = editor.pasteText("hello", visible: Self.window)
        let addedAt = editor.addNote(at: CGPoint(x: 5, y: 5))
        #expect(added == nil && addedView == nil && addedPhoto == nil && pasted == nil && addedAt == nil
                && editor.board.items == items)
        // Delete, nudge and the clipboard have no item to act on.
        let deleted = editor.deleteSelection()
        let nudged = editor.nudge(5, 5)
        #expect(!deleted && !nudged && editor.board.items == items)
        let clip = editor.board.clip([note.id])
        let pastedClip = editor.paste(clip)
        #expect(!pastedClip && editor.board.items == items)
    }

    @Test func marksInTheOpenViewAreSelectedMovedAndEditedAsOnTheBoard() throws {
        var (editor, view, _, _) = Self.editor()
        Self.open(&editor, view)
        editor.setTool(.text)
        let at = Self.screen(editor, CGPoint(x: 200, y: 200))
        BoardEditorTests.click(&editor, at.x, at.y)
        editor.editText = "fillet 2 mm"
        editor.commitEditing()
        let text = try #require(editor.board.item(view.id)?.sketch?.elements.first)
        #expect(text.kind == .text && text.text == "fillet 2 mm")
        // Selected, then dragged: one step, in the view.
        let on = Self.screen(editor, CGPoint(x: text.points[0].x + 100 + 10, y: text.points[0].y + 100 + 8))
        BoardEditorTests.click(&editor, on.x, on.y)
        #expect(editor.selectedElement?.element.id == text.id)
        editor.press(at: on)
        editor.drag(to: CGPoint(x: on.x + 20, y: on.y + 10))
        editor.drag(to: CGPoint(x: on.x + 40, y: on.y + 20))
        editor.release()
        let moved = try #require(editor.board.item(view.id)?.sketch?.elements.first)
        #expect(moved.points[0] != text.points[0], "moved")
        BoardEditorTests.click(&editor, on.x + 40, on.y + 20, count: 2)
        #expect(editor.editingElement?.element.id == text.id, "a double-click edits it")
        editor.cancelEditing()
        let deleted = editor.deleteSelection()
        #expect(deleted && editor.board.item(view.id)?.sketch?.isBlank == true)
        #expect(editor.selection == nil && editor.focused == view.id, "no view selected under the open one")
    }

    @Test func undoingTheViewAwayWhileItIsOpenClosesIt() {
        var board = Board()
        let view = board.addView("Front", at: CGPoint(x: 100, y: 100))!
        var editor = BoardEditor(board: board)
        editor.insets = BoardWindow.controlInsets
        editor.fit(in: Self.window)
        let before = editor.viewport
        Self.open(&editor, view)
        editor.undo()
        #expect(editor.board.isBlank && editor.focused == nil && editor.viewport == before)
    }

    /// The colours of the notes in the board as painted into a bitmap.
    static func painted(_ editor: BoardEditor) -> Set<String> {
        let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: Int(window.width), pixelsHigh: Int(window.height),
                                   bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
                                   colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
        let context = NSGraphicsContext(bitmapImageRep: rep)!
        let before = NSGraphicsContext.current
        NSGraphicsContext.current = context
        BoardSurface.paint(editor, size: window, in: context.cgContext)
        NSGraphicsContext.current = before
        return BoardWindowRenderTests.colours(in: rep)
    }

    /// The colour at *point* (window points) of the board as painted.
    static func colour(_ editor: BoardEditor, at point: CGPoint, dark: Bool) -> NSColor {
        let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: Int(window.width), pixelsHigh: Int(window.height),
                                   bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
                                   colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
        let context = NSGraphicsContext(bitmapImageRep: rep)!
        let before = NSGraphicsContext.current
        NSGraphicsContext.current = context
        NSAppearance(named: dark ? .darkAqua : .aqua)!.performAsCurrentDrawingAppearance {
            BoardSurface.paint(editor, size: window, in: context.cgContext)
        }
        NSGraphicsContext.current = before
        return rep.colorAt(x: Int(point.x), y: Int(point.y))!.usingColorSpace(.sRGB)!
    }

    /// What the composer's + and board buttons are on screen: the window's text
    /// background with `ContextRing.restingFill` laid over it.
    static func composerButton(dark: Bool) -> [Double] {
        var out: [Double] = []
        NSAppearance(named: dark ? .darkAqua : .aqua)!.performAsCurrentDrawingAppearance {
            let base = NSColor.textBackgroundColor.usingColorSpace(.sRGB)!
            let fill = NSColor(ContextRing.restingFill).usingColorSpace(.sRGB)!
            let a = Double(fill.alphaComponent)
            out = [(base.redComponent, fill.redComponent), (base.greenComponent, fill.greenComponent),
                   (base.blueComponent, fill.blueComponent)].map { Double($0) * (1 - a) + Double($1) * a }
        }
        return out
    }

    static func components(_ c: NSColor) -> [Double] { [Double(c.redComponent), Double(c.greenComponent), Double(c.blueComponent)] }

    @Test func theOpenViewSitsOnTheComposerButtonsGreyInLightAndDarkWithAWhitePage() {
        var (editor, view, _, _) = Self.editor()
        Self.open(&editor, view)
        // A 4:3 page in a 1180 x 780 window leaves a strip of 70 beside it.
        let strip = CGPoint(x: 10, y: 390), page = CGPoint(x: 590, y: 390)
        for dark in [false, true] {
            let want = Self.composerButton(dark: dark)
            let got = Self.components(Self.colour(editor, at: strip, dark: dark))
            #expect(zip(got, want).allSatisfy { abs($0 - $1) < 0.012 }, "\(dark ? "dark" : "light"): \(got) vs the buttons' \(want)")
            let paper = Self.components(Self.colour(editor, at: page, dark: dark))
            #expect(paper.allSatisfy { $0 > 0.98 }, "the page stays white paper so the ink reads in the dark too: \(paper)")
        }
        let light = Self.composerButton(dark: false), dark = Self.composerButton(dark: true)
        #expect(light.allSatisfy { $0 < 0.95 && $0 > 0.7 }, "a light grey in light: \(light)")
        #expect(dark != light && dark.allSatisfy { $0 < 0.5 }, "and a dark grey in dark, not the same value: \(dark)")
    }

    @Test func theOpenViewIsTheWholeWindowNoBoardDotsNoCard() {
        var (editor, view, _, _) = Self.editor()
        Self.open(&editor, view)
        // Every corner the same grey: no dots, no card, nothing of the board.
        let corners = [CGPoint(x: 5, y: 5), CGPoint(x: 1174, y: 5), CGPoint(x: 5, y: 774), CGPoint(x: 1174, y: 774)]
        for dark in [false, true] {
            let reference = Self.components(Self.colour(editor, at: corners[0], dark: dark))
            for corner in corners {
                let got = Self.components(Self.colour(editor, at: corner, dark: dark))
                #expect(zip(got, reference).allSatisfy { abs($0 - $1) < 0.002 }, "\(dark): \(corner)")
            }
        }
        // The page's edge is at x 70: white on its side, grey beside it, no hairline or shadow between.
        let inside = Self.components(Self.colour(editor, at: CGPoint(x: 72, y: 390), dark: false))
        let outside = Self.components(Self.colour(editor, at: CGPoint(x: 67, y: 390), dark: false))
        #expect(inside.allSatisfy { $0 > 0.98 } && outside.allSatisfy { $0 < 0.95 }, "a clean edge: \(inside) \(outside)")
    }

    @Test func theWindowIsRenderedInLightAndDark() throws {
        var (editor, view, _, _) = Self.editor()
        editor.board.sketch(view.id) { page in
            page.add(CanvasElement(kind: .rectangle, points: [CanvasPoint(60, 60), CanvasPoint(220, 160)]))
            return page.add(CanvasElement(kind: .line, points: [CanvasPoint(60, 220), CanvasPoint(340, 220)]))
        }
        // On the paper away from both marks (a double-click on a mark selects it).
        let empty = editor.viewport.toScreen(CGPoint(x: view.frame.minX + 340, y: view.frame.minY + 70))
        editor.focus(view.id)
        #expect(editor.focused == view.id, "the view is open for the pictures")
        _ = try #require(BoardWindowRenderTests.render(editor, as: "board-focus-light"))
        _ = try #require(BoardWindowRenderTests.render(editor, as: "board-focus-dark", dark: true))
    }

    @Test func onlyTheOpenViewIsPaintedAndTheWindowHasAnXToCloseIt() throws {
        var (editor, view, _, _) = Self.editor()
        #expect(Self.painted(editor).contains("yellow"), "the board shows the note")
        Self.open(&editor, view)
        // Zoomed right out, so the note would be on screen if it were painted.
        editor.zoom(by: 0.2, about: .zero)
        #expect(editor.viewport.toScreen(CGPoint(x: 1200, y: 160)).x < Self.window.width)
        #expect(!Self.painted(editor).contains("yellow"), "the note is not drawn while the view fills the window")
        let source = try String(contentsOf: URL(fileURLWithPath: #filePath).deletingLastPathComponent()
            .deletingLastPathComponent().deletingLastPathComponent()
            .appendingPathComponent("Sources/AthenaApp/BoardView.swift"), encoding: .utf8)
        #expect(source.contains("CloseView(title: view.heading)") && source.contains("\"xmark\""))
        #expect(!source.contains("Button(\"Draw\")"), "no Draw button when a view is selected")
    }

    @Test func commandNMakesANoteToTypeInAndClosesAnOpenView() throws {
        var (editor, view, _, _) = Self.editor()
        let first = editor.newNote(visible: Self.window)
        let made = try #require(first)
        #expect(made.kind == .note && editor.editingNote == made.id && editor.board.items.count == 4)
        editor.commitEditing()

        Self.open(&editor, view)
        let framed = editor.viewport
        let second = editor.newNote(visible: Self.window)
        let again = try #require(second)
        #expect(editor.focused == nil && editor.selection == .item(again.id) && editor.viewport != framed,
                "a view that filled the window is put back and the new note is selected")
        #expect(editor.board.items.count == 5)
    }

    @Test func commandNIsTheBoardWindowsNewCommandInTheMenu() throws {
        let sources = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
            .deletingLastPathComponent().deletingLastPathComponent().appendingPathComponent("Sources/AthenaApp")
        let app = try String(contentsOf: sources.appendingPathComponent("AthenaApp.swift"), encoding: .utf8)
        let board = try String(contentsOf: sources.appendingPathComponent("BoardView.swift"), encoding: .utf8)
        #expect(board.contains(".focusedSceneValue(\\.newBoardView, { editor.newNote(visible: size) })"))
        #expect(app.contains("@FocusedValue(\\.newBoardView)") && app.contains("if let newBoardView { newBoardView() } else { model.newDesign() }"))
        #expect(app.contains(".shortcut(.newDesign, in: keys)"))
        #expect(ShortcutStore(defaults: nil).combo(.newDesign) == KeyCombo("n"), "⌘N, from the registry")
    }
}
