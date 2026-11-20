import AppKit
import Foundation
import Testing
@testable import AthenaApp

/// The board's dot grid can be switched off in Settings > Appearance.
struct BoardDotsTests {
    /// The board painted at a size; the grid's pixels are the only thing that
    /// differs between the two, so counting changed pixels counts the dots.
    @MainActor static func pixels(dots: Bool) -> [UInt8] {
        let size = CGSize(width: 320, height: 240)
        let space = CGColorSpaceCreateDeviceRGB()
        let cg = CGContext(data: nil, width: 320, height: 240, bitsPerComponent: 8, bytesPerRow: 0, space: space,
                           bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)!
        NSAppearance(named: .aqua)!.performAsCurrentDrawingAppearance {
            BoardSurface.paint(BoardEditor(), size: size, dots: dots, in: cg)
        }
        let count = cg.bytesPerRow * cg.height
        return Array(UnsafeBufferPointer(start: cg.data!.assumingMemoryBound(to: UInt8.self), count: count))
    }

    @Test func dotsAreDrawnByDefaultAndLeftOutWhenOff() {
        let on = Self.pixels(dots: true), off = Self.pixels(dots: false)
        #expect(on != off, "the grid is drawn")
        #expect(Set(off.enumerated().map { $0.offset % 4 == 3 ? 0 : $0.element }).count < 3,
                "without the dots the board is one flat colour")
    }

    @Test func theSettingsSwitchIsWired() throws {
        let source = try String(contentsOf: ShortcutTests.sources.appendingPathComponent("BoardView.swift"),
                                encoding: .utf8)
        #expect(!source.contains("Toggle(isOn: $showDots)"), "the toolbar no longer has it")
        let pane = try String(contentsOf: ShortcutTests.sources.appendingPathComponent("AppearanceSettings.swift"),
                              encoding: .utf8)
        #expect(pane.contains("isOn: $showDots") && pane.contains("BoardBackdrop.dotsKey"),
                "Settings > Appearance holds the switch")
        #expect(SettingsIndex.results("dots").map(\.pane) == [.appearance])
        #expect(source.contains("dots: showDots"), "the surface paints from it")
        #expect(source.contains("if !wholeWindow && dots"))
        #expect(BoardBackdrop.dotsKey == "board.showDots")
    }
}
