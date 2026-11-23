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
/// How far above the message box the chat fades out.
enum ChatFade {
    static let height: CGFloat = 44
}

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
    /// The newest message is out of sight: the jump-to-bottom button shows.
    @State private var scrolledFarUp = false

    var body: some View {
        ScrollViewReader { proxy in
            ZStack(alignment: .bottom) {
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
                .onScrollGeometryChange(for: Bool.self, of: {
                    // How far the newest message is below the bottom of the view
                    // (measured: 0 at the end, with the bar's inset above it).
                    JumpToBottomButton.isFarUp(gap: $0.contentSize.height - $0.containerSize.height
                                                    - $0.contentOffset.y - $0.contentInsets.top)
                }) { _, far in scrolledFarUp = far }
                .onGeometryChange(for: CGFloat.self, of: { $0.size.height }) { viewportHeight = $0 }
                .defaultScrollAnchor(.bottom)
                .onChange(of: design.items.count) {
                    withAnimation { proxy.scrollTo("bottom", anchor: .bottom) }
                }
                .onChange(of: showsThinking) { _, shown in
                    if shown { withAnimation { proxy.scrollTo("bottom", anchor: .bottom) } }
                }
                // Scrolled far up: one press goes back to the newest message.
                if scrolledFarUp {
                    JumpToBottomButton {
                        withAnimation(.smooth) { proxy.scrollTo("bottom", anchor: .bottom) }
                    }
                    .padding(.bottom, 14)
                    .transition(.opacity.combined(with: .scale(scale: 0.8)))
                }
            }
            .animation(.snappy(duration: 0.2), value: scrolledFarUp)
        }

        .safeAreaInset(edge: .bottom, spacing: 0) {
            VStack(spacing: 10) {
                StatusBanner()
                // No branch pill under the box once a chat is under way: it is
                // on the new-chat screen only (`NewDesignView`).
                Composer(placeholder: placeholder, designID: design.id)
            }
            .padding(.leading, ChatMargins.side)
            .padding(.trailing, ChatMargins.trailing(model.designPlacement.placement))
            .padding(.top, 8)
            .padding(.bottom, 18)
            .frame(maxWidth: columnWidth)
            .frame(maxWidth: .infinity)
            // The chat's own colour under the box, and above it a gradient to
            // nothing, so the messages fade out over a few lines instead of
            // being cut off mid-line by a hard edge.
            .background(alignment: .top) {
                ZStack(alignment: .top) {
                    Ground.chat
                    LinearGradient(colors: [Ground.chat.opacity(0), Ground.chat],
                                   startPoint: .top, endPoint: .bottom)
                        .frame(height: ChatFade.height)
                        .offset(y: -ChatFade.height)
                }
                .allowsHitTesting(false)
            }
        }
        // Our fade is the only one: the system's own, over a gradient, doubles up.
        .scrollEdgeEffectHidden(true, for: .bottom)
    }

    /// Intuition CAD is working on this design but nothing on screen says so: a chat
    /// turn shows no progress card, so until its reply lands there would be
    /// nothing. A run that has begun on the part has its own live card.
    private var showsThinking: Bool {
        guard model.busySession == design.id, design.status == .running else { return false }
        if let run = design.currentRun, run.ended == nil, run.madePart { return false }
        return true
    }

    private var placeholder: String {
        switch design.status {
        // A design exists only once its first prompt has been sent, so from
        // then on the box asks for a change. A pending question is the one
        // exception: the box is answering it.
        case .waiting: "Answer Intuition CAD"
        default: "Describe a change"
        }
    }
}

/// A round button over the chat, above the message box, for when the reader
/// has scrolled far up: one press goes to the bottom, as in Claude Code.
struct JumpToBottomButton: View {
    let action: () -> Void
    /// How far from the end the chat has to be scrolled for the button to show.
    static let distance: CGFloat = 240

    static func isFarUp(gap: CGFloat) -> Bool { gap > distance }

    var body: some View {
        Button(action: action) {
            Image(systemName: "arrow.down")
                .font(.system(size: 14, weight: .semibold))
                .foregroundStyle(.secondary)
                .frame(width: 34, height: 34)
                .background(Ground.raised, in: .circle)
                .overlay(Circle().strokeBorder(Ground.line, lineWidth: 1))
        }
        .buttonStyle(.plain)
        .accessibilityLabel("Scroll to the latest message")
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
        .accessibilityLabel("Intuition CAD is thinking")
    }
}

struct ItemView: View {
    @Environment(AppModel.self) private var model
    let item: Item
    let design: Design

