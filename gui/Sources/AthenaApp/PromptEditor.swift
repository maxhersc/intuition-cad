import AppKit
import SwiftUI

// The message box, with pills in the sentence.
//
// A SwiftUI `TextField` cannot hold anything but characters, so a part or a
// file picked with @ could only be a chip above the box. This is an NSTextView
// whose text may contain a pill — an attachment drawn as a small tinted
// capsule — anywhere in the sentence, which is what gives "make @Lid thinner
// than @Base" its meaning. A pill is ONE character to the text view: the caret
// steps over it and Backspace removes it whole.
//
// Nothing here knows about the pipeline. `PromptController.serialized()` is the
// seam: the sentence with each pill written as `[kind name]`, and the list of
// what the pills were. See `mentions.py` for what the lead makes of them.

// MARK: - The pill

nonisolated enum MentionPill {
    static let height: CGFloat = 22
    static let maxLabel: CGFloat = 240

    /// A pill as a picture. Drawn when it is shown rather than once, so it
    /// follows the light or dark appearance of whatever it lands in. Always
    /// blue — `systemBlue`, not the system's accent colour, which is whatever
    /// the person chose in System Settings.
    static func image(for mention: Mention, label: String, fontSize: CGFloat = 15) -> NSImage {
        let font = NSFont.systemFont(ofSize: fontSize, weight: .medium)
        let style = NSMutableParagraphStyle()
        style.lineBreakMode = .byTruncatingMiddle
        let attributes: [NSAttributedString.Key: Any] = [.font: font, .paragraphStyle: style]
        let measured = ceil(NSAttributedString(string: label, attributes: attributes).size().width)
        let textWidth = min(measured, maxLabel)
        let size = NSSize(width: 8 + 14 + 5 + textWidth + 9, height: height)
        let symbol = NSImage(systemSymbolName: mention.symbol, accessibilityDescription: nil)?
            .withSymbolConfiguration(.init(pointSize: 12, weight: .regular))
        return NSImage(size: size, flipped: false) { rect in
            let capsule = NSBezierPath(roundedRect: rect.insetBy(dx: 0.5, dy: 0.5), xRadius: 7, yRadius: 7)
            NSColor.systemBlue.withAlphaComponent(0.16).setFill()
            capsule.fill()
            if let symbol {
                let tinted = NSImage(size: symbol.size, flipped: false) { box in
                    symbol.draw(in: box)
                    NSColor.systemBlue.set()
                    box.fill(using: .sourceIn)
                    return true
                }
                tinted.draw(in: NSRect(x: 8, y: (rect.height - symbol.size.height) / 2,
                                       width: symbol.size.width, height: symbol.size.height))
            }
            var drawn = attributes
            drawn[.foregroundColor] = NSColor.labelColor
            let line = (label as NSString).size(withAttributes: attributes).height
            (label as NSString).draw(
                in: NSRect(x: 8 + 14 + 5, y: (rect.height - line) / 2, width: textWidth, height: line),
                withAttributes: drawn)
            return true
        }
    }
}

/// A pill in the text. Holds the mention so the sentence can be written out
/// from the text itself, never from a second list that could drift from it.
nonisolated final class MentionAttachment: NSTextAttachment {
    let mention: Mention
    let label: String

    // The superclass's initialisers are not main-actor, so neither is this.
    nonisolated init(mention: Mention, label: String) {
        self.mention = mention
        self.label = label
        super.init(data: nil, ofType: nil)
        let picture = MentionPill.image(for: mention, label: label)
        image = picture
        // Sat so the capsule's middle is the middle of the line's lower-case
        // letters rather than resting on the baseline.
        bounds = CGRect(x: 0, y: -6, width: picture.size.width, height: picture.size.height)
    }

    nonisolated required init?(coder: NSCoder) { fatalError("pills are not archived") }
}

// MARK: - The sentence, written out

enum PromptSentence {
    /// The text with each pill written out in place as `[kind name]`, and the
    /// pills in the order they first appear, once each.
    static func serialize(_ text: NSAttributedString) -> (text: String, mentions: [Mention]) {
        var out = ""
        var mentions: [Mention] = []
        let whole = NSRange(location: 0, length: text.length)
        text.enumerateAttributes(in: whole) { attributes, range, _ in
            if let pill = attributes[.attachment] as? MentionAttachment {
                out += pill.mention.inlineToken
                if !mentions.contains(pill.mention) { mentions.append(pill.mention) }
            } else {
                // Any other attachment character is not text.
                out += text.attributedSubstring(from: range).string.replacingOccurrences(of: "\u{FFFC}", with: "")
            }
        }
        return (out, mentions)
    }

