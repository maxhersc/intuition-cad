import AppKit
import SwiftUI

/// The parts library, filling the window in place of the conversation: every
/// part as a card with its picture, a search across names and sizes, and the
/// + that has Athena research a new one. A card opens beside the grid with
/// the part in 3-D and every number with the page it was read from.
struct LibraryView: View {
    @Environment(AppModel.self) private var model
    @FocusState private var searchFocused: Bool

    var body: some View {
        let store = model.library
        VStack(spacing: 0) {
            header(store)
            if store.adding != nil || store.outcome != nil {
                AddBanner(store: store)
                    .padding(.horizontal, 24)
                    .padding(.bottom, 10)
            }
            HStack(spacing: 0) {
                grid(store)
                if let open = store.openGroup, let group = store.group(open) {
                    Rectangle().fill(Ground.line).frame(width: 1)
                    LibraryDetailView(group: group)
                        .frame(width: 440)
                        .transition(.move(edge: .trailing).combined(with: .opacity))
                }
            }
            .animation(.smooth(duration: 0.25), value: store.openGroup)
        }
        .background(Ground.chat)
        .onAppear { searchFocused = true }
        .sheet(isPresented: Binding(get: { store.composing }, set: { store.composing = $0 })) {
            AddPartSheet { model.addLibraryItem($0) } cancel: { store.composing = false }
        }
    }

    private func header(_ store: LibraryStore) -> some View {
        @Bindable var store = store
        return HStack(spacing: 12) {
            Text("Library").font(.system(size: 22, weight: .semibold))
            Spacer(minLength: 16)
            HStack(spacing: 6) {
                Image(systemName: "magnifyingglass").foregroundStyle(.secondary)
                TextField("Search parts, sizes and standards", text: $store.search)
                    .textFieldStyle(.plain)
                    .focused($searchFocused)
                    .onSubmit {
                        // Return opens the first part found.
                        if let first = store.filtered.first?.groups.first { model.openLibrary(group: first) }
                    }
                if !store.search.isEmpty {
                    Button { store.search = "" } label: {
                        Image(systemName: "xmark.circle.fill").foregroundStyle(.tertiary)
                    }
                    .buttonStyle(.plain)
                    .help("Clear the search")
                }
            }
            .padding(.horizontal, 10)
            .padding(.vertical, 7)
            .frame(width: 320)
            .background(Ground.raised, in: .rect(cornerRadius: 8))
            .overlay(RoundedRectangle(cornerRadius: 8).stroke(Ground.line))
            // One button: each press goes to the next size, and its icon is
            // the size the grid is at now.
            Button {
                withAnimation(.smooth(duration: 0.2)) { store.previewSize = store.previewSize.next }
            } label: {
                Image(systemName: store.previewSize.symbol)
                    .font(.system(size: 14, weight: .medium))
                    .frame(width: 32, height: 32)
                    .background(Ground.raised, in: .rect(cornerRadius: 8))
                    .overlay(RoundedRectangle(cornerRadius: 8).stroke(Ground.line))
                    .contentShape(.rect)
            }
            .buttonStyle(.plain)
            .help("\(store.previewSize.title) previews: click for \(store.previewSize.next.title.lowercased())")
            .accessibilityLabel("Preview size")
            .accessibilityValue(store.previewSize.title)
            Button { store.composing = true } label: {
                Image(systemName: "plus")
                    .font(.system(size: 15, weight: .medium))
                    .frame(width: 32, height: 32)
                    .background(Ground.raised, in: .rect(cornerRadius: 8))
                    .overlay(RoundedRectangle(cornerRadius: 8).stroke(Ground.line))
                    .contentShape(.rect)
            }
            .buttonStyle(.plain)
            .help("Add a part: Athena looks it up and records each number with its source. Or type /part and a name in any message box.")
            .accessibilityLabel("Add a part")
            .disabled(store.adding != nil)
        }
        .padding(.horizontal, 24)
        .padding(.top, 18)
        .padding(.bottom, 14)
    }

