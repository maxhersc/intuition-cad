import AppKit
import CoreGraphics
import Foundation

// MARK: - Drawing a canvas, and the PNG the pipeline receives
//
// ONE routine draws a document, and both the canvas view and the export call
// it, so the picture the model is shown is the picture the user drew rather
// than a second rendering of it that could disagree. It draws into a CGContext
// whose origin is top-left with y down (SwiftUI's `Canvas` already is; the
// bitmaps below are flipped to match), one unit per canvas point.

enum CanvasRender {
    /// Near-black on white: what a vision model reads best, and what a pen is.
    static let ink = CGColor(red: 0.09, green: 0.09, blue: 0.11, alpha: 1)
    /// Over a grey render nothing else in the picture is this red, which is the
    /// whole point of a mark: it is the one thing that is not the part.
    static let mark = CGColor(red: 0.90, green: 0.13, blue: 0.13, alpha: 1)
    static let paper = CGColor(red: 1, green: 1, blue: 1, alpha: 1)

    static func colour(for mode: CanvasMode) -> CGColor { mode == .sketch ? ink : mark }

    /// Pictures held in memory under a made-up path, drawn in place of a file:
    /// a 3D model on the board while it is being turned, redrawn too often to
    /// write each one out.
    static var livePictures: [String: NSImage] = [:]

    static func picture(at path: String) -> NSImage? {
        livePictures[path] ?? NSImage(contentsOfFile: path)
    }

    /// Draw *document* — its page, its background render, its elements — into
    /// *context*, clipped to the page.
    static func draw(_ document: CanvasDocument, in context: CGContext) {
        let page = CGRect(x: 0, y: 0, width: document.width, height: document.height)
        context.saveGState()
        context.clip(to: page)
        context.setFillColor(paper)
        context.fill(page)
        if let path = document.backgroundImage, let image = picture(at: path) {
            drawFitted(image, in: page, context: context)
        }
        let colour = colour(for: document.mode)
        for element in document.elements {
            draw(element, colour: colour, millimetresPerPoint: document.millimetresPerPoint, labels: false, in: context)
        }
        // The words go over the marks, in the order the page has them: the
        // measurements, then the part names, and a clicked one last of all.
        let tags = partTags(document)
        for label in labelOrder(document) {
            switch label {
            case .dimension(let id):
                guard let element = document.element(id), element.points.count == 2 else { continue }
                drawDimensionLabel(element, label: element.dimensionLabel(document.millimetresPerPoint),
                                   colour: colour, in: context)
            case .tag(let id):
                if let tag = tags[id] { drawPartTag(tag.name, in: tag.frame, context) }
            }
        }
        context.restoreGState()
    }

    /// A piece of writing on a page that can lie over another: the value of a
    /// dimension, or the name of a part (by the mark's id).
    enum Label: Equatable {
        case dimension(UUID)
        case tag(UUID)
    }

    /// The page's labels from the bottom up: every dimension's value, then every
    /// part's name, each in the order of its mark; the one that was clicked
    /// (`raisedLabel`) last of all; a name being typed in left out.
    static func labelOrder(_ document: CanvasDocument) -> [Label] {
        let tags = partTags(document)
        var order: [Label] = document.elements.filter { $0.kind == .dimension && $0.points.count == 2 }
            .map { .dimension($0.id) }
        order += document.elements.compactMap { tags[$0.id] == nil || $0.id == document.hiddenTag ? nil : Label.tag($0.id) }
        if let raised = document.raisedLabel {
            let mine = order.filter { $0 == .dimension(raised) || $0 == .tag(raised) }
            order.removeAll { mine.contains($0) }
            order += mine
        }
        return order
    }

    /// Where a label lies on its page.
    static func labelFrame(_ label: Label, in document: CanvasDocument) -> CGRect? {
        switch label {
        case .dimension(let id):
            guard let element = document.element(id), element.points.count == 2 else { return nil }
            return dimensionLabelBox(element, label: element.dimensionLabel(document.millimetresPerPoint))
        case .tag(let id):
            return partTags(document)[id]?.frame
        }
    }

