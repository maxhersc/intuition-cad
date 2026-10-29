import AppKit
import Foundation
import Testing
@testable import AthenaApp

/// Marks in different views can be linked into one named part, and a mark can
/// be drawn filled or as lines (internal). The agent is told both.
@MainActor
struct BoardMarkPartTests {
    // MARK: how a mark is drawn

    @Test func aMarksPartAndFillAreSavedAndAnOlderMarkStillReads() throws {
        var mark = CanvasElement(kind: .rectangle, points: [CanvasPoint(10, 10), CanvasPoint(80, 60)])
        mark.part = "Lid"
        mark.fill = .lines
        let back = try JSONDecoder().decode(CanvasElement.self, from: JSONEncoder().encode(mark))
        #expect(back == mark && back.partName == "Lid" && back.isInternal)
        // A mark saved before parts existed has neither key, or an old colour one.
        var object = try #require(try JSONSerialization.jsonObject(
            with: JSONEncoder().encode(CanvasElement(kind: .line, points: [CanvasPoint(0, 0), CanvasPoint(50, 0)]))) as? [String: Any])
        object["colour"] = "red"
        let old = try JSONDecoder().decode(CanvasElement.self, from: JSONSerialization.data(withJSONObject: object))
        #expect(old.part == nil && old.fill == nil && !old.isInternal, "a colour from before is ignored")
        var blank = mark
        blank.part = "   "
        #expect(blank.partName == nil, "a name of spaces is no name")
    }

    /// The page's pixels as (r,g,b) 0...255.
    static func pixels(_ marks: [CanvasElement], width: Int = 200, height: Int = 140) throws -> (Int, Int) -> (Int, Int, Int) {
        var page = CanvasDocument(mode: .sketch, width: Double(width), height: Double(height))
        for mark in marks { page.add(mark) }
        let data = try #require(CanvasRender.bitmap(width: Double(width), height: Double(height)) {
            CanvasRender.draw(page, in: $0)
        })
        let rep = try #require(NSBitmapImageRep(data: data))
        return { x, y in
            let c = rep.colorAt(x: x, y: y)!.usingColorSpace(.sRGB)!
            return (Int((c.redComponent * 255).rounded()), Int((c.greenComponent * 255).rounded()),
                    Int((c.blueComponent * 255).rounded()))
        }
    }

    static func white(_ p: (Int, Int, Int)) -> Bool { p.0 > 245 && p.1 > 245 && p.2 > 245 }
    static func dark(_ p: (Int, Int, Int)) -> Bool { p.0 < 140 && p.1 < 140 && p.2 < 140 }

    static func rectangle(_ fill: MarkFill?, at top: Double = 40, part: String? = nil) -> CanvasElement {
        var mark = CanvasElement(kind: .rectangle, points: [CanvasPoint(20, top), CanvasPoint(180, top + 80)])
        mark.fill = fill
        mark.part = part
        return mark
    }

    @Test func aShapeDrawnAsLinesIsHatchedAndDashedInBlackAndAFilledOneIsAnOutline() throws {
        let filled = try Self.pixels([Self.rectangle(nil)])
        #expect(Self.white(filled(100, 80)) && Self.dark(filled(20, 80)), "filled: an outline, nothing inside")
        let top = (22..<178).map { filled($0, 40) }
        #expect(top.allSatisfy { !Self.white($0) }, "a solid outline has no gaps")
        let lines = try Self.pixels([Self.rectangle(.lines)])
        let row = (30..<170).map { lines($0, 80) }
        #expect(row.contains(where: Self.white) && row.contains(where: Self.dark), "hatched: black lines with paper between")
        let dashed = (20..<180).map { lines($0, 40) }
        #expect(dashed.contains(where: Self.white) && dashed.contains(where: Self.dark), "a dashed outline")
        // Lines on a line and on an ellipse.
        var line = CanvasElement(kind: .line, points: [CanvasPoint(10, 20), CanvasPoint(190, 20)])
        let solid = try Self.pixels([line])
        line.fill = .lines
        let dash = try Self.pixels([line])
        #expect((20..<180).allSatisfy { Self.dark(solid($0, 20)) })
        #expect((20..<180).map { dash($0, 20) }.contains(where: Self.white))
        var ellipse = CanvasElement(kind: .ellipse, points: [CanvasPoint(30, 20), CanvasPoint(170, 120)])
        ellipse.fill = .lines
        let hatched = try Self.pixels([ellipse])
        #expect(Self.white(hatched(33, 25)) && (60..<140).map { hatched($0, 70) }.contains(where: Self.dark))
    }

    @Test func aLinkedPartsNameIsWrittenOnItsFirstMarkOnlyAndOnThePage() throws {
        let one = try Self.pixels([Self.rectangle(nil, at: 40, part: "Lid")], height: 160)
        let tagged = (22..<80).flatMap { x in (22..<38).map { one(x, $0) } }.contains(where: Self.dark)
        #expect(tagged, "a tag above the mark's top left")
        let none = try Self.pixels([Self.rectangle(nil, at: 40)], height: 160)
        let bare = (22..<80).flatMap { x in (22..<38).map { none(x, $0) } }.allSatisfy(Self.white)
        #expect(bare, "no part, no tag")
        // Two marks of one name: the tag is on the first, not the second.
        let two = try Self.pixels([Self.rectangle(nil, at: 30, part: "Lid"), Self.rectangle(nil, at: 150, part: "Lid")],
                                  height: 260)
        let aboveSecond = (22..<80).flatMap { x in (128..<146).map { two(x, $0) } }.allSatisfy(Self.white)
        let aboveFirst = (22..<80).flatMap { x in (12..<27).map { two(x, $0) } }.contains(where: Self.dark)
        #expect(aboveSecond, "none above the second")
        #expect(aboveFirst, "one above the first")
    }

    // MARK: a part's name keeps clear of the words on the page

    static let pageRect = CGRect(x: 0, y: 0, width: 400, height: 300)

    static func part(_ name: String, from a: (Double, Double), to b: (Double, Double)) -> CanvasElement {
        var mark = CanvasElement(kind: .rectangle, points: [CanvasPoint(a.0, a.1), CanvasPoint(b.0, b.1)])
        mark.part = name
        return mark
    }

    static func tag(_ mark: CanvasElement, in document: CanvasDocument, avoiding extra: [CGRect] = []) throws -> CGRect {
        try #require(CanvasRender.partTagFrame(mark.partName ?? "", for: mark, page: pageRect,
                                               avoiding: CanvasRender.wordBoxes(document) + extra))
    }

    @Test func aPartsNameIsNotWrittenOverAMeasurement() throws {
        // A dimension runs along the top of the Lid, its value just where the
        // name would go; the name goes somewhere else.
        let lid = Self.part("Lid", from: (20, 60), to: (180, 140))
        var width = CanvasElement(kind: .dimension, points: [CanvasPoint(20, 62), CanvasPoint(100, 62)])
        width.text = "40 mm"
        var document = CanvasDocument(mode: .sketch, width: 400, height: 300)
        document.add(lid)
        document.add(width)
        let label = try #require(CanvasRender.wordBoxes(document).first)
        let naive = try #require(CanvasRender.partTagFrame("Lid", for: lid, page: Self.pageRect, avoiding: []))
        #expect(naive.intersects(label), "with nothing to avoid the name would sit on the value: \(naive) \(label)")
        let placed = try Self.tag(lid, in: document)
        #expect(!placed.intersects(label) && Self.pageRect.contains(placed), "kept clear of it, on the page: \(placed)")
        // The value of a dimension on a view of the part (no text given) is what it measures.
        var measured = CanvasDocument(mode: .annotate, width: 400, height: 300)
        measured.millimetresPerPoint = 0.5
        var span = CanvasElement(kind: .dimension, points: [CanvasPoint(20, 62), CanvasPoint(100, 62)])
        span.text = ""
        measured.add(lid)
        measured.add(span)
        let box = try #require(CanvasRender.wordBoxes(measured).first)
        #expect(box.width > 40, "the measured value (\(span.dimensionLabel(0.5))) is a box: \(box)")
        let beside = try Self.tag(lid, in: measured)
        #expect(!beside.intersects(box))
        // And what is drawn: the value is still readable in the picture.
        let data = try #require(CanvasRender.bitmap(width: 400, height: 300) { CanvasRender.draw(document, in: $0) })
        let rep = try #require(NSBitmapImageRep(data: data))
        var inkInLabel = false
        for x in Int(label.minX)..<Int(label.maxX) {
            for y in Int(label.minY)..<Int(label.maxY) {
                if let c = rep.colorAt(x: x, y: y)?.usingColorSpace(.sRGB), c.redComponent < 0.4 { inkInLabel = true }
            }
        }
        #expect(inkInLabel, "the measurement is not covered")
    }

    @Test func aPartsNameKeepsClearOfTextBoxesAndOfOtherNamesAndStaysOnThePage() throws {
        let lid = Self.part("Lid", from: (20, 60), to: (180, 140))
        var note = CanvasElement(kind: .text, points: [CanvasPoint(20, 36)])
        note.text = "vent here"
        var document = CanvasDocument(mode: .sketch, width: 400, height: 300)
        document.add(lid)
        document.add(note)
        let words = try #require(CanvasRender.wordBoxes(document).first)
        let clear = try Self.tag(lid, in: document)
        #expect(words.width > 40 && !clear.intersects(words), "not over a text box: \(words)")

        // Through the page itself: one name per part, on its first mark, clear of the words and of each other.
        var drawn = CanvasDocument(mode: .sketch, width: 400, height: 300)
        let lidAgain = Self.part("Lid", from: (20, 60), to: (180, 140))
        let caseMark = Self.part("Case", from: (20, 60), to: (180, 140))
        var value = CanvasElement(kind: .dimension, points: [CanvasPoint(20, 62), CanvasPoint(100, 62)])
        value.text = "40 mm"
        for mark in [lidAgain, caseMark, Self.part("Lid", from: (220, 200), to: (300, 260)), value] { drawn.add(mark) }
        let tags = CanvasRender.partTags(drawn)
        #expect(tags.count == 2 && tags[lidAgain.id]?.name == "Lid" && tags[caseMark.id]?.name == "Case",
                "one per part, on the first mark: \(tags.values.map(\.name))")
        let lidTag = try #require(tags[lidAgain.id]).frame, caseTag = try #require(tags[caseMark.id]).frame
        let valueBox = try #require(CanvasRender.wordBoxes(drawn).first)
        #expect(!lidTag.intersects(caseTag) && !lidTag.intersects(valueBox) && !caseTag.intersects(valueBox),
                "none over another or over the value: \(lidTag) \(caseTag) \(valueBox)")

        // Two parts whose marks start at the same corner: the second name moves.
        let case1 = Self.part("Case", from: (20, 60), to: (180, 140))
        let first = try Self.tag(lid, in: CanvasDocument(mode: .sketch, width: 400, height: 300))
        let second = try Self.tag(case1, in: CanvasDocument(mode: .sketch, width: 400, height: 300), avoiding: [first])
        #expect(!first.intersects(second), "two names, two places: \(first) \(second)")

        // At the page's edges the name stays inside it; with no room anywhere it is still written.
        let corner = Self.part("Battery", from: (0, 0), to: (60, 40))
        let top = try Self.tag(corner, in: CanvasDocument(mode: .sketch, width: 400, height: 300))
        #expect(Self.pageRect.contains(top), "\(top)")
        let right = Self.part("Port", from: (330, 100), to: (399, 160))
        let edge = try Self.tag(right, in: CanvasDocument(mode: .sketch, width: 400, height: 300))
        #expect(Self.pageRect.contains(edge), "\(edge)")
        let crowded = try Self.tag(lid, in: CanvasDocument(mode: .sketch, width: 400, height: 300), avoiding: [Self.pageRect])
        #expect(Self.pageRect.contains(crowded), "nowhere free: still written, on the page")
        var empty = lid
        empty.points = []
        #expect(CanvasRender.partTagFrame("Lid", for: empty, page: Self.pageRect, avoiding: []) == nil)
    }

    // MARK: words that lie over each other: a click brings one to the top

    /// A 120 x 80 page so crowded that a part's name has nowhere clear to go: a
    /// wide measurement over the lid's top and two wide text boxes under it. The
    /// name falls back to its first place, which is under the measurement's value.
    static func crowded() -> (document: CanvasDocument, lid: CanvasElement, dimension: CanvasElement) {
        var document = CanvasDocument(mode: .sketch, width: 120, height: 80)
        let lid = Self.part("Lid", from: (20, 34), to: (100, 56))
        var dimension = CanvasElement(kind: .dimension, points: [CanvasPoint(20, 36), CanvasPoint(100, 36)])
        dimension.text = "WWWWWWWWWWWW"
        var low = CanvasElement(kind: .text, points: [CanvasPoint(0, 58)])
        low.text = "WWWWWWWWWWWW"
        var middle = CanvasElement(kind: .text, points: [CanvasPoint(0, 38)])
        middle.text = "WWWWWWWWWWWW"
        for mark in [lid, dimension, low, middle] { document.add(mark) }
        return (document, lid, dimension)
    }

    /// The middle of where the name and the measurement's value lie over each other.
    static func overlap(_ document: CanvasDocument, _ lid: CanvasElement, _ dimension: CanvasElement) throws -> CGPoint {
        let tag = try #require(CanvasRender.labelFrame(.tag(lid.id), in: document))
        let value = try #require(CanvasRender.labelFrame(.dimension(dimension.id), in: document))
        let both = tag.intersection(value)
        #expect(!both.isNull && both.width > 5 && both.height > 5, "the page is made so they overlap: \(tag) \(value)")
        return CGPoint(x: both.midX, y: both.midY)
    }

    @Test func theLabelsAreDrawnBottomUpAndTheClickedOneIsLast() throws {
        var (document, lid, dimension) = Self.crowded()
        #expect(CanvasRender.labelOrder(document) == [.dimension(dimension.id), .tag(lid.id)], "measurements, then names")
        let here = try Self.overlap(document, lid, dimension)
        #expect(CanvasRender.labelAt(here, in: document) == .tag(lid.id), "the name is on top where they overlap")
        document.raisedLabel = dimension.id
        #expect(CanvasRender.labelOrder(document) == [.tag(lid.id), .dimension(dimension.id)])
        #expect(CanvasRender.labelAt(here, in: document) == .dimension(dimension.id), "now the measurement is")
        document.raisedLabel = lid.id
        #expect(CanvasRender.labelOrder(document) == [.dimension(dimension.id), .tag(lid.id)])
        document.raisedLabel = UUID()
        #expect(CanvasRender.labelOrder(document) == [.dimension(dimension.id), .tag(lid.id)], "a stale one changes nothing")
        document.raisedLabel = nil
        document.hiddenTag = lid.id
        #expect(CanvasRender.labelOrder(document) == [.dimension(dimension.id)], "a name being typed in is left out")
        #expect(CanvasRender.labelAt(CGPoint(x: 1000, y: 1000), in: document) == nil)
    }

    @Test func theTopLabelIsWhatIsDrawnOverTheOther() throws {
        var (document, lid, dimension) = Self.crowded()
        let here = try Self.overlap(document, lid, dimension)
        let region = CGRect(x: here.x - 4, y: here.y - 4, width: 8, height: 8)
        func look(_ doc: CanvasDocument) throws -> [Int] {
            let data = try #require(CanvasRender.bitmap(width: 120, height: 80) { CanvasRender.draw(doc, in: $0) })
            let rep = try #require(NSBitmapImageRep(data: data))
            var out: [Int] = []
            for x in Int(region.minX)..<Int(region.maxX) {
                for y in Int(region.minY)..<Int(region.maxY) {
                    let c = rep.colorAt(x: x, y: y)!.usingColorSpace(.sRGB)!
                    out.append(Int(c.redComponent * 255))
                }
            }
            return out
        }
        let nameOnTop = try look(document)
        document.raisedLabel = dimension.id
        let valueOnTop = try look(document)
        #expect(nameOnTop != valueOnTop, "which one is drawn last shows")
        if let dir = ProcessInfo.processInfo.environment["ATHENA_BOARD_PNG"] {
            for (name, doc) in [("labels-name-on-top", Self.crowded().document), ("labels-value-on-top", document)] {
                var big = doc
                big.raisedLabel = name == "labels-name-on-top" ? nil : dimension.id
                if let data = CanvasRender.bitmap(width: 120 * 4, height: 80 * 4, { context in
                    context.scaleBy(x: 4, y: 4)
                    CanvasRender.draw(big, in: context)
                }) { try data.write(to: URL(fileURLWithPath: dir).appendingPathComponent("\(name).png")) }
            }
        }
    }

    /// A board with that page as a view at (100,100), and a second view "Top" with another mark of the Lid.
    static func crowdedEditor() throws -> (editor: BoardEditor, view: BoardItem, other: BoardItem, lid: CanvasElement,
                                           dimension: CanvasElement, far: CanvasElement) {
        var board = Board()
        let first = board.addView("Front", at: CGPoint(x: 100, y: 100), size: CGSize(width: 120, height: 80))
        let second = board.addView("Top", at: CGPoint(x: 400, y: 100), size: CGSize(width: 120, height: 80))
        let view = try #require(first), other = try #require(second)
        let (document, lid, dimension) = Self.crowded()
        board.sketch(view.id) { page in
            for mark in document.elements { page.add(mark) }
            return true
        }
        let far = Self.part("Lid", from: (20, 20), to: (60, 50))
        board.sketch(other.id) { $0.add(far) }
        var editor = BoardEditor(board: board)
        editor.snapping = false
        return (editor, view, other, lid, dimension, far)
    }

    @Test func clickingANameOrAMeasurementBringsItToTheTopAndSelectsItsMark() throws {
        var (editor, view, _, lid, dimension, _) = try Self.crowdedEditor()
        let sketch = try #require(editor.board.item(view.id)?.sketch)
        let here = try Self.overlap(sketch, lid, dimension)
        let at = CGPoint(x: view.x + here.x, y: view.y + here.y)
        let stepsBefore = BoardEditorTests.steps(editor.board)
        BoardEditorTests.click(&editor, at.x, at.y)
        #expect(editor.selectedElement?.element.id == lid.id && editor.raised[view.id] == lid.id, "the name was on top: it is picked")
        // The visible part of the measurement's value, away from the name.
        let value = try #require(CanvasRender.labelFrame(.dimension(dimension.id), in: sketch))
        let tag = try #require(CanvasRender.labelFrame(.tag(lid.id), in: sketch))
        let clear = CGPoint(x: min(value.maxX, 120) - 6, y: value.midY)
        #expect(value.contains(clear) && !tag.contains(clear))
        BoardEditorTests.click(&editor, view.x + clear.x, view.y + clear.y)
        #expect(editor.selectedElement?.element.id == dimension.id && editor.raised[view.id] == dimension.id)
        #expect(editor.shown.item(view.id)?.sketch?.raisedLabel == dimension.id, "and it is what is drawn last")
        #expect(editor.board.item(view.id)?.sketch?.raisedLabel == nil, "drawn that way only: nothing in the board changed")
        BoardEditorTests.click(&editor, at.x, at.y)
        #expect(editor.selectedElement?.element.id == dimension.id, "now the measurement is on top where they overlap")
        #expect(BoardEditorTests.steps(editor.board) == stepsBefore, "raising is no undo step")
    }

    // MARK: renaming a part on its name

    @Test func aDoubleClickOnANameTypesInItAndRenamesThePartEverywhere() throws {
        var (editor, view, other, lid, dimension, far) = try Self.crowdedEditor()
        // Link the two lids, so renaming has two marks to rename.
        BoardEditorTests.click(&editor, 100 + 20, 100 + 45)
        editor.startLinking()
        BoardEditorTests.click(&editor, 400 + 20, 100 + 35)
        #expect(editor.board.item(other.id)?.sketch?.element(far.id)?.partName == "Lid")
        let sketch = try #require(editor.board.item(view.id)?.sketch)
        let tag = try #require(CanvasRender.labelFrame(.tag(lid.id), in: sketch))
        let onTag = CGPoint(x: view.x + tag.minX + 3, y: view.y + tag.midY)
        BoardEditorTests.click(&editor, onTag.x, onTag.y, count: 2)
        guard case .partName(let viewID, let id)? = editor.editing else {
            Issue.record("a double-click on a name should type in it: \(String(describing: editor.editing))")
            return
        }
        #expect(viewID == view.id && id == lid.id && editor.editText == "Lid")
        #expect(editor.editingTag?.frame == tag, "the field goes where the tag is")
        #expect(editor.shown.item(view.id)?.sketch?.hiddenTag == lid.id, "and the tag itself is left out")
        let before = BoardEditorTests.steps(editor.board)
        editor.editText = "Cover"
        editor.commitEditing()
        #expect(editor.editing == nil)
        #expect(editor.board.item(view.id)?.sketch?.element(lid.id)?.partName == "Cover"
                && editor.board.item(other.id)?.sketch?.element(far.id)?.partName == "Cover", "every mark of the part")
        #expect(BoardEditorTests.steps(editor.board) == before + 1, "one step")
        #expect(editor.shown.item(view.id)?.sketch?.hiddenTag == nil)

        // Escape throws the typing away; an empty name lets this mark go.
        editor.beginEditingPartName(element: lid.id, in: view.id)
        editor.editText = "Nope"
        editor.cancelEditing()
        #expect(editor.editing == nil && editor.board.item(view.id)?.sketch?.element(lid.id)?.partName == "Cover")
        editor.beginEditingPartName(element: lid.id, in: view.id)
        editor.editText = "  "
        editor.commitEditing()
        #expect(editor.board.item(view.id)?.sketch?.element(lid.id)?.partName == nil
                && editor.board.item(other.id)?.sketch?.element(far.id)?.partName == "Cover")
        // A mark with no name has none to type in.
        editor.beginEditingPartName(element: lid.id, in: view.id)
        #expect(editor.editing == nil)
    }

    @Test func aDoubleClickOnAMeasurementStillTypesInItsValueAndTheNameFieldIsWiredIn() throws {
        var (editor, view, _, lid, dimension, _) = try Self.crowdedEditor()
        let sketch = try #require(editor.board.item(view.id)?.sketch)
        let value = try #require(CanvasRender.labelFrame(.dimension(dimension.id), in: sketch))
        let tag = try #require(CanvasRender.labelFrame(.tag(lid.id), in: sketch))
        let clear = CGPoint(x: min(value.maxX, 120) - 6, y: value.midY)
        #expect(!tag.contains(clear))
        BoardEditorTests.click(&editor, view.x + clear.x, view.y + clear.y, count: 2)
        #expect(editor.editingElement?.element.id == dimension.id, "a double-click on a value types in the value")
        let source = try String(contentsOf: URL(fileURLWithPath: #filePath).deletingLastPathComponent()
            .deletingLastPathComponent().deletingLastPathComponent()
            .appendingPathComponent("Sources/AthenaApp/BoardView.swift"), encoding: .utf8)
        #expect(source.contains("if let tag = editor.editingTag { partNameField(tag.frame, in: tag.view) }"))
        #expect(source.contains("TextField(\"Part name\""))
    }

    // MARK: linking in the editor

    static let page = CGSize(width: 400, height: 300)

    /// Front at (100,100) with a rectangle A, Top at (600,100) with a rectangle B
    /// and an ellipse C; a board point is a page point plus the view's corner.
    static func editor() -> (editor: BoardEditor, front: BoardItem, top: BoardItem, a: CanvasElement, b: CanvasElement, c: CanvasElement) {
        var board = Board()
        let front = board.addView("Front", at: CGPoint(x: 100, y: 100))!
        let top = board.addView("Top", at: CGPoint(x: 600, y: 100))!
        let a = CanvasElement(kind: .rectangle, points: [CanvasPoint(50, 50), CanvasPoint(150, 120)])
        let b = CanvasElement(kind: .rectangle, points: [CanvasPoint(60, 60), CanvasPoint(180, 140)])
        let c = CanvasElement(kind: .ellipse, points: [CanvasPoint(200, 150), CanvasPoint(300, 220)])
        board.sketch(front.id) { $0.add(a) }
        board.sketch(top.id) { page in
            page.add(b)
            return page.add(c)
        }
        var editor = BoardEditor(board: board)
        editor.snapping = false
        return (editor, front, top, a, b, c)
    }

    /// Where to press to hit *mark*: the middle of its left side, on the board.
    static func edge(_ mark: CanvasElement, in view: BoardItem) -> CGPoint {
        let xs = mark.points.map(\.x), ys = mark.points.map(\.y)
        return CGPoint(x: view.x + xs.min()!, y: view.y + (ys.min()! + ys.max()!) / 2)
    }

    static func click(_ editor: inout BoardEditor, _ mark: CanvasElement, in view: BoardItem) {
        let p = edge(mark, in: view)
        BoardEditorTests.click(&editor, p.x, p.y)
    }

    static func part(_ editor: BoardEditor, _ view: BoardItem, _ mark: CanvasElement) -> String? {
        editor.board.item(view.id)?.sketch?.element(mark.id)?.partName
    }

    @Test func selectingAMarkThenLinkToThenClickingAMarkInAnotherViewMakesThemOnePart() throws {
        var (editor, front, top, a, b, c) = Self.editor()
        Self.click(&editor, a, in: front)
        #expect(editor.selectedElement?.element.id == a.id)
        let before = BoardEditorTests.steps(editor.board)
        let started = editor.startLinking()
        #expect(started && editor.linkingFrom?.id == a.id)
        Self.click(&editor, b, in: top)
        #expect(Self.part(editor, front, a) == "Part 1" && Self.part(editor, top, b) == "Part 1", "a new part, named for now")
        #expect(Self.part(editor, top, c) == nil && editor.linkingFrom == nil)
        #expect(editor.selectedElement?.element.id == b.id && editor.namingPart, "the name field takes the focus")
        #expect(BoardEditorTests.steps(editor.board) == before + 1, "ONE undo step for both marks")
        editor.undo()
        #expect(Self.part(editor, front, a) == nil && Self.part(editor, top, b) == nil)
        editor.redo()

        // A third mark joins the part it is linked to.
        Self.click(&editor, c, in: top)
        editor.startLinking()
        Self.click(&editor, a, in: front)
        #expect(Self.part(editor, top, c) == "Part 1" && editor.partNames == ["Part 1"])
        #expect(editor.marks(ofPart: "Part 1").count == 3)
        #expect(editor.nextPartName == "Part 2")
    }

    @Test func linkingTwoPartsMergesThemUnderTheFirstsNameAndAClickElsewhereLetsItGo() throws {
        var (editor, front, top, a, b, c) = Self.editor()
        // A and B are "Lid"; C is "Base".
        Self.click(&editor, a, in: front)
        editor.namePart("Lid")
        Self.click(&editor, c, in: top)
        editor.namePart("Base")
        Self.click(&editor, b, in: top)
        editor.namePart("Lid")
        #expect(Self.part(editor, front, a) == "Lid" && Self.part(editor, top, b) == "Lid" && Self.part(editor, top, c) == "Base")
        Self.click(&editor, c, in: top)
        editor.startLinking()
        Self.click(&editor, a, in: front)
        #expect(Self.part(editor, top, c) == "Base", "the one linking from keeps its name")
        #expect(Self.part(editor, front, a) == "Base" && Self.part(editor, top, b) == "Base",
                "and the part it joined comes with it: \(editor.partNames)")

        // Nothing under the press, the same mark, or Escape: no link.
        (editor, front, top, a, b, c) = Self.editor()
        Self.click(&editor, a, in: front)
        editor.startLinking()
        BoardEditorTests.click(&editor, 900, 600)
        #expect(editor.linkingFrom == nil && editor.partNames.isEmpty, "a click on nothing lets it go")
        editor.startLinking()
        Self.click(&editor, a, in: front)
        #expect(editor.linkingFrom == nil && editor.partNames.isEmpty, "the same mark is not another")
        editor.startLinking()
        editor.escape()
        #expect(editor.linkingFrom == nil && editor.selectedElement?.element.id == a.id, "Escape lets it go and keeps the mark")
        var none = BoardEditor()
        let nothing = none.startLinking()
        #expect(!nothing, "nothing selected: nothing to link")
    }

    @Test func namingAPartRenamesItEverywhereAnUnnamedMarkJoinsAndAnEmptyNameLetsGo() throws {
        var (editor, front, top, a, b, _) = Self.editor()
        Self.click(&editor, a, in: front)
        editor.startLinking()
        Self.click(&editor, b, in: top)
        let before = BoardEditorTests.steps(editor.board)
        let renamed = editor.namePart("  Lid\nlatch ")
        #expect(renamed && Self.part(editor, front, a) == "Lid latch" && Self.part(editor, top, b) == "Lid latch")
        #expect(BoardEditorTests.steps(editor.board) == before + 1, "one step for every mark")
        let same = editor.namePart("Lid latch")
        #expect(!same, "the same name changes nothing")
        let long = editor.namePart(String(repeating: "w", count: 60))
        #expect(long && Self.part(editor, top, b)?.count == 24)
        // An unnamed mark given a name that exists joins that part.
        Self.click(&editor, a, in: front)
        editor.unlinkSelectedMark()
        #expect(Self.part(editor, front, a) == nil && Self.part(editor, top, b) != nil, "unlinked: the others stay linked")
        let joined = editor.namePart(String(repeating: "w", count: 24))
        #expect(joined && Self.part(editor, front, a) == Self.part(editor, top, b), "typing the same name links it")
        let empty = editor.namePart("  ")
        #expect(empty && Self.part(editor, front, a) == nil && Self.part(editor, top, b) != nil, "an empty name lets this mark go")
        #expect(BoardEditor.cleanPartName("a\nb  ") == "a b")
    }

    @Test func aLinkMadeInAFullWindowViewSurvivesLeavingItToReachTheOtherView() throws {
        var (editor, front, top, a, b, _) = Self.editor()
        editor.fit(in: CGSize(width: 1180, height: 780))
        let at = editor.viewport.toScreen(CGPoint(x: front.x + 340, y: front.y + 40))     // paper, away from the mark
        BoardEditorTests.click(&editor, at.x, at.y, count: 2)
        #expect(editor.focused == front.id)
        let p = editor.viewport.toScreen(Self.edge(a, in: front))
        BoardEditorTests.click(&editor, p.x, p.y)
        editor.startLinking()
        editor.unfocus()
        #expect(editor.focused == nil && editor.linkingFrom?.id == a.id, "the link waits while the view is put back")
        let q = editor.viewport.toScreen(Self.edge(b, in: top))
        BoardEditorTests.click(&editor, q.x, q.y)
        #expect(Self.part(editor, front, a) != nil && Self.part(editor, top, b) == Self.part(editor, front, a))

        // While a view fills the window only its marks are the part's to show.
        let name = try #require(Self.part(editor, front, a))
        #expect(editor.marks(ofPart: name).count == 2)
        let again = editor.viewport.toScreen(CGPoint(x: front.x + 340, y: front.y + 40))
        BoardEditorTests.click(&editor, again.x, again.y, count: 2)
        #expect(editor.focused == front.id)
        let shown = editor.marks(ofPart: name)
        #expect(shown.count == 1 && shown[0].view.id == front.id, "the other view is not on screen, so its mark is not shown")
    }

    // MARK: how the next marks are drawn

    @Test func theFillInHandIsGivenToTheNextMarksAndASelectedMarkIsChangedInOneStep() throws {
        var (editor, front, _, a, _, _) = Self.editor()
        editor.setTool(.rectangle)
        editor.setMarkFill(.lines)
        for tool in [BoardTool.pen, .line, .rectangle, .ellipse, .arrow, .dimension] {
            editor.setTool(tool)
            BoardDrawingTests.stroke(&editor, from: CGPoint(x: 350, y: 300), to: CGPoint(x: 450, y: 380))
        }
        let drawn = try #require(editor.board.item(front.id)?.sketch?.elements.dropFirst())
        #expect(drawn.count == 6 && drawn.allSatisfy { $0.fill == .lines }, "\(drawn.map(\.kind))")
        editor.setMarkFill(.filled)
        editor.setTool(.rectangle)
        BoardDrawingTests.stroke(&editor, from: CGPoint(x: 350, y: 300), to: CGPoint(x: 450, y: 380))
        #expect(editor.board.item(front.id)?.sketch?.elements.last?.fill == nil, "filled draws what it always did")

        editor.setTool(.select)
        Self.click(&editor, a, in: front)
        let steps = BoardEditorTests.steps(editor.board)
        let changed = editor.setMarkFill(.lines)
        #expect(changed && editor.board.item(front.id)?.sketch?.element(a.id)?.fill == .lines && editor.shownFill == .lines)
        #expect(BoardEditorTests.steps(editor.board) == steps + 1)
        let same = editor.setMarkFill(.lines)
        #expect(!same, "the same fill is no step")
    }

    @Test func thePaletteShowsForADrawingToolAMarkOrALinkAndHasTheControls() throws {
        var (editor, front, _, a, _, _) = Self.editor()
        #expect(!MarkPalette.shows(for: editor))
        editor.setTool(.pen)
        #expect(MarkPalette.shows(for: editor))
        editor.setTool(.eraser)
        #expect(!MarkPalette.shows(for: editor), "the eraser has none")
        editor.setTool(.select)
        Self.click(&editor, a, in: front)
        #expect(MarkPalette.shows(for: editor))
        editor.startLinking()
        #expect(MarkPalette.shows(for: editor))
        let source = try String(contentsOf: URL(fileURLWithPath: #filePath).deletingLastPathComponent()
            .deletingLastPathComponent().deletingLastPathComponent()
            .appendingPathComponent("Sources/AthenaApp/BoardView.swift"), encoding: .utf8)
        #expect(source.contains("if MarkPalette.shows(for: editor) {\n                MarkPalette(editor: $editor)"))
        #expect(source.contains("TextField(\"Name this part\"") && source.contains("Label(\"Link to…\"")
                && source.contains("Button(\"Unlink\")") && source.contains("MarkFill.allCases"))
        #expect(!source.contains("MarkColour"), "the colours are gone")
    }

    // MARK: what the agent is told

    @Test func theLinkedPartsGoToTheAgentAndTheDigestSaysWhichMarksAreOnePart() throws {
        var (editor, front, top, a, b, c) = Self.editor()
        Self.click(&editor, a, in: front)
        editor.namePart("Lid")
        Self.click(&editor, b, in: top)
        editor.namePart("Lid")
        Self.click(&editor, c, in: top)
        editor.namePart("Battery")
        editor.setMarkFill(.lines)            // C, selected, is drawn as lines
        BoardEditorTests.click(&editor, 900, 600)
        editor.board.sketch(front.id) { page in
            var plain = CanvasElement(kind: .line, points: [CanvasPoint(10, 10), CanvasPoint(90, 10)])
            plain.fill = .lines
            return page.add(plain)
        }
        let wire = try BoardSendTests.sent(editor.board)
        let items = try #require(wire["items"] as? [[String: Any]])
        let frontEntries = try #require(items.first { ($0["title"] as? String) == "Front" }?["linked"] as? [[String: Any]])
        #expect(frontEntries.count == 2 && frontEntries.contains { ($0["part"] as? String) == "Lid" && ($0["style"] as? String) == "fill" },
                "the lid, and the internal line linked to nothing: \(frontEntries)")
        #expect(frontEntries.contains { ($0["part"] as? String) == "" && ($0["style"] as? String) == "lines" })
        let topEntries = try #require(items.first { ($0["title"] as? String) == "Top" }?["linked"] as? [[String: Any]])
        let battery = try #require(topEntries.first { ($0["part"] as? String) == "Battery" })
        #expect((battery["style"] as? String) == "lines" && (battery["marks"] as? [String]) == ["ellipse"] && (battery["count"] as? Int) == 1)
        #expect(Board.linkedEntries([CanvasElement(kind: .line, points: [CanvasPoint(0, 0), CanvasPoint(9, 9)])]).isEmpty,
                "nothing linked, nothing sent")
        let digest = try #require(try BoardSendTests.python(wire)["digest"] as? String)
        #expect(digest.contains("marks with the SAME name are the SAME part of the design, in every drawing"), "\(digest)")
        #expect(digest.contains("Lid: D1 \"Front\" (filled: rectangle); D2 \"Top\" (filled: rectangle)"), "\(digest)")
        #expect(digest.contains("Battery: D2 \"Top\" (as lines, internal: ellipse)"), "\(digest)")
    }

    @Test func theWindowShowsTheLinkedPartsWithTheirNamesAndThePartnersOfTheSelectedOne() throws {
        var (editor, front, top, a, b, _) = Self.editor()
        Self.click(&editor, a, in: front)
        editor.namePart("Lid")
        Self.click(&editor, b, in: top)
        editor.namePart("Lid")
        editor.board.sketch(top.id) { page in
            var inside = CanvasElement(kind: .ellipse, points: [CanvasPoint(80, 80), CanvasPoint(150, 120)])
            inside.fill = .lines
            // A measurement along the lid's top edge, where its name would go.
            var width = CanvasElement(kind: .dimension, points: [CanvasPoint(60, 62), CanvasPoint(180, 62)])
            width.text = "60 mm"
            page.add(width)
            return page.add(inside)
        }
        Self.click(&editor, a, in: front)
        editor.fit(in: CGSize(width: 1180, height: 780))
        _ = try #require(BoardWindowRenderTests.render(editor, as: "board-parts-light"))
        _ = try #require(BoardWindowRenderTests.render(editor, as: "board-parts-dark", dark: true))
        if let dir = ProcessInfo.processInfo.environment["ATHENA_BOARD_PNG"], let png = BoardRender.png(editor.board) {
            try png.write(to: URL(fileURLWithPath: dir).appendingPathComponent("board-parts-export.png"))
        }
    }
}
