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
let sidebarFont = Font.system(size: 14)


struct SidebarView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.openWindow) private var openWindow
    @State private var searching = false
    @State private var renaming: Design.ID?
    @State private var newName = ""
    @State private var renamingProject: Project.ID?
    @State private var removingProject: Project?
    @State private var modifierMonitor: Any?

    var body: some View {
        @Bindable var model = model
        // The top buttons and the new-folder button stay put; only the
        // projects and their designs scroll (the `List` below).
        VStack(spacing: 0) {
            // Laid out as the `List` laid these rows out: its 16 pt side
            // margins, 4 pt above and below each row, 10 pt below the title bar.
            VStack(spacing: 8) {
                NavRow(title: "New design", icon: { Glyph(shape: NewDesignShape(), width: 17, height: 17, lineWidth: 1.25) }) { model.newDesign() }
                if searching {
                    HStack(spacing: 8) {
                        Glyph(shape: SearchShape(), width: 17, height: 17).foregroundStyle(.secondary)
                        SidebarSearchField(text: $model.search, placeholder: "Search designs",
                                           onEscape: endSearch)
                            .frame(height: 20)
                        Button { endSearch() } label: {
                            Image(systemName: "xmark.circle.fill").foregroundStyle(.tertiary)
                        }
                        .buttonStyle(.plain)
                        .help("Close search")
                    }
                    .font(sidebarFont)
                    .padding(.vertical, 3)
                } else {
                    NavRow(title: "Search", icon: { Glyph(shape: SearchShape(), width: 17, height: 17) }) {
                        searching = true
                        model.searchActive = true
                    }
                }
                NavRow(title: "Git", selected: model.showProject, icon: {
                    Glyph(shape: PullRequestShape(), width: 17, height: 17)
                }) { model.openProject() }
                .help("Git: versions, branches and GitHub" + model.shortcuts.hint(.project))
            }
            .padding(.horizontal, SidebarPinned.inset)
            .padding(.top, 14)
            .zIndex(1)

            HStack {
                Spacer()
                NewFolderButton(action: addProject)
                    .help("New Folder" + model.shortcuts.hint(.newFolder))
                    .accessibilityLabel("New project")
                    // The badge's right edge lines up with the right edge of
                    // the pull request marks on the chats: the row's 16 pt
                    // margin plus the 26 pt the mark is held in from it.
                    .padding(.trailing, SidebarPinned.inset + DesignRowMetrics.pullTrailing
                             - NewFolderGlyph.rightSlack)
            }
            .padding(.top, 8)
            .padding(.bottom, SidebarPinned.belowButton)
            .zIndex(1)

            // No `selection:` binding: the list would draw the system's accent
            // colour on the chosen row. The row draws its own (`DesignRow`).
            List {
                // One list, no headers: every design is in a project, so the
                // sidebar is the projects, each with its designs under it.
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
                            ForEach(designs) { row($0).padding(.leading, DesignRowMetrics.nameInset) }
                            if designs.isEmpty && model.search.isEmpty {
                                Text("No designs")
                                    .font(sidebarFont)
                                    .foregroundStyle(.tertiary)
                                    .padding(.leading, DesignRowMetrics.nameInset + 4)
                                    .frame(height: DesignRowMetrics.height)
                            }
                        }
                    }
                    // A design from before projects were required, with none.
                    ForEach(yours) { row($0) }
                }
            }
            .listStyle(.sidebar)
            .scrollContentBackground(.hidden)
            // Rows fade out at the top edge as they scroll under the pinned
            // buttons, over exactly the new-folder button's height. The list
            // starts level with that button, behind it, with its first row
            // pushed back down, so at rest nothing sits inside the fade.
            .safeAreaPadding(.top, SidebarPinned.fade + SidebarPinned.belowButton)
            .mask(alignment: .top) {
                VStack(spacing: 0) {
                    // Fully hidden behind the button's upper part, then a steep
                    // ramp, so the rows are not seen through the button.
                    LinearGradient(stops: [.init(color: .clear, location: 0),
                                           .init(color: .clear, location: 0.45),
                                           .init(color: .black, location: 1)],
                                   startPoint: .top, endPoint: .bottom)
                        .frame(height: SidebarPinned.fade)
                    Color.black
                }
            }
            .padding(.top, -(SidebarPinned.fade + SidebarPinned.belowButton))
            .safeAreaInset(edge: .bottom, spacing: 0) {
                Button { model.showSettings = true } label: {
                    Label("Settings", systemImage: "gearshape")
                        .font(.system(size: 13))
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .contentShape(.rect)
                }
                .buttonStyle(.plain)
                .padding(.horizontal, 12)
                .padding(.vertical, 12)
                // The rows scroll under this bar. It is the sidebar's own
                // background laid over them, solid behind the button and fading to
                // nothing upward, so they never run into its label.
                .background(alignment: .bottom) {
                    Ground.window
                        .mask(LinearGradient(stops: [.init(color: .clear, location: 0),
                                                     .init(color: .black, location: 0.55),
                                                     .init(color: .black, location: 1)],
                                             startPoint: .top, endPoint: .bottom))
                        .frame(height: 96)
                        .allowsHitTesting(false)
                }
            }
        }
        // A little transparent: the desktop shows through, blurred.
        .background(Ground.window.ignoresSafeArea())
        // Holding ⌘ shows each row's Go key, as Claude Code does.
        .onAppear {
            modifierMonitor = NSEvent.addLocalMonitorForEvents(matching: .flagsChanged) { event in
                model.commandHeld = CommandHold.shows(event.modifierFlags)
                return event
            }
        }
        .onDisappear {
            if let modifierMonitor { NSEvent.removeMonitor(modifierMonitor) }
            modifierMonitor = nil
            model.commandHeld = false
        }
        .onReceive(NotificationCenter.default.publisher(for: .newFolder)) { _ in addProject() }
        .onReceive(NotificationCenter.default.publisher(for: NSApplication.didResignActiveNotification)) { _ in
            model.commandHeld = false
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
            Text("The folder and the files in it are not touched. Its designs stay in Intuition CAD unless you delete them too.")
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
        DesignRow(design: design, working: model.busySession == design.id,
                  selected: model.selection == design.id,
                  number: model.commandHeld ? model.goToKey(design.id) : nil,
                  pull: model.git.pull(for: design.file, in: model.project(of: design)?.path)) {
            menuItems(design)
        }
        .onTapGesture { open(design) }
        .contextMenu { menuItems(design) }
        .accessibilityAddTraits(model.selection == design.id ? [.isButton, .isSelected] : .isButton)
        // What a click does, for VoiceOver and the accessibility press.
        .accessibilityAction { open(design) }
    }

    /// What a click on a row does. A design in a window of its own is shown
    /// there, not twice.
    private func open(_ design: Design) {
        if model.detached.contains(design.id) { openWindow(id: "design-chat", value: design.id) }
        else { model.selection = design.id }
    }

    /// The same items behind the row's "…" and its right-click menu.
    @ViewBuilder private func menuItems(_ design: Design) -> some View {
        Button("Open in New Window") { openWindow(id: "design-chat", value: design.id) }
        if !design.imported {
            Button("Rename…") {
                newName = design.name
                renaming = design.id
            }
        }
        // What the title bar's "…" used to hold, so nothing was lost with it.
        if let dir = design.exportDir {
            Button("Show Saved Files in Finder") {
                NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: dir)])
            }
        }
        if let file = design.file {
            Button("Show Design File in Finder") {
                NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: file)])
            }
        }
        if let file = design.exportedFile {
            Button("Show Exported File in Finder") {
                NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: file)])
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

    /// Pick where the project goes, name it, and make its folder there.
    private func addProject() {
        let panel = NSOpenPanel()
        panel.title = "Add Project"
        panel.message = "Choose where to make the project's folder."
        panel.prompt = "Choose"
        panel.canChooseFiles = false
        panel.canChooseDirectories = true
        panel.canCreateDirectories = true
        panel.allowsMultipleSelection = false
        guard panel.runModal() == .OK, let parent = panel.url else { return }

        var name = ProjectFolder.defaultName(for: parent)
        var problem: String?
        while let chosen = askProjectName(in: parent, suggested: name, problem: problem) {
            switch ProjectFolder.create(named: chosen, in: parent) {
            case .success(let folder):
                model.addProject(folder)
                return
            case .failure(let failure):
                name = chosen
                problem = failure.message
            }
        }
    }

    /// The name field. Nil when the user cancels.
    private func askProjectName(in parent: URL, suggested: String, problem: String?) -> String? {
        let alert = NSAlert()
        alert.messageText = "Name the project"
        alert.informativeText = (problem.map { $0 + "\n\n" } ?? "")
            + "A folder with this name is made in \(parent.lastPathComponent), and the project's designs are saved in it."
        let field = NSTextField(string: suggested)
        field.frame = NSRect(x: 0, y: 0, width: 280, height: 24)
        alert.accessoryView = field
        alert.addButton(withTitle: "Create Project")
        alert.addButton(withTitle: "Cancel")
        alert.window.initialFirstResponder = field
        return alert.runModal() == .alertFirstButtonReturn ? field.stringValue : nil
    }

    private func endSearch() {
        model.search = ""
        searching = false
        model.searchActive = false
    }

    private var filtered: [Design] { model.filteredDesigns }
    private func inProject(_ project: Project) -> [Design] { model.designs(in: project) }
    private var visibleProjects: [Project] { model.visibleProjects }
    private var yours: [Design] { model.standaloneDesigns }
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
            // Only the folder, its name and the space after it fold and open
            // the project: a click on the buttons at the end is the button's.
            HStack(spacing: 8) {
                if project.exists {
                    FolderGlyph(open: project.expanded)
                        .foregroundStyle(.secondary)
                } else {
                    Image(systemName: "exclamationmark.triangle")
                        .foregroundStyle(.secondary)
                }
                Text(project.name).lineLimit(1)
                Spacer(minLength: 4)
            }
            .contentShape(.rect)
            .onTapGesture(perform: toggle)
            Menu {
                menuItems
            } label: {
                Image(systemName: "ellipsis")
            }
            .menuStyle(.borderlessButton)
            .menuIndicator(.hidden)
            .fixedSize()
            .help("More actions")
            .opacity(hovering ? 1 : 0)
            Button(action: newDesign) {
                Glyph(shape: NewDesignShape(), width: 18, height: 18, lineWidth: 1.25)
            }
            .buttonStyle(.plain)
            .help("New design in \(project.name)")
            .opacity(hovering ? 1 : 0)
        }
        .font(sidebarFont)
        .foregroundStyle(.primary)
        .frame(height: DesignRowMetrics.height)
        .modifier(SidebarRowHighlight(hovering: hovering))
        .contentShape(.rect)
        .onHover { hovering = $0 }
        // Drag a folder to reorder it. The line shows where it will land.
        .overlay(alignment: .top) {
            if dropTargeted {
                Rectangle().fill(Color.primary).frame(height: 2)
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
        field.font = .systemFont(ofSize: 14)
        field.placeholderAttributedString = NSAttributedString(
            string: placeholder,
            attributes: [.foregroundColor: NSColor.secondaryLabelColor, .font: NSFont.systemFont(ofSize: 14)])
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

/// The tint a sidebar row is drawn on: the chosen row's grey, and a lighter
/// one under the pointer. Every row in the sidebar uses it (the chats, the
/// folders, New design, Search and Library), so they all answer the pointer
/// the same way.
struct SidebarRowHighlight: ViewModifier {
    var selected = false
    var hovering = false

    func body(content: Content) -> some View {
        content.background {
            if selected || hovering {
                RoundedRectangle(cornerRadius: 6, style: .continuous)
                    .fill(Color.primary.opacity(selected ? 0.09 : 0.045))
                    .padding(.leading, -DesignRowMetrics.hoverLeading)
                    .padding(.trailing, -DesignRowMetrics.hoverTrailing)
            }
        }
    }
}

private struct NavRow<Icon: View>: View {
    let title: String
    /// Drawn as the chosen row: the page it opens is the one on screen.
    var selected = false
    @State private var hovering = false
    @ViewBuilder var icon: Icon
    let action: () -> Void

    init(title: String, selected: Bool = false, @ViewBuilder icon: () -> Icon,
         action: @escaping () -> Void) {
        self.title = title
        self.selected = selected
        self.icon = icon()
        self.action = action
    }

    var body: some View {
        Button(action: action) {
            Label {
                Text(title)
            } icon: {
                // Intuition CAD's own (`Glyphs.swift`), drawn lighter than the 15 pt
                // text beside it.
                icon
            }
                .font(sidebarFont)
                .foregroundStyle(.primary)
                .frame(maxWidth: .infinity, alignment: .leading)
                .contentShape(.rect)
        }
        .buttonStyle(.plain)
        .padding(.vertical, 6)
        .modifier(SidebarRowHighlight(selected: selected, hovering: hovering))
        .onHover { hovering = $0 }
        .listItemTint(.monochrome)
        .accessibilityAddTraits(selected ? .isSelected : [])
    }
}

/// A design in the sidebar, as Claude Code draws its chats: the name, and at
/// the trailing end nothing until it is wanted. The pointer over the row
/// tints it (more lightly than the selected row) and shows how long ago it
/// changed and a "…" with the row's menu; holding ⌘ shows the key that
/// opens it instead.
struct DesignRow<MenuItems: View>: View {
    let design: Design
    let working: Bool
    var selected = false
    /// The Go key that opens it ("⌘1"), while ⌘ is held. Nil otherwise.
    var number: String?
    /// The pull request this design's file is in, shown at the row's end.
    var pull: DesignPull?
    @ViewBuilder var menuItems: MenuItems
    @State private var hovering: Bool

    init(design: Design, working: Bool, selected: Bool = false, number: String? = nil,
         pull: DesignPull? = nil, hovering: Bool = false, @ViewBuilder menuItems: () -> MenuItems) {
        self.design = design
        self.working = working
        self.selected = selected
        self.number = number
        self.pull = pull
        self.menuItems = menuItems()
        _hovering = State(initialValue: hovering)
    }

    var body: some View {
        // The row's layout never changes with the pointer: the name and the
        // status mark are all it holds. The age and the "…" are laid OVER its
        // trailing end and the name fades under them; the Go key (⌘ held) is
        // laid over it too, with no fade: the name ends before it.
        let fading = hovering && number == nil
        HStack(spacing: 8) {
            Text(design.name)
                .lineLimit(1)
                // With ⌘ held and no pull request badge, the name stops short
                // of the Go key; a badge already holds that place.
                .padding(.trailing, number != nil && pull == nil ? 28 : 0)
                .mask(alignment: .leading) {
                    HStack(spacing: 0) {
                        Color.black
                        LinearGradient(colors: [.black, .clear], startPoint: .leading, endPoint: .trailing)
                            .frame(width: fading ? 22 : 0)
                        Color.clear.frame(width: fading ? 64 : 0)
                    }
                }
            kindMark
            Spacer(minLength: 6)
            // Left of the Go key's place, so ⌘ held brings the key in beside
            // it and nothing moves; under the age and the "…" on hover.
            if let pull {
                PullBadge(pull: pull)
                    .padding(.trailing, DesignRowMetrics.pullTrailing)
                    .opacity(hovering ? 0 : 1)
            }
            statusMark
        }
        .font(sidebarFont)
        .frame(height: DesignRowMetrics.height)
        .padding(.leading, 4)
        .overlay(alignment: .trailing) {
            if let number {
                NumberKey(number)
                    .transition(.opacity)
            } else if hovering {
                HStack(spacing: 2) {
                    TimelineView(.periodic(from: .now, by: 60)) { context in
                        Text(shortAge(design.updated, now: context.date))
                            .font(.system(size: 13))
                            .monospacedDigit()
                            .foregroundStyle(.secondary)
                    }
                    Menu { menuItems } label: {
                        Image(systemName: "ellipsis")
                            .font(.system(size: 14, weight: .medium))
                            .foregroundStyle(.secondary)
                            .frame(width: 24, height: DesignRowMetrics.height)
                            .contentShape(.rect)
                    }
                    .menuStyle(.button)
                    .buttonStyle(.plain)
                    .menuIndicator(.hidden)
                    .fixedSize()
                    .help("More")
                    .accessibilityLabel("More for \(design.name)")
                }
            }
        }
        // The selected row is a neutral grey tint (never the system's accent
        // colour); the pointer over any row tints it a shade lighter.
        .modifier(SidebarRowHighlight(selected: selected, hovering: hovering))
        .contentShape(.rect)
        .onHover { hovering = $0 }
        .animation(.easeOut(duration: 0.12), value: number != nil)
        .accessibilityElement(children: .combine)
        .accessibilityValue(design.status.label)
    }

    /// A chat that designs a part the user uses (PROJECT_WORKSPACE.md).
    @ViewBuilder private var kindMark: some View {
        if design.chatKind == "component" {
            Image(systemName: "shippingbox")
                .font(.system(size: 11))
                .foregroundStyle(.secondary)
                .help("Designs a component: a part the project uses")
                .accessibilityLabel("Component")
        }
    }

    @ViewBuilder private var statusMark: some View {
        switch design.status {
        // A running design shows nothing here: its conversation says so.
        case .waiting where working:
            Circle().fill(Color.primary).frame(width: 7, height: 7)
                .help("Needs your answer")
        case .paused where working:
            Image(systemName: "pause.fill").font(.caption2).foregroundStyle(.secondary)
        case .queued:
            Image(systemName: "clock").font(.caption2).foregroundStyle(.secondary)
                .help("Queued: starts when the run in progress ends")
        default:
            EmptyView()
        }
    }
}

/// A row's Go number while ⌘ is held, in a small key-cap box as Claude Code
/// draws them: a hairline rounded rectangle with a faint fill, the number
/// centred in it, and never narrower than it is tall.
struct NumberKey: View {
    let text: String

    init(_ text: String) { self.text = text }

    var body: some View {
        Text(text)
            .font(.system(size: 11, weight: .medium))
            .monospacedDigit()
            .foregroundStyle(.secondary)
            .padding(.horizontal, 4)
            .frame(minWidth: 18, minHeight: 18)
            .background(.fill.quaternary, in: .rect(cornerRadius: 4.5, style: .continuous))
            .overlay(RoundedRectangle(cornerRadius: 4.5, style: .continuous)
                .strokeBorder(.separator, lineWidth: 0.5))
            .fixedSize()
            .accessibilityLabel("Command \(text)")
    }
}

enum SidebarPinned {
    /// The side margin the `List` gives its rows (measured: 16 pt), so the
    /// pinned rows above it sit on the same lines.
    static let inset: CGFloat = 16
    /// The new-folder button's height, and the space under it.
    static let buttonHeight: CGFloat = 22
    static let belowButton: CGFloat = 8
    /// The rows fade in over the button's own height.
    static let fade: CGFloat = buttonHeight
}

/// How far the hover tint reaches past a row's content, to line up with the
/// sidebar's own selection.
enum DesignRowMetrics {
    static let hoverLeading: CGFloat = 10
    static let hoverTrailing: CGFloat = 8
    /// Every design row is exactly this tall, whatever is shown in it.
    static let height: CGFloat = 30
    /// How far in a design row starts so its title is on the same line as the
    /// folder names above it: the folder (18) and the gap after it (8), less
    /// the row's own 4.
    static let nameInset: CGFloat = 22
    /// How far in from the row's trailing end a pull request's mark is held,
    /// left of the Go key's place.
    static let pullTrailing: CGFloat = 26
}

/// A project's folder: shut while its designs are folded away, open while they
/// are listed beneath it. SF Symbols has no open folder, so both are drawn
/// here, in one stroke weight, so the two read as the same folder.
struct FolderGlyph: View {
    let open: Bool

    var body: some View {
        FolderShape(open: open)
            .stroke(style: StrokeStyle(lineWidth: 1.2, lineCap: .round, lineJoin: .round))
            .frame(width: 18, height: 14)
            .accessibilityHidden(true)
    }
}

/// The new-folder button: the icon, with the tint under the pointer that a
/// sidebar row gets, reaching as far past the icon as a row's reaches past its
/// content.
private struct NewFolderButton: View {
    let action: () -> Void
    @State private var hovering = false

    var body: some View {
        Button(action: action) {
            NewFolderGlyph()
                .frame(height: SidebarPinned.buttonHeight)
                .foregroundStyle(.secondary)
                .padding(.horizontal, 6)
                .padding(.vertical, 4)
                .background {
                    if hovering {
                        RoundedRectangle(cornerRadius: 7, style: .continuous)
                            .fill(Color.primary.opacity(0.055))
                    }
                }
                .contentShape(.rect)
        }
        .buttonStyle(.plain)
        // Padding grows the tint, not the button's place in the layout.
        .padding(.horizontal, -6)
        .padding(.vertical, -4)
        .onHover { hovering = $0 }
    }
}

/// The new-folder button's icon: the project folders' shut folder, in the
/// same stroke, with a filled circle on its top right corner and a + cut out of it. The folder's
/// outline is cut away round the circle so the two do not run together.
struct NewFolderGlyph: View {
    static let size = CGSize(width: 26, height: 22)
    private let badge = CGPoint(x: 18.5, y: 9)
    private let radius: CGFloat = 5.2
    /// Empty room between the badge's right edge and the glyph's.
    static let rightSlack: CGFloat = 26 - (18.5 + 5.2)
    private let line: CGFloat = 1.2

    var body: some View {
        FolderShape(open: false)
            .stroke(style: StrokeStyle(lineWidth: line, lineCap: .round, lineJoin: .round))
            .frame(width: 21, height: 17)
            .frame(width: Self.size.width, height: Self.size.height, alignment: .bottomLeading)
            .mask {
                Rectangle()
                    .overlay {
                        Circle()
                            .frame(width: (radius + 2) * 2, height: (radius + 2) * 2)
                            .position(badge)
                            .blendMode(.destinationOut)
                    }
                    .compositingGroup()
            }
            .overlay(alignment: .topLeading) {
                // A filled disc with the + cut out of it.
                Circle()
                    .frame(width: radius * 2, height: radius * 2)
                    .mask {
                        Rectangle()
                            .overlay {
                                Path { p in
                                    p.move(to: CGPoint(x: radius - 2.6, y: radius))
                                    p.addLine(to: CGPoint(x: radius + 2.6, y: radius))
                                    p.move(to: CGPoint(x: radius, y: radius - 2.6))
                                    p.addLine(to: CGPoint(x: radius, y: radius + 2.6))
                                }
                                .stroke(style: StrokeStyle(lineWidth: line + 0.2, lineCap: .round))
                                .blendMode(.destinationOut)
                            }
                            .compositingGroup()
                    }
                    .offset(x: badge.x - radius, y: badge.y - radius)
            }
            .frame(width: Self.size.width, height: Self.size.height)
            .accessibilityHidden(true)
    }
}

nonisolated struct FolderShape: Shape {
    let open: Bool

    func path(in rect: CGRect) -> Path {
        // Drawn on a 17 x 14 grid and scaled to the frame.
        func point(_ x: CGFloat, _ y: CGFloat) -> CGPoint {
            CGPoint(x: rect.minX + x / 17 * rect.width, y: rect.minY + y / 14 * rect.height)
        }
        var path = Path()
        // The body and its tab. Shut, it is a whole folder; open, it is the
        // back panel only, and the front swings down over it below.
        path.move(to: point(1.6, open ? 12.6 : 11))
        path.addLine(to: point(1.6, 3.4))
        path.addQuadCurve(to: point(3.4, 1.6), control: point(1.6, 1.6))
        path.addLine(to: point(6.3, 1.6))
        path.addLine(to: point(8, 3.4))
        path.addLine(to: point(13.4, 3.4))
        if open {
            path.addQuadCurve(to: point(15.2, 5.2), control: point(15.2, 3.4))
            path.addLine(to: point(15.2, 6.4))
            // The front: a slanted panel from the left edge to the lower right.
            path.move(to: point(1.6, 12.6))
            path.addLine(to: point(13.6, 12.6))
            path.addQuadCurve(to: point(14.9, 11.6), control: point(14.5, 12.6))
            path.addLine(to: point(16, 7.9))
            path.addQuadCurve(to: point(14.8, 6.4), control: point(16.3, 6.4))
            path.addLine(to: point(4.7, 6.4))
            path.addQuadCurve(to: point(3.4, 7.4), control: point(3.7, 6.4))
            path.addLine(to: point(1.6, 12.6))
        } else {
            path.addQuadCurve(to: point(15.4, 5.2), control: point(15.4, 3.4))
            path.addLine(to: point(15.4, 10.8))
            path.addQuadCurve(to: point(13.6, 12.6), control: point(15.4, 12.6))
            path.addLine(to: point(3.4, 12.6))
            path.addQuadCurve(to: point(1.6, 10.8), control: point(1.6, 12.6))
            path.closeSubpath()
        }
        return path
    }
}

/// When the sidebar shows the Go keys: ⌘ held on its own. ⌘ with another
/// modifier is the start of some other shortcut, so the numbers stay away.
enum CommandHold {
    static func shows(_ flags: NSEvent.ModifierFlags) -> Bool {
        let held = flags.intersection([.command, .option, .control, .shift])
        return held == .command
    }
}


/// The colours of a pull request's states, one set for the sidebar's badge and
/// the Git page's lists: green open, purple merged, grey a draft.
enum PullPalette {
    static let open = Color(red: 0.25, green: 0.68, blue: 0.35)
    static let merged = Color(red: 0.55, green: 0.38, blue: 0.87)

    static func colour(state: String, draft: Bool = false) -> Color {
        if state == "merged" { return merged }
        if state == "open" { return draft ? .secondary : open }
        return .secondary
    }
}

/// A pull request's icon and number, coloured as GitHub's own states are:
/// green open, purple merged, grey a draft.
struct PullBadge: View {
    let pull: DesignPull

    private var colour: Color { PullPalette.colour(state: pull.state, draft: pull.draft) }

    private var word: String {
        pull.state == "merged" ? "merged" : (pull.draft ? "draft" : "open")
    }

    var body: some View {
        HStack(spacing: 4) {
            if pull.state == "merged" {
                Glyph(shape: MergeShape(), width: 16, height: 16, lineWidth: 1.3).foregroundStyle(colour)
            } else {
                Glyph(shape: PullRequestShape(), width: 16, height: 16, lineWidth: 1.3).foregroundStyle(colour)
            }
            Text("\(pull.number)").foregroundStyle(.secondary).monospacedDigit()
        }
        .help("Pull request \(pull.number), \(word): \(pull.title)")
        .accessibilityLabel("Pull request \(pull.number), \(word)")
    }
}
