import AppKit
import Foundation
import SceneKit
import Testing
@testable import AthenaApp

/// Pointing at a face of the part: reading the kernel's description of each
/// face, telling which one a hit was, drawing it picked, and keeping the pick
/// only while the mesh it was made on is the one on screen.
@MainActor
struct PartPickingTests {
    // MARK: fixtures

    /// A 20 mm cube as the kernel meshes one: six faces, four vertices and two
    /// triangles each, in the order top, bottom, front (-Y), back, right, left.
    static func cube() -> PartBody {
        let h: Float = 10
        // (normal, four corners going round) for each face
        let sides: [([Float], [[Float]])] = [
            ([0, 0, 1], [[-h, -h, h], [h, -h, h], [h, h, h], [-h, h, h]]),
            ([0, 0, -1], [[-h, h, -h], [h, h, -h], [h, -h, -h], [-h, -h, -h]]),
            ([0, -1, 0], [[-h, -h, -h], [h, -h, -h], [h, -h, h], [-h, -h, h]]),
            ([0, 1, 0], [[h, h, -h], [-h, h, -h], [-h, h, h], [h, h, h]]),
            ([1, 0, 0], [[h, -h, -h], [h, h, -h], [h, h, h], [h, -h, h]]),
            ([-1, 0, 0], [[-h, h, -h], [-h, -h, -h], [-h, -h, h], [-h, h, h]]),
        ]
        var vertices: [Float] = [], normals: [Float] = [], triangles: [Int32] = []
        var faces: [PartFace] = []
        for (n, (normal, corners)) in sides.enumerated() {
            let base = Int32(n * 4)
            corners.forEach { vertices += $0; normals += normal }
            triangles += [base, base + 1, base + 2, base, base + 2, base + 3]
            faces.append(PartFace(kind: "plane", areaMM2: 400,
                                  centroid: normal.map { Double($0 * h) }, box: [],
                                  normal: normal.map(Double.init),
                                  firstTriangle: n * 2, triangleCount: 2))
        }
        return PartBody(name: "Cube", vertices: vertices, normals: normals, triangles: triangles,
                        edges: [], colour: [0.7, 0.7, 0.8], faces: faces)
    }

    static let top = 0, bottom = 1, front = 2

    /// A kernel mesh body as JSON, for the decoder.
    static func rawBody(faces: [[String: Any]]) throws -> [String: Any] {
        let body: [String: Any] = [
            "name": "Plate",
            "vertices": [Double]([0, 0, 3, 80, 0, 3, 80, 40, 3, 0, 40, 3, 80, 0, 0, 80, 40, 0, 80, 40, 3, 80, 0, 3]),
            "normals": [Double]([0, 0, 1, 0, 0, 1, 0, 0, 1, 0, 0, 1, 1, 0, 0, 1, 0, 0, 1, 0, 0, 1, 0, 0]),
            "triangles": [0, 1, 2, 0, 2, 3, 4, 5, 6, 4, 6, 7],
            "faces": faces,
        ]
        let data = try JSONSerialization.data(withJSONObject: body)
        return try #require(JSONSerialization.jsonObject(with: data) as? [String: Any])
    }

    // MARK: reading the kernel's description

