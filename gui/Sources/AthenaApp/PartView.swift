import AppKit
import SceneKit
import SwiftUI

// The part, drawn by Athena itself.
//
// On Athena's own CAD kernel there is no CAD window to look at: the kernel
// has none. After every change the bridge sends a `mesh` event naming a file
// of triangles, and this is where they become the part on screen. The mesh is
// in millimetres with Z up, exactly as the kernel holds it, and it is drawn
// from the same direction and in the same colours as the pictures the
// reviewers are shown, so the user and the reviewer look at one thing.

/// One body, as the kernel tessellated it.
struct PartBody: Equatable {
    var name: String
    /// x, y, z for each vertex, in millimetres.
    var vertices: [Float]
    /// One normal per vertex.
    var normals: [Float]
    /// Three vertex indices per triangle.
    var triangles: [Int32]
    /// The solid's own edges, each a run of x, y, z points.
    var edges: [[Float]]
    /// 0...1 red, green, blue.
    var colour: [CGFloat]
    /// The solid's faces, in the kernel's order, each with the run of
    /// triangles that is its own. Empty from a kernel that does not say, and
    /// then nothing here can be picked.
    var faces: [PartFace] = []

    var triangleCount: Int { triangles.count / 3 }

    /// Which face triangle *triangle* belongs to, or nil.
    func face(ofTriangle triangle: Int) -> Int? {
        faces.firstIndex { triangle >= $0.firstTriangle && triangle < $0.firstTriangle + $0.triangleCount }
    }
}

/// One face of a body, as the kernel describes it: enough to tell it from
/// every other face, and to say it in words. Millimetres, kernel axes (Z up).
struct PartFace: Equatable, Hashable {
    /// plane, cylinder, cone, sphere, torus or other.
    var kind: String
    var areaMM2: Double = 0
    /// x, y, z. Position is what tells two otherwise identical faces apart.
    var centroid: [Double] = []
    /// xmin, ymin, zmin, xmax, ymax, zmax.
    var box: [Double] = []
    /// A flat face's outward normal; nil for a curved one, which has no single one.
    var normal: [Double]?
    var axis: [Double]?
    var radiusMM: Double?
    /// A round face that is a hole, not a boss.
    var concave: Bool?
    var firstTriangle = 0
    /// Zero when the kernel could not mesh the face: it exists, and cannot be pointed at.
    var triangleCount = 0
}

/// A face the user picked: which body, which of its faces, and the description
/// taken at the moment of picking (the mesh may be replaced after).
struct SelectedFace: Identifiable, Hashable {
    var body: String
    var index: Int
    var face: PartFace
    var id: String { "\(body)#\(index)" }
}

enum PartMesh {
    /// The colour a body is drawn in when the file names none.
    static let plain: [CGFloat] = [172.0 / 255, 186.0 / 255, 204.0 / 255]
    static let ink = NSColor(calibratedRed: 38.0 / 255, green: 44.0 / 255, blue: 54.0 / 255, alpha: 1)
    static let paper = NSColor(calibratedRed: 246.0 / 255, green: 247.0 / 255, blue: 249.0 / 255, alpha: 1)

    /// Read a mesh file. A body with no triangles, a normal count that does
    /// not match, or an index past the last vertex is dropped rather than
    /// drawn wrong; nil when nothing in the file can be drawn.
    static func load(path: String) -> [PartBody]? {
        guard let data = FileManager.default.contents(atPath: path),
              let root = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let listed = root["bodies"] as? [[String: Any]] else { return nil }
        let bodies = listed.compactMap(body)
        return bodies.isEmpty ? nil : bodies
    }

    static func body(_ raw: [String: Any]) -> PartBody? {
        let vertices = floats(raw["vertices"])
        let normals = floats(raw["normals"])
        let triangles = (raw["triangles"] as? [NSNumber] ?? []).map(\.int32Value)
        let count = vertices.count / 3
        guard count > 0, vertices.count % 3 == 0, normals.count == vertices.count,
              !triangles.isEmpty, triangles.count % 3 == 0,
              triangles.allSatisfy({ $0 >= 0 && Int($0) < count }) else { return nil }
        let edges = (raw["edges"] as? [[NSNumber]] ?? [])
            .map { $0.map(\.floatValue) }
            .filter { $0.count >= 6 && $0.count % 3 == 0 }
        let listed = (raw["colour"] as? [NSNumber] ?? []).map { CGFloat($0.doubleValue) / 255 }
        var body = PartBody(name: raw["name"] as? String ?? "", vertices: vertices, normals: normals,
                            triangles: triangles, edges: edges,
                            colour: listed.count == 3 ? listed : plain)
        body.faces = (raw["faces"] as? [[String: Any]] ?? []).map { face($0, triangles: body.triangleCount) }
        return body
    }

