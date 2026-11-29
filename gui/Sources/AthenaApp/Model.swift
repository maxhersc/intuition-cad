import AppKit
import Foundation
import Observation
import UniformTypeIdentifiers

// MARK: - The conversation, as data

enum StageStatus: String, Codable {
    case running, done, warning, failed, stopped
}

enum DetailMark: String, Codable {
    case done, failed, step, info, issue
}

/// One line under a stage: a script and its outcome, a plan step, an issue.
struct Detail: Identifiable, Codable, Hashable {
    var id = UUID()
    var mark: DetailMark
    var number: Int?
    /// A short monospaced token — a catalog action, a parameter name.
    var label: String = ""
    var text: String
    /// The script source, for a detail that ran one.
    var code: String?
}

struct Stage: Identifiable, Codable, Hashable {
    var id = UUID()
    var name: String
    var agent: String
    var result: String = ""
    /// What the stage is doing right now, while it runs.
    var live: String = ""
    var status: StageStatus = .running
    var started: Date = .now
    var ended: Date?
    var added = 0
    var removed = 0
    var details: [Detail] = []
    var pendingCode: String?

    var seconds: Int { Int((ended ?? .now).timeIntervalSince(started)) }
}

struct Run: Codable, Hashable {
    var stages: [Stage] = []
    var started: Date = .now
    var ended: Date?
    var runID: String?
    var dir: String?
    var renderItem: UUID?

    var added: Int { stages.reduce(0) { $0 + $1.added } }
    var removed: Int { stages.reduce(0) { $0 + $1.removed } }
    var seconds: Int { Int((ended ?? .now).timeIntervalSince(started)) }
    var liveIndex: Int? { stages.lastIndex { $0.status == .running } }

    /// Whether the run has begun working on the part: a step ran (done or
    /// failed) or the timeline moved. Opening a stage, reading the part, looking
    /// at it or a picture of it do not count, and a turn in which the agent only
    /// talked has none of these: the chat draws no card for it.
    var madePart: Bool {
        stages.contains { !$0.details.isEmpty || $0.added != 0 || $0.removed != 0 }
    }
}

struct Item: Identifiable, Codable, Hashable {
    enum Kind: String, Codable {
        /// What the user wrote. `image` is the photo they attached.
        case user
        /// Intuition CAD's prose — a chat reply, the run's closing summary.
        case text
        /// A pipeline run, drawn as the stage card.
        case run
        /// The part as it now stands. `image` is Intuition CAD's own copy of the
        /// latest picture; `mesh`, on Intuition CAD's own CAD, is its copy of the
        /// triangles the part is drawn from, and is shown in its place.
        case render
        /// A clarifying question; `answered` once the user has replied.
        case question
        /// A run that failed, in the pipeline's own words.
        case error
        /// A quiet line from the app or the pipeline.
        case notice
        /// A past run's summary.txt, for runs made before this app.
        case log
        /// A change just made to the part, shown as a diff (`editID` names it
        /// in `Design.edits`) with Accept and Reject.
        case edit
    }

    var id = UUID()
    var kind: Kind
    var text: String = ""
    var image: String?
    /// Optional so designs saved before the app drew the part still decode.
    var mesh: String?
    var run: Run?
    var answered = false
    /// The choices offered with a question (`ask_user`'s `options`), shown as
    /// buttons. Optional so designs saved before they existed still decode.
    var options: [String]?
    /// The `@` references in a user message that named something real, as they
    /// were written, so the bubble can draw them apart. Optional so designs
    /// saved before @ existed still decode.
    var mentions: [Mention.Wire]?
    /// The edit this item shows, for `.edit`. Optional so designs saved before
    /// edits existed still decode.
    var editID: String?
    /// When a render item last changed: the time the chat's "Part updated"
    /// line gives. Optional so designs saved before it existed still decode.
    var at: Date?
}

enum DesignStatus: String, Codable {
    case idle, running, waiting, paused, finished, stopped, failed
    /// Started by an agent in another chat (`start_chat`): it runs when the
    /// run in progress ends, one run at a time.
    case queued

    var label: String {
        switch self {
        case .idle: "Ready"
        case .running: "Working"
        case .waiting: "Needs your answer"
        case .paused: "Paused"
        case .finished: "Finished"
        case .stopped: "Stopped"
        case .failed: "Failed"
        case .queued: "Queued"
        }
    }
}

/// A body of the design, as the latest state named it.
struct PartRef: Codable, Hashable {
    var name: String
    var component: String?
}

struct Parameter: Codable, Hashable {
    var name: String
    var value: String
}

/// A real folder the user picked, like a Codex project. Designs started in it
/// have their results copied there by the pipeline bridge; the pipeline's own
/// logs stay where they always were. Removing a project never touches the
/// folder or anything in it.
struct Project: Identifiable, Codable, Hashable {
    var id = UUID()
    var name: String
    var path: String
    var expanded = true
    /// The project's boards (PROJECT_WORKSPACE.md, 1): every chat in it sees
    /// them and can `@` any of them. Optional so projects saved before still
    /// decode.
    var boards: [Board]?
    /// The board window's tabs, by board number, in the order the user left
    /// them; a board not listed is closed, not gone.
    var openBoards: [Int]?
    /// The tab the board window shows.
    var activeBoard: Int?

    var url: URL { URL(fileURLWithPath: path) }

    /// False when the folder was moved or deleted after it was added.
    var exists: Bool {
        var isDirectory: ObjCBool = false
        return FileManager.default.fileExists(atPath: path, isDirectory: &isDirectory) && isDirectory.boolValue
    }
}

/// How the Projects list is ordered. `custom` is whatever order the user
/// dragged the folders into; the others are computed and never change it.
enum ProjectSort: String, CaseIterable {
    case custom, updated, name

    var label: String {
        switch self {
        case .custom: "Custom order"
        case .updated: "Recently updated"
        case .name: "Name"
        }
    }
}

/// A design is one conversation: the brief, every run it started, and every
/// follow-up. Past pipeline runs from before the app appear as `imported`
/// designs, rebuilt from the ledger on every launch rather than saved.
struct Design: Identifiable, Codable, Hashable {
    var id = UUID()
    var name: String
    var named = false
    var updated: Date = .now
    var status: DesignStatus = .idle
    var items: [Item] = []
    /// The lead agent's view of the conversation, handed back by the bridge
    /// after every turn and sent with the next one.
    var history: [[String: String]] = []
    var attachment: String?
    /// The drawings made for this design (a sketch, or marks on its render).
    /// Optional so designs saved before the canvas still decode. They are
    /// saved as strokes, not pixels: the picture sent to the pipeline is drawn
    /// again from them on every send (`reference(forDesignAt:)`).
    var canvases: [CanvasDocument]?
    /// Remarks pinned on the part (`PartComments.swift`). Optional so designs
    /// saved before they existed still decode.
    var partComments: [PartComment]?
    /// The whiteboard this design kept before boards were the project's
    /// (PROJECT_WORKSPACE.md, 1). Read only to move it into the project at
    /// launch (`adoptDesignBoards`); nil after that.
    var board: Board?
    /// The number of the project board this chat is attached to: the one the
    /// chip over the message box shows and each message carries.
    var boardNumber: Int?
    /// "component" for a chat that designs a part the user uses
    /// (PROJECT_WORKSPACE.md, 3); nil for an ordinary design.
    var chatKind: String?
    /// The chat whose agent asked for this one (`start_chat`). One that was
    /// itself started by an agent cannot start another.
    var startedBy: Design.ID?
    /// What a queued chat's first message will be, sent when the bridge is free.
    var queuedBrief: String?
    var parameters: [Parameter] = []
    var tokens = 0
    var imported = false
    var runDir: String?
    /// The project this design belongs to. Optional (with the folder below) so
    /// designs saved before projects existed still decode.
    var projectID: Project.ID?
    /// How full the lead agent's context window was after its latest call: the
    /// tokens it held, and how many the window takes. Optional so designs saved
    /// before the ring existed still decode; `contextEstimated` is true when the
    /// count was worked out from the prompt rather than reported by the API.
    var contextUsed: Int?
    var contextWindow: Int?
    var contextEstimated: Bool?
    /// Every token the lead has spent on this design, summed over its calls. Each
    /// `context` event reports one call's total, so this is their running sum.
    var leadTokens: Int?
    /// The folder the last run's results were copied into, inside the project.
    var exportDir: String?
    /// The file File > Export last wrote for this design. Optional so designs
    /// saved before export existed still decode.
    var exportedFile: String?
    /// The design's `.athena` file (DESIGN_FILES.md), once the pipeline has
    /// written it. Optional so designs saved before design files still decode.
    var file: String?
    /// The bodies the design had after its latest state, which `@` offers as
    /// parts. Optional so designs saved before @ existed still decode.
    var parts: [PartRef]?
    /// Every edit made to the part and what the user did with it, as the
    /// bridge last sent them. Optional so designs saved before edits still decode.
    var edits: [EditEntry]?

