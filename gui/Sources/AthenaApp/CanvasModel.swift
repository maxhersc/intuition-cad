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

    /// Open a drawing to change it: a mark-up in its editor, a sketch on the
    /// board (where sketches are drawn now; this one joins it as a view).
    func editCanvas(_ id: CanvasDocument.ID) {
        let documents = currentCanvases
        guard let document = documents.first(where: { $0.id == id }) else { return }
        if document.mode == .sketch {
            openBoard()
        } else {
            canvasEditing = CanvasEditing(documents: documents, active: id)
        }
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

    /// Name a drawing of the message. It is the caption on the sheet and what
    /// `@` calls it; no two of a message share one, so a number is added to a
    /// name already taken. An empty name takes the name away.
    func renameCanvas(_ id: CanvasDocument.ID, to name: String) {
        var documents = currentCanvases
        guard let i = documents.firstIndex(where: { $0.id == id }) else { return }
        let base = name.trimmingCharacters(in: .whitespacesAndNewlines)
        let taken = Set(documents.indices.filter { $0 != i }
            .map { documents[$0].title.trimmingCharacters(in: .whitespacesAndNewlines) })
        var title = base
        var n = 2
        while !title.isEmpty, taken.contains(title) {
            title = "\(base) \(n)"
            n += 1
        }
        guard documents[i].title != title else { return }
        documents[i].title = title
        store(documents)
    }

    func removeCanvas(_ id: CanvasDocument.ID) {
        if partShownPage == id { partShownPage = nil }
        store(currentCanvases.filter { $0.id != id })
    }

    /// What goes with the next message of design *i*, in one order
    /// (CANVAS_BOARD.md section 6.3): marks on a render (an annotation, which
    /// says where one change goes), else the board (its notes and its views of
    /// the design), else the photo, else nothing. Each picture is written to a file
    /// of its own, so each message's bubble keeps the picture that was sent. The
    /// board's WORDS are sent whichever picture wins (`inputCommand`), so an
    /// annotation does not cost the user their notes.
    ///
    /// An ANNOTATION is spent by being sent. Its marks said where one change
    /// goes, and the part has just been changed; sending them again with the
    /// next message would point at something that is no longer there. A sketch
    /// stays, like a photo: it is still what the user wants.
    func reference(forDesignAt i: Int) -> ReferenceImage? {
        // A sketch made before the board is a view on it now, so the board is
        // the one picture that shows it.
        absorbSketches(for: .design(designs[i].id))
        let documents = designs[i].canvases ?? []
        if CanvasSheet.kind(of: documents) != "annotation", let board = attachedBoard(of: .design(designs[i].id)),
           !board.isBlank,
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
