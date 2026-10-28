import AppKit
import CoreGraphics
import Foundation

// MARK: - Drawing a board, and the PNG the pipeline receives
//
// As for the canvas (`CanvasRender`): ONE routine draws a board into a CGContext
// whose origin is top-left with y down, one unit per board point, and the
// export calls it, so the picture the model is shown is the board the user
// arranged. The words go to the pipeline as text; this picture says how they
// are laid out (CANVAS_BOARD.md section 6.3).
//
// Only notes are drawn as themselves in this slice. Any other kind is a plain
// labelled box, so it has somewhere for a line to land and the layout is not
// lost; photos, part stills and sketches are slice 4.

enum BoardRender {
    static let paper = CanvasRender.paper
    static let ink = CanvasRender.ink
    static let lineColour = CGColor(gray: 0.30, alpha: 1)
    static let lineWidth = 2.0
    static let noteTextSize = 16.0
    static let notePadding = 10.0
    /// A box standing in for an item kind not drawn yet.
    static let placeholderFill = CGColor(gray: 0.93, alpha: 1)
    static let placeholderStroke = CGColor(gray: 0.55, alpha: 1)

    /// Pale, so dark ink on top reads at any size.
    static func fill(_ colour: BoardItem.Colour) -> CGColor {
        switch colour {
        case .yellow: return CGColor(red: 1.00, green: 0.94, blue: 0.55, alpha: 1)
        case .pink: return CGColor(red: 1.00, green: 0.78, blue: 0.84, alpha: 1)
        case .green: return CGColor(red: 0.74, green: 0.93, blue: 0.74, alpha: 1)
        case .blue: return CGColor(red: 0.74, green: 0.86, blue: 1.00, alpha: 1)
        }
    }

    /// Draw the part of *board* inside *clip* into *context*, whose origin is
    /// the clip's top-left: paper, then the lines, then the items over them (a
    /// line meets an item's edge, and an item is never struck through).
    static func draw(_ board: Board, clip: CGRect, in context: CGContext) {
        context.saveGState()
        context.clip(to: CGRect(origin: .zero, size: clip.size))
        context.setFillColor(paper)
        context.fill(CGRect(origin: .zero, size: clip.size))
        context.translateBy(x: -clip.minX, y: -clip.minY)
        for link in board.links { draw(link, on: board, in: context) }
        for item in board.items { draw(item, in: context) }
        context.restoreGState()
    }

    static func draw(_ link: BoardLink, on board: Board, in context: CGContext) {
        guard let (start, end) = board.ends(of: link) else { return }
        context.saveGState()
        defer { context.restoreGState() }
        context.setStrokeColor(lineColour)
        context.setLineWidth(lineWidth)
        context.setLineCap(.round)
        context.setLineJoin(.round)
        context.addLines(between: [start, end])
        context.strokePath()
        if link.arrow {
            context.addLines(between: CanvasRender.arrowHead(from: start, to: end))
            context.strokePath()
        }
        let label = link.label.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !label.isEmpty else { return }
        let attributes: [NSAttributedString.Key: Any] = [
            .font: NSFont.systemFont(ofSize: noteTextSize - 2, weight: .medium),
            .foregroundColor: NSColor(cgColor: ink) ?? .black,
        ]
        let text = NSAttributedString(string: label, attributes: attributes)
        let size = text.size()
        let middle = CGPoint(x: (start.x + end.x) / 2, y: (start.y + end.y) / 2)
        let box = CGRect(x: middle.x - size.width / 2 - 4, y: middle.y - size.height / 2 - 2,
                         width: size.width + 8, height: size.height + 4)
        // Paper behind the words, so the line does not run through them.
        context.setFillColor(paper)
        context.fill(box)
        CanvasRender.withAppKit(context) { text.draw(at: CGPoint(x: box.minX + 4, y: box.minY + 2)) }
    }

    static func draw(_ item: BoardItem, in context: CGContext) {
        context.saveGState()
        defer { context.restoreGState() }
        let frame = item.frame
        let isNote = item.kind == .note
        context.setFillColor(isNote ? fill(item.colour ?? .yellow) : placeholderFill)
        context.fill(frame)
        context.setStrokeColor(isNote ? CGColor(gray: 0.0, alpha: 0.25) : placeholderStroke)
        context.setLineWidth(1)
        context.stroke(frame.insetBy(dx: 0.5, dy: 0.5))
        // Wrapped, and clipped to the note: long text is cut off, not spilled.
        let words = isNote ? item.title : [item.kind.rawValue.uppercased(), item.title]
            .filter { !$0.isEmpty }.joined(separator: " ")
        guard !words.isEmpty else { return }
        let attributes: [NSAttributedString.Key: Any] = [
            .font: NSFont.systemFont(ofSize: noteTextSize, weight: .regular),
            .foregroundColor: NSColor(cgColor: ink) ?? .black,
        ]
        context.clip(to: frame)
        CanvasRender.withAppKit(context) {
            NSAttributedString(string: words, attributes: attributes)
                .draw(with: frame.insetBy(dx: notePadding, dy: notePadding),
                      options: [.usesLineFragmentOrigin], context: nil)
        }
    }

    /// *board* as a PNG whose longest edge is at most `maxEdge` pixels (never
    /// above 2x: the same scale rule as a canvas), cropped to the items plus a
    /// margin. Nil for a blank board, which sends nothing, and when no bitmap
    /// could be made.
    static func png(_ board: Board, maxEdge: Int = CanvasRender.maxEdge) -> Data? {
        guard let clip = board.clip else { return nil }
        let scale = CanvasRender.pixelScale(width: clip.width, height: clip.height, maxEdge: maxEdge)
        return CanvasRender.bitmap(width: clip.width * scale, height: clip.height * scale) { context in
            context.scaleBy(x: scale, y: scale)
            draw(board, clip: clip, in: context)
        }
    }
}
