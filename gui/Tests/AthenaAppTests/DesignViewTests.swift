import AppKit
import Foundation
import SceneKit
import SwiftUI
import Testing
@testable import AthenaApp

/// The design view: one persistent part per window, in one of four places
/// (`DesignPlacement`), with the chat saying "Part updated" where it used to
/// carry a picture of the part at every build.
@MainActor
struct DesignPlacementTests {
    static func suite() -> UserDefaults {
        let name = "athena-placement-tests-\(UUID().uuidString)"
        let defaults = UserDefaults(suiteName: name)!
        defaults.removePersistentDomain(forName: name)
        return defaults
    }

    // MARK: The state machine

    @Test func itStartsBesideTheChat() {
        #expect(PlacementState().placement == .side)
        #expect(DesignPlacementStore(defaults: Self.suite()).placement == .side)
    }

    @Test func hidingAndShowingBesideTheChat() {
        var s = PlacementState()
        s.choose(.hidden)
        #expect(s.placement == .hidden)
        s.choose(.side)
        #expect(s.placement == .side)
        s.choose(.side)
        #expect(s.placement == .hidden, "the same command again hides it")
        s.choose(.hidden)
        #expect(s.placement == .side, "and Hide again shows it")
    }

    @Test func fullAndBackWithEscGoesToWhereItWas() {
        var s = PlacementState()
        s.choose(.full)
        #expect(s.placement == .full)
        let left1 = s.escape()
        #expect(left1)
        #expect(s.placement == .side)

        s.choose(.hidden)
        s.choose(.full)
        let left2 = s.escape()
        #expect(left2)
        #expect(s.placement == .hidden, "full entered from hidden goes back to hidden")

        s.choose(.full)
        s.choose(.full)
        #expect(s.placement == .hidden, "the same command leaves full too")

        var still = PlacementState()
        let left3 = still.escape()
        #expect(!left3, "Esc does nothing beside the chat")
        #expect(still.placement == .side)
    }

    @Test func itsOwnWindowAndBack() {
        var s = PlacementState()
        s.choose(.window)
        #expect(s.placement == .window)
        #expect(!s.placement.inMainWindow, "out of the main window while it has its own")
        s.windowClosed()
        #expect(s.placement == .side, "closing the window puts it beside the chat")

        s.choose(.hidden)
        s.choose(.window)
        s.choose(.window)
        #expect(s.placement == .hidden, "the same command takes it back to where it was")

        s.choose(.window)
        s.returnToMainWindow()
        #expect(s.placement == .side, "Back to Main Window shows it, beside the chat")

        // From full to its own window: Esc does nothing there, and closing
        // the window still brings it back beside the chat.
        s.choose(.full)
        s.choose(.window)
        let left4 = s.escape()
        #expect(!left4)
        s.windowClosed()
        #expect(s.placement == .side)
    }

    @Test func aWindowThatAppearsOnItsOwnTakesThePart() {
        var s = PlacementState()
        s.choose(.hidden)
        s.windowOpened()
        #expect(s.placement == .window && s.previous == .hidden)
        var closed = PlacementState()
        closed.windowClosed()
        #expect(closed.placement == .side, "a close when it was not in the window changes nothing")
        closed.choose(.full)
        closed.windowClosed()
        #expect(closed.placement == .full)
    }

    /// The toolbar's one button: show beside the chat, or put the part away.
    @Test func theToolbarToggleShowsAndHides() {
        var s = PlacementState()
        s.toggle()
        #expect(s.placement == .hidden)
        s.toggle()
        #expect(s.placement == .side)
        s.choose(.full)
        s.toggle()
        #expect(s.placement == .hidden, "from full it puts the part away and the chat comes back")
        s.choose(.window)
        s.toggle()
        #expect(s.placement == .window, "its own window stays open; the button brings it forward")
    }

    @Test func revealBringsAHiddenPartIntoSight() {
        var s = PlacementState()
        s.choose(.hidden)
        s.reveal()
        #expect(s.placement == .side)
        s.choose(.window)
        s.reveal()
        #expect(s.placement == .window, "already in sight in its own window")
    }

