import Foundation
import Testing
@testable import AthenaApp

/// File > Export. The app only ASKS: the pipeline's `exports.export` decides
/// the file's name in a project folder and every refusal, and its answer comes
/// back as an `exported` event through `AppModel.apply`.
@MainActor
struct ExportTests {
    static func model(project: Bool) -> (AppModel, Design) {
        let model = AppModel(live: false)
        var design = Design(name: "Mug")
        if project {
            let folder = Project(name: "Kitchen", path: "/tmp/Kitchen")
            model.projects = [folder]
            design.projectID = folder.id
        }
        model.designs = [design]
        model.selection = design.id
        return (model, design)
    }

    @Test func aDesignInAProjectIsExportedBesideItWithNoPath() {
        let (model, design) = Self.model(project: true)
        let command = model.exportCommand(for: design, as: .threeMF)
        #expect(command["cmd"] as? String == "export")
        #expect(command["session"] as? String == design.id.uuidString,
                "the session names whose part it is, which the pipeline checks")
        #expect(command["format"] as? String == "3mf")
        #expect(command["name"] as? String == "Mug")
        #expect(command["project"] as? String == "/tmp/Kitchen")
        #expect(command["path"] == nil)
    }

    @Test func aPathTheSavePanelChoseIsSentInsteadOfTheProject() {
        let (model, design) = Self.model(project: true)
        let command = model.exportCommand(for: design, as: .stl, path: "/tmp/elsewhere/Mug.stl")
        #expect(command["path"] as? String == "/tmp/elsewhere/Mug.stl")
        #expect(command["project"] == nil)
    }

    @Test func theSavePanelSuggestsTheDesignsNameAsAFileName() {
        #expect(ExportFormat.step.fileName(for: "Mug") == "Mug.step")
        #expect(ExportFormat.stl.fileName(for: "M3/M4 bracket") == "M3-M4 bracket.stl")
        #expect(ExportFormat.threeMF.fileName(for: " . ") == "Untitled.3mf")
    }

    @Test func nothingIsExportedUnderARunOrWithNoDesign() {
        let (model, _) = Self.model(project: false)
        #expect(model.canExport)
        model.busySession = UUID()
        #expect(model.canExport == false, "the part is half built")
        model.busySession = nil
        model.selection = nil
        #expect(model.canExport == false)
    }

    @Test func anExportSaysWhereTheFileWentAndRemembersIt() {
        let (model, design) = Self.model(project: true)
        model.apply(["kind": "exported", "session": design.id.uuidString, "ok": true,
                     "path": "/tmp/Kitchen/Mug.step", "format": "step",
                     "message": "Exported Mug.step to /tmp/Kitchen."])
        #expect(model.designs[0].exportedFile == "/tmp/Kitchen/Mug.step")
        #expect(model.designs[0].items.last?.kind == .notice)
        #expect(model.designs[0].items.last?.text == "Exported Mug.step to /tmp/Kitchen.")
    }

    @Test func aRefusalIsSaidAndRemembersNoFile() {
        let (model, design) = Self.model(project: true)
        model.apply(["kind": "exported", "session": design.id.uuidString, "ok": false,
                     "path": NSNull(), "format": "step",
                     "message": "Exporting needs Intuition CAD's own CAD."])
        #expect(model.designs[0].exportedFile == nil)
        #expect(model.designs[0].items.last?.text == "Exporting needs Intuition CAD's own CAD.")
    }
}
