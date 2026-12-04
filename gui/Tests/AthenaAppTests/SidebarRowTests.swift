import AppKit
import Foundation
import SwiftUI
import Testing
@testable import AthenaApp

/// The sidebar's design rows, drawn the way Claude Code draws its chats: the
/// Go key on each row while ⌘ is held, a hover tint lighter than the
/// selection, the age and a "…" only under the pointer, and the chat as far
/// from the part's panel as from the sidebar.
@MainActor
struct SidebarRowTests {
    static func model(_ count: Int) -> AppModel {
        let model = AppModel(live: false)
        let start = Date(timeIntervalSince1970: 1_800_000_000)
        model.designs = (0..<count).map { i in
            var d = Design(name: "Design \(i + 1)")
            d.updated = start.addingTimeInterval(Double(-i) * 60)
            return d
        }
        return model
    }

    static func source(_ name: String) throws -> String {
        try String(contentsOf: ShortcutTests.sources.appendingPathComponent(name), encoding: .utf8)
    }

    // MARK: ⌘ shows the numbers

    @Test func onlyCommandOnItsOwnShowsTheNumbers() {
        #expect(CommandHold.shows(.command))
        #expect(CommandHold.shows([.command, .capsLock]), "caps lock is not another shortcut")
        #expect(!CommandHold.shows([]))
        #expect(!CommandHold.shows([.command, .shift]), "⇧⌘ is the start of another shortcut")
        #expect(!CommandHold.shows([.command, .option]))
        #expect(!CommandHold.shows(.option))
    }

    @Test func theFirstNineRowsShowTheirGoKey() throws {
        let model = Self.model(11)
        let order = model.sidebarOrder
        #expect(order.count == 11)
        for (i, design) in order.enumerated() {
            let key = model.goToKey(design.id)
            if i < 9 {
                #expect(key == "\(i + 1)", "row \(i + 1) shows its number, without the ⌘ being held")
                // The key shown is the key that works.
                model.selectDesign(number: i + 1)
                #expect(model.selection == design.id)
            } else {
                #expect(key == nil, "only nine rows have a key")
            }
        }
    }

    @Test func aGoKeyChangedInSettingsIsTheOneShown() {
        let model = Self.model(3)
        let second = model.sidebarOrder[1].id
        #expect(model.shortcuts.set(KeyCombo("2", [.command, .control]), for: .goTo(2)) == nil)
        #expect(model.goToKey(second) == "⌃2", "the other modifier a changed key needs is still shown")
        model.shortcuts.set(nil, for: .goTo(2))
        #expect(model.goToKey(second) == nil, "a cleared key shows no number")
    }

    @Test func theSidebarWatchesCommandAndForgetsItWhenTheAppGoesBack() throws {
        let sidebar = try Self.source("SidebarView.swift")
        #expect(sidebar.contains("addLocalMonitorForEvents(matching: .flagsChanged)"))
        #expect(sidebar.contains("model.commandHeld = CommandHold.shows(event.modifierFlags)"))
        #expect(sidebar.contains("didResignActiveNotification"), "⌘ released in another app does not leave numbers up")
        #expect(sidebar.contains("number: model.commandHeld ? model.goToKey(design.id) : nil"))
    }

    /// The number sits in a small key-cap box, as in Claude Code.
    @Test func theNumberIsInALittleBox() throws {
        let sidebar = try Self.source("SidebarView.swift")
        let row = try #require(sidebar.range(of: "struct DesignRow"))
        #expect(String(sidebar[row.upperBound...].prefix(3000)).contains("NumberKey(number)"))
        let key = try #require(sidebar.range(of: "struct NumberKey"))
        let body = String(sidebar[key.upperBound...].prefix(1200))
        #expect(body.contains(".strokeBorder(.separator"), "a hairline box")
        #expect(body.contains(".frame(minWidth: 18, minHeight: 18)"), "never narrower than it is tall")
    }

    // MARK: Hover: tint, age and "…"