    /// There is only ever one: whatever is done, in whatever order, the part is
    /// in exactly one place, and the way back is never full or the own window.
    @Test func onlyOneInstanceWhateverTheOrder() {
        var generator = SystemRandomNumberGenerator()
        var s = PlacementState()
        for _ in 0..<5000 {
            switch Int.random(in: 0..<8, using: &generator) {
            case 0..<4: s.choose(DesignPlacement.allCases[Int.random(in: 0..<4, using: &generator)])
            case 4: _ = s.escape()
            case 5: s.windowClosed()
            case 6: s.windowOpened()
            default: s.reveal()
            }
            let places = [s.placement == .side || s.placement == .full, s.placement == .window]
            #expect(places.filter { $0 }.count <= 1)
            #expect(s.previous == .hidden || s.previous == .side)
        }
    }

    // MARK: Width

    @Test func theSideWidthIsClamped() {
        #expect(PlacementState.clamp(100) == PlacementState.minWidth)
        #expect(PlacementState.clamp(5000) == PlacementState.maxWidth)
        #expect(PlacementState.clamp(520) == 520)
        #expect(PlacementState.clamp(900, window: 1000)
                    == 1000 - PlacementState.chatMinWidth - 2 * PlacementState.inset,
                "the chat keeps its own minimum, and the grip and far inset are counted")
        #expect(PlacementState.clamp(500, window: 400) == PlacementState.minWidth,
                "a window too narrow for both still shows the part at its minimum")
        #expect(PlacementState.clamp(.nan) == PlacementState.defaultWidth)
    }

    /// Dragged as wide as it goes, in any window: the chat, the grip, the
    /// panel and its far inset add up to no more than the window, so nothing
    /// is pushed past an edge (the sidebar on the left, the panel's own right
    /// side). Both halves of that went wrong before.
    @Test func theDrawnPanelNeverRunsPastTheWindow() {
        let inset = PlacementState.inset
        for window in stride(from: 120.0, through: 2600, by: 10) {
            for stored in [0.0, 300, 440, 700, 1000, 5000] {
                let drawn = PlacementState.drawnWidth(stored, window: window)
                #expect(drawn >= 0)
                #expect(drawn + 2 * inset <= window + 0.001, "\(window) wide, \(stored) stored: \(drawn)")
                let chat = window - drawn - 2 * inset
                #expect(chat >= min(PlacementState.chatMinWidth, (window - 2 * inset) / 2) - 0.001,
                        "the chat keeps its minimum, or half when the window is too narrow for both")
                if window - 2 * inset - PlacementState.chatMinWidth >= PlacementState.minWidth {
                    #expect(drawn == PlacementState.clamp(stored, window: window))
                }
            }
        }
    }

    /// While the part fills the window the chat under it keeps the width it
    /// had, so nothing reflows as the panel grows over it and shrinks back.
    @Test func theChatKeepsItsWidthUnderTheGrowingPanel() {
        let window = 1200.0, panel = 440.0
        let beside = PlacementState.chatWidth(placement: .side, previous: .side, panel: panel, window: window)
        #expect(beside == window - panel - 2 * PlacementState.inset)
        #expect(PlacementState.chatWidth(placement: .full, previous: .side, panel: panel, window: window) == beside,
                "entered from beside the chat: the same width, under the panel")
        #expect(PlacementState.chatWidth(placement: .full, previous: .hidden, panel: panel, window: window) == window,
                "entered with the part hidden: the whole width, as it was")
        for placement in [DesignPlacement.hidden, .window] {
            #expect(PlacementState.chatWidth(placement: placement, previous: .side, panel: panel, window: window) == window)
        }
    }

    // MARK: Remembered per app

    @Test func thePlacementAndWidthSurviveARelaunch() {
        let defaults = Self.suite()
        let first = DesignPlacementStore(defaults: defaults)
        first.choose(.hidden)
        first.choose(.full)
        first.setWidth(9999, window: 1600)
        #expect(first.width == 1000)
        first.setWidth(512)
        let second = DesignPlacementStore(defaults: defaults)
        #expect(second.placement == .hidden,
                "a launch opens on the chat: full comes back as where it was entered from")
        #expect(second.width == 512)
        second.choose(.window)
        let third = DesignPlacementStore(defaults: defaults)
        #expect(third.placement == .window, "its own window is reopened")
        third.windowClosed()
        #expect(DesignPlacementStore(defaults: defaults).placement == .side)
    }

    @Test func aStoredWidthOutOfRangeIsClampedOnRead() {
        let defaults = Self.suite()
        defaults.set(12.0, forKey: DesignPlacementStore.widthKey)
        defaults.set("nonsense", forKey: DesignPlacementStore.placementKey)
        defaults.set("full", forKey: DesignPlacementStore.previousKey)
        let store = DesignPlacementStore(defaults: defaults)
        #expect(store.width == PlacementState.minWidth)
        #expect(store.placement == .side)
        #expect(store.state.previous == .side, "full is never where to go back to")
    }

    @Test func theModelKeepsNothingInTests() {
        let model = AppModel(live: false)
        model.designPlacement.choose(.full)
        #expect(model.designPlacement.placement == .full)
        #expect(AppModel(live: false).designPlacement.placement == .side, "a test model never reads or writes UserDefaults")
    }
}

