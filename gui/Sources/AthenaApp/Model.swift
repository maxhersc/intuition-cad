import AppKit
import Foundation
import Observation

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
}

struct Item: Identifiable, Codable, Hashable {
    enum Kind: String, Codable {
        /// What the user wrote. `image` is the photo they attached.
        case user
        /// Athena's prose — a chat reply, the run's closing summary.
        case text
        /// A pipeline run, drawn as the stage card.
        case run
        /// The latest render. `image` is Athena's own copy of the file.
        case render
        /// A clarifying question; `answered` once the user has replied.
        case question
        /// A run that failed, in the pipeline's own words.
        case error
        /// A quiet line from the app or the pipeline.
        case notice
        /// A past run's summary.txt, for runs made before this app.
        case log
    }

    var id = UUID()
    var kind: Kind
    var text: String = ""
    var image: String?
    var run: Run?
    var answered = false
}

enum DesignStatus: String, Codable {
    case idle, running, waiting, paused, finished, stopped, failed

    var label: String {
        switch self {
        case .idle: "Ready"
        case .running: "Working"
        case .waiting: "Needs your answer"
        case .paused: "Paused"
        case .finished: "Finished"
        case .stopped: "Stopped"
        case .failed: "Failed"
        }
    }
}

struct Parameter: Codable, Hashable {
    var name: String
    var value: String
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
    /// The orchestrator's view of the conversation, handed back by the bridge
    /// after every turn and sent with the next one.
    var history: [[String: String]] = []
    var attachment: String?
    var parameters: [Parameter] = []
    var tokens = 0
    var imported = false
    var runDir: String?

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

// MARK: - App state

struct FusionStatus: Equatable {
    var responded = false
    var installed = false
    var watching: [String] = []
    var matches = false
}

@Observable
final class AppModel {
    var designs: [Design] = []
    var selection: Design.ID?
    var search = ""
    /// Which design the pipeline is working on, if any. One at a time: Fusion
    /// has one active document.
    var busySession: Design.ID?
    /// The photo attached in the new-design composer, before a design exists.
    var draftAttachment: String?
    var composerNotice: String?

    // Bridge status, from its `ready` event.
    var keyOK = true
    var fusion = FusionStatus()
    var providerName = "cloud"
    var providerShort = ""
    var providerNotice: String?
    var root = ""
    var installOutput: String?
    /// Help > Welcome to Athena replays the onboarding.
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
    private let live: Bool

    init(live: Bool = true) {
        self.live = live
        keepAwake = UserDefaults.standard.object(forKey: "keepAwake") as? Bool ?? true
        bridge.onEvent = { [weak self] event in self?.apply(event) }
        guard live else { return }
        designs = Store.load()
        startBridge()
    }

    // MARK: Settings the bridge is launched with

    var projectPath: String {
        let stored = UserDefaults.standard.string(forKey: "projectPath") ?? ""
        if !stored.isEmpty { return (stored as NSString).expandingTildeInPath }
        return Bundle.main.object(forInfoDictionaryKey: "AthenaProjectPath") as? String ?? ""
    }

    var pythonPath: String {
        let stored = UserDefaults.standard.string(forKey: "pythonPath") ?? ""
        if !stored.isEmpty { return (stored as NSString).expandingTildeInPath }
        return Bundle.main.object(forInfoDictionaryKey: "AthenaPython") as? String ?? "/usr/bin/python3"
    }

    func startBridge() {
        busySession = nil
        for i in designs.indices where designs[i].isActive {
            designs[i].status = .stopped
        }
        bridge.start(python: pythonPath, root: projectPath)
        bridge.send(["cmd": "set", "keep_awake": keepAwake])
    }

    // MARK: Lookups

    var selected: Design? {
        guard let selection else { return nil }
        return designs.first { $0.id == selection }
    }

    private func index(of id: Design.ID) -> Int? {
        designs.firstIndex { $0.id == id }
    }

    var busyDesign: Design? {
        guard let busySession else { return nil }
        return designs.first { $0.id == busySession }
    }

    // MARK: User actions

    func newDesign() {
        selection = nil
        composerNotice = nil
    }

    /// Send what the user typed. Answers a waiting question, or starts a run.
    func send(_ raw: String, demo: Bool = false) {
        let text = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty else { return }
        composerNotice = nil

        if let id = selection, let i = index(of: id) {
            if designs[i].status == .waiting && busySession == id {
                designs[i].items.append(Item(kind: .user, text: text))
                bridge.send(["cmd": "answer", "text": text])
                touch(i)
                return
            }
            guard busySession == nil else {
                composerNotice = busyMessage
                return
            }
            start(designIndex: i, text: text, demo: demo)
        } else {
            guard busySession == nil else {
                composerNotice = busyMessage
                return
            }
            var design = Design(name: Self.name(from: text))
            design.attachment = draftAttachment
            draftAttachment = nil
            designs.insert(design, at: 0)
            selection = design.id
            start(designIndex: 0, text: text, demo: demo)
        }
    }