    /// The pills' ranges, in order.
    static func pills(in text: NSAttributedString) -> [(range: NSRange, pill: MentionAttachment)] {
        var found: [(NSRange, MentionAttachment)] = []
        text.enumerateAttribute(.attachment, in: NSRange(location: 0, length: text.length)) { value, range, _ in
            if let pill = value as? MentionAttachment { found.append((range, pill)) }
        }
        return found
    }
}

// MARK: - Previewing a pill on hover

/// The small pop-up that previews a pill while the pointer rests on it.
@MainActor
final class MentionHover {
    private var popover: NSPopover?
    private var showing: String?
    private var waiting: Task<Void, Never>?

    /// The pill under the pointer, or nil when it is over nothing. A pill that
    /// is already shown (or about to be) is left alone, so a pointer moving
    /// within it does not start the wait again.
    func update(_ target: (mention: Mention, rect: NSRect)?, in view: NSView, context: MentionContext) {
        guard let target else { hide(); return }
        if showing == target.mention.id { return }
        hide()
        showing = target.mention.id
        waiting = Task {
            // Not at once: a pointer passing over a pill is not asking.
            try? await Task.sleep(for: .milliseconds(350))
            guard !Task.isCancelled else { return }
            let popover = NSPopover()
            popover.behavior = .applicationDefined      // closed by `hide`, not by a click elsewhere
            popover.animates = true
            popover.contentViewController = NSHostingController(
                rootView: MentionPreview(mention: target.mention, context: context).padding(10))
            popover.show(relativeTo: target.rect, of: view, preferredEdge: .maxY)
            self.popover = popover
        }
    }

    func hide() {
        waiting?.cancel()
        waiting = nil
        popover?.close()
        popover = nil
        showing = nil
    }
}

// MARK: - The text view

/// What the box does with a key the text view would otherwise act on itself.
enum PromptCommand { case up, down, enter, tab, escape }

final class PromptTextView: NSTextView {
    static let fontSize: CGFloat = 17
    var placeholder = "" { didSet { needsDisplay = true } }
    /// An image file dropped on the box, and where in the text it landed (a
    /// UTF-16 offset).
    var onDropImage: ((URL, Int) -> Void)?
    /// What a preview needs to find what a pill names; asked when one is shown.
    var hoverContext: () -> MentionContext = { MentionContext() }
    private let hover = MentionHover()

    static func make() -> PromptTextView {
        let view = PromptTextView(frame: NSRect(x: 0, y: 0, width: 400, height: 24))
        view.font = .systemFont(ofSize: fontSize)
        view.textColor = .labelColor
        // The caret and the selection in ink and grey, not the system's accent
        // colour: the app is monochrome.
        view.insertionPointColor = .labelColor
        view.selectedTextAttributes = [.backgroundColor: NSColor.unemphasizedSelectedTextBackgroundColor]
        view.drawsBackground = false
        view.isRichText = true            // pills are attachments; pastes are made plain below
        view.importsGraphics = false
        view.allowsImageEditing = false
        view.allowsUndo = true
        view.isAutomaticQuoteSubstitutionEnabled = false
        view.isAutomaticDashSubstitutionEnabled = false
        view.isAutomaticTextReplacementEnabled = false
        view.isAutomaticSpellingCorrectionEnabled = false
        view.textContainerInset = NSSize(width: 0, height: 2)
        view.textContainer?.lineFragmentPadding = 0
        view.isHorizontallyResizable = false
        view.isVerticallyResizable = true
        view.autoresizingMask = [.width]
        view.textContainer?.widthTracksTextView = true
        view.typingAttributes = view.baseAttributes
        view.registerForDraggedTypes(view.registeredDraggedTypes + [.fileURL])
        return view
    }

    var baseAttributes: [NSAttributedString.Key: Any] {
        [.font: NSFont.systemFont(ofSize: Self.fontSize), .foregroundColor: NSColor.labelColor]
    }

    /// The box takes the keyboard when it first appears, as the field it
    /// replaces did. `PromptController.focus()` does the same later, when a run
    /// ends or another design is opened; at this point the view has a window
    /// and a first responder to become, which `onAppear` does not guarantee.
    override func viewDidMoveToWindow() {
        super.viewDidMoveToWindow()
        guard window != nil else { hover.hide(); return }
        DispatchQueue.main.async { [weak self] in
            guard let self, let window = self.window else { return }
            window.makeFirstResponder(self)
        }
    }

    // MARK: Hovering a pill

