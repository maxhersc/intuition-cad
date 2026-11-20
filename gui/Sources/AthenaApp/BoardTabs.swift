import AppKit
import SwiftUI

// MARK: - The board window's tabs
//
// A project's boards as browser tabs along the top of the board window, drawn
// as Dia draws its tabs (PROJECT_WORKSPACE.md, 1): the tab on screen is the
// board's own colour and flows into the board below through two outward
// curves at its foot, so tab and board read as one sheet; the others sit on
// the window's colour, tint under the pointer and show their x only then.
// Drag a tab to move it, double-click it to rename it, x to close it (the
// board stays in the project: the list at the end and `@` still reach it),
// and right-click for Rename, Close and Delete. Tabs are for boards only,
// never chats.
//
// The window has no title bar of its own (`.hiddenTitleBar`): this strip is
// the top of the window, the traffic lights sit in it (`TrafficLights`), and
// the empty part of it moves the window.

/// The tab on screen: rounded on top, and at its foot two curves that turn
/// outward into the board, so the colour is continuous.
nonisolated struct BoardTabShape: Shape {
    /// The radius of the top corners.
    var corner: CGFloat = 9
    /// The radius of the curves at the foot.
    var foot: CGFloat = 8

    func path(in rect: CGRect) -> Path {
        var p = Path()
        let left = rect.minX + foot, right = rect.maxX - foot
        p.move(to: CGPoint(x: rect.minX, y: rect.maxY))
        p.addArc(center: CGPoint(x: rect.minX, y: rect.maxY - foot), radius: foot,
                 startAngle: .degrees(90), endAngle: .degrees(0), clockwise: true)
        p.addLine(to: CGPoint(x: left, y: rect.minY + corner))
        p.addArc(center: CGPoint(x: left + corner, y: rect.minY + corner), radius: corner,
                 startAngle: .degrees(180), endAngle: .degrees(270), clockwise: false)
        p.addLine(to: CGPoint(x: right - corner, y: rect.minY))
        p.addArc(center: CGPoint(x: right - corner, y: rect.minY + corner), radius: corner,
                 startAngle: .degrees(270), endAngle: .degrees(0), clockwise: false)
        p.addLine(to: CGPoint(x: right, y: rect.maxY - foot))
        p.addArc(center: CGPoint(x: rect.maxX, y: rect.maxY - foot), radius: foot,
                 startAngle: .degrees(180), endAngle: .degrees(90), clockwise: true)
        p.closeSubpath()
        return p
    }
}

/// Where a dragged tab lands: the slot its middle is over. Pure, so the rule
/// is tested without a window.
nonisolated enum TabDrop {
    static func index(from: Int, offset: CGFloat, width: CGFloat, count: Int) -> Int {
        guard width > 0, count > 0 else { return from }
        let moved = Int((offset / width).rounded())
        return max(0, min(count - 1, from + moved))
    }

    /// How far tab *at* moves aside while tab *from* is dragged to *to*.
    static func shift(at: Int, from: Int, to: Int, width: CGFloat) -> CGFloat {
        if from < to, at > from, at <= to { return -width }
        if from > to, at >= to, at < from { return width }
        return 0
    }

    /// The width each tab gets: shared out, between the narrowest a title
    /// can still be read in and the widest a browser's tab is.
    static func width(available: CGFloat, count: Int, minimum: CGFloat = 96, maximum: CGFloat = 220) -> CGFloat {
        guard count > 0 else { return maximum }
        return max(minimum, min(maximum, (available / CGFloat(count)).rounded(.down)))
    }
}

struct BoardTabStrip<Trailing: View>: View {
    let target: BoardTarget
    let select: (Int) -> Void
    let add: () -> Void
    let close: (Int) -> Void
    let delete: (Int) -> Void
    @ViewBuilder var trailing: () -> Trailing
    @Environment(AppModel.self) private var model
    @State private var hovered: Int?
    @State private var renaming: Int?
    @State private var dragging: Int?
    @State private var dragOffset: CGFloat = 0
    @State private var confirmDelete: Int?