    /// One face descriptor. A run of triangles that does not lie inside the
    /// body's is zeroed rather than trusted, and the face stays in the list:
    /// its place IS its number.
    static func face(_ raw: [String: Any], triangles: Int) -> PartFace {
        func numbers(_ value: Any?) -> [Double]? {
            (value as? [NSNumber])?.map(\.doubleValue)
        }
        var face = PartFace(kind: raw["kind"] as? String ?? "other")
        face.areaMM2 = (raw["area_mm2"] as? NSNumber)?.doubleValue ?? 0
        face.centroid = numbers(raw["centroid_mm"]) ?? []
        face.box = numbers(raw["bbox_mm"]) ?? []
        face.normal = numbers(raw["normal"])
        face.axis = numbers(raw["axis"])
        face.radiusMM = (raw["radius_mm"] as? NSNumber)?.doubleValue
        face.concave = raw["concave"] as? Bool
        let first = (raw["first_triangle"] as? NSNumber)?.intValue ?? 0
        let count = (raw["triangle_count"] as? NSNumber)?.intValue ?? 0
        if first >= 0, count > 0, first + count <= triangles {
            face.firstTriangle = first
            face.triangleCount = count
        }
        return face
    }

    /// The meshes already read, most recent last, so a card can ask whether a
    /// mesh has faces without reading the file again every time it is drawn.
    private static var recent: [(path: String, bodies: [PartBody]?)] = []

    static func cached(path: String) -> [PartBody]? {
        if let hit = recent.first(where: { $0.path == path }) { return hit.bodies }
        let bodies = load(path: path)
        recent.append((path, bodies))
        if recent.count > 4 { recent.removeFirst() }
        return bodies
    }

    /// Whether this mesh says what its faces are, so they can be picked.
    static func hasFaces(path: String) -> Bool {
        cached(path: path)?.contains { body in body.faces.contains { $0.triangleCount > 0 } } ?? false
    }

    private static func floats(_ value: Any?) -> [Float] {
        (value as? [NSNumber] ?? []).map(\.floatValue)
    }

    /// The smallest box round every body: (min, max) in millimetres.
    static func bounds(_ bodies: [PartBody]) -> (SIMD3<Float>, SIMD3<Float>) {
        var low = SIMD3<Float>(repeating: .greatestFiniteMagnitude)
        var high = SIMD3<Float>(repeating: -.greatestFiniteMagnitude)
        for body in bodies {
            for i in stride(from: 0, to: body.vertices.count, by: 3) {
                let p = SIMD3(body.vertices[i], body.vertices[i + 1], body.vertices[i + 2])
                low = simd_min(low, p)
                high = simd_max(high, p)
            }
        }
        return (low, high)
    }

    /// The direction the review pictures are drawn from, in kernel axes.
    static let reviewDirection = simd_normalize(SIMD3<Float>(1, -1, 1))