    var body: some View {
        switch item.kind {
        case .user:
            UserBubble(text: item.text, image: item.image,
                       mentions: item.mentions ?? [],
                       project: model.project(of: design)?.url, mesh: model.latestMesh,
                       onEdit: {
                           let edit = UserBubble.editable(text: item.text, mentions: (item.mentions ?? []).map(\.mention))
                           model.editPrompt(text: edit.text, mentions: edit.mentions)
                       })
        case .text:
            // Intuition CAD's replies are set like what the user types in the
            // message box (17 pt); everything else in the conversation keeps
            // the reading size.
            // Drawn as blocks (paragraphs, lists, headings, code, tables), not
            // as one inline string: a summary's bullets and its acceptance
            // list were showing as raw "- " and indented lines.
            MarkdownBody(text: item.text)
                .font(.system(size: 15))
                .lineSpacing(3)
                .frame(maxWidth: .infinity, alignment: .leading)
        case .run:
            // No card for a turn in which the agent only talked.
            if let run = item.run, run.madePart {
                StageCard(run: run, ticking: design.status == .running && run.ended == nil)
            }
        case .render:
            // The part itself is in the design view, once; the chat says
            // where it changed, and the line brings the part into sight.
            PartUpdatedRow(item: item, design: design)
        case .question:
            QuestionCard(question: item.text, answered: item.answered, options: item.options ?? [],
                         onPick: { model.send($0) })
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
    var mentions: [Mention.Wire] = []
    /// What the previews need to find what the names refer to.
    var project: URL?
    var mesh: String?
    /// Edit puts the message back in the message box. Nil: no Edit button.
    var onEdit: (() -> Void)?
    /// Drawn with the buttons showing, for a picture of them.
    var startsHovered = false

    @State private var hovering = false
    @State private var copied = false

    private var shown: [Mention] { mentions.map(\.mention) }

    /// The sentence as the message box takes it back: the parts, files and
    /// folders stay pills; a photo or a marked render belonged to that message
    /// (the photo is gone from the box, the drawing was spent), so it is
    /// written as its name.
    static func editable(text: String, mentions: [Mention]) -> (text: String, mentions: [Mention]) {
        var out = text
        var kept: [Mention] = []
        for mention in mentions {
            if mention.kind == .photo || mention.kind == .marked {
                out = out.replacingOccurrences(of: mention.inlineToken, with: mention.title)
            } else {
                kept.append(mention)
            }
        }
        return (out, kept)
    }

    /// The words of the message, each reference as its name.
    var plainText: String { MentionText.plain(text, mentions: shown) }

    private func copy() {
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(plainText, forType: .string)
        copied = true
        Task {
            try? await Task.sleep(for: .seconds(1.2))
            copied = false
        }
    }

    /// Copy and Edit, to the left of the message and drawn only while the
    /// pointer is anywhere along its row.
    private var actions: some View {
        HStack(spacing: 2) {
            Button(action: copy) {
                if copied {
                    Image(systemName: "checkmark").font(.system(size: 12, weight: .semibold))
                } else {
                    Glyph(shape: CopyShape(), width: 18, height: 18, lineWidth: 1.6)
                }
            }
            .accessibilityLabel(copied ? "Copied" : "Copy message")
            if let onEdit {
                Button(action: onEdit) { Glyph(shape: PencilShape(), width: 17, height: 17) }
                    .accessibilityLabel("Edit message")
            }
        }
        .buttonStyle(MessageActionStyle())
        .opacity(hovering ? 1 : 0)
        .allowsHitTesting(hovering)
        .animation(.easeOut(duration: 0.12), value: hovering)
    }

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
                    .background(Ground.bubble, in: .rect(cornerRadius: 18))
                    // Beside the message, outside its width, so the sentence wraps
                    // where it always did (the row keeps 120 pt free on this side).
                    .overlay(alignment: .leading) {
                        actions.fixedSize().alignmentGuide(.leading) { $0[.trailing] + 8 }
                    }
            }
        }
        .contentShape(.rect)
        .onHover { hovering = $0 }
        .onAppear { if startsHovered { hovering = true } }
    }
}

/// The small round buttons beside a message: a muted icon that darkens and
/// gets a soft ground under the pointer.
struct MessageActionStyle: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        MessageActionLabel(configuration: configuration)
    }

    private struct MessageActionLabel: View {
        let configuration: Configuration
        @State private var over = false
        var body: some View {
            configuration.label
                .font(.system(size: 13, weight: .medium))
                .foregroundStyle(over ? .primary : .secondary)
                .frame(width: 28, height: 28)
                .background(over ? Color.primary.opacity(0.08) : .clear, in: .circle)
                .opacity(configuration.isPressed ? 0.6 : 1)
                .contentShape(.circle)
                .onHover { over = $0 }
        }
    }
}

