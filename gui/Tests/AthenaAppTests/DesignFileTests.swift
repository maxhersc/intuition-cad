import Foundation
import Testing
@testable import AthenaApp

/// A design as a `.athena` file (DESIGN_FILES.md). The app only ASKS: the
/// pipeline writes the file when a turn ends and opens it by replaying its
/// recipe, and its answers come back as `design_saved` and `design_opened`
/// events through `AppModel.apply`.
@MainActor
struct DesignFileTests {
    static func model(file: String? = nil) -> (AppModel, Design) {
        let model = AppModel(live: false)
        var design = Design(name: "Mug")
        design.file = file
        model.designs = [design]
        model.selection = design.id
        model.cad.backend = "kernel"
        return (model, design)
    }

    @Test func aDesignWithAFileIsOpenedFromIt() {
        let (model, design) = Self.model(file: "/tmp/Kitchen/Mug.athena")
        let command = model.openCommand(for: design)
        #expect(command?["cmd"] as? String == "open_design")
        #expect(command?["session"] as? String == design.id.uuidString)
        #expect(command?["file"] as? String == "/tmp/Kitchen/Mug.athena")
    }

    @Test func aDesignWithNoFileHasNothingToOpen() {
        let (model, design) = Self.model()
        #expect(model.openCommand(for: design) == nil)
    }

    @Test func aDesignIsOpenedOncePerLaunchAndNotOnFusion() {
        let (model, design) = Self.model(file: "/tmp/Mug.athena")
        model.cad.backend = "fusion"
        model.openSelectedIfNeeded()
        #expect(model.openedThisLaunch.isEmpty, "a Fusion design stays in its Fusion document")
        model.cad.backend = "kernel"
        model.busySession = UUID()
        model.openSelectedIfNeeded()
        #expect(model.openedThisLaunch.isEmpty, "not while a run holds the CAD")
        model.busySession = nil
        model.openSelectedIfNeeded()
        #expect(model.openedThisLaunch == [design.id])
    }

    @Test func aFileIsRecordedAndSaidOnlyTheFirstTime() {
        let (model, design) = Self.model()
        let saved: [String: Any] = ["kind": "design_saved", "session": design.id.uuidString,
                                    "ok": true, "wrote": true, "path": "/tmp/Kitchen/Mug.athena",
                                    "message": "Saved Mug.athena to /tmp/Kitchen."]
        model.apply(saved)
        #expect(model.designs[0].file == "/tmp/Kitchen/Mug.athena")
        #expect(model.designs[0].items.last?.text == "Saved Mug.athena to /tmp/Kitchen.")
        let count = model.designs[0].items.count
        model.apply(saved)
        #expect(model.designs[0].items.count == count, "later saves are silent")
    }

    @Test func aRefusedSaveRecordsNoFile() {
        let (model, design) = Self.model()
        model.apply(["kind": "design_saved", "session": design.id.uuidString, "ok": false,
                     "path": NSNull(), "wrote": false, "message": "Nothing to save yet."])
        #expect(model.designs[0].file == nil)
    }

    @Test func anOpenedDesignIsSaid() {
        let (model, design) = Self.model()
        model.apply(["kind": "design_opened", "session": design.id.uuidString, "ok": true,
                     "path": "/tmp/Kitchen/Mug.athena",
                     "message": "Opened Mug: 4 steps replayed."])
        #expect(model.designs[0].file == "/tmp/Kitchen/Mug.athena")
        #expect(model.designs[0].items.last?.text == "Opened Mug: 4 steps replayed.")
    }

    @Test func aDesignThatIsAlreadyOpenSaysNothing() {
        let (model, design) = Self.model()
        let count = model.designs[0].items.count
        model.apply(["kind": "design_opened", "session": design.id.uuidString, "ok": true,
                     "reused": true, "message": "Mug is already open."])
        #expect(model.designs[0].items.count == count)
    }

    @Test func aFailedOpenChangesNothingHere() {
        let (model, design) = Self.model(file: "/tmp/Kitchen/Mug.athena")
        let count = model.designs[0].items.count
        model.apply(["kind": "design_opened", "session": design.id.uuidString, "ok": false,
                     "message": "Mug could not be rebuilt: hole (recipe step 3): too big."])
        #expect(model.designs[0].file == "/tmp/Kitchen/Mug.athena")
        #expect(model.designs[0].items.count == count, "the failure arrives as a notice")
    }

    @Test func designsSavedBeforeDesignFilesStillDecode() throws {
        let old = #"{"id":"6F9619FF-8B86-D011-B42D-00C04FC964FF","name":"Old","named":true,"updated":0,"status":"idle","items":[],"history":[],"parameters":[],"tokens":0,"imported":false}"#
        let design = try JSONDecoder().decode(Design.self, from: Data(old.utf8))
        #expect(design.file == nil)
    }
}
