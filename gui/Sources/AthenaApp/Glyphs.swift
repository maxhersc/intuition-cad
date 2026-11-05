import SwiftUI

// MARK: - Athena's own icons

/// The sidebar's and title bar's icons, drawn here in the folder's manner
/// (`FolderGlyph`): one thin round-capped stroke on a small grid, so they read
/// as one set rather than a mix of SF Symbols' weights.
struct Glyph<S: Shape>: View {
    let shape: S
    var width: CGFloat = 16
    var height: CGFloat = 16

    var body: some View {
        shape
            .stroke(style: StrokeStyle(lineWidth: 1.2, lineCap: .round, lineJoin: .round))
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

/// A window with a column down one side: the sidebar (leading) or the part
/// beside the chat (trailing). The column's side is ruled off and marked with
/// two short lines, its contents.
nonisolated struct SidebarShape: Shape {
    enum Side { case leading, trailing }
    let side: Side

    func path(in rect: CGRect) -> Path {
        let p = grid(rect, 18, 16)
        var path = Path(roundedRect: CGRect(origin: p(1.6, 2.4),
                                            size: CGSize(width: 14.8 / 18 * rect.width,
                                                         height: 11.2 / 16 * rect.height)),
                        cornerRadius: 2.6 / 18 * rect.width, style: .continuous)
        let rule: CGFloat = side == .leading ? 6.6 : 11.4
        path.move(to: p(rule, 2.4))
        path.addLine(to: p(rule, 13.6))
        let (from, to): (CGFloat, CGFloat) = side == .leading ? (3.6, 4.6) : (13.4, 14.4)
        for y in [5.2, 7.4] as [CGFloat] {
            path.move(to: p(from, y))
            path.addLine(to: p(to, y))
        }
        return path
    }
}
