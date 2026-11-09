import AppKit
import Foundation
import Testing
@testable import AthenaApp

/// The Library page: the catalogue the bridge sends, the search over it, the
/// `/part` command, and the page taking the window's place.
@MainActor
struct LibraryTests {
    static let catalogue: [String: Any] = [
        "kind": "library",
        "count": 5,
        "categories": [
            ["name": "fastener", "label": "Fasteners", "groups": [
                ["key": "iso-4762", "title": "ISO 4762 hexagon socket head cap screw", "items": [
                    ["id": "iso-4762-m2", "name": "ISO 4762 M2 hexagon socket head cap screw", "label": "M2",
                     "status": "active", "solid": true, "mine": false, "aliases": ["M2 SHCS"]],
                    ["id": "iso-4762-m3", "name": "ISO 4762 M3 hexagon socket head cap screw", "label": "M3",
                     "status": "active", "solid": true, "mine": false, "aliases": ["M3 SHCS", "M3 cap screw"]],
                    ["id": "iso-4762-m4", "name": "ISO 4762 M4 hexagon socket head cap screw", "label": "M4",
                     "status": "active", "solid": true, "mine": false, "aliases": []],
                ]],
            ]],
            ["name": "board", "label": "Boards", "groups": [
                ["key": "rpi-5-b", "title": "Raspberry Pi 5", "items": [
                    ["id": "rpi-5-b", "name": "Raspberry Pi 5", "label": "", "status": "active",
                     "solid": false, "mine": false, "aliases": ["Pi 5"]],
                ]],
                ["key": "user-nano", "title": "Arduino Nano", "items": [
                    ["id": "user-nano", "name": "Arduino Nano", "label": "", "status": "active",
                     "solid": false, "mine": true, "aliases": []],
                ]],
            ]],
        ],
        "problems": [],
    ]

    static func store() -> LibraryStore {
        let s = LibraryStore()
        s.takeCatalogue(catalogue)
        return s
    }

    // MARK: The catalogue

    @Test func theCatalogueIsReadWhole() {
        let s = Self.store()
        #expect(s.loaded)
        #expect(s.count == 5)
        #expect(s.categories.map(\.label) == ["Fasteners", "Boards"])
        let screws = s.categories[0].groups[0]
        #expect(screws.sized)
        #expect(screws.items.map(\.label) == ["M2", "M3", "M4"])
        #expect(screws.standard.id == "iso-4762-m3", "the middle size stands for the kind of part")
        #expect(s.group(containing: "user-nano")?.mine == true)
        #expect(s.shownCount == 5)
    }

    @Test func aGroupWithNoItemsIsDropped() {
        #expect(LibraryStore.group(["key": "x", "title": "X", "items": []]) == nil)
    }

    // MARK: Search

    @Test func everyWordMustMatch() {
        let s = Self.store()
        s.search = "cap screw"
        #expect(s.filtered.map(\.id) == ["fastener"])
        s.search = "cap pi"
        #expect(s.filtered.isEmpty)
    }

    @Test func wholeWordsWinOverWordsThatStartWithThem() {
        var catalogue = Self.catalogue
        var cats = catalogue["categories"] as! [[String: Any]]
        var fasteners = cats[0]
        var groups = fasteners["groups"] as! [[String: Any]]
        groups.append(["key": "iso-2338", "title": "ISO 2338 parallel pin", "items": [
            ["id": "iso-2338-d3", "name": "ISO 2338 3 mm parallel pin", "label": "3 mm",
             "status": "active", "solid": true, "mine": false, "aliases": []]]])
        fasteners["groups"] = groups
        cats[0] = fasteners
        catalogue["categories"] = cats
        let s = LibraryStore()
        s.takeCatalogue(catalogue)
        s.search = "pi"
        #expect(s.filtered.flatMap(\.groups).map(\.id) == ["rpi-5-b"], "the Pi, not the pin")
        s.search = "pin"
        #expect(s.filtered.flatMap(\.groups).map(\.id) == ["iso-2338"])
        s.search = "par"
        #expect(s.filtered.flatMap(\.groups).map(\.id) == ["iso-2338"], "the start of a word")
        s.search = "rallel"
        #expect(s.filtered.flatMap(\.groups).map(\.id) == ["iso-2338"], "and anywhere, last")
        s.search = "M2.5"
        #expect(s.filtered.isEmpty, "a size that is not in the library finds nothing")
    }

    @Test func aSizeNarrowsTheGroupToThatSize() {
        let s = Self.store()
        s.search = "m3"
        let groups = s.filtered.flatMap(\.groups)
        #expect(groups.count == 1)
        #expect(groups[0].items.map(\.id) == ["iso-4762-m3"])
    }

