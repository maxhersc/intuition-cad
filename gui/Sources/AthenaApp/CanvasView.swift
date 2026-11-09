import AppKit
import SwiftUI

// MARK: - The canvas, on screen
//
// `CanvasSurface` is the page and its pen; `CanvasEditorView` is the sheet
// around it. Both draw through `CanvasRender`, the routine that also writes the
// PNG, so what is on screen is what the pipeline will be shown.

/// A label being typed: placed, not yet part of the drawing.
struct PendingLabel: Equatable {
    var point: CanvasPoint
    var text = ""
}

extension CanvasDocument {
    /// Take a typed label into the drawing. A blank one is dropped.
    mutating func commit(_ label: PendingLabel?) {
        guard let label else { return }
        add(CanvasElement(kind: .text, points: [label.point], text: label.text))
    }
}

extension CanvasTool {
    var symbol: String {
        switch self {
        case .pen: "pencil.tip"
        case .line: "line.diagonal"
        case .rectangle: "rectangle"
        case .ellipse: "circle"
        case .arrow: "arrow.up.right"
        case .text: "character.textbox"
        case .dimension: "ruler"
        case .eraser: "eraser"
        }
    }

    var title: String {
        switch self {
        case .pen: "Pen"
        case .line: "Line"
        case .rectangle: "Rectangle"
        case .ellipse: "Ellipse"
        case .arrow: "Arrow"
        case .text: "Text"
        case .dimension: "Dimension"
        case .eraser: "Eraser"
        }
    }

    /// The element a drag with this tool draws; nil for the two that do not.
    var shape: CanvasElement.Kind? {
        switch self {
        case .pen: .pen
        case .line: .line
        case .rectangle: .rectangle
        case .ellipse: .ellipse
        case .arrow: .arrow
        case .dimension: .dimension
        case .text, .eraser: nil
        }
    }
}

/// The page, and everything that happens on it with a pointer.
struct CanvasSurface: View {
    @Binding var document: CanvasDocument
    var tool: CanvasTool
    @Binding var pending: PendingLabel?
    /// A stroke in progress. It joins the drawing only when the pointer lifts,
    /// so one stroke is one undo step.
    @State private var draft: CanvasElement?
    @State private var eraserPath: [CGPoint] = []
    @FocusState private var labelFocused: Bool

    var body: some View {
        GeometryReader { proxy in
            let fit = max(min(proxy.size.width / document.width,
                              proxy.size.height / document.height), 0.01)
            let size = CGSize(width: document.width * fit, height: document.height * fit)
            ZStack(alignment: .topLeading) {
                Canvas { context, _ in
                    context.withCGContext { cg in
                        cg.scaleBy(x: fit, y: fit)
                        render(into: cg)
                    }
                }
                .frame(width: size.width, height: size.height)
                .shadow(color: .black.opacity(0.12), radius: 6, y: 2)
                .gesture(drag(fit: fit))
                .accessibilityLabel("Drawing page")
                .accessibilityHint("Draw with the pointer. Choose a tool above.")

                if let label = pending {
                    TextField("Label", text: Binding(get: { pending?.text ?? "" },
                                                     set: { pending?.text = $0 }))
                        .textFieldStyle(.plain)
                        .font(.system(size: CanvasStyle.textSize * fit, weight: .medium))
                        .foregroundStyle(Color(cgColor: CanvasRender.colour(for: document.mode)))
                        .frame(width: 260, alignment: .leading)
                        .offset(x: label.point.x * fit, y: label.point.y * fit)
                        .focused($labelFocused)
                        .onSubmit {
                            document.commit(pending)
                            pending = nil
                        }
                        .onAppear { labelFocused = true }
                }
            }
            .frame(width: size.width, height: size.height)
            .position(x: proxy.size.width / 2, y: proxy.size.height / 2)
        }
    }