    /// The label on top at *point* (page points), if there is one there.
    static func labelAt(_ point: CGPoint, in document: CanvasDocument) -> Label? {
        labelOrder(document).last { label in labelFrame(label, in: document)?.contains(point) == true }
    }

    /// The background, whole, centred and not stretched: a render drawn at the
    /// wrong aspect changes the proportions the marks are about.
    private static func drawFitted(_ image: NSImage, in page: CGRect, context: CGContext) {
        let size = image.size
        guard size.width > 0, size.height > 0 else { return }
        let fit = min(page.width / size.width, page.height / size.height)
        let rect = CGRect(x: page.midX - size.width * fit / 2, y: page.midY - size.height * fit / 2,
                          width: size.width * fit, height: size.height * fit)
        withAppKit(context) {
            image.draw(in: rect, from: .zero, operation: .sourceOver, fraction: 1,
                       respectFlipped: true, hints: nil)
        }
    }

    static func draw(_ element: CanvasElement, colour: CGColor, millimetresPerPoint: Double? = nil,
                     labels: Bool = true, in context: CGContext) {
        let p = element.points.map(\.cg)
        context.saveGState()
        defer { context.restoreGState() }
        context.setStrokeColor(colour)
        context.setFillColor(colour)
        context.setLineWidth(CanvasStyle.lineWidth)
        context.setLineCap(.round)
        context.setLineJoin(.round)
        // Drawn as lines (internal): a dashed stroke. Words and a dimension
        // stay solid so they read.
        if element.isInternal, element.kind != .text, element.kind != .dimension {
            context.setLineDash(phase: 0, lengths: [CanvasStyle.lineWidth * 2.5, CanvasStyle.lineWidth * 1.8])
        }
        switch element.kind {
        case .pen:
            guard let first = p.first else { return }
            if p.count == 1 {
                // A tap is a dot, not nothing.
                let r = CanvasStyle.lineWidth / 2
                context.fillEllipse(in: CGRect(x: first.x - r, y: first.y - r, width: r * 2, height: r * 2))
            } else {
                context.addLines(between: p)
                context.strokePath()
            }
        case .line:
            guard p.count == 2 else { return }
            context.addLines(between: p)
            context.strokePath()
        case .arrow:
            guard p.count == 2 else { return }
            context.addLines(between: p)
            context.strokePath()
            context.setLineDash(phase: 0, lengths: [])
            context.addLines(between: arrowHead(from: p[0], to: p[1]))
            context.strokePath()
        case .rectangle:
            guard p.count == 2 else { return }
            shade(CGPath(rect: corners(p[0], p[1]), transform: nil), element, colour, context)
            context.stroke(corners(p[0], p[1]))
        case .ellipse:
            guard p.count == 2 else { return }
            shade(CGPath(ellipseIn: corners(p[0], p[1]), transform: nil), element, colour, context)
            context.strokeEllipse(in: corners(p[0], p[1]))
        case .dimension:
            guard p.count == 2 else { return }
            drawDimension(element, from: p[0], to: p[1], colour: colour, in: context)
            if labels {
                drawDimensionLabel(element, label: element.dimensionLabel(millimetresPerPoint), colour: colour, in: context)
            }
        case .text:
            guard let origin = p.first, !element.text.isEmpty else { return }
            let attributes: [NSAttributedString.Key: Any] = [
                .font: NSFont.systemFont(ofSize: CanvasStyle.textSize, weight: .medium),
                .foregroundColor: NSColor(cgColor: colour) ?? .black,
            ]
            withAppKit(context) {
                NSAttributedString(string: element.text, attributes: attributes).draw(at: origin)
            }
        }
    }

    /// The inside of a shape drawn as lines (internal): hatched with diagonal
    /// lines. A shape drawn filled is an outline, as it always was.
    static let hatchSpacing = 8.0

