import AppKit
import SwiftUI

/// The size text takes where nothing says otherwise: the system's own 13 pt
/// default plus 2.
let baseFont = Font.system(size: 15)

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
        WindowGroup("Athena", id: "main") {
            ContentView()
                .environment(model)
                .frame(minWidth: 720, minHeight: 520)
                .font(baseFont)
                // Codex is monochrome: ink, greys, and colour only where it
                // carries meaning (the +/− counts, a failure, a waiting dot).
                .tint(.primary)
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
            }
        }
        .defaultSize(width: 1180, height: 800)
        .windowToolbarStyle(.unified)

        // The part in a window of its own: the one instance while it is open
        // (`DesignPlacement`). Never restored by the system at launch: the
        // remembered placement decides, and the main window opens it.
        Window("Part", id: "design") {
            DesignWindowContent().environment(model).font(baseFont).tint(.primary)
        }
        .defaultSize(width: 560, height: 480)
        .restorationBehavior(.disabled)
        // A normal window with a normal title bar: the pane has no header row
        // of its own to hold the window's buttons. Not one that floats above
        // every app: the owner chose that over keeping it on top (2026-11-04).

        Window("Pipeline Log", id: "log") {
            LogView().environment(model).font(baseFont)
        }
        .defaultSize(width: 760, height: 480)

        Settings {
            SettingsView()
                .environment(model)
                .font(baseFont)
        }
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

    private var keys: ShortcutStore { model.shortcuts }

    var body: some Commands {
        CommandGroup(replacing: .newItem) {
            Button(newBoardView == nil ? "New Design" : "New View") {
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
        // Replaces the system's own Show/Hide Sidebar so there is one item,
        // with the shortcut most Mac apps use; the part's placements follow.
        CommandGroup(replacing: .sidebar) {
            Button(model.sidebarHidden ? "Show Sidebar" : "Hide Sidebar") {
                withAnimation(.smooth) { model.sidebarHidden.toggle() }
            }
            .shortcut(.toggleSidebar, in: keys)
            Button("Library") { model.openLibrary() }
                .shortcut(.library, in: keys)
            Button("Add a Part to the Library…") {
                model.openLibrary()
                model.library.composing = true
            }
            .shortcut(.addLibraryPart, in: keys)
            .disabled(model.library.adding != nil)
            Divider()
            Menu("Part") {
                ForEach(DesignPlacement.allCases, id: \.self) { placement in
                    Toggle(placement.title, isOn: Binding(
                        get: { model.designPlacement.placement == placement },
                        set: { _ in withAnimation(PlacementState.animation) { model.designPlacement.choose(placement) } }))
                        .shortcut(placement.command, in: keys)
                }
            }
            Toggle("Select Faces", isOn: $model.pickingFaces)
                .shortcut(.selectFaces, in: keys)
                .disabled(!model.canPickFaces)
            Toggle("Draw on the Part", isOn: Binding(
                get: { model.drawingOnPart },
                set: { _ in model.toggleDrawingOnPart(stage: model.partStageSize) }))
            .shortcut(.markUp, in: keys)
            .disabled(!model.canDrawOnPart)
            Button("Reset the Part's View") { model.resetPartView() }
                .shortcut(.resetPartView, in: keys)
                .disabled(model.selected?.latestMeshPath == nil)
            Divider()
        }
        // The first nine rows of the sidebar, as they are drawn.
        CommandMenu("Go") {
            let order = model.sidebarOrder
            if order.isEmpty {
                Text("No designs yet")
            }
            ForEach(Array(order.prefix(9).enumerated()), id: \.element.id) { index, design in
                Button(design.name) { model.selectDesign(number: index + 1) }
                    .shortcut(.goTo(index + 1), in: keys)
            }
        }
        CommandGroup(replacing: .help) {
            Button("Welcome to Athena") { model.showWelcome = true }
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
