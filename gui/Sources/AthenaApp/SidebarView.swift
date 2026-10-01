import SwiftUI
import UniformTypeIdentifiers

/// Codex-style sidebar: a couple of top-level actions, then the designs as
/// plain text rows with a status mark and a compact age on the trailing edge.
/// What a dragged project row carries. A private type rather than text, so
/// dropping a row on the message box or a text field does nothing instead of
/// pasting its id.
struct ProjectDrag: Codable, Transferable {
    var id: Project.ID

    static var transferRepresentation: some TransferRepresentation {
        CodableRepresentation(contentType: .data)
    }
}

/// The sidebar's text size: the conversation's, so the two read as one app.
let sidebarFont = Font.system(size: 15)

struct SidebarView: View {
    @Environment(AppModel.self) private var model
    @State private var searching = false
    @State private var renaming: Design.ID?
    @State private var newName = ""
    @State private var renamingProject: Project.ID?
    @State private var removingProject: Project?

    var body: some View {
        @Bindable var model = model
        List(selection: $model.selection) {
            Section {
                NavRow(title: "New design", symbol: "square.and.pencil") { model.newDesign() }
                if searching {
                    HStack(spacing: 8) {
                        Image(systemName: "magnifyingglass").foregroundStyle(.secondary)
                            .imageScale(.small)
                        SidebarSearchField(text: $model.search, placeholder: "Search designs",
                                           onEscape: endSearch)
                            .frame(height: 20)
                        Button { endSearch() } label: {
                            Image(systemName: "xmark.circle.fill").foregroundStyle(.tertiary)
                        }
                        .buttonStyle(.plain)
                    }
                    .font(sidebarFont)
                    .padding(.vertical, 3)
                } else {
                    NavRow(title: "Search", symbol: "magnifyingglass") {
                        searching = true
                        model.searchActive = true
                    }
                }
            }

            if !model.projects.isEmpty || model.search.isEmpty {
                Section {
                    ForEach(visibleProjects) { project in
                        ProjectRow(
                            project: project,
                            toggle: { model.setExpanded(project.id, !project.expanded) },
                            newDesign: { model.newDesign(in: project.id) },
                            showInFinder: { NSWorkspace.shared.activateFileViewerSelecting([project.url]) },
                            rename: {
                                newName = project.name
                                renamingProject = project.id
                            },
                            remove: { removingProject = project },
                            dropped: { model.moveProject($0, onto: project.id) })
                        if project.expanded || !model.search.isEmpty {
                            let designs = inProject(project)
                            ForEach(designs) { row($0).padding(.leading, 18) }
                            if designs.isEmpty && model.search.isEmpty {
                                Text("No designs")
                                    .font(sidebarFont)
                                    .foregroundStyle(.tertiary)
                                    .padding(.leading, 40)
                            }
                        }
                    }
                } header: {
                    ProjectsHeader(sort: $model.projectSort, add: addProject)
                }
            }

            if !yours.isEmpty {
                Section {
                    ForEach(yours) { row($0) }
                } header: {
                    Text("Designs").font(.system(size: 15))
                }
            }
            if !earlier.isEmpty {
                Section {
                    ForEach(earlier) { row($0) }
                } header: {
                    Text("Earlier runs").font(.system(size: 15))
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
                    .font(sidebarFont)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .contentShape(.rect)
            }
            .buttonStyle(.plain)
            .padding(.horizontal, 12)
            .padding(.vertical, 12)
        }
        .alert("Rename project", isPresented: Binding(get: { renamingProject != nil },
                                                       set: { if !$0 { renamingProject = nil } })) {
            TextField("Name", text: $newName)
            Button("Rename") {
                if let id = renamingProject { model.renameProject(id, to: newName) }
                renamingProject = nil
            }
            Button("Cancel", role: .cancel) { renamingProject = nil }
        }
        .confirmationDialog("Remove \(removingProject?.name ?? "project")?",
                            isPresented: Binding(get: { removingProject != nil },
                                                 set: { if !$0 { removingProject = nil } }),
                            titleVisibility: .visible) {
            Button("Remove Project") {
                if let project = removingProject { model.removeProject(project.id, deleteDesigns: false) }
                removingProject = nil
            }
            Button("Remove Project and Delete Its Designs", role: .destructive) {
                if let project = removingProject { model.removeProject(project.id, deleteDesigns: true) }
                removingProject = nil
            }
            Button("Cancel", role: .cancel) { removingProject = nil }
        } message: {
            Text("The folder and the files in it are not touched. Its designs stay in Athena unless you delete them too.")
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

    private func addProject() {
        let panel = NSOpenPanel()
        panel.title = "Add Project"
        panel.message = "Choose a folder. Designs started in it save their results there."
        panel.prompt = "Add Project"
        panel.canChooseFiles = false
        panel.canChooseDirectories = true
        panel.canCreateDirectories = true
        panel.allowsMultipleSelection = false
        if panel.runModal() == .OK, let url = panel.url { model.addProject(url) }
    }

    private func endSearch() {
        model.search = ""
        searching = false
        model.searchActive = false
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

    private func inProject(_ project: Project) -> [Design] {
        filtered.filter { !$0.imported && $0.projectID == project.id }
    }

    /// While searching, only the projects with a match (or a matching name)
    /// stay on screen; otherwise every project does, even an empty one.
    private var visibleProjects: [Project] {
        let query = model.search.trimmingCharacters(in: .whitespaces)
        guard !query.isEmpty else { return model.orderedProjects }
        return model.orderedProjects.filter {
            !inProject($0).isEmpty || $0.name.localizedCaseInsensitiveContains(query)
        }
    }

    private var yours: [Design] {
        filtered.filter { design in
            !design.imported && (design.projectID == nil
                || !model.projects.contains { $0.id == design.projectID })
        }
    }
    private var earlier: [Design] { filtered.filter(\.imported) }
}

/// Three centred lines, widest on top and a lot shorter at the bottom. The
/// system's own sort symbol tapers too little to read, so this one is drawn.
private struct SortGlyph: Shape {
    func path(in rect: CGRect) -> Path {
        var path = Path()
        // (share of the width, share of the height) for each line.
        for (width, y) in [(1.0, 0.1), (0.6, 0.5), (0.2, 0.9)] as [(CGFloat, CGFloat)] {
            let length = rect.width * width
            let x = rect.midX - length / 2
            path.move(to: CGPoint(x: x, y: rect.minY + rect.height * y))
            path.addLine(to: CGPoint(x: x + length, y: rect.minY + rect.height * y))
        }
        return path
    }
}

/// "Projects", with the add-folder button always in view, a little in from the
/// edge so it lines up with the ages in the rows below.
private struct ProjectsHeader: View {
    @Binding var sort: ProjectSort
    let add: () -> Void

    var body: some View {
        HStack(spacing: 12) {
            Text("Projects").font(.system(size: 15))
            Spacer()
            Menu {
                Picker("Sort projects", selection: $sort) {
                    ForEach(ProjectSort.allCases, id: \.self) { Text($0.label).tag($0) }
                }
                .pickerStyle(.inline)
            } label: {
                SortGlyph()
                    .stroke(.foreground, style: StrokeStyle(lineWidth: 1.5, lineCap: .round))
                    .frame(width: 19, height: 11.5)
            }
            // `.button` + `.plain` draws it exactly like the folder button
            // beside it; the borderless menu style shrinks and greys the symbol.
            .menuStyle(.button)
            .buttonStyle(.plain)
            .menuIndicator(.hidden)
            .fixedSize()
            .help("Sort projects")
            Button(action: add) {
                Image(systemName: "folder.badge.plus")
                    .font(.system(size: 15))
            }
            .buttonStyle(.plain)
            .help("Add a project folder")
            // Its left edge lines up with the left edge of the ages ("53w")
            // in the rows below.
            .padding(.trailing, 25)
        }
        .padding(.bottom, 8)
    }
}

/// One project, as Codex draws it: a folder and its name like any other row,
/// with the new-design and "…" buttons appearing on hover. Clicking it folds
/// the designs underneath.
private struct ProjectRow: View {
    let project: Project
    let toggle: () -> Void
    let newDesign: () -> Void
    let showInFinder: () -> Void
    let rename: () -> Void
    let remove: () -> Void
    let dropped: (Project.ID) -> Void
    @State private var hovering = false
    @State private var dropTargeted = false

    var body: some View {
        HStack(spacing: 8) {
            Image(systemName: project.exists ? "folder" : "exclamationmark.triangle")
                .foregroundStyle(.secondary)
            Text(project.name).lineLimit(1)
            Spacer(minLength: 4)
            Menu {
                menuItems
            } label: {
                Image(systemName: "ellipsis")
            }
            .menuStyle(.borderlessButton)
            .menuIndicator(.hidden)
            .fixedSize()
            .opacity(hovering ? 1 : 0)
            Button(action: newDesign) {
                Image(systemName: "square.and.pencil")
            }
            .buttonStyle(.plain)
            .help("New design in \(project.name)")
            .opacity(hovering ? 1 : 0)
        }
        .font(sidebarFont)
        .foregroundStyle(.primary)
        .padding(.vertical, 3)
        .contentShape(.rect)
        .onTapGesture(perform: toggle)
        .onHover { hovering = $0 }
        // Drag a folder to reorder it. The line shows where it will land.
        .overlay(alignment: .top) {
            if dropTargeted {
                Rectangle().fill(.tint).frame(height: 2)
            }
        }
        .draggable(ProjectDrag(id: project.id))
        .dropDestination(for: ProjectDrag.self) { items, _ in
            guard let item = items.first else { return false }
            dropped(item.id)
            return true
        } isTargeted: { dropTargeted = $0 }
        .contextMenu { menuItems }
        .help(project.exists ? project.path : "\(project.path) was not found. Designs here cannot save to it.")
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(.isButton)
        .accessibilityLabel(project.name)
        .accessibilityValue(project.exists ? "" : "Folder not found")
        .accessibilityAction(named: "Show or hide designs", toggle)
        .accessibilityAction(named: "New design", newDesign)
    }

    @ViewBuilder private var menuItems: some View {
        Button("New Design in \(project.name)", action: newDesign)
        Button("Show in Finder", action: showInFinder)
            .disabled(!project.exists)
        Divider()
        Button("Rename…", action: rename)
        Button("Remove…", role: .destructive, action: remove)
    }
}

/// The search box. SwiftUI's own text field draws a white background, which is
/// invisible on the white message box and a plain white rectangle on the grey
/// sidebar, so this is an AppKit field that draws none. It takes focus as soon
/// as it appears and gives it up on Escape.
private struct SidebarSearchField: NSViewRepresentable {
    @Binding var text: String
    let placeholder: String
    let onEscape: () -> Void

    func makeNSView(context: Context) -> NSTextField {
        let field = NSTextField()
        field.delegate = context.coordinator
        field.isBordered = false
        field.drawsBackground = false
        field.focusRingType = .none
        field.font = .systemFont(ofSize: 15)
        field.placeholderAttributedString = NSAttributedString(
            string: placeholder,
            attributes: [.foregroundColor: NSColor.secondaryLabelColor, .font: NSFont.systemFont(ofSize: 15)])
        field.isEditable = true
        field.isSelectable = true
        field.lineBreakMode = .byTruncatingTail
        field.stringValue = text
        // A beat later than the view appearing, so it wins the focus the
        // message box gives up when the search opens.
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.1) { field.window?.makeFirstResponder(field) }
        return field
    }

    func updateNSView(_ field: NSTextField, context: Context) {
        context.coordinator.parent = self
        if field.stringValue != text { field.stringValue = text }
    }

    func makeCoordinator() -> Coordinator { Coordinator(self) }

    final class Coordinator: NSObject, NSTextFieldDelegate {
        var parent: SidebarSearchField
        init(_ parent: SidebarSearchField) { self.parent = parent }

        func controlTextDidChange(_ notification: Notification) {
            if let field = notification.object as? NSTextField { parent.text = field.stringValue }
        }

        func control(_ control: NSControl, textView: NSTextView, doCommandBy selector: Selector) -> Bool {
            guard selector == #selector(NSResponder.cancelOperation(_:)) else { return false }
            parent.onEscape()
            return true
        }
    }
}

private struct NavRow: View {
    let title: String
    let symbol: String
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            Label(title, systemImage: symbol)
                .font(sidebarFont)
                // A step below the sidebar's usual icon size, so they sit
                // lighter beside the text.
                .imageScale(.small)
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
                    .font(.system(size: 15))
                    .monospacedDigit()
                    .foregroundStyle(.secondary)
            }
        }
        .font(sidebarFont)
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
