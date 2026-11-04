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

/// The part as it now stands, with what can be done to it.
struct DesignPane: View {
    @Environment(AppModel.self) private var model
    /// Shown in the window of its own, which has its own toolbar.
    var inOwnWindow = false

    var body: some View {
        VStack(spacing: 0) {
            // Beside the chat, the same line under the title bar the chat has.
            if !inOwnWindow && model.designPlacement.placement == .side { Divider() }
            if let design = model.selected {
                header(design)
                Divider()
                stage(design)
                footer(design)
            } else {
                header(nil)
                Divider()
                DesignEmptyState(working: false, hasDesign: false)
            }
        }
        .background(Color(nsColor: .textBackgroundColor))
        .accessibilityElement(children: .contain)
        .accessibilityLabel("The part")
    }

    private func header(_ design: Design?) -> some View {
        HStack(spacing: 10) {
            VStack(alignment: .leading, spacing: 1) {
                Text("Part").font(.system(size: 13, weight: .semibold))
                if let design, let item = design.latestRenderItem {
                    let caption = design.renderCaption(item)
                    Text(caption.isEmpty ? "As built" : caption)
                        .font(.system(size: 12))
                        .foregroundStyle(.secondary)
                        .lineLimit(1)
                }
            }
            Spacer(minLength: 8)
            if design?.latestRenderItem != nil { PartActions() }
            if model.designPlacement.placement == .full {
                Button { withAnimation(.smooth) { _ = model.designPlacement.escape() } } label: {
                    Label("Back to Chat", systemImage: "bubble.left.and.text.bubble.right")
                }
                .buttonStyle(.borderless)
                .help("Back to the chat (Esc)")
            }
        }
        .padding(.horizontal, 14)
        .frame(height: 44)
    }

    @ViewBuilder private func stage(_ design: Design) -> some View {
        if let mesh = design.latestMeshPath {
            DesignPartView(design: design, mesh: mesh)
        } else if let image = design.latestImagePath, let picture = NSImage(contentsOfFile: image) {
            Image(nsImage: picture)
                .resizable()
                .scaledToFit()
                .padding(12)
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .background(Color(nsColor: PartMesh.paper))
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
            .padding(.horizontal, 14)
            .padding(.vertical, 10)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }
}

/// The part's own buttons: Select Faces, Mark Up, Reset View. Each is also a
/// View menu command with its key.
struct PartActions: View {
    @Environment(AppModel.self) private var model

    var body: some View {
        HStack(spacing: 2) {
            if model.canPickFaces {
                Button { model.pickingFaces.toggle() } label: {
                    Image(systemName: "cursorarrow.click.2")
                        .foregroundStyle(model.pickingFaces ? Color(nsColor: PartMesh.accent) : .secondary)
                }
                .help((model.pickingFaces ? "Done selecting faces" : "Select faces: click faces of the part, shift-click adds more")
                      + model.shortcuts.hint(.selectFaces))
                .accessibilityLabel(model.pickingFaces ? "Done selecting faces" : "Select faces")
            }
            if let image = model.markUpImage {
                Button { model.markUp(renderAt: image) } label: { Image(systemName: "pencil.tip.crop.circle") }
                    .help("Mark up: draw on the picture to show where a change goes" + model.shortcuts.hint(.markUp))
                    .accessibilityLabel("Mark up")
            }
            if model.selected?.latestMeshPath != nil {
                Button { model.resetPartView() } label: { Image(systemName: "arrow.counterclockwise") }
                    .help("Reset the view (or double-click the part)" + model.shortcuts.hint(.resetPartView))
                    .accessibilityLabel("Reset the view")
            }
        }
        .buttonStyle(.borderless)
        .foregroundStyle(.secondary)
        .font(.system(size: 14))
    }
}

/// The part on Athena's own CAD: turn it by dragging, double-click to reset,
/// pick faces while Select Faces is on.
struct DesignPartView: View {
    @Environment(AppModel.self) private var model
    let design: Design
    let mesh: String

    private var picking: Bool { model.pickingFaces && PartMesh.hasFaces(path: mesh) }

