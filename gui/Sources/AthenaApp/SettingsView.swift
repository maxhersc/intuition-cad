import AppKit
import SwiftUI

/// Settings as Linear lays theirs out: the panes listed down the side on the
/// window's own colour, under a search field, and the chosen pane a panel set
/// into the window (`InsetPanel`) holding one centred column: the pane's name
/// large, then its settings in cards, each row a name and what it does in grey
/// on the left and its control on the right, hairlines between the rows.
/// Searching narrows both: the side lists only panes with a match, and each
/// pane shows only its matching rows (`SettingsIndex`).
///
/// Nothing here is drawn in the system's accent colour: the chosen pane is a
/// grey tint as in the main sidebar, switches and buttons are tinted with the
/// ink colour, and the search field has no blue ring.
struct SettingsView: View {
    @State private var pane: SettingsPane?
    @State private var query: String
    /// Puts the design back in the window; Esc does the same.
    var back: (() -> Void)?

    init(pane: SettingsPane = .general, query: String = "", back: (() -> Void)? = nil) {
        self.back = back
        _pane = State(initialValue: SettingsIndex.panes(query).contains(pane)
                      ? pane : SettingsIndex.panes(query).first ?? pane)
        _query = State(initialValue: query)
    }

    var body: some View {
        let panes = SettingsIndex.panes(query)
        // The list of panes is always shown: closing the app's own sidebar
        // first and then opening Settings (⌘,) must not leave it without one.
        NavigationSplitView(columnVisibility: .constant(.all)) {
            // No `selection:` binding: the list would paint the chosen row in
            // the accent colour. `PaneRow` draws its own grey.
            SettingsSidebar(panes: panes, pane: $pane, query: $query, back: back)
            .navigationSplitViewColumnWidth(min: 190, ideal: 210, max: 240)
            .toolbar(removing: .sidebarToggle)
        } detail: {
            Group {
                if panes.isEmpty {
                    ContentUnavailableView.search(text: query)
                } else {
                    switch pane ?? .general {
                    case .general: GeneralSettings()
                    case .appearance: AppearanceSettings()
                    case .models: ModelSettings()
                    case .shortcuts: ShortcutSettings()
                    }
                }
            }
            .environment(\.settingsQuery, query)
            .navigationTitle((pane ?? .general).title)
            .toolbar(removing: .title)
            .toolbar { KeepTitleBarHeight() }
            .toolbarBackgroundVisibility(.hidden, for: .windowToolbar)
            .modifier(InsetPanel(sidebar: true))
        }
        .containerBackground(Ground.window, for: .window)
        .tint(.primary)
        .focusEffectDisabled()
        .background {
            // Esc leaves Settings, unless a shortcut is being recorded (that
            // takes the key first).
            if let back {
                Button("Back to App", action: back)
                    .keyboardShortcut(.cancelAction)
                    .opacity(0)
                    .frame(width: 0, height: 0)
                    .accessibilityHidden(true)
            }
        }
        // While searching, the pane shown is always one with a match.
        .onChange(of: query) {
            let found = SettingsIndex.panes(query)
            if let pane, found.contains(pane) { return }
            if let first = found.first { pane = first }
        }
    }
}

/// The side list: back to the design, the search field and the panes.
/// A plain stack, not a `List`: a list insets each kind of row differently and
/// tints its icons with the accent colour. Every row starts its icon at the
/// same left edge.
struct SettingsSidebar: View {
    let panes: [SettingsPane]
    @Binding var pane: SettingsPane?
    @Binding var query: String
    var back: (() -> Void)?

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 2) {
                if let back { BackRow(action: back) }
                SettingsSearchField(text: $query)
                    .padding(.vertical, 6)
                ForEach(panes) { item in
                    PaneRow(pane: item, selected: item == (pane ?? .general)) { pane = item }
                }
            }
            .padding(.horizontal, 10)
            .padding(.top, 8)
        }
        .background(Ground.window.ignoresSafeArea())
    }
}

/// One row of the side list: an optional icon in a fixed 18 pt box and a name,
/// a grey tint when chosen and a fainter one under the pointer. The back row
/// has an icon; the panes are names alone.
private struct SideRow: View {
    let title: String
    var symbol: String?
    var selected = false
    var muted = false
    let action: () -> Void
    @State private var hovering = false

