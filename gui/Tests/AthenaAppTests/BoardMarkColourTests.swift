import AppKit
import Foundation
import Testing
@testable import AthenaApp

/// A mark can be given one of Apple's colours (which part it is: the same
/// colour is the same part, in every view) and drawn filled or as lines (which
/// is internal). The agent is told both.
@MainActor
struct BoardMarkColourTests {
    // MARK: the colours

    @Test func thereAreAppleSystemColoursByNameAndTheAgentSideHasTheSameList() throws {
        let names = MarkColour.allCases.map(\.rawValue)
        #expect(names == ["red", "orange", "yellow", "green", "mint", "teal", "cyan", "blue", "indigo",
                          "purple", "pink", "brown", "gray"])
        let python = try String(contentsOf: URL(fileURLWithPath: #filePath).deletingLastPathComponent()
            .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
            .appendingPathComponent("board.py"), encoding: .utf8)
        let listed = "MARK_COLOURS = (" + names.map { "\"\($0)\"" }.joined(separator: ", ")
        let flat = python.replacingOccurrences(of: ",\n                ", with: ", ")
        #expect(flat.contains(listed), "board.py's MARK_COLOURS is this list, in this order")
        let red = MarkColour.red.cgColor.components!, blue = MarkColour.blue.cgColor.components!
        #expect(abs(red[0] - 1) < 0.001 && abs(red[1] - 59.0 / 255) < 0.001 && abs(red[2] - 48.0 / 255) < 0.001, "Apple's red")
        #expect(abs(blue[0] - 0) < 0.001 && abs(blue[1] - 122.0 / 255) < 0.001 && abs(blue[2] - 1) < 0.001, "Apple's blue")
        let distinct = Set(MarkColour.allCases.map { $0.cgColor.components!.map { ($0 * 255).rounded() } })
        #expect(distinct.count == 13, "no two alike")
        #expect(MarkFill.filled.rawValue == "fill" && MarkFill.lines.rawValue == "lines")
    }

    @Test func aMarksColourAndFillAreSavedAndAnOlderMarkWithoutThemStillReads() throws {
        var mark = CanvasElement(kind: .rectangle, points: [CanvasPoint(10, 10), CanvasPoint(80, 60)])
        mark.colour = .indigo
        mark.fill = .lines
        let data = try JSONEncoder().encode(mark)
        let back = try JSONDecoder().decode(CanvasElement.self, from: data)
        #expect(back == mark && back.colour == .indigo && back.isInternal)
        // A mark saved before colours existed has neither key.
        let plain = CanvasElement(kind: .line, points: [CanvasPoint(0, 0), CanvasPoint(50, 0)])
        var object = try #require(try JSONSerialization.jsonObject(with: JSONEncoder().encode(plain)) as? [String: Any])
        object["colour"] = nil
        object["fill"] = nil
        let old = try JSONDecoder().decode(CanvasElement.self, from: JSONSerialization.data(withJSONObject: object))
        #expect(old.colour == nil && old.fill == nil && !old.isInternal)
    }

    // MARK: how they are drawn

    /// The page's pixels as (r,g,b) 0...255, row by row, top first.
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
    static func reddish(_ p: (Int, Int, Int)) -> Bool { p.0 > 200 && p.1 < 120 && p.2 < 120 }

    static func rectangle(_ colour: MarkColour?, _ fill: MarkFill?) -> CanvasElement {
        var mark = CanvasElement(kind: .rectangle, points: [CanvasPoint(20, 20), CanvasPoint(180, 120)])
        mark.colour = colour
        mark.fill = fill
        return mark
    }

    @Test func aColouredShapeIsFilledInAndAsLinesIsHatchedAndAPlainOneIsAnOutline() throws {
        let plain = try Self.pixels([Self.rectangle(nil, nil)])
        #expect(Self.white(plain(100, 70)) && !Self.white(plain(20, 70)), "an uncoloured rectangle is an outline, as before")
        let filled = try Self.pixels([Self.rectangle(.red, nil)])
        let inside = filled(100, 70)
        #expect(!Self.white(inside) && inside.0 > 230 && inside.1 > 150 && inside.1 < 235, "tinted red inside: \(inside)")
        #expect(Self.reddish(filled(20, 70)), "its outline is the colour, solid")
        let hatched = try Self.pixels([Self.rectangle(.red, .lines)])
        let row = (30..<170).map { hatched($0, 70) }
        #expect(row.contains(where: Self.white) && row.contains { !Self.white($0) },
                "hatched: lines with paper between, not a fill")
        #expect(!(30..<170).allSatisfy { !Self.white(hatched($0, 70)) })
        // The outline of a part drawn as lines is dashed: gaps along the top edge.
        let top = (20..<180).map { hatched($0, 20) }
        #expect(top.contains(where: Self.white) && top.contains(where: Self.reddish), "a dashed outline")
        let solidTop = (22..<178).map { filled($0, 20) }
        #expect(solidTop.allSatisfy { Self.reddish($0) || $0.0 > 200 }, "a solid outline has no gaps")
        #expect(solidTop.allSatisfy { !Self.white($0) })
    }

    @Test func aColouredLineIsDashedWhenInternalAndTheEllipseIsShadedToo() throws {
        func line(_ fill: MarkFill?) -> CanvasElement {
            var mark = CanvasElement(kind: .line, points: [CanvasPoint(10, 50), CanvasPoint(190, 50)])
            mark.colour = .red
            mark.fill = fill
            return mark
        }
        let solid = try Self.pixels([line(nil)]), dashed = try Self.pixels([line(.lines)])
        #expect((20..<180).allSatisfy { Self.reddish(solid($0, 50)) }, "a solid line in the colour")
        let run = (20..<180).map { dashed($0, 50) }
        #expect(run.contains(where: Self.white) && run.contains(where: Self.reddish), "dashed: gaps and dashes")
        var ellipse = CanvasElement(kind: .ellipse, points: [CanvasPoint(30, 20), CanvasPoint(170, 120)])
        ellipse.colour = .blue
        let blue = try Self.pixels([ellipse])
        #expect(!Self.white(blue(100, 70)) && Self.white(blue(33, 25)), "the ellipse is filled, its corners outside it are paper")
        ellipse.fill = .lines
        let hatched = try Self.pixels([ellipse])
        #expect(Self.white(hatched(33, 25)) && (60..<140).map { hatched($0, 70) }.contains(where: Self.white))
    }

    // MARK: in the editor

    static func editor(tool: BoardTool? = nil) -> (editor: BoardEditor, view: BoardItem) {
        var board = Board()
        let view = board.addView("Top", at: CGPoint(x: 100, y: 100))!
        var editor = BoardEditor(board: board)
        editor.snapping = false
        if let tool { editor.setTool(tool) }
        return (editor, view)
    }

    static func draw(_ editor: inout BoardEditor, _ tool: BoardTool) {
        editor.setTool(tool)
        BoardDrawingTests.stroke(&editor, from: CGPoint(x: 150, y: 150), to: CGPoint(x: 300, y: 250))
    }

    @Test func theColourAndFillInHandAreGivenToTheNextMarksOfEveryTool() throws {
        var (editor, view) = Self.editor()
        #expect(editor.markColour == nil && editor.markFill == .filled)
        editor.setTool(.rectangle)
        editor.setMarkColour(.green)
        editor.setMarkFill(.lines)
        for tool in [BoardTool.pen, .line, .rectangle, .ellipse, .arrow, .dimension] {
            Self.draw(&editor, tool)
        }
        let marks = try #require(editor.board.item(view.id)?.sketch?.elements)
        #expect(marks.count == 6 && marks.allSatisfy { $0.colour == .green && $0.fill == .lines }, "\(marks.map(\.kind))")
        // Text too (its colour; the fill does not change how words read).
        editor.setTool(.text)
        BoardEditorTests.click(&editor, 200, 200)
        editor.editText = "vent"
        editor.commitEditing()
        let text = try #require(editor.board.item(view.id)?.sketch?.elements.last)
        #expect(text.kind == .text && text.colour == .green)
        // Back to a plain mark.
        editor.setMarkColour(nil)
        editor.setMarkFill(.filled)
        Self.draw(&editor, .rectangle)
        let plain = try #require(editor.board.item(view.id)?.sketch?.elements.last)
        #expect(plain.colour == nil && plain.fill == nil, "none and filled draws what it always did")
    }

    @Test func aSelectedMarkIsRecolouredInOneStepAndTheChoiceIsKeptForTheNextOnes() throws {
        var (editor, view) = Self.editor(tool: .rectangle)
        BoardDrawingTests.stroke(&editor, from: CGPoint(x: 150, y: 150), to: CGPoint(x: 300, y: 250))
        let drawn = try #require(editor.board.item(view.id)?.sketch?.elements.first)
        BoardEditorTests.click(&editor, 150, 200)                       // select it, on its left edge
        #expect(editor.selectedElement?.element.id == drawn.id && editor.shownColour == nil)
        let before = BoardEditorTests.steps(editor.board)
        let painted = editor.setMarkColour(.orange)
        #expect(painted && editor.board.item(view.id)?.sketch?.element(drawn.id)?.colour == .orange)
        #expect(BoardEditorTests.steps(editor.board) == before + 1 && editor.shownColour == .orange)
        let lined = editor.setMarkFill(.lines)
        #expect(lined && editor.board.item(view.id)?.sketch?.element(drawn.id)?.fill == .lines && editor.shownFill == .lines)
        let again = editor.setMarkColour(.orange)
        #expect(!again, "the same colour changes nothing, so it is not a step")
        editor.undo()
        editor.undo()
        #expect(editor.board.item(view.id)?.sketch?.element(drawn.id)?.colour == nil, "each is one undo step")
        // And what was chosen is what the next mark gets.
        editor.redo()
        editor.redo()
        editor.escape()
        editor.escape()
        Self.draw(&editor, .ellipse)
        let next = try #require(editor.board.item(view.id)?.sketch?.elements.last)
        #expect(next.kind == .ellipse && next.colour == .orange && next.fill == .lines)
    }

    @Test func thePaletteShowsWithADrawingToolOrASelectedMarkAndNotOtherwise() throws {
        var (editor, view) = Self.editor()
        #expect(!MarkPalette.shows(for: editor), "the cursor and nothing selected")
        editor.setTool(.pen)
        #expect(MarkPalette.shows(for: editor))
        editor.setTool(.eraser)
        #expect(!MarkPalette.shows(for: editor), "the eraser has no colour")
        editor.setTool(.select)
        editor.board.sketch(view.id) { $0.add(CanvasElement(kind: .line, points: [CanvasPoint(50, 50), CanvasPoint(150, 50)])) }
        BoardEditorTests.click(&editor, 250, 150)
        #expect(MarkPalette.shows(for: editor), "a mark selected")
        let source = try String(contentsOf: URL(fileURLWithPath: #filePath).deletingLastPathComponent()
            .deletingLastPathComponent().deletingLastPathComponent()
            .appendingPathComponent("Sources/AthenaApp/BoardView.swift"), encoding: .utf8)
        #expect(source.contains("if MarkPalette.shows(for: editor) {\n                MarkPalette(editor: $editor)"))
        #expect(source.contains("ForEach(MarkColour.allCases)") && source.contains("MarkFill.allCases"))
    }

    // MARK: what the agent is told

    @Test func theColoursOfEachViewGoToTheAgentAndTheDigestSaysWhichPartIsWhich() throws {
        var board = Board()
        let front = board.addView("Front", at: .zero)!
        let top = board.addView("Top", at: CGPoint(x: 500, y: 0))!
        func mark(_ kind: CanvasElement.Kind, _ colour: MarkColour?, _ fill: MarkFill?) -> CanvasElement {
            var m = CanvasElement(kind: kind, points: [CanvasPoint(10, 10), CanvasPoint(90, 60)])
            m.colour = colour
            m.fill = fill
            return m
        }
        board.sketch(front.id) { page in
            page.add(mark(.rectangle, .red, nil))
            page.add(mark(.line, .red, nil))
            page.add(mark(.ellipse, .blue, .lines))
            page.add(mark(.line, nil, .lines))
            return page.add(mark(.pen, nil, nil))
        }
        board.sketch(top.id) { page in
            page.add(mark(.ellipse, .red, .lines))
            return page.add(mark(.rectangle, .yellow, nil))
        }
        let wire = try BoardSendTests.sent(board)
        let items = try #require(wire["items"] as? [[String: Any]])
        let frontColours = try #require(items.first { ($0["title"] as? String) == "Front" }?["colours"] as? [[String: Any]])
        #expect(frontColours.count == 3, "red filled, blue lines, and internal with no colour; the plain pen is not one: \(frontColours)")
        let red = try #require(frontColours.first { ($0["colour"] as? String) == "red" })
        #expect((red["style"] as? String) == "fill" && (red["count"] as? Int) == 2 && (red["marks"] as? [String]) == ["line", "rectangle"])
        let blue = try #require(frontColours.first { ($0["colour"] as? String) == "blue" })
        #expect((blue["style"] as? String) == "lines" && (blue["marks"] as? [String]) == ["ellipse"])
        let none = try #require(frontColours.first { ($0["colour"] as? String) == "none" })
        #expect((none["style"] as? String) == "lines")
        #expect(Board.colourEntries([CanvasElement(kind: .line, points: [CanvasPoint(0, 0), CanvasPoint(9, 9)])]).isEmpty,
                "a view with no colour sends no colours")

        let digest = try #require(try BoardSendTests.python(wire)["digest"] as? String)
        #expect(digest.contains("marks of the SAME colour are the SAME part of the design, in every drawing"), "\(digest)")
        #expect(digest.contains("red: D1 \"Front\" (filled: line, rectangle); D2 \"Top\" (as lines, internal: ellipse)"), "\(digest)")
        #expect(digest.contains("yellow: D2 \"Top\" (filled: rectangle)") && digest.contains("internal, with no colour"), "\(digest)")
    }

    @Test func theWindowShowsTheColoursAndThePalette() throws {
        var board = Board()
        let front = board.addView("Front", at: CGPoint(x: 100, y: 120))!
        let top = board.addView("Top", at: CGPoint(x: 600, y: 120))!
        func mark(_ kind: CanvasElement.Kind, _ a: (Double, Double), _ b: (Double, Double), _ colour: MarkColour?,
                  _ fill: MarkFill?) -> CanvasElement {
            var m = CanvasElement(kind: kind, points: [CanvasPoint(a.0, a.1), CanvasPoint(b.0, b.1)])
            m.colour = colour
            m.fill = fill
            return m
        }
        board.sketch(front.id) { page in
            page.add(mark(.rectangle, (40, 40), (220, 160), .red, nil))
            page.add(mark(.ellipse, (90, 80), (170, 140), .blue, .lines))
            page.add(mark(.line, (30, 220), (370, 220), .green, nil))
            return page.add(mark(.arrow, (40, 260), (360, 260), .orange, .lines))
        }
        board.sketch(top.id) { page in
            page.add(mark(.rectangle, (60, 50), (260, 150), .red, nil))
            page.add(mark(.ellipse, (120, 80), (200, 130), .blue, .lines))
            return page.add(mark(.rectangle, (280, 180), (370, 270), .purple, nil))
        }
        var editor = BoardEditor(board: board)
        editor.setTool(.rectangle)
        editor.setMarkColour(.red)
        _ = try #require(BoardWindowRenderTests.render(editor, as: "board-colours-light"))
        _ = try #require(BoardWindowRenderTests.render(editor, as: "board-colours-dark", dark: true))
        if let dir = ProcessInfo.processInfo.environment["ATHENA_BOARD_PNG"], let png = BoardRender.png(editor.board) {
            try png.write(to: URL(fileURLWithPath: dir).appendingPathComponent("board-colours-export.png"))
        }
    }
}
