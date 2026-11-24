import AppKit
import SwiftUI
import UniformTypeIdentifiers

// MARK: - The board window

/// What ⌘N does in a board window, offered to the menu bar: the New command
/// adds a note there instead of starting a design.
struct NewBoardViewKey: FocusedValueKey {
    typealias Value = () -> Void
}

/// The project whose boards a board window in front shows: the Go menu's
/// ⌘1 … ⌘9 pick its tabs there instead of the sidebar's designs.
struct BoardTabsTargetKey: FocusedValueKey {
    typealias Value = BoardTarget
}

extension FocusedValues {
    var newBoardView: (() -> Void)? {
        get { self[NewBoardViewKey.self] }
        set { self[NewBoardViewKey.self] = newValue }
    }
    var boardTabsTarget: BoardTarget? {
        get { self[BoardTabsTargetKey.self] }
        set { self[BoardTabsTargetKey.self] = newValue }
    }
}
//
// One design's board in a window of its own: where the user lays out what the
// part should be like for the agent, not where it is drawn. Sticky notes,
// photos and 3D models of the project's parts, and arrows between them, pulled
// out of the dot on any side of an item (as in Figma) onto another item, or
// onto the open board for a new note there. A
// real window rather than a sheet, so it can be resized, go full screen, and
// sit beside the conversation while the part is built. It edits the design's
// board LIVE (there is no Done-or-lose-it copy): every change is stored as it
// is made, one undo history covers the whole board, and a board left with
// nothing on it is kept as nothing.
//
// `BoardSurface` draws through `BoardRender`, the routine that also writes the
// PNG the pipeline receives, so a note, a view or a photo looks the same here
// and in the picture. The rules of what a press does are `BoardEditor`'s
// (tested without a window); this file only turns SwiftUI and AppKit events
// into those calls and lays the controls out in Liquid Glass over the board.

/// The board's backdrop: the dot grid, shown unless the person has turned it
/// off in Settings > Appearance. One setting for every board.
enum BoardBackdrop {
    static let dotsKey = "board.showDots"
}

struct BoardWindow: View {
    @Binding var target: BoardTarget
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss
    @State private var editor = BoardEditor()
    /// The board (by number, in `target`'s project) `editor` holds.
    @State private var loaded: Int?
    @State private var size = CGSize(width: 1000, height: 700)
    @State private var fitRequest = 0
    @State private var naming = false
    @State private var customName = ""
    @State private var choosingPhotos = false

    /// Built with an editor already part-way through something (a test looks
    /// at the window mid-edit); otherwise the board is read from the model.
    init(target: Binding<BoardTarget>, editor: BoardEditor? = nil, number: Int? = nil) {
        _target = target
        if let editor {
            _editor = State(initialValue: editor)
            _loaded = State(initialValue: number)
        }
    }

    private var project: Project? { model.projects.first { $0.id == target.project } }

    /// The parts a 3D model can be of: the chat on screen's, then its project's.
    private var parts: [BoardPartSource] { model.partSources(for: target) }

    /// This design's bodies, when it has more than one: a model can show one.
    private var bodies: [String] {
        guard let mine = parts.first(where: \.current), let loaded = PartMesh.cached(path: mine.mesh),
              loaded.count > 1 else { return [] }
        return loaded.map(\.name)
    }

    /// The inspector above, the tool palette below: the board runs under them,
    /// but is fitted and added to clear of them.
    static let controlInsets = BoardInsets(top: 64, left: 24, bottom: 92, right: 24)

    var body: some View {
        VStack(spacing: 0) {
            BoardTabStrip(target: target, select: { n in show { model.switchBoard(to: n, for: target) } },
                          add: { show { model.newBoard(for: target) } },
                          close: { n in closeTab(n) }, delete: { n in deleteBoard(n) }) {
                boardControls
            }
            ZStack {
                BoardSurface(editor: $editor, size: $size, fitRequest: fitRequest, dropPhotos: addPhotos)
                overlays
            }
        }
        .background(TrafficLights(centreY: BoardTabStrip<EmptyView>.height / 2 + 3))
        .ignoresSafeArea(.container, edges: .top)
        .frame(minWidth: 640, minHeight: 460)
        .navigationTitle(project?.name ?? "Boards")
        .fileImporter(isPresented: $choosingPhotos, allowedContentTypes: [.image],
                      allowsMultipleSelection: true) { result in
            if case .success(let urls) = result { addPhotos(urls, at: nil) }
        }
        .focusedSceneValue(\.newBoardView, { editor.newNote(visible: size) })
        .focusedSceneValue(\.boardTabsTarget, target)
        .onAppear(perform: load)
        .onDisappear {
            if let loaded { model.store(editor.board, number: loaded, for: target) }
            model.pruneBlankBoards(for: target)
        }
        .onChange(of: target) { loaded = nil; load() }
        .onChange(of: model.boardRequest) { takeRequest() }
        .onChange(of: editor.board) { _, board in
            guard let loaded else { return }
            model.store(board, number: loaded, for: target)
        }
        .onChange(of: model.activeNumber(in: target)) { _, now in
            // Another chat's board button chose a tab, or the project lost
            // this one: show what the project now has on top.
            guard now != loaded else { return }
            if now == nil { dismiss() } else { reload() }
        }
    }

    /// Undo, Redo and Done, at the strip's trailing end (the dots are a
    /// setting: Settings > Appearance).
    private var boardControls: some View {
        HStack(spacing: 8) {
            // Two round Liquid Glass buttons, as the system toolbar drew them.
            Button { editor.undo() } label: {
                Image(systemName: "arrow.uturn.backward")
                    .font(.system(size: 13, weight: .medium))
                    .frame(width: Self.toolbarButton, height: Self.toolbarButton)
                    .contentShape(Circle())
            }
            .buttonStyle(.plain)
            .glassEffect(.regular.interactive(), in: .circle)
            .keyboardShortcut("z", modifiers: .command)
            .disabled(!editor.board.canUndo && editor.editing == nil)
            .help("Undo (⌘Z)")
            .accessibilityLabel("Undo")
            Button { editor.redo() } label: {
                Image(systemName: "arrow.uturn.forward")
                    .font(.system(size: 13, weight: .medium))
                    .frame(width: Self.toolbarButton, height: Self.toolbarButton)
                    .contentShape(Circle())
            }
            .buttonStyle(.plain)
            .glassEffect(.regular.interactive(), in: .circle)
            .keyboardShortcut("z", modifiers: [.command, .shift])
            .disabled(!editor.board.canRedo)
            .help("Redo (⇧⌘Z)")
            .accessibilityLabel("Redo")
            Button("Done") {
                editor.commitEditing()
                if let loaded { model.store(editor.board, number: loaded, for: target) }
                dismiss()
            }
            .buttonStyle(InkButtonStyle(height: Self.toolbarButton))
            .help("Close the board window. The chat's board goes with your next message.")
        }
    }

    /// Put what the editor holds away, make the change (another tab, a new
    /// board), then show the board on top. Its undo history starts again, as
    /// it does for a reopened board.
    private func show(_ change: () -> Void) {
        editor.commitEditing()
        if let loaded { model.store(editor.board, number: loaded, for: target) }
        change()
        reload()
    }

    private func reload() {
        guard let number = model.activeNumber(in: target) else { return }
        guard number != loaded else { return }
        editor = BoardEditor(board: model.board(number, in: target) ?? Board(number: number))
        editor.insets = Self.controlInsets
        loaded = number
        fitRequest += 1
    }

    private func closeTab(_ number: Int) {
        show {
            if !model.closeTab(number, for: target) { dismiss() }
        }
    }

    private func deleteBoard(_ number: Int) {
        if loaded == number { loaded = nil }   // nothing to put away: it is going
        show {
            if !model.deleteBoard(number, for: target) { dismiss() }
        }
    }

    private func load() {
        defer { takeRequest() }
        if loaded == nil {
            model.ensureActiveBoard(for: target)
            reload()
        }
        editor.insets = Self.controlInsets
        fitRequest += 1
    }

    /// The request that opened this window has been answered.
    private func takeRequest() {
        guard let request = model.boardRequest, request.target == target else { return }
        model.boardRequest = nil
    }

    /// Copy each picture into the board's folder and put it on the board, at
    /// *point* (a drop, in board points) or in the middle of the screen.
    private func addPhotos(_ urls: [URL], at point: CGPoint?) {
        guard editor.focused == nil else { return }
        var at = point
        for url in urls where BoardPhotos.isImage(url) {
            let reading = url.startAccessingSecurityScopedResource()
            defer { if reading { url.stopAccessingSecurityScopedResource() } }
            guard let (file, photoSize) = BoardPhotos.importImage(at: url),
                  editor.addPhoto(file, size: photoSize, at: at, visible: size) != nil else { continue }
            if let p = at { at = CGPoint(x: p.x + BoardEditor.stagger, y: p.y + BoardEditor.stagger) }
        }
    }

    /// A 3D model of *source*'s part (only *body*, when named), turned to the
    /// review pictures' corner to begin with.
    private func addModel(_ source: BoardPartSource, body: String?) {
        let model = BoardModel(mesh: source.mesh)
        guard let picture = BoardParts.modelPicture(model, body: body) else {
            NSSound.beep()
            return
        }
        editor.addView(source.name, background: picture,
                       part: BoardPartRef(design: source.current ? nil : source.name, body: body),
                       model: model, size: BoardItem.modelSize, visible: size)
    }

    /// The height of Undo and Redo, the board's round toolbar buttons.
    static let toolbarButton: CGFloat = 29

    /// A view over the part's picture takes the picture's proportions, so the
    /// part is not squeezed to fit.
    static func viewSize(over path: String) -> CGSize {
        guard let picture = NSImage(contentsOfFile: path), picture.size.width > 0 else {
            return BoardItem.viewSize
        }
        let width = BoardItem.viewSize.width
        let height = (width * picture.size.height / picture.size.width).rounded()
        return CGSize(width: width, height: min(max(height, 150), 600))
    }

    // MARK: overlays

