import AppKit
import SceneKit
import SwiftUI

// MARK: - The design view
//
// The part as it now stands, in ONE place per window: beside the chat, filling
// the window, or in a window of its own (`DesignPlacement`). The chat no longer
// carries a picture at every build; it says "Part updated" there, and that line
// brings this view into sight.

extension Design {
    /// The item that holds the part as it now stands: the latest render.
    var latestRenderItem: Item? { items.last { $0.kind == .render } }

    /// The latest mesh, when its file is still there.
    var latestMeshPath: String? {
        guard let mesh = latestRenderItem?.mesh, FileManager.default.fileExists(atPath: mesh) else { return nil }
        return mesh
    }

    /// The latest picture, when its file is still there.
    var latestImagePath: String? {
        guard let image = latestRenderItem?.image, FileManager.default.fileExists(atPath: image) else { return nil }
        return image
    }

    /// Which run (1-based) a render item belongs to, if any.
    func runNumber(ofRender item: Item) -> Int? {
        let runs = items.filter { $0.kind == .run }
        return runs.firstIndex { $0.run?.renderItem == item.id }.map { $0 + 1 }
    }

    /// "run 2 · 14:32" for a render item: what tells one update from another.
    func renderCaption(_ item: Item) -> String {
        var parts: [String] = []
        if let n = runNumber(ofRender: item) { parts.append("Run \(n)") }
        if let at = item.at { parts.append(at.formatted(date: .omitted, time: .shortened)) }
        return parts.joined(separator: " · ")
    }
}

extension AppModel {
    /// Whether the part on screen says what its faces are, so they can be picked.
    var canPickFaces: Bool {
        guard let mesh = selected?.latestMeshPath else { return false }
        return PartMesh.hasFaces(path: mesh)
    }

    /// The picture Mark Up draws on: the latest one.
    var markUpImage: String? { selected?.latestImagePath }

    /// The folder "Open" in the title bar shows: the design's project, else
    /// the folder its last run wrote to.
    var designFolder: URL? {
        guard let design = selected else { return draftProjectValue?.url }
        if let project = project(of: design) { return project.url }
        return design.runDir.map { URL(fileURLWithPath: $0) }
    }

    func openDesignFolder() {
        if let folder = designFolder { NSWorkspace.shared.activateFileViewerSelecting([folder]) }
    }

    /// Put the part view back where it started.
    func resetPartView() {
        if let id = selected?.id { partCameras.forget(id) }
        partViewReset += 1
    }
}

// MARK: Remembering the camera

/// How the part was being looked at, kept per design so it survives the view
/// moving between the main window and its own (a new SceneKit view each time)
/// and a new mesh arriving during a run.
struct SavedCamera: Equatable {
    /// The mesh it was taken on.
    var mesh: String
    /// From the part toward the eye, and up the picture, in KERNEL axes (Z up).
    var toward: SIMD3<Float>
    var up: SIMD3<Float>
    /// The camera node exactly, for the same mesh.
    var transform: SCNMatrix4
    var scale: Double

    static func == (a: SavedCamera, b: SavedCamera) -> Bool {
        a.mesh == b.mesh && a.toward == b.toward && a.up == b.up && a.scale == b.scale
            && SCNMatrix4EqualToMatrix4(a.transform, b.transform)
    }
}

final class PartCameraMemory {
    private var saved: [UUID: SavedCamera] = [:]

    func camera(for design: UUID) -> SavedCamera? { saved[design] }
    func remember(_ camera: SavedCamera, for design: UUID) { saved[design] = camera }
    func forget(_ design: UUID) { saved[design] = nil }

    /// SceneKit's axes (Y up, the part stood upright) to the kernel's (Z up):
    /// the inverse of `PartMesh.scene`'s (x, y, z) -> (x, z, -y).
    static func kernel(_ v: SCNVector3) -> SIMD3<Float> {
        SIMD3(Float(v.x), Float(-v.z), Float(v.y))
    }

