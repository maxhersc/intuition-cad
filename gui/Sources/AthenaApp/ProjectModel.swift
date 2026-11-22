import AppKit
import Foundation
import Observation
import SceneKit

// The Project page's data (GITHUB.md): the project folder as a git repository
// and its GitHub side, as `git_bridge.py` reports it. Every answer is one
// `git` event `{op, project, ok, message, data}`; `ProjectStore.take` files
// it. Nothing here runs git: the bridge does, and this only shows it.

/// A design changed in a commit, a comparison or the working folder.
struct GitDesignChange: Identifiable, Equatable, Hashable {
    var id: String { path }
    var path: String
    var name: String
    var status: String
    var summary: String
    var lines: [String]
    var isDesign: Bool

    init(_ d: [String: Any]) {
        path = d["path"] as? String ?? ""
        let fallback = (path as NSString).lastPathComponent
        name = d["name"] as? String ?? fallback
        status = d["status"] as? String ?? "modified"
        summary = d["summary"] as? String ?? ""
        lines = d["lines"] as? [String] ?? []
        isDesign = d["design"] as? Bool ?? path.hasSuffix(".athena")
    }
}

struct GitStatus: Equatable {
    var project: String
    var name: String
    var hasGit: Bool
    var repo: Bool
    var branch = ""
    var upstream: String?
    var ahead = 0
    var behind = 0
    var remote: String?
    var github: (owner: String, repo: String)?
    var merging = false
    var changes: [GitDesignChange] = []
    var unnamed = 0
    var hasCommits = false
    var draft = ""

    init(_ d: [String: Any]) {
        project = d["project"] as? String ?? ""
        name = d["name"] as? String ?? ""
        hasGit = d["has_git"] as? Bool ?? true
        repo = d["repo"] as? Bool ?? false
        branch = d["branch"] as? String ?? ""
        upstream = d["upstream"] as? String
        ahead = d["ahead"] as? Int ?? 0
        behind = d["behind"] as? Int ?? 0
        remote = d["remote"] as? String
        if let g = d["github"] as? [String: Any], let o = g["owner"] as? String, let r = g["repo"] as? String {
            github = (o, r)
        }
        merging = d["merging"] as? Bool ?? false
        changes = (d["changes"] as? [[String: Any]] ?? []).map(GitDesignChange.init)
        unnamed = d["unnamed"] as? Int ?? 0
        hasCommits = d["has_commits"] as? Bool ?? false
        draft = d["draft"] as? String ?? ""
    }

    static func == (a: GitStatus, b: GitStatus) -> Bool {
        a.project == b.project && a.repo == b.repo && a.branch == b.branch && a.ahead == b.ahead
            && a.behind == b.behind && a.changes == b.changes && a.unnamed == b.unnamed
            && a.merging == b.merging && a.remote == b.remote && a.draft == b.draft
    }

    /// Something to commit: changes in the folder, or automatic saves not yet named.
    var hasSomethingToCommit: Bool { !changes.isEmpty || unnamed > 0 }
    var conflicts: [GitDesignChange] { changes.filter { $0.status == "conflicted" } }
    var githubURL: URL? {
        github.flatMap { URL(string: "https://github.com/\($0.owner)/\($0.repo)") }
    }
}

struct GitCommit: Identifiable, Equatable, Hashable {
    var id: String { sha }
    var sha: String
    var short: String
    var parents: [String]
    var author: String
    var date: Date?
    var subject: String
    var body: String
    var refs: [String]
    var auto: Bool
    var designs: [GitDesignChange]
    /// Filled in by `commit_detail`: each design's file hash before and after.
    var parent: String?

    init(_ d: [String: Any]) {
        sha = d["sha"] as? String ?? ""
        short = d["short"] as? String ?? String(sha.prefix(7))
        parents = d["parents"] as? [String] ?? []
        author = d["author"] as? String ?? ""
        date = (d["date"] as? String).flatMap(GitDates.parse)
        subject = d["subject"] as? String ?? ""
        body = d["body"] as? String ?? ""
        refs = d["refs"] as? [String] ?? []
        auto = d["auto"] as? Bool ?? false
        designs = (d["designs"] as? [[String: Any]] ?? []).map(GitDesignChange.init)
        parent = d["parent"] as? String
    }

    /// The body without the automatic-save marker.
    var message: String {
        body.replacingOccurrences(of: "Athena-Auto: yes", with: "")
            .trimmingCharacters(in: .whitespacesAndNewlines)
    }
}