// MARK: - The chat and the part

@MainActor
struct DesignViewTests {
    static var sources: URL { ShortcutTests.sources }

    @Test func theChatHasNoPartCardsAnyMore() throws {
        let conversation = try String(contentsOf: Self.sources.appendingPathComponent("ConversationView.swift"),
                                      encoding: .utf8)
        #expect(!conversation.contains("PartCard("))
        #expect(!conversation.contains("RenderCard("))
        #expect(!conversation.contains("PartView("))
        #expect(conversation.contains("PartUpdatedRow(item: item, design: design)"))
        let content = try String(contentsOf: Self.sources.appendingPathComponent("ContentView.swift"), encoding: .utf8)
        #expect(content.contains("DesignPaneToggle()"), "one toggle at the window's trailing end, no dropdown")
        for (name, text) in try ShortcutTests.sourceFiles() {
            #expect(!text.contains("struct PartCard"), "\(name) still defines the part card")
            #expect(!text.contains("struct RenderCard"), "\(name) still defines the render card")
        }

        #expect(content.contains("DesignSplit {"), "the chat and the part beside it")
        // The part is a line and a pane, not a floating card: ONE pane, for
        // beside the chat and filling the window, so filling is that pane
        // growing to the left, not a second view. Its own window is a normal
        // window: it does not float above every app.
        #expect(!content.contains(".floatingPanel()") && !content.contains("glassEffect"), "no card, no glass")
        #expect(content.components(separatedBy: "DesignPane()").count - 1 == 1)
        #expect(content.contains("full ? available : shown"))
        #expect(content.contains("Rectangle().fill(Ground.line).frame(width: 1)"), "a line between the chat and the part")
        #expect(PlacementState.inset == 0, "nothing stands in from the window's edges")
        #expect(content.contains(".opacity(full ? 0 : 1)"), "the chat fades as the pane covers it")
        #expect(!content.contains("if model.designPlacement.placement == .full {"),
                "the chat column is never swapped for the part")
        // The title bar is the chat's colour without painting over the sidebar.
        #expect(content.contains(".toolbarBackgroundVisibility(.hidden, for: .windowToolbar)"))
        #expect(!content.contains(".toolbarBackground("), "a toolbar background is a band across the sidebar too")
        // Every placement change moves with the one animation.
        for (name, text) in try ShortcutTests.sourceFiles() {
            for line in text.components(separatedBy: "\n") where line.contains("designPlacement.") || line.contains("store.choose") || line.contains("store.escape") {
                #expect(!line.contains("withAnimation(.smooth)"), "\(name): \(line)")
            }
        }
        let view = try String(contentsOf: Self.sources.appendingPathComponent("DesignView.swift"), encoding: .utf8)
        // The pane has no header row, no buttons and no parameters.
        for gone in ["struct PaneHeader", "struct PaneIconButton", "struct PartActions", "ParameterList(design"] {
            #expect(!view.contains(gone), "\(gone) is gone from the part's pane")
        }
        #expect(view.contains("model.updateShiftDrawing()"), "shift draws on the part")
        let app = try String(contentsOf: Self.sources.appendingPathComponent("AthenaApp.swift"), encoding: .utf8)
        #expect(!app.contains(".windowLevel("), "the part's own window is a normal window")
    }

    /// Every build the run makes leaves ONE item in the chat, updated in place,
    /// and it carries the time it last changed for the "Part updated" line.
    @Test func eachRunLeavesOnePartUpdatedLineWithItsTime() throws {
        let model = PartTests.running()
        let fixture = try PartTests.fixture()
        let before = Date.now.addingTimeInterval(-1)
        model.apply(["kind": "mesh", "session": PartTests.session.uuidString, "path": fixture,
                     "bodies": 2, "version": 1])
        let first = try #require(model.designs.first?.latestRenderItem?.at)
        Thread.sleep(forTimeInterval: 0.01)
        model.apply(["kind": "mesh", "session": PartTests.session.uuidString, "path": fixture,
                     "bodies": 2, "version": 2])
        let design = try #require(model.designs.first)
        #expect(try #require(design.latestRenderItem?.at) > first, "the time moves with every update")
        let renders = design.items.filter { $0.kind == .render }
        #expect(renders.count == 1)
        let item = try #require(renders.first)
        let at = try #require(item.at)
        #expect(at > before)
        #expect(design.runNumber(ofRender: item) == 1)
        #expect(design.renderCaption(item).hasPrefix("Run 1 · "))
        #expect(design.latestRenderItem?.id == item.id)
        #expect(design.latestMeshPath == item.mesh)
    }

    /// The scripted demo, replayed through the app with its three renders
    /// given a real picture (the recording's are null: the demo draws none):
    /// one "Part updated" item for the run, the design view on the latest one.
    @Test func theDemoLeavesOnePartUpdatedLineAndTheViewShowsTheLatest() throws {
        let picture = try #require(Bundle.module.url(forResource: "athena-cad-glyph", withExtension: "png")).path
        let model = AppModel(live: false)
        var design = Design(id: ReducerTests.session, name: "L-bracket")
        design.items = [Item(kind: .user, text: "Design an L-bracket")]
        design.status = .running
        model.designs = [design]
        model.selection = ReducerTests.session
        model.busySession = ReducerTests.session
        var renders = 0
        for var event in try ReducerTests.recorded() {
            if event["kind"] as? String == "render" {
                event["path"] = picture
                renders += 1
            }
            model.apply(event)
        }
        #expect(renders == 3)
        let replayed = try #require(model.designs.first)
        let items = replayed.items.filter { $0.kind == .render }
        #expect(items.count == 1, "one line per run, however many times the part changed")
        #expect(replayed.latestImagePath == items.first?.image)
        #expect(replayed.renderCaption(try #require(items.first)).hasPrefix("Run 1 · "))
        #expect(model.markUpImage == items.first?.image, "Mark Up draws on the latest picture")
        #expect(!model.canPickFaces, "a picture has no faces to pick")
    }

    @Test func anOldRenderItemWithoutATimeStillReads() throws {
        let old = #"{"id":"33333333-3333-3333-3333-333333333333","kind":"render","text":"","image":"/x.png","answered":false}"#
        let item = try JSONDecoder().decode(Item.self, from: Data(old.utf8))
        #expect(item.at == nil)
        var design = Design(name: "Old")
        design.items = [item]
        #expect(design.renderCaption(item) == "")
        #expect(design.latestImagePath == nil, "a picture whose file is gone is not shown")
    }

    @Test func clickingTheLineBringsAHiddenPartIntoSight() {
        let model = AppModel(live: false)
        model.designPlacement.choose(.hidden)
        model.designPlacement.reveal()
        #expect(model.designPlacement.placement == .side)
    }

    // MARK: The camera kept between views

    static func eye(_ view: SCNView) throws -> SCNNode { try #require(view.pointOfView) }

    /// The part moving to its own window is a new SceneKit view; the person's
    /// turn of it must come along. And a new mesh of the same design is looked
    /// at from the same side, fitted to its own size.
    @Test func theCameraComesAlongToANewViewAndANewMesh() throws {
        let fixture = try PartTests.fixture()
        let memory = PartCameraMemory()
        let design = UUID()

        let first = PartView.Coordinator()
        first.memory = memory
        first.design = design
        let one = PartSceneView(frame: NSRect(x: 0, y: 0, width: 400, height: 300))
        first.show(fixture, in: one)
        let start = try Self.eye(one)
        let review = PartCameraMemory.capture(start, mesh: fixture)
        #expect(simd_distance(review.toward, PartMesh.reviewDirection) < 1e-3,
                "kernel axes in and out: the default is the review pictures' direction")

        // The person turns it to look from the right side, and zooms in.
        start.position = SCNVector3(400, 30, 0)
        start.look(at: SCNVector3(0, 30, 0), up: SCNVector3(0, 1, 0), localFront: SCNVector3(0, 0, -1))
        start.camera?.orthographicScale = 42
        first.remember(one)

        let second = PartView.Coordinator()
        second.memory = memory
        second.design = design
        let two = PartSceneView(frame: NSRect(x: 0, y: 0, width: 400, height: 300))
        second.show(fixture, in: two)
        let moved = try Self.eye(two)
        #expect(SCNMatrix4EqualToMatrix4(moved.transform, start.transform), "the same mesh: exactly where it was")
        #expect(moved.camera?.orthographicScale == 42)

        // A new mesh (a new file of the same part): the same side, refitted.
        let copy = FileManager.default.temporaryDirectory.appendingPathComponent("mesh-\(UUID().uuidString).json")
        try FileManager.default.copyItem(at: URL(fileURLWithPath: fixture), to: copy)
        second.show(copy.path, in: two)
        let refit = try Self.eye(two)
        let seen = PartCameraMemory.capture(refit, mesh: copy.path)
        #expect(simd_distance(seen.toward, SIMD3<Float>(1, 0, 0)) < 1e-3, "still from the right (+X)")
        #expect(refit.camera?.orthographicScale != 42, "fitted to the new mesh")

        // Another design never inherits it.
        let other = PartView.Coordinator()
        other.memory = memory
        other.design = UUID()
        let three = PartSceneView(frame: NSRect(x: 0, y: 0, width: 400, height: 300))
        other.show(fixture, in: three)
        #expect(simd_distance(PartCameraMemory.capture(try Self.eye(three), mesh: fixture).toward,
                              PartMesh.reviewDirection) < 1e-3)
    }

    @Test func resetForgetsTheCamera() throws {
        let model = AppModel(live: false)
        var design = Design(name: "Mug")
        design.items = [Item(kind: .render, mesh: try PartTests.fixture())]
        model.designs = [design]
        model.selection = design.id
        let eye = SCNNode()
        eye.camera = SCNCamera()
        model.partCameras.remember(PartCameraMemory.capture(eye, mesh: "x"), for: design.id)
        let before = model.partViewReset
        model.resetPartView()
        #expect(model.partCameras.camera(for: design.id) == nil)
        #expect(model.partViewReset == before + 1)
    }
}