    /// The page, then what the eraser is about to take (faint), then the stroke
    /// being drawn.
    private func render(into cg: CGContext) {
        let ink = CanvasRender.colour(for: document.mode)
        if eraserPath.isEmpty {
            CanvasRender.draw(document, in: cg)
        } else {
            var kept = document
            kept.erase(along: eraserPath)
            let keptIDs = Set(kept.elements.map(\.id))
            CanvasRender.draw(kept, in: cg)
            let faint = ink.copy(alpha: 0.25) ?? ink
            for element in document.elements where !keptIDs.contains(element.id) {
                CanvasRender.draw(element, colour: faint, in: cg)
            }
        }
        if let draft { CanvasRender.draw(draft, colour: ink, in: cg) }
    }

    private func point(_ location: CGPoint, fit: Double) -> CanvasPoint {
        CanvasPoint(min(max(location.x / fit, 0), document.width),
                    min(max(location.y / fit, 0), document.height))
    }

    private func drag(fit: Double) -> some Gesture {
        DragGesture(minimumDistance: 0)
            .onChanged { value in
                let here = point(value.location, fit: fit)
                if let kind = tool.shape {
                    if kind == .pen {
                        if var stroke = draft, let last = stroke.points.last {
                            if CanvasElement.gap(last.cg, here.cg) >= 1.5 {
                                stroke.points.append(here)
                                draft = stroke
                            }
                        } else {
                            draft = CanvasElement(kind: .pen, points: [here])
                        }
                    } else {
                        draft = CanvasElement(kind: kind,
                                              points: [point(value.startLocation, fit: fit), here])
                    }
                } else if tool == .eraser {
                    eraserPath.append(here.cg)
                }
            }
            .onEnded { value in
                if tool.shape != nil {
                    if let draft { document.add(draft) }
                    draft = nil
                } else if tool == .eraser {
                    document.erase(along: eraserPath)
                    eraserPath = []
                } else {
                    document.commit(pending)
                    pending = PendingLabel(point: point(value.location, fit: fit))
                }
            }
    }
}

/// The sheet: tools above, the page, and Cancel / Done below. It works on a
/// copy of the drawings and hands them back only from Done.
struct CanvasEditorView: View {
    @Environment(\.dismiss) private var dismiss
    @Environment(AppModel.self) private var model
    @State private var documents: [CanvasDocument]
    @State private var active: CanvasDocument.ID
    @State private var tool: CanvasTool = .pen
    @State private var pending: PendingLabel?
    let done: ([CanvasDocument]) -> Void

    init(editing: CanvasEditing, done: @escaping ([CanvasDocument]) -> Void) {
        _documents = State(initialValue: editing.documents)
        _active = State(initialValue: editing.active)
        self.done = done
    }

    private var index: Int? { documents.firstIndex { $0.id == active } }

