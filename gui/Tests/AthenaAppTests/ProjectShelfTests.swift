import AppKit
import Foundation
import SwiftUI
import Testing
@testable import AthenaApp

/// What a project shares (PROJECT_WORKSPACE.md, 2 to 5): the bridge's
/// `workspace` listing, `@` for a component, chats an agent asked for (queued,
/// one level deep), and the new-chat screen's shelf.
@MainActor
struct ProjectShelfTests {
    static func project() -> (AppModel, Project, Int) {
        let model = AppModel(live: false)
        let project = Project(name: "Robot", path: NSTemporaryDirectory())
        model.projects = [project]
        var design = Design(name: "Chassis")
        design.projectID = project.id
        model.designs = [design]
        model.selection = design.id
        return (model, project, 0)
    }

    static func listing(_ project: Project) -> [String: Any] {
        ["kind": "workspace", "project": project.path,
         "components": [["id": "arduino-uno-r3", "name": "Arduino Uno R3", "status": "verified",
                         "size_mm": [68.6, 53.3, 1.6], "has_solid": true, "made_in_name": "Uno"],
                        ["id": "fan", "name": "Fan 40", "status": "unverified"],
                        ["name": "no id"]],
         "notes": [["path": "notes/style.md", "title": "Style", "by_agent": true]]]
    }

    @Test func theProjectsComponentsAndNotesAreListedAndMentionable() {
        let (model, project, _) = Self.project()
        model.apply(Self.listing(project))
        let shared = model.workspace(of: project)
        #expect(shared.components.map(\.name) == ["Arduino Uno R3", "Fan 40"], "a card with no id is skipped")
        #expect(shared.components[0].verified && !shared.components[1].verified)
        #expect(shared.components[0].sizeText == "68.6 x 53.3 x 1.6 mm")
        #expect(shared.notes.map(\.path) == ["notes/style.md"])
        #expect(model.mentionableComponents.map(\.inlineToken) == ["[component Arduino Uno R3]", "[component Fan 40]"])
        #expect(Mention(kind: .component, name: "Fan 40").wire == ["kind": "component", "name": "Fan 40"])
    }

    @Test func anAgentsChatIsQueuedAndStartsWhenTheRunEnds() throws {
        let (model, project, i) = Self.project()
        model.busySession = model.designs[i].id
        model.apply(["kind": "start_chat", "session": model.designs[i].id.uuidString,
                     "title": "Arduino Uno R3", "brief": "The Uno the chassis holds", "chat_kind": "component"])
        let chat = try #require(model.designs.first { $0.name == "Arduino Uno R3" })
        #expect(chat.status == .queued && chat.chatKind == "component" && chat.projectID == project.id)
        #expect(chat.startedBy == model.designs.first { $0.name == "Chassis" }?.id)
        #expect(model.designs.first { $0.name == "Chassis" }?.items.last?.kind == .notice, "the parent chat says so")
        #expect(chat.items.isEmpty, "nothing is sent while another run is going")
        model.apply(["kind": "run_state", "state": "idle", "session": model.busySession!.uuidString])
        let started = try #require(model.designs.first { $0.name == "Arduino Uno R3" })
        #expect(started.status == .running && started.items.first?.text == "The Uno the chassis holds")
        #expect(started.queuedBrief == nil && model.busySession == started.id)
        #expect(model.selection == model.designs.first { $0.name == "Chassis" }?.id, "the user is not moved")
    }

    @Test func aChatAnAgentStartedCannotStartAnother() throws {
        let (model, _, i) = Self.project()
        model.designs[i].startedBy = UUID()
        model.busySession = model.designs[i].id
        model.apply(["kind": "start_chat", "session": model.designs[i].id.uuidString,
                     "title": "Nested", "brief": "x"])
        #expect(model.designs.count == 1)
        #expect(model.designs[i].items.last?.text.contains("cannot start another") == true)
    }

