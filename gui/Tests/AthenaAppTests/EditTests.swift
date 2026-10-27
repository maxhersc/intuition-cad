import Foundation
import Testing
@testable import AthenaApp

/// The diff under the lead's message. The app only SHOWS an edit and ASKS what
/// to do with it; `edit_record.py` decides what each answer means and the
/// bridge puts the part back. These cover the reducer and the command.
@MainActor
struct EditTests {
    static func event(status: String = "pending") -> [String: Any] {
        let edit: [String: Any] = [
            "id": "e1", "kind": "rewind", "request": "make the holes 5 mm",
            "status": status, "restorable": true,
            "diff": ["summary": "1 changed; size unchanged at 40 × 20 × 5 mm",
                     "actions": [["change": "changed", "line": "changed [hole] dia_mm 4 → 5"]],
                     "parameters": [["name": "thick", "from": "5", "to": "6"]]]]
        return ["kind": "edit", "edit": edit, "edits": [edit]]
    }

    static func model() -> (AppModel, Design) {
        let model = AppModel(live: false)
        let design = Design(name: "Bracket")
        model.designs = [design]
        model.selection = design.id
        return (model, design)
    }

    private func send(_ model: AppModel, _ design: Design, _ event: [String: Any]) {
        var e = event
        e["session"] = design.id.uuidString
        model.apply(e)
    }

    @Test func anEditEventAddsACardAndRemembersTheEdit() {
        let (model, design) = Self.model()
        send(model, design, Self.event())
        let now = model.designs[0]
        #expect(now.items.last?.kind == .edit)
        #expect(now.items.last?.editID == "e1")
        let edit = now.edits?.first
        #expect(edit?.isPending == true)
        #expect(edit?.actions.first?.line == "changed [hole] dia_mm 4 → 5")
        #expect(edit?.parameters == ["thick 5 → 6"])
        #expect(edit?.summary.contains("size unchanged") == true)
    }

    @Test func aDecisionUpdatesTheEditWithoutAddingACard() {
        let (model, design) = Self.model()
        send(model, design, Self.event())
        send(model, design, ["kind": "edit_history", "edits": [
            (Self.event(status: "rejected")["edit"] as! [String: Any])]])
        let now = model.designs[0]
        #expect(now.items.filter { $0.kind == .edit }.count == 1)
        #expect(now.edits?.first?.outcome == "Rejected")
        #expect(now.edits?.first?.isPending == false)
    }

    @Test func aRefusedDecisionIsSaidInTheConversation() {
        let (model, design) = Self.model()
        send(model, design, ["kind": "edit_decided", "ok": false,
                             "message": "the open document is not this design"])
        #expect(model.designs[0].items.last?.kind == .notice)
        #expect(model.designs[0].items.last?.text.contains("not this design") == true)
    }

    @Test func anEditWithNoIdIsNotAnEdit() {
        #expect(EditEntry(["status": "pending"]) == nil)
    }

    @Test func aDesignSavedBeforeEditsStillDecodes() throws {
        let json = #"{"id":"6F9619FF-8B86-D011-B42D-00C04FC964FF","name":"Old","named":false,"updated":0,"status":"idle","items":[],"history":[],"parameters":[],"tokens":0,"imported":false}"#
        let design = try JSONDecoder().decode(Design.self, from: Data(json.utf8))
        #expect(design.edits == nil)
    }
}
