import Foundation
import Testing
@testable import AthenaApp

/// Adding a project makes a folder of its own inside the one the user picked.
@MainActor
struct ProjectFolderTests {
    @Test func aNewProjectIsAFolderOfItsOwnInsideTheOnePicked() throws {
        let parent = FileManager.default.temporaryDirectory.appendingPathComponent("projfolder-\(UUID().uuidString)")
        try FileManager.default.createDirectory(at: parent, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: parent) }

        #expect(ProjectFolder.defaultName(for: parent).hasSuffix(" Designs"))
        let made = try ProjectFolder.create(named: "  Brackets ", in: parent).get()
        #expect(made.lastPathComponent == "Brackets", "the name is trimmed")
        #expect(made.deletingLastPathComponent().standardizedFileURL == parent.standardizedFileURL)
        var isDirectory: ObjCBool = false
        #expect(FileManager.default.fileExists(atPath: made.path, isDirectory: &isDirectory) && isDirectory.boolValue)

        // A name already taken by a folder is used as it is, its contents untouched.
        try Data("x".utf8).write(to: made.appendingPathComponent("keep.txt"))
        let again = try ProjectFolder.create(named: "Brackets", in: parent).get()
        #expect(again == made)
        #expect(FileManager.default.fileExists(atPath: made.appendingPathComponent("keep.txt").path))
    }

    @Test func aNameThatCannotBeAFolderIsRefusedAndMakesNothing() throws {
        let parent = FileManager.default.temporaryDirectory.appendingPathComponent("projfolder-\(UUID().uuidString)")
        try FileManager.default.createDirectory(at: parent, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: parent) }
        for bad in ["", "  ", ".", "..", "a/b", "a:b", "../escape"] {
            #expect(ProjectFolder.create(named: bad, in: parent) == .failure(.badName), "\(bad)")
        }
        #expect(try FileManager.default.contentsOfDirectory(atPath: parent.path).isEmpty)

        // A file in the way is a reason, not a project.
        try Data().write(to: parent.appendingPathComponent("taken"))
        if case .failure(.cannotCreate) = ProjectFolder.create(named: "taken", in: parent) {} else {
            Issue.record("a file named like the project should refuse it")
        }
    }
}
