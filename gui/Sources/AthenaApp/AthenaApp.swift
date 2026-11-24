import AppKit
import SwiftUI

/// The size text takes where nothing says otherwise: the system's own 13 pt
/// default plus 2.
let baseFont = Font.system(size: 14)

@main
struct AthenaApp: App {
    @NSApplicationDelegateAdaptor private var delegate: AppDelegate
    @State private var model = AppModel()

    init() {
        // Writing to the pipeline after it has died must be an error the app
        // can report, not a SIGPIPE that kills it.
        signal(SIGPIPE, SIG_IGN)
    }

    var body: some Scene {
        WindowGroup("Intuition CAD", id: "main") {
            ContentView()
                .environment(model)
                .frame(minWidth: 720, minHeight: 520)
                .font(baseFont)
                .appearanceApplied()
                // Codex is monochrome: ink, greys, and colour only where it
                // carries meaning (the +/− counts, a failure, a waiting dot).
                .tint(.primary)
                // No focus ring: it is drawn in the system's accent colour.
                .focusEffectDisabled()
                .onAppear { delegate.model = model }
        }
        .defaultSize(width: 1100, height: 780)
        // A taller title bar, as in Codex's: the design's name large, with
        // its folder, and the actions at the trailing end.
        .windowToolbarStyle(.unified)
        .commands {
            SidebarCommands()
            DesignCommands(model: model)
        }

        // The sketch: the board of one design, notes and views of it, in a
        // window of its own so it can sit beside the conversation, be resized
        // and go full screen.
        WindowGroup("Sketch", id: "board", for: BoardTarget.self) { $target in
            if let value = target {
                BoardWindow(target: Binding(get: { value }, set: { target = $0 }))
                    .environment(model)
                    .font(baseFont)
                    .appearanceApplied()
                    .tint(.primary)
                    .focusEffectDisabled()
            }
        }
        .defaultSize(width: 1180, height: 800)
        // No title bar: the tab strip is the window's top, the traffic lights
        // sit in it (`BoardTabs.swift`).
        .windowStyle(.hiddenTitleBar)

        // A design's conversation in a window of its own, from the sidebar
        // row's "…" menu. Not restored at launch: the sidebar is the way back.
        WindowGroup("Design", id: "design-chat", for: Design.ID.self) { $id in
            if let id {
                DesignChatWindow(id: id)
                    .environment(model)
                    .frame(minWidth: 480, minHeight: 420)
                    .font(baseFont)
                    .appearanceApplied()
                    .tint(.primary)
                    .focusEffectDisabled()
            }
        }
        .defaultSize(width: 760, height: 780)
        .windowToolbarStyle(.unified)
        .restorationBehavior(.disabled)

        // The part in a window of its own: the one instance while it is open
        // (`DesignPlacement`). Never restored by the system at launch: the
        // remembered placement decides, and the main window opens it.
        Window("Part", id: "design") {
            DesignWindowContent().environment(model).font(baseFont).appearanceApplied().tint(.primary).focusEffectDisabled()
        }
        .defaultSize(width: 560, height: 480)
        .restorationBehavior(.disabled)
        // A normal window with a normal title bar: the pane has no header row
        // of its own to hold the window's buttons. Not one that floats above
        // every app: the owner chose that over keeping it on top (2026-11-04).

        Window("Pipeline Log", id: "log") {
            LogView().environment(model).font(baseFont).appearanceApplied().tint(.primary).focusEffectDisabled()
        }
        .defaultSize(width: 760, height: 480)

    }
}

/// Quitting the app ends the pipeline: close its stdin so the bridge stops
/// any run rather than leaving it calling models with nobody watching.
final class AppDelegate: NSObject, NSApplicationDelegate {
    var model: AppModel?

    func applicationWillTerminate(_ notification: Notification) {
        model?.bridge.stop()
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool {
        true
    }
}

/// Every toolbar command is also a menu command (HIG: toolbars can be hidden
/// or customised, so they cannot be the only place a command lives). Every key
/// comes from the registry (`ShortcutStore`), never from a literal here.
struct DesignCommands: Commands {
    @Bindable var model: AppModel
    @Environment(\.openWindow) private var openWindow
    /// Set while a board window is in front: ⌘N is a new view there.
    @FocusedValue(\.newBoardView) private var newBoardView
    /// Set with it: ⌘1 … ⌘9 are that window's tabs, not the sidebar's designs.
    @FocusedValue(\.boardTabsTarget) private var boardTabsTarget

    private var keys: ShortcutStore { model.shortcuts }

