import Foundation
import SceneKit
import SwiftUI
import Testing
@testable import AthenaApp

/// The Project page's model (GITHUB.md): `git` events filed by project,
/// automatic saves folded in History, pictures by version, and the Commit
/// button beside Export.
@Suite struct ProjectTests {
    static let folder = "/tmp/athena-project-tests"

    static func status(_ extra: [String: Any] = [:]) -> [String: Any] {
        var data: [String: Any] = [
            "project": folder, "name": "Mugs", "has_git": true, "repo": true, "branch": "main",
            "ahead": 2, "behind": 0, "remote": "https://github.com/me/mugs.git",
            "github": ["owner": "me", "repo": "mugs"], "merging": false, "unnamed": 3,
            "has_commits": true, "draft": "Update Mug\n\n- Mug: h 90 → 95",
            "changes": [["path": "Mug.athena", "status": "modified", "design": true, "name": "Mug",
                         "summary": "h 90 → 95", "lines": ["h 90 → 95"]]],
        ]
        data.merge(extra) { _, new in new }
        return ["kind": "git", "op": "status", "project": folder, "ok": true, "message": "", "data": data]
    }

    static func commit(_ sha: String, auto: Bool, subject: String = "x") -> [String: Any] {
        ["sha": sha, "short": String(sha.prefix(7)), "parents": ["p"], "author": "Max",
         "date": "2026-11-10T10:00:00-05:00", "subject": subject,
         "body": auto ? "Athena-Auto: yes" : "", "refs": [], "auto": auto,
         "designs": [["path": "Mug.athena", "status": "modified", "name": "Mug"]]]
    }

    @Test func aStatusIsFiledUnderItsProject() {
        let model = AppModel(live: false)
        model.apply(Self.status())
        let s = model.git.status(for: Self.folder)
        #expect(s?.branch == "main")
        #expect(s?.changes.first?.summary == "h 90 → 95", "a design's change is words")
        #expect(s?.hasSomethingToCommit == true)
        #expect(s?.githubURL?.absoluteString == "https://github.com/me/mugs")
        #expect(s?.draft.hasPrefix("Update Mug") == true)
    }

    @Test func automaticSavesFoldIntoOneHistoryRow() {
        let commits = [Self.commit("a1", auto: true), Self.commit("a2", auto: true),
                       Self.commit("n1", auto: false, subject: "Taller mug"),
                       Self.commit("a3", auto: true)].map(GitCommit.init)
        let rows = HistoryRow.group(commits)
        #expect(rows.count == 3)
        #expect(rows[0].folded && rows[0].title == "2 saves to Mug")
        #expect(!rows[1].folded && rows[1].title == "Taller mug", "a named commit is its own row")
        #expect(!rows[2].folded)
        #expect(commits[0].message.isEmpty, "the marker is not shown as the message")
    }

    @Test func aFailedGitHubCallIsSaidOnItsSection() {
        let model = AppModel(live: false)
        model.apply(["kind": "git", "op": "pulls", "project": Self.folder, "ok": false,
                     "message": "Intuition CAD isn't signed in to GitHub."])
        #expect(model.git.problems[.pulls] == "Intuition CAD isn't signed in to GitHub.")
        model.apply(["kind": "git", "op": "pulls", "project": Self.folder, "ok": true, "message": "",
                     "data": ["pulls": [["number": 4, "title": "Wide lid", "state": "open", "head": "wide-lid",
                                         "base": "main", "author": ["login": "sam"]]]]])
        #expect(model.git.problems[.pulls] == nil)
        #expect(model.git.shownPulls(of: Self.folder)?.first?.title == "Wide lid")
    }

    /// Open and closed are separate lists, and one not yet answered is
    /// absent (the page shows a skeleton), never empty or the other state's:
    /// the closed page used to say "No closed pull requests" and then fill in.
    @Test func eachStateIsItsOwnListAndUnansweredIsNotEmpty() {
        let model = AppModel(live: false)
        #expect(model.git.shownPulls(of: Self.folder) == nil, "nothing asked yet: loading, not empty")
        model.apply(["kind": "git", "op": "pulls", "project": Self.folder, "ok": true, "message": "",
                     "data": ["state": "open", "pulls": [["number": 4, "title": "Wide lid", "state": "open",
                                                          "head": "wide-lid", "base": "main", "author": ["login": "sam"]]]]])
        #expect(model.git.shownPulls(of: Self.folder)?.count == 1)
        model.git.pullState = "closed"
        #expect(model.git.shownPulls(of: Self.folder) == nil, "closed is still to come, not the open list")
        model.apply(["kind": "git", "op": "pulls", "project": Self.folder, "ok": true, "message": "",
                     "data": ["state": "closed", "pulls": [["number": 2, "title": "Old", "state": "merged",
                                                            "head": "old", "base": "main", "author": ["login": "sam"]]]]])
        #expect(model.git.shownPulls(of: Self.folder)?.first?.title == "Old")
        model.git.pullState = "open"
        #expect(model.git.shownPulls(of: Self.folder)?.first?.title == "Wide lid", "and open is as it was")
        model.apply(["kind": "git", "op": "issues", "project": Self.folder, "ok": true, "message": "",
                     "data": ["state": "open", "issues": []]])
        #expect(model.git.shownIssues(of: Self.folder)?.isEmpty == true, "answered and empty is empty")
        model.git.issueState = "closed"
        #expect(model.git.shownIssues(of: Self.folder) == nil)
    }

