import AppKit
import Foundation
import Testing
@testable import AthenaApp

/// The canvas's data and its pixels (CANVAS.md). Everything here is a fact
/// about values and bitmaps, so none of it needs a window: the same
/// `CanvasRender.draw` that the view will call is what writes the PNG, and the
/// PNG is read back pixel by pixel.
@MainActor
struct CanvasTests {
    // MARK: helpers

    static func line(_ x1: Double, _ y1: Double, _ x2: Double, _ y2: Double,
                     kind: CanvasElement.Kind = .line) -> CanvasElement {
        CanvasElement(kind: kind, points: [CanvasPoint(x1, y1), CanvasPoint(x2, y2)])
    }

    /// A decoded PNG whose pixels can be asked for: (0,0) is top-left.
    struct Pixels {
        let rep: NSBitmapImageRep
        init?(_ png: Data?) {
            guard let png, let rep = NSBitmapImageRep(data: png) else { return nil }
            self.rep = rep
        }
        var width: Int { rep.pixelsWide }
        var height: Int { rep.pixelsHigh }
        func rgb(_ x: Int, _ y: Int) -> (r: Double, g: Double, b: Double) {
            let c = rep.colorAt(x: x, y: y)?.usingColorSpace(.sRGB) ?? .clear
            return (c.redComponent, c.greenComponent, c.blueComponent)
        }
        func isWhite(_ x: Int, _ y: Int) -> Bool {
            let c = rgb(x, y)
            return c.r > 0.97 && c.g > 0.97 && c.b > 0.97
        }
        func isDark(_ x: Int, _ y: Int) -> Bool {
            let c = rgb(x, y)
            return c.r < 0.35 && c.g < 0.35 && c.b < 0.35
        }
        func isRed(_ x: Int, _ y: Int) -> Bool {
            let c = rgb(x, y)
            return c.r > 0.75 && c.g < 0.35 && c.b < 0.35
        }
    }