    var body: some View {
        VStack(spacing: 0) {
            header
            Divider()
            toolbar
            Divider()
            Group {
                if let index {
                    CanvasSurface(
                        document: Binding(get: { documents[index] }, set: { documents[index] = $0 }),
                        tool: tool, pending: $pending)
                        .id(active)
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .padding(20)
            .background(.fill.quaternary)
            Divider()
            footer
        }
        .frame(minWidth: 880, minHeight: 700)
        .onChange(of: tool) { commitLabel() }
    }

    // MARK: pieces

    private var header: some View {
        HStack(spacing: 8) {
            ForEach(Array(documents.enumerated()), id: \.element.id) { n, document in
                Button {
                    commitLabel()
                    active = document.id
                } label: {
                    Text(name(of: document, at: n))
                        .padding(.horizontal, 10).padding(.vertical, 4)
                        .background(document.id == active ? Color.accentColor.opacity(0.18) : .clear,
                                    in: .capsule)
                }
                .buttonStyle(.plain)
                .accessibilityAddTraits(document.id == active ? .isSelected : [])
            }
            if documents.last?.mode == .sketch {
                Button {
                    commitLabel()
                    let view = CanvasDocument(mode: .sketch)
                    documents.append(view)
                    active = view.id
                } label: {
                    Label("Add view", systemImage: "plus")
                }
                .help("Draw another view (top, side, front…) on the same sheet")
            }
            Spacer()
            if let index {
                TextField("Name this view", text: Binding(get: { documents[index].title },
                                                          set: { documents[index].title = $0 }))
                    .textFieldStyle(.roundedBorder)
                    .frame(width: 170)
                if documents.count > 1 {
                    Button {
                        pending = nil
                        documents.remove(at: index)
                        active = documents[min(index, documents.count - 1)].id
                    } label: {
                        Image(systemName: "trash")
                    }
                    .help("Remove this view")
                    .accessibilityLabel("Remove this view")
                }
            }
        }
        .padding(.horizontal, 16).padding(.vertical, 10)
    }

    private var toolbar: some View {
        HStack(spacing: 6) {
            // The mark-up sheet marks a render; dimensions are the board's.
            ForEach(CanvasTool.allCases.filter { $0 != .dimension }) { candidate in
                Button { tool = candidate } label: {
                    Image(systemName: candidate.symbol)
                        .frame(width: 30, height: 26)
                        .background(tool == candidate ? Color.accentColor.opacity(0.2) : .clear,
                                    in: .rect(cornerRadius: 6))
                }
                .buttonStyle(.plain)
                .help(candidate.title)
                .accessibilityLabel(candidate.title)
                .accessibilityAddTraits(tool == candidate ? .isSelected : [])
            }
            Divider().frame(height: 18).padding(.horizontal, 6)
            Button { change { $0.undo() } } label: { Image(systemName: "arrow.uturn.backward") }
                .keyboardShortcut("z", modifiers: .command)
                .disabled(!(index.map { documents[$0].canUndo } ?? false))
                .help("Undo (⌘Z)")
                .accessibilityLabel("Undo")
            Button { change { $0.redo() } } label: { Image(systemName: "arrow.uturn.forward") }
                .keyboardShortcut("z", modifiers: [.command, .shift])
                .disabled(!(index.map { documents[$0].canRedo } ?? false))
                .help("Redo (⇧⌘Z)")
                .accessibilityLabel("Redo")
            Button("Clear") { change { $0.clear() } }
                .disabled(index.map { documents[$0].isBlank } ?? true)
                .help("Clear this view. Undo brings it back.")
            Spacer()
        }
        .buttonStyle(.borderless)
        .padding(.horizontal, 16).padding(.vertical, 8)
    }

    private var footer: some View {
        HStack {
            if model.hasVision {
                Text(hint)
                    .font(.callout)
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            } else {
                // Said here, where the drawing is made, not only after it has
                // been sent and ignored.
                Label("The models running now can't look at pictures, so this drawing "
                      + "will not be read.",
                      systemImage: "exclamationmark.triangle")
                    .font(.callout)
                    .foregroundStyle(.orange)
                    .fixedSize(horizontal: false, vertical: true)
            }
            Spacer()
            Button("Cancel") { dismiss() }
                .keyboardShortcut(.cancelAction)
            Button("Done") {
                commitLabel()
                done(documents)
            }
            .keyboardShortcut(.defaultAction)
        }
        .padding(.horizontal, 16).padding(.vertical, 12)
    }

    // MARK: behaviour

    /// What the drawing can and cannot say, said where it is made. A drawing
    /// carries shape, not size, and the part is built from the words.
    private var hint: String {
        index.map { documents[$0].mode } == .annotate
            ? "Draw where the change goes — circle it, point at it — then say what it is in your message."
            : "A drawing shows shape, not size. Put the dimensions that matter in your message too."
    }

    private func name(of document: CanvasDocument, at n: Int) -> String {
        let title = document.title.trimmingCharacters(in: .whitespacesAndNewlines)
        if !title.isEmpty { return title }
        return document.mode == .annotate ? "Marked render" : "View \(n + 1)"
    }

    private func commitLabel() {
        guard let index else { pending = nil; return }
        documents[index].commit(pending)
        pending = nil
    }

    private func change(_ edit: (inout CanvasDocument) -> Bool) {
        commitLabel()
        guard let index else { return }
        _ = edit(&documents[index])
    }
}

/// A drawing in the composer, as a small picture of itself. The pointer resting
/// on it opens a preview of the page, as the `@` list's does; a right click
/// opens a small box to name it.
struct CanvasChip: View {
    let document: CanvasDocument
    let open: () -> Void
    var rename: (String) -> Void = { _ in }
    let remove: () -> Void

    @State private var previewing = false
    @State private var naming = false
    @State private var draft = ""
    @State private var waiting: Task<Void, Never>?
    @FocusState private var nameFocused: Bool

    var body: some View {
        HStack(spacing: 8) {
            Button(action: open) {
                HStack(spacing: 8) {
                    if let data = CanvasRender.png(document, maxEdge: 96),
                       let image = NSImage(data: data) {
                        Image(nsImage: image)
                            .resizable()
                            .scaledToFill()
                            .frame(width: 28, height: 28)
                            .clipShape(.rect(cornerRadius: 6))
                    }
                    Text(label).lineLimit(1)
                }
            }
            .buttonStyle(.plain)
            Button(action: remove) {
                Image(systemName: "xmark.circle.fill").foregroundStyle(.tertiary)
            }
            .buttonStyle(.plain)
            .help("Remove this drawing")
            .accessibilityLabel("Remove drawing")
        }
        .font(.system(size: 14.5))
        .padding(.vertical, 4)
        .padding(.horizontal, 6)
        .background(.fill.tertiary, in: .rect(cornerRadius: 8))
        .overlay { RightClickArea { startNaming() } }
        .onHover { over in
            waiting?.cancel()
            if over && !naming {
                // Not at once: a pointer passing over it is not asking.
                waiting = Task {
                    try? await Task.sleep(for: .milliseconds(350))
                    if !Task.isCancelled { previewing = true }
                }
            } else {
                previewing = false
            }
        }
        .popover(isPresented: $previewing, arrowEdge: .top) {
            MentionPreview(mention: Mention.marked(1), context: MentionContext(drawings: [document]), caption: label)
                .padding(10)
        }
        .popover(isPresented: $naming, arrowEdge: .top) {
            TextField("Name this drawing", text: $draft)
                .textFieldStyle(.roundedBorder)
                .focused($nameFocused)
                .frame(width: 200)
                .padding(10)
                .onSubmit { commitName() }
                .onAppear { nameFocused = true }
        }
        .accessibilityAction(named: "Rename") { startNaming() }
    }

    private func startNaming() {
        waiting?.cancel()
        previewing = false
        draft = document.title.trimmingCharacters(in: .whitespacesAndNewlines)
        naming = true
    }

    private func commitName() {
        rename(draft)
        naming = false
    }

    private var label: String {
        let title = document.title.trimmingCharacters(in: .whitespacesAndNewlines)
        if !title.isEmpty { return title }
        return document.mode == .annotate ? "Marked render" : "Sketch"
    }
}

/// Catches a right click (or a control-click) on what it covers and lets every
/// other click and movement through to what is under it.
struct RightClickArea: NSViewRepresentable {
    let action: () -> Void

    final class Catcher: NSView {
        var action: () -> Void = {}

        private var asking: Bool {
            guard let event = NSApp.currentEvent else { return false }
            return event.type == .rightMouseDown
                || (event.type == .leftMouseDown && event.modifierFlags.contains(.control))
        }

        override func hitTest(_ point: NSPoint) -> NSView? { asking ? super.hitTest(point) : nil }
        override func rightMouseDown(with event: NSEvent) { action() }
        override func mouseDown(with event: NSEvent) {
            if event.modifierFlags.contains(.control) { action() } else { super.mouseDown(with: event) }
        }
    }

    func makeNSView(context: Context) -> Catcher {
        let view = Catcher()
        view.action = action
        return view
    }

    func updateNSView(_ view: Catcher, context: Context) { view.action = action }
}