    private var busyMessage: String {
        "\(busyDesign?.name ?? "Another design") is still running. Stop it first, or wait for it to finish."
    }

    private func start(designIndex i: Int, text: String, demo: Bool) {
        designs[i].items.append(Item(kind: .user, text: text, image: designs[i].attachment))
        designs[i].status = .running
        busySession = designs[i].id
        var command: [String: Any] = [
            "cmd": "input", "session": designs[i].id.uuidString, "text": text,
            "history": designs[i].history, "demo": demo,
        ]
        if let image = designs[i].attachment { command["image"] = image }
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

    func switchProvider(local: Bool) {
        providerNotice = nil
        bridge.send(["cmd": "provider", "which": local ? "local" : "cloud"])
    }

    func installAddin() {
        installOutput = "Installing…"
        bridge.send(["cmd": "install_addin"])
    }

    func refreshStatus() {
        bridge.send(["cmd": "refresh"])
    }

    func rename(_ id: Design.ID, to name: String) {
        guard let i = index(of: id), !name.isEmpty else { return }
        designs[i].name = name
        designs[i].named = true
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
            let message = e["message"] as? String ?? ""
            providerNotice = message.isEmpty ? nil : message
        default:
            guard let sid = e["session"] as? String, let id = UUID(uuidString: sid),
                  let i = index(of: id) else {
                if kind == "notice", let text = e["text"] as? String {
                    if installOutput != nil { installOutput = text } else { composerNotice = text }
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
        if let f = e["fusion"] as? [String: Any] {
            fusion = FusionStatus(responded: f["responded"] as? Bool ?? false,
                                  installed: f["installed"] as? Bool ?? false,
                                  watching: f["watching"] as? [String] ?? [],
                                  matches: f["matches"] as? Bool ?? false)
        }
    }

    private func providerInfo(_ p: [String: Any]?) {
        guard let p else { return }
        providerName = p["name"] as? String ?? providerName
        providerShort = p["short"] as? String ?? providerShort
    }

    private func runState(_ e: [String: Any]) {
        let state = e["state"] as? String ?? ""
        guard let sid = e["session"] as? String, let id = UUID(uuidString: sid) else { return }
        if state == "idle" {
            if busySession == id { busySession = nil }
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
            if let params = e["parameters"] as? [[String: Any]], !params.isEmpty {
                designs[i].parameters = params.map {
                    Parameter(name: $0["name"] as? String ?? "", value: Self.number($0["expression"]))
                }
            }
        case "render":
            if let path = e["path"] as? String { addRender(i, from: path) }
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
            designs[i].items.append(Item(kind: .question, text: e["question"] as? String ?? ""))
            designs[i].status = .waiting
        case "pause_answered":
            if let q = designs[i].items.lastIndex(where: { $0.kind == .question && !$0.answered }) {
                designs[i].items[q].answered = true
            }
            designs[i].status = .running
        case "pipeline_done":
            finishRun(i, as: .done)
            if let summary = e["summary"] as? String, !summary.isEmpty {
                designs[i].items.append(Item(kind: .text, text: summary))
            }
        case "chat":
            designs[i].items.append(Item(kind: .text, text: e["text"] as? String ?? ""))
        case "finished":
            finishRun(i, as: .done)
            designs[i].history = Self.history(e["history"])
            designs[i].tokens += e["tokens"] as? Int ?? 0
            designs[i].status = designs[i].items.contains(where: { $0.kind == .run }) ? .finished : .idle
            scheduleSave()
        case "failed":
            let cancelled = e["cancelled"] as? Bool ?? false
            finishRun(i, as: cancelled ? .stopped : .failed)
            designs[i].history = Self.history(e["history"])
            let message = e["message"] as? String ?? (cancelled ? "Stopped." : "The run failed.")
            designs[i].items.append(Item(kind: cancelled ? .notice : .error, text: message))
            designs[i].status = cancelled ? .stopped : .failed
            scheduleSave()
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

    /// Copy Fusion's render into Athena's own folder: the pipeline overwrites
    /// `latest_render.png` on every build, and the conversation should keep
    /// showing what each run actually made.
    private func addRender(_ i: Int, from path: String) {
        let designID = designs[i].id
        let runCount = designs[i].items.filter { $0.kind == .run }.count
        let stamp = Int(Date.now.timeIntervalSince1970 * 1000)
        let dest = Store.rendersFolder
            .appendingPathComponent("\(designID.uuidString)-\(runCount)-\(stamp).png")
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
        } else {
            let item = Item(kind: .render, image: dest.path)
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
        case "run_action", "run_actions": "Running catalog actions"
        case "get_state": "Reading the design"
        case "lookup_api": "Looking up the Fusion API"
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
