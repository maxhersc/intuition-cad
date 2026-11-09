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
                "the buttons are Athena's own glyphs: two squares, and the new-design pencil")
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
}