    /// The scene: one node per body, its edges inked over it, and a camera
    /// looking from *toward* (kernel axes, from the part toward the eye; the
    /// review pictures' direction unless said) with *up* (kernel axes) up the
    /// picture, seeing *scale* (half the picture's height, millimetres) or
    /// enough for the whole part, at *middle* or the middle of the bodies' box.
    static func scene(_ bodies: [PartBody], toward: SIMD3<Float> = reviewDirection,
                      up: SIMD3<Float> = SIMD3(0, 0, 1), scale: Float? = nil,
                      centre middle: SIMD3<Float>? = nil) -> SCNScene {
        let scene = SCNScene()
        scene.background.contents = paper
        // The kernel's Z is up and SceneKit's Y is: everything the kernel
        // made hangs off one node turned to stand it upright.
        let part = SCNNode()
        part.name = "part"
        part.eulerAngles.x = -.pi / 2
        scene.rootNode.addChildNode(part)

        let (low, high) = bounds(bodies)
        let reach = max(simd_length(high - low) / 2, 1)
        for body in bodies {
            let node = SCNNode(geometry: surface(body))
            node.name = body.name
            if let lines = outline(body, lift: reach * 0.004) {
                let inked = SCNNode(geometry: lines)
                inked.name = body.name + " edges"
                node.addChildNode(inked)
            }
            part.addChildNode(node)
        }

        // Kernel coordinates, then stood upright with the part: (x, y, z)
        // becomes (x, z, -y).
        func upright(_ v: SIMD3<Float>) -> SCNVector3 {
            SCNVector3(CGFloat(v.x), CGFloat(v.z), CGFloat(-v.y))
        }
        let centre = middle ?? (low + high) / 2
        let camera = SCNCamera()
        camera.usesOrthographicProjection = true
        camera.projectionDirection = .vertical
        camera.orthographicScale = Double(scale ?? reach * 1.08)
        camera.zNear = 0.1
        camera.zFar = Double(reach * 8)
        let eye = SCNNode()
        eye.name = "camera"
        eye.camera = camera
        eye.position = upright(centre + simd_normalize(toward) * reach * 3)
        eye.look(at: upright(centre), up: upright(up), localFront: SCNVector3(0, 0, -1))
        scene.rootNode.addChildNode(eye)

        // Lit from over the viewer's shoulder, so it turns with the view and
        // no side of the part is ever in the dark.
        let key = SCNLight()
        key.type = .directional
        key.intensity = 820
        let lamp = SCNNode()
        lamp.light = key
        lamp.eulerAngles = SCNVector3(-0.5, 0.45, 0)
        eye.addChildNode(lamp)
        let fill = SCNLight()
        fill.type = .ambient
        fill.intensity = 430
        let glow = SCNNode()
        glow.light = fill
        scene.rootNode.addChildNode(glow)
        return scene
    }

    static func surface(_ body: PartBody) -> SCNGeometry {
        let count = body.vertices.count / 3
        let points = SCNGeometrySource(
            data: Data(bytes: body.vertices, count: body.vertices.count * MemoryLayout<Float>.size),
            semantic: .vertex, vectorCount: count, usesFloatComponents: true,
            componentsPerVector: 3, bytesPerComponent: MemoryLayout<Float>.size,
            dataOffset: 0, dataStride: MemoryLayout<Float>.size * 3)
        let normals = SCNGeometrySource(
            data: Data(bytes: body.normals, count: body.normals.count * MemoryLayout<Float>.size),
            semantic: .normal, vectorCount: count, usesFloatComponents: true,
            componentsPerVector: 3, bytesPerComponent: MemoryLayout<Float>.size,
            dataOffset: 0, dataStride: MemoryLayout<Float>.size * 3)
        let faces = SCNGeometryElement(
            data: Data(bytes: body.triangles, count: body.triangles.count * MemoryLayout<Int32>.size),
            primitiveType: .triangles, primitiveCount: body.triangleCount,
            bytesPerIndex: MemoryLayout<Int32>.size)
        let geometry = SCNGeometry(sources: [points, normals], elements: [faces])
        let material = SCNMaterial()
        material.lightingModel = .blinn
        material.diffuse.contents = NSColor(calibratedRed: body.colour[0], green: body.colour[1],
                                            blue: body.colour[2], alpha: 1)
        material.specular.contents = NSColor(calibratedWhite: 0.18, alpha: 1)
        material.shininess = 0.25
        // The inside of a cup is seen through its mouth.
        material.isDoubleSided = true
        geometry.materials = [material]
        return geometry
    }