    /// The camera *eye* as it stands, on *mesh*.
    static func capture(_ eye: SCNNode, mesh: String) -> SavedCamera {
        let front = eye.worldFront
        return SavedCamera(mesh: mesh,
                           toward: simd_normalize(kernel(SCNVector3(-front.x, -front.y, -front.z))),
                           up: simd_normalize(kernel(eye.worldUp)),
                           transform: eye.worldTransform,
                           scale: eye.camera?.orthographicScale ?? 1)
    }
}

// MARK: The pane

/// The part as it now stands: the part and nothing else. No header, no
/// buttons, no parameters; where it goes is the toolbar's toggle and the View
/// menu, what it can do is the keyboard (shift draws on it) and the menu.
struct DesignPane: View {
    @Environment(AppModel.self) private var model

    var body: some View {
        VStack(spacing: 0) {
            if let design = model.selected {
                stage(design)
                    .onGeometryChange(for: CGSize.self, of: { $0.size }) { model.partStageSize = $0 }
                footer(design)
            } else {
                DesignEmptyState(working: false, hasDesign: false)
            }
        }
        // Shift with the pointer over the part draws on it.
        .onHover { over in
            model.pointerOverPart = over
            model.updateShiftDrawing()
        }
        .background(ShiftWatcher(changed: { model.updateShiftDrawing($0) }, undo: {
            // ⌘Z undoes the last stroke while there are marks: over the part, or
            // when the message box has nothing of its own to undo.
            guard model.partMarks?.canUndo == true else { return false }
            if !model.pointerOverPart,
               let text = NSApp.keyWindow?.firstResponder as? NSTextView, text.undoManager?.canUndo == true {
                return false
            }
            model.undoPartStroke()
            return true
        }))
        .accessibilityElement(children: .contain)
        .accessibilityLabel("The part")
    }

    @ViewBuilder private func stage(_ design: Design) -> some View {
        if let page = model.partDrawingPage {
            // Drawing, or marks waiting to go: the part as it was frozen, with
            // the marks over it, in this window. Nothing else opens.
            PartDrawingSurface(page: page, drawing: model.drawingOnPart)
                .padding(8)
                .frame(maxWidth: .infinity, maxHeight: .infinity)
        } else if let mesh = design.latestMeshPath {
            DesignPartView(design: design, mesh: mesh)
        } else if let image = design.latestImagePath, let picture = NSImage(contentsOfFile: image) {
            Image(nsImage: picture)
                .resizable()
                .scaledToFit()
                .clipShape(.rect(cornerRadius: 8))
                .padding(16)
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .onTapGesture(count: 2) { NSWorkspace.shared.open(URL(fileURLWithPath: image)) }
                .contextMenu {
                    Button("Open in Preview") { NSWorkspace.shared.open(URL(fileURLWithPath: image)) }
                    Button("Show in Finder") {
                        NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: image)])
                    }
                    Button("Copy Image") {
                        NSPasteboard.general.clearContents()
                        NSPasteboard.general.writeObjects([picture])
                    }
                }
                .help(model.cad.isKernel ? "Latest picture of the part · double-click to open"
                                         : "Latest render from Fusion · double-click to open")
                .accessibilityLabel("Render of the part")
        } else {
            DesignEmptyState(working: model.busySession == design.id && design.isActive, hasDesign: true)
        }
    }

    @ViewBuilder private func footer(_ design: Design) -> some View {
        let picked = design.latestMeshPath.map { model.selectedFaces(inMesh: $0) } ?? []
        if !picked.isEmpty {
            Divider()
            VStack(alignment: .leading, spacing: 10) {
                PickedFaces(faces: picked)
            }
            .font(.system(size: 13))
            .padding(.horizontal, 12)
            .padding(.vertical, 10)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }
}

