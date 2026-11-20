import AppKit
import CoreGraphics
import Foundation
import Testing
@testable import AthenaApp

/// Arrows between dots go as Figma's connectors do: straight out of a side, at
/// right angles, straight into a side. And a section lines up and can be picked
/// again once it is down.
@MainActor
struct BoardRouteTests {
    private func right(_ path: [CGPoint]) -> Bool {
        zip(path, path.dropFirst()).allSatisfy { $0.x == $1.x || $0.y == $1.y }
    }

    @Test func facingSidesStepAcrossHalfWay() {
        let path = BoardRoute.elbow(from: CGPoint(x: 300, y: 160), leaving: .right,
                                    to: CGPoint(x: 500, y: 260), arriving: .left)
        #expect(path == [CGPoint(x: 300, y: 160), CGPoint(x: 400, y: 160), CGPoint(x: 400, y: 260),
                         CGPoint(x: 500, y: 260)])
        let level = BoardRoute.elbow(from: CGPoint(x: 300, y: 160), leaving: .right,
                                     to: CGPoint(x: 500, y: 160), arriving: .left)
        #expect(level == [CGPoint(x: 300, y: 160), CGPoint(x: 500, y: 160)], "level, it is a straight line")
    }

    @Test func aSideOntoATopOrBottomTurnsOnce() {
        let path = BoardRoute.elbow(from: CGPoint(x: 300, y: 160), leaving: .right,
                                    to: CGPoint(x: 600, y: 300), arriving: .top)
        #expect(path == [CGPoint(x: 300, y: 160), CGPoint(x: 600, y: 160), CGPoint(x: 600, y: 300)])
        let down = BoardRoute.elbow(from: CGPoint(x: 200, y: 220), leaving: .bottom,
                                    to: CGPoint(x: 500, y: 400), arriving: .left)
        #expect(down == [CGPoint(x: 200, y: 220), CGPoint(x: 200, y: 400), CGPoint(x: 500, y: 400)],
                "the same, turned a quarter")
    }

    @Test func aFarEndBehindGoesRoundWithoutCuttingBackThroughTheItem() {
        let start = CGPoint(x: 300, y: 160), end = CGPoint(x: 100, y: 400)
        let path = BoardRoute.elbow(from: start, leaving: .right, to: end, arriving: .right)
        #expect(path.first == start && path.last == end && right(path))
        #expect(path[1].x > 300, "out of the right side before it turns")
        #expect(path[path.count - 2].x > 100, "and into the right side from outside it")
    }

    @Test func everyPairOfSidesIsRightAngledAndLeavesAndArrivesStraight() {
        let start = CGPoint(x: 300, y: 300)
        for leaving in BoardSide.allCases {
            for arriving in BoardSide.allCases {
                for end in [CGPoint(x: 600, y: 320), CGPoint(x: 120, y: 100), CGPoint(x: 310, y: 500),
                            CGPoint(x: 280, y: 90)] {
                    let path = BoardRoute.elbow(from: start, leaving: leaving, to: end, arriving: arriving)
                    #expect(path.first == start && path.last == end && right(path),
                            "\(leaving) to \(arriving) at \(end)")
                }
            }
        }
    }

    @Test func aFreeEndStepsAcrossOrGoesRound() {
        let ahead = BoardRoute.elbow(from: CGPoint(x: 300, y: 160), leaving: .right,
                                     to: CGPoint(x: 500, y: 300), arriving: nil)
        #expect(ahead.count == 4 && right(ahead) && ahead.last == CGPoint(x: 500, y: 300))
        let behind = BoardRoute.elbow(from: CGPoint(x: 300, y: 160), leaving: .right,
                                      to: CGPoint(x: 100, y: 300), arriving: nil)
        #expect(behind.first == CGPoint(x: 300, y: 160) && right(behind) && behind[1].x > 300)
    }

    @Test func aPulledLineAndAFinishedOneAreDrawnTheSame() throws {
        var (editor, a, b) = BoardEditorTests.editor()
        let dot = editor.viewport.toScreen(BoardSide.right.dot(of: a.frame, gap: BoardEditor.dotGap))
        editor.press(at: dot)
        editor.drag(to: CGPoint(x: 460, y: 160))
        editor.drag(to: CGPoint(x: 600, y: 108))                      // over B: its top
        let pulled = try #require(editor.pendingRoute)
        editor.release()
        let link = try #require(editor.board.links.first)
        #expect(link.toSide == .top)
        let drawn = try #require(editor.board.route(of: link))
        #expect(pulled == drawn, "what was shown while pulling is what is left")
        #expect(drawn.first == CGPoint(x: 300, y: 160) && drawn.last == CGPoint(x: 600, y: 100) && right(drawn))
        #expect(drawn.count > 2, "round the corner of B, not through it")
        #expect(b.id == link.to)
    }

    @Test func aLineIsPickedAnywhereAlongItsBendsAndFollowsItsItems() throws {
        var (editor, a, b) = BoardEditorTests.editor()
        BoardEditorTests.pull(&editor, from: a, .bottom, to: CGPoint(x: 600, y: 105))   // onto B's top
        let link = try #require(editor.board.links.first)
        editor.board.move([b.id], by: CGSize(width: 0, height: 300))
        let path = try #require(editor.board.route(of: link))
        #expect(path.first == CGPoint(x: 200, y: 220) && path.last == CGPoint(x: 600, y: 400) && right(path))
        let middle = BoardRoute.middle(of: path)
        #expect(editor.board.link(near: middle, reach: 4)?.id == link.id, "picked on the bend, not only a diagonal")
        let diagonal = CGPoint(x: 300, y: 265)                          // on the straight line between the ends
        #expect(editor.board.link(near: diagonal, reach: 4) == nil, "and not along the straight line it no longer is")
    }

    @Test func cornersAreRoundedButTheEndsAreExact() {
        let path = [CGPoint(x: 0, y: 0), CGPoint(x: 100, y: 0), CGPoint(x: 100, y: 100)]
        let shape = BoardRoute.rounded(path)
        #expect(shape.currentPoint == CGPoint(x: 100, y: 100))
        let stroked = shape.copy(strokingWithWidth: 2, lineCap: .butt, lineJoin: .round, miterLimit: 1)
        #expect(stroked.contains(CGPoint(x: 50, y: 0)) && stroked.contains(CGPoint(x: 100, y: 50)))
        #expect(!stroked.contains(CGPoint(x: 100, y: 0)), "the corner itself is cut")
        #expect(BoardRoute.middle(of: path) == CGPoint(x: 100, y: 0))
    }
}

