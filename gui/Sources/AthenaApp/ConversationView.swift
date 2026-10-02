import AppKit
import SwiftUI
import UniformTypeIdentifiers

/// The reading size for the conversation column. Measured against Codex's own
/// window: its prose is about 14 pt, while its sidebar and message box are 15.
let readingFont = Font.system(size: 14)

/// How wide the conversation column and the message bar get. Wide, like Codex.
let columnWidth: CGFloat = 1180

/// The neutral card surface Codex uses for everything that is not prose.
struct CardBackground: ViewModifier {
    func body(content: Content) -> some View {
        content.background(.fill.quaternary.opacity(0.6), in: .rect(cornerRadius: 12))
    }
}

extension View {
    func card() -> some View { modifier(CardBackground()) }
}

struct ConversationView: View {
    @Environment(AppModel.self) private var model
    let design: Design
    /// How tall the scroll view is, so the conversation can fill it.
    @State private var viewportHeight: CGFloat = 0

    var body: some View {
        ScrollViewReader { proxy in
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 16) {
                    ForEach(design.items) { item in
                        ItemView(item: item, design: design)
                    }
                    Color.clear.frame(height: 1).id("bottom")
                }
                .font(readingFont)
                .padding(.horizontal, 28)
                .padding(.top, 16)
                .padding(.bottom, 24)
                .frame(maxWidth: columnWidth)
                .frame(maxWidth: .infinity)
                // Never shorter than the window, with the messages starting at
                // the top of it like a page. The system draws a separator where
                // the content starts, so content shorter than the window must
                // still begin at the window's top, under the title. Once it is
                // taller the view follows the newest message at the bottom.
                .frame(minHeight: viewportHeight, alignment: .top)
            }
            .onGeometryChange(for: CGFloat.self, of: { $0.size.height }) { viewportHeight = $0 }
            .defaultScrollAnchor(.bottom)
            .onChange(of: design.items.count) {
                withAnimation { proxy.scrollTo("bottom", anchor: .bottom) }
            }
        }

        // The line between the title and the chat.
        .safeAreaInset(edge: .top, spacing: 0) {
            Divider()
        }
        .safeAreaInset(edge: .bottom, spacing: 0) {
            VStack(spacing: 10) {
                StatusBanner()
                Composer(placeholder: placeholder)
            }
            .padding(.horizontal, 28)
            .padding(.top, 8)
            .padding(.bottom, 18)
            .frame(maxWidth: columnWidth)
            .frame(maxWidth: .infinity)
            .background(Color(nsColor: .textBackgroundColor))
        }
    }

    private var placeholder: String {
        switch design.status {
        // A design exists only once its first prompt has been sent, so from
        // then on the box asks for a change. A pending question is the one
        // exception: the box is answering it.
        case .waiting: "Answer Athena"
        default: "Describe a change"
        }
    }
}

struct ItemView: View {
    @Environment(AppModel.self) private var model
    let item: Item
    let design: Design

    var body: some View {
        switch item.kind {
        case .user:
            UserBubble(text: item.text, image: item.image)
        case .text:
            // Athena's replies are set like what the user types in the
            // message box (17 pt); everything else in the conversation keeps
            // the reading size.
            Text(LocalizedStringKey(item.text))
                .font(.system(size: 17))
                .textSelection(.enabled)
                .lineSpacing(3)
                .frame(maxWidth: .infinity, alignment: .leading)
        case .run:
            if let run = item.run {
                StageCard(run: run, ticking: design.status == .running && run.ended == nil)
            }
        case .render:
            if let mesh = item.mesh, FileManager.default.fileExists(atPath: mesh) {
                PartCard(mesh: mesh, image: item.image)
            } else if let path = item.image {
                RenderCard(path: path, fromKernel: model.cad.isKernel)
            }
        case .question:
            QuestionCard(question: item.text, answered: item.answered)
        case .error:
            ErrorCard(message: item.text)
        case .notice:
            Text(item.text)
                .foregroundStyle(.secondary)
                .textSelection(.enabled)
                .frame(maxWidth: .infinity, alignment: .leading)
        case .log:
            LogCard(text: item.text)
        }
    }
}