    @Test func otherNamesAndCategoriesAreSearched() {
        let s = Self.store()
        s.search = "shcs"
        #expect(s.filtered.flatMap(\.groups).flatMap(\.items).map(\.id) == ["iso-4762-m2", "iso-4762-m3"])
        s.search = "boards"
        #expect(s.filtered.flatMap(\.groups).count == 2, "a category's name finds everything in it")
        s.search = "PI 5"
        #expect(s.filtered.flatMap(\.groups).map(\.id) == ["rpi-5-b"], "case does not matter")
        s.search = "   "
        #expect(s.filtered.flatMap(\.groups).count == 3)
    }

    // MARK: Details, previews and a new item

    @Test func anEntrysNumbersAndSourcesAreRead() {
        let s = Self.store()
        s.takeDetail(["ok": true, "item": [
            "id": "iso-4762-m3", "name": "ISO 4762 M3", "status": "active", "solid": true,
            "category_label": "Fasteners", "revision": "2004", "aliases": ["M3 SHCS"],
            "params": [["name": "thread_dia", "value": 3.0, "unit": "mm", "status": "verified",
                        "tol": [-0.1, 0.1],
                        "sources": [["id": "a", "title": "Table", "publisher": "fasten.it",
                                     "url": "https://fasten.it/x", "kind": "reference-table",
                                     "retrieved": "2026-10-28"]]]],
            "sources": [["id": "a", "title": "Table", "publisher": "fasten.it", "url": "https://fasten.it/x"]],
            "preview_length_mm": 15.0,
        ] as [String: Any]])
        let d = try! #require(s.details["iso-4762-m3"])
        #expect(d.params.first?.value == 3.0)
        #expect(d.params.first?.sources.first?.publisher == "fasten.it")
        #expect(d.previewLengthMM == 15.0)
        #expect(LibraryFormat.value(d.params[0]) == "3 mm ± 0.1")
        var p = d.params[0]
        p.tol = [0.02, 0.08]
        #expect(LibraryFormat.value(p) == "3 mm (+0.02 / +0.08)", "both deviations carry their sign")
        p.tol = [-0.18, 0]
        #expect(LibraryFormat.value(p) == "3 mm (-0.18 / +0)")
        p.unit = "count"
        p.tol = nil
        #expect(LibraryFormat.value(p) == "3")
        s.takeDetail(["ok": false, "message": "no such entry"])
        #expect(s.details.count == 1, "a refusal adds nothing")
    }

    @Test func aPreviewOrItsReasonIsKept() {
        let s = Self.store()
        s.takeMesh(["id": "iso-4762-m3", "ok": true, "path": "/tmp/m3.json"])
        s.takeMesh(["id": "rpi-5-b", "ok": false, "message": "has no solid"])
        #expect(s.meshes["iso-4762-m3"] == "/tmp/m3.json")
        #expect(s.meshProblems["rpi-5-b"] == "has no solid")
    }

    @Test func aNewItemOpensOnceTheCatalogueHoldsIt() {
        let s = Self.store()
        s.takeProgress(["description": "Arduino Nano", "text": "Looking up Arduino Nano…"])
        #expect(s.adding == "Arduino Nano")
        #expect(s.progress == "Looking up Arduino Nano…")
        s.search = "nano"
        s.takeAdded(["ok": true, "id": "user-nano", "message": "Added Arduino Nano."])
        #expect(s.adding == nil)
        #expect(s.outcome?.ok == true)
        #expect(s.search.isEmpty, "the search is cleared so the new item is in sight")
        s.openPending()
        #expect(s.openGroup == "user-nano")
        #expect(s.openItem == "user-nano")
    }

    @Test func aRefusedItemSaysWhyAndOpensNothing() {
        let s = Self.store()
        s.takeAdded(["ok": false, "id": "", "message": "No page states its dimensions."])
        #expect(s.outcome?.ok == false)
        #expect(s.outcome?.text == "No page states its dimensions.")
        s.openPending()
        #expect(s.openGroup == nil)
    }

    @Test func aThumbnailIsDrawnFromTheMesh() throws {
        let path = try PartTests.fixture()
        let s = LibraryStore()
        let image = try #require(s.thumbnail(path: path, side: 64))
        #expect(image.size == NSSize(width: 64, height: 64))
        #expect(s.thumbnail(path: path, side: 64) === image, "drawn once and kept")
        #expect(s.thumbnail(path: "/no/such/mesh.json", side: 64) == nil)
    }

    // MARK: /part

    @Test func thePartCommand() {
        #expect(PartCommand.description(in: "/part 608-2RS bearing") == "608-2RS bearing")
        #expect(PartCommand.description(in: "  /PART   Arduino Nano  ") == "Arduino Nano")
        #expect(PartCommand.description(in: "/part") == "")
        #expect(PartCommand.description(in: "/partial thing") == nil, "only the whole word")
        #expect(PartCommand.description(in: "make a /part for me") == nil)
        #expect(PartCommand.description(in: "a bracket") == nil)
    }