    /// The sidebar draws its own selection (the list's would be the system's
    /// accent colour), titles sit on the folder names' line, and a click on a
    /// folder's buttons is not a click on the folder.
    @Test func selectionIsNeutralTitlesAlignAndFolderButtonsAreTheirOwn() throws {
        let sidebar = try Self.source("SidebarView.swift")
        #expect(!sidebar.contains("List(selection:"), "no system selection highlight")
        // The row's own tap selects it, unless the design is in a window of its
        // own, which is then brought up instead; the accessibility press does
        // the same as the tap, never a bare selection.
        let rowStart = try #require(sidebar.range(of: "private func row(_ design: Design)"))
        let designRow = String(sidebar[rowStart.upperBound...].prefix(900))
        #expect(designRow.contains(".onTapGesture { open(design) }"))
        #expect(designRow.contains(".accessibilityAction { open(design) }"))
        let openStart = try #require(sidebar.range(of: "private func open(_ design: Design)"))
        let openBody = String(sidebar[openStart.upperBound...].prefix(300))
        #expect(openBody.contains("if model.detached.contains(design.id) { openWindow(id: \"design-chat\", value: design.id) }"))
        #expect(openBody.contains("else { model.selection = design.id }"))
        #expect(!sidebar.contains(".tag(design.id)"))
        #expect(sidebar.contains("row($0).padding(.leading, DesignRowMetrics.nameInset)"), "titles in line with the folder names")
        // Folder (18) + gap (8), less the design row's own 4.
        let folderWidth: CGFloat = 18, gap: CGFloat = 8, rowInset: CGFloat = 4
        #expect(DesignRowMetrics.nameInset == folderWidth + gap - rowInset)
        let project = try #require(sidebar.range(of: "private struct ProjectRow"))
        let body = String(sidebar[project.upperBound...].prefix(2600))
        let tap = try #require(body.range(of: ".onTapGesture(perform: toggle)"))
        let button = try #require(body.range(of: "Button(action: newDesign)"))
        #expect(tap.lowerBound < button.lowerBound, "only the folder and its name fold it, not the buttons after them")
        let chat = try Self.source("ConversationView.swift")
        #expect(!chat.contains("ParameterList(design"), "no parameters above the message box")
    }

