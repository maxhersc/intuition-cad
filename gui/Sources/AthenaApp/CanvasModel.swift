import AppKit
import Foundation

// MARK: - The canvas, in the app
//
// What the model does with drawings: which are current, how they are opened and
// closed, and how they become the one picture a message carries. The drawing
// itself is `Canvas.swift`, and its pixels are `CanvasRender.swift`.

/// The editor's working copy. `documents` are edited freely; they reach the
/// design only through `AppModel.finishCanvasEditing`.
struct CanvasEditing: Identifiable {
    let id = UUID()
    var documents: [CanvasDocument]
    var active: CanvasDocument.ID
}

/// The picture a message carries, and what it is.
struct ReferenceImage: Equatable {
    var path: String
    /// `pipeline.IMAGE_KINDS`: "photo", "sketch", "annotation" or "board".
    var kind: String
}

extension AppModel {
    /// The drawings of the design on screen, or of the one being drafted.
    var currentCanvases: [CanvasDocument] {
        selected?.canvases ?? (selection == nil ? draftCanvases : [])
    }

    private func store(_ documents: [CanvasDocument]) {
        if let id = selection, let i = index(of: id) {
            designs[i].canvases = documents.isEmpty ? nil : documents
            scheduleSave()
        } else if selection == nil {
            draftCanvases = documents
        }
    }

    /// Open the editor on a new sketch, added to any the design already has.
    func openCanvas() {
        if currentAttachment != nil {
            composerNotice = "Remove the reference photo first — a design takes one reference at a time."
            return
        }
        if currentBoard != nil {
            composerNotice = "Remove the board first — a sketch can't go with it yet."
            return
        }
        composerNotice = nil
        let fresh = CanvasDocument(mode: .sketch)
        canvasEditing = CanvasEditing(documents: currentCanvases + [fresh], active: fresh.id)
    }

    /// Open an existing drawing to change it.
    func editCanvas(_ id: CanvasDocument.ID) {
        let documents = currentCanvases
        guard documents.contains(where: { $0.id == id }) else { return }
        canvasEditing = CanvasEditing(documents: documents, active: id)
    }

    /// Mark up the part's latest picture, at *path*: the render goes under a
    /// new drawing, and what the user draws on it says where a change goes.
    func markUp(renderAt path: String) {
        guard selected != nil else { return }
        if currentAttachment != nil {
            composerNotice = "Remove the reference photo first — a design takes one reference at a time."
            return
        }
        guard let picture = NSImage(contentsOfFile: path), picture.size.width > 0 else {
            composerNotice = "That picture could not be opened to mark up."
            return
        }
        composerNotice = nil
        // The page takes the render's own proportions, so marks are not drawn
        // on a picture stretched to fit.
        let width = CanvasDocument.defaultWidth
        let height = (width * picture.size.height / picture.size.width).rounded()
        let page = CanvasDocument(mode: .annotate, title: "", width: width,
                                  height: min(max(height, 300), 1200), backgroundImage: path)
        canvasEditing = CanvasEditing(documents: currentCanvases + [page], active: page.id)
    }

    /// Done: keep what was drawn. A canvas with nothing on it is not kept, so
    /// opening the editor and closing it again leaves the design as it was.
    func finishCanvasEditing(_ documents: [CanvasDocument]) {
        store(documents.filter { !$0.isBlank })
        canvasEditing = nil
    }

    func removeCanvas(_ id: CanvasDocument.ID) {
        store(currentCanvases.filter { $0.id != id })
    }

    /// What goes with the next message of design *i*, in one order
    /// (CANVAS_BOARD.md section 6.3): marks on a render (an annotation, which
    /// says where one change goes), else the board, else the drawings as one
    /// sheet, else the photo, else nothing. Each picture is written to a file
    /// of its own, so each message's bubble keeps the picture that was sent. The
    /// board's WORDS are sent whichever picture wins (`inputCommand`), so an
    /// annotation does not cost the user their notes.
    ///
    /// An ANNOTATION is spent by being sent. Its marks said where one change
    /// goes, and the part has just been changed; sending them again with the
    /// next message would point at something that is no longer there. A sketch
    /// stays, like a photo: it is still what the user wants.
    func reference(forDesignAt i: Int) -> ReferenceImage? {
        let documents = designs[i].canvases ?? []
        if CanvasSheet.kind(of: documents) != "annotation", let board = designs[i].board,
           let png = BoardRender.png(board) {
            let url = rendersFolder.appendingPathComponent("board-\(UUID().uuidString).png")
            if (try? png.write(to: url)) != nil { return ReferenceImage(path: url.path, kind: "board") }
        }
        if let kind = CanvasSheet.kind(of: documents), let png = CanvasSheet.png(documents) {
            let url = rendersFolder.appendingPathComponent("canvas-\(UUID().uuidString).png")
            if (try? png.write(to: url)) != nil {
                if kind == "annotation" {
                    let kept = documents.filter { $0.mode != .annotate }
                    designs[i].canvases = kept.isEmpty ? nil : kept
                    scheduleSave()
                }
                return ReferenceImage(path: url.path, kind: kind)
            }
        }
        if let photo = designs[i].attachment { return ReferenceImage(path: photo, kind: "photo") }
        return nil
    }
}
