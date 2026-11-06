import AppKit
import SceneKit

// MARK: - Pointing at a face
//
// What it takes to pick a face of the part on screen: which face a hit on the
// mesh was, how to say it in words, and how to draw it picked. The kernel names
// the faces (`kernel/athena_kernel/mesh.py`); nothing here measures anything.

extension PartFace {
    /// "Hole Ø8 mm at (−25, 0, 1.5)": short enough for a chip, and enough to
    /// tell this face from an identical one elsewhere on the part.
    var label: String {
        let place = centroid.count == 3
            ? " at (" + centroid.map(Self.number).joined(separator: ", ") + ")" : ""
        return what + place
    }

    /// What kind of face it is, in the words a person would use.
    var what: String {
        let diameter = radiusMM.map { Self.number($0 * 2) }
        switch kind {
        case "plane":
            return "Flat face facing " + Self.direction(normal)
        case "cylinder":
            if concave == true { return "Hole" + (diameter.map { " Ø\($0) mm" } ?? "") }
            return "Round face" + (diameter.map { " Ø\($0) mm" } ?? "")
        case "cone":
            return concave == true ? "Conical hole" : "Conical face"
        case "sphere":
            return concave == true ? "Spherical pocket" : "Spherical face"
        case "torus":
            return "Curved face"
        default:
            return "Face"
        }
    }

    /// The side a flat face looks at, by the names the review pictures use
    /// (top, front, right…), else "at an angle". Z is up and the front is −Y.
    static func direction(_ normal: [Double]?) -> String {
        guard let n = normal, n.count == 3 else { return "an unknown way" }
        let names: [(Int, Double, String)] = [
            (2, 1, "the top"), (2, -1, "the bottom"), (1, -1, "the front"),
            (1, 1, "the back"), (0, 1, "the right"), (0, -1, "the left"),
        ]
        for (axis, sign, name) in names where n[axis] * sign > 0.98 { return name }
        return "an angle"
    }

    /// 25 for 25.0, 1.5 for 1.5, and 0 for −0.0, in the plain minus sign.
    static func number(_ value: Double) -> String {
        let v = abs(value) < 0.05 ? 0 : value
        let text = v == v.rounded() ? String(Int(v)) : String(format: "%.1f", v)
        return text.replacingOccurrences(of: "-", with: "−")
    }
}

extension PartMesh {
    /// The name of the node holding the picked faces' highlight. Not a name a
    /// body can have, so a hit on a highlight is never taken for a body.
    static let selectionNodeName = "⟦selected⟧"

    /// The face a hit was, or nil: *nodeName* must be a body (not its edges,
    /// not a highlight) and *triangle* one of that body's meshed triangles.
    static func pick(in bodies: [PartBody], nodeName: String?, triangle: Int) -> SelectedFace? {
        guard let body = bodies.first(where: { $0.name == nodeName }),
              let index = body.face(ofTriangle: triangle) else { return nil }
        return SelectedFace(body: body.name, index: index, face: body.faces[index])
    }

    /// The blue a picked face is drawn in, as Fusion's selection is.
    static let accent = NSColor(calibratedRed: 0.10, green: 0.50, blue: 0.98, alpha: 1)

    /// One face as a surface of its own, in the accent, lifted a hair off the
    /// body along each normal so the two do not fight for the same pixels.
    static func highlight(_ body: PartBody, face index: Int, lift: Float) -> SCNGeometry? {
        guard body.faces.indices.contains(index), body.faces[index].triangleCount > 0 else { return nil }
        let face = body.faces[index]
        var remap: [Int32: Int32] = [:]
        var points: [Float] = [], normals: [Float] = [], indices: [Int32] = []
        for t in face.firstTriangle..<(face.firstTriangle + face.triangleCount) {
            for corner in 0..<3 {
                let old = body.triangles[t * 3 + corner]
                if let known = remap[old] {
                    indices.append(known)
                    continue
                }
                let n = Int32(points.count / 3)
                remap[old] = n
                indices.append(n)
                let o = Int(old) * 3
                for axis in 0..<3 {
                    points.append(body.vertices[o + axis] + body.normals[o + axis] * lift)
                    normals.append(body.normals[o + axis])
                }
            }
        }
        let count = points.count / 3
        let float = MemoryLayout<Float>.size
        let positions = SCNGeometrySource(
            data: Data(bytes: points, count: points.count * float), semantic: .vertex,
            vectorCount: count, usesFloatComponents: true, componentsPerVector: 3,
            bytesPerComponent: float, dataOffset: 0, dataStride: float * 3)
        let shading = SCNGeometrySource(
            data: Data(bytes: normals, count: normals.count * float), semantic: .normal,
            vectorCount: count, usesFloatComponents: true, componentsPerVector: 3,
            bytesPerComponent: float, dataOffset: 0, dataStride: float * 3)
        let element = SCNGeometryElement(
            data: Data(bytes: indices, count: indices.count * MemoryLayout<Int32>.size),
            primitiveType: .triangles, primitiveCount: indices.count / 3,
            bytesPerIndex: MemoryLayout<Int32>.size)
        let geometry = SCNGeometry(sources: [positions, shading], elements: [element])
        let material = SCNMaterial()
        material.lightingModel = .constant
        material.diffuse.contents = accent.withAlphaComponent(0.9)
        material.isDoubleSided = true
        // Over the body, never into it: a picked face seen through its own
        // wall would be a face that is not there.
        material.writesToDepthBuffer = false
        geometry.materials = [material]
        return geometry
    }

    /// Replace the highlight on *part* with *selected*. In place, so choosing a
    /// face does not rebuild the scene and the user's turned view stays put.
    static func showSelection(_ selected: [SelectedFace], of bodies: [PartBody], on part: SCNNode) {
        for old in part.childNodes where old.name == selectionNodeName { old.removeFromParentNode() }
        guard !selected.isEmpty else { return }
        let (low, high) = bounds(bodies)
        let lift = max(simd_length(high - low) / 2, 1) * 0.003
        let holder = SCNNode()
        holder.name = selectionNodeName
        for pick in selected {
            guard let body = bodies.first(where: { $0.name == pick.body }),
                  let geometry = highlight(body, face: pick.index, lift: lift) else { continue }
            let node = SCNNode(geometry: geometry)
            node.name = selectionNodeName
            holder.addChildNode(node)
        }
        part.addChildNode(holder)
    }
}