    /// A solid grey PNG on disk, standing in for a render of the part.
    static func greyRender(width: Int = 400, height: Int = 200) throws -> String {
        let data = try #require(CanvasRender.bitmap(width: Double(width), height: Double(height)) { context in
            context.setFillColor(CGColor(gray: 0.6, alpha: 1))
            context.fill(CGRect(x: 0, y: 0, width: width, height: height))
        })
        let url = FileManager.default.temporaryDirectory
            .appendingPathComponent("canvas-test-\(UUID().uuidString).png")
        try data.write(to: url)
        return url.path
    }

    // MARK: the model

    @Test func aDocumentStartsBlankAndMeansNothing() {
        let document = CanvasDocument()
        #expect(document.isBlank)
        #expect(!document.canUndo && !document.canRedo)
        #expect(document.width == 800 && document.height == 600)
        #expect(CanvasDocument(width: 0, height: -5).width == 1, "a page cannot be empty")
    }

    @Test func aClickThatMovedNothingDrawsNothingAndIsNotAnUndoStep() {
        var document = CanvasDocument()
        let shortLine = document.add(Self.line(10, 10, 10, 11))
        let cornerless = document.add(CanvasElement(kind: .rectangle, points: [CanvasPoint(5, 5)]))
        let wordless = document.add(CanvasElement(kind: .text, points: [CanvasPoint(5, 5)], text: "  "))
        let pointless = document.add(CanvasElement(kind: .pen, points: []))
        #expect(!shortLine && !cornerless && !wordless && !pointless)
        #expect(document.isBlank && !document.canUndo)
        let tap = document.add(CanvasElement(kind: .pen, points: [CanvasPoint(5, 5)]))
        let label = document.add(CanvasElement(kind: .text, points: [CanvasPoint(5, 5)], text: "40"))
        #expect(tap, "a tap is a dot")
        #expect(label)
    }

    @Test func undoAndRedoWalkTheHistoryAndANewStrokeEndsTheRedo() {
        var document = CanvasDocument()
        document.add(Self.line(0, 0, 100, 0))
        document.add(Self.line(0, 10, 100, 10))
        #expect(document.elements.count == 2)
        document.undo()
        #expect(document.elements.count == 1 && document.canRedo)
        document.redo()
        #expect(document.elements.count == 2 && !document.canRedo)
        document.undo(); document.undo()
        #expect(document.isBlank)
        let nothingToUndo = document.undo()
        #expect(!nothingToUndo, "nothing left to undo")
        document.redo()
        document.add(Self.line(0, 20, 100, 20))
        #expect(!document.canRedo, "drawing after an undo discards what was undone")
        #expect(document.elements.count == 2)
    }

    @Test func clearIsOneUndoStepAndDoesNothingToABlankPage() {
        var document = CanvasDocument()
        let clearedNothing = document.clear()
        #expect(!clearedNothing && !document.canUndo, "clearing nothing is not a step")
        document.add(Self.line(0, 0, 50, 0)); document.add(Self.line(0, 9, 50, 9))
        document.clear()
        #expect(document.isBlank)
        document.undo()
        #expect(document.elements.count == 2, "one undo brings everything back")
    }

    @Test func theEraserTakesWhatItPassesOverInOneStepAndNothingElse() {
        var document = CanvasDocument()
        document.add(Self.line(0, 0, 200, 0))        // along y = 0
        document.add(Self.line(0, 100, 200, 100))    // along y = 100
        document.add(Self.line(0, 200, 200, 200))    // along y = 200
        let missed = document.erase(along: [CGPoint(x: 100, y: 50)])
        #expect(!missed, "midway between two lines")
        #expect(document.elements.count == 3)
        // One drag passing the first and third line.
        let swept = document.erase(along: [CGPoint(x: 100, y: 4), CGPoint(x: 100, y: 100 + 30),
                                           CGPoint(x: 100, y: 196)])
        #expect(swept)
        #expect(document.elements.count == 1)
        document.undo()
        #expect(document.elements.count == 3, "a whole drag is ONE undo step")
    }

    @Test func eachShapeIsHitOnItsOutlineNotItsMiddle() {
        let rectangle = Self.line(0, 0, 100, 60, kind: .rectangle)
        #expect(rectangle.distance(to: CGPoint(x: 50, y: 0)) < 0.001, "on its top edge")
        #expect(rectangle.distance(to: CGPoint(x: 50, y: 30)) >= 29, "the middle is not the rectangle")
        let ellipse = Self.line(0, 0, 100, 60, kind: .ellipse)
        #expect(ellipse.distance(to: CGPoint(x: 100, y: 30)) < 1, "its right-hand end")
        #expect(ellipse.distance(to: CGPoint(x: 50, y: 30)) > 25, "its centre")
        let arrow = Self.line(0, 0, 100, 0, kind: .arrow)
        #expect(arrow.distance(to: CGPoint(x: 40, y: 7)) == 7)
        let label = CanvasElement(kind: .text, points: [CanvasPoint(10, 10)], text: "40 mm")
        #expect(label.distance(to: CGPoint(x: 20, y: 20)) == 0, "inside the label's box")
        #expect(label.distance(to: CGPoint(x: 10, y: 500)) > 400)
    }

    @Test func aSavedDocumentKeepsTheDrawingAndLeavesTheHistoryBehind() throws {
        var document = CanvasDocument(mode: .annotate, title: "TOP", width: 400, height: 300,
                                      backgroundImage: "/tmp/render.png")
        document.add(Self.line(0, 0, 100, 100, kind: .arrow))
        document.add(CanvasElement(kind: .text, points: [CanvasPoint(5, 5)], text: "deeper"))
        #expect(document.canUndo)
        let back = try JSONDecoder().decode(CanvasDocument.self,
                                            from: JSONEncoder().encode(document))
        #expect(back.id == document.id && back.mode == .annotate && back.title == "TOP")
        #expect(back.width == 400 && back.height == 300)
        #expect(back.backgroundImage == "/tmp/render.png")
        #expect(back.elements == document.elements)
        #expect(!back.canUndo && !back.canRedo, "a reopened drawing starts with a clean undo")
    }

    @Test func theModeNamesTheKindThePipelineExpects() {
        // `pipeline.IMAGE_KINDS` is ("photo", "sketch", "annotation"); a drift
        // here sends a kind the pipeline silently treats as a photo.
        #expect(CanvasMode.sketch.imageKind == "sketch")
        #expect(CanvasMode.annotate.imageKind == "annotation")
    }

    // MARK: the picture

    @Test func theExportIsAPNGAtTheDocumentsAspectAndTheLongestEdgeIsCapped() throws {
        var document = CanvasDocument(width: 800, height: 400)
        document.add(Self.line(0, 0, 800, 400))
        let pixels = try #require(Pixels(CanvasRender.png(document)))
        #expect(pixels.width == 1024 && pixels.height == 512)
        let small = try #require(Pixels(CanvasRender.png(document, maxEdge: 400)))
        #expect(small.width == 400 && small.height == 200)
        var tiny = CanvasDocument(width: 100, height: 100)
        tiny.add(Self.line(0, 0, 100, 100))
        let capped = try #require(Pixels(CanvasRender.png(tiny)))
        #expect(capped.width == 200, "a small page is not blown up past 2x")
    }

    @Test func aSketchIsDarkInkOnOpaqueWhite() throws {
        var document = CanvasDocument(width: 400, height: 400)
        document.add(Self.line(40, 200, 360, 200))                                  // a horizontal line
        let pixels = try #require(Pixels(CanvasRender.png(document, maxEdge: 400)))
        #expect(pixels.isDark(200, 200), "on the line")
        #expect(pixels.isWhite(200, 100) && pixels.isWhite(200, 300), "paper, not transparency")
        #expect(pixels.isWhite(5, 5))
        #expect(pixels.rep.colorAt(x: 5, y: 5)?.alphaComponent == 1, "the page is opaque")
    }

    @Test func theExportIsTheRightWayUp() throws {
        // Canvas coordinates are y-down. A mark near the TOP of the page must
        // be near the top of the picture, not the bottom.
        var document = CanvasDocument(width: 400, height: 400)
        document.add(Self.line(100, 40, 300, 40))
        let pixels = try #require(Pixels(CanvasRender.png(document, maxEdge: 400)))
        #expect(pixels.isDark(200, 40) && pixels.isWhite(200, 360))
    }

    @Test func everyShapeLeavesAMarkWhereItWasDrawn() throws {
        var document = CanvasDocument(width: 400, height: 400)
        document.add(Self.line(50, 50, 150, 100, kind: .rectangle))
        document.add(Self.line(250, 50, 350, 100, kind: .ellipse))
        document.add(Self.line(50, 250, 200, 250, kind: .arrow))
        document.add(CanvasElement(kind: .pen, points: [CanvasPoint(250, 250), CanvasPoint(350, 300),
                                                        CanvasPoint(250, 350)]))
        document.add(CanvasElement(kind: .text, points: [CanvasPoint(40, 340)], text: "MM"))
        let pixels = try #require(Pixels(CanvasRender.png(document, maxEdge: 400)))
        #expect(pixels.isDark(100, 50), "the rectangle's top edge")
        #expect(pixels.isWhite(100, 75), "...and not its middle")
        #expect(pixels.isDark(350, 75), "the ellipse's right-hand end")
        #expect(pixels.isDark(125, 250), "the arrow's shaft")
        #expect(pixels.isDark(300, 275), "the pen's first segment")
        var inked = 0
        for x in 40..<80 { for y in 340..<365 where pixels.isDark(x, y) { inked += 1 } }
        #expect(inked > 10, "the label drew glyphs, the right way up and where it was placed")
    }

    @Test func anArrowheadLeavesTheTipAtTheEnd() throws {
        let head = CanvasRender.arrowHead(from: CGPoint(x: 0, y: 0), to: CGPoint(x: 100, y: 0))
        #expect(head.count == 3 && head[1] == CGPoint(x: 100, y: 0))
        #expect(head[0].x < 100 && head[2].x < 100, "both barbs sweep back")
        #expect(head[0].y == -head[2].y && head[0].y != 0, "one each side")
    }

    @Test func anAnnotationIsRedMarksOverTheRenderNotOverPaper() throws {
        let render = try Self.greyRender()
        var document = CanvasDocument(mode: .annotate, width: 400, height: 400, backgroundImage: render)
        document.add(Self.line(100, 200, 300, 200))
        let pixels = try #require(Pixels(CanvasRender.png(document, maxEdge: 400)))
        #expect(pixels.isRed(200, 200), "the mark is red, whatever the sketch ink is")
        #expect(!pixels.isDark(200, 200))
        // The 400x200 render fits the 400x400 page whole and centred: grey in
        // the middle band (y 100..300), white paper above and below it.
        let grey = pixels.rgb(200, 150)
        // Neither paper nor ink: the render's own grey (the exact value moves
        // with the colour space it is read back in).
        #expect(grey.r > 0.4 && grey.r < 0.9 && abs(grey.r - grey.g) < 0.01,
                "the render is under the marks")
        #expect(!pixels.isWhite(200, 120) && !pixels.isWhite(200, 280), "the whole band, top to bottom")
        #expect(pixels.isWhite(200, 40) && pixels.isWhite(200, 360), "not stretched to fill the page")
    }

    @Test func aMissingRenderIsAWhitePageNotAFailure() throws {
        var document = CanvasDocument(mode: .annotate, width: 200, height: 200,
                                      backgroundImage: "/no/such/render.png")
        document.add(Self.line(20, 100, 180, 100))
        let pixels = try #require(Pixels(CanvasRender.png(document, maxEdge: 200)))
        #expect(pixels.isRed(100, 100) && pixels.isWhite(100, 20))
    }

    // MARK: the sheet

    @Test func theSheetFollowsWhatWasSaid() {
        var sketch = CanvasDocument(); sketch.add(Self.line(0, 0, 50, 50))
        var marked = CanvasDocument(mode: .annotate); marked.add(Self.line(0, 0, 50, 50))
        let blankMarks = CanvasDocument(mode: .annotate)
        #expect(CanvasSheet.kind(of: []) == nil)
        #expect(CanvasSheet.kind(of: [CanvasDocument()]) == nil, "nothing drawn, nothing sent")
        #expect(CanvasSheet.kind(of: [sketch]) == "sketch")
        #expect(CanvasSheet.kind(of: [marked]) == "annotation")
        #expect(CanvasSheet.kind(of: [blankMarks]) == nil,
                "an annotation with no marks is just the render again")
        #expect(CanvasSheet.kind(of: [sketch, marked]) == "annotation", "the stricter wording wins")
        #expect(CanvasSheet.kind(of: [sketch, blankMarks]) == "sketch", "a blank canvas is left out")
        #expect(CanvasSheet.png([CanvasDocument(), blankMarks]) == nil)
    }

    @Test func oneCanvasIsItsOwnPictureWithNoFrame() throws {
        var document = CanvasDocument(width: 400, height: 300)
        document.add(Self.line(0, 0, 400, 300))
        let alone = try #require(Pixels(CanvasSheet.png([document], maxEdge: 400)))
        let direct = try #require(Pixels(CanvasRender.png(document, maxEdge: 400)))
        #expect(alone.width == direct.width && alone.height == direct.height)
    }

    @Test func theColumnsGrowWithTheCount() {
        #expect([1, 2, 3, 4, 5, 6, 9].map(CanvasSheet.columns) == [1, 2, 2, 2, 3, 3, 3])
    }

    @Test func severalCanvasesShareOneSheetAtOneScaleEachUnderItsName() throws {
        var top = CanvasDocument(title: "top", width: 400, height: 300)
        top.add(Self.line(0, 150, 400, 150))
        var side = CanvasDocument(title: "", width: 200, height: 100)   // smaller page
        side.add(Self.line(0, 50, 200, 50))
        let layout = CanvasSheet.Layout(documents: [top, side])
        #expect(layout.columns == 2 && layout.rows == 1)
        #expect(layout.cellWidth == 400 && layout.cellHeight == 300, "cells are the largest page")
        let sheetWidth = 2 * 400 + 3 * CanvasSheet.gap
        #expect(layout.width == sheetWidth)
        // The small page keeps its size, centred in its cell: never stretched.
        let page = layout.page(side, in: layout.cell(1))
        #expect(page.width == 200 && page.height == 100)
        #expect(page.midX == layout.cell(1).midX)
        #expect(CanvasSheet.captionText(top, index: 0) == "TOP")
        #expect(CanvasSheet.captionText(side, index: 1) == "VIEW 2", "an unnamed view is numbered")

        // At 1:1 (scale 1) each pixel is a sheet point, so the lines are where
        // the layout says, and the strip above each page is its caption.
        let png = try #require(CanvasSheet.png([top, side], maxEdge: Int(layout.width)))
        let pixels = try #require(Pixels(png))
        #expect(pixels.width == Int(layout.width) && pixels.height == Int(layout.height))
        let topPage = layout.page(top, in: layout.cell(0))
        #expect(pixels.isDark(Int(topPage.midX), Int(topPage.minY) + 150), "TOP's line")
        let sidePage = layout.page(side, in: layout.cell(1))
        #expect(pixels.isDark(Int(sidePage.midX), Int(sidePage.minY) + 50), "the side view's line")
        #expect(pixels.isWhite(Int(sidePage.midX), Int(sidePage.minY) + 20), "its page is white")
        var captionInk = 0
        let strip = layout.cell(0)
        for x in Int(strip.minX)..<Int(strip.minX) + 80 {
            for y in Int(strip.minY)..<Int(strip.minY) + Int(CanvasSheet.captionHeight)
            where pixels.rgb(x, y).r < 0.5 { captionInk += 1 }
        }
        #expect(captionInk > 20, "the caption was drawn above the page")
    }

    @Test func aBlankCanvasIsLeftOffTheSheetAndFourMakeTwoByTwo() throws {
        var views: [CanvasDocument] = []
        for name in ["top", "side", "front", "back"] {
            var view = CanvasDocument(title: name, width: 200, height: 200)
            view.add(Self.line(0, 100, 200, 100))
            views.append(view)
        }
        let layout = CanvasSheet.Layout(documents: views)
        #expect(layout.columns == 2 && layout.rows == 2)
        let withBlank = try #require(Pixels(CanvasSheet.png(views + [CanvasDocument(width: 200, height: 200)],
                                                              maxEdge: 2000)))
        let without = try #require(Pixels(CanvasSheet.png(views, maxEdge: 2000)))
        #expect(withBlank.width == without.width && withBlank.height == without.height,
                "the empty canvas takes no cell")
    }
}
