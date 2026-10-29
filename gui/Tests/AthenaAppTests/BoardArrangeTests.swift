import AppKit
import Foundation
import Testing
@testable import AthenaApp

/// What a whiteboard is expected to do with what is on it (FigJam, Freeform):
/// snapping guides, Option-drag, copy and paste, nudging, stacking order,
/// aligning and spacing, cropping a photo, and notes that grow to fit.
@MainActor
struct BoardArrangeTests {
    /// A at (100,100) and B at (500,100), notes 200 x 120, at 1:1.
    static func editor() -> (editor: BoardEditor, a: BoardItem, b: BoardItem) {
        BoardEditorTests.editor()
    }

    static func drag(_ editor: inout BoardEditor, from a: CGPoint, to b: CGPoint, release: Bool = true) {
        editor.press(at: a)
        editor.drag(to: CGPoint(x: (a.x + b.x) / 2, y: (a.y + b.y) / 2))
        editor.drag(to: b)
        if release { editor.release() }
    }

    // MARK: snapping

    @Test func anEdgeWithinReachSnapsAndAGuideIsDrawnWhereTheyLineUp() {
        let other = CGRect(x: 100, y: 100, width: 200, height: 120)
        let (offset, guides) = BoardSnap.snap(CGRect(x: 104, y: 400, width: 80, height: 80), to: [other], reach: 6)
        #expect(offset == CGSize(width: -4, height: 0), "the left edges meet; nothing lines up down")
        #expect(guides == [BoardGuide(axis: .vertical, position: 100, from: 100, to: 480)])
        let (centred, _) = BoardSnap.snap(CGRect(x: 157, y: 400, width: 80, height: 80), to: [other], reach: 6)
        #expect(centred.width == 3, "centres snap too: 197 to 200")
        let (none, noGuides) = BoardSnap.snap(CGRect(x: 120, y: 400, width: 50, height: 50), to: [other], reach: 6)
        #expect(none == .zero && noGuides.isEmpty, "out of reach, it stays where it was put")
        let (nearest, _) = BoardSnap.snap(CGRect(x: 0, y: 105, width: 50, height: 117), to: [other], reach: 6)
        #expect(nearest.height == -2, "of three lines in reach, the nearest: bottom 222 to 220, not top 105 to 100")
    }

    @Test func aDraggedNoteSnapsToTheOtherAndCommandTurnsItOff() throws {
        var (editor, a, b) = Self.editor()
        Self.drag(&editor, from: CGPoint(x: 150, y: 140), to: CGPoint(x: 150, y: 444), release: false)
        #expect(editor.guides.isEmpty && editor.shown.item(a.id)?.y == 404, "nothing in reach: no snap, no guide")

        var (snapped, a2, b2) = Self.editor()
        Self.drag(&snapped, from: CGPoint(x: 150, y: 140), to: CGPoint(x: 350, y: 144), release: false)
        #expect(snapped.shown.item(a2.id)?.y == b2.y, "4 points off B's top: it snaps level with B")
        #expect(snapped.guides.contains { $0.axis == .horizontal && $0.position == b2.y })
        snapped.release()
        #expect(snapped.guides.isEmpty, "guides go when the note is let go")
        #expect(snapped.board.item(a2.id)?.y == b2.y && BoardEditorTests.steps(snapped.board) == 3)

        var (exact, a3, _) = Self.editor()
        exact.snapping = false
        Self.drag(&exact, from: CGPoint(x: 150, y: 140), to: CGPoint(x: 350, y: 144))
        #expect(exact.board.item(a3.id)?.y == 104, "with Command held it goes exactly where it was put")
        _ = b
    }

    // MARK: Option-drag, copy, paste

    @Test func optionDragLeavesTheOriginalsAndMovesCopiesInOneStep() throws {
        var (editor, a, b) = Self.editor()
        editor.board.connect(a.id, b.id)
        editor.selectAll()
        let before = BoardEditorTests.steps(editor.board)
        editor.press(at: CGPoint(x: 150, y: 140), duplicate: true)
        editor.drag(to: CGPoint(x: 150, y: 300))
        editor.drag(to: CGPoint(x: 150, y: 440))
        #expect(editor.shown.items.count == 4 && editor.board.items.count == 2, "copies drawn while dragging")
        editor.release()
        #expect(editor.board.item(a.id)?.frame.origin == CGPoint(x: 100, y: 100), "the original stays")
        #expect(editor.board.items.count == 4 && editor.board.links.count == 2, "copies, and the line between them")
        let copies = editor.selectedIDs
        #expect(copies.count == 2 && !copies.contains(a.id), "the copies are selected")
        #expect(editor.board.item(copies[0])?.frame.origin == CGPoint(x: 100, y: 400))
        #expect(BoardEditorTests.steps(editor.board) == before + 1)
        editor.undo()
        #expect(editor.board.items.count == 2)
    }

