import Foundation

// MARK: - The board, in the app
//
// What the model does with the board: which is current, how its window is
// asked for, how sketches made before the board joined it, and how it travels
// with a message. The data is `Board.swift`, the pixels `BoardRender.swift`,
// the pointer rules `BoardEditor.swift` and the window `BoardView.swift`; the
// picture's place among the other pictures a message can carry is
// `reference(forDesignAt:)` in `CanvasModel.swift`.

/// Whose boards a board window shows: a project's. Boards belong to the
/// project, not to one chat (PROJECT_WORKSPACE.md, 1), so every chat in it
/// sees the same boards and can `@` any of them. A window's value, so it is
/// Codable and survives a relaunch.
struct BoardTarget: Codable, Hashable {
    var project: Project.ID
}

/// Which chat a board is attached to: a design's, or the new-design screen's.
/// The attached board is the one the chip over the message box shows and the
/// one each message carries as a picture.
enum BoardChat: Hashable {
    case design(Design.ID)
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
        object["number"] = nil
        object["name"] = nil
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

/// One board in the window's tab strip or its list of boards.
struct BoardTab: Identifiable, Equatable {
    var number: Int
    var title: String
    var isActive: Bool
    /// Shown as a tab: the user has not closed it.
    var isOpen: Bool
    var id: Int { number }
}

extension AppModel {
    func projectIndex(_ id: Project.ID) -> Int? { projects.firstIndex { $0.id == id } }

    // MARK: which board a chat has

    /// The chat the message box on screen is about.
    var currentChat: BoardChat? {
        if let design = selected { return design.imported ? nil : .design(design.id) }
        return selection == nil ? .draft : nil
    }

    /// The project a chat's boards come from.
    func project(of chat: BoardChat) -> Project.ID? {
        switch chat {
        case .draft: draftProjectValue?.id
        case .design(let id): index(of: id).flatMap { designs[$0].projectID }
        }
    }

    /// The number of the board *chat* is attached to, if any.
    func attachedNumber(of chat: BoardChat) -> Int? {
        switch chat {
        case .draft: draftBoardNumber
        case .design(let id): index(of: id).flatMap { designs[$0].boardNumber }
        }
    }

    private func attach(_ number: Int?, to chat: BoardChat) {
        switch chat {
        case .draft: draftBoardNumber = number
        case .design(let id):
            guard let i = index(of: id), designs[i].boardNumber != number else { return }
            designs[i].boardNumber = number
            scheduleSave()
        }
    }

    /// The board *chat* is attached to, with nothing on it or not.
    func attachedBoard(of chat: BoardChat) -> Board? {
        guard let number = attachedNumber(of: chat), let project = project(of: chat) else { return nil }
        return board(number, in: BoardTarget(project: project))
    }

    /// The board of the chat on screen, for the chip over the message box. Nil
    /// while it has nothing on it: there is then nothing to send or to show.
    var currentBoard: Board? {
        guard let chat = currentChat, let board = attachedBoard(of: chat), !board.isBlank else { return nil }
        return board
    }

    /// Which project's boards the board button opens.
    var currentBoardTarget: BoardTarget? {
        currentChat.flatMap { project(of: $0) }.map(BoardTarget.init)
    }

    // MARK: a project's boards

    func boards(in target: BoardTarget) -> [Board] {
        (projectIndex(target.project).flatMap { projects[$0].boards } ?? []).sorted { $0.number < $1.number }
    }

    func board(_ number: Int, in target: BoardTarget) -> Board? {
        boards(in: target).first { $0.number == number }
    }

    /// The board the window shows, if the project has one open.
    func activeNumber(in target: BoardTarget) -> Int? {
        guard let p = projectIndex(target.project) else { return nil }
        let open = openNumbers(in: target)
        if let active = projects[p].activeBoard, open.contains(active) { return active }
        return open.first
    }

    /// The tabs, in the order the user left them.
    func openNumbers(in target: BoardTarget) -> [Int] {
        guard let p = projectIndex(target.project) else { return [] }
        let numbers = Set((projects[p].boards ?? []).map(\.number))
        return (projects[p].openBoards ?? []).filter { numbers.contains($0) }
    }

    /// The window's tabs, in order.
    func boardTabs(for target: BoardTarget) -> [BoardTab] {
        let active = activeNumber(in: target)
        let all = boards(in: target)
        return openNumbers(in: target).compactMap { n in
            all.first { $0.number == n }.map { BoardTab(number: n, title: $0.displayName, isActive: n == active, isOpen: true) }
        }
    }

