import Foundation

// MARK: - The board, in the app
//
// What the model does with the board: which is current, how its window is
// asked for, how sketches made before the board joined it, and how it travels
// with a message. The data is `Board.swift`, the pixels `BoardRender.swift`,
// the pointer rules `BoardEditor.swift` and the window `BoardView.swift`; the
// picture's place among the other pictures a message can carry is
// `reference(forDesignAt:)` in `CanvasModel.swift`.

/// Whose board a board window shows: a design's, or the one being drafted on
/// the new-design screen. A window's value, so it is Codable and survives a
/// relaunch.
enum BoardTarget: Codable, Hashable {
    case design(UUID)
    case draft
}

/// A board window asked for. It opens with the cursor as the tool and nothing
/// added: what goes on the board is the user's choice.
struct BoardRequest: Identifiable, Equatable {
    let id = UUID()
    var target: BoardTarget
}

extension Board {
    /// The board as `gui_bridge.py` takes it (`input.board`, the JSON of
    /// CANVAS_BOARD.md section 3): the keys `Board` encodes, without a view's
    /// strokes (they are in the picture; the words say only which view it is),
    /// no photo bytes and no history. What is WRITTEN in a view does go as
    /// words: its text boxes (`texts`) and its dimensions (`dimensions`, each
    /// the value the user gave, and what it measures on the part as built when
    /// the view has a scale). Nil for a blank board, which sends nothing.
    var wire: [String: Any]? {
        guard !isBlank, let data = try? JSONEncoder().encode(self),
              var object = try? JSONSerialization.jsonObject(with: data) as? [String: Any]
        else { return nil }
        if let items = object["items"] as? [[String: Any]] {
            object["items"] = zip(items, self.items).map { item, source in
                var item = item
                item["sketch"] = nil
                item["model"] = nil
                if let sketch = source.sketch {
                    let texts = sketch.elements.filter { $0.kind == .text }
                        .map { $0.text.trimmingCharacters(in: .whitespacesAndNewlines) }.filter { !$0.isEmpty }
                    let dimensions = sketch.elements.filter { $0.kind == .dimension }.map { element -> [String: Any] in
                        var entry: [String: Any] = ["text": element.text.trimmingCharacters(in: .whitespacesAndNewlines)]
                        if let mm = element.measuredMillimetres(sketch.millimetresPerPoint) {
                            entry["measured_mm"] = (mm * 10).rounded() / 10
                        }
                        if element.isOblique, let angle = element.dimensionAngle {
                            entry["angle_deg"] = (angle * 10).rounded() / 10
                        }
                        return entry
                    }
                    if !texts.isEmpty { item["texts"] = texts }
                    if !dimensions.isEmpty { item["dimensions"] = dimensions }
                    let linked = Self.linkedEntries(sketch.elements)
                    if !linked.isEmpty { item["linked"] = linked }
                }
                return item
            }
        }
        return object
    }

    /// The parts linked in a view, one entry per name and fill: the part's
    /// name (empty for marks drawn as lines that are not linked to anything),
    /// `style` "fill" or "lines" (internal), the kinds of mark and how many.
    /// Marks with one name are one part, here and in every other view; the
    /// agent is told so.
    static func linkedEntries(_ elements: [CanvasElement]) -> [[String: Any]] {
        struct Key: Hashable { var part: String; var style: String }
        var groups: [Key: [CanvasElement.Kind]] = [:]
        var order: [Key] = []
        for element in elements where element.partName != nil || element.isInternal {
            let key = Key(part: element.partName ?? "", style: (element.fill ?? .filled).rawValue)
            if groups[key] == nil { order.append(key) }
            groups[key, default: []].append(element.kind)
        }
        return order.map { key in
            let kinds = groups[key] ?? []
            return ["part": key.part, "style": key.style,
                    "marks": Array(Set(kinds.map(\.rawValue))).sorted(), "count": kinds.count]
        }
    }

    /// What the composer's chip says: "2 views, 3 notes, 1 photo".
    var summary: String {
        func count(_ n: Int, _ one: String) -> String? {
            n == 0 ? nil : "\(n) \(one)\(n == 1 ? "" : "s")"
        }
        let parts = [count(items.filter(\.isModel).count, "model"),
                     count(items.filter { $0.isView && !$0.isModel }.count, "view"),
                     count(items.filter { $0.kind == .note }.count, "note"),
                     count(items.filter { $0.kind == .photo }.count, "photo"),
                     count(items.filter(\.isSection).count, "section"),
                     count(items.filter(\.isComment).count, "comment"),
                     count(links.count, "line")].compactMap { $0 }
        return parts.isEmpty ? "Empty" : parts.joined(separator: ", ")
    }

