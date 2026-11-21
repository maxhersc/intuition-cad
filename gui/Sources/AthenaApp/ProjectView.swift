import AppKit
import SwiftUI

// The Project page (GITHUB.md): the project folder as a git repository and
// its GitHub side, drawn as parts, never as recipes or JSON. It takes the
// window's place as the Library did, and every button here is one `git`
// command (`ProjectActions.swift`, `git_bridge.py`).

struct ProjectView: View {
    @Environment(AppModel.self) private var model

    var body: some View {
        let store = model.git
        VStack(spacing: 0) {
            if let project = model.gitProject {
                ProjectHeader(project: project)
                SectionBar()
                Rectangle().fill(Ground.line).frame(height: 1)
                ScrollView {
                    content(project, store.status(for: project.path))
                        // Lined up with the name and the tabs above it, not
                        // floating in the middle of a wide window.
                        .frame(maxWidth: 1120, alignment: .leading)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .padding(.horizontal, 28)
                        .padding(.vertical, 22)
                }
                if let outcome = store.outcome {
                    OutcomeBar(ok: outcome.ok, text: outcome.text) { store.outcome = nil }
                }
            } else {
                ContentUnavailableView("No project yet", systemImage: "folder",
                                       description: Text("Add a project folder in the sidebar first."))
            }
        }
        .background(Ground.chat)
        .onChange(of: store.section) { model.refreshProject() }
        .onChange(of: model.gitProjectID) { model.refreshProject() }
    }

    @ViewBuilder
    private func content(_ project: Project, _ status: GitStatus?) -> some View {
        let section = model.git.section
        if let status, !status.hasGit {
            Notice(symbol: "exclamationmark.triangle", title: "git isn't installed",
                   text: "Install Apple's Command Line Tools to track changes: run xcode-select --install in Terminal.")
        } else if let status, !status.repo {
            StartTracking(project: project)
        } else if status == nil {
            SkeletonRows(count: 5).padding(24)
        } else if let status {
            if section.needsGitHub && status.github == nil {
                Publish(project: project, status: status)
            } else {
                switch section {
                case .changes: ChangesSection(project: project, status: status)
                case .history: HistorySection(project: project)
                case .branches: BranchesSection(project: project, status: status)
                case .pulls: PullsSection(project: project, status: status)
                case .issues: IssuesSection(project: project)
                case .releases: ReleasesSection(project: project)
                case .people: PeopleSection(project: project)
                }
            }
        }
    }
}

// MARK: - Header

private struct ProjectHeader: View {
    @Environment(AppModel.self) private var model
    let project: Project

    var body: some View {
        let status = model.git.status(for: project.path)
        HStack(spacing: 14) {
            Menu {
                ForEach(model.orderedProjects) { p in
                    Button(p.name) { model.gitProjectID = p.id }
                }
            } label: {
                HStack(spacing: 8) {
                    FolderGlyph(open: false).frame(width: 22, height: 18)
                    Text(project.name).font(.system(size: 22, weight: .semibold))
                    // Says the name is a menu of the other projects.
                    Image(systemName: "chevron.down")
                        .font(.system(size: 13, weight: .semibold))
                        .foregroundStyle(.secondary)
                        .padding(.leading, 2)
                        .frame(width: 22, height: 28)
                }
                // The whole line is the button, the arrow and the gaps too.
                .contentShape(Rectangle())
            }
            .menuStyle(.button)
            .menuIndicator(.hidden)
            .buttonStyle(.plain)
            .fixedSize()

            if let status, status.repo {
                BranchMenu(project: project, status: status)
            }
            Spacer()
            if let status, status.repo { SyncButtons(project: project, status: status) }
        }
        .padding(.horizontal, 28)
        .padding(.top, 18)
        .padding(.bottom, 12)
    }
}

private struct BranchMenu: View {
    @Environment(AppModel.self) private var model
    let project: Project
    let status: GitStatus
    @State private var naming = false
    @State private var name = ""

    var body: some View {
        Menu {
            let local = (model.git.branches[ProjectStore.normal(project.path)] ?? []).filter { !$0.remote }
            ForEach(local) { b in
                Button {
                    if !b.current { model.gitSend("switch", project: project, ["name": b.name]) }
                } label: {
                    if b.current { Label(b.name, systemImage: "checkmark") } else { Text(b.name) }
                }
            }
            Divider()
            Button("New Branch…") { naming = true }
            Button("All Branches") { model.git.section = .branches }
        } label: {
            HStack(spacing: 6) {
                Image(systemName: "arrow.triangle.branch")
                Text(status.branch)
            }
            .font(.system(size: 14, weight: .medium))
        }
        .menuStyle(.button)
        .buttonStyle(BarCapsuleStyle())
        .fixedSize()
        .onAppear { model.gitSend("branches", project: project) }
        .popover(isPresented: $naming) {
            NameField(title: "New branch from \(status.branch)", placeholder: "wide-lid", text: $name,
                      action: "Create") {
                model.gitSend("branch_create", project: project, ["name": name])
                name = ""
                naming = false
            }
        }
    }
}

private struct SyncButtons: View {
    @Environment(AppModel.self) private var model
    let project: Project
    let status: GitStatus

    var body: some View {
        let working = model.git.working
        HStack(spacing: 8) {
            if status.remote == nil {
                Button { model.git.section = .pulls } label: {
                    Label("Publish to GitHub", systemImage: "icloud.and.arrow.up")
                }
                .buttonStyle(BarCapsuleStyle())
            } else {
                Button { model.gitSend("pull", project: project) } label: {
                    Label(status.behind > 0 ? "Pull \(status.behind)" : "Pull", systemImage: "arrow.down")
                }
                .buttonStyle(BarCapsuleStyle())
                .disabled(working.contains("pull"))
                Button { model.gitSend("push", project: project) } label: {
                    Label(status.ahead > 0 || status.upstream == nil ? "Push \(status.ahead > 0 ? "\(status.ahead)" : "")" : "Push",
                          systemImage: "arrow.up")
                }
                .buttonStyle(BarCapsuleStyle())
                .disabled(working.contains("push"))
                if let url = status.githubURL { GitHubLinkButton(url: url) }
            }
            Button {
                model.refreshProject()
                if status.remote != nil { model.gitSend("fetch", project: project) }
            } label: {
                Image(systemName: "arrow.clockwise").frame(width: 16, height: 20)
            }
            .buttonStyle(BarCapsuleStyle())
            .help("Refresh, and fetch what is new on GitHub")
            .accessibilityLabel("Refresh")
        }
        .fixedSize()
    }
}

private struct SectionBar: View {
    @Environment(AppModel.self) private var model