/// One row of History: a commit, or a run of automatic saves folded together.
struct HistoryRow: Identifiable, Equatable {
    var id: String { commits.first?.sha ?? UUID().uuidString }
    var commits: [GitCommit]
    var folded: Bool { commits.count > 1 }

    /// Consecutive automatic commits become one row (GITHUB.md §9, Q5); a
    /// commit someone named is always a row of its own.
    static func group(_ commits: [GitCommit]) -> [HistoryRow] {
        var rows: [HistoryRow] = []
        for c in commits {
            if c.auto, let last = rows.last, last.commits.last?.auto == true {
                rows[rows.count - 1].commits.append(c)
            } else {
                rows.append(HistoryRow(commits: [c]))
            }
        }
        return rows
    }

    var title: String {
        guard folded else { return commits.first?.subject ?? "" }
        let names = Array(Set(commits.flatMap { $0.designs.map(\.name) })).sorted()
        let what = names.isEmpty ? "the project" : names.prefix(2).joined(separator: ", ")
            + (names.count > 2 ? " and \(names.count - 2) more" : "")
        return "\(commits.count) saves to \(what)"
    }

    var span: String {
        guard let newest = commits.first?.date else { return "" }
        guard folded, let oldest = commits.last?.date else { return GitDates.ago(newest) }
        let f = DateFormatter()
        f.timeStyle = .short
        f.dateStyle = Calendar.current.isDateInToday(newest) ? .none : .medium
        return "\(f.string(from: oldest)) to \(f.string(from: newest))"
    }
}

struct GitBranch: Identifiable, Equatable, Hashable {
    var id: String { name }
    var name: String
    var remote: Bool
    var current: Bool
    var ahead: Int
    var behind: Int
    var upstream: String?
    var author: String
    var date: Date?
    var subject: String

    init(_ d: [String: Any]) {
        name = d["name"] as? String ?? ""
        remote = d["remote"] as? Bool ?? false
        current = d["current"] as? Bool ?? false
        ahead = d["ahead"] as? Int ?? 0
        behind = d["behind"] as? Int ?? 0
        upstream = d["upstream"] as? String
        author = d["author"] as? String ?? ""
        date = (d["date"] as? String).flatMap(GitDates.parse)
        subject = d["subject"] as? String ?? ""
    }

    var shortName: String { remote ? String(name.split(separator: "/", maxSplits: 1).last ?? "") : name }
}

struct GitTimelineEntry: Identifiable, Equatable {
    var id = UUID()
    var kind: String
    var author: String
    var state: String?
    var body: String
    var date: Date?
    var path: String?

    init(_ d: [String: Any]) {
        kind = d["kind"] as? String ?? "comment"
        author = (d["author"] as? [String: Any])?["login"] as? String ?? ""
        state = d["state"] as? String
        body = d["body"] as? String ?? ""
        date = (d["date"] as? String).flatMap(GitDates.parse)
        path = d["path"] as? String
    }

    var verb: String {
        switch state {
        case "APPROVED": "approved"
        case "CHANGES_REQUESTED": "asked for changes"
        case "COMMENTED": "reviewed"
        case "DISMISSED": "review dismissed"
        default: "commented"
        }
    }
}

struct GitPull: Identifiable, Equatable {
    var id: Int { number }
    var number: Int
    var title: String
    var body: String
    var state: String
    var draft: Bool
    var author: String
    var head: String
    var base: String
    var headSHA: String
    var baseSHA: String
    var url: URL?
    var updated: Date?
    var comments: Int
    var designs: [GitDesignChange] = []
    var designsProblem: String?
    var timeline: [GitTimelineEntry] = []
    var checks: [(name: String, status: String, conclusion: String?)] = []
    var mergeable: Bool?

    init(_ d: [String: Any]) {
        number = d["number"] as? Int ?? 0
        title = d["title"] as? String ?? ""
        body = d["body"] as? String ?? ""
        state = d["state"] as? String ?? "open"
        draft = d["draft"] as? Bool ?? false
        author = (d["author"] as? [String: Any])?["login"] as? String ?? ""
        head = d["head"] as? String ?? ""
        base = d["base"] as? String ?? ""
        headSHA = d["head_sha"] as? String ?? ""
        baseSHA = d["base_sha"] as? String ?? ""
        url = (d["url"] as? String).flatMap(URL.init(string:))
        updated = (d["updated"] as? String).flatMap(GitDates.parse)
        comments = d["comments"] as? Int ?? 0
        designs = (d["designs"] as? [[String: Any]] ?? []).map(GitDesignChange.init)
        designsProblem = d["designs_problem"] as? String
        timeline = (d["timeline"] as? [[String: Any]] ?? []).map(GitTimelineEntry.init)
        checks = (d["checks"] as? [[String: Any]] ?? []).map {
            ($0["name"] as? String ?? "", $0["status"] as? String ?? "", $0["conclusion"] as? String)
        }
        mergeable = d["mergeable"] as? Bool
    }