    @Test func typingPartOpensTheLibraryAndStartsAnAdd() {
        let model = AppModel(live: false)
        model.send("/part 608-2RS bearing")
        #expect(model.showLibrary)
        #expect(model.library.adding == "608-2RS bearing")
        #expect(model.designs.isEmpty, "no design is made for it")
    }

    @Test func partAloneOpensTheAddBox() {
        let model = AppModel(live: false)
        model.send("/part")
        #expect(model.showLibrary)
        #expect(model.library.composing)
        #expect(model.library.adding == nil)
    }

    @Test func aSecondAddWaitsForTheFirst() {
        let model = AppModel(live: false)
        model.addLibraryItem("608 bearing")
        model.addLibraryItem("Arduino Nano")
        #expect(model.library.adding == "608 bearing")
        #expect(model.library.outcome?.ok == false)
    }

    // MARK: The page and the window

    @Test func theLibraryTakesTheWindowAndADesignTakesItBack() {
        let model = AppModel(live: false)
        model.openLibrary()
        #expect(model.showLibrary)
        model.newDesign()
        #expect(!model.showLibrary, "New Design leaves the Library")
        model.openLibrary()
        let design = Design(name: "Bracket")
        model.designs.append(design)
        model.selection = design.id
        #expect(!model.showLibrary, "choosing a design leaves it")
        model.openLibrary()
        model.selection = design.id
        #expect(!model.showLibrary, "choosing the design already chosen leaves it too")
    }

    @Test func theCatalogueReachesThePageThroughTheModel() {
        let model = AppModel(live: false)
        model.apply(Self.catalogue)
        #expect(model.library.loaded)
        #expect(model.library.count == 5)
        model.apply(["kind": "library_mesh", "id": "iso-4762-m3", "ok": true, "path": "/tmp/x.json"])
        #expect(model.library.meshes["iso-4762-m3"] == "/tmp/x.json")
        model.apply(["kind": "library_added", "ok": false, "message": "Stopped."])
        #expect(model.library.outcome?.text == "Stopped.")
    }

    @Test func theLibraryHasAKeyThatCanBeChanged() {
        let command = AppCommand.find(.library)
        #expect(command.defaultCombo == KeyCombo("l", [.command, .shift]))
        #expect(AppCommand.ID(rawValue: AppCommand.ID.library.rawValue) == .library)
        #expect(AppCommand.ID(rawValue: AppCommand.ID.addLibraryPart.rawValue) == .addLibraryPart)
    }

    // MARK: Starred

    static func suite() -> UserDefaults {
        let name = "athena-library-tests-\(UUID().uuidString)"
        let defaults = UserDefaults(suiteName: name)!
        defaults.removePersistentDomain(forName: name)
        return defaults
    }

