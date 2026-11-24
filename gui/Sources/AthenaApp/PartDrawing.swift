import AppKit
import SceneKit
import SwiftUI

// MARK: - Drawing on the part, in place

/// Hands the part view on screen to whoever needs its picture: the part's
/// draw button freezes what the person is looking at to draw over it. Weak, so
/// it never keeps a closed view alive.
final class PartSnapshotter {
    weak var view: SCNView?

    /// The part as it is drawn now, at the view's size; nil with no view.
    func image() -> NSImage? {
        guard let view, view.bounds.width > 0, view.bounds.height > 0 else { return nil }
        return view.snapshot()
    }
}

extension AppModel {
    /// The marks drawn on the part that go with the next message, if any: the
    /// design's annotation. Spent by being sent (`reference(forDesignAt:)`).
    var partMarks: CanvasDocument? {
        selected?.canvases?.last { $0.mode == .annotate }
    }

    /// The draw button can be used: a design built here, with a part to see.
    var canDrawOnPart: Bool {
        guard let design = selected, !design.imported else { return false }
        return design.latestMeshPath != nil || design.latestImagePath != nil
    }

    /// The draw button. Turning it on freezes the part as it is seen, at the
    /// size it is seen (`stage`), so the marks land where they were drawn; the
    /// marks are drawn straight onto the part window, no other window opens.
    /// Turning it off keeps the marks for the next message.
    func toggleDrawingOnPart(stage: CGSize) {
        if drawingOnPart {
            stopDrawingOnPart()
            return
        }
        guard canDrawOnPart else { return }
        if currentAttachment != nil {
            composerNotice = "Remove the reference photo first — a design takes one reference at a time."
            return
        }
        // Still looking at the page just drawn (the part has not been moved):
        // more strokes go on it. Otherwise this view of the part is a new page.
        if partDrawingPage == nil, !freezeNewPage(stage: stage) { return }
        composerNotice = nil
        drawingOnPart = true
    }

    /// Freeze the part as it is seen, at the size it is seen, as a new page.
    private func freezeNewPage(stage: CGSize) -> Bool {
        guard stage.width > 1, stage.height > 1, let path = freezePart() else {
            composerNotice = "The part could not be pictured to draw on."
            return false
        }
        let page = CanvasDocument(mode: .annotate, title: "", width: stage.width.rounded(),
                                  height: stage.height.rounded(), backgroundImage: path)
        partDrawingDraft = page
        partShownPage = page.id
        return true
    }

    /// Stop drawing. What was drawn is kept with the message and the caret goes
    /// to the message box, so typing, or Return, carries on from the drawing.
    private func stopDrawingOnPart() {
        let drew = finishPartStroke()
        drawingOnPart = false
        if drew {
            composerFocusTick += 1
        } else if partDrawingPage?.isBlank == true {
            // Shift came and went with nothing drawn: no frozen part left behind.
            partShownPage = nil
            partDrawingDraft = nil
        }
    }

    /// The part was turned, slid or zoomed, or its view reset: the drawing
    /// over it no longer fits it, so it is put away. It stays in the message
    /// box, and the next drawing is a page of its own.
    func partMoved() {
        guard partShownPage != nil || !partStroke.isEmpty else { return }
        finishPartStroke()
        partShownPage = nil
        partDrawingDraft = nil
    }

    /// The pointer moved while drawing: *unit* is where in the part's view,
    /// 0...1 across and down. The view may have been moved since the page was
    /// frozen, in which case this is a new page.
    func addPartStrokePoint(_ unit: CGPoint) {
        guard drawingOnPart else { return }
        if partDrawingPage == nil, !freezeNewPage(stage: partStageSize) { return }
        guard let page = partDrawingPage else { return }
        partStroke.append(CanvasPoint(unit.x * page.width, unit.y * page.height))
    }

    /// Shift held with the pointer over the part is drawing: the part freezes
    /// as it is seen and strokes land on it; letting go of shift stops, and
    /// the marks stay for the next message. Called when either changes.
    func updateShiftDrawing(_ flags: NSEvent.ModifierFlags = NSEvent.modifierFlags) {
        let shiftOnly = flags.intersection([.command, .option, .control, .shift]) == .shift
        if shiftOnly && pointerOverPart && canDrawOnPart {
            if !drawingOnPart { toggleDrawingOnPart(stage: partStageSize) }
        } else if drawingOnPart {
            // The stroke joins the page BEFORE drawing stops: once it has, the
            // frozen part is gone if nothing was drawn, and a stroke with it.
            stopDrawingOnPart()
        }
    }

    /// Join the stroke being drawn to the page, lightly smoothed. A stroke of
    /// one point is not one. True when a stroke was added.
    @discardableResult
    func finishPartStroke() -> Bool {
        let points = PartStroke.smooth(partStroke)
        partStroke = []
        guard points.count >= 2, partDrawingPage != nil else { return false }
        addPartStroke(points)
        return true
    }