    @Test func theKernelsFaceListIsReadWithItsTriangleRuns() throws {
        let raw = try Self.rawBody(faces: [
            ["kind": "plane", "area_mm2": 3200.0, "centroid_mm": [40.0, 20.0, 3.0],
             "bbox_mm": [0.0, 0.0, 3.0, 80.0, 40.0, 3.0], "normal": [0.0, 0.0, 1.0],
             "first_triangle": 0, "triangle_count": 2],
            ["kind": "cylinder", "area_mm2": 75.4, "centroid_mm": [-25.0, 0.0, 1.5],
             "axis": [0.0, 0.0, 1.0], "radius_mm": 4.0, "concave": true,
             "first_triangle": 2, "triangle_count": 2],
            ["kind": "plane", "first_triangle": 0, "triangle_count": 0],      // not meshed
            ["kind": "plane", "first_triangle": 3, "triangle_count": 9],      // past the end
        ])
        let body = try #require(PartMesh.body(raw))
        #expect(body.faces.count == 4, "every face keeps its place in the list")
        #expect(body.faces[0].kind == "plane" && body.faces[0].normal == [0, 0, 1])
        #expect(body.faces[0].areaMM2 == 3200 && body.faces[0].box.count == 6)
        #expect(body.faces[1].concave == true && body.faces[1].radiusMM == 4.0)
        #expect(body.faces[1].normal == nil, "a curved face has no normal to read")
        #expect(body.faces[2].triangleCount == 0, "a face the kernel could not mesh")
        #expect(body.faces[3].triangleCount == 0,
                "a run past the body's last triangle is not trusted, and cannot be hit")
        #expect(body.face(ofTriangle: 0) == 0 && body.face(ofTriangle: 1) == 0)
        #expect(body.face(ofTriangle: 2) == 1 && body.face(ofTriangle: 3) == 1)
        #expect(body.face(ofTriangle: 4) == nil, "no face owns it")
    }

    @Test func aMeshFromBeforeFacesWasListedHasNoneToPick() throws {
        let bodies = try PartTests.bodies()
        #expect(bodies.allSatisfy { $0.faces.isEmpty })
        #expect(!PartMesh.hasFaces(path: try PartTests.fixture()))
    }

    // MARK: which face a hit was

    @Test func aHitOnABodyNamesItsFace() {
        let cube = Self.cube()
        let picked = PartMesh.pick(in: [cube], nodeName: "Cube", triangle: 5)
        #expect(picked?.index == 2 && picked?.body == "Cube")
        #expect(picked?.face.normal == [0, -1, 0], "triangle 5 is the front's second")
    }

    @Test func aHitOnAnythingButABodysSurfaceIsNotAFace() {
        let cube = Self.cube()
        #expect(PartMesh.pick(in: [cube], nodeName: "Cube edges", triangle: 0) == nil)
        #expect(PartMesh.pick(in: [cube], nodeName: PartMesh.selectionNodeName, triangle: 0) == nil,
                "a picked face's highlight is not a body to pick")
        #expect(PartMesh.pick(in: [cube], nodeName: nil, triangle: 0) == nil)
        #expect(PartMesh.pick(in: [cube], nodeName: "Cube", triangle: 99) == nil)
    }

    // MARK: saying it

    @Test func aFaceIsSaidInWordsThatTellItApartFromItsTwin() {
        let one = PartFace(kind: "cylinder", centroid: [-25, 0, 1.5], radiusMM: 4, concave: true)
        let two = PartFace(kind: "cylinder", centroid: [25, 0, 1.5], radiusMM: 4, concave: true)
        #expect(one.label == "Hole Ø8 mm at (−25, 0, 1.5)")
        #expect(two.label == "Hole Ø8 mm at (25, 0, 1.5)")
        #expect(one.label != two.label, "identical holes differ by where they are")
        #expect(PartFace(kind: "plane", centroid: [0, 0, 3], normal: [0, 0, 1]).label
                == "Flat face facing the top at (0, 0, 3)")
        #expect(PartFace(kind: "plane", normal: [0, -1, 0]).what == "Flat face facing the front")
        #expect(PartFace(kind: "plane", normal: [0.7, 0, 0.7]).what == "Flat face facing an angle")
        #expect(PartFace(kind: "cylinder", radiusMM: 5, concave: false).what == "Round face Ø10 mm")
        #expect(PartFace(kind: "weird").what == "Face")
        #expect(PartFace.number(-0.0) == "0" && PartFace.number(0.04) == "0")
        #expect(PartFace.number(-12.25) == "−12.3" || PartFace.number(-12.25) == "−12.2")
    }

    // MARK: drawing it picked

    @Test func aPickedFaceIsASurfaceOfExactlyItsTriangles() throws {
        let cube = Self.cube()
        let geometry = try #require(PartMesh.highlight(cube, face: Self.top, lift: 0.5))
        let element = try #require(geometry.elements.first)
        #expect(element.primitiveCount == 2, "the top's two triangles, not the cube's twelve")
        let positions = try #require(geometry.sources(for: .vertex).first)
        #expect(positions.vectorCount == 4, "its four corners, shared")
        let data = positions.data
        let zs = (0..<4).map { i -> Float in
            data.withUnsafeBytes { $0.load(fromByteOffset: (i * 3 + 2) * 4, as: Float.self) }
        }
        #expect(zs.allSatisfy { abs($0 - 10.5) < 1e-4 },
                "lifted half a millimetre off the top along its normal, so it does not fight the surface")
        #expect(PartMesh.highlight(PartBody(name: "x", vertices: [], normals: [], triangles: [],
                                            edges: [], colour: [], faces: [PartFace(kind: "plane")]),
                                   face: 0, lift: 0) == nil, "a face with no triangles draws nothing")
        #expect(PartMesh.highlight(cube, face: 99, lift: 0) == nil)
    }

    @Test func theSelectionIsDrawnInPlaceAndReplacedNotStacked() throws {
        let cube = Self.cube()
        let part = SCNNode()
        func holders() -> [SCNNode] { part.childNodes.filter { $0.name == PartMesh.selectionNodeName } }
        let two = [SelectedFace(body: "Cube", index: Self.top, face: cube.faces[Self.top]),
                   SelectedFace(body: "Cube", index: Self.front, face: cube.faces[Self.front])]
        PartMesh.showSelection(two, of: [cube], on: part)
        #expect(holders().count == 1 && holders()[0].childNodes.count == 2)
        PartMesh.showSelection(Array(two.prefix(1)), of: [cube], on: part)
        #expect(holders().count == 1 && holders()[0].childNodes.count == 1, "replaced, not added to")
        PartMesh.showSelection([], of: [cube], on: part)
        #expect(holders().isEmpty, "none picked, nothing drawn")
        PartMesh.showSelection([SelectedFace(body: "Gone", index: 0, face: cube.faces[0])],
                               of: [cube], on: part)
        #expect(holders().first?.childNodes.isEmpty ?? true, "a face of a body that is not there draws nothing")
    }

    // MARK: the real scene

    @Test func aClickOnTheSceneHitsTheFaceUnderIt() throws {
        let cube = Self.cube()
        let size = CGSize(width: 400, height: 400)
        let renderer = SCNRenderer(device: nil, options: nil)
        let scene = PartMesh.scene([cube])
        renderer.scene = scene
        renderer.pointOfView = scene.rootNode.childNode(withName: "camera", recursively: false)
        _ = renderer.snapshot(atTime: 0, with: size, antialiasingMode: .none)
        func face(at point: CGPoint) -> [Double]? {
            let hits = renderer.hitTest(point, options: [.searchMode: SCNHitTestSearchMode.all.rawValue])
            for hit in hits where hit.geometryIndex == 0 {
                if let found = PartMesh.pick(in: [cube], nodeName: hit.node.name, triangle: hit.faceIndex) {
                    return found.face.normal
                }
            }
            return nil
        }
        // The camera looks from (+x, -y, +z): the top, the front (-Y) and the
        // right (+X) are the three faces in view. View points are bottom-left origin.
        #expect(face(at: CGPoint(x: 200, y: 290)) == [0, 0, 1], "above the middle is the top")
        #expect(face(at: CGPoint(x: 140, y: 150)) == [0, -1, 0], "lower left is the front")
        #expect(face(at: CGPoint(x: 260, y: 150)) == [1, 0, 0], "lower right is the right-hand side")
        #expect(face(at: CGPoint(x: 5, y: 5)) == nil, "empty paper is no face")
    }

    // MARK: the selection, in the app

    static func face(_ index: Int) -> SelectedFace {
        let cube = cube()
        return SelectedFace(body: "Cube", index: index, face: cube.faces[index])
    }

    @Test func aClickPicksOneFaceAndShiftAddsAndTakesAway() {
        let model = AppModel(live: false)
        let (top, front) = (Self.face(0), Self.face(2))
        model.pickFace(top, inMesh: "a.json", additive: false)
        #expect(model.selectedFaces(inMesh: "a.json") == [top])
        model.pickFace(front, inMesh: "a.json", additive: false)
        #expect(model.selectedFaces(inMesh: "a.json") == [front], "a plain click replaces")
        model.pickFace(top, inMesh: "a.json", additive: true)
        #expect(model.selectedFaces(inMesh: "a.json") == [front, top], "shift adds")
        model.pickFace(front, inMesh: "a.json", additive: true)
        #expect(model.selectedFaces(inMesh: "a.json") == [top], "shift on a picked face takes it off")
        model.pickFace(nil, inMesh: "a.json", additive: true)
        #expect(model.selectedFaces(inMesh: "a.json") == [top], "shift-click on nothing keeps it")
        model.pickFace(top, inMesh: "a.json", additive: false)
        #expect(model.faceSelection == nil, "a plain click on the only picked face lets it go")
        model.pickFace(top, inMesh: "a.json", additive: false)
        model.pickFace(nil, inMesh: "a.json", additive: false)
        #expect(model.faceSelection == nil, "a click on nothing clears")
    }

    @Test func aSelectionBelongsToTheMeshItWasMadeOn() {
        let model = AppModel(live: false)
        model.pickFace(Self.face(0), inMesh: "a.json", additive: false)
        #expect(model.selectedFaces(inMesh: "b.json").isEmpty, "another mesh's card shows none")
        model.pickFace(Self.face(1), inMesh: "b.json", additive: true)
        #expect(model.selectedFaces(inMesh: "b.json") == [Self.face(1)],
                "picking on a new mesh does not carry the old mesh's faces along")
    }

    @Test func aNewMeshDropsTheSelectionAndAMissingOneDoesNot() throws {
        let model = PartTests.running()
        let fixture = try PartTests.fixture()
        model.apply(["kind": "mesh", "session": PartTests.session.uuidString, "path": fixture,
                     "bodies": 2, "version": 1])
        let mesh = try #require(model.designs.first?.items.last?.mesh)
        model.pickFace(Self.face(0), inMesh: mesh, additive: false)
        #expect(!model.selectedFaces(inMesh: mesh).isEmpty)

        model.apply(["kind": "mesh", "session": PartTests.session.uuidString,
                     "path": "/nowhere/latest_mesh.json", "bodies": 1, "version": 2])
        #expect(!model.selectedFaces(inMesh: mesh).isEmpty,
                "a mesh that could not be copied is not a new mesh")

        model.apply(["kind": "mesh", "session": PartTests.session.uuidString, "path": fixture,
                     "bodies": 2, "version": 3])
        #expect(model.faceSelection == nil, "the part changed, and its faces were renumbered")
    }

    @Test func sendingAMessageStopsThePicking() {
        let model = AppModel(live: false)
        let design = Design(name: "Bracket")
        model.designs = [design]
        model.selection = design.id
        model.pickingFaces = true
        model.send("make the holes bigger", demo: true)
        #expect(!model.pickingFaces)
    }
}
