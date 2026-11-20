import SwiftUI

/// The Appearance pane: light, dark or the Mac's own setting, and the colours
/// of the background, the text and the message bubbles. A colour left alone is
/// the app's own, and each can be put back by itself.
struct AppearanceSettings: View {
    @Environment(\.settingsQuery) private var query
    private var store: AppearanceStore { AppearanceStore.shared }
    @AppStorage(BoardBackdrop.dotsKey) private var showDots = true
    @AppStorage(PanelStyle.key) private var sidebarUnderWindow = false

    var body: some View {
        SettingsPage(title: SettingsPane.appearance.title) {
            if SettingsIndex.any([.theme], query) {
                SettingsCard(header: "Theme",
                             footer: "System follows the Mac, and changes with it at sunset if the Mac does.") {
                    SettingLine(title: SettingsIndex.theme.title,
                                detail: "Light, dark, or whatever the Mac is set to.") {
                        PillPicker(label: SettingsIndex.theme.title, options: AppearanceMode.allCases,
                                   title: \.title,
                                   selection: Binding(get: { store.mode }, set: { store.mode = $0 }))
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
            if SettingsIndex.any([.sidebarUnderWindow], query) {
                SettingsCard(header: "Window",
                             footer: "Off, the chat is a panel set into the window. On, it runs to the window's edges and the sidebar sits on a layer beneath it, keeping its colour.") {
                    SettingLine(title: SettingsIndex.sidebarUnderWindow.title,
                                detail: "Drop the window-in-a-window frame.") {
                        Toggle(SettingsIndex.sidebarUnderWindow.title, isOn: $sidebarUnderWindow)
                            .labelsHidden()
                            .toggleStyle(.switch)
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


/// A few choices in one soft pill, as the branch pill is: the one chosen is a
/// lighter capsule with the text in full ink, the rest grey words. It slides
/// from one to the next.
struct PillPicker<Value: Hashable & Identifiable>: View {
    let label: String
    let options: [Value]
    let title: KeyPath<Value, String>
    @Binding var selection: Value
    @Namespace private var slide

    var body: some View {
        HStack(spacing: 2) {
            ForEach(options) { option in
                let chosen = option == selection
                Button {
                    withAnimation(.snappy(duration: 0.2)) { selection = option }
                } label: {
                    Text(option[keyPath: title])
                        .font(.system(size: 13, weight: .medium))
                        .foregroundStyle(chosen ? Color.primary : Color.secondary)
                        .padding(.horizontal, 14)
                        .padding(.vertical, 5)
                        .frame(minWidth: 62)
                        .background {
                            if chosen {
                                Capsule()
                                    .fill(Color(nsColor: .textBackgroundColor))
                                    .shadow(color: .black.opacity(0.10), radius: 1.5, y: 0.5)
                                    .matchedGeometryEffect(id: "chosen", in: slide)
                            }
                        }
                        .contentShape(Capsule())
                }
                .buttonStyle(.plain)
                .accessibilityAddTraits(chosen ? .isSelected : [])
            }
        }
        .padding(3)
        .background(Capsule().fill(Color.primary.opacity(0.06)))
        .accessibilityElement(children: .contain)
        .accessibilityLabel(label)
    }
}