    @Test func theAgeAndMenuAreOnlyUnderThePointer() throws {
        let sidebar = try Self.source("SidebarView.swift")
        let row = try #require(sidebar.range(of: "struct DesignRow"))
        let body = String(sidebar[row.upperBound...].prefix(4000))
        let hover = try #require(body.range(of: "} else if hovering {"))
        let age = try #require(body.range(of: "shortAge("))
        let menu = try #require(body.range(of: "Menu { menuItems }"))
        #expect(age.lowerBound > hover.lowerBound, "the age is drawn only while the pointer is over the row")
        #expect(menu.lowerBound > hover.lowerBound)
        #expect(body.contains(".modifier(SidebarRowHighlight(selected: selected, hovering: hovering))"),
                "the selected row has its own neutral tint, and a lighter one under the pointer")
        let tint = try #require(sidebar.range(of: "struct SidebarRowHighlight"))
        let tintBody = String(sidebar[tint.upperBound...].prefix(900))
        #expect(tintBody.contains("if selected || hovering"))
        #expect(tintBody.contains("Color.primary.opacity(selected ? 0.09 : 0.045)"), "grey, never the system accent")
        // New design, Search, Library and the folders answer the pointer as
        // the chats do: the same tint, from the same modifier.
        let nav = try #require(sidebar.range(of: "private struct NavRow"))
        #expect(String(sidebar[nav.upperBound...].prefix(1800))
            .contains(".modifier(SidebarRowHighlight(selected: selected, hovering: hovering))"))
        let folder = try #require(sidebar.range(of: "private struct ProjectRow"))
        #expect(String(sidebar[folder.upperBound...].prefix(2600))
            .contains(".modifier(SidebarRowHighlight(hovering: hovering))"))
        // The "…" and the right-click menu are the same items.
        #expect(sidebar.components(separatedBy: "menuItems(design)").count - 1 == 2)
    }

    /// Each state drawn, light and dark, so they can be looked at: at rest,
    /// under the pointer, selected under the pointer, and with ⌘ held.
    @Test func eachRowStateDraws() throws {
        let model = Self.model(1)
        let design = try #require(model.designs.first)
        for dark in [false, true] {
            let rows = VStack(alignment: .leading, spacing: 6) {
                DesignRow(design: design, working: false) { Button("Rename…") {} }
                DesignRow(design: design, working: false, hovering: true) { Button("Rename…") {} }
                DesignRow(design: design, working: false, selected: true, hovering: true) { Button("Rename…") {} }
                DesignRow(design: design, working: false, number: "1") { Button("Rename…") {} }
                DesignRow(design: design, working: false, pull: DesignPull(["number": 3, "state": "merged"])) { Button("Rename…") {} }
                DesignRow(design: design, working: false, number: "2", pull: DesignPull(["number": 3, "state": "merged"])) { Button("Rename…") {} }
                DesignRow(design: design, working: false, pull: DesignPull(["number": 12, "state": "open"])) { Button("Rename…") {} }
                DesignRow(design: design, working: false, pull: DesignPull(["number": 12, "state": "open", "draft": true])) { Button("Rename…") {} }
                DesignRow(design: design, working: false, pull: DesignPull(["number": 3, "state": "merged"]), hovering: true) { Button("Rename…") {} }
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 10)
            .frame(width: 280)
            // The boxes side by side, to compare.
            let rep = try #require(DesignWindowRenderTests.render(model, as: "sidebar-rows\(dark ? "-dark" : "")",
                                                                  dark: dark, size: CGSize(width: 280, height: 340),
                                                                  root: AnyView(rows)))
            #expect(rep.pixelsWide >= 280)
        }
    }

    // MARK: The title bar, as Claude Code's

    @Test func theTitleBarIsTheNameItsFolderButtonAndExport() throws {
        let content = try Self.source("ContentView.swift")
        let start = try #require(content.range(of: "struct DesignToolbar"))
        let end = try #require(content.range(of: "struct LogView"))
        let toolbar = String(content[start.upperBound..<end.lowerBound])
        #expect(!toolbar.contains("\"ellipsis\""), "no \"…\" in the title bar")
        #expect(!toolbar.contains("subtitle"), "no status beside the name")
        #expect(toolbar.contains(".font(.system(size: 14, weight: .medium))"), "the name, Linear's 14 pt")
        #expect(toolbar.contains("FolderGlyph") && !toolbar.contains("Text(project.name)"), "its folder icon beside it, without the name")
        #expect(!toolbar.contains("Button(\"Open\")"), "no Open capsule: the folder beside the name opens the folder")
        #expect(toolbar.contains("model.openDesignFolder()") && toolbar.contains("arrow.down.to.line"), "the folder button and Export")
        #expect(toolbar.contains("BarIconStyle()") && !toolbar.contains("Text(\"Export\")"), "Export is an icon, no word")
        let app = try Self.source("AthenaApp.swift")
        #expect(app.contains(".windowToolbarStyle(.unified)") && !app.contains(".unifiedCompact"), "a taller bar")
        // What the "…" held is in the sidebar row's menu now.
        let sidebar = try Self.source("SidebarView.swift")
        for item in ["Show Saved Files in Finder", "Show Design File in Finder", "Show Exported File in Finder",
                     "Show Run Folder in Finder", "Delete"] {
            #expect(sidebar.contains("Button(\"\(item)"), "\(item) is still reachable")
        }
    }

    // MARK: The message box sits evenly

    @Test func theMessageBoxIsAsFarFromThePanelAsFromTheSidebar() throws {
        // Left: the sidebar's edge to the box is the chat's leading margin.
        // Right: the box to the panel is the trailing margin plus the grip.
        let left = ChatMargins.side
        let right = ChatMargins.trailing(.side) + CGFloat(PlacementState.inset)
        #expect(left == right)
        for placement in [DesignPlacement.hidden, .full, .window] {
            #expect(ChatMargins.trailing(placement) == ChatMargins.side, "no panel beside: even margins")
        }
        let conversation = try Self.source("ConversationView.swift")
        #expect(!conversation.contains(".padding(.horizontal, 28)"), "every chat margin goes through ChatMargins")
        #expect(conversation.components(separatedBy: "ChatMargins.trailing(model.designPlacement.placement)").count - 1 == 3)
    }
}
