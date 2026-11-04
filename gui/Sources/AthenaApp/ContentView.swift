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
                    if model.designPlacement.placement == .full {
                        // The part fills the window; the chat waits until Esc.
                        DesignPane()
                            .floatingPanel()
                            .padding(PlacementState.inset)
                            .background { LeaveFullButton() }
                    } else if let design = model.selected {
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
        }

        // A design is opened from its file when it is selected (once per
        // launch), and again if the pipeline reports Athena's CAD late.
        .onChange(of: model.selection) { model.openSelectedIfNeeded() }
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
        let shown = PlacementState.clamp(store.width, window: available)
        HStack(spacing: 0) {
            // In a stack of its own: a Divider takes its direction from the
            // nearest stack, and the chat's line under the title bar would
            // otherwise stand upright through the middle of it.
            VStack(spacing: 0) { chat }
                .frame(minWidth: PlacementState.chatMinWidth)
            if store.placement == .side {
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
                DesignPane()
                    .floatingPanel()
                    .frame(width: shown)
                    .padding([.vertical, .trailing], PlacementState.inset)
                    .transition(.move(edge: .trailing).combined(with: .opacity))
            }
        }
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
        Button("Back to Chat") { withAnimation(.smooth) { _ = model.designPlacement.escape() } }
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
            Image(systemName: "sidebar.leading")
                .font(.system(size: 15))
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

        // The control in the window's top right corner. Pause and Stop are in
        // the Design menu (and Stop is the message box's button while it runs).
        ToolbarItem {
            CADSwitcher()
        }
        .sharedBackgroundVisibility(.hidden)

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

/// Which CAD builds the design, in the window's top right corner: the place
/// and the look of Codex's "open in" control, which shows the app in use by
/// its icon and lists the others under a chevron. Here the apps are Athena's
/// own CAD and Autodesk Fusion.
struct CADSwitcher: View {
    @Environment(AppModel.self) private var model

    var body: some View {
        Menu {
            Section("Build designs in") {
                Picker("Build designs in", selection: model.cadSelection) {
                    CADChoices(choices: model.cad.choices, icons: true)
                }
                .pickerStyle(.inline)
                .labelsHidden()
            }
        } label: {
            HStack(spacing: 6) {
                CADIcon(id: model.cad.backend, size: 16)
                Text(model.cad.shortTitle)
                    .font(.system(size: 13, weight: .medium))
                    .foregroundStyle(.primary)
                Image(systemName: "chevron.down")
                    .font(.system(size: 8.5, weight: .bold))
                    .foregroundStyle(.secondary)
            }
            .padding(.leading, 7)
            .padding(.trailing, 8)
            .frame(height: 26)
            .background(.background, in: .rect(cornerRadius: 7))
            .overlay(RoundedRectangle(cornerRadius: 7).strokeBorder(.separator, lineWidth: 1))
            .contentShape(.rect(cornerRadius: 7))
        }
        .menuStyle(.button)
        .buttonStyle(.plain)
        .menuIndicator(.hidden)
        .fixedSize()
        .disabled(!model.canChooseCAD)
        .help(model.canChooseCAD
              ? "Designs are built in \(model.cad.title). Click to change."
              : "Stop the run before switching the CAD.")
        .accessibilityLabel("CAD")
        .accessibilityValue(model.cad.title)
    }
}

/// A CAD's icon. Fusion wears Fusion's own app icon when it is installed,
/// the way Codex shows the editor it opens. Athena's own CAD wears its mark,
/// the column (`AthenaCADGlyph`). A symbol stands in for anything else, so a
/// row is never blank.
struct CADIcon: View {
    let id: String
    let size: CGFloat

    var body: some View {
        if id == "kernel" {
            // A template, so it takes the text colour in light and dark.
            Image(nsImage: AthenaCADGlyph.image)
                .renderingMode(.template)
                .resizable()
                .interpolation(.high)
                .aspectRatio(contentMode: .fit)
                .frame(width: size, height: size)
        } else if let image = Self.appIcon(id) {
            Image(nsImage: image)
                .resizable()
                .interpolation(.high)
                .frame(width: size, height: size)
        } else {
            Image(systemName: "cube.transparent")
                .font(.system(size: size * 0.8, weight: .medium))
                .foregroundStyle(.secondary)
                .frame(width: size, height: size)
        }
    }

    /// Fusion under either identifier it ships with: its own installer's and
    /// the Mac App Store's.
    static let fusionBundles = ["com.autodesk.fusion360", "com.autodesk.mas.fusion360"]

    private static var found: [String: NSImage?] = [:]

    /// The icon of the app behind a CAD, or nil when there is none to show.
    /// Looked up once: finding an app by its identifier is not free and the
    /// title bar redraws often.
    static func appIcon(_ id: String) -> NSImage? {
        if let known = found[id] { return known }
        var image: NSImage?
        if id == "fusion", let url = fusionBundles.lazy.compactMap({
            NSWorkspace.shared.urlForApplication(withBundleIdentifier: $0) }).first {
            image = NSWorkspace.shared.icon(forFile: url.path)
        }
        found[id] = .some(image)
        return image
    }
}