    private static func shade(_ path: CGPath, _ element: CanvasElement, _ colour: CGColor, _ context: CGContext) {
        guard element.isInternal else { return }
        context.saveGState()
        defer { context.restoreGState() }
        context.addPath(path)
        context.clip()
        let box = path.boundingBox
        context.setLineDash(phase: 0, lengths: [])
        context.setLineWidth(1.2)
        context.setStrokeColor(colour.copy(alpha: 0.85) ?? colour)
        var x = box.minX - box.height
        while x < box.maxX {
            context.move(to: CGPoint(x: x, y: box.maxY))
            context.addLine(to: CGPoint(x: x + box.height, y: box.minY))
            x += hatchSpacing
        }
        context.strokePath()
    }

    /// The name of a linked part, on a small patch of paper at the top left of
    /// one of its marks, so which marks are one part reads on the page and in
    /// the picture the agent gets.
    private static func partTagText(_ name: String) -> NSAttributedString {
        NSAttributedString(string: name, attributes: [
            .font: NSFont.systemFont(ofSize: 11, weight: .semibold),
            .foregroundColor: NSColor(cgColor: ink) ?? .black,
        ])
    }

    /// Where a part's name goes for *element*, inside *page* and clear of
    /// *occupied* (the words and tags already on the page): above its top
    /// left, else above its right, below it, then inside it, then stacked
    /// further out. Nil for a mark with no extent.
    static func partTagFrame(_ name: String, for element: CanvasElement, page: CGRect,
                             avoiding occupied: [CGRect]) -> CGRect? {
        let box = element.alignmentBounds
        guard !box.isNull else { return nil }
        let size = partTagText(name).size()
        let w = size.width + 8, h = size.height + 2, gap = 4.0
        func inside(_ x: Double, _ y: Double) -> CGRect {
            CGRect(x: min(max(x, page.minX + 2), max(page.maxX - w - 2, page.minX + 2)),
                   y: min(max(y, page.minY + 2), max(page.maxY - h - 2, page.minY + 2)), width: w, height: h)
        }
        var candidates = [inside(box.minX, box.minY - h - gap), inside(box.maxX - w, box.minY - h - gap),
                          inside(box.minX, box.maxY + gap), inside(box.maxX - w, box.maxY + gap),
                          inside(box.minX + gap, box.minY + gap), inside(box.maxX - w - gap, box.maxY - h - gap)]
        for step in 1...3 {
            let out = (h + gap) * Double(step)
            candidates += [inside(box.minX, box.minY - h - gap - out), inside(box.minX, box.maxY + gap + out),
                           inside(box.maxX + gap * Double(step), box.minY)]
        }
        let free = candidates.first { frame in
            !occupied.contains { $0.insetBy(dx: -2, dy: -2).intersects(frame) }
        }
        return free ?? candidates[0]
    }

    /// The name of each part written once on the page, on its first mark: where
    /// (by that mark's id). Clear of the words already on the page (a
    /// measurement, a text box) and of the names written before it.
    static func partTags(_ document: CanvasDocument) -> [UUID: (name: String, frame: CGRect)] {
        let page = CGRect(x: 0, y: 0, width: document.width, height: document.height)
        var occupied = wordBoxes(document)
        var named = Set<String>()
        var tags: [UUID: (name: String, frame: CGRect)] = [:]
        for element in document.elements {
            guard let name = element.partName, named.insert(name).inserted,
                  let frame = partTagFrame(name, for: element, page: page, avoiding: occupied) else { continue }
            tags[element.id] = (name, frame)
            occupied.append(frame)
        }
        return tags
    }