    /// The strip's height, and the room left at its leading end for the
    /// traffic lights.
    static var height: CGFloat { 44 }
    static var lightsRoom: CGFloat { 84 }
    static var tabHeight: CGFloat { 34 }

    private var tabs: [BoardTab] { model.boardTabs(for: target) }
    private var all: [BoardTab] { model.allBoardTabs(for: target) }

    var body: some View {
        HStack(spacing: 0) {
            Color.clear.frame(width: Self.lightsRoom)
            GeometryReader { proxy in
                let width = TabDrop.width(available: proxy.size.width - 40, count: tabs.count)
                HStack(spacing: 0) {
                    ZStack(alignment: .leading) {
                        ForEach(Array(tabs.enumerated()), id: \.element.id) { index, tab in
                            tabView(tab, index: index, width: width)
                        }
                    }
                    .frame(width: width * CGFloat(tabs.count), alignment: .leading)
                    Button(action: add) {
                        Image(systemName: "plus")
                            .font(.system(size: 12, weight: .semibold))
                            .foregroundStyle(.secondary)
                            .frame(width: 28, height: 28)
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(TabIconButtonStyle())
                    .padding(.leading, 4)
                    .help("New board\(model.shortcuts.hint(.boardNewTab))")
                    .shortcut(.boardNewTab, in: model.shortcuts)
                    .accessibilityLabel("New board")
                    Spacer(minLength: 0)
                }
                .frame(height: proxy.size.height, alignment: .bottom)
            }
            boardList
            trailing()
                .padding(.trailing, 10)
        }
        .frame(height: Self.height)
        .background(Ground.window.gesture(WindowDragGesture()).onTapGesture(count: 2) {
            NSApp.keyWindow?.performZoom(nil)
        })
        .confirmationDialog(confirmDelete.flatMap { n in all.first { $0.number == n }.map { "Delete \($0.title)?" } } ?? "",
                            isPresented: Binding(get: { confirmDelete != nil }, set: { if !$0 { confirmDelete = nil } })) {
            Button("Delete Board", role: .destructive) {
                if let n = confirmDelete { delete(n) }
                confirmDelete = nil
            }
        } message: {
            Text("The board is removed from the project. Chats that @ it will no longer find it. This cannot be undone.")
        }
    }

    // MARK: one tab

    @ViewBuilder
    private func tabView(_ tab: BoardTab, index: Int, width: CGFloat) -> some View {
        let isDragged = dragging == tab.number
        let from = tabs.firstIndex { $0.number == dragging } ?? 0
        let to = TabDrop.index(from: from, offset: dragOffset, width: width, count: tabs.count)
        let shift = dragging == nil || isDragged ? 0 : TabDrop.shift(at: index, from: from, to: to, width: width)
        let neighbourActive = index + 1 < tabs.count && tabs[index + 1].isActive
        BoardTabView(tab: tab, hovered: hovered == tab.number, renaming: renaming == tab.number,
                     separator: !tab.isActive && !neighbourActive && hovered != tab.number
                        && index + 1 < tabs.count && hovered != tabs[index + 1].number,
                     select: { select(tab.number) },
                     close: { close(tab.number) },
                     startRename: { renaming = tab.number },
                     rename: { name in
                         model.renameBoard(tab.number, to: name, for: target)
                         renaming = nil
                     },
                     cancelRename: { renaming = nil })
            .frame(width: width, height: Self.tabHeight)
            .offset(x: CGFloat(index) * width + (isDragged ? dragOffset : shift))
            .zIndex(isDragged ? 2 : tab.isActive ? 1 : 0)
            .animation(dragging == nil ? nil : .smooth(duration: 0.18), value: shift)
            .onHover { inside in
                if inside { hovered = tab.number } else if hovered == tab.number { hovered = nil }
            }
            .gesture(DragGesture(minimumDistance: 4)
                .onChanged { value in
                    if dragging == nil { dragging = tab.number; select(tab.number) }
                    dragOffset = value.translation.width
                }
                .onEnded { _ in
                    let landed = TabDrop.index(from: index, offset: dragOffset, width: width, count: tabs.count)
                    withAnimation(.smooth(duration: 0.18)) {
                        model.moveTab(tab.number, to: landed, for: target)
                        dragging = nil
                        dragOffset = 0
                    }
                })
            .contextMenu {
                Button("Rename") { renaming = tab.number }
                Button("Close Tab") { close(tab.number) }
                Divider()
                Button("Delete Board…", role: .destructive) { confirmDelete = tab.number }
            }
    }

    /// Every board of the project, the closed ones too: the way back to a tab
    /// that was closed.
    private var boardList: some View {
        Menu {
            Section("Boards in this project") {
                ForEach(all) { tab in
                    Button {
                        select(tab.number)
                    } label: {
                        if tab.isActive { Label(tab.title, systemImage: "checkmark") }
                        else if tab.isOpen { Text(tab.title) }
                        else { Label(tab.title, systemImage: "eye.slash") }
                    }
                }
            }
            Divider()
            Button("New Board", action: add)
        } label: {
            Image(systemName: "chevron.down")
                .font(.system(size: 11, weight: .semibold))
                .foregroundStyle(.secondary)
        }
        .menuStyle(.borderlessButton)
        .menuIndicator(.hidden)
        .fixedSize()
        .padding(.horizontal, 8)
        .help("All boards in this project, closed ones too")
        .accessibilityLabel("All boards")
    }
}

/// One tab: its title, double-click to rename, an x under the pointer.
struct BoardTabView: View {
    let tab: BoardTab
    let hovered: Bool
    let renaming: Bool
    let separator: Bool
    let select: () -> Void
    let close: () -> Void
    let startRename: () -> Void
    let rename: (String) -> Void
    let cancelRename: () -> Void
    @State private var draft = ""
    @FocusState private var focused: Bool

