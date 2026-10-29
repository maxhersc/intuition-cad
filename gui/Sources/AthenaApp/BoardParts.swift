import AppKit
import Foundation
import SceneKit

// MARK: - Views of the real part, on the board
//
// A view on the board can be a picture of the part as built rather than a
// sketch: this design's, or another design's in the same project, drawn from
// its mesh (`PartMesh`, the triangles the part card shows) looking straight
// down an axis, or from the review pictures' corner. The picture is the view's
// background and every drawing tool marks over it, in the mark's red, as on a
// render marked up. It is a picture taken when the view was added: a part
// rebuilt later is not redrawn under marks made on the old one.
//
// Only Athena's own CAD sends a mesh; on Fusion the part's latest render is
// the one picture there is to draw over.

/// Where a view of the part is seen from. Kernel axes: Z up, Y away from the
/// front, X to the right.
enum PartDirection: String, CaseIterable, Identifiable {
    case top, front, side, back, bottom, isometric

    var id: String { rawValue }

    /// The view's name on the board, one of `DesignView.names`.
    var title: String {
        switch self {
        case .top: "Top"
        case .front: "Front"
        case .side: "Side"
        case .back: "Back"
        case .bottom: "Bottom"
        case .isometric: "Isometric"
        }
    }

    /// From the part toward the eye.
    var toward: SIMD3<Float> {
        switch self {
        case .top: SIMD3(0, 0, 1)
        case .bottom: SIMD3(0, 0, -1)
        case .front: SIMD3(0, -1, 0)
        case .back: SIMD3(0, 1, 0)
        case .side: SIMD3(1, 0, 0)
        case .isometric: PartMesh.reviewDirection
        }
    }

    /// Up the picture: Z, except looking down or up the Z axis, where it is Y
    /// (the top view has the front at the bottom, as on a drawing).
    var up: SIMD3<Float> {
        switch self {
        case .top, .bottom: SIMD3(0, 1, 0)
        default: SIMD3(0, 0, 1)
        }
    }

    /// Across the picture, left to right.
    var right: SIMD3<Float> { simd_normalize(simd_cross(-simd_normalize(toward), up)) }

    /// Up the picture as the camera holds it: `up` square to the line of
    /// sight (the same for the five straight views; tilted for the corner one).
    var screenUp: SIMD3<Float> { simd_cross(right, -simd_normalize(toward)) }
}

/// A part a view can be drawn of: a design's mesh, and its name.
struct BoardPartSource: Identifiable, Equatable {
    var id: UUID
    var name: String
    var mesh: String
    /// The design the board belongs to, rather than another in its project.
    var current: Bool
}

enum BoardParts {
    /// The longest edge of a part's picture, in pixels: sharp at 2x on a view
    /// of the board's default width.
    static let maxEdge = 1000.0
    /// Room left round the part in its picture, as a fraction of its size.
    static let margin = 0.08
    /// A picture is never narrower or wider than this (width / height): a rod
    /// seen end on is not a thousand pixels of empty paper.
    static let aspects: ClosedRange<Double> = 0.5...2.5