// MARK: - Messages

struct UserBubble: View {
    let text: String
    let image: String?

    var body: some View {
        HStack {
            Spacer(minLength: 120)
            VStack(alignment: .trailing, spacing: 6) {
                if let image, let nsImage = NSImage(contentsOfFile: image) {
                    Image(nsImage: nsImage)
                        .resizable()
                        .scaledToFill()
                        .frame(width: 120, height: 90)
                        .clipShape(.rect(cornerRadius: 12))
                }
                // The size it was typed at in the message box.
                Text(text)
                    .font(.system(size: 17))
                    .textSelection(.enabled)
                    .padding(.horizontal, 14)
                    .padding(.vertical, 9)
                    .background(.fill.tertiary, in: .rect(cornerRadius: 18))
            }
        }
    }
}

struct QuestionCard: View {
    let question: String
    let answered: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack {
                Text(answered ? "Athena asked" : "Waiting for your answer")
                    .fontWeight(.medium)
                    .foregroundStyle(answered ? .secondary : .primary)
                Spacer()
                if !answered { Circle().fill(.blue).frame(width: 7, height: 7) }
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 10)
            Divider()
            Text(question)
                .textSelection(.enabled)
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(14)
        }
        .card()
        .accessibilityElement(children: .combine)
    }
}

struct ErrorCard: View {
    let message: String
    @State private var expanded = false

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Image(systemName: "exclamationmark.circle").foregroundStyle(.red)
                Text("The run stopped with an error").fontWeight(.medium)
            }
            Text(message)
                .font(.system(size: 15))
                .foregroundStyle(.secondary)
                .textSelection(.enabled)
                .lineLimit(expanded ? nil : 4)
            if message.split(whereSeparator: \.isNewline).count > 4 {
                Button(expanded ? "Show less" : "Show more") { expanded.toggle() }
                    .buttonStyle(.link)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(14)
        .card()
    }
}

/// A past run's summary.txt: the only record of a run made before the app.
struct LogCard: View {
    let text: String
    @State private var expanded = false

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Button {
                withAnimation(.snappy) { expanded.toggle() }
            } label: {
                HStack {
                    Text("Run summary").fontWeight(.medium)
                    Spacer()
                    // Points right when closed and turns to point down when open.
                    Image(systemName: "chevron.right")
                        .font(.system(size: 12, weight: .semibold))
                        .foregroundStyle(.tertiary)
                        .rotationEffect(.degrees(expanded ? 90 : 0))
                }
                .contentShape(.rect)
                .padding(.horizontal, 14)
                .padding(.vertical, 10)
            }
            .buttonStyle(.plain)
            Collapsible(expanded: expanded) {
                VStack(spacing: 0) {
                    Divider()
                    Text(text)
                        .font(.system(size: 14, design: .monospaced))
                        .textSelection(.enabled)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .padding(14)
                }
            }
        }
        .card()
    }
}

/// A section that opens and closes by animating its HEIGHT, clipped to it, so
/// what is inside can never draw over the row below while it moves. An
/// inserted view appears at its full size at once while its neighbours slide
/// to make room, which is what let a stage's details overlap the next stage.
/// The content is kept laid out at its natural height (to measure it) and
/// hidden from clicks and accessibility while closed.
struct Collapsible<Content: View>: View {
    let expanded: Bool
    @ViewBuilder var content: Content
    @State private var height: CGFloat = 0

    var body: some View {
        content
            .fixedSize(horizontal: false, vertical: true)
            .onGeometryChange(for: CGFloat.self, of: { $0.size.height }) { height = $0 }
            .frame(height: expanded ? height : 0, alignment: .top)
            .clipped()
            .opacity(expanded ? 1 : 0)
            .allowsHitTesting(expanded)
            .accessibilityHidden(!expanded)
    }
}

/// Fusion's render, as Athena's own message on the leading side.
struct RenderCard: View {
    let path: String
    /// The picture came from Athena's own CAD rather than from Fusion.
    var fromKernel = false