// MARK: - The main window, drawn

/// The main window in each placement, light and dark, drawn without a screen.
/// With ATHENA_DESIGN_PNG set to a folder the pictures are written there to be
/// looked at; with ATHENA_DESIGN_SCREEN set they are captured from the screen
/// instead (SceneKit and Liquid Glass only draw there; needs Screen Recording).
@MainActor
@Suite(.serialized)
struct DesignWindowRenderTests {
    static func model(empty: Bool = false) throws -> AppModel {
        let model = PartTests.running()
        if !empty {
            model.apply(["kind": "mesh", "session": PartTests.session.uuidString,
                         "path": try PartTests.fixture(), "bodies": 2, "version": 1])
        }
        let i = try #require(model.index(of: PartTests.session))
        // The run card has a blue progress bar, and the placement tests find the
        // part by its blue; the card is drawn in StageCardTests.
        model.designs[i].items.removeAll { $0.kind == .run }
        model.designs[i].items.append(Item(kind: .text, text: "The mug stands on its coaster; the handle clears it by 4 mm."))
        model.designs[i].items.append(Item(kind: .user, text: "Make the handle 5 mm thicker"))
        if !empty {
            model.designs[i].parameters = [Parameter(name: "wall", value: "3"), Parameter(name: "height", value: "95")]
            model.designs[i].status = .finished
            model.busySession = nil
        }
        return model
    }

