import AppKit
import SceneKit
import SwiftUI

// A design's part before and after, as 3D parts (GITHUB.md): the same pane the
// part window draws, twice, and turning one turns the other. Both are drawn
// round one shared centre at one shared scale, so a part that got taller
// looks taller, not just redrawn to fit.

/// Where both parts are looked at: one centre and one size for the pair.
struct PartFrame: Equatable {
    var centre: SIMD3<Float>
    var reach: Float
    var scale: Float

    init(_ parts: [[PartBody]]) {
        var low = SIMD3<Float>(repeating: .greatestFiniteMagnitude)
        var high = SIMD3<Float>(repeating: -.greatestFiniteMagnitude)
        for bodies in parts {
            let (l, h) = PartMesh.bounds(bodies)
            low = simd_min(low, l)
            high = simd_max(high, h)
        }
        if low.x > high.x { low = .zero; high = .zero }
        centre = (low + high) / 2
        reach = max(simd_length(high - low) / 2, 1)
        // The same room round the part the part window leaves.
        scale = reach * 1.08 * 1.1
    }
}

/// The views of a pair, so a turn, a slide or a zoom of one is made to the
/// others: they take its camera exactly.
final class PartLink {
    private struct Ref { weak var view: SCNView? }
    private var refs: [Ref] = []

    func add(_ view: SCNView) {
        refs.removeAll { $0.view == nil || $0.view === view }
        refs.append(Ref(view: view))
    }

    /// Called as a view is about to move: after it has, the others follow.
    func moved(from source: SCNView) {
        DispatchQueue.main.async { [weak self, weak source] in
            guard let self, let source, let eye = source.pointOfView else { return }
            for ref in self.refs {
                guard let view = ref.view, view !== source, let other = view.pointOfView else { continue }
                other.transform = eye.transform
                other.camera?.orthographicScale = eye.camera?.orthographicScale ?? 1
            }
        }
    }
}

/// One part of a pair, turned as the part window's is (two fingers, a pinch)
/// and linked to the other.
struct LinkedPartView: NSViewRepresentable {
    /// What is shown: changes when the mesh, the shared frame or a reset does.
    let identity: String
    let bodies: [PartBody]
    let frame: PartFrame
    let link: PartLink

    func makeNSView(context: Context) -> PartSceneView {
        let view = PartSceneView()
        view.allowsCameraControl = true
        view.antialiasingMode = .multisampling4X
        view.backgroundColor = .clear
        view.wantsLayer = true
        view.layer?.isOpaque = false
        view.defaultCameraController.interactionMode = .orbitTurntable
        // On the page's scroll view: the pointer over a part turns it.
        view.passesScroll = false
        view.onMove = { [weak view, link] in if let view { link.moved(from: view) } }
        context.coordinator.show(self, in: view)
        return view
    }

    func updateNSView(_ view: PartSceneView, context: Context) {
        context.coordinator.show(self, in: view)
    }

    func makeCoordinator() -> Coordinator { Coordinator() }

    final class Coordinator {
        private var shown: String?

        func show(_ part: LinkedPartView, in view: PartSceneView) {
            guard shown != part.identity else { return }
            shown = part.identity
            let scene = PartMesh.scene(part.bodies, scale: part.frame.scale, centre: part.frame.centre)
            scene.background.contents = NSColor.clear
            let eye = scene.rootNode.childNode(withName: "camera", recursively: false)
            if let eye {
                // Both of a pair look from the pair's own distance, so a part
                // much smaller than its partner is never behind the camera.
                func upright(_ v: SIMD3<Float>) -> SCNVector3 {
                    SCNVector3(CGFloat(v.x), CGFloat(v.z), CGFloat(-v.y))
                }
                let up = SIMD3<Float>(0, 0, 1)
                eye.position = upright(part.frame.centre + PartMesh.reviewDirection * part.frame.reach * 3)
                eye.look(at: upright(part.frame.centre), up: upright(up), localFront: SCNVector3(0, 0, -1))
                eye.camera?.zFar = Double(part.frame.reach * 8)
            }
            view.scene = scene
            view.pointOfView = eye
            view.fitDirection()
            part.link.add(view)
        }
    }
}

/// A design's part before and after a change, turned together.
struct PartCompare: View {
    @Environment(AppModel.self) private var model
    let project: Project
    let path: String
    /// The version before (nil: the design is new) and after (nil: deleted).
    let before: String?
    let after: String?
    var height: CGFloat = 280
    @State private var link = PartLink()
    @State private var loaded: [String: [PartBody]] = [:]
    @State private var resets = 0

    private func mesh(_ sha: String?) -> String? {
        sha.flatMap { model.git.pictures[ProjectStore.key($0, path)]?.mesh }
    }

    private func problem(_ sha: String?) -> String? {
        sha.flatMap { model.git.pictures[ProjectStore.key($0, path)]?.problem }
    }

    var body: some View {
        let meshes = [mesh(before), mesh(after)].compactMap { $0 }
        let frame = PartFrame(meshes.compactMap { loaded[$0] })
        HStack(spacing: 12) {
            if let before { panel("Before", sha: before, frame: frame) }
            if let after { panel("After", sha: after, frame: frame) }
        }
        .frame(height: height)
        .overlay(alignment: .topTrailing) {
            Button { resets += 1 } label: {
                Image(systemName: "arrow.counterclockwise").font(.system(size: 12, weight: .medium))
                    .frame(width: 26, height: 26).contentShape(.rect)
            }
            .buttonStyle(.plain).foregroundStyle(.secondary)
            .help("Put both parts back where they started")
            .padding(6)
        }
        .onAppear {
            for sha in [before, after].compactMap({ $0 }) {
                model.requestPicture(project: project, sha: sha, path: path)
            }
        }
        .task(id: meshes) {
            for path in meshes where loaded[path] == nil {
                if let bodies = PartMesh.load(path: path) { loaded[path] = bodies }
            }
        }
    }

    @ViewBuilder private func panel(_ title: String, sha: String, frame: PartFrame) -> some View {
        ZStack(alignment: .topLeading) {
            RoundedRectangle(cornerRadius: 12, style: .continuous).fill(Color.primary.opacity(0.04))
            if let mesh = mesh(sha), let bodies = loaded[mesh] {
                LinkedPartView(identity: "\(mesh)|\(resets)|\(frame.scale)|\(frame.centre)",
                               bodies: bodies, frame: frame, link: link)
                    .clipShape(RoundedRectangle(cornerRadius: 12, style: .continuous))
            } else if let problem = problem(sha) {
                VStack(spacing: 6) {
                    Image(systemName: "cube.transparent").font(.system(size: 26, weight: .light))
                    Text(problem).font(.system(size: 12)).multilineTextAlignment(.center).lineLimit(3)
                }
                .foregroundStyle(.tertiary).padding(16).frame(maxWidth: .infinity, maxHeight: .infinity)
            } else {
                ProgressView().controlSize(.small).frame(maxWidth: .infinity, maxHeight: .infinity)
            }
            Text(title)
                .font(.system(size: 11, weight: .semibold))
                .padding(.horizontal, 8).padding(.vertical, 3)
                .background(Capsule().fill(Color.primary.opacity(0.08)))
                .foregroundStyle(.secondary)
                .padding(8)
        }
        .overlay(RoundedRectangle(cornerRadius: 12, style: .continuous).strokeBorder(Ground.line))
    }
}
