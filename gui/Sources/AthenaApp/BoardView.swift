import AppKit
import SwiftUI

// MARK: - The sketch window
//
// One design's board in a window of its own: views of the design drawn with
// the canvas's tools, sticky notes beside them, lines between. A real window
// rather than a sheet, so it can be resized, go full screen, and sit beside the
// conversation while the part is built. It edits the design's board LIVE
// (there is no Done-or-lose-it copy): every change is stored as it is made, one
// undo history covers the whole board, and a board left with nothing on it is
// kept as nothing.
//
// `BoardSurface` draws through `BoardRender`, the routine that also writes the
// PNG the pipeline receives, so a note or a view looks the same here and in the
// picture. The rules of what a press does are `BoardEditor`'s (tested without a
// window); this file only turns SwiftUI and AppKit events into those calls and
// lays the controls out in Liquid Glass over the board.

struct BoardWindow: View {
    @Binding var target: BoardTarget
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss
    @State private var editor = BoardEditor()
    /// The target whose board `editor` holds.
    @State private var loaded: BoardTarget?
    @State private var size = CGSize(width: 1000, height: 700)
    @State private var fitRequest = 0
    @State private var naming = false
    @State private var customName = ""

    /// Built with an editor already part-way through something (a test looks
    /// at the window mid-edit); otherwise the board is read from the model.
    init(target: Binding<BoardTarget>, editor: BoardEditor? = nil) {
        _target = target
        if let editor {
            _editor = State(initialValue: editor)
            _loaded = State(initialValue: target.wrappedValue)
        }
    }

    private var design: Design? {
        if case .design(let id) = target { return model.designs.first { $0.id == id } }
        return nil
    }

    /// The part's latest picture, to draw a view over.
    private var latestRender: String? {
        guard let path = design?.items.last(where: { $0.kind == .render && $0.image != nil })?.image,
              FileManager.default.fileExists(atPath: path) else { return nil }
        return path
    }

    var body: some View {
        ZStack {
            BoardSurface(editor: $editor, size: $size, fitRequest: fitRequest)
                .ignoresSafeArea()
            overlays
        }
        .frame(minWidth: 640, minHeight: 460)
        .navigationTitle(design?.name ?? "New Design")
        .navigationSubtitle("Sketch")
        .toolbar { toolbar }
        .onAppear(perform: load)
        .onChange(of: target) { load() }
        .onChange(of: model.boardRequest) { takeRequest() }
        .onChange(of: editor.board) { _, board in
            guard loaded == target else { return }
            model.store(board, for: target)
        }
        .onChange(of: model.draftBoardAdoptedBy) { _, id in
            // The draft became a design with its first message: follow it,
            // keeping the editor (and its undo) as it is.
            guard target == .draft, let id else { return }
            loaded = .design(id)
            target = .design(id)
        }
        .onChange(of: model.board(for: target)) { _, stored in
            // Removed from the composer, or the design deleted: nothing to show.
            if stored == nil, !editor.board.withoutEmptyViews.isBlank, loaded == target { dismiss() }
        }
    }

    /// The window's toolbar and the inspector above, the tool palette below:
    /// the board runs under them, but is fitted and added to clear of them.
    static let controlInsets = BoardInsets(top: 108, left: 24, bottom: 92, right: 24)

    private func load() {
        defer { takeRequest() }
        if loaded != target {
            model.absorbSketches(for: target)
            editor = BoardEditor(board: model.board(for: target) ?? Board())
            loaded = target
        }
        editor.insets = Self.controlInsets
        fitRequest += 1
    }

    /// Draw a Sketch asked for a view to draw in: one, unless an empty one is
    /// already waiting.
    private func takeRequest() {
        guard let request = model.boardRequest, request.target == target else { return }
        model.boardRequest = nil
        guard request.addView else { return }
        if let empty = editor.views.first(where: \.isEmptyView) {
            editor.setTool(.pen)
            editor.reveal(empty.frame, in: size)
        } else {
            editor.addView("", visible: size)
        }
    }