    private var overlays: some View {
        VStack(spacing: 0) {
            BoardInspector(editor: $editor, naming: $naming, customName: $customName)
                .padding(.top, 10)
            if MarkPalette.shows(for: editor) {
                MarkPalette(editor: $editor)
                    .padding(.top, 6)
                    .transition(.opacity.combined(with: .scale(0.96)))
            }
            Spacer(minLength: 0)
            ZStack(alignment: .bottom) {
                HStack(alignment: .bottom) {
                    ZoomKeys(editor: $editor, size: size, fit: { fitRequest += 1 })
                    Spacer()
                    if !model.hasVision {
                        Label("The models running now can't look at pictures: only your notes' words are read.",
                              systemImage: "eye.slash")
                            .font(.callout)
                            .padding(.horizontal, 14).padding(.vertical, 8)
                            .glassEffect(.regular, in: .capsule)
                            .frame(maxWidth: 360, alignment: .trailing)
                    }
                }
                ToolPalette(editor: $editor, parts: parts, bodies: bodies, addModel: addModel,
                            addPhoto: { choosingPhotos = true })
            }
            .padding(16)
        }
        .overlay(alignment: .topTrailing) {
            if let view = editor.focusedView {
                CloseView(title: view.heading) {
                    withAnimation(.smooth(duration: 0.25)) { editor.unfocus() }
                }
                .padding(16)
                .transition(.opacity.combined(with: .scale(0.96)))
            }
        }
        .animation(.smooth(duration: 0.2), value: editor.focused)
        .overlay {
            if editor.board.isBlank && editor.editing == nil && !editor.isDragging && editor.focused == nil {
                EmptyBoard(addNote: { editor.addNoteAtCentre(of: size) },
                           addPhoto: { choosingPhotos = true })
                    .transition(.opacity.combined(with: .scale(0.96)))
            }
        }
        .animation(.smooth(duration: 0.2), value: editor.board.isBlank)
    }
}

// MARK: - Controls over the board

/// The tools, in one floating glass capsule at the bottom of the window:
/// select, a note, a 3D model of a part in the project, a photo, an arrow. A
/// plain line is pulled out of the dots on an item's sides; the arrow tool
/// points at a spot, from a dot or from a spot.
struct ToolPalette: View {
    @Binding var editor: BoardEditor
    var parts: [BoardPartSource] = []
    /// The current design's bodies, when it has several.
    var bodies: [String] = []
    var addModel: (BoardPartSource, String?) -> Void = { _, _ in }
    let addPhoto: () -> Void

    var body: some View {
        HStack(spacing: 2) {
            button(.select)
            // A view that fills the window has no room for the board's own.
            if editor.focused == nil {
                button(.note)
                button(.section, help: "Section: drag out an area and name it, or put what is selected in one (S)")
                modelMenu
                action("Photo", symbol: "photo", help: "Add a photo (or drop one on the board)", run: addPhoto)
                button(.comment, help: "Comment: click anything to pin a remark to it (C)")
                button(.arrow, help: "Arrow: drag from a dot or from anywhere on a view, photo or part, to point at "
                       + "anywhere on another (A)")
            }
        }
        .padding(5)
        .glassEffect(.regular, in: .capsule)
    }

    private func icon(_ symbol: String, chosen: Bool = false) -> some View {
        Image(systemName: symbol)
            .font(.system(size: 15, weight: chosen ? .semibold : .regular))
        .frame(width: 34, height: 34)
        .foregroundStyle(chosen ? Color(nsColor: .textBackgroundColor) : .primary)
        .background(chosen ? Color.primary : .clear, in: .circle)
        .contentShape(.circle)
    }

    private func button(_ tool: BoardTool, help: String? = nil) -> some View {
        let chosen = editor.tool == tool
        return Button { editor.setTool(tool) } label: { icon(tool.symbol, chosen: chosen) }
            .buttonStyle(.plain)
            .help(help ?? "\(tool.title) (\(String(tool.key).uppercased()))")
            .accessibilityLabel(tool.title)
            .accessibilityAddTraits(chosen ? .isSelected : [])
            .animation(.smooth(duration: 0.15), value: chosen)
    }

    private func action(_ title: String, symbol: String, help: String, run: @escaping () -> Void) -> some View {
        Button(action: run) { icon(symbol) }
            .buttonStyle(.plain)
            .help(help)
            .accessibilityLabel(title)
    }

    /// Add a 3D model of a part in the project: this design's (whole, or one
    /// of its bodies), or another design's.
    private var modelMenu: some View {
        Menu {
            ModelMenuItems(parts: parts, bodies: bodies, addModel: addModel)
        } label: {
            icon("cube")
        }
        .menuStyle(.button)
        .buttonStyle(.plain)
        .menuIndicator(.hidden)
        .fixedSize()
        .help(parts.isEmpty ? "No part has been built in this project yet"
                            : "Add a 3D model of a part in this project")
        .accessibilityLabel("Add a 3D model")
        .disabled(parts.isEmpty || editor.board.items.count >= Board.maxItems)
    }
}

/// The parts a 3D model can be of, as menu items: this design's (and each of
/// its bodies), then the project's other designs.
struct ModelMenuItems: View {
    let parts: [BoardPartSource]
    let bodies: [String]
    let addModel: (BoardPartSource, String?) -> Void

    var body: some View {
        let mine = parts.filter(\.current), others = parts.filter { !$0.current }
        if !mine.isEmpty {
            Section("This Design") {
                ForEach(mine) { source in
                    Button(source.name) { addModel(source, nil) }
                    ForEach(bodies, id: \.self) { body in
                        Button("\(body) only") { addModel(source, body) }
                    }
                }
            }
        }
        if !others.isEmpty {
            Section("Other Designs in the Project") {
                ForEach(others) { source in
                    Button(source.name) { addModel(source, nil) }
                }
            }
        }
    }
}

/// The keys that zoom the board and show all of it. There is no button for
/// them and no zoom to read: two fingers and a pinch are how the board moves.
struct ZoomKeys: View {
    @Environment(AppModel.self) private var model
    @Binding var editor: BoardEditor
    let size: CGSize
    let fit: () -> Void

    var body: some View {
        ZStack {
            Button("Zoom Out") { zoom(1 / 1.25) }.shortcut(.boardZoomOut, in: model.shortcuts)
            Button("Zoom In") { zoom(1.25) }.shortcut(.boardZoomIn, in: model.shortcuts)
            Button("Show the Whole Board", action: fit).shortcut(.boardFit, in: model.shortcuts)
        }
        .hidden()
        .allowsHitTesting(false)
    }

    private func zoom(_ factor: Double) {
        withAnimation(.smooth(duration: 0.15)) {
            editor.zoom(by: factor, about: CGPoint(x: size.width / 2, y: size.height / 2))
        }
    }
}

/// What can be done to what is selected, or what the tool in hand wants next,
/// in a glass capsule at the top of the board. Nothing when there is nothing
/// to say. Deleting is the Delete key's, not a button's.
struct BoardInspector: View {
    @Binding var editor: BoardEditor
    @Binding var naming: Bool
    @Binding var customName: String

    var body: some View {
        Group {
            if let content {
                content
                    .font(.system(size: 13))
                    .padding(.horizontal, 14)
                    .frame(height: 40)
                    .glassEffect(.regular, in: .capsule)
                    .transition(.opacity.combined(with: .move(edge: .top)))
            }
        }
        .animation(.smooth(duration: 0.2), value: key)
    }

    /// Changes when the inspector should show something else.
    private var key: String {
        "\(editor.tool)|\(String(describing: editor.selection))|\(editor.editing != nil)"
            + "|\(editor.cropping != nil)"
    }

    private var content: AnyView? {
        if case .newComment = editor.editing {
            return AnyView(Text("Return to post, Esc to discard").foregroundStyle(.secondary))
        }
        if case .words = editor.editing {
            return AnyView(Text("Return to finish, Esc to discard").foregroundStyle(.secondary))
        }
        if editor.tool == .section {
            return AnyView(Text("Drag out an area for a section, or click for one").foregroundStyle(.secondary))
        }
        if editor.tool == .comment {
            return AnyView(Text("Click anything to pin a comment to it").foregroundStyle(.secondary))
        }
        if editor.editingNote != nil {
            return AnyView(Text("\(editor.editText.count) of \(Board.maxNoteCharacters) characters · "
                                + "Return to finish, Esc to discard").foregroundStyle(.secondary))
        }
        if let (view, element) = editor.editingElement {
            let measured = element.measuredMillimetres(view.sketch?.millimetresPerPoint)
            let hint = element.kind == .dimension
                ? (measured.map { "Measures \(CanvasElement.millimetres($0)) as built · type the size you want" }
                   ?? "Type the size, e.g. 40 mm")
                : "Type in the box"
            return AnyView(Text("\(hint) · Return to finish, Esc to discard").foregroundStyle(.secondary))
        }
        if let (view, element) = editor.selectedElement {
            return AnyView(elementControls(element, in: view))
        }
        if editor.cropping != nil {
            return AnyView(HStack(spacing: 12) {
                Text("Drag a corner to crop, or the photo to move what is kept").foregroundStyle(.secondary)
                Divider().frame(height: 18)
                Button("Whole Photo") { editor.uncrop() }.buttonStyle(.plain)
                Button("Done") { editor.finishCrop() }.buttonStyle(.plain).fontWeight(.semibold)
            })
        }
        if let link = editor.selectedLink { return AnyView(linkControls(link)) }
        if case .items(let ids) = editor.selection {
            let notes = ids.compactMap { editor.board.item($0) }.filter { $0.kind == .note }
            return AnyView(HStack(spacing: 10) {
                Text("\(ids.count) selected").foregroundStyle(.secondary)
                Divider().frame(height: 18)
                arrangeControls(count: ids.count)
                Divider().frame(height: 18)
                Button("Section") { editor.sectionAroundSelection() }
                    .buttonStyle(.plain)
                    .help("Put these in a section (S)")
                if notes.count == ids.count {
                    Divider().frame(height: 18)
                    colours(chosen: Set(notes.compactMap(\.colour)).count == 1 ? notes.first?.colour : nil)
                }
            })
        }
        if let item = editor.selectedItem {
            if item.isSection {
                return AnyView(HStack(spacing: 10) {
                    Text(item.title.isEmpty ? "Section" : item.title).fontWeight(.semibold)
                    Text("Moves what is in it · double-click its name to rename").foregroundStyle(.secondary)
                })
            }
            if item.isComment {
                return AnyView(HStack(spacing: 10) {
                    Text("Comment").fontWeight(.semibold)
                    Text(item.on == nil ? "on the board · double-click to edit"
                                        : "pinned to what it is on · double-click to edit").foregroundStyle(.secondary)
                    Divider().frame(height: 18)
                    Button("Resolve") { editor.deleteSelection() }.buttonStyle(.plain)
                })
            }
            if item.isView { return AnyView(viewControls(item)) }
            if item.kind == .note {
                return AnyView(HStack(spacing: 10) {
                    colours(chosen: item.colour)
                    Divider().frame(height: 18)
                    Text("Double-click or Return to type · Delete to remove").foregroundStyle(.secondary)
                })
            }
            if item.kind == .photo {
                return AnyView(HStack(spacing: 10) {
                    Button("Crop") { editor.beginCrop(item.id) }.buttonStyle(.plain)
                    Text("or double-click it").foregroundStyle(.secondary)
                })
            }
        }
        if editor.tool == .arrow {
            return AnyView(Text("Drag from a note to a spot on a view, or from a spot to an empty place for a new note")
                .foregroundStyle(.secondary))
        }
        if editor.tool.draws, editor.views.isEmpty {
            return AnyView(Text("Draw anywhere to start a view of your design").foregroundStyle(.secondary))
        }
        return nil
    }

