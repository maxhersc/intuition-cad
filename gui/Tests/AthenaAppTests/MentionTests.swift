import AppKit
import Foundation
import SwiftUI
import Testing
@testable import AthenaApp

/// `@` in the message box: which `@` is being typed, what it offers, what
/// picking writes, and which words of a sent message are references.
@MainActor
struct MentionTests {
    static let base = Mention(kind: .part, name: "Base Plate", component: "Bracket")
    static let lid = Mention(kind: .part, name: "Lid")
    static let spec = Mention(kind: .file, name: "notes/spec.md")
    static let step = Mention(kind: .file, name: "bracket.step")
    static let folder = Mention(kind: .folder, name: "notes")
    static let all = [base, lid, spec, step, folder]

    // MARK: Which @ is being typed

    @Test func anAtAtTheCaretOpensTheList() {
        #expect(MentionText.activeQuery(in: "@", caret: 1) == .init(start: 0, text: ""))
        #expect(MentionText.activeQuery(in: "make @ba", caret: 8) == .init(start: 5, text: "ba"))
        #expect(MentionText.activeQuery(in: "a @x\nb", caret: 4) == .init(start: 2, text: "x"),
                "text after the caret is not part of the query")
    }

    @Test func anAtInsideAWordIsNotAMention() {
        #expect(MentionText.activeQuery(in: "mail me@x.com", caret: 13) == nil,
                "an address is not a reference")
    }

    @Test func theQueryEndsAtASpaceUnlessItWasQuoted() {
        #expect(MentionText.activeQuery(in: "@base then", caret: 10) == nil)
        #expect(MentionText.activeQuery(in: "@\"Base Pl", caret: 9) == .init(start: 0, text: "Base Pl"))
        #expect(MentionText.activeQuery(in: "@\"Base\" more", caret: 12) == nil,
                "a closed quote is a finished mention")
        #expect(MentionText.activeQuery(in: "@a\n@b", caret: 5) == .init(start: 3, text: "b"))
        #expect(MentionText.activeQuery(in: "@a\nb", caret: 4) == nil, "never across a line")
    }

    // MARK: How an entry is named

    @Test func aFileIsShownWithoutItsTypeOrQuotes() {
        #expect(Self.step.label(among: Self.all) == "bracket", "the icon says it is a CAD file")
        #expect(Self.spec.label(among: Self.all) == "spec")
        #expect(Self.base.label(among: Self.all) == "Base Plate", "a part keeps its name, with no quotes")
        #expect(Self.folder.label(among: Self.all) == "notes")
    }

    @Test func theTypeComesBackWhenTwoFilesWouldReadTheSame() {
        let picture = Mention(kind: .file, name: "bracket.png")
        let both = [Self.step, picture]
        #expect(Self.step.label(among: both) == "bracket.step")
        #expect(picture.label(among: both) == "bracket.png")
        #expect(picture.label(among: [picture]) == "bracket")
    }

    // MARK: Ranking

    @Test func namesThatStartWithWhatWasTypedComeFirst() {
        let rows = MentionText.rank(Self.all, query: "sp")
        #expect(rows.first == Self.spec)
        #expect(MentionText.rank(Self.all, query: "").first == Self.base, "parts lead an empty query")
        #expect(MentionText.rank(Self.all, query: "zzz").isEmpty)
        #expect(MentionText.rank(Self.all, query: "notes/sp").contains(Self.spec), "a path match counts")
        #expect(MentionText.rank(Self.all, query: "bkt").first == Self.step, "letters in order count")
    }

    @Test func aNoteIsFoundByItsTitleAndSentAsTheFile() {
        let note = Mention.note(path: "notes/style.md", title: "Style guide")
        #expect(note.label(among: [note]) == "Style guide")
        #expect(note.symbol == "note.text")
        #expect(MentionText.rank([note, Self.step], query: "guide").first == note, "found by title")
        #expect(MentionText.rank([note, Self.step], query: "style.md").first == note, "and by path")
        #expect(note.inlineToken == "[file notes/style.md]", "what is sent is the file, so mentions.py needs no change")
        #expect(note.id == Mention(kind: .file, name: "notes/style.md").id)
        #expect(Mention.note(path: "a.md", title: "  ").label(among: []) == "a", "no title: as any file is shown")
    }

    @Test func theListIsBounded() {
        let many = (0..<50).map { Mention(kind: .file, name: "f\($0).txt") }
        #expect(MentionText.rank(many, query: "f").count == 8)
    }

    // MARK: Which words of a sent message are references

    // MARK: The list of files

    @Test func theProjectListSkipsHiddenAndGeneratedFoldersAndIsBreadthFirst() throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent("mentions-\(UUID().uuidString)")
        let fm = FileManager.default
        try fm.createDirectory(at: root.appendingPathComponent("notes"), withIntermediateDirectories: true)
        try fm.createDirectory(at: root.appendingPathComponent("node_modules"), withIntermediateDirectories: true)
        try fm.createDirectory(at: root.appendingPathComponent(".git"), withIntermediateDirectories: true)
        try Data().write(to: root.appendingPathComponent("a.step"))
        try Data().write(to: root.appendingPathComponent(".hidden"))
        try Data().write(to: root.appendingPathComponent("notes/spec.md"))
        try Data().write(to: root.appendingPathComponent("node_modules/x.js"))
        defer { try? fm.removeItem(at: root) }

        let listed = ProjectFiles.list(root: root)
        #expect(listed.map(\.name) == ["a.step", "notes", "notes/spec.md"])
        #expect(listed.map(\.kind) == [.file, .folder, .file])
    }

    @Test func theAppsOwnWorkingPapersAreNeverOffered() throws {
        let fm = FileManager.default
        let root = fm.temporaryDirectory.appendingPathComponent("hidden-\(UUID().uuidString)")
        defer { try? fm.removeItem(at: root) }
        // Where exports go now, and where an earlier version put them.
        for dir in [".athena/20261001_184200 Box", "20261001_184200 Design an L-bracket",
                    "20261001_190000 box (2)", "Brackets"] {
            try fm.createDirectory(at: root.appendingPathComponent(dir), withIntermediateDirectories: true)
            try Data("x".utf8).write(to: root.appendingPathComponent(dir).appendingPathComponent("request.txt"))
        }
        try Data("x".utf8).write(to: root.appendingPathComponent("mine.step"))
        let listed = ProjectFiles.list(root: root).map(\.name)
        #expect(listed == ["Brackets", "mine.step", "Brackets/request.txt"], "\(listed)")
        #expect(ProjectFiles.isRunFolder("20261001_184200"))
        #expect(!ProjectFiles.isRunFolder("2026 plans") && !ProjectFiles.isRunFolder("notes_20261001_184200"))
    }

    /// `projects.py` decides where exports go and what an old one looks like;
    /// the list must leave out exactly what that file says.
    @Test func theRunFolderPatternIsTheOneProjectsPyUses() throws {
        let root = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
            .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        let python = try String(contentsOf: root.appendingPathComponent("projects.py"), encoding: .utf8)
        #expect(python.contains("re.compile(r\"\(ProjectFiles.runFolderPattern)\")"))
        #expect(python.contains(#"HIDDEN = ".athena""#))
    }

    // MARK: Parts from the design's state

    @Test func theLatestStateSaysWhichPartsTheDesignHas() {
        let model = PartTests.running()
        model.apply(["kind": "state", "session": PartTests.session.uuidString,
                     "added": 1, "removed": 0,
                     "bodies": [["name": "Base", "component": "Bracket"], ["name": "Lid"],
                                ["name": ""]]])
        #expect(model.mentionableParts.map(\.name) == ["Base", "Lid"], "a body with no name is not offered")
        #expect(model.mentionableParts.first?.detail == "Bracket")
        model.apply(["kind": "state", "session": PartTests.session.uuidString,
                     "added": 0, "removed": 0, "bodies": [["name": "Lid"]]])
        #expect(model.mentionableParts.map(\.name) == ["Lid"], "a body that is gone is not offered")
    }

    @Test func aSavedDesignFromBeforeAtStillDecodes() throws {
        // A design as the last version saved it: the new keys are simply absent.
        let item = Item(kind: .user, text: "hi")
        var itemJSON = try #require(JSONSerialization.jsonObject(with: JSONEncoder().encode(item)) as? [String: Any])
        itemJSON.removeValue(forKey: "mentions")
        let decoded = try JSONDecoder().decode(Item.self, from: JSONSerialization.data(withJSONObject: itemJSON))
        #expect(decoded.mentions == nil)

        var design = Design(name: "Mug")
        design.parts = [PartRef(name: "Base")]
        var designJSON = try #require(JSONSerialization.jsonObject(with: JSONEncoder().encode(design)) as? [String: Any])
        #expect(designJSON["parts"] != nil, "the key is written when there are parts")
        designJSON.removeValue(forKey: "parts")
        let old = try JSONDecoder().decode(Design.self, from: JSONSerialization.data(withJSONObject: designJSON))
        #expect(old.parts == nil)
    }

    @Test func aSentMessageKeepsWhatItReferencedThroughASave() throws {
        var item = Item(kind: .user, text: "move @Lid")
        item.mentions = [Mention.Wire(Self.lid)]
        let back = try JSONDecoder().decode(Item.self, from: JSONEncoder().encode(item))
        #expect(back.mentions?.map(\.mention) == [Self.lid])
    }

    // MARK: The sentence carries each reference in place

    @Test func eachReferenceIsWrittenIntoTheSentenceAsKindAndName() {
        #expect(Self.lid.inlineToken == "[part Lid]")
        #expect(Self.base.inlineToken == "[part Base Plate]", "a name with a space needs no quotes: the kind leads")
        #expect(Self.spec.inlineToken == "[file notes/spec.md]")
        #expect(Self.folder.inlineToken == "[folder notes]")
        #expect(Mention(kind: .photo, name: "ref.png").inlineToken == "[photo ref.png]")
        #expect(Mention.marked(2).inlineToken == "[marked render 2]")
    }

    /// The Python side writes the same spelling and tells the lead about it;
    /// both are read here so one cannot change without the other failing.
    @Test func thePythonSideSpellsTheTokensTheSameWay() throws {
        let root = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
            .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        let python = try String(contentsOf: root.appendingPathComponent("mentions.py"), encoding: .utf8)
        #expect(python.contains(#"return f"[{kind} {name}]""#), "mentions.token is `[kind name]`")
        for kind in ["part", "file", "folder", "photo", "marked", "board"] {
            #expect(python.contains("\"\(kind)\""), "mentions.KINDS names \(kind)")
            #expect(Mention.Kind(rawValue: kind) != nil, "and the app has it")
        }
    }

    @Test func aSentMessageIsCutAtItsReferencesAndNowhereElse() {
        let shown = [Self.lid, Self.base]
        let text = "make [part Lid] thinner than [part Base Plate]. keep [part Nope] as typed"
        #expect(MentionText.segments(in: text, mentions: shown) == [
            .text("make "), .mention(Self.lid), .text(" thinner than "), .mention(Self.base),
            .text(". keep [part Nope] as typed"),
        ])
        #expect(MentionText.segments(in: "plain", mentions: []) == [.text("plain")])
        #expect(MentionText.segments(in: "", mentions: shown).isEmpty)
        let both = [Mention(kind: .file, name: "a"), Mention(kind: .file, name: "a.step")]
        #expect(MentionText.segments(in: "[file a.step]", mentions: both) == [.mention(both[1])],
                "the longer token wins")
    }

    @Test func plainWordsHaveEachReferenceAsItsName() {
        #expect(MentionText.plain("make [part Lid] fit [file notes/spec.md]", mentions: [Self.lid, Self.spec])
                == "make Lid fit spec")
        #expect(MentionText.plain("no references", mentions: []) == "no references")
    }

    @Test func theEditorsOffsetsAndTheQueryCodesOffsetsAgreeEvenForEmoji() {
        let text = "a 👍 @li"
        // UTF-16: the emoji is two units, so the caret is at 8 and Character 7.
        #expect(text.utf16.count == 8 && text.count == 7)
        #expect(MentionText.characterOffset(utf16: 8, in: text) == 7)
        #expect(MentionText.utf16Range(characters: 4, 7, in: text) == NSRange(location: 5, length: 3))
        #expect(MentionText.characterOffset(utf16: 99, in: text) == nil, "an offset from older text is refused")
        #expect(MentionText.utf16Range(characters: 3, 99, in: text) == nil)
    }

    @Test func aPillIsNotPartOfAQuery() {
        #expect(MentionText.activeQuery(in: "@a\u{FFFC}b", caret: 4) == nil)
        #expect(MentionText.activeQuery(in: "\u{FFFC} @b", caret: 4) == .init(start: 2, text: "b"))
    }

    @Test func thePhotoIsNamedWithoutItsTypeLikeAFile() {
        let photo = Mention(kind: .photo, name: "image-removebg-preview (2).png")
        #expect(photo.label(among: [photo]) == "image-removebg-preview (2)")
        #expect(photo.wire == ["kind": "photo", "name": "image-removebg-preview (2).png"])
        #expect(photo.symbol == "photo")
    }

    // MARK: The preview beside the list

    static func scratch() throws -> URL {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent("preview-\(UUID().uuidString)")
        try FileManager.default.createDirectory(at: root.appendingPathComponent("sub"), withIntermediateDirectories: true)
        return root
    }

    @Test func eachKindOfFileGetsItsOwnPreview() throws {
        let root = try Self.scratch()
        defer { try? FileManager.default.removeItem(at: root) }
        try Data((0..<30).map { "line \($0)" }.joined(separator: "\n").utf8).write(to: root.appendingPathComponent("notes.txt"))
        try Data("ISO-10303-21;".utf8).write(to: root.appendingPathComponent("bracket.step"))
        try Data([0, 1, 2, 3, 0, 5]).write(to: root.appendingPathComponent("blob.bin"))
        try Data("x".utf8).write(to: root.appendingPathComponent("sub/inner.md"))
        let rep = try #require(NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: 800, pixelsHigh: 400, bitsPerSample: 8,
                                                samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
                                                colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0))
        try #require(rep.representation(using: .png, properties: [:])).write(to: root.appendingPathComponent("ref.png"))

        func load(_ kind: Mention.Kind, _ name: String) -> MentionPreviewContent {
            MentionPreviewLoader.load(Mention(kind: kind, name: name), root: root)
        }
        guard case .text(let text) = load(.file, "notes.txt") else { Issue.record("text"); return }
        #expect(text.hasPrefix("line 0\nline 1") && !text.contains("line 20"), "only the start of the file")
        guard case .image(let image) = load(.file, "ref.png") else { Issue.record("image"); return }
        #expect(max(image.size.width, image.size.height) <= CGFloat(MentionPreviewLoader.thumbnailSide),
                "a picture is shrunk before it is drawn")
        #expect(image.size.width == 2 * image.size.height, "and keeps its shape")
        guard case .listing(let names) = load(.folder, "sub") else { Issue.record("folder"); return }
        #expect(names == ["inner.md"])
        guard case .info(let step) = load(.file, "bracket.step") else { Issue.record("step"); return }
        #expect(step.contains("STEP") && !step.contains("ISO-10303"), "a CAD file is described, not read")
        guard case .info(let binary) = load(.file, "blob.bin") else { Issue.record("binary"); return }
        #expect(binary.contains("Not readable as text"))
    }

    @Test func aPreviewNeverLeavesTheProjectFolder() throws {
        let root = try Self.scratch()
        defer { try? FileManager.default.removeItem(at: root) }
        let outside = root.deletingLastPathComponent().appendingPathComponent("outside-\(UUID().uuidString).txt")
        try Data("TOP SECRET".utf8).write(to: outside)
        defer { try? FileManager.default.removeItem(at: outside) }
        try FileManager.default.createSymbolicLink(at: root.appendingPathComponent("link.txt"), withDestinationURL: outside)
        for name in ["../" + outside.lastPathComponent, "link.txt", "gone.txt"] {
            guard case .info(let text) = MentionPreviewLoader.load(Mention(kind: .file, name: name), root: root) else {
                Issue.record("\(name) was previewed"); continue
            }
            #expect(!text.contains("SECRET"))
        }
        guard case .info = MentionPreviewLoader.load(Mention(kind: .file, name: "a.txt"), root: nil) else {
            Issue.record("no project, no files"); return
        }
    }

    @Test func aPartIsDrawnAloneFromTheMesh() throws {
        let mesh = try PartTests.fixture()
        let mug = try #require(MentionPreviewLoader.partImage(named: "Mug", meshPath: mesh, side: 120))
        #expect(mug.size.width == 120)
        #expect(MentionPreviewLoader.partImage(named: "Nothing", meshPath: mesh) == nil, "a name the mesh lacks draws nothing")
        #expect(MentionPreviewLoader.partImage(named: "Mug", meshPath: "/no/such/file") == nil)
    }

    @Test func thePhotoIsPreviewedFromTheFileAttachedNotFromTheProject() throws {
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent("photo-\(UUID().uuidString)")
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: folder) }
        let rep = try #require(NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: 40, pixelsHigh: 20, bitsPerSample: 8,
                                                samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
                                                colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0))
        let png = folder.appendingPathComponent("ref.png")
        try #require(rep.representation(using: .png, properties: [:])).write(to: png)
        let photo = Mention(kind: .photo, name: "ref.png")
        guard case .image = MentionPreviewLoader.load(photo, root: nil, photo: png.path) else {
            Issue.record("a photo is drawn from the attached file, with no project at all"); return
        }
        guard case .info(let gone) = MentionPreviewLoader.load(photo, root: nil, photo: folder.appendingPathComponent("no.png").path) else {
            Issue.record("a photo that has gone is a line, not a crash"); return
        }
        #expect(gone.contains("not attached"))
        guard case .info = MentionPreviewLoader.load(photo, root: nil, photo: nil) else {
            Issue.record("no photo attached, nothing to draw"); return
        }
    }

    @Test func aDrawingSentWithAMessageIsStillAPictureNotAChip() {
        #expect(UserBubble.isDrawing("/x/renders/canvas-1F2E.png"))
        #expect(UserBubble.photo(for: "/x/renders/canvas-1F2E.png") == nil, "a drawing is not a photo to name")
        #expect(!UserBubble.isDrawing("/Users/me/Pictures/ref.png"))
        #expect(UserBubble.photo(for: "/Users/me/Pictures/ref.png") == Mention(kind: .photo, name: "ref.png"))
        #expect(UserBubble.photo(for: nil) == nil)
    }

    // MARK: How wide the list is

    @Test func theListIsAsWideAsItsLongestRow() {
        let short = [Self.lid]
        let longer = [Self.lid, Self.base]
        let pad = 2 * (MentionList.rowPadding + MentionList.inset)
        // The longest row, with the same space either side of it.
        let fitted = MentionList.rowWidth(Self.base, among: longer) + pad
        #expect(MentionList.width(for: longer) == max(fitted, MentionList.minWidth))
        #expect(MentionList.width(for: longer) >= MentionList.width(for: short), "a longer row widens it")
        #expect(MentionList.width(for: short) == MentionList.minWidth, "a short list keeps a usable width")
        #expect(!MentionList.isCut(Self.base, among: longer, width: MentionList.width(for: longer)))
    }

    @Test func aLongRowIsCutAndSaysItsWholeSelf() {
        let long = Mention(kind: .file, name: "drawings/customer/a very long file name for the enclosure lid revision c.step")
        let rows = [Self.lid, long]
        let width = MentionList.width(for: rows)
        #expect(width == MentionList.maxWidth, "the card stops growing")
        #expect(MentionList.isCut(long, among: rows, width: width))
        #expect(!MentionList.isCut(Self.lid, among: rows, width: width), "only the long row says itself")
        #expect(!MentionList.showsDetail(long, among: rows, width: width),
                "its folder is left out, not shown as a letter or two")
        #expect(MentionList.showsDetail(Self.base, among: [Self.base], width: MentionList.width(for: [Self.base])))
        #expect(long.fullText == long.name, "a file says its whole path")
        #expect(Self.base.fullText == "Base Plate · Bracket", "a part says its component")
    }

    // MARK: Where the list floats

    /// The message box with the `@` list over its top edge, as the composer
    /// lays it, drawn to a bitmap. The box is the bottom 100 pt of the window.
    private func drawn(_ matches: [Mention], hovered: Int?) throws -> NSBitmapImageRep {
        let width = MentionList.width(for: matches)
        let view = VStack(spacing: 0) {
            Spacer(minLength: 0)
            Rectangle().fill(Color.white).frame(height: 100)
                .overlay(alignment: .topLeading) {
                    MentionPopover(matches: matches, highlighted: 0, hovered: hovered, width: width,
                                   showsPreview: true, context: MentionContext(), hover: { _ in }, choose: { _ in })
                }
        }
        .frame(width: 700, height: 500)
        .background(Color.black)
        .environment(\.colorScheme, .light)
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 700, height: 500),
                              styleMask: [.borderless], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.contentViewController = NSHostingController(rootView: view)
        window.setContentSize(NSSize(width: 700, height: 500))
        RunLoop.current.run(until: Date().addingTimeInterval(0.3))
        let content = try #require(window.contentView)
        let rep = try #require(content.bitmapImageRepForCachingDisplay(in: content.bounds))
        content.cacheDisplay(in: content.bounds, to: rep)
        return rep
    }

    /// The pixels of a band of rows, `top..<bottom` in points from the top,
    /// across the first `width` points.
    private func band(_ rep: NSBitmapImageRep, _ top: CGFloat, _ bottom: CGFloat, width: CGFloat) -> [String] {
        let scale = CGFloat(rep.pixelsHigh) / 500
        var out: [String] = []
        for y in stride(from: Int(top * scale), to: Int(bottom * scale), by: 2) {
            for x in stride(from: 0, to: Int(width * scale), by: 3) {
                out.append(rep.colorAt(x: x, y: y)?.description ?? "")
            }
        }
        return out
    }

    @Test func theListFloatsAboveTheBoxAndNeverOverIt() throws {
        let matches = [Self.base, Self.lid, Self.spec]
        let closed = try drawn([], hovered: nil)
        let open = try drawn(matches, hovered: nil)
        // The box (from 400 pt down) is untouched below where the card's soft
        // shadow reaches (its radius and offset, 24 pt).
        #expect(band(open, 426, 500, width: 700) == band(closed, 426, 500, width: 700),
                "the list is drawn over the message box")
        // And the list is there, above it.
        #expect(band(open, 300, 390, width: 300) != band(closed, 300, 390, width: 300),
                "the list is not drawn above the box")
    }

    @Test func thePreviewDoesNotMoveTheList() throws {
        let matches = [Self.base, Self.lid, Self.spec]
        let width = MentionList.width(for: matches)
        let plain = try drawn(matches, hovered: nil)
        let previewing = try drawn(matches, hovered: 0)
        // The preview is taller than three rows; the list must stay where it
        // was rather than be pushed down from under the pointer.
        // The preview's shadow falls on the list's right edge; compare the rest.
        #expect(band(previewing, 0, 400, width: width - 30) == band(plain, 0, 400, width: width - 30),
                "the list moved when the preview appeared")
        #expect(band(previewing, 150, 390, width: 700) != band(plain, 150, 390, width: 700),
                "the preview did not appear")
    }
}
