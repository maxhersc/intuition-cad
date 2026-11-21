import AppKit
import SwiftUI

// MARK: - What a project shares
//
// PROJECT_WORKSPACE.md, 2 to 5. A chat lives in a project; what the chats
// share is the project's: its boards (`BoardModel.swift`), its components
// (parts a chat designed for the others to design around, `components.py`),
// the parts the chats have built, and its markdown notes. The new-chat screen
// shows them under the message box, before anything is sent; a card puts its
// `@` pill in the message box, a board opens on its tab.
//
// An agent can ask for a chat of its own (`start_chat`): the user is asked in
// the chat it came from, and the new chat is QUEUED here and started when the
// run in progress ends, since the pipeline runs one design at a time.

/// A component as the bridge lists it (`components.card`).
struct ComponentCard: Identifiable, Equatable {
    var id: String
    var name: String
    var summary: String
    var verified: Bool
    var madeIn: Design.ID?
    var madeInName: String
    var size: [Double]
    var hasSolid: Bool

    init?(_ raw: [String: Any]) {
        guard let id = raw["id"] as? String, let name = raw["name"] as? String else { return nil }
        self.id = id
        self.name = name
        summary = raw["summary"] as? String ?? ""
        verified = raw["status"] as? String == "verified"
        madeIn = (raw["made_in"] as? String).flatMap(UUID.init(uuidString:))
        madeInName = raw["made_in_name"] as? String ?? ""
        size = raw["size_mm"] as? [Double] ?? []
        hasSolid = raw["has_solid"] as? Bool ?? false
    }

    /// "68.6 x 53.3 x 1.6 mm".
    var sizeText: String {
        size.count == 3 ? size.map { String(format: "%g", ($0 * 10).rounded() / 10) }.joined(separator: " x ") + " mm" : ""
    }
}

/// A markdown note in the project folder.
struct NoteCard: Identifiable, Equatable {
    var path: String
    var title: String
    var byAgent: Bool
    var id: String { path }

    init?(_ raw: [String: Any]) {
        guard let path = raw["path"] as? String else { return nil }
        self.path = path
        title = raw["title"] as? String ?? (path as NSString).lastPathComponent
        byAgent = raw["by_agent"] as? Bool ?? false
    }
}

struct ProjectWorkspace: Equatable {
    var components: [ComponentCard] = []
    var notes: [NoteCard] = []
}

extension AppModel {
    // MARK: the project's shared things

    /// Ask the bridge what *project* shares; `workspace` answers.
    func requestWorkspace(_ project: Project?) {
        guard let project else { return }
        bridge.send(["cmd": "workspace", "project": project.path])
    }

    func takeWorkspace(_ e: [String: Any]) {
        guard let path = e["project"] as? String else { return }
        workspaces[path] = ProjectWorkspace(
            components: (e["components"] as? [[String: Any]] ?? []).compactMap(ComponentCard.init),
            notes: (e["notes"] as? [[String: Any]] ?? []).compactMap(NoteCard.init))
    }

    func workspace(of project: Project?) -> ProjectWorkspace {
        project.flatMap { workspaces[$0.path] } ?? ProjectWorkspace()
    }

    /// The project's components, as `@` offers them.
    var mentionableComponents: [Mention] {
        workspace(of: composerProject).components.map { Mention(kind: .component, name: $0.name) }
    }

    /// The project's markdown notes, as `@` offers them: by title, each still
    /// the file (`Mention.note`). Never the user's own `ATHENA.md`.
    var mentionableNotes: [Mention] {
        workspace(of: composerProject).notes
            .filter { ($0.path as NSString).lastPathComponent != "ATHENA.md" }
            .map { Mention.note(path: $0.path, title: $0.title) }
    }

    /// The chats of *project* that have built a part, newest first, with the
    /// picture of it (the shelf's Parts).
    func builtParts(in project: Project?) -> [(design: Design, image: String?)] {
        guard let project else { return [] }
        return designs.filter { $0.projectID == project.id && !$0.imported && $0.chatKind != "component" }
            .sorted { $0.updated > $1.updated }
            .compactMap { design in
                guard design.items.contains(where: { $0.mesh != nil || ($0.kind == .render && $0.image != nil) })
                else { return nil }
                let image = design.items.last(where: { $0.kind == .render && $0.image != nil })?.image
                return (design, image.flatMap { FileManager.default.fileExists(atPath: $0) ? $0 : nil })
            }
    }

    /// A run ended: what it published or wrote is listed again.
    func runEnded(_ i: Int) {
        if live { requestWorkspace(project(of: designs[i])) }
    }

    /// Put a pill in the message box (a card on the shelf).
    func mention(_ mention: Mention) {
        pendingMention = mention
    }

    /// Open board *number* of the composer's project in the board window.
    func openProjectBoard(_ number: Int) {
        guard let target = currentBoardTarget else { return }
        switchBoard(to: number, for: target)
        boardRequest = BoardRequest(target: target)
    }

    // MARK: chats an agent asked for

