import AppKit
import Foundation
import Testing
@testable import AthenaApp

/// The board's data and its pixels (CANVAS_BOARD.md, slice 2). Like the canvas
/// tests, everything here is a fact about values and bitmaps, so none of it
/// needs a window: the same `BoardRender.draw` the view will call writes the
/// PNG, and the PNG is read back pixel by pixel.
@MainActor
struct BoardTests {
    // MARK: helpers

    /// Two notes side by side, joined: A at (100,100), B at (500,100), both
    /// 200 x 120, so the line runs along y = 160 from x = 300 to x = 500.
    static func pair() -> (board: Board, a: BoardItem, b: BoardItem, link: BoardLink) {
        var board = Board()
        let a = board.addNote("Lid snaps on", at: CGPoint(x: 100, y: 100))!
        let b = board.addNote("USB-C on the short side", at: CGPoint(x: 500, y: 100), colour: .blue)!
        let link = board.connect(a.id, b.id, label: "", arrow: true)!
        return (board, a, b, link)
    }

    /// A grey line or dark ink: no channel above 0.6. Fills are pale (every note
    /// colour has a channel over 0.6), paper is white. Colour management moves a
    /// 0.30 grey to about 0.45, so "dark" is not the canvas tests' 0.35 here.
    static func isMarked(_ p: CanvasTests.Pixels, _ x: Int, _ y: Int) -> Bool {
        let c = p.rgb(x, y)
        return c.r < 0.6 && c.g < 0.6 && c.b < 0.6
    }

    static func json(_ board: Board) throws -> [String: Any] {
        try #require(JSONSerialization.jsonObject(with: JSONEncoder().encode(board)) as? [String: Any])
    }

    // MARK: the model

    @Test func aBoardStartsBlankAndMeansNothing() {
        let board = Board()
        #expect(board.isBlank && board.clip == nil)
        #expect(!board.canUndo && !board.canRedo)
        #expect(board.format == 1)
    }

    @Test func aChangeThatChangedNothingIsNotAnUndoStep() {
        var (board, a, _, link) = Self.pair()
        var history = board
        while history.undo() {}
        #expect(history.isBlank, "the three adds were three steps")

        let movedNowhere = board.move(a.id, to: CGPoint(x: 100, y: 100))
        let movedNothing = board.move("nope", to: .zero)
        let sameWords = board.setText(a.id, "Lid snaps on")
        let textOfNothing = board.setText("nope", "x")
        let deletedNothing = board.delete("nope")
        let disconnectedNothing = board.disconnect("nope")
        let toItself = board.connect(a.id, a.id)
        let toNothing = board.connect(a.id, "nope")
        let twice = board.connect(link.to, link.from)
        #expect(!movedNowhere, "it is already there")
        #expect(!movedNothing && !textOfNothing && !deletedNothing && !disconnectedNothing)
        #expect(!sameWords, "same words")
        #expect(toItself == nil, "an item cannot be joined to itself")
        #expect(toNothing == nil, "nor to something that is not there")
        #expect(twice == nil, "a pair is joined once, in either direction")
        var tooSmall = BoardItem.note("x", at: .zero)
        tooSmall.w = 5
        let addedTooSmall = board.add(tooSmall)
        let addedAgain = board.add(a)
        #expect(!addedTooSmall)
        #expect(!addedAgain, "an id is used once")
        #expect(board.items.count == 2 && board.links.count == 1)
        board.undo()                        // the one real last step: the connect
        #expect(board.links.isEmpty, "none of the refusals took a step")
    }

    @Test func undoAndRedoWalkTheHistoryAndANewChangeEndsTheRedo() {
        var board = Board()
        let a = board.addNote("one", at: CGPoint(x: 0, y: 0))!
        let b = board.addNote("two", at: CGPoint(x: 300, y: 0))!
        board.connect(a.id, b.id)
        board.move(b.id, to: CGPoint(x: 300, y: 200))
        board.setText(a.id, "uno")
        board.delete(b.id)                  // takes the line with it
        #expect(board.items.map(\.id) == [a.id] && board.links.isEmpty)

        board.undo()
        #expect(board.items.map(\.id) == [a.id, b.id] && board.links.count == 1, "the line came back too")
        board.undo()
        #expect(board.item(a.id)?.text == "one")
        board.undo()
        #expect(board.item(b.id)?.y == 0)
        board.undo()
        #expect(board.links.isEmpty)
        board.undo()
        board.undo()
        #expect(board.isBlank && !board.canUndo)
        let undone = board.undo()
        #expect(!undone, "nothing left to undo")

        board.redo()
        board.redo()
        board.redo()
        #expect(board.links.count == 1 && board.canRedo)
        board.addNote("three", at: CGPoint(x: 0, y: 400))
        #expect(!board.canRedo, "a new note ends the redo")
        let redone = board.redo()
        #expect(!redone)
    }

