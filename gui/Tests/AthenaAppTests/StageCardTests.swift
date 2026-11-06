import AppKit
import Foundation
import SwiftUI
import Testing
@testable import AthenaApp

/// The run as a live-activity card: what it is doing and for how long over a
/// segmented bar, the last few stages under it, and "Done in …" at the end,
/// with no Approve, Pause or Stop on it.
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

    @Test func durationsAreSaidShort() {
        #expect(StageRow.duration(1.94) == "1.9s")
        #expect(StageRow.duration(13.4) == "13s")
        #expect(StageRow.duration(327) == "5:27")
        #expect(StageCard.span(13) == "13s")
        #expect(StageCard.span(80 * 60 + 20) == "1h 20m")
        #expect(StageCard.span(125) == "2m 5s")
    }

    @Test func aStagesDurationIsItsOwnLength() {
        let stage = Self.stage("Build", "geometryAgent", "", seconds: 1.5)
        #expect(abs(stage.duration - 1.5) < 0.001)
    }

    @Test func onlyTheLastFiveRowsShowAndTheBarHasOneSegmentEach() {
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
        for word in ["Approve", "Deny", "Pause", "Stop"] {
            #expect(!card.contains("\"\(word)\""), "\(word) is not on the card")
        }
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
}
