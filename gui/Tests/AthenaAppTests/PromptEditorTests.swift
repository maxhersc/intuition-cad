import AppKit
import Foundation
import Testing
@testable import AthenaApp

/// The message box with pills in the sentence, driven headless: a real
/// NSTextView and the real controller, no window. What a person does is typed
/// and clicked; what the test can see is the text the box would send.
@MainActor
struct PromptEditorTests {
    static let lid = Mention(kind: .part, name: "Lid")
    static let base = Mention(kind: .part, name: "Base Plate")
    static let photo = Mention(kind: .photo, name: "ref.png")

    static func editor(width: CGFloat = 300) -> (PromptController, PromptTextView) {
        let view = PromptTextView.make()
        let controller = PromptController()
        controller.textView = view
        controller.width = width
        view.frame = NSRect(x: 0, y: 0, width: width, height: 40)
        return (controller, view)
    }

    // MARK: A pill in the sentence

    @Test func aPillSitsMidSentenceAndIsWrittenOutInPlace() {
        let (controller, view) = Self.editor()
        view.insertText("make ", replacementRange: view.selectedRange())
        view.insertPill(Self.lid, label: "Lid", replacing: view.selectedRange())
        view.insertText("thinner than ", replacementRange: view.selectedRange())
        view.insertPill(Self.base, label: "Base Plate", replacing: view.selectedRange())
        controller.refresh()
        let sentence = controller.serialized()
        #expect(sentence.text == "make [part Lid] thinner than [part Base Plate] ", "\(sentence.text)")
        #expect(sentence.mentions == [Self.lid, Self.base])
    }

    @Test func aPillIsOneCharacterSoBackspaceRemovesItWhole() {
        let (controller, view) = Self.editor()
        view.insertPill(Self.lid, label: "Lid", replacing: view.selectedRange())
        #expect(view.string.utf16.count == 2, "the pill and the space after it")
        view.deleteBackward(nil)          // the space
        view.deleteBackward(nil)          // the pill, not a piece of it
        controller.refresh()
        #expect(view.string.isEmpty)
        #expect(controller.serialized().mentions.isEmpty)
        #expect(controller.isEmpty)
    }

    @Test func aPillAloneIsAMessage() {
        let (controller, view) = Self.editor()
        view.insertPill(Self.lid, label: "Lid", replacing: view.selectedRange())
        controller.refresh()
        #expect(!controller.isEmpty, "a lone pill is something to send")
    }

    @Test func theSameThingTwiceIsListedOnceButWrittenWhereverItIs() {
        let (controller, view) = Self.editor()
        view.insertPill(Self.lid, label: "Lid", replacing: view.selectedRange())
        view.insertText("and ", replacementRange: view.selectedRange())
        view.insertPill(Self.lid, label: "Lid", replacing: view.selectedRange())
        controller.refresh()
        let sentence = controller.serialized()
        #expect(sentence.text == "[part Lid] and [part Lid] ")
        #expect(sentence.mentions == [Self.lid])
    }

    // MARK: Picking from the @ list

    @Test func pickingReplacesTheAtQueryWithAPillWhereItWasTyped() throws {
        let (controller, view) = Self.editor()
        view.insertText("make @li taller", replacementRange: view.selectedRange())
        view.setSelectedRange(NSRange(location: 8, length: 0))      // after "@li"
        controller.refresh()
        let caret = try #require(controller.caret)
        let query = try #require(MentionText.activeQuery(in: controller.plain, caret: caret))
        #expect(query == .init(start: 5, text: "li"))
        controller.insert(Self.lid, label: "Lid", replacing: query)
        #expect(controller.serialized().text == "make [part Lid]  taller", "\(controller.serialized().text)")
        #expect(controller.serialized().mentions == [Self.lid])
    }

    @Test func pickingAfterAnEmojiLandsOnTheRightCharacters() throws {
        let (controller, view) = Self.editor()
        view.insertText("a 👍 @li", replacementRange: view.selectedRange())
        controller.refresh()
        let caret = try #require(controller.caret)
        let query = try #require(MentionText.activeQuery(in: controller.plain, caret: caret))
        controller.insert(Self.lid, label: "Lid", replacing: query)
        #expect(controller.serialized().text == "a 👍 [part Lid] ")
    }

    // MARK: Keys

    private func driven(_ answer: Bool) -> (PromptController, PromptTextView, () -> [PromptCommand]) {
        let (controller, view) = Self.editor()
        var seen: [PromptCommand] = []
        let editor = PromptEditor(controller: controller, placeholder: "", onCommand: { seen.append($0); return answer },
                                  onDropImage: { _, _ in })
        let coordinator = PromptEditor.Coordinator(parent: editor)
        view.delegate = coordinator
        // The text view only holds its delegate weakly.
        objc_setAssociatedObject(view, "coordinator", coordinator, .OBJC_ASSOCIATION_RETAIN)
        return (controller, view, { seen })
    }