    /// The body's edges as line segments, or nil when it has none. Drawn a
    /// hair in front of the surface they lie on (`lift`, in millimetres
    /// toward the viewer), or the two fight for the same pixels.
    static func outline(_ body: PartBody, lift: Float) -> SCNGeometry? {
        var points: [Float] = []
        var pairs: [Int32] = []
        for run in body.edges {
            let first = Int32(points.count / 3)
            points.append(contentsOf: run)
            let n = Int32(run.count / 3)
            for k in 0..<(n - 1) {
                pairs.append(first + k)
                pairs.append(first + k + 1)
            }
        }
        guard !pairs.isEmpty else { return nil }
        let source = SCNGeometrySource(
            data: Data(bytes: points, count: points.count * MemoryLayout<Float>.size),
            semantic: .vertex, vectorCount: points.count / 3, usesFloatComponents: true,
            componentsPerVector: 3, bytesPerComponent: MemoryLayout<Float>.size,
            dataOffset: 0, dataStride: MemoryLayout<Float>.size * 3)
        let element = SCNGeometryElement(
            data: Data(bytes: pairs, count: pairs.count * MemoryLayout<Int32>.size),
            primitiveType: .line, primitiveCount: pairs.count / 2,
            bytesPerIndex: MemoryLayout<Int32>.size)
        let geometry = SCNGeometry(sources: [source], elements: [element])
        let material = SCNMaterial()
        material.lightingModel = .constant
        material.diffuse.contents = ink
        material.shaderModifiers = [.geometry: """
            uniform float lift;
            vec4 seen = u_modelViewTransform * _geometry.position;
            seen.z += lift;
            _geometry.position = u_inverseModelViewTransform * seen;
            """]
        material.setValue(NSNumber(value: lift), forKey: "lift")
        geometry.materials = [material]
        return geometry
    }

    /// The scene as a picture, with no window. What the tests look at.
    static func snapshot(_ bodies: [PartBody], size: CGSize) -> NSImage {
        let renderer = SCNRenderer(device: nil, options: nil)
        let drawn = scene(bodies)
        renderer.scene = drawn
        renderer.pointOfView = drawn.rootNode.childNode(withName: "camera", recursively: false)
        return renderer.snapshot(atTime: 0, with: size, antialiasingMode: .multisampling4X)
    }
}

/// An `SCNView` that turns the part with two fingers on the trackpad (a
/// precise scroll), not by click and drag; with shift held two fingers move
/// it up, down and sideways instead; a pinch zooms; twisting two fingers does
/// nothing. Inside a scrolling view it leaves the scroll wheel to it
/// (`passesScroll`); on its own a mouse wheel zooms. While `picking`, a click
/// that did not move is reported (`onClick`). Any move of the part is reported
/// (`onMove`), so a drawing made over it can be put away; while `drawing`, the
/// pointer's movement is reported (`onStrokePoint`) as a place in the view,
/// 0...1 across and 0...1 down from the top.
final class PartSceneView: SCNView {
    var onClick: ((CGPoint, Bool) -> Void)?
    var onMove: (() -> Void)?
    var onStrokePoint: ((CGPoint) -> Void)?
    var drawing = false
    var passesScroll = true
    var picking = false {
        didSet {
            if picking != oldValue { window?.invalidateCursorRects(for: self) }
        }
    }
    private var pressedAt: CGPoint?

    override func scrollWheel(with event: NSEvent) {
        if passesScroll {
            nextResponder?.scrollWheel(with: event)
            return
        }
        if event.hasPreciseScrollingDeltas {
            guard event.scrollingDeltaX != 0 || event.scrollingDeltaY != 0 else { return }
            onMove?()
            if event.modifierFlags.contains(.shift) {
                // Shift: the part slides with the fingers, across and up and down.
                pan(by: CGSize(width: event.scrollingDeltaX, height: event.scrollingDeltaY))
            } else {
                // Two fingers on the trackpad turn the part, as a drag used to.
                // The opposite sign to a drag's: the part follows the fingers
                // (measured by the user on a trackpad: the drag's signs ran backwards).
                defaultCameraController.rotateBy(x: Float(-event.scrollingDeltaX), y: Float(-event.scrollingDeltaY))
            }
            return
        }
        // A mouse wheel: up brings the part closer.
        guard let camera = pointOfView?.camera, event.scrollingDeltaY != 0 else { return }
        onMove?()
        let step = event.scrollingDeltaY / 20
        camera.orthographicScale = min(max(camera.orthographicScale * (1 - step), 0.5), 100_000)
    }

    /// Slide the part by *delta* points of the view: the camera moves the
    /// other way, by as many millimetres as a point of this view is.
    private func pan(by delta: CGSize) {
        guard let camera = pointOfView?.camera, bounds.width > 0, bounds.height > 0 else { return }
        let across = camera.projectionDirection == .vertical ? bounds.height : bounds.width
        let perPoint = Float(camera.orthographicScale * 2 / across)
        defaultCameraController.translateInCameraSpaceBy(x: -Float(delta.width) * perPoint,
                                                         y: Float(delta.height) * perPoint, z: 0)
    }