    /// The boxes of the words a page already has that a part's name must not
    /// cover: each dimension's value and each text box.
    static func wordBoxes(_ document: CanvasDocument) -> [CGRect] {
        document.elements.compactMap { element -> CGRect? in
            switch element.kind {
            case .dimension:
                guard element.points.count == 2 else { return nil }
                return dimensionLabelBox(element, label: element.dimensionLabel(document.millimetresPerPoint))
            case .text:
                guard let origin = element.points.first, !element.text.isEmpty else { return nil }
                let size = NSAttributedString(string: element.text, attributes: [
                    .font: NSFont.systemFont(ofSize: CanvasStyle.textSize, weight: .medium)]).size()
                return CGRect(origin: origin.cg, size: size)
            default:
                return nil
            }
        }
    }

    /// The patch of paper a dimension's value is written on.
    static func dimensionLabelBox(_ element: CanvasElement, label: String) -> CGRect {
        let text = NSAttributedString(string: label, attributes: [
            .font: NSFont.monospacedDigitSystemFont(ofSize: CanvasStyle.textSize * 0.8, weight: .semibold)])
        let size = text.size()
        let centre = element.dimensionLabelCentre
        return CGRect(x: centre.x - size.width / 2 - 3, y: centre.y - size.height / 2 - 1,
                      width: size.width + 6, height: size.height + 2)
    }

    private static func drawPartTag(_ name: String, in patch: CGRect, _ context: CGContext) {
        let text = partTagText(name)
        context.saveGState()
        defer { context.restoreGState() }
        let shape = CGPath(roundedRect: patch, cornerWidth: 4, cornerHeight: 4, transform: nil)
        context.addPath(shape)
        context.setFillColor(paper)
        context.fillPath()
        context.addPath(shape)
        context.setStrokeColor(ink)
        context.setLineWidth(0.8)
        context.strokePath()
        withAppKit(context) { text.draw(at: CGPoint(x: patch.minX + 4, y: patch.minY + 1)) }
    }

    /// A dimension as a drawing has one: the line with an arrowhead at each
    /// end, a short tick across each end, and the value beside its middle on a
    /// patch of paper.
    private static func drawDimension(_ element: CanvasElement, from a: CGPoint, to b: CGPoint,
                                      colour: CGColor, in context: CGContext) {
        let length = max(CanvasElement.gap(a, b), 0.001)
        let nx = -(b.y - a.y) / length * 8, ny = (b.x - a.x) / length * 8
        context.setLineWidth(CanvasStyle.lineWidth * 0.6)
        context.addLines(between: [a, b])
        context.strokePath()
        for end in [a, b] {
            context.addLines(between: [CGPoint(x: end.x - nx, y: end.y - ny), CGPoint(x: end.x + nx, y: end.y + ny)])
            context.strokePath()
        }
        context.addLines(between: arrowHead(from: a, to: b, length: 10))
        context.strokePath()
        context.addLines(between: arrowHead(from: b, to: a, length: 10))
        context.strokePath()
    }

    /// A dimension's value, on a patch of paper beside its middle.
    private static func drawDimensionLabel(_ element: CanvasElement, label: String, colour: CGColor,
                                           in context: CGContext) {
        context.saveGState()
        defer { context.restoreGState() }
        let attributes: [NSAttributedString.Key: Any] = [
            .font: NSFont.monospacedDigitSystemFont(ofSize: CanvasStyle.textSize * 0.8, weight: .semibold),
            .foregroundColor: NSColor(cgColor: colour) ?? .black,
        ]
        let text = NSAttributedString(string: label, attributes: attributes)
        let box = dimensionLabelBox(element, label: label)
        context.setFillColor(paper.copy(alpha: 0.85) ?? paper)
        context.fill(box)
        withAppKit(context) { text.draw(at: CGPoint(x: box.minX + 3, y: box.minY + 1)) }
    }

    /// The two barbs of an arrowhead at *end*, as one path: barb, tip, barb.
    static func arrowHead(from start: CGPoint, to end: CGPoint, length: Double = 16) -> [CGPoint] {
        let angle = atan2(end.y - start.y, end.x - start.x)
        let spread = 0.45
        func barb(_ side: Double) -> CGPoint {
            CGPoint(x: end.x - length * cos(angle + side * spread),
                    y: end.y - length * sin(angle + side * spread))
        }
        return [barb(-1), end, barb(1)]
    }

