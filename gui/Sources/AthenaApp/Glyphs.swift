import SwiftUI

// MARK: - Athena's own icons

/// The sidebar's and title bar's icons, drawn here in the folder's manner
/// (`FolderGlyph`): one thin round-capped stroke on a small grid, so they read
/// as one set rather than a mix of SF Symbols' weights.
struct Glyph<S: Shape>: View {
    let shape: S
    var width: CGFloat = 16
    var height: CGFloat = 16
    var lineWidth: CGFloat = 1.2

    var body: some View {
        shape
            .stroke(style: StrokeStyle(lineWidth: lineWidth, lineCap: .round, lineJoin: .round))
            .frame(width: width, height: height)
            .accessibilityHidden(true)
    }
}

/// A point on a *w* x *h* grid, scaled into *rect*.
nonisolated private func grid(_ rect: CGRect, _ w: CGFloat, _ h: CGFloat) -> (CGFloat, CGFloat) -> CGPoint {
    { x, y in CGPoint(x: rect.minX + x / w * rect.width, y: rect.minY + y / h * rect.height) }
}

/// New design, in the compose manner of Codex's new-thread icon: a rounded
/// page whose top right corner is left open, and a slim pencil coming in
/// through it, its point near the middle of the page.
nonisolated struct NewDesignShape: Shape {
    func path(in rect: CGRect) -> Path {
        let p = grid(rect, 16, 16)
        var path = Path()
        // The page, open from the middle of its top edge round to the middle
        // of its right edge.
        path.move(to: p(7.6, 1.9))
        path.addLine(to: p(4.6, 1.9))
        path.addQuadCurve(to: p(1.9, 4.6), control: p(1.9, 1.9))
        path.addLine(to: p(1.9, 11.4))
        path.addQuadCurve(to: p(4.6, 14.1), control: p(1.9, 14.1))
        path.addLine(to: p(11.4, 14.1))
        path.addQuadCurve(to: p(14.1, 11.4), control: p(14.1, 14.1))
        path.addLine(to: p(14.1, 8.4))
        // The pencil: a slim body from the corner to the point, its end
        // rounded, and a short point.
        path.move(to: p(6.2, 8.6))
        path.addLine(to: p(12.4, 2.4))
        path.addQuadCurve(to: p(13.6, 3.6), control: p(13.9, 2.1))
        path.addLine(to: p(7.4, 9.8))
        path.addLine(to: p(5.6, 10.4))
        path.closeSubpath()
        return path
    }
}

/// The pencil of the new-design icon, alone and filling its frame: a slim body
/// on the diagonal, its end rounded, and a short point.
nonisolated struct PencilShape: Shape {
    func path(in rect: CGRect) -> Path {
        let g = grid(rect, 16, 16)
        // The new-design icon's pencil, drawn there on its own corner of the
        // grid, scaled up about its middle to sit in the middle of this one.
        func p(_ x: CGFloat, _ y: CGFloat) -> CGPoint { g((x - 9.75) * 1.5 + 8, (y - 6.25) * 1.5 + 8) }
        var path = Path()
        path.move(to: p(6.2, 8.6))
        path.addLine(to: p(12.4, 2.4))
        path.addQuadCurve(to: p(13.6, 3.6), control: p(13.9, 2.1))
        path.addLine(to: p(7.4, 9.8))
        path.addLine(to: p(5.6, 10.4))
        path.closeSubpath()
        return path
    }
}

/// Copy: two rounded squares, the second down and to the right of the first
/// and overlapping it a good deal. The first is whole; the second is drawn only
/// where it is outside the first, so its top left runs in under it.
nonisolated struct CopyShape: Shape {
    func path(in rect: CGRect) -> Path {
        let p = grid(rect, 16, 16)
        var path = Path()
        // The back square, whole.
        let back = 8.85 / 16
        path.addRoundedRect(in: CGRect(origin: p(1.9, 1.9),
                                       size: CGSize(width: back * rect.width, height: back * rect.height)),
                            cornerSize: CGSize(width: 1.5 / 16 * rect.width, height: 1.5 / 16 * rect.height),
                            style: .continuous)
        // The front square, from where its top edge leaves the back one,
        // round to where its left edge comes out from under it.
        path.move(to: p(10.75, 5.4))
        path.addLine(to: p(12.6, 5.4))
        path.addQuadCurve(to: p(14.1, 6.9), control: p(14.1, 5.4))
        path.addLine(to: p(14.1, 12.6))
        path.addQuadCurve(to: p(12.6, 14.1), control: p(14.1, 14.1))
        path.addLine(to: p(7.0, 14.1))
        path.addQuadCurve(to: p(5.5, 12.6), control: p(5.5, 14.1))
        path.addLine(to: p(5.5, 10.75))
        return path
    }
}

/// Search: a lens and its handle.
nonisolated struct SearchShape: Shape {
    func path(in rect: CGRect) -> Path {
        let p = grid(rect, 16, 16)
        var path = Path()
        let centre = p(6.9, 6.9)
        let radius = 4.9 / 16 * min(rect.width, rect.height)
        path.addEllipse(in: CGRect(x: centre.x - radius, y: centre.y - radius, width: radius * 2, height: radius * 2))
        path.move(to: p(10.5, 10.5))
        path.addLine(to: p(14.2, 14.2))
        return path
    }
}