    @Test func disconnectIsAStepAndTheBoardIsCapped() {
        var (board, _, _, link) = Self.pair()
        let disconnected = board.disconnect(link.id)
        #expect(disconnected && board.links.isEmpty)
        board.undo()
        #expect(board.links.count == 1)

        var full = Board()
        var refused = 0
        for i in 0..<Board.maxItems where full.addNote("n\(i)", at: CGPoint(x: Double(i) * 10, y: 0)) == nil { refused += 1 }
        let oneTooMany = full.addNote("one too many", at: .zero)
        #expect(refused == 0 && oneTooMany == nil)
        #expect(full.items.count == Board.maxItems)
        var joined = 0
        for i in 0..<Board.maxItems {
            for j in (i + 1)..<Board.maxItems {
                if full.connect(full.items[i].id, full.items[j].id) != nil { joined += 1 }
            }
        }
        #expect(joined == Board.maxLinks && full.links.count == Board.maxLinks)
    }

    // MARK: where things are

    @Test func aClickFindsTheTopmostItemUnderIt() {
        var (board, a, b, _) = Self.pair()
        #expect(board.item(at: CGPoint(x: 150, y: 150))?.id == a.id)
        #expect(board.item(at: CGPoint(x: 600, y: 120))?.id == b.id)
        #expect(board.item(at: CGPoint(x: 400, y: 160)) == nil, "the gap between them")
        #expect(board.item(at: CGPoint(x: 99, y: 150)) == nil, "just outside the left edge")
        let over = board.addNote("on top", at: CGPoint(x: 150, y: 120))!
        #expect(board.item(at: CGPoint(x: 200, y: 150))?.id == over.id, "later is higher")
        #expect(board.item(at: CGPoint(x: 110, y: 110))?.id == a.id, "and below it is still reachable")
    }

    @Test func aClickFindsALineOnlyNearIt() {
        let (board, _, _, link) = Self.pair()
        #expect(board.link(near: CGPoint(x: 400, y: 160))?.id == link.id)
        #expect(board.link(near: CGPoint(x: 400, y: 166))?.id == link.id, "within reach")
        #expect(board.link(near: CGPoint(x: 400, y: 200)) == nil, "well off it")
        #expect(board.link(near: CGPoint(x: 700, y: 160)) == nil, "past the end of the segment")
    }

