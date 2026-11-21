import SwiftUI

// MARK: - The model and the branch, at the message box
//
// A model switcher in the box's bottom row, left of the send button, and under
// the box the git branch of the project the chat is in, as a menu (switch,
// new branch). The menu has a section for every provider that is ready (a key
// where one is needed, and models: Settings > Models adds them), Claude's three
// levels (`providers.EFFORTS`: Haiku, Sonnet, Opus) among them and every other
// provider's models as that provider lists them, never written here. It can be
// changed between runs, and the pipeline remembers the choice. The branch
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

/// One model in the menu: which provider serves it and what to call it.
struct ModelChoice: Equatable, Identifiable {
    var provider: String
    var providerName: String
    var model: String
    var title: String
    var detail: String = ""
    /// Set for Claude's levels, for a pipeline that still takes `effort`.
    var effort: String?
    var id: String { provider + "\u{1F}" + model }
}

/// A provider's models in the menu, under its name.
struct ModelSection: Identifiable, Equatable {
    var id: String
    var name: String
    var choices: [ModelChoice]
}

extension AppModel {
    static let effortKey = "athena.modelEffort"

    /// The level the user last chose, kept across launches.
    var savedEffort: String? {
        UserDefaults.standard.string(forKey: Self.effortKey)
    }

    /// The menu's sections: every provider that is ready, each with its models.
    /// A pipeline that has not described its providers (an older bridge) is
    /// one section of Claude's levels.
    var modelSections: [ModelSection] {
        if providerList.isEmpty {
            guard !providerLevels.isEmpty else { return [] }
            return [ModelSection(id: "anthropic", name: providerHost.isEmpty ? "Anthropic" : providerHost,
                                 choices: providerLevels.map {
                                     ModelChoice(provider: "anthropic", providerName: providerHost, model: $0.model,
                                                 title: $0.title, detail: $0.detail, effort: $0.effort)
                                 })]
        }
        return providerList.compactMap { p in
            guard (p.ready || p.id == activeProviderID), !p.models.isEmpty else { return nil }
            return ModelSection(id: p.id, name: p.name, choices: p.models.map { m in
                if let effort = m.effort {
                    let level = ModelLevel(effort: effort, model: m.id, host: p.name)
                    return ModelChoice(provider: p.id, providerName: p.name, model: m.id, title: level.title,
                                       detail: level.detail, effort: effort)
                }
                return ModelChoice(provider: p.id, providerName: p.name, model: m.id, title: m.id)
            })
        }
    }

    /// The id of the choice in force, for the menu's check mark.
    var selectedModelID: String {
        (activeProviderID.isEmpty ? "anthropic" : activeProviderID) + "\u{1F}" + providerModel
    }

    /// Choose a model of any provider: the pipeline switches between runs,
    /// remembers the choice, and answers with `provider`.
    func chooseModel(_ choice: ModelChoice) {
        if let effort = choice.effort {
            UserDefaults.standard.set(effort, forKey: Self.effortKey)
        }
        if providerList.isEmpty, let effort = choice.effort {
            bridge.send(["cmd": "set", "effort": effort])
        } else {
            bridge.send(["cmd": "set", "provider": choice.provider, "model": choice.model])
        }
    }

    /// The bridge has just said what it is running. The pipeline now remembers
    /// the choice itself, so this only puts back the Claude level chosen in an
    /// earlier session (kept in UserDefaults, and written by every Claude
    /// choice since): when Claude is in force and is not that level. It does
    /// nothing while another provider is in use.
    func restoreSavedEffort() {
        let claudeInForce = providerList.isEmpty || activeProviderID == "anthropic"
        guard !providerPinned, claudeInForce, let saved = savedEffort, saved != providerEffort,
              providerLevels.contains(where: { $0.effort == saved }), busySession == nil else { return }
        bridge.send(["cmd": "set", "effort": saved])
    }