    private func grid(_ store: LibraryStore) -> some View {
        let shown = store.filtered
        return ScrollView {
            if store.loaded && shown.isEmpty {
                VStack(spacing: 10) {
                    Text("No part matches \u{201C}\(store.search)\u{201D}.")
                        .foregroundStyle(.secondary)
                    Button("Add \u{201C}\(store.search)\u{201D} with Athena") {
                        model.addLibraryItem(store.search)
                    }
                    .disabled(store.adding != nil)
                }
                .frame(maxWidth: .infinity)
                .padding(.top, 60)
            }
            LazyVStack(alignment: .leading, spacing: 22, pinnedViews: [.sectionHeaders]) {
                ForEach(shown) { category in
                    Section {
                        let size = store.previewSize
                        LazyVGrid(columns: [GridItem(.adaptive(minimum: size.cardWidth,
                                                               maximum: size.cardWidth * 1.3), spacing: 12)],
                                  alignment: .leading, spacing: 12) {
                            ForEach(category.groups) { group in
                                LibraryCard(group: group, open: store.openGroup == group.id,
                                            side: size.pictureSide)
                            }
                        }
                    } header: {
                        Text(category.label)
                            .font(.system(size: 13, weight: .semibold))
                            .foregroundStyle(.secondary)
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .padding(.vertical, 6)
                            // Solid behind the name, then a fade below it, so cards
                            // scrolling up under a pinned name dissolve instead of
                            // being cut off along a line.
                            .background(alignment: .top) {
                                VStack(spacing: 0) {
                                    Ground.chat
                                    LinearGradient(colors: [Ground.chat, Ground.chat.opacity(0)],
                                                   startPoint: .top, endPoint: .bottom)
                                        .frame(height: 14)
                                }
                            }
                    }
                }
            }
            .padding(.horizontal, 24)
            .padding(.bottom, 24)
        }
        .frame(maxWidth: .infinity)
    }
}

/// One kind of part: its picture, its name and how many sizes it comes in.
struct LibraryCard: View {
    @Environment(AppModel.self) private var model
    let group: LibraryGroup
    let open: Bool
    var side: CGFloat = LibraryPreviewSize.medium.pictureSide
    @State private var hovering = false

    var body: some View {
        let shown = group.standard
        let starred = model.library.isStarred(group)
        Button { model.openLibrary(group: group) } label: {
            VStack(alignment: .leading, spacing: 8) {
                LibraryPicture(item: shown, side: side)
                    .frame(maxWidth: .infinity)
                    .frame(height: side)
                VStack(alignment: .leading, spacing: 3) {
                    // Two lines kept for every title and one for the line
                    // under it, so every card in a row is the same height.
                    Text(group.title)
                        .font(.system(size: 13, weight: .medium))
                        .lineLimit(2, reservesSpace: true)
                        .multilineTextAlignment(.leading)
                        .frame(maxWidth: .infinity, alignment: .leading)
                    HStack(spacing: 6) {
                        if group.sized {
                            Text("\(group.items.count) sizes")
                        } else if shown.proposed {
                            Text("Name only")
                        } else {
                            Text(shown.solid ? "One size" : "Numbers only")
                        }
                        if group.mine { Badge(text: "Yours") }
                    }
                    .font(.caption)
                    .foregroundStyle(.secondary)
                }
            }
            .padding(10)
            .background(open ? Color.accentColor.opacity(0.14)
                             : (hovering ? Ground.raised.opacity(0.9) : Ground.raised.opacity(0.55)),
                        in: .rect(cornerRadius: 10))
            .overlay(RoundedRectangle(cornerRadius: 10).stroke(open ? Color.accentColor.opacity(0.5) : Ground.line))
            .contentShape(.rect)
        }
        .buttonStyle(.plain)
        // The star, in the picture's top right corner: laid over the card,
        // not inside it, so pressing it stars the part instead of opening it.
        .overlay(alignment: .topTrailing) {
            Button { model.library.toggleStar(group) } label: {
                Image(systemName: starred ? "star.fill" : "star")
                    .font(.system(size: 14, weight: .medium))
                    .foregroundStyle(starred ? Color.yellow : Color.secondary)
                    .frame(width: 28, height: 28)
                    .contentShape(.rect)
            }
            .buttonStyle(.plain)
            .padding(4)
            .opacity(starred || hovering ? 1 : 0.35)
            .help(starred ? "Remove from Starred" : "Add to Starred")
            .accessibilityLabel(starred ? "Remove \(group.title) from Starred" : "Add \(group.title) to Starred")
        }
        .onHover { hovering = $0 }
        .accessibilityLabel(group.title + (group.sized ? ", \(group.items.count) sizes" : "")
                            + (starred ? ", starred" : ""))
    }
}