    static func == (a: GitPull, b: GitPull) -> Bool {
        a.number == b.number && a.title == b.title && a.state == b.state && a.designs == b.designs
            && a.timeline == b.timeline && a.body == b.body
    }
}

struct GitIssue: Identifiable, Equatable {
    var id: Int { number }
    var number: Int
    var title: String
    var body: String
    var state: String
    var author: String
    var labels: [String]
    var comments: Int
    var updated: Date?
    var url: URL?
    var timeline: [GitTimelineEntry] = []

    init(_ d: [String: Any]) {
        number = d["number"] as? Int ?? 0
        title = d["title"] as? String ?? ""
        body = d["body"] as? String ?? ""
        state = d["state"] as? String ?? "open"
        author = (d["author"] as? [String: Any])?["login"] as? String ?? ""
        labels = d["labels"] as? [String] ?? []
        comments = d["comments"] as? Int ?? 0
        updated = (d["updated"] as? String).flatMap(GitDates.parse)
        url = (d["url"] as? String).flatMap(URL.init(string:))
        timeline = (d["timeline"] as? [[String: Any]] ?? []).map(GitTimelineEntry.init)
    }
}

struct GitRelease: Identifiable, Equatable {
    var id: Int
    var tag: String
    var name: String
    var body: String
    var date: Date?
    var url: URL?
    var assets: [(name: String, url: URL?)]

    init(_ d: [String: Any]) {
        id = d["id"] as? Int ?? 0
        tag = d["tag"] as? String ?? ""
        name = d["name"] as? String ?? tag
        body = d["body"] as? String ?? ""
        date = (d["date"] as? String).flatMap(GitDates.parse)
        url = (d["url"] as? String).flatMap(URL.init(string:))
        assets = (d["assets"] as? [[String: Any]] ?? []).map {
            ($0["name"] as? String ?? "", ($0["url"] as? String).flatMap(URL.init(string:)))
        }
    }

    static func == (a: GitRelease, b: GitRelease) -> Bool { a.id == b.id && a.tag == b.tag && a.body == b.body }
}

struct GitPerson: Identifiable, Equatable {
    var id: String { login }
    var login: String
    var role: String
}

/// A picture of a design at one version: where its mesh is, or why not.
struct GitPicture: Equatable {
    var mesh: String?
    var problem: String?
}

enum GitDates {
    static func parse(_ s: String) -> Date? {
        let f = ISO8601DateFormatter()
        if let d = f.date(from: s) { return d }
        f.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        return f.date(from: s)
    }

    static func ago(_ date: Date?) -> String {
        guard let date else { return "" }
        let f = RelativeDateTimeFormatter()
        f.unitsStyle = .short
        return f.localizedString(for: date, relativeTo: .now)
    }
}

/// The page's sections.
enum ProjectSection: String, CaseIterable, Identifiable {
    case changes, history, branches, pulls, issues, releases, people
    var id: String { rawValue }

    var title: String {
        switch self {
        case .changes: "Changes"
        case .history: "History"
        case .branches: "Branches"
        case .pulls: "Pull Requests"
        case .issues: "Issues"
        case .releases: "Releases"
        case .people: "People"
        }
    }

    var symbol: String {
        switch self {
        case .changes: "plus.forwardslash.minus"
        case .history: "clock.arrow.circlepath"
        case .branches: "arrow.triangle.branch"
        case .pulls: "arrow.triangle.pull"
        case .issues: "exclamationmark.circle"
        case .releases: "tag"
        case .people: "person.2"
        }
    }

    /// The sections that need the project to be on GitHub.
    var needsGitHub: Bool { [.pulls, .issues, .releases, .people].contains(self) }
}

/// The pull request a design file is in, for the sidebar's badge.
struct DesignPull: Equatable {
    var number: Int
    var state: String
    var draft: Bool
    var url: URL?
    var title: String

