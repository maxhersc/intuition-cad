import CoreGraphics
import Foundation

// MARK: - Arranging the board: snapping, aligning, copying, cropping
//
// What a whiteboard is expected to do with what is on it (FigJam, Freeform):
// items snap to each other's edges and centres while they are dragged, with
// a guide drawn where they line up; several can be aligned or spaced evenly;
// they can be copied, pasted and duplicated; brought to the front or sent to
// the back; and a photo can be cropped. All of it is arithmetic on values, so
// it is tested without a window; `BoardEditor` calls it and the view draws it.

/// A line two items line up on, drawn while one is dragged.
struct BoardGuide: Equatable, Hashable {
    enum Axis: Hashable { case vertical, horizontal }
    var axis: Axis
    /// x for a vertical guide, y for a horizontal one.
    var position: Double
    /// Where it starts and ends along the other axis.
    var from: Double
    var to: Double
}

enum BoardSnap {
    /// How close, in SCREEN points, an edge or centre must come to snap.
    static let reach = 6.0

    /// The smallest nudge (at most *reach* board points on each axis) that puts
    /// one of *moving*'s edges or its centre on one of *others*' edges or
    /// centres, and the guides along which they then line up. No nudge on an
    /// axis where nothing is within reach.
    static func snap(_ moving: CGRect, to others: [CGRect], reach: Double) -> (offset: CGSize, guides: [BoardGuide]) {
        func lines(_ r: CGRect, _ axis: BoardGuide.Axis) -> [Double] {
            axis == .vertical ? [r.minX, r.midX, r.maxX] : [r.minY, r.midY, r.maxY]
        }
        func best(_ axis: BoardGuide.Axis) -> Double? {
            var found: Double?
            for m in lines(moving, axis) {
                for other in others {
                    for t in lines(other, axis) where abs(t - m) <= reach {
                        if found == nil || abs(t - m) < abs(found!) { found = t - m }
                    }
                }
            }
            return found
        }
        let dx = best(.vertical) ?? 0, dy = best(.horizontal) ?? 0
        let placed = moving.offsetBy(dx: dx, dy: dy)
        // A guide wherever the placed box now lines up with another, snapped or
        // already exact, spanning everything on that line.
        var guides: [BoardGuide] = []
        for axis in [BoardGuide.Axis.vertical, .horizontal] {
            for m in lines(placed, axis) {
                let along = others.filter { lines($0, axis).contains { abs($0 - m) < 0.001 } }
                guard !along.isEmpty else { continue }
                let span = along.reduce(placed) { $0.union($1) }
                guides.append(axis == .vertical
                              ? BoardGuide(axis: .vertical, position: m, from: span.minY, to: span.maxY)
                              : BoardGuide(axis: .horizontal, position: m, from: span.minX, to: span.maxX))
            }
        }
        return (CGSize(width: dx, height: dy), guides)
    }
}

/// How several items are lined up (the inspector's align buttons).
enum BoardAlignment: String, CaseIterable, Identifiable {
    case left, centre, right, top, middle, bottom

    var id: String { rawValue }

    var title: String {
        switch self {
        case .left: "Align Left Edges"
        case .centre: "Align Centres"
        case .right: "Align Right Edges"
        case .top: "Align Top Edges"
        case .middle: "Align Middles"
        case .bottom: "Align Bottom Edges"
        }
    }

    var symbol: String {
        switch self {
        case .left: "align.horizontal.left"
        case .centre: "align.horizontal.center"
        case .right: "align.horizontal.right"
        case .top: "align.vertical.top"
        case .middle: "align.vertical.center"
        case .bottom: "align.vertical.bottom"
        }
    }
}

/// What is on the clipboard from a board: items and the lines between them.
struct BoardClip: Codable, Equatable {
    static let pasteboardType = "com.athena.board-items"

    var items: [BoardItem]
    var links: [BoardLink]

    var isEmpty: Bool { items.isEmpty }

    /// The notes' words, for pasting somewhere that is not a board.
    var text: String {
        items.filter { $0.kind == .note }.map { $0.text ?? "" }.filter { !$0.isEmpty }.joined(separator: "\n")
    }
}

extension Board {
    // MARK: copying

    /// The items *ids*, and every line both of whose ends are among them.
    func clip(_ ids: [String]) -> BoardClip {
        let taken = Set(ids)
        return BoardClip(items: items.filter { taken.contains($0.id) },
                         links: links.filter { taken.contains($0.from) && taken.contains($0.to) })
    }