/// The mark beside "Athena CAD": an Ionic column, its capital curling into a
/// volute at each end over four flutes.
///
/// Drawn, not loaded. The app's only bundled picture (`Clouds.jpg`) exists
/// only inside the built `.app`, and a title-bar icon has to be there when
/// the app is run bare and in the tests too. As a drawing it is also sharp at
/// 16 pt and at any other size, and as a template it follows the text colour.
///
/// The numbers are the artwork's own, measured off the picture it was given
/// as (361 x 289 units); `CADTests` draws this at that size and compares it
/// with that picture, so the two cannot drift.
enum AthenaCADGlyph {
    /// The artwork's box, in its own units, y running DOWN.
    static let box = CGSize(width: 361, height: 289)

    /// The template image every view and menu row shows.
    static let image: NSImage = {
        let image = NSImage(size: box, flipped: true) { rect in
            guard let context = NSGraphicsContext.current?.cgContext else { return false }
            draw(in: context, rect: rect)
            return true
        }
        image.isTemplate = true
        return image
    }()

    /// Draw the mark in black, fitted into *rect* and centred, in a context
    /// whose y runs down.
    static func draw(in context: CGContext, rect: CGRect) {
        let scale = min(rect.width / box.width, rect.height / box.height)
        context.saveGState()
        context.translateBy(x: rect.midX - box.width * scale / 2,
                            y: rect.midY - box.height * scale / 2)
        context.scaleBy(x: scale, y: scale)
        context.setFillColor(.black)
        context.setStrokeColor(.black)

        // The slab across the top, between the two volutes.
        context.fill(CGRect(x: 49, y: 0, width: 263, height: 26))

        // The block under it, a little wider at its top edge.
        let block = CGMutablePath()
        block.move(to: CGPoint(x: 96, y: 50))
        block.addLine(to: CGPoint(x: 265, y: 50))
        block.addQuadCurve(to: CGPoint(x: 261, y: 58), control: CGPoint(x: 261.5, y: 52))
        block.addLine(to: CGPoint(x: 261, y: 71))
        block.addLine(to: CGPoint(x: 100, y: 71))
        block.addLine(to: CGPoint(x: 100, y: 58))
        block.addQuadCurve(to: CGPoint(x: 96, y: 50), control: CGPoint(x: 99.5, y: 52))
        block.closeSubpath()
        context.addPath(block)
        context.fillPath()

        // Four flutes: wide, narrow, narrow, wide.
        for (x, width) in [(100.0, 31.0), (153, 17), (196, 19), (229, 32)] {
            context.fill(CGRect(x: x, y: 95, width: width, height: 194))
        }

        // The volutes, each one line: out of the slab, round the corner, down
        // the outside and curled back up inside to a rounded end. Drawn on
        // the left and mirrored about the middle for the right.
        func arc(_ centre: CGPoint, _ radius: CGFloat, from: CGFloat, to: CGFloat) -> [CGPoint] {
            (0...48).map { step in
                let angle = (from + (to - from) * CGFloat(step) / 48) * .pi / 180
                // y runs down, so a growing angle turns clockwise on screen.
                return CGPoint(x: centre.x + radius * cos(angle), y: centre.y + radius * sin(angle))
            }
        }
        // The corner, from the slab's centre line down to the outer limb...
        let corner = arc(CGPoint(x: 49, y: 49), 36, from: 270, to: 180)
        // ...and the curl, from the limb round the bottom and back up.
        let curl = arc(CGPoint(x: 38.5, y: 58), 25.25, from: 180, to: -10)
        for mirrored in [false, true] {
            let place = { (p: CGPoint) in mirrored ? CGPoint(x: box.width - p.x, y: p.y) : p }
            context.setLineJoin(.round)
            context.setLineCap(.butt)
            context.setLineWidth(26)
            context.addLines(between: (corner + [CGPoint(x: 13, y: 58)]).map(place))
            context.strokePath()
            context.setLineCap(.round)
            context.setLineWidth(23)
            context.addLines(between: curl.map(place))
            context.strokePath()
        }
        context.restoreGState()
    }

    /// The mark as greyscale pixels at the artwork's own size, black on
    /// white, one byte a pixel, top row first. What the test compares.
    static func pixels() -> [UInt8] {
        let width = Int(box.width), height = Int(box.height)
        var bytes = [UInt8](repeating: 255, count: width * height)
        bytes.withUnsafeMutableBytes { buffer in
            guard let context = CGContext(data: buffer.baseAddress, width: width, height: height,
                                          bitsPerComponent: 8, bytesPerRow: width,
                                          space: CGColorSpaceCreateDeviceGray(),
                                          bitmapInfo: CGImageAlphaInfo.none.rawValue) else { return }
            // A bitmap context's y runs up; turn it over so it runs down.
            context.translateBy(x: 0, y: box.height)
            context.scaleBy(x: 1, y: -1)
            draw(in: context, rect: CGRect(origin: .zero, size: box))
        }
        return bytes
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