/// A small picture of an entry: its solid, or a plain mark for a part the
/// library has numbers for but no solid.
struct LibraryPicture: View {
    @Environment(AppModel.self) private var model
    let item: LibraryItem
    let side: CGFloat

    @State private var image: NSImage?

    var body: some View {
        let store = model.library
        let path = store.meshes[item.id]
        Group {
            if let image = image ?? path.flatMap({ store.drawnThumbnail(path: $0, side: side) }) {
                Image(nsImage: image)
                    .resizable()
                    .interpolation(.high)
                    .aspectRatio(contentMode: .fit)
            } else if item.solid && store.meshProblems[item.id] == nil {
                ProgressView().controlSize(.small)
            } else {
                Image(systemName: "ruler")
                    .font(.system(size: side * 0.24, weight: .light))
                    .foregroundStyle(.tertiary)
                    .help(item.solid ? (store.meshProblems[item.id] ?? "") : "Numbers only: no 3-D model in the library yet")
            }
        }
        .frame(width: side, height: side)
        .onAppear { if item.solid { model.requestLibraryMesh(item.id) } }
        .onChange(of: item.id) { if item.solid { model.requestLibraryMesh(item.id) } }
        // Drawn off the page's own pass: a card shows its spinner until its
        // picture is ready, and the next launch reads it from disk.
        .task(id: "\(path ?? "")@\(Int(side))") {
            image = nil
            if let path { image = await store.thumbnailSoon(path: path, side: side) }
        }
    }
}

private struct Badge: View {
    let text: String
    var body: some View {
        Text(text)
            .font(.system(size: 10, weight: .semibold))
            .padding(.horizontal, 5)
            .padding(.vertical, 1)
            .background(Color.accentColor.opacity(0.18), in: .capsule)
            .foregroundStyle(Color.accentColor)
    }
}

/// One kind of part, opened: its sizes, the part in 3-D, and every number
/// with where it came from.
struct LibraryDetailView: View {
    @Environment(AppModel.self) private var model
    let group: LibraryGroup