    var body: some View {
        @Bindable var store = model.git
        HStack(spacing: 4) {
            ForEach(ProjectSection.allCases) { s in
                Button { store.section = s } label: {
                    Label {
                        HStack(spacing: 6) {
                            Text(s.title)
                            if let n = count(s), n > 0 {
                                Text("\(n)")
                                    .font(.system(size: 12, weight: .medium))
                                    .monospacedDigit()
                                    .foregroundStyle(.secondary)
                                    .padding(.horizontal, 6)
                                    .padding(.vertical, 1)
                                    .background(Capsule().fill(Color.primary.opacity(0.07)))
                            }
                        }
                    } icon: {
                        // Pull Requests wears Athena's own pull-request icon,
                        // the one the sidebar's Git row has.
                        if s == .pulls {
                            Glyph(shape: PullRequestShape(), width: 16, height: 16, lineWidth: 1.3)
                        } else if s == .changes {
                            Glyph(shape: PlusMinusShape(), width: 16, height: 16, lineWidth: 1.9)
                        } else {
                            Image(systemName: s.symbol)
                        }
                    }
                        .font(.system(size: 14, weight: store.section == s ? .semibold : .regular))
                        .padding(.horizontal, 12)
                        .padding(.vertical, 7)
                        .background(Capsule().fill(store.section == s ? Color.primary.opacity(0.09) : .clear))
                        .contentShape(Capsule())
                }
                .buttonStyle(.plain)
                .foregroundStyle(store.section == s ? .primary : .secondary)
            }
            Spacer()
        }
        .padding(.horizontal, 22)
        .padding(.bottom, 10)
    }

    /// How many a tab holds, where the page knows: the changes not yet
    /// committed, and the open pull requests and issues once they are loaded.
    private func count(_ section: ProjectSection) -> Int? {
        guard let project = model.gitProject else { return nil }
        let key = ProjectStore.normal(project.path)
        switch section {
        case .changes: return model.git.status(for: project.path)?.changes.count
        case .pulls: return model.git.pullState == "open" ? model.git.pulls[key]?.count : nil
        case .issues: return model.git.issueState == "open" ? model.git.issues[key]?.count : nil
        default: return nil
        }
    }
}

// MARK: - Shared pieces

/// Opens something on github.com: the same outlined arrow everywhere on the
/// page, the header's included.
private struct GitHubLinkButton: View {
    @Environment(AppModel.self) private var model
    let url: URL?

    var body: some View {
        Button { model.openGitHub(url) } label: {
            Image(systemName: "arrow.up.right").frame(width: 16, height: 20)
        }
        .buttonStyle(BarCapsuleStyle())
        .help("Open on github.com")
        .accessibilityLabel("Open on github.com")
        .disabled(url == nil)
    }
}

/// Rows in one card, a hairline between each, as a list is drawn on this
/// page (rather than a card of its own for every row).
private struct RowList<Data: RandomAccessCollection, Row: View>: View where Data.Element: Identifiable {
    let data: Data
    /// True until the list has arrived: placeholder rows, not an empty card.
    var loading = false
    @ViewBuilder let row: (Data.Element) -> Row

    var body: some View {
        VStack(spacing: 0) {
            if loading { SkeletonRows(count: 3).padding(16) }
            ForEach(Array(data.enumerated()), id: \.element.id) { index, item in
                if index > 0 { Rectangle().fill(Ground.line).frame(height: 1) }
                row(item)
                    .padding(.horizontal, 16)
                    .padding(.vertical, 12)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
        }
        .background(RoundedRectangle(cornerRadius: 14, style: .continuous).fill(Ground.raised))
        .overlay(RoundedRectangle(cornerRadius: 14, style: .continuous).strokeBorder(Ground.line))
    }
}

/// A design as it was at one version (sha "" is the file on disk now).
struct GitPartPicture: View {
    @Environment(AppModel.self) private var model
    let project: Project
    let sha: String
    let path: String
    var side: CGFloat = 120
    @State private var image: NSImage?

    var body: some View {
        let picture = model.git.pictures[ProjectStore.key(sha, path)]
        ZStack {
            RoundedRectangle(cornerRadius: 12, style: .continuous).fill(Color.primary.opacity(0.04))
            if let image {
                Image(nsImage: image).resizable().interpolation(.high).aspectRatio(contentMode: .fit).padding(6)
            } else if let problem = picture?.problem {
                Image(systemName: "cube.transparent")
                    .font(.system(size: side * 0.22, weight: .light))
                    .foregroundStyle(.tertiary)
                    .help(problem)
            } else {
                Skeleton(radius: 6)
            }
        }
        .frame(width: side, height: side)
        .onAppear { model.requestPicture(project: project, sha: sha, path: path) }
        .task(id: picture?.mesh ?? "") {
            image = nil
            if let mesh = picture?.mesh { image = await model.git.thumbnail(path: mesh, side: side) }
        }
    }
}

/// A design's change: before and after, and what changed in words.
private struct DesignDiff: View {
    let project: Project
    let change: GitDesignChange
    let before: String?
    let after: String
    var side: CGFloat = 132
    /// The part before and after as 3D parts that turn together, under the
    /// words (a pull request), instead of two small pictures beside them.
    var interactive = false

    var body: some View {
        if interactive && change.isDesign {
            VStack(alignment: .leading, spacing: 12) {
                details
                PartCompare(project: project, path: change.path,
                            before: change.status == "added" || change.status == "untracked" ? nil : before,
                            after: change.status == "deleted" ? nil : after)
            }
        } else {
            plain
        }
    }

    private var plain: some View {
        HStack(alignment: .top, spacing: 16) {
            if change.isDesign {
                HStack(spacing: 8) {
                    if let before, change.status != "added", change.status != "untracked" {
                        GitPartPicture(project: project, sha: before, path: change.path, side: side)
                        Image(systemName: "arrow.right").foregroundStyle(.tertiary)
                    }
                    if change.status != "deleted" {
                        GitPartPicture(project: project, sha: after, path: change.path, side: side)
                    }
                }
            } else {
                Image(systemName: "doc").font(.system(size: 22)).foregroundStyle(.secondary).frame(width: 40)
            }
            details
            Spacer(minLength: 0)
        }
    }

    /// What changed, in words.
    private var details: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 8) {
                Text(change.name).font(.system(size: 15, weight: .semibold))
                StatusChip(status: change.status)
            }
            if !change.summary.isEmpty, change.lines.isEmpty {
                Text(change.summary).foregroundStyle(.secondary)
            }
            ForEach(change.lines.prefix(8), id: \.self) { line in
                Text("• " + line).font(.system(size: 13)).foregroundStyle(.secondary)
            }
            if change.lines.count > 8 {
                Text("and \(change.lines.count - 8) more").font(.system(size: 13)).foregroundStyle(.tertiary)
            }
        }
    }
}

private struct StatusChip: View {
    let status: String
    var body: some View {
        let (text, color): (String, Color) = switch status {
        case "added", "untracked": ("new", .green)
        case "deleted": ("deleted", .red)
        case "conflicted": ("both changed", .orange)
        case "renamed": ("renamed", .blue)
        default: ("changed", .secondary)
        }
        Text(text)
            .font(.system(size: 11, weight: .semibold))
            .padding(.horizontal, 7).padding(.vertical, 2)
            .background(Capsule().fill(color.opacity(0.15)))
            .foregroundStyle(color)
    }
}

private struct Card<Content: View>: View {
    @ViewBuilder var content: Content
    var body: some View {
        content
            .padding(16)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(RoundedRectangle(cornerRadius: 14, style: .continuous).fill(Ground.raised))
            .overlay(RoundedRectangle(cornerRadius: 14, style: .continuous).strokeBorder(Ground.line))
    }
}

private struct Notice: View {
    let symbol: String
    let title: String
    let text: String
    var body: some View {
        Card {
            HStack(alignment: .top, spacing: 12) {
                Image(systemName: symbol).font(.system(size: 20)).foregroundStyle(.secondary)
                VStack(alignment: .leading, spacing: 4) {
                    Text(title).font(.system(size: 15, weight: .semibold))
                    Text(text).foregroundStyle(.secondary).textSelection(.enabled)
                }
            }
        }
    }
}

