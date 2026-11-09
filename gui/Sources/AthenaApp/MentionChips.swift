import AppKit
import SwiftUI

// What a message points at when it is not in the sentence itself: an entry
// from a message sent before references were written into the sentence, and the
// reference photo of one that did not place it. Drawn as a name and an icon,
// tinted, like the pills in the sentence, and previewed on hover the same way.

/// What a preview needs to find the thing a mention names.
nonisolated struct MentionContext {
    var project: URL?
    /// The mesh file the design's part is drawn from, when it has one.
    var mesh: String?
    /// The attached reference photo's file, which a photo mention names only by
    /// its file name.
    var photo: String?
    /// The drawings that go with the next message, in the order of their sheet:
    /// a marked render's number counts in these.
    var drawings: [CanvasDocument] = []

    /// The drawing a marked render names: by its number, or by the name it was
    /// given.
    func drawing(for mention: Mention) -> CanvasDocument? {
        guard mention.kind == .marked else { return nil }
        if let number = mention.markedNumber {
            return drawings.indices.contains(number - 1) ? drawings[number - 1] : nil
        }
        return drawings.first { $0.title.trimmingCharacters(in: .whitespacesAndNewlines) == mention.name }
    }
}

/// The blue the mentions are drawn in. Fixed, not the system's accent colour:
/// a person who has chosen another accent still gets the same blue.
extension Color {
    static let mention = Color(nsColor: .systemBlue)
}

struct MentionChip: View {
    let mention: Mention
    /// The name shown; see `Mention.label(among:)`.
    let label: String
    let context: MentionContext

    var body: some View {
        HStack(spacing: 6) {
            Image(systemName: mention.symbol)
                .font(.system(size: 12))
                .foregroundStyle(Color.mention)
            Text(label)
                .lineLimit(1)
                .truncationMode(.middle)
                .frame(maxWidth: 220, alignment: .leading)
        }
        .font(.system(size: 14.5, weight: .medium))
        .padding(.vertical, 3)
        .padding(.horizontal, 8)
        .background(Color.mention.opacity(0.16), in: .rect(cornerRadius: 7))
        .mentionPreviewOnHover(mention, context: context)
        .accessibilityElement(children: .combine)
        .accessibilityLabel("\(mention.kind.rawValue) \(mention.name)")
    }
}

/// A small preview in a pop-up while the pointer rests on the name.
private struct MentionHoverPreview: ViewModifier {
    let mention: Mention
    let context: MentionContext
    @State private var open = false
    @State private var waiting: Task<Void, Never>?

    func body(content: Content) -> some View {
        content
            .onHover { inside in
                waiting?.cancel()
                guard inside else { open = false; return }
                // Not at once: a pointer passing over a name is not asking.
                waiting = Task {
                    try? await Task.sleep(for: .milliseconds(350))
                    if !Task.isCancelled { open = true }
                }
            }
            .popover(isPresented: $open, arrowEdge: .top) {
                MentionPreview(mention: mention, context: context).padding(10)
            }
    }
}

extension View {
    func mentionPreviewOnHover(_ mention: Mention, context: MentionContext) -> some View {
        modifier(MentionHoverPreview(mention: mention, context: context))
    }
}

/// Chips laid left to right and wrapped onto further lines.
struct ChipFlow: Layout {
    var alignment: HorizontalAlignment = .leading
    var spacing: CGFloat = 6

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        let rows = arrange(width: proposal.width ?? .infinity, subviews: subviews)
        return CGSize(width: rows.map(\.width).max() ?? 0,
                      height: rows.reduce(0) { $0 + $1.height } + spacing * CGFloat(max(rows.count - 1, 0)))
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        var y = bounds.minY
        for row in arrange(width: bounds.width, subviews: subviews) {
            var x = alignment == .trailing ? bounds.maxX - row.width : bounds.minX
            for item in row.items {
                subviews[item.index].place(at: CGPoint(x: x, y: y), proposal: ProposedViewSize(item.size))
                x += item.size.width + spacing
            }
            y += row.height + spacing
        }
    }

    private struct Row {
        var items: [(index: Int, size: CGSize)] = []
        var width: CGFloat { items.reduce(0) { $0 + $1.size.width } + 6 * CGFloat(max(items.count - 1, 0)) }
        var height: CGFloat { items.map(\.size.height).max() ?? 0 }
    }

    private func arrange(width: CGFloat, subviews: Subviews) -> [Row] {
        var rows = [Row()]
        for index in subviews.indices {
            let size = subviews[index].sizeThatFits(.unspecified)
            let used = rows[rows.count - 1].width
            if !rows[rows.count - 1].items.isEmpty, used + spacing + size.width > width {
                rows.append(Row())
            }
            rows[rows.count - 1].items.append((index, size))
        }
        return rows
    }
}