    /// A mark in a view: what it is, and for a dimension what it measures.
    private func elementControls(_ element: CanvasElement, in view: BoardItem) -> some View {
        let measured = element.measuredMillimetres(view.sketch?.millimetresPerPoint)
        let given = element.text.trimmingCharacters(in: .whitespaces)
        return HStack(spacing: 10) {
            Text(CanvasTool(rawValue: element.kind.rawValue)?.title ?? "Stroke").fontWeight(.semibold)
            if element.kind == .dimension {
                if let measured {
                    Text("measures \(CanvasElement.millimetres(measured)) as built").foregroundStyle(.secondary)
                }
                if let angle = element.dimensionAngle {
                    Text(element.isOblique ? "at \(CanvasElement.degrees(angle))"
                                           : (abs(angle - 90) < 1 ? "upright" : "level"))
                        .foregroundStyle(.secondary)
                }
                if !given.isEmpty, measured != nil {
                    Button("Use the Measurement") { editor.useMeasurement() }.buttonStyle(.plain)
                }
            }
            Divider().frame(height: 18)
            Text(element.kind == .text || element.kind == .dimension
                 ? "Double-click to change · drag to move · Delete to remove"
                 : "Drag to move · Delete to remove").foregroundStyle(.secondary)
        }
    }

    /// Line several up, or space them evenly (three or more).
    private func arrangeControls(count: Int) -> some View {
        HStack(spacing: 2) {
            ForEach(BoardAlignment.allCases) { edge in
                Button { editor.align(edge) } label: {
                    Image(systemName: edge.symbol).frame(width: 24, height: 24)
                }
                .buttonStyle(.plain)
                .help(edge.title)
                .accessibilityLabel(edge.title)
            }
            Divider().frame(height: 18).padding(.horizontal, 4)
            Button { editor.distribute(horizontal: true) } label: {
                Image(systemName: "distribute.horizontal.center").frame(width: 24, height: 24)
            }
            .buttonStyle(.plain)
            .help("Space Evenly Across")
            .accessibilityLabel("Space evenly across")
            .disabled(count < 3)
            Button { editor.distribute(horizontal: false) } label: {
                Image(systemName: "distribute.vertical.center").frame(width: 24, height: 24)
            }
            .buttonStyle(.plain)
            .help("Space Evenly Down")
            .accessibilityLabel("Space evenly down")
            .disabled(count < 3)
        }
    }

    /// A note's colours. Double-click a note to type in it.
    private func colours(chosen: BoardItem.Colour?) -> some View {
        HStack(spacing: 10) {
            ForEach(BoardItem.Colour.allCases, id: \.self) { colour in
                Button { editor.setColour(colour) } label: {
                    Circle()
                        .fill(Color(cgColor: BoardRender.fill(colour)))
                        .overlay(Circle().strokeBorder(.primary.opacity(chosen == colour ? 0.75 : 0.15),
                                                       lineWidth: chosen == colour ? 2 : 1))
                        .frame(width: 18, height: 18)
                }
                .buttonStyle(.plain)
                .help("\(colour.rawValue.capitalized). Only for you: the agent is not told what a colour means.")
                .accessibilityLabel("\(colour.rawValue) note")
            }
        }
    }

    @ViewBuilder
    private func viewControls(_ view: BoardItem) -> some View {
        if view.isModel {
            HStack(spacing: 10) {
                Text(view.heading).fontWeight(.semibold)
                Text("Two fingers turn it · shift and two fingers slide it · pinch to zoom it").foregroundStyle(.secondary)
            }
        } else if view.showsPart {
            HStack(spacing: 10) {
                Text(view.heading).fontWeight(.semibold)
                Text("as built · mark it up").foregroundStyle(.secondary)
            }
        } else {
            sketchControls(view)
        }
    }

    private func sketchControls(_ view: BoardItem) -> some View {
        let title = view.title.trimmingCharacters(in: .whitespaces)
        return HStack(spacing: 10) {
            Text("View of the design:").foregroundStyle(.secondary)
            Menu {
                ForEach(DesignView.names, id: \.self) { name in
                    Button(name) { editor.setViewTitle(name) }
                }
                Divider()
                Button("Other Name…") {
                    customName = title
                    naming = true
                }
            } label: {
                Text(title.isEmpty ? "Choose…" : title).fontWeight(.semibold)
            }
            .menuStyle(.borderlessButton)
            .fixedSize()
            .popover(isPresented: $naming, arrowEdge: .bottom) {
                TextField("View name", text: $customName)
                    .textFieldStyle(.roundedBorder)
                    .frame(width: 200)
                    .padding(12)
                    .onSubmit {
                        editor.setViewTitle(customName)
                        naming = false
                    }
            }
        }
    }

    private func linkControls(_ link: BoardLink) -> some View {
        Picker("Line", selection: Binding(get: { link.arrow }, set: { editor.setArrow($0) })) {
            Image(systemName: "arrow.right").tag(true).help("From the first to the second")
            Image(systemName: "minus").tag(false).help("These two go together")
        }
        .pickerStyle(.segmented)
        .labelsHidden()
        .frame(width: 90)
    }
}

/// How a mark is drawn and which part it is, as a capsule under the inspector
/// while a drawing tool is in hand or a mark is selected. Filled is what is
/// seen from outside; Lines is something internal, inside the part. A selected
/// mark can be NAMED, and linked to the same part in another view ("Link to…",
/// then click it): marks with one name are one part, and the agent is told so.
struct MarkPalette: View {
    @Binding var editor: BoardEditor
    @State private var name = ""
    @FocusState private var naming: Bool

    /// A drawing tool (not the eraser) is in hand, a mark is selected, or a link
    /// is being made.
    static func shows(for editor: BoardEditor) -> Bool {
        editor.selectedElement != nil || editor.linkingFrom != nil
            || (editor.tool.draws && editor.tool != .eraser)
    }

    var body: some View {
        HStack(spacing: 10) {
            if editor.linkingFrom != nil {
                Image(systemName: "link").foregroundStyle(.secondary)
                Text("Click the same part in another view").fontWeight(.medium)
                Button("Cancel") { editor.escape() }.buttonStyle(.plain).foregroundStyle(.secondary)
            } else {
                Picker("Fill", selection: Binding(get: { editor.shownFill }, set: { editor.setMarkFill($0) })) {
                    ForEach(MarkFill.allCases) { fill in Text(fill.title).tag(fill) }
                }
                .pickerStyle(.segmented)
                .labelsHidden()
                .frame(width: 128)
                .help("Filled: seen from outside. Lines: internal, inside the part, not seen from here.")
                if let (_, element) = editor.selectedElement { partControls(element) }
            }
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 8)
        .glassEffect(.regular, in: .capsule)
        .onAppear { name = editor.selectedElement?.element.partName ?? "" }
        .onChange(of: editor.selectedElement?.element.id) { name = editor.selectedElement?.element.partName ?? "" }
        .onChange(of: editor.selectedElement?.element.part) { name = editor.selectedElement?.element.partName ?? "" }
        .onChange(of: editor.namingPart) { _, now in
            guard now else { return }
            name = editor.selectedElement?.element.partName ?? ""
            naming = true
            editor.namingPart = false
        }
    }

    @ViewBuilder
    private func partControls(_ element: CanvasElement) -> some View {
        Divider().frame(height: 18)
        TextField("Name this part", text: $name)
            .textFieldStyle(.roundedBorder)
            .frame(width: 150)
            .focused($naming)
            .onSubmit { editor.namePart(name); naming = false }
            .onChange(of: naming) { _, focused in if !focused { editor.namePart(name) } }
            .help("Marks with the same name are the same part, in every view. Double-click a name on the page to rename it there.")
        if let part = element.partName {
            let others = editor.marks(ofPart: part).filter { $0.element.id != element.id }
            Text(others.isEmpty ? "only here" : "also in \(Set(others.map(\.view.heading)).sorted().joined(separator: ", "))")
                .foregroundStyle(.secondary)
                .lineLimit(1)
        }
        Button { editor.startLinking() } label: { Label("Link to…", systemImage: "link") }
            .buttonStyle(.plain)
            .help("Then click the same part in another view")
        if element.part != nil {
            Button("Unlink") { editor.unlinkSelectedMark() }
                .buttonStyle(.plain)
                .foregroundStyle(.secondary)
        }
    }
}

/// The corner of a view that fills the window: its name, and an X to put it
/// back on the board.
struct CloseView: View {
    let title: String
    let close: () -> Void

    var body: some View {
        HStack(spacing: 6) {
            if !title.isEmpty {
                Text(title).fontWeight(.semibold).padding(.leading, 8)
            }
            Button(action: close) {
                Image(systemName: "xmark")
                    .font(.system(size: 13, weight: .semibold))
                    .frame(width: 30, height: 30)
                    .contentShape(.circle)
            }
            .buttonStyle(.plain)
            .help("Back to the board (Esc)")
            .accessibilityLabel("Close view")
        }
        .padding(4)
        .glassEffect(.regular, in: .capsule)
    }
}

/// A blank board says what it is for, with the ways to start.
struct EmptyBoard: View {
    let addNote: () -> Void
    let addPhoto: () -> Void