    /// The lead of the chat at *i* asked for a new chat and the user agreed:
    /// make it in the same project, queued. An agent-started chat cannot
    /// start another, so a run cannot fan out.
    func queueChat(from i: Int, _ e: [String: Any]) {
        guard let title = e["title"] as? String, let brief = e["brief"] as? String,
              !title.isEmpty, !brief.isEmpty else { return }
        guard designs[i].startedBy == nil else {
            designs[i].items.append(Item(kind: .notice, text:
                "\(title) was not started: a chat an agent started cannot start another. Start it yourself if you want it."))
            return
        }
        let parent = designs[i].id
        var chat = Design(name: title)
        chat.named = true
        chat.projectID = designs[i].projectID
        chat.chatKind = (e["chat_kind"] as? String) == "component" ? "component" : nil
        chat.startedBy = designs[i].id
        chat.queuedBrief = brief
        chat.status = .queued
        designs.insert(chat, at: 0)
        guard let at = index(of: parent) else { return }
        designs[at].items.append(Item(kind: .notice, text:
            "Started a new chat, \(title)\(chat.chatKind == "component" ? ", to design a component" : ""). It runs when this one is done."))
        scheduleSave()
        if busySession == nil { startQueuedChat() }
    }

    /// Start the oldest queued chat, when nothing is running.
    func startQueuedChat() {
        guard busySession == nil,
              let i = designs.lastIndex(where: { $0.status == .queued && $0.queuedBrief != nil }),
              let brief = designs[i].queuedBrief else { return }
        designs[i].queuedBrief = nil
        start(designIndex: i, text: brief, demo: false)
    }
}

// MARK: - The new-chat screen's shelf

/// What the new-chat screen's drawer holds: the project's parts, boards and
/// notes, as cards in rows. A card's click puts its `@` pill in the box (a
/// board's opens it too, on its tab) and lets the drawer go (`picked`).
struct ProjectShelf: View {
    @Environment(AppModel.self) private var model
    let project: Project
    var picked: () -> Void = {}

    private var target: BoardTarget { BoardTarget(project: project.id) }
    private var boards: [Board] { model.boards(in: target).filter { !$0.isBlank } }
    private var shared: ProjectWorkspace { model.workspace(of: project) }
    private var built: [(design: Design, image: String?)] { model.builtParts(in: project) }

    var body: some View {
        VStack(alignment: .leading, spacing: 22) {
            section("Parts", empty: "Ask for a part you use (a board, a screw, a fan) and it is kept here for every chat.",
                    count: shared.components.count + built.count) {
                ForEach(shared.components) { card in
                    ShelfCard(title: card.name, detail: card.verified ? card.sizeText : "Unverified numbers",
                              symbol: "shippingbox", warning: !card.verified) {
                        model.mention(Mention(kind: .component, name: card.name)); picked()
                    }
                    .help(card.summary.isEmpty ? "Component, made in \(card.madeInName)" : card.summary)
                }
                ForEach(built, id: \.design.id) { part in
                    ShelfCard(title: part.design.name, detail: "From a chat", symbol: "cube",
                              image: part.image) {
                        model.selection = part.design.id; picked()
                    }
                    .help("Open the chat that built it")
                }
            }
            section("Boards", empty: "Boards you make are shared by every chat in the project.", count: boards.count) {
                ForEach(boards, id: \.number) { board in
                    ShelfCard(title: board.displayName, detail: board.summary, symbol: "scribble.variable",
                              board: board) {
                        model.mention(Mention(kind: .board, name: board.displayName)); picked()
                    }
                    .contextMenu {
                        Button("Open Board") { model.openProjectBoard(board.number); picked() }
                        Button("Mention in Message") { model.mention(Mention(kind: .board, name: board.displayName)); picked() }
                    }
                    .help("Click to mention it; right-click to open it")
                }
            }
            section("Notes", empty: "Notes the agents write (style, vision, specs) are kept as markdown in the project.",
                    count: shared.notes.count) {
                ForEach(shared.notes) { note in
                    ShelfCard(title: note.title, detail: note.path, symbol: "doc.text") {
                        model.mention(Mention.note(path: note.path, title: note.title)); picked()
                    }
                    .help(note.byAgent ? "Written by an agent" : note.path)
                }
            }
        }
        .onAppear { model.requestWorkspace(project) }
        .onChange(of: project.id) { model.requestWorkspace(project) }
    }

    @ViewBuilder
    private func section<Cards: View>(_ title: String, empty: String, count: Int,
                                      @ViewBuilder cards: () -> Cards) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 6) {
                Text(title).font(.system(size: 13, weight: .semibold))
                if count > 0 { Text("\(count)").font(.system(size: 12)).foregroundStyle(.tertiary) }
                Spacer()
            }
            if count == 0 {
                Text(empty).font(.system(size: 12.5)).foregroundStyle(.secondary)
            } else {
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack(spacing: 10) { cards() }.padding(.vertical, 2)
                }
            }
        }
    }
}

/// One card on the shelf: a picture (a board's own, a part's latest render)
/// or an icon, a title and a grey line under it.
struct ShelfCard: View {
    let title: String
    let detail: String
    let symbol: String
    var image: String?
    var board: Board?
    var warning = false
    let action: () -> Void
    @State private var hovering = false

