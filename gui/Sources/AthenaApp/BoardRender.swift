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
// Notes, views (sketches of the design, or pictures of the real part with the
// user's marks on them, drawn by `CanvasRender.draw`) and photos are drawn as
// themselves. Any other kind is a plain labelled box, so it has somewhere for a
// line to land and the layout is not lost; library parts are a later slice.

enum BoardRender {
    static let paper = CanvasRender.paper
    static let ink = CanvasRender.ink
    static let lineColour = CGColor(gray: 0.30, alpha: 1)
    static let lineWidth = 2.0
    static let noteTextSize = 16.0
    static let notePadding = 12.0
    static let noteCorner = 6.0
    static let viewCorner = 8.0
    /// A view's name sits above its card, this tall.
    static let viewTitleSize = 13.0
    static let viewTitleGap = 6.0
    /// A box standing in for an item kind not drawn yet.
    static let placeholderFill = CGColor(gray: 0.93, alpha: 1)
    static let placeholderStroke = CGColor(gray: 0.55, alpha: 1)
    static let shadow = CGColor(gray: 0, alpha: 0.16)
    static let hairline = CGColor(gray: 0, alpha: 0.14)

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
        drawContents(board, in: context)
        context.restoreGState()
    }

    /// The plain lines, then the items, then the pointed arrows over them:
    /// what both the screen and the PNG draw.
    static func drawContents(_ board: Board, in context: CGContext) {
        // Sections under the lines, comments over the arrows: a section is the
        // ground things lie on, and a comment is pinned on top of it all.
        let numbers = board.commentNumbers
        for item in board.items where item.isSection { drawSection(item, in: context) }
        for link in board.links where !link.isPointed { draw(link, on: board, in: context) }
        for item in board.items where !item.isSection && !item.isComment { draw(item, in: context) }
        for link in board.links where link.isPointed { draw(link, on: board, in: context) }
        for item in board.items where item.isComment {
            drawComment(item, number: numbers[item.id] ?? 0, in: context)
        }
    }

    // MARK: sections and comments

    /// A section reads on the white picture and on the dark board alike: a
    /// faint grey ground, a grey edge, and its name in a dark pill.
    static let sectionFill = CGColor(gray: 0.5, alpha: 0.10)
    static let sectionEdge = CGColor(gray: 0.5, alpha: 0.45)
    static let sectionCorner = 12.0
    static let sectionLabelSize = 14.0
    static let sectionLabelFill = CGColor(gray: 0.24, alpha: 1)
    /// A comment's pin, in Figma's blue.
    static let commentFill = CGColor(red: 0.05, green: 0.55, blue: 1.0, alpha: 1)

    private static var sectionLabelAttributes: [NSAttributedString.Key: Any] {
        [.font: NSFont.systemFont(ofSize: sectionLabelSize, weight: .semibold), .foregroundColor: NSColor.white]
    }

    /// Where a section's name is drawn, in its top left corner: what a press
    /// picks the section by.
    static func sectionLabel(_ item: BoardItem) -> CGRect {
        let name = item.title.isEmpty ? "Section" : item.title
        let width = NSAttributedString(string: name, attributes: sectionLabelAttributes).size().width + 20
        return CGRect(x: item.x + 10, y: item.y + 10,
                      width: max(min(width, item.w - 20), 40), height: sectionLabelSize + 12)
    }

    static func drawSection(_ item: BoardItem, in context: CGContext) {
        context.saveGState()
        defer { context.restoreGState() }
        let shape = CGPath(roundedRect: item.frame, cornerWidth: sectionCorner, cornerHeight: sectionCorner,
                           transform: nil)
        context.addPath(shape)
        context.setFillColor(sectionFill)
        context.fillPath()
        context.addPath(shape)
        context.setStrokeColor(sectionEdge)
        context.setLineWidth(1)
        context.strokePath()
        let label = sectionLabel(item)
        context.addPath(CGPath(roundedRect: label, cornerWidth: 6, cornerHeight: 6, transform: nil))
        context.setFillColor(sectionLabelFill)
        context.fillPath()
        let name = item.title.isEmpty ? "Section" : item.title
        CanvasRender.withAppKit(context) {
            NSAttributedString(string: name, attributes: sectionLabelAttributes)
                .draw(with: label.insetBy(dx: 10, dy: 6), options: [.usesLineFragmentOrigin, .truncatesLastVisibleLine],
                      context: nil)
        }
    }

    /// A comment's pin, as Figma draws one: round but for the corner it points
    /// with (bottom left), and its number, which the words to the agent use too.
    static func commentShape(_ frame: CGRect) -> CGPath {
        let r = frame.width / 2
        let path = CGMutablePath()
        path.move(to: CGPoint(x: frame.minX, y: frame.maxY))
        path.addLine(to: CGPoint(x: frame.minX, y: frame.minY + r))
        path.addArc(tangent1End: CGPoint(x: frame.minX, y: frame.minY), tangent2End: CGPoint(x: frame.midX, y: frame.minY),
                    radius: r)
        path.addArc(tangent1End: CGPoint(x: frame.maxX, y: frame.minY), tangent2End: CGPoint(x: frame.maxX, y: frame.midY),
                    radius: r)
        path.addArc(tangent1End: CGPoint(x: frame.maxX, y: frame.maxY), tangent2End: CGPoint(x: frame.midX, y: frame.maxY),
                    radius: r)
        path.closeSubpath()
        return path
    }

    static func drawComment(_ item: BoardItem, number: Int, in context: CGContext) {
        context.saveGState()
        defer { context.restoreGState() }
        let shape = commentShape(item.frame)
        context.saveGState()
        context.setShadow(offset: CGSize(width: 0, height: 1), blur: 4, color: shadow)
        context.addPath(shape)
        context.setFillColor(commentFill)
        context.fillPath()
        context.restoreGState()
        context.addPath(shape)
        context.setStrokeColor(CGColor(gray: 1, alpha: 1))
        context.setLineWidth(1.5)
        context.strokePath()
        guard number > 0 else { return }
        let text = NSAttributedString(string: "\(number)", attributes: [
            .font: NSFont.systemFont(ofSize: item.h * 0.5, weight: .bold), .foregroundColor: NSColor.white,
        ])
        let size = text.size()
        CanvasRender.withAppKit(context) {
            text.draw(at: CGPoint(x: item.frame.midX - size.width / 2, y: item.frame.midY - size.height / 2))
        }
    }

    /// A pointed arrow lies on a picture: a band of paper under it keeps it
    /// readable over any part, and a dot marks a tail pinned to a spot.
    static let haloWidth = 6.0
    /// How far a line keeps from the words of a view's name.
    static let titleClearance = 4.0
    static let pinRadius = 3.5

    static func draw(_ link: BoardLink, on board: Board, in context: CGContext) {
        guard let path = board.route(of: link), let start = path.first, let end = path.last, path.count > 1
        else { return }
        context.saveGState()
        defer { context.restoreGState() }
        context.setLineCap(.round)
        context.setLineJoin(.round)
        let shape = BoardRoute.rounded(path)
        let head = link.arrow ? CanvasRender.arrowHead(from: path[path.count - 2], to: end) : []
        // The line stops short of the name of any view it passes over, as it
        // does for its own label, so it never runs through the words; the
        // head, which lands on the view's edge below its name, is never cut.
        context.saveGState()
        let names = board.items.compactMap(viewTitleWords).map { $0.insetBy(dx: -titleClearance, dy: -titleClearance) }
        if !names.isEmpty {
            context.addRect(board.clip.map { $0.insetBy(dx: -1000, dy: -1000) } ?? .infinite)
            for name in names { context.addRect(name) }
            context.clip(using: .evenOdd)
        }
        if link.isPointed {
            context.setStrokeColor(paper)
            context.setLineWidth(lineWidth + haloWidth)
            context.addPath(shape)
            context.strokePath()
        }
        context.setStrokeColor(lineColour)
        context.setLineWidth(lineWidth)
        context.addPath(shape)
        context.strokePath()
        context.restoreGState()
        if link.isPointed, !head.isEmpty {
            context.setStrokeColor(paper)
            context.setLineWidth(lineWidth + haloWidth)
            context.addLines(between: head)
            context.strokePath()
        }
        if !head.isEmpty {
            context.setStrokeColor(lineColour)
            context.setLineWidth(lineWidth)
            context.addLines(between: head)
            context.strokePath()
        }
        if link.fromAt != nil {
            context.setFillColor(lineColour)
            context.fillEllipse(in: CGRect(x: start.x - pinRadius, y: start.y - pinRadius,
                                           width: pinRadius * 2, height: pinRadius * 2))
        }
        let label = link.label.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !label.isEmpty else { return }
        let attributes: [NSAttributedString.Key: Any] = [
            .font: NSFont.systemFont(ofSize: noteTextSize - 2, weight: .medium),
            .foregroundColor: NSColor(cgColor: ink) ?? .black,
        ]
        let text = NSAttributedString(string: label, attributes: attributes)
        let size = text.size()
        let middle = BoardRoute.middle(of: path)
        let box = CGRect(x: middle.x - size.width / 2 - 4, y: middle.y - size.height / 2 - 2,
                         width: size.width + 8, height: size.height + 4)
        // Paper behind the words, so the line does not run through them.
        context.setFillColor(paper)
        context.fill(box)
        CanvasRender.withAppKit(context) { text.draw(at: CGPoint(x: box.minX + 4, y: box.minY + 2)) }
    }

    static func draw(_ item: BoardItem, in context: CGContext) {
        if item.isView {
            drawView(item, in: context)
        } else if item.kind == .note {
            drawNote(item, in: context)
        } else if item.kind == .photo, let file = item.file, let image = BoardPhotos.image(named: file) {
            drawPhoto(image, in: item.frame, crop: item.crop, context: context)
        } else {
            drawPlaceholder(item, in: context)
        }
    }

    /// A card with a soft shadow under it, the way a sticky note sits on a page.
    private static func card(_ frame: CGRect, corner: Double, fill: CGColor, in context: CGContext) {
        let shape = CGPath(roundedRect: frame, cornerWidth: corner, cornerHeight: corner, transform: nil)
        context.saveGState()
        context.setShadow(offset: CGSize(width: 0, height: 1.5), blur: 5, color: shadow)
        context.addPath(shape)
        context.setFillColor(fill)
        context.fillPath()
        context.restoreGState()
        context.addPath(CGPath(roundedRect: frame.insetBy(dx: 0.25, dy: 0.25), cornerWidth: corner,
                               cornerHeight: corner, transform: nil))
        context.setStrokeColor(hairline)
        context.setLineWidth(0.5)
        context.strokePath()
    }

    private static func drawNote(_ item: BoardItem, in context: CGContext) {
        context.saveGState()
        defer { context.restoreGState() }
        let frame = item.frame
        card(frame, corner: noteCorner, fill: fill(item.colour ?? .yellow), in: context)
        let words = item.title
        guard !words.isEmpty else { return }
        // Wrapped, and clipped to the note: long text is cut off, not spilled.
        let attributes: [NSAttributedString.Key: Any] = [
            .font: NSFont.systemFont(ofSize: noteTextSize, weight: .medium),
            .foregroundColor: NSColor(cgColor: ink) ?? .black,
        ]
        context.clip(to: frame)
        CanvasRender.withAppKit(context) {
            NSAttributedString(string: words, attributes: attributes)
                .draw(with: frame.insetBy(dx: notePadding, dy: notePadding),
                      options: [.usesLineFragmentOrigin], context: nil)
        }
    }

    /// A view of the design: its sketch on a paper card, scaled (never
    /// stretched) into the item, with the view's name above it.
    private static func drawView(_ item: BoardItem, in context: CGContext) {
        guard let sketch = item.sketch else { return }
        let frame = item.frame
        context.saveGState()
        defer { context.restoreGState() }
        card(frame, corner: viewCorner, fill: paper, in: context)
        context.saveGState()
        context.addPath(CGPath(roundedRect: frame, cornerWidth: viewCorner, cornerHeight: viewCorner,
                               transform: nil))
        context.clip()
        drawPage(item, in: context)
        context.restoreGState()
        // The page's edge again, over the drawing, so the card reads as a card.
        context.addPath(CGPath(roundedRect: frame.insetBy(dx: 0.25, dy: 0.25), cornerWidth: viewCorner,
                               cornerHeight: viewCorner, transform: nil))
        context.setStrokeColor(hairline)
        context.setLineWidth(0.5)
        context.strokePath()

        guard let text = viewTitleText(item) else { return }
        let height = text.size().height
        CanvasRender.withAppKit(context) {
            text.draw(with: CGRect(x: frame.minX + 2, y: frame.minY - viewTitleGap - height,
                                   width: frame.width - 4, height: height),
                      options: [.usesLineFragmentOrigin, .truncatesLastVisibleLine], context: nil)
        }
    }

    /// The name written above view *item*, as it is drawn; nil when it has none.
    static func viewTitleText(_ item: BoardItem) -> NSAttributedString? {
        let name = item.heading.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !name.isEmpty else { return nil }
        let attributes: [NSAttributedString.Key: Any] = [
            .font: NSFont.systemFont(ofSize: viewTitleSize, weight: .semibold),
            .foregroundColor: NSColor(white: 0.38, alpha: 1),
            .kern: 0.6,
        ]
        return NSAttributedString(string: name.uppercased(), attributes: attributes)
    }

    /// Where the words of a view's name are, no wider than the view: what a
    /// line is kept off (`draw(_:on:in:)`).
    static func viewTitleWords(_ item: BoardItem) -> CGRect? {
        guard let text = viewTitleText(item) else { return nil }
        let rect = viewTitleRect(item)
        return CGRect(x: rect.minX, y: rect.minY, width: min(text.size().width + 4, rect.width), height: rect.height)
    }

    /// Where the name above view *item* is drawn, as wide as the view: what a
    /// double-click renames.
    static func viewTitleRect(_ item: BoardItem) -> CGRect {
        let font = NSFont.systemFont(ofSize: viewTitleSize, weight: .semibold)
        let height = (font.ascender - font.descender + font.leading).rounded(.up)
        return CGRect(x: item.x, y: item.y - viewTitleGap - height, width: item.w, height: height)
    }

    /// Just the page of a view, in *item*'s frame: no card, edge or name. What a
    /// view that is the whole window draws.
    static func drawPage(_ item: BoardItem, in context: CGContext) {
        guard let sketch = item.sketch else { return }
        let frame = item.frame
        context.saveGState()
        defer { context.restoreGState() }
        let scale = min(frame.width / sketch.width, frame.height / sketch.height)
        context.translateBy(x: frame.midX - sketch.width * scale / 2, y: frame.midY - sketch.height * scale / 2)
        context.scaleBy(x: scale, y: scale)
        CanvasRender.draw(sketch, in: context)
    }

    /// A photo, never stretched, on a card the shape of the item: the part of
    /// it *crop* names (fractions of the picture), or all of it.
    private static func drawPhoto(_ image: NSImage, in frame: CGRect, crop: CGRect?, context: CGContext) {
        context.saveGState()
        defer { context.restoreGState() }
        card(frame, corner: noteCorner, fill: paper, in: context)
        context.addPath(CGPath(roundedRect: frame, cornerWidth: noteCorner, cornerHeight: noteCorner, transform: nil))
        context.clip()
        let size = image.size
        guard size.width > 0, size.height > 0 else { return }
        // The part shown, in the picture's own points (y down, as the board).
        let c = crop ?? CGRect(x: 0, y: 0, width: 1, height: 1)
        let part = CGSize(width: size.width * c.width, height: size.height * c.height)
        guard part.width > 0, part.height > 0 else { return }
        let fit = min(frame.width / part.width, frame.height / part.height)
        let whole = CGSize(width: size.width * fit, height: size.height * fit)
        let shown = CGRect(x: frame.midX - part.width * fit / 2, y: frame.midY - part.height * fit / 2,
                           width: part.width * fit, height: part.height * fit)
        // The whole picture placed so the part lands on the frame, clipped to it.
        let rect = CGRect(x: shown.minX - c.minX * whole.width, y: shown.minY - c.minY * whole.height,
                          width: whole.width, height: whole.height)
        CanvasRender.withAppKit(context) {
            image.draw(in: rect, from: .zero, operation: .sourceOver, fraction: 1,
                       respectFlipped: true, hints: nil)
        }
    }

    /// A photo's whole picture, faint, where it lies uncropped: shown on
    /// screen around the part kept while it is being cropped.
    static func drawUncropped(_ item: BoardItem, in context: CGContext) {
        guard let file = item.file, let image = BoardPhotos.image(named: file) else { return }
        CanvasRender.withAppKit(context) {
            image.draw(in: item.uncroppedFrame, from: .zero, operation: .sourceOver, fraction: 0.35,
                       respectFlipped: true, hints: nil)
        }
    }

    /// How tall a note must be for *text* to show whole at its *width*.
    static func noteHeight(for text: String, width: Double) -> Double {
        let attributes: [NSAttributedString.Key: Any] = [
            .font: NSFont.systemFont(ofSize: noteTextSize, weight: .medium),
        ]
        let box = NSAttributedString(string: text.isEmpty ? " " : text, attributes: attributes)
            .boundingRect(with: CGSize(width: max(width - 2 * notePadding, 1), height: .greatestFiniteMagnitude),
                          options: [.usesLineFragmentOrigin])
        return (box.height + 2 * notePadding).rounded(.up)
    }

    private static func drawPlaceholder(_ item: BoardItem, in context: CGContext) {
        context.saveGState()
        defer { context.restoreGState() }
        let frame = item.frame
        context.setFillColor(placeholderFill)
        context.fill(frame)
        context.setStrokeColor(placeholderStroke)
        context.setLineWidth(1)
        context.stroke(frame.insetBy(dx: 0.5, dy: 0.5))
        let words = [item.kind.rawValue.uppercased(), item.title].filter { !$0.isEmpty }.joined(separator: " ")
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