    var body: some View {
        HStack {
            VStack(alignment: .leading, spacing: 6) {
                if let image = NSImage(contentsOfFile: path) {
                    Image(nsImage: image)
                        .resizable()
                        .scaledToFit()
                        .frame(maxWidth: 420, maxHeight: 300)
                        .clipShape(.rect(cornerRadius: 12))
                        .card()
                        .onTapGesture(count: 2) { NSWorkspace.shared.open(URL(fileURLWithPath: path)) }
                        .contextMenu {
                            Button("Open in Preview") { NSWorkspace.shared.open(URL(fileURLWithPath: path)) }
                            Button("Show in Finder") {
                                NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: path)])
                            }
                            Button("Copy Image") {
                                NSPasteboard.general.clearContents()
                                NSPasteboard.general.writeObjects([image])
                            }
                        }
                }
                Text(fromKernel ? "Latest picture of the part · double-click to open"
                                : "Latest render from Fusion · double-click to open")
                    .font(.system(size: 14))
                    .foregroundStyle(.secondary)
                    .padding(.leading, 4)
            }
            Spacer(minLength: 80)
        }
        .accessibilityElement(children: .combine)
        .accessibilityLabel("Render of the part")
    }
}

// MARK: - Stages

/// A run as a card, like Codex's "1 file changed" block: a header line with
/// the totals, then one row per pipeline stage.
struct StageCard: View {
    let run: Run
    let ticking: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(spacing: 8) {
                Text(headline).fontWeight(.medium)
                GeometryCounts(added: run.added, removed: run.removed)
                Spacer()
                if ticking {
                    TimelineView(.periodic(from: .now, by: 1)) { _ in
                        Text(clock(run.seconds))
                    }
                    .monospacedDigit()
                    .foregroundStyle(.secondary)
                } else {
                    Text(clock(run.seconds)).monospacedDigit().foregroundStyle(.secondary)
                }
                if let dir = run.dir {
                    Button {
                        NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: dir)])
                    } label: {
                        Image(systemName: "folder")
                    }
                    .buttonStyle(.plain)
                    .foregroundStyle(.secondary)
                    .help("Show this run's log folder in Finder")
                }
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 10)
            if !run.stages.isEmpty {
                Divider()
                VStack(spacing: 0) {
                    ForEach(run.stages) { stage in
                        StageRow(stage: stage, ticking: ticking)
                    }
                }
                .padding(.vertical, 4)
            }
        }
        .card()
    }

    private var headline: String {
        if run.stages.isEmpty { return "Starting…" }
        let n = run.stages.count
        return "\(n) stage\(n == 1 ? "" : "s")"
    }
}

struct StageRow: View {
    let stage: Stage
    let ticking: Bool
    @State private var expanded = false

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(spacing: 10) {
                statusIcon.frame(width: 16)
                Text(stage.name)
                    .fontWeight(stage.status == .running ? .medium : .regular)
                    .frame(width: 104, alignment: .leading)
                Text(summary)
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
                    .truncationMode(.tail)
                Spacer(minLength: 8)
                GeometryCounts(added: stage.added, removed: stage.removed)
                elapsed
                    .monospacedDigit()
                    .foregroundStyle(.secondary)
                    .frame(minWidth: 36, alignment: .trailing)
                disclosure
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 7)
            .contentShape(.rect)
            .onTapGesture { if !stage.details.isEmpty { withAnimation(.snappy) { expanded.toggle() } } }

