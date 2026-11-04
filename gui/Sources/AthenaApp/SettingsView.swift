import AppKit
import SwiftUI

/// Settings as Codex, Claude Code and System Settings lay theirs out: the
/// panes listed down the side under a search field, the pane on the right.
/// Searching narrows both: the side lists only panes with a match, and each
/// pane shows only its matching rows (`SettingsIndex`).
struct SettingsView: View {
    @State private var pane: SettingsPane?
    @State private var query: String

    init(pane: SettingsPane = .general, query: String = "") {
        _pane = State(initialValue: SettingsIndex.panes(query).contains(pane)
                      ? pane : SettingsIndex.panes(query).first ?? pane)
        _query = State(initialValue: query)
    }

    var body: some View {
        let panes = SettingsIndex.panes(query)
        NavigationSplitView {
            List(selection: $pane) {
                ForEach(panes) { pane in
                    Label(pane.title, systemImage: pane.symbol)
                        .tag(pane)
                }
            }
            .searchable(text: $query, placement: .sidebar, prompt: "Search")
            .navigationSplitViewColumnWidth(min: 190, ideal: 210, max: 240)
            .toolbar(removing: .sidebarToggle)
        } detail: {
            Group {
                if panes.isEmpty {
                    ContentUnavailableView.search(text: query)
                } else {
                    switch pane ?? .general {
                    case .general: GeneralSettings()
                    case .models: ModelSettings()
                    case .cad: CADSettings()
                    case .shortcuts: ShortcutSettings()
                    }
                }
            }
            .environment(\.settingsQuery, query)
            .navigationTitle((pane ?? .general).title)
        }
        .frame(width: 780, height: 540)
        // While searching, the pane shown is always one with a match.
        .onChange(of: query) {
            let found = SettingsIndex.panes(query)
            if let pane, found.contains(pane) { return }
            if let first = found.first { pane = first }
        }
    }
}

extension EnvironmentValues {
    /// What Settings' search field holds; empty when nothing is searched.
    @Entry var settingsQuery = ""
}

/// A row of a settings pane that hides itself when the search does not find it.
struct SettingRow<Content: View>: View {
    @Environment(\.settingsQuery) private var query
    let entry: SettingsEntry
    @ViewBuilder var content: Content

    var body: some View {
        if SettingsIndex.matches(entry, query) { content }
    }
}

private struct GeneralSettings: View {
    @Environment(AppModel.self) private var model
    @Environment(\.settingsQuery) private var query
    @AppStorage("projectPath") private var projectPath = ""
    @AppStorage("pythonPath") private var pythonPath = ""

    var body: some View {
        @Bindable var model = model
        Form {
            if SettingsIndex.any([.projectFolder, .python, .restart], query) {
                Section {
                    SettingRow(entry: .projectFolder) {
                        LabeledContent(SettingsIndex.projectFolder.title) {
                            HStack {
                                Text(model.projectPath).truncationMode(.middle).lineLimit(1)
                                    .foregroundStyle(.secondary)
                                Button("Choose…") { choose(directory: true) { projectPath = $0 } }
                            }
                        }
                    }
                    SettingRow(entry: .python) {
                        LabeledContent(SettingsIndex.python.title) {
                            HStack {
                                Text(model.pythonPath).truncationMode(.middle).lineLimit(1)
                                    .foregroundStyle(.secondary)
                                Button("Choose…") { choose(directory: false) { pythonPath = $0 } }
                            }
                        }
                    }
                    SettingRow(entry: .restart) {
                        HStack {
                            Spacer()
                            if !projectPath.isEmpty || !pythonPath.isEmpty {
                                Button("Use Defaults") {
                                    projectPath = ""
                                    pythonPath = ""
                                    model.startBridge()
                                }
                            }
                            Button(SettingsIndex.restart.title) { model.startBridge() }
                        }
                    }
                } footer: {
                    Text("The pipeline runs from the project folder.")
                        .foregroundStyle(.secondary)
                }
            }
            if SettingsIndex.any([.keepAwake], query) {
                Section {
                    Toggle(SettingsIndex.keepAwake.title, isOn: $model.keepAwake)
                } footer: {
                    Text("Runs take a long time. A Mac that sleeps mid-run loses the run.")
                        .foregroundStyle(.secondary)
                }
            }
        }
        .formStyle(.grouped)
    }

    private func choose(directory: Bool, then set: @escaping (String) -> Void) {
        let panel = NSOpenPanel()
        panel.canChooseDirectories = directory
        panel.canChooseFiles = !directory
        panel.allowsMultipleSelection = false
        panel.showsHiddenFiles = !directory
        if panel.runModal() == .OK, let url = panel.url {
            set(url.path)
            model.startBridge()
        }
    }
}

private struct ModelSettings: View {
    @Environment(AppModel.self) private var model
    @Environment(\.settingsQuery) private var query
    @State private var apiKey = ""
    @State private var saved: String?

