import SwiftUI

struct ContentView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.openWindow) private var openWindow
    @Environment(\.dismissWindow) private var dismissWindow
    @AppStorage("onboarded") private var onboarded = false

    /// The sidebar's visibility, kept in the model so ⌘B can reach it.
    private var columns: Binding<NavigationSplitViewVisibility> {
        Binding(get: { model.sidebarHidden ? .detailOnly : .all },
                set: { model.sidebarHidden = $0 == .detailOnly })
    }

    var body: some View {
        if !onboarded || model.showWelcome {
            OnboardingView { start in
                withAnimation(.smooth(duration: 0.6)) {
                    onboarded = true
                    model.showWelcome = false
                }
                switch start {
                case .brief(let text):
                    model.newDesign()
                    model.send(text)
                case .demo:
                    model.runDemo()
                case .skip:
                    break
                }
            }
            // Keep the title bar (and its close, minimise and zoom buttons)
            // but let the sky run underneath it.
            .toolbar(removing: .title)
            .toolbarBackgroundVisibility(.hidden, for: .windowToolbar)
            .transition(.opacity)
        } else {
            main
                .transition(.opacity)
                // The canvas. A sheet, so the conversation behind it is not
                // touched until Done; any other way out leaves it as it was.
                .sheet(item: Binding(get: { model.canvasEditing },
                                     set: { model.canvasEditing = $0 })) { editing in
                    CanvasEditorView(editing: editing) { model.finishCanvasEditing($0) }
                }
                // The board has a window of its own; the model asks for it.
                .onChange(of: model.boardRequest) { _, request in
                    if let request { openWindow(id: "board", value: request.target) }
                }
                // The part's own window follows the placement: opened when it
                // goes there, closed when it comes back.
                .onChange(of: model.designPlacement.placement) { old, new in
                    if new == .window { openWindow(id: "design") }
                    else if old == .window { dismissWindow(id: "design") }
                }
                .onAppear {
                    if model.designPlacement.placement == .window { openWindow(id: "design") }
                }
        }
    }

    private var main: some View {
        NavigationSplitView(columnVisibility: columns) {
            SidebarView()
                .navigationSplitViewColumnWidth(min: 240, ideal: 295, max: 400)
                .toolbar(removing: .sidebarToggle)
        } detail: {
            DesignSplit {
                Group {
                    if let design = model.selected {
                        ConversationView(design: design)
                    } else {
                        NewDesignView()
                    }
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .background(Color(nsColor: .textBackgroundColor))
            }
            .toolbar(removing: .title)
            .toolbar {
                DesignToolbar()
            }
            // The title bar is the chat's own colour, as in Claude Code: the
            // toolbar draws no background of its own and the chat's colour runs
            // up under it (`DesignSplit`). Not `toolbarBackground`: that paints
            // a band across the whole window, over the sidebar too.
            .toolbarBackgroundVisibility(.hidden, for: .windowToolbar)
        }

        // A design is opened from its file when it is selected (once per
        // launch), and again if the pipeline reports Athena's CAD late.
        .onChange(of: model.selection) {
            model.openSelectedIfNeeded()
            // A drawing belongs to the part it was frozen from.
            model.drawingOnPart = false
            model.partDrawingDraft = nil
        }
        .onChange(of: model.cad.backend) { model.openSelectedIfNeeded() }
        // THE ONE TOGGLE, on the split view itself rather than in either column.
        // It used to be two: one in the sidebar's toolbar while the sidebar was
        // open and one in the detail's once it was hidden, so closing the
        // sidebar removed the first and added the second, and the button
        // jumped between them. One item at the window's leading end (`.navigation`,
        // right after the window buttons) is never removed, so it stays put.
        // The system's own toggle is removed: it sits at the sidebar's edge and
        // moves with it. A view laid over the title bar would not do: the
        // toolbar takes the clicks.
        .toolbar(removing: .sidebarToggle)
        .toolbar {
            ToolbarItem(placement: .navigation) {
                SidebarToggle()
            }
            .sharedBackgroundVisibility(.hidden)
        }
    }
}