    @Test func aLineFollowsItsNotesWhenTheyMove() throws {
        var (board, a, b, link) = Self.pair()
        let before = try #require(board.ends(of: link))
        #expect(before.0 == CGPoint(x: 300, y: 160) && before.1 == CGPoint(x: 500, y: 160),
                "from A's right edge to B's left edge")
        board.move(b.id, to: CGPoint(x: 500, y: 300))
        let after = try #require(board.ends(of: link))
        #expect(after.0 == CGPoint(x: 300, y: 210), "leaves A toward B's new place")
        #expect(after.1 == CGPoint(x: 500, y: 310), "and enters B where it now is")
        #expect(board.link(near: CGPoint(x: 400, y: 260))?.id == link.id, "the line is hit where it is now")
        #expect(board.link(near: CGPoint(x: 400, y: 160)) == nil, "not where it was")
        // Overlapping notes have no line between them to draw.
        board.move(b.id, to: CGPoint(x: a.x + 10, y: a.y + 10))
        #expect(board.ends(of: link) == nil)
    }

    @Test func theClipIsTheItemsPlusAMargin() throws {
        let (board, _, _, _) = Self.pair()
        let clip = try #require(board.clip)
        #expect(clip == CGRect(x: 60, y: 60, width: 680, height: 200))
    }

    // MARK: saving

    @Test func aBoardKeepsItsItemsAndLinksAndLeavesTheHistoryBehind() throws {
        var (board, a, b, _) = Self.pair()
        var photo = BoardItem(kind: .photo, x: 0, y: 0, w: 240, h: 180)
        photo.file = "a1b2.png"
        photo.caption = "the case I like"
        photo.source = "https://example.com/case"
        photo.researched = true
        var part = BoardItem(kind: .part, x: 0, y: 300, w: 220, h: 160)
        part.name = "Lid"
        var library = BoardItem(kind: .library, x: 300, y: 300, w: 200, h: 100)
        library.partID = "iso4762-m3"
        var drawing = BoardItem(kind: .drawing, x: 600, y: 300, w: 300, h: 225)
        drawing.canvas = UUID().uuidString
        let added = [photo, part, library, drawing].map { board.add($0) }
        #expect(!added.contains(false))
        board.connect(a.id, part.id, label: "opening here", arrow: false)
        board.connect(b.id, library.id)
        #expect(board.canUndo)

        let back = try JSONDecoder().decode(Board.self, from: JSONEncoder().encode(board))
        #expect(back.items == board.items && back.links == board.links)
        #expect(back.items.map(\.kind) == [.note, .note, .photo, .part, .library, .drawing])
        #expect(back.links[1].label == "opening here" && back.links[1].arrow == false)
        #expect(!back.canUndo && !back.canRedo, "a reopened board starts with a clean undo")
    }

    @Test func theJSONKeysAreTheOnesTheNoteSpecifiesAndBoardPyReads() throws {
        var (board, a, _, _) = Self.pair()
        var library = BoardItem(kind: .library, x: 0, y: 300, w: 200, h: 100)
        library.partID = "iso4762-m3"
        board.add(library)
        let root = try Self.json(board)
        #expect(Set(root.keys) == ["format", "items", "links"], "no history, nothing else")
        let items = try #require(root["items"] as? [[String: Any]])
        #expect(Set(items[0].keys) == ["id", "kind", "x", "y", "w", "h", "text", "colour"], "a note")
        #expect(items[0]["id"] as? String == a.id && items[0]["kind"] as? String == "note")
        #expect(items[0]["colour"] as? String == "yellow" && items[1]["colour"] as? String == "blue")
        #expect(Set(items[2].keys) == ["id", "kind", "x", "y", "w", "h", "part_id"], "a library part")
        let links = try #require(root["links"] as? [[String: Any]])
        #expect(Set(links[0].keys) == ["id", "from", "to", "label", "arrow"])
    }

    @Test func aBoardWrittenByHandDecodesAndIsRepaired() throws {
        // CANVAS_BOARD.md section 3, plus the three ways a link can be wrong.
        let text = """
        {"format": 1,
         "items": [
           {"id": "n1", "kind": "note", "x": 120, "y": 80, "w": 200, "h": 120,
            "text": "Lid snaps on, no screws showing", "colour": "yellow"},
           {"id": "n2", "kind": "note", "x": 400, "y": 80, "w": 200, "h": 120, "text": "Pi 5 inside", "colour": "green"},
           {"id": "n2", "kind": "note", "x": 0, "y": 0, "w": 200, "h": 120, "text": "same id again"},
           {"id": "l1", "kind": "library", "x": 700, "y": 80, "w": 200, "h": 100, "part_id": "iso4762-m3"}],
         "links": [
           {"id": "k1", "from": "n1", "to": "n2", "label": "", "arrow": true},
           {"id": "k2", "from": "n1", "to": "missing", "label": "", "arrow": true},
           {"id": "k3", "from": "n2", "to": "n2", "label": "", "arrow": true},
           {"id": "k4", "from": "n2", "to": "n1"},
           {"id": "k5", "from": "n2", "to": "l1", "label": "screw"}]}
        """
        let board = try JSONDecoder().decode(Board.self, from: Data(text.utf8))
        #expect(board.items.map(\.id) == ["n1", "n2", "l1"], "the second n2 is dropped")
        #expect(board.items[1].text == "Pi 5 inside")
        #expect(board.items[2].kind == .library && board.items[2].partID == "iso4762-m3")
        #expect(board.links.map(\.id) == ["k1", "k5"],
                "a link to nothing, to itself, or across a pair already joined is dropped")
        #expect(board.links[1].label == "screw" && board.links[1].arrow, "arrow defaults to true")
    }

    @Test func anEmptyBoardDecodesFromAnEmptyObject() throws {
        let board = try JSONDecoder().decode(Board.self, from: Data("{}".utf8))
        #expect(board.isBlank && board.format == 1)
    }

    @Test func aDesignKeepsItsBoardAndAnOldOneStillOpens() throws {
        var design = Design(name: "Case")
        design.board = Self.pair().board
        let back = try JSONDecoder().decode(Design.self, from: JSONEncoder().encode(design))
        #expect(back.board?.items == design.board?.items && back.board?.links == design.board?.links)
        #expect(back.board?.items.count == 2)

        // A design saved before the board has no such key.
        var json = try #require(JSONSerialization.jsonObject(
            with: JSONEncoder().encode(Design(name: "Old"))) as? [String: Any])
        #expect(json["board"] == nil, "a design with no board writes no key")
        json.removeValue(forKey: "board")
        let old = try JSONDecoder().decode(Design.self,
                                           from: JSONSerialization.data(withJSONObject: json))
        #expect(old.board == nil && old.name == "Old")
    }

    // MARK: the viewport

    @Test func theViewportMapsBetweenScreenAndBoardBothWays() {
        var viewport = BoardViewport()
        viewport.origin = CGPoint(x: 100, y: 50)
        viewport.scale = 2
        #expect(viewport.toBoard(CGPoint(x: 0, y: 0)) == CGPoint(x: 100, y: 50))
        #expect(viewport.toBoard(CGPoint(x: 200, y: 100)) == CGPoint(x: 200, y: 100))
        #expect(viewport.toScreen(CGPoint(x: 200, y: 100)) == CGPoint(x: 200, y: 100))
        #expect(viewport.toScreen(CGPoint(x: 150, y: 75)) == CGPoint(x: 100, y: 50))
    }

    @Test func panningMovesTheBoardWithTheHandAndZoomKeepsThePointerFixed() {
        var viewport = BoardViewport()
        viewport.scale = 2
        let under = viewport.toBoard(CGPoint(x: 80, y: 40))
        viewport.pan(by: CGSize(width: 30, height: -10))
        #expect(viewport.toScreen(under) == CGPoint(x: 110, y: 30), "what was under the hand moved with it")

        let anchor = CGPoint(x: 300, y: 200)
        let fixed = viewport.toBoard(anchor)
        viewport.zoom(by: 1.5, about: anchor)
        #expect(viewport.scale == 3)
        let after = viewport.toBoard(anchor)
        #expect(abs(after.x - fixed.x) < 1e-9 && abs(after.y - fixed.y) < 1e-9)

        viewport.zoom(by: 100, about: anchor)
        #expect(viewport.scale == BoardViewport.maximumScale)
        viewport.zoom(by: 0.0001, about: anchor)
        #expect(viewport.scale == BoardViewport.minimumScale)
    }

    @Test func fittingCentresTheBoardAndNeverBlowsItUp() throws {
        let (board, _, _, _) = Self.pair()
        let clip = try #require(board.clip)                     // 680 x 200 at (60, 60)
        let fitted = BoardViewport.fitting(clip, in: CGSize(width: 340, height: 400))
        #expect(fitted.scale == 0.5)
        #expect(fitted.toScreen(CGPoint(x: clip.midX, y: clip.midY)) == CGPoint(x: 170, y: 200))
        let roomy = BoardViewport.fitting(clip, in: CGSize(width: 3000, height: 3000))
        #expect(roomy.scale == 1, "a small board is not enlarged to fill the window")
    }

    // MARK: the picture

    @Test func aBlankBoardHasNoPicture() {
        var board = Board()
        #expect(BoardRender.png(board) == nil)
        board.addNote("hi", at: .zero)
        #expect(BoardRender.png(board) != nil)
        board.undo()
        #expect(BoardRender.png(board) == nil, "back to nothing sends nothing")
    }

    @Test func thePictureIsTheClipAtTheLongestEdgeAndNotBlownUp() throws {
        let (board, _, _, _) = Self.pair()                      // clip 680 x 200
        let pixels = try #require(CanvasTests.Pixels(BoardRender.png(board)))
        #expect(pixels.width == 1024 && pixels.height == 301, "the longest edge is capped, 680:200 kept")
        let exact = try #require(CanvasTests.Pixels(BoardRender.png(board, maxEdge: 680)))
        #expect(exact.width == 680 && exact.height == 200)

        var lone = Board()
        lone.addNote("hi", at: .zero)                           // 200 + 80 = 280 x 200
        let small = try #require(CanvasTests.Pixels(BoardRender.png(lone)))
        #expect(small.width == 560 && small.height == 400, "a small board is not blown up past 2x")
    }

    @Test func aNoteIsItsColourOnPaperAndALineIsDark() throws {
        let (board, _, _, _) = Self.pair()
        // 1:1, so picture pixel = board point - the clip's top-left (60, 60).
        let pixels = try #require(CanvasTests.Pixels(BoardRender.png(board, maxEdge: 680)))
        let yellow = pixels.rgb(45, 45)                         // board (105, 105), inside note A
        #expect(yellow.r > 0.95 && yellow.g > 0.88 && yellow.b < 0.75, "A is yellow")
        let blue = pixels.rgb(445, 45)                          // board (505, 105), inside note B
        #expect(blue.b > 0.95 && blue.r < 0.88 && blue.g > 0.85 && blue.b - blue.r > 0.1, "B is blue")
        #expect(pixels.isWhite(5, 5), "paper in the margin")
        #expect(pixels.isWhite(340, 40), "paper above the line")
        #expect(Self.isMarked(pixels, 340, 100), "the line, halfway between the notes")
        #expect(!Self.isMarked(pixels, 200, 100), "but not inside a note: it stops at the edge")
        #expect(pixels.rep.colorAt(x: 5, y: 5)?.alphaComponent == 1, "opaque")
    }

    @Test func aMovedNoteTakesItsLineAndItsColourWithIt() throws {
        var (board, _, b, _) = Self.pair()
        board.move(b.id, to: CGPoint(x: 500, y: 300))           // clip now (60,60)-(740,460)
        let pixels = try #require(CanvasTests.Pixels(BoardRender.png(board, maxEdge: 680)))
        #expect(pixels.height == 400)
        #expect(pixels.rgb(445, 245).b > 0.95, "B at its new place")
        #expect(pixels.isWhite(445, 45), "and gone from the old one")
        #expect(Self.isMarked(pixels, 340, 200), "the line now runs down to it: (400, 260)")
        #expect(pixels.isWhite(340, 100), "and no longer along y = 160")
    }

    @Test func theExportIsTheRightWayUp() throws {
        var board = Board()
        board.addNote("", at: CGPoint(x: 100, y: 100))          // the top
        board.addNote("", at: CGPoint(x: 100, y: 500), colour: .pink)
        let pixels = try #require(CanvasTests.Pixels(BoardRender.png(board, maxEdge: 400)))
        let top = pixels.rgb(100, 40), bottom = pixels.rgb(100, 360)
        #expect(top.b < top.g - 0.15, "yellow near the top")
        #expect(bottom.b > bottom.g && bottom.r > 0.95, "pink near the bottom")
    }

    @Test func aNoteSaysItsWordsAndAnArrowheadMarksTheEnd() throws {
        var board = Board()
        let a = board.addNote("", at: CGPoint(x: 100, y: 100))!
        let b = board.addNote("", at: CGPoint(x: 500, y: 100))!
        board.connect(a.id, b.id, arrow: true)
        let wordless = try #require(CanvasTests.Pixels(BoardRender.png(board, maxEdge: 680)))
        // Ink on a note is the only dark thing inside it.
        func darkCount(_ p: CanvasTests.Pixels, in rect: CGRect) -> Int {
            var n = 0
            for y in Int(rect.minY)..<Int(rect.maxY) { for x in Int(rect.minX)..<Int(rect.maxX) where BoardTests.isMarked(p, x, y) { n += 1 } }
            return n
        }
        let inside = CGRect(x: 41, y: 41, width: 198, height: 118)      // note A in picture pixels
        #expect(darkCount(wordless, in: inside) == 0)
        board.setText(a.id, "Lid snaps on, no screws showing")
        let worded = try #require(CanvasTests.Pixels(BoardRender.png(board, maxEdge: 680)))
        #expect(darkCount(worded, in: inside) > 40, "the words are drawn in ink")
        #expect(darkCount(worded, in: CGRect(x: 241, y: 41, width: 198, height: 118)) > 0, "the line is outside the note")

        // The barb sits behind the tip, off the line, only when there is an arrow.
        func barb(_ p: CanvasTests.Pixels) -> Bool {      // a barb leaves the tip (440, 100) up and back
            (426...436).contains { x in (91...98).contains { Self.isMarked(p, x, $0) } }
        }
        #expect(barb(wordless), "arrowhead near B's edge (x = 440)")
        board.disconnect(board.links[0].id)
        board.connect(a.id, b.id, arrow: false)
        let plain = try #require(CanvasTests.Pixels(BoardRender.png(board, maxEdge: 680)))
        #expect(!barb(plain), "no arrowhead without an arrow")
        #expect(Self.isMarked(plain, 340, 100), "the line itself is still there")
    }

    @Test func aKindNotDrawnYetIsALabelledGreyBoxNotAGap() throws {
        var board = Board()
        var part = BoardItem(kind: .part, x: 100, y: 100, w: 200, h: 120)
        part.name = "Lid"
        board.add(part)
        let pixels = try #require(CanvasTests.Pixels(BoardRender.png(board, maxEdge: 280)))
        let c = pixels.rgb(45, 45)
        #expect(abs(c.r - 0.93) < 0.03 && abs(c.g - c.r) < 0.01 && abs(c.b - c.r) < 0.01, "grey, not paper or a note colour")
    }
}
