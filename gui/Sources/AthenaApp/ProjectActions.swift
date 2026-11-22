import AppKit
import SwiftUI
import Foundation

// What the Project page and the Commit button ask the pipeline to do
// (GITHUB.md). Every git or GitHub action goes out as one `git` command and
// comes back as one `git` event (`git_bridge.py`).

extension AppModel {
    /// The project the page shows: the one picked on it, else the selected
    /// design's, else the first.
    var gitProject: Project? {
        if let id = gitProjectID, let p = projects.first(where: { $0.id == id }) { return p }
        if let design = selected, let p = project(of: design) { return p }
        return draftProjectValue ?? orderedProjects.first
    }

    /// Opens the Commit popover from the keyboard (the Commit command).
    func requestCommit() { commitRequest += 1 }

    /// The part's toggle, from the button or its key: shows or hides it
    /// beside the chat, or brings its own window forward.
    func togglePart(openOwnWindow: () -> Void) {
        if designPlacement.placement == .window {
            openOwnWindow()
        } else {
            withAnimation(PlacementState.animation) { designPlacement.toggle() }
        }
    }

    /// The selected design's project, which the Commit button acts on.
    var commitProject: Project? {
        if let design = selected { return project(of: design) }
        return draftProjectValue
    }

    /// Show the Project page in place of the conversation.
    func openProject() {
        showProject = true
        refreshProject()
    }

    /// Ask for everything the page's current section shows.
    func refreshProject() {
        guard let project = gitProject else { return }
        gitSend("status", project: project)
        gitSend("design_pulls", project: project)
        switch git.section {
        case .changes: break
        case .history: gitSend("log", project: project)
        case .branches: gitSend("branches", project: project)
        case .pulls: gitSend("pulls", project: project, ["state": git.pullState])
        case .issues: gitSend("issues", project: project, ["state": git.issueState])
        case .releases: gitSend("releases", project: project)
        case .people: gitSend("people", project: project)
        }
    }

    /// The Commit button's status for the selected design's project.
    func refreshCommitStatus() {
        guard let project = commitProject else { return }
        gitSend("status", project: project)
    }

    /// Ask each project which pull request its designs are in, for the
    /// sidebar's badges. A project that is not on GitHub answers quietly.
    func refreshDesignPulls() {
        for project in projects { gitSend("design_pulls", project: project) }
    }

    func gitSend(_ op: String, project: Project?, _ extra: [String: Any] = [:]) {
        guard let project else { return }
        var command: [String: Any] = ["cmd": "git", "op": op, "project": project.path]
        command.merge(extra) { _, new in new }
        if !["status", "log", "branches", "pulls", "issues", "releases", "people", "part",
             "commit_detail", "pull_detail", "issue_detail", "merge_preview", "design_pulls",
             "pull_draft"].contains(op) {
            git.working.insert(op)
            git.outcome = nil
        }
        bridge.send(command)
    }

    /// A design's picture at one version (sha "" is the file on disk now).
    func requestPicture(project: Project?, sha: String, path: String) {
        let key = ProjectStore.key(sha, path)
        guard let project, git.pictures[key] == nil, !git.askedPictures.contains(key) else { return }
        git.askedPictures.insert(key)
        bridge.send(["cmd": "git", "op": "part", "project": project.path, "sha": sha, "path": path])
    }

    func gitEvent(_ kind: String, _ e: [String: Any]) {
        switch kind {
        case "git_part":
            git.takePicture(e)
        case "git_designs_changed":
            designFilesChanged(e["paths"] as? [String] ?? [])
        default:
            let op = git.take(e)
            let project = e["project"] as? String
            // After anything that changed history, what the page shows is out
            // of date: ask again for the section on screen.
            let changesHistory: Set<String> = ["commit", "committed", "init", "restore", "switch",
                                               "merge", "pull", "resolve", "merge_abort", "branch_create",
                                               "publish", "push", "fetch", "discard", "pull_merge"]
            if changesHistory.contains(op), let p = projects.first(where: {
                ProjectStore.normal($0.path) == ProjectStore.normal(project ?? "")
            }) {
                if showProject, git.section == .history { gitSend("log", project: p) }
                if showProject, git.section == .branches { gitSend("branches", project: p) }
                if op == "pull_merge" { gitSend("pulls", project: p, ["state": git.pullState]) }
            }
            if op == "pull_create" || op == "pull_merge", let p = projects.first(where: {
                ProjectStore.normal($0.path) == ProjectStore.normal(project ?? "")
            }) { gitSend("design_pulls", project: p) }
            if op == "pull_create" || op == "pull_merge" || op == "review" || op == "comment",
               let n = git.openPull, let p = gitProject {
                gitSend("pull_detail", project: p, ["number": n])
            }
            if op == "issue_create" || op == "issue_state" || (op == "comment" && git.openIssue != nil),
               let p = gitProject {
                gitSend("issues", project: p, ["state": git.issueState])
                if let n = git.openIssue { gitSend("issue_detail", project: p, ["number": n]) }
            }
            if op == "release_create", let p = gitProject { gitSend("releases", project: p) }
            if op == "invite", let p = gitProject { gitSend("people", project: p) }
        }
    }

    /// A switch, pull, merge or restore rewrote these design files: each
    /// design they belong to is replayed from its file again, the selected one
    /// now and the others when they are next selected.
    func designFilesChanged(_ paths: [String]) {
        let changed = Set(paths.map(ProjectStore.normal))
        for design in designs where design.file.map({ changed.contains(ProjectStore.normal($0)) }) == true {
            openedThisLaunch.remove(design.id)
            reloadOnOpen.insert(design.id)
        }
        openSelectedIfNeeded()
    }

    func openGitHub(_ url: URL?) {
        if let url { NSWorkspace.shared.open(url) }
    }
}
