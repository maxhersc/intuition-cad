import AppKit
import SceneKit
import SwiftUI

// MARK: - Every part in a project, together (PROJECTS.md, 3)
//
// One 3-D view of the latest part of every design in a project: side by side,
// each standing on z = 0 in a row, to compare versions at one scale; or
// assembled, each where its own coordinates put it, for designs that are
// pieces of one thing. It reads the meshes the app already keeps for each
// design (`Design.latestMeshPath`): no kernel, no bridge.

/// How the parts stand in the view.
enum OverviewArrangement: String, CaseIterable, Identifiable {
    case sideBySide, assembled

    var id: String { rawValue }

    var title: String {
        switch self {
        case .sideBySide: "Side by Side"
        case .assembled: "Assembled"
        }
    }
}

enum PartOverview {
    /// One colour per design, in sidebar order, so the legend and the part agree.
    static let palette: [[CGFloat]] = [
        [0.36, 0.55, 0.85], [0.90, 0.56, 0.27], [0.40, 0.70, 0.45], [0.66, 0.48, 0.82],
        [0.85, 0.40, 0.42], [0.30, 0.68, 0.72], [0.84, 0.72, 0.32], [0.80, 0.50, 0.68],
    ]

    static func colour(_ n: Int) -> [CGFloat] { palette[n % palette.count] }

    /// The design a drawn body belongs to: its name is "<design id>/<body>".
    static func design(ofBody name: String) -> UUID? {
        guard let slash = name.firstIndex(of: "/") else { return nil }
        return UUID(uuidString: String(name[..<slash]))
    }

    /// How far each design's part is moved. Side by side: each stands on
    /// z = 0, centred on y = 0, in a row along x with a gap between, and the
    /// row centred on x = 0. Assembled: nothing moves.
    static func offsets(_ boxes: [(SIMD3<Float>, SIMD3<Float>)],
                        _ arrangement: OverviewArrangement) -> [SIMD3<Float>] {
        guard arrangement == .sideBySide, !boxes.isEmpty else {
            return Array(repeating: .zero, count: boxes.count)
        }
        let widest = boxes.map { $0.1.x - $0.0.x }.max() ?? 0
        let gap = max(widest * 0.25, 10)
        var cursor: Float = 0
        var out: [SIMD3<Float>] = []
        for (low, high) in boxes {
            out.append(SIMD3(cursor - low.x, -(low.y + high.y) / 2, -low.z))
            cursor += (high.x - low.x) + gap
        }
        let total = cursor - gap
        return out.map { $0 - SIMD3(total / 2, 0, 0) }
    }

    /// The bodies to draw: each design's moved by its offset, in its colour,
    /// and named "<design id>/<body>" so a click finds the design. Edges keep
    /// their lines; their sizes are not offered here (`edgeInfo` is left out).
    static func arrange(_ parts: [(id: UUID, bodies: [PartBody])],
                        _ arrangement: OverviewArrangement,
                        colours: [UUID: [CGFloat]] = [:]) -> [PartBody] {
        let offsets = offsets(parts.map { PartMesh.bounds($0.bodies) }, arrangement)
        var out: [PartBody] = []
        for (n, part) in parts.enumerated() {
            let d = offsets[n]
            for body in part.bodies {
                var moved = body
                moved.name = "\(part.id.uuidString)/\(body.name)"
                moved.vertices = shifted(body.vertices, by: d)
                moved.edges = body.edges.map { shifted($0, by: d) }
                moved.edgeInfo = []
                moved.colour = colours[part.id] ?? body.colour
                out.append(moved)
            }
        }
        return out
    }

    private static func shifted(_ xyz: [Float], by d: SIMD3<Float>) -> [Float] {
        guard d != .zero else { return xyz }
        var out = xyz
        var i = 0
        while i + 2 < out.count {
            out[i] += d.x
            out[i + 1] += d.y
            out[i + 2] += d.z
            i += 3
        }
        return out
    }
}

/// The All Parts page.
struct ProjectOverviewView: View {
    @Environment(AppModel.self) private var model
    let project: Project
    @State private var arrangement: OverviewArrangement = .sideBySide
    @State private var hidden: Set<UUID> = []
    @State private var loaded: [String: [PartBody]] = [:]
    @State private var resets = 0

    private var designs: [Design] { model.designs(in: project) }

    private func colour(of design: Design) -> [CGFloat] {
        PartOverview.colour(designs.firstIndex { $0.id == design.id } ?? 0)
    }

