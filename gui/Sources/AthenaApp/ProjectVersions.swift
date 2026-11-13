import AppKit
import Foundation

// MARK: - Versions of a design, and removing a body (PROJECTS.md, 1 and 2)
//
// A version is a sibling design: the design as it stands, copied by the bridge
// (`duplicate_design`) into a new `.athena` file with its own id, beside the
// original in the same project. The app only ASKS; the copy arrives as a
// `design_versioned` event, which is also what the lead's `version` tool sends
// mid-turn. Removing a body is a hand edit (`hand_edit.remove`): the change
// comes back as an `edit` the user can Accept, Reject or Undo.

extension AppModel {
    /// "Bracket v2" for "Bracket", "Bracket v3" for "Bracket v2" or when v2 is
    /// taken in the project: the lowest number from 2 up that no design in the
    /// same project is already called.
    func versionName(for design: Design) -> String {
        let base = Self.versionBase(design.name)
        let taken = Set(designs.filter { $0.projectID == design.projectID }.map(\.name))
        var n = max(2, (Self.versionNumber(design.name) ?? 1) + 1)
        while taken.contains("\(base) v\(n)") { n += 1 }
        return "\(base) v\(n)"
    }

    /// The name without a trailing " vN".
    static func versionBase(_ name: String) -> String {
        guard versionNumber(name) != nil, let space = name.lastIndex(of: " ") else { return name }
        return String(name[..<space])
    }

    /// N of a trailing " vN", if the name has one.
    static func versionNumber(_ name: String) -> Int? {
        guard let space = name.lastIndex(of: " ") else { return nil }
        let tail = name[name.index(after: space)...]
        guard tail.first == "v", let n = Int(tail.dropFirst()), n > 0 else { return nil }
        return n
    }

    /// Whether a version can be made of *design* now: it has a part saved to
    /// its file, and no run is changing it (its recipe would be half written).
    func canMakeVersion(of design: Design) -> Bool {
        !design.imported && design.file != nil && busySession != design.id
    }

    /// What New Version sends. The new design's id is chosen here, so the row
    /// the answer adds is the design the file names.
    func versionCommand(for design: Design, newID: UUID = UUID()) -> [String: Any] {
        var command: [String: Any] = ["cmd": "duplicate_design", "session": design.id.uuidString,
                                      "new_session": newID.uuidString, "name": versionName(for: design)]
        if let project = project(of: design) { command["project"] = project.path }
        if let file = design.file { command["file"] = file }
        return command
    }

    /// File > New Version and the sidebar's: ask the bridge for the copy.
    func newVersion(of id: Design.ID) {
        guard let design = designs.first(where: { $0.id == id }) else { return }
        guard canMakeVersion(of: design) else {
            composerNotice = design.file == nil
                ? "\(design.name) has no part saved yet, so there is nothing to make a version of."
                : "\(design.name) is still running. Stop it first, or wait for it to finish."
            return
        }
        pendingVersionOpen.insert(id)
        bridge.send(versionCommand(for: design))
    }

    /// The answer to New Version, or the lead's `version`: the copy, as a new
    /// design beside the one at *i*, carrying its conversation's context, its
    /// parameters and its part as it stands (a copy of the mesh, so each keeps
    /// its own). A refusal is said in the design it was asked of.
    func takeVersion(_ e: [String: Any], from i: Int) {
        let source = designs[i]
        let asked = pendingVersionOpen.remove(source.id) != nil
        guard e["ok"] as? Bool != false, let sid = e["new_session"] as? String,
              let newID = UUID(uuidString: sid), let path = e["path"] as? String else {
            if let text = e["message"] as? String, !text.isEmpty {
                designs[i].items.append(Item(kind: .notice, text: text))
            }
            return
        }
        guard index(of: newID) == nil else { return }
        let name = (e["name"] as? String).flatMap { $0.isEmpty ? nil : $0 } ?? versionName(for: source)
        var version = Design(name: name)
        version.id = newID
        version.named = true
        version.projectID = source.projectID
        version.file = path
        version.history = source.history
        version.parameters = source.parameters
        version.parts = source.parts
        version.items = [Item(kind: .notice, text: "A version of \(source.name), from its part as it "
                              + "stood at \(Date.now.formatted(date: .abbreviated, time: .shortened)).")]
        if let render = copiedRender(of: source, for: newID) { version.items.append(render) }
        if e["by"] as? String == "lead" {
            designs[i].items.append(Item(kind: .notice, text: "Kept the part as it stood as \(name)."))
        }
        // Appended, never inserted: the caller still holds the source's index.
        designs.append(version)
        if asked { selection = newID }
        scheduleSave()
    }

    /// The source's latest part, copied under the version's own name, so
    /// neither design's next mesh deletes the other's file.
    private func copiedRender(of source: Design, for id: UUID) -> Item? {
        guard let item = source.latestRenderItem else { return nil }
        func copy(_ path: String?, _ suffix: String) -> String? {
            guard let path, FileManager.default.fileExists(atPath: path) else { return nil }
            let dest = rendersFolder.appendingPathComponent(
                "\(id.uuidString)-0-\(Int(Date.now.timeIntervalSince1970 * 1000))-\(UUID().uuidString.prefix(6))\(suffix)")
            do {
                try FileManager.default.copyItem(at: URL(fileURLWithPath: path), to: dest)
            } catch {
                return nil
            }
            return dest.path
        }
        let mesh = copy(item.mesh, ".mesh.json")
        let image = copy(item.image, ".png")
        guard mesh != nil || image != nil else { return nil }
        return Item(kind: .render, image: image, mesh: mesh, at: item.at ?? .now)
    }

    /// The hand edit that removes one body (`hand_edit.remove`).
    func removeBodyCommand(in design: Design, body: String) -> [String: Any] {
        var command: [String: Any] = ["cmd": "hand_edit", "session": design.id.uuidString,
                                      "kind": "remove", "body": body]
        if let project = project(of: design) { command["project"] = project.path }
        return command
    }

    func removeBody(in design: Design, body: String) {
        guard busySession == nil else {
            composerNotice = busyMessageText
            return
        }
        bridge.send(removeBodyCommand(in: design, body: body))
    }

    /// The part's right-click menu: the body under the pointer, then the view.
    func partMenu(for design: Design, body: String?, bodies: Int) -> [PartMenuItem] {
        var items: [PartMenuItem] = []
        if let body, bodies > 1 {
            items.append(PartMenuItem(title: "Remove “\(body)”", enabled: busySession == nil) { [weak self] in
                self?.removeBody(in: design, body: body)
            })
            items.append(.separator)
        }
        items.append(PartMenuItem(title: "New Version", enabled: canMakeVersion(of: design)) { [weak self] in
            self?.newVersion(of: design.id)
        })
        if let project = project(of: design) {
            items.append(PartMenuItem(title: "Show All Parts in \(project.name)") { [weak self] in
                self?.overviewProject = project.id
            })
        }
        items.append(.separator)
        items.append(PartMenuItem(title: "Reset View") { [weak self] in self?.resetPartView() })
        if let image = design.latestImagePath {
            items.append(PartMenuItem(title: "Open the Picture in Preview") {
                NSWorkspace.shared.open(URL(fileURLWithPath: image))
            })
        }
        return items
    }

    /// The project All Parts opens on: the selected design's, else the first.
    var overviewTarget: Project? {
        if let design = selected, let project = project(of: design) { return project }
        return orderedProjects.first
    }

    func openOverview() {
        overviewProject = overviewTarget?.id
    }
}