    var body: some View {
        VStack(spacing: 14) {
            Image(systemName: "scribble.variable")
                .font(.system(size: 34, weight: .light))
                .foregroundStyle(.secondary)
            Text("Your board")
                .font(.title2.weight(.semibold))
            Text("Lay out what the part should be like: notes, photos, and 3D models of the "
                 + "project's parts, grouped in sections, with comments pinned on. Drag the dot on "
                 + "any side to point one at another. Intuition CAD reads your words exactly and looks at the picture.")
                .multilineTextAlignment(.center)
                .foregroundStyle(.secondary)
                .frame(maxWidth: 360)
            HStack(spacing: 10) {
                Button("Add a Note", action: addNote)
                    .buttonStyle(InkButtonStyle())
                Button("Add a Photo", action: addPhoto)
                    .buttonStyle(.glass)
            }
            .controlSize(.large)
            .padding(.top, 4)
        }
        .padding(28)
        .glassEffect(.regular, in: .rect(cornerRadius: 28))
    }
}

// MARK: - The board itself

/// The open space: notes, views, photos and lines, selection, and the one text
/// field for the note being typed in.
struct BoardSurface: View {
    @Binding var editor: BoardEditor
    /// How much of the board is on screen, for Add, Fit and zoom.
    @Binding var size: CGSize
    /// Bumped to show the whole board again.
    var fitRequest = 0
    /// Picture files dropped on the board, and where (in board points).
    var dropPhotos: ([URL], CGPoint?) -> Void = { _, _ in }
    @FocusState private var typing: Bool
    /// Where the caret is in the note being typed in: at the end of its words
    /// when it opens, never the whole note selected (the first key would
    /// replace everything the note said).
    @State private var caret: TextSelection?
    @State private var pressed = false
    /// The latest mouse-down in this window, as AppKit saw it.
    @State private var lastDown = EventCatcher.Down()
    /// The wait, after two fingers turned a 3D model, before its picture is
    /// written out and the turn becomes a step.
    @State private var settleTurn: Task<Void, Never>?
    @State private var lastMagnification = 1.0
    @State private var fitted = false
    @State private var pointer: CGPoint?
    /// The faint dot grid behind the board (Settings > Appearance).
    @AppStorage(BoardBackdrop.dotsKey) private var showDots = true

    /// Selection, hover, handles and dots are drawn in ink, never in the
    /// system's accent colour: the app is monochrome (`AthenaApp.swift`).
    static var accent: CGColor { NSColor.labelColor.cgColor }

    /// The pale grey the composer's + and board buttons are filled with
    /// (`ContextRing.restingFill`), laid over the window as they are: on
    /// light it is a light grey, on dark a lighter dark one.
    static var composerGrey: CGColor { NSColor(ContextRing.restingFill).cgColor }

    var body: some View {
        GeometryReader { proxy in
            ZStack(alignment: .topLeading) {
                Canvas { context, canvasSize in
                    context.withCGContext { cg in
                        Self.paint(editor, size: canvasSize, hover: pointer, dots: showDots, in: cg)
                    }
                }
                .gesture(drag)
                .simultaneousGesture(magnify)
                .contextMenu { BoardMenu(editor: $editor, paste: { _ = paste() }) }
                .onContinuousHover { phase in
                    if case .active(let at) = phase { pointer = at } else { pointer = nil }
                }
                .pointerStyle(pointerStyle)
                .accessibilityLabel("Board")
                .accessibilityHint("Double-click for a note; double-click a note to type in it. Drag to select; hold Space to move the board.")

                if let id = editor.editingNote, let note = editor.shown.item(id) { noteField(for: note) }
                if let (item, pin) = editor.editingWords {
                    if let item, item.isSection { sectionNameField(item) }
                    else { commentField(at: pin) }
                }
                if let (view, element) = editor.editingElement { elementField(element, in: view) }
                if let tag = editor.editingTag { partNameField(tag.frame, in: tag.view) }
            }
            .dropDestination(for: URL.self) { urls, location in
                dropPhotos(urls, editor.viewport.toBoard(location))
                return urls.contains(where: BoardPhotos.isImage)
            }
            .background(EventCatcher(onScroll: { delta, location, zooms, slides in
                if !zooms, slides, turnModel(at: location, by: .zero, slide: delta) { return }
                if !zooms, !slides, turnModel(at: location, by: delta) { return }
                if zooms {
                    let factor = exp(delta.height * 0.01)
                    if turnModel(at: location, by: .zero, zoom: factor) { return }
                    editor.zoom(by: factor, about: location)
                } else {
                    editor.pan(by: delta)
                }
            }, onKey: key, onSpace: { editor.holdingSpace = $0 },
                                     onType: { editor.type($0) }, down: lastDown,
                                     onRightDown: { editor.selectForMenu(at: $0) }))
            .clipped()
            .onAppear { place(proxy.size) }
            .onChange(of: proxy.size) { _, now in place(now) }
            .onChange(of: fitRequest) {
                withAnimation(.smooth(duration: 0.25)) { editor.fit(in: proxy.size) }
            }
            .onChange(of: editor.editing) { _, now in
                caret = now == nil ? nil : Self.caretAtEnd(of: editor.editText)
                typing = now != nil
            }
        }
    }

    private func place(_ now: CGSize) {
        size = now
        editor.canvasSize = now
        if editor.focused != nil, now.width > 0 { editor.fit(in: now) }
        guard !fitted, now.width > 0 else { return }
        fitted = true
        editor.fit(in: now)
    }

    /// A key pressed in the window while no text is being typed: Delete takes
    /// what is selected, Escape steps back, a letter picks a tool. True when it
    /// was used.
    private func key(_ press: BoardKey) -> Bool {
        switch press {
        case .selectAll:
            editor.selectAll()
            return true
        case .enter: return editor.editSelectedNote()
        case .copy:
            guard let clip = editor.copySelection() else { return false }
            BoardClipboard.write(clip)
            editor.copied()
            return true
        case .cut:
            guard let clip = editor.cut() else { return false }
            BoardClipboard.write(clip)
            return true
        case .paste:
            return paste()
        case .duplicate: return editor.duplicate()
        case .bringToFront: return editor.bringToFront()
        case .sendToBack: return editor.sendToBack()
        case .nudge(let dx, let dy): return editor.nudge(dx, dy)
        case .delete: return editor.backspace() || editor.deleteSelection()
        case .escape:
            editor.escape()
            return true
        case .character(let c):
            guard let tool = BoardTool.offered.first(where: { $0.key == c }) else { return false }
            editor.setTool(tool)
            return true
        }
    }

    /// ⌘V: board items copied from a board, else a picture (a photo on the
    /// board), else words (a note that says them).
    private func paste() -> Bool {
        let board = NSPasteboard.general
        if let clip = BoardClipboard.read(from: board) { return editor.paste(clip) }
        if let url = BoardClipboard.pictureFile(from: board) {
            dropPhotos([url], nil)
            return true
        }
        if let text = board.string(forType: .string) {
            return editor.pasteText(text, visible: size) != nil
        }
        return false
    }

    /// Two fingers over a 3D model that can turn (`BoardEditor.turnable`)
    /// turn it: each picture is drawn in memory, and a moment after the
    /// fingers stop the last one is written out and the turn is ONE step.
    /// False when there is no such model there: the board pans.
    /// A pinch, or the scroll wheel with Command, over the same model zooms the
    /// part inside its frame (*zoom*, a factor) and the board stays where it is.
    /// Shift and two fingers (*slide*, the way the part should move) slide the
    /// part across its frame instead.
    private func turnModel(at location: CGPoint, by delta: CGSize, zoom: Double = 1, slide: CGSize = .zero) -> Bool {
        guard let item = editor.turnable(at: location), let model = item.model,
              let facing = editor.facing(item),
              let renderer = BoardModelRenderer.shared(mesh: model.mesh, body: item.name) else { return false }
        let toward = BoardModel.turned(facing, by: delta)
        let level = BoardModel.clamped(editor.zoomLevel(item) * zoom)
        // Sharp on screen, and never more than the picture that is kept.
        let side = min(max(item.w, item.h) * editor.viewport.scale * 2, BoardParts.modelEdge)
        var offset = editor.panOffset(item)
        offset += SIMD2(Double(slide.width) / max(item.w * editor.viewport.scale, 1),
                        Double(slide.height) / max(item.h * editor.viewport.scale, 1))
        offset = BoardModel.clamped(pan: offset)
        let image = renderer.image(toward: toward, zoom: level, pan: offset, size: CGSize(width: side, height: side))
        let key = "live-model:\(item.id)"
        CanvasRender.livePictures[key] = image
        editor.turn(item.id, toward: toward, zoom: level, pan: offset, picture: key)
        settleTurn?.cancel()
        settleTurn = Task { @MainActor in
            try? await Task.sleep(for: .milliseconds(350))
            guard !Task.isCancelled else { return }
            finishTurn()
        }
        return true
    }

    private func finishTurn() {
        guard let turning = editor.turning, let item = editor.board.item(turning.id), let model = item.model else {
            editor.finishTurn(picture: nil)
            return
        }
        var turned = model
        turned.toward = [turning.toward.x, turning.toward.y, turning.toward.z]
        turned.zoom = turning.zoom
        turned.pan = [turning.pan.x, turning.pan.y]
        editor.finishTurn(picture: BoardParts.modelPicture(turned, body: item.name))
        CanvasRender.livePictures[turning.picture] = nil
    }

    private var pointerStyle: PointerStyle? {
        guard let pointer else { return nil }
        if editor.holdingSpace { return pressed ? .grabActive : .grabIdle }
        switch editor.hover(at: pointer) {
        case .draw: return .rectSelection
        case .background where editor.tool == .section: return .rectSelection
        case .handle(let corner): return .frameResize(position: corner.position)
        case .background, .item, .link: return nil
        }
    }

    // MARK: pointer

    private var drag: some Gesture {
        DragGesture(minimumDistance: 0)
            .onChanged { value in
                // Things snap into line unless Command is held: snapping is
                // set before the press, so a dimension's first end snaps too.
                editor.snapping = !NSEvent.modifierFlags.contains(.command)
                if !pressed {
                    pressed = true
                    // The click count and Shift of the mouse-down this drag
                    // began with, as AppKit counted them.
                    editor.press(at: value.startLocation, clickCount: lastDown.clickCount,
                                 extend: lastDown.shift, duplicate: lastDown.option)
                }
                editor.drag(to: value.location)
            }
            .onEnded { value in
                editor.drag(to: value.location)
                editor.release()
                pressed = false
            }
    }