    var body: some View {
        let shown = designs.filter { !hidden.contains($0.id) }
            .compactMap { design in design.latestMeshPath.flatMap { loaded[$0] }.map { (id: design.id, bodies: $0) } }
        let colours = Dictionary(uniqueKeysWithValues: designs.map { ($0.id, colour(of: $0)) })
        let bodies = PartOverview.arrange(shown, arrangement, colours: colours)
        let identity = shown.map(\.id.uuidString).joined(separator: ",")
            + "|\(arrangement.rawValue)|\(resets)|" + designs.compactMap(\.latestMeshPath).joined(separator: ",")
        VStack(alignment: .leading, spacing: 12) {
            HStack(spacing: 12) {
                Text("All parts in \(project.name)")
                    .font(.system(size: 17, weight: .semibold))
                    .lineLimit(1)
                Spacer()
                Picker("Arrangement", selection: $arrangement) {
                    ForEach(OverviewArrangement.allCases) { Text($0.title).tag($0) }
                }
                .pickerStyle(.segmented)
                .labelsHidden()
                .fixedSize()
                .help("Side by side compares parts at one scale; assembled puts each where its own coordinates say")
                Button { resets += 1 } label: { Image(systemName: "arrow.counterclockwise") }
                    .buttonStyle(.borderless)
                    .help("Put the view back where it started")
                Button("Done") { model.overviewProject = nil }
                    .keyboardShortcut(.cancelAction)
            }
            ZStack {
                RoundedRectangle(cornerRadius: 12, style: .continuous).fill(Color.primary.opacity(0.03))
                if bodies.isEmpty {
                    VStack(spacing: 8) {
                        Image(systemName: "cube.transparent").font(.system(size: 28, weight: .light))
                        Text(designs.isEmpty ? "No designs in this project yet"
                             : hidden.count == designs.count ? "Every part is hidden"
                             : "No part has been built in this project yet")
                            .font(.system(size: 13))
                    }
                    .foregroundStyle(.secondary)
                } else {
                    OverviewSceneView(identity: identity, bodies: bodies) { id in
                        model.selection = id
                    }
                    .clipShape(RoundedRectangle(cornerRadius: 12, style: .continuous))
                    .accessibilityLabel("Every part in \(project.name), in three dimensions")
                }
            }
            .overlay(RoundedRectangle(cornerRadius: 12, style: .continuous).strokeBorder(Ground.line))
            legend
        }
        .padding(16)
        .task(id: designs.compactMap(\.latestMeshPath)) {
            for path in designs.compactMap(\.latestMeshPath) where loaded[path] == nil {
                if let bodies = PartMesh.load(path: path) { loaded[path] = bodies }
            }
        }
    }

    /// One chip per design: its colour, its name; a click hides or shows it,
    /// the arrow opens it. A design with no part is listed, greyed.
    private var legend: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 8) {
                ForEach(designs) { design in
                    let hasPart = design.latestMeshPath != nil
                    let on = hasPart && !hidden.contains(design.id)
                    HStack(spacing: 6) {
                        Button {
                            if hidden.contains(design.id) { hidden.remove(design.id) } else { hidden.insert(design.id) }
                        } label: {
                            HStack(spacing: 6) {
                                Circle()
                                    .fill(Color(red: colour(of: design)[0], green: colour(of: design)[1],
                                                blue: colour(of: design)[2]))
                                    .opacity(on ? 1 : 0.25)
                                    .frame(width: 9, height: 9)
                                Text(design.name).lineLimit(1)
                                    .foregroundStyle(on ? .primary : .tertiary)
                            }
                            .contentShape(.rect)
                        }
                        .buttonStyle(.plain)
                        .disabled(!hasPart)
                        .help(hasPart ? (on ? "Hide \(design.name)" : "Show \(design.name)")
                                      : "\(design.name) has no part yet")
                        Button { model.selection = design.id } label: {
                            Image(systemName: "arrow.up.right").font(.system(size: 10, weight: .semibold))
                        }
                        .buttonStyle(.plain)
                        .foregroundStyle(.secondary)
                        .help("Open \(design.name)")
                    }
                    .font(.system(size: 12))
                    .padding(.horizontal, 10)
                    .padding(.vertical, 5)
                    .background(Capsule().fill(Color.primary.opacity(0.05)))
                    .accessibilityElement(children: .contain)
                }
            }
        }
    }
}

/// The scene: turned as the part pane's is (two fingers, a pinch); a double
/// click on a part opens its design.
struct OverviewSceneView: NSViewRepresentable {
    let identity: String
    let bodies: [PartBody]
    let open: (UUID) -> Void

    func makeNSView(context: Context) -> PartSceneView {
        let view = PartSceneView()
        view.allowsCameraControl = true
        view.antialiasingMode = .multisampling4X
        view.backgroundColor = .clear
        view.wantsLayer = true
        view.layer?.isOpaque = false
        view.defaultCameraController.interactionMode = .orbitTurntable
        view.passesScroll = false
        context.coordinator.show(self, in: view)
        return view
    }

    func updateNSView(_ view: PartSceneView, context: Context) {
        context.coordinator.show(self, in: view)
    }

    func makeCoordinator() -> Coordinator { Coordinator() }

    final class Coordinator {
        private var shown: String?

        func show(_ part: OverviewSceneView, in view: PartSceneView) {
            view.onDoubleClick = { [weak view] point in
                guard let view, let name = view.bodyName(at: point),
                      let id = PartOverview.design(ofBody: name) else { return }
                part.open(id)
            }
            guard shown != part.identity else { return }
            shown = part.identity
            let scene = PartMesh.scene(part.bodies)
            scene.background.contents = NSColor.clear
            if let camera = scene.rootNode.childNode(withName: "camera", recursively: false)?.camera {
                camera.orthographicScale *= 1.1
            }
            view.scene = scene
            view.pointOfView = scene.rootNode.childNode(withName: "camera", recursively: false)
            view.bodyNames = Set(part.bodies.map(\.name))
            view.fitDirection()
        }
    }
}
