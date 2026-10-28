import Foundation

// MARK: - The faces the user has picked
//
// Held by the app, not saved: a face is a place in ONE mesh's list, and the
// next change to the part makes a new mesh in which the same number can be a
// different face. So a selection belongs to the mesh it was made on, and the
// model drops it the moment that mesh is replaced.

struct FaceSelection: Equatable {
    /// The mesh file the faces were picked on.
    var mesh: String
    var faces: [SelectedFace]
}

extension SelectedFace {
    /// The descriptor as the pipeline reads it (`faces.normalize`): the kernel's
    /// own field names, and only the fields the kernel gave.
    var wire: [String: Any] {
        var out: [String: Any] = ["body": body, "index": index, "kind": face.kind,
                                  "area_mm2": face.areaMM2]
        if face.centroid.count == 3 { out["centroid_mm"] = face.centroid }
        if face.box.count == 6 { out["bbox_mm"] = face.box }
        if let normal = face.normal { out["normal"] = normal }
        if let axis = face.axis { out["axis"] = axis }
        if let radius = face.radiusMM { out["radius_mm"] = radius }
        if let concave = face.concave { out["concave"] = concave }
        return out
    }
}

extension AppModel {
    /// The bridge's `input` command for one message: the text, the picture that
    /// goes with it and what it is, the faces picked on the part and the board.
    func inputCommand(text: String, history: [[String: String]], demo: Bool, session: UUID,
                      reference: ReferenceImage?, picked: [SelectedFace],
                      board: Board? = nil) -> [String: Any] {
        var command: [String: Any] = [
            "cmd": "input", "session": session.uuidString, "text": text,
            "history": history, "demo": demo,
        ]
        if let reference {
            command["image"] = reference.path
            command["image_kind"] = reference.kind
        }
        if !picked.isEmpty { command["selection"] = picked.map(\.wire) }
        // The board's words travel whichever picture holds the slot: an
        // annotation wins the picture, and the user keeps their notes.
        if let board, let wire = board.wire { command["board"] = wire }
        return command
    }

    /// The faces to send with a message of design *i*: those picked on the
    /// part as it now stands, which is the mesh of its latest render. A pick
    /// made on any other mesh is not a statement about the part the pipeline has.
    func pickedFaces(forDesignAt i: Int) -> [SelectedFace] {
        guard let mesh = designs[i].items.last(where: { $0.kind == .render && $0.mesh != nil })?.mesh
        else { return [] }
        return selectedFaces(inMesh: mesh)
    }

    /// The faces picked on *mesh*; none when the selection is of another one.
    func selectedFaces(inMesh mesh: String) -> [SelectedFace] {
        faceSelection?.mesh == mesh ? faceSelection?.faces ?? [] : []
    }

    /// A click on the part. Plain: that face, or none if it was the only one
    /// picked. Shift: add it, or take it off if it was picked. A click on
    /// nothing clears; a shift-click on nothing leaves it as it was.
    func pickFace(_ face: SelectedFace?, inMesh mesh: String, additive: Bool) {
        let current = selectedFaces(inMesh: mesh)
        var next = current
        if let face {
            if additive {
                if let at = next.firstIndex(of: face) { next.remove(at: at) } else { next.append(face) }
            } else {
                next = current == [face] ? [] : [face]
            }
        } else if !additive {
            next = []
        }
        faceSelection = next.isEmpty ? nil : FaceSelection(mesh: mesh, faces: next)
    }

    func clearFaceSelection() {
        faceSelection = nil
    }
}
