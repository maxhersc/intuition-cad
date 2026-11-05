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

/// New design: a page, open at its top right corner where a pencil comes in.
nonisolated struct NewDesignShape: Shape {
    func path(in rect: CGRect) -> Path {
        let p = grid(rect, 16, 16)
        var path = Path()
        // The page.
        path.move(to: p(8.4, 2.2))
        path.addLine(to: p(3.6, 2.2))
        path.addQuadCurve(to: p(1.8, 4.0), control: p(1.8, 2.2))
        path.addLine(to: p(1.8, 12.4))
        path.addQuadCurve(to: p(3.6, 14.2), control: p(1.8, 14.2))
        path.addLine(to: p(12.0, 14.2))
        path.addQuadCurve(to: p(13.8, 12.4), control: p(13.8, 14.2))
        path.addLine(to: p(13.8, 7.6))
        // The pencil: its body, its rounded end, and its point.
        path.move(to: p(7.0, 7.8))
        path.addLine(to: p(12.6, 2.2))
        path.addQuadCurve(to: p(14.2, 3.8), control: p(14.6, 1.8))
        path.addLine(to: p(8.6, 9.4))
        path.addLine(to: p(6.4, 10.0))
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
