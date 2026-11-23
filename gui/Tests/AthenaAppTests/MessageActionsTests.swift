import AppKit
import Foundation
import SwiftUI
import Testing
@testable import AthenaApp

/// Copy and Edit beside a sent message: they show when the pointer is anywhere
/// along the message's row, copy its words, and Edit puts the sentence back in
/// the message box with its part and file pills.
@MainActor
struct MessageActionsTests {
    static let lid = Mention(kind: .part, name: "Lid")

    @Test func editKeepsThePillsThatStillMeanSomethingAndWritesTheRestAsNames() {
        let photo = Mention(kind: .photo, name: "ref.png")
        let marked = Mention.marked(2)
        let edit = UserBubble.editable(
            text: "make [part Lid] like [photo ref.png], and fix [marked render 2]",
            mentions: [Self.lid, photo, marked])
        #expect(edit.mentions == [Self.lid])
        #expect(edit.text == "make [part Lid] like ref.png, and fix Marked render 2", "\(edit.text)")
    }

    @Test func copyIsTheWordsWithEachReferenceAsItsName() {
        let bubble = UserBubble(text: "make [part Lid] thinner", image: nil, mentions: [.init(Self.lid)])
        #expect(bubble.plainText == "make Lid thinner", "\(bubble.plainText)")
    }

    @Test func editPutsTheSentenceBackInTheBoxAsItWasWritten() {
        let model = AppModel(live: false)
        model.editPrompt(text: "make [part Lid] thinner", mentions: [Self.lid])
        #expect(model.promptToEdit?.text == "make [part Lid] thinner")
        let (controller, _) = PromptEditorTests.editor()
        controller.load(SentSentence.attributed("old words", mentions: []))
        controller.load(SentSentence.attributed("make [part Lid] thinner", mentions: [Self.lid]))
        let sentence = controller.serialized()
        #expect(sentence.text == "make [part Lid] thinner", "\(sentence.text)")
        #expect(sentence.mentions == [Self.lid])
    }

