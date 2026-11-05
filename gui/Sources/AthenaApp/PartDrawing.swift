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
            drawingOnPart = false
            return
        }
        guard canDrawOnPart else { return }
        if currentAttachment != nil {
            composerNotice = "Remove the reference photo first — a design takes one reference at a time."
            return
        }
        if partMarks == nil {
            guard stage.width > 1, stage.height > 1, let path = freezePart() else {
                composerNotice = "The part could not be pictured to draw on."
                return
            }
            partDrawingDraft = CanvasDocument(mode: .annotate, title: "", width: stage.width.rounded(),
                                              height: stage.height.rounded(), backgroundImage: path)
        }
        composerNotice = nil
        pickingFaces = false
        drawingOnPart = true
    }

    /// Shift held with the pointer over the part is drawing: the part freezes
    /// as it is seen and strokes land on it; letting go of shift stops, and
    /// the marks stay for the next message. Called when either changes.
    func updateShiftDrawing(_ flags: NSEvent.ModifierFlags = NSEvent.modifierFlags) {
        let shiftOnly = flags.intersection([.command, .option, .control, .shift]) == .shift
        if shiftOnly && pointerOverPart && canDrawOnPart {
            if !drawingOnPart { toggleDrawingOnPart(stage: partStageSize) }
        } else if drawingOnPart {
            drawingOnPart = false
        }
    }

    /// The page being drawn on: the marks already kept, or the frozen part
    /// waiting for its first stroke.
    var partDrawingPage: CanvasDocument? { partMarks ?? (drawingOnPart ? partDrawingDraft : nil) }

    /// A stroke was drawn (points in the page's own coordinates). The first one
    /// makes the page part of the design, so it is sent with the next message.
    func addPartStroke(_ points: [CanvasPoint]) {
        guard var page = partDrawingPage,
              page.add(CanvasElement(kind: .pen, points: points)) else { return }
        keepPartPage(page)
    }

    func undoPartStroke() {
        guard var page = partMarks, page.undo() else { return }
        keepPartPage(page)
    }

    /// Clear: no marks, and the live part again.
    func clearPartMarks() {
        if let marks = partMarks { removeCanvas(marks.id) }
        partDrawingDraft = nil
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
    /// Athena's CAD, else the latest picture.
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

/// The part frozen as it was when shift went down over it, with the marks
/// over it in the marks' red. While drawing (shift held), a drag draws a
/// stroke; otherwise it only shows what goes with the next message.
struct PartDrawingSurface: View {
    @Environment(AppModel.self) private var model
    let page: CanvasDocument
    let drawing: Bool
    /// The stroke being drawn, in page points. Joins the page when the pointer
    /// lifts, so one stroke is one undo step.
    @State private var stroke: [CanvasPoint] = []
    /// A stroke began while drawing: it is finished even if shift lifts first.
    @State private var stroking = false

    var body: some View {
        GeometryReader { proxy in
            let fit = max(min(proxy.size.width / page.width, proxy.size.height / page.height), 0.01)
            let size = CGSize(width: page.width * fit, height: page.height * fit)
            ZStack {
                if let path = page.backgroundImage, let picture = NSImage(contentsOfFile: path) {
                    Image(nsImage: picture).resizable().interpolation(.high)
                }
                Canvas { context, _ in
                    context.withCGContext { cg in
                        cg.scaleBy(x: fit, y: fit)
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
            .frame(width: size.width, height: size.height)
            .contentShape(.rect)
            .gesture(DragGesture(minimumDistance: 0)
                .onChanged { drag in
                    if !stroking {
                        guard drawing else { return }
                        stroking = true
                    }
                    stroke.append(CanvasPoint(min(max(drag.location.x / fit, 0), page.width),
                                              min(max(drag.location.y / fit, 0), page.height)))
                }
                .onEnded { _ in
                    guard stroking else { return }
                    stroking = false
                    model.addPartStroke(stroke)
                    stroke = []
                })
            .position(x: proxy.size.width / 2, y: proxy.size.height / 2)
        }
        .accessibilityLabel(drawing ? "Drawing on the part" : "Your marks on the part")
    }
}

/// Under the part while drawing or while marks wait to be sent: what the marks
/// are for, Undo and Clear.
struct PartDrawingBar: View {
    @Environment(AppModel.self) private var model

    var body: some View {
        HStack(spacing: 10) {
            Image(systemName: "pencil.tip")
                .foregroundStyle(Color(cgColor: CanvasRender.mark))
            Text(model.drawingOnPart ? "Draw where the change goes" : "Your marks go with the next message · hold shift to add more")
                .lineLimit(1)
            Spacer(minLength: 8)
            Button("Undo") { model.undoPartStroke() }
                .disabled(!(model.partMarks?.canUndo ?? false))
            Button("Clear") { withAnimation(.smooth) { model.clearPartMarks() } }
                .disabled(model.partMarks == nil)
        }
        .buttonStyle(.borderless)
        .font(.system(size: 13))
        .padding(.horizontal, 12)
        .padding(.vertical, 7)
        .background(.regularMaterial, in: .capsule)
        .padding(.bottom, 10)
        .padding(.horizontal, 12)
    }
}
