import AppKit
import Foundation
import SwiftUI
import Testing
@testable import AthenaApp

/// The run as a compact checklist card, as Claude Code's: the stage it is in,
/// the last few stages under it each with a status mark, and "Done" at the end.
/// No time, no +/− counts, no Open run, and no Approve, Pause or Stop.
@MainActor
struct StageCardTests {
    static func stage(_ name: String, _ agent: String, _ result: String, seconds: Double,
                      status: StageStatus = .done, live: String = "") -> Stage {
        var stage = Stage(name: name, agent: agent)
        stage.result = result
        stage.live = live
        stage.status = status
        stage.started = Date(timeIntervalSince1970: 1_800_000_000)
        if status != .running { stage.ended = stage.started.addingTimeInterval(seconds) }
        return stage
    }

    static func run(live: Bool, count: Int = 7) -> Run {
        let all = [
            stage("Requirements", "requirementsAgent", "91 × 62 mm, 3d print", seconds: 2),
            stage("Design", "designPlannerAgent", "2 steps", seconds: 3.4),
            stage("Design check", "design checks", "9 issues to fix", seconds: 1.5, status: .warning),
            stage("Redesign", "designPlannerAgent", "9 steps", seconds: 4.3),
            stage("Build", "geometryAgent", "Built a case with a screw-on lid", seconds: 327),
            stage("Inspect", "analysisAgent", "Passed", seconds: 90),
            stage("Material", "materialsPlanningAgent", "PLA", seconds: 0),
        ]
        var run = Run()
        run.stages = Array(all.prefix(count))
        run.started = Date(timeIntervalSince1970: 1_800_000_000)
        if live {
            var last = run.stages.removeLast()
            last.status = .running
            last.ended = nil
            last.live = "Writing a script"
            last.started = .now
            run.stages.append(last)
            run.started = .now.addingTimeInterval(-13)
        } else {
            run.ended = run.started.addingTimeInterval(80 * 60 + 20)
        }
        return run
    }

    @Test func aTurnThatOnlyTalkedDrawsNoCard() throws {
        // The one agent opens a run for every turn, a chat reply included.
        var talk = Run()
        talk.stages = [Stage(name: "Working on the part", agent: "geometryAgent")]
        #expect(!talk.madePart)
        var looked = talk                      // it looked at the part, or read it
        looked.renderItem = UUID()
        #expect(!looked.madePart)
        var built = talk
        built.stages[0].details = [Detail(mark: .done, label: "hole", text: "Ran")]
        #expect(built.madePart)
        var failed = talk                      // a step that failed is still work
        failed.stages[0].details = [Detail(mark: .failed, label: "hole", text: "Failed")]
        #expect(failed.madePart)
        var moved = talk
        moved.stages[0].added = 1
        #expect(moved.madePart)
        let source = try SidebarRowTests.source("ConversationView.swift")
        #expect(source.contains("run.madePart"))
    }

    @Test func theEventsOfAPlainChatTurnDrawNoCardAtAnyPoint() {
        // The events the bridge sent for "hi" (recorded 2026-11-21), plus the
        // reads and looks an agent may make while it talks.
        let model = AppModel(live: false)
        let id = UUID()
        model.designs = [Design(id: id, name: "Hi", status: .running)]
        model.busySession = id
        let sid = id.uuidString
        func card() -> Bool { model.designs[0].currentRun?.madePart ?? false }
        model.apply(["kind": "pipeline_start", "session": sid])
        model.apply(["kind": "state", "session": sid, "added": 0, "removed": 0, "timeline": 0,
                     "bodies": [], "parameters": []])
        model.apply(["kind": "stage", "session": sid, "label": "Working on the part",
                     "agent": "geometryAgent", "display": "Working on the part"])
        model.apply(["kind": "tool", "session": sid, "tool": "state"])
        model.apply(["kind": "thought", "session": sid, "text": "Greeting the user"])
        model.apply(["kind": "state", "session": sid, "added": 0, "removed": 0, "timeline": 0,
                     "bodies": [], "parameters": []])
        #expect(!card())
        model.apply(["kind": "pipeline_done", "session": sid, "summary": "Hello!", "ended": "completed"])
        model.apply(["kind": "chat", "session": sid, "text": "Hello!"])
        #expect(!card())
        #expect(model.designs[0].items.filter { $0.kind == .text }.count == 1)
        // The same run turns into a card the moment a step runs.
        model.apply(["kind": "script_result", "session": sid, "ok": true, "stdout": "Cube"])
        #expect(card())
    }