            Collapsible(expanded: expanded) {
                VStack(alignment: .leading, spacing: 6) {
                    ForEach(stage.details) { detail in
                        DetailRow(detail: detail)
                    }
                }
                .padding(.leading, 30)
                .padding(.trailing, 14)
                .padding(.top, 2)
                .padding(.bottom, 10)
            }
        }
        .accessibilityElement(children: .combine)
    }

    private var summary: String {
        if stage.status == .running, !stage.live.isEmpty { return stage.live }
        return stage.result
    }

    @ViewBuilder private var disclosure: some View {
        if stage.details.isEmpty {
            Color.clear.frame(width: 10)
        } else {
            // Points right when closed and turns to point down when open.
            Image(systemName: "chevron.right")
                .font(.system(size: 12, weight: .semibold))
                .foregroundStyle(.tertiary)
                .rotationEffect(.degrees(expanded ? 90 : 0))
                .frame(width: 10)
        }
    }

    @ViewBuilder private var statusIcon: some View {
        switch stage.status {
        case .done:
            Image(systemName: "checkmark").foregroundStyle(.secondary)
        case .warning:
            Image(systemName: "exclamationmark.triangle").foregroundStyle(.orange)
        case .failed:
            Image(systemName: "xmark").foregroundStyle(.red)
        case .stopped:
            Image(systemName: "stop").foregroundStyle(.secondary)
        case .running:
            if ticking {
                ProgressView().controlSize(.mini)
            } else {
                Image(systemName: "pause").foregroundStyle(.secondary)
            }
        }
    }

    @ViewBuilder private var elapsed: some View {
        if stage.status == .running && ticking {
            TimelineView(.periodic(from: .now, by: 1)) { _ in Text(clock(stage.seconds)) }
        } else {
            Text(clock(stage.seconds))
        }
    }
}

struct DetailRow: View {
    let detail: Detail
    @State private var showCode = false

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                glyph.frame(width: 16, alignment: .trailing)
                if !detail.label.isEmpty {
                    Text(detail.label).font(.system(size: 15, weight: .medium))
                }
                Text(detail.text)
                    .foregroundStyle(detail.mark == .failed ? .primary : .secondary)
                    .textSelection(.enabled)
                if detail.code != nil {
                    Button {
                        showCode.toggle()
                    } label: {
                        Image(systemName: "chevron.left.forwardslash.chevron.right")
                            .font(.system(size: 12))
                    }
                    .buttonStyle(.plain)
                    .foregroundStyle(.tertiary)
                    .help(showCode ? "Hide the script" : "Show the script")
                }
            }
            if showCode, let code = detail.code {
                ScrollView(.horizontal) {
                    Text(code)
                        .font(.system(size: 13.5, design: .monospaced))
                        .textSelection(.enabled)
                        .padding(10)
                }
                .background(Color(nsColor: .textBackgroundColor), in: .rect(cornerRadius: 8))
                .padding(.leading, 24)
            }
        }
    }

    @ViewBuilder private var glyph: some View {
        switch detail.mark {
        case .done:
            Image(systemName: "checkmark").font(.caption.weight(.semibold)).foregroundStyle(.tertiary)
        case .failed:
            Image(systemName: "xmark").font(.caption.weight(.semibold)).foregroundStyle(.red)
        case .issue:
            Image(systemName: "exclamationmark.triangle").font(.caption).foregroundStyle(.orange)
        case .info:
            Image(systemName: "circle.fill").font(.system(size: 4)).foregroundStyle(.tertiary)
        case .step:
            Text("\(detail.number ?? 0).").monospacedDigit().foregroundStyle(.tertiary)
        }
    }
}

/// Codex writes a diff as "+375 −0" in green and red text. The same idea says
/// what a stage did to the geometry: features added, features removed.
struct GeometryCounts: View {
    let added: Int
    let removed: Int

    var body: some View {
        if added > 0 || removed > 0 {
            HStack(spacing: 4) {
                Text("+\(added)").foregroundStyle(.green)
                Text("−\(removed)").foregroundStyle(removed > 0 ? .red : .secondary)
            }
            .monospacedDigit()
            .help("\(added) features added, \(removed) removed")
        }
    }
}

// MARK: - Status

/// The one thing standing between the user and a working run, if anything:
/// the pipeline process, the API key, or Fusion. One banner at a time.
struct StatusBanner: View {
    @Environment(AppModel.self) private var model
    @Environment(\.openSettings) private var openSettings
    @Environment(\.openWindow) private var openWindow
    @State private var confirmInstall = false

    var body: some View {
        if let problem {
            HStack(alignment: .firstTextBaseline, spacing: 10) {
                Image(systemName: problem.symbol).foregroundStyle(.orange)
                VStack(alignment: .leading, spacing: 2) {
                    Text(problem.title).fontWeight(.medium)
                    if !problem.detail.isEmpty {
                        Text(problem.detail).foregroundStyle(.secondary).lineLimit(3)
                    }
                }
                Spacer(minLength: 8)
                actions
            }
            .font(.system(size: 15))
            .padding(12)
            .card()
            .confirmationDialog("Point Fusion's add-in at this folder?", isPresented: $confirmInstall) {
                Button("Install Add-in") { model.installAddin() }
            } message: {
                Text("This replaces the installed Athena Action Runner with the copy in \(model.root). Afterwards, in Fusion choose Utilities > Add-Ins, select Athena Action Runner, then Stop and Run.")
            }
        }
    }

