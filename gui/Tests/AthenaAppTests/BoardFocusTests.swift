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
        let at = screen(editor, view.centre)
        BoardEditorTests.click(&editor, at.x, at.y, count: 2)
    }

    @Test func aDoubleClickOnAViewOpensItToFillTheWindowAndOnlyThatView() {
        var (editor, view, _, _) = Self.editor()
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
        editor.setTool(.connect)
        #expect(editor.tool == .select, "notes and lines are the board's")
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

    /// How far from white the darkest pixel is, in *regions* (window points) of
    /// the board as painted, in light or dark appearance.
    static func darkest(_ editor: BoardEditor, in regions: [CGRect], dark: Bool = false) -> Double {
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
        var worst = 0.0
        for region in regions {
            for x in Int(region.minX)..<Int(region.maxX) {
                for y in Int(region.minY)..<Int(region.maxY) {
                    guard let c = rep.colorAt(x: x, y: y)?.usingColorSpace(.sRGB) else { continue }
                    worst = max(worst, Double(1 - min(c.redComponent, c.greenComponent, c.blueComponent)))
                }
            }
        }
        return worst
    }

    static let corners = [CGRect(x: 0, y: 0, width: 50, height: 50), CGRect(x: 1130, y: 0, width: 50, height: 50),
                          CGRect(x: 0, y: 730, width: 50, height: 50), CGRect(x: 1130, y: 730, width: 50, height: 50)]

    @Test func theOpenViewIsTheWholeWindowPaperToEveryEdgeAndNoBoardDots() {
        var (editor, view, _, _) = Self.editor()
        #expect(Self.darkest(editor, in: Self.corners) > 0.02, "the board has its dots in the corners")
        #expect(Self.darkest(editor, in: Self.corners, dark: true) > 0.5, "and is dark in the dark")
        Self.open(&editor, view)
        #expect(Self.darkest(editor, in: Self.corners) < 0.005, "the open view's paper runs to every corner: no dots")
        #expect(Self.darkest(editor, in: Self.corners, dark: true) < 0.005, "paper in the dark too: the window is the view")
        // The 4:3 page is 1040 wide, centred: its left edge is at x 70. No card edge or hairline there.
        #expect(Self.darkest(editor, in: [CGRect(x: 60, y: 300, width: 20, height: 200)]) < 0.005, "no card round the page")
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

    @Test func commandNMakesABlankViewBesideTheLastAndClosesAnOpenOne() throws {
        var (editor, view, _, top) = Self.editor()
        let first = editor.newView(visible: Self.window)
        let made = try #require(first)
        #expect(made.isView && (made.viewTitle ?? "").isEmpty && made.sketch?.isBlank == true)
        #expect(made.frame.minX > top.frame.maxX, "beside the last view")
        #expect(editor.selection == .item(made.id) && editor.board.items.count == 4 && editor.tool == .select)

        Self.open(&editor, view)
        let framed = editor.viewport
        let second = editor.newView(visible: Self.window)
        let again = try #require(second)
        #expect(editor.focused == nil && editor.selection == .item(again.id) && editor.viewport != framed,
                "a view that filled the window is put back and the new one is selected")
        #expect(editor.board.items.count == 5)
    }

    @Test func commandNIsTheBoardWindowsNewCommandInTheMenu() throws {
        let sources = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
            .deletingLastPathComponent().deletingLastPathComponent().appendingPathComponent("Sources/AthenaApp")
        let app = try String(contentsOf: sources.appendingPathComponent("AthenaApp.swift"), encoding: .utf8)
        let board = try String(contentsOf: sources.appendingPathComponent("BoardView.swift"), encoding: .utf8)
        #expect(board.contains(".focusedSceneValue(\\.newBoardView, { editor.newView(visible: size) })"))
        #expect(app.contains("@FocusedValue(\\.newBoardView)") && app.contains("if let newBoardView { newBoardView() } else { model.newDesign() }"))
        #expect(app.contains(".keyboardShortcut(\"n\")"))
    }
}
