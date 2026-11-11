import Foundation
import SwiftUI
import Testing
@testable import AthenaApp

/// Every section of the Git page drawn with a project's worth of history, so
/// the page can be looked at as a whole (`ATHENA_DESIGN_PNG`).
@Suite struct GitPageDrawingTests {
    static let folder = ProjectTests.folder

    static func model() throws -> AppModel {
        let model = AppModel(live: false)
        let (a, b) = try ProjectTests.beforeAndAfter()
        let project = Project(name: "Mugs", path: folder)
        model.projects.append(project)
        model.gitProjectID = project.id
        model.apply(ProjectTests.status([
            "changes": [
                ["path": "Mug.athena", "status": "modified", "design": true, "name": "Mug",
                 "summary": "h 90 → 135", "lines": ["h 90 → 135", "Added a fillet of 2 mm on the rim"]],
                ["path": "Lid.athena", "status": "untracked", "design": true, "name": "Lid",
                 "summary": "new design", "lines": []],
                ["path": "ATHENA.md", "status": "modified", "design": false, "name": "ATHENA.md",
                 "summary": "", "lines": []],
            ],
        ]))
        func commit(_ sha: String, _ subject: String, auto: Bool, hoursAgo: Double, author: String = "Max") -> [String: Any] {
            let date = ISO8601DateFormatter().string(from: Date().addingTimeInterval(-hoursAgo * 3600))
            return ["sha": sha, "short": String(sha.prefix(7)), "parents": ["p"], "author": author, "date": date,
                    "subject": subject, "body": auto ? "Athena-Auto: yes" : "", "refs": [], "auto": auto,
                    "designs": [["path": "Mug.athena", "status": "modified", "name": "Mug"]]]
        }
        model.apply(["kind": "git", "op": "log", "project": folder, "ok": true, "message": "",
                     "data": ["commits": [
                        commit("a1a1a1a1", "Mug: make it taller", auto: true, hoursAgo: 0.2),
                        commit("a2a2a2a2", "Mug: thicker wall", auto: true, hoursAgo: 0.5),
                        commit("n1n1n1n1", "Taller mug with a rounded rim", auto: false, hoursAgo: 3),
                        commit("n2n2n2n2", "Lid that screws on", auto: false, hoursAgo: 26, author: "sam"),
                        commit("n3n3n3n3", "Start tracking changes", auto: false, hoursAgo: 80),
                     ]]])
        model.apply(["kind": "git", "op": "branches", "project": folder, "ok": true, "message": "",
                     "data": ["branches": [
                        ["name": "main", "current": true, "ahead": 2, "behind": 0, "upstream": "origin/main",
                         "author": "Max", "date": "2026-11-10T10:00:00-05:00", "subject": "Taller mug"],
                        ["name": "wide-lid", "current": false, "ahead": 1, "behind": 3,
                         "author": "sam", "date": "2026-11-09T10:00:00-05:00", "subject": "Wider lid"],
                        ["name": "origin/main", "remote": true, "author": "Max",
                         "date": "2026-11-10T09:00:00-05:00", "subject": "Taller mug"],
                     ]]])
        model.apply(["kind": "git", "op": "pulls", "project": folder, "ok": true, "message": "",
                     "data": ["pulls": [
                        ["number": 7, "title": "Taller mug", "state": "open", "head": "taller", "base": "main",
                         "author": ["login": "sam"], "updated": "2026-11-10T10:00:00-05:00", "comments": 2],
                        ["number": 4, "title": "Wide lid", "state": "open", "draft": true, "head": "wide-lid",
                         "base": "main", "author": ["login": "max"], "updated": "2026-11-08T10:00:00-05:00"],
                     ]]])
        model.apply(["kind": "git", "op": "pull_detail", "project": folder, "ok": true, "message": "",
                     "data": ["number": 7, "title": "Taller mug", "state": "open", "head": "taller", "base": "main",
                              "head_sha": "head1", "base_sha": "base1", "author": ["login": "sam"],
                              "body": "The mug was too short for a 350 ml pour.",
                              "checks": [["name": "print-check", "status": "completed", "conclusion": "success"]],
                              "timeline": [["kind": "review", "author": ["login": "max"], "state": "APPROVED",
                                            "body": "Looks right.", "date": "2026-11-10T11:00:00-05:00"],
                                           ["kind": "comment", "author": ["login": "sam"],
                                            "body": "Printed it, fits the coaster.", "date": "2026-11-10T12:00:00-05:00"]],
                              "designs": [["path": "Mug.athena", "status": "modified", "design": true, "name": "Mug",
                                           "summary": "h 90 → 135", "lines": ["h 90 → 135"]]]]])
        for (sha, mesh) in [("base1", a), ("head1", b), ("", b), ("a1a1a1a1", b), ("a2a2a2a2", a),
                            ("n1n1n1n1", a), ("n2n2n2n2", a), ("n3n3n3n3", a)] {
            model.apply(["kind": "git_part", "project": folder, "sha": sha, "path": "Mug.athena", "ok": true, "mesh": mesh])
        }
        model.apply(["kind": "git", "op": "issues", "project": folder, "ok": true, "message": "",
                     "data": ["issues": [
                        ["number": 12, "title": "Handle is too thin to hold", "state": "open",
                         "author": ["login": "sam"], "labels": ["design"], "comments": 3,
                         "updated": "2026-11-10T10:00:00-05:00"],
                        ["number": 9, "title": "Coaster warps when printed", "state": "open",
                         "author": ["login": "max"], "comments": 0, "updated": "2026-11-07T10:00:00-05:00"],
                     ]]])
        model.apply(["kind": "git", "op": "issue_detail", "project": folder, "ok": true, "message": "",
                     "data": ["number": 12, "title": "Handle is too thin to hold", "state": "open",
                              "author": ["login": "sam"], "body": "It flexes when the mug is full.",
                              "url": "https://github.com/me/mugs/issues/12",
                              "timeline": [["kind": "comment", "author": ["login": "max"],
                                            "body": "Making it 8 mm.", "date": "2026-11-10T12:00:00-05:00"]]]])
        model.apply(["kind": "git", "op": "releases", "project": folder, "ok": true, "message": "",
                     "data": ["releases": [
                        ["id": 1, "tag": "v1.0", "name": "First print", "body": "The mug and coaster as printed.",
                         "date": "2026-11-09T10:00:00-05:00",
                         "assets": [["name": "Mug.stl", "size": 1_200_000, "url": "https://x/Mug.stl"],
                                    ["name": "Mug.step", "size": 340_000, "url": "https://x/Mug.step"]]],
                     ]]])
        model.apply(["kind": "git", "op": "people", "project": folder, "ok": true, "message": "",
                     "data": ["people": [["login": "max", "role": "admin"], ["login": "sam", "role": "write"]]]])
        model.showProject = true
        return model
    }

    @Test func eachSectionDraws() throws {
        let model = try Self.model()
        for section in ProjectSection.allCases {
            model.git.section = section
            if section == .pulls { model.git.openPull = 7 }
            if section == .issues { model.git.openIssue = 12 }
            if section == .history { model.git.openCommit = nil }
            let rep = try #require(DesignWindowRenderTests.render(model, as: "git-\(section.rawValue)",
                                                                  size: CGSize(width: 1300, height: 860)))
            #expect(rep.pixelsWide >= 1300)
        }
    }
}
