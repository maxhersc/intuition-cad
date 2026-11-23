import AppKit
import Foundation
import SceneKit
import Testing
@testable import AthenaApp

/// The part as the app draws it on Intuition CAD's own CAD. `part-mesh.json` is a
/// real mesh from the kernel (a mug with a handle, standing on a coaster),
/// so what is loaded, built and drawn here is what a run sends.
@MainActor
struct PartTests {
    static let session = UUID(uuidString: "22222222-2222-2222-2222-222222222222")!

    static func fixture() throws -> String {
        try #require(Bundle.module.url(forResource: "part-mesh", withExtension: "json")).path
    }

    static func bodies() throws -> [PartBody] {
        try #require(PartMesh.load(path: try fixture()))
    }

    // MARK: Reading the mesh

    /// The kernel now lists each body's faces (descriptors and the triangles
    /// that are each one's) for face selection. A mesh that carries them must
    /// still draw exactly as one that does not.
    @Test func aMeshThatListsItsFacesStillLoadsAndDrawsTheSame() throws {
        let plain = try Self.bodies()
        var root = try #require(JSONSerialization.jsonObject(
            with: Data(contentsOf: URL(fileURLWithPath: try Self.fixture()))) as? [String: Any])
        var listed = try #require(root["bodies"] as? [[String: Any]])
        listed[0]["faces"] = [["kind": "plane", "normal": [0.0, 0.0, 1.0], "area_mm2": 12.5,
                               "centroid_mm": [0.0, 0.0, 3.0], "first_triangle": 0,
                               "triangle_count": 2],
                              ["kind": "cylinder", "concave": true, "radius_mm": 4.0,
                               "first_triangle": 2, "triangle_count": 116]]
        root["bodies"] = listed
        let url = FileManager.default.temporaryDirectory
            .appendingPathComponent("with-faces-\(UUID().uuidString).json")
        try JSONSerialization.data(withJSONObject: root).write(to: url)
        let withFaces = try #require(PartMesh.load(path: url.path))
        #expect(withFaces.map(\.name) == plain.map(\.name))
        #expect(withFaces.map(\.triangleCount) == plain.map(\.triangleCount))
        #expect(withFaces[0].vertices == plain[0].vertices)
    }

    @Test func aRealMeshFromTheKernelLoads() throws {
        let bodies = try Self.bodies()
        #expect(bodies.map(\.name) == ["Mug", "Coaster"])
        #expect(bodies[0].triangleCount == 9510)
        #expect(bodies[0].normals.count == bodies[0].vertices.count)
        #expect(bodies[0].edges.count == 19)
        let warm: [CGFloat] = [204.0 / 255, 190.0 / 255, 168.0 / 255]
        #expect(bodies[1].colour == warm, "each body carries the colour the kernel drew it in")
    }

    @Test func theMeshIsInMillimetresWithZUp() throws {
        let (low, high) = PartMesh.bounds(try Self.bodies())
        let bottom = Double(low.z), top = Double(high.z)
        let left = Double(low.x), right = Double(high.x)
        #expect(abs(bottom + 4) < 0.01, "the coaster's underside")
        #expect(abs(top - 95) < 0.01, "the mug's rim")
        #expect(abs(left + 55) < 0.01, "the coaster is 110 wide")
        #expect(right > 70, "the handle reaches past the coaster")
    }

    @Test func aBodyThatCannotBeDrawnRightIsDropped() {
        let good: [String: Any] = ["name": "T", "vertices": [0, 0, 0, 1, 0, 0, 0, 1, 0],
                                   "normals": [0, 0, 1, 0, 0, 1, 0, 0, 1], "triangles": [0, 1, 2]]
        #expect(PartMesh.body(good)?.triangleCount == 1)
        #expect(PartMesh.body(good)?.colour == PartMesh.plain, "no colour in the file: the plain tint")

        var pastTheEnd = good
        pastTheEnd["triangles"] = [0, 1, 3]
        #expect(PartMesh.body(pastTheEnd) == nil, "an index past the last vertex")
        var negative = good
        negative["triangles"] = [0, 1, -1]
        #expect(PartMesh.body(negative) == nil)
        var fewNormals = good
        fewNormals["normals"] = [0, 0, 1]
        #expect(PartMesh.body(fewNormals) == nil, "a normal for every vertex, or none of it is lit right")
        var ragged = good
        ragged["triangles"] = [0, 1]
        #expect(PartMesh.body(ragged) == nil)
        var empty = good
        empty["triangles"] = [Int]()
        #expect(PartMesh.body(empty) == nil)
    }

    @Test func aFileWithNothingDrawableIsNoPart() throws {
        let folder = FileManager.default.temporaryDirectory
        let none = folder.appendingPathComponent("athena-empty-\(UUID().uuidString).json")
        try Data(#"{"bodies": []}"#.utf8).write(to: none)
        #expect(PartMesh.load(path: none.path) == nil)
        let junk = folder.appendingPathComponent("athena-junk-\(UUID().uuidString).json")
        try Data("half a fi".utf8).write(to: junk)
        #expect(PartMesh.load(path: junk.path) == nil)
        #expect(PartMesh.load(path: "/nowhere/at/all.json") == nil)
    }

    // MARK: The scene

    @Test func theSceneHasANodePerBodyItsEdgesAndACamera() throws {
        let scene = PartMesh.scene(try Self.bodies())
        let part = try #require(scene.rootNode.childNode(withName: "part", recursively: false))
        #expect(part.childNodes.map(\.name) == ["Mug", "Coaster"])
        let tilt = Double(part.eulerAngles.x)
        #expect(abs(tilt + Double.pi / 2) < 1e-6, "the kernel's Z stood up as SceneKit's Y")
        for node in part.childNodes {
            #expect(node.geometry?.elements.first?.primitiveType == .triangles)
            let edges = try #require(node.childNodes.first)
            #expect(edges.geometry?.elements.first?.primitiveType == .line)
        }
        let eye = try #require(scene.rootNode.childNode(withName: "camera", recursively: false))
        #expect(eye.camera?.usesOrthographicProjection == true)
        // From the direction the review pictures are drawn: +x, -y, +z of
        // the part, which stood upright is +x, +y, +z of the scene.
        let at = eye.position
        #expect(at.x > 0)
        #expect(at.y > 0)
        #expect(at.z > 0)
    }

    // MARK: The picture

    /// Counts of what the picture shows, by colour.
    struct Seen {
        var mug = 0, coaster = 0, ink = 0, paper = 0
        var mugRows = 0, coasterRows = 0
        var meanMugRow: Double { mug == 0 ? 0 : Double(mugRows) / Double(mug) }
        var meanCoasterRow: Double { coaster == 0 ? 0 : Double(coasterRows) / Double(coaster) }
    }

    static func look(at image: NSImage) throws -> (Seen, NSBitmapImageRep) {
        let tiff = try #require(image.tiffRepresentation)
        let bitmap = try #require(NSBitmapImageRep(data: tiff))
        var seen = Seen()
        for y in 0..<bitmap.pixelsHigh {
            for x in 0..<bitmap.pixelsWide {
                guard let c = bitmap.colorAt(x: x, y: y)?.usingColorSpace(.deviceRGB) else { continue }
                let (r, g, b) = (c.redComponent, c.greenComponent, c.blueComponent)
                if r > 0.93 && g > 0.93 && b > 0.93 {
                    seen.paper += 1
                } else if r < 0.35 && g < 0.35 && b < 0.4 {
                    seen.ink += 1
                } else if b > r + 0.03 {
                    seen.mug += 1          // the blue-grey first tint
                    seen.mugRows += y
                } else if r > b + 0.03 {
                    seen.coaster += 1      // the warm second tint
                    seen.coasterRows += y
                }
            }
        }
        return (seen, bitmap)
    }

    @Test func thePartIsActuallyDrawn() throws {
        let image = PartMesh.snapshot(try Self.bodies(), size: CGSize(width: 420, height: 300))
        let (seen, bitmap) = try Self.look(at: image)
        let total = bitmap.pixelsWide * bitmap.pixelsHigh
        // Kept where it can be looked at: a count of pixels says a part was
        // drawn, and only a person can say it was drawn well.
        if let png = bitmap.representation(using: .png, properties: [:]) {
            try? png.write(to: FileManager.default.temporaryDirectory
                .appendingPathComponent("athena-part-view.png"))
        }
        #expect(seen.mug > total / 20, "the mug fills a real part of the view")
        #expect(seen.coaster > total / 40, "and so does the coaster under it")
        #expect(seen.paper > total / 5, "with the background round them")
        #expect(seen.ink > 150, "and its edges are inked over the surfaces")
        let accounted = seen.mug + seen.coaster + seen.ink + seen.paper
        #expect(accounted > total * 9 / 10,
                "nearly every pixel is one of the four things that should be there")
    }

    @Test func theMugStandsOnTheCoasterNotUnderIt() throws {
        let image = PartMesh.snapshot(try Self.bodies(), size: CGSize(width: 420, height: 300))
        let (seen, _) = try Self.look(at: image)
        // Row 0 is the top of the picture. Z is up, so the mug is drawn
        // above the coaster it stands on.
        #expect(seen.meanMugRow < seen.meanCoasterRow)
    }

    // MARK: The reducer

    static func running() -> AppModel {
        let model = AppModel(live: false)
        var design = Design(id: session, name: "Mug")
        design.items = [Item(kind: .user, text: "Design a mug")]
        design.status = .running
        model.designs = [design]
        model.selection = session
        model.busySession = session
        model.apply(["kind": "pipeline_start", "session": session.uuidString])
        return model
    }

    @Test func readySaysWhichCADIsInUse() {
        let model = AppModel(live: false)
        #expect(model.cad.isKernel, "Intuition CAD's own CAD, the only one, before the bridge says anything")
        model.apply(["kind": "ready", "key_ok": true,
                     "cad": ["backend": "kernel", "kernel_found": true, "hint": ""]])
        #expect(model.cad.isKernel)
        #expect(model.cad.kernelFound)
        model.apply(["kind": "ready", "key_ok": true,
                     "cad": ["backend": "kernel", "kernel_found": false, "hint": "Set AI_CAD_KERNEL"]])
        #expect(model.cad.kernelFound == false)
        #expect(model.cad.hint == "Set AI_CAD_KERNEL")
    }

    @Test func aMeshBecomesThePartOnTheRunsRenderItem() throws {
        let model = Self.running()
        let fixture = try Self.fixture()
        model.apply(["kind": "mesh", "session": Self.session.uuidString, "path": fixture,
                     "bodies": 2, "version": 1])
        var design = try #require(model.designs.first)
        let item = try #require(design.items.last)
        #expect(item.kind == .render)
        let first = try #require(item.mesh)
        #expect(first != fixture, "the app keeps its OWN copy: the bridge overwrites its file")
        #expect(first.hasPrefix(model.rendersFolder.path))
        #expect(PartMesh.load(path: first)?.count == 2)
        #expect(design.currentRun?.renderItem == item.id)

        model.apply(["kind": "mesh", "session": Self.session.uuidString, "path": fixture,
                     "bodies": 2, "version": 2])
        design = try #require(model.designs.first)
        #expect(design.items.filter { $0.kind == .render }.count == 1, "one part per run, updated in place")
        let second = try #require(design.items.last?.mesh)
        #expect(second != first, "a new path, which is what tells the view to draw again")
        #expect(FileManager.default.fileExists(atPath: second))
        #expect(!FileManager.default.fileExists(atPath: first), "the older copy is removed")
    }

    @Test func anEmptyMeshLeavesTheLastPartOnScreen() throws {
        let model = Self.running()
        let fixture = try Self.fixture()
        model.apply(["kind": "mesh", "session": Self.session.uuidString, "path": fixture,
                     "bodies": 2, "version": 1])
        let kept = try #require(model.designs.first?.items.last?.mesh)
        model.apply(["kind": "mesh", "session": Self.session.uuidString, "path": fixture,
                     "bodies": 0, "version": 2])
        #expect(model.designs.first?.items.last?.mesh == kept)
    }

    @Test func aMeshWhoseFileIsGoneChangesNothing() throws {
        let model = Self.running()
        model.apply(["kind": "mesh", "session": Self.session.uuidString,
                     "path": "/nowhere/latest_mesh.json", "bodies": 1, "version": 1])
        #expect(model.designs.first?.items.contains { $0.kind == .render } == false)
    }

    @Test func aDesignSavedBeforeTheAppDrewPartsStillOpens() throws {
        let old = #"{"id":"33333333-3333-3333-3333-333333333333","kind":"render","text":"","image":"/x.png","answered":false}"#
        let item = try JSONDecoder().decode(Item.self, from: Data(old.utf8))
        #expect(item.mesh == nil)
        #expect(item.image == "/x.png")
    }
}
