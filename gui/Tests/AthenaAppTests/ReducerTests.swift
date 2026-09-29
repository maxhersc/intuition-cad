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
                          "Material", "Finish", "Inspect finish"])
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
}