    static func render(_ model: AppModel, as name: String, dark: Bool = false,
                       size: CGSize = CGSize(width: 1200, height: 760),
                       root: AnyView? = nil) -> NSBitmapImageRep? {
        UserDefaults.standard.set(true, forKey: "onboarded")
        let window = NSWindow(contentRect: NSRect(origin: .zero, size: size),
                              styleMask: [.titled, .closable, .resizable, .miniaturizable, .fullSizeContentView],
                              backing: .buffered, defer: false)
        window.appearance = NSAppearance(named: dark ? .darkAqua : .aqua)
        window.isReleasedWhenClosed = false
        let view = root ?? AnyView(ContentView())
        window.contentViewController = NSHostingController(
            rootView: view.environment(model).font(baseFont).tint(.primary))
        window.setContentSize(size)
        window.layoutIfNeeded()
        RunLoop.current.run(until: Date().addingTimeInterval(1.0))
        let environment = ProcessInfo.processInfo.environment
        if let dir = environment["ATHENA_DESIGN_SCREEN"] {
            window.setFrameOrigin(NSPoint(x: 40, y: 40))
            window.orderFrontRegardless()
            RunLoop.current.run(until: Date().addingTimeInterval(1.5))
            let capture = Process()
            capture.executableURL = URL(fileURLWithPath: "/usr/sbin/screencapture")
            capture.arguments = ["-x", "-o", "-l", "\(window.windowNumber)", "\(dir)/\(name).png"]
            try? capture.run()
            capture.waitUntilExit()
            window.orderOut(nil)
        }
        guard let content = window.contentView?.superview ?? window.contentView,
              let rep = content.bitmapImageRepForCachingDisplay(in: content.bounds) else { return nil }
        content.cacheDisplay(in: content.bounds, to: rep)
        // SceneKit draws through Metal, which a cached bitmap leaves out: draw
        // each part view's own scene, from its own camera, where it sits.
        if let context = NSGraphicsContext(bitmapImageRep: rep) {
            NSGraphicsContext.saveGraphicsState()
            NSGraphicsContext.current = context
            for scene in Self.sceneViews(in: content) where scene.scene != nil {
                var frame = content.convert(scene.bounds, from: scene)
                if content.isFlipped { frame.origin.y = content.bounds.height - frame.maxY }
                let renderer = SCNRenderer(device: nil, options: nil)
                renderer.scene = scene.scene
                renderer.pointOfView = scene.pointOfView
                renderer.snapshot(atTime: 0, with: CGSize(width: frame.width * 2, height: frame.height * 2),
                                  antialiasingMode: .multisampling4X)
                    .draw(in: frame)
            }
            NSGraphicsContext.restoreGraphicsState()
        }
        if let dir = environment["ATHENA_DESIGN_PNG"], let png = rep.representation(using: .png, properties: [:]) {
            try? png.write(to: URL(fileURLWithPath: dir).appendingPathComponent("\(name).png"))
        }
        window.close()
        return rep
    }