    var body: some View {
        Button(action: action) {
            HStack(spacing: 8) {
                if let symbol {
                    Image(systemName: symbol)
                        .font(.system(size: 13))
                        .foregroundStyle(muted || !selected ? .secondary : .primary)
                        .frame(width: SideRowMetrics.icon)
                }
                Text(title)
                    .foregroundStyle(muted ? .secondary : .primary)
                Spacer(minLength: 0)
            }
            .padding(.horizontal, SideRowMetrics.inset)
            .frame(height: 30)
            .background(
                RoundedRectangle(cornerRadius: 6, style: .continuous)
                    .fill(Color.primary.opacity(selected ? 0.09 : hovering ? 0.045 : 0))
            )
            .contentShape(.rect)
        }
        .buttonStyle(.plain)
        .onHover { hovering = $0 }
        .accessibilityAddTraits(selected ? .isSelected : [])
    }
}

enum SideRowMetrics {
    /// The icon's box, and how far in from the row's edge it starts.
    static let icon: CGFloat = 18
    static let inset: CGFloat = 8
}

private struct BackRow: View {
    let action: () -> Void
    var body: some View { SideRow(title: "Back to app", symbol: "chevron.left", muted: true, action: action) }
}

/// A pane in the side list.
private struct PaneRow: View {
    let pane: SettingsPane
    let selected: Bool
    let choose: () -> Void
    var body: some View { SideRow(title: pane.title, selected: selected, action: choose) }
}

/// The side's search field: a plain text field with a magnifier, and none of
/// the blue focus ring the system's search field draws.
private struct SettingsSearchField: View {
    @Binding var text: String

    var body: some View {
        HStack(spacing: 8) {
            Image(systemName: "magnifyingglass").foregroundStyle(.secondary)
                .font(.system(size: 13))
                .frame(width: SideRowMetrics.icon)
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
        .padding(.horizontal, SideRowMetrics.inset)
        .frame(height: 30)
        .background(Color.primary.opacity(0.05), in: .rect(cornerRadius: 6, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: 6, style: .continuous).strokeBorder(Ground.line, lineWidth: 1))
    }
}

extension EnvironmentValues {
    /// What Settings' search field holds; empty when nothing is searched.
    @Entry var settingsQuery = ""
}

/// A pane's page: its name large, then its cards, in one column centred in
/// the panel and scrolling under nothing (the panel starts below the bar).
struct SettingsPage<Content: View>: View {
    let title: String
    @ViewBuilder var content: Content

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 26) {
                Text(title)
                    .font(.system(size: 22, weight: .semibold))
                    .accessibilityAddTraits(.isHeader)
                content
            }
            .frame(maxWidth: 620, alignment: .leading)
            .frame(maxWidth: .infinity)
            .padding(.horizontal, 32)
            .padding(.top, 30)
            .padding(.bottom, 36)
        }
        .background(Ground.chat)
    }
}

