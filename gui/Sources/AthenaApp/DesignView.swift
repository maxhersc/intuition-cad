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

/// The part as it now stands, as a pane the way Codex's review pane and Claude
/// Code's side panes are: one slim header row (what it is, then small icon
/// buttons: the part's tools, expand, pop out, close) over a flat surface that
/// follows light and dark.
struct DesignPane: View {
    @Environment(AppModel.self) private var model
    /// Shown in the window of its own.
    var inOwnWindow = false

    var body: some View {
        VStack(spacing: 0) {
            PaneHeader(design: model.selected, inOwnWindow: inOwnWindow)
            Divider()
            if let design = model.selected {
                stage(design)
                    .onGeometryChange(for: CGSize.self, of: { $0.size }) { model.partStageSize = $0 }
                footer(design)
            } else {
                DesignEmptyState(working: false, hasDesign: false)
            }
        }
        // No surface of its own: the panel is glass, and the part is drawn on it.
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
                .overlay(alignment: .bottom) { PartDrawingBar() }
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
        if !picked.isEmpty || !design.parameters.isEmpty {
            Divider()
            VStack(alignment: .leading, spacing: 10) {
                if !picked.isEmpty { PickedFaces(faces: picked) }
                ParameterList(design: design)
            }
            .font(.system(size: 13))
            .padding(.horizontal, 12)
            .padding(.vertical, 10)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }
}

/// The pane's one header row: what it is, then every option as its own
/// small icon button, no menu to open first. The part's tools (Select
/// Faces, Draw, Reset View), then where it goes: its own window, fill the
/// window (and back), hide.
struct PaneHeader: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dismissWindow) private var dismissWindow
    let design: Design?
    let inOwnWindow: Bool

    var body: some View {
        let store = model.designPlacement
        let keys = model.shortcuts
        HStack(spacing: 2) {
            Text("Part")
                .font(.system(size: 13, weight: .semibold))
                .padding(.trailing, 6)
            if let design, let item = design.latestRenderItem {
                Text(design.renderCaption(item))
                    .font(.system(size: 12))
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
            }
            Spacer(minLength: 8)
            if design?.latestRenderItem != nil {
                PartActions()
                Divider().frame(height: 14).padding(.horizontal, 4)
            }
            if inOwnWindow {
                PaneIconButton("Put Back Beside the Chat" + keys.hint(.designWindow),
                               symbol: "arrow.down.right.and.arrow.up.left") {
                    store.returnToMainWindow()
                    dismissWindow(id: "design")
                }
            } else {
                PaneIconButton("Open in Its Own Window" + keys.hint(.designWindow),
                               symbol: "macwindow.on.rectangle") {
                    store.choose(.window)
                }
                if store.placement == .full {
                    PaneIconButton("Back to the Chat (Esc)", symbol: "arrow.down.right.and.arrow.up.left") {
                        withAnimation(PlacementState.animation) { _ = store.escape() }
                    }
                } else {
                    PaneIconButton("Fill the Window" + keys.hint(.designFull),
                                   symbol: "arrow.up.left.and.arrow.down.right") {
                        withAnimation(PlacementState.animation) { store.choose(.full) }
                    }
                }
                PaneIconButton("Hide the Part" + keys.hint(.designHidden), symbol: "xmark") {
                    withAnimation(PlacementState.animation) { store.choose(.hidden) }
                }
            }
        }
        // In its own window the title bar is hidden and the window's buttons
        // sit in this row, at its leading end.
        .padding(.leading, inOwnWindow ? 78 : 14)
        .padding(.trailing, 8)
        .frame(height: inOwnWindow ? 38 : 40)
    }
}

/// A small icon button in the pane's header: no bezel until the pointer is
/// over it, as in Codex and Claude Code.
struct PaneIconButton: View {
    let title: String
    let symbol: String
    var active = false
    let action: () -> Void

    init(_ title: String, symbol: String, active: Bool = false, action: @escaping () -> Void) {
        self.title = title
        self.symbol = symbol
        self.active = active
        self.action = action
    }

    var body: some View {
        Button(action: action) {
            Image(systemName: symbol)
                .font(.system(size: 12, weight: .medium))
                .frame(width: 26, height: 24)
        }
        .buttonStyle(PaneIconStyle(active: active))
        .help(title)
        .accessibilityLabel(title)
    }
}

struct PaneIconStyle: ButtonStyle {
    var active = false
    @State private var hovering = false

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .foregroundStyle(active ? Color(nsColor: PartMesh.accent) : (hovering ? .primary : .secondary))
            .background(.fill.tertiary.opacity(configuration.isPressed ? 1 : (hovering || active ? 0.7 : 0)),
                        in: .rect(cornerRadius: 6))
            .contentShape(.rect(cornerRadius: 6))
            .onHover { hovering = $0 }
    }
}

/// The part's own tools: Select Faces, Draw (on the part, in place), Reset View. Each is also a
/// View menu command with its key.
struct PartActions: View {
    @Environment(AppModel.self) private var model

    var body: some View {
        let keys = model.shortcuts
        if model.canPickFaces {
            PaneIconButton((model.pickingFaces ? "Done Selecting Faces" : "Select Faces") + keys.hint(.selectFaces),
                           symbol: "cursorarrow.click.2", active: model.pickingFaces) {
                model.pickingFaces.toggle()
            }
        }
        if model.canDrawOnPart {
            PaneIconButton((model.drawingOnPart ? "Done Drawing" : "Draw on the Part: mark where a change goes")
                           + keys.hint(.markUp),
                           symbol: "pencil.tip", active: model.drawingOnPart) {
                withAnimation(.smooth) { model.toggleDrawingOnPart(stage: model.partStageSize) }
            }
        }
        if model.selected?.latestMeshPath != nil {
            PaneIconButton("Reset the View (or double-click the part)" + keys.hint(.resetPartView),
                           symbol: "arrow.counterclockwise") {
                model.resetPartView()
            }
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
                    Text("Click a face to pick it · shift-click adds more")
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
            .help(picking ? "Click a face to pick it, shift-click to add more"
                          : "Two fingers to turn, pinch to zoom, double-click to reset")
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

/// The toolbar's panel toggle, at the window's trailing end as in Codex and
/// Claude Code: a bare symbol, one click shows or hides the part beside the
/// chat. The other placements are in the pane's own header and under View.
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
            Glyph(shape: SidebarShape(side: .trailing), width: 18, height: 16)
                .foregroundStyle(shown ? .primary : .secondary)
                .frame(width: 28, height: 24)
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
        DesignPane(inOwnWindow: true)
            .frame(minWidth: 360, minHeight: 320)
            // The window itself is the glass: the part floats on it.
            .containerBackground(.thinMaterial, for: .window)
            .navigationTitle(model.selected.map { "\($0.name) — Part" } ?? "Part")
            .onAppear { model.designPlacement.windowOpened() }
            .onDisappear { model.designPlacement.windowClosed() }
    }
}