    static func sceneViews(in view: NSView) -> [SCNView] {
        (view as? SCNView).map { [$0] } ?? view.subviews.flatMap { sceneViews(in: $0) }
    }

    /// How many columns between *from* and *to* (fractions of the width) hold
    /// the part's own blue-grey: nothing in the chat is that colour.
    static func partColumns(_ rep: NSBitmapImageRep, from: Double, to: Double) -> Int {
        var count = 0
        let y0 = Int(Double(rep.pixelsHigh) * 0.1), y1 = Int(Double(rep.pixelsHigh) * 0.9)
        for x in stride(from: Int(Double(rep.pixelsWide) * from), to: Int(Double(rep.pixelsWide) * to), by: 2) {
            for y in stride(from: y0, to: y1, by: 4) {
                guard let c = rep.colorAt(x: x, y: y)?.usingColorSpace(.deviceRGB) else { continue }
                if c.blueComponent - c.redComponent > 0.06 && c.blueComponent > 0.5 && c.blueComponent < 0.95 {
                    count += 1
                    break
                }
            }
        }
        return count
    }

    @Test func eachPlacementDraws() throws {
        for dark in [false, true] {
            let suffix = dark ? "-dark" : ""
            for placement in [DesignPlacement.side, .hidden, .full, .window] {
                let model = try Self.model()
                if model.designPlacement.placement != placement { model.designPlacement.choose(placement) }
                #expect(model.designPlacement.placement == placement)
                let rep = try #require(Self.render(model, as: "design-\(placement.rawValue)\(suffix)", dark: dark))
                #expect(rep.pixelsWide >= 1200)
            }
            // The part in its own window, and the empty state while a run builds.
            let model = try Self.model()
            _ = try #require(Self.render(model, as: "design-own-window\(suffix)", dark: dark,
                                         size: CGSize(width: 760, height: 640),
                                         root: AnyView(DesignWindowContent())))
            let empty = try Self.model(empty: true)
            _ = try #require(Self.render(empty, as: "design-empty-building\(suffix)", dark: dark))
        }
    }

    /// Settings with its panes down the side: General, and Keyboard Shortcuts
    /// with one key changed (its reset arrow showing), and a search.
    @Test func theSettingsDraw() throws {
        for dark in [false, true] {
            let suffix = dark ? "-dark" : ""
            let model = try Self.model()
            model.shortcuts.set(KeyCombo("k", [.command, .control]), for: .openBoard)
            for (name, view) in [("settings-general", SettingsView()),
                                 ("settings-shortcuts", SettingsView(pane: .shortcuts)),
                                 ("settings-search-zoom", SettingsView(query: "zoom")),
                                 ("settings-search-none", SettingsView(query: "xyzzy"))] {
                let rep = try #require(Self.render(model, as: name + suffix, dark: dark,
                                                   size: CGSize(width: 780, height: 540),
                                                   root: AnyView(view)))
                #expect(rep.pixelsWide >= 780)
            }
        }
    }

    /// The floating panel sits on the chat's own colour: the row holding the
    /// chat and the panel is painted with the chat's background, so no strip
    /// of window colour shows round the panel. A source check: a cached
    /// picture of the window leaves the window's own background out, so a
    /// pixel test passed without the fix. Drawn wide, the panel still fits.
    @Test func thePanelFloatsOnTheChatsColourAndFitsWhenWide() throws {
        let content = try String(contentsOf: ShortcutTests.sources.appendingPathComponent("ContentView.swift"), encoding: .utf8)
        let split = try #require(content.range(of: "struct DesignSplit"))
        let end = try #require(content.range(of: "struct SideResizeHandle"))
        let body = content[split.upperBound..<end.lowerBound]
        #expect(body.contains(".background(Ground.chat.ignoresSafeArea())\n        .onGeometryChange"),
                "the whole row, round the panel and up under the title bar, is the chat's colour")
        #expect(body.contains("PlacementState.drawnWidth(store.width, window: available)"))
        #expect(body.contains("PlacementState.chatWidth(placement: placement,"),
                "the chat's width is set, never a minimum that could push the row past the window")
        for dark in [false, true] {
            let model = try Self.model()
            model.designPlacement.setWidth(5000)
            let rep = try #require(Self.render(model, as: "design-side-wide\(dark ? "-dark" : "")", dark: dark))
            #expect(Self.partColumns(rep, from: 0.45, to: 1) > 50, "the part is drawn")
        }
    }

    /// Hidden leaves the chat the whole width; beside the chat puts the part in
    /// the right-hand side of the window.
    @Test func theSidePanelIsOnTheRight() throws {
        let side = try Self.model()
        let shown = try #require(Self.render(side, as: "design-side-probe"))
        #expect(side.designPlacement.width == PlacementState.defaultWidth,
                "laying the window out never writes the width; only a drag does")
        let hidden = try Self.model()
        hidden.designPlacement.choose(.hidden)
        let none = try #require(Self.render(hidden, as: "design-hidden-probe"))
        #expect(Self.partColumns(shown, from: 0.6, to: 1) > 50, "the part is drawn on the right")
        #expect(Self.partColumns(none, from: 0, to: 1) == 0, "and nowhere when it is hidden")
    }
}