    /// *bodies* (only *body* when named) seen from *direction*: the picture,
    /// its proportions (width / height), and how many millimetres of the part
    /// one of its points spans (the camera is orthographic, so it is the same
    /// everywhere in it). Nil when nothing can be drawn.
    static func picture(_ bodies: [PartBody], body: String? = nil, from direction: PartDirection)
        -> (image: NSImage, aspect: Double, millimetresPerPoint: Double)? {
        let shown = body.map { name in bodies.filter { $0.name == name } } ?? bodies
        guard !shown.isEmpty else { return nil }
        // The part's extent across and up the picture, from its own vertices.
        let right = direction.right, up = direction.screenUp
        var across = (low: Float.greatestFiniteMagnitude, high: -Float.greatestFiniteMagnitude)
        var tall = across
        for b in shown {
            for i in stride(from: 0, to: b.vertices.count - 2, by: 3) {
                let p = SIMD3(b.vertices[i], b.vertices[i + 1], b.vertices[i + 2])
                let x = simd_dot(p, right), y = simd_dot(p, up)
                across = (min(across.low, x), max(across.high, x))
                tall = (min(tall.low, y), max(tall.high, y))
            }
        }
        guard across.low <= across.high, tall.low <= tall.high else { return nil }
        let width = Double(max(across.high - across.low, 0.01)) * (1 + 2 * margin)
        let height = Double(max(tall.high - tall.low, 0.01)) * (1 + 2 * margin)
        let aspect = min(max(width / height, aspects.lowerBound), aspects.upperBound)
        // Half the picture's height, enough for the part both ways.
        let half = max(height, width / aspect) / 2
        let size = aspect >= 1 ? CGSize(width: maxEdge, height: (maxEdge / aspect).rounded())
                               : CGSize(width: (maxEdge * aspect).rounded(), height: maxEdge)

        // The camera looks at the middle of what it sees, not of the bodies'
        // box: seen from a corner, the two are not the same point.
        let (low, high) = PartMesh.bounds(shown)
        let sight = -simd_normalize(direction.toward)
        let middle = right * (across.low + across.high) / 2 + up * (tall.low + tall.high) / 2
            + sight * simd_dot((low + high) / 2, sight)
        let renderer = SCNRenderer(device: nil, options: nil)
        let scene = PartMesh.scene(shown, toward: direction.toward, up: direction.up, scale: Float(half),
                                   centre: middle)
        renderer.scene = scene
        renderer.pointOfView = scene.rootNode.childNode(withName: "camera", recursively: false)
        let image = renderer.snapshot(atTime: 0, with: size, antialiasingMode: .multisampling4X)
        return (image, aspect, 2 * half / Double(size.height))
    }

    /// The picture written as a PNG in the board's folder (`BoardPhotos`), the
    /// size its view takes on the board, and the millimetres one point of that
    /// view's page spans, which lets a dimension measure itself; nil from the
    /// corner (isometric), where lengths are foreshortened. Nil when nothing
    /// could be drawn or written.
    static func importPicture(_ bodies: [PartBody], body: String? = nil, from direction: PartDirection)
        -> (path: String, size: CGSize, millimetresPerPoint: Double?)? {
        guard let (image, aspect, perPixel) = picture(bodies, body: body, from: direction),
              let tiff = image.tiffRepresentation, let bitmap = NSBitmapImageRep(data: tiff),
              let png = bitmap.representation(using: .png, properties: [:]) else { return nil }
        let folder = BoardPhotos.folder
        try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        let url = folder.appendingPathComponent("part-\(direction.rawValue)-\(UUID().uuidString).png")
        guard (try? png.write(to: url)) != nil else { return nil }
        let width = BoardItem.viewSize.width
        let page = CGSize(width: width, height: (width / aspect).rounded())
        // The picture is drawn fitted into the page (`CanvasRender.drawFitted`).
        let fit = min(page.width / image.size.width, page.height / image.size.height)
        return (url.path, page, direction == .isometric ? nil : perPixel / fit)
    }
}

extension AppModel {
    /// The parts a view on *target*'s board can show: the design's own, then
    /// the other designs in its project, each that has a mesh still on disk.
    func partSources(for target: BoardTarget) -> [BoardPartSource] {
        func mesh(of design: Design) -> String? {
            guard let path = design.items.last(where: { $0.mesh != nil })?.mesh,
                  FileManager.default.fileExists(atPath: path) else { return nil }
            return path
        }
        var current: Design?
        let project: Project.ID?
        switch target {
        case .design(let id):
            current = designs.first { $0.id == id }
            project = current?.projectID
        case .draft:
            project = draftProject
        }
        var sources: [BoardPartSource] = []
        if let current, let path = mesh(of: current) {
            sources.append(BoardPartSource(id: current.id, name: current.name, mesh: path, current: true))
        }
        guard let project else { return sources }
        for design in designs.sorted(by: { $0.updated > $1.updated })
        where design.projectID == project && design.id != current?.id && !design.imported {
            if let path = mesh(of: design) {
                sources.append(BoardPartSource(id: design.id, name: design.name, mesh: path, current: false))
            }
        }
        return sources
    }
}
