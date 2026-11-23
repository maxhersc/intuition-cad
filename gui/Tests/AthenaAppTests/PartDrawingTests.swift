import AppKit
import Foundation
import SwiftUI
import Testing
@testable import AthenaApp

/// Drawing on the part in its own window: the draw button freezes the part as
/// seen and the marks land on it there, with no editor window. The marks are
/// the design's annotation, sent with the next message and spent by it.
@MainActor
@Suite(.serialized)
struct PartDrawingTests {
    /// A design whose latest render is a grey picture (as on Fusion).
    static func model() throws -> AppModel {
        let model = PartTests.running()
        let i = try #require(model.index(of: PartTests.session))
        var render = Item(kind: .render)
        render.image = try CanvasTests.greyRender()
        model.designs[i].items.append(render)
        model.busySession = nil
        model.designs[i].status = .finished
        return model
    }

    static func source(_ name: String) throws -> String {
        try String(contentsOf: ShortcutTests.sources.appendingPathComponent(name), encoding: .utf8)
    }

    @Test func drawingFreezesThePartAndKeepsTheMarksOnTheDesign() throws {
        let model = try Self.model()
        #expect(model.canDrawOnPart)
        #expect(model.partMarks == nil)
        model.toggleDrawingOnPart(stage: CGSize(width: 400, height: 300))
        #expect(model.drawingOnPart)
        #expect(model.canvasEditing == nil, "no editor window opens")
        let page = try #require(model.partDrawingPage)
        #expect(page.mode == .annotate)
        #expect(page.width == 400 && page.height == 300, "the page is the part's size as seen")
        #expect(page.backgroundImage == model.selected?.latestImagePath)
        #expect(model.partMarks == nil, "a page with nothing drawn is not part of the design yet")

        model.addPartStroke([CanvasPoint(10, 10), CanvasPoint(80, 60), CanvasPoint(120, 90)])
        let marks = try #require(model.partMarks)
        #expect(marks.elements.count == 1 && marks.elements[0].kind == .pen)
        #expect(model.partDrawingDraft == nil)

        // Done keeps the marks for the next message.
        model.toggleDrawingOnPart(stage: .zero)
        #expect(!model.drawingOnPart)
        #expect(model.partMarks != nil)
        #expect(model.partDrawingPage?.id == marks.id, "the marks stay on the part until they are sent")

        // Drawing again goes on the same page.
        model.toggleDrawingOnPart(stage: CGSize(width: 999, height: 999))
        model.addPartStroke([CanvasPoint(200, 200), CanvasPoint(220, 230)])
        #expect(model.partMarks?.elements.count == 2)
        #expect(model.partMarks?.width == 400, "not re-frozen while marks wait")
    }

    /// Shift held with the pointer over the part draws; letting go stops it
    /// and the marks wait for the next message. Any other modifier with it, or
    /// the pointer elsewhere, is not drawing.
    @Test func shiftOverThePartDraws() throws {
        let model = try Self.model()
        model.partStageSize = CGSize(width: 400, height: 300)
        model.updateShiftDrawing([.shift])
        #expect(!model.drawingOnPart, "the pointer is not over the part")
        model.pointerOverPart = true
        model.updateShiftDrawing([])
        #expect(!model.drawingOnPart, "shift is not held")
        model.updateShiftDrawing([.shift, .command])
        #expect(!model.drawingOnPart, "shift with another key is some other shortcut")
        model.updateShiftDrawing([.shift])
        #expect(model.drawingOnPart)
        #expect(model.partDrawingPage != nil, "the part is frozen to draw on")
        model.addPartStroke([CanvasPoint(10, 10), CanvasPoint(80, 60)])
        model.updateShiftDrawing([])
        #expect(!model.drawingOnPart)
        #expect(model.partMarks?.elements.count == 1, "the marks stay for the next message")
        // Shift again adds to the same page; a pointer that leaves ends it.
        model.updateShiftDrawing([.shift])
        #expect(model.drawingOnPart)
        model.pointerOverPart = false
        model.updateShiftDrawing([.shift])
        #expect(!model.drawingOnPart)
        // Shift held and let go with nothing drawn leaves no frozen part behind.
        let other = try Self.model()
        other.partStageSize = CGSize(width: 400, height: 300)
        other.pointerOverPart = true
        other.updateShiftDrawing([.shift])
        other.updateShiftDrawing([])
        #expect(other.partDrawingPage == nil)
    }