    init(_ d: [String: Any]) {
        number = d["number"] as? Int ?? 0
        state = d["state"] as? String ?? "open"
        draft = d["draft"] as? Bool ?? false
        url = (d["url"] as? String).flatMap(URL.init(string:))
        title = d["title"] as? String ?? ""
    }
}

/// The words a pull request for the current branch would open with, written
/// by the bridge from what changed (`git_repo.draft_pull`).
struct PullDraft: Equatable {
    var base: String
    var title: String
    var body: String
    /// What the branch holds that the base does not: 0 is nothing to propose.
    var commits: Int
    /// The designs the branch changes against the base, in words.
    var changes: [GitDesignChange]

    init(_ d: [String: Any]) {
        changes = (d["files"] as? [[String: Any]] ?? []).map(GitDesignChange.init)
        base = d["base"] as? String ?? "main"
        title = d["title"] as? String ?? ""
        body = d["body"] as? String ?? ""
        commits = d["commits"] as? Int ?? 0
    }
}

@Observable
final class ProjectStore {
    /// Statuses by project folder: the Commit button reads the selected
    /// design's, the page the one it is showing.
    var statuses: [String: GitStatus] = [:]
    var section: ProjectSection = .changes
    var commits: [String: [GitCommit]] = [:]
    var commitDetails: [String: GitCommit] = [:]
    var branches: [String: [GitBranch]] = [:]
    /// Pull requests and issues by project and state ("open", "closed", "all"):
    /// each state is its own list, so a list never stands in for another and
    /// one not yet answered is absent (still loading), not empty.
    var pulls: [String: [GitPull]] = [:]
    var pullState = "open"
    var pullDetails: [Int: GitPull] = [:]
    var issues: [String: [GitIssue]] = [:]
    var issueState = "open"
    var issueDetails: [Int: GitIssue] = [:]
    var releases: [String: [GitRelease]] = [:]
    var people: [String: [GitPerson]] = [:]
    static func listKey(_ project: String, _ state: String) -> String { normal(project) + "|" + state }
    /// The pull requests of the state the page is showing, nil until they arrive.
    func shownPulls(of project: String) -> [GitPull]? { pulls[Self.listKey(project, pullState)] }
    /// The issues of the state the page is showing, nil until they arrive.
    func shownIssues(of project: String) -> [GitIssue]? { issues[Self.listKey(project, issueState)] }
    var mergePreview: (branch: String, designs: [GitDesignChange])?
    /// Each project's design files and the pull request one is in, by
    /// project folder and then path relative to it.
    var designPulls: [String: [String: DesignPull]] = [:]
    /// Each project's drafted pull request, by project folder.
    var pullDrafts: [String: PullDraft] = [:]
    /// Pictures by "sha|path" (sha "" is the file on disk).
    var pictures: [String: GitPicture] = [:]
    @ObservationIgnored var askedPictures: Set<String> = []
    /// Ops waiting for an answer, so buttons can show they are working.
    var working: Set<String> = []
    /// The last thing an op said, and whether it went well.
    var outcome: (ok: Bool, text: String)?
    /// Each section's own trouble (not on GitHub, not signed in), by section.
    var problems: [ProjectSection: String] = [:]
    var conflicts: [String] = []
    /// The detail a section shows on its right, if any.
    var openCommit: String?
    var openPull: Int?
    var openIssue: Int?

    static func key(_ sha: String, _ path: String) -> String { "\(sha)|\(path)" }

    /// The pull request *file* (a design's `.athena` path) is in, if any.
    func pull(for file: String?, in project: String?) -> DesignPull? {
        guard let file, let project else { return nil }
        let root = Self.normal(project)
        let path = Self.normal(file)
        guard path.hasPrefix(root + "/") else { return nil }
        return designPulls[root]?[String(path.dropFirst(root.count + 1))]
    }

    func status(for project: String?) -> GitStatus? {
        guard let project else { return nil }
        return statuses[Self.normal(project)]
    }

    static func normal(_ path: String) -> String {
        URL(fileURLWithPath: path).resolvingSymlinksInPath().standardizedFileURL.path
    }

