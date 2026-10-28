import Foundation

// MARK: - What the mascot is doing (MAX-21)
//
// The loader shows what the agent is doing, not just that it is busy. An
// `CharacterActivity` is one of five things the pipeline's stages come down to,
// and each has its own motion (`CharacterPhases.pose`) and its own prop
// (`CharacterProps.path`): the hammer for building, a laptop for research, a
// notepad for planning, a magnifier for inspecting, thought dots for thinking.

nonisolated enum CharacterActivity: String, CaseIterable, Equatable {
    case thinking, researching, planning, building, inspecting

    /// What a stage is, from the name the app shows for it and the agent that
    /// runs it. The names are `tui._STAGE_NAMES`'s values; an agent the
    /// pipeline gains that is not listed here reads as thinking, never as a
    /// wrong activity.
    static func of(stage name: String, agent: String) -> CharacterActivity {
        let name = name.lowercased()
        // The harness's own stages (Edit, Amend, Changing the part) change the part.
        if name.hasPrefix("build") || name.hasPrefix("rebuild") || name.hasPrefix("finish")
            || name.hasPrefix("refinish") || name.hasPrefix("edit") || name.hasPrefix("changing") {
            return .building
        }
        if name.hasPrefix("inspect") || name.hasPrefix("design check") { return .inspecting }
        if name.hasPrefix("look up") || name.hasPrefix("research") { return .researching }
        if name.hasPrefix("critique") { return .thinking }
        switch agent {
        case "geometryAgent": return .building
        case "researchAgent": return .researching
        case "requirementsAgent", "designPlannerAgent", "materialsPlanningAgent": return .planning
        case "analysisAgent", "designReviewAgent", "design checks": return .inspecting
        default: return .thinking
        }
    }

    /// The activity of the run's live stage, or thinking when none is running.
    @MainActor static func of(run: Run?) -> CharacterActivity {
        guard let run, let live = run.liveIndex else { return .thinking }
        return of(stage: run.stages[live].name, agent: run.stages[live].agent)
    }

    /// Seconds for one trip round this activity's motion.
    var period: Double {
        switch self {
        case .thinking: 2.6
        case .researching: 1.6
        case .planning: 2.4
        case .building: 1.8
        case .inspecting: 2.2
        }
    }

    /// What it is doing, in words, for the accessibility label.
    var label: String {
        switch self {
        case .thinking: "thinking"
        case .researching: "researching"
        case .planning: "planning"
        case .building: "building"
        case .inspecting: "inspecting"
        }
    }
}

/// The motion of each activity: the body's numbers at a phase of its loop.
nonisolated enum CharacterMotion {
    private static func wave(_ p: Double, _ cycles: Double = 1, _ shift: Double = 0) -> Double {
        sin(2 * .pi * (p * cycles + shift))
    }

    /// One blink, shut at the middle of [at, at + 0.1].
    private static func blink(_ p: Double, at: Double) -> Double {
        let t = (p - at) / 0.1
        guard t > 0 && t < 1 else { return 1 }
        return 1 - 0.9 * sin(.pi * t)
    }

    static func pose(_ activity: CharacterActivity, at p: Double) -> CharacterPose {
        var pose = CharacterPose.rest
        pose.activity = activity
        pose.phase = p
        switch activity {
        case .building:
            break // the hammer's keyframes, set by the caller
        case .thinking:
            // A slow sway and breath, eyes up and to the side, one blink.
            pose.lean = 2.5 * wave(p)
            pose.squash = 0.014 * wave(p, 2)
            pose.lookX = 0.012; pose.lookY = -0.022 + 0.004 * wave(p, 2)
            pose.eyes = blink(p, at: 0.82)
        case .researching:
            // Typing: quick small bobs, eyes on the screen to its right.
            pose.squash = 0.012 * wave(p, 6)
            pose.lean = 1.5
            pose.lookX = 0.024; pose.lookY = 0.0
            pose.eyes = blink(p, at: 0.9)
        case .planning:
            // Writing: a slow lean in over the page, eyes down on the sheet.
            pose.squash = 0.008 * wave(p, 2)
            pose.lean = 2.0
            pose.lookX = 0.02; pose.lookY = 0.028
            pose.eyes = blink(p, at: 0.88)
        case .inspecting:
            // Eyes follow the lens as it sweeps across them.
            pose.lean = 0
            pose.lookX = 0.03 * wave(p); pose.lookY = 0.0
            pose.squash = 0.006 * wave(p, 2)
            pose.eyes = blink(p, at: 0.9)
        }
        return pose
    }
}