    private struct Problem {
        var kind: Kind
        var symbol: String
        var title: String
        var detail: String
        enum Kind { case bridge, key, addinElsewhere, addinMissing, fusionSilent }
    }

    private var problem: Problem? {
        switch model.bridge.state {
        case .exited(let message):
            return Problem(kind: .bridge, symbol: "exclamationmark.triangle",
                           title: "The pipeline isn't running", detail: message)
        case .stopped:
            return Problem(kind: .bridge, symbol: "exclamationmark.triangle",
                           title: "The pipeline isn't running", detail: "")
        case .starting:
            return nil
        case .running:
            break
        }
        if !model.keyOK {
            return Problem(kind: .key, symbol: "key",
                           title: "Add your NVIDIA API key to run designs",
                           detail: "Get a free key at build.nvidia.com, or try the demo.")
        }
        if !model.fusion.matches {
            if model.fusion.installed {
                return Problem(kind: .addinElsewhere, symbol: "cube",
                               title: "Fusion's add-in is watching another folder",
                               detail: model.fusion.watching.joined(separator: ", "))
            }
            return Problem(kind: .addinMissing, symbol: "cube",
                           title: "The Fusion add-in isn't installed", detail: "")
        }
        if !model.fusion.responded {
            return Problem(kind: .fusionSilent, symbol: "cube",
                           title: "Fusion hasn't answered yet",
                           detail: "Open Fusion, then Utilities > Add-Ins > Athena Action Runner > Run.")
        }
        return nil
    }

    @ViewBuilder private var actions: some View {
        switch problem?.kind {
        case .bridge:
            Button { openWindow(id: "log") } label: { Text("Show Log").font(baseFont) }
            Button { model.startBridge() } label: { Text("Restart").font(baseFont) }
        case .key:
            Button { model.runDemo() } label: { Text("Try the Demo").font(baseFont) }
            Button { openSettings() } label: { Text("Open Settings").font(baseFont) }
        case .addinElsewhere, .addinMissing:
            Button { confirmInstall = true } label: { Text("Point It Here…").font(baseFont) }
        case .fusionSilent:
            Button { model.refreshStatus() } label: { Text("Check Again").font(baseFont) }
        case nil:
            EmptyView()
        }
    }
}

// MARK: - Composer

/// Codex's composer: a large card with the text on top and a row of small
/// controls underneath, ending in a round send button in the ink colour —
/// which turns into a stop button while this design is running.
struct Composer: View {
    @Environment(AppModel.self) private var model
    let placeholder: String
    var minLines = 1
    @State private var draft = ""
    @State private var choosingPhoto = false
    @FocusState private var focused: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            if let notice = model.composerNotice {
                HStack(alignment: .firstTextBaseline) {
                    Text(notice).foregroundStyle(.secondary)
                    Spacer()
                    Button {
                        model.composerNotice = nil
                    } label: {
                        Image(systemName: "xmark")
                    }
                    .buttonStyle(.plain)
                    .foregroundStyle(.tertiary)
                    .help("Dismiss")
                }
                .font(.system(size: 14.5))
            }
            if let photo = model.currentAttachment {
                AttachmentChip(path: photo) { model.setAttachment(nil) }
            }
            TextField(placeholder, text: $draft, axis: .vertical)
                .textFieldStyle(.plain)
                .font(.system(size: 17))
                .lineLimit(minLines...10)
                // About a line and a quarter tall at rest (17 pt text is ~20 pt
                // a line), so the box is not cramped but not two lines either.
                .frame(minHeight: 24, alignment: .topLeading)
                .focused($focused)
                .onSubmit(send)
                .disabled(isWorking)

