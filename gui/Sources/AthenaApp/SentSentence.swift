import AppKit
import SwiftUI

// A sent message, drawn with the same pills the box draws.
//
// It is the box's own text view with editing off, rather than SwiftUI `Text`
// with pictures in it, because a picture inside `Text` cannot be hovered on its
// own, and every name is to show a preview when the pointer rests on it.

struct SentSentence: NSViewRepresentable {
    /// The sentence as it was sent, with `[kind name]` where a pill was.
    let text: String
    let mentions: [Mention]
    let context: MentionContext

    /// The sentence as the text view holds it: words, and a pill in place of
    /// each reference that was recorded with the message.
    static func attributed(_ text: String, mentions: [Mention]) -> NSAttributedString {
        let base: [NSAttributedString.Key: Any] = [
            .font: NSFont.systemFont(ofSize: PromptTextView.fontSize), .foregroundColor: NSColor.labelColor,
        ]
        let out = NSMutableAttributedString()
        for segment in MentionText.segments(in: text, mentions: mentions) {
            switch segment {
            case .text(let words):
                out.append(NSAttributedString(string: words, attributes: base))
            case .mention(let mention):
                let pill = NSMutableAttributedString(
                    attachment: MentionAttachment(mention: mention, label: mention.label(among: mentions)))
                pill.addAttributes(base, range: NSRange(location: 0, length: pill.length))
                out.append(pill)
            }
        }
        return out
    }

    func makeNSView(context: Context) -> PromptTextView {
        let view = PromptTextView.make()
        view.isEditable = false
        view.isSelectable = true
        view.textContainer?.widthTracksTextView = true
        view.autoresizingMask = []
        view.isVerticallyResizable = false
        return view
    }

    func updateNSView(_ view: PromptTextView, context: Context) {
        let shown = self.context
        view.hoverContext = { shown }
        let sentence = Self.attributed(text, mentions: mentions)
        if view.textStorage?.string != sentence.string || view.textStorage?.length != sentence.length {
            view.textStorage?.setAttributedString(sentence)
        }
    }

    /// As wide as the sentence is on one line, up to the width on offer, and as
    /// tall as it is at that width: a short message makes a short bubble.
    func sizeThatFits(_ proposal: ProposedViewSize, nsView: PromptTextView, context: Context) -> CGSize? {
        let sentence = Self.attributed(text, mentions: mentions)
        let limit = max(proposal.width ?? 600, 1)
        let box = sentence.boundingRect(with: CGSize(width: limit, height: .greatestFiniteMagnitude),
                                        options: [.usesLineFragmentOrigin, .usesFontLeading])
        let inset = nsView.textContainerInset.height * 2
        return CGSize(width: min(ceil(box.width) + 1, limit), height: ceil(box.height) + inset)
    }
}
