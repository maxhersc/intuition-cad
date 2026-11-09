import AppKit
import Foundation
import SceneKit

// The parts library, as the Library page shows it (`library_page.py` shapes
// it; this only holds and filters what the bridge sends). Every number in it
// came from a page that states it, and the page is listed beside the number.

/// One entry: one size of one kind of part.
struct LibraryItem: Identifiable, Equatable, Hashable {
    var id: String
    var name: String
    /// What tells it from the other sizes in its group ("M3"); "" on its own.
    var label: String
    var status: String
    /// Whether the library defines a solid, so it can be drawn in 3-D.
    var solid: Bool
    /// From the user's own library: added through Athena.
    var mine: Bool
    var aliases: [String]

    var proposed: Bool { status == "proposed" }
}

/// One kind of part, with its sizes, or one entry on its own.
struct LibraryGroup: Identifiable, Equatable, Hashable {
    var id: String
    var title: String
    var items: [LibraryItem]

    var sized: Bool { items.count > 1 }
    /// The size shown when nothing else is chosen: the middle one, which reads
    /// as the kind of part better than the smallest.
    var standard: LibraryItem { items[items.count / 2] }
    var mine: Bool { items.contains(where: \.mine) }
}

struct LibraryCategory: Identifiable, Equatable {
    var id: String
    var label: String
    var groups: [LibraryGroup]
}

/// One number of an entry, with where it came from.
struct LibraryParam: Identifiable, Equatable {
    var name: String
    var value: Double
    var unit: String
    var status: String
    var formula: String?
    var tol: [Double]?
    var sources: [LibrarySource]
    var id: String { name }
}

struct LibrarySource: Identifiable, Equatable, Hashable {
    var id: String
    var title: String
    var publisher: String
    var url: String
    var kind: String
    var retrieved: String
}

/// An entry as the detail pane shows it.
struct LibraryDetail: Equatable {
    var id: String
    var name: String
    var status: String
    var solid: Bool
    var mine: Bool
    var categoryLabel: String
    var revision: String
    var aliases: [String]
    var frame: String
    var notes: String
    var params: [LibraryParam]
    var interfaces: [String]
    var sources: [LibrarySource]
    var previewLengthMM: Double?
}

@Observable
final class LibraryStore {
    var categories: [LibraryCategory] = []
    var count = 0
    /// Loaded once the bridge has answered `library`.
    var loaded = false
    var search = ""
    /// The group open in the detail pane, and which of its sizes.
    var openGroup: LibraryGroup.ID?
    var openItem: LibraryItem.ID?
    var details: [String: LibraryDetail] = [:]
    /// Each entry's preview mesh, once built; a reason when it could not be.
    var meshes: [String: String] = [:]
    var meshProblems: [String: String] = [:]
    /// Entries whose preview has been asked for, so it is asked for once.
    @ObservationIgnored var meshAsked: Set<String> = []

    /// A new item being made (`library_add`): what was asked, and each step.
    var adding: String?
    var progress = ""
    /// What became of the last one: its words, and whether it was added.
    var outcome: (ok: Bool, text: String)?
    /// The add box is open.
    var composing = false

    // MARK: Reading the bridge's events

    func takeCatalogue(_ e: [String: Any]) {
        count = e["count"] as? Int ?? 0
        categories = (e["categories"] as? [[String: Any]] ?? []).map { c in
            LibraryCategory(
                id: c["name"] as? String ?? "",
                label: c["label"] as? String ?? "",
                groups: (c["groups"] as? [[String: Any]] ?? []).compactMap(Self.group))
        }
        loaded = true
        if let open = openGroup, group(open) == nil {
            openGroup = nil
            openItem = nil
        }
    }

    static func group(_ g: [String: Any]) -> LibraryGroup? {
        let items = (g["items"] as? [[String: Any]] ?? []).map { i in
            LibraryItem(id: i["id"] as? String ?? "", name: i["name"] as? String ?? "",
                        label: i["label"] as? String ?? "", status: i["status"] as? String ?? "active",
                        solid: i["solid"] as? Bool ?? false, mine: i["mine"] as? Bool ?? false,
                        aliases: i["aliases"] as? [String] ?? [])
        }
        guard !items.isEmpty else { return nil }
        return LibraryGroup(id: g["key"] as? String ?? items[0].id,
                            title: g["title"] as? String ?? items[0].name, items: items)
    }