            HStack(spacing: 14) {
                Button {
                    choosingPhoto = true
                } label: {
                    // Drawn like the send button, in the grey it has when the box
                    // is empty: send is then the one control that lights up.
                    Image(systemName: "plus")
                        .font(.system(size: 13, weight: .bold))
                        .foregroundStyle(Color(nsColor: .textBackgroundColor))
                        .frame(width: 28, height: 28)
                        .background(.tertiary, in: .circle)
                }
                .help("Attach a reference photo (⇧⌘A)")
                .accessibilityLabel("Attach reference photo")

                CADMenu()

                Spacer()

                // The gap to the send button is the 10 pt the send button sits
                // in from the card's edge: the row's 14 less 4.
                ContextRing(design: model.selected)
                    .padding(.trailing, -4)

                if isWorking {
                    Button(action: model.stop) {
                        Image(systemName: "stop.fill")
                            .font(.system(size: 10, weight: .bold))
                            .foregroundStyle(Color(nsColor: .textBackgroundColor))
                            .frame(width: 28, height: 28)
                            .background(.primary, in: .circle)
                    }
                    .help("Stop the run (⌘.)")
                    .accessibilityLabel("Stop")
                } else {
                    Button(action: send) {
                        Image(systemName: "arrow.up")
                            .font(.system(size: 13, weight: .bold))
                            .foregroundStyle(Color(nsColor: .textBackgroundColor))
                            .frame(width: 28, height: 28)
                            .background(draft.isEmpty ? AnyShapeStyle(.tertiary) : AnyShapeStyle(.primary), in: .circle)
                    }
                    // Not `.disabled`: that dims the whole button a second time,
                    // and the + beside it would no longer match. `send()`
                    // ignores an empty draft.
                    .keyboardShortcut(.return, modifiers: .command)
                    .help("Send (↩)")
                    .accessibilityLabel("Send")
                }
            }
            .buttonStyle(.plain)
            .foregroundStyle(.secondary)
            // The text keeps its 16 pt; the buttons sit 10 pt in from the
            // left and right edges, as they do from the bottom, so each
            // corner button is the same distance from both edges it nears.
            .padding(.horizontal, -6)
        }
        .padding(.horizontal, 16)
        .padding(.top, 14)
        .padding(.bottom, 10)
        .background(Color(nsColor: .textBackgroundColor), in: .rect(cornerRadius: 20))
        .overlay(RoundedRectangle(cornerRadius: 20).strokeBorder(.separator, lineWidth: 0.5))
        .shadow(color: .black.opacity(0.06), radius: 12, y: 4)
        .fileImporter(isPresented: $choosingPhoto, allowedContentTypes: [.image]) { result in
            if case .success(let url) = result { model.setAttachment(url.path) }
        }
        .onReceive(NotificationCenter.default.publisher(for: .attachPhoto)) { _ in choosingPhoto = true }
        .onDrop(of: [.fileURL], isTargeted: nil) { providers in
            guard let provider = providers.first else { return false }
            _ = provider.loadObject(ofClass: URL.self) { url, _ in
                guard let url else { return }
                Task { @MainActor in model.setAttachment(url.path) }
            }
            return true
        }
        .onAppear { focused = true }
        // A disabled field gives up focus and nothing hands it back, so after
        // a run (or a question from Athena) there was no caret until a click.
        .onChange(of: isWorking) { _, working in if !working { focused = true } }
        .onChange(of: model.selection) { focused = true }
        // Searching takes the keyboard; closing the search gives it back.
        .onChange(of: model.searchActive) { _, active in focused = !active }
    }

    /// This design is running and not waiting on the user.
    private var isWorking: Bool {
        guard let design = model.selected else { return false }
        return model.busySession == design.id && design.status != .waiting
    }

    private func send() {
        guard !draft.isEmpty else { return }
        model.send(draft)
        draft = ""
    }
}

/// The rows of the CAD picker, wherever it is drawn: the message box, the
/// Design menu and Settings. One view, so a CAD that is not on this Mac reads
/// the same in all three. Handed its rows rather than reading the model from
/// the environment, because the menu bar has no environment to read it from.
struct CADChoices: View {
    let choices: [CADChoice]