    var isActive: Bool { [.running, .waiting, .paused].contains(status) }

    var currentRun: Run? { items.last(where: { $0.kind == .run })?.run }

    var liveStage: Stage? {
        guard let run = currentRun, let i = run.liveIndex else { return nil }
        return run.stages[i]
    }

    /// The stage name while working, the status otherwise.
    var subtitle: String {
        if status == .running, let stage = liveStage { return stage.name }
        return status.label
    }
}

/// What File > Export writes. The pipeline's `exports.FORMATS` is the list;
/// a format it does not know is refused there, not here.
enum ExportFormat: String, CaseIterable, Identifiable {
    case step
    case stl
    case threeMF = "3mf"

    var id: String { rawValue }

    /// The menu's words: the format, and what it is for.
    var title: String {
        switch self {
        case .step: "STEP — for other CAD"
        case .stl: "STL — for printing"
        case .threeMF: "3MF — for printing"
        }
    }

    /// Named after the design, as the pipeline names it in a project folder.
    func fileName(for design: String) -> String {
        let unsafe = CharacterSet(charactersIn: "/\\:*?\"<>|").union(.controlCharacters)
        let stem = design.components(separatedBy: unsafe).joined(separator: "-")
            .trimmingCharacters(in: CharacterSet.whitespaces.union(CharacterSet(charactersIn: ".")))
        return (stem.isEmpty ? "Untitled" : stem) + "." + rawValue
    }
}

// MARK: - App state

/// The CAD a run builds in, from the bridge's `ready` event: always Intuition CAD's
/// own (`kernel`). Fusion was removed (CAD_BACKEND.md section 11).
struct CADStatus: Equatable {
    var backend = "kernel"
    /// Whether Intuition CAD's own CAD is on this machine at all.
    var kernelFound = false
    /// Where to put it, when it is not.
    var hint = ""

    var isKernel: Bool { backend == "kernel" }
}

@Observable
final class AppModel {
    var designs: [Design] = []
    /// In the order the user arranged them. `orderedProjects` is what is shown.
    var projects: [Project] = []
    var projectSort: ProjectSort = .custom {
        didSet {
            guard live else { return }
            UserDefaults.standard.set(projectSort.rawValue, forKey: "projectSort")
        }
    }
    var selection: Design.ID? {
        // Choosing a design (even the one already chosen) leaves the Project page.
        didSet { if selection != nil { showProject = false } }
    }
    /// The Project page (GITHUB.md) fills the window in place of the conversation.
    var showProject = false
    /// Designs open in a window of their own (`DesignChatWindow`). Opening one
    /// again brings that window forward instead of making a second.
    var detached: Set<Design.ID> = []
    /// The design whose own window is in front, if one is: `selection` is that
    /// design while it is, so sending, drawing and the rest act on it, and the
    /// main window does not follow the change (it keeps what it shows).
    var keyPopOut: Design.ID?
    /// Settings fill the window in place of the design (as Linear's do); Back
    /// to app, Esc or the sidebar's button puts the design back.
    var showSettings = false
    /// Counts the Commit command's presses; the title bar's Commit button opens
    /// its popover when it changes (`requestCommit`).
    var commitRequest = 0
    /// Whether the git card is open under the title bar (`GitCardOverlay`).
    var gitCardOpen = false
    /// The project picked on the Project page, when it is not the selected design's.
    var gitProjectID: Project.ID?
    /// The project as a git repository and its GitHub side (`ProjectModel.swift`).
    let git = ProjectStore()
    /// Designs whose files git rewrote: replayed from the file, not reused,
    /// the next time they are opened.
    var reloadOnOpen: Set<Design.ID> = []
    /// The parts library the Library page shows (`LibraryModel.swift`).
    let library: LibraryStore
    /// `library` has been asked for once this launch.
    @ObservationIgnored private var libraryRequested = false
    /// The sidebar is folded away, leaving only the conversation.
    var sidebarHidden = false
    /// The sidebar's search box is open, so the message box must not keep the
    /// keyboard focus the search box needs.
    var searchActive = false
    /// The project the next design started from the new-design screen goes into.
    var draftProject: Project.ID?
    var search = ""
    /// Which design the pipeline is working on, if any. One at a time: Fusion
    /// has one active document.
    var busySession: Design.ID?
    /// The photo attached in the new-design composer, before a design exists.
    var draftAttachment: String?
    /// The drawings made in the new-design composer, before a design exists.
    var draftCanvases: [CanvasDocument] = []
    /// The project board the new-design composer is attached to.
    var draftBoardNumber: Int?
    /// "component" when the next chat designs a part the project uses (the
    /// shelf's + Component); nil for an ordinary design.
    var draftChatKind: String?
    /// Strokes drawn with the pointer land on the part (`PartDrawing.swift`).
    var drawingOnPart = false
    /// A plain click on the part pins a comment (`PartComments.swift`).
    var commentingOnPart = false
    /// The stroke being drawn (points in the page's own coordinates): grown by
    /// moving the pointer while shift is held, joined to the page when shift
    /// lifts, so one hold of shift is one stroke and one undo step.
    var partStroke: [CanvasPoint] = []
    /// The pointer is over the part's pane: with shift held, it draws.
    var pointerOverPart = false
    /// The part frozen for drawing, before its first stroke. Not saved.
    var partDrawingDraft: CanvasDocument?
    /// The drawing now shown over the part: the page being drawn on, or the one
    /// just drawn, until the part is moved. The page stays with the message
    /// when it goes; only what is shown over the part is put away.
    var partShownPage: CanvasDocument.ID?
    /// Bumped to put the caret in the message box.
    var composerFocusTick = 0
    /// A sent message put back in the message box to be changed (Edit beside a
    /// message). The box takes it in and clears this.
    var promptToEdit: PromptDraft?
    /// A pill to put in the message box at the caret (a card on the project
    /// shelf was clicked). The box takes it in and clears this.
    var pendingMention: Mention?
    /// What each project shares, by folder path, as the bridge last listed it
    /// (`workspace`): its components and its markdown notes.
    var workspaces: [String: ProjectWorkspace] = [:]

    struct PromptDraft: Equatable {
        var id = UUID()
        var text: String
        var mentions: [Mention]
    }

    /// Edit a sent message: its words and the references that still mean
    /// something go back in the message box.
    func editPrompt(text: String, mentions: [Mention]) {
        promptToEdit = PromptDraft(text: text, mentions: mentions)
    }
    /// The part view on screen, for the picture the drawing is made over.
    @ObservationIgnored let partSnapshotter = PartSnapshotter()
    /// The size the part is drawn at in its pane, for a drawing's page.
    @ObservationIgnored var partStageSize: CGSize = .zero
    /// ⌘ is held on its own, so the sidebar shows each row's Go key.
    var commandHeld = false
    /// Messages have scrolled up under the title bar, so the bar shows its
    /// veil of the chat colour (`TitleBarGlass`); with nothing under it, it is
    /// the chat's own colour.
    var chatUnderTitleBar = false
    /// Where the part is shown (`DesignPlacement`), remembered per app.
    let designPlacement: DesignPlacementStore
    /// Every command's key (`Shortcuts.swift`), the user's own where recorded.
    let shortcuts: ShortcutStore
    /// How each design's part was being looked at, so the view keeps it when
    /// it moves between windows. Not observed: nothing redraws for it.
    @ObservationIgnored let partCameras = PartCameraMemory()
    /// Bumped to put the part's view back where it started.
    var partViewReset = 0
    /// The mark-up editor (an annotation on the part's render), while it is
    /// open. Worked on as a copy and written back only by Done, so closing it
    /// any other way changes nothing. Sketches are drawn on the board instead.
    var canvasEditing: CanvasEditing?
    /// A board window asked for, which the main window opens (`openWindow`
    /// lives in views, not here), and which the board window then takes up.
    var boardRequest: BoardRequest?
    var composerNotice: String?

    // Bridge status, from its `ready` event.
    var keyOK = true
    var cad = CADStatus()
    /// Which models the pipeline is using, for Settings to show.
    var providerShort = ""
    /// The reasoning model and the host it is called on, for Settings > Models.
    var providerModel = ""
    var providerHost = ""
    /// Claude's levels, which is on, and whether `AI_CAD_MODEL` pins one
    /// (`ComposerControls.swift`). Empty on a host that has no levels.
    var providerLevels: [ModelLevel] = []
    var providerEffort = ""
    var providerPinned = false
    /// Every model provider the person has added, which one is in use, and the
    /// last answer to a change in Settings > Models (`ProviderSettings.swift`).
    /// Never a key: the pipeline says only whether one is there.
    var providerList: [ProviderEntry] = []
    var activeProviderID = ""
    var providerResult: ProviderResult?
    /// Whether the models in use can look at a picture. When they cannot, a
    /// photo or a drawing is not used at all. True until the pipeline says
    /// otherwise, so nothing warns before it has answered.
    var hasVision = true
    var root = ""
    /// Help > Welcome to Intuition CAD replays the onboarding.
    var showWelcome = false