    @Test func pasteLandsFurtherOnEachTimeAndACutPastesBackInPlace() throws {
        var (editor, a, _) = Self.editor()
        BoardEditorTests.click(&editor, 150, 140)
        let clip = try #require(editor.copySelection())
        editor.copied()
        #expect(clip.items.map(\.id) == [a.id] && clip.text == "Lid snaps on")
        let pasted = editor.paste(clip)
        #expect(pasted)
        let first = try #require(editor.selectedItem)
        #expect(first.id != a.id && first.frame.origin == CGPoint(x: 124, y: 124) && first.text == a.text)
        let again = editor.paste(clip)
        #expect(again)
        #expect(editor.selectedItem?.frame.origin == CGPoint(x: 148, y: 148), "the next a little further on")

        var (cutting, c, _) = Self.editor()
        BoardEditorTests.select(&cutting, 150, 140)
        let taken = cutting.cut()
        let cut = try #require(taken)
        #expect(cutting.board.item(c.id) == nil)
        let back = cutting.paste(cut)
        #expect(back)
        #expect(cutting.selectedItem?.frame.origin == CGPoint(x: 100, y: 100), "a cut comes back where it was")
    }

    @Test func duplicateIsBesideAndAFullBoardPastesNothing() throws {
        var (editor, a, _) = Self.editor()
        BoardEditorTests.select(&editor, 150, 140)
        let duplicated = editor.duplicate()
        #expect(duplicated)
        #expect(editor.selectedItem?.frame.origin == CGPoint(x: 124, y: 124) && editor.board.items.count == 3)
        var full = Board()
        for n in 0..<Board.maxItems { full.addNote("\(n)", at: CGPoint(x: n * 10, y: 0)) }
        let steps = BoardEditorTests.steps(full)
        let refused = full.paste(editor.board.clip([a.id]), offset: .zero)
        #expect(refused == nil)
        #expect(full.items.count == Board.maxItems && BoardEditorTests.steps(full) == steps)
    }

