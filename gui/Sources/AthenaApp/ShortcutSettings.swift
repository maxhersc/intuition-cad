import AppKit
import SwiftUI

/// Settings > Shortcuts: every command in the registry, its key, and a way to
/// record another. A click on a key starts recording; the next key pressed
/// with ⌘ or ⌃ is taken, unless macOS or another command already has it, in
/// which case it is refused in words and nothing changes. Esc stops
/// recording, Delete leaves the command with no key.
struct ShortcutSettings: View {
    @Environment(AppModel.self) private var model
    @Environment(\.settingsQuery) private var query
    @State private var recording: AppCommand.ID?
    @State private var message: String?
    @State private var monitor: Any?

    var body: some View {
        SettingsPage(title: SettingsPane.shortcuts.title) {
            ForEach(AppCommand.sections, id: \.self) { section in
                let found = AppCommand.all.filter {
                    $0.section == section && SettingsIndex.matches(SettingsIndex.shortcut($0), query)
                }
                if !found.isEmpty {
                    SettingsCard(header: section) {
                        ForEach(found) { command in row(command) }
                    }
                }
            }
        }
        .safeAreaInset(edge: .bottom, spacing: 0) {
            HStack(spacing: 10) {
                Text(message ?? "Click a shortcut, then press the keys. Esc cancels, Delete clears.")
                    .font(.system(size: 13))
                    .foregroundStyle(message == nil ? AnyShapeStyle(.secondary) : AnyShapeStyle(.orange))
                    .lineLimit(2)
                    .frame(maxWidth: .infinity, alignment: .leading)
                Button("Reset All") {
                    stopRecording()
                    model.shortcuts.resetAll()
                    message = nil
                }
                .disabled(AppCommand.all.allSatisfy { !model.shortcuts.isChanged($0.id) })
            }
            .frame(maxWidth: 620)
            .frame(maxWidth: .infinity)
            .padding(.horizontal, 32)
            .padding(.vertical, 10)
            .background(Ground.chat)
            .overlay(alignment: .top) { Rectangle().fill(Ground.line).frame(height: 1) }
        }
        .onDisappear { stopRecording() }
    }

    private func row(_ command: AppCommand) -> some View {
        let keys = model.shortcuts
        let isRecording = recording == command.id
        return HStack(spacing: 12) {
            Text(command.title)
            Spacer(minLength: 12)
            HStack(spacing: 6) {
                if keys.isChanged(command.id) {
                    Button {
                        if let refusal = keys.reset(command.id), let original = command.defaultCombo {
                            message = ShortcutStore.message(refusal, original)
                        } else {
                            message = nil
                        }
                    } label: { Image(systemName: "arrow.uturn.backward") }
                    .buttonStyle(.borderless)
                    .help("Back to " + (command.defaultCombo?.display ?? "no shortcut"))
                    .accessibilityLabel("Reset \(command.title)")
                }
                Button {
                    isRecording ? stopRecording() : startRecording(command.id)
                } label: {
                    Text(isRecording ? "Type shortcut…" : keys.combo(command.id)?.display ?? "None")
                        .font(.system(size: 13, design: isRecording ? .default : .rounded))
                        .foregroundStyle(isRecording || keys.combo(command.id) == nil ? .secondary : .primary)
                        .frame(minWidth: 92)
                }
                .buttonStyle(.bordered)
                .tint(.primary)
                // Recording is shown by a ring in the ink colour, not the accent.
                .overlay(RoundedRectangle(cornerRadius: 6).strokeBorder(.primary, lineWidth: isRecording ? 1.5 : 0))
                .accessibilityLabel("Shortcut for \(command.title)")
                .accessibilityValue(keys.combo(command.id)?.display ?? "None")
            }
        }
    }

    private func startRecording(_ id: AppCommand.ID) {
        stopRecording()
        recording = id
        message = nil
        monitor = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { event in
            handle(event)
            return nil
        }
    }

    private func stopRecording() {
        if let monitor { NSEvent.removeMonitor(monitor) }
        monitor = nil
        recording = nil
    }

    private func handle(_ event: NSEvent) {
        guard let id = recording else { return }
        let plain = event.modifierFlags.intersection([.command, .control, .option, .shift]).isEmpty
        if plain && event.keyCode == 53 {          // Esc
            stopRecording()
            return
        }
        if plain && (event.keyCode == 51 || event.keyCode == 117) {   // Delete, Forward Delete
            model.shortcuts.set(nil, for: id)
            message = nil
            stopRecording()
            return
        }
        guard let combo = KeyCombo(event: event) else { return }
        if let refusal = model.shortcuts.set(combo, for: id) {
            message = ShortcutStore.message(refusal, combo)
            NSSound.beep()
            return                                 // still recording: try another
        }
        message = nil
        stopRecording()
    }
}
