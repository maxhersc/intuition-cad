import AppKit
import Foundation
import SceneKit
import Testing
@testable import AthenaApp

/// Clicking an edge of the part to see its size: reading the kernel's
/// measurements, working out which edge a click meant, and the label it gets.
@MainActor
struct EdgeDimensionTests {
    static let line = PartEdge(kind: "line", lengthMM: 25, start: [0, 0, 3], end: [25, 0, 3])
    static let circle = PartEdge(kind: "circle", lengthMM: 25.133, start: [29, 0, 3], end: [29, 0, 3],
                                 centre: [25, 0, 3], radiusMM: 4, axis: [0, 0, 1])

    /// A kernel mesh body as JSON, for the decoder.
    static func rawBody() throws -> [String: Any] {
        let body: [String: Any] = [
            "name": "Plate",
            "vertices": [Double]([0, 0, 3, 80, 0, 3, 80, 40, 3, 0, 40, 3, 80, 0, 0, 80, 40, 0, 80, 40, 3, 80, 0, 3]),
            "normals": [Double]([0, 0, 1, 0, 0, 1, 0, 0, 1, 0, 0, 1, 1, 0, 0, 1, 0, 0, 1, 0, 0, 1, 0, 0]),
            "triangles": [0, 1, 2, 0, 2, 3, 4, 5, 6, 4, 6, 7],
        ]
        let data = try JSONSerialization.data(withJSONObject: body)
        return try #require(JSONSerialization.jsonObject(with: data) as? [String: Any])
    }

    @Test func anEdgeIsLabelledWithItsSizeAlone() {
        #expect(Self.line.label == "25 mm")
        #expect(Self.circle.label == "Ø8 mm")
        #expect(PartEdge(kind: "arc", lengthMM: 6.3, radiusMM: 4).label == "R4 mm")
        #expect(PartEdge(kind: "other", lengthMM: 10.5).label == "10.5 mm")
        #expect(PartEdge(kind: "circle", lengthMM: 12).label == "12 mm", "no radius: the length")
    }

    @Test func theKernelsEdgeListIsReadAndStaysInStepWithTheDrawnEdges() throws {
        var raw = try Self.rawBody()
        raw["edges"] = [[0, 0, 3, 25, 0, 3], [0, 0, 3]]   // the second is malformed
        raw["edge_info"] = [
            ["kind": "line", "length_mm": 25.0, "start_mm": [0.0, 0, 3], "end_mm": [25.0, 0, 3]],
            ["kind": "circle", "length_mm": 1.0, "radius_mm": 4.0],
        ]
        let body = try #require(PartMesh.body(raw))
        #expect(body.edges.count == 1 && body.edgeInfo.count == 1)
        #expect(body.edgeInfo[0] == Self.line)
        raw["edge_info"] = [["kind": "line"]]            // lists that disagree: nothing is clickable
        #expect(try #require(PartMesh.body(raw)).edgeInfo.isEmpty)
        raw.removeValue(forKey: "edge_info")
        #expect(try #require(PartMesh.body(raw)).edgeInfo.isEmpty, "an older kernel says nothing")
    }

    @Test func theNearestEdgeWithinReachIsFoundNearestFirst() {
        let runs: [[CGPoint]] = [
            [CGPoint(x: 0, y: 0), CGPoint(x: 100, y: 0)],      // along the bottom
            [CGPoint(x: 0, y: 4), CGPoint(x: 100, y: 4)],      // 4 points above it
            [CGPoint(x: 0, y: 50), CGPoint(x: 100, y: 50)],    // far
        ]
        let found = PartMesh.edgeCandidates(runs: runs, near: CGPoint(x: 30, y: 3))
        #expect(found.map(\.index) == [1, 0], "the 1-point edge before the 3-point one; the far one not at all")
        #expect(abs(found[0].along - 0.3) < 1e-9 && found[0].segment == 0)
        #expect(PartMesh.edgeCandidates(runs: runs, near: CGPoint(x: 30, y: 20)).isEmpty)
        // Beyond an end, the distance is to the end.
        #expect(PartMesh.edgeCandidates(runs: runs, near: CGPoint(x: 104, y: 0)).first?.index == 0)
        #expect(PartMesh.edgeCandidates(runs: runs, near: CGPoint(x: 120, y: 0)).isEmpty)
        #expect(PartMesh.edgeCandidates(runs: [[CGPoint(x: 5, y: 5)]], near: CGPoint(x: 5, y: 5)).isEmpty,
                "a single point is not an edge")
    }

    @Test func aClickedEdgeIsDrawnAndLetGoOfInPlace() throws {
        let body = PartBody(name: "Cube", vertices: [], normals: [], triangles: [],
                            edges: [[-10, -10, 10, 10, -10, 10]], colour: [0.7, 0.7, 0.8],
                            edgeInfo: [Self.line])
        let part = SCNNode()
        PartMesh.showEdge(body: "Cube", index: 0, of: [body], on: part)
        let holder = try #require(part.childNodes.first { $0.name == PartMesh.selectionNodeName })
        #expect(!holder.childNodes.isEmpty, "the edge is a node of its own")
        PartMesh.showEdge(body: "Cube", index: 0, of: [body], on: part)
        #expect(part.childNodes.count == 1, "clicking again replaces it, never stacks")
        PartMesh.showEdge(body: nil, index: 0, of: [body], on: part)
        #expect(part.childNodes.isEmpty, "a click on nothing takes it away")
    }
}

/// A mesh that arrives must become the part on screen, however fast they come.
@MainActor
struct MeshArrivalTests {
    @Test func meshesArrivingInTheSameMillisecondAreAllKept() throws {
        let model = PartTests.running()
        let fixture = try PartTests.fixture()
        var seen: Set<String> = []
        for version in 1...30 {
            model.apply(["kind": "mesh", "session": PartTests.session.uuidString, "path": fixture,
                         "bodies": 2, "version": version])
            let mesh = try #require(model.designs.first?.items.last?.mesh)
            #expect(seen.insert(mesh).inserted, "version \(version) got a name an earlier one had")
            #expect(FileManager.default.fileExists(atPath: mesh))
        }
    }
}
