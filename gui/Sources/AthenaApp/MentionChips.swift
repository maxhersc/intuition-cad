import AppKit
import SwiftUI

// What a message points at, drawn as chips: above the box while the message is
// being written, and above the bubble once it is sent. A picked entry is not
// written into the text; it is a chip, tinted so it reads as an attachment
// rather than as part of the sentence, with a small picture where there is one.

struct MentionChip: View {
    let mention: Mention
    /// The name shown; see `Mention.label(among:)`.
    let label: String
    let project: URL?
    /// The mesh file the design's part is drawn from, when it has one.
    let mesh: String?
    /// Nil for a chip that is only shown, as in a sent message.
    var remove: (() -> Void)?
    @State private var picture: NSImage?

    var body: some View {
        HStack(spacing: 7) {
            Group {
                if let picture {
                    Image(nsImage: picture).resizable().scaledToFill()
                } else {
                    Image(systemName: mention.symbol)
                        .font(.system(size: 12))
                        .foregroundStyle(Color.accentColor)
                }
            }
            .frame(width: 24, height: 24)
            .background(Color.accentColor.opacity(0.12))
            .clipShape(.rect(cornerRadius: 6))
            Text(label)
                .lineLimit(1)
                .truncationMode(.middle)
                .frame(maxWidth: 220, alignment: .leading)
            if let remove {
                Button(action: remove) {
                    Image(systemName: "xmark.circle.fill").foregroundStyle(.tertiary)
                }
                .buttonStyle(.plain)
                .help("Remove \(label)")
            }
        }
        .font(.system(size: 14.5))
        .padding(.vertical, 4)
        .padding(.leading, 4)
        .padding(.trailing, remove == nil ? 10 : 6)
        .background(Color.accentColor.opacity(0.14), in: .rect(cornerRadius: 9))
        .help(mention.name)
        .accessibilityElement(children: .combine)
        .accessibilityLabel("\(mention.kind.rawValue) \(mention.name)")
        .task(id: mention.id) { await loadPicture() }
    }

    /// A small picture for a picture or a part; the icon stands in for the rest.
    private func loadPicture() async {
        picture = nil
        if mention.kind == .part {
            if let mesh { picture = MentionPreviewCache.part(named: mention.name, meshPath: mesh) }
            return
        }
        guard mention.kind == .file else { return }
        let mention = mention, root = project
        let loaded = await Task.detached { MentionPreviewLoader.load(mention, root: root) }.value
        if case .image(let image) = loaded, !Task.isCancelled { picture = image }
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
