import Foundation
import Testing
@testable import AthenaApp

/// A project's boards (PROJECT_WORKSPACE.md, 1): the default names, tabs
/// opened, closed, moved and deleted, which board a chat carries, and the
/// move of boards kept on designs before boards were the project's.
@MainActor
struct BoardNamesTests {
    static func note(_ board: inout Board, _ text: String) {
        board.add(BoardItem.note(text, at: CGPoint(x: 10, y: 10)))
    }

    static func noted(_ text: String) -> Board {
        var board = Board()
        note(&board, text)
        return board
    }

    /// A model with one project and one design (a chat) in it, on screen.
    static func project() -> (AppModel, Int, BoardTarget) {
        let model = AppModel(live: false)
        let project = Project(name: "Lamp", path: NSTemporaryDirectory())
        model.projects = [project]
        var design = Design(name: "Base")
        design.projectID = project.id
        model.designs = [design]
        model.selection = design.id
        return (model, 0, BoardTarget(project: project.id))
    }

    @Test func theFirstBoardIsBoardOneAndANewOneBoardTwo() {
        let (model, _, target) = Self.project()
        #expect(model.boardTabs(for: target).isEmpty)
        model.ensureActiveBoard(for: target)
        model.newBoard(for: target)
        model.newBoard(for: target)
        #expect(model.boardTabs(for: target).map(\.title) == ["Board 1", "Board 2", "Board 3"])
        #expect(model.activeNumber(in: target) == 3)
    }

    @Test func aNameTypedIsKeptAndAnEmptyOneGoesBackToTheDefault() {
        let (model, _, target) = Self.project()
        let n = model.ensureActiveBoard(for: target)!
        model.renameBoard(n, to: "  Mounting plate  ", for: target)
        #expect(model.boardTabs(for: target).map(\.title) == ["Mounting plate"])
        model.store(Self.noted("hi"), number: n, for: target)
        #expect(model.boardTabs(for: target).map(\.title) == ["Mounting plate"], "an edit after a rename keeps it")
        model.renameBoard(n, to: "   ", for: target)
        #expect(model.boardTabs(for: target).map(\.title) == ["Board 1"])
    }

    @Test func boardsAreTheProjectsSoEveryChatInItSeesThem() {
        let (model, i, target) = Self.project()
        let n = model.ensureActiveBoard(for: target)!
        model.store(Self.noted("first"), number: n, for: target)
        var other = Design(name: "Shade")
        other.projectID = target.project
        model.designs.append(other)
        model.selection = other.id
        model.openBoard()
        #expect(model.boardRequest?.target == target)
        #expect(model.designs[1].boardNumber == n, "the other chat gets the board on screen")
        #expect(model.currentBoard?.items.first?.text == "first")
        #expect(model.designs[i].boardNumber == n, "the chat on screen when the board was made follows it too")
    }

    @Test func switchingTabsKeepsEachBoardAndTheChatFollows() throws {
        let (model, i, target) = Self.project()
        model.openBoard()
        let one = try #require(model.designs[i].boardNumber)
        model.store(Self.noted("first"), number: one, for: target)
        let two = try #require(model.newBoard(for: target))
        model.store(Self.noted("second"), number: two, for: target)
        #expect(model.designs[i].boardNumber == two)
        #expect(model.currentBoard?.items.first?.text == "second")
        model.switchBoard(to: one, for: target)
        #expect(model.currentBoard?.items.first?.text == "first")
        #expect(model.board(two, in: target)?.items.first?.text == "second")
        let wire = try #require(model.currentBoard?.wire)
        #expect(wire["name"] == nil && wire["number"] == nil, "the agent is not sent a board's name")
    }

    @Test func closingATabKeepsTheBoardAndDeletingRemovesIt() throws {
        let (model, i, target) = Self.project()
        let one = try #require(model.ensureActiveBoard(for: target))
        let two = try #require(model.newBoard(for: target))
        let three = try #require(model.newBoard(for: target))
        model.switchBoard(to: two, for: target)
        #expect(model.closeTab(two, for: target))
        #expect(model.openNumbers(in: target) == [one, three])
        #expect(model.activeNumber(in: target) == three, "the tab beside it comes up")
        #expect(model.boards(in: target).count == 3, "closed is not gone")
        #expect(model.allBoardTabs(for: target).first { $0.number == two }?.isOpen == false)
        model.switchBoard(to: two, for: target)
        #expect(model.openNumbers(in: target) == [one, three, two], "choosing it from the list opens it again")
        #expect(model.designs[i].boardNumber == two)
        #expect(model.deleteBoard(two, for: target))
        #expect(model.boards(in: target).map(\.number) == [one, three])
        #expect(model.designs[i].boardNumber != two, "no chat is left attached to a deleted board")
        model.closeTab(one, for: target)
        #expect(!model.closeTab(three, for: target), "the last tab closes the window")
    }

    @Test func tabsMoveAndKeepTheirOrder() throws {
        let (model, _, target) = Self.project()
        let one = try #require(model.ensureActiveBoard(for: target))
        let two = try #require(model.newBoard(for: target))
        let three = try #require(model.newBoard(for: target))
        model.moveTab(three, to: 0, for: target)
        #expect(model.openNumbers(in: target) == [three, one, two])
        model.moveTab(three, to: 9, for: target)
        #expect(model.openNumbers(in: target) == [one, two, three])
    }

