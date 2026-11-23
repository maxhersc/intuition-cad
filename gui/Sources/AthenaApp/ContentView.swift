import SwiftUI

/// The app's grounds. The chat is near-black in the dark appearance (the
/// system's own text background is a lighter dark grey); `raised` is the faint lift
/// the message box and code blocks sit on, so they read against it.
enum Ground {
    /// The colour the chat is drawn on in an appearance: the person's own when
    /// they chose one, else the app's (white in the light, #121213 in the dark).
    private static func chatColor(dark: Bool) -> NSColor {
        if let own = AppearanceStore.shared.nsColor(.background) { return own }
        return dark ? NSColor(srgbRed: 18 / 255, green: 18 / 255, blue: 19 / 255, alpha: 1)
                    : NSColor(srgbRed: 1, green: 1, blue: 1, alpha: 1)
    }

    /// Resolved when drawn, but the store's colours are read here, while a
    /// view's body is being built, so the view redraws when one changes.
    private static func dynamic(window: NSColor?, _ make: @escaping (Bool) -> NSColor) -> Color {
        Color(nsColor: NSColor(name: nil) { appearance in
            make(appearance.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua)
        })
    }

    /// The window's own colour, as Linear's: what the sidebar and the title bar
    /// are drawn on: Linear's own outer black, #09090A, sampled from its window.
    /// With a chosen background, that colour moved a little towards black (or
    /// towards white when it is itself dark), so the panel still stands out.
    static var window: Color {
        let own = AppearanceStore.shared.nsColor(.background)
        return dynamic(window: own) { dark in
            if let own {
                let black = NSColor.black
                return AppearanceStore.isDark(own)
                    ? AppearanceStore.mix(own, toward: black, 0.35)
                    : AppearanceStore.mix(own, toward: black, 0.045)
            }
            return dark ? NSColor(srgbRed: 9 / 255, green: 9 / 255, blue: 10 / 255, alpha: 1)
                        : NSColor(srgbRed: 0.949, green: 0.953, blue: 0.961, alpha: 1)
        }
    }
    /// The panel set into the window (the chat, the pages): Linear's inner
    /// window, #121213 (white in the light).
    static var chat: Color {
        let own = AppearanceStore.shared.nsColor(.background)
        return dynamic(window: own) { chatColor(dark: $0) }
    }
    /// What a card floating over the window is filled with (the git card): a
    /// solid grey a step off the chat, never the system's see-through material.
    static var card: Color {
        let own = AppearanceStore.shared.nsColor(.background)
        return dynamic(window: own) { dark in
            if let own {
                return AppearanceStore.isDark(own)
                    ? AppearanceStore.mix(own, toward: .white, 0.08)
                    : AppearanceStore.mix(own, toward: .black, 0.045)
            }
            return dark ? NSColor(srgbRed: 28 / 255, green: 28 / 255, blue: 30 / 255, alpha: 1)
                        : NSColor(srgbRed: 0.953, green: 0.953, blue: 0.957, alpha: 1)
        }
    }
    static var raised: Color {
        let own = AppearanceStore.shared.nsColor(.background)
        return dynamic(window: own) { dark in
            if let own {
                return AppearanceStore.isDark(own)
                    ? AppearanceStore.mix(own, toward: .white, 0.06)
                    : own
            }
            return dark ? NSColor(srgbRed: 27 / 255, green: 27 / 255, blue: 29 / 255, alpha: 1)
                        : NSColor(srgbRed: 1, green: 1, blue: 1, alpha: 1)
        }
    }
    /// The lines under the title bar and between the chat and the part: a
    /// hairline the system's separator makes too faint to see on this ground.
    static var line: Color {
        let own = AppearanceStore.shared.nsColor(.background)
        return dynamic(window: own) { dark in
            if let own { return AppearanceStore.isDark(own) ? NSColor(white: 1, alpha: 0.09) : NSColor(white: 0, alpha: 0.09) }
            return dark ? NSColor(srgbRed: 33 / 255, green: 34 / 255, blue: 36 / 255, alpha: 1) : NSColor(white: 0, alpha: 0.09)
        }
    }
    /// What the person's own messages sit on.
    static var bubble: AnyShapeStyle {
        if let own = AppearanceStore.shared.color(.bubble) { return AnyShapeStyle(own) }
        return AnyShapeStyle(.fill.tertiary)
    }
}