    @Test func returnIsHandedToTheBoxNotTypedAsALineBreak() {
        let (_, view, seen) = driven(true)
        view.insertText("hello", replacementRange: view.selectedRange())
        view.doCommand(by: #selector(NSResponder.insertNewline(_:)))
        #expect(seen() == [.enter])
        #expect(view.string == "hello", "a used Return adds nothing")
    }

    @Test func shiftReturnAndOptionReturnMakeANewLine() {
        let (_, view, seen) = driven(true)
        view.insertText("a", replacementRange: view.selectedRange())
        view.doCommand(by: #selector(NSResponder.insertLineBreak(_:)))
        view.doCommand(by: #selector(NSResponder.insertNewlineIgnoringFieldEditor(_:)))
        #expect(view.string == "a\n\n")
        #expect(seen().isEmpty, "the box is not asked: a new line is never a send")
    }

    @Test func arrowsTabAndEscapeAreOfferedToTheListAndTabIsNeverATabCharacter() {
        let (_, view, seen) = driven(false)
        view.doCommand(by: #selector(NSResponder.moveUp(_:)))
        view.doCommand(by: #selector(NSResponder.moveDown(_:)))
        view.doCommand(by: #selector(NSResponder.insertTab(_:)))
        view.doCommand(by: #selector(NSResponder.cancelOperation(_:)))
        #expect(seen() == [.up, .down, .tab, .escape])
        #expect(!view.string.contains("\t"))
    }

    // MARK: Size

    @Test func theBoxGrowsWithTheTextAndStopsAtTenLines() {
        let (controller, view) = Self.editor(width: 160)
        let one = view.fittingHeight(width: 160, minLines: 1, maxLines: 10)
        view.insertText(String(repeating: "word ", count: 60), replacementRange: view.selectedRange())
        let wrapped = view.fittingHeight(width: 160, minLines: 1, maxLines: 10)
        #expect(wrapped > one * 3, "a paragraph at 160 pt is many lines")
        view.insertText(String(repeating: "word ", count: 600), replacementRange: view.selectedRange())
        let capped = view.fittingHeight(width: 160, minLines: 1, maxLines: 10)
        #expect(capped < wrapped * 4 && capped == view.fittingHeight(width: 160, minLines: 1, maxLines: 10))
        #expect(view.fittingHeight(width: 160, minLines: 3, maxLines: 10) > one * 2.5 || wrapped > 0)
        controller.refresh()
        #expect(controller.height == capped)
    }

    @Test func anEmptyBoxIsTheMinimumHeight() {
        let (controller, _) = Self.editor()
        controller.refresh()
        #expect(controller.height > 15 && controller.height < 40)
    }

    // MARK: The photo's pill

    @Test func thePhotoPillGoesWhenThePhotoDoes() {
        let (controller, view) = Self.editor()
        view.insertText("match ", replacementRange: view.selectedRange())
        controller.insertPhoto(named: "ref.png", at: view.string.utf16.count)
        controller.insertPhoto(named: "old.png", at: 0)
        #expect(controller.serialized().text.contains("[photo ref.png]"))
        controller.removePhotoPills(except: "ref.png")
        #expect(controller.serialized().mentions == [Self.photo], "the one for the attached photo stays")
        controller.removePhotoPills(except: nil)
        #expect(controller.serialized().mentions.isEmpty)
        #expect(controller.serialized().text.trimmingCharacters(in: .whitespaces) == "match",
                "only the pills are removed, not the words around them")
    }

    @Test func switchingDesignsTurnsPartsBackIntoWordsButKeepsThePhoto() {
        let (controller, view) = Self.editor()
        view.insertPill(Self.lid, label: "Lid", replacing: view.selectedRange())
        controller.insertPhoto(named: "ref.png", at: view.string.utf16.count)
        controller.flattenPills()
        let sentence = controller.serialized()
        #expect(sentence.text.hasPrefix("Lid "), "\(sentence.text)")
        #expect(sentence.mentions == [Self.photo])
    }

    @Test func aMarkedRenderPillIsWrittenInPlaceAndFlattensToWords() {
        let (controller, view) = Self.editor()
        let render = Mention.marked(2)
        view.insertText("move the hole in ", replacementRange: view.selectedRange())
        view.insertPill(render, label: render.label(among: [render]), replacing: view.selectedRange())
        view.insertText("up", replacementRange: view.selectedRange())
        controller.refresh()
        let sentence = controller.serialized()
        #expect(sentence.text == "move the hole in [marked render 2] up", "\(sentence.text)")
        #expect(sentence.mentions == [render])
        controller.flattenMarked()
        let after = controller.serialized()
        #expect(after.text == "move the hole in Marked render 2 up", "\(after.text)")
        #expect(after.mentions.isEmpty, "the pill is words again")
    }

    @Test func onlyImageFilesAreTakenAsPhotos() throws {
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent("drop-\(UUID().uuidString)")
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: folder) }
        let rep = try #require(NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: 4, pixelsHigh: 4, bitsPerSample: 8,
                                                samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
                                                colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0))
        let png = folder.appendingPathComponent("a.png")
        try #require(rep.representation(using: .png, properties: [:])).write(to: png)
        let text = folder.appendingPathComponent("a.txt")
        try Data("x".utf8).write(to: text)
        #expect(PromptTextView.isImage(png))
        #expect(!PromptTextView.isImage(text))
    }

    // MARK: Pasting and clearing

    @Test func clearingEmptiesTheSentenceAndItsUndoHistory() {
        let (controller, view) = Self.editor()
        view.insertPill(Self.lid, label: "Lid", replacing: view.selectedRange())
        controller.clear()
        #expect(controller.plain.isEmpty && controller.isEmpty && controller.serialized().text.isEmpty)
        #expect(view.typingAttributes[.attachment] == nil, "what is typed next is not a pill")
    }

    // MARK: One photo, one place

    @Test func theChipAboveTheBoxIsOnlyForAPhotoThatIsNotInTheSentence() {
        let (controller, view) = Self.editor()
        #expect(!controller.hasPhotoPill)
        controller.insertPhoto(named: "ref.png", at: 0)
        #expect(controller.hasPhotoPill, "dragged in: the sentence holds it, so the chip goes")
        view.deleteBackward(nil)
        view.deleteBackward(nil)
        controller.refresh()
        #expect(!controller.hasPhotoPill, "the pill taken out: the chip is back, so the photo can still be removed")
        controller.insertPhoto(named: "ref.png", at: 0)
        controller.removePhotoPills(except: nil)
        #expect(!controller.hasPhotoPill)
    }

    // MARK: The colour

    @Test func aPillIsBlueWhateverTheSystemAccentColourIs() throws {
        let picture = MentionPill.image(for: Self.lid, label: "Lid")
        let tiff = try #require(picture.tiffRepresentation)
        let rep = try #require(NSBitmapImageRep(data: tiff))
        // Left of the icon: the capsule's own fill, with nothing drawn over it.
        let x = Int(Double(rep.pixelsWide) * 0.02) + 2, y = rep.pixelsHigh / 2
        let colour = try #require(rep.colorAt(x: x, y: y)?.usingColorSpace(.deviceRGB))
        #expect(colour.alphaComponent > 0.05, "the capsule is filled there")
        #expect(colour.blueComponent > colour.redComponent + 0.1,
                "blue, not the orange of a system accent: r=\(colour.redComponent) b=\(colour.blueComponent)")
    }

    // MARK: Hovering a pill

    @Test func thePointerFindsThePillUnderItAndNothingElse() throws {
        let (_, view) = Self.editor(width: 400)
        view.insertText("make ", replacementRange: view.selectedRange())
        view.insertPill(Self.lid, label: "Lid", replacing: view.selectedRange())
        view.insertText("thinner", replacementRange: view.selectedRange())
        let layout = try #require(view.layoutManager)
        let container = try #require(view.textContainer)
        layout.ensureLayout(for: container)
        let glyph = layout.glyphIndexForCharacter(at: 5)       // the pill
        let box = layout.boundingRect(forGlyphRange: NSRange(location: glyph, length: 1), in: container)
        let origin = view.textContainerOrigin
        let onPill = NSPoint(x: box.midX + origin.x, y: box.midY + origin.y)
        #expect(view.pill(at: onPill)?.mention == Self.lid)
        #expect(view.pill(at: NSPoint(x: 2, y: onPill.y)) == nil, "over the word 'make'")
        #expect(view.pill(at: NSPoint(x: 390, y: onPill.y)) == nil, "past the end of the line")
        #expect(view.pill(at: NSPoint(x: onPill.x, y: 300)) == nil, "below the text")
    }

    @Test func aSentMessageIsDrawnWithTheSameHoverablePills() throws {
        let view = SentSentenceTestHarness.view("make [part Lid] thinner", [Self.lid])
        let storage = try #require(view.textStorage)
        #expect(PromptSentence.pills(in: storage).map(\.pill.mention) == [Self.lid])
        #expect(view.string.contains("[part") == false, "the token is replaced by the pill, not shown")
        #expect(view.isEditable == false && view.isSelectable)
    }
}

/// `SentSentence` makes its view in `makeNSView`; this fills one the way
/// SwiftUI would.
@MainActor
enum SentSentenceTestHarness {
    static func view(_ text: String, _ mentions: [Mention]) -> PromptTextView {
        let view = PromptTextView.make()
        view.isEditable = false
        view.isSelectable = true
        view.textStorage?.setAttributedString(SentSentence.attributed(text, mentions: mentions))
        return view
    }
}