    /// Every board of the project, open or not, by number: the window's list
    /// and what `@` offers.
    func allBoardTabs(for target: BoardTarget) -> [BoardTab] {
        let active = activeNumber(in: target)
        let open = Set(openNumbers(in: target))
        return boards(in: target).map {
            BoardTab(number: $0.number, title: $0.displayName, isActive: $0.number == active, isOpen: open.contains($0.number))
        }
    }

    private func updateProject(_ target: BoardTarget, _ change: (inout Project) -> Void) {
        guard let p = projectIndex(target.project) else { return }
        var project = projects[p]
        change(&project)
        guard project != projects[p] else { return }
        projects[p] = project
        scheduleSave()
    }

    /// A new, empty board, numbered after the highest there is, open as the
    /// last tab and shown. Nil when the project is gone.
    @discardableResult
    func newBoard(for target: BoardTarget) -> Int? {
        guard projectIndex(target.project) != nil else { return nil }
        let number = (boards(in: target).map(\.number).max() ?? 0) + 1
        updateProject(target) { project in
            project.boards = (project.boards ?? []) + [Board(number: number)]
            project.openBoards = (project.openBoards ?? []) + [number]
            project.activeBoard = number
        }
        followActive(target)
        return number
    }

    /// The board the window shows, made when the project has none open.
    @discardableResult
    func ensureActiveBoard(for target: BoardTarget) -> Int? {
        activeNumber(in: target) ?? newBoard(for: target)
    }

    /// Keep *board*'s contents as board *number*'s: without the views nobody
    /// drew in. Its name and number are the model's, not the editor's, so a
    /// rename is not undone by an edit made after it.
    func store(_ board: Board, number: Int, for target: BoardTarget) {
        updateProject(target) { project in
            guard let i = project.boards?.firstIndex(where: { $0.number == number }) else { return }
            var kept = board.withoutEmptyViews
            kept.number = number
            kept.name = project.boards?[i].name
            if project.boards?[i] != kept { project.boards?[i] = kept }
        }
    }

    /// Name a board; an empty name goes back to "Board <n>".
    func renameBoard(_ number: Int, to name: String, for target: BoardTarget) {
        let typed = name.trimmingCharacters(in: .whitespacesAndNewlines)
        updateProject(target) { project in
            guard let i = project.boards?.firstIndex(where: { $0.number == number }) else { return }
            project.boards?[i].name = typed.isEmpty ? nil : String(typed.prefix(60))
        }
    }

    /// Show board *number*, opening its tab again when it was closed.
    func switchBoard(to number: Int, for target: BoardTarget) {
        guard board(number, in: target) != nil else { return }
        updateProject(target) { project in
            if !(project.openBoards ?? []).contains(number) {
                project.openBoards = (project.openBoards ?? []) + [number]
            }
            project.activeBoard = number
        }
        followActive(target)
    }

    /// Close a tab: the board stays in the project (`@` and the list of boards
    /// still reach it). The tab beside it is shown, as in a browser. False
    /// when it was the last tab, so the window closes.
    @discardableResult
    func closeTab(_ number: Int, for target: BoardTarget) -> Bool {
        let open = openNumbers(in: target)
        guard let at = open.firstIndex(of: number) else { return !open.isEmpty }
        var rest = open
        rest.remove(at: at)
        let wasActive = activeNumber(in: target) == number
        updateProject(target) { project in
            project.openBoards = rest
            if wasActive, !rest.isEmpty { project.activeBoard = rest[min(at, rest.count - 1)] }
        }
        if wasActive { followActive(target) }
        return !rest.isEmpty
    }

    /// Delete a board for good: its tab closes and no chat stays attached to
    /// it. False when no tab is left open.
    @discardableResult
    func deleteBoard(_ number: Int, for target: BoardTarget) -> Bool {
        let left = closeTab(number, for: target)
        updateProject(target) { project in
            project.boards?.removeAll { $0.number == number }
            if project.activeBoard == number { project.activeBoard = nil }
        }
        for i in designs.indices where designs[i].projectID == target.project && designs[i].boardNumber == number {
            designs[i].boardNumber = nil
        }
        if draftProjectValue?.id == target.project, draftBoardNumber == number { draftBoardNumber = nil }
        scheduleSave()
        return left
    }

    /// Move a tab to *index* (a drag in the strip).
    func moveTab(_ number: Int, to index: Int, for target: BoardTarget) {
        var open = openNumbers(in: target)
        guard let from = open.firstIndex(of: number) else { return }
        open.remove(at: from)
        open.insert(number, at: max(0, min(index, open.count)))
        updateProject(target) { $0.openBoards = open }
    }