struct QuestionCard: View {
    let question: String
    let answered: Bool
    /// The choices to tap; typing an answer in the message box still works.
    var options: [String] = []
    var onPick: (String) -> Void = { _ in }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack {
                Text(answered ? "Intuition CAD asked" : "Waiting for your answer")
                    .fontWeight(.medium)
                    .foregroundStyle(answered ? .secondary : .primary)
                Spacer()
                if !answered { Circle().fill(Color.primary).frame(width: 7, height: 7) }
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 10)
            Divider()
            Text(question)
                .textSelection(.enabled)
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(14)
            if !answered && !options.isEmpty {
                VStack(spacing: 6) {
                    ForEach(Array(options.enumerated()), id: \.offset) { n, option in
                        Button { onPick(option) } label: {
                            HStack(spacing: 10) {
                                Text("\(n + 1)")
                                    .font(.system(size: 11, weight: .medium).monospacedDigit())
                                    .foregroundStyle(.secondary)
                                    .frame(width: 20, height: 20)
                                    .overlay(RoundedRectangle(cornerRadius: 5, style: .continuous).strokeBorder(Ground.line))
                                Text(option).frame(maxWidth: .infinity, alignment: .leading)
                            }
                            .padding(.horizontal, 10).padding(.vertical, 8)
                            .background(Ground.raised, in: RoundedRectangle(cornerRadius: 8, style: .continuous))
                            .overlay(RoundedRectangle(cornerRadius: 8, style: .continuous).strokeBorder(Ground.line))
                            .contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                    }
                }
                .padding(.horizontal, 14).padding(.bottom, 14)
            }
        }
        .card()
        .accessibilityElement(children: answered || options.isEmpty ? .combine : .contain)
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
                .font(.system(size: 14))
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

/// A run as a checklist card, as Claude Code's task list is: one line saying
/// what it is doing now (or how it ended), a hairline, then the last few
/// stages as rows: a small plain status mark, the stage's name in a column and
/// its result in grey beside it. No arrows, rings or buttons: the composer's
/// own button stops a run, and a row opens to show its steps when clicked.
struct StageCard: View {
    let run: Run
    let ticking: Bool
    @State private var showAll = false

    /// The rows kept in sight.
    static let visibleRows = 5
    static let corner: CGFloat = 10
    static let padding: CGFloat = 14
    /// The column every status mark is centred in, header and rows alike, so
    /// the marks line up down the card.
    static let markColumn: CGFloat = 24
    /// Stage names sit in one column, so the results line up as a table does.
    static let nameColumn: CGFloat = 148

    var body: some View {
        card
    }