    private var magnify: some Gesture {
        MagnifyGesture()
            .onChanged { value in
                let factor = value.magnification / lastMagnification
                if !turnModel(at: value.startLocation, by: .zero, zoom: factor) {
                    editor.zoom(by: factor, about: value.startLocation)
                }
                lastMagnification = value.magnification
            }
            .onEnded { _ in lastMagnification = 1 }
    }

    // MARK: the note being typed in

    /// A text field over the text box or dimension value being typed, at the
    /// view's scale, in the view's ink.
    private func elementField(_ element: CanvasElement, in view: BoardItem) -> some View {
        let scale = editor.viewport.scale * BoardEditor.pageScale(of: view)
        let size = CanvasStyle.textSize * (element.kind == .dimension ? 0.8 : 1) * scale
        let ink = Color(cgColor: CanvasRender.colour(for: view.sketch?.mode ?? .sketch))
        let width = max(CanvasStyle.textWidth(editor.editText + "MMMM") * scale, 80)
        let anchor: CGPoint
        if element.kind == .dimension {
            let centre = BoardEditor.boardPoint(CanvasPoint(element.dimensionLabelCentre), in: view)
            let screen = editor.viewport.toScreen(centre)
            anchor = CGPoint(x: screen.x - width / 2, y: screen.y - size * 0.65)
        } else {
            anchor = editor.viewport.toScreen(BoardEditor.boardPoint(element.points.first ?? CanvasPoint(0, 0), in: view))
        }
        return TextField(element.kind == .dimension ? "40 mm" : "Text",
                         text: Binding(get: { editor.editText }, set: { editor.editText = Board.oneLine($0) }),
                         selection: $caret)
            .textFieldStyle(.plain)
            .font(.system(size: size, weight: element.kind == .dimension ? .semibold : .medium))
            .multilineTextAlignment(element.kind == .dimension ? .center : .leading)
            .foregroundStyle(ink)
            .padding(.horizontal, 3)
            .background(Color(cgColor: BoardRender.paper).opacity(0.9), in: .rect(cornerRadius: 3))
            .focused($typing)
            .onSubmit { editor.commitEditing() }
            .onExitCommand { editor.cancelEditing() }
            .frame(width: width, alignment: element.kind == .dimension ? .center : .leading)
            .offset(x: anchor.x, y: anchor.y)
            .onAppear {
                caret = Self.caretAtEnd(of: editor.editText)
                typing = true
            }
    }

    /// A text field over the name tag of a part being renamed, at the page's
    /// scale: the tag is left out of the picture while it is typed in.
    private func partNameField(_ frame: CGRect, in view: BoardItem) -> some View {
        let scale = editor.viewport.scale * BoardEditor.pageScale(of: view)
        let origin = editor.viewport.toScreen(BoardEditor.boardPoint(CanvasPoint(frame.minX, frame.minY), in: view))
        return TextField("Part name", text: Binding(get: { editor.editText },
                                                     set: { editor.editText = Board.oneLine($0) }),
                         selection: $caret)
            .textFieldStyle(.plain)
            .font(.system(size: 11 * scale, weight: .semibold))
            .foregroundStyle(Color(cgColor: BoardRender.ink))
            .padding(.horizontal, 3)
            .background(Color(cgColor: BoardRender.paper), in: .rect(cornerRadius: 4 * scale))
            .overlay(RoundedRectangle(cornerRadius: 4 * scale).strokeBorder(Color(cgColor: BoardRender.ink), lineWidth: 0.8))
            .focused($typing)
            .onSubmit { editor.commitEditing() }
            .onExitCommand { editor.cancelEditing() }
            .frame(width: max(frame.width * scale + 24, 90), alignment: .leading)
            .offset(x: origin.x, y: origin.y)
            .onAppear {
                caret = Self.caretAtEnd(of: editor.editText)
                typing = true
            }
    }

    /// A section's name typed in its pill, at the board's scale.
    private func sectionNameField(_ section: BoardItem) -> some View {
        let scale = editor.viewport.scale
        let label = BoardRender.sectionLabel(section)
        let origin = editor.viewport.toScreen(CGPoint(x: label.minX, y: label.minY))
        return TextField("Section name", text: Binding(get: { editor.editText },
                                                        set: { editor.editText = Board.oneLine($0) }),
                         selection: $caret)
            .accessibilityLabel("Section name")
            .textFieldStyle(.plain)
            .font(.system(size: BoardRender.sectionLabelSize * scale, weight: .semibold))
            .foregroundStyle(.white)
            .padding(.horizontal, 10 * scale)
            .frame(width: max(min(260, section.w - 20) * scale, 120), height: label.height * scale, alignment: .leading)
            .background(Color(cgColor: BoardRender.sectionLabelFill), in: .rect(cornerRadius: 6 * scale))
            .focused($typing)
            .onSubmit { editor.commitEditing() }
            .onExitCommand { editor.cancelEditing() }
            .offset(x: origin.x, y: origin.y)
            .onAppear {
                // A new section's name is all selected, to be typed over.
                caret = TextSelection(range: editor.editText.startIndex..<editor.editText.endIndex)
                typing = true
                DispatchQueue.main.async { typing = true }
            }
    }

    /// A comment being written: a card beside its pin, at screen size, as
    /// Figma's comment box is.
    private func commentField(at pin: CGPoint) -> some View {
        let at = editor.viewport.toScreen(pin)
        let side = BoardItem.commentSide * editor.viewport.scale
        return TextField("Add a comment", text: Binding(get: { editor.editText },
                                                         set: { editor.editText = Board.oneLine($0) }),
                         selection: $caret, axis: .vertical)
            .accessibilityLabel("Comment")
            .textFieldStyle(.plain)
            .font(.system(size: 13))
            .foregroundStyle(Color(cgColor: BoardRender.ink))
            .padding(10)
            .frame(width: 240, alignment: .topLeading)
            .background(Color(cgColor: BoardRender.paper), in: .rect(cornerRadius: 10))
            .shadow(color: .black.opacity(0.25), radius: 8, y: 2)
            .focused($typing)
            .onSubmit { editor.commitEditing() }
            .onExitCommand { editor.cancelEditing() }
            .offset(x: at.x + side + 8, y: at.y - side)
            .onAppear {
                caret = Self.caretAtEnd(of: editor.editText)
                typing = true
                DispatchQueue.main.async { typing = true }
            }
    }

    /// A real text field laid exactly over the note it edits, at the note's
    /// scale, so the words do not jump when it opens or closes.
    private func noteField(for note: BoardItem) -> some View {
        var note = note
        if let frame = editor.editingFrame { note.h = frame.height }
        let scale = editor.viewport.scale
        let origin = editor.viewport.toScreen(CGPoint(x: note.x, y: note.y))
        let pad = BoardRender.notePadding * scale
        // No prompt of its own: the empty note's "Type a note" is drawn by the
        // board, the same whether or not it is being typed in.
        return TextField("", text: Binding(get: { editor.editText },
                                           set: { editor.editText = Board.oneLine($0) }),
                         selection: $caret,
                         axis: .vertical)
            .accessibilityLabel("Note")
            .textFieldStyle(.plain)
            .font(.system(size: BoardRender.noteTextSize * scale, weight: .medium))
            .foregroundStyle(Color(cgColor: BoardRender.ink))
            .focused($typing)
            .onSubmit { editor.commitEditing() }
            .onExitCommand { editor.cancelEditing() }
            .frame(width: max(note.w * scale - 2 * pad, 20), height: max(note.h * scale - 2 * pad, 20),
                   alignment: .topLeading)
            .offset(x: origin.x + pad, y: origin.y + pad)
            .onAppear {
                caret = Self.caretAtEnd(of: editor.editText)
                typing = true
                // Again once the field is in the window: the first can come too soon.
                DispatchQueue.main.async { typing = true }
            }
            .onChange(of: typing) { _, focused in
                // Focusing a field selects all of it; put the caret back at the end.
                if focused { caret = Self.caretAtEnd(of: editor.editText) }
            }
    }

    static func caretAtEnd(of text: String) -> TextSelection {
        TextSelection(insertionPoint: text.endIndex)
    }

    // MARK: drawing

