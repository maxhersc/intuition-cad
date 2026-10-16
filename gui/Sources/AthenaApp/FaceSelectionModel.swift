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

extension AppModel {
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