    private static func corners(_ a: CGPoint, _ b: CGPoint) -> CGRect {
        CGRect(x: min(a.x, b.x), y: min(a.y, b.y), width: abs(a.x - b.x), height: abs(a.y - b.y))
    }

    /// Run AppKit drawing (images, text) against *context*, which is already
    /// y-down — hence `flipped: true`, so glyphs are not drawn upside down.
    static func withAppKit(_ context: CGContext, _ body: () -> Void) {
        let saved = NSGraphicsContext.current
        NSGraphicsContext.current = NSGraphicsContext(cgContext: context, flipped: true)
        body()
        NSGraphicsContext.current = saved
    }

    // MARK: PNG

    /// The longest edge of what is sent, in pixels. `filepicker.attach` scales
    /// anything larger down to the pipeline's own limit, so this only has to
    /// be big enough that a pen line stays a line.
    static let maxEdge = 1024

    /// *document* as a PNG whose longest edge is `maxEdge` pixels, or nil when
    /// no bitmap could be made.
    static func png(_ document: CanvasDocument, maxEdge: Int = CanvasRender.maxEdge) -> Data? {
        let scale = pixelScale(width: document.width, height: document.height, maxEdge: maxEdge)
        return bitmap(width: document.width * scale, height: document.height * scale) { context in
            context.scaleBy(x: scale, y: scale)
            draw(document, in: context)
        }
    }

    /// Never above 2x: a small page blown up is a blurrier picture, not more
    /// of one.
    static func pixelScale(width: Double, height: Double, maxEdge: Int) -> Double {
        min(2.0, Double(maxEdge) / max(width, height, 1))
    }

    /// A y-down RGBA bitmap of *width* x *height* pixels, drawn by *body*, as PNG.
    static func bitmap(width: Double, height: Double, _ body: (CGContext) -> Void) -> Data? {
        let w = max(Int(width.rounded()), 1), h = max(Int(height.rounded()), 1)
        guard let rep = NSBitmapImageRep(
                bitmapDataPlanes: nil, pixelsWide: w, pixelsHigh: h, bitsPerSample: 8,
                samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
                colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0),
              let graphics = NSGraphicsContext(bitmapImageRep: rep) else { return nil }
        let context = graphics.cgContext
        context.translateBy(x: 0, y: CGFloat(h))
        context.scaleBy(x: 1, y: -1)
        body(context)
        graphics.flushGraphics()
        return rep.representation(using: .png, properties: [:])
    }
}

// MARK: - Several drawings, one picture

/// A design's canvases as the ONE image the pipeline takes.
///
/// The pipeline holds a single reference image, and a second would be a change
/// to the session, the context, the vision call and the research stage that
/// fills the same slot. A labelled sheet needs none of that: every canvas on
/// it at the same scale, each under its name, which is the shape of the
/// reviewers' own contact sheet. If the vision model turns out not to read
/// a four-view sheet, true multi-image is the follow-up (CANVAS.md).
enum CanvasSheet {
    static let gap = 16.0
    static let captionHeight = 30.0
    static let captionSize = 16.0
    static let columnsBeforeThree = 4

    /// What the sheet is, for `image_kind`. A drawing with no marks is not
    /// something the user said, so it is left out of both the picture and this.
    /// An annotated render among sketches makes the whole sheet an annotation:
    /// that is the wording that tells the pipeline not to rebuild the picture,
    /// and the safe error is the one that builds too little.
    static func kind(of documents: [CanvasDocument]) -> String? {
        let used = documents.filter { !$0.isBlank }
        guard !used.isEmpty else { return nil }
        return used.contains { $0.mode == .annotate } ? "annotation" : "sketch"
    }

    /// 1 or 2 canvases across 2 columns, up to 4 across 2, then 3 across.
    static func columns(for count: Int) -> Int {
        count <= 1 ? 1 : (count <= columnsBeforeThree ? 2 : 3)
    }

