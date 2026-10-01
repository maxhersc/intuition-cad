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
        .commands {
            SidebarCommands()
            DesignCommands(model: model)
        }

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
/// or customised, so they cannot be the only place a command lives).
struct DesignCommands: Commands {
    @Bindable var model: AppModel
    @Environment(\.openWindow) private var openWindow

    var body: some Commands {
        CommandGroup(replacing: .newItem) {
            Button("New Design") { model.newDesign() }
                .keyboardShortcut("n")
        }
        CommandGroup(after: .newItem) {
            Button("Attach Reference Photo…") {
                NotificationCenter.default.post(name: .attachPhoto, object: nil)
            }
            .keyboardShortcut("a", modifiers: [.command, .shift])
            Button("Remove Reference Photo") { model.setAttachment(nil) }
                .disabled(model.currentAttachment == nil)
            Divider()
            Button("Show Run Folder in Finder") {
                if let dir = model.selected?.runDir {
                    NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: dir)])
                }
            }
            .disabled(model.selected?.runDir == nil)
        }
        CommandMenu("Design") {
            Button(model.busyDesign?.status == .paused ? "Resume" : "Pause") { model.togglePause() }
                .keyboardShortcut("p", modifiers: [.command, .option])
                .disabled(model.busySession == nil)
            Button("Stop") { model.stop() }
                .keyboardShortcut(".")
                .disabled(model.busySession == nil)
            Divider()
            Picker("Models", selection: Binding(
                get: { model.providerName == "local" },
                set: { model.switchProvider(local: $0) })) {
                Text("Cloud Models").tag(false)
                Text("Local Models").tag(true)
            }
            .pickerStyle(.inline)
            .disabled(model.busySession != nil)
            Divider()
            Toggle("Keep Mac Awake During Runs", isOn: $model.keepAwake)
            Divider()
            Button("Run a Demo Design") { model.runDemo() }
                .disabled(model.busySession != nil)
        }
        CommandGroup(replacing: .help) {
            Button("Welcome to Athena") { model.showWelcome = true }
        }
        CommandGroup(before: .windowArrangement) {
            Button("Pipeline Log") { openWindow(id: "log") }
                .keyboardShortcut("l", modifiers: [.command, .option])
            Button("Restart Pipeline") { model.startBridge() }
                .disabled(model.busySession != nil)
            Divider()
        }
    }
}