    /// *canvases*' sketches taken onto the board as views, in a row to the right
    /// of what is there (or from the origin), in their order. The canvases left
    /// over (annotations, which are spent by being sent) come back separately.
    /// A sketch the board has no room for stays a canvas, so nothing is lost.
    static func absorbing(_ canvases: [CanvasDocument], into board: Board?)
        -> (board: Board?, canvases: [CanvasDocument]) {
        let sketches = canvases.filter { $0.mode == .sketch && !$0.isBlank }
        guard !sketches.isEmpty else { return (board, canvases) }
        var next = board ?? Board()
        var x = next.clip.map { $0.maxX + BoardEditor.viewGap - Board.margin } ?? 0
        let y = next.items.filter(\.isView).map(\.y).min() ?? next.clip.map { $0.minY + Board.margin } ?? 0
        var kept: Set<UUID> = []
        for (n, sketch) in sketches.enumerated() {
            // Half the page's size: a canvas page is 800 wide, a view 400.
            let size = CGSize(width: sketch.width / 2, height: sketch.height / 2)
            let title = sketch.title.trimmingCharacters(in: .whitespacesAndNewlines)
            var view = BoardItem.view(title.isEmpty ? "View \(n + 1)" : title,
                                      at: CGPoint(x: x, y: y), size: size)
            view.sketch = sketch
            view.canvas = sketch.id.uuidString
            guard next.add(view) else { continue }
            kept.insert(sketch.id)
            x += size.width + BoardEditor.viewGap
        }
        return (next, canvases.filter { !kept.contains($0.id) })
    }
}

extension AppModel {
    /// The board of the design on screen, or of the one being drafted.
    var currentBoard: Board? {
        selected?.board ?? (selection == nil ? draftBoard : nil)
    }

    /// Which board the composer on screen is about.
    var currentBoardTarget: BoardTarget? {
        if let design = selected { return design.imported ? nil : .design(design.id) }
        return selection == nil ? .draft : nil
    }

    func board(for target: BoardTarget) -> Board? {
        switch target {
        case .draft: draftBoard
        case .design(let id): index(of: id).flatMap { designs[$0].board }
        }
    }

    /// Keep *board* as *target*'s: without the views nobody drew in, and as
    /// nothing at all when nothing is left (so opening a board and closing it
    /// again changes nothing).
    func store(_ board: Board, for target: BoardTarget) {
        let kept = board.withoutEmptyViews
        let value = kept.isBlank ? nil : kept
        switch target {
        case .draft:
            guard draftBoard != value else { return }
            draftBoard = value
        case .design(let id):
            guard let i = index(of: id), designs[i].board != value else { return }
            designs[i].board = value
            scheduleSave()
        }
    }

    /// Bring the sketches made before the board (`canvases`) onto *target*'s
    /// board, once, so there is one surface to draw on.
    func absorbSketches(for target: BoardTarget) {
        switch target {
        case .draft:
            let (board, rest) = Board.absorbing(draftCanvases, into: draftBoard)
            draftBoard = board
            draftCanvases = rest
        case .design(let id):
            guard let i = index(of: id) else { return }
            let (board, rest) = Board.absorbing(designs[i].canvases ?? [], into: designs[i].board)
            guard rest.count != (designs[i].canvases ?? []).count else { return }
            designs[i].board = board
            designs[i].canvases = rest.isEmpty ? nil : rest
            scheduleSave()
        }
    }

    /// The board's window (the composer's board button, its chip, Design >
    /// Open Board). One reference at a time: not while a photo is attached.
    func openBoard() {
        guard let target = currentBoardTarget else { return }
        if currentAttachment != nil {
            composerNotice = "Remove the reference photo first — a design takes one reference at a time."
            return
        }
        composerNotice = nil
        absorbSketches(for: target)
        boardRequest = BoardRequest(target: target)
    }

    func removeBoard() {
        guard let target = currentBoardTarget else { return }
        store(Board(), for: target)
    }

    /// What a file picked with the composer's + is: a picture becomes the
    /// reference photo; a file or folder inside the design's project goes into
    /// the sentence as a pill (`mentions.py` reads project files only, and only
    /// from inside the project); anything else is refused with a sentence.
    func picked(_ url: URL) -> PickedAttachment {
        if BoardPhotos.isImage(url) { return .photo(url.path) }
        guard let project = composerProject, project.exists else {
            return .refused("Athena can read a file only from the design's project folder, and this design "
                            + "has none. Add the folder as a project, then attach the file from it.")
        }
        let root = project.url.standardizedFileURL.resolvingSymlinksInPath().path
        let path = url.standardizedFileURL.resolvingSymlinksInPath().path
        guard path.hasPrefix(root + "/") else {
            return .refused("Athena can read a file only from the design's project folder (\(project.name)). "
                            + "Move the file into it, then attach it.")
        }
        var folder: ObjCBool = false
        FileManager.default.fileExists(atPath: path, isDirectory: &folder)
        return .mention(Mention(kind: folder.boolValue ? .folder : .file, name: String(path.dropFirst(root.count + 1))))
    }
}

/// What the composer's + did with a picked file.
enum PickedAttachment: Equatable {
    case photo(String)
    case mention(Mention)
    case refused(String)
}
