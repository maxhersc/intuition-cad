import SwiftUI

// Git at a glance, without leaving the chat: the title bar's Commit button
// opens this card with the project's branch, what has changed since the last
// pull request, the last few versions and the pull request the design is in
// (drawn after Codex's "Changes" card). There is no commit button: every
// accepted change is committed as it is made, and a design still waiting is
// saved when the pull request is opened. Everything it shows is already on
// the bridge's `git` events; opening it only asks for fresh ones. "Open Git
// page" is the full view.

/// The git card, drawn over the window under the title bar's git button
/// rather than in a system popover, whose material is see-through. A click
/// anywhere else, or Esc, puts it away.
struct GitCardOverlay: View {
    @Environment(AppModel.self) private var model

    var body: some View {
        ZStack(alignment: .topTrailing) {
            if model.gitCardOpen, let project = model.commitProject {
                Color.clear.contentShape(.rect).onTapGesture { model.gitCardOpen = false }
                GitInfoPopover(project: project) { model.gitCardOpen = false }
                    .modifier(GitCardSurface())
                    .padding(.top, 6).padding(.trailing, 12)
                    .transition(.opacity.combined(with: .scale(scale: 0.98, anchor: .topTrailing)))
                Button("Close") { model.gitCardOpen = false }
                    .keyboardShortcut(.cancelAction)
                    .opacity(0).frame(width: 0, height: 0).accessibilityHidden(true)
            }
        }
        .animation(.easeOut(duration: 0.14), value: model.gitCardOpen)
    }
}

/// A solid, rounded card with a hairline edge and a soft shadow.
struct GitCardSurface: ViewModifier {
    func body(content: Content) -> some View {
        let shape = RoundedRectangle(cornerRadius: 16, style: .continuous)
        content
            .background(shape.fill(Ground.card))
            .overlay(shape.strokeBorder(Ground.line, lineWidth: 1))
            .shadow(color: .black.opacity(0.14), radius: 20, y: 8)
    }
}

struct GitInfoPopover: View {
    @Environment(AppModel.self) private var model
    let project: Project
    let close: () -> Void

    /// History is folded away until opened; the choice is kept.
    @AppStorage("gitCard.historyOpen") private var historyOpen = false

    private let recentCount = 4
    private let changeCount = 4

    var body: some View {
        let status = model.git.status(for: project.path)
        VStack(alignment: .leading, spacing: 0) {
            if let status, !status.hasGit {
                note("git isn't installed. Run xcode-select --install in Terminal.")
            } else if let status, !status.repo {
                untracked
            } else if let status {
                header(status)
                if status.merging || !status.conflicts.isEmpty { conflictRow(status) }
                changesSincePull(status)
                recent(status)
                pullRequest
            } else {
                SkeletonLines(count: 3).padding(16)
            }
            rule
            footer
            if let status, status.hasGit, status.repo { pullButton(status) }
        }
        .padding(.vertical, 8)
        .frame(width: 340)
        // The drafted pull request follows what the branch holds.
        .onChange(of: status?.branch) { model.gitSend("pull_draft", project: project) }
        .onChange(of: status?.hasSomethingToCommit) { model.gitSend("pull_draft", project: project) }
        .onChange(of: status?.ahead) { model.gitSend("pull_draft", project: project) }
    }

    // MARK: Parts of the card

    private var rule: some View {
        Rectangle().fill(Ground.line).frame(height: 1).padding(.horizontal, 16).padding(.vertical, 6)
    }

    private func heading(_ text: String, trailing: String? = nil) -> some View {
        HStack {
            Text(text)
            Spacer()
            if let trailing { Text(trailing).monospacedDigit() }
        }
        .font(.system(size: 13)).foregroundStyle(.secondary)
        .padding(.horizontal, 16).padding(.top, 8).padding(.bottom, 4)
    }

    private func note(_ text: String) -> some View {
        Text(text).font(.system(size: 13)).foregroundStyle(.secondary)
            .fixedSize(horizontal: false, vertical: true)
            .padding(.horizontal, 16).padding(.bottom, 8)
    }