    var body: some View {
        Form {
            if SettingsIndex.any([.modelsInUse], query), !model.providerShort.isEmpty {
                Section {
                    LabeledContent(SettingsIndex.modelsInUse.title, value: model.providerShort)
                }
            }
            if SettingsIndex.any([.apiKey], query) {
                Section {
                    LabeledContent(SettingsIndex.apiKey.title) {
                        Label(model.keyOK ? "A key is set" : "No key yet",
                              systemImage: model.keyOK ? "checkmark.circle" : "xmark.circle")
                            .foregroundStyle(model.keyOK ? .green : .secondary)
                    }
                    SecureField("New key", text: $apiKey, prompt: Text("nvapi-…"))
                    HStack {
                        if let saved { Text(saved).foregroundStyle(.secondary) }
                        Spacer()
                        Button("Save Key") {
                            saved = model.saveAPIKey(apiKey)
                            apiKey = ""
                        }
                        .disabled(!apiKey.hasPrefix("nvapi-"))
                    }
                } footer: {
                    Text("Saved to the .env file in the project folder, where the pipeline reads it. Get a free key at build.nvidia.com.")
                        .foregroundStyle(.secondary)
                }
            }
        }
        .formStyle(.grouped)
    }
}

/// Athena builds in its own CAD; there is nothing to choose. What is left is
/// whether the kernel is on this Mac, and, while it is not and the pipeline
/// has fallen back to Fusion, the Fusion add-in's state.
private struct CADSettings: View {
    @Environment(AppModel.self) private var model
    @Environment(\.settingsQuery) private var query
    @State private var confirmInstall = false

    var body: some View {
        Form {
            if SettingsIndex.any([.kernel], query) {
                Section {
                    LabeledContent(SettingsIndex.kernel.title) {
                        Label(model.cad.kernelFound ? "On this Mac" : "Not found",
                              systemImage: model.cad.kernelFound ? "checkmark.circle" : "xmark.circle")
                            .foregroundStyle(model.cad.kernelFound ? .green : .secondary)
                    }
                    if !model.cad.kernelFound && !model.cad.hint.isEmpty {
                        Text(model.cad.hint)
                            .font(.system(size: 13))
                            .foregroundStyle(.secondary)
                            .textSelection(.enabled)
                    }
                } footer: {
                    Text("Athena builds the part itself and shows it beside the chat. Nothing else has to be open.")
                        .foregroundStyle(.secondary)
                }
            }
            if !model.cad.isKernel && SettingsIndex.any([.fusion], query) {
                fusionSection
            }
        }
        .formStyle(.grouped)
        .confirmationDialog("Point Fusion's add-in at this folder?", isPresented: $confirmInstall) {
            Button("Install Add-in") { model.installAddin() }
        } message: {
            Text("This replaces the installed Athena Action Runner with the copy in \(model.root).")
        }
    }

    /// Only while the pipeline is building in Fusion because the kernel is
    /// missing: Fusion is frozen and on its way out (`CAD_BACKEND.md` §11).
    private var fusionSection: some View {
        Section {
            row("Add-in installed", model.fusion.installed)
            row("Watching this project folder", model.fusion.matches)
            row("Fusion has answered", model.fusion.responded)
            if !model.fusion.watching.isEmpty && !model.fusion.matches {
                LabeledContent("Watching", value: model.fusion.watching.joined(separator: ", "))
            }
            HStack {
                Button("Check Again") { model.refreshStatus() }
                Spacer()
                Button("Point the Add-in Here…") { confirmInstall = true }
            }
            if let output = model.installOutput {
                Text(output)
                    .font(.system(size: 13))
                    .foregroundStyle(.secondary)
                    .textSelection(.enabled)
            }
        } header: {
            Text(SettingsIndex.fusion.title)
        } footer: {
            Text("Until Athena's CAD is on this Mac, designs are built in Fusion. In Fusion, choose Utilities > Add-Ins, select Athena Action Runner, then Stop and Run.")
                .foregroundStyle(.secondary)
        }
    }

    private func row(_ title: String, _ ok: Bool) -> some View {
        LabeledContent(title) {
            Image(systemName: ok ? "checkmark.circle.fill" : "xmark.circle")
                .foregroundStyle(ok ? .green : .secondary)
        }
    }
}

extension AppModel {
    /// Write the key into the project's `.env`, replacing any earlier one,
    /// then restart the pipeline so it reads it. Returns what to tell the user.
    func saveAPIKey(_ key: String) -> String {
        let trimmed = key.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return "Nothing to save." }
        let url = URL(fileURLWithPath: projectPath).appendingPathComponent(".env")
        var lines = (try? String(contentsOf: url, encoding: .utf8))?
            .components(separatedBy: "\n") ?? []
        let entry = "NVIDIA_API_KEY=\(trimmed)"
        if let i = lines.firstIndex(where: { $0.hasPrefix("NVIDIA_API_KEY=") }) {
            lines[i] = entry
        } else {
            lines.insert(entry, at: 0)
        }
        do {
            try lines.joined(separator: "\n").write(to: url, atomically: true, encoding: .utf8)
        } catch {
            return "Couldn't write \(url.path): \(error.localizedDescription)"
        }
        startBridge()
        return "Saved. The pipeline restarted with the new key."
    }
}