    var body: some Commands {
        CommandGroup(replacing: .newItem) {
            Button(newBoardView == nil ? "New Design" : "New Note") {
                if let newBoardView { newBoardView() } else { model.newDesign() }
            }
            .shortcut(.newDesign, in: keys)
        }
        CommandGroup(after: .newItem) {
            Button("New Folder…") {
                NotificationCenter.default.post(name: .newFolder, object: nil)
            }
            .shortcut(.newFolder, in: keys)
            Button("Attach a Photo or File…") {
                NotificationCenter.default.post(name: .attachPhoto, object: nil)
            }
            .shortcut(.attach, in: keys)
            Button("Remove Reference Photo") { model.setAttachment(nil) }
                .shortcut(.removePhoto, in: keys)
                .disabled(model.currentAttachment == nil)
            Button("Open Board") { model.openBoard() }
                .shortcut(.openBoard, in: keys)
            Divider()
            Button("Show Run Folder in Finder") {
                if let dir = model.selected?.runDir {
                    NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: dir)])
                }
            }
            .shortcut(.showRunFolder, in: keys)
            .disabled(model.selected?.runDir == nil)
            Button("Show Git Status") { model.requestCommit() }
                .shortcut(.commit, in: keys)
                .disabled(model.commitProject == nil || model.showProject || model.showSettings)
            Divider()
            Menu("Export") {
                ForEach(ExportFormat.allCases) { format in
                    Button(format.title) { model.exportPart(as: format) }
                        .shortcut(.export(format), in: keys)
                }
            }
            .disabled(!model.canExport)
        }
        CommandMenu("Design") {
            Button(model.busyDesign?.status == .paused ? "Resume" : "Pause") { model.togglePause() }
                .shortcut(.pause, in: keys)
                .disabled(model.busySession == nil)
            Button("Stop") { model.stop() }
                .shortcut(.stop, in: keys)
                .disabled(model.busySession == nil)
            Divider()
            Toggle("Keep Mac Awake During Runs", isOn: $model.keepAwake)
                .shortcut(.keepAwake, in: keys)
            Divider()
            Button("Run a Demo Design") { model.runDemo() }
                .shortcut(.demo, in: keys)
                .disabled(model.busySession != nil)
        }
        // Under "About": check for a new version (UpdaterModel.swift).
        CommandGroup(after: .appInfo) {
            CheckForUpdatesButton()
        }
        // Settings fill the window (`SettingsView`); the system's item opened a
        // window of its own, and ⌘, is still the Mac's key for it.
        CommandGroup(replacing: .appSettings) {
            Button("Settings…") { model.showSettings = true }
                .keyboardShortcut(",")
        }
        // Replaces the system's own Show/Hide Sidebar so there is one item,
        // with the shortcut most Mac apps use; the part's placements follow.
        CommandGroup(replacing: .sidebar) {
            Button(model.sidebarHidden ? "Show Sidebar" : "Hide Sidebar") {
                withAnimation(.smooth) { model.sidebarHidden.toggle() }
            }
            .shortcut(.toggleSidebar, in: keys)
            Button("Git") { model.openProject() }
                .shortcut(.project, in: keys)
            Button("Show or Hide the Part") { model.togglePart(openOwnWindow: { openWindow(id: "design") }) }
                .shortcut(.togglePart, in: keys)
            Divider()
            Menu("Part") {
                ForEach(DesignPlacement.allCases, id: \.self) { placement in
                    Toggle(placement.title, isOn: Binding(
                        get: { model.designPlacement.placement == placement },
                        set: { _ in withAnimation(PlacementState.animation) { model.designPlacement.choose(placement) } }))
                        .shortcut(placement.command, in: keys)
                }
            }
            Toggle("Draw on the Part", isOn: Binding(
                get: { model.drawingOnPart },
                set: { _ in model.toggleDrawingOnPart(stage: model.partStageSize) }))
            .shortcut(.markUp, in: keys)
            .disabled(!model.canDrawOnPart)
            Toggle("Comment on the Part", isOn: Binding(
                get: { model.commentingOnPart },
                set: { _ in model.toggleCommentingOnPart() }))
            .shortcut(.commentOnPart, in: keys)
            .disabled(!model.canCommentOnPart && !model.commentingOnPart)
            Button("Reset the Part's View") { model.resetPartView() }
                .shortcut(.resetPartView, in: keys)
                .disabled(model.selected?.latestMeshPath == nil)
            Divider()
        }
        // The first nine rows of the sidebar, as they are drawn; in a board
        // window, the first nine tabs.
        CommandMenu("Go") {
            if let target = boardTabsTarget {
                // A board window is in front: the same keys pick its tabs.
                let tabs = model.boardTabs(for: target)
                ForEach(Array(tabs.prefix(9).enumerated()), id: \.element.id) { index, tab in
                    Button(tab.title) { model.switchBoard(to: tab.number, for: target) }
                        .shortcut(.goTo(index + 1), in: keys)
                }
            } else {
                let order = model.sidebarOrder
                if order.isEmpty {
                    Text("No designs yet")
                }
                ForEach(Array(order.prefix(9).enumerated()), id: \.element.id) { index, design in
                    Button(design.name) { model.selectDesign(number: index + 1) }
                        .shortcut(.goTo(index + 1), in: keys)
                }
            }
        }
        CommandGroup(replacing: .help) {
            Button("Welcome to Intuition CAD") { model.showWelcome = true }
                .shortcut(.welcome, in: keys)
        }
        CommandGroup(before: .windowArrangement) {
            Button("Pipeline Log") { openWindow(id: "log") }
                .shortcut(.pipelineLog, in: keys)
            Button("Restart Pipeline") { model.startBridge() }
                .shortcut(.restartPipeline, in: keys)
                .disabled(model.busySession != nil)
            Divider()
        }
    }
}
