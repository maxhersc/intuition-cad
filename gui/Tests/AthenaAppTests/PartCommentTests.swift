import Foundation
import Testing
@testable import AthenaApp

/// Remarks pinned on the part (`PartComments.swift`): kept with the design,
/// numbered as drawn, carried once by a message, and said to the pipeline in
/// the shape `mentions.py` reads.
@MainActor
struct PartCommentTests {
    static func model() -> AppModel {
        let model = AppModel(live: false)
        let design = Design(name: "Lid")
        model.designs = [design]
        model.selection = design.id
        return model
    }

    @Test func aCommentIsKeptNumberedAndSaidInTheShapeThePipelineReads() throws {
        let model = Self.model()
        model.addPartComment(text: "  thicker wall here ", at: [10, 2.5, -3], body: "Lid")
        model.addPartComment(text: "round this edge", at: [0, 0, 5], body: nil)
        #expect(model.partPins.map(\.number) == [1, 2])
        #expect(model.partPins[0].text == "thicker wall here", "the words are trimmed")
        let wires = model.unsentPartCommentWires(of: model.designs[0])
        #expect(wires.count == 2)
        #expect(wires[0]["kind"] as? String == "comment" && wires[0]["n"] as? Int == 1)
        #expect(wires[0]["at_mm"] as? [Double] == [10, 2.5, -3] && wires[0]["body"] as? String == "Lid")
        #expect(wires[1]["body"] == nil, "no body, no key")
    }

    @Test func aMessageCarriesACommentOnce() {
        let model = Self.model()
        model.addPartComment(text: "one", at: [1, 2, 3], body: nil)
        model.markPartCommentsSent(designAt: 0)
        #expect(model.unsentPartCommentWires(of: model.designs[0]).isEmpty, "sent: not again")
        #expect(model.partPins[0].sent, "and drawn as sent")
        model.addPartComment(text: "two", at: [1, 2, 3], body: nil)
        let next = model.unsentPartCommentWires(of: model.designs[0])
        #expect(next.count == 1 && next[0]["n"] as? Int == 2, "the new one keeps its own number")
        let id = model.designs[0].partComments![0].id
        model.editPartComment(id, text: "one, changed")
        #expect(model.unsentPartCommentWires(of: model.designs[0]).count == 2, "a changed remark goes again")
    }

    @Test func anEmptiedCommentIsDeletedAndNothingBadIsPinned() {
        let model = Self.model()
        model.addPartComment(text: "   ", at: [1, 2, 3], body: nil)
        model.addPartComment(text: "x", at: [1, 2], body: nil)
        model.addPartComment(text: "x", at: [1, .nan, 3], body: nil)
        #expect(model.partPins.isEmpty, "no words, a short place or a place that is not a number pins nothing")
        model.addPartComment(text: "keep", at: [1, 2, 3], body: nil)
        model.deletePartComment(model.designs[0].partComments![0].id)
        #expect(model.partPins.isEmpty)
    }

    @Test func thereIsALimit() {
        let model = Self.model()
        for n in 0..<(PartComment.limit + 3) { model.addPartComment(text: "c\(n)", at: [Double(n), 0, 0], body: nil) }
        #expect(model.partPins.count == PartComment.limit)
        #expect(model.composerNotice != nil, "and the user is told")
    }

    @Test func aDesignSavedBeforeCommentsStillDecodes() throws {
        let old = Design(name: "Old")
        var json = try #require(JSONSerialization.jsonObject(with: JSONEncoder().encode(old)) as? [String: Any])
        json.removeValue(forKey: "partComments")
        let back = try JSONDecoder().decode(Design.self, from: JSONSerialization.data(withJSONObject: json))
        #expect(back.partComments == nil)
        var withOne = old
        withOne.partComments = [PartComment(text: "t", at: [1, 2, 3], body: "Lid")]
        let again = try JSONDecoder().decode(Design.self, from: JSONEncoder().encode(withOne))
        #expect(again.partComments == withOne.partComments)
    }

    @Test func theCommentCommandHasAKeyAndIsListedInSettings() {
        let command = AppCommand.find(.commentOnPart)
        #expect(command.scope == .menu && command.defaultCombo != nil)
        let model = Self.model()
        #expect(!model.canCommentOnPart, "no part yet, nothing to comment on")
    }
}