    /// The switcher is shown: some provider has models to offer, and no model
    /// is pinned by `AI_CAD_MODEL`.
    var canChooseModel: Bool { !modelSections.isEmpty && !providerPinned }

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
                // A picker per provider, not buttons, so a row can carry the
                // company's mark AND the system's own check beside the chosen one.
                ForEach(model.modelSections) { section in
                    Section(section.name) {
                        Picker(section.name, selection: Binding(
                            get: { model.selectedModelID },
                            set: { id in
                                if let choice = section.choices.first(where: { $0.id == id }),
                                   choice.id != model.selectedModelID { model.chooseModel(choice) }
                            })) {
                            ForEach(section.choices) { choice in
                                Label {
                                    Text(choice.detail.isEmpty ? choice.title : "\(choice.title) · \(choice.detail)")
                                } icon: {
                                    // An Image itself, not a view around one: a menu
                                    // row only takes an image as its icon.
                                    Image(nsImage: ProviderBrand.mark(forHost: choice.providerName))
                                }
                                .tag(choice.id)
                            }
                        }
                        .pickerStyle(.inline)
                        .labelsHidden()
                    }
                }
            } label: {
                // The maker's mark, the name and the arrow. The arrow is drawn
                // here, in the text's own colour: the system's indicator is a
                // different grey. (The `.button` / `.plain` style below keeps a
                // label of several views; a borderless menu flattens it to one
                // title and one image and moved the arrow to the left.)
                HStack(spacing: 5) {
                    ProviderMark(host: model.providerHost)
                    Text(model.providerLevelTitle).lineLimit(1).truncationMode(.middle)
                    Image(systemName: "chevron.down")
                        .font(.system(size: 9, weight: .semibold))
                }
                .font(.system(size: 12.5))
                .foregroundStyle(.secondary)
                .frame(maxWidth: 240)
                .contentShape(Rectangle())
            }
            .menuStyle(.button)
            .buttonStyle(.plain)
            .menuIndicator(.hidden)
            .fixedSize()
            .disabled(working)
            .help(working ? "The model can be changed when the run is over" : "Choose the model")
            .accessibilityLabel("Model")
        }
    }
}

/// The branch of the chat's project: a small pill, the name and a down arrow.
/// It is on the new-chat screen only, between the heading and the message box,
/// centred (`centered`); once a prompt has been sent it is not shown.
struct BranchRow: View {
    @Environment(AppModel.self) private var model
    let working: Bool
    var centered = false
    @State private var naming = false
    @State private var name = ""
    /// The branch just chosen, shown at once: the switch itself takes a moment
    /// in git, and the pill used to keep the old name until the status came
    /// back. Dropped when the status says so, or after a few seconds if the
    /// switch did not happen.
    @State private var chosen: String?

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
                    .padding(.top, centered ? 0 : 6)
                    .padding(.bottom, centered ? 16 : 0)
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
                            if !b.current {
                                chosen = b.name
                                model.gitSend("switch", project: project, ["name": b.name])
                            }
                        } label: {
                            if b.current { Label(b.name, systemImage: "checkmark") } else { Text(b.name) }
                        }
                    }
                }
                Divider()
                Button("New Branch…") { naming = true }
            } label: {
                HStack(spacing: 6) {
                    Text(chosen ?? status.branch).lineLimit(1)
                    Image(systemName: "chevron.down").font(.system(size: 9, weight: .semibold))
                }
                .font(.system(size: 13, weight: .medium))
                .foregroundStyle(.secondary)
                .padding(.horizontal, 12)
                .padding(.vertical, 5)
                .background(Capsule().fill(Color.primary.opacity(0.06)))
                .contentShape(Capsule())
            }
            // A plain button, so the label is drawn as written: the arrow
            // stays to the right of the name (a borderless menu moved it left).
            .menuStyle(.button)
            .buttonStyle(.plain)
            .menuIndicator(.hidden)
            .fixedSize()
            .disabled(working)
            .help(working ? "The branch can be changed when the run is over" : "Switch or start a branch")
            .accessibilityLabel("Branch \(chosen ?? status.branch)")
            .onChange(of: status.branch) { chosen = nil }
            .task(id: chosen) {
                guard chosen != nil else { return }
                try? await Task.sleep(for: .seconds(4))
                chosen = nil
            }
            .popover(isPresented: $naming) {
                NameField(title: "New branch from \(status.branch)", placeholder: "wide-lid", text: $name,
                          action: "Create") {
                    model.gitSend("branch_create", project: project, ["name": name])
                    name = ""
                    naming = false
                }
            }
            if !centered { Spacer(minLength: 0) }
        }
        .frame(maxWidth: .infinity, alignment: centered ? .center : .leading)
        .padding(.horizontal, centered ? 0 : 12)
    }

    /// The status says whether this is a repository at all; the branches fill the menu.
    private func ask(_ project: Project) {
        model.gitSend("status", project: project)
        model.gitSend("branches", project: project)
    }
}