    @Test func aCopyTakesOnlyTheLinesBetweenWhatIsCopied() {
        var (editor, a, b) = Self.editor()
        let c = editor.board.addNote("c", at: CGPoint(x: 100, y: 400))!
        editor.board.connect(a.id, b.id)
        editor.board.connect(b.id, c.id)
        let clip = editor.board.clip([a.id, b.id])
        #expect(clip.links.count == 1 && clip.links[0].from == a.id && clip.links[0].to == b.id,
                "the line to C, which was not copied, stays behind")
        #expect(editor.board.clip([c.id]).links.isEmpty)
    }

    @Test func aPastedViewIsItsOwnDrawing() throws {
        var board = Board()
        let view = board.addView("Top", at: .zero)!
        let pasted = board.paste(board.clip([view.id]), offset: CGSize(width: 500, height: 0))
        let copies = try #require(pasted)
        let copy = try #require(board.item(copies[0]))
        #expect(copy.sketch?.id != view.sketch?.id && copy.canvas == copy.sketch?.id.uuidString)
        #expect(copy.viewTitle == "Top")
    }

    @Test func wordsPastedOnTheBoardBecomeANoteThatShowsThemAll() throws {
        var editor = BoardEditor()
        let long = String(repeating: "measure twice ", count: 10)
        let pasted = editor.pasteText("  \(long)\n", visible: CGSize(width: 1000, height: 700))
        let made = try #require(pasted)
        #expect(made.kind == .note && made.text == Board.oneLine(long.trimmingCharacters(in: .whitespaces)))
        #expect(try #require(editor.board.item(made.id)).h > BoardItem.noteSize.height, "grown to show them")
        let blank = editor.pasteText("   ", visible: .zero)
        #expect(blank == nil)
    }

    @Test func theClipboardCarriesItemsAndTheirWords() throws {
        let board = NSPasteboard(name: NSPasteboard.Name("athena-test-\(UUID().uuidString)"))
        let (editor, a, b) = Self.editor()
        let clip = editor.board.clip([a.id, b.id])
        BoardClipboard.write(clip, to: board)
        #expect(BoardClipboard.read(from: board) == clip)
        #expect(board.string(forType: .string) == "Lid snaps on\nUSB-C on the short side", "words for anywhere else")
        board.clearContents()
        board.setString("hello", forType: .string)
        #expect(BoardClipboard.read(from: board) == nil && BoardClipboard.pictureFile(from: board) == nil)
        board.releaseGlobally()
    }

    @Test func theKeysEveryBoardHas() {
        #expect(BoardKey.from(keyCode: 8, characters: "c", modifiers: .command) == .copy)
        #expect(BoardKey.from(keyCode: 7, characters: "x", modifiers: .command) == .cut)
        #expect(BoardKey.from(keyCode: 9, characters: "v", modifiers: .command) == .paste)
        #expect(BoardKey.from(keyCode: 2, characters: "d", modifiers: .command) == .duplicate)
        #expect(BoardKey.from(keyCode: 30, characters: "]", modifiers: .command) == .bringToFront)
        #expect(BoardKey.from(keyCode: 33, characters: "[", modifiers: .command) == .sendToBack)
        #expect(BoardKey.from(keyCode: 9, characters: "v", modifiers: [.command, .option]) == nil)
        #expect(BoardKey.from(keyCode: 123, characters: nil, modifiers: []) == .nudge(-1, 0))
        #expect(BoardKey.from(keyCode: 126, characters: nil, modifiers: .shift) == .nudge(0, -10))
        #expect(BoardKey.from(keyCode: 124, characters: nil, modifiers: .command) == nil, "⌘→ is the menu's")
    }

    // MARK: nudging, stacking, aligning

    @Test func anArrowKeyNudgesWhatIsSelectedOneStepAtATime() {
        var (editor, a, b) = Self.editor()
        let nothing = editor.nudge(1, 0)
        #expect(!nothing, "nothing selected, nothing moves")
        editor.selectAll()
        let before = BoardEditorTests.steps(editor.board)
        let left = editor.nudge(-10, 0), down = editor.nudge(0, 1)
        #expect(left && down)
        #expect(editor.board.item(a.id)?.frame.origin == CGPoint(x: 90, y: 101))
        #expect(editor.board.item(b.id)?.frame.origin == CGPoint(x: 490, y: 101))
        #expect(BoardEditorTests.steps(editor.board) == before + 2)
    }

    @Test func frontAndBackChangeWhatIsOnTop() {
        var board = Board()
        let under = board.addNote("under", at: .zero)!
        let over = board.addNote("over", at: CGPoint(x: 50, y: 50))!
        var editor = BoardEditor(board: board)
        BoardEditorTests.click(&editor, 20, 20)
        let front = editor.bringToFront()
        #expect(front)
        #expect(editor.board.item(at: CGPoint(x: 100, y: 100))?.id == under.id, "brought over the other")
        let again = editor.bringToFront()
        #expect(!again, "already in front")
        let back = editor.sendToBack()
        #expect(back)
        #expect(editor.board.item(at: CGPoint(x: 100, y: 100))?.id == over.id)
    }

    @Test func severalLineUpOnAnEdgeOrSpaceEvenly() {
        var board = Board()
        let a = board.addNote("a", at: CGPoint(x: 0, y: 0))!
        let b = board.addNote("b", at: CGPoint(x: 300, y: 40))!
        let c = board.addNote("c", at: CGPoint(x: 1000, y: 10))!
        var editor = BoardEditor(board: board)
        editor.selectAll()
        let before = BoardEditorTests.steps(editor.board)
        let levelled = editor.align(.bottom)
        #expect(levelled)
        #expect([a, b, c].allSatisfy { editor.board.item($0.id)?.frame.maxY == 160 }, "level with the lowest")
        let spaced = editor.distribute(horizontal: true)
        #expect(spaced)
        #expect(editor.board.item(b.id)?.x == 500, "gaps of 300 each side: 0-200, 500-700, 1000-1200")
        #expect(editor.board.item(a.id)?.x == 0 && editor.board.item(c.id)?.x == 1000, "the ends stay")
        #expect(BoardEditorTests.steps(editor.board) == before + 2, "each ONE step")
        let centred = editor.align(.centre)
        #expect(centred && editor.board.item(a.id)?.frame.midX == 600)
        var two = BoardEditor(board: editor.board)
        BoardEditorTests.click(&two, 600, 100)
        let alone = two.align(.left)
        #expect(!alone, "one item has nothing to line up with")
        var empty = Board()
        let none = empty.distribute([a.id, b.id], horizontal: true)
        #expect(!none)
    }

    // MARK: cropping

    /// A 400 x 200 picture, red on the left half and blue on the right,
    /// imported: its name and size on the board (280 x 140).
    static func halves() throws -> (file: String, size: CGSize) {
        let data = try #require(CanvasRender.bitmap(width: 400, height: 200) { context in
            context.setFillColor(CGColor(red: 1, green: 0, blue: 0, alpha: 1))
            context.fill(CGRect(x: 0, y: 0, width: 200, height: 200))
            context.setFillColor(CGColor(red: 0, green: 0, blue: 1, alpha: 1))
            context.fill(CGRect(x: 200, y: 0, width: 200, height: 200))
        })
        let url = FileManager.default.temporaryDirectory.appendingPathComponent("halves-\(UUID().uuidString).png")
        try data.write(to: url)
        return try #require(BoardPhotos.importImage(at: url))
    }

    @Test func doubleClickingAPhotoCropsItAndTheCropIsOneStep() throws {
        let (file, size) = try Self.halves()
        var board = Board()
        let photo = BoardItem.photo(file, at: CGPoint(x: 100, y: 100), size: size)   // 280 x 140
        board.add(photo)
        var editor = BoardEditor(board: board)
        BoardEditorTests.click(&editor, 200, 150, count: 2)
        let crop = try #require(editor.cropping)
        #expect(crop.full == photo.frame && crop.rect == photo.frame)
        // The right-hand corner dragged to the middle: only the red half kept.
        Self.drag(&editor, from: CGPoint(x: 380, y: 240), to: CGPoint(x: 240, y: 260))
        #expect(editor.cropping?.rect == CGRect(x: 100, y: 100, width: 140, height: 140), "held inside the picture")
        #expect(editor.board.item(photo.id)?.crop == nil, "nothing kept until the crop is done")
        let before = BoardEditorTests.steps(editor.board)
        editor.finishCrop()
        let cropped = try #require(editor.board.item(photo.id))
        #expect(cropped.frame == CGRect(x: 100, y: 100, width: 140, height: 140))
        #expect(cropped.crop == CGRect(x: 0, y: 0, width: 0.5, height: 1))
        #expect(cropped.uncroppedFrame == photo.frame, "the whole picture has not moved")
        #expect(BoardEditorTests.steps(editor.board) == before + 1)

        let pixels = try #require(CanvasTests.Pixels(BoardRender.png(editor.board, maxEdge: 440)))
        let scale = Double(pixels.width) / editor.board.clip!.width
        let centre = pixels.rgb(Int((cropped.centre.x - editor.board.clip!.minX) * scale),
                                Int((cropped.centre.y - editor.board.clip!.minY) * scale))
        let edge = pixels.rgb(Int((cropped.frame.maxX - 6 - editor.board.clip!.minX) * scale),
                              Int((cropped.centre.y - editor.board.clip!.minY) * scale))
        #expect(centre.r > 0.8 && centre.b < 0.3 && edge.r > 0.8 && edge.b < 0.3,
                "only the red half is drawn, filling the photo: \(centre) \(edge)")
        editor.undo()
        #expect(editor.board.item(photo.id)?.crop == nil && editor.board.item(photo.id)?.frame == photo.frame)
    }

    @Test func dragInsideMovesWhatIsKeptOverThePictureAndEscapeLeavesItAsItWas() throws {
        let (file, size) = try Self.halves()
        var board = Board()
        var photo = BoardItem.photo(file, at: CGPoint(x: 100, y: 100), size: size)
        photo.crop = CGRect(x: 0, y: 0, width: 0.5, height: 1)
        photo.w = 140
        board.add(photo)
        var editor = BoardEditor(board: board)
        editor.beginCrop(photo.id)
        #expect(editor.cropping?.full == CGRect(x: 100, y: 100, width: 280, height: 140))
        Self.drag(&editor, from: CGPoint(x: 170, y: 170), to: CGPoint(x: 900, y: 170))
        #expect(editor.cropping?.rect == CGRect(x: 240, y: 100, width: 140, height: 140), "stopped at the picture's edge")
        #expect(editor.shown.item(photo.id)?.crop == CGRect(x: 0.5, y: 0, width: 0.5, height: 1), "drawn as it goes")
        editor.escape()
        #expect(editor.cropping == nil && editor.board.item(photo.id)?.crop == photo.crop)
        editor.beginCrop(photo.id)
        editor.uncrop()
        editor.finishCrop()
        #expect(editor.board.item(photo.id)?.crop == nil && editor.board.item(photo.id)?.w == 280, "Whole Photo")
    }

    @Test func aCropIsSavedAndNeverReachesTheWords() throws {
        let (file, size) = try Self.halves()
        var board = Board()
        var photo = BoardItem.photo(file, at: .zero, size: size)
        photo.crop = CGRect(x: 0.25, y: 0, width: 0.5, height: 1)
        board.add(photo)
        let back = try JSONDecoder().decode(Board.self, from: JSONEncoder().encode(board))
        #expect(back.items.first?.crop == photo.crop)
        let result = try BoardSendTests.python(try BoardSendTests.sent(board))
        #expect(result["problem"] as? String == "")
        let kept = try #require((result["kept"] as? [String: Any])?["items"] as? [[String: Any]])
        #expect(kept.first?["crop"] == nil, "board.py keeps no crop: the picture shows it")

        // The right half kept: the picture is blue all over.
        var right = Board()
        var half = BoardItem.photo(file, at: .zero, size: CGSize(width: 140, height: 140))
        half.crop = CGRect(x: 0.5, y: 0, width: 0.5, height: 1)
        right.add(half)
        let pixels = try #require(CanvasTests.Pixels(BoardRender.png(right, maxEdge: 220)))
        let scale = Double(pixels.width) / right.clip!.width
        for x in [10.0, 70, 130] {
            let seen = pixels.rgb(Int((x - right.clip!.minX) * scale), Int((70 - right.clip!.minY) * scale))
            #expect(seen.b > 0.8 && seen.r < 0.3, "x \(x): the right half, blue: \(seen)")
        }
    }

    // MARK: notes that grow

    @Test func aNoteGrowsToShowAllItsWordsAndNeverShrinksOnItsOwn() throws {
        var (editor, a, _) = Self.editor()
        BoardEditorTests.click(&editor, 150, 140, count: 2)
        editor.editText = String(repeating: "the lid snaps on with no screws ", count: 4)
        let live = try #require(editor.editingFrame)
        #expect(live.height > a.h && live.width == a.w && live.origin == a.frame.origin, "grows down as it is typed")
        let before = BoardEditorTests.steps(editor.board)
        editor.commitEditing()
        let grown = try #require(editor.board.item(a.id))
        #expect(grown.h == live.height && BoardEditorTests.steps(editor.board) == before + 1,
                "the words and the height: ONE step")
        #expect(grown.h >= BoardRender.noteHeight(for: grown.text ?? "", width: grown.w))
        BoardEditorTests.click(&editor, 150, 140, count: 2)
        editor.editText = "short"
        editor.commitEditing()
        #expect(editor.board.item(a.id)?.h == grown.h, "it never shrinks on its own")
        editor.undo()
        editor.undo()
        #expect(editor.board.item(a.id)?.h == a.h)
    }

    @Test func aRightClickSelectsWhatItIsOnUnlessItIsAlreadySelected() {
        var (editor, a, b) = Self.editor()
        editor.selectForMenu(at: CGPoint(x: 150, y: 140))
        #expect(editor.selection == .item(a.id))
        editor.selectAll()
        editor.selectForMenu(at: CGPoint(x: 550, y: 140))
        #expect(editor.selection == .items([a.id, b.id]), "the menu acts on all of them")
    }

    @Test func theWindowShowsGuidesAndACrop() throws {
        let (file, size) = try Self.halves()
        var (editor, _, _) = Self.editor()
        editor.board.add(BoardItem.photo(file, at: CGPoint(x: 100, y: 330), size: size))
        editor.fit(in: CGSize(width: 1180, height: 780))
        let a = editor.viewport.toScreen(CGPoint(x: 150, y: 140))
        let b = editor.viewport.toScreen(CGPoint(x: 350, y: 143))
        Self.drag(&editor, from: a, to: b, release: false)
        _ = try #require(BoardWindowRenderTests.render(editor, as: "board-guides"))
        editor.release()
        let photo = try #require(editor.board.items.last)
        editor.beginCrop(photo.id)
        let corner = editor.viewport.toScreen(CGPoint(x: photo.frame.maxX, y: photo.frame.maxY))
        let inward = editor.viewport.toScreen(CGPoint(x: photo.frame.midX + 30, y: photo.frame.maxY - 20))
        Self.drag(&editor, from: corner, to: inward)
        _ = try #require(BoardWindowRenderTests.render(editor, as: "board-cropping"))
    }
}