    @Test func theButtonsShowAlongTheWholeRowAndLeaveTheWrapAlone() throws {
        let source = try PartDrawingTests.source("ConversationView.swift")
        #expect(source.contains(".contentShape(.rect)\n        .onHover { hovering = $0 }"), "the whole row is the hover area")
        #expect(source.contains(".opacity(hovering ? 1 : 0)") && source.contains(".allowsHitTesting(hovering)"))
        #expect(source.contains(".overlay(alignment: .leading) {\n                        actions"), "outside the bubble's width")
        #expect(source.contains("\"Copy message\"") && source.contains("\"Edit message\""))
        #expect(source.contains("model.editPrompt("))
        #expect(source.contains("Glyph(shape: CopyShape()") && source.contains("Glyph(shape: PencilShape()"),
                "the buttons are Intuition CAD's own glyphs: two squares, and the new-design pencil")
        #expect(!source.contains("\"doc.on.doc\"") && !source.contains("\"pencil\""))
    }

    /// The two glyphs, large, beside the new-design icon they come from.
    @Test func theGlyphsDraw() throws {
        let model = AppModel(live: false)
        for dark in [false, true] {
            let row = ZStack {
                Ground.chat
                HStack(spacing: 28) {
                    Glyph(shape: NewDesignShape(), width: 64, height: 64)
                    Glyph(shape: PencilShape(), width: 64, height: 64)
                    Glyph(shape: CopyShape(), width: 64, height: 64, lineWidth: 5)
                    HStack(spacing: 2) {
                        Glyph(shape: CopyShape(), width: 18, height: 18, lineWidth: 1.6)
                        Glyph(shape: PencilShape(), width: 15, height: 15)
                    }
                }
                .foregroundStyle(.secondary)
            }
            .frame(width: 440, height: 120)
            _ = try #require(DesignWindowRenderTests.render(
                model, as: "message-glyphs\(dark ? "-dark" : "")", dark: dark,
                size: CGSize(width: 440, height: 120), root: AnyView(row)))
        }
    }

    /// Drawn with the buttons showing, light and dark.
    @Test func theButtonsDraw() throws {
        let model = AppModel(live: false)
        for dark in [false, true] {
            let row = ZStack {
                Ground.chat
                VStack(spacing: 16) {
                    UserBubble(text: "make [part Lid] thinner than the base", image: nil,
                               mentions: [.init(Self.lid)], onEdit: {}, startsHovered: true)
                    UserBubble(text: "Make the handle longer", image: nil, onEdit: {})
                }
                .padding(20)
            }
            .frame(width: 640, height: 200)
            let rep = try #require(DesignWindowRenderTests.render(
                model, as: "message-actions\(dark ? "-dark" : "")", dark: dark,
                size: CGSize(width: 640, height: 200), root: AnyView(row)))
            #expect(rep.pixelsWide >= 640)
        }
    }

    // MARK: A marked render in the box: preview and rename

    @Test func aMarkedRenderCanBeNamedAndIsThenCalledByItsName() throws {
        let model = try PartDrawingTests.model()
        model.toggleDrawingOnPart(stage: CGSize(width: 400, height: 300))
        model.addPartStroke([CanvasPoint(10, 10), CanvasPoint(80, 60)])
        model.partMoved()
        model.partStageSize = CGSize(width: 400, height: 300)
        model.addPartStrokePoint(CGPoint(x: 0.2, y: 0.2))
        model.addPartStrokePoint(CGPoint(x: 0.6, y: 0.5))
        model.finishPartStroke()
        model.partMoved()
        let first = try #require(model.sheetCanvases.first?.id)
        let second = try #require(model.sheetCanvases.last?.id)
        #expect(model.mentionableRenders.map(\.name) == ["render 1", "render 2"])
        model.renameCanvas(first, to: "  Roof  ")
        #expect(model.mentionableRenders.map(\.name) == ["Roof", "render 2"])
        let roof = model.mentionableRenders[0]
        #expect(roof.title == "Roof" && roof.inlineToken == "[marked Roof]" && roof.markedNumber == nil)
        #expect(roof.wire == ["kind": "marked", "name": "Roof"])
        let context = MentionContext(drawings: model.sheetCanvases)
        #expect(context.drawing(for: roof)?.id == first, "found by the name it was given")
        #expect(context.drawing(for: Mention.marked(2))?.id == second, "and the other by its number")
        model.renameCanvas(second, to: "Roof")
        #expect(model.mentionableRenders.map(\.name) == ["Roof", "Roof 2"], "two never share a name")
        model.renameCanvas(first, to: "")
        #expect(model.mentionableRenders.map(\.name) == ["render 1", "Roof 2"], "an empty name takes it away")
    }

    @Test func aRightClickCatcherAnswersOnlyARightClick() throws {
        var asked = 0
        let catcher = RightClickArea.Catcher(frame: NSRect(x: 0, y: 0, width: 40, height: 20))
        catcher.action = { asked += 1 }
        #expect(catcher.hitTest(NSPoint(x: 10, y: 10)) == nil, "movement and left clicks pass through")
        let event = try #require(NSEvent.mouseEvent(
            with: .rightMouseDown, location: NSPoint(x: 10, y: 10), modifierFlags: [], timestamp: 0,
            windowNumber: 0, context: nil, eventNumber: 0, clickCount: 1, pressure: 1))
        catcher.rightMouseDown(with: event)
        #expect(asked == 1)
        let left = try #require(NSEvent.mouseEvent(
            with: .leftMouseDown, location: NSPoint(x: 10, y: 10), modifierFlags: [.control], timestamp: 0,
            windowNumber: 0, context: nil, eventNumber: 0, clickCount: 1, pressure: 1))
        catcher.mouseDown(with: left)
        #expect(asked == 2, "control-click is a right click")
    }

    @Test func theChipPreviewsOnHoverAndRenamesOnRightClick() throws {
        let source = try PartDrawingTests.source("CanvasView.swift")
        let chip = try #require(source.range(of: "struct CanvasChip"))
        let body = String(source[chip.lowerBound...])
        #expect(body.contains(".popover(isPresented: $previewing") && body.contains("MentionPreview("))
        #expect(body.contains(".popover(isPresented: $naming") && body.contains(".overlay { RightClickArea"))
        #expect(body.contains("milliseconds(350)"), "not at once: the wait the pills' preview has")
        #expect(!body.contains(".help(\"Open this drawing\")"), "the preview replaces the tooltip")
        #expect(try PartDrawingTests.source("ConversationView.swift").contains("model.renameCanvas("))
    }

    /// The preview a chip opens: the page itself, under its name.
    @Test func thePreviewDrawsThePage() throws {
        let model = try PartDrawingTests.model()
        model.toggleDrawingOnPart(stage: CGSize(width: 400, height: 300))
        model.addPartStroke([CanvasPoint(10, 10), CanvasPoint(120, 90)])
        model.partMoved()
        let page = try #require(model.sheetCanvases.first)
        let box = ZStack {
            Ground.chat
            MentionPreview(mention: Mention.marked(1), context: MentionContext(drawings: [page]), caption: "Roof")
                .padding(10)
        }
        .frame(width: 260, height: 240)
        _ = try #require(DesignWindowRenderTests.render(
            model, as: "chip-preview", size: CGSize(width: 260, height: 240), root: AnyView(box)))
    }
}