struct ContentView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.openWindow) private var openWindow
    @Environment(\.dismissWindow) private var dismissWindow
    @Environment(\.controlActiveState) private var active
    /// The design this window shows. Each window keeps its own (a design can
    /// be opened in a window of its own); `model.selection` follows whichever
    /// window is in front.
    @State private var shownID: Design.ID?
    @AppStorage("onboarded") private var onboarded = false
    @AppStorage(PanelStyle.key) private var layeredPanel = false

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
        Group {
            if model.showSettings {
                SettingsView(back: { model.showSettings = false })
            } else {
                split
            }
        }
        // The git card hangs under the title bar's git button, on a solid card.
        .overlay(alignment: .topTrailing) { GitCardOverlay() }
    }

    private var split: some View {
        NavigationSplitView(columnVisibility: columns) {
            SidebarView()
                .navigationSplitViewColumnWidth(min: 240, ideal: 295, max: 400)
                .toolbar(removing: .sidebarToggle)
        } detail: {
            Group {
                if model.showProject {
                    ProjectView()
                        .frame(maxWidth: .infinity, maxHeight: .infinity)
                        .toolbar(removing: .title)
                        .toolbar { KeepTitleBarHeight() }
                        .toolbarBackgroundVisibility(.hidden, for: .windowToolbar)
                } else {
                    designDetail
                }
            }
            .modifier(InsetPanel())
            // With the sidebar away the panel's left edge gets the margin its
            // right edge has, so the window's colour frames it evenly.
            .padding(.leading, model.sidebarHidden && !layeredPanel ? InsetPanel.margin : 0)
        }
        // The window's own colour behind the sidebar and the title bar; the
        // chat or the library is a panel set into it (`InsetPanel`).
        .containerBackground(Ground.window, for: .window)
        // A design is opened from its file when it is selected (once per
        // launch), and again if the pipeline reports Intuition CAD's CAD late.
        .onAppear { shownID = model.selection }
        .onChange(of: model.selection) { _, new in
            if model.keyPopOut == nil { shownID = new }
        }
        // Coming to the front, this window's design is the selected one again.
        .onChange(of: active) { _, now in
            if now == .key, model.selection != shownID { model.selection = shownID }
        }
        .onChange(of: model.selection) {
            model.openSelectedIfNeeded()
            // A drawing belongs to the part it was frozen from.
            model.drawingOnPart = false
            model.partShownPage = nil
            model.partStroke = []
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
        // A toolbar item at `.navigation` lands at the sidebar's edge, a long
        // way from the window buttons. A titlebar accessory on the leading
        // side is placed right after them, wherever the sidebar's edge is.
        .background(TitlebarToggle())
    }

    private var designDetail: some View {
        DesignSplit {
            Group {
                if let design = model.design(shownID) {
                    ConversationView(design: design)
                } else {
                    NewDesignView()
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .background(Ground.chat)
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
            // Its width is set, not left to the row: while the part fills the window the
            // chat keeps the width it had, under the panel, so nothing in it
            // reflows as the panel grows over it or shrinks back.
            // A MAXIMUM, never a fixed width: a fixed one is also the view's
            // least width, and `available` starts at 1100, so the detail
            // could not be narrower than that and a window or a sidebar
            // wider than it left no room: the sidebar was handed the surplus
            // (810 pt, with its largest 400) and the whole split overflowed
            // the window, clipped on both sides.
            VStack(spacing: 0) { chat }
                .frame(maxWidth: max(0, PlacementState.chatWidth(placement: placement,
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
                // A hairline between the part and the chat, nothing more: the
                // panel is the chat's own ground, full height, with no card.
                HStack(spacing: 0) {
                    if !full {
                        Rectangle().fill(Ground.line).frame(width: 1)
                    }
                    DesignPane()
                        .frame(width: max(0, full ? available : shown))
                        .background(Ground.chat.ignoresSafeArea())
                        .background { if full { LeaveFullButton() } }
                }
                // The line is the grip: a few points either side of it drag
                // the width, and a double-click puts it back.
                .overlay(alignment: .leading) {
                    if !full {
                        SideResizeHandle()
                            .gesture(DragGesture(minimumDistance: 1, coordinateSpace: .global)
                                .onChanged { drag in
                                    let start = dragStart ?? shown
                                    dragStart = start
                                    store.setWidth(start - drag.translation.width, window: available)
                                }
                                .onEnded { _ in dragStart = nil })
                            .onTapGesture(count: 2) { store.setWidth(PlacementState.defaultWidth, window: available) }
                            .offset(x: -SideResizeHandle.width / 2)
                    }
                }
                .transition(.move(edge: .trailing).combined(with: .opacity))
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        // The chat's own colour all the way round the floating panel, so the
        // panel floats on the chat rather than in a strip of window colour.
        .background(Ground.chat.ignoresSafeArea())
        .onGeometryChange(for: Double.self, of: { $0.size.width }) { available = $0 }
    }
}

/// A strip over the line between the chat and the part, which shows a
/// resize pointer and drags the width. Nothing is drawn in it; the line is.
struct SideResizeHandle: View {
    static let width: CGFloat = 10

    var body: some View {
        Color.clear
            .frame(width: Self.width)
            .contentShape(.rect)
            .pointerStyle(.columnResize)
            .help("Drag to resize the part. Double-click for its usual width.")
            .accessibilityHidden(true)
    }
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
            PanelGlyph(side: .leading)
                .foregroundStyle(.secondary)
                .frame(width: 32, height: 28)
                .contentShape(.rect)
        }
        // Not in Settings, which has no sidebar to hide.
        .opacity(model.showSettings ? 0 : 1)
        .allowsHitTesting(!model.showSettings)
        .buttonStyle(.plain)
        .help((model.sidebarHidden ? "Show Sidebar" : "Hide Sidebar") + model.shortcuts.hint(.toggleSidebar))
        .accessibilityLabel(model.sidebarHidden ? "Show Sidebar" : "Hide Sidebar")
    }
}

/// Puts the sidebar toggle in the window's title bar just right of the close,
/// minimise and zoom buttons, as a leading titlebar accessory. Installed once
/// per window.
struct TitlebarToggle: NSViewRepresentable {
    @Environment(AppModel.self) private var model

    static let identifier = NSUserInterfaceItemIdentifier("athena.sidebarToggle")

    func makeNSView(context: Context) -> NSView { NSView() }

    func updateNSView(_ view: NSView, context: Context) {
        let model = model
        DispatchQueue.main.async {
            guard let window = view.window,
                  !window.titlebarAccessoryViewControllers.contains(where: { $0.view.identifier == Self.identifier })
            else { return }
            let host = NSHostingController(rootView: SidebarToggle().environment(model))
            host.view.identifier = Self.identifier
            host.view.frame = NSRect(x: 0, y: 0, width: 34, height: 28)
            let accessory = NSTitlebarAccessoryViewController()
            accessory.view = host.view
            accessory.layoutAttribute = .leading
            window.addTitlebarAccessoryViewController(accessory)
            TitleBarZones.install(on: window, toggle: host.view)
        }
    }
}

/// Where a double click on the title bar fills the screen (or does whatever the
/// system's "Double-click a window's title bar to" setting says). The system
/// only does it on bare title-bar background, and with a toolbar full of items
/// that is a few unmarked slivers, so it is stated outright: two stretches,
/// the first from the sidebar button to the design's name, the second from the
/// name's folder icon to the Export button. Nothing else in the bar (the
/// name, a button, the part's toggle) takes it.
enum TitleBarZones {
    enum Part { case title, actions }

    private final class Weak { weak var view: NSView?; let part: Part
        init(_ view: NSView, _ part: Part) { self.view = view; self.part = part } }
    private static var reporters: [Weak] = []
    private static var monitors: [ObjectIdentifier: Any] = [:]

    static func register(_ view: NSView, as part: Part) {
        reporters.removeAll { $0.view == nil || $0.view === view }
        reporters.append(Weak(view, part))
    }

    /// The two stretches, in window coordinates (x only); nil until the bar's
    /// pieces have all been laid out in this window.
    static func zones(in window: NSWindow, toggle: NSView) -> [ClosedRange<CGFloat>]? {
        func span(_ part: Part) -> ClosedRange<CGFloat>? {
            guard let view = reporters.first(where: { $0.part == part && $0.view?.window === window })?.view,
                  view.bounds.width > 0 else { return nil }
            let r = view.convert(view.bounds, to: nil)
            return r.minX...r.maxX
        }
        guard let title = span(.title), let actions = span(.actions), toggle.window === window else { return nil }
        let toggleRight = toggle.convert(toggle.bounds, to: nil).maxX
        var zones: [ClosedRange<CGFloat>] = []
        if toggleRight < title.lowerBound { zones.append(toggleRight...title.lowerBound) }
        if title.upperBound < actions.lowerBound { zones.append(title.upperBound...actions.lowerBound) }
        return zones
    }

    /// Whether a double click at this point of the window is in a zone.
    static func contains(_ point: NSPoint, in window: NSWindow, toggle: NSView) -> Bool {
        let barHeight = window.frame.height - window.contentLayoutRect.maxY
        guard barHeight > 0, point.y >= window.frame.height - barHeight,
              let zones = zones(in: window, toggle: toggle) else { return false }
        return zones.contains { $0.contains(point.x) }
    }

    static func install(on window: NSWindow, toggle: NSView) {
        let id = ObjectIdentifier(window)
        guard monitors[id] == nil else { return }
        monitors[id] = NSEvent.addLocalMonitorForEvents(matching: .leftMouseDown) { [weak window, weak toggle] event in
            guard event.clickCount == 2, let window, event.window === window, let toggle,
                  !window.styleMask.contains(.fullScreen),
                  contains(event.locationInWindow, in: window, toggle: toggle) else { return event }
            switch UserDefaults.standard.string(forKey: "AppleActionOnDoubleClick") {
            case "None": break
            case "Minimize": window.performMiniaturize(nil)
            default: window.performZoom(nil)
            }
            return nil
        }
        NotificationCenter.default.addObserver(forName: NSWindow.willCloseNotification, object: window,
                                               queue: .main) { _ in
            MainActor.assumeIsolated {
                if let monitor = monitors.removeValue(forKey: id) { NSEvent.removeMonitor(monitor) }
            }
        }
    }
}

/// Tells `TitleBarZones` where a piece of the title bar is.
struct TitleBarMarker: NSViewRepresentable {
    let part: TitleBarZones.Part
    func makeNSView(context: Context) -> NSView {
        let view = NSView()
        TitleBarZones.register(view, as: part)
        return view
    }
    func updateNSView(_ view: NSView, context: Context) { TitleBarZones.register(view, as: part) }
}

/// The desktop showing through, blurred: behind-window vibrancy, the classic
/// Mac sidebar material.
struct BehindWindowBlur: NSViewRepresentable {
    var material: NSVisualEffectView.Material = .sidebar
    /// Behind the window (the sidebar: the desktop shows through), or within
    /// it (the title bar: the messages under it show through).
    var blending: NSVisualEffectView.BlendingMode = .behindWindow
    /// Whether it stays frosted while its window is in the background.
    var state: NSVisualEffectView.State = .followsWindowActiveState

    func makeNSView(context: Context) -> NSVisualEffectView {
        let view = NSVisualEffectView()
        view.material = material
        view.blendingMode = blending
        view.state = state
        return view
    }

    func updateNSView(_ view: NSVisualEffectView, context: Context) {
        view.material = material
        view.blendingMode = blending
        view.state = state
    }
}

/// The title bar's veil: a blur of what is under it (a message scrolled up
/// under the bar), tinted with the chat's own colour so the bar stays that
/// colour and a little transparent. It fills the bar across the chat and the
/// part's section. Shown only while messages have scrolled up under the bar;
/// with nothing under it the bar is the chat's colour exactly.
struct TitleBarGlass: View {
    let shown: Bool

    /// How much of the chat's colour is laid over the blur: the rest lets the
    /// blurred messages under it show through.
    static let opacity = 0.75
    /// The darkest of the system's materials, so the blur under the tint does
    /// not lighten the bar (measured: about 2 of 255 lighter than the chat).
    static let material = NSVisualEffectView.Material.hudWindow

    /// Something is under the bar: the content has moved up past the top of
    /// the scroll view's own inset, which is the bar's height.
    nonisolated static func isUnder(offset: CGFloat, inset: CGFloat) -> Bool {
        offset + inset > 0.5
    }

    var body: some View {
        // The split starts at the bar's lower edge and the window's content at
        // its top, so how far down the split starts is the bar's height. Not
        // the safe area: a reader that ignores it is told no inset at all.
        GeometryReader { proxy in
            let bar = max(0, proxy.frame(in: .global).minY)
            ZStack {
                BehindWindowBlur(material: TitleBarGlass.material, blending: .withinWindow)
                Ground.chat.opacity(TitleBarGlass.opacity)
            }
            .frame(width: proxy.size.width, height: bar)
            .offset(y: -bar)
        }
        .opacity(shown ? 1 : 0)
        .animation(.easeOut(duration: 0.15), value: shown)
        .allowsHitTesting(false)
        .accessibilityHidden(true)
    }
}

/// A page with no title-bar items of its own (Git, Settings) still has to
/// have a bar as tall as the design's. The bar's height follows its tallest
/// item, and the design's name, folder and icons are 28 pt tall; without one
/// the bar is shorter, and the window's buttons and the sidebar toggle, which
/// are centred in it, jump up when the page opens. This is that height and
/// nothing else: an empty, hidden item.
struct KeepTitleBarHeight: ToolbarContent {
    var body: some ToolbarContent {
        ToolbarItem(placement: .navigation) {
            Color.clear
                .frame(width: 1, height: 28)
                .accessibilityHidden(true)
        }
        .sharedBackgroundVisibility(.hidden)
    }
}

/// The title bar as Codex draws it: the design's name in the window's own
/// ground, its folder (just the icon, a button that opens it) beside it, and the actions as outlined
/// capsules at the trailing end ("Open" the folder, "Export" the part), then
/// the part's toggle. A hairline runs under it (`DesignSplit`); once messages
/// scroll up under the bar it takes the sidebar's glass (`TitleBarGlass`).
struct DesignToolbar: ToolbarContent {
    @Environment(AppModel.self) private var model
    @AppStorage(PanelStyle.key) private var layeredPanel = false

    var body: some ToolbarContent {
        ToolbarItem(placement: .navigation) {
            HStack(spacing: 12) {
                Text(model.selected?.name ?? "New design")
                    .font(.system(size: 14, weight: .medium))
                    .foregroundStyle(.primary)
                    .lineLimit(1)
                    .accessibilityAddTraits(.isHeader)
                if let project = model.selected.flatMap({ model.project(of: $0) }) ?? model.draftProjectValue {
                    // The folder icon is a button: it opens the folder.
                    Button { model.openDesignFolder() } label: {
                        FolderGlyph(open: false)
                            .foregroundStyle(.secondary)
                            .frame(width: 28, height: 24)
                            .contentShape(.rect)
                    }
                    .buttonStyle(.plain)
                    .help("Show \(project.name) in Finder")
                    .accessibilityLabel("Show \(project.name) in Finder")
                }
            }
            .fixedSize()
            // With the panel's top corner rounded (`PanelStyle`) the name and
            // the folder start where the curve has come in, not at its edge.
            // Always, never only while the sidebar is open: a toolbar item is
            // the window's, not the panel's, so a change of its inset is not
            // part of the sidebar's slide and the title jumped by it.
            .padding(.leading, layeredPanel ? PanelStyle.titleInset : 0)
            .background(TitleBarMarker(part: .title))
        }
        .sharedBackgroundVisibility(.hidden)

        ToolbarSpacer(.flexible)

        ToolbarItem {
            // The three icons (download, commit, the part's toggle) are ONE
            // item: each is its glyph with 7 pt either side
            // (`BarIconStyle.inset`) and 4 pt between them, so the glyphs are
            // 18 pt apart, the same 18 pt the toggle's glyph is from the top
            // of the window and from its right edge (measured on the built
            // app). Separate toolbar items were spaced by the system instead.
            HStack(spacing: 4) {
                Menu {
                    ForEach(ExportFormat.allCases) { format in
                        Button(format.title) { model.exportPart(as: format) }
                    }
                } label: {
                    Image(systemName: "arrow.down.to.line").font(.system(size: 14, weight: .regular))
                }
                .menuStyle(.button)
                .menuIndicator(.hidden)
                .buttonStyle(BarIconStyle())
                .fixedSize()
                .disabled(!model.canExport)
                .help("Export the part as STEP, STL or 3MF")
                .accessibilityLabel("Export")
                CommitToolbarButton()
                // Where the part is shown: beside the chat, full, its own window, hidden.
                DesignPaneToggle()
            }
            .background(TitleBarMarker(part: .actions))
            // The last symbol sits as far from the window's right edge as it
            // does from its top: 18 pt, measured on the built app (it was 9
            // pt from the edge with a padding of -6).
            .padding(.trailing, 3)
        }
        .sharedBackgroundVisibility(.hidden)
    }
}

/// A title-bar action as a bare icon, no words: no outline and no fill until
/// the pointer is over it, then a soft rounded square. The name is in its
/// tooltip and its accessibility label.
struct BarIconStyle: ButtonStyle {
    /// Space either side of the glyph, inside the button: two of them, 14 pt,
    /// are the distance between neighbouring glyphs in the title bar.
    static let inset: CGFloat = 7

    @Environment(\.isEnabled) private var enabled
    @State private var hovering = false

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .foregroundStyle(hovering || configuration.isPressed ? Color.primary : Color.secondary)
            .padding(.horizontal, Self.inset)
            .frame(height: 28)
            .background(
                RoundedRectangle(cornerRadius: 7, style: .continuous)
                    .fill(Color.primary.opacity(configuration.isPressed ? 0.1 : hovering ? 0.06 : 0))
            )
            .opacity(enabled ? 1 : 0.4)
            .contentShape(RoundedRectangle(cornerRadius: 7, style: .continuous))
            .onHover { hovering = $0 }
    }
}

/// A toolbar action as Codex draws "Open" and "Commit": text on an outlined
/// capsule, no fill until it is pressed.
struct BarCapsuleStyle: ButtonStyle {
    @Environment(\.isEnabled) private var enabled

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.system(size: 13, weight: .medium))
            .foregroundStyle(.primary)
            .padding(.horizontal, 13)
            .padding(.vertical, 5)
            .background(Capsule().fill(Color.primary.opacity(configuration.isPressed ? 0.1 : 0.04)))
            .overlay(Capsule().strokeBorder(Ground.line, lineWidth: 1))
            .opacity(enabled ? 1 : 0.4)
            .contentShape(Capsule())
    }
}

/// Linear's window within the window: the detail column is a panel with a
/// hairline edge and a 10 pt corner, set in from the window's right and lower
/// edges, on the window's own colour. The sidebar and the title bar are that
/// colour and have no panel of their own.
///
/// With Settings > Appearance > Window > "Sidebar under the window" on
/// (`PanelStyle`), the window in the window goes: the panel runs to the
/// window's right, top and bottom edges and only its left corners are round,
/// with a soft shadow on the sidebar, so the sidebar reads as a layer below the
/// window. With the sidebar closed the panel is the whole window. The sidebar
/// keeps its colour.
struct InsetPanel: ViewModifier {
    static let corner: CGFloat = 10
    static let margin: CGFloat = 8

    /// Whether a sidebar is beside the panel; nil asks the app (Settings
    /// always has its own list, so it says true).
    var sidebar: Bool?
    @Environment(AppModel.self) private var model
    @AppStorage(PanelStyle.key) private var layered = false

    func body(content: Content) -> some View {
        if layered {
            let beside = sidebar ?? !model.sidebarHidden
            let corner = beside ? PanelStyle.windowCorner : 0
            content
                .clipShape(PanelStyle.shape(corner, top: false))
                // The panel's colour runs up under the title bar, so the bar
                // is part of the window rather than a strip above it, and the
                // shadow on the sidebar is cast from this copy.
                .background {
                    PanelStyle.shape(corner, top: true)
                        .fill(Ground.chat)
                        .ignoresSafeArea(.container, edges: .top)
                }
                // The shadow on the sidebar: a fade along the straight part of
                // the edge only. A blurred shadow of the whole shape piled up
                // in the bottom corner as a dark square.
                .background(alignment: .leading) {
                    LinearGradient(colors: [.clear, .black.opacity(0.09)], startPoint: .leading, endPoint: .trailing)
                        .frame(width: 10)
                        .padding(.vertical, PanelStyle.windowCorner)
                        .offset(x: -10)
                        .ignoresSafeArea(.container, edges: .top)
                        .opacity(beside ? 1 : 0)
                        .allowsHitTesting(false)
                }
                // The upper corner: the content's backgrounds run under the
                // title bar and are not cut by the clip above, so the corner is
                // rounded by laying the window's own colour over what lies
                // outside the curve. (A mask did this, but stayed where the
                // panel had been while the sidebar slid, and cut the chat off.)
                .overlay(alignment: .topLeading) {
                    PanelCornerCap()
                        .fill(Ground.window)
                        .frame(width: PanelStyle.windowCorner, height: PanelStyle.windowCorner)
                        .ignoresSafeArea(.container, edges: .top)
                        .opacity(beside ? 1 : 0)
                        .allowsHitTesting(false)
                }
                // The separator stays: the hairline down the panel's left edge
                // and round its corners, over the panel (the content is opaque).
                // Always in the view, faded by `beside`, never added or removed:
                // a view that is taken out keeps the place it had while the
                // sidebar slides, and the line would stay behind the panel.
                .overlay {
                    PanelStyle.shape(PanelStyle.windowCorner, top: true)
                        .strokeBorder(Ground.line, lineWidth: 1)
                        .mask(alignment: .leading) { Rectangle().frame(width: PanelStyle.windowCorner + 2) }
                        .ignoresSafeArea(.container, edges: .top)
                        .opacity(beside ? 1 : 0)
                        .allowsHitTesting(false)
                }
        } else {
            content
                .clipShape(RoundedRectangle(cornerRadius: Self.corner, style: .continuous))
                .overlay(RoundedRectangle(cornerRadius: Self.corner, style: .continuous)
                    .strokeBorder(Ground.line, lineWidth: 1))
                .padding(.trailing, Self.margin)
                .padding(.bottom, Self.margin)
        }
    }
}

/// A square with a quarter circle taken out of its lower right corner: what
/// lies outside the curve of a rounded top-left corner, `corner` points on a side.
nonisolated struct PanelCornerCap: Shape {
    func path(in rect: CGRect) -> Path {
        var p = Path()
        let r = rect.width
        p.move(to: CGPoint(x: rect.minX, y: rect.minY))
        p.addLine(to: CGPoint(x: rect.minX + r, y: rect.minY))
        p.addArc(center: CGPoint(x: rect.minX + r, y: rect.minY + r), radius: r,
                 startAngle: .degrees(270), endAngle: .degrees(180), clockwise: true)
        p.addLine(to: CGPoint(x: rect.minX, y: rect.minY))
        p.closeSubpath()
        return p
    }
}

/// The window style setting: the panel as a window in the window (the default),
/// or the main window with the sidebar a layer under it.
enum PanelStyle {
    static let key = "appearance.sidebarUnderWindow"

    /// The radius of the Mac's own window corners, which the panel's left
    /// corners match so the sidebar's layer and the panel curve the same way.
    /// macOS 26 rounds a window with a toolbar and a sidebar at 26 pt (16 pt
    /// for a bare title bar). The system does not report it, so it is stated.
    static let windowCorner: CGFloat = 26

    /// How far the title bar's name and folder move in from the panel's edge.
    static let titleInset: CGFloat = 16

    /// The panel's outline: only its left corners are round (the right edge is
    /// the window's). *top* says whether the upper corner is drawn too: the
    /// panel's content starts under the title bar and is cut square there, the
    /// colour behind it carries the corner up to the window's top.
    static func shape(_ corner: CGFloat, top: Bool) -> UnevenRoundedRectangle {
        UnevenRoundedRectangle(topLeadingRadius: top ? corner : 0, bottomLeadingRadius: corner,
                               bottomTrailingRadius: 0, topTrailingRadius: 0, style: .continuous)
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