    func takeDetail(_ e: [String: Any]) {
        guard e["ok"] as? Bool == true, let raw = e["item"] as? [String: Any],
              let id = raw["id"] as? String else { return }
        details[id] = Self.detail(raw)
    }

    static func detail(_ raw: [String: Any]) -> LibraryDetail {
        func source(_ s: [String: Any]) -> LibrarySource {
            LibrarySource(id: s["id"] as? String ?? "", title: s["title"] as? String ?? "",
                          publisher: s["publisher"] as? String ?? "", url: s["url"] as? String ?? "",
                          kind: s["kind"] as? String ?? "", retrieved: s["retrieved"] as? String ?? "")
        }
        let params = (raw["params"] as? [[String: Any]] ?? []).map { p in
            LibraryParam(name: p["name"] as? String ?? "",
                         value: (p["value"] as? NSNumber)?.doubleValue ?? .nan,
                         unit: p["unit"] as? String ?? "",
                         status: p["status"] as? String ?? "",
                         formula: p["formula"] as? String,
                         tol: (p["tol"] as? [NSNumber])?.map(\.doubleValue),
                         sources: (p["sources"] as? [[String: Any]] ?? []).map(source))
        }
        return LibraryDetail(
            id: raw["id"] as? String ?? "", name: raw["name"] as? String ?? "",
            status: raw["status"] as? String ?? "", solid: raw["solid"] as? Bool ?? false,
            mine: raw["mine"] as? Bool ?? false,
            categoryLabel: raw["category_label"] as? String ?? "",
            revision: raw["revision"] as? String ?? "", aliases: raw["aliases"] as? [String] ?? [],
            frame: raw["frame"] as? String ?? "", notes: raw["notes"] as? String ?? "",
            params: params,
            interfaces: (raw["interfaces"] as? [[String: Any]] ?? []).map {
                [$0["name"] as? String ?? "", $0["kind"] as? String ?? ""]
                    .filter { !$0.isEmpty }.joined(separator: ", ")
            },
            sources: (raw["sources"] as? [[String: Any]] ?? []).map(source),
            previewLengthMM: (raw["preview_length_mm"] as? NSNumber)?.doubleValue)
    }

    func takeMesh(_ e: [String: Any]) {
        guard let id = e["id"] as? String else { return }
        if e["ok"] as? Bool == true, let path = e["path"] as? String {
            meshes[id] = path
            meshProblems[id] = nil
        } else {
            meshProblems[id] = e["message"] as? String ?? "No preview."
        }
    }

    func takeProgress(_ e: [String: Any]) {
        if adding == nil { adding = e["description"] as? String ?? "" }
        progress = e["text"] as? String ?? progress
    }

    /// The answer to `library_add`. A new item opens in the detail pane.
    func takeAdded(_ e: [String: Any]) {
        adding = nil
        progress = ""
        let ok = e["ok"] as? Bool ?? false
        outcome = (ok, e["message"] as? String ?? "")
        if ok, let id = e["id"] as? String, !id.isEmpty {
            search = ""
            pendingOpen = id
        }
    }

    /// An entry to open as soon as the catalogue that holds it arrives.
    @ObservationIgnored var pendingOpen: String?

    func openPending() {
        guard let id = pendingOpen, let group = group(containing: id) else { return }
        pendingOpen = nil
        openGroup = group.id
        openItem = id
    }

    // MARK: Looking things up

    func group(_ id: LibraryGroup.ID) -> LibraryGroup? {
        for c in categories { if let g = c.groups.first(where: { $0.id == id }) { return g } }
        return nil
    }

    func group(containing item: LibraryItem.ID) -> LibraryGroup? {
        for c in categories {
            if let g = c.groups.first(where: { $0.items.contains { $0.id == item } }) { return g }
        }
        return nil
    }