    /// Moving the pointer while shift is held draws; no press. The stroke is
    /// the points moved through, joined to the page when shift lifts, one hold
    /// being one stroke and one undo step.
    @Test func movingWithShiftHeldIsOneStroke() throws {
        let model = try Self.model()
        model.partStageSize = CGSize(width: 400, height: 300)
        model.pointerOverPart = true
        model.updateShiftDrawing([.shift])
        model.partStroke = [CanvasPoint(10, 10), CanvasPoint(40, 30), CanvasPoint(90, 70)]
        model.updateShiftDrawing([])
        #expect(model.partStroke.isEmpty)
        #expect(model.partMarks?.elements.count == 1, "the hold became one stroke")
        // A second hold is a second stroke.
        model.updateShiftDrawing([.shift])
        model.partStroke = [CanvasPoint(100, 100), CanvasPoint(120, 140)]
        model.updateShiftDrawing([])
        #expect(model.partMarks?.elements.count == 2)
        // Undo takes them back one hold at a time, and the live part returns.
        model.undoPartStroke()
        #expect(model.partMarks?.elements.count == 1)
        model.undoPartStroke()
        #expect(model.partMarks == nil && model.partDrawingPage == nil, "nothing left: the live part again")
        // A hold with no movement draws nothing, and a single point is not a stroke.
        model.updateShiftDrawing([.shift])
        model.partStroke = [CanvasPoint(5, 5)]
        model.updateShiftDrawing([])
        #expect(model.partMarks == nil && model.partStroke.isEmpty)
    }

    @Test func thereIsNoPopupUnderThePartAndTheKeyUndoes() throws {
        let view = try Self.source("DesignView.swift")
        let drawing = try Self.source("PartDrawing.swift")
        #expect(!view.contains("PartDrawingBar") && !drawing.contains("struct PartDrawingBar"), "no bar under the part")
        #expect(!drawing.contains("DragGesture"), "drawing is moving, not dragging")
        #expect(drawing.contains(".onContinuousHover"))
        #expect(view.contains("charactersIgnoringModifiers == \"z\"") && view.contains("model.undoPartStroke()"), "⌘Z undoes a stroke")
    }

    @Test func undoAndClear() throws {
        let model = try Self.model()
        model.toggleDrawingOnPart(stage: CGSize(width: 400, height: 300))
        model.addPartStroke([CanvasPoint(10, 10), CanvasPoint(80, 60)])
        model.addPartStroke([CanvasPoint(30, 30), CanvasPoint(90, 70)])
        model.undoPartStroke()
        #expect(model.partMarks?.elements.count == 1)
        model.undoPartStroke()
        #expect(model.partMarks == nil, "every mark undone: nothing goes with the message")
        #expect(model.partDrawingPage != nil, "still drawing, on the same frozen part")
        model.addPartStroke([CanvasPoint(5, 5), CanvasPoint(50, 50)])
        model.clearPartMarks()
        #expect(model.partMarks == nil && model.partDrawingPage == nil && !model.drawingOnPart)
    }

    @Test func theMarksGoWithTheNextMessageAndAreSpent() throws {
        let model = try Self.model()
        model.toggleDrawingOnPart(stage: CGSize(width: 400, height: 300))
        model.addPartStroke([CanvasPoint(10, 10), CanvasPoint(80, 60)])
        let i = try #require(model.index(of: PartTests.session))
        let sent = try #require(model.reference(forDesignAt: i))
        #expect(sent.kind == "annotation")
        #expect(model.partMarks == nil, "spent by being sent: the part is live again")
    }

    @Test func refusedWhereThereIsNothingToDrawOnOrAPhotoIsAttached() throws {
        let empty = PartTests.running()
        #expect(!empty.canDrawOnPart)
        empty.toggleDrawingOnPart(stage: CGSize(width: 400, height: 300))
        #expect(!empty.drawingOnPart)

        let model = try Self.model()
        model.setAttachment(try CanvasTests.greyRender())
        model.toggleDrawingOnPart(stage: CGSize(width: 400, height: 300))
        #expect(!model.drawingOnPart)
        #expect(model.composerNotice?.contains("reference photo") == true)
    }

