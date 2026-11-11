import AppKit
import SwiftUI

/// Settings as Codex, Claude Code and System Settings lay theirs out: the
/// panes listed down the side under a search field, the pane on the right.
/// Searching narrows both: the side lists only panes with a match, and each
/// pane shows only its matching rows (`SettingsIndex`).
///
/// Nothing here is drawn in the system's accent colour: the chosen pane is a
/// grey tint as in the main sidebar, switches and buttons are tinted with the
/// ink colour, and the search field has no blue ring.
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
            // No `selection:` binding: the list would paint the chosen row in
            // the accent colour. `PaneRow` draws its own grey.
            List {
                SettingsSearchField(text: $query)
                    .listRowSeparator(.hidden)
                ForEach(panes) { item in
                    PaneRow(pane: item, selected: item == (pane ?? .general)) { pane = item }
                }
            }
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
                    case .shortcuts: ShortcutSettings()
                    }
                }
            }
            .environment(\.settingsQuery, query)
            .navigationTitle((pane ?? .general).title)
        }
        .tint(.primary)
        .focusEffectDisabled()
        .frame(width: 780, height: 540)
        // While searching, the pane shown is always one with a match.
        .onChange(of: query) {
            let found = SettingsIndex.panes(query)
            if let pane, found.contains(pane) { return }
            if let first = found.first { pane = first }
        }
    }
}

/// A pane in the side list: its icon and name, a grey tint when chosen and a
/// fainter one under the pointer, as the main sidebar's rows are.
private struct PaneRow: View {
    let pane: SettingsPane
    let selected: Bool
    let choose: () -> Void
    @State private var hovering = false

    var body: some View {
        Button(action: choose) {
            Label(pane.title, systemImage: pane.symbol)
                .frame(maxWidth: .infinity, alignment: .leading)
                .contentShape(.rect)
        }
        .buttonStyle(.plain)
        .listRowBackground(
            RoundedRectangle(cornerRadius: 7, style: .continuous)
                .fill(Color.primary.opacity(selected ? 0.12 : hovering ? 0.055 : 0))
                .padding(.horizontal, 6)
        )
        .onHover { hovering = $0 }
        .accessibilityAddTraits(selected ? .isSelected : [])
    }
}

/// The side's search field: a plain text field with a magnifier, and none of
/// the blue focus ring the system's search field draws.
private struct SettingsSearchField: View {
    @Binding var text: String