    /// The board as it is on screen: background and dots, then the lines,
    /// notes, views and photos through `BoardRender` (the same routines as the
    /// PNG), then what only the screen shows: placeholders, hover and selection.
    static func paint(_ editor: BoardEditor, size: CGSize, hover: CGPoint? = nil, dots: Bool = true, in cg: CGContext) {
        let viewport = editor.viewport
        // A view that fills the window is the window: its page on the composer
        // buttons' pale grey, no dots, no card.
        let wholeWindow = editor.focused != nil
        cg.setFillColor(NSColor.textBackgroundColor.cgColor)
        cg.fill(CGRect(origin: .zero, size: size))
        if wholeWindow {
            cg.setFillColor(composerGrey)
            cg.fill(CGRect(origin: .zero, size: size))
        }

        cg.saveGState()
        cg.scaleBy(x: viewport.scale, y: viewport.scale)
        cg.translateBy(x: -viewport.origin.x, y: -viewport.origin.y)
        let visible = CGRect(origin: viewport.origin,
                             size: CGSize(width: size.width / viewport.scale,
                                          height: size.height / viewport.scale))
        if !wholeWindow && dots { drawDots(in: visible, scale: viewport.scale, cg) }

        var board = editor.shown
        // A view opened to fill the window is all there is.
        if let id = editor.focused { board = board.showing(only: id) }
        // The note being typed in is drawn empty (the text field is the words),
        // as tall as the words so far.
        if let id = editor.editingNote {
            board.setText(id, "")
            if let frame = editor.editingFrame { board.resize(id, to: frame) }
        }
        // A text box being typed in is the field; a dimension keeps its line
        // and the field is its value.
        if let (view, element) = editor.editingElement {
            if element.kind == .dimension {
                var blank = element
                blank.text = "\u{200B}"
                board.sketch(view.id) { $0.replace(blank) }
            } else {
                board.sketch(view.id) { $0.remove(element.id) }
            }
        }
        if let crop = editor.cropping, let photo = board.item(crop.id) {
            BoardRender.drawUncropped(photo, in: cg)
        }
        if let id = editor.focused, let page = board.item(id) {
            BoardRender.drawPage(page, in: cg)
        } else {
            BoardRender.drawContents(board, in: cg)
        }
        drawPlaceholders(board, typing: editor.editingNote, typed: editor.editText, in: cg)

        if let hover, !editor.isDragging, editor.tool == .select,
           let item = board.item(at: viewport.toBoard(hover)), editor.selectedItem?.id != item.id {
            cg.setStrokeColor(accent.copy(alpha: 0.5) ?? accent)
            cg.setLineWidth(1.5 / viewport.scale)
            cg.addPath(CGPath(roundedRect: item.frame.insetBy(dx: -2 / viewport.scale, dy: -2 / viewport.scale),
                              cornerWidth: 8, cornerHeight: 8, transform: nil))
            cg.strokePath()
        }
        drawSelection(editor, board: board, in: cg)
        drawDots(editor, hover: hover, in: cg)
        if let (view, element) = editor.selectedElement, editor.editing == nil {
            drawElementSelection(element, in: view, scale: viewport.scale, cg)
            drawPartPartners(of: element, in: editor, scale: viewport.scale, cg)
        }
        if let from = editor.linkingFrom, let view = board.item(from.view), let element = view.sketch?.element(from.id) {
            drawElementSelection(element, in: view, scale: viewport.scale, cg)
        }
        drawGuides(editor.guides, scale: viewport.scale, in: cg)
        if let mark = editor.snapMark {
            // Where a dimension's end has caught: a small ring and cross.
            let r = 6 / viewport.scale
            cg.saveGState()
            cg.setStrokeColor(guideColour)
            cg.setLineWidth(1.5 / viewport.scale)
            cg.strokeEllipse(in: CGRect(x: mark.x - r, y: mark.y - r, width: 2 * r, height: 2 * r))
            cg.addLines(between: [CGPoint(x: mark.x - 2 * r, y: mark.y), CGPoint(x: mark.x + 2 * r, y: mark.y)])
            cg.addLines(between: [CGPoint(x: mark.x, y: mark.y - 2 * r), CGPoint(x: mark.x, y: mark.y + 2 * r)])
            cg.strokePath()
            cg.restoreGState()
        }
        if let crop = editor.cropping { drawCropHandles(crop.rect, scale: viewport.scale, in: cg) }
        if let arrow = editor.pendingArrow, CanvasElement.gap(arrow.from, arrow.to) > 1 {
            cg.setStrokeColor(accent)
            cg.setLineWidth(BoardRender.lineWidth)
            cg.setLineCap(.round)
            cg.setLineJoin(.round)
            let path = editor.pendingRoute ?? [arrow.from, arrow.to]
            cg.addPath(BoardRoute.rounded(path))
            cg.addLines(between: CanvasRender.arrowHead(from: path[path.count - 2], to: arrow.to))
            cg.strokePath()
        }
        if let draft = editor.sectionDraft {
            var section = BoardItem.section(editor.nextSectionName, frame: draft)
            section.id = "draft"
            BoardRender.drawSection(section, in: cg)
        }
        if case .newComment(let at, _) = editor.editing {
            BoardRender.drawComment(BoardItem.comment("", at: at, on: nil), number: 0, in: cg)
        }
        if let comment = editor.commentShown(hover: hover) {
            drawCommentWords(comment, scale: viewport.scale, in: cg)
        }
        if let box = editor.marquee {
            cg.setFillColor(accent.copy(alpha: 0.08) ?? accent)
            cg.fill(box)
            cg.setStrokeColor(accent.copy(alpha: 0.7) ?? accent)
            cg.setLineWidth(1 / viewport.scale)
            cg.stroke(box)
        }
        cg.restoreGState()
    }

    /// The other marks of the selected mark's part, in every view that shows
    /// them: a dashed box round each, so what is linked reads at a glance.
    private static func drawPartPartners(of element: CanvasElement, in editor: BoardEditor, scale: Double, _ cg: CGContext) {
        guard let name = element.partName else { return }
        cg.saveGState()
        defer { cg.restoreGState() }
        cg.setStrokeColor(guideColour)
        cg.setLineWidth(1.5 / scale)
        cg.setLineDash(phase: 0, lengths: [5 / scale, 3 / scale])
        for (view, mark) in editor.marks(ofPart: name) where mark.id != element.id {
            let box = mark.alignmentBounds
            guard !box.isNull else { continue }
            let a = BoardEditor.boardPoint(CanvasPoint(box.minX, box.minY), in: view)
            let b = BoardEditor.boardPoint(CanvasPoint(box.maxX, box.maxY), in: view)
            cg.stroke(CGRect(x: a.x, y: a.y, width: b.x - a.x, height: b.y - a.y).insetBy(dx: -4 / scale, dy: -4 / scale))
        }
    }

    /// A selected mark: a dashed box round it, and a handle on each end or
    /// corner of a two-point mark, which reshapes it.
    private static func drawElementSelection(_ element: CanvasElement, in view: BoardItem, scale: Double,
                                             _ cg: CGContext) {
        var page = element.points.map(\.cg)
        switch element.kind {
        case .text:
            if let o = page.first {
                page.append(CGPoint(x: o.x + CanvasStyle.textWidth(element.text), y: o.y + CanvasStyle.textHeight))
            }
        case .dimension:
            let c = element.dimensionLabelCentre
            page += [CGPoint(x: c.x - 24, y: c.y - 10), CGPoint(x: c.x + 24, y: c.y + 10)]
        default: break
        }
        let onBoard = page.map { BoardEditor.boardPoint(CanvasPoint($0), in: view) }
        guard let first = onBoard.first else { return }
        let box = onBoard.reduce(CGRect(origin: first, size: .zero)) { $0.union(CGRect(origin: $1, size: .zero)) }
            .insetBy(dx: -6 / scale, dy: -6 / scale)
        cg.saveGState()
        cg.setStrokeColor(accent)
        cg.setLineWidth(1.5 / scale)
        cg.setLineDash(phase: 0, lengths: [5 / scale, 4 / scale])
        cg.stroke(box)
        cg.setLineDash(phase: 0, lengths: [])
        if element.points.count == 2, element.kind != .pen {
            let side = 9 / scale
            for p in element.points {
                let b = BoardEditor.boardPoint(p, in: view)
                let handle = CGRect(x: b.x - side / 2, y: b.y - side / 2, width: side, height: side)
                cg.setFillColor(CGColor(gray: 1, alpha: 1))
                cg.fillEllipse(in: handle)
                cg.strokeEllipse(in: handle)
            }
        }
        cg.restoreGState()
    }

    /// Where what is dragged lines up with something else: thin magenta lines,
    /// as in every drawing app.
    static let guideColour = CGColor(red: 0.95, green: 0.20, blue: 0.55, alpha: 1)

    private static func drawGuides(_ guides: [BoardGuide], scale: Double, in cg: CGContext) {
        guard !guides.isEmpty else { return }
        cg.saveGState()
        cg.setStrokeColor(guideColour)
        cg.setLineWidth(1 / scale)
        for guide in guides {
            let pad = 12 / scale
            switch guide.axis {
            case .vertical:
                cg.addLines(between: [CGPoint(x: guide.position, y: guide.from - pad),
                                      CGPoint(x: guide.position, y: guide.to + pad)])
            case .horizontal:
                cg.addLines(between: [CGPoint(x: guide.from - pad, y: guide.position),
                                      CGPoint(x: guide.to + pad, y: guide.position)])
            }
        }
        cg.strokePath()
        cg.restoreGState()
    }

    /// A crop's corners: thick L shapes, as Photos draws them.
    private static func drawCropHandles(_ rect: CGRect, scale: Double, in cg: CGContext) {
        cg.saveGState()
        cg.setStrokeColor(CGColor(gray: 1, alpha: 1))
        cg.setLineWidth(1 / scale)
        cg.stroke(rect)
        let arm = min(18 / scale, rect.width / 3, rect.height / 3)
        cg.setLineCap(.square)
        // Dark under white, so the corners show on paper and on any picture.
        for (colour, width) in [(CGColor(gray: 0, alpha: 0.45), 6.0), (CGColor(gray: 1, alpha: 1), 4.0)] {
            cg.setStrokeColor(colour)
            cg.setLineWidth(width / scale)
            for corner in BoardEditor.Corner.allCases {
                let p = corner.point(of: rect)
                let sx: Double = [.topLeft, .bottomLeft].contains(corner) ? 1 : -1
                let sy: Double = [.topLeft, .topRight].contains(corner) ? 1 : -1
                cg.addLines(between: [CGPoint(x: p.x + sx * arm, y: p.y), p, CGPoint(x: p.x, y: p.y + sy * arm)])
            }
            cg.strokePath()
        }
        cg.restoreGState()
    }

    private static func drawDots(in visible: CGRect, scale: Double, _ cg: CGContext) {
        let spacing = 32.0
        guard spacing * scale >= 10 else { return }
        cg.setFillColor(NSColor.tertiaryLabelColor.withAlphaComponent(0.35).cgColor)
        let radius = 1.2 / scale
        var x = (visible.minX / spacing).rounded(.down) * spacing
        while x <= visible.maxX {
            var y = (visible.minY / spacing).rounded(.down) * spacing
            while y <= visible.maxY {
                cg.fillEllipse(in: CGRect(x: x - radius, y: y - radius, width: radius * 2, height: radius * 2))
                y += spacing
            }
            x += spacing
        }
    }

    /// On screen only, never in the picture (which shows no word the user did
    /// not choose): the faint "Type a note" in a note with nothing in it, typed in or not.
    static let notePlaceholder = "Type a note"

    private static func drawPlaceholders(_ board: Board, typing: String?, typed: String, in cg: CGContext) {
        let noteFaint: [NSAttributedString.Key: Any] = [
            .font: NSFont.systemFont(ofSize: BoardRender.noteTextSize, weight: .medium),
            .foregroundColor: NSColor(cgColor: BoardRender.ink)?.withAlphaComponent(0.3) ?? .gray,
        ]
        for item in board.items {
            if item.kind == .note,
                      (item.id == typing ? typed : item.text ?? "").trimmingCharacters(in: .whitespaces).isEmpty {
                // One look for an empty note, whether or not it is being typed in.
                let text = NSAttributedString(string: notePlaceholder, attributes: noteFaint)
                CanvasRender.withAppKit(cg) {
                    text.draw(at: CGPoint(x: item.x + BoardRender.notePadding, y: item.y + BoardRender.notePadding))
                }
            }
        }
    }