    var body: some View {
        let store = model.library
        let chosen = group.items.first { $0.id == store.openItem } ?? group.standard
        let detail = store.details[chosen.id]
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                HStack(alignment: .top) {
                    VStack(alignment: .leading, spacing: 4) {
                        Text(detail?.name ?? chosen.name)
                            .font(.system(size: 17, weight: .semibold))
                            .textSelection(.enabled)
                        HStack(spacing: 6) {
                            if let detail { Text(detail.categoryLabel) }
                            if chosen.mine { Badge(text: "Yours") }
                        }
                        .font(.callout)
                        .foregroundStyle(.secondary)
                    }
                    Spacer()
                    Button { store.openGroup = nil; store.openItem = nil } label: {
                        Image(systemName: "xmark").font(.system(size: 12, weight: .semibold))
                    }
                    .buttonStyle(.plain)
                    .foregroundStyle(.secondary)
                    .help("Close")
                    .keyboardShortcut(.cancelAction)
                }

                if group.sized { sizes(store, chosen: chosen) }

                preview(store, chosen: chosen, detail: detail)

                if let detail {
                    numbers(detail)
                    if !detail.interfaces.isEmpty {
                        section("Where it attaches") {
                            ForEach(detail.interfaces, id: \.self) { Text($0).font(.callout) }
                        }
                    }
                    if !detail.notes.isEmpty {
                        section("Notes") { Text(detail.notes).font(.callout).textSelection(.enabled) }
                    }
                    if !detail.sources.isEmpty {
                        section("Sources") {
                            ForEach(detail.sources) { source in SourceLine(source: source) }
                        }
                    }
                    section("Which one") {
                        Text(detail.revision).font(.callout).foregroundStyle(.secondary).textSelection(.enabled)
                        if !detail.aliases.isEmpty {
                            Text("Also called " + detail.aliases.joined(separator: ", "))
                                .font(.callout).foregroundStyle(.secondary)
                        }
                    }
                } else {
                    ProgressView().frame(maxWidth: .infinity)
                }
            }
            .padding(20)
        }
        .background(Ground.chat)
        .onAppear { model.loadLibraryItem(chosen.id) }
        .onChange(of: chosen.id) { model.loadLibraryItem(chosen.id) }
    }

    private func sizes(_ store: LibraryStore, chosen: LibraryItem) -> some View {
        let binding = Binding<String>(get: { chosen.id }, set: { id in
            store.openItem = id
            model.loadLibraryItem(id)
        })
        return HStack(spacing: 8) {
            Text("Size").foregroundStyle(.secondary)
            if group.items.count <= 5 {
                Picker("Size", selection: binding) {
                    ForEach(group.items) { Text($0.label).tag($0.id) }
                }
                .pickerStyle(.segmented)
                .labelsHidden()
            } else {
                Picker("Size", selection: binding) {
                    ForEach(group.items) { Text($0.label).tag($0.id) }
                }
                .labelsHidden()
                .frame(maxWidth: 220)
            }
            Spacer()
        }
    }

    @ViewBuilder
    private func preview(_ store: LibraryStore, chosen: LibraryItem, detail: LibraryDetail?) -> some View {
        if let path = store.meshes[chosen.id] {
            VStack(alignment: .leading, spacing: 4) {
                // On the page's own ground, not the review pictures' paper,
                // which is a white panel in the dark appearance.
                PartView(path: path, passesScroll: true, background: .clear)
                    .frame(height: 260)
                    .background(Ground.raised.opacity(0.6))
                    .clipShape(.rect(cornerRadius: 10))
                    .overlay(RoundedRectangle(cornerRadius: 10).stroke(Ground.line))
                if let length = detail?.previewLengthMM {
                    Text("Shown \(LibraryFormat.number(length)) mm long: the length is chosen where it is used.")
                        .font(.caption).foregroundStyle(.secondary)
                }
            }
        } else if chosen.solid && store.meshProblems[chosen.id] == nil {
            ProgressView("Drawing the part…")
                .frame(maxWidth: .infinity)
                .frame(height: 120)
        } else {
            Text(chosen.solid ? (store.meshProblems[chosen.id] ?? "") :
                 "No 3-D model in the library yet: these are its numbers.")
                .font(.callout)
                .foregroundStyle(.secondary)
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(12)
                .background(Ground.raised.opacity(0.6), in: .rect(cornerRadius: 10))
        }
    }

    private func numbers(_ detail: LibraryDetail) -> some View {
        section("Numbers") {
            if detail.params.isEmpty {
                Text("Known by name only: the library has no numbers for it yet.")
                    .font(.callout).foregroundStyle(.secondary)
            }
            Grid(alignment: .leadingFirstTextBaseline, horizontalSpacing: 12, verticalSpacing: 7) {
                ForEach(detail.params) { p in
                    GridRow {
                        Text(LibraryFormat.name(p.name))
                            .foregroundStyle(.secondary)
                        Text(LibraryFormat.value(p))
                            .monospacedDigit()
                            .textSelection(.enabled)
                        LibraryStatus(param: p)
                    }
                    .font(.callout)
                }
            }
        }
    }

    private func section<Content: View>(_ title: String, @ViewBuilder content: () -> Content) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(title).font(.system(size: 12, weight: .semibold)).foregroundStyle(.secondary)
            content()
        }
    }
}

/// How sure a number is, and the pages it was read from, on hover.
private struct LibraryStatus: View {
    let param: LibraryParam

    var body: some View {
        let text = switch param.status {
        case "verified": "two sources"
        case "single-source": "one source"
        case "measured": "measured"
        default: param.formula != nil ? "worked out" : param.status
        }
        Text(text)
            .font(.caption)
            .foregroundStyle(.tertiary)
            .help(param.sources.map { "\($0.publisher): \($0.title)" }.joined(separator: "\n")
                  + (param.formula.map { "\nWorked out as \($0)" } ?? ""))
    }
}

private struct SourceLine: View {
    let source: LibrarySource

