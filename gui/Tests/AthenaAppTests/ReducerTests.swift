import Foundation
import Testing
@testable import AthenaApp

/// The app draws only what `AppModel.apply` builds from bridge events, so a
/// real bridge session replayed through it tests what the screen shows.
/// `demo-run.jsonl` is `gui_bridge.py` running the scripted demo
/// (`tui.run_demo`) — the same events a live run emits, recorded verbatim.
@MainActor
struct ReducerTests {
    static let session = UUID(uuidString: "11111111-1111-1111-1111-111111111111")!

    static func recorded() throws -> [[String: Any]] {
        let url = try #require(Bundle.module.url(forResource: "demo-run", withExtension: "jsonl"))
        let text = try String(contentsOf: url, encoding: .utf8)
        return text.split(separator: "\n").compactMap {
            try? JSONSerialization.jsonObject(with: Data($0.utf8)) as? [String: Any]
        }
    }

    /// A model holding one design, in the state `send` leaves it in, with the
    /// recorded session replayed into it.
    static func replayed() throws -> (AppModel, Design) {
        let model = AppModel(live: false)
        var design = Design(id: session, name: "L-bracket with two")
        design.items = [Item(kind: .user, text: "Design an L-bracket")]
        design.status = .running
        model.designs = [design]
        model.selection = session
        model.busySession = session
        for event in try recorded() {
            model.apply(event)
        }
        return (model, try #require(model.designs.first))
    }

    @Test func theRecordingIsARealSession() throws {
        let events = try Self.recorded()
        #expect(events.count > 60)
        #expect(events.first?["kind"] as? String == "run_state")
        #expect(events.last?["kind"] as? String == "run_state")
    }

    @Test func aFinishedRunLeavesTheDesignFinishedAndThePipelineFree() throws {
        let (model, design) = try Self.replayed()
        #expect(design.status == .finished)
        #expect(model.busySession == nil)
        #expect(design.items.filter { $0.kind == .run }.count == 1)
        let run = try #require(design.currentRun)
        #expect(run.ended != nil)
        #expect(run.liveIndex == nil, "a finished run has no stage still spinning")
    }

    @Test func stagesArriveUnderTheirUserFacingNames() throws {
        let (_, design) = try Self.replayed()
        let names = try #require(design.currentRun).stages.map(\.name)
        #expect(names == ["Research", "Requirements", "Design", "Design check", "Redesign",
                          "Design check", "Build", "Inspect", "Critique", "Rebuild", "Inspect",
                          "Material", "Finish"])
    }

    @Test func theSpecNamesTheDesignAndSummarisesItsSize() throws {
        let (_, design) = try Self.replayed()
        #expect(design.name == "L-bracket")
        let requirements = try #require(design.currentRun?.stages.first { $0.name == "Requirements" })
        #expect(requirements.result == "40 × 20 × 5 mm, 3d print")
        #expect(requirements.details.contains { $0.label == "length" && $0.text == "40 mm" })
    }

    @Test func theQuestionIsShownAndMarkedAnswered() throws {
        let (_, design) = try Self.replayed()
        let questions = design.items.filter { $0.kind == .question }
        #expect(questions.count == 1)
        #expect(questions.first?.answered == true)
        #expect(questions.first?.text.contains("bolt pattern") == true)
    }

    @Test func aQuestionWithChoicesKeepsThemAndOneChoiceIsNone() {
        let model = AppModel(live: false)
        let id = UUID()
        model.designs = [Design(id: id, name: "Hi", status: .running)]
        model.busySession = id
        let sid = id.uuidString
        model.apply(["kind": "pause", "session": sid, "question": "Which finish?", "options": ["Matte", "Glossy"]])
        model.apply(["kind": "pause", "session": sid, "question": "And?", "options": ["Only one"]])
        let qs = model.designs[0].items.filter { $0.kind == .question }
        #expect(qs.count == 2 && qs[0].options == ["Matte", "Glossy"] && qs[1].options == nil)
    }

    @Test func thePlanBecomesNumberedStepsWithTheirActions() throws {
        let (_, design) = try Self.replayed()
        let redesign = try #require(design.currentRun?.stages.first { $0.name == "Redesign" })
        #expect(redesign.result == "4 steps")
        #expect(redesign.details.map(\.number) == [1, 2, 3, 4])
        #expect(redesign.details.first?.text == "Create parameters length, width, thick.")
    }

    @Test func aRejectedDesignIsAWarningWithItsIssueAndThenPasses() throws {
        let (_, design) = try Self.replayed()
        let checks = try #require(design.currentRun).stages.filter { $0.name == "Design check" }
        #expect(checks.count == 2)
        #expect(checks[0].status == .warning)
        #expect(checks[0].details.filter { $0.mark == .issue }.count == 1)
        #expect(checks[1].status == .done)
        #expect(checks[1].result == "Passed")
    }

    @Test func buildScriptsKeepTheirSourceAndOutcome() throws {
        let (_, design) = try Self.replayed()
        let build = try #require(design.currentRun?.stages.first { $0.name == "Build" })
        #expect(build.status == .warning, "the demo's build stalls on the hole")
        #expect(build.details.filter { $0.mark == .failed }.count == 5)
        #expect(build.details.contains { $0.label == "fillet_edges" && $0.mark == .done })
        #expect(build.details.allSatisfy { $0.code != nil }, "every script line carries its source")
        #expect(build.pendingCode == nil)
    }

    @Test func geometryCountsMatchTheBridgesDeltas() throws {
        let events = try Self.recorded().filter { $0["kind"] as? String == "state" }
        let added = events.reduce(0) { $0 + ($1["added"] as? Int ?? 0) }
        let removed = events.reduce(0) { $0 + ($1["removed"] as? Int ?? 0) }
        let (_, design) = try Self.replayed()
        let run = try #require(design.currentRun)
        #expect(run.added == added)
        #expect(run.removed == removed)
        #expect(removed > 0, "the demo rolls a failed script back")
    }

    @Test func theClosingSummaryIsAthenasLastWord() throws {
        let (_, design) = try Self.replayed()
        #expect(design.items.last?.kind == .text)
        #expect(design.items.last?.text.hasPrefix("Built L-bracket") == true)
    }

    @Test func aStoppedRunSettlesItsStageAndSaysSo() {
        let model = AppModel(live: false)
        let id = UUID()
        model.designs = [Design(id: id, name: "Box", status: .running)]
        model.busySession = id
        let sid = id.uuidString
        model.apply(["kind": "pipeline_start", "session": sid])
        model.apply(["kind": "stage", "session": sid, "label": "Building geometry", "display": "Build"])
        model.apply(["kind": "failed", "session": sid, "cancelled": true, "message": "Stopped.", "history": []])
        model.apply(["kind": "run_state", "session": sid, "state": "idle"])
        let design = model.designs[0]
        #expect(design.status == .stopped)
        #expect(model.busySession == nil)
        #expect(design.currentRun?.stages.first?.status == .stopped)
        #expect(design.items.last?.kind == .notice)
        #expect(design.items.last?.text == "Stopped.")
    }

    @Test func aFailedRunShowsThePipelinesOwnMessage() {
        let model = AppModel(live: false)
        let id = UUID()
        model.designs = [Design(id: id, name: "Box", status: .running)]
        let sid = id.uuidString
        model.apply(["kind": "pipeline_start", "session": sid])
        model.apply(["kind": "stage", "session": sid, "label": "Requirements", "display": "Requirements"])
        model.apply(["kind": "failed", "session": sid, "cancelled": false,
                     "message": "Timed out after 90s waiting for Fusion to respond.", "history": []])
        let design = model.designs[0]
        #expect(design.status == .failed)
        #expect(design.items.last?.kind == .error)
        #expect(design.items.last?.text.contains("Timed out") == true)
        #expect(design.currentRun?.stages.first?.status == .failed)
    }

    @Test func anAnswerGoesToTheWaitingRunNotANewOne() {
        let model = AppModel(live: false)
        let id = UUID()
        model.designs = [Design(id: id, name: "Box", status: .waiting)]
        model.selection = id
        model.busySession = id
        model.send("the back edge")
        #expect(model.designs.count == 1)
        #expect(model.designs[0].items.last?.text == "the back edge")
        #expect(model.designs[0].items.filter { $0.kind == .run }.isEmpty, "no new run started")
    }

    @Test func aSecondRunIsRefusedWhileAnotherHoldsFusion() {
        let model = AppModel(live: false)
        let busy = UUID(), other = UUID()
        model.designs = [Design(id: busy, name: "Box", status: .running),
                         Design(id: other, name: "Mug", status: .finished)]
        model.busySession = busy
        model.selection = other
        model.send("make it taller")
        #expect(model.composerNotice?.contains("Box is still running") == true)
        #expect(model.designs[1].items.isEmpty)
    }

    @Test func aChatReplyIsProseAndLeavesTheDesignReady() {
        let model = AppModel(live: false)
        let id = UUID()
        model.designs = [Design(id: id, name: "Hello", status: .running)]
        model.apply(["kind": "chat", "session": id.uuidString, "text": "Hi! Describe a part."])
        model.apply(["kind": "finished", "session": id.uuidString,
                     "history": [["user": "hello", "assistant": "Hi! Describe a part."]]])
        #expect(model.designs[0].status == .idle)
        #expect(model.designs[0].items.last?.kind == .text)
        #expect(model.designs[0].history.first?["user"] == "hello")
    }

    @Test func designsAreNamedFromTheBrief() {
        #expect(AppModel.name(from: "Design a small hinged box with a lid that opens.") == "Small hinged box with")
        #expect(AppModel.name(from: "make me a coffee mug") == "Coffee mug")
        #expect(AppModel.name(from: "   ") == "New design")
    }

    @Test func planStepsLoseTheirNumberAndKeepTheirAction() {
        #expect(AppModel.splitStep("3. [hole] Cut two Ø4 holes") == ("hole", "Cut two Ø4 holes"))
        #expect(AppModel.splitStep("Fillet the edges") == ("", "Fillet the edges"))
        #expect(AppModel.action(of: "run_action fillet_edges {'r': 2}") == "fillet_edges")
        #expect(AppModel.action(of: "sk = root.sketches.add(p)") == "script")
    }

    @Test func pastRunsFromTheLedgerAppearReadOnly() {
        let model = AppModel(live: false)
        model.apply(["kind": "ledger", "rows": [
            ["run": "20260925_160246", "at": "2026-09-25T16:05:47",
             "brief": "Design an enclosure for a Raspberry Pi 5", "ended": "failed (PipelineError)",
             "stage": "starting", "seconds": 180.5, "tokens": 1657,
             "dir": "/tmp/logs/20260925_160246", "summary": "ended: failed"],
        ]])
        #expect(model.designs.count == 1)
        let design = model.designs[0]
        #expect(design.imported)
        #expect(design.status == .failed)
        #expect(design.name == "Enclosure for a Raspberry")
        #expect(design.items.contains { $0.kind == .log })
        #expect(design.runDir == "/tmp/logs/20260925_160246")
    }

    // MARK: Projects

    private func scratchFolder() throws -> URL {
        let url = FileManager.default.temporaryDirectory
            .appendingPathComponent("athena-test-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: url, withIntermediateDirectories: true)
        return url
    }

    @Test func aDesignStartedFromAProjectIsFiledInIt() throws {
        let model = AppModel(live: false)
        let folder = try scratchFolder()
        let project = model.addProject(folder)
        #expect(model.draftProject == project.id, "the new-design screen is aimed at it")
        model.send("a bracket")
        #expect(model.designs[0].projectID == project.id)
        #expect(model.draftProject == nil, "the screen is no longer aimed at it once the design exists")
        model.busySession = nil   // the first send started a run; one at a time
        model.newDesign()
        model.send("a cube")
        #expect(model.designs[0].projectID == project.id, "every design is in a project: the open one's")
    }

    /// With no project there is nowhere to put a design: nothing is started,
    /// the user is told, and the folder dialog is asked for.
    @Test func aDesignCannotStartWithoutAProject() {
        let model = AppModel(live: false)
        var asked = false
        let token = NotificationCenter.default.addObserver(forName: .newFolder, object: nil, queue: nil) { _ in asked = true }
        defer { NotificationCenter.default.removeObserver(token) }
        model.newDesign()
        #expect(asked, "starting a design with no project opens the folder dialog")
        asked = false
        model.send("a bracket")
        #expect(model.designs.isEmpty && model.selection == nil)
        #expect(model.composerNotice?.contains("project") == true)
        #expect(asked)
    }

    @Test func addingTheSameFolderTwiceReusesTheProject() throws {
        let model = AppModel(live: false)
        let folder = try scratchFolder()
        let first = model.addProject(folder)
        let again = model.addProject(folder)
        #expect(model.projects.count == 1)
        #expect(again.id == first.id)
        #expect(first.name == folder.lastPathComponent)
    }

    @Test func removingAProjectKeepsItsDesignsAndNeverTouchesTheFolder() throws {
        let model = AppModel(live: false)
        let folder = try scratchFolder()
        let keep = folder.appendingPathComponent("render.png")
        try Data("png".utf8).write(to: keep)
        let project = model.addProject(folder)
        model.designs = [Design(name: "Box", projectID: project.id), Design(name: "Loose")]
        model.removeProject(project.id, deleteDesigns: false)
        #expect(model.projects.isEmpty)
        #expect(model.designs.map(\.name) == ["Box", "Loose"])
        #expect(model.designs.allSatisfy { $0.projectID == nil }, "the kept design is unfiled")
        #expect(FileManager.default.fileExists(atPath: keep.path), "the folder and its files stay")
    }

    @Test func removingAProjectCanDeleteItsDesignsButNotOthers() throws {
        let model = AppModel(live: false)
        let project = model.addProject(try scratchFolder())
        let other = model.addProject(try scratchFolder())
        model.designs = [Design(name: "Box", projectID: project.id),
                         Design(name: "Mug", projectID: other.id),
                         Design(name: "Loose")]
        model.removeProject(project.id, deleteDesigns: true)
        #expect(model.designs.map(\.name) == ["Mug", "Loose"])
        #expect(model.designs[0].projectID == other.id)
    }

    @Test func aRunningDesignSurvivesItsProjectBeingRemovedWithItsDesigns() throws {
        let model = AppModel(live: false)
        let project = model.addProject(try scratchFolder())
        let running = Design(name: "Box", status: .running, projectID: project.id)
        model.designs = [running]
        model.busySession = running.id
        model.removeProject(project.id, deleteDesigns: true)
        #expect(model.designs.count == 1, "a run cannot be deleted from under itself")
        #expect(model.designs[0].projectID == nil)
    }

    @Test func renamingAProjectChangesOnlyItsLabel() throws {
        let model = AppModel(live: false)
        let folder = try scratchFolder()
        let project = model.addProject(folder)
        model.renameProject(project.id, to: "  Brackets  ")
        #expect(model.projects[0].name == "Brackets")
        #expect(model.projects[0].path == folder.standardizedFileURL.path)
        model.renameProject(project.id, to: "   ")
        #expect(model.projects[0].name == "Brackets", "an empty name is ignored")
    }

    @Test func theBridgeReportingASavedFolderIsRemembered() {
        let model = AppModel(live: false)
        let id = UUID()
        model.designs = [Design(id: id, name: "Box")]
        model.apply(["kind": "project_export", "session": id.uuidString,
                     "dir": "/tmp/Brackets/20261001_184200 Box"])
        #expect(model.designs[0].exportDir == "/tmp/Brackets/20261001_184200 Box")
    }

    @Test func aMissingFolderIsReportedAsMissing() {
        #expect(!Project(name: "Gone", path: "/no/such/folder").exists)
        #expect(Project(name: "Tmp", path: NSTemporaryDirectory()).exists)
    }

    @Test func designsSavedBeforeProjectsExistedStillLoad() throws {
        let old = """
        {"id":"11111111-1111-1111-1111-111111111111","name":"Mug","named":true,
         "updated":0,"status":"finished","items":[],"history":[],"parameters":[],
         "tokens":0,"imported":false}
        """
        let design = try JSONDecoder().decode(Design.self, from: Data(old.utf8))
        #expect(design.projectID == nil)
        #expect(design.exportDir == nil)
    }

    // MARK: Project order

    private func threeProjects(_ model: AppModel) throws -> (Project, Project, Project) {
        let c = model.addProject(try scratchFolder().appendingPathComponent("Charlie", isDirectory: true))
        let a = model.addProject(try scratchFolder().appendingPathComponent("alpha", isDirectory: true))
        let b = model.addProject(try scratchFolder().appendingPathComponent("Bravo", isDirectory: true))
        return (c, a, b)
    }

    @Test func projectsStartInTheOrderTheyWereAdded() throws {
        let model = AppModel(live: false)
        let (c, a, b) = try threeProjects(model)
        #expect(model.projectSort == .custom)
        #expect(model.orderedProjects.map(\.id) == [c.id, a.id, b.id])
    }

    @Test func draggingAFolderOntoAnotherTakesItsPlace() throws {
        let model = AppModel(live: false)
        let (c, a, b) = try threeProjects(model)
        model.moveProject(c.id, onto: b.id)           // down
        #expect(model.orderedProjects.map(\.id) == [a.id, b.id, c.id])
        model.moveProject(c.id, onto: a.id)           // back up
        #expect(model.orderedProjects.map(\.id) == [c.id, a.id, b.id])
        model.moveProject(a.id, onto: a.id)           // onto itself: nothing
        #expect(model.orderedProjects.map(\.id) == [c.id, a.id, b.id])
    }

    @Test func sortingByNameNeverChangesTheCustomOrder() throws {
        let model = AppModel(live: false)
        let (c, a, b) = try threeProjects(model)
        model.projectSort = .name
        #expect(model.orderedProjects.map(\.id) == [a.id, b.id, c.id], "alpha, Bravo, Charlie")
        #expect(model.projects.map(\.id) == [c.id, a.id, b.id], "the stored order is untouched")
        model.projectSort = .custom
        #expect(model.orderedProjects.map(\.id) == [c.id, a.id, b.id])
    }

    @Test func sortingByRecentActivityPutsTheBusiestFirstAndEmptyOnesLast() throws {
        let model = AppModel(live: false)
        let (c, a, b) = try threeProjects(model)
        let old = Date(timeIntervalSince1970: 1_000), recent = Date(timeIntervalSince1970: 9_000)
        model.designs = [Design(name: "x", updated: old, projectID: c.id),
                         Design(name: "y", updated: recent, projectID: b.id)]
        model.projectSort = .updated
        #expect(model.orderedProjects.map(\.id) == [b.id, c.id, a.id])
    }

    @Test func draggingWhileSortedFreezesWhatTheUserSawAsTheirOrder() throws {
        let model = AppModel(live: false)
        let (c, a, b) = try threeProjects(model)
        model.projectSort = .name                     // shown: alpha, Bravo, Charlie
        model.moveProject(c.id, onto: a.id)           // Charlie to the top
        #expect(model.projectSort == .custom)
        #expect(model.orderedProjects.map(\.id) == [c.id, a.id, b.id])
    }

    // MARK: Keyboard shortcuts

    /// Two projects' designs, two loose ones and one earlier run, all with
    /// distinct ages so "newest first" is unambiguous.
    private func shortcutModel() throws -> (AppModel, [String: Design]) {
        let model = AppModel(live: false)
        let (c, a, _) = try threeProjects(model)
        func at(_ n: Double) -> Date { Date(timeIntervalSince1970: 1_000 + n) }
        var old = Design(name: "old run", updated: at(0)); old.imported = true
        let all = [Design(name: "in-charlie-1", updated: at(5), projectID: c.id),
                   Design(name: "in-charlie-2", updated: at(4), projectID: c.id),
                   Design(name: "in-alpha", updated: at(3), projectID: a.id),
                   Design(name: "loose-new", updated: at(2)),
                   Design(name: "loose-old", updated: at(1)),
                   old]
        model.designs = all
        return (model, Dictionary(uniqueKeysWithValues: all.map { ($0.name, $0) }))
    }

    @Test func theNumberedShortcutsFollowTheSidebarTopToBottom() throws {
        let (model, _) = try shortcutModel()
        #expect(model.sidebarOrder.map(\.name) ==
                ["in-charlie-1", "in-charlie-2", "in-alpha", "loose-new", "loose-old"],
                "the runs from before the app are no longer listed")
    }

    @Test func aFoldedProjectsDesignsAreNotCounted() throws {
        let (model, _) = try shortcutModel()
        model.setExpanded(model.projects[0].id, false)       // Charlie
        #expect(model.sidebarOrder.map(\.name) == ["in-alpha", "loose-new", "loose-old"])
    }

    @Test func searchingNumbersWhatTheSearchLeaves() throws {
        let (model, _) = try shortcutModel()
        model.search = "loose"
        #expect(model.sidebarOrder.map(\.name) == ["loose-new", "loose-old"])
    }

    @Test func commandNOpensTheNthDesignAndANumberPastTheEndDoesNothing() throws {
        let (model, designs) = try shortcutModel()
        model.selectDesign(number: 3)
        #expect(model.selection == designs["in-alpha"]?.id)
        model.selectDesign(number: 9)
        #expect(model.selection == designs["in-alpha"]?.id, "there is no ninth")
        model.selectDesign(number: 0)
        #expect(model.selection == designs["in-alpha"]?.id)
    }

    // MARK: Context ring

    @Test func theLeadsContextFiguresAreRememberedOnTheDesign() {
        let model = AppModel(live: false)
        let id = UUID()
        model.designs = [Design(id: id, name: "Box")]
        model.apply(["kind": "context", "session": id.uuidString, "agent": "leadAgent",
                     "used": 4321, "window": 128000, "estimated": false])
        #expect(model.designs[0].contextUsed == 4321)
        #expect(model.designs[0].contextWindow == 128000)
        #expect(model.designs[0].contextEstimated == false)
    }

    @Test func theRingsPopUpSaysHowFullTheTotalAndWhetherItIsAGuess() {
        func design(_ used: Int, total: Int, estimated: Bool) -> Design {
            var d = Design(name: "t"); d.contextUsed = used; d.contextWindow = 128000
            d.leadTokens = total; d.contextEstimated = estimated; return d
        }
        #expect(ContextRing.tokens(1783) == "1.8k")
        #expect(ContextRing.tokens(128000) == "128k")
        #expect(ContextRing.tokens(640) == "640")
        let empty = ContextReadout(design: nil)
        #expect(empty.isEmpty && empty.percent == "0%" && empty.total == "0 tokens")
        let some = ContextReadout(design: design(30000, total: 87200, estimated: false))
        #expect(some.percent == "23%")
        #expect(some.window == "30.0k of 128k tokens")
        #expect(some.total == "87.2k tokens")
        #expect(!some.estimated)
        let tiny = ContextReadout(design: design(900, total: 900, estimated: true))
        #expect(tiny.percent == "<1%" && tiny.estimated)
    }

    @Test func theLeadsTokensAddUpAcrossItsCalls() {
        let model = AppModel(live: false)
        let id = UUID()
        model.designs = [Design(id: id, name: "Box")]
        for used in [1800, 2400, 3100] {
            model.apply(["kind": "context", "session": id.uuidString, "agent": "leadAgent",
                         "used": used, "window": 128000, "estimated": false])
        }
        #expect(model.designs[0].leadTokens == 7300, "the running total")
        #expect(model.designs[0].contextUsed == 3100, "while the window figure is the latest call's")
    }

    @Test func designsSavedBeforeTheRingExistedStillLoad() throws {
        let old = """
        {"id":"11111111-1111-1111-1111-111111111111","name":"Mug","named":true,
         "updated":0,"status":"finished","items":[],"history":[],"parameters":[],
         "tokens":0,"imported":false}
        """
        let design = try JSONDecoder().decode(Design.self, from: Data(old.utf8))
        #expect(design.contextUsed == nil)
    }
}