    /// Lines are in board units, so every width is divided by the scale to stay
    /// the same size on screen.
    private static func drawSelection(_ editor: BoardEditor, board: Board, in cg: CGContext) {
        let scale = editor.viewport.scale
        for id in editor.selectedIDs where editor.selectedIDs.count > 1 {
            guard let item = board.item(id) else { continue }
            let corner = item.isView ? BoardRender.viewCorner : BoardRender.noteCorner
            cg.setStrokeColor(accent)
            cg.setLineWidth(2 / scale)
            cg.addPath(CGPath(roundedRect: item.frame.insetBy(dx: -2 / scale, dy: -2 / scale),
                              cornerWidth: corner + 2, cornerHeight: corner + 2, transform: nil))
            cg.strokePath()
        }
        if let link = editor.selectedLink, let path = board.route(of: link) {
            cg.setLineWidth(6 / scale)
            cg.setLineCap(.round)
            cg.setLineJoin(.round)
            cg.setStrokeColor(accent.copy(alpha: 0.4) ?? accent)
            cg.addPath(BoardRoute.rounded(path))
            cg.strokePath()
        }
        cg.setStrokeColor(accent)
        guard let item = editor.selectedItem else { return }
        let corner = item.isView ? BoardRender.viewCorner : BoardRender.noteCorner
        cg.setLineWidth(2 / scale)
        cg.addPath(CGPath(roundedRect: item.frame.insetBy(dx: -2 / scale, dy: -2 / scale),
                          cornerWidth: corner + 2, cornerHeight: corner + 2, transform: nil))
        cg.strokePath()
        guard editor.tool == .select, editor.cropping == nil,
              item.kind == .note || item.isSection || item.keepsProportions else { return }
        let side = 9 / scale
        for c in BoardEditor.Corner.allCases {
            let p = c.point(of: item.frame)
            let handle = CGRect(x: p.x - side / 2, y: p.y - side / 2, width: side, height: side)
            cg.setFillColor(CGColor(gray: 1, alpha: 1))
            cg.fillEllipse(in: handle)
            cg.setLineWidth(1.5 / scale)
            cg.strokeEllipse(in: handle)
        }
    }
}

extension BoardSurface {
    /// A comment's words, in a card beside its pin at screen size (only on
    /// screen: the picture has the pin's number, the agent the words).
    static func drawCommentWords(_ comment: BoardItem, scale: Double, in cg: CGContext) {
        let words = comment.title
        guard !words.isEmpty else { return }
        let attributes: [NSAttributedString.Key: Any] = [
            .font: NSFont.systemFont(ofSize: 13 / scale), .foregroundColor: NSColor(cgColor: BoardRender.ink) ?? .black,
        ]
        let text = NSAttributedString(string: words, attributes: attributes)
        let pad = 10 / scale, width = 240 / scale
        let height = text.boundingRect(with: CGSize(width: width - 2 * pad, height: .greatestFiniteMagnitude),
                                       options: [.usesLineFragmentOrigin]).height.rounded(.up)
        let card = CGRect(x: comment.frame.maxX + 8 / scale, y: comment.frame.minY,
                          width: width, height: height + 2 * pad)
        cg.saveGState()
        cg.setShadow(offset: CGSize(width: 0, height: 2 / scale), blur: 8 / scale, color: CGColor(gray: 0, alpha: 0.3))
        cg.addPath(CGPath(roundedRect: card, cornerWidth: 10 / scale, cornerHeight: 10 / scale, transform: nil))
        cg.setFillColor(BoardRender.paper)
        cg.fillPath()
        cg.restoreGState()
        CanvasRender.withAppKit(cg) {
            text.draw(with: card.insetBy(dx: pad, dy: pad), options: [.usesLineFragmentOrigin], context: nil)
        }
    }

    /// The dot on each side of the items `BoardEditor.dotted` shows: drag one
    /// to point that item at another. The one under the pointer, and the side
    /// a pulled line would land on, are filled.
    static func drawDots(_ editor: BoardEditor, hover: CGPoint?, in cg: CGContext) {
        let scale = editor.viewport.scale
        let under = hover.flatMap { editor.connectorDot(near: $0) }
        let r = BoardEditor.dotRadius / scale
        for item in editor.dotted(hover: hover) {
            for side in BoardSide.allCases {
                let landing = editor.connectorTarget.map { $0.id == item.id && $0.side == side } ?? false
                let lit = landing || (under?.item.id == item.id && under?.side == side)
                let p = landing ? side.point(of: item.frame)
                                : side.dot(of: item.frame, gap: BoardEditor.dotGap / scale)
                let dot = CGRect(x: p.x - r, y: p.y - r, width: 2 * r, height: 2 * r)
                    .insetBy(dx: lit ? -1.5 / scale : 0, dy: lit ? -1.5 / scale : 0)
                cg.setFillColor(lit ? accent : NSColor.textBackgroundColor.cgColor)
                cg.fillEllipse(in: dot)
                cg.setStrokeColor(accent)
                cg.setLineWidth(1.5 / scale)
                cg.strokeEllipse(in: dot)
            }
        }
    }
}

extension BoardEditor.Corner {
    var position: FrameResizePosition {
        switch self {
        case .topLeft: .topLeading
        case .topRight: .topTrailing
        case .bottomLeft: .bottomLeading
        case .bottomRight: .bottomTrailing
        }
    }
}

/// A key the board acts on.
enum BoardKey: Equatable {
    case delete, escape, selectAll, enter
    case copy, cut, paste, duplicate, bringToFront, sendToBack
    /// An arrow key: what is selected moves this far (ten times with Shift).
    case nudge(Double, Double)
    case character(Character)

    static let space: UInt16 = 49

    /// The text a key press types (case, digits and punctuation kept), or nil
    /// for a shortcut, an arrow, Return, Delete, Escape or any other control.
    static func printable(_ characters: String?, modifiers: NSEvent.ModifierFlags) -> String? {
        guard modifiers.intersection([.command, .control]).isEmpty, let characters, !characters.isEmpty,
              characters.unicodeScalars.allSatisfy({ scalar in
                  !CharacterSet.controlCharacters.contains(scalar) && !(0xF700...0xF8FF).contains(scalar.value)
              }) else { return nil }
        return characters
    }

    /// The key an event is, when it is one the board acts on: Delete or Forward
    /// Delete, Escape, Return, an arrow key, ⌘A ⌘C ⌘X ⌘V ⌘D ⌘] ⌘[, or one letter with no
    /// modifier but Shift. Any other
    /// key with Command, Control or Option belongs to the menus.
    static func from(keyCode: UInt16, characters: String?, modifiers: NSEvent.ModifierFlags) -> BoardKey? {
        let held = modifiers.intersection([.command, .control, .option, .shift])
        if held == .command {
            switch characters?.lowercased() {
            case "a": return .selectAll
            case "c": return .copy
            case "x": return .cut
            case "v": return .paste
            case "d": return .duplicate
            case "]": return .bringToFront
            case "[": return .sendToBack
            default: return nil
            }
        }
        guard modifiers.intersection([.command, .control, .option]).isEmpty else { return nil }
        let step = modifiers.contains(.shift) ? 10.0 : 1.0
        switch keyCode {
        case 51, 117: return .delete
        case 53: return .escape
        case 36, 76: return .enter
        case 123: return .nudge(-step, 0)
        case 124: return .nudge(step, 0)
        case 125: return .nudge(0, step)
        case 126: return .nudge(0, -step)
        default:
            guard let text = characters?.lowercased(), text.count == 1, let c = text.first, c.isLetter
            else { return nil }
            return .character(c)
        }
    }
}

/// What SwiftUI cannot give the board directly. Two-finger scroll pans it and
/// scroll with Command held zooms about the pointer; the board's keys (Delete,
/// Escape, ⌘A, the tools' letters, the space bar held to pan) work wherever the
/// focus is in the window, as long as no text is being typed; and each
/// mouse-down's click count and Shift are kept for the drag that follows (a
/// double-click is AppKit's to count, not a guess from the gesture). Local
/// AppKit monitors listen, answer only for events in this view's window, and
/// leave the rest alone.
struct EventCatcher: NSViewRepresentable {
    /// A mouse-down, as AppKit saw it. A reference, so the monitor's write is
    /// read by the gesture that the same click starts, without a redraw.
    final class Down {
        var clickCount = 1
        var shift = false
        var option = false
    }

    /// The scroll's delta (the way the content should move), where in the view,
    /// whether it is a zoom, and whether Shift is held (a slide).
    var onScroll: (CGSize, CGPoint, Bool, Bool) -> Void
    /// A key; true when it was used.
    var onKey: (BoardKey) -> Bool
    /// The space bar went down (true) or up.
    var onSpace: (Bool) -> Void = { _ in }
    /// Text typed while no field has the focus: true when a note took it.
    var onType: (String) -> Bool = { _ in false }
    var down = Down()
    /// A right-click, where in the view: before its menu opens.
    var onRightDown: (CGPoint) -> Void = { _ in }

    func makeNSView(context: Context) -> CatcherView {
        let view = CatcherView()
        updateNSView(view, context: context)
        return view
    }

    func updateNSView(_ view: CatcherView, context: Context) {
        view.onScroll = onScroll
        view.onKey = onKey
        view.onSpace = onSpace
        view.onType = onType
        view.down = down
        view.onRightDown = onRightDown
    }

    final class CatcherView: NSView {
        var onScroll: ((CGSize, CGPoint, Bool, Bool) -> Void)?
        var onKey: ((BoardKey) -> Bool)?
        var onSpace: ((Bool) -> Void)?
        var onType: ((String) -> Bool)?
        var down = Down()
        var onRightDown: ((CGPoint) -> Void)?
        private var monitors: [Any] = []
        private var spaceHeld = false

        override var isFlipped: Bool { true }
        /// Never takes a click: the board's own gestures get them.
        override func hitTest(_ point: NSPoint) -> NSView? { nil }