    var body: some View {
        ForEach(choices) { choice in
            Text(choice.available ? choice.title : "\(choice.title) (not on this Mac)")
                .tag(choice.id)
        }
    }
}

extension AppModel {
    /// The picker's selection. Setting it only ASKS: the picker moves when
    /// the pipeline answers, so a refused choice never shows as made.
    var cadSelection: Binding<String> {
        Binding(get: { self.cad.backend }, set: { self.chooseCAD($0) })
    }
}

/// Which CAD builds the design, in the message box where the design is
/// asked for: Athena's own, or Fusion. It was only in Settings, where a
/// choice that changes what has to be open before a run was easy to miss.
struct CADMenu: View {
    @Environment(AppModel.self) private var model

    var body: some View {
        Menu {
            Picker("Build designs in", selection: model.cadSelection) {
                CADChoices(choices: model.cad.choices)
            }
            .pickerStyle(.inline)
        } label: {
            HStack(spacing: 5) {
                Image(systemName: model.cad.isKernel ? "cube.fill" : "cube.transparent")
                    .font(.system(size: 12, weight: .semibold))
                Text(model.cad.shortTitle)
                    .font(.system(size: 13.5, weight: .medium))
                Image(systemName: "chevron.down")
                    .font(.system(size: 8.5, weight: .bold))
            }
            .padding(.horizontal, 10)
            .frame(height: 28)
            .background(.fill.tertiary, in: .capsule)
            .contentShape(.capsule)
        }
        .menuStyle(.button)
        .menuIndicator(.hidden)
        .fixedSize()
        .disabled(!model.canChooseCAD)
        .help(model.canChooseCAD
              ? "Designs are built in \(model.cad.title). Click to change."
              : "Stop the run before switching the CAD.")
        .accessibilityLabel("CAD")
        .accessibilityValue(model.cad.title)
    }
}

struct AttachmentChip: View {
    let path: String
    let remove: () -> Void

    var body: some View {
        HStack(spacing: 8) {
            if let image = NSImage(contentsOfFile: path) {
                Image(nsImage: image)
                    .resizable()
                    .scaledToFill()
                    .frame(width: 28, height: 28)
                    .clipShape(.rect(cornerRadius: 6))
            }
            Text(URL(fileURLWithPath: path).lastPathComponent)
                .lineLimit(1)
                .truncationMode(.middle)
            Button(action: remove) {
                Image(systemName: "xmark.circle.fill").foregroundStyle(.tertiary)
            }
            .buttonStyle(.plain)
            .help("Remove the reference photo")
        }
        .font(.system(size: 14.5))
        .padding(.vertical, 4)
        .padding(.horizontal, 6)
        .background(.fill.tertiary, in: .rect(cornerRadius: 8))
    }
}

/// How full the lead agent's context window is, as a ring the size of the send
/// button: a faint track with an arc over it that starts at the top and runs
/// clockwise. Neutral while there is room, orange from three quarters full and
/// red from nine tenths, when the lead is about to lose the start of the
/// conversation. Hover for the numbers.
struct ContextRing: View {
    /// The design the ring is for, or nil on the new-design screen, where the
    /// lead has not been called and the ring is empty.
    let design: Design?

    /// The ring's thickness. The stroke is inset by half of it, so changing this
    /// grows or shrinks the ring inward and its outer diameter stays 28 pt.
    static let lineWidth: CGFloat = 3

    /// The window to measure against until the lead reports its own.
    static let defaultWindow = 128_000

    private var used: Int { design?.contextUsed ?? 0 }
    private var window: Int { design?.contextWindow ?? Self.defaultWindow }
    private var fraction: Double { window > 0 ? min(1, Double(used) / Double(window)) : 0 }

    private var tint: Color {
        fraction >= 0.9 ? .red : fraction >= 0.75 ? .orange : Color.primary.opacity(0.55)
    }

    @State private var showing = false

    var body: some View {
        Button {
            showing.toggle()
        } label: {
            ring
        }
        .buttonStyle(.plain)
        .help("How much of the lead agent's context is used")
        .popover(isPresented: $showing, arrowEdge: .top) {
            ContextReadoutView(readout: readout)
        }
        .accessibilityLabel("Context window")
        .accessibilityValue(readout.spoken)
        .accessibilityHint("Shows the lead agent's token use")
    }