    var body: some View {
        VStack(alignment: .leading, spacing: 1) {
            if let url = URL(string: source.url), url.scheme?.hasPrefix("http") == true {
                Link(destination: url) {
                    Text(source.title.isEmpty ? source.url : source.title)
                        .multilineTextAlignment(.leading)
                        .lineLimit(2)
                }
                .font(.callout)
                .frame(maxWidth: .infinity, alignment: .leading)
            } else {
                Text(source.title).font(.callout)
            }
            Text([source.publisher, source.retrieved.isEmpty ? "" : "read \(source.retrieved)"]
                    .filter { !$0.isEmpty }.joined(separator: ", "))
                .font(.caption)
                .foregroundStyle(.secondary)
        }
    }
}

/// What a new part is being added, step by step, and what became of the last.
private struct AddBanner: View {
    @Environment(AppModel.self) private var model
    let store: LibraryStore

    var body: some View {
        HStack(spacing: 10) {
            if let adding = store.adding {
                ProgressView().controlSize(.small)
                VStack(alignment: .leading, spacing: 1) {
                    Text("Adding \(adding)").font(.callout.weight(.medium))
                    Text(store.progress).font(.caption).foregroundStyle(.secondary)
                }
                Spacer()
                Button("Stop") { model.bridge.send(["cmd": "stop"]) }
                    .controlSize(.small)
            } else if let outcome = store.outcome {
                Image(systemName: outcome.ok ? "checkmark.circle.fill" : "exclamationmark.circle")
                    .foregroundStyle(outcome.ok ? Color.green : Color.orange)
                Text(outcome.text).font(.callout).textSelection(.enabled)
                Spacer()
                Button { store.outcome = nil } label: { Image(systemName: "xmark") }
                    .buttonStyle(.plain)
                    .foregroundStyle(.secondary)
                    .help("Dismiss")
            }
        }
        .padding(10)
        .background(Ground.raised, in: .rect(cornerRadius: 8))
        .overlay(RoundedRectangle(cornerRadius: 8).stroke(Ground.line))
    }
}

/// The + button's question: which part to add.
struct AddPartSheet: View {
    let add: (String) -> Void
    let cancel: () -> Void
    @State private var text = ""
    @FocusState private var focused: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Add a part").font(.headline)
            Text("Name the part, with its maker or standard and size if you know them. Athena looks it up and records each number with the page that states it. Nothing is guessed: a number no page states is left out.")
                .font(.callout)
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
            TextField("608-2RS bearing, Arduino Nano, M4 T-nut…", text: $text)
                .textFieldStyle(.roundedBorder)
                .focused($focused)
                .onSubmit(submit)
            HStack {
                Spacer()
                Button("Cancel", action: cancel).keyboardShortcut(.cancelAction)
                Button("Add", action: submit)
                    .keyboardShortcut(.defaultAction)
                    .disabled(text.trimmingCharacters(in: .whitespaces).isEmpty)
            }
        }
        .padding(20)
        .frame(width: 440)
        .onAppear { focused = true }
    }

    private func submit() {
        let words = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !words.isEmpty else { return }
        add(words)
    }
}

enum LibraryFormat {
    /// `thread_dia` -> "Thread dia".
    static func name(_ raw: String) -> String {
        let spaced = raw.replacingOccurrences(of: "_", with: " ")
        return spaced.prefix(1).uppercased() + spaced.dropFirst()
    }

    static func number(_ value: Double) -> String {
        guard value.isFinite else { return "?" }
        let rounded = (value * 1000).rounded() / 1000
        return rounded == rounded.rounded() ? String(Int(rounded)) : String(rounded)
    }

    /// A deviation with its sign: "+0.02", "-0.18", "+0".
    static func signed(_ value: Double) -> String {
        value < 0 ? number(value) : "+" + number(value)
    }

    /// "5.5 mm", "4 count" as "4", with the tolerance when there is one.
    static func value(_ p: LibraryParam) -> String {
        let unit = p.unit == "count" ? "" : (p.unit == "deg" ? "°" : " " + p.unit)
        var out = number(p.value) + unit
        if let tol = p.tol, tol.count == 2 {
            if tol[0] == -tol[1] {
                out += " ± " + number(tol[1])
            } else {
                out += " (" + signed(tol[0]) + " / " + signed(tol[1]) + ")"
            }
        }
        return out
    }
}
