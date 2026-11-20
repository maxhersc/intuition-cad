import SwiftUI

// MARK: - The model and the branch, at the message box
//
// A model switcher in the box's bottom row, left of the send button, and under
// the box the git branch of the project the chat is in, as a menu (switch,
// new branch). The model is Claude's three levels (`providers.EFFORTS`:
// Haiku, Sonnet, Opus), named from the table the pipeline reports, never
// written here; it can be changed between runs, and is remembered. The branch
// is shown only when the project folder is a git repository, and cannot be
// switched while a run is going: a switch rewrites design files.

/// One level the switcher offers.
struct ModelLevel: Equatable, Identifiable {
    var effort: String
    var model: String
    /// Who makes the model ("Anthropic"), as the pipeline names its host: the
    /// switcher draws that company's mark beside the name (`ProviderMark.swift`).
    var host: String = ""
    var id: String { effort }

    /// "claude-opus-5-5" as "Opus 5.5"; an id it cannot read is shown as it is.
    var title: String { Self.title(model) }

    static func title(_ id: String) -> String {
        let parts = id.split(separator: "-").map(String.init)
        guard parts.count >= 3, parts[0] == "claude", parts[2...].allSatisfy({ Int($0) != nil }) else { return id }
        return parts[1].capitalized + " " + parts[2...].joined(separator: ".")
    }

    /// What each level is for, in a line.
    var detail: String {
        switch effort {
        case "low": "Fastest and cheapest"
        case "medium": "Balanced"
        case "high": "Most capable, slowest"
        default: ""
        }
    }
}

extension AppModel {
    static let effortKey = "athena.modelEffort"

    /// The level the user last chose, kept across launches.
    var savedEffort: String? {
        UserDefaults.standard.string(forKey: Self.effortKey)
    }

    /// Choose a level: the pipeline switches between runs and answers with
    /// `provider`.
    func chooseModel(_ level: ModelLevel) {
        UserDefaults.standard.set(level.effort, forKey: Self.effortKey)
        bridge.send(["cmd": "set", "effort": level.effort])
    }

    /// The bridge has just said what it is running: if the user chose another
    /// level in an earlier session, put it back (once).
    func restoreSavedEffort() {
        guard !providerPinned, let saved = savedEffort, saved != providerEffort,
              providerLevels.contains(where: { $0.effort == saved }), busySession == nil else { return }
        bridge.send(["cmd": "set", "effort": saved])
    }

    /// The switcher is shown: Claude with a table of levels, and no model
    /// pinned by `AI_CAD_MODEL`.
    var canChooseModel: Bool { !providerLevels.isEmpty && !providerPinned }

    var providerLevelTitle: String {
        providerLevels.first { $0.effort == providerEffort }?.title
            ?? ModelLevel.title(providerModel)
    }
}

struct ModelMenu: View {
    @Environment(AppModel.self) private var model
    let working: Bool

    var body: some View {
        if model.canChooseModel {
            Menu {
                // A picker, not buttons, so a row can carry the company's mark
                // AND the system's own check beside the chosen one.
                Section("Model") {
                    Picker("Model", selection: Binding(
                        get: { model.providerEffort },
                        set: { effort in
                            if let level = model.providerLevels.first(where: { $0.effort == effort }),
                               level.effort != model.providerEffort { model.chooseModel(level) }
                        })) {
                        ForEach(model.providerLevels) { level in
                            Label {
                                Text("\(level.title) · \(level.detail)")
                            } icon: {
                                Image(nsImage: ProviderBrand.mark(forHost: level.host))
                            }
                            .tag(level.effort)
                        }
                    }
                    .pickerStyle(.inline)
                    .labelsHidden()
                }
            } label: {
                // ONE Text, mark and arrow inline: a borderless menu on macOS
                // flattens its label to a title and a single image, so a label
                // of separate views lost its arrow when the mark was added.
                let host = model.providerLevels.first { $0.effort == model.providerEffort }?.host
                    ?? model.providerHost
                let arrow = Text(Image(systemName: "chevron.down"))
                    .font(.system(size: 8, weight: .semibold)).baselineOffset(1)
                (Text(Image(nsImage: ProviderBrand.mark(forHost: host)))
                    + Text("  \(model.providerLevelTitle)  ") + arrow)
                    .font(.system(size: 12.5))
                    .foregroundStyle(.secondary)
            }
            .menuStyle(.borderlessButton)
            .menuIndicator(.hidden)
            .fixedSize()
            .disabled(working)
            .help(working ? "The model can be changed when the run is over" : "Choose the model")
            .accessibilityLabel("Model")
        }
    }
}

/// The branch of the chat's project, under the message box.
struct BranchRow: View {
    @Environment(AppModel.self) private var model
    let working: Bool
    @State private var naming = false
    @State private var name = ""

    private var shown: (project: Project, status: GitStatus)? {
        guard let project = model.composerProject, project.exists,
              let status = model.git.status(for: project.path), status.repo, !status.branch.isEmpty
        else { return nil }
        return (project, status)
    }

    var body: some View {
        // The zero-size view is always there so the status is asked for even
        // while nothing is shown (until it answers there is nothing to show).
        ZStack {
            Color.clear.frame(width: 0, height: 0)
                .task(id: model.composerProject?.path ?? "") {
                    if let project = model.composerProject, project.exists { ask(project) }
                }
            if let (project, status) = shown {
                row(project, status)
                    .padding(.top, 6)
            }
        }
    }

    private func row(_ project: Project, _ status: GitStatus) -> some View {
        HStack(spacing: 0) {
            Menu {
                let local = (model.git.branches[ProjectStore.normal(project.path)] ?? []).filter { !$0.remote }
                Section("Branch") {
                    ForEach(local) { b in
                        Button {
                            if !b.current { model.gitSend("switch", project: project, ["name": b.name]) }
                        } label: {
                            if b.current { Label(b.name, systemImage: "checkmark") } else { Text(b.name) }
                        }
                    }
                }
                Divider()
                Button("New Branch…") { naming = true }
            } label: {
                HStack(spacing: 5) {
                    Image(systemName: "arrow.triangle.branch")
                    Text(status.branch).lineLimit(1)
                    Image(systemName: "chevron.down").font(.system(size: 8, weight: .semibold))
                }
                .font(.system(size: 12.5))
                .foregroundStyle(.secondary)
            }
            .menuStyle(.borderlessButton)
            .menuIndicator(.hidden)
            .fixedSize()
            .disabled(working)
            .help(working ? "The branch can be changed when the run is over" : "Switch or start a branch")
            .accessibilityLabel("Branch \(status.branch)")
            .popover(isPresented: $naming) {
                NameField(title: "New branch from \(status.branch)", placeholder: "wide-lid", text: $name,
                          action: "Create") {
                    model.gitSend("branch_create", project: project, ["name": name])
                    name = ""
                    naming = false
                }
            }
            Spacer(minLength: 0)
        }
        .padding(.horizontal, 12)
    }

    /// The status says whether this is a repository at all; the branches fill the menu.
    private func ask(_ project: Project) {
        model.gitSend("status", project: project)
        model.gitSend("branches", project: project)
    }
}