        override func viewDidMoveToWindow() {
            monitors.forEach(NSEvent.removeMonitor)
            monitors = []
            guard window != nil else { return }
            if let scroll = NSEvent.addLocalMonitorForEvents(matching: .scrollWheel, handler: { [weak self] event in
                // Only plain numbers cross into the main actor; the event stays here.
                let window = event.window.map(ObjectIdentifier.init)
                let location = event.locationInWindow
                let precise = event.hasPreciseScrollingDeltas
                let delta = CGSize(width: event.scrollingDeltaX, height: event.scrollingDeltaY)
                let zooms = event.modifierFlags.contains(.command)
                let slides = event.modifierFlags.contains(.shift)
                let handled = MainActor.assumeIsolated {
                    self?.scroll(window: window, location: location, precise: precise,
                                 delta: delta, zooms: zooms, slides: slides) ?? false
                }
                return handled ? nil : event
            }) { monitors.append(scroll) }
            if let keys = NSEvent.addLocalMonitorForEvents(matching: .keyDown, handler: { [weak self] event in
                let window = event.window.map(ObjectIdentifier.init)
                let code = event.keyCode, repeated = event.isARepeat
                let plain = event.modifierFlags.intersection([.command, .control, .option]).isEmpty
                let key = BoardKey.from(keyCode: code, characters: event.charactersIgnoringModifiers,
                                        modifiers: event.modifierFlags)
                let typed = BoardKey.printable(event.characters, modifiers: event.modifierFlags)
                let handled = MainActor.assumeIsolated {
                    guard let self else { return false }
                    if code == BoardKey.space, plain { return self.space(true, repeated: repeated, window: window) }
                    return self.key(key, typed: typed, window: window)
                }
                return handled ? nil : event
            }) { monitors.append(keys) }
            if let ups = NSEvent.addLocalMonitorForEvents(matching: .keyUp, handler: { [weak self] event in
                guard event.keyCode == BoardKey.space else { return event }
                let window = event.window.map(ObjectIdentifier.init)
                let handled = MainActor.assumeIsolated {
                    self?.space(false, repeated: false, window: window) ?? false
                }
                return handled ? nil : event
            }) { monitors.append(ups) }
            if let downs = NSEvent.addLocalMonitorForEvents(matching: .leftMouseDown, handler: { [weak self] event in
                let window = event.window.map(ObjectIdentifier.init)
                let count = event.clickCount, shift = event.modifierFlags.contains(.shift)
                let option = event.modifierFlags.contains(.option)
                MainActor.assumeIsolated {
                    guard let self, let mine = self.window, window == ObjectIdentifier(mine) else { return }
                    self.down.clickCount = max(count, 1)
                    self.down.shift = shift
                    self.down.option = option
                }
                return event
            }) { monitors.append(downs) }
            if let rights = NSEvent.addLocalMonitorForEvents(matching: .rightMouseDown, handler: { [weak self] event in
                let window = event.window.map(ObjectIdentifier.init)
                let location = event.locationInWindow
                MainActor.assumeIsolated {
                    guard let self, let mine = self.window, window == ObjectIdentifier(mine) else { return }
                    let point = self.convert(location, from: nil)
                    if self.bounds.contains(point) { self.onRightDown?(point) }
                }
                return event
            }) { monitors.append(rights) }
        }

        /// The space bar, held while no text is typed, pans; let go, it stops
        /// (even if typing began meanwhile, so it is never left held).
        private func space(_ isDown: Bool, repeated: Bool, window id: ObjectIdentifier?) -> Bool {
            guard let window, id == ObjectIdentifier(window) else { return false }
            if !isDown {
                guard spaceHeld else { return false }
                spaceHeld = false
                onSpace?(false)
                return true
            }
            guard window.isKeyWindow, !(window.firstResponder is NSText) else { return false }
            // A selected note takes the space as a space, not as the hand.
            if onType?(" ") == true { return true }
            if !repeated, !spaceHeld {
                spaceHeld = true
                onSpace?(true)
            }
            return true
        }

        private func scroll(window id: ObjectIdentifier?, location: CGPoint, precise: Bool,
                            delta: CGSize, zooms: Bool, slides: Bool) -> Bool {
            guard let window, id == ObjectIdentifier(window) else { return false }
            let point = convert(location, from: nil)
            guard bounds.contains(point) else { return false }
            let scale = precise ? 1.0 : 8.0
            onScroll?(CGSize(width: delta.width * scale, height: delta.height * scale), point, zooms, slides)
            return true
        }

        /// Not while text is being typed anywhere in the window (a note, a
        /// view's name): the key is that text's.
        private func key(_ key: BoardKey?, typed: String?, window id: ObjectIdentifier?) -> Bool {
            guard let window, id == ObjectIdentifier(window), window.isKeyWindow,
                  !(window.firstResponder is NSText) else { return false }
            // A note that is selected is typed in: its words, not the tools' letters.
            if let typed, onType?(typed) == true { return true }
            guard let key else { return false }
            return onKey?(key) ?? false
        }

        isolated deinit {
            monitors.forEach(NSEvent.removeMonitor)
        }
    }
}

/// The board in the composer: a small picture of it, what is on it, open and
/// remove.
struct BoardChip: View {
    let board: Board
    let open: () -> Void
    let remove: () -> Void

    var body: some View {
        HStack(spacing: 8) {
            Button(action: open) {
                HStack(spacing: 8) {
                    if let data = BoardRender.png(board, maxEdge: 96), let image = NSImage(data: data) {
                        Image(nsImage: image)
                            .resizable()
                            .scaledToFill()
                            .frame(width: 28, height: 28)
                            .clipShape(.rect(cornerRadius: 6))
                    }
                    Text("\(board.displayName) · \(board.summary)").lineLimit(1)
                }
            }
            .buttonStyle(.plain)
            .help("Open the board")
            Button(action: remove) {
                Image(systemName: "xmark.circle.fill").foregroundStyle(.tertiary)
            }
            .buttonStyle(.plain)
            .help("Remove the board from this design")
            .accessibilityLabel("Remove board")
        }
        .font(.system(size: 14.5))
        .padding(.vertical, 4)
        .padding(.horizontal, 6)
        .background(.fill.tertiary, in: .rect(cornerRadius: 8))
    }
}

/// The board's right-click menu: what can be done to what was clicked.
struct BoardMenu: View {
    @Binding var editor: BoardEditor
    let paste: () -> Void

    var body: some View {
        let ids = editor.selectedIDs
        let one = editor.selectedItem
        if let one, one.kind == .note {
            Button("Edit Note") { editor.beginEditing(one.id) }
        }
        if let one, one.kind == .photo {
            Button("Crop Photo") { editor.beginCrop(one.id) }
        }
        if !ids.isEmpty {
            Divider()
            Button("Cut") { if let clip = editor.cut() { BoardClipboard.write(clip) } }
            Button("Copy") {
                if let clip = editor.copySelection() {
                    BoardClipboard.write(clip)
                    editor.copied()
                }
            }
        }
        Button("Paste", action: paste)
        if !ids.isEmpty {
            Button("Duplicate") { editor.duplicate() }
            Divider()
            Button("Bring to Front") { editor.bringToFront() }
            Button("Send to Back") { editor.sendToBack() }
            if ids.count >= 2 {
                Menu("Align") {
                    ForEach(BoardAlignment.allCases) { edge in
                        Button(edge.title) { editor.align(edge) }
                    }
                    if ids.count >= 3 {
                        Divider()
                        Button("Space Evenly Across") { editor.distribute(horizontal: true) }
                        Button("Space Evenly Down") { editor.distribute(horizontal: false) }
                    }
                }
            }
            Divider()
            Button("Delete", role: .destructive) { editor.deleteSelection() }
        }
        if editor.selectedLink != nil {
            Button("Delete Line", role: .destructive) { editor.deleteSelection() }
        }
        Divider()
        Button("Select All") { editor.selectAll() }
    }
}

/// The board's own copies on the system clipboard: its items as JSON under a
/// private type, and their words as plain text for anywhere else.
enum BoardClipboard {
    static let type = NSPasteboard.PasteboardType(BoardClip.pasteboardType)

    static func write(_ clip: BoardClip, to board: NSPasteboard = .general) {
        guard let data = try? JSONEncoder().encode(clip) else { return }
        board.clearContents()
        board.declareTypes([type, .string], owner: nil)
        board.setData(data, forType: type)
        board.setString(clip.text, forType: .string)
    }

    static func read(from board: NSPasteboard = .general) -> BoardClip? {
        guard let data = board.data(forType: type), let clip = try? JSONDecoder().decode(BoardClip.self, from: data),
              !clip.isEmpty else { return nil }
        return clip
    }

    /// A picture on the clipboard, as a file the board can import: a picture
    /// file copied in Finder, or the pixels themselves written to a temporary
    /// PNG. Nil when there is none.
    static func pictureFile(from board: NSPasteboard = .general) -> URL? {
        if let urls = board.readObjects(forClasses: [NSURL.self], options: [.urlReadingFileURLsOnly: true]) as? [URL],
           let picture = urls.first(where: BoardPhotos.isImage) {
            return picture
        }
        guard let image = NSImage(pasteboard: board), let tiff = image.tiffRepresentation,
              let png = NSBitmapImageRep(data: tiff)?.representation(using: .png, properties: [:]) else { return nil }
        let url = FileManager.default.temporaryDirectory.appendingPathComponent("pasted-\(UUID().uuidString).png")
        return (try? png.write(to: url)) == nil ? nil : url
    }
}

/// The board's main button (Done, Add a Note): a capsule in the ink colour with the window's colour for
/// its word, so it reads in the light and in the dark (`.glassProminent` with
/// the ink as its tint left dark words on a black capsule in the light).
struct InkButtonStyle: ButtonStyle {
    /// A fixed height, for a button that sits beside round ones (the board's
    /// Done is as tall as Undo and Redo, so their ends are the same curve).
    var height: CGFloat?
    @Environment(\.isEnabled) private var enabled

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.system(size: 13, weight: .semibold))
            .foregroundStyle(Color(nsColor: .windowBackgroundColor))
            .padding(.horizontal, 16)
            .padding(.vertical, height == nil ? 6 : 0)
            .frame(height: height)
            .background(Capsule().fill(Color.primary.opacity(configuration.isPressed ? 0.75 : 1)))
            .opacity(enabled ? 1 : 0.4)
            .contentShape(Capsule())
    }
}