private struct SectionTitle: View {
    let text: String
    var body: some View {
        Text(text).font(.system(size: 13, weight: .semibold)).foregroundStyle(.secondary)
            .textCase(.uppercase).padding(.top, 6)
    }
}

struct NameField: View {
    let title: String
    let placeholder: String
    @Binding var text: String
    let action: String
    let go: () -> Void
    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text(title).font(.headline)
            TextField(placeholder, text: $text).textFieldStyle(.roundedBorder).frame(width: 260).onSubmit(go)
            HStack {
                Spacer()
                Button(action, action: go).keyboardShortcut(.defaultAction)
                    .buttonStyle(BarCapsuleStyle())
                    .disabled(text.trimmingCharacters(in: .whitespaces).isEmpty)
            }
        }
        .padding(16)
    }
}

private struct OutcomeBar: View {
    let ok: Bool
    let text: String
    let close: () -> Void
    var body: some View {
        HStack(spacing: 10) {
            Image(systemName: ok ? "checkmark.circle.fill" : "exclamationmark.triangle.fill")
                .foregroundStyle(ok ? .green : .orange)
            Text(text).textSelection(.enabled).lineLimit(3)
            Spacer()
            Button(action: close) { Image(systemName: "xmark") }.buttonStyle(.plain).foregroundStyle(.secondary)
        }
        .padding(.horizontal, 20).padding(.vertical, 10)
        .background(Ground.raised)
        .overlay(alignment: .top) { Rectangle().fill(Ground.line).frame(height: 1) }
    }
}

private struct Timeline: View {
    let entries: [GitTimelineEntry]
    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            ForEach(entries) { t in
                VStack(alignment: .leading, spacing: 4) {
                    HStack(spacing: 6) {
                        AuthorName(login: t.author)
                        Text(t.kind == "review" ? t.verb : "commented").foregroundStyle(.secondary)
                        if let path = t.path { Text("on \((path as NSString).lastPathComponent)").foregroundStyle(.tertiary) }
                        Text(GitDates.ago(t.date)).foregroundStyle(.tertiary)
                    }
                    .font(.system(size: 13))
                    if !t.body.isEmpty { MarkdownBody(text: t.body) }
                }
            }
        }
    }
}

/// A login as GitHub shows it: an app's `name[bot]` is its name and a
/// small "bot" tag.
private struct AuthorName: View {
    let login: String
    var body: some View {
        let bot = login.hasSuffix("[bot]")
        HStack(spacing: 5) {
            Text(bot ? String(login.dropLast(5)) : login).font(.system(size: 13, weight: .semibold))
            if bot {
                Text("bot")
                    .font(.system(size: 10, weight: .medium))
                    .foregroundStyle(.secondary)
                    .padding(.horizontal, 5).padding(.vertical, 1)
                    .overlay(Capsule().strokeBorder(Ground.line))
            }
        }
    }
}

private struct ReplyBox: View {
    let placeholder: String
    @State private var text = ""
    /// The first is the send arrow inside the box; any others (a review's
    /// Approve and Request Changes) are buttons under it.
    let buttons: [(String, (String) -> Void)]

    private var empty: Bool { text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty }

    var body: some View {
        VStack(alignment: .trailing, spacing: 8) {
            HStack(alignment: .bottom, spacing: 8) {
                TextField(placeholder, text: $text, axis: .vertical)
                    .lineLimit(2...8)
                    .textFieldStyle(.plain)
                    .onSubmit(send)
                if let first = buttons.first {
                    Button(action: send) {
                        Image(systemName: "arrow.up")
                            .font(.system(size: 13, weight: .bold))
                            .foregroundStyle(Ground.chat)
                            .frame(width: 28, height: 28)
                            .background(Circle().fill(Color.primary.opacity(empty ? 0.25 : 1)))
                    }
                    .buttonStyle(.plain)
                    .disabled(empty)
                    .help(first.0)
                    .accessibilityLabel(first.0)
                }
            }
            .padding(.leading, 12).padding(.trailing, 8).padding(.vertical, 8)
            .background(RoundedRectangle(cornerRadius: 14, style: .continuous).fill(Color.primary.opacity(0.05)))
            if buttons.count > 1 {
                HStack {
                    ForEach(Array(buttons.dropFirst().enumerated()), id: \.offset) { _, b in
                        Button(b.0) { b.1(text); text = "" }
                            .buttonStyle(BarCapsuleStyle())
                    }
                }
            }
        }
    }

    private func send() {
        guard !empty, let first = buttons.first else { return }
        first.1(text)
        text = ""
    }
}

// MARK: - Start tracking, publish

private struct StartTracking: View {
    @Environment(AppModel.self) private var model
    let project: Project
    var body: some View {
        Card {
            VStack(alignment: .leading, spacing: 10) {
                Text("Track this project's changes").font(.system(size: 18, weight: .semibold))
                Text("Every change to a design is kept as a version you can go back to, branch from and share on GitHub. "
                     + "Athena saves each accepted change by itself; Commit names a set of them.")
                    .foregroundStyle(.secondary)
                Button("Start Tracking Changes") { model.gitSend("init", project: project) }
                    .buttonStyle(BarCapsuleStyle())
                    .disabled(model.git.working.contains("init"))
            }
        }
    }
}

private struct Publish: View {
    @Environment(AppModel.self) private var model
    let project: Project
    let status: GitStatus
    @State private var name = ""
    @State private var isPrivate = true

    var body: some View {
        Card {
            VStack(alignment: .leading, spacing: 12) {
                Text("Put this project on GitHub").font(.system(size: 18, weight: .semibold))
                Text("Pull requests, issues, releases and people need the project on GitHub. "
                     + "This makes a repository under your GitHub account and pushes every version to it.")
                    .foregroundStyle(.secondary)
                TextField("Repository name", text: $name).textFieldStyle(.roundedBorder).frame(width: 320)
                Toggle("Private: only people you invite can see it", isOn: $isPrivate)
                Button("Publish to GitHub") {
                    model.gitSend("publish", project: project,
                                  ["name": name.isEmpty ? project.name : name, "private": isPrivate])
                }
                .buttonStyle(BarCapsuleStyle())
                .disabled(model.git.working.contains("publish"))
                if model.git.working.contains("publish") { SkeletonPill() }
            }
        }
        .onAppear { if name.isEmpty { name = project.name.replacingOccurrences(of: " ", with: "-") } }
    }
}

// MARK: - Changes

private struct ChangesSection: View {
    @Environment(AppModel.self) private var model
    let project: Project
    let status: GitStatus

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            if status.merging || !status.conflicts.isEmpty {
                ConflictCard(project: project, status: status)
            }
            if !status.hasSomethingToCommit {
                Notice(symbol: "checkmark.circle", title: "Everything is committed",
                       text: "Changes to designs are saved as versions by themselves. See them in History.")
            } else {
                let pending = status.changes.filter { $0.status != "conflicted" }
                Card {
                    VStack(alignment: .leading, spacing: 12) {
                        VStack(alignment: .leading, spacing: 3) {
                            Text(pending.count == 1 ? "Commit 1 change" : "Commit \(pending.count) changes")
                                .font(.system(size: 16, weight: .semibold))
                            if status.unnamed > 0 {
                                Text("Includes \(status.unnamed) automatic save\(status.unnamed == 1 ? "" : "s"), "
                                     + "named here as one version.")
                                    .font(.system(size: 13))
                                    .foregroundStyle(.secondary)
                            }
                        }
                        CommitBox(project: project, status: status)
                    }
                }
                if !pending.isEmpty {
                    SectionTitle(text: "Not yet in a version")
                    RowList(data: pending) { change in
                        HStack(alignment: .top, spacing: 12) {
                            DesignDiff(project: project, change: change, before: "HEAD", after: "", side: 88)
                            DiscardButton(project: project, change: change)
                        }
                    }
                }
            }
        }
    }
}