    var keepAwake: Bool {
        didSet {
            UserDefaults.standard.set(keepAwake, forKey: "keepAwake")
            bridge.send(["cmd": "set", "keep_awake": keepAwake])
        }
    }

    let bridge = BridgeProcess()
    private var saveTask: Task<Void, Never>?
    /// False in tests: no pipeline process, and nothing read from or written
    /// to the user's saved designs.
    let live: Bool
    /// Where the app keeps its own copies of pictures and meshes. A folder
    /// of its own in tests, so they never write into the user's.
    let rendersFolder: URL

    init(live: Bool = true) {
        self.live = live
        if live {
            rendersFolder = Store.rendersFolder
            BoardPhotos.folder = Store.rendersFolder.appendingPathComponent("board-photos", isDirectory: true)
        } else {
            rendersFolder = FileManager.default.temporaryDirectory
                .appendingPathComponent("athena-tests-\(UUID().uuidString)", isDirectory: true)
            try? FileManager.default.createDirectory(at: rendersFolder, withIntermediateDirectories: true)
        }
        designPlacement = DesignPlacementStore(defaults: live ? .standard : nil)
        shortcuts = ShortcutStore(defaults: live ? .standard : nil)
        library = LibraryStore(defaults: live ? .standard : nil, diskCache: live)
        keepAwake = UserDefaults.standard.object(forKey: "keepAwake") as? Bool ?? true
        // The CAD picker is gone: a choice it once remembered is not sent.
        if live { UserDefaults.standard.removeObject(forKey: "cadBackend") }
        bridge.onEvent = { [weak self] event in self?.apply(event) }
        guard live else { return }
        designs = Store.load()
        projects = Store.loadProjects()
        adoptDesignBoards()
        startBridge()
    }

    // MARK: Settings the bridge is launched with

    /// A file the release build carries inside the app (`gui/make-release.sh`):
    /// `Resources/athena` is the Python half, `Resources/python` its
    /// interpreter. Nil in a development build, which points at a checkout.
    static func bundledResource(_ relative: String) -> String? {
        guard let resources = Bundle.main.resourceURL else { return nil }
        let path = resources.appendingPathComponent(relative).path
        return FileManager.default.fileExists(atPath: path) ? path : nil
    }

    /// What the person chose in Settings wins, then the copy inside the app,
    /// then the checkout a development build was made from.
    var projectPath: String {
        let stored = UserDefaults.standard.string(forKey: "projectPath") ?? ""
        if !stored.isEmpty { return (stored as NSString).expandingTildeInPath }
        if let bundled = Self.bundledResource("athena/gui_bridge.py") {
            return (bundled as NSString).deletingLastPathComponent
        }
        return Bundle.main.object(forInfoDictionaryKey: "AthenaProjectPath") as? String ?? ""
    }

    var pythonPath: String {
        let stored = UserDefaults.standard.string(forKey: "pythonPath") ?? ""
        if !stored.isEmpty { return (stored as NSString).expandingTildeInPath }
        if let bundled = Self.bundledResource("python/bin/python3") { return bundled }
        return Bundle.main.object(forInfoDictionaryKey: "AthenaPython") as? String ?? "/usr/bin/python3"
    }

    func startBridge() {
        busySession = nil
        for i in designs.indices where designs[i].isActive {
            designs[i].status = .stopped
        }
        bridge.start(python: pythonPath, root: projectPath)
        bridge.send(["cmd": "set", "keep_awake": keepAwake])
        bridge.send(Self.cadRequest)
    }

    /// Sent each time the pipeline starts: build in Intuition CAD's own CAD. There is
    /// no picker; the pipeline refuses on a Mac without the kernel, and its
    /// reason arrives as a notice.
    static let cadRequest: [String: Any] = ["cmd": "backend", "which": "kernel"]

    /// A design that was built here can be exported, between runs. On Fusion
    /// the item stays enabled: the pipeline's refusal says what to do instead.
    var canExport: Bool {
        guard let design = selected else { return false }
        return !design.imported && busySession == nil
    }

    // MARK: Design files

    /// Designs already opened (or built) since the pipeline started. The
    /// pipeline's kernel starts empty, so each design is opened once per launch
    /// from its file; one built in this launch is already in the kernel.
    var openedThisLaunch: Set<Design.ID> = []

    /// What opens a design: its file, replayed into the kernel. Nil for a
    /// design that has none yet (it gets one when its next turn ends).
    func openCommand(for design: Design) -> [String: Any]? {
        guard let file = design.file else { return nil }
        var command: [String: Any] = ["cmd": "open_design", "session": design.id.uuidString, "file": file]
        if reloadOnOpen.contains(design.id) { command["reload"] = true }
        return command
    }

    /// Called when a design is selected. Only on Intuition CAD's own CAD (a design
    /// built in Fusion stays in its Fusion document), only between runs, and
    /// only once per design per launch.
    func openSelectedIfNeeded() {
        guard cad.isKernel, busySession == nil, let design = selected, !design.imported,
              !openedThisLaunch.contains(design.id), let command = openCommand(for: design)
        else { return }
        openedThisLaunch.insert(design.id)
        reloadOnOpen.remove(design.id)
        bridge.send(command)
    }

    // MARK: The Library page

    /// Ask for the catalogue once: when the pipeline is first ready, so the
    /// page is there the moment it is opened and its previews are built in
    /// the meantime, or when it is opened before that.
    func requestLibrary() {
        guard !library.loaded, !libraryRequested else { return }
        libraryRequested = true
        bridge.send(["cmd": "library"])
    }

    /// Open one kind of part in the detail pane, at *item* or its usual size.
    func openLibrary(group: LibraryGroup, item: LibraryItem.ID? = nil) {
        library.openGroup = group.id
        let chosen = item ?? group.standard.id
        library.openItem = chosen
        loadLibraryItem(chosen)
    }

    /// Ask for one entry's numbers and, when it has a solid, its picture.
    func loadLibraryItem(_ id: LibraryItem.ID) {
        if library.details[id] == nil { bridge.send(["cmd": "library_item", "id": id]) }
        if let item = library.group(containing: id)?.items.first(where: { $0.id == id }), item.solid {
            requestLibraryMesh(id)
        }
    }

    /// The 3-D picture of an entry, built by the kernel once and kept.
    func requestLibraryMesh(_ id: LibraryItem.ID) {
        guard !library.meshAsked.contains(id) else { return }
        library.meshAsked.insert(id)
        bridge.send(["cmd": "library_mesh", "id": id])
    }

    /// Have Intuition CAD research a part and add it to the user's own library.
    func addLibraryItem(_ description: String) {
        let words = description.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !words.isEmpty else { return }
        library.composing = false
        if library.adding != nil {
            library.outcome = (false, "Intuition CAD is still adding \(library.adding ?? "a part"). Wait for it to finish.")
            return
        }
        guard busySession == nil else {
            library.outcome = (false, "\(busyDesign?.name ?? "A design") is running. Add the part once it has finished.")
            return
        }
        library.outcome = nil
        library.adding = words
        library.progress = "Starting…"
        bridge.send(["cmd": "library_add", "description": words])
    }

    private func libraryEvent(_ kind: String, _ e: [String: Any]) {
        switch kind {
        case "library":
            library.takeCatalogue(e)
            library.openPending()
            if let id = library.openItem { loadLibraryItem(id) }
        case "library_item": library.takeDetail(e)
        case "library_mesh": library.takeMesh(e)
        case "library_progress":
            library.takeProgress(e)
            if !library.progress.isEmpty { composerNotice = library.progress }
        case "library_added":
            library.takeAdded(e)
            composerNotice = library.outcome?.text
            // A new entry's numbers may have been asked for before it existed.
            if let id = e["id"] as? String { library.details[id] = nil }
        default: break
        }
    }

    // MARK: Lookups

    var selected: Design? {
        guard let selection else { return nil }
        return designs.first { $0.id == selection }
    }

    func design(_ id: Design.ID?) -> Design? {
        guard let id else { return nil }
        return designs.first { $0.id == id }
    }

    func index(of id: Design.ID) -> Int? {
        designs.firstIndex { $0.id == id }
    }

    var busyDesign: Design? {
        guard let busySession else { return nil }
        return designs.first { $0.id == busySession }
    }

    // MARK: User actions

    /// A new design always belongs to a project: the one asked for, else the
    /// one the open design is in, else the first. With no project at all the
    /// folder dialog opens, because there is nowhere to put it yet.
    func newDesign(in project: Project.ID? = nil) {
        let target = project ?? selected.flatMap { self.project(of: $0)?.id } ?? orderedProjects.first?.id
        selection = nil
        showProject = false
        if target != draftProject { draftBoardNumber = nil }
        draftChatKind = nil
        draftProject = target
        composerNotice = nil
        if target == nil { NotificationCenter.default.post(name: .newFolder, object: nil) }
    }