    @Test func onlyTheLastFiveRowsShow() {
        #expect(StageCard.visibleRows == 5)
        let run = Self.run(live: false)
        #expect(run.stages.count == 7)
        #expect(Array(run.stages.suffix(StageCard.visibleRows)).first?.name == "Design check")
    }

    @Test func thereAreNoButtonsOnTheCard() throws {
        let source = try SidebarRowTests.source("ConversationView.swift")
        let start = try #require(source.range(of: "struct StageCard"))
        let end = try #require(source.range(of: "struct DetailRow"))
        let card = String(source[start.lowerBound..<end.lowerBound])
        for word in ["Approve", "Deny", "Pause", "Stop", "Open run"] {
            #expect(!card.contains("\"\(word)\""), "\(word) is not on the card")
        }
        #expect(!card.contains("clock(") && !card.contains("GeometryCounts") && !card.contains(".duration"),
                "no time and no +/− on the card")
    }

    /// Live, done and stopped, light and dark, drawn so they can be looked at.
    @Test func eachStateDraws() throws {
        let model = AppModel(live: false)
        for dark in [false, true] {
            let cards = VStack(spacing: 18) {
                StageCard(run: Self.run(live: true, count: 1), ticking: true)
                StageCard(run: Self.run(live: true, count: 5), ticking: true)
                StageCard(run: Self.run(live: false), ticking: false)
                StageCard(run: {
                    var run = Self.run(live: false, count: 3)
                    run.stages[2].status = .failed
                    return run
                }(), ticking: false)
            }
            .padding(20)
            .frame(width: 620)
            let rep = try #require(DesignWindowRenderTests.render(
                model, as: "stage-cards\(dark ? "-dark" : "")", dark: dark,
                size: CGSize(width: 620, height: 900), root: AnyView(cards)))
            #expect(rep.pixelsWide >= 620)
        }
    }

    /// Messages fade out over a few lines above the message box; they are not
    /// cut off by a hard edge. The gradient is in the source, the system's own
    /// bottom edge is off so the two do not double up, and a long chat is drawn
    /// so the fade can be looked at.
    @Test func theChatFadesOutAboveTheMessageBox() throws {
        let source = try SidebarRowTests.source("ConversationView.swift")
        #expect(source.contains("static let height: CGFloat = 44"))
        #expect(source.contains("LinearGradient(colors: [Ground.chat.opacity(0), Ground.chat]"))
        #expect(source.contains(".scrollEdgeEffectHidden(true, for: .bottom)"))
        #expect(!source.contains("            .background(Ground.chat)\n        }\n    }\n\n    /// Intuition CAD is working"),
                "the box's background is no longer a plain opaque block")
        let model = try DesignWindowRenderTests.model()
        let i = try #require(model.index(of: PartTests.session))
        for n in 1...14 {
            model.designs[i].items.append(Item(kind: .text, text: "Message \(n): the handle clears the coaster by \(n) mm, and the wall is 3 mm thick all the way round."))
        }
        _ = try #require(DesignWindowRenderTests.render(model, as: "chat-fade", size: CGSize(width: 900, height: 700)))
    }

    /// Scrolled far up, a round button goes to the bottom again, as in Claude
    /// Code: shown past a distance, above the message box, and drawn.
    @Test func aButtonGoesBackToTheBottomWhenScrolledFarUp() throws {
        #expect(!JumpToBottomButton.isFarUp(gap: 0))
        #expect(!JumpToBottomButton.isFarUp(gap: JumpToBottomButton.distance))
        #expect(JumpToBottomButton.isFarUp(gap: JumpToBottomButton.distance + 1))
        let source = try SidebarRowTests.source("ConversationView.swift")
        #expect(source.contains("if scrolledFarUp {"))
        #expect(source.contains("proxy.scrollTo(\"bottom\", anchor: .bottom)"))
        #expect(source.contains("\"arrow.down\""))
        let model = AppModel(live: false)
        for dark in [false, true] {
            _ = try #require(DesignWindowRenderTests.render(
                model, as: "jump-button\(dark ? "-dark" : "")", dark: dark, size: CGSize(width: 200, height: 120),
                root: AnyView(ZStack { Ground.chat; JumpToBottomButton {} }.frame(width: 200, height: 120))))
        }
    }
}
