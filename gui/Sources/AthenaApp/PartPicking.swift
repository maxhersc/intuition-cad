import AppKit
import SceneKit

// MARK: - Clicking an edge of the part
//
// Click an edge and its size appears beside it, as in Fusion: a length for a
// straight edge, a diameter for a circle, a radius for an arc. Nothing is kept
// and nothing is sent anywhere; the next click on empty space lets it go. The
// kernel measures the edges (`kernel/athena_kernel/mesh.py`, `edge_info`);
// nothing here measures anything.

extension PartEdge {
    /// "25 mm", "Ø8 mm", "R4 mm": what the label over the edge says.
    var label: String {
        switch kind {
        case "circle": return radiusMM.map { "Ø" + Self.number($0 * 2) + " mm" } ?? Self.number(lengthMM) + " mm"
        case "arc": return radiusMM.map { "R" + Self.number($0) + " mm" } ?? Self.number(lengthMM) + " mm"
        default: return Self.number(lengthMM) + " mm"
        }
    }

    /// 25 for 25.0, 1.5 for 1.5, in the plain minus sign.
    static func number(_ value: Double) -> String {
        let v = abs(value) < 0.05 ? 0 : value
        let text = v == v.rounded() ? String(Int(v)) : String(format: "%.1f", v)
        return text.replacingOccurrences(of: "-", with: "−")
    }
}

/// An edge near a click, found on screen.
struct EdgeCandidate: Equatable {
    /// Which of the body's edges.
    var index: Int
    /// Points of the view from the click to the edge.
    var distance: CGFloat
    /// Where on the edge it was nearest: the polyline's segment, and how far along it (0...1).
    var segment: Int
    var along: CGFloat
}

extension PartMesh {
    /// The blue a clicked edge is drawn in, as Fusion's selection is.
    static let accent = NSColor(calibratedRed: 0.10, green: 0.50, blue: 0.98, alpha: 1)

    /// The name of the node holding the clicked edge's highlight. Not a name a
    /// body can have, so a hit on it is never taken for a body.
    static let selectionNodeName = "⟦selected⟧"

    /// How near, in points of the view, a click has to be to an edge for it to
    /// be the edge that is meant. Wider than the ink: an edge is one pixel.
    static let edgeReach: CGFloat = 6

    /// The edges whose drawn run passes within *reach* of *click*, nearest
    /// first. *runs* are the polylines already projected into the view; the
    /// arithmetic is all here so it can be tested without a window.
    static func edgeCandidates(runs: [[CGPoint]], near click: CGPoint,
                               reach: CGFloat = edgeReach) -> [EdgeCandidate] {
        var found: [EdgeCandidate] = []
        for (index, run) in runs.enumerated() where run.count >= 2 {
            var best: EdgeCandidate?
            for k in 0..<(run.count - 1) {
                let a = run[k], b = run[k + 1]
                let dx = b.x - a.x, dy = b.y - a.y
                let length2 = dx * dx + dy * dy
                let t = length2 > 0
                    ? min(max(((click.x - a.x) * dx + (click.y - a.y) * dy) / length2, 0), 1) : 0
                let d = hypot(click.x - (a.x + t * dx), click.y - (a.y + t * dy))
                if d <= reach, best == nil || d < best!.distance {
                    best = EdgeCandidate(index: index, distance: d, segment: k, along: t)
                }
            }
            if let best { found.append(best) }
        }
        return found.sorted { $0.distance < $1.distance }
    }

    /// Draw edge *index* of *body* in the accent, or nothing: replaces whatever
    /// was drawn, in place, so the user's turned view stays put.
    static func showEdge(body: String?, index: Int, of bodies: [PartBody], on part: SCNNode) {
        for old in part.childNodes where old.name == selectionNodeName { old.removeFromParentNode() }
        guard let body = bodies.first(where: { $0.name == body }), body.edges.indices.contains(index) else { return }
        let (low, high) = bounds(bodies)
        let reach = max(simd_length(high - low) / 2, 1)
        part.addChildNode(tube(body.edges[index], radius: reach * 0.006))
    }

    /// One edge as a run of thin blue cylinders, drawn over everything (it
    /// does not touch the depth buffer), so it reads at any zoom.
    static func tube(_ run: [Float], radius: Float) -> SCNNode {
        let holder = SCNNode()
        holder.name = selectionNodeName
        let material = SCNMaterial()
        material.lightingModel = .constant
        material.diffuse.contents = accent
        material.writesToDepthBuffer = false
        for k in 0..<(run.count / 3 - 1) {
            let a = SIMD3(run[k * 3], run[k * 3 + 1], run[k * 3 + 2])
            let b = SIMD3(run[k * 3 + 3], run[k * 3 + 4], run[k * 3 + 5])
            let d = b - a
            let length = simd_length(d)
            guard length > 1e-5 else { continue }
            let cylinder = SCNCylinder(radius: CGFloat(radius), height: CGFloat(length))
            cylinder.radialSegmentCount = 8
            cylinder.materials = [material]
            let node = SCNNode(geometry: cylinder)
            node.name = selectionNodeName
            node.simdPosition = (a + b) / 2
            node.simdOrientation = simd_quatf(from: SIMD3(0, 1, 0), to: d / length)
            node.renderingOrder = 10
            holder.addChildNode(node)
        }
        return holder
    }
}