    /// Send what the user typed. Answers a waiting question, or starts a run.
    func send(_ raw: String, demo: Bool = false, mentions: [Mention] = []) {
        let text = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty else { return }
        composerNotice = nil
        // `/part <what>`: a new item for the library, not a message to a design.
        // The Library page is gone (GITHUB.md §9, Q3): what it is doing is
        // said under the message box instead.
        if mentions.isEmpty, let description = PartCommand.description(in: text) {
            if description.isEmpty {
                composerNotice = "Say what to add after /part, such as /part 608-2RS bearing."
            } else {
                addLibraryItem(description)
                composerNotice = library.outcome?.text ?? "Adding \(description) to the parts library…"
            }
            return
        }
        // The sentence as plain words, each reference as its name: for the
        // name a design is given, and for an answer to a question.
        let words = MentionText.plain(text, mentions: mentions)

        if let id = selection, let i = index(of: id) {
            if designs[i].status == .waiting && busySession == id {
                // The bridge's `answer` is plain text, so a reference in an
                // answer stays words; only a new message carries them.
                designs[i].items.append(Item(kind: .user, text: words))
                bridge.send(["cmd": "answer", "text": words])
                touch(i)
                return
            }
            guard busySession == nil else {
                composerNotice = busyMessage
                return
            }
            start(designIndex: i, text: text, demo: demo, mentions: mentions)
        } else {
            guard busySession == nil else {
                composerNotice = busyMessage
                return
            }
            // Every design is in a project: the one the new-design screen is
            // aimed at, else the first. With none, a project has to be made.
            guard let home = draftProjectValue ?? orderedProjects.first else {
                composerNotice = "Add a project first: every design lives in one."
                NotificationCenter.default.post(name: .newFolder, object: nil)
                return
            }
            var design = Design(name: Self.name(from: words))
            design.projectID = home.id
            // The draft's board is the project's already; the chat keeps it.
            design.boardNumber = draftBoardNumber
            draftBoardNumber = nil
            design.chatKind = draftChatKind
            draftChatKind = nil
            draftProject = nil
            design.attachment = draftAttachment
            draftAttachment = nil
            design.canvases = draftCanvases.isEmpty ? nil : draftCanvases
            draftCanvases = []
            designs.insert(design, at: 0)
            selection = design.id
            start(designIndex: 0, text: text, demo: demo, mentions: mentions)
        }
    }

    /// Said in the conversation, at the message it is about, because the run's
    /// own notes do not mention the picture that was never looked at.
    static let noVisionNotice = "The models running now can't look at pictures, so the image "
        + "sent with that message will not be used."

    private var busyMessage: String {
        "\(busyDesign?.name ?? "Another design") is still running. Stop it first, or wait for it to finish."
    }

    func start(designIndex i: Int, text: String, demo: Bool, mentions: [Mention] = []) {
        // What goes with this message: the drawings as one picture, else the
        // photo. Decided here, once, so the bubble shows exactly what is sent.
        let reference = reference(forDesignAt: i)
        var bubble = Item(kind: .user, text: text, image: reference?.path)
        if !mentions.isEmpty { bubble.mentions = mentions.map(Mention.Wire.init) }
        designs[i].items.append(bubble)
        openedThisLaunch.insert(designs[i].id)
        if reference != nil, !hasVision {
            designs[i].items.append(Item(kind: .notice, text: Self.noVisionNotice))
        }
        designs[i].status = .running
        busySession = designs[i].id
        var command = inputCommand(text: text, history: designs[i].history, demo: demo,
                                   session: designs[i].id, reference: reference,
                                   board: attachedBoard(of: .design(designs[i].id)))
        if let project = project(of: designs[i]) { command["project"] = project.path }
        // The comments pinned on the part ride in the same list (`mentions.py`).
        let pinned = unsentPartCommentWires(of: designs[i])
        if !mentions.isEmpty || !pinned.isEmpty {
            command["mentions"] = mentions.map { mentionWire($0, project: designs[i].projectID) } + pinned
        }
        markPartCommentsSent(designAt: i)
        if let kind = designs[i].chatKind { command["chat_kind"] = kind }
        bridge.send(command)
        touch(i)
    }

    func runDemo() {
        selection = nil
        send("Design an L-bracket with two mounting holes (demo)", demo: true)
    }

    func togglePause() {
        guard let id = busySession, let i = index(of: id) else { return }
        bridge.send(["cmd": designs[i].status == .paused ? "resume" : "pause"])
    }

    func stop() {
        guard busySession != nil else { return }
        bridge.send(["cmd": "stop"])
    }

    func setAttachment(_ path: String?) {
        // One reference at a time: it is one slot in the pipeline, and quietly
        // choosing between a photo and a drawing would drop one of them.
        if path != nil, !currentCanvases.isEmpty {
            composerNotice = "Remove the drawing first — a design takes one reference at a time."
            return
        }
        if path != nil, currentBoard != nil {
            composerNotice = "Remove the board first — a design takes one reference at a time."
            return
        }
        if let id = selection, let i = index(of: id) {
            designs[i].attachment = path
            scheduleSave()
        } else {
            draftAttachment = path
        }
    }

    var currentAttachment: String? {
        selected?.attachment ?? (selection == nil ? draftAttachment : nil)
    }

    // MARK: Edits

    /// The user's answer to an edit: "accept", "reject", or "revert" to the
    /// part as it was `to` an edit ("after" or "before"). The bridge replays the
    /// recipe to put the part back; it answers with `edit_decided`.
    func decideEdit(in design: Design, edit: String, decision: String, to: String? = nil) {
        var command: [String: Any] = ["cmd": "edit_decision", "session": design.id.uuidString,
                                      "edit": edit, "decision": decision]
        if let to { command["to"] = to }
        if let project = project(of: design) { command["project"] = project.path }
        bridge.send(command)
    }

    /// The person sets a parameter's value (`hand_edit.py`): the part is rebuilt
    /// with no model and the change arrives as an `edit`; a refusal as `hand_edited`.
    func setParameter(in design: Design, name: String, value: Double) {
        var command: [String: Any] = ["cmd": "hand_edit", "session": design.id.uuidString,
                                      "kind": "parameter", "name": name, "value": value]
        if let project = project(of: design) { command["project"] = project.path }
        bridge.send(command)
    }

    func refreshStatus() {
        bridge.send(["cmd": "refresh"])
    }

    // MARK: Export

    /// What File > Export sends: the part beside the design in its project
    /// folder, or at *path* when a save panel chose one.
    func exportCommand(for design: Design, as format: ExportFormat, path: String? = nil) -> [String: Any] {
        var command: [String: Any] = ["cmd": "export", "session": design.id.uuidString,
                                      "format": format.rawValue, "name": design.name]
        if let path {
            command["path"] = path
        } else if let project = project(of: design) {
            command["project"] = project.path
        }
        return command
    }

    /// Export the selected design. One in a project needs no question: the
    /// file goes beside it. One in no project has nowhere of its own yet, so
    /// a save panel asks.
    func exportPart(as format: ExportFormat) {
        guard canExport, let design = selected else { return }
        if project(of: design) != nil {
            bridge.send(exportCommand(for: design, as: format))
            return
        }
        let panel = NSSavePanel()
        panel.title = "Export \(design.name)"
        panel.nameFieldStringValue = format.fileName(for: design.name)
        if let type = UTType(filenameExtension: format.rawValue) {
            panel.allowedContentTypes = [type]
        }
        panel.canCreateDirectories = true
        guard panel.runModal() == .OK, let url = panel.url else { return }
        bridge.send(exportCommand(for: design, as: format, path: url.path))
    }

    func rename(_ id: Design.ID, to name: String) {
        guard let i = index(of: id), !name.isEmpty else { return }
        designs[i].name = name
        designs[i].named = true
        scheduleSave()
    }

    // MARK: Projects

    func project(of design: Design) -> Project? {
        guard let id = design.projectID else { return nil }
        return projects.first { $0.id == id }
    }

    /// The project the message box points `@` at: the selected design's, or the
    /// one the new-design screen is aimed at.
    var composerProject: Project? {
        if let design = selected { return project(of: design) }
        return draftProjectValue
    }

    /// What `@` offers for the selected design: its parts, then its project's
    /// files. Parts are listed here and files by the box, which reads the
    /// folder off the main thread.
    var mentionableParts: [Mention] {
        (selected?.parts ?? []).map { Mention(kind: .part, name: $0.name, component: $0.component) }
    }

    /// The project's boards with something on them, as `@` offers them.
    var mentionableBoards: [Mention] {
        guard let target = currentBoardTarget else { return [] }
        return boards(in: target).filter { !$0.isBlank }.map { Mention(kind: .board, name: $0.displayName) }
    }

    /// The bridge's `mentions` entry for *mention*: a board carries itself
    /// (its words go to the lead; `mentions.py`), found by its name in the
    /// chat's project.
    func mentionWire(_ mention: Mention, project: Project.ID?) -> [String: Any] {
        var entry: [String: Any] = mention.wire
        if mention.kind == .board, let project,
           let board = boards(in: BoardTarget(project: project)).first(where: { $0.displayName == mention.name }),
           let wire = board.wire {
            entry["board"] = wire
        }
        return entry
    }

