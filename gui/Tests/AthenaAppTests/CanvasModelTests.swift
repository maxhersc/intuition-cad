import AppKit
import Foundation
import SwiftUI
import Testing
@testable import AthenaApp

/// The canvas as the app uses it: when it opens, what it keeps, and which
/// picture a message carries (CANVAS.md). `AppModel(live: false)` has no
/// pipeline process and writes into a folder of its own.
@MainActor
struct CanvasModelTests {
    static func drawn(_ mode: CanvasMode = .sketch, title: String = "",
                      background: String? = nil) -> CanvasDocument {
        var document = CanvasDocument(mode: mode, title: title, width: 400, height: 300,
                                      backgroundImage: background)
        document.add(CanvasTests.line(10, 10, 300, 200))
        return document
    }

    static func modelWithDesign() -> (AppModel, Int) {
        let model = AppModel(live: false)
        let design = Design(name: "Bracket")
        model.designs = [design]
        model.selection = design.id
        return (model, 0)
    }

    // MARK: opening and closing

    @Test func openingTheEditorAddsAFreshSketchToWhatWasAlreadyDrawn() {
        let (model, i) = Self.modelWithDesign()
        model.designs[i].canvases = [Self.drawn(title: "Top")]
        model.openCanvas()
        let editing = try! #require(model.canvasEditing)
        #expect(editing.documents.count == 2, "the existing view and a new one")
        #expect(editing.documents[0].title == "Top")
        #expect(editing.documents[1].isBlank && editing.active == editing.documents[1].id)
        #expect(model.designs[i].canvases?.count == 1, "nothing is written until Done")
    }

    @Test func doneKeepsWhatWasDrawnAndDropsWhatWasNot() {
        let (model, i) = Self.modelWithDesign()
        model.openCanvas()
        var documents = try! #require(model.canvasEditing).documents
        documents.append(Self.drawn(title: "Side"))      // a second view, drawn on
        model.finishCanvasEditing(documents)             // the first stayed blank
        #expect(model.canvasEditing == nil)
        #expect(model.designs[i].canvases?.map(\.title) == ["Side"])
        model.openCanvas()
        model.finishCanvasEditing(try! #require(model.canvasEditing).documents)
        #expect(model.designs[i].canvases?.map(\.title) == ["Side"],
                "opening it and pressing Done with nothing drawn adds nothing")
    }

    @Test func aSketchMadeBeforeTheDesignExistsGoesIntoIt() {
        let model = AppModel(live: false)
        #expect(model.selection == nil)
        model.openCanvas()
        model.finishCanvasEditing([Self.drawn()])
        #expect(model.draftCanvases.count == 1 && model.currentCanvases.count == 1)
        model.send("a bracket like this", demo: true)
        #expect(model.draftCanvases.isEmpty)
        #expect(model.designs.first?.canvases?.count == 1, "it moved onto the new design")
    }

    @Test func removingADrawingTakesItOutOfTheDesign() {
        let (model, i) = Self.modelWithDesign()
        let first = Self.drawn(title: "Top"), second = Self.drawn(title: "Side")
        model.designs[i].canvases = [first, second]
        model.removeCanvas(first.id)
        #expect(model.designs[i].canvases?.map(\.title) == ["Side"])
        model.removeCanvas(second.id)
        #expect(model.designs[i].canvases == nil, "none left means none, not an empty list")
    }

    // MARK: one reference at a time

    @Test func aPhotoAndADrawingAreNeverBothAttached() {
        let (model, i) = Self.modelWithDesign()
        model.setAttachment("/tmp/photo.png")
        model.openCanvas()
        #expect(model.canvasEditing == nil)
        #expect(model.composerNotice?.contains("Remove the reference photo") == true)

        model.setAttachment(nil)
        model.composerNotice = nil
        model.designs[i].canvases = [Self.drawn()]
        model.setAttachment("/tmp/photo.png")
        #expect(model.currentAttachment == nil, "the photo was refused, the drawing kept")
        #expect(model.composerNotice?.contains("Remove the drawing") == true)
        #expect(model.designs[i].canvases?.count == 1)
    }