    @Test func theComponentButtonMakesTheNextChatAComponentChat() {
        let model = AppModel(live: false)
        model.addProject(URL(fileURLWithPath: NSTemporaryDirectory()))
        model.draftChatKind = "component"
        model.send("an Arduino Uno R3", demo: true)
        #expect(model.designs.first?.chatKind == "component")
        #expect(model.draftChatKind == nil, "the next new chat is an ordinary one again")
    }

    @Test func aShelfCardPutsItsPillInTheMessageBox() {
        let (model, project, _) = Self.project()
        model.selection = nil
        model.draftProject = project.id
        let target = BoardTarget(project: project.id)
        let n = model.newBoard(for: target)!
        var board = Board()
        board.add(BoardItem.note("hi", at: .zero))
        model.store(board, number: n, for: target)
        model.mention(Mention(kind: .board, name: "Board 1"))
        #expect(model.pendingMention?.inlineToken == "[board Board 1]")
        model.closeTab(n, for: target)
        model.openProjectBoard(n)
        #expect(model.openNumbers(in: target) == [n] && model.boardRequest?.target == target,
                "opening a board from the shelf opens its tab again")
    }

    @Test func theNewChatScreenShowsTheShelf() throws {
        let (model, project, _) = Self.project()
        model.selection = nil
        model.draftProject = project.id
        model.apply(Self.listing(project))
        let target = BoardTarget(project: project.id)
        let n = model.newBoard(for: target)!
        var board = Board()
        board.add(BoardItem.note("Wheels 65 mm", at: .zero))
        model.store(board, number: n, for: target)
        let size = CGSize(width: 1100, height: 760)
        let host = NSHostingView(rootView: NewDesignView().environment(model).font(baseFont).frame(width: size.width, height: size.height))
        host.frame = CGRect(origin: .zero, size: size)
        host.layoutSubtreeIfNeeded()
        RunLoop.current.run(until: Date().addingTimeInterval(0.4))
        let rep = try #require(host.bitmapImageRepForCachingDisplay(in: host.bounds))
        host.cacheDisplay(in: host.bounds, to: rep)
        if let dir = ProcessInfo.processInfo.environment["ATHENA_BOARD_PNG"],
           let png = rep.representation(using: .png, properties: [:]) {
            try? png.write(to: URL(fileURLWithPath: dir).appendingPathComponent("new-chat-shelf.png"))
        }
        #expect(rep.pixelsWide > 0)
    }

    /// The new-chat screen with the arrow only, and the drawer open over it.
    @Test func theArrowIsAllThatShowsUntilItIsClickedAndTheShelfComesUpUnderIt() throws {
        let (model, project, _) = Self.project()
        model.selection = nil
        model.draftProject = project.id
        model.apply(Self.listing(project))
        let target = BoardTarget(project: project.id)
        let n = model.newBoard(for: target)!
        var board = Board()
        board.add(BoardItem.note("Wheels 65 mm", at: .zero))
        model.store(board, number: n, for: target)
        let size = CGSize(width: 1100, height: 760)
        func draw(_ view: some View, _ name: String) throws {
            let host = NSHostingView(rootView: view.environment(model).font(baseFont)
                .frame(width: size.width, height: size.height).background(Color.white))
            host.frame = CGRect(origin: .zero, size: size)
            host.layoutSubtreeIfNeeded()
            RunLoop.current.run(until: Date().addingTimeInterval(0.4))
            let rep = try #require(host.bitmapImageRepForCachingDisplay(in: host.bounds))
            host.cacheDisplay(in: host.bounds, to: rep)
            if let dir = ProcessInfo.processInfo.environment["ATHENA_BOARD_PNG"],
               let png = rep.representation(using: .png, properties: [:]) {
                try? png.write(to: URL(fileURLWithPath: dir).appendingPathComponent(name))
            }
            #expect(rep.pixelsWide > 0)
        }
        try draw(NewDesignView(), "arrow-closed.png")
        try draw(VStack(spacing: 0) {
            Spacer()
            ShelfDrawer(project: project, height: 380, open: .constant(true))
        }, "arrow-open.png")
    }
}