@MainActor
struct BoardTitleClearanceTests {
    /// A line from a note to the top of a view with a long name: the picture
    /// has no line through the name's words, and still has one above and below.
    @Test func aLineKeepsOffTheNameOfAViewItPassesOver() throws {
        var board = Board()
        let madeView = board.addView("A long name for a view of it", at: CGPoint(x: 200, y: 200))
        let madeNote = board.addNote("Look here", at: CGPoint(x: 200 + BoardItem.viewSize.width / 2
                                                              - BoardItem.noteSize.width / 2, y: 20))
        let view = try #require(madeView), note = try #require(madeNote)
        let link = board.connect(note.id, view.id, fromAt: nil, toAt: nil)
        _ = try #require(link)
        let words = try #require(BoardRender.viewTitleWords(view))
        #expect(words.width > 40 && words.width <= view.w, "the words, not the whole width")
        let scale = 2.0
        let clip = CGRect(x: 0, y: 0, width: 700, height: 600)
        let context = try #require(CGContext(data: nil, width: Int(clip.width * scale), height: Int(clip.height * scale),
                                              bitsPerComponent: 8, bytesPerRow: 0,
                                              space: CGColorSpaceCreateDeviceRGB(),
                                              bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue))
        context.translateBy(x: 0, y: clip.height * scale)
        context.scaleBy(x: scale, y: -scale)       // the board's y runs down
        context.setFillColor(CGColor(gray: 1, alpha: 1))
        context.fill(clip)
        BoardRender.draw(try #require(board.links.first), on: board, in: context)
        let image = try #require(context.makeImage())
        func dark(_ p: CGPoint) -> Bool {
            let rep = NSBitmapImageRep(cgImage: image)
            let c = rep.colorAt(x: Int(p.x * scale), y: Int(p.y * scale))?.usingColorSpace(.deviceRGB)
            return (c?.redComponent ?? 1) < 0.9
        }
        // The line comes down the middle of the frame's top edge.
        let x = view.frame.midX
        // Within the words it is cut away (when the words reach the middle).
        #expect(words.contains(CGPoint(x: x, y: words.midY)), "the name reaches the line, or this proves nothing")
        #expect(!dark(CGPoint(x: x, y: words.midY)), "no line through the name")
        #expect(dark(CGPoint(x: x, y: words.minY - 12)), "the line is there above it")
    }
}
