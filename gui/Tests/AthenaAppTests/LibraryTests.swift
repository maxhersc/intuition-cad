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
}