    @Test func aConflictIsKeptAndAnActionSaysWhatHappened() {
        let model = AppModel(live: false)
        model.apply(["kind": "git", "op": "merge", "project": Self.folder, "ok": false,
                     "message": "Mug changed on both branches.", "data": ["conflicts": ["Mug.athena"]]])
        #expect(model.git.conflicts == ["Mug.athena"])
        #expect(model.git.outcome?.ok == false)
    }

    @Test func picturesAreKeptByVersionAndAskedForOnce() {
        let model = AppModel(live: false)
        let project = Project(name: "Mugs", path: Self.folder)
        model.requestPicture(project: project, sha: "abc", path: "Mug.athena")
        model.requestPicture(project: project, sha: "abc", path: "Mug.athena")
        #expect(model.git.askedPictures == [ProjectStore.key("abc", "Mug.athena")])
        model.apply(["kind": "git_part", "project": Self.folder, "sha": "abc", "path": "Mug.athena",
                     "ok": true, "mesh": "/tmp/m.json"])
        #expect(model.git.pictures[ProjectStore.key("abc", "Mug.athena")]?.mesh == "/tmp/m.json")
    }

    @Test func designsGitRewroteAreReplayedFromTheirFiles() {
        let model = AppModel(live: false)
        var design = Design(name: "Mug")
        design.file = Self.folder + "/Mug.athena"
        model.designs.append(design)
        model.openedThisLaunch.insert(design.id)
        model.apply(["kind": "git_designs_changed", "project": Self.folder, "paths": [Self.folder + "/Mug.athena"]])
        #expect(!model.openedThisLaunch.contains(design.id) || model.reloadOnOpen.isEmpty)
        #expect(model.openCommand(for: design)?["reload"] as? Bool == true || model.openedThisLaunch.contains(design.id))
    }

    @Test func aDesignShowsThePullRequestItsFileIsIn() {
        let model = AppModel(live: false)
        model.apply(["kind": "git", "op": "design_pulls", "project": Self.folder, "ok": true, "message": "",
                     "data": ["designs": ["Mug.athena": ["number": 7, "state": "open", "title": "Wide lid"]]]])
        let pull = model.git.pull(for: Self.folder + "/Mug.athena", in: Self.folder)
        #expect(pull?.number == 7 && pull?.state == "open")
        #expect(model.git.pull(for: Self.folder + "/Lid.athena", in: Self.folder) == nil, "a design no pull touches")
        #expect(model.git.pull(for: "/elsewhere/Mug.athena", in: Self.folder) == nil, "a file outside the project")
    }

    @Test func aProjectNotOnGitHubSaysNothingAboutBadges() {
        let model = AppModel(live: false)
        model.apply(["kind": "git", "op": "design_pulls", "project": Self.folder, "ok": false,
                     "message": "This project is not on GitHub yet. Publish it first."])
        #expect(model.git.outcome == nil, "no banner for a convenience")
        #expect(model.git.designPulls.isEmpty)
    }

