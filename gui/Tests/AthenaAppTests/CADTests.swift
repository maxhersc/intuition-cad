import AppKit
import Foundation
import SwiftUI
import Testing
@testable import AthenaApp

/// Choosing the CAD a design is built in: Athena's own, or Fusion. The picker
/// only ASKS; the pipeline decides, and these drive its answers through
/// `AppModel.apply`, the reducer every view reads.
@MainActor
struct CADTests {
    static func ready(_ backend: String, kernelFound: Bool = true) -> [String: Any] {
        ["kind": "ready", "key_ok": true,
         "cad": ["backend": backend, "kernel_found": kernelFound, "hint": "",
                 "choices": [["id": "kernel", "title": "Athena's own CAD", "available": kernelFound],
                             ["id": "fusion", "title": "Autodesk Fusion", "available": true]]]]
    }

    @Test func anAcceptedChoiceMovesThePickerAndIsRemembered() {
        let model = AppModel(live: false)
        model.apply(Self.ready("fusion"))
        #expect(model.rememberedCAD == nil, "nothing is remembered until the user chooses")
        model.apply(["kind": "cad", "ok": true, "backend": "kernel", "changed": true,
                     "message": "Designs are now built in Athena's own CAD."])
        #expect(model.cad.isKernel, "the picker moves on the answer, before the status arrives")
        #expect(model.rememberedCAD == "kernel")
        #expect(model.composerNotice == nil, "an accepted choice needs no notice")
    }

    @Test func aRefusedChoiceLeavesThePickerAndIsNotRemembered() {
        let model = AppModel(live: false)
        model.apply(Self.ready("fusion", kernelFound: false))
        // What the bridge sends when the kernel is not on this Mac: the
        // answer, its reason as a notice, and the status again.
        model.apply(["kind": "cad", "ok": false, "backend": "fusion", "changed": false,
                     "message": "Athena's CAD kernel was not found."])
        model.apply(["kind": "notice", "text": "Athena's CAD kernel was not found."])
        model.apply(Self.ready("fusion", kernelFound: false))
        #expect(model.cad.backend == "fusion")
        #expect(model.rememberedCAD == nil, "a CAD that was refused is not sent again at the next launch")
        #expect(model.composerNotice == "Athena's CAD kernel was not found.")
    }

    @Test func thePickersRowsAreTheOnesTheBridgeNames() {
        let model = AppModel(live: false)
        #expect(model.cad.choices.map(\.id) == ["kernel", "fusion"], "both are offered before the bridge answers")
        model.apply(["kind": "ready", "key_ok": true,
                     "cad": ["backend": "fusion", "kernel_found": false, "hint": "",
                             "choices": [["id": "kernel", "title": "Athena", "available": false],
                                         ["id": "fusion", "title": "Fusion 360", "available": true]]]])
        #expect(model.cad.choices.map(\.title) == ["Athena", "Fusion 360"])
        #expect(model.cad.choices.map(\.available) == [false, true])
        #expect(model.cad.title == "Fusion 360")
        // A pipeline from before the rows existed sends none.
        model.apply(["kind": "ready", "key_ok": true,
                     "cad": ["backend": "kernel", "kernel_found": true, "hint": ""]])
        #expect(model.cad.choices.count == 2, "the stand-in rows are kept")
        #expect(model.cad.title == "Athena's own CAD")
    }

    @Test func theCADCannotBeChosenUnderARun() {
        let model = AppModel(live: false)
        #expect(model.canChooseCAD)
        model.busySession = UUID()
        #expect(model.canChooseCAD == false, "a run holds the CAD it is building in")
        model.busySession = nil
        #expect(model.canChooseCAD)
    }

    @Test func theTitleBarSaysWhichCADInAFewWords() {
        let model = AppModel(live: false)
        #expect(model.cad.shortTitle == "Fusion")
        model.apply(Self.ready("kernel"))
        #expect(model.cad.shortTitle == "Athena CAD")
    }