    /// The board's own colour (`BoardSurface.paint` fills with it), so the
    /// tab on screen and the board are one sheet.
    static var paper: Color { Color(nsColor: .textBackgroundColor) }

    var body: some View {
        ZStack {
            if tab.isActive {
                BoardTabShape()
                    .fill(Self.paper)
                    .padding(.horizontal, -8)   // the foot curves reach past the tab
                    .shadow(color: .black.opacity(0.08), radius: 1.5, y: -0.5)
            } else if hovered {
                RoundedRectangle(cornerRadius: 8, style: .continuous)
                    .fill(Color.primary.opacity(0.07))
                    .padding(.horizontal, 2)
                    .padding(.bottom, 4)
            }
            HStack(spacing: 6) {
                Image(systemName: "scribble.variable")
                    .font(.system(size: 11, weight: .medium))
                    .foregroundStyle(tab.isActive ? .primary : .secondary)
                if renaming {
                    TextField("Board name", text: $draft)
                        .textFieldStyle(.plain)
                        .focused($focused)
                        .onAppear { draft = tab.title; focused = true }
                        .onSubmit { rename(draft) }
                        .onExitCommand(perform: cancelRename)
                        .onChange(of: focused) { _, now in if !now { rename(draft) } }
                        .accessibilityLabel("Board name")
                } else {
                    Text(tab.title)
                        .lineLimit(1)
                        .truncationMode(.tail)
                        .foregroundStyle(tab.isActive ? .primary : .secondary)
                }
                Spacer(minLength: 0)
                if hovered && !renaming {
                    Button(action: close) {
                        Image(systemName: "xmark")
                            .font(.system(size: 9, weight: .bold))
                            .foregroundStyle(.secondary)
                            .frame(width: 18, height: 18)
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(TabIconButtonStyle(corner: 5))
                    .help("Close tab (⌘W). The board stays in the project.")
                    .accessibilityLabel("Close \(tab.title)")
                }
            }
            .font(.system(size: 13, weight: tab.isActive ? .medium : .regular))
            .padding(.horizontal, 12)
            .padding(.bottom, tab.isActive ? 0 : 4)
        }
        .overlay(alignment: .trailing) {
            if separator {
                Rectangle().fill(Color.primary.opacity(0.14)).frame(width: 1, height: 16).padding(.bottom, 4)
            }
        }
        .contentShape(Rectangle())
        .onTapGesture(perform: select)
        .simultaneousGesture(TapGesture(count: 2).onEnded(startRename))
        .help(tab.isActive ? "Double-click to rename" : tab.title)
        .accessibilityElement(children: .contain)
        .accessibilityLabel(tab.title)
        .accessibilityAddTraits(tab.isActive ? [.isButton, .isSelected] : .isButton)
    }
}

/// A small icon button that tints under the pointer, as the tab strip's are.
struct TabIconButtonStyle: ButtonStyle {
    var corner: CGFloat = 7
    func makeBody(configuration: Configuration) -> some View {
        Hovering { hovering in
            configuration.label
                .background(Color.primary.opacity(configuration.isPressed ? 0.14 : hovering ? 0.08 : 0),
                            in: .rect(cornerRadius: corner, style: .continuous))
        }
    }