    // MARK: toolbar

    @ToolbarContentBuilder
    private var toolbar: some ToolbarContent {
        ToolbarItemGroup(placement: .navigation) {
            ControlGroup {
                Button { editor.undo() } label: { Label("Undo", systemImage: "arrow.uturn.backward") }
                    .keyboardShortcut("z", modifiers: .command)
                    .disabled(!editor.board.canUndo && editor.editing == nil)
                    .help("Undo (⌘Z)")
                Button { editor.redo() } label: { Label("Redo", systemImage: "arrow.uturn.forward") }
                    .keyboardShortcut("z", modifiers: [.command, .shift])
                    .disabled(!editor.board.canRedo)
                    .help("Redo (⇧⌘Z)")
            }
        }
        ToolbarItemGroup(placement: .primaryAction) {
            Menu {
                Section("A View of the Design") {
                    ForEach(DesignView.names, id: \.self) { name in
                        Button(name) { editor.addView(name, visible: size) }
                    }
                }
                if let render = latestRender {
                    Section {
                        Button("Over the Current Part") {
                            editor.addView(DesignView.overPart, background: render,
                                           size: Self.viewSize(over: render), visible: size)
                        }
                    }
                }
            } label: {
                Label("Add View", systemImage: "rectangle.badge.plus")
            }
            .help("Add a view of the design to sketch in")
            .disabled(editor.board.items.count >= Board.maxItems)
            Button { editor.addNoteAtCentre(of: size) } label: {
                Label("Add Note", systemImage: "note.text.badge.plus")
            }
            .help("Add a sticky note (or double-click the board)")
            .disabled(editor.board.items.count >= Board.maxItems)
        }
        ToolbarSpacer(.fixed)
        ToolbarItem(placement: .primaryAction) {
            Button("Done") {
                editor.commitEditing()
                model.store(editor.board, for: target)
                dismiss()
            }
            .buttonStyle(.glassProminent)
            .help("Close the sketch. It goes with your next message.")
        }
    }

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
            Spacer(minLength: 0)
            ZStack(alignment: .bottom) {
                HStack(alignment: .bottom) {
                    ZoomControl(editor: $editor, size: size, fit: { fitRequest += 1 })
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
                ToolPalette(editor: $editor)
            }
            .padding(16)
        }
        .overlay {
            if editor.board.isBlank && editor.editing == nil && !editor.isDragging {
                EmptyBoard(addView: { editor.addView("", visible: size) },
                           addNote: { editor.addNoteAtCentre(of: size) })
                    .transition(.opacity.combined(with: .scale(0.96)))
            }
        }
        .animation(.smooth(duration: 0.2), value: editor.board.isBlank)
    }
}

// MARK: - Controls over the board

/// The tools, in floating glass capsules at the bottom of the window: the
/// board's own (select, note, connect), then the canvas's (pen to eraser).
struct ToolPalette: View {
    @Binding var editor: BoardEditor

    private static let groups: [[BoardTool]] = [[.select, .note, .connect],
                                                [.pen, .line, .rectangle, .ellipse, .arrow, .text, .eraser]]

    var body: some View {
        GlassEffectContainer(spacing: 10) {
            HStack(spacing: 10) {
                ForEach(Self.groups.indices, id: \.self) { g in
                    HStack(spacing: 2) {
                        ForEach(Self.groups[g]) { tool in button(tool) }
                    }
                    .padding(5)
                    .glassEffect(.regular, in: .capsule)
                }
            }
        }
    }