    var body: some View {
        PartView(path: mesh, picking: picking, selected: model.selectedFaces(inMesh: mesh),
                 onPick: { face, additive in model.pickFace(face, inMesh: mesh, additive: additive) },
                 memory: model.partCameras, design: design.id, reset: model.partViewReset,
                 passesScroll: false)
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .onTapGesture(count: 2) { model.resetPartView() }
            .contextMenu {
                Button("Reset View") { model.resetPartView() }
                if let image = design.latestImagePath {
                    Button("Open the Picture in Preview") { NSWorkspace.shared.open(URL(fileURLWithPath: image)) }
                }
            }
            .help(picking ? "Click a face to pick it, shift-click to add more"
                          : "Drag to turn, double-click to reset")
            .accessibilityLabel("The part, in three dimensions")
    }
}

/// Before there is a part: a quiet line, or the mascot at work while a run is.
struct DesignEmptyState: View {
    let working: Bool
    let hasDesign: Bool

    var body: some View {
        VStack(spacing: 10) {
            if working {
                ThinkingCharacter(size: 56, activity: .building)
                    .foregroundStyle(.secondary)
                Text("Building the part").foregroundStyle(.secondary)
            } else {
                Image(systemName: "cube.transparent")
                    .font(.system(size: 34, weight: .light))
                    .foregroundStyle(.tertiary)
                Text("No part yet").foregroundStyle(.secondary)
                Text(hasDesign ? "It shows here once Athena builds it."
                               : "Describe a part, and it shows here once it is built.")
                    .font(.system(size: 13))
                    .foregroundStyle(.tertiary)
                    .multilineTextAlignment(.center)
            }
        }
        .padding(24)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .accessibilityElement(children: .combine)
    }
}

// MARK: In the chat

/// What the chat keeps at each build: one line that brings the part into sight.
struct PartUpdatedRow: View {
    @Environment(AppModel.self) private var model
    @Environment(\.openWindow) private var openWindow
    let item: Item
    let design: Design

    var body: some View {
        let caption = design.renderCaption(item)
        Button {
            withAnimation(.smooth) { model.designPlacement.reveal() }
            if model.designPlacement.placement == .window { openWindow(id: "design") }
        } label: {
            HStack(spacing: 6) {
                Image(systemName: "cube")
                Text("Part updated")
                if !caption.isEmpty { Text("· " + caption.prefix(1).lowercased() + caption.dropFirst()).foregroundStyle(.tertiary) }
            }
            .contentShape(.rect)
        }
        .buttonStyle(.plain)
        .foregroundStyle(.secondary)
        .frame(maxWidth: .infinity, alignment: .leading)
        .help("Show the part")
        .accessibilityLabel("Part updated" + (caption.isEmpty ? "" : ", " + caption))
        .accessibilityHint("Shows the part")
    }
}

// MARK: Controls

/// The control in the main window's toolbar: a click shows or hides the part
/// beside the chat; the menu has every placement.
struct DesignPlacementControl: View {
    @Environment(AppModel.self) private var model

    var body: some View {
        let current = model.designPlacement.placement
        Menu {
            ForEach(DesignPlacement.allCases, id: \.self) { placement in
                Toggle(isOn: Binding(get: { current == placement },
                                     set: { _ in choose(placement) })) {
                    // The key is the View menu's: given here as well, it
                    // would be a second item answering it.
                    Label(placement.title + model.shortcuts.hint(placement.command), systemImage: placement.symbol)
                }
            }
        } label: {
            Image(systemName: current == .hidden ? "sidebar.trailing" : current.symbol)
                .font(.system(size: 15))
                .foregroundStyle(current == .hidden ? .secondary : .primary)
        } primaryAction: {
            choose(current == .side ? .hidden : .side)
        }
        .menuStyle(.borderlessButton)
        .menuIndicator(.visible)
        .fixedSize()
        .help(current == .side ? "Hide the part" : "Show the part beside the chat")
        .accessibilityLabel("Part")
        .accessibilityValue(current.title)
    }

    private func choose(_ placement: DesignPlacement) {
        withAnimation(.smooth) { model.designPlacement.choose(placement) }
    }
}

/// The part in a window of its own. It is the one instance while it is open;
/// closing it puts the part back beside the chat.
struct DesignWindowContent: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dismissWindow) private var dismissWindow

    var body: some View {
        DesignPane(inOwnWindow: true)
            .frame(minWidth: 360, minHeight: 320)
            .navigationTitle(model.selected.map { "\($0.name) — Part" } ?? "Part")
            .toolbar {
                ToolbarItem {
                    Button {
                        model.designPlacement.returnToMainWindow()
                        dismissWindow(id: "design")
                    } label: {
                        Label("Back to Main Window", systemImage: "arrow.down.right.and.arrow.up.left")
                    }
                    .help("Put the part back beside the chat" + model.shortcuts.hint(.designWindow))
                }
            }
            .onAppear { model.designPlacement.windowOpened() }
            .onDisappear { model.designPlacement.windowClosed() }
    }
}