    /// Pinch to zoom, as before, and the part has moved.
    override func magnify(with event: NSEvent) {
        onMove?()
        super.magnify(with: event)
    }

    /// Twisting two fingers rolls the part in SceneKit's own camera control.
    /// Not here: a part turns the way the trackpad scrolls it, and nothing else.
    override func rotate(with event: NSEvent) {}

    override func updateTrackingAreas() {
        super.updateTrackingAreas()
        for area in trackingAreas { removeTrackingArea(area) }
        addTrackingArea(NSTrackingArea(rect: .zero, options: [.mouseMoved, .activeInKeyWindow, .inVisibleRect],
                                       owner: self, userInfo: nil))
    }

    /// Moving the pointer is drawing while shift is held (`drawing`).
    override func mouseMoved(with event: NSEvent) {
        guard drawing, bounds.width > 0, bounds.height > 0 else { return }
        let at = convert(event.locationInWindow, from: nil)
        let down = isFlipped ? at.y : bounds.height - at.y
        onStrokePoint?(CGPoint(x: min(max(at.x / bounds.width, 0), 1), y: min(max(down / bounds.height, 0), 1)))
    }

    override func mouseDown(with event: NSEvent) {
        // Not passed on: a click and drag does not turn the part.
        pressedAt = convert(event.locationInWindow, from: nil)
    }

    override func mouseDragged(with event: NSEvent) {}

    override func mouseUp(with event: NSEvent) {
        guard picking, let start = pressedAt else { return }
        pressedAt = nil
        let end = convert(event.locationInWindow, from: nil)
        // A turn of the part is a drag, not a pick.
        if hypot(end.x - start.x, end.y - start.y) <= 4 {
            onClick?(end, event.modifierFlags.contains(.command))
        }
    }

    override func resetCursorRects() {
        if picking { addCursorRect(bounds, cursor: .crosshair) }
    }

    /// The camera's scale is the SHORTER side of the view, so a tall narrow
    /// pane shows the whole part instead of cutting off its sides.
    override func layout() {
        super.layout()
        fitDirection()
    }

    func fitDirection() {
        guard let camera = pointOfView?.camera, bounds.width > 0, bounds.height > 0 else { return }
        camera.projectionDirection = bounds.width < bounds.height ? .horizontal : .vertical
    }
}

struct PartView: NSViewRepresentable {
    let path: String
    /// Clicks pick faces while true.
    var picking = false
    /// The faces to draw picked.
    var selected: [SelectedFace] = []
    /// A face was clicked; the Bool is whether shift was held. Nil for a
    /// click that hit no face.
    var onPick: ((SelectedFace?, Bool) -> Void)?
    /// Where the camera is kept between views of the same design, and which
    /// design this is. Without them every new view starts from the review
    /// pictures' direction.
    var memory: PartCameraMemory?
    var design: UUID?
    /// Bumped to put the view back where it started.
    var reset = 0
    var passesScroll = true
    /// Behind the part; the review pictures' paper unless said.
    var background: NSColor = PartMesh.paper
    /// Told which view is on screen, so the part can be frozen to draw on.
    var snapshotter: PartSnapshotter?
    /// The part was turned, moved or zoomed.
    var onMove: (() -> Void)?
    /// While true, the pointer's movement is a stroke: each place, 0...1 across
    /// and down.
    var drawing = false
    var onStrokePoint: ((CGPoint) -> Void)?

    func makeNSView(context: Context) -> PartSceneView {
        let view = PartSceneView()
        view.allowsCameraControl = true
        view.antialiasingMode = .multisampling4X
        view.backgroundColor = background
        // A clear background shows what is behind the view: the panel's glass.
        view.wantsLayer = true
        view.layer?.isOpaque = background.alphaComponent >= 1
        view.defaultCameraController.interactionMode = .orbitTurntable
        view.passesScroll = passesScroll
        view.onMove = onMove
        view.drawing = drawing
        view.onStrokePoint = onStrokePoint
        let coordinator = context.coordinator
        coordinator.background = background
        coordinator.fitMargin = passesScroll ? 1 : 1.1
        coordinator.memory = memory
        coordinator.design = design
        coordinator.reset = reset
        coordinator.attach(view)
        coordinator.show(path, in: view)
        coordinator.update(view, picking: picking, selected: selected, onPick: onPick)
        snapshotter?.view = view
        return view
    }

