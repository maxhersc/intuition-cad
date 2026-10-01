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
            }
            .defaultScrollAnchor(.bottom)
            .onChange(of: design.items.count) {
                withAnimation { proxy.scrollTo("bottom", anchor: .bottom) }
            }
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
    let item: Item
    let design: Design

    var body: some View {
        switch item.kind {
        case .user:
            UserBubble(text: item.text, image: item.image)
        case .text:
            Text(LocalizedStringKey(item.text))
                .textSelection(.enabled)
                .lineSpacing(3)
                .frame(maxWidth: .infinity, alignment: .leading)
        case .run:
            if let run = item.run {
                StageCard(run: run, ticking: design.status == .running && run.ended == nil)
            }
        case .render:
            if let path = item.image { RenderCard(path: path) }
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
                Text(text)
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
                    Image(systemName: "chevron.down")
                        .font(.system(size: 12, weight: .semibold))
                        .foregroundStyle(.tertiary)
                        .rotationEffect(.degrees(expanded ? 180 : 0))
                }
                .contentShape(.rect)
                .padding(.horizontal, 14)
                .padding(.vertical, 10)
            }
            .buttonStyle(.plain)
            if expanded {
                Divider()
                Text(text)
                    .font(.system(size: 14, design: .monospaced))
                    .textSelection(.enabled)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(14)
            }
        }
        .card()
    }
}

/// Fusion's render, as Athena's own message on the leading side.
struct RenderCard: View {
    let path: String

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
                Text("Latest render from Fusion · double-click to open")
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

            if expanded {
                VStack(alignment: .leading, spacing: 6) {
                    ForEach(stage.details) { detail in
                        DetailRow(detail: detail)
                    }
                }
                .padding(.leading, 30)
                .padding(.trailing, 14)
                .padding(.top, 2)
                .padding(.bottom, 10)
                .transition(.opacity)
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
            Image(systemName: "chevron.down")
                .font(.system(size: 12, weight: .semibold))
                .foregroundStyle(.tertiary)
                .rotationEffect(.degrees(expanded ? 180 : 0))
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
        if !model.keyOK && model.providerName == "cloud" {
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
                }
                .font(.system(size: 14.5))
            }
            if let photo = model.currentAttachment {
                AttachmentChip(path: photo) { model.setAttachment(nil) }
            }
            TextField(placeholder, text: $draft, axis: .vertical)
                .textFieldStyle(.plain)
                .font(baseFont)
                .lineLimit(minLines...10)
                // About a line and a third tall at rest (15 pt text is ~18 pt
                // a line), so the box is not cramped but not two lines either.
                .frame(minHeight: 24, alignment: .topLeading)
                .focused($focused)
                .onSubmit(send)
                .disabled(isWorking)

            HStack(spacing: 14) {
                Button {
                    choosingPhoto = true
                } label: {
                    Image(systemName: "plus")
                }
                .help("Attach a reference photo (⇧⌘A)")
                .accessibilityLabel("Attach reference photo")

                ProviderMenu()

                Spacer()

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
                    .disabled(draft.isEmpty)
                    .keyboardShortcut(.return, modifiers: .command)
                    .accessibilityLabel("Send")
                }
            }
            .buttonStyle(.plain)
            .foregroundStyle(.secondary)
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

struct ProviderMenu: View {
    @Environment(AppModel.self) private var model

    var body: some View {
        Menu {
            Picker("Models", selection: Binding(
                get: { model.providerName == "local" },
                set: { model.switchProvider(local: $0) })) {
                Label("Cloud · NVIDIA", systemImage: "cloud").tag(false)
                Label("This Mac · Ollama", systemImage: "desktopcomputer").tag(true)
            }
            .pickerStyle(.inline)
            if !model.providerShort.isEmpty {
                Divider()
                Text(model.providerShort)
            }
        } label: {
            HStack(spacing: 3) {
                Text(model.providerName == "local" ? "Local" : "Cloud").font(baseFont)
                Image(systemName: "chevron.down").font(.caption2.weight(.semibold))
            }
        }
        .menuStyle(.button)
        .menuIndicator(.hidden)
        .fixedSize()
        .help(model.providerNotice ?? "Where the models run")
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