/// The part on Athena's own CAD: turn it with two fingers, pinch to zoom,
/// double-click to reset, pick faces while Select Faces is on.
struct DesignPartView: View {
    @Environment(AppModel.self) private var model
    let design: Design
    let mesh: String

    private var picking: Bool { model.pickingFaces && PartMesh.hasFaces(path: mesh) }

    var body: some View {
        PartView(path: mesh, picking: picking, selected: model.selectedFaces(inMesh: mesh),
                 onPick: { face, additive in model.pickFace(face, inMesh: mesh, additive: additive) },
                 memory: model.partCameras, design: design.id, reset: model.partViewReset,
                 passesScroll: false, background: .clear, snapshotter: model.partSnapshotter)
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .overlay(alignment: .bottom) {
                if picking {
                    Text("Click a face to pick it · ⌘-click adds more")
                        .font(.system(size: 12))
                        .padding(.horizontal, 10).padding(.vertical, 5)
                        .background(.regularMaterial, in: .capsule)
                        .padding(.bottom, 12)
                        .allowsHitTesting(false)
                }
            }
            .onTapGesture(count: 2) { model.resetPartView() }
            .contextMenu {
                Button("Reset View") { model.resetPartView() }
                if let image = design.latestImagePath {
                    Button("Open the Picture in Preview") { NSWorkspace.shared.open(URL(fileURLWithPath: image)) }
                }
            }
            .help(picking ? "Click a face to pick it, ⌘-click to add more"
                          : "Two fingers to turn, pinch to zoom, hold shift to draw, double-click to reset")
            .accessibilityLabel("The part, in three dimensions")
    }
}

/// Before there is a part: a quiet line, or the mascot at work while a run is.
struct DesignEmptyState: View {
    let working: Bool
    let hasDesign: Bool

    var body: some View {
        VStack(spacing: 8) {
            if working {
                ThinkingCharacter(size: 48, activity: .building)
                    .foregroundStyle(.secondary)
                Text("Building the part").foregroundStyle(.secondary)
            } else {
                Image(systemName: "cube.transparent")
                    .font(.system(size: 28, weight: .light))
                    .foregroundStyle(.tertiary)
                Text(hasDesign ? "The part shows here once it is built"
                               : "Describe a part, and it shows here once it is built")
                    .font(.system(size: 13))
                    .foregroundStyle(.secondary)
                    .multilineTextAlignment(.center)
            }
        }
        .padding(24)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .accessibilityElement(children: .combine)
    }
}

// MARK: In the chat

/// What the chat keeps at each build: a compact card, like Codex's "1 file
/// changed" block and Claude Code's edited-file rows, that opens the part.
struct PartUpdatedRow: View {
    @Environment(AppModel.self) private var model
    @Environment(\.openWindow) private var openWindow
    let item: Item
    let design: Design
    @State private var hovering = false

    var body: some View {
        let caption = design.renderCaption(item)
        let shown = model.selection == design.id && model.designPlacement.placement != .hidden
        Button {
            withAnimation(PlacementState.animation) { model.designPlacement.reveal() }
            if model.designPlacement.placement == .window { openWindow(id: "design") }
        } label: {
            HStack(spacing: 10) {
                Image(systemName: "cube")
                    .font(.system(size: 13))
                    .foregroundStyle(.secondary)
                    .frame(width: 18)
                Text("Part updated").fontWeight(.medium)
                    .layoutPriority(1)
                if !caption.isEmpty {
                    Text(caption).foregroundStyle(.secondary)
                        .truncationMode(.tail)
                }
                Spacer(minLength: 12)
                Text(shown ? "Shown" : "Show")
                    .foregroundStyle(.secondary)
                Image(systemName: "chevron.right")
                    .font(.system(size: 10, weight: .semibold))
                    .foregroundStyle(.tertiary)
            }
            .font(.system(size: 13))
            .lineLimit(1)
            .padding(.horizontal, 12)
            .frame(height: 38)
            .background(.fill.quaternary.opacity(hovering ? 1 : 0.6), in: .rect(cornerRadius: 10))
            .contentShape(.rect(cornerRadius: 10))
        }
        .buttonStyle(.plain)
        .onHover { hovering = $0 }
        .help("Show the part")
        .accessibilityLabel("Part updated" + (caption.isEmpty ? "" : ", " + caption))
        .accessibilityHint("Shows the part")
    }
}

