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

// MARK: - 3D models on the board
//
// A 3D model is a view whose picture is drawn from the part's mesh and can be
// turned: select it and move two fingers over it (or open it with a
// double-click). While it turns, each picture is drawn in memory
// (`CanvasRender.livePictures`); a moment after the fingers stop, the last one
// is written to the board's folder and becomes the view's picture, ONE undo
// step, so the board, its PNG and the agent all see the part as it was left.

/// What a 3D model on the board is drawn from: the mesh file, and the
/// direction it is seen from (kernel axes, from the part toward the eye; Z is
/// always up the picture).
struct BoardModel: Codable, Hashable {
    var mesh: String
    var toward: [Double]
    /// How much closer than the first fit it is drawn (nil: not at all), so a
    /// pinch over the selected model zooms the part inside its frame and not
    /// the board.
    var zoom: Double?
    /// How far it is slid inside its frame (nil: not at all), as fractions of
    /// the frame, across and down: shift and two fingers over the selected
    /// model, as in the part's pane.
    var pan: [Double]?

    init(mesh: String, toward: SIMD3<Double> = SIMD3(PartMesh.reviewDirection)) {
        self.mesh = mesh
        self.toward = [toward.x, toward.y, toward.z]
    }

    var direction: SIMD3<Double> {
        guard toward.count == 3 else { return SIMD3(PartMesh.reviewDirection) }
        let v = SIMD3(toward[0], toward[1], toward[2])
        let length = simd_length(v)
        return length > 1e-6 && length.isFinite ? v / length : SIMD3(PartMesh.reviewDirection)
    }

    static let zoomRange = 0.5...8.0

    /// *zoom* kept within what is drawn.
    static func clamped(_ zoom: Double) -> Double {
        zoom.isFinite ? min(max(zoom, zoomRange.lowerBound), zoomRange.upperBound) : 1
    }

    /// How close it is drawn: 1 is the whole part in its frame.
    var zoomLevel: Double { Self.clamped(zoom ?? 1) }

    /// The furthest it is slid, as a fraction of its frame: the part is never lost.
    static let panLimit = 1.0

    /// *pan* kept within what is drawn.
    static func clamped(pan: SIMD2<Double>) -> SIMD2<Double> {
        func one(_ v: Double) -> Double { v.isFinite ? min(max(v, -panLimit), panLimit) : 0 }
        return SIMD2(one(pan.x), one(pan.y))
    }

    /// How far it is slid: across and down, as fractions of its frame.
    var panOffset: SIMD2<Double> {
        guard let pan, pan.count == 2 else { return .zero }
        return Self.clamped(pan: SIMD2(pan[0], pan[1]))
    }

    /// How far a model turns per point the fingers move, in radians.
    static let turnPerPoint = 0.008
    /// It is never looked at from straight above or below, where "up" has no
    /// meaning and the turntable would spin about the line of sight.
    static let steepest = 1.45

    /// *toward* after the fingers move *delta* points: across turns it about
    /// the vertical, up and down tips it toward or away. The part follows the
    /// fingers, as it does in the part's pane.
    static func turned(_ toward: SIMD3<Double>, by delta: CGSize) -> SIMD3<Double> {
        let azimuth = atan2(toward.y, toward.x) - delta.width * turnPerPoint
        let elevation = min(max(asin(min(max(toward.z, -1), 1)) + delta.height * turnPerPoint, -steepest), steepest)
        return SIMD3(cos(elevation) * cos(azimuth), cos(elevation) * sin(azimuth), sin(elevation))
    }
}

/// Draws one mesh (or one body of it) from any direction, keeping the scene
/// between pictures so a turn redraws quickly. The camera is fitted to the
/// part's bounding sphere, so it stays the same size however it is turned.
@MainActor
final class BoardModelRenderer {
    private static var recent: [(key: String, renderer: BoardModelRenderer)] = []