    @Test func thePartWindowDrawsInPlace() throws {
        let view = try Self.source("DesignView.swift")
        #expect(view.contains("PartDrawingSurface(page: page)"))
        #expect(view.contains(".allowsHitTesting(false)"), "the marks never take the scroll from the part")
        #expect(view.contains("model.updateShiftDrawing()"), "shift over the part draws, no button")
        #expect(!view.contains("Draw on the Part: mark where a change goes"), "no draw button in the pane")
        #expect(!view.contains("markUp(renderAt"), "the part's tools open no editor window")
        #expect(!view.contains("canvasEditing"))
        let app = try Self.source("AthenaApp.swift")
        #expect(app.contains("Toggle(\"Draw on the Part\""))
        #expect(!app.contains("markUp(renderAt"))
        #expect(AppCommand.find(.markUp).title == "Draw on the Part")
    }

    /// The live part view frozen: the snapshotter is handed the view on
    /// screen, and with the window gone it gives nothing rather than a stale
    /// picture or a crash.
    @Test func theLivePartCanBeFrozen() throws {
        let model = try DesignWindowRenderTests.model()
        model.designPlacement.setWidth(560)
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1200, height: 760),
                              styleMask: [.titled, .resizable], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.contentViewController = NSHostingController(
            rootView: ContentView().environment(model).font(baseFont))
        window.setContentSize(NSSize(width: 1200, height: 760))
        window.layoutIfNeeded()
        RunLoop.current.run(until: Date().addingTimeInterval(1.0))
        #expect(model.partSnapshotter.view != nil, "the part view on screen is handed over")
        let picture = try #require(model.partSnapshotter.image())
        #expect(picture.size.width > 100)
        // Frozen through the model: a picture file of the part as seen.
        let stage = model.partStageSize
        #expect(stage.width > 100 && stage.height > 100, "the part's size in the pane is known: \(stage)")
        model.toggleDrawingOnPart(stage: stage)
        let page = try #require(model.partDrawingPage)
        #expect(page.backgroundImage?.contains("part-drawing-") == true)
        #expect(abs(page.width - Double(stage.width)) < 1, "the page is the part as seen")
        window.close()
        window.contentViewController = nil
        RunLoop.current.run(until: Date().addingTimeInterval(0.2))
        #expect(PartSnapshotter().image() == nil, "no view: no picture")
    }

    /// Drawing, and marks waiting, as they look in the pane, light and dark.
    @Test func theDrawingDraws() throws {
        for dark in [false, true] {
            let model = try Self.model()
            model.designPlacement.setWidth(560)
            model.toggleDrawingOnPart(stage: CGSize(width: 520, height: 560))
            model.addPartStroke((0..<40).map { t in
                let a = Double(t) / 39 * 2 * .pi
                return CanvasPoint(260 + 120 * cos(a), 280 + 80 * sin(a))
            })
            let rep = try #require(DesignWindowRenderTests.render(model, as: "part-drawing\(dark ? "-dark" : "")",
                                                                  dark: dark))
            #expect(rep.pixelsWide >= 1200)
        }
    }

    // MARK: Smoothing, the caret and putting a drawing away

    @Test func aStrokeIsLightlySmoothedAndKeepsItsEnds() {
        let jagged = (0..<40).map { CanvasPoint(Double($0) * 4, 50 + ($0 % 2 == 0 ? 3 : -3)) }
        let smooth = PartStroke.smooth(jagged)
        #expect(smooth.first == jagged.first && smooth.last == jagged.last, "the ends stay where they were drawn")
        func roughness(_ points: [CanvasPoint]) -> Double {
            zip(points, points.dropFirst()).map { abs($1.y - $0.y) }.reduce(0, +)
        }
        #expect(roughness(smooth) < roughness(jagged) / 3, "the jitter is evened out")
        #expect(smooth.allSatisfy { abs($0.y - 50) <= 3 }, "and nothing is pushed away from the line")
        #expect(PartStroke.smooth([CanvasPoint(1, 1)]).count == 1)
        #expect(PartStroke.smooth([]).isEmpty)
        let still = [CanvasPoint(5, 5), CanvasPoint(5.2, 5.1), CanvasPoint(5.3, 5)]
        #expect(PartStroke.smooth(still).count == 1, "points a hair apart are one")
    }

    /// Drawing then typing: the caret goes to the message box as soon as shift
    /// is let go over a stroke, and not when nothing was drawn.
    @Test func drawingPutsTheCaretInTheMessageBox() throws {
        let model = try Self.model()
        model.partStageSize = CGSize(width: 400, height: 300)
        model.pointerOverPart = true
        let before = model.composerFocusTick
        model.updateShiftDrawing([.shift])
        model.updateShiftDrawing([])
        #expect(model.composerFocusTick == before, "nothing drawn: the caret stays where it was")
        model.updateShiftDrawing([.shift])
        model.addPartStrokePoint(CGPoint(x: 0.1, y: 0.1))
        model.addPartStrokePoint(CGPoint(x: 0.5, y: 0.4))
        model.addPartStrokePoint(CGPoint(x: 0.9, y: 0.8))
        model.updateShiftDrawing([])
        #expect(model.composerFocusTick == before + 1)
        let source = try Self.source("ConversationView.swift")
        #expect(source.contains(".onChange(of: model.composerFocusTick) { editor.focus() }"))
        #expect(source.contains("let drawn = !model.currentCanvases.isEmpty"), "Return sends a drawing at once")
    }

    /// Moving the part puts the drawing away from over it, and keeps it for the
    /// message; the next drawing is a page of its own, so there can be several.
    @Test func movingThePartPutsTheDrawingAwayButKeepsIt() throws {
        let model = try Self.model()
        model.partStageSize = CGSize(width: 400, height: 300)
        model.pointerOverPart = true
        model.updateShiftDrawing([.shift])
        [CGPoint(x: 0.1, y: 0.1), CGPoint(x: 0.5, y: 0.5), CGPoint(x: 0.9, y: 0.2)].forEach(model.addPartStrokePoint)
        model.updateShiftDrawing([])
        #expect(model.partDrawingPage != nil, "shown over the part until it moves")
        #expect(model.currentCanvases.count == 1)
        model.partMoved()
        #expect(model.partDrawingPage == nil, "the live part, with nothing over it")
        #expect(model.currentCanvases.count == 1, "the drawing is still with the message")
        // A second drawing, of the new view.
        model.updateShiftDrawing([.shift])
        [CGPoint(x: 0.2, y: 0.8), CGPoint(x: 0.6, y: 0.5), CGPoint(x: 0.8, y: 0.1)].forEach(model.addPartStrokePoint)
        model.updateShiftDrawing([])
        #expect(model.currentCanvases.count == 2, "a page of its own")
        // Another hold with no move in between goes on the page still shown.
        model.updateShiftDrawing([.shift])
        model.addPartStrokePoint(CGPoint(x: 0.3, y: 0.3))
        model.addPartStrokePoint(CGPoint(x: 0.4, y: 0.6))
        model.partMoved()
        #expect(model.partDrawingPage == nil, "moving with shift held ends the stroke and puts the page away")
        #expect(model.currentCanvases.count == 2, "that stroke joined the page it was drawn on")
        // Shift still held: the next point is on a new page, of the moved view.
        model.addPartStrokePoint(CGPoint(x: 0.5, y: 0.5))
        model.addPartStrokePoint(CGPoint(x: 0.7, y: 0.2))
        #expect(model.partDrawingPage != nil, "a new page was frozen")
        model.updateShiftDrawing([])
        #expect(model.currentCanvases.count == 3)
        // All of them go with the one message.
        let i = try #require(model.index(of: PartTests.session))
        let sent = try #require(model.reference(forDesignAt: i))
        #expect(sent.kind == "annotation")
    }

    /// The part view: two fingers turn it, shift slides it, twisting does
    /// nothing, and no instruction pops up over it.
    @Test func thePartViewMovesAsAsked() throws {
        let part = try Self.source("PartView.swift")
        let pane = try Self.source("DesignView.swift")
        #expect(part.contains("override func rotate(with event: NSEvent) {}"), "twisting two fingers does nothing")
        #expect(part.contains("event.modifierFlags.contains(.shift)") && part.contains("translateInCameraSpaceBy"),
                "shift and two fingers slide the part")
        #expect(part.contains("defaultCameraController.rotateBy"), "without shift they turn it")
        #expect(!pane.contains("Two fingers to turn"), "no tooltip over the part")
        #expect(!pane.contains("Click a face to pick it"), "no hint over the part")
        #expect(PartMesh.accent.blueComponent > 0.9 && PartMesh.accent.redComponent < 0.3, "a picked face is blue")
    }

    // MARK: @ reaches the marked renders

    @Test func atOffersTheMarkedRendersNumberedAsTheirSheetIsCaptioned() throws {
        let model = try Self.model()
        #expect(model.mentionableRenders.isEmpty, "nothing drawn: nothing to point at")
        model.toggleDrawingOnPart(stage: CGSize(width: 400, height: 300))
        model.addPartStroke([CanvasPoint(10, 10), CanvasPoint(80, 60)])
        model.partMoved()
        // Still drawing (shift held): the next stroke is a page of its own.
        model.partStageSize = CGSize(width: 400, height: 300)
        model.addPartStrokePoint(CGPoint(x: 0.2, y: 0.2))
        model.addPartStrokePoint(CGPoint(x: 0.6, y: 0.5))
        model.finishPartStroke()
        model.partMoved()
        let found = model.mentionableRenders
        #expect(found.count == 2)
        guard found.count == 2 else { return }
        #expect(found.map(\.title) == ["Marked render 1", "Marked render 2"])
        #expect(found.map(\.inlineToken) == ["[marked render 1]", "[marked render 2]"])
        #expect(found[1].markedNumber == 2 && Mention(kind: .part, name: "render 2").markedNumber == nil)
        #expect(found[0].wire == ["kind": "marked", "name": "render 1"])
        #expect(model.sheetCanvases.count == 2, "a number counts in the sheet's own pages")
        // They are found by what is typed after the @.
        let ranked = MentionText.rank(model.mentionableParts + found, query: "render 2")
        #expect(ranked.first == found[1])
        #expect(MentionText.rank(found, query: "mark").count == 2)
        // Sent, they are spent, and so is what points at them.
        let i = try #require(model.index(of: PartTests.session))
        _ = model.reference(forDesignAt: i)
        #expect(model.mentionableRenders.isEmpty)
    }

    @Test func aMarkedRenderIsDrawnInItsPreviewAndBecomesWordsWhenOneIsRemoved() throws {
        let model = try Self.model()
        model.toggleDrawingOnPart(stage: CGSize(width: 400, height: 300))
        model.addPartStroke([CanvasPoint(10, 10), CanvasPoint(80, 60)])
        model.partMoved()
        let context = MentionContext(drawings: model.sheetCanvases)
        let page = context.drawings[0]
        #expect(CanvasRender.png(page, maxEdge: 360) != nil, "the preview is the page as it will be sent")
        let source = try Self.source("PromptEditor.swift")
        #expect(source.contains("func flattenMarked()"))
        #expect(try Self.source("ConversationView.swift").contains("editor.flattenMarked()"))
    }
}