/// The chat, and the part beside it on the trailing side while the placement is
/// `side`. The part's left edge is dragged to resize it; the width is written
/// only by a drag, so a window laid out narrow for a moment (at launch, in a
/// split screen) never overwrites the width the person chose: it is only
/// drawn narrower, leaving the chat its minimum.
struct DesignSplit<Chat: View>: View {
    @Environment(AppModel.self) private var model
    @ViewBuilder var chat: Chat
    /// The width when the drag began.
    @State private var dragStart: Double?
    @State private var available: Double = 1100

    var body: some View {
        let store = model.designPlacement
        let placement = store.placement
        let shown = PlacementState.drawnWidth(store.width, window: available)
        let full = placement == .full
        let panelShown = placement == .side || full
        ZStack(alignment: .trailing) {
            // In a stack of its own: a Divider takes its direction from the
            // nearest stack, and the chat's line under the title bar would
            // otherwise stand upright through the middle of it. Its width is
            // set, not left to the row: while the part fills the window the
            // chat keeps the width it had, under the panel, so nothing in it
            // reflows as the panel grows over it or shrinks back.
            VStack(spacing: 0) { chat }
                .frame(width: max(0, PlacementState.chatWidth(placement: placement,
                                                              previous: store.state.previous,
                                                              panel: shown, window: available)))
                .frame(maxWidth: .infinity, alignment: .leading)
                // Faded out as the panel grows over it: the panel is glass,
                // which shows what is under it, and under a part filling the
                // window the chat's words would show through, blurred.
                .opacity(full ? 0 : 1)
                .allowsHitTesting(!full)
                .accessibilityHidden(full)
            if panelShown {
                // ONE panel for beside the chat and filling the window, so
                // going to full is the same panel growing to the left from
                // where it stands, its right edge fixed, rather than one view
                // swapped for another.
                HStack(spacing: 0) {
                    if !full {
                        // The gap between the chat and the floating panel is the grip.
                        SideResizeHandle()
                            .gesture(DragGesture(minimumDistance: 1, coordinateSpace: .global)
                                .onChanged { drag in
                                    let start = dragStart ?? shown
                                    dragStart = start
                                    store.setWidth(start - drag.translation.width, window: available)
                                }
                                .onEnded { _ in dragStart = nil })
                            .onTapGesture(count: 2) { store.setWidth(PlacementState.defaultWidth, window: available) }
                    }
                    DesignPane()
                        .floatingPanel()
                        .frame(width: max(0, full ? available - 2 * PlacementState.inset : shown))
                        .padding([.vertical, .trailing], PlacementState.inset)
                        .background { if full { LeaveFullButton() } }
                }
                .transition(.move(edge: .trailing).combined(with: .opacity))
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        // The title bar's lower edge, across the chat AND the part's section,
        // so the bar sits over both rather than over the chat alone.
        .overlay(alignment: .top) { Divider() }
        // The chat's own colour all the way round the floating panel, so the
        // panel floats on the chat rather than in a strip of window colour.
        .background(Color(nsColor: .textBackgroundColor).ignoresSafeArea())
        .onGeometryChange(for: Double.self, of: { $0.size.width }) { available = $0 }
    }
}

/// The panel's left edge: the gap between the chat and the floating panel,
/// which shows a resize pointer and drags the width. Nothing is drawn in it;
/// the panel's own edge is the line.
struct SideResizeHandle: View {
    var body: some View {
        Color.clear
            .frame(width: PlacementState.inset)
            .contentShape(.rect)
            .pointerStyle(.columnResize)
            .help("Drag to resize the part. Double-click for its usual width.")
            .accessibilityHidden(true)
    }
}

/// A floating panel in the macOS 26 manner, like the system's own sidebar:
/// inset from the window's edges, rounded, on Liquid Glass with its edge
/// light and its shadow.
struct FloatingPanel: ViewModifier {
    static let radius: CGFloat = 16

    func body(content: Content) -> some View {
        let shape = RoundedRectangle(cornerRadius: Self.radius, style: .continuous)
        content
            .clipShape(shape)
            // The glass is BEHIND the content, not round it: wrapped in glass,
            // text and icons turn vibrant, which is for controls, not a pane
            // of reading.
            .background {
                Color.clear.glassEffect(.regular, in: shape)
            }
            // Glass is drawn by the window server, so a cached picture of the
            // window leaves it out; the hairline keeps the panel's edge there.
            .overlay(shape.strokeBorder(.separator.opacity(0.5), lineWidth: 0.5))
    }
}

extension View {
    func floatingPanel() -> some View { modifier(FloatingPanel()) }
}

/// Esc while the part fills the window: back to where it was. An invisible
/// button, because Esc is the system's cancel key and needs no focus to reach it.
struct LeaveFullButton: View {
    @Environment(AppModel.self) private var model

    var body: some View {
        Button("Back to Chat") { withAnimation(PlacementState.animation) { _ = model.designPlacement.escape() } }
            .keyboardShortcut(.cancelAction)
            .opacity(0)
            .frame(width: 0, height: 0)
            .accessibilityHidden(true)
    }
}

/// The sidebar toggle as a bare symbol, like Codex's: no bezel, no glass.
struct SidebarToggle: View {
    @Environment(AppModel.self) private var model

    var body: some View {
        Button {
            withAnimation(.smooth) { model.sidebarHidden.toggle() }
        } label: {
            Glyph(shape: SidebarShape(side: .leading), width: 18, height: 16)
                .foregroundStyle(.secondary)
                .frame(width: 28, height: 24)
                .contentShape(.rect)
        }
        .buttonStyle(.plain)
        .help((model.sidebarHidden ? "Show Sidebar" : "Hide Sidebar") + model.shortcuts.hint(.toggleSidebar))
        .accessibilityLabel(model.sidebarHidden ? "Show Sidebar" : "Hide Sidebar")
    }
}

/// The desktop showing through, blurred: behind-window vibrancy, the classic
/// Mac sidebar material.
struct BehindWindowBlur: NSViewRepresentable {
    var material: NSVisualEffectView.Material = .sidebar

    func makeNSView(context: Context) -> NSVisualEffectView {
        let view = NSVisualEffectView()
        view.material = material
        view.blendingMode = .behindWindow
        view.state = .followsWindowActiveState
        return view
    }

    func updateNSView(_ view: NSVisualEffectView, context: Context) {
        view.material = material
    }
}

/// Title bar as Codex does it: the title, its context in secondary text, and
/// a "…" menu — flat, no glass capsules.
struct DesignToolbar: ToolbarContent {
    @Environment(AppModel.self) private var model

    var body: some ToolbarContent {
        ToolbarItem(placement: .navigation) {
            HStack(spacing: 8) {
                Text(model.selected?.name ?? model.draftProjectValue?.name ?? "New design")
                    .font(.system(size: 15, weight: .semibold))
                    .lineLimit(1)
                if let design = model.selected {
                    Text(design.subtitle)
                        .foregroundStyle(.secondary)
                        .lineLimit(1)
                    Menu {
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
                            Button("Delete Design", role: .destructive) { model.delete(design.id) }
                                .disabled(model.busySession == design.id)
                        }
                    } label: {
                        Image(systemName: "ellipsis")
                    }
                    .menuStyle(.borderlessButton)
                    .menuIndicator(.hidden)
                    .fixedSize()
                    .help("More actions")
                }
            }
            .fixedSize()
        }
        .sharedBackgroundVisibility(.hidden)

        ToolbarSpacer(.flexible)

        // Where the part is shown: beside the chat, full, its own window, hidden.
        ToolbarItem {
            DesignPaneToggle()
                // The toolbar's own trailing margin is 4 pt short of the
                // distance the control sits down from the window's top.
                .padding(.trailing, 4)
        }
        .sharedBackgroundVisibility(.hidden)
    }
}

/// The pipeline's stderr — everything it prints that is not the protocol.
struct LogView: View {
    @Environment(AppModel.self) private var model

    var body: some View {
        ScrollViewReader { proxy in
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 0) {
                    ForEach(Array(model.bridge.log.enumerated()), id: \.offset) { _, line in
                        Text(line)
                            .font(.system(size: 13.5, design: .monospaced))
                            .textSelection(.enabled)
                            .frame(maxWidth: .infinity, alignment: .leading)
                    }
                    Color.clear.frame(height: 1).id("end")
                }
                .padding(12)
            }
            .onChange(of: model.bridge.log.count) { proxy.scrollTo("end") }
        }
        .frame(minWidth: 560, minHeight: 320)
        .toolbar {
            Button("Restart Pipeline") { model.startBridge() }
        }
    }
}
