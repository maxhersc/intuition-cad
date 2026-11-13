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
    /// What the kernel says of each of `edges`, in the same order: its kind,
    /// length and ends. Empty from a kernel that does not say, and then no
    /// edge can be clicked.
    var edgeInfo: [PartEdge] = []

    var triangleCount: Int { triangles.count / 3 }
}

/// One edge of a body, as the kernel measures it from the edge's own curve
/// (not the polyline drawn for it). Millimetres, kernel axes (Z up).
struct PartEdge: Equatable, Hashable {
    /// line, circle, arc or other.
    var kind: String
    var lengthMM: Double = 0
    var start: [Double] = []
    var end: [Double] = []
    /// A circle's or an arc's centre, radius and axis.
    var centre: [Double]?
    var radiusMM: Double?
    var axis: [Double]?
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
        // The edge descriptors are parallel to the polylines, so a polyline
        // dropped as malformed takes its descriptor with it; a file whose two
        // lists disagree in length says nothing about which is which, so
        // none of its edges can be picked.
        let runs = (raw["edges"] as? [[NSNumber]] ?? []).map { $0.map(\.floatValue) }
        let described = (raw["edge_info"] as? [[String: Any]] ?? [])
        let aligned = described.count == runs.count
        var edges: [[Float]] = []
        var edgeInfo: [PartEdge] = []
        for (n, run) in runs.enumerated() where run.count >= 6 && run.count % 3 == 0 {
            edges.append(run)
            if aligned { edgeInfo.append(edge(described[n])) }
        }
        let listed = (raw["colour"] as? [NSNumber] ?? []).map { CGFloat($0.doubleValue) / 255 }
        var body = PartBody(name: raw["name"] as? String ?? "", vertices: vertices, normals: normals,
                            triangles: triangles, edges: edges,
                            colour: listed.count == 3 ? listed : plain)
        body.edgeInfo = edgeInfo
        return body
    }

    /// One edge descriptor.
    static func edge(_ raw: [String: Any]) -> PartEdge {
        func numbers(_ value: Any?) -> [Double]? {
            (value as? [NSNumber])?.map(\.doubleValue)
        }
        var edge = PartEdge(kind: raw["kind"] as? String ?? "other")
        edge.lengthMM = (raw["length_mm"] as? NSNumber)?.doubleValue ?? 0
        edge.start = numbers(raw["start_mm"]) ?? []
        edge.end = numbers(raw["end_mm"]) ?? []
        edge.centre = numbers(raw["centre_mm"])
        edge.radiusMM = (raw["radius_mm"] as? NSNumber)?.doubleValue
        edge.axis = numbers(raw["axis"])
        return edge
    }

    /// The meshes already read, most recent last, so a mesh is not read again
    /// every time it is drawn.
    private static var recent: [(path: String, bodies: [PartBody]?)] = []

    static func cached(path: String) -> [PartBody]? {
        if let hit = recent.first(where: { $0.path == path }) { return hit.bodies }
        let bodies = load(path: path)
        recent.append((path, bodies))
        if recent.count > 4 { recent.removeFirst() }
        return bodies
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
/// (`passesScroll`); on its own a mouse wheel zooms. A click that did not move
/// is reported (`onClick`). Any move of the part is reported
/// (`onMove`), so a drawing made over it can be put away; while `drawing`, the
/// pointer's movement is reported (`onStrokePoint`) as a place in the view,
/// 0...1 across and 0...1 down from the top.
final class PartSceneView: SCNView, SCNSceneRendererDelegate {
    var onClick: ((CGPoint) -> Void)?
    /// A double click, where it landed (the All Parts page opens a design).
    var onDoubleClick: ((CGPoint) -> Void)?
    var onMove: (() -> Void)?
    var onStrokePoint: ((CGPoint) -> Void)?
    var drawing = false
    var passesScroll = true
    private var pressedAt: CGPoint?
    /// The bodies drawn now, by name: what a right-click can be on.
    var bodyNames: Set<String> = []
    /// What a right-click offers, given the body under the pointer (nil: none)
    /// and how many bodies the part has. Nil: the view has no menu of its own.
    var contextMenuItems: ((String?, Int) -> [PartMenuItem])?

    /// The body under *point*, nearest first; nil over nothing (or an edge alone).
    func bodyName(at point: CGPoint) -> String? {
        let hits = hitTest(point, options: [.searchMode: SCNHitTestSearchMode.all.rawValue,
                                            .ignoreHiddenNodes: true])
        return hits.lazy.compactMap { hit -> String? in
            guard let name = hit.node.name, self.bodyNames.contains(name) else { return nil }
            return name
        }.first
    }

    override func menu(for event: NSEvent) -> NSMenu? {
        guard let contextMenuItems else { return super.menu(for: event) }
        let body = bodyName(at: convert(event.locationInWindow, from: nil))
        let items = contextMenuItems(body, bodyNames.count)
        guard !items.isEmpty else { return nil }
        let menu = NSMenu()
        menu.autoenablesItems = false
        for item in items { menu.addItem(item.menuItem()) }
        return menu
    }

    // MARK: labels over picked edges

    /// A small label for each picked edge ("Edge 25 mm"), at the middle of the
    /// edge, kept there as the part turns, slides or zooms.
    private var labels: [(field: NSTextField, at: SCNVector3)] = []

    func setEdgeLabels(_ items: [(String, SCNVector3)]) {
        for old in labels { old.field.removeFromSuperview() }
        labels = items.map { text, at in
            let field = NSTextField(labelWithString: text)
            field.font = .systemFont(ofSize: 11, weight: .semibold)
            field.textColor = .white
            field.alignment = .center
            field.wantsLayer = true
            field.layer?.backgroundColor = PartMesh.accent.cgColor
            field.layer?.cornerRadius = 6
            field.sizeToFit()
            field.frame.size = NSSize(width: field.frame.width + 12, height: field.frame.height + 2)
            addSubview(field)
            return (field, at)
        }
        placeLabels()
        // The camera moves between renders; follow it.
        delegate = labels.isEmpty ? nil : self
    }

    /// Put each label above its edge's middle, kept inside the view.
    func placeLabels() {
        guard let part = scene?.rootNode.childNode(withName: "part", recursively: false) else { return }
        for (field, at) in labels {
            let p = projectPoint(part.convertPosition(at, to: nil))
            let size = field.frame.size
            let x = min(max(p.x - size.width / 2, 4), max(bounds.width - size.width - 4, 4))
            let y = min(max(p.y + 8, 4), max(bounds.height - size.height - 4, 4))
            field.setFrameOrigin(NSPoint(x: x, y: y))
        }
    }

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
        guard let start = pressedAt else { return }
        pressedAt = nil
        let end = convert(event.locationInWindow, from: nil)
        // A turn of the part is a drag, not a pick.
        if hypot(end.x - start.x, end.y - start.y) <= 4 {
            if event.clickCount >= 2, let onDoubleClick {
                onDoubleClick(end)
            } else {
                onClick?(end)
            }
        }
    }

    func renderer(_ renderer: SCNSceneRenderer, didRenderScene scene: SCNScene, atTime time: TimeInterval) {
        DispatchQueue.main.async { [weak self] in self?.placeLabels() }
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

/// One line of the part's right-click menu.
struct PartMenuItem {
    var title: String
    var enabled = true
    var action: () -> Void

    /// A separator: a line between groups.
    static var separator: PartMenuItem { PartMenuItem(title: "", action: {}) }

    func menuItem() -> NSMenuItem {
        if title.isEmpty { return .separator() }
        let target = MenuAction(action)
        let item = NSMenuItem(title: title, action: #selector(MenuAction.fire), keyEquivalent: "")
        item.target = target
        item.representedObject = target
        item.isEnabled = enabled
        return item
    }
}

/// What a menu item built from a `PartMenuItem` calls. Kept alive by the
/// item (`representedObject`), since a target is held weakly.
final class MenuAction: NSObject {
    private let handler: () -> Void

    init(_ handler: @escaping () -> Void) {
        self.handler = handler
        super.init()
    }

    @objc func fire() { handler() }
}

struct PartView: NSViewRepresentable {
    let path: String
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
    /// What a right-click on the part offers (`PartSceneView.contextMenuItems`).
    var contextMenuItems: ((String?, Int) -> [PartMenuItem])?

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
        view.contextMenuItems = contextMenuItems
        let coordinator = context.coordinator
        coordinator.background = background
        coordinator.fitMargin = passesScroll ? 1 : 1.1
        coordinator.memory = memory
        coordinator.design = design
        coordinator.reset = reset
        coordinator.attach(view)
        coordinator.show(path, in: view)
                snapshotter?.view = view
        return view
    }

    func updateNSView(_ view: PartSceneView, context: Context) {
        let coordinator = context.coordinator
        view.passesScroll = passesScroll
        view.onMove = onMove
        view.drawing = drawing
        view.onStrokePoint = onStrokePoint
        view.contextMenuItems = contextMenuItems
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
        /// The edge showing its size, if one is: which body and which of its
        /// edges. Not kept past the mesh it was clicked on.
        private var clicked: (body: String, index: Int)?

        func attach(_ view: PartSceneView) {
            view.onClick = { [weak self, weak view] point in
                guard let self, let view else { return }
                self.click(at: point, in: view)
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
            clicked = nil
            (view as? PartSceneView)?.setEdgeLabels([])
            guard let loaded = PartMesh.cached(path: path) else {
                bodies = []
                (view as? PartSceneView)?.bodyNames = []
                view.scene = nil
                return
            }
            bodies = loaded
            (view as? PartSceneView)?.bodyNames = Set(loaded.map(\.name))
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

        /// A click: the edge near it shows its size, drawn in blue with a
        /// label; a click on nothing lets it go.
        private func click(at point: CGPoint, in view: PartSceneView) {
            guard let part = view.scene?.rootNode.childNode(withName: "part", recursively: false) else { return }
            let found = edge(at: point, in: view)
            clicked = found.map { ($0.body, $0.index) }
            PartMesh.showEdge(body: found?.body, index: found?.index ?? 0, of: bodies, on: part)
            guard let found, let body = bodies.first(where: { $0.name == found.body }) else {
                view.setEdgeLabels([])
                return
            }
            let run = body.edges[found.index]
            let mid = (run.count / 3) / 2 * 3
            view.setEdgeLabels([(found.info.label,
                                 SCNVector3(CGFloat(run[mid]), CGFloat(run[mid + 1]), CGFloat(run[mid + 2])))])
        }

        /// The edge the click meant: the nearest drawn edge within
        /// `PartMesh.edgeReach` points of it that is not behind the part.
        /// Found on screen, because that is where the user pointed; an edge
        /// whose nearest point lies deeper than the surface the view hits
        /// there is on the far side and is skipped.
        private func edge(at point: CGPoint, in view: SCNView) -> (body: String, index: Int, info: PartEdge)? {
            guard let part = view.scene?.rootNode.childNode(withName: "part", recursively: false)
            else { return nil }
            var tolerance: Float = 0.01
            if let camera = view.pointOfView?.camera {
                let span = Float(camera.zFar - camera.zNear)
                let (low, high) = PartMesh.bounds(bodies)
                tolerance = span > 0 ? max(simd_length(high - low) * 0.02, 0.3) / span : tolerance
            }
            // The nearest surface under the click, as a depth in the view's own units.
            let surface = view.hitTest(point, options: [
                .searchMode: SCNHitTestSearchMode.all.rawValue,
                .ignoreHiddenNodes: true,
            ]).first { hit in
                hit.geometryIndex == 0 && bodies.contains { $0.name == hit.node.name }
            }.map { Float(view.projectPoint($0.worldCoordinates).z) }

            var best: ((body: String, index: Int, info: PartEdge), CGFloat)?
            for body in bodies where body.edgeInfo.count == body.edges.count {
                let projected: [[SCNVector3]] = body.edges.map { run in
                    stride(from: 0, to: run.count, by: 3).map { i in
                        view.projectPoint(part.convertPosition(
                            SCNVector3(CGFloat(run[i]), CGFloat(run[i + 1]), CGFloat(run[i + 2])), to: nil))
                    }
                }
                let flat = projected.map { $0.map { CGPoint(x: $0.x, y: $0.y) } }
                for found in PartMesh.edgeCandidates(runs: flat, near: point) {
                    let run = projected[found.index]
                    let depth = Float(run[found.segment].z
                                      + (run[found.segment + 1].z - run[found.segment].z) * found.along)
                    if let surface, depth > surface + tolerance { continue }
                    if best == nil || found.distance < best!.1 {
                        best = ((body.name, found.index, body.edgeInfo[found.index]), found.distance)
                    }
                    break
                }
            }
            return best?.0
        }
    }
}