    override func updateTrackingAreas() {
        super.updateTrackingAreas()
        for area in trackingAreas where area.owner === self { removeTrackingArea(area) }
        addTrackingArea(NSTrackingArea(rect: .zero,
                                       options: [.mouseMoved, .mouseEnteredAndExited, .activeAlways, .inVisibleRect],
                                       owner: self))
    }

    /// The pill at *point* (in this view's coordinates) and its rectangle.
    func pill(at point: NSPoint) -> (mention: Mention, rect: NSRect)? {
        guard let layout = layoutManager, let container = textContainer, let storage = textStorage,
              storage.length > 0 else { return nil }
        let origin = textContainerOrigin
        let local = NSPoint(x: point.x - origin.x, y: point.y - origin.y)
        var fraction: CGFloat = 0
        let glyph = layout.glyphIndex(for: local, in: container, fractionOfDistanceThroughGlyph: &fraction)
        let box = layout.boundingRect(forGlyphRange: NSRange(location: glyph, length: 1), in: container)
        guard box.contains(local) else { return nil }
        let character = layout.characterIndexForGlyph(at: glyph)
        guard character < storage.length,
              let pill = storage.attribute(.attachment, at: character, effectiveRange: nil) as? MentionAttachment
        else { return nil }
        return (pill.mention, box.offsetBy(dx: origin.x, dy: origin.y))
    }

    override func mouseMoved(with event: NSEvent) {
        super.mouseMoved(with: event)
        hover.update(pill(at: convert(event.locationInWindow, from: nil)), in: self, context: hoverContext())
    }

    override func mouseExited(with event: NSEvent) {
        super.mouseExited(with: event)
        hover.hide()
    }

    override func mouseDown(with event: NSEvent) {
        hover.hide()
        super.mouseDown(with: event)
    }

    override func keyDown(with event: NSEvent) {
        hover.hide()
        super.keyDown(with: event)
    }

    /// Plain text only: a paste from a web page must not bring its fonts and
    /// colours into the sentence.
    override func paste(_ sender: Any?) { pasteAsPlainText(sender) }

    override func draw(_ dirtyRect: NSRect) {
        super.draw(dirtyRect)
        guard string.isEmpty, !placeholder.isEmpty else { return }
        let origin = NSPoint(x: textContainerInset.width + (textContainer?.lineFragmentPadding ?? 0),
                             y: textContainerInset.height)
        (placeholder as NSString).draw(at: origin, withAttributes: [
            .font: NSFont.systemFont(ofSize: Self.fontSize),
            .foregroundColor: NSColor.placeholderTextColor,
        ])
    }

    /// Put a pill, and a space after it, in place of *range*. Goes through
    /// `insertText` so it is one step of undo and the delegate hears of it.
    func insertPill(_ mention: Mention, label: String, replacing range: NSRange) {
        let sentence = NSMutableAttributedString(attachment: MentionAttachment(mention: mention, label: label))
        sentence.addAttributes(baseAttributes, range: NSRange(location: 0, length: sentence.length))
        sentence.append(NSAttributedString(string: " ", attributes: baseAttributes))
        insertText(sentence, replacementRange: range)
        typingAttributes = baseAttributes
    }

    /// How tall the text is at this width, between *minLines* and *maxLines*
    /// lines of it. Beyond the top the box scrolls.
    func fittingHeight(width: CGFloat, minLines: Int, maxLines: Int) -> CGFloat {
        guard let container = textContainer, let layout = layoutManager else { return 24 }
        container.containerSize = NSSize(width: max(width, 1), height: .greatestFiniteMagnitude)
        layout.ensureLayout(for: container)
        let line = layout.defaultLineHeight(for: NSFont.systemFont(ofSize: Self.fontSize))
        let inset = textContainerInset.height * 2
        let used = layout.usedRect(for: container).height + inset
        return min(max(used, line * CGFloat(max(minLines, 1)) + inset), line * CGFloat(maxLines) + inset)
    }

    // MARK: Dropping the photo into the sentence

    private func droppedImages(_ sender: NSDraggingInfo) -> [URL] {
        let urls = sender.draggingPasteboard.readObjects(
            forClasses: [NSURL.self], options: [.urlReadingFileURLsOnly: true]) as? [URL] ?? []
        return urls.filter { Self.isImage($0) }
    }

    static func isImage(_ url: URL) -> Bool {
        (try? url.resourceValues(forKeys: [.contentTypeKey]).contentType)?.conforms(to: .image) ?? false
    }

    override func draggingEntered(_ sender: NSDraggingInfo) -> NSDragOperation {
        droppedImages(sender).isEmpty ? super.draggingEntered(sender) : .copy
    }