    func updateNSView(_ view: PartSceneView, context: Context) {
        let coordinator = context.coordinator
        view.passesScroll = passesScroll
        view.onMove = onMove
        view.drawing = drawing
        view.onStrokePoint = onStrokePoint
        if coordinator.background != background {
            coordinator.background = background
            view.backgroundColor = background
            view.scene?.background.contents = background
        }
        if coordinator.design != design {
            // Another design: keep where this one was being looked at.
            coordinator.remember(view)
            coordinator.design = design
            coordinator.forceReload()
        }
        if coordinator.reset != reset {
            coordinator.reset = reset
            coordinator.forceReload()
        }
        coordinator.show(path, in: view)
        coordinator.update(view, picking: picking, selected: selected, onPick: onPick)
    }

    static func dismantleNSView(_ view: PartSceneView, coordinator: Coordinator) {
        // Moving to another window, or the pane closing: keep the camera.
        coordinator.remember(view)
    }

    func makeCoordinator() -> Coordinator { Coordinator() }

    final class Coordinator {
        var memory: PartCameraMemory?
        var design: UUID?
        var reset = 0
        var background: NSColor = PartMesh.paper
        /// How much room is left round a freshly fitted part (1: the review
        /// pictures' framing).
        var fitMargin = 1.0
        private var shown: String?
        private var bodies: [PartBody] = []
        private var drawn: [SelectedFace] = []
        private var onPick: ((SelectedFace?, Bool) -> Void)?

        func attach(_ view: PartSceneView) {
            view.onClick = { [weak self, weak view] point, additive in
                guard let self, let view else { return }
                self.onPick?(self.face(at: point, in: view), additive)
            }
        }

        /// Keep how the part is being looked at now, for the next view of it.
        func remember(_ view: SCNView) {
            guard let memory, let design, let shown, let eye = view.pointOfView, view.scene != nil else { return }
            memory.remember(PartCameraMemory.capture(eye, mesh: shown), for: design)
        }

        func forceReload() { shown = nil }

        /// Load the file once per path. A new mesh arrives under a new
        /// path, so the same path is the same part and the user's view of
        /// it is left where they turned it. A NEW mesh of the same design is
        /// looked at from where the last one was, fitted to its own size.
        func show(_ path: String, in view: SCNView) {
            guard shown != path else { return }
            if shown != nil { remember(view) }
            shown = path
            drawn = []
            guard let loaded = PartMesh.cached(path: path) else {
                bodies = []
                view.scene = nil
                return
            }
            bodies = loaded
            let saved = design.flatMap { memory?.camera(for: $0) }
            let scene: SCNScene
            if let saved, saved.mesh != path {
                scene = PartMesh.scene(bodies, toward: saved.toward, up: saved.up)
            } else {
                scene = PartMesh.scene(bodies)
            }
            let eye = scene.rootNode.childNode(withName: "camera", recursively: false)
            if let saved, saved.mesh == path, let eye {
                eye.transform = saved.transform
                eye.camera?.orthographicScale = saved.scale
            } else if let camera = eye?.camera {
                // Room round the part: it sits in the pane, not against its edges.
                camera.orthographicScale *= fitMargin
            }
            scene.background.contents = background
            view.scene = scene
            view.pointOfView = eye
            (view as? PartSceneView)?.fitDirection()
        }

        func update(_ view: PartSceneView, picking: Bool, selected: [SelectedFace],
                    onPick: ((SelectedFace?, Bool) -> Void)?) {
            view.picking = picking
            self.onPick = onPick
            guard selected != drawn, let part = view.scene?.rootNode.childNode(withName: "part", recursively: false)
            else { return }
            drawn = selected
            PartMesh.showSelection(selected, of: bodies, on: part)
        }

        /// The face under *point*, by what the view hits nearest the viewer:
        /// the body's own surface, never its inked edges or a highlight.
        private func face(at point: CGPoint, in view: SCNView) -> SelectedFace? {
            let hits = view.hitTest(point, options: [
                .searchMode: SCNHitTestSearchMode.all.rawValue,
                .ignoreHiddenNodes: true,
            ])
            for hit in hits where hit.geometryIndex == 0 {
                if let found = PartMesh.pick(in: bodies, nodeName: hit.node.name, triangle: hit.faceIndex) {
                    return found
                }
            }
            return nil
        }
    }
}