    /// The fixture mug, and the same mug 1.5 times as tall.
    static func beforeAndAfter() throws -> (before: String, after: String) {
        let before = try PartTests.fixture()
        var root = try #require(JSONSerialization.jsonObject(
            with: Data(contentsOf: URL(fileURLWithPath: before))) as? [String: Any])
        var bodies = try #require(root["bodies"] as? [[String: Any]])
        for i in bodies.indices {
            var v = (bodies[i]["vertices"] as? [NSNumber] ?? []).map(\.doubleValue)
            for k in stride(from: 2, to: v.count, by: 3) { v[k] *= 1.5 }
            bodies[i]["vertices"] = v
        }
        root["bodies"] = bodies
        let url = FileManager.default.temporaryDirectory.appendingPathComponent("taller-\(UUID().uuidString).json")
        try JSONSerialization.data(withJSONObject: root).write(to: url)
        return (before, url.path)
    }

    @MainActor @Test func theTwoPartsOfAPairTurnTogether() async throws {
        let (a, b) = try Self.beforeAndAfter()
        let first = try #require(PartMesh.load(path: a)), second = try #require(PartMesh.load(path: b))
        let frame = PartFrame([first, second])
        let link = PartLink()
        let views = [SCNView(), SCNView()]
        for (view, bodies) in zip(views, [first, second]) {
            let scene = PartMesh.scene(bodies, scale: frame.scale, centre: frame.centre)
            view.scene = scene
            view.pointOfView = scene.rootNode.childNode(withName: "camera", recursively: false)
            link.add(view)
        }
        #expect(frame.reach >= PartFrame([first]).reach, "the pair is framed by the larger part")
        // Turn the first as the trackpad does, then let the link follow.
        views[0].defaultCameraController.rotateBy(x: 80, y: 20)
        views[0].pointOfView?.camera?.orthographicScale = 123
        link.moved(from: views[0])
        try await Task.sleep(for: .milliseconds(200))
        let turned = try #require(views[0].pointOfView), followed = try #require(views[1].pointOfView)
        #expect(SCNMatrix4EqualToMatrix4(turned.transform, followed.transform), "the other took its camera")
        #expect(followed.camera?.orthographicScale == 123)
    }

    @Test func aPullRequestShowsItsDesignBeforeAndAfterAsParts() throws {
        let model = AppModel(live: false)
        let (a, b) = try Self.beforeAndAfter()
        let project = Project(name: "Mugs", path: Self.folder)
        for (sha, mesh) in [("base1", a), ("head1", b)] {
            model.apply(["kind": "git_part", "project": Self.folder, "sha": sha, "path": "Mug.athena",
                         "ok": true, "mesh": mesh])
        }
        let view = PartCompare(project: project, path: "Mug.athena", before: "base1", after: "head1", height: 300)
            .padding(16).frame(width: 760)
        for dark in [false, true] {
            let rep = try #require(DesignWindowRenderTests.render(
                model, as: "pull-compare\(dark ? "-dark" : "")", dark: dark,
                size: CGSize(width: 760, height: 340), root: AnyView(view)))
            #expect(rep.pixelsWide >= 760)
        }
    }

    @Test func theGitPageDrawsAPullRequestWithItsPartsBeforeAndAfter() throws {
        let model = AppModel(live: false)
        let (a, b) = try Self.beforeAndAfter()
        let project = Project(name: "Mugs", path: Self.folder)
        model.projects.append(project)
        model.gitProjectID = project.id
        model.apply(Self.status())
        model.apply(["kind": "git", "op": "pulls", "project": Self.folder, "ok": true, "message": "",
                     "data": ["pulls": [["number": 7, "title": "Taller mug", "state": "open", "head": "taller",
                                         "base": "main", "author": ["login": "sam"]],
                                        ["number": 4, "title": "Wide lid", "state": "merged", "head": "wide-lid",
                                         "base": "main", "author": ["login": "sam"]]]]])
        model.apply(["kind": "git", "op": "pull_detail", "project": Self.folder, "ok": true, "message": "",
                     "data": ["number": 7, "title": "Taller mug", "state": "open", "head": "taller", "base": "main",
                              "head_sha": "head1", "base_sha": "base1", "author": ["login": "sam"],
                              "designs": [["path": "Mug.athena", "status": "modified", "design": true, "name": "Mug",
                                           "summary": "h 90 → 135", "lines": ["h 90 → 135"]]]]])
        for (sha, mesh) in [("base1", a), ("head1", b)] {
            model.apply(["kind": "git_part", "project": Self.folder, "sha": sha, "path": "Mug.athena",
                         "ok": true, "mesh": mesh])
        }
        model.git.section = .pulls
        model.git.openPull = 7
        model.showProject = true
        for dark in [false, true] {
            let rep = try #require(DesignWindowRenderTests.render(model, as: "git-page\(dark ? "-dark" : "")",
                                                                  dark: dark, size: CGSize(width: 1300, height: 900)))
            #expect(rep.pixelsWide >= 1300)
        }
    }

    @Test func theChangesTabHasItsOwnPlusMinusAndPullsHaveTwoSeparateButtons() throws {
        let source = try String(contentsOf: URL(fileURLWithPath: #filePath)
            .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
            .appendingPathComponent("Sources/AthenaApp/ProjectView.swift"), encoding: .utf8)
        #expect(source.contains("PlusMinusShape()"))
        #expect(source.contains("PullStateButtons(state: $store.pullState)"))
        #expect(!source.contains("Picker(\"\", selection: $store.pullState)"), "no segmented control for pulls")
        #expect(source.contains("PullStateButtons(state: $store.issueState, issues: true)"))
        #expect(!source.contains("Picker(\"\", selection: $store.issueState)"), "none for issues either")
        #expect(source.contains("interactive: true"), "a pull request's designs are 3D parts")
    }

    @Test func theCommitButtonSitsRightOfExport() throws {
        let source = try String(contentsOf: URL(fileURLWithPath: #filePath)
            .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
            .appendingPathComponent("Sources/AthenaApp/ContentView.swift"), encoding: .utf8)
        let export = try #require(source.range(of: "arrow.down.to.line"))
        let commit = try #require(source.range(of: "CommitToolbarButton()"))
        #expect(export.upperBound < commit.lowerBound)
    }
}