    /// The renderer for *mesh* (only *body*, when named); nil when the mesh
    /// is gone or draws nothing.
    static func shared(mesh: String, body: String?) -> BoardModelRenderer? {
        let key = mesh + "|" + (body ?? "")
        if let hit = recent.first(where: { $0.key == key }) { return hit.renderer }
        guard let bodies = PartMesh.cached(path: mesh) else { return nil }
        let shown = body.map { name in bodies.filter { $0.name == name } } ?? bodies
        guard !shown.isEmpty else { return nil }
        let made = BoardModelRenderer(shown)
        recent.append((key, made))
        if recent.count > 3 { recent.removeFirst() }
        return made
    }

    private let renderer = SCNRenderer(device: nil, options: nil)
    private let eye: SCNNode?
    private let centre: SIMD3<Float>
    private let reach: Float
    /// The camera's view of the whole part, which a zoom divides.
    private let fitted: Double

    private init(_ bodies: [PartBody]) {
        let scene = PartMesh.scene(bodies)
        renderer.scene = scene
        eye = scene.rootNode.childNode(withName: "camera", recursively: false)
        renderer.pointOfView = eye
        let (low, high) = PartMesh.bounds(bodies)
        centre = (low + high) / 2
        reach = max(simd_length(high - low) / 2, 1)
        fitted = eye?.camera?.orthographicScale ?? 1
    }

    /// The part seen from *toward*, *zoom* times closer than the whole of it
    /// (1: all of it in the frame), *size* pixels.
    func image(toward: SIMD3<Double>, zoom: Double = 1, pan: SIMD2<Double> = .zero, size: CGSize) -> NSImage {
        eye?.camera?.orthographicScale = fitted / BoardModel.clamped(zoom)
        // Kernel coordinates stood upright, as `PartMesh.scene` stands the part.
        func upright(_ v: SIMD3<Float>) -> SCNVector3 { SCNVector3(CGFloat(v.x), CGFloat(v.z), CGFloat(-v.y)) }
        let t = SIMD3<Float>(Float(toward.x), Float(toward.y), Float(toward.z))
        eye?.position = upright(centre + simd_normalize(t) * reach * 3)
        eye?.look(at: upright(centre), up: upright(SIMD3(0, 0, 1)), localFront: SCNVector3(0, 0, -1))
        if let eye, pan != .zero {
            // The part follows the fingers: the camera slides the other way,
            // across the view, by the fraction of the frame (two half-heights).
            let span = Float(2 * fitted / BoardModel.clamped(zoom))
            let p = BoardModel.clamped(pan: pan)
            eye.simdPosition += -eye.simdWorldRight * Float(p.x) * span + eye.simdWorldUp * Float(p.y) * span
        }
        return renderer.snapshot(atTime: 0, with: size, antialiasingMode: .multisampling4X)
    }
}

extension BoardParts {
    /// The side of a model's picture, in pixels.
    static let modelEdge = 800.0

    /// *image* written as a PNG in the board's folder; its path, or nil.
    static func write(_ image: NSImage, named stem: String) -> String? {
        guard let tiff = image.tiffRepresentation, let bitmap = NSBitmapImageRep(data: tiff),
              let png = bitmap.representation(using: .png, properties: [:]) else { return nil }
        let folder = BoardPhotos.folder
        try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        let url = folder.appendingPathComponent("\(stem)-\(UUID().uuidString).png")
        guard (try? png.write(to: url)) != nil else { return nil }
        return url.path
    }

    /// A model's picture from *model*'s direction (only *body*, when named),
    /// written to the board's folder: its path, or nil.
    @MainActor
    static func modelPicture(_ model: BoardModel, body: String?) -> String? {
        guard let renderer = BoardModelRenderer.shared(mesh: model.mesh, body: body) else { return nil }
        let image = renderer.image(toward: model.direction, zoom: model.zoomLevel, pan: model.panOffset,
                                   size: CGSize(width: modelEdge, height: modelEdge))
        return write(image, named: "model")
    }
}
