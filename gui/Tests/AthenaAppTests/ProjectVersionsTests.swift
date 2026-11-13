import Foundation
import Testing
@testable import AthenaApp

/// PROJECTS.md: a body removed by hand, a design's versions, and every part in
/// a project together. The app only ASKS the bridge (`duplicate_design`,
/// `hand_edit` remove); what comes back is an event through `AppModel.apply`.
@MainActor
struct ProjectVersionsTests {
    static func model() -> (AppModel, Project, Design) {
        let model = AppModel(live: false)
        let folder = Project(name: "Kitchen", path: "/tmp/Kitchen")
        model.projects = [folder]
        var design = Design(name: "Bracket")
        design.projectID = folder.id
        design.file = "/tmp/Kitchen/Bracket.athena"
        design.history = [["role": "user", "content": "a bracket"]]
        design.parameters = [Parameter(name: "wall", value: "2 mm")]
        model.designs = [design]
        model.selection = design.id
        return (model, folder, design)
    }

    // MARK: names

    @Test func aVersionIsNamedAfterTheDesignWithTheNextFreeNumber() {
        let (model, folder, design) = Self.model()
        #expect(model.versionName(for: design) == "Bracket v2")
        var v2 = Design(name: "Bracket v2")
        v2.projectID = folder.id
        model.designs.append(v2)
        #expect(model.versionName(for: design) == "Bracket v3", "v2 is taken in this project")
        #expect(model.versionName(for: v2) == "Bracket v3", "a version of v2 is v3, not v2 v2")
        var elsewhere = Design(name: "Bracket v3")
        elsewhere.projectID = UUID()
        model.designs.append(elsewhere)
        #expect(model.versionName(for: design) == "Bracket v3", "another project's names do not count")
    }

    @Test func onlyATrailingVNumberIsAVersionNumber() {
        #expect(AppModel.versionNumber("Bracket v12") == 12)
        #expect(AppModel.versionNumber("Bracket vise") == nil)
        #expect(AppModel.versionNumber("v2") == nil, "no space: the whole name")
        #expect(AppModel.versionBase("Lid v0") == "Lid v0", "v0 is not a version")
        #expect(AppModel.versionBase("Lid v4") == "Lid")
    }

    // MARK: asking