    /// The page being drawn on: the marks already kept, or the frozen part
    /// waiting for its first stroke.
    var partDrawingPage: CanvasDocument? {
        guard let id = partShownPage else { return nil }
        let page = selected?.canvases?.first { $0.id == id } ?? partDrawingDraft.flatMap { $0.id == id ? $0 : nil }
        // A page with nothing on it is shown only while drawing.
        return page.flatMap { $0.isBlank && !drawingOnPart ? nil : $0 }
    }

    /// A stroke was drawn (points in the page's own coordinates). The first one
    /// makes the page part of the design, so it is sent with the next message.
    func addPartStroke(_ points: [CanvasPoint]) {
        guard var page = partDrawingPage,
              page.add(CanvasElement(kind: .pen, points: points)) else { return }
        keepPartPage(page)
    }

    func undoPartStroke() {
        guard var page = partDrawingPage ?? partMarks, page.undo() else { return }
        keepPartPage(page)
    }

    /// Clear: no marks, and the live part again.
    func clearPartMarks() {
        if let marks = partDrawingPage ?? partMarks { removeCanvas(marks.id) }
        partDrawingDraft = nil
        partShownPage = nil
        drawingOnPart = false
    }

    private func keepPartPage(_ page: CanvasDocument) {
        guard let id = selection, let i = index(of: id) else { return }
        var documents = (designs[i].canvases ?? []).filter { $0.id != page.id }
        if !page.isBlank { documents.append(page) }
        designs[i].canvases = documents.isEmpty ? nil : documents
        partDrawingDraft = page.isBlank ? page : nil
        scheduleSave()
    }

    /// The part as seen, written to a file of the app's own: the live view on
    /// Intuition CAD's CAD, else the latest picture.
    private func freezePart() -> String? {
        if selected?.latestMeshPath != nil, let image = partSnapshotter.image(),
           let tiff = image.tiffRepresentation, let rep = NSBitmapImageRep(data: tiff),
           let png = rep.representation(using: .png, properties: [:]) {
            let url = rendersFolder.appendingPathComponent("part-drawing-\(UUID().uuidString).png")
            if (try? png.write(to: url)) != nil { return url.path }
        }
        return selected?.latestImagePath
    }
}

/// The marks drawn on the part, over it. On the live part they are drawn
/// alone, glued to it until it moves (`AppModel.partMoved`), and the part's own
/// view reports the pointer. Over a picture with no live part (`byHover`) the
/// picture is frozen under them and this draws by the pointer itself.
struct PartDrawingSurface: View {
    @Environment(AppModel.self) private var model
    let page: CanvasDocument
    var byHover = false
    var body: some View {
        GeometryReader { proxy in
            let sx = max(proxy.size.width / page.width, 0.01)
            let sy = max(proxy.size.height / page.height, 0.01)
            let stroke = PartStroke.smooth(model.partStroke)
            ZStack {
                if byHover, let path = page.backgroundImage, let picture = NSImage(contentsOfFile: path) {
                    Image(nsImage: picture).resizable().interpolation(.high)
                }
                Canvas { context, _ in
                    context.withCGContext { cg in
                        cg.scaleBy(x: sx, y: sy)
                        let colour = CanvasRender.mark
                        for element in page.elements {
                            CanvasRender.draw(element, colour: colour, in: cg)
                        }
                        if !stroke.isEmpty {
                            CanvasRender.draw(CanvasElement(kind: .pen, points: stroke), colour: colour, in: cg)
                        }
                    }
                }
            }
            .frame(width: proxy.size.width, height: proxy.size.height)
            .contentShape(.rect)
            // Over a picture: moving the pointer is drawing while shift is held.
            .onContinuousHover { phase in
                guard byHover, model.drawingOnPart, case .active(let at) = phase else { return }
                model.partStroke.append(CanvasPoint(min(max(at.x / sx, 0), page.width),
                                                    min(max(at.y / sy, 0), page.height)))
            }
        }
        .accessibilityLabel("Your marks on the part")
    }
}

/// A light smoothing of a hand-drawn stroke: the pointer's small jitters are
/// evened out and the ends stay where they were drawn.
enum PartStroke {
    static func smooth(_ points: [CanvasPoint]) -> [CanvasPoint] {
        // Points a hair apart add only noise.
        var thinned: [CanvasPoint] = []
        for point in points {
            if let last = thinned.last, hypot(point.x - last.x, point.y - last.y) < 1.5 { continue }
            thinned.append(point)
        }
        guard thinned.count > 2 else { return thinned }
        var out = thinned
        for _ in 0..<2 {
            var next = out
            for i in 1..<(out.count - 1) {
                next[i] = CanvasPoint(0.25 * out[i - 1].x + 0.5 * out[i].x + 0.25 * out[i + 1].x,
                                      0.25 * out[i - 1].y + 0.5 * out[i].y + 0.25 * out[i + 1].y)
            }
            out = next
        }
        return out
    }
}
