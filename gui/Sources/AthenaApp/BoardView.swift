import AppKit
import SwiftUI

// MARK: - The board, on screen
//
// `BoardSurface` is the open space and its pointer; `BoardEditorView` is the
// sheet around it, opened from the composer. Both draw through `BoardRender`,
// the routine that also writes the PNG the pipeline receives, so a note looks
// the same here and in the picture. The rules of what a press does are
// `BoardEditor`'s (tested without a window); this file only turns SwiftUI and
// AppKit events into those calls.

/// The open space: notes and lines, selection, and the one text field for the
/// note being typed in.
struct BoardSurface: View {
    @Binding var editor: BoardEditor
    /// How much of the board is on screen, for the sheet's Add and Fit.
    @Binding var size: CGSize
    private enum Focus { case surface, text }
    @FocusState private var focus: Focus?
    @State private var pressed = false
    @State private var lastMagnification = 1.0
    @State private var fitted = false

    static let background = Color(nsColor: .textBackgroundColor)
    static let accent = NSColor.controlAccentColor.cgColor

    var body: some View {
        GeometryReader { proxy in
            ZStack(alignment: .topLeading) {
                Canvas { context, canvasSize in
                    context.withCGContext { cg in
                        Self.paint(editor, size: canvasSize, in: cg)
                    }
                }
                .gesture(drag)
                .simultaneousGesture(magnify)
                .accessibilityLabel("Board")
                .accessibilityHint("Double-click to add a note. Drag a note to move it.")

                if let id = editor.editing, let note = editor.shown.item(id) {
                    editorField(for: note)
                }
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
            .onAppear { place(proxy.size) }
            .onChange(of: proxy.size) { _, now in place(now) }
        }
    }

    private func place(_ now: CGSize) {
        size = now
        guard !fitted, now.width > 0 else { return }
        fitted = true
        editor.fit(in: now)
    }

    // MARK: pointer

    private var drag: some Gesture {
        DragGesture(minimumDistance: 0)
            .onChanged { value in
                if !pressed {
                    pressed = true
                    focus = .surface
                    editor.press(at: value.startLocation,
                                 clickCount: NSApp.currentEvent?.clickCount ?? 1)
                }
                editor.drag(to: value.location)
            }
            .onEnded { value in
                editor.drag(to: value.location)
                editor.release()
                pressed = false
                if editor.editing != nil { focus = .text }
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

    // MARK: the note being typed in

    /// A real text field laid exactly over the note it edits, at the note's
    /// scale, so the words do not jump when it opens or closes.
    private func editorField(for note: BoardItem) -> some View {
        let scale = editor.viewport.scale
        let origin = editor.viewport.toScreen(CGPoint(x: note.x, y: note.y))
        let pad = BoardRender.notePadding * scale
        return TextField("Type a note", text: Binding(get: { editor.editText },
                                                      set: { editor.editText = Board.oneLine($0) }),
                         axis: .vertical)
            .textFieldStyle(.plain)
            .font(.system(size: BoardRender.noteTextSize * scale))
            .foregroundStyle(Color(cgColor: BoardRender.ink))
            .focused($focus, equals: .text)
            .onSubmit {
                editor.commitEditing()
                focus = .surface
            }
            .onExitCommand {
                editor.cancelEditing()
                focus = .surface
            }
            .frame(width: max(note.w * scale - 2 * pad, 20), height: max(note.h * scale - 2 * pad, 20),
                   alignment: .topLeading)
            .offset(x: origin.x + pad, y: origin.y + pad)
            .onAppear { focus = .text }
    }

    // MARK: drawing

    /// The board as it is on screen: background and dots, then the lines and
    /// notes through `BoardRender` (the same routines as the PNG), then the
    /// selection over them.
    static func paint(_ editor: BoardEditor, size: CGSize, in cg: CGContext) {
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
        if let id = editor.editing { board.setText(id, "") }
        for link in board.links { BoardRender.draw(link, on: board, in: cg) }
        for item in board.items { BoardRender.draw(item, in: cg) }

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

    /// Lines are in board units, so every width is divided by the scale to stay
    /// the same size on screen.
    private static func drawSelection(_ editor: BoardEditor, board: Board, in cg: CGContext) {
        let scale = editor.viewport.scale
        cg.setStrokeColor(accent)
        if let link = editor.selectedLink, let (a, b) = board.ends(of: link) {
            cg.setLineWidth(5 / scale)
            cg.setLineCap(.round)
            cg.setStrokeColor(accent.copy(alpha: 0.45) ?? accent)
            cg.addLines(between: [a, b])
            cg.strokePath()
        }
        cg.setStrokeColor(accent)
        if let id = editor.connectFrom, let item = board.item(id) {
            cg.setLineWidth(3 / scale)
            cg.setLineDash(phase: 0, lengths: [8 / scale, 5 / scale])
            cg.stroke(item.frame.insetBy(dx: -3 / scale, dy: -3 / scale))
            cg.setLineDash(phase: 0, lengths: [])
        }
        if let item = editor.selectedItem, editor.connectFrom != item.id {
            cg.setLineWidth(2 / scale)
            cg.stroke(item.frame.insetBy(dx: -1 / scale, dy: -1 / scale))
            if item.kind == .note {
                let side = 10 / scale
                let handle = CGRect(x: item.frame.maxX - side / 2, y: item.frame.maxY - side / 2,
                                    width: side, height: side)
                cg.setFillColor(CGColor(gray: 1, alpha: 1))
                cg.fill(handle)
                cg.stroke(handle)
            }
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

/// The sheet: tools above, the board, and Cancel / Done below. It works on a
/// copy of the board and hands it back only from Done.
struct BoardEditorView: View {
    @Environment(\.dismiss) private var dismiss
    @Environment(AppModel.self) private var model
    @State private var editor: BoardEditor
    @State private var size = CGSize(width: 800, height: 500)
    let done: (Board) -> Void

    init(editing: BoardEditing, done: @escaping (Board) -> Void) {
        self.init(editor: BoardEditor(board: editing.board), done: done)
    }

    /// From a state already part-way through something (a test looks at the
    /// sheet mid-edit).
    init(editor: BoardEditor, done: @escaping (Board) -> Void) {
        _editor = State(initialValue: editor)
        self.done = done
    }

    var body: some View {
        VStack(spacing: 0) {
            toolbar
            Divider()
            BoardSurface(editor: $editor, size: $size)
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            Divider()
            footer
        }
        .frame(minWidth: 880, minHeight: 640)
    }

    // MARK: pieces

    private var toolbar: some View {
        HStack(spacing: 6) {
            Button { editor.addNoteAtCentre(of: size) } label: {
                Label("Note", systemImage: "plus.square")
            }
            .disabled(editor.board.items.count >= Board.maxItems)
            .help("Add a sticky note (or double-click the board)")
            Toggle(isOn: Binding(get: { editor.mode == .connect },
                                 set: { editor.setMode($0 ? .connect : .select) })) {
                Label("Connect", systemImage: "arrow.right")
            }
            .toggleStyle(.button)
            .disabled(editor.board.items.count < 2)
            .help("Click one note, then another, to draw a line from the first to the second")
            Divider().frame(height: 18).padding(.horizontal, 6)
            Button { editor.undo() } label: { Image(systemName: "arrow.uturn.backward") }
                .keyboardShortcut("z", modifiers: .command)
                .disabled(!editor.board.canUndo && editor.editing == nil)
                .help("Undo (⌘Z)")
                .accessibilityLabel("Undo")
            Button { editor.redo() } label: { Image(systemName: "arrow.uturn.forward") }
                .keyboardShortcut("z", modifiers: [.command, .shift])
                .disabled(!editor.board.canRedo)
                .help("Redo (⇧⌘Z)")
                .accessibilityLabel("Redo")
            Button { editor.deleteSelection() } label: { Image(systemName: "trash") }
                .disabled(editor.selection == nil || editor.editing != nil)
                .help("Delete the selected note or line (Delete)")
                .accessibilityLabel("Delete")
            if editor.selectedItem?.kind == .note {
                Divider().frame(height: 18).padding(.horizontal, 6)
                ForEach(BoardItem.Colour.allCases, id: \.self) { colour in
                    Button { editor.setColour(colour) } label: {
                        Circle()
                            .fill(Color(cgColor: BoardRender.fill(colour)))
                            .overlay(Circle().stroke(.primary.opacity(
                                editor.selectedItem?.colour == colour ? 0.7 : 0.2), lineWidth: 1.5))
                            .frame(width: 16, height: 16)
                    }
                    .help("Colour: \(colour.rawValue). Only for you; the agent is not told what a colour means.")
                    .accessibilityLabel("\(colour.rawValue) note")
                }
            }
            Spacer()
            Button { zoom(1 / 1.25) } label: { Image(systemName: "minus.magnifyingglass") }
                .help("Zoom out")
                .accessibilityLabel("Zoom out")
            Button { zoom(1.25) } label: { Image(systemName: "plus.magnifyingglass") }
                .help("Zoom in")
                .accessibilityLabel("Zoom in")
            Button { editor.fit(in: size) } label: { Image(systemName: "arrow.up.left.and.arrow.down.right") }
                .help("Show the whole board")
                .accessibilityLabel("Show the whole board")
        }
        .buttonStyle(.borderless)
        .padding(.horizontal, 16).padding(.vertical, 8)
    }

    private var footer: some View {
        HStack {
            VStack(alignment: .leading, spacing: 4) {
                Text(hint)
                    .font(.callout)
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
                if !model.hasVision {
                    Label("The models running now can't look at pictures, so only the words "
                          + "on your notes will be read, not how they are laid out.",
                          systemImage: "exclamationmark.triangle")
                        .font(.callout)
                        .foregroundStyle(.orange)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            Spacer()
            Button("Cancel") { dismiss() }
                .keyboardShortcut(.cancelAction)
            Button("Done") {
                editor.commitEditing()
                done(editor.board)
            }
            .keyboardShortcut(.defaultAction)
        }
        .padding(.horizontal, 16).padding(.vertical, 12)
    }

    // MARK: behaviour

    /// What the board can and cannot say, said where it is made. Notes are sent
    /// as the words typed; the picture only shows how they are arranged.
    private var hint: String {
        if editor.editing != nil {
            return "\(editor.editText.count) of \(Board.maxNoteCharacters) characters. "
                + "Return to finish, Esc to discard."
        }
        if editor.mode == .connect {
            return editor.connectFrom == nil
                ? "Click the note the line starts at, then the note it goes to."
                : "Now click the note the line goes to. Esc to stop."
        }
        return "Double-click the board for a note. Your notes are sent as the words you typed "
            + "(\(editor.board.items.count) of \(Board.maxItems) notes); put any size in the note itself."
    }

    private func zoom(_ factor: Double) {
        editor.zoom(by: factor, about: CGPoint(x: size.width / 2, y: size.height / 2))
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
                    Text("Board · \(board.summary)").lineLimit(1)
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
