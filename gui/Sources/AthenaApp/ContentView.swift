import SwiftUI

struct ContentView: View {
    @Environment(AppModel.self) private var model
    @AppStorage("onboarded") private var onboarded = false
    /// The sidebar's visibility, kept in the model so ⌘B can reach it.
    private var columns: Binding<NavigationSplitViewVisibility> {
        Binding(get: { model.sidebarHidden ? .detailOnly : .all },
                set: { model.sidebarHidden = $0 == .detailOnly })
    }

    var body: some View {
        if !onboarded || model.showWelcome {
            OnboardingView { start in
                withAnimation(.smooth(duration: 0.6)) {
                    onboarded = true
                    model.showWelcome = false
                }
                switch start {
                case .brief(let text):
                    model.newDesign()
                    model.send(text)
                case .demo:
                    model.runDemo()
                case .skip:
                    break
                }
            }
            // Keep the title bar (and its close, minimise and zoom buttons)
            // but let the sky run underneath it.
            .toolbar(removing: .title)
            .toolbarBackgroundVisibility(.hidden, for: .windowToolbar)
            .transition(.opacity)
        } else {
            main.transition(.opacity)
        }
    }

    private var main: some View {
        NavigationSplitView(columnVisibility: columns) {
            SidebarView()
                .navigationSplitViewColumnWidth(min: 240, ideal: 295, max: 400)
                // Our own toggle, drawn without the glass circle the system
                // one sits in (see SidebarToggle), pushed to the sidebar's right
                // edge so it sits in line with the folder button under it. A
                // view laid over the title bar would not do: the toolbar takes
                // the clicks.
                .toolbar(removing: .sidebarToggle)
                .toolbar {
                    // Only while the sidebar is open: hidden, this item would be
                    // pushed into the "more toolbar items" overflow instead.
                    if !model.sidebarHidden {
                        ToolbarSpacer(.flexible)
                        ToolbarItem {
                            // 15.5 pt in from the toolbar's edge puts its centre
                            // over the folder button below, whose left edge is
                            // the ages'.
                            SidebarToggle()
                                .padding(.trailing, 15.5)
                        }
                        .sharedBackgroundVisibility(.hidden)
                    }
                }
        } detail: {
            Group {
                if let design = model.selected {
                    ConversationView(design: design)
                } else {
                    NewDesignView()
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .background(Color(nsColor: .textBackgroundColor))
            .toolbar(removing: .title)
            .toolbar {
                // With the sidebar hidden its own toggle goes with it, so the
                // title bar carries one, between the traffic lights and the
                // design's name, until the sidebar is shown again.
                if model.sidebarHidden {
                    ToolbarItem(placement: .navigation) {
                        SidebarToggle()
                    }
                    .sharedBackgroundVisibility(.hidden)
                }
                DesignToolbar()
            }
        }
    }
}

/// The sidebar toggle as a bare symbol, like Codex's: no bezel, no glass.
struct SidebarToggle: View {
    @Environment(AppModel.self) private var model

    var body: some View {
        Button {
            withAnimation(.smooth) { model.sidebarHidden.toggle() }
        } label: {
            Image(systemName: "sidebar.leading")
                .font(.system(size: 15))
                .foregroundStyle(.secondary)
                .frame(width: 28, height: 24)
                .contentShape(.rect)
        }
        .buttonStyle(.plain)
        .help(model.sidebarHidden ? "Show Sidebar (⌘B)" : "Hide Sidebar (⌘B)")
        .accessibilityLabel(model.sidebarHidden ? "Show Sidebar" : "Hide Sidebar")
    }
}

/// The desktop showing through, blurred: behind-window vibrancy, the classic
/// Mac sidebar material.
struct BehindWindowBlur: NSViewRepresentable {
    var material: NSVisualEffectView.Material = .sidebar

    func makeNSView(context: Context) -> NSVisualEffectView {
        let view = NSVisualEffectView()
        view.material = material
        view.blendingMode = .behindWindow
        view.state = .followsWindowActiveState
        return view
    }

    func updateNSView(_ view: NSVisualEffectView, context: Context) {
        view.material = material
    }
}

/// Title bar as Codex does it: the title, its context in secondary text, and
/// a "…" menu — flat, no glass capsules.
struct DesignToolbar: ToolbarContent {
    @Environment(AppModel.self) private var model

    var body: some ToolbarContent {
        ToolbarItem(placement: .navigation) {
            HStack(spacing: 8) {
                Text(model.selected?.name ?? model.draftProjectValue?.name ?? "New design")
                    .font(.system(size: 15, weight: .semibold))
                    .lineLimit(1)
                if let design = model.selected {
                    Text(design.subtitle)
                        .foregroundStyle(.secondary)
                        .lineLimit(1)
                    Menu {
                        if let dir = design.exportDir {
                            Button("Show Saved Files in Finder") {
                                NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: dir)])
                            }
                        }
                        if let dir = design.runDir {
                            Button("Show Run Folder in Finder") {
                                NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: dir)])
                            }
                        }
                        if !design.imported {
                            Button("Delete Design", role: .destructive) { model.delete(design.id) }
                                .disabled(model.busySession == design.id)
                        }
                    } label: {
                        Image(systemName: "ellipsis")
                    }
                    .menuStyle(.borderlessButton)
                    .menuIndicator(.hidden)
                    .fixedSize()
                    .help("More actions")
                }
            }
            .fixedSize()
        }
        .sharedBackgroundVisibility(.hidden)

        ToolbarSpacer(.flexible)

        if let design = model.selected, model.busySession == design.id {
            ToolbarItem {
                HStack(spacing: 14) {
                    Button {
                        model.togglePause()
                    } label: {
                        Image(systemName: design.status == .paused ? "play" : "pause")
                    }
                    .help(design.status == .paused ? "Resume the run" : "Pause the run")
                    .accessibilityLabel(design.status == .paused ? "Resume" : "Pause")
                    Button {
                        model.stop()
                    } label: {
                        Image(systemName: "stop")
                    }
                    .help("Stop the run (⌘.)")
                    .accessibilityLabel("Stop")
                }
                .buttonStyle(.plain)
                .foregroundStyle(.secondary)
                // The glyphs sit as far in from the window's right edge as they
                // do down from its top (measured: 19.9 pt); the toolbar's own
                // trailing margin is 4 pt short of that.
                .padding(.leading, 6)
                .padding(.trailing, 10)
            }
            .sharedBackgroundVisibility(.hidden)
        }
    }
}

/// The pipeline's stderr — everything it prints that is not the protocol.
struct LogView: View {
    @Environment(AppModel.self) private var model

    var body: some View {
        ScrollViewReader { proxy in
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 0) {
                    ForEach(Array(model.bridge.log.enumerated()), id: \.offset) { _, line in
                        Text(line)
                            .font(.system(size: 13.5, design: .monospaced))
                            .textSelection(.enabled)
                            .frame(maxWidth: .infinity, alignment: .leading)
                    }
                    Color.clear.frame(height: 1).id("end")
                }
                .padding(12)
            }
            .onChange(of: model.bridge.log.count) { proxy.scrollTo("end") }
        }
        .frame(minWidth: 560, minHeight: 320)
        .toolbar {
            Button("Restart Pipeline") { model.startBridge() }
        }
    }
}