/// Throwing a design's changes away cannot be undone, so it asks first.
private struct DiscardButton: View {
    @Environment(AppModel.self) private var model
    let project: Project
    let change: GitDesignChange
    @State private var asking = false

    var body: some View {
        Button("Discard…") { asking = true }
            .buttonStyle(.plain)
            .font(.system(size: 13))
            .foregroundStyle(.secondary)
            .help("Throw away the changes to \(change.name) since the last version")
            .confirmationDialog(dialogTitle, isPresented: $asking) {
                Button(change.status == "untracked" || change.status == "added" ? "Delete \(change.name)" : "Discard Changes",
                       role: .destructive) {
                    model.gitSend("discard", project: project, ["path": change.path])
                }
            } message: {
                Text("This can't be undone.")
            }
    }

    private var dialogTitle: String {
        change.status == "untracked" || change.status == "added"
            ? "Delete the new design \(change.name)?"
            : "Discard the changes to \(change.name)?"
    }
}

/// The message box and the Commit buttons, shared by the page and the
/// title bar's popover.
struct CommitBox: View {
    @Environment(AppModel.self) private var model
    let project: Project
    let status: GitStatus
    @State private var message = ""
    @State private var drafted = ""

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            TextField("What changed", text: $message, axis: .vertical)
                .lineLimit(3...10)
                .textFieldStyle(.plain)
                .padding(12)
                .background(RoundedRectangle(cornerRadius: 10, style: .continuous).fill(Color.primary.opacity(0.05)))
            HStack(spacing: 8) {
                Spacer()
                if status.remote != nil {
                    Button("Commit & Push") { commit(push: true) }
                        .buttonStyle(BarCapsuleStyle())
                        .disabled(!ready)
                }
                Button { commit(push: false) } label: {
                    HStack(spacing: 7) { CommitGlyph().frame(width: 15, height: 15); Text("Commit") }
                }
                .buttonStyle(BarCapsuleStyle())
                .disabled(!ready)
            }
        }
        .onAppear { take(status.draft) }
        .onChange(of: status.draft) { _, new in take(new) }
    }

    private var ready: Bool {
        !message.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
            && status.hasSomethingToCommit && !model.git.working.contains("commit")
    }

    /// The drafted message fills the box until the user writes their own.
    private func take(_ draft: String) {
        if message.isEmpty || message == drafted { message = draft }
        drafted = draft
    }

    private func commit(push: Bool) {
        model.gitSend("commit", project: project, ["message": message, "push": push])
        message = ""
        drafted = ""
    }
}

private struct ConflictCard: View {
    @Environment(AppModel.self) private var model
    let project: Project
    let status: GitStatus

    var body: some View {
        Card {
            VStack(alignment: .leading, spacing: 12) {
                Label("Merging: pick which version of each design to keep", systemImage: "arrow.triangle.merge")
                    .font(.system(size: 15, weight: .semibold))
                ForEach(status.conflicts) { c in
                    HStack(alignment: .top, spacing: 16) {
                        VStack(spacing: 6) {
                            GitPartPicture(project: project, sha: "HEAD", path: c.path, side: 140)
                            Button("Keep Mine") { model.gitSend("resolve", project: project, ["path": c.path, "side": "mine"]) }
                                .buttonStyle(BarCapsuleStyle())
                        }
                        VStack(spacing: 6) {
                            GitPartPicture(project: project, sha: "MERGE_HEAD", path: c.path, side: 140)
                            Button("Keep Theirs") { model.gitSend("resolve", project: project, ["path": c.path, "side": "theirs"]) }
                                .buttonStyle(BarCapsuleStyle())
                        }
                        VStack(alignment: .leading) {
                            Text(c.name).font(.system(size: 15, weight: .semibold))
                            Text("Changed on both branches.").foregroundStyle(.secondary)
                        }
                    }
                }
                Button("Cancel the Merge") { model.gitSend("merge_abort", project: project) }
                    .buttonStyle(BarCapsuleStyle())
            }
        }
    }
}

// MARK: - History

private struct HistorySection: View {
    @Environment(AppModel.self) private var model
    let project: Project
    @State private var open: Set<String> = []

    var body: some View {
        let loaded = model.git.commits[ProjectStore.normal(project.path)]
        let commits = loaded ?? []
        let rows = HistoryRow.group(commits)
        HStack(alignment: .top, spacing: 20) {
            LazyVStack(alignment: .leading, spacing: 2) {
                if loaded == nil {
                    SkeletonRows(count: 6)
                } else if commits.isEmpty {
                    Text("No versions yet.").foregroundStyle(.secondary)
                }
                ForEach(rows) { row in
                    VStack(alignment: .leading, spacing: 0) {
                        CommitRow(project: project, commit: row.commits[0], title: row.title, span: row.span,
                                  count: row.folded ? row.commits.count : nil,
                                  expanded: open.contains(row.id)) {
                            if row.folded {
                                if open.contains(row.id) { open.remove(row.id) } else { open.insert(row.id) }
                            }
                            show(row.commits[0])
                        }
                        if row.folded && open.contains(row.id) {
                            ForEach(row.commits) { c in
                                CommitRow(project: project, commit: c, title: c.subject, span: GitDates.ago(c.date),
                                          count: nil, expanded: false) { show(c) }
                                    .padding(.leading, 28)
                            }
                        }
                    }
                }
            }
            .frame(width: 400)
            if let sha = model.git.openCommit, let detail = model.git.commitDetails[sha] {
                CommitDetail(project: project, commit: detail)
            } else {
                Text("Pick a version to see what changed.").foregroundStyle(.secondary).frame(maxWidth: .infinity)
            }
        }
    }

    private func show(_ c: GitCommit) {
        model.git.openCommit = c.sha
        if model.git.commitDetails[c.sha] == nil {
            model.gitSend("commit_detail", project: project, ["sha": c.sha])
        }
    }
}

private struct CommitRow: View {
    @Environment(AppModel.self) private var model
    let project: Project
    let commit: GitCommit
    let title: String
    let span: String
    let count: Int?
    let expanded: Bool
    let tap: () -> Void