    /// Draws the title bar's switcher off-screen with each CAD chosen and
    /// leaves the pictures in the temp folder to be looked at. What is
    /// asserted is only that something was drawn: a menu's label is the
    /// system's to render.
    @Test func theSwitcherDrawsWithEitherCAD() throws {
        for backend in ["fusion", "kernel"] {
            let model = AppModel(live: false)
            model.apply(Self.ready(backend))
            let view = HStack {
                Text("New design").font(.system(size: 15, weight: .semibold))
                Spacer()
                CADSwitcher()
            }
            .environment(model)
            .padding(.horizontal, 16)
            .frame(width: 520, height: 52)
            .background(Color(nsColor: .textBackgroundColor))
            let host = NSHostingView(rootView: view)
            host.frame = NSRect(origin: .zero, size: host.fittingSize)
            let window = NSWindow(contentRect: host.frame, styleMask: [.borderless],
                                  backing: .buffered, defer: false)
            window.contentView = host
            host.layoutSubtreeIfNeeded()
            let rep = try #require(host.bitmapImageRepForCachingDisplay(in: host.bounds))
            host.cacheDisplay(in: host.bounds, to: rep)
            #expect(rep.pixelsWide > 400 && rep.pixelsHigh > 40)
            if let png = rep.representation(using: .png, properties: [:]) {
                try? png.write(to: FileManager.default.temporaryDirectory
                    .appendingPathComponent("athena-switcher-\(backend).png"))
            }
        }
    }

    @Test func onlyFusionWearsAnAppsIcon() {
        #expect(CADIcon.appIcon("plasticine") == nil, "the symbol stands in")
        #expect(CADIcon.appIcon("kernel") == nil, "Athena's own CAD wears its mark, not an app's icon")
    }

    /// The mark beside "Athena CAD" is DRAWN from numbers, and this holds
    /// the drawing to the picture it was measured from: the same pixels
    /// inked, to within the soft edge of the original.
    @Test func theAthenaCADMarkIsThePictureItWasDrawnFrom() throws {
        let url = try #require(Bundle.module.url(forResource: "athena-cad-glyph", withExtension: "png"))
        let picture = try #require(NSBitmapImageRep(data: try Data(contentsOf: url)))
        let width = Int(AthenaCADGlyph.box.width), height = Int(AthenaCADGlyph.box.height)
        #expect(picture.pixelsWide == width && picture.pixelsHigh == height)
        let drawn = AthenaCADGlyph.pixels()
        var both = 0, either = 0, inked = 0
        for y in 0..<height {
            for x in 0..<width {
                let wanted = (picture.colorAt(x: x, y: y)?.whiteComponent ?? 1) < 0.5
                let got = drawn[y * width + x] < 128
                if got { inked += 1 }
                if wanted && got { both += 1 }
                if wanted || got { either += 1 }
            }
        }
        #expect(inked > 20_000, "something was drawn at all: \(inked) pixels")
        let overlap = Double(both) / Double(max(either, 1))
        #expect(overlap > 0.95, "the drawing and the picture share \(overlap) of their ink")
        #expect(AthenaCADGlyph.image.isTemplate, "a template, so it takes the text colour")

        // Left to be looked at, beside the pictures of the switcher.
        if let provider = CGDataProvider(data: Data(drawn) as CFData),
           let image = CGImage(width: width, height: height, bitsPerComponent: 8, bitsPerPixel: 8,
                               bytesPerRow: width, space: CGColorSpaceCreateDeviceGray(),
                               bitmapInfo: CGBitmapInfo(rawValue: CGImageAlphaInfo.none.rawValue),
                               provider: provider, decode: nil, shouldInterpolate: false,
                               intent: .defaultIntent),
           let png = NSBitmapImageRep(cgImage: image).representation(using: .png, properties: [:]) {
            try? png.write(to: FileManager.default.temporaryDirectory
                .appendingPathComponent("athena-cad-glyph-drawn.png"))
        }
    }
}