    /// What the window leaves behind when it closes: boards nobody drew on
    /// or named are not kept, so opening the board and closing it changes
    /// nothing.
    func pruneBlankBoards(for target: BoardTarget) {
        let blank = boards(in: target).filter { $0.isBlank && $0.name == nil }.map(\.number)
        guard !blank.isEmpty else { return }
        updateProject(target) { project in
            project.boards?.removeAll { blank.contains($0.number) }
            project.openBoards = project.openBoards?.filter { !blank.contains($0) }
            if let active = project.activeBoard, blank.contains(active) { project.activeBoard = nil }
        }
        for i in designs.indices where designs[i].projectID == target.project {
            if let n = designs[i].boardNumber, blank.contains(n) { designs[i].boardNumber = nil }
        }
        if draftProjectValue?.id == target.project, let n = draftBoardNumber, blank.contains(n) { draftBoardNumber = nil }
    }

    /// The chat on screen follows the board shown in its project's window, as
    /// a chat's board did before boards were the project's.
    private func followActive(_ target: BoardTarget) {
        guard let chat = currentChat, project(of: chat) == target.project,
              let number = activeNumber(in: target) else { return }
        attach(number, to: chat)
    }

    // MARK: sketches and the board button

    /// Bring the sketches made before the board (`canvases`) onto *chat*'s
    /// board, once, so there is one surface to draw on. A chat with no board
    /// gets one.
    func absorbSketches(for chat: BoardChat) {
        let canvases: [CanvasDocument]
        switch chat {
        case .draft: canvases = draftCanvases
        case .design(let id): canvases = index(of: id).flatMap { designs[$0].canvases } ?? []
        }
        guard canvases.contains(where: { $0.mode == .sketch && !$0.isBlank }),
              let project = project(of: chat) else { return }
        let target = BoardTarget(project: project)
        let number = attachedNumber(of: chat).flatMap { board($0, in: target) != nil ? $0 : nil }
            ?? newBoard(for: target)
        guard let number else { return }
        attach(number, to: chat)
        let (absorbed, rest) = Board.absorbing(canvases, into: board(number, in: target))
        guard rest.count != canvases.count, let absorbed else { return }
        store(absorbed, number: number, for: target)
        switch chat {
        case .draft: draftCanvases = rest
        case .design(let id):
            guard let i = index(of: id) else { return }
            designs[i].canvases = rest.isEmpty ? nil : rest
            scheduleSave()
        }
    }

    /// The board's window (the composer's board button, its chip, Design >
    /// Open Board), showing the chat's own board, or giving the chat the one
    /// the window shows. One reference at a time: not while a photo is attached.
    func openBoard() {
        guard let chat = currentChat, let target = currentBoardTarget else { return }
        if currentAttachment != nil {
            composerNotice = "Remove the reference photo first — a design takes one reference at a time."
            return
        }
        composerNotice = nil
        absorbSketches(for: chat)
        if let number = attachedNumber(of: chat), board(number, in: target) != nil {
            switchBoard(to: number, for: target)
        } else {
            ensureActiveBoard(for: target)
            followActive(target)
        }
        boardRequest = BoardRequest(target: target)
    }

    /// Take the board off the message (the chip's x). The board itself stays
    /// in the project.
    func removeBoard() {
        guard let chat = currentChat else { return }
        attach(nil, to: chat)
    }

    /// Boards kept on designs before boards were the project's: each goes to
    /// its design's project, named after the design, and the design stays
    /// attached to it. Once; a design with no project keeps its board.
    func adoptDesignBoards() {
        for i in designs.indices {
            guard let legacy = designs[i].board, let project = designs[i].projectID,
                  projectIndex(project) != nil else { continue }
            designs[i].board = nil
            guard !legacy.isBlank else { continue }
            let target = BoardTarget(project: project)
            let number = (boards(in: target).map(\.number).max() ?? 0) + 1
            var moved = legacy
            moved.number = number
            moved.name = designs[i].name
            updateProject(target) { p in
                p.boards = (p.boards ?? []) + [moved]
                p.openBoards = (p.openBoards ?? []) + [number]
            }
            designs[i].boardNumber = number
            scheduleSave()
        }
    }

    /// What a file picked with the composer's + is: a picture becomes the
    /// reference photo; a file or folder inside the design's project goes into
    /// the sentence as a pill (`mentions.py` reads project files only, and only
    /// from inside the project); anything else is refused with a sentence.
    func picked(_ url: URL) -> PickedAttachment {
        if BoardPhotos.isImage(url) { return .photo(url.path) }
        guard let project = composerProject, project.exists else {
            return .refused("Intuition CAD can read a file only from the design's project folder, and this design "
                            + "has none. Add the folder as a project, then attach the file from it.")
        }
        let root = project.url.standardizedFileURL.resolvingSymlinksInPath().path
        let path = url.standardizedFileURL.resolvingSymlinksInPath().path
        guard path.hasPrefix(root + "/") else {
            return .refused("Intuition CAD can read a file only from the design's project folder (\(project.name)). "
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