    static let size = CGSize(width: 168, height: 132)

    var body: some View {
        Button(action: action) {
            VStack(alignment: .leading, spacing: 0) {
                picture
                    .frame(width: Self.size.width, height: 84)
                    .clipped()
                    .background(Color.primary.opacity(0.04))
                VStack(alignment: .leading, spacing: 2) {
                    Text(title).font(.system(size: 13, weight: .medium)).lineLimit(1)
                    HStack(spacing: 4) {
                        if warning {
                            Image(systemName: "exclamationmark.triangle.fill").font(.system(size: 9))
                                .foregroundStyle(.orange)
                        }
                        Text(detail).font(.system(size: 11.5)).foregroundStyle(.secondary).lineLimit(1)
                    }
                }
                .padding(.horizontal, 10)
                .padding(.vertical, 7)
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            .frame(width: Self.size.width, height: Self.size.height)
            .background(Ground.raised, in: .rect(cornerRadius: 10, style: .continuous))
            .overlay(RoundedRectangle(cornerRadius: 10, style: .continuous)
                .strokeBorder(hovering ? Color.primary.opacity(0.25) : Ground.line, lineWidth: 1))
            .clipShape(.rect(cornerRadius: 10, style: .continuous))
            .contentShape(.rect(cornerRadius: 10))
        }
        .buttonStyle(.plain)
        .onHover { hovering = $0 }
        .accessibilityLabel("\(title), \(detail)")
    }

    @ViewBuilder private var picture: some View {
        if let board, let thumb = ShelfThumbnails.board(board) {
            Image(nsImage: thumb).resizable().scaledToFill()
        } else if let image, let picture = NSImage(contentsOfFile: image) {
            Image(nsImage: picture).resizable().scaledToFit().padding(6)
        } else {
            Image(systemName: symbol).font(.system(size: 26, weight: .light)).foregroundStyle(.secondary)
                .frame(maxWidth: .infinity, maxHeight: .infinity)
        }
    }
}

/// The arrow at the bottom middle of the new-chat screen. Closed, it is only
/// the arrow; a click lifts the project's shelf up out of the bottom edge and
/// the arrow turns to point down, a second click puts it away. The arrow rides
/// on top of the shelf, so it moves up with it.
struct ShelfDrawer: View {
    @Environment(AppModel.self) private var model
    let project: Project
    let height: CGFloat
    @Binding var open: Bool
    @State private var hovering = false

    static let animation = Animation.smooth(duration: 0.38)

    var body: some View {
        VStack(spacing: 0) {
            Button {
                withAnimation(Self.animation) { open.toggle() }
            } label: {
                Image(systemName: "chevron.up")
                    .font(.system(size: 13, weight: .semibold))
                    .foregroundStyle(open || hovering ? Color.primary.opacity(0.7) : Color.secondary)
                    .rotationEffect(.degrees(open ? 180 : 0))
                    .frame(width: 44, height: 30)
                    .background(Color.primary.opacity(hovering ? 0.06 : 0), in: .capsule)
                    .contentShape(.rect)
            }
            .buttonStyle(.plain)
            .onHover { hovering = $0 }
            .padding(.vertical, 4)
            .help(open ? "Hide what the project shares" : "Show what the project shares")
            .accessibilityLabel(open ? "Hide the project's parts, boards and notes"
                                     : "Show the project's parts, boards and notes")
            if open {
                ScrollView {
                    ProjectShelf(project: project) { withAnimation(Self.animation) { open = false } }
                        .padding(.leading, ChatMargins.side)
                        .padding(.trailing, ChatMargins.trailing(model.designPlacement.placement))
                        .padding(.top, 6)
                        .padding(.bottom, 24)
                        .frame(maxWidth: columnWidth)
                        .frame(maxWidth: .infinity)
                }
                .scrollIndicators(.never)
                .frame(height: height)
                .transition(.move(edge: .bottom).combined(with: .opacity))
            }
        }
        .frame(maxWidth: .infinity)
        .background(alignment: .top) {
            UnevenRoundedRectangle(topLeadingRadius: 18, topTrailingRadius: 18, style: .continuous)
                .fill(Ground.chat)
                .shadow(color: .black.opacity(0.06), radius: 14, y: -3)
                .overlay(alignment: .top) {
                    UnevenRoundedRectangle(topLeadingRadius: 18, topTrailingRadius: 18, style: .continuous)
                        .strokeBorder(Ground.line, lineWidth: 1)
                }
                .opacity(open ? 1 : 0)
        }
    }
}

/// Small pictures of boards, drawn by the routine that draws the picture the
/// agent is sent (`BoardRender`), kept while the board is unchanged.
@MainActor
enum ShelfThumbnails {
    private static var cache: [Int: NSImage] = [:]

    static func board(_ board: Board) -> NSImage? {
        let key = board.hashValue
        if let hit = cache[key] { return hit }
        guard let png = BoardRender.png(board, maxEdge: 420), let image = NSImage(data: png) else { return nil }
        if cache.count > 64 { cache.removeAll() }
        cache[key] = image
        return image
    }
}