    /// File one `git` event. Returns the op.
    @discardableResult
    func take(_ e: [String: Any]) -> String {
        let op = e["op"] as? String ?? ""
        let ok = e["ok"] as? Bool ?? false
        let message = e["message"] as? String ?? ""
        let project = Self.normal(e["project"] as? String ?? "")
        let data = e["data"]
        working.remove(op)
        // The sidebar's badges are a convenience: a project that is not on
        // GitHub, or a sign-in that is missing, is not worth a word anywhere.
        if op == "design_pulls", !ok { return op }
        let quiet: Set<String> = ["status", "log", "branches", "commit_detail", "pulls", "pull_detail",
                                  "issues", "issue_detail", "releases", "people", "merge_preview",
                                  "committed", "compare", "me", "design_pulls", "pull_draft"]
        if !ok, let section = Self.section(of: op) {
            problems[section] = message
        }
        if !quiet.contains(op) || !ok, !message.isEmpty {
            outcome = (ok, message)
        }
        guard ok || op == "merge" || op == "pull" else { return op }
        let d = data as? [String: Any] ?? [:]
        switch op {
        case "status":
            statuses[project] = GitStatus(d)
        case "log":
            commits[project] = (d["commits"] as? [[String: Any]] ?? []).map(GitCommit.init)
        case "commit_detail":
            let c = GitCommit(d)
            commitDetails[c.sha] = c
        case "branches":
            branches[project] = (d["branches"] as? [[String: Any]] ?? []).map(GitBranch.init)
        case "merge_preview":
            mergePreview = (d["branch"] as? String ?? "",
                            (d["designs"] as? [[String: Any]] ?? []).map(GitDesignChange.init))
        case "merge", "pull":
            conflicts = d["conflicts"] as? [String] ?? []
        case "pull_draft":
            pullDrafts[project] = PullDraft(d)
        case "design_pulls":
            designPulls[project] = (d["designs"] as? [String: [String: Any]] ?? [:]).mapValues(DesignPull.init)
        case "pulls":
            problems[.pulls] = nil
            pulls[Self.listKey(project, d["state"] as? String ?? "open")] =
                (d["pulls"] as? [[String: Any]] ?? []).map(GitPull.init)
        case "pull_detail":
            let p = GitPull(d)
            pullDetails[p.number] = p
        case "issues":
            problems[.issues] = nil
            issues[Self.listKey(project, d["state"] as? String ?? "open")] =
                (d["issues"] as? [[String: Any]] ?? []).map(GitIssue.init)
        case "issue_detail":
            let i = GitIssue(d)
            issueDetails[i.number] = i
        case "issue_create":
            openIssue = d["number"] as? Int
        case "pull_create":
            openPull = d["number"] as? Int
        case "releases":
            problems[.releases] = nil
            releases[project] = (d["releases"] as? [[String: Any]] ?? []).map(GitRelease.init)
        case "people":
            problems[.people] = nil
            people[project] = (d["people"] as? [[String: Any]] ?? []).map {
                GitPerson(login: $0["login"] as? String ?? "", role: $0["role"] as? String ?? "")
            }
        default: break
        }
        return op
    }

    func takePicture(_ e: [String: Any]) {
        let key = Self.key(e["sha"] as? String ?? "", e["path"] as? String ?? "")
        pictures[key] = e["ok"] as? Bool == true
            ? GitPicture(mesh: e["mesh"] as? String, problem: nil)
            : GitPicture(mesh: nil, problem: e["message"] as? String ?? "No picture.")
    }

    static func section(of op: String) -> ProjectSection? {
        switch op {
        case "pulls", "pull_detail", "pull_create", "pull_merge", "review": .pulls
        case "issues", "issue_detail", "issue_create": .issues
        case "releases", "release_create": .releases
        case "people", "invite": .people
        default: nil
        }
    }

    // MARK: Pictures of the parts

    @ObservationIgnored private var thumbnails: [String: NSImage] = [:]

    /// A small picture of the part in the mesh at *path*, drawn once and kept.
    /// The mesh's name is the design file's git hash, so it never goes stale.
    func thumbnail(path: String, side: CGFloat) async -> NSImage? {
        let key = "\(path)@\(Int(side))"
        if let hit = thumbnails[key] { return hit }
        await Task.yield()
        let file = URL(fileURLWithPath: path).deletingPathExtension().appendingPathExtension("thumb-\(Int(side)).png")
        if let saved = NSImage(contentsOf: file) {
            saved.size = NSSize(width: side, height: side)
            thumbnails[key] = saved
            return saved
        }
        guard let bodies = PartMesh.load(path: path) else { return nil }
        let image = Self.render(bodies, side: side)
        thumbnails[key] = image
        if let image, let tiff = image.tiffRepresentation,
           let png = NSBitmapImageRep(data: tiff)?.representation(using: .png, properties: [:]) {
            try? png.write(to: file, options: .atomic)
        }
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