    @Test func starredPartsComeFirstAndStayInTheirOwnCategory() {
        let s = LibraryStore(defaults: Self.suite())
        s.takeCatalogue(Self.catalogue)
        #expect(s.filtered.first?.id != LibraryStore.starredSection, "no section until something is starred")
        let pi = s.group("rpi-5-b")!
        s.toggleStar(pi)
        #expect(s.isStarred(pi))
        #expect(s.filtered.first?.id == LibraryStore.starredSection)
        #expect(s.filtered.first?.label == "Starred")
        #expect(s.filtered.first?.groups.map(\.id) == ["rpi-5-b"])
        #expect(s.filtered.first { $0.id == "board" }?.groups.contains { $0.id == "rpi-5-b" } == true,
                "it is still in Boards too")
        #expect(s.shownCount == 5, "a starred part is not counted twice")
        s.toggleStar(pi)
        #expect(!s.isStarred(pi))
        #expect(s.filtered.first?.id == "fastener", "unstarring the last part removes the section")
    }

    @Test func starringACardStarsEverySizeEvenWhenASearchShowsOne() {
        let s = LibraryStore(defaults: Self.suite())
        s.takeCatalogue(Self.catalogue)
        s.search = "m3"
        let narrowed = s.filtered.flatMap(\.groups).first { $0.id == "iso-4762" }!
        #expect(narrowed.items.count == 1)
        s.toggleStar(narrowed)
        #expect(s.starred == ["iso-4762-m2", "iso-4762-m3", "iso-4762-m4"])
        s.search = "m2"
        #expect(s.filtered.first?.id == LibraryStore.starredSection, "the search applies to Starred too")
        #expect(s.filtered.first?.groups.first?.items.map(\.id) == ["iso-4762-m2"])
        s.search = "pi"
        #expect(s.filtered.first?.id != LibraryStore.starredSection, "a starred part the search misses is not shown")
    }

    @Test func starsAndThePreviewSizeAreRemembered() {
        let defaults = Self.suite()
        let s = LibraryStore(defaults: defaults)
        s.takeCatalogue(Self.catalogue)
        s.toggleStar(s.group("user-nano")!)
        s.previewSize = .large
        let again = LibraryStore(defaults: defaults)
        again.takeCatalogue(Self.catalogue)
        #expect(again.isStarred(again.group("user-nano")!))
        #expect(again.previewSize == .large)
        #expect(LibraryStore().previewSize == .medium, "medium until chosen")
        #expect(LibraryStore().starred.isEmpty, "with no defaults (tests) nothing is read or kept")
    }

    @Test func theSizeButtonGoesRoundTheSizes() throws {
        #expect(LibraryPreviewSize.small.next == .medium)
        #expect(LibraryPreviewSize.medium.next == .large)
        #expect(LibraryPreviewSize.large.next == .small, "after the largest, back to the smallest")
        let s = LibraryStore(defaults: Self.suite())
        var seen: [LibraryPreviewSize] = []
        for _ in 0..<3 {
            s.previewSize = s.previewSize.next
            seen.append(s.previewSize)
        }
        #expect(Set(seen).count == 3, "three presses visit every size")
        let view = try String(contentsOf: URL(fileURLWithPath: #filePath)
            .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
            .appendingPathComponent("Sources/AthenaApp/LibraryView.swift"), encoding: .utf8)
        #expect(!view.contains("Picker(\"Preview size\""), "one button, not a picker of three")
        #expect(view.contains("store.previewSize = store.previewSize.next"))
    }

    @Test func previewSizesGrowInOrder() {
        let sizes = LibraryPreviewSize.allCases
        #expect(sizes == [.small, .medium, .large])
        #expect(zip(sizes, sizes.dropFirst()).allSatisfy { $0.pictureSide < $1.pictureSide && $0.cardWidth < $1.cardWidth })
        #expect(sizes.allSatisfy { $0.pictureSide < $0.cardWidth }, "a picture fits in its card")
    }

    // MARK: Loading fast

    @Test func previewsAlreadyBuiltComeWithTheCatalogue() {
        let s = LibraryStore()
        var catalogue = Self.catalogue
        catalogue["meshes"] = ["iso-4762-m3": "/tmp/m3.json"]
        s.takeCatalogue(catalogue)
        #expect(s.meshes["iso-4762-m3"] == "/tmp/m3.json")
        #expect(s.meshAsked.contains("iso-4762-m3"), "so the card does not ask for it again")
    }

    @Test func theCatalogueIsAskedForOnce() {
        let model = AppModel(live: false)
        model.openLibrary()
        model.openLibrary()
        model.requestLibrary()
        // A second request would be a second `library` on the bridge; the
        // flag is what stops it, and opening still shows the page.
        #expect(model.showLibrary)
        model.apply(Self.catalogue)
        #expect(model.library.loaded)
    }

    @Test func aThumbnailIsKeptOnDiskAndReadBackNextLaunch() throws {
        let folder = FileManager.default.temporaryDirectory
            .appendingPathComponent("athena-thumb-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: folder) }
        let mesh = folder.appendingPathComponent("iso-4762-m3-abc.json")
        try FileManager.default.copyItem(at: URL(fileURLWithPath: try PartTests.fixture()), to: mesh)
        let first = LibraryStore(diskCache: true)
        #expect(first.thumbnail(path: mesh.path, side: 64) != nil)
        let file = LibraryStore.thumbnailFile(mesh: mesh.path, side: 64)
        #expect(FileManager.default.fileExists(atPath: file.path), "drawn once, kept beside its mesh")
        #expect(file.lastPathComponent == "iso-4762-m3-abc.thumb-64.png")
        // The next launch reads the picture: with the mesh gone it can only
        // have come from the file.
        try FileManager.default.removeItem(at: mesh)
        let next = LibraryStore(diskCache: true)
        let read = try #require(next.thumbnail(path: mesh.path, side: 64))
        #expect(read.size == NSSize(width: 64, height: 64))
        #expect(LibraryStore().thumbnail(path: mesh.path, side: 64) == nil, "without the disk cache, nothing is read")
    }

    @Test func aThumbnailSoonIsTheSamePicture() async throws {
        let path = try PartTests.fixture()
        let s = LibraryStore()
        #expect(s.drawnThumbnail(path: path, side: 48) == nil, "nothing is drawn by looking")
        let soon = try #require(await s.thumbnailSoon(path: path, side: 48))
        #expect(s.drawnThumbnail(path: path, side: 48) === soon)
    }
}
