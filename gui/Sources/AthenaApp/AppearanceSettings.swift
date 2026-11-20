import SwiftUI

/// The Appearance pane: light, dark or the Mac's own setting, and the colours
/// of the background, the text and the message bubbles. A colour left alone is
/// the app's own, and each can be put back by itself.
struct AppearanceSettings: View {
    @Environment(\.settingsQuery) private var query
    private var store: AppearanceStore { AppearanceStore.shared }
    @AppStorage(BoardBackdrop.dotsKey) private var showDots = true

    var body: some View {
        SettingsPage(title: SettingsPane.appearance.title) {
            if SettingsIndex.any([.theme], query) {
                SettingsCard(header: "Theme",
                             footer: "System follows the Mac, and changes with it at sunset if the Mac does.") {
                    SettingLine(title: SettingsIndex.theme.title,
                                detail: "Light, dark, or whatever the Mac is set to.") {
                        Picker(SettingsIndex.theme.title,
                               selection: Binding(get: { store.mode }, set: { store.mode = $0 })) {
                            ForEach(AppearanceMode.allCases) { Text($0.title).tag($0) }
                        }
                        .labelsHidden()
                        .pickerStyle(.segmented)
                        .frame(width: 210)
                    }
                }
            }
            if SettingsIndex.any([.background, .textColor, .bubbleColor], query) {
                SettingsCard(header: "Colours",
                             footer: "Changes apply at once. A colour you have not changed follows the theme.") {
                    if SettingsIndex.matches(.background, query) { row(.background, SettingsIndex.background.title) }
                    if SettingsIndex.matches(.textColor, query) { row(.text, SettingsIndex.textColor.title) }
                    if SettingsIndex.matches(.bubbleColor, query) { row(.bubble, SettingsIndex.bubbleColor.title) }
                }
                if !store.isDefault {
                    HStack {
                        Spacer()
                        Button("Reset Appearance") { store.resetAll() }
                    }
                }
            }
            if SettingsIndex.any([.boardDots], query) {
                SettingsCard(header: "Board") {
                    SettingLine(title: SettingsIndex.boardDots.title,
                                detail: "The faint grid of dots behind the notes and views.") {
                        Toggle(SettingsIndex.boardDots.title, isOn: $showDots)
                            .labelsHidden()
                            .toggleStyle(.switch)
                    }
                }
            }
        }
    }

    private func row(_ color: AppearanceColor, _ title: String) -> some View {
        SettingLine(title: title, detail: color.detail) {
            if store.colors[color] != nil {
                Button("Reset") { store.reset(color) }
            }
            ColorPicker(title,
                        selection: Binding(get: { store.color(color) ?? Self.shown(color) },
                                           set: { store.set(color, to: $0) }),
                        supportsOpacity: false)
                .labelsHidden()
        }
    }

    /// What the picker shows while nothing is chosen: roughly the app's own.
    private static func shown(_ color: AppearanceColor) -> Color {
        switch color {
        case .background: Ground.chat
        case .text: Color.primary
        case .bubble: Color.primary.opacity(0.1)
        }
    }
}