    /// The categories with only the groups the search finds. Every word must
    /// match a group's title, or one size's name, label or other names; a
    /// group found by one size shows only the sizes that match.
    ///
    /// Whole words win: when anything matches every word whole ("pi" is the
    /// Pi), only those are shown, not the pins and pillow blocks that merely
    /// start with it. Failing that, words that start with what was typed
    /// ("bear"), and failing that, anywhere in a word.
    var filtered: [LibraryCategory] { Self.filter(categories, by: search) }

    enum Match: CaseIterable { case whole, start, anywhere }

    /// The words of *text* as the search compares them: letters and digits,
    /// with the marks a part number is written with ("M2.5", "608-2RS", "#4-40").
    static func tokens(_ text: String) -> [String] {
        let keep = CharacterSet.alphanumerics.union(CharacterSet(charactersIn: ".-#/"))
        return text.lowercased().components(separatedBy: keep.inverted)
            .map { $0.trimmingCharacters(in: CharacterSet(charactersIn: ".-")) }
            .filter { !$0.isEmpty }
    }

    static func filter(_ categories: [LibraryCategory], by search: String) -> [LibraryCategory] {
        let words = tokens(search)
        guard !words.isEmpty else { return categories }
        for match in Match.allCases {
            let found = filter(categories, words: words, match: match)
            if !found.isEmpty { return found }
        }
        return []
    }

    static func filter(_ categories: [LibraryCategory], words: [String], match: Match) -> [LibraryCategory] {
        func matches(_ haystack: String) -> Bool {
            let have = tokens(haystack)
            return words.allSatisfy { word in
                switch match {
                case .whole: have.contains(word)
                case .start: have.contains { $0.hasPrefix(word) }
                case .anywhere: have.contains { $0.contains(word) }
                }
            }
        }
        return categories.compactMap { c in
            let groups: [LibraryGroup] = c.groups.compactMap { g in
                if matches(g.title + " " + c.label) { return g }
                let sizes = g.items.filter {
                    matches(([g.title, c.label, $0.name, $0.label] + $0.aliases).joined(separator: " "))
                }
                guard !sizes.isEmpty else { return nil }
                var narrowed = g
                narrowed.items = sizes
                return narrowed
            }
            return groups.isEmpty ? nil : LibraryCategory(id: c.id, label: c.label, groups: groups)
        }
    }

    var shownCount: Int { filtered.reduce(0) { $0 + $1.groups.reduce(0) { $0 + $1.items.count } } }

    // MARK: Pictures of the parts

    @ObservationIgnored private var thumbnails: [String: NSImage] = [:]

    /// A small picture of the part in *path*, drawn once and kept.
    func thumbnail(path: String, side: CGFloat) -> NSImage? {
        let key = "\(path)@\(Int(side))"
        if let hit = thumbnails[key] { return hit }
        // Read here, not through `PartMesh.cached`: that keeps the last few
        // meshes for the part on screen, and a page of thumbnails would push
        // the design's own out of it.
        guard let bodies = PartMesh.load(path: path) else { return nil }
        let image = Self.render(bodies, side: side)
        thumbnails[key] = image
        return image
    }

    /// The part on a clear ground, from the review pictures' direction.
    static func render(_ bodies: [PartBody], side: CGFloat) -> NSImage? {
        let scene = PartMesh.scene(bodies)
        scene.background.contents = NSColor.clear
        let renderer = SCNRenderer(device: MTLCreateSystemDefaultDevice(), options: nil)
        renderer.scene = scene
        renderer.pointOfView = scene.rootNode.childNode(withName: "camera", recursively: false)
        let scale = NSScreen.main?.backingScaleFactor ?? 2
        let image = renderer.snapshot(atTime: 0, with: CGSize(width: side * scale, height: side * scale),
                                      antialiasingMode: .multisampling4X)
        image.size = NSSize(width: side, height: side)
        return image
    }
}

/// What `/part` in the message box asks for: a new item in the library.
enum PartCommand {
    static let name = "/part"

    /// The description after `/part`, or nil when *text* is not the command.
    /// `/part` alone is the command with nothing to add: "".
    static func description(in text: String) -> String? {
        let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard trimmed.lowercased().hasPrefix(name) else { return nil }
        let rest = trimmed.dropFirst(name.count)
        guard rest.isEmpty || rest.first!.isWhitespace else { return nil }
        return rest.trimmingCharacters(in: .whitespacesAndNewlines)
    }
}
