import Foundation

// MARK: - Comments pinned on the part
//
// Click a spot on the part (or option-click, without the mode on) and write a
// remark: a numbered pin stays at that point of the surface as the part turns,
// slides and zooms, as a comment does on the board. The pins are kept with the
// design. Those not yet sent go with the next message — `mentions.py` says
// each to the lead with its number, its body and its place in millimetres —
// and are then drawn as sent (hollow); they stay until the user deletes them.

/// One pinned remark.
struct PartComment: Identifiable, Codable, Hashable {
    var id = UUID()
    var text: String
    /// Where it points: the part's own axes, millimetres, Z up (the kernel's).
    var at: [Double]
    /// The body it was pinned to, when the click was on one.
    var body: String?
    /// Already carried by a message.
    var sent = false
}

extension PartComment {
    /// The most remarks one message carries; `mentions.py` keeps the same cap.
    static let limit = 20

    /// The bridge's entry for this comment, numbered *n* (1 up, in the order
    /// the pins are drawn).
    func wire(number n: Int) -> [String: Any] {
        var entry: [String: Any] = ["kind": "comment", "n": n, "text": text, "at_mm": at]
        if let body, !body.isEmpty { entry["body"] = body }
        return entry
    }

    /// What a pin is drawn from.
    func pin(number n: Int) -> PartPin {
        PartPin(id: id, number: n, at: at, text: text, sent: sent)
    }
}

/// A pin as the part view draws it.
struct PartPin: Equatable {
    var id: UUID
    var number: Int
    var at: [Double]
    var text: String
    var sent: Bool
}

extension AppModel {
    /// The pins of the design on screen, in order.
    var partPins: [PartPin] {
        (selected?.partComments ?? []).enumerated().map { $0.element.pin(number: $0.offset + 1) }
    }

    /// Whether a plain click on the part places a comment (the View menu's
    /// toggle). Option-click does it without the mode.
    var canCommentOnPart: Bool {
        guard let design = selected, !design.imported else { return false }
        return design.latestMeshPath != nil
    }

    func toggleCommentingOnPart() {
        guard canCommentOnPart || commentingOnPart else { return }
        commentingOnPart.toggle()
    }

    /// A new comment at *at* (millimetres) on *body*. Words only: an empty
    /// remark pins nothing.
    func addPartComment(text: String, at: [Double], body: String?) {
        let words = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !words.isEmpty, at.count == 3, at.allSatisfy(\.isFinite),
              let id = selection, let i = index(of: id) else { return }
        var list = designs[i].partComments ?? []
        guard list.count < PartComment.limit else {
            composerNotice = "A part takes \(PartComment.limit) comments; delete one first."
            return
        }
        list.append(PartComment(text: words, at: at, body: body))
        designs[i].partComments = list
        scheduleSave()
    }

    /// New words for a comment; none deletes it.
    func editPartComment(_ id: PartComment.ID, text: String) {
        guard let d = selection.flatMap({ index(of: $0) }),
              let k = designs[d].partComments?.firstIndex(where: { $0.id == id }) else { return }
        let words = text.trimmingCharacters(in: .whitespacesAndNewlines)
        if words.isEmpty {
            designs[d].partComments?.remove(at: k)
        } else {
            designs[d].partComments?[k].text = words
            designs[d].partComments?[k].sent = false
        }
        scheduleSave()
    }

    func deletePartComment(_ id: PartComment.ID) { editPartComment(id, text: "") }

    /// The comments the next message carries, numbered as their pins are.
    func unsentPartCommentWires(of design: Design) -> [[String: Any]] {
        (design.partComments ?? []).enumerated().filter { !$0.element.sent }
            .map { $0.element.wire(number: $0.offset + 1) }
    }

    func markPartCommentsSent(designAt i: Int) {
        guard designs[i].partComments?.contains(where: { !$0.sent }) == true else { return }
        for k in designs[i].partComments!.indices { designs[i].partComments![k].sent = true }
    }
}