    private func button(_ tool: BoardTool) -> some View {
        let chosen = editor.tool == tool
        return Button { editor.setTool(tool) } label: {
            Image(systemName: tool.symbol)
                .font(.system(size: 15, weight: chosen ? .semibold : .regular))
                .frame(width: 34, height: 34)
                .foregroundStyle(chosen ? Color(nsColor: .textBackgroundColor) : .primary)
                .background(chosen ? Color.primary : .clear, in: .circle)
                .contentShape(.circle)
        }
        .buttonStyle(.plain)
        .help("\(tool.title) (\(String(tool.key).uppercased()))")
        .accessibilityLabel(tool.title)
        .accessibilityAddTraits(chosen ? .isSelected : [])
        .animation(.smooth(duration: 0.15), value: chosen)
    }
}

struct ZoomControl: View {
    @Binding var editor: BoardEditor
    let size: CGSize
    let fit: () -> Void

    var body: some View {
        HStack(spacing: 0) {
            Button { zoom(1 / 1.25) } label: { Image(systemName: "minus").frame(width: 30, height: 30) }
                .help("Zoom out (⌘−)")
                .keyboardShortcut("-", modifiers: .command)
                .accessibilityLabel("Zoom out")
            Button(action: fit) {
                Text("\(Int((editor.viewport.scale * 100).rounded()))%")
                    .monospacedDigit()
                    .frame(minWidth: 46)
            }
            .help("Show the whole board (⌘0)")
            .keyboardShortcut("0", modifiers: .command)
            Button { zoom(1.25) } label: { Image(systemName: "plus").frame(width: 30, height: 30) }
                .help("Zoom in (⌘+)")
                .keyboardShortcut("=", modifiers: .command)
                .accessibilityLabel("Zoom in")
        }
        .buttonStyle(.plain)
        .font(.system(size: 13, weight: .medium))
        .padding(.horizontal, 6)
        .frame(height: 40)
        .glassEffect(.regular, in: .capsule)
    }

    private func zoom(_ factor: Double) {
        withAnimation(.smooth(duration: 0.15)) {
            editor.zoom(by: factor, about: CGPoint(x: size.width / 2, y: size.height / 2))
        }
    }
}

/// What can be done to what is selected, or what the tool in hand wants next,
/// in a glass capsule at the top of the board. Nothing when there is nothing
/// to say.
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
        "\(editor.tool)|\(String(describing: editor.selection))|\(editor.editing != nil)|\(editor.connectFrom ?? "")"
    }

    private var content: AnyView? {
        if editor.editingNote != nil {
            return AnyView(Text("\(editor.editText.count) of \(Board.maxNoteCharacters) characters · "
                                + "Return to finish, Esc to discard").foregroundStyle(.secondary))
        }
        if case .label = editor.editing {
            return AnyView(Text("Type a label · Return to place it, Esc to discard").foregroundStyle(.secondary))
        }
        if editor.tool == .connect {
            return AnyView(Text(editor.connectFrom == nil
                                ? "Click a note or view, then the one it goes to"
                                : "Now click the one it goes to · Esc to stop").foregroundStyle(.secondary))
        }
        if let link = editor.selectedLink { return AnyView(linkControls(link)) }
        if let item = editor.selectedItem {
            if item.isView { return AnyView(viewControls(item)) }
            if item.kind == .note { return AnyView(noteControls(item)) }
        }
        if editor.tool.draws, editor.views.isEmpty {
            return AnyView(Text("Draw anywhere to start a view of your design").foregroundStyle(.secondary))
        }
        return nil
    }

    private func noteControls(_ note: BoardItem) -> some View {
        HStack(spacing: 10) {
            ForEach(BoardItem.Colour.allCases, id: \.self) { colour in
                Button { editor.setColour(colour) } label: {
                    Circle()
                        .fill(Color(cgColor: BoardRender.fill(colour)))
                        .overlay(Circle().strokeBorder(.primary.opacity(note.colour == colour ? 0.75 : 0.15),
                                                       lineWidth: note.colour == colour ? 2 : 1))
                        .frame(width: 18, height: 18)
                }
                .buttonStyle(.plain)
                .help("\(colour.rawValue.capitalized). Only for you: the agent is not told what a colour means.")
                .accessibilityLabel("\(colour.rawValue) note")
            }
            Divider().frame(height: 18)
            Button("Edit") { editor.beginEditing(note.id) }
                .buttonStyle(.plain)
            deleteButton
        }
    }

    private func viewControls(_ view: BoardItem) -> some View {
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
            Divider().frame(height: 18)
            Button("Draw") { editor.setTool(.pen) }
                .buttonStyle(.plain)
            deleteButton
        }
    }

    private func linkControls(_ link: BoardLink) -> some View {
        HStack(spacing: 10) {
            Picker("Line", selection: Binding(get: { link.arrow }, set: { editor.setArrow($0) })) {
                Image(systemName: "arrow.right").tag(true).help("From the first to the second")
                Image(systemName: "minus").tag(false).help("These two go together")
            }
            .pickerStyle(.segmented)
            .labelsHidden()
            .frame(width: 90)
            deleteButton
        }
    }

    private var deleteButton: some View {
        Button(role: .destructive) { editor.deleteSelection() } label: {
            Image(systemName: "trash")
        }
        .buttonStyle(.plain)
        .help("Delete (⌫)")
        .accessibilityLabel("Delete")
    }
}