    @Test func newVersionAsksForACopyWithTheIdTheRowWillHave() {
        let (model, _, design) = Self.model()
        let id = UUID()
        let command = model.versionCommand(for: design, newID: id)
        #expect(command["cmd"] as? String == "duplicate_design")
        #expect(command["session"] as? String == design.id.uuidString)
        #expect(command["new_session"] as? String == id.uuidString)
        #expect(command["name"] as? String == "Bracket v2")
        #expect(command["project"] as? String == "/tmp/Kitchen")
        #expect(command["file"] as? String == "/tmp/Kitchen/Bracket.athena",
                "the file, for a bridge that has not opened the design this launch")
    }

    @Test func noVersionOfADesignWithNoFileOrOneThatIsRunning() {
        let (model, _, design) = Self.model()
        #expect(model.canMakeVersion(of: design))
        model.busySession = design.id
        #expect(!model.canMakeVersion(of: design), "its recipe is half written")
        model.newVersion(of: design.id)
        #expect(model.composerNotice?.contains("still running") == true)
        model.busySession = nil
        model.designs[0].file = nil
        #expect(!model.canMakeVersion(of: model.designs[0]))
    }

    // MARK: the answer

    @Test func theCopyArrivesAsASiblingWithTheContextAndItsOwnPart() throws {
        let (model, folder, design) = Self.model()
        let mesh = model.rendersFolder.appendingPathComponent("source.mesh.json")
        try Data("{\"bodies\": []}".utf8).write(to: mesh)
        model.designs[0].items.append(Item(kind: .render, mesh: mesh.path, at: .now))
        model.pendingVersionOpen.insert(design.id)
        let id = UUID()
        model.apply(["kind": "design_versioned", "session": design.id.uuidString, "ok": true,
                     "new_session": id.uuidString, "name": "Bracket v2",
                     "path": "/tmp/Kitchen/Bracket v2.athena", "by": "user"])
        let version = try #require(model.designs.first { $0.id == id })
        #expect(version.name == "Bracket v2" && version.named)
        #expect(version.projectID == folder.id)
        #expect(version.file == "/tmp/Kitchen/Bracket v2.athena", "the file it is opened from")
        #expect(version.history == design.history, "the conversation goes on in the copy")
        #expect(version.parameters == design.parameters)
        let copied = try #require(version.latestMeshPath)
        #expect(copied != mesh.path, "its own copy, so neither's next mesh deletes the other's")
        #expect(FileManager.default.fileExists(atPath: copied))
        #expect(model.selection == id, "asked for by the user: opened")
        #expect(model.designs.first?.id == design.id, "appended, the source's index is unchanged")
        model.apply(["kind": "design_versioned", "session": design.id.uuidString, "ok": true,
                     "new_session": id.uuidString, "name": "Bracket v2", "path": "/x", "by": "user"])
        #expect(model.designs.filter { $0.id == id }.count == 1, "the same answer twice is one row")
    }

    @Test func aVersionTheLeadKeptIsListedNotOpened() {
        let (model, _, design) = Self.model()
        let id = UUID()
        model.apply(["kind": "design_versioned", "session": design.id.uuidString,
                     "new_session": id.uuidString, "name": "Bracket, thin",
                     "path": "/tmp/Kitchen/Bracket, thin.athena", "by": "lead"])
        #expect(model.designs.contains { $0.id == id && $0.name == "Bracket, thin" })
        #expect(model.selection == design.id, "the turn goes on in the design it is about")
        #expect(model.designs[0].items.last?.text.contains("Bracket, thin") == true,
                "and the conversation says it was kept")
    }

    @Test func aRefusalIsSaidInTheDesignAndAddsNothing() {
        let (model, _, design) = Self.model()
        model.apply(["kind": "design_versioned", "session": design.id.uuidString, "ok": false,
                     "message": "There is no part to make a version of yet.", "by": "user"])
        #expect(model.designs.count == 1)
        #expect(model.designs[0].items.last?.text == "There is no part to make a version of yet.")
    }

    @Test func aDesignChosenDuringARunIsOpenedWhenTheRunEnds() {
        let (model, _, design) = Self.model()
        model.cad.backend = "kernel"
        let other = UUID()
        model.busySession = other
        model.openSelectedIfNeeded()
        #expect(!model.openedThisLaunch.contains(design.id), "not while the CAD is busy")
        model.apply(["kind": "run_state", "state": "idle", "session": other.uuidString])
        #expect(model.openedThisLaunch.contains(design.id), "opened once it is free")
    }

    // MARK: removing a body

    @Test func removingABodyIsAHandEditNamingIt() {
        let (model, _, design) = Self.model()
        let command = model.removeBodyCommand(in: design, body: "Hinge")
        #expect(command["cmd"] as? String == "hand_edit")
        #expect(command["kind"] as? String == "remove")
        #expect(command["body"] as? String == "Hinge")
        #expect(command["session"] as? String == design.id.uuidString)
        #expect(command["project"] as? String == "/tmp/Kitchen")
    }

    @Test func thePartsMenuOffersRemoveOnlyOnABodyOfSeveral() {
        let (model, _, design) = Self.model()
        let on = model.partMenu(for: design, body: "Hinge", bodies: 2).map(\.title)
        #expect(on.first == "Remove “Hinge”")
        #expect(on.contains("New Version") && on.contains("Reset View"))
        #expect(on.contains("Show All Parts in Kitchen"))
        #expect(!model.partMenu(for: design, body: "Hinge", bodies: 1).map(\.title)
            .contains { $0.hasPrefix("Remove") }, "the only body: delete the design instead")
        #expect(!model.partMenu(for: design, body: nil, bodies: 3).map(\.title)
            .contains { $0.hasPrefix("Remove") }, "a click on nothing names no body")
        model.busySession = UUID()
        #expect(model.partMenu(for: design, body: "Hinge", bodies: 2).first?.enabled == false,
                "not while a run holds the CAD")
    }

    // MARK: the All Parts page

    @Test func choosingADesignOrGitLeavesTheAllPartsPage() {
        let (model, folder, design) = Self.model()
        model.openOverview()
        #expect(model.overviewProject == folder.id, "the selected design's project")
        model.selection = design.id
        #expect(model.overviewProject == nil)
        model.overviewProject = folder.id
        model.showProject = true
        #expect(model.overviewProject == nil)
        model.overviewProject = folder.id
        #expect(!model.showProject, "one page at a time")
    }

    static func box(_ low: SIMD3<Float>, _ high: SIMD3<Float>) -> PartBody {
        // Two triangles' worth of corners are enough for a box's bounds.
        let v: [Float] = [low.x, low.y, low.z, high.x, high.y, high.z, low.x, high.y, low.z]
        return PartBody(name: "Body", vertices: v, normals: Array(repeating: 0, count: v.count),
                        triangles: [0, 1, 2], edges: [v], colour: PartMesh.plain)
    }

    @Test func sideBySideStandsEachPartOnTheFloorInARow() {
        let a = (SIMD3<Float>(-10, -5, 3), SIMD3<Float>(10, 5, 13))     // 20 wide, floating at z 3
        let b = (SIMD3<Float>(100, 100, -4), SIMD3<Float>(140, 120, 0)) // 40 wide, below the floor
        let d = PartOverview.offsets([a, b], .sideBySide)
        let lowA = a.0 + d[0], highA = a.1 + d[0], lowB = b.0 + d[1], highB = b.1 + d[1]
        #expect(lowA.z == 0 && lowB.z == 0, "both stand on z = 0")
        #expect((lowA.y + highA.y) / 2 == 0 && (lowB.y + highB.y) / 2 == 0, "centred on y = 0")
        #expect(lowB.x - highA.x == 10, "a gap of a quarter of the widest, at least 10 mm")
        #expect(abs((lowA.x + highB.x) / 2) < 1e-4, "the row is centred")
        #expect(PartOverview.offsets([a, b], .assembled) == [.zero, .zero], "assembled: nothing moves")
    }

    @Test func arrangedBodiesNameTheirDesignAndWearItsColour() throws {
        let one = UUID(), two = UUID()
        let bodies = PartOverview.arrange(
            [(one, [Self.box(.zero, SIMD3(10, 10, 10))]), (two, [Self.box(.zero, SIMD3(10, 10, 10))])],
            .sideBySide, colours: [one: PartOverview.colour(0), two: PartOverview.colour(1)])
        #expect(bodies.count == 2)
        #expect(PartOverview.design(ofBody: bodies[0].name) == one)
        #expect(PartOverview.design(ofBody: bodies[1].name) == two)
        #expect(bodies[0].colour == PartOverview.colour(0) && bodies[1].colour == PartOverview.colour(1))
        #expect(bodies[0].edgeInfo.isEmpty, "no edge sizes on this page")
        let (_, highFirst) = PartMesh.bounds([bodies[0]])
        let (lowSecond, _) = PartMesh.bounds([bodies[1]])
        #expect(lowSecond.x - highFirst.x == 10, "the second stands to the right of the first, a gap apart")
        #expect(PartOverview.design(ofBody: "no slash") == nil)
    }
}