    private struct Hovering<Content: View>: View {
        @ViewBuilder var content: (Bool) -> Content
        @State private var hovering = false
        var body: some View { content(hovering).onHover { hovering = $0 } }
    }
}

/// The traffic lights moved down into the tab strip, centred on the tabs as
/// Dia's are. The window has no title bar of its own, so AppKit would put them
/// at the top of a 28 pt bar; this sets them again whenever AppKit lays the
/// title bar out (a resize, full screen and back).
struct TrafficLights: NSViewRepresentable {
    /// Where the buttons' middle goes, from the window's top.
    var centreY: CGFloat
    var leading: CGFloat = 16

    func makeNSView(context: Context) -> NSView { Watcher(centreY: centreY, leading: leading) }
    func updateNSView(_ view: NSView, context: Context) {
        guard let view = view as? Watcher else { return }
        view.centreY = centreY
        view.place()
    }

    final class Watcher: NSView {
        var centreY: CGFloat
        var leading: CGFloat
        private var observers: [NSObjectProtocol] = []

        init(centreY: CGFloat, leading: CGFloat) {
            self.centreY = centreY
            self.leading = leading
            super.init(frame: .zero)
        }

        required init?(coder: NSCoder) { fatalError("not used") }

        override func viewDidMoveToWindow() {
            super.viewDidMoveToWindow()
            observers.forEach(NotificationCenter.default.removeObserver)
            observers = []
            guard let window else { return }
            for name in [NSWindow.didResizeNotification, NSWindow.didExitFullScreenNotification,
                         NSWindow.didBecomeKeyNotification] {
                observers.append(NotificationCenter.default.addObserver(forName: name, object: window, queue: .main) { [weak self] _ in
                    MainActor.assumeIsolated { self?.place() }
                })
            }
            DispatchQueue.main.async { self.place() }
        }

        func place() {
            guard let window, !window.styleMask.contains(.fullScreen),
                  let close = window.standardWindowButton(.closeButton),
                  let bar = close.superview, let container = bar.superview else { return }
            // The title bar's container is made as tall as the strip, so the
            // buttons are not clipped below its usual 28 pt.
            let height = centreY * 2
            var frame = container.frame
            if frame.height != height {
                frame.size.height = height
                frame.origin.y = window.frame.height - height
                container.frame = frame
            }
            if bar.frame.height != height {
                bar.frame = NSRect(x: bar.frame.minX, y: 0, width: bar.frame.width, height: height)
            }
            let kinds: [NSWindow.ButtonType] = [.closeButton, .miniaturizeButton, .zoomButton]
            for (i, kind) in kinds.enumerated() {
                guard let button = window.standardWindowButton(kind) else { continue }
                let size = button.frame.size
                button.setFrameOrigin(NSPoint(x: leading + CGFloat(i) * 20,
                                              y: bar.frame.height - centreY - size.height / 2))
            }
        }

        // The observers are let go in `viewDidMoveToWindow` when the view
        // leaves its window.
    }
}