/// A pull request: a ring at the top and one at the bottom of a line on the
/// left, a ring at the bottom of a line on the right that climbs and turns
/// left into an arrowhead.
nonisolated struct PullRequestShape: Shape {
    func path(in rect: CGRect) -> Path {
        let p = grid(rect, 16, 16)
        let r = 1.9 / 16 * min(rect.width, rect.height)
        var path = Path()
        for c in [p(4.4, 3.4), p(4.4, 12.6), p(11.6, 12.6)] {
            path.addEllipse(in: CGRect(x: c.x - r, y: c.y - r, width: r * 2, height: r * 2))
        }
        // The left line, between its two rings.
        path.move(to: p(4.4, 3.4 + 1.9))
        path.addLine(to: p(4.4, 12.6 - 1.9))
        // The right line up from its ring, turning left, with its arrowhead.
        path.move(to: p(11.6, 12.6 - 1.9))
        path.addLine(to: p(11.6, 6.2))
        path.addQuadCurve(to: p(9.6, 4.2), control: p(11.6, 4.2))
        path.addLine(to: p(7.6, 4.2))
        path.move(to: p(8.9, 2.9))
        path.addLine(to: p(7.6, 4.2))
        path.addLine(to: p(8.9, 5.5))
        return path
    }
}

/// A merged pull request: a line between two rings on the left, and a ring on
/// the right that the line curves into.
nonisolated struct MergeShape: Shape {
    func path(in rect: CGRect) -> Path {
        let p = grid(rect, 16, 16)
        let r = 1.9 / 16 * min(rect.width, rect.height)
        var path = Path()
        for c in [p(4.4, 3.4), p(4.4, 12.6), p(11.6, 8.6)] {
            path.addEllipse(in: CGRect(x: c.x - r, y: c.y - r, width: r * 2, height: r * 2))
        }
        path.move(to: p(4.4, 3.4 + 1.9))
        path.addLine(to: p(4.4, 12.6 - 1.9))
        path.move(to: p(4.4, 5.6))
        path.addQuadCurve(to: p(7.4, 8.6), control: p(4.6, 8.6))
        path.addLine(to: p(11.6 - 1.9, 8.6))
        return path
    }
}

/// Changes: a plus above a minus, the sign of what was added and taken away.
nonisolated struct PlusMinusShape: Shape {
    func path(in rect: CGRect) -> Path {
        let p = grid(rect, 16, 16)
        var path = Path()
        path.move(to: p(3.6, 4.6)); path.addLine(to: p(12.4, 4.6))
        path.move(to: p(8, 0.4)); path.addLine(to: p(8, 8.8))
        path.move(to: p(3.6, 13.4)); path.addLine(to: p(12.4, 13.4))
        return path
    }
}

/// A window with a column down one side, as Linear's toggle draws it: a
/// rounded box in a heavy stroke (`SidebarShape`) and a small filled panel
/// inside it on the column's side (`SidebarPanelShape`), the sidebar (leading)
/// or the part beside the chat (trailing). Drawn together by `PanelGlyph`.
nonisolated struct SidebarShape: Shape {
    enum Side { case leading, trailing }
    let side: Side
    /// Half of `PanelGlyph.lineWidth`, so the stroke stays inside the box.
    static let inset: CGFloat = 0.8

    func path(in rect: CGRect) -> Path {
        let p = grid(rect, 18, 16)
        let a = p(Self.inset, Self.inset), b = p(18 - Self.inset, 16 - Self.inset)
        return Path(roundedRect: CGRect(x: a.x, y: a.y, width: b.x - a.x, height: b.y - a.y),
                    cornerRadius: 4.2 / 18 * rect.width, style: .continuous)
    }
}

nonisolated struct SidebarPanelShape: Shape {
    let side: SidebarShape.Side

    func path(in rect: CGRect) -> Path {
        let p = grid(rect, 18, 16)
        let x: CGFloat = side == .leading ? 3.8 : 18 - 3.8 - 5.6
        let a = p(x, 3.9), b = p(x + 5.6, 3.9 + 8.2)
        return Path(roundedRect: CGRect(x: a.x, y: a.y, width: b.x - a.x, height: b.y - a.y),
                    cornerRadius: 1.3 / 18 * rect.width, style: .continuous)
    }
}

/// The two toggles' icon: the box stroked, the panel filled, in the ink colour.
struct PanelGlyph: View {
    let side: SidebarShape.Side
    var width: CGFloat = 18
    var height: CGFloat = 16
    static let lineWidth: CGFloat = 1.6

    var body: some View {
        ZStack {
            SidebarShape(side: side).stroke(style: StrokeStyle(lineWidth: Self.lineWidth, lineJoin: .round))
            SidebarPanelShape(side: side).fill()
        }
        .frame(width: width, height: height)
        .accessibilityHidden(true)
    }
}

/// The board's select tool, as Figma draws its move tool: a pointer leaning to
/// the left, its tip at the top, a short tail out of the notch at the bottom.
nonisolated struct PointerShape: Shape {
    func path(in rect: CGRect) -> Path {
        let p = grid(rect, 16, 16)
        var path = Path()
        path.move(to: p(3.6, 1.8))
        path.addLine(to: p(3.6, 13.4))
        path.addLine(to: p(6.6, 10.6))
        path.addLine(to: p(8.7, 14.9))
        path.addLine(to: p(10.6, 14.0))
        path.addLine(to: p(8.5, 9.8))
        path.addLine(to: p(12.6, 9.8))
        path.closeSubpath()
        return path
    }
}