/// A blank board says what it is for, with the two ways to start.
struct EmptyBoard: View {
    let addView: () -> Void
    let addNote: () -> Void

    var body: some View {
        VStack(spacing: 14) {
            Image(systemName: "pencil.and.scribble")
                .font(.system(size: 34, weight: .light))
                .foregroundStyle(.secondary)
            Text("Sketch your design")
                .font(.title2.weight(.semibold))
            Text("Draw views of it — top, front, side — and put notes beside them. "
                 + "Athena reads your notes word for word and looks at the picture.")
                .multilineTextAlignment(.center)
                .foregroundStyle(.secondary)
                .frame(maxWidth: 340)
            HStack(spacing: 10) {
                Button("Add a View", action: addView)
                    .buttonStyle(.glassProminent)
                Button("Add a Note", action: addNote)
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

/// The open space: notes, views and lines, selection, and the one text field
/// for what is being typed.
struct BoardSurface: View {
    @Binding var editor: BoardEditor
    /// How much of the board is on screen, for Add, Fit and zoom.
    @Binding var size: CGSize
    /// Bumped to show the whole board again.
    var fitRequest = 0
    private enum Focus { case surface, text }
    @FocusState private var focus: Focus?
    @State private var pressed = false
    @State private var lastMagnification = 1.0
    @State private var fitted = false
    @State private var pointer: CGPoint?

    static let accent = NSColor.controlAccentColor.cgColor

    var body: some View {
        GeometryReader { proxy in
            ZStack(alignment: .topLeading) {
                Canvas { context, canvasSize in
                    context.withCGContext { cg in
                        Self.paint(editor, size: canvasSize, hover: pointer, in: cg)
                    }
                }
                .gesture(drag)
                .simultaneousGesture(magnify)
                .onContinuousHover { phase in
                    if case .active(let at) = phase { pointer = at } else { pointer = nil }
                }
                .pointerStyle(pointerStyle)
                .accessibilityLabel("Sketch board")
                .accessibilityHint("Double-click for a note. Choose the pen to draw a view of the design.")

                editorField
            }
            .background(ScrollCatcher { delta, location, zooms in
                if zooms {
                    editor.zoom(by: exp(delta.height * 0.01), about: location)
                } else {
                    editor.pan(by: delta)
                }
            })
            .clipped()
            .focusable()
            .focused($focus, equals: .surface)
            .focusEffectDisabled()
            .onKeyPress(.delete) { editor.deleteSelection() ? .handled : .ignored }
            .onKeyPress(.deleteForward) { editor.deleteSelection() ? .handled : .ignored }
            .onKeyPress(.escape) { editor.escape(); return .handled }
            .onKeyPress(characters: .letters, phases: .down) { press in
                guard press.modifiers.isEmpty || press.modifiers == .shift, editor.editing == nil,
                      let tool = BoardTool.allCases.first(where: { String($0.key) == press.characters.lowercased() })
                else { return .ignored }
                editor.setTool(tool)
                return .handled
            }
            .onAppear {
                place(proxy.size)
                focus = .surface
            }
            .onChange(of: proxy.size) { _, now in place(now) }
            .onChange(of: fitRequest) {
                withAnimation(.smooth(duration: 0.25)) { editor.fit(in: proxy.size) }
            }
            .onChange(of: editor.editing) { _, now in focus = now == nil ? .surface : .text }
        }
    }

    private func place(_ now: CGSize) {
        size = now
        guard !fitted, now.width > 0 else { return }
        fitted = true
        editor.fit(in: now)
    }

    private var pointerStyle: PointerStyle? {
        guard let pointer else { return nil }
        if pressed, editor.isDragging, editor.tool == .select { return .grabActive }
        switch editor.hover(at: pointer) {
        case .draw: return .rectSelection
        case .handle(let corner): return .frameResize(position: corner.position)
        case .background: return editor.tool == .select ? .grabIdle : nil
        case .item, .link: return nil
        }
    }

    // MARK: pointer

    private var drag: some Gesture {
        DragGesture(minimumDistance: 0)
            .onChanged { value in
                if !pressed {
                    pressed = true
                    editor.press(at: value.startLocation,
                                 clickCount: NSApp.currentEvent?.clickCount ?? 1)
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
                editor.zoom(by: value.magnification / lastMagnification, about: value.startLocation)
                lastMagnification = value.magnification
            }
            .onEnded { _ in lastMagnification = 1 }
    }

    // MARK: what is being typed

    @ViewBuilder
    private var editorField: some View {
        switch editor.editing {
        case .note(let id):
            if let note = editor.shown.item(id) { noteField(for: note) }
        case .label(let viewID, let at):
            if let view = editor.shown.item(viewID) { labelField(in: view, at: at) }
        case nil:
            EmptyView()
        }
    }

    private var text: Binding<String> {
        Binding(get: { editor.editText }, set: { editor.editText = Board.oneLine($0) })
    }

    /// A real text field laid exactly over the note it edits, at the note's
    /// scale, so the words do not jump when it opens or closes.
    private func noteField(for note: BoardItem) -> some View {
        let scale = editor.viewport.scale
        let origin = editor.viewport.toScreen(CGPoint(x: note.x, y: note.y))
        let pad = BoardRender.notePadding * scale
        return TextField("Type a note", text: text, axis: .vertical)
            .textFieldStyle(.plain)
            .font(.system(size: BoardRender.noteTextSize * scale, weight: .medium))
            .foregroundStyle(Color(cgColor: BoardRender.ink))
            .focused($focus, equals: .text)
            .onSubmit { editor.commitEditing() }
            .onExitCommand { editor.cancelEditing() }
            .frame(width: max(note.w * scale - 2 * pad, 20), height: max(note.h * scale - 2 * pad, 20),
                   alignment: .topLeading)
            .offset(x: origin.x + pad, y: origin.y + pad)
            .onAppear { focus = .text }
    }

    /// A label typed where it was clicked inside a view, in the view's ink at
    /// the view's scale.
    private func labelField(in view: BoardItem, at point: CanvasPoint) -> some View {
        let sketch = view.sketch
        let pageScale = sketch.map { min(view.w / $0.width, view.h / $0.height) } ?? 1
        let size = CanvasStyle.textSize * pageScale * editor.viewport.scale
        let origin = editor.viewport.toScreen(BoardEditor.boardPoint(point, in: view))
        return TextField("Label", text: text)
            .textFieldStyle(.plain)
            .font(.system(size: size, weight: .medium))
            .foregroundStyle(Color(cgColor: CanvasRender.ink))
            .focused($focus, equals: .text)
            .onSubmit { editor.commitEditing() }
            .onExitCommand { editor.cancelEditing() }
            .frame(width: 260, alignment: .leading)
            .offset(x: origin.x, y: origin.y)
            .onAppear { focus = .text }
    }

    // MARK: drawing

    /// The board as it is on screen: background and dots, then the lines,
    /// notes and views through `BoardRender` (the same routines as the PNG),
    /// then what only the screen shows: unnamed views, hover and selection.
    static func paint(_ editor: BoardEditor, size: CGSize, hover: CGPoint? = nil, in cg: CGContext) {
        let viewport = editor.viewport
        cg.setFillColor(NSColor.textBackgroundColor.cgColor)
        cg.fill(CGRect(origin: .zero, size: size))

        cg.saveGState()
        cg.scaleBy(x: viewport.scale, y: viewport.scale)
        cg.translateBy(x: -viewport.origin.x, y: -viewport.origin.y)
        let visible = CGRect(origin: viewport.origin,
                             size: CGSize(width: size.width / viewport.scale,
                                          height: size.height / viewport.scale))
        drawDots(in: visible, scale: viewport.scale, cg)

        var board = editor.shown
        // The note being typed in is drawn empty: the text field is the words.
        if let id = editor.editingNote { board.setText(id, "") }
        BoardRender.drawContents(board, in: cg)
        drawUnnamedViews(board, in: cg)

        if let hover, !editor.isDragging, editor.tool == .select || editor.tool == .connect,
           let item = board.item(at: viewport.toBoard(hover)), editor.selectedItem?.id != item.id {
            cg.setStrokeColor(accent.copy(alpha: 0.5) ?? accent)
            cg.setLineWidth(1.5 / viewport.scale)
            cg.addPath(CGPath(roundedRect: item.frame.insetBy(dx: -2 / viewport.scale, dy: -2 / viewport.scale),
                              cornerWidth: 8, cornerHeight: 8, transform: nil))
            cg.strokePath()
        }
        drawSelection(editor, board: board, in: cg)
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

    /// A view with no name yet says so above it, on screen only: the picture
    /// never shows a word the user did not choose.
    private static func drawUnnamedViews(_ board: Board, in cg: CGContext) {
        let attributes: [NSAttributedString.Key: Any] = [
            .font: NSFont.systemFont(ofSize: BoardRender.viewTitleSize, weight: .regular),
            .foregroundColor: NSColor.tertiaryLabelColor,
        ]
        for view in board.items where view.isView && view.title.trimmingCharacters(in: .whitespaces).isEmpty {
            let text = NSAttributedString(string: "Unnamed view", attributes: attributes)
            let height = text.size().height
            CanvasRender.withAppKit(cg) {
                text.draw(at: CGPoint(x: view.x + 2, y: view.y - BoardRender.viewTitleGap - height))
            }
        }
    }

    /// Lines are in board units, so every width is divided by the scale to stay
    /// the same size on screen.
    private static func drawSelection(_ editor: BoardEditor, board: Board, in cg: CGContext) {
        let scale = editor.viewport.scale
        if let link = editor.selectedLink, let (a, b) = board.ends(of: link) {
            cg.setLineWidth(6 / scale)
            cg.setLineCap(.round)
            cg.setStrokeColor(accent.copy(alpha: 0.4) ?? accent)
            cg.addLines(between: [a, b])
            cg.strokePath()
        }
        cg.setStrokeColor(accent)
        if let id = editor.connectFrom, let item = board.item(id) {
            cg.setLineWidth(2.5 / scale)
            cg.setLineDash(phase: 0, lengths: [7 / scale, 5 / scale])
            cg.addPath(CGPath(roundedRect: item.frame.insetBy(dx: -4 / scale, dy: -4 / scale),
                              cornerWidth: 10, cornerHeight: 10, transform: nil))
            cg.strokePath()
            cg.setLineDash(phase: 0, lengths: [])
        }
        guard let item = editor.selectedItem, editor.connectFrom != item.id else { return }
        let corner = item.isView ? BoardRender.viewCorner : BoardRender.noteCorner
        cg.setLineWidth(2 / scale)
        cg.addPath(CGPath(roundedRect: item.frame.insetBy(dx: -2 / scale, dy: -2 / scale),
                          cornerWidth: corner + 2, cornerHeight: corner + 2, transform: nil))
        cg.strokePath()
        guard editor.tool == .select, item.kind == .note || item.isView else { return }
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

/// Two-finger scroll pans the board; scroll with Command held zooms about the
/// pointer. SwiftUI has no scroll-wheel event, so a local AppKit monitor
/// listens, answers only for events inside this view, and leaves the rest alone.
struct ScrollCatcher: NSViewRepresentable {
    /// The scroll's delta (the way the content should move), where in the view,
    /// and whether it is a zoom.
    var onScroll: (CGSize, CGPoint, Bool) -> Void

    func makeNSView(context: Context) -> CatcherView {
        let view = CatcherView()
        view.onScroll = onScroll
        return view
    }

    func updateNSView(_ view: CatcherView, context: Context) {
        view.onScroll = onScroll
    }

    final class CatcherView: NSView {
        var onScroll: ((CGSize, CGPoint, Bool) -> Void)?
        private var monitor: Any?

        override var isFlipped: Bool { true }
        /// Never takes a click: the board's own gestures get them.
        override func hitTest(_ point: NSPoint) -> NSView? { nil }

        override func viewDidMoveToWindow() {
            if let monitor { NSEvent.removeMonitor(monitor) }
            monitor = nil
            guard window != nil else { return }
            monitor = NSEvent.addLocalMonitorForEvents(matching: .scrollWheel) { [weak self] event in
                // Only plain numbers cross into the main actor; the event stays here.
                let window = event.window.map(ObjectIdentifier.init)
                let location = event.locationInWindow
                let precise = event.hasPreciseScrollingDeltas
                let delta = CGSize(width: event.scrollingDeltaX, height: event.scrollingDeltaY)
                let zooms = event.modifierFlags.contains(.command)
                let handled = MainActor.assumeIsolated {
                    self?.handle(window: window, location: location, precise: precise,
                                 delta: delta, zooms: zooms) ?? false
                }
                return handled ? nil : event
            }
        }

        private func handle(window id: ObjectIdentifier?, location: CGPoint, precise: Bool,
                            delta: CGSize, zooms: Bool) -> Bool {
            guard let window, id == ObjectIdentifier(window) else { return false }
            let point = convert(location, from: nil)
            guard bounds.contains(point) else { return false }
            let scale = precise ? 1.0 : 8.0
            onScroll?(CGSize(width: delta.width * scale, height: delta.height * scale), point, zooms)
            return true
        }

        isolated deinit {
            if let monitor { NSEvent.removeMonitor(monitor) }
        }
    }
}

/// The sketch in the composer: a small picture of the board, what is on it,
/// open and remove.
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
                    Text("Sketch · \(board.summary)").lineLimit(1)
                }
            }
            .buttonStyle(.plain)
            .help("Open the sketch")
            Button(action: remove) {
                Image(systemName: "xmark.circle.fill").foregroundStyle(.tertiary)
            }
            .buttonStyle(.plain)
            .help("Remove the sketch from this design")
            .accessibilityLabel("Remove sketch")
        }
        .font(.system(size: 14.5))
        .padding(.vertical, 4)
        .padding(.horizontal, 6)
        .background(.fill.tertiary, in: .rect(cornerRadius: 8))
    }
}