/// A group of settings: an optional heading, a rounded card whose rows are
/// ruled off from one another by hairlines, and an optional note under it.
struct SettingsCard<Content: View>: View {
    var header: String?
    var footer: String?
    @ViewBuilder var content: Content

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            if let header {
                Text(header)
                    .font(.system(size: 13, weight: .medium))
                    .foregroundStyle(.secondary)
            }
            Group(subviews: content) { rows in
                VStack(spacing: 0) {
                    ForEach(rows) { row in
                        if row.id != rows.first?.id { Rectangle().fill(Ground.line).frame(height: 1) }
                        row
                            .padding(.horizontal, 16)
                            .padding(.vertical, 12)
                            .frame(maxWidth: .infinity, alignment: .leading)
                    }
                }
            }
            .background(Ground.raised, in: .rect(cornerRadius: 8, style: .continuous))
            .overlay(RoundedRectangle(cornerRadius: 8, style: .continuous).strokeBorder(Ground.line, lineWidth: 1))
            if let footer {
                Text(footer)
                    .font(.system(size: 12.5))
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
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

/// The Updates row: the version, whether new ones are looked for by
/// themselves, and a button to look now. A build with no update feed says so
/// and shows no controls (UpdaterModel.isConfigured).
private struct UpdateSettingLine: View {
    @ObservedObject private var updater = UpdaterModel.shared

    var body: some View {
        SettingLine(title: SettingsIndex.updates.title, detail: detail) {
            if updater.isConfigured {
                Toggle("Check for updates automatically", isOn: $updater.automatic)
                    .labelsHidden()
                    .toggleStyle(.switch)
                Button("Check Now") { updater.checkNow() }
                    .disabled(!updater.canCheck)
            }
        }
    }

    private var detail: String {
        let version = UpdaterModel.versionText
        if updater.isConfigured {
            return "Version \(version). New versions are downloaded from the address in the app and checked against its key before they are installed."
        }
        return "Version \(version). This build has no update feed, so it does not update itself."
    }
}

private struct GeneralSettings: View {
    @Environment(AppModel.self) private var model
    @Environment(\.settingsQuery) private var query
    @AppStorage("projectPath") private var projectPath = ""
    @AppStorage("pythonPath") private var pythonPath = ""

    var body: some View {
        @Bindable var model = model
        SettingsPage(title: SettingsPane.general.title) {
            if SettingsIndex.any([.projectFolder, .python, .restart], query) {
                SettingsCard(header: "Project") {
                    if SettingsIndex.matches(.projectFolder, query) {
                        SettingLine(title: SettingsIndex.projectFolder.title,
                                    detail: model.projectPath.isEmpty ? "Not set" : model.projectPath,
                                    middleTruncated: true) {
                            Button("Choose…") { choose(directory: true) { projectPath = $0 } }
                        }
                    }
                    if SettingsIndex.matches(.python, query) {
                        SettingLine(title: SettingsIndex.python.title,
                                    detail: model.pythonPath.isEmpty ? "Not set" : model.pythonPath,
                                    middleTruncated: true) {
                            Button("Choose…") { choose(directory: false) { pythonPath = $0 } }
                        }
                    }
                    if SettingsIndex.matches(.restart, query) {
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
                SettingsCard(header: "Power") {
                    SettingLine(title: SettingsIndex.keepAwake.title,
                                detail: "Runs take a long time. A Mac that sleeps mid-run loses the run.") {
                        Toggle(SettingsIndex.keepAwake.title, isOn: $model.keepAwake)
                            .labelsHidden()
                            .toggleStyle(.switch)
                    }
                }
            }
            if SettingsIndex.any([.updates], query) {
                SettingsCard(header: "Updates") {
                    UpdateSettingLine()
                }
            }
            if SettingsIndex.any([.kernel], query) {
                SettingsCard(header: "CAD") {
                    SettingLine(title: SettingsIndex.kernel.title,
                                detail: model.cad.kernelFound
                                    ? "Builds the part itself and shows it beside the chat. Nothing else has to be open."
                                    : (model.cad.hint.isEmpty ? "Not found on this Mac." : model.cad.hint)) {
                        StatusMark(ok: model.cad.kernelFound)
                    }
                }
            }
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

    var body: some View {
        SettingsPage(title: SettingsPane.models.title) {
            if SettingsIndex.any([.providers], query) {
                VStack(alignment: .leading, spacing: 12) {
                    Text(SettingsIndex.providers.title)
                        .font(.system(size: 13, weight: .medium))
                        .foregroundStyle(.secondary)
                    if model.providerList.isEmpty {
                        Text("The pipeline has not said which providers there are. It starts when a project folder is set.")
                            .font(.system(size: 13)).foregroundStyle(.secondary)
                    }
                    ForEach(model.providerList) { provider in
                        ProviderCard(provider: provider)
                    }
                    Text("A saved key is kept in a file in Intuition CAD's folder in Application Support, readable only by you, and is never shown again. Every provider that has a key and models is in the model menu of the message box.")
                        .font(.system(size: 12)).foregroundStyle(.secondary)
                }
            }
            if SettingsIndex.any([.addProvider], query) {
                AddProviderCard(title: SettingsIndex.addProvider.title)
            }
        }
    }
}
