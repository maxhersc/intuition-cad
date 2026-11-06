import AppKit
import SwiftUI
import UniformTypeIdentifiers

/// The reading size for the conversation column. Measured against Codex's own
/// window: its prose is about 14 pt, while its sidebar and message box are 15.
let readingFont = Font.system(size: 14)

/// How wide the conversation column and the message bar get. Wide, like Codex.
let columnWidth: CGFloat = 1180

/// The chat's side margins. 28 pt each side; with the part beside the chat
/// the trailing one gives up the width of the grip between them, so the
/// message box sits as far from the part's panel as from the sidebar.
enum ChatMargins {
    static let side: CGFloat = 28

    static func trailing(_ placement: DesignPlacement) -> CGFloat {
        placement == .side ? side - CGFloat(PlacementState.inset) : side
    }
}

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
                    if showsThinking {
                        ThinkingRow()
                    }
                    Color.clear.frame(height: 1).id("bottom")
                }
                .font(readingFont)
                .padding(.leading, ChatMargins.side)
                .padding(.trailing, ChatMargins.trailing(model.designPlacement.placement))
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
            // The title bar turns to glass while messages are under it.
            .chatEdge()
            .onGeometryChange(for: CGFloat.self, of: { $0.size.height }) { viewportHeight = $0 }
            .defaultScrollAnchor(.bottom)
            .onChange(of: design.items.count) {
                withAnimation { proxy.scrollTo("bottom", anchor: .bottom) }
            }
            .onChange(of: showsThinking) { _, shown in
                if shown { withAnimation { proxy.scrollTo("bottom", anchor: .bottom) } }
            }
        }

        .safeAreaInset(edge: .bottom, spacing: 0) {
            VStack(spacing: 10) {
                StatusBanner()
                Composer(placeholder: placeholder)
            }
            .padding(.leading, ChatMargins.side)
            .padding(.trailing, ChatMargins.trailing(model.designPlacement.placement))
            .padding(.top, 8)
            .padding(.bottom, 18)
            .frame(maxWidth: columnWidth)
            .frame(maxWidth: .infinity)
            .background(Ground.chat)
        }
    }

    /// Athena is working on this design but nothing on screen says so: a chat
    /// turn shows no progress card, so until its reply lands there would be
    /// nothing. A running pipeline has its own live card and needs no row.
    private var showsThinking: Bool {
        guard model.busySession == design.id, design.status == .running else { return false }
        if let run = design.currentRun, run.ended == nil { return false }
        return true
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

/// "Thinking" beside the mascot tapping its hammer, in the conversation's
/// secondary colour: the sign that a message was received and is being worked on.
struct ThinkingRow: View {
    var body: some View {
        HStack(spacing: 8) {
            ThinkingCharacter(size: 32, activity: .thinking)
            Text("Thinking")
        }
        .foregroundStyle(.secondary)
        .frame(maxWidth: .infinity, alignment: .leading)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("Athena is thinking")
    }
}

struct ItemView: View {
    @Environment(AppModel.self) private var model
    let item: Item
    let design: Design

    var body: some View {
        switch item.kind {
        case .user:
            UserBubble(text: item.text, image: item.image, faces: item.faces ?? [],
                       mentions: item.mentions ?? [],
                       project: model.project(of: design)?.url, mesh: model.latestMesh)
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
            // The part itself is in the design view, once; the chat says
            // where it changed, and the line brings the part into sight.
            PartUpdatedRow(item: item, design: design)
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
        case .edit:
            if let editID = item.editID {
                EditCard(design: design, editID: editID,
                         isLatest: design.items.last { $0.kind == .edit }?.id == item.id)
            }
        }
    }
}

// MARK: - Messages

struct UserBubble: View {
    let text: String
    /// The reference photo attached to the message, if any.
    let image: String?
    /// What was picked on the part, in words, when this was sent.
    var faces: [String] = []
    var mentions: [Mention.Wire] = []
    /// What the previews need to find what the names refer to.
    var project: URL?
    var mesh: String?

    private var shown: [Mention] { mentions.map(\.mention) }

    private var context: MentionContext {
        MentionContext(project: project, mesh: mesh, photo: image)
    }

    /// What is shown as a name above the text because the text does not carry
    /// it: references from a message sent before they were written into the
    /// sentence, and the photo when it was not put into the sentence. Always a
    /// name and an icon, never the picture; the picture is the hover preview.
    private var apart: [Mention] {
        var out = shown.filter { !text.contains($0.inlineToken) }
        if let photo = Self.photo(for: image), !text.contains(photo.inlineToken) { out.append(photo) }
        return out
    }

    /// A drawing sent with a message is a picture the user made on purpose, and
    /// is shown as one: `CanvasModel` saves it as `canvas-<id>.png`. Only a
    /// photo from the + button is a file with a name, which is what is shown.
    static func isDrawing(_ image: String?) -> Bool {
        image.map { URL(fileURLWithPath: $0).lastPathComponent.hasPrefix("canvas-") } ?? false
    }

    /// The photo as a mention, or nil when there is none or it is a drawing.
    static func photo(for image: String?) -> Mention? {
        guard let image, !isDrawing(image) else { return nil }
        return Mention(kind: .photo, name: URL(fileURLWithPath: image).lastPathComponent)
    }

    var body: some View {
        HStack {
            Spacer(minLength: 120)
            VStack(alignment: .trailing, spacing: 6) {
                if Self.isDrawing(image), let image, let drawing = NSImage(contentsOfFile: image) {
                    Image(nsImage: drawing)
                        .resizable()
                        .scaledToFill()
                        .frame(width: 120, height: 90)
                        .clipShape(.rect(cornerRadius: 12))
                }
                ForEach(faces, id: \.self) { label in
                    Label(label, systemImage: "square.dashed.inset.filled")
                        .font(.system(size: 13.5))
                        .foregroundStyle(Color(nsColor: PartMesh.accent))
                        .accessibilityLabel("Selected face: " + label)
                }
                if !apart.isEmpty {
                    ChipFlow(alignment: .trailing) {
                        ForEach(apart) { mention in
                            MentionChip(mention: mention, label: mention.label(among: apart), context: context)
                        }
                    }
                }
                // The size it was typed at in the message box.
                SentSentence(text: text, mentions: shown, context: context)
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

// MARK: - Stages

/// A run as a live-activity card. While it works: a spinner round the mascot,
/// what it is doing this moment and a clock, a line saying which stage it is
/// on over a segmented bar (one segment per stage so far), and the last few
/// stages as rows, the one in progress dimmed. When it ends the same card says
/// how long it took and what it changed. There are no buttons on it: the
/// composer's own button stops a run, and a row opens to show its steps.
struct StageCard: View {
    let run: Run
    let ticking: Bool
    @State private var showAll = false

    /// The rows kept in sight, as the list in a live card is.
    static let visibleRows = 5
    /// The card is about four wide to three tall with five rows, not a strip
    /// across the chat: narrow, with a big rounded corner and room round
    /// everything.
    static let width: CGFloat = 440
    static let corner: CGFloat = 26
    static let padding: CGFloat = 20

    var body: some View {
        if ticking {
            TimelineView(.periodic(from: .now, by: 1)) { _ in card }
        } else {
            card
        }
    }

    private var card: some View {
        VStack(alignment: .leading, spacing: 0) {
            header
            if !run.stages.isEmpty {
                summaryLine.padding(.top, 14)
                StageBar(stages: run.stages, ticking: ticking).padding(.top, 10)
                VStack(spacing: 0) {
                    if hidden > 0 {
                        Button { withAnimation(.snappy) { showAll.toggle() } } label: {
                            Text(showAll ? "Show fewer" : "Show \(hidden) earlier")
                                .font(.system(size: 14))
                                .foregroundStyle(.tertiary)
                                .frame(maxWidth: .infinity, alignment: .leading)
                                .padding(.vertical, 6)
                        }
                        .buttonStyle(.plain)
                    }
                    ForEach(rows) { stage in
                        StageRow(stage: stage, ticking: ticking)
                            .transition(.opacity.combined(with: .move(edge: .bottom)))
                    }
                }
                .padding(.top, 10)
                if let dir = run.dir {
                    HStack {
                        Spacer()
                        Button {
                            NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: dir)])
                        } label: {
                            HStack(spacing: 4) {
                                Text("Open run")
                                Image(systemName: "arrow.up.right").font(.system(size: 12, weight: .medium))
                            }
                            .font(.system(size: 14))
                            .foregroundStyle(.secondary)
                        }
                        .buttonStyle(.plain)
                        .help("Show this run's log folder in Finder")
                    }
                    .padding(.top, 12)
                }
            }
        }
        .padding(.horizontal, StageCard.padding)
        .padding(.vertical, StageCard.padding)
        .background(Ground.raised, in: .rect(cornerRadius: StageCard.corner, style: .continuous))
        .overlay {
            // The thin edge Codex's card has, so it reads as one object.
            RoundedRectangle(cornerRadius: StageCard.corner, style: .continuous)
                .strokeBorder(Ground.line, lineWidth: 1)
        }
        .shadow(color: .black.opacity(0.10), radius: 14, y: 6)
        .frame(maxWidth: StageCard.width, alignment: .leading)
        .frame(maxWidth: .infinity, alignment: .leading)
        .animation(.snappy, value: run.stages.count)
        .accessibilityElement(children: .contain)
    }

    // MARK: Header

    private var header: some View {
        HStack(spacing: 10) {
            if ticking {
                RunSpinner(activity: .of(run: run))
                Image(systemName: Self.symbol(for: liveStage)).foregroundStyle(.secondary).frame(width: 18)
            } else {
                EndMark(state: endState)
            }
            Text(headline)
                .foregroundStyle(ticking ? .secondary : .primary)
                .lineLimit(1)
                .truncationMode(.tail)
            Spacer(minLength: 8)
            if ticking {
                Text(clock(run.seconds)).monospacedDigit().foregroundStyle(.secondary)
            } else {
                GeometryCounts(added: run.added, removed: run.removed)
            }
        }
        .font(.system(size: 16))
        .frame(minHeight: 34)
    }

    private var liveStage: Stage? { run.liveIndex.map { run.stages[$0] } ?? run.stages.last }

    private var headline: String {
        if run.stages.isEmpty { return ticking ? "Starting…" : "No stages" }
        if ticking, let stage = liveStage {
            return stage.live.isEmpty ? stage.name : stage.live
        }
        switch endState {
        case .done: return "Done in \(Self.span(run.seconds))"
        case .failed: return "Failed after \(Self.span(run.seconds))"
        case .stopped: return "Stopped after \(Self.span(run.seconds))"
        case .paused: return "Paused after \(Self.span(run.seconds))"
        }
    }

    private var endState: EndMark.State {
        guard let last = run.stages.last else { return .done }
        switch last.status {
        case .failed: return .failed
        case .stopped: return .stopped
        case .running: return .paused
        default: return .done
        }
    }

    /// "1:20:20" is a clock; a run is said as the time it took.
    static func span(_ seconds: Int) -> String {
        if seconds < 60 { return "\(max(0, seconds))s" }
        if seconds < 3600 { return "\(seconds / 60)m \(seconds % 60)s" }
        return "\(seconds / 3600)h \(seconds / 60 % 60)m"
    }

    // MARK: The line over the bar, and the rows

    private var summaryLine: some View {
        HStack {
            Text(liveStage?.name ?? "")
            Spacer()
            Text(counter)
        }
        .font(.system(size: 14))
        .foregroundStyle(.secondary)
        .lineLimit(1)
    }

    private var counter: String {
        let n = run.stages.count
        if ticking, let live = run.liveIndex { return "Stage \(live + 1)" }
        return "\(n) stage\(n == 1 ? "" : "s")"
    }

    private var hidden: Int { max(0, run.stages.count - Self.visibleRows) }
    private var rows: [Stage] { showAll ? run.stages : Array(run.stages.suffix(Self.visibleRows)) }

    /// The icon for what a stage is, the same five things the mascot does.
    static func symbol(for stage: Stage?) -> String {
        guard let stage else { return "sparkles" }
        switch CharacterActivity.of(stage: stage.name, agent: stage.agent) {
        case .thinking: return "sparkles"
        case .researching: return "doc.text.magnifyingglass"
        case .planning: return "list.bullet.clipboard"
        case .building: return "hammer"
        case .inspecting: return "magnifyingglass"
        }
    }
}

/// A ring with the mascot in it and a short arc going round while it works.
struct RunSpinner: View {
    let activity: CharacterActivity
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        ZStack {
            Circle().stroke(Color.primary.opacity(0.08), lineWidth: 1.5)
            if reduceMotion {
                Circle().trim(from: 0, to: 0.25).stroke(Color.primary.opacity(0.6), style: .init(lineWidth: 1.5, lineCap: .round))
            } else {
                TimelineView(.animation) { context in
                    let turn = context.date.timeIntervalSinceReferenceDate.truncatingRemainder(dividingBy: 1.2) / 1.2
                    Circle().trim(from: 0, to: 0.25)
                        .stroke(Color.primary.opacity(0.6), style: .init(lineWidth: 1.5, lineCap: .round))
                        .rotationEffect(.degrees(turn * 360))
                }
            }
            ThinkingCharacter(size: 22, activity: activity).foregroundStyle(.secondary)
        }
        .frame(width: 34, height: 34)
    }
}

/// The mark a finished card opens with: a green ring and tick when it went
/// well, red when it failed, grey when it was stopped or is waiting.
struct EndMark: View {
    enum State { case done, failed, stopped, paused }
    let state: State

    var body: some View {
        ZStack {
            Circle().stroke(colour, lineWidth: 1.5)
            Image(systemName: symbol).font(.system(size: 13, weight: .semibold)).foregroundStyle(colour)
        }
        .frame(width: 30, height: 30)
        .frame(width: 34, height: 34)
    }

    private var colour: Color {
        switch state {
        case .done: .green
        case .failed: .red
        case .stopped, .paused: .secondary
        }
    }

    private var symbol: String {
        switch state {
        case .done: "checkmark"
        case .failed: "xmark"
        case .stopped: "stop.fill"
        case .paused: "pause.fill"
        }
    }
}

/// One segment for each stage so far: filled for one that is over, a dim
/// pulse for the one in progress, orange for a stage with issues, red for a
/// failed one. There is no number of stages to count towards (a run has as
/// many as its checks and redesigns make), so the bar grows.
struct StageBar: View {
    let stages: [Stage]
    let ticking: Bool
    static let blue = Color(red: 0.36, green: 0.58, blue: 0.98)

    var body: some View {
        HStack(spacing: 4) {
            ForEach(stages) { stage in
                Capsule()
                    .fill(fill(stage))
                    .frame(height: 3)
                    .opacity(stage.status == .running && ticking ? 0.55 : 1)
            }
        }
        .animation(.snappy, value: stages.count)
        .accessibilityHidden(true)
    }

    private func fill(_ stage: Stage) -> Color {
        switch stage.status {
        case .done: Self.blue
        case .warning: .orange
        case .failed: .red
        case .stopped: Color.primary.opacity(0.25)
        case .running: ticking ? Self.blue : Color.primary.opacity(0.25)
        }
    }
}

/// One finished stage (or the one in progress, dimmed): its icon, a line, and
/// how long it took. A stage with steps opens when it is clicked.
struct StageRow: View {
    let stage: Stage
    let ticking: Bool
    @State private var expanded = false

    private var live: Bool { stage.status == .running && ticking }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(spacing: 12) {
                icon.frame(width: 22)
                Text(line)
                    .foregroundStyle(live ? .secondary : .primary)
                    .lineLimit(1)
                    .truncationMode(.tail)
                Spacer(minLength: 8)
                GeometryCounts(added: stage.added, removed: stage.removed)
                Text(Self.duration(stage.duration))
                    .monospacedDigit()
                    .foregroundStyle(.secondary)
                if !stage.details.isEmpty {
                    Image(systemName: "chevron.right")
                        .font(.system(size: 11, weight: .semibold))
                        .foregroundStyle(.tertiary)
                        .rotationEffect(.degrees(expanded ? 90 : 0))
                        .frame(width: 10)
                }
            }
            .font(.system(size: 16))
            .padding(.vertical, 8)
            .contentShape(.rect)
            .onTapGesture { if !stage.details.isEmpty { withAnimation(.snappy) { expanded.toggle() } } }

            Collapsible(expanded: expanded) {
                VStack(alignment: .leading, spacing: 6) {
                    ForEach(stage.details) { detail in
                        DetailRow(detail: detail)
                    }
                }
                .padding(.leading, 34)
                .padding(.bottom, 8)
            }
        }
        .accessibilityElement(children: .combine)
    }

    /// "Build  Built a case with a lip", or what the stage is doing right now.
    private var line: String {
        if live { return stage.live.isEmpty ? stage.name : stage.live }
        return stage.result.isEmpty ? stage.name : "\(stage.name) · \(stage.result)"
    }

    @ViewBuilder private var icon: some View {
        switch stage.status {
        case .warning:
            Image(systemName: "exclamationmark.triangle").foregroundStyle(.orange)
        case .failed:
            Image(systemName: "xmark.circle").foregroundStyle(.red)
        default:
            Image(systemName: StageCard.symbol(for: stage)).foregroundStyle(.secondary)
        }
    }

    /// 1.9s under ten seconds, 13s under a minute, then a clock.
    static func duration(_ seconds: TimeInterval) -> String {
        if seconds < 10 { return String(format: "%.1fs", seconds) }
        if seconds < 60 { return "\(Int(seconds))s" }
        return clock(Int(seconds))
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
                .background(Ground.raised, in: .rect(cornerRadius: 8))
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
    /// The sentence, with its pills. See `PromptEditor`.
    @State private var editor = PromptController()
    @State private var choosingPhoto = false
    /// The project's files, read when an `@` is first typed there.
    @State private var files: [Mention] = []
    @State private var filesFor: String?
    /// The row of the `@` list the arrow keys are on.
    @State private var highlighted = 0
    /// The `@` that Escape closed, so it stays closed while it is being typed.
    @State private var dismissedAt: Int?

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
            // The reference photo from the + button. Drag it into the sentence
            // to say where in it the photo belongs; it stays here as well,
            // since it is still attached to the message.
            if let photo = model.currentAttachment, !editor.hasPhotoPill {
                AttachmentChip(path: photo) { model.setAttachment(nil) }
            }
            if !model.currentCanvases.isEmpty || model.currentBoard != nil {
                HStack(spacing: 6) {
                    // The sketch: views of the design and notes, one board.
                    if let board = model.currentBoard {
                        BoardChip(board: board, open: { model.openBoard() },
                                  remove: { model.removeBoard() })
                    }
                    ForEach(model.currentCanvases) { document in
                        CanvasChip(document: document,
                                   open: { model.editCanvas(document.id) },
                                   remove: { model.removeCanvas(document.id) })
                    }
                }
            }
            // In the box's own layout, above the text, rather than floating:
            // the box sits at the bottom of the window, so the window makes
            // room for the list by growing the box upward, and it can never
            // run off the edge. A floating list did.
            if !matches.isEmpty {
                HStack(alignment: .top, spacing: 12) {
                    MentionList(matches: matches, highlighted: highlighted,
                                hover: { highlighted = $0 }, choose: { choose($0) })
                    if matches.indices.contains(highlighted) {
                        MentionPreview(mention: matches[highlighted], context: hoverContext())
                            .padding(.top, 6)
                    }
                }
            }
            // Typing stays open while Athena works, so the next message can be
            // written ahead; it is sent once the run is over.
            PromptEditor(controller: editor, placeholder: placeholder, minLines: minLines,
                         onCommand: command, onDropImage: dropped, hoverContext: hoverContext)
                .frame(height: editor.height)
                .onChange(of: editor.plain) { highlighted = 0 }
                .onChange(of: query) { _, now in if now != nil { loadFiles() } }

            HStack(spacing: 14) {
                Button {
                    choosingPhoto = true
                } label: {
                    // Drawn like the send button when the box is empty, in the
                    // same pale grey as the context ring at 0: send is then the
                    // one control that lights up.
                    Image(systemName: "plus")
                        .font(.system(size: 13, weight: .bold))
                        .foregroundStyle(Color(nsColor: .textBackgroundColor))
                        .frame(width: 28, height: 28)
                        .background(ContextRing.restingFill, in: .circle)
                }
                .help("Attach a photo or a file (⇧⌘A)")
                .accessibilityLabel("Attach a photo or file")

                // The board, right of the +, drawn the same way: views of the
                // design, notes and photos, in a window of its own.
                Button {
                    model.openBoard()
                } label: {
                    Image(systemName: "pencil.and.scribble")
                        .font(.system(size: 12, weight: .bold))
                        .foregroundStyle(Color(nsColor: .textBackgroundColor))
                        .frame(width: 28, height: 28)
                        .background(ContextRing.restingFill, in: .circle)
                }
                .padding(.leading, -6)
                .help("Open the board: views of the design, notes and photos (⇧⌘B)")
                .accessibilityLabel("Open the board")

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
                    .help("Stop the run" + model.shortcuts.hint(.stop))
                    .accessibilityLabel("Stop")
                } else {
                    Button(action: send) {
                        Image(systemName: "arrow.up")
                            .font(.system(size: 13, weight: .bold))
                            .foregroundStyle(Color(nsColor: .textBackgroundColor))
                            .frame(width: 28, height: 28)
                            .background(editor.isEmpty ? ContextRing.restingFill : Color.primary, in: .circle)
                    }
                    // Not `.disabled`: that dims the whole button a second time,
                    // and the + beside it would no longer match. `send()`
                    // ignores an empty draft.
                    .shortcut(.send, in: model.shortcuts)
                    .help("Send" + model.shortcuts.hint(.send))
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
        .background(Ground.raised, in: .rect(cornerRadius: 20))
        .overlay(RoundedRectangle(cornerRadius: 20).strokeBorder(.separator, lineWidth: 0.5))
        .shadow(color: .black.opacity(0.06), radius: 12, y: 4)
        .fileImporter(isPresented: $choosingPhoto, allowedContentTypes: [.item, .folder]) { result in
            guard case .success(let url) = result else { return }
            // A picture is the reference photo; a file or folder of the project
            // goes into the sentence as a pill, where the caret is, as `@` puts it.
            switch model.picked(url) {
            case .photo(let path): model.setAttachment(path)
            case .mention(let mention):
                editor.insertAtCaret(mention, label: mention.label(among: candidates))
                editor.focus()
            case .refused(let why): model.composerNotice = why
            }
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
        .onAppear { editor.focus() }
        // Hand the caret back when a run ends.
        .onChange(of: isWorking) { _, working in if !working { editor.focus() } }
        // A part or file belongs to the design and project it was picked in, so
        // in another design the pill goes back to being its name.
        .onChange(of: model.selection) { editor.flattenPills(); editor.focus() }
        // A photo pill points at the attached photo: gone when it is.
        .onChange(of: model.currentAttachment) { _, now in
            editor.removePhotoPills(except: now.map { URL(fileURLWithPath: $0).lastPathComponent })
        }
        // Searching takes the keyboard; closing the search gives it back.
        .onChange(of: model.searchActive) { _, active in
            if active { editor.blur() } else { editor.focus() }
        }
    }

    /// This design is running and not waiting on the user.
    private var isWorking: Bool {
        guard let design = model.selected else { return false }
        return model.busySession == design.id && design.status != .waiting
    }

    private func send() {
        // Return while a run is going keeps the sentence; the button is Stop then.
        guard !editor.isEmpty, !isWorking else { return }
        let sentence = editor.serialized()
        model.send(sentence.text, mentions: sentence.mentions)
        editor.clear()
    }

    /// A key the editor would act on itself. While the `@` list is open the
    /// arrows, Return, Tab and Escape belong to it; otherwise Return sends and
    /// the rest are the text's own. True when the key was used here.
    private func command(_ key: PromptCommand) -> Bool {
        switch key {
        case .up: return moveHighlight(-1)
        case .down: return moveHighlight(1)
        case .tab: return chooseHighlighted()
        case .escape: return closeList()
        case .enter:
            // Never a new line: Shift-Return is that. While a run is going the
            // sentence is kept, and `send` says so by doing nothing.
            if !chooseHighlighted() { send() }
            return true
        }
    }

    /// What a preview needs to find what a name refers to, here.
    private func hoverContext() -> MentionContext {
        MentionContext(project: model.composerProject?.url, mesh: model.latestMesh, photo: model.currentAttachment)
    }

    /// An image file dropped on the sentence: it becomes the reference photo,
    /// and a pill marks where in the sentence it was put.
    private func dropped(_ url: URL, at offset: Int) {
        if model.currentAttachment != url.path { model.setAttachment(url.path) }
        editor.insertPhoto(named: url.lastPathComponent, at: offset)
    }

    // MARK: @ mentions

    /// What `@` can refer to here: the design's parts, then its project's files.
    private var candidates: [Mention] { model.mentionableParts + files }

    /// The `@` being typed, unless Escape closed it.
    private var query: MentionText.Query? {
        guard let caret = editor.caret,
              let found = MentionText.activeQuery(in: editor.plain, caret: caret),
              found.start != dismissedAt else { return nil }
        return found
    }

    private var matches: [Mention] {
        guard let query else { return [] }
        return MentionText.rank(candidates, query: query.text)
    }

    private func loadFiles() {
        guard let project = model.composerProject, project.exists else {
            files = []
            filesFor = nil
            return
        }
        // Read again each time an `@` opens: the folder is the user's, and
        // files come and go. Cheap, and off the main thread.
        let url = project.url
        filesFor = project.path
        Task {
            let listed = await Task.detached { ProjectFiles.list(root: url) }.value
            if filesFor == project.path { files = listed }
        }
    }

    private func moveHighlight(_ step: Int) -> Bool {
        guard !matches.isEmpty else { return false }
        highlighted = (highlighted + step + matches.count) % matches.count
        return true
    }

    private func chooseHighlighted() -> Bool {
        guard matches.indices.contains(highlighted) else { return false }
        choose(matches[highlighted])
        return true
    }

    private func closeList() -> Bool {
        guard let query else { return false }
        dismissedAt = query.start
        return true
    }

    /// Put the pick into the sentence, where the `@` was.
    private func choose(_ mention: Mention) {
        guard let query else { return }
        editor.insert(mention, label: mention.label(among: candidates), replacing: query)
        editor.focus()
    }
}

/// The list that opens at the top of the box on `@`: one row per part or file,
/// the highlighted one filled. Clicking a row picks it, as Return does.
struct MentionList: View {
    let matches: [Mention]
    let highlighted: Int
    /// The pointer is over this row; it takes the highlight, as the arrow keys do.
    let hover: (Int) -> Void
    let choose: (Mention) -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            ForEach(Array(matches.enumerated()), id: \.element.id) { row, mention in
                Button { choose(mention) } label: {
                    HStack(spacing: 8) {
                        Image(systemName: mention.symbol)
                            .frame(width: 18)
                            .foregroundStyle(.secondary)
                        Text(mention.label(among: matches)).lineLimit(1)
                        if !mention.detail.isEmpty {
                            Text(mention.detail)
                                .foregroundStyle(.tertiary)
                                .lineLimit(1)
                                .truncationMode(.head)
                        }
                        Spacer(minLength: 0)
                    }
                    .font(.system(size: 14.5))
                    .padding(.horizontal, 8)
                    .padding(.vertical, 5)
                    .contentShape(.rect)
                    .background(row == highlighted ? Color.mention.opacity(0.18) : .clear,
                                in: .rect(cornerRadius: 7))
                }
                .buttonStyle(.plain)
                .onHover { inside in if inside { hover(row) } }
                .accessibilityLabel("\(mention.kind.rawValue) \(mention.name)")
            }
        }
        .padding(.horizontal, -6)
        .padding(.bottom, 2)
        .padding(.bottom, 6)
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
        // Drag it into the sentence to say where the photo belongs in it: the
        // box takes an image file dropped on its text as a pill at that spot,
        // and this chip goes, so the photo is in one place.
        .draggable(URL(fileURLWithPath: path)) {
            if let image = NSImage(contentsOfFile: path) {
                Image(nsImage: image).resizable().scaledToFill().frame(width: 56, height: 56)
                    .clipShape(.rect(cornerRadius: 8))
            }
        }
        .help("Drag into your message to say where the photo goes")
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
    /// The ring's empty track, and what the + and an empty send button are
    /// filled with, so the three read as one pale grey at rest.
    static let restingFill = Color.primary.opacity(0.12)
    /// The ring's arc colour.
    private static let restingGlyph = Color.primary.opacity(0.55)

    /// The window to measure against until the lead reports its own.
    static let defaultWindow = 128_000

    private var used: Int { design?.contextUsed ?? 0 }
    private var window: Int { design?.contextWindow ?? Self.defaultWindow }
    private var fraction: Double { window > 0 ? min(1, Double(used) / Double(window)) : 0 }

    private var tint: Color {
        fraction >= 0.9 ? .red : fraction >= 0.75 ? .orange : Self.restingGlyph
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
            Circle().stroke(Self.restingFill, lineWidth: Self.lineWidth)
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
    /// File > New Folder…: the sidebar asks where, and makes the project folder.
    static let newFolder = Notification.Name("AthenaNewFolder")
}

/// The faces picked, each in words, and a way to let go of them.
struct PickedFaces: View {
    @Environment(AppModel.self) private var model
    let faces: [SelectedFace]

    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            ForEach(faces) { picked in
                Label(picked.face.label, systemImage: "square.dashed.inset.filled")
                    .labelStyle(.titleAndIcon)
                    .foregroundStyle(Color(nsColor: PartMesh.accent))
            }
            Button("Clear selection") { model.clearFaceSelection() }
                .buttonStyle(.plain)
                .foregroundStyle(.secondary)
        }
        .font(.system(size: 14))
        .padding(.leading, 4)
        .accessibilityElement(children: .combine)
        .accessibilityLabel("Selected faces: " + faces.map(\.face.label).joined(separator: "; "))
    }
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
                .padding(.leading, ChatMargins.side)
                .padding(.trailing, ChatMargins.trailing(model.designPlacement.placement))
                .padding(.top, 8)
                .padding(.bottom, 18)
                .frame(maxWidth: columnWidth)
                .frame(maxWidth: .infinity)
            }
    }
}

/// The top of the chat under the title bar. The bar is the toolbar's
/// translucent material while messages have scrolled up under it, as it used
/// to be, and the chat's own colour while nothing is under it, never a lighter
/// band (`TitleBarGlass`). The Mac's own edge under a toolbar is turned off:
/// its default, the hard one, is an opaque strip in the window's grey with a
/// line under it, and the soft one would fade the messages out before they
/// reach the glass.
struct ChatEdge: ViewModifier {
    @Environment(AppModel.self) private var model

    func body(content: Content) -> some View {
        content
            .scrollEdgeEffectHidden(true, for: .top)
            .onScrollGeometryChange(for: Bool.self, of: {
                TitleBarGlass.isUnder(offset: $0.contentOffset.y, inset: $0.contentInsets.top)
            }) { _, under in
                model.chatUnderTitleBar = under
            }
            .onDisappear { model.chatUnderTitleBar = false }
    }
}

extension View {
    func chatEdge() -> some View { modifier(ChatEdge()) }
}