    /// The marked renders drawn for the next message, as `@` offers them: each
    /// numbered as its picture is captioned on the sheet the message carries
    /// (`CanvasSheet`: blank pages are left out, sketches count), so
    /// "@Marked render 2" is the picture captioned VIEW 2.
    var mentionableRenders: [Mention] {
        currentCanvases.filter { !$0.isBlank }.enumerated()
            .filter { $0.element.mode == .annotate }
            .map { Mention.marked($0.offset + 1, title: $0.element.title) }
    }

    /// The pictures the next message carries, in the order of the sheet: what a
    /// marked render's number counts in.
    var sheetCanvases: [CanvasDocument] { currentCanvases.filter { !$0.isBlank } }

    /// The mesh file the selected design's part is drawn from, if the CAD makes
    /// one and the file is still there. What a part's preview is drawn from.
    var latestMesh: String? {
        guard let path = selected?.items.last(where: { $0.mesh != nil })?.mesh,
              FileManager.default.fileExists(atPath: path) else { return nil }
        return path
    }

    /// The project the new-design screen is currently aimed at.
    var draftProjectValue: Project? {
        if let draftProject, let chosen = projects.first(where: { $0.id == draftProject }) { return chosen }
        return orderedProjects.first
    }

    /// Add the folder as a project and aim the new-design screen at it. A
    /// folder already added is selected rather than added twice.
    @discardableResult
    func addProject(_ url: URL) -> Project {
        let path = url.standardizedFileURL.path
        if let existing = projects.first(where: { $0.path == path }) {
            newDesign(in: existing.id)
            return existing
        }
        let project = Project(name: url.lastPathComponent, path: path)
        projects.append(project)
        newDesign(in: project.id)
        scheduleSave()
        return project
    }

    /// The projects in the order they are drawn.
    var orderedProjects: [Project] {
        switch projectSort {
        case .custom:
            return projects
        case .name:
            return projects.sorted { $0.name.localizedStandardCompare($1.name) == .orderedAscending }
        case .updated:
            // A project with no designs has no activity: it keeps its custom
            // position, after every project that has some.
            func latest(_ project: Project) -> Date? {
                designs.filter { $0.projectID == project.id }.map(\.updated).max()
            }
            let active = projects.compactMap { project in latest(project).map { (project, $0) } }
                .sorted { $0.1 > $1.1 }.map(\.0)
            return active + projects.filter { latest($0) == nil }
        }
    }

    // MARK: What the sidebar shows, top to bottom

    /// The sidebar's search text, trimmed.
    private var query: String { search.trimmingCharacters(in: .whitespaces) }

    /// Every design matching the search, newest first.
    var filteredDesigns: [Design] {
        let sorted = designs.sorted { $0.updated > $1.updated }
        guard !query.isEmpty else { return sorted }
        return sorted.filter { design in
            design.name.localizedCaseInsensitiveContains(query)
                || design.items.contains { $0.kind == .user && $0.text.localizedCaseInsensitiveContains(query) }
        }
    }

    func designs(in project: Project) -> [Design] {
        filteredDesigns.filter { !$0.imported && $0.projectID == project.id }
    }

    /// While searching, only the projects with a match (or a matching name)
    /// stay on screen; otherwise every project does, even an empty one.
    var visibleProjects: [Project] {
        guard !query.isEmpty else { return orderedProjects }
        return orderedProjects.filter {
            !designs(in: $0).isEmpty || $0.name.localizedCaseInsensitiveContains(query)
        }
    }

    /// Designs that belong to no (known) project.
    var standaloneDesigns: [Design] {
        filteredDesigns.filter { design in
            !design.imported && (design.projectID == nil
                || !projects.contains { $0.id == design.projectID })
        }
    }

    /// The designs in the order their rows are drawn: each open project's, then
    /// any with no project. A folded project's are not drawn, so they are not
    /// counted: ⌘1 to ⌘9 reach what is on screen. (The runs the pipeline
    /// recorded before this app, `imported`, are no longer listed.)
    var sidebarOrder: [Design] {
        var order: [Design] = []
        for project in visibleProjects where project.expanded || !query.isEmpty {
            order += designs(in: project)
        }
        return order + standaloneDesigns
    }

    /// The key that opens the design *id*, drawn on its row while ⌘ is held:
    /// the first nine rows, each with its Go key from the registry, so a key
    /// changed in Settings is the one shown. Nil past the ninth row, or for a
    /// row whose key was cleared.
    func goToKey(_ id: Design.ID) -> String? {
        guard let index = sidebarOrder.prefix(9).firstIndex(where: { $0.id == id }),
              let combo = shortcuts.combo(.goTo(index + 1)) else { return nil }
        // ⌘ is the key being held, so it is not repeated on every row: "1",
        // not "⌘1". Any other modifier a changed key needs is still shown.
        var shown = combo
        shown.modifiers.remove(.command)
        return shown.display
    }

    /// Open the nth design (1 is the first row of the sidebar).
    func selectDesign(number: Int) {
        let order = sidebarOrder
        guard order.indices.contains(number - 1) else { return }
        selection = order[number - 1].id
    }

    /// Drag `dragged` onto `target`: it takes the target's place. Purely a
    /// display order kept in Intuition CAD's own data: no folder is renamed or moved.
    /// Dragging while a computed sort is on first freezes the order that is
    /// on screen as the custom one, so the result is what the user saw.
    func moveProject(_ dragged: Project.ID, onto target: Project.ID) {
        guard dragged != target else { return }
        projects = orderedProjects
        projectSort = .custom
        guard let from = projects.firstIndex(where: { $0.id == dragged }),
              let to = projects.firstIndex(where: { $0.id == target }) else { return }
        projects.move(fromOffsets: IndexSet(integer: from), toOffset: from < to ? to + 1 : to)
        scheduleSave()
    }

    func renameProject(_ id: Project.ID, to name: String) {
        let name = name.trimmingCharacters(in: .whitespaces)
        guard !name.isEmpty, let i = projects.firstIndex(where: { $0.id == id }) else { return }
        projects[i].name = name
        scheduleSave()
    }

    func setExpanded(_ id: Project.ID, _ expanded: Bool) {
        guard let i = projects.firstIndex(where: { $0.id == id }) else { return }
        projects[i].expanded = expanded
        scheduleSave()
    }

    /// Take the project out of Intuition CAD. The folder on disk is never touched.
    /// Its designs either stay (unfiled) or go with it; a design that is
    /// running is always kept, since it cannot be deleted mid-run.
    func removeProject(_ id: Project.ID, deleteDesigns: Bool) {
        for i in designs.indices where designs[i].projectID == id {
            // Unfiled when they are being kept, and also when one is running.
            if !deleteDesigns || busySession == designs[i].id { designs[i].projectID = nil }
        }
        if deleteDesigns {
            designs.removeAll { $0.projectID == id }
        }
        if let selection, !designs.contains(where: { $0.id == selection }) { self.selection = nil }
        if draftProject == id { draftProject = nil }
        projects.removeAll { $0.id == id }
        scheduleSave()
    }

    func delete(_ id: Design.ID) {
        guard busySession != id else { return }
        designs.removeAll { $0.id == id }
        if selection == id { selection = nil }
        scheduleSave()
    }

    // MARK: Events

    func apply(_ e: [String: Any]) {
        let kind = e["kind"] as? String ?? ""
        switch kind {
        case "ready": ready(e)
        case "ledger": importLedger(e["rows"] as? [[String: Any]] ?? [])
        case "run_state": runState(e)
        case "provider":
            providerInfo(e["provider"] as? [String: Any])
        case "provider_result":
            providerResult = ProviderResult(ok: e["ok"] as? Bool ?? false,
                                            message: e["message"] as? String ?? "",
                                            id: e["id"] as? String)
        case "library", "library_item", "library_mesh", "library_progress", "library_added":
            libraryEvent(kind, e)
        case "git", "git_part", "git_designs_changed":
            gitEvent(kind, e)
        case "workspace":
            takeWorkspace(e)
        case "cad":
            // The answer to `cadRequest`. A refusal changes nothing here: its
            // reason arrives as a notice and the status follows.
            if e["ok"] as? Bool == true, let which = e["backend"] as? String {
                cad.backend = which
            }
        default:
            guard let sid = e["session"] as? String, let id = UUID(uuidString: sid),
                  let i = index(of: id) else {
                if kind == "notice", let text = e["text"] as? String {
                    composerNotice = text
                }
                return
            }
            sessionEvent(kind, e, at: i)
            touch(i)
        }
    }

    private func ready(_ e: [String: Any]) {
        keyOK = e["key_ok"] as? Bool ?? true
        root = e["root"] as? String ?? ""
        providerInfo(e["provider"] as? [String: Any])
        restoreSavedEffort()
        if let c = e["cad"] as? [String: Any] {
            cad = CADStatus(backend: c["backend"] as? String ?? "kernel",
                            kernelFound: c["kernel_found"] as? Bool ?? false,
                            hint: c["hint"] as? String ?? "")
        }
        refreshDesignPulls()
    }