    @Test func aDraggedTabLandsInTheSlotItsMiddleIsOver() {
        #expect(TabDrop.index(from: 0, offset: 40, width: 100, count: 3) == 0)
        #expect(TabDrop.index(from: 0, offset: 60, width: 100, count: 3) == 1)
        #expect(TabDrop.index(from: 2, offset: -260, width: 100, count: 3) == 0)
        #expect(TabDrop.index(from: 1, offset: 900, width: 100, count: 3) == 2)
        #expect(TabDrop.shift(at: 1, from: 0, to: 2, width: 100) == -100)
        #expect(TabDrop.shift(at: 0, from: 2, to: 0, width: 100) == 100)
        #expect(TabDrop.shift(at: 2, from: 0, to: 1, width: 100) == 0)
        #expect(TabDrop.width(available: 1000, count: 2) == 220)
        #expect(TabDrop.width(available: 300, count: 10) == 96)
    }

    @Test func boardsNobodyDrewOnAreNotKeptWhenTheWindowCloses() throws {
        let (model, i, target) = Self.project()
        model.openBoard()
        let two = try #require(model.newBoard(for: target))
        model.store(Self.noted("kept"), number: two, for: target)
        let three = try #require(model.newBoard(for: target))
        model.renameBoard(three, to: "Later", for: target)
        model.newBoard(for: target)
        model.pruneBlankBoards(for: target)
        #expect(model.boards(in: target).map(\.displayName) == ["Board 2", "Later"])
        #expect(model.designs[i].boardNumber == nil, "it was attached to a blank board that went")
    }

    @Test func aBlankBoardIsNeverSent() {
        let (model, i, _) = Self.project()
        model.openBoard()
        #expect(model.designs[i].boardNumber != nil && model.currentBoard == nil)
        #expect(model.reference(forDesignAt: i) == nil)
    }

    @Test func theChipsXTakesTheBoardOffTheMessageButKeepsIt() throws {
        let (model, i, target) = Self.project()
        model.openBoard()
        let n = try #require(model.designs[i].boardNumber)
        model.store(Self.noted("kept"), number: n, for: target)
        model.removeBoard()
        #expect(model.currentBoard == nil && model.designs[i].boardNumber == nil)
        #expect(model.board(n, in: target)?.items.count == 1)
    }

    @Test func aBoardSavedBeforeNamesDecodesAsBoardOne() throws {
        let board = try JSONDecoder().decode(Board.self, from: Data(#"{"format":1,"items":[],"links":[]}"#.utf8))
        #expect(board.number == 1 && board.displayName == "Board 1")
        let named = try JSONDecoder().decode(Board.self, from: JSONEncoder().encode(Board(number: 4, name: "Rig")))
        #expect(named.number == 4 && named.displayName == "Rig")
    }

    @Test func boardsKeptOnDesignsMoveToTheirProjectOnce() {
        let (model, i, target) = Self.project()
        model.designs[i].board = Self.noted("old")
        var empty = Design(name: "Empty")
        empty.projectID = target.project
        empty.board = Board()
        var loose = Design(name: "Loose")
        loose.board = Self.noted("no project")
        model.designs += [empty, loose]
        model.adoptDesignBoards()
        #expect(model.boards(in: target).map(\.displayName) == ["Base"], "named after the design it came from")
        #expect(model.boards(in: target).first?.items.first?.text == "old")
        #expect(model.designs[i].board == nil && model.designs[i].boardNumber == 1)
        #expect(model.designs[1].board == nil && model.designs[1].boardNumber == nil, "a blank one is let go")
        #expect(model.designs[2].board != nil, "a design with no project keeps its board")
        model.adoptDesignBoards()
        #expect(model.boards(in: target).count == 1, "once")
    }

    @Test func theDraftsBoardGoesWithTheChatItBecomes() throws {
        let model = AppModel(live: false)
        model.addProject(URL(fileURLWithPath: NSTemporaryDirectory()))
        let target = try #require(model.currentBoardTarget)
        model.openBoard()
        let n = try #require(model.draftBoardNumber)
        model.store(Self.noted("draft"), number: n, for: target)
        #expect(model.currentBoard?.items.first?.text == "draft")
        model.send("a bracket", demo: true)
        #expect(model.designs.first?.boardNumber == n)
        #expect(model.draftBoardNumber == nil, "the next new design starts with no board attached")
    }

    @Test func anyBoardOfTheProjectCanBeMentionedAndCarriesItsWords() throws {
        let (model, i, target) = Self.project()
        let one = try #require(model.ensureActiveBoard(for: target))
        model.store(Self.noted("M3 inserts"), number: one, for: target)
        let two = try #require(model.newBoard(for: target))
        model.renameBoard(two, to: "Fan", for: target)
        model.store(Self.noted("120 mm fan"), number: two, for: target)
        model.newBoard(for: target)   // blank: nothing to point at
        model.closeTab(one, for: target)
        #expect(model.mentionableBoards.map(\.name) == ["Board 1", "Fan"], "closed tabs too, blank boards not")
        let fan = Mention(kind: .board, name: "Fan")
        #expect(fan.inlineToken == "[board Fan]")
        let entry = model.mentionWire(fan, project: model.designs[i].projectID)
        #expect(entry["kind"] as? String == "board" && entry["name"] as? String == "Fan")
        let items = (entry["board"] as? [String: Any])?["items"] as? [[String: Any]]
        #expect(items?.first?["text"] as? String == "120 mm fan")
        #expect(model.mentionWire(Mention(kind: .board, name: "Gone"), project: model.designs[i].projectID)["board"] == nil)
    }

    @Test func projectsSavedBeforeBoardsStillDecode() throws {
        let old = #"{"id":"6F9619FF-8B86-D011-B42D-00C04FC964FF","name":"P","path":"/tmp","expanded":true}"#
        let project = try JSONDecoder().decode(Project.self, from: Data(old.utf8))
        #expect(project.boards == nil && project.openBoards == nil)
    }
}