    /// *clip* put on the board moved by *offset*, with new ids (its lines
    /// joined to the copies): ONE step. Nil, and nothing added, when it would
    /// not all fit (`maxItems`, `maxLinks`) or there is nothing to paste.
    @discardableResult
    mutating func paste(_ clip: BoardClip, offset: CGSize) -> [String]? {
        guard !clip.items.isEmpty, items.count + clip.items.count <= Board.maxItems,
              links.count + clip.links.count <= Board.maxLinks else { return nil }
        var renamed: [String: String] = [:]
        let copies = clip.items.map { item -> BoardItem in
            var copy = item
            copy.id = UUID().uuidString
            renamed[item.id] = copy.id
            copy.x += offset.width
            copy.y += offset.height
            if var sketch = copy.sketch {
                sketch.id = UUID()
                copy.canvas = sketch.id.uuidString
                copy.sketch = sketch
            }
            return copy
        }
        // A copied comment is pinned to the copy of what it was on, else to nothing.
        let pinned = copies.map { copy -> BoardItem in
            var copy = copy
            copy.on = copy.on.flatMap { renamed[$0] }
            return copy
        }
        let joined = clip.links.compactMap { link -> BoardLink? in
            guard let from = renamed[link.from], let to = renamed[link.to] else { return nil }
            return BoardLink(from: from, to: to, label: link.label, arrow: link.arrow,
                             fromAt: link.fromAt, toAt: link.toAt, fromSide: link.fromSide, toSide: link.toSide)
        }
        let changed = together { b in
            for copy in pinned { b.add(copy) }
            for link in joined { b.connect(link.from, link.to, label: link.label, arrow: link.arrow,
                                           fromAt: link.fromAt, toAt: link.toAt,
                                           fromSide: link.fromSide, toSide: link.toSide) }
        }
        return changed ? copies.map(\.id) : nil
    }

    // MARK: stacking

    /// *ids* on top of everything else, in their order: ONE step.
    @discardableResult
    mutating func bringToFront(_ ids: [String]) -> Bool {
        restack(ids, front: true)
    }

    /// *ids* under everything else, in their order: ONE step.
    @discardableResult
    mutating func sendToBack(_ ids: [String]) -> Bool {
        restack(ids, front: false)
    }

    private mutating func restack(_ ids: [String], front: Bool) -> Bool {
        let moving = Set(ids)
        let mine = items.filter { moving.contains($0.id) }
        let rest = items.filter { !moving.contains($0.id) }
        let order = front ? rest + mine : mine + rest
        guard !mine.isEmpty, order.map(\.id) != items.map(\.id) else { return false }
        return together { b in b.reorder(order.map(\.id)) }
    }

    // MARK: aligning

    /// Line *ids* up on *edge*, the one furthest that way (or their common
    /// centre line): ONE step.
    @discardableResult
    mutating func align(_ ids: [String], _ edge: BoardAlignment) -> Bool {
        let chosen = ids.compactMap { item($0) }
        guard chosen.count >= 2 else { return false }
        let box = chosen.dropFirst().reduce(chosen[0].frame) { $0.union($1.frame) }
        return together { b in
            for item in chosen {
                var origin = item.frame.origin
                switch edge {
                case .left: origin.x = box.minX
                case .centre: origin.x = box.midX - item.w / 2
                case .right: origin.x = box.maxX - item.w
                case .top: origin.y = box.minY
                case .middle: origin.y = box.midY - item.h / 2
                case .bottom: origin.y = box.maxY - item.h
                }
                b.move(item.id, to: origin)
            }
        }
    }

    /// Space *ids* so the gaps between them are equal, across (`horizontal`)
    /// or down, the first and last staying where they are: ONE step. Needs three.
    @discardableResult
    mutating func distribute(_ ids: [String], horizontal: Bool) -> Bool {
        let chosen = ids.compactMap { item($0) }
            .sorted { horizontal ? $0.frame.midX < $1.frame.midX : $0.frame.midY < $1.frame.midY }
        guard chosen.count >= 3, let first = chosen.first, let last = chosen.last else { return false }
        let span = horizontal ? last.frame.maxX - first.frame.minX : last.frame.maxY - first.frame.minY
        let sizes = chosen.reduce(0.0) { $0 + (horizontal ? $1.w : $1.h) }
        let gap = (span - sizes) / Double(chosen.count - 1)
        var at = horizontal ? first.frame.minX : first.frame.minY
        return together { b in
            for item in chosen {
                b.move(item.id, to: horizontal ? CGPoint(x: at, y: item.y) : CGPoint(x: item.x, y: at))
                at += (horizontal ? item.w : item.h) + gap
            }
        }
    }

    // MARK: cropping

    /// Give photo *id* the rectangle *frame* showing the part *crop* of its
    /// picture (fractions of it; nil for all of it): ONE step.
    @discardableResult
    mutating func setCrop(_ id: String, frame: CGRect, crop: CGRect?) -> Bool {
        guard let item = item(id), item.kind == .photo,
              frame.width >= BoardItem.minimumSide, frame.height >= BoardItem.minimumSide,
              item.frame != frame || item.crop != crop else { return false }
        return together { b in b.reframe(id, frame: frame, crop: crop) }
    }
}

extension BoardItem {
    /// Where the whole picture of a photo lies on the board, given the part of
    /// it shown (`crop`) in the item's frame: what a crop is made within.
    var uncroppedFrame: CGRect {
        let c = crop ?? CGRect(x: 0, y: 0, width: 1, height: 1)
        let width = w / c.width, height = h / c.height
        return CGRect(x: x - c.minX * width, y: y - c.minY * height, width: width, height: height)
    }

    /// The crop that shows *rect* (board points) of a picture lying at *full*:
    /// nil when it is all of it.
    static func crop(showing rect: CGRect, of full: CGRect) -> CGRect? {
        guard full.width > 0, full.height > 0 else { return nil }
        let c = CGRect(x: (rect.minX - full.minX) / full.width, y: (rect.minY - full.minY) / full.height,
                       width: rect.width / full.width, height: rect.height / full.height)
        let whole = abs(c.minX) < 0.001 && abs(c.minY) < 0.001 && abs(c.width - 1) < 0.001 && abs(c.height - 1) < 0.001
        return whole ? nil : c
    }
}