    private func providerInfo(_ p: [String: Any]?) {
        guard let p else { return }
        providerShort = p["short"] as? String ?? providerShort
        providerModel = p["model"] as? String ?? providerModel
        providerHost = p["host"] as? String ?? providerHost
        providerEffort = p["effort"] as? String ?? ""
        providerPinned = p["pinned"] as? Bool ?? false
        if let ok = p["key_ok"] as? Bool { keyOK = ok }
        if let list = p["providers"] as? [[String: Any]] {
            providerList = list.compactMap(ProviderEntry.init(json:))
            activeProviderID = (p["active"] as? [String: Any])?["provider"] as? String ?? ""
        }
        providerLevels = (p["efforts"] as? [[String: Any]] ?? []).compactMap { raw in
            guard let effort = raw["effort"] as? String, let model = raw["model"] as? String else { return nil }
            return ModelLevel(effort: effort, model: model,
                              host: raw["host"] as? String ?? p["host"] as? String ?? "")
        }
        // `vision_model` is null (not absent) when the provider has none.
        if p.keys.contains("vision_model") {
            hasVision = !((p["vision_model"] as? String) ?? "").isEmpty
        }
    }

    private func runState(_ e: [String: Any]) {
        let state = e["state"] as? String ?? ""
        guard let sid = e["session"] as? String, let id = UUID(uuidString: sid) else { return }
        if state == "idle" {
            if busySession == id { busySession = nil }
            // One run at a time: a chat an agent asked for starts now.
            if busySession == nil { startQueuedChat() }
            return
        }
        busySession = id
        guard let i = index(of: id) else { return }
        switch state {
        case "waiting": designs[i].status = .waiting
        case "paused": designs[i].status = .paused
        default: designs[i].status = .running
        }
    }

    private func sessionEvent(_ kind: String, _ e: [String: Any], at i: Int) {
        switch kind {
        case "pipeline_start":
            designs[i].items.append(Item(kind: .run, run: Run()))
        case "context":
            designs[i].contextUsed = e["used"] as? Int
            designs[i].contextWindow = e["window"] as? Int
            designs[i].contextEstimated = e["estimated"] as? Bool
            designs[i].leadTokens = (designs[i].leadTokens ?? 0) + (e["used"] as? Int ?? 0)
        case "project_export":
            designs[i].exportDir = e["dir"] as? String
        case "exported":
            // Said in the conversation either way: where the file went, or
            // why none was written.
            if e["ok"] as? Bool == true, let path = e["path"] as? String {
                designs[i].exportedFile = path
            }
            if let text = e["message"] as? String, !text.isEmpty {
                designs[i].items.append(Item(kind: .notice, text: text))
            }
            scheduleSave()
        case "design_saved":
            // The file is recorded either way. Said once, when it is first
            // written: every turn after that rewrites it without comment. A
            // refusal arrives as a notice of its own.
            if e["ok"] as? Bool == true, let path = e["path"] as? String {
                let first = designs[i].file == nil
                designs[i].file = path
                if first, e["wrote"] as? Bool == true,
                   let text = e["message"] as? String, !text.isEmpty {
                    designs[i].items.append(Item(kind: .notice, text: text))
                }
                scheduleSave()
            }
        case "design_opened":
            // A failure arrives as a notice as well, so only success is said
            // here, and a design that was already open says nothing.
            if e["ok"] as? Bool == true {
                if let path = e["path"] as? String { designs[i].file = path }
                if e["reused"] as? Bool != true,
                   let text = e["message"] as? String, !text.isEmpty {
                    designs[i].items.append(Item(kind: .notice, text: text))
                }
                scheduleSave()
            }
        case "edit":
            // The change is already in the part; the card asks what to do
            // with it. The whole history rides along, so a decision made
            // elsewhere is never out of date here.
            designs[i].edits = EditEntry.list(e["edits"])
            if let one = (e["edit"] as? [String: Any]).flatMap(EditEntry.init) {
                designs[i].items.append(Item(kind: .edit, editID: one.id))
            }
            scheduleSave()
        case "edit_history":
            designs[i].edits = EditEntry.list(e["edits"])
            scheduleSave()
        case "edit_decided", "hand_edited":
            // Said in the conversation either way: what was done, or why not.
            if let text = e["message"] as? String, !text.isEmpty {
                designs[i].items.append(Item(kind: .notice, text: text))
            }
            scheduleSave()
        case "run_meta":
            designs[i].runDir = e["dir"] as? String
            mutateRun(i) { run in
                run.runID = e["run"] as? String
                run.dir = e["dir"] as? String
            }
        case "stage":
            let name = e["display"] as? String ?? e["label"] as? String ?? "Working"
            mutateRun(i) { run in
                if let live = run.liveIndex { Self.settle(&run.stages[live], .done) }
                run.stages.append(Stage(name: name, agent: e["agent"] as? String ?? ""))
            }
        case "thought":
            mutateLiveStage(i) { $0.live = Self.oneLine(e["text"] as? String ?? "") }
        case "tool":
            mutateLiveStage(i) { $0.live = Self.describe(tool: e["tool"] as? String ?? "") }
        case "script":
            mutateLiveStage(i) { $0.pendingCode = e["code"] as? String }
        case "script_result":
            let ok = e["ok"] as? Bool ?? false
            let text = ok ? Self.firstLine(e["stdout"] as? String ?? "")
                          : Self.lastLine(e["error"] as? String ?? "")
            mutateLiveStage(i) { stage in
                let code = stage.pendingCode
                stage.details.append(Detail(mark: ok ? .done : .failed, label: Self.action(of: code),
                                            text: text.isEmpty ? (ok ? "Ran" : "Failed") : text,
                                            code: code))
                stage.pendingCode = nil
            }
        case "state":
            let added = e["added"] as? Int ?? 0, removed = e["removed"] as? Int ?? 0
            mutateLiveStage(i) { stage in
                stage.added += added
                stage.removed += removed
            }
            if let bodies = e["bodies"] as? [[String: Any]] {
                designs[i].parts = bodies.compactMap { body in
                    guard let name = body["name"] as? String, !name.isEmpty else { return nil }
                    return PartRef(name: name, component: body["component"] as? String)
                }
            }
            if let params = e["parameters"] as? [[String: Any]], !params.isEmpty {
                designs[i].parameters = params.map {
                    Parameter(name: $0["name"] as? String ?? "", value: Self.number($0["expression"]))
                }
            }
        case "render":
            if let path = e["path"] as? String { addRender(i, from: path) }
        case "mesh":
            // An empty design sends an empty mesh. The last part drawn is
            // left on screen rather than replaced with nothing.
            if let path = e["path"] as? String, (e["bodies"] as? Int ?? 0) > 0 {
                addMesh(i, from: path)
            }
        case "requirements":
            let spec = e["spec"] as? [String: Any] ?? [:]
            if let part = spec["part"] as? String, !part.isEmpty, !designs[i].named {
                designs[i].name = Self.capitalized(part)
                designs[i].named = true
            }
            let dims = spec["dimensions_mm"] as? [String: Any] ?? [:]
            let assumptions = spec["assumptions"] as? [String] ?? []
            mutateLiveStage(i) { stage in
                stage.result = Self.specSummary(spec)
                stage.details = dims.keys.sorted().map {
                    Detail(mark: .info, label: $0, text: "\(Self.number(dims[$0])) mm")
                }
                stage.details += assumptions.map { Detail(mark: .info, text: $0) }
            }
        case "plan":
            let steps = e["steps"] as? [String] ?? []
            mutateLiveStage(i) { stage in
                stage.result = "\(steps.count) step\(steps.count == 1 ? "" : "s")"
                stage.details = steps.enumerated().map { n, step in
                    let (action, text) = Self.splitStep(step)
                    return Detail(mark: .step, number: n + 1, label: action, text: text)
                }
            }
        case "design_verdict", "verdict":
            let passed = e["passed"] as? Bool ?? false
            let issues = e["issues"] as? [String] ?? []
            mutateLiveStage(i) { stage in
                stage.result = passed ? "Passed" : "\(issues.count) issue\(issues.count == 1 ? "" : "s") to fix"
                stage.details += issues.map { Detail(mark: .issue, text: $0) }
                if !passed { stage.status = .warning }
            }
        case "proposals":
            let items = e["items"] as? [String] ?? []
            mutateLiveStage(i) { stage in
                stage.result = "\(items.count) fix\(items.count == 1 ? "" : "es") proposed"
                stage.details += items.map { Detail(mark: .info, text: $0) }
            }
        case "research":
            let subject = e["subject"] as? String ?? ""
            let verified = e["verified"] as? Int ?? 0
            mutateLiveStage(i) { stage in
                stage.result = subject.isEmpty ? "\(verified) facts verified" : "\(subject) · \(verified) verified"
            }
        case "source", "photo":
            let ok = e["ok"] as? Bool ?? false
            let url = e["url"] as? String ?? ""
            let host = URL(string: url)?.host ?? url
            let text = ok ? (e["title"] as? String ?? (kind == "photo" ? "Product photo" : url))
                          : (e["error"] as? String ?? "Couldn't read it")
            mutateLiveStage(i) { stage in
                stage.details.append(Detail(mark: ok ? .done : .failed,
                                            label: kind == "photo" ? "photo" : host, text: text))
            }
        case "materials_plan":
            let material = e["material"] as? String ?? ""
            let why = e["rationale"] as? String
            mutateLiveStage(i) { stage in
                stage.result = material
                if let why { stage.details.append(Detail(mark: .info, text: why)) }
            }
        case "build_done":
            let summary = Self.oneLine(e["summary"] as? String ?? "Done")
            mutateLiveStage(i) { $0.result = summary }
        case "build_capped":
            mutateLiveStage(i) { stage in
                stage.result = "Ran out of steps"
                stage.status = .warning
            }
        case "build_stalled", "build_out_of_time":
            let reason = Self.oneLine(e["reason"] as? String ?? "Stopped")
            mutateLiveStage(i) { stage in
                stage.result = reason
                stage.status = .warning
            }
        case "escalation":
            let issues = e["issues"] as? [String] ?? []
            mutateLiveStage(i) { stage in
                stage.result = "Needs your call"
                stage.details += issues.map { Detail(mark: .issue, text: $0) }
            }
        case "note", "notice":
            if e["detail"] as? Bool == true { return }
            let text = e["text"] as? String ?? ""
            if designs[i].currentRun?.liveIndex != nil && designs[i].isActive {
                mutateLiveStage(i) { $0.details.append(Detail(mark: .info, text: text)) }
            } else {
                designs[i].items.append(Item(kind: .notice, text: text))
            }
        case "pause":
            var question = Item(kind: .question, text: e["question"] as? String ?? "")
            question.options = (e["options"] as? [String]).flatMap { $0.count >= 2 ? Array($0.prefix(6)) : nil }
            designs[i].items.append(question)
            designs[i].status = .waiting
        case "pause_answered":
            if let q = designs[i].items.lastIndex(where: { $0.kind == .question && !$0.answered }) {
                designs[i].items[q].answered = true
            }
            designs[i].status = .running
        case "pipeline_done":
            // A run that did not meet its acceptance list ends "not done":
            // the closing stage is marked as a warning, not as finished.
            finishRun(i, as: (e["ended"] as? String ?? "completed") == "completed" ? .done : .warning)
            if let summary = e["summary"] as? String, !summary.isEmpty {
                designs[i].items.append(Item(kind: .text, text: summary))
            }
        case "chat":
            // A talking-only turn is a run whose closing summary is the very
            // reply the bridge then sends as `chat`: say it once.
            let text = e["text"] as? String ?? ""
            if let last = designs[i].items.last, last.kind == .text, last.text == text { break }
            designs[i].items.append(Item(kind: .text, text: text))
        case "finished":
            finishRun(i, as: .done)
            designs[i].history = Self.history(e["history"])
            designs[i].tokens += e["tokens"] as? Int ?? 0
            designs[i].status = designs[i].items.contains(where: { $0.kind == .run }) ? .finished : .idle
            scheduleSave()
            runEnded(i)
        case "start_chat":
            queueChat(from: i, e)
        case "failed":
            let cancelled = e["cancelled"] as? Bool ?? false
            finishRun(i, as: cancelled ? .stopped : .failed)
            designs[i].history = Self.history(e["history"])
            let message = e["message"] as? String ?? (cancelled ? "Stopped." : "The run failed.")
            designs[i].items.append(Item(kind: cancelled ? .notice : .error, text: message))
            designs[i].status = cancelled ? .stopped : .failed
            scheduleSave()
            runEnded(i)
        default:
            break
        }
    }