    var body: some View {
        HStack(spacing: 6) {
            Image(systemName: "magnifyingglass").foregroundStyle(.secondary)
            TextField("Search", text: $text)
                .textFieldStyle(.plain)
                .focusEffectDisabled()
            if !text.isEmpty {
                Button { text = "" } label: {
                    Image(systemName: "xmark.circle.fill").foregroundStyle(.tertiary)
                }
                .buttonStyle(.plain)
                .accessibilityLabel("Clear search")
            }
        }
        .padding(.horizontal, 8)
        .padding(.vertical, 5)
        .background(Color.primary.opacity(0.06), in: .rect(cornerRadius: 7, style: .continuous))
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

/// One line of a pane: the name, what it is set to (or what it does) under it
/// in grey, and its controls at the right, all centred on the line.
struct SettingLine<Trailing: View>: View {
    let title: String
    var detail: String?
    var middleTruncated = false
    @ViewBuilder var trailing: Trailing

    var body: some View {
        HStack(alignment: .center, spacing: 12) {
            VStack(alignment: .leading, spacing: 2) {
                Text(title)
                if let detail, !detail.isEmpty {
                    Text(detail)
                        .font(.system(size: 13))
                        .foregroundStyle(.secondary)
                        .lineLimit(middleTruncated ? 1 : 3)
                        .truncationMode(.middle)
                        .fixedSize(horizontal: false, vertical: !middleTruncated)
                        .textSelection(.enabled)
                }
            }
            Spacer(minLength: 12)
            trailing
        }
    }
}

extension SettingLine where Trailing == EmptyView {
    init(title: String, detail: String? = nil, middleTruncated: Bool = false) {
        self.init(title: title, detail: detail, middleTruncated: middleTruncated) { EmptyView() }
    }

    init(_ title: String, detail: String? = nil) {
        self.init(title: title, detail: detail) { EmptyView() }
    }
}

/// A status mark in the ink colour: a filled tick when it holds, a hollow
/// cross when it does not. Never green.
struct StatusMark: View {
    let ok: Bool
    var body: some View {
        Image(systemName: ok ? "checkmark.circle.fill" : "xmark.circle")
            .foregroundStyle(ok ? .primary : .secondary)
            .accessibilityLabel(ok ? "Yes" : "No")
    }
}

private struct GeneralSettings: View {
    @Environment(AppModel.self) private var model
    @Environment(\.settingsQuery) private var query
    @AppStorage("projectPath") private var projectPath = ""
    @AppStorage("pythonPath") private var pythonPath = ""
    @State private var confirmInstall = false

    var body: some View {
        @Bindable var model = model
        Form {
            if SettingsIndex.any([.projectFolder, .python, .restart], query) {
                Section {
                    SettingRow(entry: .projectFolder) {
                        SettingLine(title: SettingsIndex.projectFolder.title,
                                    detail: model.projectPath.isEmpty ? "Not set" : model.projectPath,
                                    middleTruncated: true) {
                            Button("Choose…") { choose(directory: true) { projectPath = $0 } }
                        }
                    }
                    SettingRow(entry: .python) {
                        SettingLine(title: SettingsIndex.python.title,
                                    detail: model.pythonPath.isEmpty ? "Not set" : model.pythonPath,
                                    middleTruncated: true) {
                            Button("Choose…") { choose(directory: false) { pythonPath = $0 } }
                        }
                    }
                    SettingRow(entry: .restart) {
                        SettingLine(title: "Pipeline",
                                    detail: "Runs from the project folder. Restart it after changing either setting.") {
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
                }
            }
            if SettingsIndex.any([.keepAwake], query) {
                Section {
                    Toggle(isOn: $model.keepAwake) {
                        VStack(alignment: .leading, spacing: 2) {
                            Text(SettingsIndex.keepAwake.title)
                            Text("Runs take a long time. A Mac that sleeps mid-run loses the run.")
                                .font(.system(size: 13))
                                .foregroundStyle(.secondary)
                        }
                    }
                }
            }
            if SettingsIndex.any([.kernel], query) {
                Section {
                    SettingLine(title: SettingsIndex.kernel.title,
                                detail: model.cad.kernelFound
                                    ? "Builds the part itself and shows it beside the chat. Nothing else has to be open."
                                    : (model.cad.hint.isEmpty ? "Not found on this Mac." : model.cad.hint)) {
                        StatusMark(ok: model.cad.kernelFound)
                    }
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
                SettingLine("Watching", detail: model.fusion.watching.joined(separator: ", "))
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
        SettingLine(title: title) { StatusMark(ok: ok) }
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
                    SettingLine(title: "Model", detail: model.providerModel.isEmpty ? model.providerShort : model.providerModel,
                                middleTruncated: true)
                    if !model.providerHost.isEmpty {
                        SettingLine(title: "Host", detail: model.providerHost, middleTruncated: true)
                    }
                    SettingLine(title: "Reads renders", detail: model.hasVision
                                ? "A vision model looks at each render and checks it against the request."
                                : "No vision model: reviews go by the numbers alone.") {
                        StatusMark(ok: model.hasVision)
                    }
                } header: {
                    Text(SettingsIndex.modelsInUse.title)
                }
            }
            if SettingsIndex.any([.apiKey], query) {
                Section {
                    SettingLine(title: SettingsIndex.apiKey.title,
                                detail: model.keyOK ? "A key is set." : "No key yet. Paste one below to start designing.") {
                        StatusMark(ok: model.keyOK)
                    }
                    SecureField("New key", text: $apiKey, prompt: Text("sk-ant-…"))
                    HStack {
                        if let saved { Text(saved).foregroundStyle(.secondary) }
                        Spacer()
                        Button("Save Key") {
                            saved = model.saveAPIKey(apiKey)
                            apiKey = ""
                        }
                        .disabled(!apiKey.hasPrefix("sk-ant-"))
                    }
                } footer: {
                    Text("Saved to the .env file in the project folder, where the pipeline reads it. Get a key at console.anthropic.com.")
                        .foregroundStyle(.secondary)
                }
            }
        }
        .formStyle(.grouped)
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
        let entry = "ANTHROPIC_API_KEY=\(trimmed)"
        if let i = lines.firstIndex(where: { $0.hasPrefix("ANTHROPIC_API_KEY=") }) {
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
