import Foundation
import Testing
@testable import AthenaApp

/// The app builds in Intuition CAD's own CAD and offers no choice: no title-bar
/// switcher, no Design > Build In, no picker in Settings. It asks the pipeline
/// for the kernel each time it starts; the pipeline still answers `fusion` on
/// a Mac without the kernel, and these drive those answers through
/// `AppModel.apply`, the reducer every view reads.
@MainActor
struct CADTests {
    static func ready(_ backend: String, kernelFound: Bool = true, hint: String = "") -> [String: Any] {
        ["kind": "ready", "key_ok": true,
         "cad": ["backend": backend, "kernel_found": kernelFound, "hint": hint]]
    }

    static func source(_ name: String) throws -> String {
        let url = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
            .appendingPathComponent("../../Sources/AthenaApp/\(name)").standardizedFileURL
        return try String(contentsOf: url, encoding: .utf8)
    }

    @Test func thePipelineIsAlwaysAskedForAthenasCAD() {
        #expect(AppModel.cadRequest["cmd"] as? String == "backend")
        #expect(AppModel.cadRequest["which"] as? String == "kernel")
    }

    @Test func startingThePipelineSendsTheRequestAndNothingElseChooses() throws {
        let model = try Self.source("Model.swift")
        let start = try #require(model.range(of: "func startBridge()"))
        let body = model[start.upperBound...].prefix(600)
        #expect(body.contains("bridge.send(Self.cadRequest)"), "every start asks for the kernel")
        // Nothing else in the app sends a `backend` command: there is no picker.
        let all = try ["Model.swift", "ContentView.swift", "AthenaApp.swift", "SettingsView.swift",
                       "OnboardingView.swift", "ConversationView.swift"].map(Self.source).joined()
        #expect(all.components(separatedBy: "\"cmd\": \"backend\"").count - 1 == 1)
        for gone in ["CADSwitcher", "cadSelection", "chooseCAD", "CADChoices", "Picker(\"Build",
                     "Use Fusion Instead", "rememberedCAD"] {
            #expect(!all.contains(gone), "\(gone) is gone: the CAD is not a choice in the app")
        }
    }

    @Test func anAcceptedAnswerMovesTheStatus() {
        let model = AppModel(live: false)
        model.apply(Self.ready("fusion"))
        model.apply(["kind": "cad", "ok": true, "backend": "kernel", "changed": true,
                     "message": "Designs are now built in Intuition CAD's own CAD."])
        #expect(model.cad.isKernel, "the status moves on the answer, before the next ready")
        #expect(model.composerNotice == nil, "an accepted request needs no notice")
    }

    @Test func aMacWithoutTheKernelSaysWhereToPutIt() {
        let model = AppModel(live: false)
        model.apply(Self.ready("fusion", kernelFound: false, hint: "Set AI_CAD_KERNEL"))
        model.apply(["kind": "cad", "ok": false, "backend": "fusion", "changed": false,
                     "message": "Intuition CAD's CAD kernel was not found."])
        model.apply(["kind": "notice", "text": "Intuition CAD's CAD kernel was not found."])
        #expect(model.cad.backend == "fusion")
        #expect(model.cad.kernelFound == false)
        #expect(model.cad.hint == "Set AI_CAD_KERNEL")
        #expect(model.composerNotice == "Intuition CAD's CAD kernel was not found.")
    }

    @Test func theTitleBarHasNoCADControl() throws {
        let content = try Self.source("ContentView.swift")
        let toolbar = try #require(content.range(of: "struct DesignToolbar"))
        let body = content[toolbar.upperBound...].prefix(4000)
        #expect(!body.contains("CAD"), "the window's top right corner holds only the part's toggle")
    }
}
