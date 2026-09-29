import SwiftUI

/// Codex-style sidebar: a couple of top-level actions, then the designs as
/// plain text rows with a status mark and a compact age on the trailing edge.
struct SidebarView: View {
    @Environment(AppModel.self) private var model
    @State private var searching = false
    @State private var renaming: Design.ID?
    @State private var newName = ""
    @FocusState private var searchFocused: Bool

    var body: some View {
        @Bindable var model = model
        List(selection: $model.selection) {
            Section {
                NavRow(title: "New design", symbol: "square.and.pencil") { model.newDesign() }
                if searching {
                    HStack(spacing: 8) {
                        Image(systemName: "magnifyingglass").foregroundStyle(.secondary)
                        TextField("Search designs", text: $model.search)
                            .textFieldStyle(.plain)
                            .focused($searchFocused)
                            .onExitCommand { endSearch() }
                        Button { endSearch() } label: {
                            Image(systemName: "xmark.circle.fill").foregroundStyle(.tertiary)
                        }
                        .buttonStyle(.plain)
                    }
                    .padding(.vertical, 3)
                } else {
                    NavRow(title: "Search", symbol: "magnifyingglass") {
                        searching = true
                        searchFocused = true
                    }
                }
            }

            if !yours.isEmpty {
                Section("Designs") {
                    ForEach(yours) { row($0) }
                }
            }
            if !earlier.isEmpty {
                Section("Earlier runs") {
                    ForEach(earlier) { row($0) }
                }
            }
        }
        .listStyle(.sidebar)
        // A little transparent: the desktop shows through, blurred.
        .scrollContentBackground(.hidden)
        .background(BehindWindowBlur().ignoresSafeArea())
        .safeAreaInset(edge: .bottom) {
            SettingsLink {
                Label("Settings", systemImage: "gearshape")
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .contentShape(.rect)
            }
            .buttonStyle(.plain)
            .padding(.horizontal, 18)
            .padding(.vertical, 12)
        }
        .alert("Rename design", isPresented: Binding(get: { renaming != nil },
                                                      set: { if !$0 { renaming = nil } })) {
            TextField("Name", text: $newName)
            Button("Rename") {
                if let id = renaming { model.rename(id, to: newName) }
                renaming = nil
            }
            Button("Cancel", role: .cancel) { renaming = nil }
        }
    }

    private func row(_ design: Design) -> some View {
        DesignRow(design: design, working: model.busySession == design.id)
            .tag(design.id)
            .contextMenu {
                if !design.imported {
                    Button("Rename…") {
                        newName = design.name
                        renaming = design.id
                    }
                }
                if let dir = design.runDir {
                    Button("Show Run Folder in Finder") {
                        NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: dir)])
                    }
                }
                if !design.imported {
                    Divider()
                    Button("Delete", role: .destructive) { model.delete(design.id) }
                        .disabled(model.busySession == design.id)
                }
            }
    }

    private func endSearch() {
        model.search = ""
        searching = false
    }

    private var filtered: [Design] {
        let query = model.search.trimmingCharacters(in: .whitespaces)
        let sorted = model.designs.sorted { $0.updated > $1.updated }
        guard !query.isEmpty else { return sorted }
        return sorted.filter { design in
            design.name.localizedCaseInsensitiveContains(query)
                || design.items.contains { $0.kind == .user && $0.text.localizedCaseInsensitiveContains(query) }
        }
    }

    private var yours: [Design] { filtered.filter { !$0.imported } }
    private var earlier: [Design] { filtered.filter(\.imported) }
}

private struct NavRow: View {
    let title: String
    let symbol: String
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            Label(title, systemImage: symbol)
                .foregroundStyle(.primary)
                .frame(maxWidth: .infinity, alignment: .leading)
                .contentShape(.rect)
        }
        .buttonStyle(.plain)
        .padding(.vertical, 3)
        .listItemTint(.monochrome)
    }
}

struct DesignRow: View {
    let design: Design
    let working: Bool

    var body: some View {
        HStack(spacing: 8) {
            Text(design.name)
                .lineLimit(1)
            Spacer(minLength: 6)
            statusMark
            TimelineView(.periodic(from: .now, by: 60)) { context in
                Text(shortAge(design.updated, now: context.date))
                    .font(.callout)
                    .monospacedDigit()
                    .foregroundStyle(.secondary)
            }
        }
        .padding(.vertical, 3)
        .padding(.leading, 4)
        .accessibilityElement(children: .combine)
        .accessibilityValue(design.status.label)
    }

    @ViewBuilder private var statusMark: some View {
        switch design.status {
        case .running where working:
            ProgressView().controlSize(.mini)
        case .waiting where working:
            Circle().fill(.blue).frame(width: 7, height: 7)
                .help("Needs your answer")
        case .paused where working:
            Image(systemName: "pause.fill").font(.caption2).foregroundStyle(.secondary)
        case .failed:
            Image(systemName: "exclamationmark.circle").font(.caption).foregroundStyle(.secondary)
                .help("Failed")
        default:
            EmptyView()
        }
    }
}