    private var untracked: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("\(project.name) isn't tracked yet")
                .font(.system(size: 14, weight: .semibold))
            Text("Every change to a design becomes a version you can go back to.")
                .font(.system(size: 13)).foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
            Button("Start Tracking Changes") { model.gitSend("init", project: project) }
                .buttonStyle(BarCapsuleStyle())
        }
        .padding(.horizontal, 16).padding(.bottom, 8)
    }

    /// The branch, and in words where it stands against GitHub.
    private func header(_ status: GitStatus) -> some View {
        HStack(spacing: 8) {
            Image(systemName: "arrow.triangle.branch").frame(width: 20)
            VStack(alignment: .leading, spacing: 1) {
                Text(status.branch).font(.system(size: 14, weight: .semibold)).lineLimit(1)
                Text(Self.sync(status)).font(.system(size: 12)).foregroundStyle(.secondary)
            }
            Spacer(minLength: 0)
        }
        .font(.system(size: 13))
        .padding(.horizontal, 16).padding(.vertical, 5)
    }

    static func sync(_ status: GitStatus) -> String {
        func versions(_ n: Int) -> String { "\(n) version\(n == 1 ? "" : "s")" }
        if status.remote == nil { return "Saved on this Mac only" }
        switch (status.ahead, status.behind) {
        case (0, 0): return "Up to date with GitHub"
        case (let a, 0): return "\(versions(a)) not on GitHub yet"
        case (0, let b): return "\(versions(b)) on GitHub to bring in"
        case (let a, let b): return "\(versions(a)) to send, \(versions(b)) to bring in"
        }
    }

    private func conflictRow(_ status: GitStatus) -> some View {
        GlanceRow(action: { close(); model.openProject(section: .changes) }) {
            Image(systemName: "exclamationmark.triangle").frame(width: 20).foregroundStyle(.orange)
            Text(status.conflicts.isEmpty ? "A merge is in progress"
                 : "\(status.conflicts.count) conflict\(status.conflicts.count == 1 ? "" : "s") to resolve")
        }
    }

    @ViewBuilder
    private func changesSincePull(_ status: GitStatus) -> some View {
        // Every accepted change is committed as it is made, so the list is what
        // the branch changes against the last pull request's base (the drafted
        // pull request has it), plus anything not yet committed.
        let draft = model.git.pullDrafts[ProjectStore.normal(project.path)]
        let waiting = status.changes.filter(\.isDesign)
        let designs = (draft?.changes ?? []).filter { d in !waiting.contains { $0.path == d.path } } + waiting
        if designs.isEmpty && status.unnamed == 0 {
            note("No changes since the last pull request.")
        } else {
            heading("Changes since the last pull request")
            ForEach(designs.prefix(changeCount)) { change in
                GlanceRow(action: { close(); model.openProject(section: .changes) }) {
                    GitPartPicture(project: project, sha: "", path: change.path, side: 32)
                    VStack(alignment: .leading, spacing: 1) {
                        Text(change.name).font(.system(size: 13, weight: .medium)).lineLimit(1)
                        if !change.summary.isEmpty {
                            Text(change.summary).font(.system(size: 12)).foregroundStyle(.secondary).lineLimit(1)
                        }
                    }
                    Spacer(minLength: 0)
                }
            }
            if designs.count > changeCount {
                note("and \(designs.count - changeCount) more")
            }
        }
        if status.ahead > 0 || status.behind > 0 {
            HStack(spacing: 8) {
                if status.behind > 0 {
                    Button("Bring in \(status.behind)") { model.gitSend("pull", project: project) }
                        .buttonStyle(WideButtonStyle())
                }
                if status.ahead > 0 {
                    Button("Send \(status.ahead) to GitHub") { model.gitSend("push", project: project) }
                        .buttonStyle(WideButtonStyle())
                }
            }
            .padding(.horizontal, 16).padding(.vertical, 6)
        }
        if let outcome = model.git.outcome {
            Text(outcome.text).font(.system(size: 12)).foregroundStyle(outcome.ok ? .green : .orange)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.horizontal, 16).padding(.bottom, 4)
        }
    }

    @ViewBuilder
    private func recent(_ status: GitStatus) -> some View {
        let rows = HistoryRow.group(model.git.commits[ProjectStore.normal(project.path)] ?? [])
        if !rows.isEmpty {
            rule
            Button { withAnimation(.easeOut(duration: 0.15)) { historyOpen.toggle() } } label: {
                HStack(spacing: 5) {
                    Text("History")
                    Image(systemName: "chevron.right")
                        .font(.system(size: 9, weight: .semibold))
                        .rotationEffect(.degrees(historyOpen ? 90 : 0))
                    Spacer()
                }
                .font(.system(size: 13)).foregroundStyle(.secondary)
                .padding(.horizontal, 16).padding(.vertical, 6)
                .contentShape(.rect)
            }
            .buttonStyle(.plain)
            .accessibilityLabel("History")
            .accessibilityValue(historyOpen ? "Shown" : "Hidden")
            if historyOpen {
                ForEach(rows.prefix(recentCount)) { row in
                    GlanceRow(action: { close(); model.openProject(section: .history) }) {
                        Image(systemName: row.folded ? "clock.arrow.circlepath" : "smallcircle.filled.circle")
                            .font(.system(size: row.folded ? 13 : 9)).frame(width: 20)
                            .foregroundStyle(.secondary)
                        Text(row.folded ? "\(row.commits.count) automatic saves" : row.title).lineLimit(1)
                        Spacer(minLength: 8)
                        Text(GitDates.ago(row.commits.first?.date)).font(.system(size: 12)).foregroundStyle(.tertiary).lineLimit(1)
                    }
                }
            }
        }
    }

    @ViewBuilder
    private var pullRequest: some View {
        if let pull = model.git.pull(for: model.selected?.file, in: project.path) {
            rule
            heading("Pull request")
            GlanceRow(action: { model.openGitHub(pull.url) }) {
                PullBadge(pull: pull)
                Text(pull.title).lineLimit(1)
                Spacer(minLength: 0)
                Image(systemName: "arrow.up.right").font(.system(size: 11)).foregroundStyle(.tertiary)
            }
        }
    }

    /// The pull request button, full width at the bottom: black when one can
    /// be opened, and when it cannot, grey with the reason under it. With an
    /// open pull request for the design it opens that one instead. The title
    /// and description are the drafted ones (`git_repo.draft_pull`).
    @ViewBuilder
    private func pullButton(_ status: GitStatus) -> some View {
        let draft = model.git.pullDrafts[ProjectStore.normal(project.path)]
        let existing = model.git.pull(for: model.selected?.file, in: project.path)
            .flatMap { $0.state == "open" ? $0 : nil }
        let working = model.git.working.contains("pull_create")
        let reason = Self.pullBlock(status, draft: draft)
        VStack(spacing: 6) {
            if let existing {
                Button { model.openGitHub(existing.url) } label: {
                    HStack(spacing: 7) {
                        Glyph(shape: PullRequestShape(), width: 15, height: 15, lineWidth: 1.3)
                        Text("View pull request \(existing.number)")
                    }
                }
                .buttonStyle(WideButtonStyle(filled: true))
            } else {
                Button {
                    guard let draft else { return }
                    model.gitSend("pull_create", project: project,
                                  ["title": draft.title, "body": draft.body,
                                   "head": status.branch, "base": draft.base])
                } label: {
                    HStack(spacing: 7) {
                        Glyph(shape: PullRequestShape(), width: 15, height: 15, lineWidth: 1.3)
                        Text(working ? "Opening…" : "Create pull request")
                    }
                }
                .buttonStyle(WideButtonStyle(filled: true))
                .disabled(reason != nil || working)
                // On the base branch the grey button says enough; the other reasons are spelled out.
                if let reason, status.branch != draft?.base {
                    Text(reason).font(.system(size: 12)).foregroundStyle(.secondary)
                        .multilineTextAlignment(.center).fixedSize(horizontal: false, vertical: true)
                }
            }
        }
        .padding(.horizontal, 16).padding(.top, 8).padding(.bottom, 8)
    }

    /// Why a pull request cannot be opened now, in words; nil when it can.
    static func pullBlock(_ status: GitStatus, draft: PullDraft?) -> String? {
        if status.github == nil { return "Put this project on GitHub to open a pull request." }
        if status.merging || !status.conflicts.isEmpty { return "Finish the merge first." }
        guard let draft else { return nil }
        if status.branch == draft.base { return "You're on \(draft.base). Make a branch to propose changes." }
        if draft.commits == 0 { return "Nothing new compared with \(draft.base)." }
        return nil
    }

    private var footer: some View {
        GlanceRow(action: { close(); model.openProject(section: .changes) }) {
            Text("View all history and branches").foregroundStyle(.secondary).padding(.leading, 28)
            Spacer(minLength: 0)
            Image(systemName: "chevron.right").font(.system(size: 10, weight: .semibold)).foregroundStyle(.tertiary)
        }
    }
}