    override func draggingUpdated(_ sender: NSDraggingInfo) -> NSDragOperation {
        guard !droppedImages(sender).isEmpty else { return super.draggingUpdated(sender) }
        // Show where it will land, as a dragged piece of text does.
        setSelectedRange(NSRange(location: characterIndexForInsertion(at: convert(sender.draggingLocation, from: nil)),
                                 length: 0))
        return .copy
    }

    override func performDragOperation(_ sender: NSDraggingInfo) -> Bool {
        guard let url = droppedImages(sender).first else { return super.performDragOperation(sender) }
        let index = characterIndexForInsertion(at: convert(sender.draggingLocation, from: nil))
        onDropImage?(url, index)
        return true
    }
}

/// The scroll view the text view lives in. Tells the controller its width so
/// the height can follow.
final class PromptScrollView: NSScrollView {
    var onWidth: ((CGFloat) -> Void)?
    private var lastWidth: CGFloat = 0

    override func layout() {
        super.layout()
        if abs(contentSize.width - lastWidth) > 0.5 {
            lastWidth = contentSize.width
            onWidth?(lastWidth)
        }
    }
}

// MARK: - The controller

/// What the rest of the box needs of the editor: the sentence as it stands,
/// where the caret is, how tall to be, and the few things done to it from
/// outside (insert a pill, clear it, pull the photo's pill out).
@MainActor @Observable
final class PromptController {
    /// The text as the text view holds it: a pill is one U+FFFC character.
    private(set) var plain = ""
    /// The caret, in Characters of `plain`; nil while something is selected.
    private(set) var caret: Int?
    private(set) var height: CGFloat = 26
    /// Whether the photo is in the sentence as a pill. The chip above the box
    /// is for a photo that is not, so one photo is never in two places.
    private(set) var hasPhotoPill = false
    var isEmpty: Bool { plain.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty }

    @ObservationIgnored weak var textView: PromptTextView?
    @ObservationIgnored var width: CGFloat = 0
    @ObservationIgnored var minLines = 1
    @ObservationIgnored let maxLines = 10

    /// Take in what the text view says now. Called after every edit, move and
    /// change of width.
    func refresh() {
        guard let view = textView else { return }
        if view.string != plain { plain = view.string }
        let selection = view.selectedRange()
        let now = selection.length == 0
            ? MentionText.characterOffset(utf16: selection.location, in: view.string) : nil
        if now != caret { caret = now }
        let photo = view.textStorage.map { PromptSentence.pills(in: $0).contains { $0.pill.mention.kind == .photo } } ?? false
        if photo != hasPhotoPill { hasPhotoPill = photo }
        if width > 0 {
            let fit = view.fittingHeight(width: width, minLines: minLines, maxLines: maxLines)
            if abs(fit - height) > 0.5 { height = fit }
        }
    }

    func focus() { textView.map { $0.window?.makeFirstResponder($0) } }
    func blur() { textView.map { $0.window?.makeFirstResponder(nil) } }

    /// The sentence written out, and the pills in it.
    func serialized() -> (text: String, mentions: [Mention]) {
        guard let storage = textView?.textStorage else { return ("", []) }
        return PromptSentence.serialize(storage)
    }

    func clear() {
        guard let view = textView, let storage = view.textStorage else { return }
        storage.setAttributedString(NSAttributedString())
        view.typingAttributes = view.baseAttributes
        view.undoManager?.removeAllActions()
        refresh()
    }

    /// Put a sentence in the box in place of what is there, the caret at its end.
    func load(_ sentence: NSAttributedString) {
        guard let view = textView, let storage = view.textStorage else { return }
        storage.setAttributedString(sentence)
        view.typingAttributes = view.baseAttributes
        view.setSelectedRange(NSRange(location: storage.length, length: 0))
        view.undoManager?.removeAllActions()
        refresh()
    }

    /// Replace the `@query` being typed with a pill.
    func insert(_ mention: Mention, label: String, replacing query: MentionText.Query) {
        guard let view = textView, let caret,
              let range = MentionText.utf16Range(characters: query.start, caret, in: view.string) else { return }
        view.insertPill(mention, label: label, replacing: range)
        refresh()
    }

    /// A pill for *mention* where the caret is (at the end when there is none).
    func insertAtCaret(_ mention: Mention, label: String) {
        guard let view = textView else { return }
        let end = view.string.utf16.count
        let at = caret.flatMap { MentionText.utf16Range(characters: $0, $0, in: view.string)?.location } ?? end
        view.insertPill(mention, label: label, replacing: NSRange(location: min(at, end), length: 0))
        refresh()
    }

