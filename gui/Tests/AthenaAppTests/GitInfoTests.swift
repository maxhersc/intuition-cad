import AppKit
import SwiftUI
import Testing
@testable import AthenaApp

/// The Commit button's card: the project's git at a glance.
@MainActor
struct GitInfoTests {
    private func model(_ status: [String: Any], commits: [[String: Any]] = []) -> (AppModel, Project) {
        let model = AppModel(live: false)
        let project = Project(name: "bookmarks", path: "/tmp/athena-git-info-test")
        let key = ProjectStore.normal(project.path)
        model.git.statuses[key] = GitStatus(status.merging(["project": project.path, "name": project.name]) { a, _ in a })
        model.git.commits[key] = commits.map(GitCommit.init)
        return (model, project)
    }

    private func draw(_ model: AppModel, _ project: Project, _ name: String,
                      ) throws -> NSBitmapImageRep {
        let host = NSHostingView(rootView: GitInfoPopover(project: project) {}
            .modifier(GitCardSurface())
            .environment(model).font(baseFont).padding(28).background(Ground.chat))
        host.frame = CGRect(origin: .zero, size: host.fittingSize)
        host.layoutSubtreeIfNeeded()
        RunLoop.current.run(until: Date().addingTimeInterval(0.3))
        let rep = try #require(host.bitmapImageRepForCachingDisplay(in: host.bounds))
        host.cacheDisplay(in: host.bounds, to: rep)
        if let dir = ProcessInfo.processInfo.environment["ATHENA_GIT_PNG"],
           let png = rep.representation(using: .png, properties: [:]) {
            try? png.write(to: URL(fileURLWithPath: dir).appendingPathComponent(name))
        }
        return rep
    }

    @Test func theCardDrawsABranchChangesAndHistory() throws {
        let (model, project) = model([
            "repo": true, "has_git": true, "branch": "main", "ahead": 2, "behind": 1, "remote": "origin", "github": ["owner": "me", "repo": "bookmarks"],
            "changes": [["path": "/tmp/athena-git-info-test/Mug.athena", "name": "Mug", "design": true,
                         "status": "modified", "summary": "Handle made 4 mm thicker"]],
            "unnamed": 3, "has_commits": true,
            "draft": "Update Mug\n\n- Mug: Handle made 4 mm thicker",
        ], commits: [
            ["sha": "a1", "subject": "Add a handle", "date": "2026-11-21T20:00:00Z", "auto": false],
            ["sha": "b2", "subject": "Auto save", "date": "2026-11-21T19:00:00Z", "auto": true],
            ["sha": "c3", "subject": "Auto save", "date": "2026-11-21T18:50:00Z", "auto": true],
        ])
        model.git.pullDrafts[ProjectStore.normal(project.path)] = PullDraft(
            ["base": "main", "title": "Update Mug", "body": "", "commits": 3,
             "files": [["path": "Lid.athena", "name": "Lid", "design": true, "status": "added", "summary": "new design, 4 steps"]]])
        let rep = try draw(model, project, "git-card.png")
        #expect(rep.pixelsHigh > 300)
    }

    @Test func aBranchReadyToProposeShowsTheBlackButton() throws {
        let (model, project) = model([
            "repo": true, "has_git": true, "branch": "wider-mug", "remote": "origin",
            "github": ["owner": "me", "repo": "bookmarks"], "has_commits": true,
        ], commits: [["sha": "a1", "subject": "Wider mug", "date": "2026-11-21T20:00:00Z", "auto": false]])
        model.git.pullDrafts[ProjectStore.normal(project.path)] = PullDraft(
            ["base": "main", "title": "Wider mug", "body": "", "commits": 1])
        let rep = try draw(model, project, "git-card-pr.png")
        #expect(rep.pixelsHigh > 100)
    }

    @Test func aPullRequestSaysWhyItCannotBeOpened() {
        func status(_ extra: [String: Any]) -> GitStatus {
            GitStatus(["repo": true, "branch": "wider-mug", "remote": "origin",
                       "github": ["owner": "me", "repo": "b"]].merging(extra) { _, new in new })
        }
        let ready = PullDraft(["base": "main", "commits": 2])
        #expect(GitInfoPopover.pullBlock(status([:]), draft: ready) == nil)
        #expect(GitInfoPopover.pullBlock(status(["github": NSNull()]), draft: ready)?.contains("GitHub") == true)
        // Automatic saves are commits already, and a design still waiting is saved when
        // the pull request is opened: neither holds it back.
        #expect(GitInfoPopover.pullBlock(status(["unnamed": 2]), draft: ready) == nil)
        #expect(GitInfoPopover.pullBlock(status(["changes": [["path": "Mug.athena", "design": true]]]),
                                         draft: ready) == nil)
        #expect(GitInfoPopover.pullBlock(status(["branch": "main"]), draft: ready)?.contains("Make a branch") == true)
        #expect(GitInfoPopover.pullBlock(status([:]), draft: PullDraft(["base": "main", "commits": 0]))?
            .contains("Nothing new") == true)
        // Until the draft arrives nothing is said: the button is simply not ready.
        #expect(GitInfoPopover.pullBlock(status([:]), draft: nil) == nil)
    }

    @Test func aCleanProjectSaysEverythingIsCommitted() throws {
        let (model, project) = model(["repo": true, "has_git": true, "branch": "main", "has_commits": true])
        let rep = try draw(model, project, "git-card-clean.png")
        #expect(rep.pixelsHigh > 100)
    }

    @Test func anUntrackedProjectOffersToStart() throws {
        let (model, project) = model(["repo": false, "has_git": true])
        let rep = try draw(model, project, "git-card-untracked.png")
        #expect(rep.pixelsHigh > 100)
    }
}