    // MARK: mark up

    @Test func markUpPutsTheRenderUnderANewPageOfTheSameShape() throws {
        let (model, i) = Self.modelWithDesign()
        let render = try CanvasTests.greyRender(width: 400, height: 200)
        model.markUp(renderAt: render)
        let editing = try #require(model.canvasEditing)
        let page = try #require(editing.documents.last)
        #expect(page.mode == .annotate && page.backgroundImage == render)
        #expect(page.width == 800 && page.height == 400, "the render's 2:1, not the page's 4:3")
        #expect(editing.active == page.id)
        model.finishCanvasEditing(editing.documents)
        #expect(model.designs[i].canvases == nil, "a page with no marks is not kept")
    }

    @Test func markUpRefusesWhenThereIsNothingToMarkUpOrAPhotoIsAttached() throws {
        let model = AppModel(live: false)
        model.markUp(renderAt: "/no/render.png")
        #expect(model.canvasEditing == nil, "no design is open")
        let (open, _) = Self.modelWithDesign()
        open.markUp(renderAt: "/no/such/render.png")
        #expect(open.canvasEditing == nil && open.composerNotice != nil)
        open.composerNotice = nil
        open.setAttachment("/tmp/photo.png")
        open.markUp(renderAt: try CanvasTests.greyRender())
        #expect(open.canvasEditing == nil && open.composerNotice != nil)
    }

    // MARK: what a message carries

    @Test func aSketchIsSentAsASketchAndStaysForTheNextMessage() throws {
        let (model, i) = Self.modelWithDesign()
        model.designs[i].canvases = [Self.drawn(title: "Top")]
        let sent = try #require(model.reference(forDesignAt: i))
        #expect(sent.kind == "sketch")
        #expect(FileManager.default.fileExists(atPath: sent.path))
        #expect(sent.path.hasPrefix(model.rendersFolder.path), "a file of the app's own")
        #expect(NSImage(contentsOfFile: sent.path) != nil)
        #expect(model.designs[i].canvases?.count == 1, "a sketch is still what the user wants")
        let again = try #require(model.reference(forDesignAt: i))
        #expect(again.path != sent.path, "each message keeps the picture that was sent with it")
    }