    private var card: some View {
        VStack(alignment: .leading, spacing: 0) {
            header
                .padding(.horizontal, StageCard.padding - 6)
                .padding(.vertical, 9)
            if !listed.isEmpty {
                Rectangle().fill(Ground.line).frame(height: 1)
                VStack(alignment: .leading, spacing: 0) {
                    if hidden > 0 {
                        Button { withAnimation(.snappy) { showAll.toggle() } } label: {
                            Text(showAll ? "Show fewer" : "Show \(hidden) earlier")
                                .font(.system(size: 12))
                                .foregroundStyle(.tertiary)
                                .padding(.leading, StageCard.markColumn + 8)
                                .frame(maxWidth: .infinity, alignment: .leading)
                                .padding(.vertical, 4)
                                .contentShape(.rect)
                        }
                        .buttonStyle(.plain)
                    }
                    ForEach(rows) { stage in
                        StageRow(stage: stage, ticking: ticking)
                            .transition(.opacity)
                    }
                }
                .padding(.horizontal, StageCard.padding - 6)
                .padding(.vertical, 6)
            }
        }
        .background(Ground.raised, in: .rect(cornerRadius: StageCard.corner, style: .continuous))
        .overlay {
            RoundedRectangle(cornerRadius: StageCard.corner, style: .continuous)
                .strokeBorder(Ground.line, lineWidth: 1)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .animation(.snappy, value: run.stages.count)
        .accessibilityElement(children: .contain)
    }

    // MARK: Header

    private var header: some View {
        HStack(spacing: 8) {
            Group {
                if ticking {
                    RunLoader(activity: .of(run: run))
                } else {
                    EndMark(state: endState)
                }
            }
            .frame(width: StageCard.markColumn)
            Text(headline)
                .fontWeight(.medium)
                .foregroundStyle(.primary)
                .lineLimit(1)
                .truncationMode(.tail)
                .layoutPriority(1)
            // What the stage in progress is doing, in the header it is named in.
            if let working = running, !working.live.isEmpty {
                Text(working.live)
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
                    .truncationMode(.tail)
            }
            Spacer(minLength: 8)
        }
        .font(.system(size: 14))
        .frame(minHeight: 24)
    }

    /// The stage in progress, while the run is. The header is its row: its name
    /// and what it is doing, so it is not listed a second time underneath.
    private var running: Stage? { ticking ? run.liveIndex.map { run.stages[$0] } : nil }

    private var headline: String {
        if run.stages.isEmpty { return ticking ? "Starting…" : "No stages" }
        if ticking { return running?.name ?? "Working…" }
        switch endState {
        case .done: return "Done"
        case .failed: return "Failed"
        case .stopped: return "Stopped"
        case .paused: return "Paused"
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

    // MARK: The rows

    /// The stages that have a row: all but the one the header is.
    private var listed: [Stage] {
        guard ticking, let live = run.liveIndex else { return run.stages }
        var stages = run.stages
        stages.remove(at: live)
        return stages
    }
    private var hidden: Int { max(0, listed.count - Self.visibleRows) }
    private var rows: [Stage] { showAll ? listed : Array(listed.suffix(Self.visibleRows)) }
}

/// The mascot on a skeleton disc that shimmers while it works: the card's mark
/// while a run is live (it was a ring with an arc going round it).
struct RunLoader: View {
    let activity: CharacterActivity

    var body: some View {
        ZStack {
            Skeleton(radius: 12).frame(width: 24, height: 24)
            ThinkingCharacter(size: 16, activity: activity).foregroundStyle(.secondary)
        }
        .frame(width: 24, height: 24)
    }
}

/// A small shimmering disc: the stage in progress.
struct StageLoader: View {
    var body: some View { SkeletonDisc(size: 11) }
}

/// The mark a finished card opens with: a plain glyph, no ring. Green tick
/// when it went well, red cross when it failed, grey when stopped or waiting.
struct EndMark: View {
    enum State { case done, failed, stopped, paused }
    let state: State

    var body: some View {
        Image(systemName: symbol)
            .font(.system(size: size, weight: .bold))
            .foregroundStyle(colour)
            .frame(width: 24, height: 24)
    }

    private var size: CGFloat {
        switch state {
        case .done, .failed: 12
        case .stopped, .paused: 9
        }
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

/// One finished stage (or the one in progress): its status mark, its name in
/// a column of its own, and the result beside it in grey. A stage with steps
/// opens when it is clicked; the row tints under the pointer to say so, with
/// no arrow drawn.
struct StageRow: View {
    let stage: Stage
    let ticking: Bool
    @State private var expanded = false
    @State private var hovering = false

    private var live: Bool { stage.status == .running && ticking }
    private var opens: Bool { !stage.details.isEmpty }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(spacing: 8) {
                icon.frame(width: StageCard.markColumn)
                Text(stage.name)
                    .foregroundStyle(.primary)
                    .lineLimit(1)
                    .frame(width: StageCard.nameColumn, alignment: .leading)
                Text(detailLine)
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
                    .truncationMode(.tail)
                Spacer(minLength: 0)
            }
            .font(.system(size: 14))
            .padding(.vertical, 4)
            .padding(.trailing, 6)
            .background {
                RoundedRectangle(cornerRadius: 6, style: .continuous)
                    .fill(Color.primary.opacity(opens && (hovering || expanded) ? 0.05 : 0))
            }
            .contentShape(.rect)
            .onHover { hovering = $0 }
            .onTapGesture { if opens { withAnimation(.snappy) { expanded.toggle() } } }

            Collapsible(expanded: expanded) {
                VStack(alignment: .leading, spacing: 6) {
                    ForEach(stage.details) { detail in
                        DetailRow(detail: detail)
                    }
                }
                .font(.system(size: 13))
                .padding(.leading, StageCard.markColumn + 8)
                .padding(.vertical, 6)
            }
        }
        .accessibilityElement(children: .combine)
    }

    /// What the stage came to, or what it is doing right now.
    private var detailLine: String {
        if live { return stage.live }
        return stage.result
    }

    /// A small plain mark: a turning ring for the one in progress, a tick when
    /// done, a triangle for issues, a cross when it failed.
    @ViewBuilder private var icon: some View {
        switch stage.status {
        case .warning:
            Image(systemName: "exclamationmark.triangle.fill").font(.system(size: 11)).foregroundStyle(.orange)
        case .failed:
            Image(systemName: "xmark").font(.system(size: 10, weight: .bold)).foregroundStyle(.red)
        case .stopped:
            Image(systemName: "stop.fill").font(.system(size: 8)).foregroundStyle(.secondary)
        case .running where ticking:
            StageLoader()
        default:
            Image(systemName: "checkmark").font(.system(size: 10, weight: .semibold)).foregroundStyle(.tertiary)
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
                    Text(detail.label).font(.system(size: 14, weight: .medium))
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

// MARK: - Status

/// The one thing standing between the user and a working run, if anything:
/// the pipeline process or the CAD kernel. One banner at a time.
struct StatusBanner: View {
    @Environment(AppModel.self) private var model
    @Environment(\.openWindow) private var openWindow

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
            .font(.system(size: 14))
            .padding(12)
            .card()
        }
    }

    private struct Problem {
        var kind: Kind
        var symbol: String
        var title: String
        var detail: String
        enum Kind { case bridge, kernelMissing }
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
        if !model.cad.kernelFound {
            return Problem(kind: .kernelMissing, symbol: "cube",
                           title: "Intuition CAD's CAD isn't on this Mac",
                           detail: model.cad.hint)
        }
        return nil
    }

    @ViewBuilder private var actions: some View {
        switch problem?.kind {
        case .bridge:
            Button { openWindow(id: "log") } label: { Text("Show Log").font(baseFont) }
            Button { model.startBridge() } label: { Text("Restart").font(baseFont) }
        case .kernelMissing:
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
    /// The design this box belongs to, when it is a conversation's (the main
    /// window and a design's own window each have one); nil on the new-design screen.
    var designID: Design.ID?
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
    /// The row of the `@` list under the pointer: the one whose preview shows.
    /// The arrow keys move the highlight only, and put the preview away.
    @State private var hovered: Int?
    /// The row the arrow keys last moved to: the list scrolls to keep it in
    /// sight. Never the pointer's row, or the rows would slide under it.
    @State private var keyboardRow: Int?
    /// The message box's width, which the `@` list and its preview fit in.
    @State private var boxWidth: CGFloat = 0

    /// The `@` list is as wide as its longest row, never wider than the box.
    private var listWidth: CGFloat { max(min(MentionList.width(for: matches), boxWidth), 0) }
    /// The preview only shows where it fits beside the list.
    private var showsPreview: Bool {
        boxWidth >= listWidth + 8 + MentionPreview.size.width + 20
    }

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
                                   rename: { model.renameCanvas(document.id, to: $0) },
                                   remove: { model.removeCanvas(document.id) })
                    }
                }
            }
            // Typing stays open while Intuition CAD works, so the next message can be
            // written ahead; it is sent once the run is over.
            PromptEditor(controller: editor, placeholder: placeholder, minLines: minLines,
                         onCommand: command, onDropImage: dropped, hoverContext: hoverContext)
                .frame(height: editor.height)
                .onChange(of: editor.plain) { highlighted = 0; hovered = nil; keyboardRow = nil }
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
                    Image(systemName: "scribble.variable")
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
                ModelMenu(working: isWorking)

                ContextRing(design: model.design(designID) ?? model.selected)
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
                            .background(editor.isEmpty && model.currentCanvases.isEmpty ? ContextRing.restingFill : Color.primary, in: .circle)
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
        .onGeometryChange(for: CGFloat.self, of: { $0.size.width }) { boxWidth = $0 }
        // The @ list, floating above the box (`MentionPopover`).
        .overlay(alignment: .topLeading) {
            MentionPopover(matches: matches, highlighted: highlighted, hovered: hovered,
                           width: listWidth, showsPreview: showsPreview, scrollTarget: keyboardRow,
                           context: hoverContext(),
                           hover: { row in
                               hovered = row
                               if let row { highlighted = row; keyboardRow = nil }
                           },
                           choose: { choose($0) })
        }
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
        // A drawing on the part was just made: the caret comes here.
        .onChange(of: model.composerFocusTick) { editor.focus() }
        // Edit on a sent message: its sentence comes back here, pills and all.
        .onChange(of: model.promptToEdit) { _, draft in
            guard let draft else { return }
            editor.load(SentSentence.attributed(draft.text, mentions: draft.mentions))
            editor.focus()
            model.promptToEdit = nil
        }
        // A card on the project shelf: its pill goes in at the caret.
        .onChange(of: model.pendingMention) { _, mention in
            guard let mention else { return }
            editor.insertAtCaret(mention, label: mention.label(among: candidates))
            editor.focus()
            model.pendingMention = nil
        }
        // Hand the caret back when a run ends.

        .onChange(of: isWorking) { _, working in if !working { editor.focus() } }
        // A part or file belongs to the design and project it was picked in, so
        // in another design the pill goes back to being its name.
        .onChange(of: model.selection) { editor.flattenPills(); editor.focus() }
        // A photo pill points at the attached photo: gone when it is.
        .onChange(of: model.currentAttachment) { _, now in
            editor.removePhotoPills(except: now.map { URL(fileURLWithPath: $0).lastPathComponent })
        }
        // A marked render is a page of the drawing that goes with this message:
        // when one is taken away the pages after it are renumbered, so a pill
        // for it would point at the wrong picture. The words stay.
        .onChange(of: model.sheetCanvases.map(\.id)) { before, now in
            if !Set(before).isSubset(of: Set(now)) { editor.flattenMarked() }
        }
        // Naming a marked render changes what `@` calls it, so a pill for it
        // would no longer be the name of anything: it goes back to words.
        .onChange(of: model.sheetCanvases.map(\.title)) { editor.flattenMarked() }
        // Searching takes the keyboard; closing the search gives it back.
        .onChange(of: model.searchActive) { _, active in
            if active { editor.blur() } else { editor.focus() }
        }
    }

    /// This design is running and not waiting on the user.
    private var isWorking: Bool {
        guard let live = model.design(designID) ?? model.selected else { return false }
        return model.busySession == live.id && live.status != .waiting
    }

    private func send() {
        // Return while a run is going keeps the sentence; the button is Stop then.
        // A drawing is something to send on its own: draw, then Return.
        let drawn = !model.currentCanvases.isEmpty
        guard !editor.isEmpty || drawn, !isWorking else { return }
        let sentence = editor.serialized()
        model.send(sentence.text.isEmpty ? "See my drawing." : sentence.text, mentions: sentence.mentions)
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
        MentionContext(project: model.composerProject?.url, mesh: model.latestMesh, photo: model.currentAttachment,
                       drawings: model.sheetCanvases)
    }

    /// An image file dropped on the sentence: it becomes the reference photo,
    /// and a pill marks where in the sentence it was put.
    private func dropped(_ url: URL, at offset: Int) {
        if model.currentAttachment != url.path { model.setAttachment(url.path) }
        editor.insertPhoto(named: url.lastPathComponent, at: offset)
    }

    // MARK: @ mentions

    /// What `@` can refer to here: the design's parts, then its project's files.
    private var candidates: [Mention] {
        // A note is listed by its title; its plain file entry is left out.
        let notes = model.mentionableNotes
        let noted = Set(notes.map(\.name))
        return model.mentionableParts + model.mentionableComponents + model.mentionableBoards
            + model.mentionableRenders + notes + files.filter { !($0.kind == .file && noted.contains($0.name)) }
    }

    /// The `@` being typed, unless Escape closed it.
    private var query: MentionText.Query? {
        guard let caret = editor.caret,
              let found = MentionText.activeQuery(in: editor.plain, caret: caret),
              found.start != dismissedAt else { return nil }
        return found
    }

    private var matches: [Mention] {
        guard let query else { return [] }
        return MentionText.rank(candidates, query: query.text, limit: MentionList.limit)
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
        model.requestWorkspace(project)   // its notes, by title
        Task {
            let listed = await Task.detached { ProjectFiles.list(root: url) }.value
            if filesFor == project.path { files = listed }
        }
    }

    private func moveHighlight(_ step: Int) -> Bool {
        guard !matches.isEmpty else { return false }
        highlighted = (highlighted + step + matches.count) % matches.count
        keyboardRow = highlighted
        hovered = nil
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

/// The `@` list and the preview of the row under the pointer, as the
/// composer lays them over its top edge. The list floats over the chat, its
/// bottom 8 pt above the box, as Claude Code's does, and the box keeps its size.
///
/// It hangs from a line of no height along the box's top edge, bottom first,
/// so it can only grow upward. An alignment guide on the list
/// (`$0[.bottom] + 8`) was ignored inside the `if` in the app, though not in an
/// offscreen render without one: the list sat inside the box over the
/// sentence, and being top-anchored, the preview beside it (taller,
/// bottom-aligned) pushed it down from under the pointer, the preview closed,
/// the list jumped back, and so on.
struct MentionPopover: View {
    let matches: [Mention]
    let highlighted: Int
    let hovered: Int?
    let width: CGFloat
    let showsPreview: Bool
    var scrollTarget: Int? = nil
    let context: MentionContext
    let hover: (Int?) -> Void
    let choose: (Mention) -> Void

    static let gap: CGFloat = 8

    var body: some View {
        ZStack(alignment: .bottomLeading) {
            if !matches.isEmpty {
                HStack(alignment: .bottom, spacing: Self.gap) {
                    MentionList(matches: matches, highlighted: highlighted, width: width,
                                scrollTarget: scrollTarget, hover: hover, choose: choose)
                        .frame(width: width)
                    if let hovered, matches.indices.contains(hovered), showsPreview {
                        MentionPreview(mention: matches[hovered], context: context)
                            .padding(10)
                            .mentionCard()
                            .transition(.opacity)
                            .allowsHitTesting(false)
                    }
                }
                .padding(.bottom, Self.gap)
            }
        }
        .frame(height: 0, alignment: .bottomLeading)
    }
}

/// The list that floats above the box on `@`, drawn as Claude Code's is: a
/// card of rows, each an outlined icon, the name, and where it is in grey,
/// the highlighted row filled in grey. Clicking a row picks it, as Return does;
/// the pointer over a row takes the highlight, as the arrow keys do, and the
/// composer shows that row's preview beside the card.
struct MentionList: View {
    let matches: [Mention]
    let highlighted: Int
    /// The card's width, from `width(for:)`: a row wider than it is cut short
    /// and says the whole of itself when the pointer rests on it.
    let width: CGFloat
    /// The row the arrow keys moved to, scrolled into sight. Nil when the
    /// pointer moved the highlight: scrolling then would slide the rows under
    /// the pointer and hand the highlight to another row.
    var scrollTarget: Int? = nil
    /// The pointer is over this row, or (nil) has left the list.
    let hover: (Int?) -> Void
    let choose: (Mention) -> Void

    /// How many matches the list holds; it scrolls past `visibleRows`.
    nonisolated static let limit = 40
    nonisolated static let visibleRows = 9
    nonisolated static let rowHeight: CGFloat = 32
    nonisolated static let inset: CGFloat = 6
    /// A row's own side padding, inside the card's `inset`. The icon starts
    /// `inset + rowPadding` from the card's left edge, and the longest row's
    /// text ends the same distance from its right edge.
    nonisolated static let rowPadding: CGFloat = 10
    nonisolated static let iconWidth: CGFloat = 18
    nonisolated static let gap: CGFloat = 10
    nonisolated static let fontSize: CGFloat = 14
    /// The widest the card grows; a longer row is cut short.
    nonisolated static let maxWidth: CGFloat = 420
    nonisolated static let minWidth: CGFloat = 160

    /// The least of a row's folder or component worth showing; with less room
    /// than this it is left out, rather than shown as a letter or two.
    nonisolated static let minDetail: CGFloat = 48

    nonisolated private static func measure(_ text: String) -> CGFloat {
        ceil((text as NSString).size(withAttributes: [.font: NSFont.systemFont(ofSize: fontSize)]).width)
    }

    /// The width of one row's icon and name.
    nonisolated static func nameWidth(_ mention: Mention, among matches: [Mention]) -> CGFloat {
        iconWidth + gap + measure(mention.label(among: matches))
    }

    /// The width of one row's icon and words, unshortened.
    nonisolated static func rowWidth(_ mention: Mention, among matches: [Mention]) -> CGFloat {
        var width = nameWidth(mention, among: matches)
        if !mention.detail.isEmpty { width += gap + measure(mention.detail) }
        return width
    }

    /// Whether a row's grey folder or component is drawn in a card this wide:
    /// not when the name leaves less than `minDetail` for it.
    nonisolated static func showsDetail(_ mention: Mention, among matches: [Mention], width: CGFloat) -> Bool {
        guard !mention.detail.isEmpty else { return false }
        let room = width - 2 * (rowPadding + inset)
        return nameWidth(mention, among: matches) + gap + min(minDetail, measure(mention.detail)) <= room
    }

    /// The card's width: the longest row with the same space either side,
    /// within `minWidth...maxWidth`.
    nonisolated static func width(for matches: [Mention]) -> CGFloat {
        let widest = matches.map { rowWidth($0, among: matches) }.max() ?? 0
        return min(max(widest + 2 * (rowPadding + inset), minWidth), maxWidth)
    }

    /// Whether the row is cut short in a card this wide.
    nonisolated static func isCut(_ mention: Mention, among matches: [Mention], width: CGFloat) -> Bool {
        rowWidth(mention, among: matches) + 2 * (rowPadding + inset) > width + 0.5
    }

    private var height: CGFloat {
        CGFloat(min(matches.count, Self.visibleRows)) * Self.rowHeight + Self.inset * 2
    }

    var body: some View {
        ScrollViewReader { proxy in
            ScrollView(.vertical) {
                VStack(alignment: .leading, spacing: 0) {
                    ForEach(Array(matches.enumerated()), id: \.element.id) { row, mention in
                        Button { choose(mention) } label: {
                            MentionRow(mention: mention, label: mention.label(among: matches),
                                       showsDetail: Self.showsDetail(mention, among: matches, width: width),
                                       highlighted: row == highlighted)
                        }
                        .buttonStyle(.plain)
                        .id(row)
                        .onHover { inside in if inside { hover(row) } }
                        // A row cut short says all of itself under the pointer.
                        .help(Self.isCut(mention, among: matches, width: width) ? mention.fullText : "")
                        .accessibilityLabel("\(mention.kind.rawValue) \(mention.name)")
                        .accessibilityAddTraits(row == highlighted ? .isSelected : [])
                    }
                }
                .padding(Self.inset)
            }
            .scrollIndicators(.never)
            .scrollBounceBehavior(.basedOnSize)
            .frame(height: height)
            // The arrow keys can walk past the rows in sight.
            .onChange(of: scrollTarget) { _, row in if let row { proxy.scrollTo(row) } }
        }
        .onHover { inside in if !inside { hover(nil) } }
        .mentionCard()
    }
}

/// One row of the `@` list.
struct MentionRow: View {
    let mention: Mention
    let label: String
    var showsDetail = true
    let highlighted: Bool

    var body: some View {
        // No trailing Spacer: the stack's spacing would put a gap before it
        // that `MentionList.width(for:)` does not count, and cut the longest row.
        HStack(spacing: MentionList.gap) {
            Image(systemName: mention.symbol)
                .font(.system(size: 14, weight: .regular))
                .frame(width: MentionList.iconWidth)
                .foregroundStyle(.primary.opacity(0.75))
            Text(label)
                .foregroundStyle(.primary)
                .lineLimit(1)
                .truncationMode(.tail)
                .layoutPriority(1)
            if showsDetail {
                Text(mention.detail)
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
                    .truncationMode(.head)
            }
        }
        .font(.system(size: MentionList.fontSize))
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.horizontal, MentionList.rowPadding)
        .frame(height: MentionList.rowHeight)
        .contentShape(.rect)
        .background(highlighted ? Color.primary.opacity(0.08) : .clear, in: .rect(cornerRadius: 8))
    }
}

extension View {
    /// The `@` list's card and its preview's: the box's own ground, a hairline
    /// edge and a soft shadow, so it reads as floating over the chat.
    func mentionCard() -> some View {
        background(Ground.raised, in: .rect(cornerRadius: 14))
            .overlay(RoundedRectangle(cornerRadius: 14).strokeBorder(Ground.line, lineWidth: 0.5))
            .clipShape(.rect(cornerRadius: 14))
            .shadow(color: .black.opacity(0.14), radius: 18, y: 6)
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
                .font(.system(size: 15, weight: .semibold))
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

    /// The shelf is up (`ShelfDrawer`).
    @State private var shelfOpen = false

    /// How tall the shelf is when it is up.
    private func shelfHeight(_ proxy: GeometryProxy) -> CGFloat {
        min(420, proxy.size.height * 0.55)
    }

    /// The message box sits a little below the upper third. What the project
    /// shares (PROJECT_WORKSPACE.md, 2) is behind an arrow at the bottom
    /// middle: the screen is the project's front door before the first
    /// message, and stays one box and a heading until the arrow is clicked,
    /// when the shelf comes up under it and the box makes room.
    var body: some View {
        GeometryReader { proxy in
            ZStack(alignment: .bottom) {
                ScrollView {
                    VStack(spacing: 0) {
                        Spacer(minLength: 0).frame(height: topGap(proxy))
                        Text(heading)
                            .multilineTextAlignment(.center)
                            .font(.system(size: 30, weight: .regular))
                            .padding(.bottom, 22)
                        // The branch, a pill between the heading and the box.
                        BranchRow(working: model.busySession != nil, centered: true)
                        VStack(spacing: 10) {
                            StatusBanner()
                            Composer(placeholder: model.draftChatKind == "component"
                                     ? "Name a part you use: a board, a device, a screw"
                                     : "Describe a part")
                        }
                        Spacer(minLength: 0).frame(height: 60)
                    }
                    .padding(.leading, ChatMargins.side)
                    .padding(.trailing, ChatMargins.trailing(model.designPlacement.placement))
                    .frame(maxWidth: columnWidth)
                    .frame(maxWidth: .infinity)
                    .frame(minHeight: proxy.size.height, alignment: .top)
                }
                .scrollIndicators(.never)
                if let project = model.draftProjectValue {
                    ShelfDrawer(project: project, height: shelfHeight(proxy), open: $shelfOpen)
                }
            }
        }
    }

    /// Space above the heading: the usual third of the screen, less what the
    /// shelf takes when it is up so the box stays in sight over it.
    private func topGap(_ proxy: GeometryProxy) -> CGFloat {
        let usual = max(40, proxy.size.height * 0.32)
        guard shelfOpen, model.draftProjectValue != nil else { return usual }
        return min(usual, max(24, proxy.size.height - shelfHeight(proxy) - 300))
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