    // MARK: Reducer helpers

    private func mutateRun(_ i: Int, _ change: (inout Run) -> Void) {
        guard let r = designs[i].items.lastIndex(where: { $0.kind == .run }),
              var run = designs[i].items[r].run else { return }
        change(&run)
        designs[i].items[r].run = run
    }

    private func mutateLiveStage(_ i: Int, _ change: (inout Stage) -> Void) {
        mutateRun(i) { run in
            guard let s = run.liveIndex ?? (run.stages.isEmpty ? nil : run.stages.count - 1) else { return }
            change(&run.stages[s])
        }
    }

    private func finishRun(_ i: Int, as status: StageStatus) {
        mutateRun(i) { run in
            if let live = run.liveIndex { Self.settle(&run.stages[live], status) }
            if run.ended == nil { run.ended = .now }
        }
    }

    private static func settle(_ stage: inout Stage, _ status: StageStatus) {
        stage.status = stage.status == .warning && status == .done ? .warning : status
        stage.ended = .now
        stage.live = ""
    }

    /// Six characters that make a copied file's name its own. The millisecond
    /// stamp alone is not: two pictures in the same millisecond named one file,
    /// the second copy failed, and the part on screen stayed the old one.
    private static func unique() -> String { String(UUID().uuidString.prefix(6)) }

    /// Copy Fusion's render into Intuition CAD's own folder: the pipeline overwrites
    /// `latest_render.png` on every build, and the conversation should keep
    /// showing what each run actually made.
    private func addRender(_ i: Int, from path: String) {
        let designID = designs[i].id
        let runCount = designs[i].items.filter { $0.kind == .run }.count
        let stamp = Int(Date.now.timeIntervalSince1970 * 1000)
        let dest = rendersFolder
            .appendingPathComponent("\(designID.uuidString)-\(runCount)-\(stamp)-\(Self.unique()).png")
        do {
            try FileManager.default.copyItem(at: URL(fileURLWithPath: path), to: dest)
        } catch {
            return
        }
        var existing: UUID?
        mutateRun(i) { existing = $0.renderItem }
        if let existing, let r = designs[i].items.firstIndex(where: { $0.id == existing }) {
            if let old = designs[i].items[r].image { try? FileManager.default.removeItem(atPath: old) }
            designs[i].items[r].image = dest.path
            designs[i].items[r].at = .now
        } else {
            let item = Item(kind: .render, image: dest.path, at: .now)
            designs[i].items.append(item)
            mutateRun(i) { $0.renderItem = item.id }
        }
    }

    /// Keep Intuition CAD's own copy of the part's triangles on the run's render
    /// item. The bridge overwrites its file on every change, so the copy is
    /// what lets an older design still show its part, and a new path per
    /// mesh is what tells the view it has something new to draw.
    private func addMesh(_ i: Int, from path: String) {
        let designID = designs[i].id
        let runCount = designs[i].items.filter { $0.kind == .run }.count
        let stamp = Int(Date.now.timeIntervalSince1970 * 1000)
        let dest = rendersFolder
            .appendingPathComponent("\(designID.uuidString)-\(runCount)-\(stamp)-\(Self.unique()).mesh.json")
        do {
            try FileManager.default.copyItem(at: URL(fileURLWithPath: path), to: dest)
        } catch {
            return
        }
        var existing: UUID?
        mutateRun(i) { existing = $0.renderItem }
        if let existing, let r = designs[i].items.firstIndex(where: { $0.id == existing }) {
            if let old = designs[i].items[r].mesh { try? FileManager.default.removeItem(atPath: old) }
            designs[i].items[r].mesh = dest.path
            designs[i].items[r].at = .now
        } else {
            let item = Item(kind: .render, mesh: dest.path, at: .now)
            designs[i].items.append(item)
            mutateRun(i) { $0.renderItem = item.id }
        }
    }

    private func touch(_ i: Int) {
        designs[i].updated = .now
        if !designs[i].isActive { scheduleSave() }
    }

    func scheduleSave() {
        guard live else { return }
        saveTask?.cancel()
        saveTask = Task { [weak self] in
            try? await Task.sleep(for: .seconds(0.8))
            guard let self, !Task.isCancelled else { return }
            Store.save(self.designs.filter { !$0.imported })
            Store.saveProjects(self.projects)
        }
    }

    // MARK: Ledger

    /// Runs the pipeline recorded before this app existed (or from the
    /// terminal), shown read-only so nothing in the history is out of reach.
    private func importLedger(_ rows: [[String: Any]]) {
        let known = Set(designs.filter { !$0.imported }.compactMap(\.runDir))
        designs.removeAll { $0.imported }
        let formatter = DateFormatter()
        formatter.dateFormat = "yyyy-MM-dd'T'HH:mm:ss"
        for row in rows {
            let dir = row["dir"] as? String ?? ""
            guard !known.contains(dir) else { continue }
            let brief = row["brief"] as? String ?? ""
            guard !brief.isEmpty else { continue }
            let ended = row["ended"] as? String ?? ""
            var design = Design(name: Self.name(from: brief))
            design.imported = true
            design.runDir = dir
            design.updated = formatter.date(from: row["at"] as? String ?? "") ?? .distantPast
            design.status = ended == "completed" ? .finished : ended == "cancelled" ? .stopped : .failed
            design.tokens = row["tokens"] as? Int ?? 0
            design.items = [Item(kind: .user, text: brief)]
            let stage = row["stage"] as? String ?? ""
            let seconds = Int(row["seconds"] as? Double ?? 0)
            let run = row["run"] as? String ?? ""
            let outcome = ended.isEmpty ? "ended" : ended
            design.items.append(Item(kind: .notice,
                                     text: "Run \(run) · \(outcome) at \(stage.isEmpty ? "the start" : stage) · \(clock(seconds))"))
            if let summary = row["summary"] as? String, !summary.isEmpty {
                design.items.append(Item(kind: .log, text: summary))
            }
            designs.append(design)
        }
    }