    @Test func anAnnotationIsSpentBySendingItAndTakesOnlyItselfWithIt() throws {
        let (model, i) = Self.modelWithDesign()
        let render = try CanvasTests.greyRender()
        let marked = Self.drawn(.annotate, background: render)
        let sketch = Self.drawn(title: "Top")
        model.designs[i].canvases = [sketch, marked]
        let sent = try #require(model.reference(forDesignAt: i))
        #expect(sent.kind == "annotation", "the stricter wording wins on a mixed sheet")
        #expect(model.designs[i].canvases?.map(\.id) == [sketch.id],
                "the marks said where ONE change goes, and it has been made")
        let next = try #require(model.reference(forDesignAt: i))
        #expect(next.kind == "sketch")
    }

    @Test func aDrawingBeatsAPhotoAndABlankDrawingIsNeither() throws {
        let (model, i) = Self.modelWithDesign()
        #expect(model.reference(forDesignAt: i) == nil)
        model.designs[i].attachment = "/tmp/photo.png"
        #expect(model.reference(forDesignAt: i) == ReferenceImage(path: "/tmp/photo.png", kind: "photo"))
        model.designs[i].canvases = [CanvasDocument()]
        #expect(model.reference(forDesignAt: i)?.kind == "photo",
                "a blank canvas says nothing, so the photo still goes")
        model.designs[i].canvases = [Self.drawn()]
        #expect(model.reference(forDesignAt: i)?.kind == "sketch")
    }

    // MARK: saving

    @Test func aDesignKeepsItsDrawingAcrossASaveAndAnOldOneStillOpens() throws {
        var design = Design(name: "Bracket")
        design.canvases = [Self.drawn(title: "Top")]
        let back = try JSONDecoder().decode(Design.self, from: JSONEncoder().encode(design))
        #expect(back.canvases?.first?.title == "Top")
        #expect(back.canvases?.first?.elements == design.canvases?.first?.elements)

        // A design saved before the canvas has no such key.
        var json = try #require(JSONSerialization.jsonObject(
            with: JSONEncoder().encode(Design(name: "Old"))) as? [String: Any])
        json.removeValue(forKey: "canvases")
        let old = try JSONDecoder().decode(Design.self,
                                           from: JSONSerialization.data(withJSONObject: json))
        #expect(old.canvases == nil && old.name == "Old")
    }

    // MARK: the real view

    @Test func theSurfaceOnScreenIsTheRightWayUpToo() throws {
        // The PNG path is tested pixel by pixel; this is the SwiftUI Canvas,
        // which hands drawing a CGContext of its own. A mark near the TOP of the
        // page must be near the top of what the view renders.
        var document = CanvasDocument(width: 400, height: 400)
        document.add(CanvasTests.line(100, 40, 300, 40))
        var drawing = document
        let view = CanvasSurface(document: Binding(get: { drawing }, set: { drawing = $0 }),
                                 tool: .pen, pending: .constant(nil))
            .frame(width: 400, height: 400)
        let renderer = ImageRenderer(content: view)
        renderer.scale = 1
        let image = try #require(renderer.cgImage)
        let rep = NSBitmapImageRep(cgImage: image)
        func isDark(_ x: Int, _ y: Int) -> Bool {
            let c = rep.colorAt(x: x, y: y)?.usingColorSpace(.sRGB) ?? .clear
            return c.alphaComponent > 0.5 && c.redComponent < 0.4 && c.greenComponent < 0.4
        }
        #expect(isDark(200, 40), "the line, near the top")
        #expect(!isDark(200, 360), "and not mirrored to the bottom")
    }
}

/// What the canvas says when the models cannot see it.
@MainActor
struct CanvasVisionTests {
    @Test func theLocalProviderHasNoVisionAndTheCloudHas() {
        let model = AppModel(live: false)
        #expect(model.hasVision, "nothing warns before the pipeline has answered")
        model.apply(["kind": "provider", "ok": true,
                     "provider": ["short": "local", "vision_model": NSNull()]])
        #expect(!model.hasVision)
        model.apply(["kind": "provider", "ok": true,
                     "provider": ["short": "cloud", "vision_model": "nvidia/some-vision-model"]])
        #expect(model.hasVision)
        model.apply(["kind": "provider", "ok": true, "provider": ["short": "cloud"]])
        #expect(model.hasVision, "an answer that does not mention vision changes nothing")
    }

    @Test func aMessageWithADrawingSaysItWillNotBeReadWhenNothingCanReadIt() {
        let (model, i) = CanvasModelTests.modelWithDesign()
        model.designs[i].canvases = [CanvasModelTests.drawn()]
        model.apply(["kind": "provider", "ok": true,
                     "provider": ["short": "local", "vision_model": NSNull()]])
        model.send("make it like this", demo: true)
        let notices = model.designs[i].items.filter { $0.kind == .notice }.map(\.text)
        #expect(notices == [AppModel.noVisionNotice])
        let kinds = model.designs[i].items.map(\.kind)
        #expect(kinds.firstIndex(of: .user)! < kinds.firstIndex(of: .notice)!,
                "under the message it is about")
    }

    @Test func nothingIsSaidWhenThereIsNothingToRead() {
        let (model, i) = CanvasModelTests.modelWithDesign()
        model.apply(["kind": "provider", "ok": true,
                     "provider": ["short": "local", "vision_model": NSNull()]])
        model.send("a plain bracket", demo: true)
        #expect(!model.designs[i].items.contains { $0.kind == .notice })

        let (cloud, j) = CanvasModelTests.modelWithDesign()
        cloud.designs[j].canvases = [CanvasModelTests.drawn()]
        cloud.send("like this", demo: true)
        #expect(!cloud.designs[j].items.contains { $0.kind == .notice }, "the cloud models can see it")
    }
}