    var body: some View {
        let selected = model.git.openCommit == commit.sha
        Button(action: tap) {
            HStack(spacing: 12) {
                if let first = commit.designs.first {
                    GitPartPicture(project: project, sha: commit.sha, path: first.path, side: 48)
                } else {
                    RoundedRectangle(cornerRadius: 10).fill(Color.primary.opacity(0.04)).frame(width: 48, height: 48)
                        .overlay(Image(systemName: "doc").foregroundStyle(.tertiary))
                }
                VStack(alignment: .leading, spacing: 3) {
                    HStack(spacing: 6) {
                        if count != nil {
                            Image(systemName: expanded ? "chevron.down" : "chevron.right")
                                .font(.system(size: 10, weight: .semibold)).foregroundStyle(.secondary)
                        }
                        Text(title).font(.system(size: 14, weight: count == nil && !commit.auto ? .semibold : .regular))
                            .lineLimit(1)
                    }
                    HStack(spacing: 6) {
                        Text(commit.author)
                        Text("·")
                        Text(span)
                        ForEach(commit.refs.filter { !$0.hasPrefix("HEAD") || $0.contains("->") }.prefix(2), id: \.self) { r in
                            Text(r.replacingOccurrences(of: "HEAD -> ", with: ""))
                                .font(.system(size: 11, weight: .medium))
                                .padding(.horizontal, 6).padding(.vertical, 1)
                                .background(Capsule().fill(Color.primary.opacity(0.10)))
                        }
                    }
                    .font(.system(size: 12)).foregroundStyle(.secondary)
                }
                Spacer(minLength: 0)
            }
            .padding(8)
            .background(RoundedRectangle(cornerRadius: 10).fill(selected ? Color.primary.opacity(0.08) : .clear))
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
    }
}

private struct CommitDetail: View {
    @Environment(AppModel.self) private var model
    let project: Project
    let commit: GitCommit
    @State private var branching = false
    @State private var branchName = ""

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text(commit.subject).font(.system(size: 18, weight: .semibold)).textSelection(.enabled)
            if !commit.message.isEmpty { Text(commit.message).foregroundStyle(.secondary).textSelection(.enabled) }
            Text("\(commit.author) · \(commit.date.map { $0.formatted(date: .abbreviated, time: .shortened) } ?? "") · \(commit.short)")
                .font(.system(size: 12)).foregroundStyle(.tertiary)
            HStack {
                Button("Branch from Here…") { branching = true }
                    .buttonStyle(BarCapsuleStyle())
                    .popover(isPresented: $branching) {
                        NameField(title: "New branch from \(commit.short)", placeholder: "idea", text: $branchName,
                                  action: "Create") {
                            model.gitSend("branch_create", project: project, ["name": branchName, "start": commit.sha])
                            branchName = ""
                            branching = false
                        }
                    }
            }
            ForEach(commit.designs) { d in
                Card {
                    VStack(alignment: .leading, spacing: 10) {
                        DesignDiff(project: project, change: d, before: commit.parent, after: commit.sha, side: 150)
                        if d.status != "deleted" {
                            HStack {
                                Spacer()
                                Button("Restore \(d.name) to This Version") {
                                    model.gitSend("restore", project: project, ["path": d.path, "sha": commit.sha])
                                }
                                .buttonStyle(BarCapsuleStyle())
                            }
                        }
                    }
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

// MARK: - Branches

private struct BranchesSection: View {
    @Environment(AppModel.self) private var model
    let project: Project
    let status: GitStatus
    @State private var name = ""
    @State private var preview: String?
    @State private var naming = false

    var body: some View {
        let loadedBranches = model.git.branches[ProjectStore.normal(project.path)]
        let branches = loadedBranches ?? []
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                Spacer()
                Button("New Branch") { naming = true }
                    .buttonStyle(BarCapsuleStyle())
                    .popover(isPresented: $naming, arrowEdge: .bottom) {
                        NameField(title: "New branch from \(status.branch)", placeholder: "wide-lid", text: $name,
                                  action: "Create", go: create)
                    }
            }
            // GitHub's copy of a branch that is here too is the same branch,
            // not one "only on GitHub": it is left out.
            let local = Set(branches.filter { !$0.remote }.map(\.name))
            let shown = branches.filter { !$0.remote || (!local.contains($0.shortName) && $0.name.contains("/")) }
                .sorted { $0.current && !$1.current }
            RowList(data: shown, loading: loadedBranches == nil) { b in
                    HStack(spacing: 12) {
                        Image(systemName: b.remote ? "icloud" : "arrow.triangle.branch").foregroundStyle(.secondary)
                        VStack(alignment: .leading, spacing: 3) {
                            HStack(spacing: 6) {
                                Text(b.shortName).font(.system(size: 15, weight: .semibold))
                                if b.current {
                                    Text("current").font(.system(size: 11, weight: .semibold)).foregroundStyle(.green)
                                }
                                if b.remote { Text("only on GitHub").font(.system(size: 12)).foregroundStyle(.secondary) }
                                if b.ahead > 0 { Text("↑\(b.ahead)").foregroundStyle(.secondary) }
                                if b.behind > 0 { Text("↓\(b.behind)").foregroundStyle(.secondary) }
                            }
                            Text("\(b.subject) · \(b.author) · \(GitDates.ago(b.date))")
                                .font(.system(size: 12)).foregroundStyle(.secondary).lineLimit(1)
                        }
                        Spacer()
                        if !b.current {
                            Button("Switch") { model.gitSend("switch", project: project, ["name": b.name]) }
                                .buttonStyle(BarCapsuleStyle())
                            Button("Merge into \(status.branch)") {
                                preview = b.name
                                model.git.mergePreview = nil
                                model.gitSend("merge_preview", project: project, ["branch": b.name])
                            }
                            .buttonStyle(BarCapsuleStyle())
                        }
                    }
                    .contentShape(Rectangle())
                    .contextMenu {
                        if !b.remote && !b.current {
                            Button("Delete \(b.name)", role: .destructive) {
                                model.gitSend("branch_delete", project: project, ["name": b.name])
                            }
                        }
                    }
            }
        }
        .sheet(item: Binding(get: { preview.map { IdentifiedString(value: $0) } }, set: { preview = $0?.value })) { item in
            MergeSheet(project: project, branch: item.value, into: status.branch) { preview = nil }
        }
    }

    private func create() {
        guard !name.trimmingCharacters(in: .whitespaces).isEmpty else { return }
        model.gitSend("branch_create", project: project, ["name": name])
        name = ""
        naming = false
    }
}

private struct IdentifiedString: Identifiable { var value: String; var id: String { value } }

private struct MergeSheet: View {
    @Environment(AppModel.self) private var model
    let project: Project
    let branch: String
    let into: String
    let close: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text("Merge \(branch) into \(into)").font(.system(size: 18, weight: .semibold))
            if let preview = model.git.mergePreview, preview.branch == branch {
                if preview.designs.isEmpty {
                    Text("No design differs: the merge brings no change to a part.").foregroundStyle(.secondary)
                }
                ScrollView {
                    VStack(alignment: .leading, spacing: 10) {
                        ForEach(preview.designs) { d in
                            DesignDiff(project: project, change: d, before: "HEAD", after: branch, side: 120)
                        }
                    }
                }
                .frame(maxHeight: 420)
            } else {
                SkeletonLines(count: 4)
            }
            HStack {
                Spacer()
                Button("Cancel", action: close).keyboardShortcut(.cancelAction).buttonStyle(BarCapsuleStyle())
                Button("Merge") {
                    model.gitSend("merge", project: project, ["branch": branch])
                    close()
                }
                .keyboardShortcut(.defaultAction)
                .buttonStyle(BarCapsuleStyle())
            }
        }
        .padding(22)
        .frame(width: 620)
    }
}

// MARK: - Pull requests

private struct PullsSection: View {
    @Environment(AppModel.self) private var model
    let project: Project
    let status: GitStatus
    @State private var creating = false