    /// A pill for the photo at *offset* (UTF-16) in the text.
    func insertPhoto(named name: String, at offset: Int) {
        guard let view = textView else { return }
        let at = min(max(offset, 0), view.string.utf16.count)
        view.insertPill(Mention(kind: .photo, name: name), label: Mention(kind: .photo, name: name).label(among: []),
                        replacing: NSRange(location: at, length: 0))
        refresh()
    }

    /// Take out the photo's pills, except one for *keeping*: the photo was
    /// removed or replaced, and a pill for a picture that is gone would point
    /// at nothing.
    func removePhotoPills(except keeping: String?) {
        guard let view = textView, let storage = view.textStorage else { return }
        for (range, pill) in PromptSentence.pills(in: storage).reversed()
        where pill.mention.kind == .photo && pill.mention.name != keeping {
            storage.replaceCharacters(in: range, with: "")
        }
        refresh()
    }

    /// Turn the marked-render pills back into their names, as words.
    func flattenMarked() {
        guard let view = textView, let storage = view.textStorage else { return }
        for (range, pill) in PromptSentence.pills(in: storage).reversed() where pill.mention.kind == .marked {
            storage.replaceCharacters(in: range, with: NSAttributedString(
                string: pill.label, attributes: view.baseAttributes))
        }
        refresh()
    }

    /// Turn the part, file and folder pills back into their names. The design
    /// changed under the box, and a pill for a part of another design would
    /// point at something that is not there; the words stay.
    func flattenPills(except kind: Mention.Kind? = .photo) {
        guard let view = textView, let storage = view.textStorage else { return }
        for (range, pill) in PromptSentence.pills(in: storage).reversed() where pill.mention.kind != kind {
            storage.replaceCharacters(in: range, with: NSAttributedString(
                string: pill.label, attributes: view.baseAttributes))
        }
        refresh()
    }
}

// MARK: - The view

struct PromptEditor: NSViewRepresentable {
    let controller: PromptController
    let placeholder: String
    var minLines = 1
    /// A key the list of @ matches may want. True when it was used.
    var onCommand: (PromptCommand) -> Bool
    var onDropImage: (URL, Int) -> Void
    var hoverContext: () -> MentionContext = { MentionContext() }

    func makeNSView(context: Context) -> PromptScrollView {
        let scroll = PromptScrollView()
        let text = PromptTextView.make()
        text.delegate = context.coordinator
        scroll.documentView = text
        scroll.drawsBackground = false
        scroll.hasVerticalScroller = true
        scroll.autohidesScrollers = true
        scroll.scrollerStyle = .overlay
        scroll.borderType = .noBorder
        scroll.onWidth = { [weak controller] width in
            guard let controller else { return }
            DispatchQueue.main.async {
                controller.width = width
                controller.refresh()
            }
        }
        controller.textView = text
        DispatchQueue.main.async { controller.refresh() }
        return scroll
    }

    func updateNSView(_ scroll: PromptScrollView, context: Context) {
        context.coordinator.parent = self
        guard let text = scroll.documentView as? PromptTextView else { return }
        text.placeholder = placeholder
        text.onDropImage = onDropImage
        text.hoverContext = hoverContext
        if controller.minLines != minLines {
            controller.minLines = minLines
            DispatchQueue.main.async { controller.refresh() }
        }
    }

    func makeCoordinator() -> Coordinator { Coordinator(parent: self) }

    final class Coordinator: NSObject, NSTextViewDelegate {
        var parent: PromptEditor
        init(parent: PromptEditor) { self.parent = parent }

        func textDidChange(_ notification: Notification) { parent.controller.refresh() }
        func textViewDidChangeSelection(_ notification: Notification) { parent.controller.refresh() }

        func textView(_ textView: NSTextView, doCommandBy selector: Selector) -> Bool {
            // A word being composed (an accent, a character from an input
            // method) is finished by Return, not sent by it.
            if textView.hasMarkedText() { return false }
            switch selector {
            case #selector(NSResponder.moveUp(_:)): return parent.onCommand(.up)
            case #selector(NSResponder.moveDown(_:)): return parent.onCommand(.down)
            case #selector(NSResponder.insertNewline(_:)): return parent.onCommand(.enter)
            case #selector(NSResponder.insertTab(_:)):
                _ = parent.onCommand(.tab)
                return true     // never a tab character in a sentence
            case #selector(NSResponder.cancelOperation(_:)): return parent.onCommand(.escape)
            case #selector(NSResponder.insertLineBreak(_:)),
                 #selector(NSResponder.insertNewlineIgnoringFieldEditor(_:)):
                textView.insertText("\n", replacementRange: textView.selectedRange())
                return true
            default: return false
            }
        }
    }
}