/// A full-width button. The primary one (`filled`, when it is available) is a
/// lit black key: a top-to-bottom gradient, a hairline of light on its edge and
/// a soft shadow under it, so it reads as something to press. Everything else
/// is flat grey with a hairline, and a primary one that cannot be pressed
/// falls back to that.
struct WideButtonStyle: ButtonStyle {
    var filled = false
    @Environment(\.isEnabled) private var enabled
    @Environment(\.colorScheme) private var scheme

    func makeBody(configuration: Configuration) -> some View {
        let solid = filled && enabled
        let shape = RoundedRectangle(cornerRadius: 10, style: .continuous)
        let dark = scheme == .dark
        // The key's body: near-black in the light, near-white in the dark.
        let top = Color(white: dark ? 0.98 : 0.20)
        let bottom = Color(white: dark ? 0.86 : 0.07)
        configuration.label
            .font(.system(size: 13, weight: .semibold))
            .foregroundStyle(solid ? Color(white: dark ? 0.08 : 1) : enabled ? Color.primary : Color.secondary)
            .frame(maxWidth: .infinity)
            .padding(.vertical, 9)
            .background {
                if solid {
                    shape.fill(LinearGradient(colors: [top, bottom], startPoint: .top, endPoint: .bottom))
                        .overlay(shape.fill(Color.black.opacity(configuration.isPressed ? 0.25 : 0)))
                        .shadow(color: .black.opacity(dark ? 0.0 : 0.22), radius: 2, y: 1)
                } else {
                    shape.fill(Color.primary.opacity(configuration.isPressed ? 0.1 : 0.05))
                }
            }
            .overlay {
                if solid {
                    // Light catches the top edge and fades out down the sides.
                    shape.strokeBorder(LinearGradient(colors: [.white.opacity(dark ? 0.9 : 0.28), .white.opacity(0.04)],
                                                      startPoint: .top, endPoint: .bottom), lineWidth: 1)
                } else {
                    shape.strokeBorder(Ground.line, lineWidth: 1)
                }
            }
            .contentShape(shape)
    }
}

/// A full-width row that tints under the pointer, as the sidebar's do.
private struct GlanceRow<Content: View>: View {
    let action: () -> Void
    @ViewBuilder var content: Content
    @State private var hovering = false

    var body: some View {
        Button(action: action) {
            HStack(spacing: 8) { content }
                .font(.system(size: 13))
                .padding(.horizontal, 10).padding(.vertical, 5)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(RoundedRectangle(cornerRadius: 8, style: .continuous)
                    .fill(Color.primary.opacity(hovering ? 0.06 : 0)))
                .contentShape(.rect)
        }
        .buttonStyle(.plain)
        .padding(.horizontal, 6)
        .onHover { hovering = $0 }
    }
}

extension AppModel {
    /// What the git card shows: the status, the latest versions and the pull
    /// request the design is in.
    func refreshGitGlance() {
        guard let project = commitProject else { return }
        gitSend("status", project: project)
        gitSend("log", project: project)
        gitSend("design_pulls", project: project)
        gitSend("pull_draft", project: project)
    }

    /// The Git page, on one of its sections.
    func openProject(section: ProjectSection) {
        gitProjectID = commitProject?.id ?? gitProjectID
        git.section = section
        openProject()
    }
}
