import SwiftUI

struct ContentView: View {
    @Environment(AppModel.self) private var model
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
            main.transition(.opacity)
        }
    }

    private var main: some View {
        NavigationSplitView(columnVisibility: columns) {
            SidebarView()
                .navigationSplitViewColumnWidth(min: 240, ideal: 295, max: 400)
                // Our own toggle, drawn without the glass circle the system
                // one sits in (see SidebarToggle), pushed to the sidebar's right
                // edge so it sits in line with the folder button under it. A
                // view laid over the title bar would not do: the toolbar takes
                // the clicks.
                .toolbar(removing: .sidebarToggle)
                .toolbar {
                    // Only while the sidebar is open: hidden, this item would be
                    // pushed into the "more toolbar items" overflow instead.
                    if !model.sidebarHidden {
                        ToolbarSpacer(.flexible)
                        ToolbarItem {
                            // 15.5 pt in from the toolbar's edge puts its centre
                            // over the folder button below, whose left edge is
                            // the ages'.
                            SidebarToggle()
                                .padding(.trailing, 15.5)
                        }
                        .sharedBackgroundVisibility(.hidden)
                    }
                }
        } detail: {
            Group {
                if let design = model.selected {
                    ConversationView(design: design)
                } else {
                    NewDesignView()
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .background(Color(nsColor: .textBackgroundColor))
            .toolbar(removing: .title)
            .toolbar {
                // With the sidebar hidden its own toggle goes with it, so the
                // title bar carries one, between the traffic lights and the
                // design's name, until the sidebar is shown again.
                if model.sidebarHidden {
                    ToolbarItem(placement: .navigation) {
                        SidebarToggle()
                    }
                    .sharedBackgroundVisibility(.hidden)
                }
                DesignToolbar()
            }
        }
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
        .help(model.sidebarHidden ? "Show Sidebar (⌘B)" : "Hide Sidebar (⌘B)")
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

        if let design = model.selected, model.busySession == design.id {
            ToolbarItem {
                HStack(spacing: 14) {
                    Button {
                        model.togglePause()
                    } label: {
                        Image(systemName: design.status == .paused ? "play" : "pause")
                    }
                    .help(design.status == .paused ? "Resume the run" : "Pause the run")
                    .accessibilityLabel(design.status == .paused ? "Resume" : "Pause")
                    Button {
                        model.stop()
                    } label: {
                        Image(systemName: "stop")
                    }
                    .help("Stop the run (⌘.)")
                    .accessibilityLabel("Stop")
                }
                .buttonStyle(.plain)
                .foregroundStyle(.secondary)
                .padding(.horizontal, 6)
            }
            .sharedBackgroundVisibility(.hidden)
        }

        // Last, so it is the control in the window's top right corner
        // whether or not a run is showing its pause and stop beside it.
        ToolbarItem {
            CADSwitcher()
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