    var body: some View {
        @Bindable var store = model.git
        let loaded = store.shownPulls(of: project.path)
        let pulls = loaded ?? []
        VStack(alignment: .leading, spacing: 14) {
            if let problem = store.problems[.pulls] {
                Notice(symbol: "exclamationmark.triangle", title: "GitHub", text: problem)
            }
            HStack {
                PullStateButtons(state: $store.pullState)
                    .onChange(of: store.pullState) { model.refreshProject() }
                Spacer()
                Button("New Pull Request") { creating = true }.buttonStyle(BarCapsuleStyle())
            }
            if creating {
                NewPull(project: project, status: status) { creating = false }
            }
            HStack(alignment: .top, spacing: 20) {
                VStack(alignment: .leading, spacing: 4) {
                    if loaded == nil {
                        if store.problems[.pulls] == nil { SkeletonRows(count: 4) }
                    } else if pulls.isEmpty {
                        Text("No \(store.pullState) pull requests.").foregroundStyle(.secondary)
                    }
                    ForEach(pulls) { p in
                        ListRow(title: "#\(p.number) \(p.title)",
                                subtitle: "\(p.head) → \(p.base) · \(p.author) · \(GitDates.ago(p.updated))",
                                symbol: p.state == "merged" ? "arrow.triangle.merge" : "arrow.triangle.pull",
                                tint: PullPalette.colour(state: p.state, draft: p.draft),
                                selected: store.openPull == p.number, pullState: p.state) {
                            store.openPull = p.number
                            model.gitSend("pull_detail", project: project, ["number": p.number])
                        }
                    }
                }
                .frame(width: 360)
                if let n = store.openPull, let pr = store.pullDetails[n] {
                    PullDetail(project: project, pr: pr)
                } else if store.openPull != nil {
                    SkeletonLines(count: 5).frame(maxWidth: .infinity)
                }
            }
        }
    }
}

/// Open and Closed as two buttons of their own, not one segmented control:
/// for pull requests, and (`issues`) for issues.
private struct PullStateButtons: View {
    @Binding var state: String
    var issues = false

    var body: some View {
        HStack(spacing: 8) {
            button("Open", tag: "open") {
                if issues {
                    Image(systemName: "smallcircle.filled.circle").font(.system(size: 13, weight: .regular))
                } else {
                    Glyph(shape: PullRequestShape(), width: 15, height: 15, lineWidth: 1.3)
                }
            }
            button("Closed", tag: "closed") {
                Image(systemName: "checkmark.circle").font(.system(size: 13, weight: .regular))
            }
        }
    }

    private func button<Icon: View>(_ title: String, tag: String, @ViewBuilder icon: () -> Icon) -> some View {
        let chosen = state == tag
        return Button { state = tag } label: {
            HStack(spacing: 6) {
                icon()
                Text(title)
            }
            .font(.system(size: 14, weight: chosen ? .semibold : .regular))
            .padding(.horizontal, 14).padding(.vertical, 7)
            .background(Capsule().fill(chosen ? Color.primary.opacity(0.09) : .clear))
            .overlay(Capsule().strokeBorder(chosen ? Color.clear : Ground.line))
            .contentShape(Capsule())
        }
        .buttonStyle(.plain)
        .foregroundStyle(chosen ? .primary : .secondary)
        .accessibilityAddTraits(chosen ? .isSelected : [])
    }
}

private struct ListRow: View {
    let title: String
    let subtitle: String
    let symbol: String
    let tint: Color
    let selected: Bool
    /// A pull request's state, drawn with Athena's own pull-request or merge icon.
    var pullState: String?
    let tap: () -> Void
    var body: some View {
        Button(action: tap) {
            HStack(alignment: .top, spacing: 10) {
                Group {
                    if let pullState {
                        if pullState == "merged" {
                            Glyph(shape: MergeShape(), width: 16, height: 16, lineWidth: 1.3)
                        } else {
                            Glyph(shape: PullRequestShape(), width: 16, height: 16, lineWidth: 1.3)
                        }
                    } else {
                        Image(systemName: symbol)
                    }
                }
                .foregroundStyle(tint).frame(width: 18)
                VStack(alignment: .leading, spacing: 3) {
                    Text(title).font(.system(size: 14, weight: .semibold)).lineLimit(2)
                    Text(subtitle).font(.system(size: 12)).foregroundStyle(.secondary).lineLimit(1)
                }
                Spacer(minLength: 0)
            }
            .padding(8)
            .background(RoundedRectangle(cornerRadius: 10).fill(selected ? Color.primary.opacity(0.08) : .clear))
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
    }
}

private struct NewPull: View {
    @Environment(AppModel.self) private var model
    let project: Project
    let status: GitStatus
    let close: () -> Void
    @State private var title = ""
    @State private var body_ = ""
    @State private var base = "main"