    private var ring: some View {
        ZStack {
            Circle().stroke(Color.primary.opacity(0.12), lineWidth: Self.lineWidth)
            // A sliver is drawn for any use at all, so a lead that has been
            // called never looks like one that has not.
            Circle()
                .trim(from: 0, to: used > 0 ? max(fraction, 0.02) : 0)
                .stroke(tint, style: StrokeStyle(lineWidth: Self.lineWidth, lineCap: .round))
                .rotationEffect(.degrees(-90))
        }
        // The stroke is centred on the circle's edge, so inset by half of it to
        // keep the ring's outer diameter at the send button's 28 pt: a thicker
        // ring therefore grows inward, not outward.
        .padding(Self.lineWidth / 2)
        .frame(width: 28, height: 28)
        .contentShape(.circle)
    }

    /// What the pop-up says; a plain value so the tests can read it.
    var readout: ContextReadout { ContextReadout(design: design) }

    /// 1783 -> "1.8k", 128000 -> "128k".
    static func tokens(_ n: Int) -> String {
        guard n >= 1000 else { return "\(n)" }
        let k = Double(n) / 1000
        return k >= 100 ? "\(Int(k.rounded()))k" : String(format: "%.1fk", k)
    }
}

/// The words in the context pop-up: how full the lead's window is, and what the
/// lead has spent on this design in all.
struct ContextReadout {
    let percent: String        // "23%", "<1%", or "0%"
    let window: String         // "30.0k of 128k tokens"
    let total: String          // "87.2k tokens"
    let estimated: Bool
    let isEmpty: Bool

    init(design: Design?) {
        let used = design?.contextUsed ?? 0
        let window = design?.contextWindow ?? ContextRing.defaultWindow
        let fraction = window > 0 ? min(1, Double(used) / Double(window)) : 0
        isEmpty = used == 0
        percent = used == 0 ? "0%" : fraction < 0.01 ? "<1%" : "\(Int((fraction * 100).rounded()))%"
        self.window = "\(ContextRing.tokens(used)) of \(ContextRing.tokens(window)) tokens"
        total = "\(ContextRing.tokens(design?.leadTokens ?? 0)) tokens"
        estimated = design?.contextEstimated == true
    }

    /// One sentence for VoiceOver.
    var spoken: String {
        isEmpty ? "Empty" : "\(percent) full, \(window), \(total) in total"
    }
}

/// The small pop-up behind the ring: both numbers in one place.
struct ContextReadoutView: View {
    let readout: ContextReadout

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("\(readout.percent) of context used")
                .font(.system(size: 17, weight: .semibold))
            Divider()
            HStack {
                Text("Total used")
                Spacer(minLength: 24)
                Text(readout.total).monospacedDigit()
            }
            if readout.estimated {
                Text("Estimated: the model did not report its own count.")
                    .font(.system(size: 12))
                    .foregroundStyle(.tertiary)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .font(.system(size: 14))
        .padding(16)
        .frame(width: 230)
    }
}

extension Notification.Name {
    static let attachPhoto = Notification.Name("AthenaAttachPhoto")
}

// MARK: - Empty state

/// "What should we build?" — a centred title with the composer pinned to the
/// bottom of the window, the same place it sits once a design is open.
struct NewDesignView: View {
    @Environment(AppModel.self) private var model

    /// "What should we build in Brackets?" once a project is selected.
    private var heading: String {
        guard let project = model.draftProjectValue else { return "What should we build?" }
        return "What should we build in \(project.name)?"
    }

    var body: some View {
        Text(heading)
            .multilineTextAlignment(.center)
            .font(.system(size: 30, weight: .regular))
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .safeAreaInset(edge: .bottom, spacing: 0) {
                VStack(spacing: 10) {
                    StatusBanner()
                    Composer(placeholder: "Describe a part")
                }
                .padding(.horizontal, 28)
                .padding(.top, 8)
                .padding(.bottom, 18)
                .frame(maxWidth: columnWidth)
                .frame(maxWidth: .infinity)
            }
    }
}