    /// The sheet as PNG, or nil when nothing was drawn. One canvas is its own
    /// picture, with no frame or caption around it.
    static func png(_ documents: [CanvasDocument], maxEdge: Int = CanvasRender.maxEdge) -> Data? {
        let used = documents.filter { !$0.isBlank }
        switch used.count {
        case 0: return nil
        case 1: return CanvasRender.png(used[0], maxEdge: maxEdge)
        default: break
        }
        let layout = Layout(documents: used)
        let scale = CanvasRender.pixelScale(width: layout.width, height: layout.height, maxEdge: maxEdge)
        return CanvasRender.bitmap(width: layout.width * scale, height: layout.height * scale) { context in
            context.scaleBy(x: scale, y: scale)
            context.setFillColor(CGColor(gray: 0.94, alpha: 1))
            context.fill(CGRect(x: 0, y: 0, width: layout.width, height: layout.height))
            for (index, document) in used.enumerated() {
                let cell = layout.cell(index)
                caption(captionText(document, index: index), in: cell, context: context)
                // Same scale: the page keeps its own size, centred in a cell
                // as big as the largest page, never stretched to fill it.
                let page = layout.page(document, in: cell)
                context.saveGState()
                context.translateBy(x: page.minX, y: page.minY)
                CanvasRender.draw(document, in: context)
                context.restoreGState()
                context.setStrokeColor(CGColor(gray: 0.55, alpha: 1))
                context.setLineWidth(1)
                context.stroke(page.insetBy(dx: -0.5, dy: -0.5))
            }
        }
    }

    static func captionText(_ document: CanvasDocument, index: Int) -> String {
        let name = document.title.trimmingCharacters(in: .whitespacesAndNewlines)
        return (name.isEmpty ? "VIEW \(index + 1)" : name).uppercased()
    }

    private static func caption(_ text: String, in cell: CGRect, context: CGContext) {
        let attributes: [NSAttributedString.Key: Any] = [
            .font: NSFont.systemFont(ofSize: captionSize, weight: .bold),
            .foregroundColor: NSColor(white: 0.2, alpha: 1),
        ]
        CanvasRender.withAppKit(context) {
            NSAttributedString(string: text, attributes: attributes)
                .draw(at: CGPoint(x: cell.minX, y: cell.minY + 5))
        }
    }

    /// Where everything goes, in sheet points.
    struct Layout {
        let count: Int
        let columns: Int
        let cellWidth: Double
        let cellHeight: Double

        init(documents: [CanvasDocument]) {
            count = documents.count
            columns = CanvasSheet.columns(for: documents.count)
            cellWidth = documents.map(\.width).max() ?? 1
            cellHeight = documents.map(\.height).max() ?? 1
        }

        var rows: Int { (count + columns - 1) / columns }
        var width: Double { Double(columns) * cellWidth + Double(columns + 1) * CanvasSheet.gap }
        var height: Double {
            Double(rows) * (cellHeight + CanvasSheet.captionHeight)
                + Double(rows + 1) * CanvasSheet.gap
        }

        /// Cell *index*: caption strip on top, page area below.
        func cell(_ index: Int) -> CGRect {
            let column = index % columns, row = index / columns
            return CGRect(
                x: CanvasSheet.gap + Double(column) * (cellWidth + CanvasSheet.gap),
                y: CanvasSheet.gap + Double(row) * (cellHeight + CanvasSheet.captionHeight + CanvasSheet.gap),
                width: cellWidth, height: cellHeight + CanvasSheet.captionHeight)
        }

        func page(_ document: CanvasDocument, in cell: CGRect) -> CGRect {
            let area = CGRect(x: cell.minX, y: cell.minY + CanvasSheet.captionHeight,
                              width: cellWidth, height: cellHeight)
            return CGRect(x: area.midX - document.width / 2, y: area.midY - document.height / 2,
                          width: document.width, height: document.height)
        }
    }
}