    var body: some View {
        let branches = (model.git.branches[ProjectStore.normal(project.path)] ?? []).filter { !$0.remote }.map(\.name)
        Card {
            VStack(alignment: .leading, spacing: 10) {
                Text("Propose \(status.branch) for \(base)").font(.system(size: 15, weight: .semibold))
                if status.branch == base {
                    Text("Switch to the branch with the changes first (Branches).").foregroundStyle(.orange)
                }
                Picker("Into", selection: $base) {
                    ForEach(branches.filter { $0 != status.branch }, id: \.self) { Text($0).tag($0) }
                    if !branches.contains(base) { Text(base).tag(base) }
                }
                .frame(width: 260)
                TextField("Title", text: $title).textFieldStyle(.roundedBorder)
                TextField("What it changes and why", text: $body_, axis: .vertical).lineLimit(3...8)
                    .textFieldStyle(.roundedBorder)
                HStack {
                    Spacer()
                    Button("Cancel", action: close).buttonStyle(BarCapsuleStyle())
                    Button("Open Pull Request") {
                        model.gitSend("pull_create", project: project,
                                      ["title": title, "body": body_, "head": status.branch, "base": base])
                        close()
                    }
                    .buttonStyle(BarCapsuleStyle())
                    .disabled(title.isEmpty || status.branch == base)
                }
            }
        }
        .onAppear {
            model.gitSend("branches", project: project)
            if title.isEmpty { title = status.branch.replacingOccurrences(of: "-", with: " ").capitalized }
        }
    }
}

private struct PullDetail: View {
    @Environment(AppModel.self) private var model
    let project: Project
    let pr: GitPull

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            HStack(alignment: .center) {
                Text("#\(pr.number) \(pr.title)").font(.system(size: 18, weight: .semibold)).textSelection(.enabled)
                Spacer()
                GitHubLinkButton(url: pr.url)
            }
            Text("\(pr.author) wants to merge \(pr.head) into \(pr.base) · \(pr.state)")
                .foregroundStyle(.secondary)
            if !pr.body.isEmpty { MarkdownBody(text: pr.body) }
            if !pr.checks.isEmpty {
                HStack(spacing: 10) {
                    ForEach(Array(pr.checks.enumerated()), id: \.offset) { _, c in
                        Label(c.name, systemImage: c.conclusion == "success" ? "checkmark.circle.fill"
                              : c.conclusion == nil ? "circle.dotted" : "xmark.circle.fill")
                            .foregroundStyle(c.conclusion == "success" ? .green : c.conclusion == nil ? .secondary : .red)
                            .font(.system(size: 12))
                    }
                }
            }
            SectionTitle(text: "Designs")
            if let problem = pr.designsProblem { Text(problem).foregroundStyle(.secondary) }
            if pr.designs.isEmpty && pr.designsProblem == nil {
                Text("No design changes in this pull request.").foregroundStyle(.secondary)
            }
            ForEach(pr.designs) { d in
                Card { DesignDiff(project: project, change: d, before: pr.baseSHA, after: pr.headSHA, side: 150, interactive: true) }
            }
            SectionTitle(text: "Conversation")
            Timeline(entries: pr.timeline)
            if pr.state == "open" {
                ReplyBox(placeholder: "Leave a comment or a review", buttons: [
                    ("Comment", { text in model.gitSend("comment", project: project, ["number": pr.number, "body": text]) }),
                    ("Approve", { text in model.gitSend("review", project: project, ["number": pr.number, "event": "approve", "body": text]) }),
                    ("Request Changes", { text in model.gitSend("review", project: project, ["number": pr.number, "event": "changes", "body": text]) }),
                ])
                HStack {
                    Spacer()
                    Button("Close") { model.gitSend("pull_close", project: project, ["number": pr.number]) }
                        .buttonStyle(BarCapsuleStyle())
                    Button {
                        model.gitSend("pull_merge", project: project, ["number": pr.number])
                    } label: { Label("Merge Pull Request", systemImage: "arrow.triangle.merge") }
                        .buttonStyle(BarCapsuleStyle())
                        .disabled(model.git.working.contains("pull_merge"))
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

// MARK: - Issues

private struct IssuesSection: View {
    @Environment(AppModel.self) private var model
    let project: Project
    @State private var creating = false
    @State private var title = ""
    @State private var text = ""

    var body: some View {
        @Bindable var store = model.git
        let loaded = store.shownIssues(of: project.path)
        let issues = loaded ?? []
        VStack(alignment: .leading, spacing: 14) {
            if let problem = store.problems[.issues] {
                Notice(symbol: "exclamationmark.triangle", title: "GitHub", text: problem)
            }
            HStack {
                PullStateButtons(state: $store.issueState, issues: true)
                    .onChange(of: store.issueState) { model.refreshProject() }
                Spacer()
                Button("New Issue") { creating = true }.buttonStyle(BarCapsuleStyle())
            }
            if creating {
                Card {
                    VStack(alignment: .leading, spacing: 10) {
                        TextField("Title", text: $title).textFieldStyle(.roundedBorder)
                        TextField("Describe it", text: $text, axis: .vertical).lineLimit(3...8).textFieldStyle(.roundedBorder)
                        HStack {
                            Spacer()
                            Button("Cancel") { creating = false }.buttonStyle(BarCapsuleStyle())
                            Button("Open Issue") {
                                model.gitSend("issue_create", project: project, ["title": title, "body": text])
                                title = ""; text = ""; creating = false
                            }
                            .buttonStyle(BarCapsuleStyle()).disabled(title.isEmpty)
                        }
                    }
                }
            }
            HStack(alignment: .top, spacing: 20) {
                VStack(alignment: .leading, spacing: 4) {
                    if loaded == nil {
                        if store.problems[.issues] == nil { SkeletonRows(count: 4) }
                    } else if issues.isEmpty {
                        Text("No \(store.issueState) issues.").foregroundStyle(.secondary)
                    }
                    ForEach(issues) { i in
                        ListRow(title: "#\(i.number) \(i.title)",
                                subtitle: "\(i.author) · \(GitDates.ago(i.updated))" + (i.comments > 0 ? " · \(i.comments) comments" : ""),
                                symbol: i.state == "open" ? "exclamationmark.circle" : "checkmark.circle",
                                tint: i.state == "open" ? PullPalette.open : PullPalette.merged,
                                selected: store.openIssue == i.number) {
                            store.openIssue = i.number
                            model.gitSend("issue_detail", project: project, ["number": i.number])
                        }
                    }
                }
                .frame(width: 360)
                if let n = store.openIssue, let issue = store.issueDetails[n] {
                    VStack(alignment: .leading, spacing: 12) {
                        HStack(alignment: .center) {
                            Text("#\(issue.number) \(issue.title)").font(.system(size: 18, weight: .semibold))
                            Spacer()
                            GitHubLinkButton(url: issue.url)
                        }
                        Text("\(issue.author) · \(issue.state)").foregroundStyle(.secondary)
                        if !issue.body.isEmpty { MarkdownBody(text: issue.body) }
                        Timeline(entries: issue.timeline)
                        ReplyBox(placeholder: "Comment", buttons: [
                            ("Comment", { t in model.gitSend("comment", project: project, ["number": issue.number, "body": t]) }),
                        ])
                        HStack {
                            Spacer()
                            Button(issue.state == "open" ? "Close Issue" : "Reopen Issue") {
                                model.gitSend("issue_state", project: project,
                                              ["number": issue.number, "state": issue.state == "open" ? "closed" : "open"])
                            }
                            .buttonStyle(BarCapsuleStyle())
                        }
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
            }
        }
    }
}

// MARK: - Releases

private struct ReleasesSection: View {
    @Environment(AppModel.self) private var model
    let project: Project
    @State private var tag = ""
    @State private var name = ""
    @State private var notes = ""
    @State private var creating = false

    var body: some View {
        let loadedReleases = model.git.releases[ProjectStore.normal(project.path)]
        let releases = loadedReleases ?? []
        VStack(alignment: .leading, spacing: 14) {
            if let problem = model.git.problems[.releases] {
                Notice(symbol: "exclamationmark.triangle", title: "GitHub", text: problem)
            }
            HStack {
                if loadedReleases == nil {
                    if model.git.problems[.releases] == nil { SkeletonPill(width: 120, height: 10) }
                } else {
                    Text(releases.isEmpty ? "No releases yet." : "")
                        .foregroundStyle(.secondary)
                }
                Spacer()
                Button("New Release") { creating = true }.buttonStyle(BarCapsuleStyle())
            }
            if creating {
            Card {
                VStack(alignment: .leading, spacing: 10) {
                    Text("New release").font(.system(size: 15, weight: .semibold))
                    Text("A named version of the project on GitHub. The STEP, STL and 3MF files exported into the project folder are attached.")
                        .foregroundStyle(.secondary)
                    HStack {
                        TextField("Version, such as v1.0", text: $tag).textFieldStyle(.roundedBorder).frame(width: 200)
                        TextField("Name", text: $name).textFieldStyle(.roundedBorder)
                    }
                    TextField("What's in it", text: $notes, axis: .vertical).lineLimit(2...6).textFieldStyle(.roundedBorder)
                    HStack {
                        Spacer()
                        Button("Cancel") { creating = false }.buttonStyle(BarCapsuleStyle())
                        Button("Publish Release") {
                            model.gitSend("release_create", project: project, ["tag": tag, "name": name, "body": notes])
                            tag = ""; name = ""; notes = ""
                            creating = false
                        }
                        .buttonStyle(BarCapsuleStyle())
                        .disabled(tag.isEmpty || model.git.working.contains("release_create"))
                    }
                }
            }
            }
            ForEach(releases) { r in
                Card {
                    VStack(alignment: .leading, spacing: 6) {
                        HStack {
                            Label(r.name, systemImage: "tag").font(.system(size: 15, weight: .semibold))
                            Text(r.tag).foregroundStyle(.secondary)
                            Spacer()
                            Text(GitDates.ago(r.date)).foregroundStyle(.tertiary)
                            GitHubLinkButton(url: r.url)
                        }
                        if !r.body.isEmpty { MarkdownBody(text: r.body, secondary: true) }
                        ForEach(Array(r.assets.enumerated()), id: \.offset) { _, a in
                            Button { model.openGitHub(a.url) } label: { Label(a.name, systemImage: "shippingbox") }
                                .buttonStyle(.link)
                        }
                    }
                }
            }
        }
    }
}

// MARK: - People

private struct PeopleSection: View {
    @Environment(AppModel.self) private var model
    let project: Project
    @State private var login = ""
    @State private var role = "write"

    var body: some View {
        let loadedPeople = model.git.people[ProjectStore.normal(project.path)]
        let people = loadedPeople ?? []
        VStack(alignment: .leading, spacing: 14) {
            if let problem = model.git.problems[.people] {
                Notice(symbol: "exclamationmark.triangle", title: "GitHub", text: problem)
            }
            HStack {
                TextField("GitHub username", text: $login)
                    .textFieldStyle(.plain)
                    .font(.system(size: 15))
                    .padding(.horizontal, 14).padding(.vertical, 8)
                    .overlay(Capsule().strokeBorder(.separator, lineWidth: 1))
                    .frame(width: 240)
                Menu {
                    Picker("", selection: $role) {
                        Text("Can edit").tag("write"); Text("Can view").tag("read"); Text("Admin").tag("admin")
                    }
                    .pickerStyle(.inline).labelsHidden()
                } label: {
                    HStack(spacing: 6) {
                        Text(role == "write" ? "Can edit" : role == "read" ? "Can view" : "Admin")
                        Image(systemName: "chevron.down").font(.system(size: 11, weight: .semibold))
                            .foregroundStyle(.secondary)
                    }
                }
                .menuStyle(.button).menuIndicator(.hidden).buttonStyle(BarCapsuleStyle()).fixedSize()
                Button("Invite") {
                    model.gitSend("invite", project: project, ["login": login, "role": role])
                    login = ""
                }
                .buttonStyle(BarCapsuleStyle()).disabled(login.isEmpty)
            }
            RowList(data: people, loading: loadedPeople == nil && model.git.problems[.people] == nil) { p in
                HStack {
                    Image(systemName: "person.crop.circle").font(.system(size: 22)).foregroundStyle(.secondary)
                    Text(p.login).font(.system(size: 15, weight: .semibold))
                    Spacer()
                    Text(p.role == "write" ? "Can edit" : p.role == "read" ? "Can view" : p.role.capitalized)
                        .foregroundStyle(.secondary)
                }
            }
        }
    }
}

// MARK: - The Commit button

/// The ± in a rounded square the Commit button carries.
struct CommitGlyph: View {
    var body: some View {
        GeometryReader { geo in
            let s = min(geo.size.width, geo.size.height)
            let line = max(1.3, s * 0.1)
            ZStack {
                RoundedRectangle(cornerRadius: s * 0.24, style: .continuous)
                    .strokeBorder(lineWidth: line)
                Path { p in
                    let c = s / 2
                    p.move(to: CGPoint(x: c - s * 0.2, y: s * 0.37)); p.addLine(to: CGPoint(x: c + s * 0.2, y: s * 0.37))
                    p.move(to: CGPoint(x: c, y: s * 0.17)); p.addLine(to: CGPoint(x: c, y: s * 0.57))
                    p.move(to: CGPoint(x: c - s * 0.2, y: s * 0.74)); p.addLine(to: CGPoint(x: c + s * 0.2, y: s * 0.74))
                }
                .stroke(style: StrokeStyle(lineWidth: line, lineCap: .round))
            }
            .frame(width: s, height: s)
        }
        .aspectRatio(1, contentMode: .fit)
    }
}

/// "Commit", to the right of Export: the changes to the selected design's
/// project, a drafted message, and Commit (or Commit & Push).
struct CommitToolbarButton: View {
    @Environment(AppModel.self) private var model
    @State private var open = false

    var body: some View {
        let project = model.commitProject
        let status = model.git.status(for: project?.path)
        Button { open.toggle(); model.refreshCommitStatus() } label: {
            CommitGlyph().frame(width: 16, height: 16)
                .overlay(alignment: .topTrailing) {
                    // Something to commit: a dot on the icon, where the word used to carry it.
                    if let status, status.repo, status.hasSomethingToCommit {
                        Circle().fill(Color.primary).frame(width: 6, height: 6).offset(x: 5, y: -4)
                    }
                }
        }
        .buttonStyle(BarIconStyle())
        .fixedSize()
        .accessibilityLabel("Commit")
        .disabled(project == nil)
        .help(project == nil ? "This design is in no project"
              : "Commit the changes to \(project?.name ?? "")" + model.shortcuts.hint(.commit))
        .onChange(of: model.commitRequest) { if project != nil { open = true; model.refreshCommitStatus() } }
        .onAppear { model.refreshCommitStatus() }
        .onChange(of: model.selection) { model.refreshCommitStatus() }
        .popover(isPresented: $open, arrowEdge: .bottom) {
            if let project { CommitPopover(project: project) { open = false } }
        }
    }
}

private struct CommitPopover: View {
    @Environment(AppModel.self) private var model
    let project: Project
    let close: () -> Void

    var body: some View {
        let status = model.git.status(for: project.path)
        VStack(alignment: .leading, spacing: 12) {
            if let status, !status.hasGit {
                Text("git isn't installed. Run xcode-select --install in Terminal.").foregroundStyle(.secondary)
            } else if let status, !status.repo {
                Text("Track \(project.name)'s changes").font(.system(size: 15, weight: .semibold))
                Text("Every change to a design becomes a version you can go back to, branch from and share.")
                    .foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                Button("Start Tracking Changes") { model.gitSend("init", project: project) }
                    .buttonStyle(BarCapsuleStyle())
            } else if let status {
                HStack {
                    Image(systemName: "arrow.triangle.branch").foregroundStyle(.secondary)
                    Text(status.branch).font(.system(size: 14, weight: .semibold))
                    Spacer()
                    if status.ahead > 0 { Text("\(status.ahead) to push").foregroundStyle(.secondary) }
                }
                if status.hasSomethingToCommit {
                    let designs = status.changes.filter(\.isDesign)
                    ForEach(designs.prefix(4)) { c in
                        HStack(spacing: 10) {
                            GitPartPicture(project: project, sha: "", path: c.path, side: 44)
                            VStack(alignment: .leading, spacing: 2) {
                                Text(c.name).font(.system(size: 13, weight: .semibold))
                                Text(c.summary).font(.system(size: 12)).foregroundStyle(.secondary).lineLimit(2)
                            }
                        }
                    }
                    if status.unnamed > 0 {
                        Text("\(status.unnamed) automatic save\(status.unnamed == 1 ? "" : "s") to name as one commit.")
                            .font(.system(size: 12)).foregroundStyle(.secondary)
                    }
                    CommitBox(project: project, status: status)
                } else {
                    Text("Everything is committed.").foregroundStyle(.secondary)
                    if status.ahead > 0 {
                        Button("Push to GitHub") { model.gitSend("push", project: project) }
                            .buttonStyle(BarCapsuleStyle())
                    }
                }
                if let outcome = model.git.outcome {
                    Text(outcome.text).font(.system(size: 12)).foregroundStyle(outcome.ok ? .green : .orange)
                        .fixedSize(horizontal: false, vertical: true)
                }
                Divider()
                Button("Open Project Page") { close(); model.openProject() }.buttonStyle(.link)
            } else {
                SkeletonLines(count: 3)
            }
        }
        .padding(16)
        .frame(width: 380)
    }
}