// MARK: Controls

/// Reports the modifier keys as they change while the app is in front (and
/// when it is left, as none), so shift can draw without a button.
struct ShiftWatcher: NSViewRepresentable {
    let changed: (NSEvent.ModifierFlags) -> Void
    /// ⌘Z: returns whether it undid a stroke (and so takes the key).
    var undo: () -> Bool = { false }

    func makeNSView(context: Context) -> NSView {
        let view = WatcherView()
        view.changed = changed
        view.undo = undo
        return view
    }

    func updateNSView(_ view: NSView, context: Context) {
        (view as? WatcherView)?.changed = changed
        (view as? WatcherView)?.undo = undo
    }

    final class WatcherView: NSView {
        var changed: ((NSEvent.ModifierFlags) -> Void)?
        var undo: (() -> Bool)?
        private var monitor: Any?
        private var resign: NSObjectProtocol?

        override func viewDidMoveToWindow() {
            super.viewDidMoveToWindow()
            if let monitor { NSEvent.removeMonitor(monitor); self.monitor = nil }
            if let resign { NotificationCenter.default.removeObserver(resign); self.resign = nil }
            guard window != nil else { return }
            monitor = NSEvent.addLocalMonitorForEvents(matching: [.flagsChanged, .keyDown]) { [weak self] event in
                if event.type == .keyDown {
                    let plain = event.modifierFlags.intersection(.deviceIndependentFlagsMask) == .command
                    if plain, event.charactersIgnoringModifiers == "z", self?.undo?() == true { return nil }
                    return event
                }
                self?.changed?(event.modifierFlags)
                return event
            }
            resign = NotificationCenter.default.addObserver(forName: NSApplication.didResignActiveNotification,
                                                            object: nil, queue: .main) { [weak self] _ in
                self?.changed?([])
            }
        }
    }
}

/// The toolbar's panel toggle, at the window's trailing end as in Codex and
/// Claude Code: a bare symbol, one click shows or hides the part beside the
/// chat. The other placements are under View.
struct DesignPaneToggle: View {
    @Environment(AppModel.self) private var model
    @Environment(\.openWindow) private var openWindow

    var body: some View {
        let placement = model.designPlacement.placement
        let shown = placement != .hidden
        Button {
            if placement == .window {
                openWindow(id: "design")
            } else {
                withAnimation(PlacementState.animation) { model.designPlacement.toggle() }
            }
        } label: {
            Glyph(shape: SidebarShape(side: .trailing), width: 21, height: 18)
                .foregroundStyle(shown ? .primary : .secondary)
                .frame(width: 32, height: 28)
                .contentShape(.rect)
        }
        .buttonStyle(.plain)
        .help((shown ? "Hide the Part" : "Show the Part") + model.shortcuts.hint(.designSide))
        .accessibilityLabel(shown ? "Hide the Part" : "Show the Part")
    }
}

/// The part in a window of its own. It is the one instance while it is open;
/// closing it puts the part back beside the chat.
struct DesignWindowContent: View {
    @Environment(AppModel.self) private var model

    var body: some View {
        DesignPane()
            .frame(minWidth: 360, minHeight: 320)
            .containerBackground(Ground.chat, for: .window)
            .navigationTitle(model.selected.map { "\($0.name) — Part" } ?? "Part")
            .onAppear { model.designPlacement.windowOpened() }
            .onDisappear { model.designPlacement.windowClosed() }
    }
}
