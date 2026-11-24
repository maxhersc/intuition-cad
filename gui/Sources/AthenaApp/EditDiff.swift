import SwiftUI

// An edit to the part, as the pipeline describes it (edit_record.py): what a
// change did to the recipe and to the part's size, and what the user did with
// it. The card sits under the lead's message with Accept and Reject; a history
// list lets the user go back to any earlier edit. The decisions are sent to the
// bridge, which puts the part back by replaying its recipe (FRONTIER.md 6.10).

/// One line of a diff: a recipe action that was added, removed or changed.
struct EditAction: Codable, Hashable {
    var change: String
    var line: String
}

/// An edit as the bridge's `edit` and `edit_history` events carry it.
struct EditEntry: Codable, Hashable, Identifiable {
    var id: String
    var kind: String
    var request: String
    /// pending, accepted, rejected, reverted, undone or superseded.
    var status: String
    var summary: String
    /// Whether the pipeline can still put the part back from before this edit.
    var restorable: Bool
    var actions: [EditAction]
    /// "lid_thickness 2 → 4", one per user parameter that moved.
    var parameters: [String]

    var isPending: Bool { status == "pending" }
    var isLive: Bool { restorable && (status == "pending" || status == "accepted") }

    init?(_ e: [String: Any]) {
        guard let id = e["id"] as? String, !id.isEmpty else { return nil }
        let diff = e["diff"] as? [String: Any] ?? [:]
        self.id = id
        kind = e["kind"] as? String ?? "rewind"
        request = e["request"] as? String ?? ""
        status = e["status"] as? String ?? "pending"
        summary = diff["summary"] as? String ?? ""
        restorable = e["restorable"] as? Bool ?? false
        actions = (diff["actions"] as? [[String: Any]] ?? []).map {
            EditAction(change: $0["change"] as? String ?? "", line: $0["line"] as? String ?? "")
        }
        parameters = (diff["parameters"] as? [[String: Any]] ?? []).map {
            "\($0["name"] as? String ?? "") \(AppModel.number($0["from"])) → \(AppModel.number($0["to"]))"
        }
    }

    static func list(_ raw: Any?) -> [EditEntry] {
        (raw as? [[String: Any]] ?? []).compactMap(EditEntry.init)
    }

    /// The word for what became of it, or nil while it waits for a decision.
    var outcome: String? {
        switch status {
        case "accepted": "Kept"
        case "rejected": "Rejected"
        case "reverted": "Reverted"
        case "undone": "Undone"
        case "superseded": "Replaced by a new design"
        default: nil
        }
    }
}

/// The diff under the lead's message: what changed, with Accept and Reject
/// while it waits, and the history of this design's edits to go back through.
struct EditCard: View {
    @Environment(AppModel.self) private var model
    let design: Design
    let editID: String
    /// Only the newest edit's card carries the history, so it is not drawn twice.
    let isLatest: Bool
    @State private var showHistory = false

    private var edit: EditEntry? { design.edits?.first { $0.id == editID } }
    private var busy: Bool { model.busySession != nil }

    var body: some View {
        if let edit {
            VStack(alignment: .leading, spacing: 0) {
                HStack(spacing: 8) {
                    Image(systemName: "plusminus.circle")
                    Text("Change to the part").fontWeight(.medium)
                    Spacer()
                    if let outcome = edit.outcome {
                        Text(outcome).foregroundStyle(.secondary)
                    }
                }
                .padding(.horizontal, 14)
                .padding(.vertical, 10)
                Divider()
                VStack(alignment: .leading, spacing: 6) {
                    Text(edit.summary).textSelection(.enabled)
                    ForEach(Array(edit.actions.enumerated()), id: \.offset) { _, action in
                        HStack(alignment: .firstTextBaseline, spacing: 8) {
                            Text(Self.mark(action.change))
                                .font(.system(size: 14, design: .monospaced))
                                .foregroundStyle(Self.colour(action.change))
                            Text(action.line)
                                .font(.system(size: 14, design: .monospaced))
                                .textSelection(.enabled)
                        }
                    }
                    ForEach(edit.parameters, id: \.self) { line in
                        Text("parameter \(line)")
                            .font(.system(size: 14, design: .monospaced))
                            .foregroundStyle(.secondary)
                    }
                    if edit.isPending {
                        HStack {
                            Button("Accept") { model.decideEdit(in: design, edit: edit.id, decision: "accept") }
                                // The ink capsule with the window's colour for its word, as
                                // the board's Done is: `.borderedProminent` tinted with the
                                // ink drew dark words on a dark button in the light.
                                .buttonStyle(InkButtonStyle())
                            Button("Reject") { model.decideEdit(in: design, edit: edit.id, decision: "reject") }
                                .disabled(!edit.restorable)
                            if busy { SkeletonPill() }
                        }
                        .disabled(busy)
                        .padding(.top, 4)
                    }
                    if isLatest, (design.edits ?? []).count > 1 || edit.status != "pending" {
                        Button(showHistory ? "Hide history" : "History of edits") {
                            withAnimation(.snappy) { showHistory.toggle() }
                        }
                        .buttonStyle(.link)
                    }
                    if showHistory { EditHistory(design: design) }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(14)
            }
            .card()
            .accessibilityElement(children: .contain)
        }
    }

    static func mark(_ change: String) -> String {
        switch change {
        case "added": "+"
        case "removed": "−"
        default: "~"
        }
    }

    static func colour(_ change: String) -> Color {
        switch change {
        case "added": .green
        case "removed": .red
        default: .orange
        }
    }
}

/// Every edit of the design, oldest first, with a way back to the part as an
/// earlier edit left it or as it found it. Only edits the pipeline can still
/// replay offer it.
struct EditHistory: View {
    @Environment(AppModel.self) private var model
    let design: Design

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Divider()
            ForEach(design.edits ?? []) { edit in
                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    Text(edit.id).font(.system(size: 14, design: .monospaced)).foregroundStyle(.secondary)
                    VStack(alignment: .leading, spacing: 2) {
                        Text(edit.request.isEmpty ? edit.summary : edit.request).lineLimit(2)
                        Text(edit.outcome ?? "Waiting for a decision").foregroundStyle(.secondary)
                    }
                    Spacer()
                    if edit.isLive {
                        Menu("Go back") {
                            Button("To after this edit") {
                                model.decideEdit(in: design, edit: edit.id, decision: "revert", to: "after")
                            }
                            Button("To before this edit") {
                                model.decideEdit(in: design, edit: edit.id, decision: "revert", to: "before")
                            }
                        }
                        .menuStyle(.borderlessButton)
                        .fixedSize()
                        .disabled(model.busySession != nil)
                    }
                }
            }
        }
    }
}