/// Intuition CAD's own icons, drawn like the folder.
@MainActor
struct GlyphTests {
    @Test func eachIconDrawsInsideItsBox() {
        let box = CGRect(x: 0, y: 0, width: 16, height: 16)
        let shapes: [(String, Path)] = [
            ("new design", NewDesignShape().path(in: box)),
            ("search", SearchShape().path(in: box)),
            ("sidebar", SidebarShape(side: .leading).path(in: box)),
            ("part", SidebarShape(side: .trailing).path(in: box)),
        ]
        for (name, path) in shapes {
            #expect(!path.isEmpty, "\(name) draws something")
            #expect(box.insetBy(dx: -0.01, dy: -0.01).contains(path.boundingRect), "\(name) stays in its box")
        }
        #expect(SidebarShape(side: .leading).path(in: box).boundingRect
                == SidebarShape(side: .trailing).path(in: box).boundingRect, "the two toggles are mirror twins")
    }

    @Test func theSidebarAndTitleBarUseThem() throws {
        let sidebar = try PartDrawingTests.source("SidebarView.swift")
        #expect(sidebar.contains("Glyph(shape: NewDesignShape(), width: 17, height: 17, lineWidth: 1.25)"))
        #expect(sidebar.contains("Glyph(shape: SearchShape(), width: 17, height: 17)"))
        #expect(!sidebar.contains("\"square.and.pencil\"") && !sidebar.contains("\"magnifyingglass\""))
        let content = try PartDrawingTests.source("ContentView.swift")
        #expect(content.contains("PanelGlyph(side: .leading)") && !content.contains("\"sidebar.leading\""))
        let view = try PartDrawingTests.source("DesignView.swift")
        #expect(view.contains("PanelGlyph(side: .trailing)") && !view.contains("\"sidebar.trailing\""))
    }

    @Test func theIconsDraw() throws {
        let model = AppModel(live: false)
        for dark in [false, true] {
            let row = HStack(spacing: 18) {
                Glyph(shape: NewDesignShape(), lineWidth: 1.25)
                Glyph(shape: SearchShape())
                Glyph(shape: SidebarShape(side: .leading), width: 18, height: 16)
                Glyph(shape: SidebarShape(side: .trailing), width: 18, height: 16)
                FolderGlyph(open: false)
                FolderGlyph(open: true)
            }
            .foregroundStyle(.primary)
            .scaleEffect(3)
            .frame(width: 640, height: 120)
            _ = try #require(DesignWindowRenderTests.render(model, as: "glyphs\(dark ? "-dark" : "")", dark: dark,
                                                            size: CGSize(width: 640, height: 120),
                                                            root: AnyView(row)))
        }
    }
}

