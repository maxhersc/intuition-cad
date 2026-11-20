import AppKit
import Foundation
import Testing
@testable import AthenaApp

/// The Appearance pane's store: the mode, the three colours, what is kept.
struct AppearanceTests {
    static func defaults() -> UserDefaults {
        let name = "athena-appearance-tests-\(UUID().uuidString)"
        let d = UserDefaults(suiteName: name)!
        d.removePersistentDomain(forName: name)
        return d
    }

    @Test func startsOnTheSystemWithNothingChanged() {
        let store = AppearanceStore(defaults: Self.defaults())
        #expect(store.mode == .system)
        #expect(store.isDefault)
        for color in AppearanceColor.allCases { #expect(store.color(color) == nil) }
        #expect(AppearanceMode.system.nsAppearance == nil, "System leaves the appearance to the Mac")
        #expect(AppearanceMode.dark.nsAppearance?.name == .darkAqua)
        #expect(AppearanceMode.light.nsAppearance?.name == .aqua)
    }

    @Test func whatIsChosenIsKeptAndRead() {
        let d = Self.defaults()
        let store = AppearanceStore(defaults: d)
        store.mode = .dark
        store.set(.background, to: .init(nsColor: NSColor(srgbRed: 1, green: 0, blue: 0, alpha: 1)))
        #expect(store.colors[.background] == "#FF0000")
        #expect(!store.isDefault)

        let again = AppearanceStore(defaults: d)
        #expect(again.mode == .dark)
        #expect(again.colors[.background] == "#FF0000")
        #expect(again.colors[.text] == nil, "a colour not changed is still the app's own")
    }

    @Test func resetPutsBackOneOrAll() {
        let store = AppearanceStore(defaults: Self.defaults())
        store.set(.text, to: .init(nsColor: .systemTeal))
        store.set(.bubble, to: .init(nsColor: .systemTeal))
        store.reset(.text)
        #expect(store.colors[.text] == nil && store.colors[.bubble] != nil)
        store.mode = .light
        store.resetAll()
        #expect(store.isDefault)
    }

    @Test func hexRoundTripsAndRefusesJunk() {
        #expect(AppearanceStore.hex(AppearanceStore.parse("#1A2B3C")!) == "#1A2B3C")
        #expect(AppearanceStore.parse("1a2b3c") != nil, "the # is optional")
        for bad in ["", "#12345", "#GGGGGG", "red"] { #expect(AppearanceStore.parse(bad) == nil, "\(bad) is refused") }
        let d = Self.defaults()
        d.set("nonsense", forKey: "appearance.color.text")
        #expect(AppearanceStore(defaults: d).colors[.text] == nil, "a bad stored value is ignored")
    }

    @Test func darkColoursAreToldFromLightOnes() {
        #expect(AppearanceStore.isDark(AppearanceStore.parse("#101010")!))
        #expect(!AppearanceStore.isDark(AppearanceStore.parse("#F0F0F0")!))
    }

    @Test func theAppearancePaneIsFoundAndHasItsRows() {
        #expect(SettingsIndex.panes("dark") == [.appearance])
        #expect(SettingsIndex.results("bubble").map(\.title) == ["Message bubble colour"])
        #expect(Set(SettingsIndex.results("colour").map(\.pane)) == [.appearance])
        #expect(SettingsIndex.results("theme").map(\.title) == ["Theme"])
    }
}