    // MARK: Text helpers

    static func name(from brief: String) -> String {
        var text = brief.trimmingCharacters(in: .whitespacesAndNewlines)
        for prefix in ["can you design ", "design ", "make ", "build ", "create ", "model ", "i want ", "i need "]
        where text.lowercased().hasPrefix(prefix) {
            text = String(text.dropFirst(prefix.count))
            break
        }
        for article in ["me a ", "me an ", "a ", "an ", "the "] where text.lowercased().hasPrefix(article) {
            text = String(text.dropFirst(article.count))
            break
        }
        let words = text.split(separator: " ").prefix(4).joined(separator: " ")
        let trimmed = words.trimmingCharacters(in: .punctuationCharacters)
        return capitalized(trimmed.isEmpty ? "New design" : trimmed)
    }

    static func capitalized(_ s: String) -> String {
        guard let first = s.first else { return s }
        return first.uppercased() + s.dropFirst()
    }

    static func oneLine(_ s: String) -> String {
        s.split(whereSeparator: \.isNewline).first.map(String.init)?
            .trimmingCharacters(in: .whitespaces) ?? ""
    }

    static func firstLine(_ s: String) -> String {
        let line = s.split(whereSeparator: \.isNewline)
            .map { $0.trimmingCharacters(in: .whitespaces) }
            .first { !$0.isEmpty } ?? ""
        return String(line.prefix(160))
    }

    static func lastLine(_ s: String) -> String {
        let line = s.split(whereSeparator: \.isNewline)
            .map { $0.trimmingCharacters(in: .whitespaces) }
            .last { !$0.isEmpty } ?? ""
        return String(line.prefix(160))
    }

    /// "run_action fillet_edges {...}" -> "fillet_edges"; a hand-written
    /// script is just "script".
    static func action(of code: String?) -> String {
        guard let code else { return "script" }
        let parts = code.split(separator: " ", maxSplits: 2)
        if parts.count >= 2, parts[0] == "run_action" { return String(parts[1]) }
        return "script"
    }

    static func describe(tool: String) -> String {
        switch tool {
        case "run_script": "Writing a script"
        case "run_program": "Running the program"
        case "run_action", "run_actions": "Running catalog actions"
        case "get_state": "Reading the design"
        case "lookup_api": "Looking up the CAD's API"
        case "research": "Looking something up"
        case "done": "Wrapping up"
        default: tool
        }
    }

    /// "3. [hole] Cut two Ø4 holes" -> ("hole", "Cut two Ø4 holes").
    static func splitStep(_ step: String) -> (String, String) {
        var text = step.trimmingCharacters(in: .whitespaces)
        if let dot = text.firstIndex(of: "."), !text[..<dot].isEmpty, text[..<dot].allSatisfy(\.isNumber) {
            text = String(text[text.index(after: dot)...]).trimmingCharacters(in: .whitespaces)
        }
        if text.hasPrefix("["), let close = text.firstIndex(of: "]") {
            let action = String(text[text.index(after: text.startIndex)..<close])
            let rest = String(text[text.index(after: close)...]).trimmingCharacters(in: .whitespaces)
            return (action, rest)
        }
        return ("", text)
    }

    static func number(_ value: Any?) -> String {
        if let d = value as? Double {
            return d == d.rounded() ? String(Int(d)) : String(format: "%.1f", d)
        }
        if let i = value as? Int { return String(i) }
        if let s = value as? String { return s }
        return value.map { "\($0)" } ?? ""
    }

    static func specSummary(_ spec: [String: Any]) -> String {
        let dims = spec["dimensions_mm"] as? [String: Any] ?? [:]
        let preferred = ["length", "width", "height", "diameter", "thickness", "depth"]
        let values = preferred.compactMap { dims[$0] }.prefix(3).map { number($0) }
        var parts: [String] = []
        if !values.isEmpty { parts.append(values.joined(separator: " × ") + " mm") }
        if let process = spec["process"] as? String, !process.isEmpty {
            parts.append(process.replacingOccurrences(of: "_", with: " "))
        }
        return parts.isEmpty ? "Specified" : parts.joined(separator: ", ")
    }

    static func history(_ value: Any?) -> [[String: String]] {
        (value as? [[String: Any]] ?? []).map { turn in
            turn.reduce(into: [String: String]()) { $0[$1.key] = "\($1.value)" }
        }
    }
}

// MARK: - New project folders

/// Adding a project makes a folder of its own inside the one the user picked,
/// so a project made in Downloads is a new folder in Downloads rather than
/// Downloads itself, and every run's results land in a place that is the
/// project's alone. Projects added before this keep the folder they were given.
enum ProjectFolder {
    enum Failure: Error, Equatable {
        /// The name is empty, a dot, or has a character a folder name cannot.
        case badName
        /// The folder could not be made; the system's reason.
        case cannotCreate(String)

        var message: String {
            switch self {
            case .badName: "Choose a name without slashes or colons."
            case .cannotCreate(let reason): "The folder could not be made: \(reason)"
            }
        }
    }

    /// The name offered when a folder is picked.
    static func defaultName(for parent: URL) -> String {
        "\(parent.lastPathComponent) Designs"
    }

    /// The name as it will be used, or nil when it cannot be a folder's name.
    static func clean(_ name: String) -> String? {
        let trimmed = name.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty, trimmed != ".", trimmed != "..",
              !trimmed.contains("/"), !trimmed.contains(":") else { return nil }
        return trimmed
    }

    /// Make *name* inside *parent*. A folder of that name that is already there
    /// is used as it is, with nothing in it touched: the user typed the name.
    static func create(named name: String, in parent: URL) -> Result<URL, Failure> {
        guard let name = clean(name) else { return .failure(.badName) }
        let folder = parent.appendingPathComponent(name, isDirectory: true)
        var isDirectory: ObjCBool = false
        if FileManager.default.fileExists(atPath: folder.path, isDirectory: &isDirectory) {
            return isDirectory.boolValue ? .success(folder)
                : .failure(.cannotCreate("a file named \(name) is already there."))
        }
        do {
            try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: false)
            return .success(folder)
        } catch {
            return .failure(.cannotCreate((error as NSError).localizedFailureReason ?? error.localizedDescription))
        }
    }
}

// MARK: - Persistence

enum Store {
    static var folder: URL {
        let base = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
        let url = base.appendingPathComponent("Athena", isDirectory: true)
        try? FileManager.default.createDirectory(at: url, withIntermediateDirectories: true)
        return url
    }

    static var rendersFolder: URL {
        let url = folder.appendingPathComponent("renders", isDirectory: true)
        try? FileManager.default.createDirectory(at: url, withIntermediateDirectories: true)
        return url
    }

    private static var file: URL { folder.appendingPathComponent("designs.json") }

    static func load() -> [Design] {
        guard let data = try? Data(contentsOf: file),
              let designs = try? JSONDecoder().decode([Design].self, from: data) else { return [] }
        return designs
    }

    private static var projectsFile: URL { folder.appendingPathComponent("projects.json") }

    static func loadProjects() -> [Project] {
        guard let data = try? Data(contentsOf: projectsFile),
              let projects = try? JSONDecoder().decode([Project].self, from: data) else { return [] }
        return projects
    }

    static func saveProjects(_ projects: [Project]) {
        guard let data = try? JSONEncoder().encode(projects) else { return }
        try? data.write(to: projectsFile, options: .atomic)
    }

    static func save(_ designs: [Design]) {
        guard let data = try? JSONEncoder().encode(designs) else { return }
        try? data.write(to: file, options: .atomic)
    }
}

/// "now", "12m", "2h", "3d" — the compact age Codex-style thread lists use.
func shortAge(_ date: Date, now: Date = .now) -> String {
    let s = max(0, Int(now.timeIntervalSince(date)))
    switch s {
    case ..<60: return "now"
    case ..<3600: return "\(s / 60)m"
    case ..<86400: return "\(s / 3600)h"
    case ..<(7 * 86400): return "\(s / 86400)d"
    default: return "\(s / (7 * 86400))w"
    }
}

func clock(_ seconds: Int) -> String {
    let s = max(0, seconds)
    if s >= 3600 { return String(format: "%d:%02d:%02d", s / 3600, s / 60 % 60, s % 60) }
    return String(format: "%d:%02d", s / 60, s % 60)
}