/// New Folder is a command with a key, and the title bar: no line under it,
/// the chat's own colour while nothing is under it and the sidebar's glass
/// once messages scroll up under it.
@MainActor
struct NewFolderAndTitleLineTests {
    @Test func newFolderIsInTheShortcutsList() throws {
        let command = AppCommand.find(.newFolder)
        #expect(command.title == "New Folder…")
        #expect(command.section == "File")
        #expect(command.defaultCombo == KeyCombo("n", [.command, .shift]))
        #expect(SettingsIndex.results("new folder").contains { $0.title == "New Folder…" })
        let app = try PartDrawingTests.source("AthenaApp.swift")
        #expect(app.contains(".shortcut(.newFolder, in: keys)"))
        let sidebar = try PartDrawingTests.source("SidebarView.swift")
        #expect(sidebar.contains(".onReceive(NotificationCenter.default.publisher(for: .newFolder)) { _ in addProject() }"))
        #expect(sidebar.contains("\"New Folder\" + model.shortcuts.hint(.newFolder)"))
    }

    @Test func noLineAndTheGlassOnlyOverMessages() throws {
        let content = try PartDrawingTests.source("ContentView.swift")
        let split = try #require(content.range(of: "struct DesignSplit"))
        let body = content[split.upperBound...].prefix(5000)
        #expect(!body.contains("Divider()"), "no line under the title bar, across the chat or the part's section")
        #expect(!body.contains("TitleBarGlass("),
                "the chat is a panel set in below the bar, so nothing scrolls under it and no glass is drawn")
        #expect(content.contains(".modifier(InsetPanel())") && content.contains(".containerBackground(Ground.window, for: .window)"),
                "the detail is a panel set into the window's own colour")
        let conversation = try PartDrawingTests.source("ConversationView.swift")
        #expect(!conversation.contains(".safeAreaInset(edge: .top, spacing: 0) {\n            Divider()"),
                "and the chat draws no line of its own")
        // The Mac's own edge is off: the hard one is a grey strip with a line.
        #expect(conversation.contains(".scrollEdgeEffectHidden(true, for: .top)"))
        let view = try #require(conversation.range(of: "struct ConversationView"))
        #expect(conversation[view.upperBound...].prefix(4000).contains("            .chatEdge()\n"),
                "on the conversation's scroll view itself")
    }

    /// Nothing under the bar at rest (the offset is minus the inset); a point
    /// of scrolling puts a message under it.
    @Test func somethingIsUnderTheBarOnlyOnceScrolled() {
        #expect(!TitleBarGlass.isUnder(offset: -38, inset: 38))
        #expect(!TitleBarGlass.isUnder(offset: 0, inset: 0))
        #expect(TitleBarGlass.isUnder(offset: -30, inset: 38))
        #expect(TitleBarGlass.isUnder(offset: 400, inset: 38))
    }

    /// The bar blurs what is under it and is tinted with the chat's own colour
    /// over the blur, so it stays that colour (the sidebar's material alone
    /// turned it lighter) and is a little transparent.
    @Test func theBarBlursAndStaysTheChatsColour() throws {
        let content = try PartDrawingTests.source("ContentView.swift")
        let glass = try #require(content.range(of: "struct TitleBarGlass"))
        let body = String(content[glass.upperBound...].prefix(2400))
        #expect(body.contains("BehindWindowBlur(material: TitleBarGlass.material, blending: .withinWindow)"), "a blur")
        #expect(body.contains("Ground.chat.opacity(TitleBarGlass.opacity)"), "tinted with the chat's colour")
        #expect(TitleBarGlass.opacity > 0.5 && TitleBarGlass.opacity < 1, "a bit transparent")
        #expect(!body.contains("UserDefaults"))
    }

}
