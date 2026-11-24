import Foundation

// @-mentions in the message box.
//
// Typing `@` opens a list of what the message can point at: the parts of the
// design as it stands, the marked renders drawn for this message, and the
// files and folders of its project. Picking one
// puts a pill into the sentence at the cursor, so it can sit mid-sentence where
// it gives the context ("make @Lid thinner than @Base"), and the reference
// photo from the + button can be dragged into the sentence the same way.
//
// What is sent is the sentence with each pill written out in place as
// `[kind name]`, and a list of what the pills are (`mentions.py` turns that
// into text for the lead, led by the same `[kind name]`, so the lead can match
// the two). Everything here is pure: strings in, strings out, so it is tested
// without a screen.

/// One thing an `@` can refer to.
nonisolated struct Mention: Identifiable, Hashable {
    enum Kind: String { case part, file, folder, photo, marked, board, component }

    var kind: Kind
    /// A part's name, a file's or folder's path relative to the project, or a
    /// photo's file name.
    var name: String

    var id: String { "\(kind.rawValue):\(name)" }

    /// A part's name, or a file's or folder's own name, extension and all. A
    /// marked render is "Marked render 2", though it is written `[marked render 2]`.
    var title: String {
        switch kind {
        case .part, .photo, .board, .component: name
        case .marked: markedNumber != nil ? "Marked " + name : name
        case .file: noteTitle ?? (name as NSString).lastPathComponent
        case .folder: (name as NSString).lastPathComponent
        }
    }

    /// The marked render a mention points at, when it is called by its number:
    /// the n-th picture of the drawing that goes with the message (the caption
    /// `VIEW n` on its sheet), 1 for the first. Nil for anything else, and for
    /// a render the user has named (it is then called by that name).
    var markedNumber: Int? {
        guard kind == .marked, name.hasPrefix("render "), let n = Int(name.dropFirst("render ".count)) else { return nil }
        return n > 0 ? n : nil
    }

    /// A marked render: by the name the user gave it, else by its number.
    static func marked(_ number: Int, title: String = "") -> Mention {
        let given = title.trimmingCharacters(in: .whitespacesAndNewlines)
        return Mention(kind: .marked, name: given.isEmpty ? "render \(number)" : given)
    }

    /// How it is written into the sentence that is sent: `[part Lid]`,
    /// `[file notes/spec.md]`, `[photo ref.png]`. `mentions.py`'s `token` is the
    /// same spelling, and a test reads both so they cannot drift apart.
    var inlineToken: String { "[\(kind.rawValue) \(name)]" }

    /// What is shown for it: the name, without the file type — the icon says
    /// what kind it is — unless another entry shown with it would then read
    /// the same (`bracket.step` beside `bracket.png`).
    func label(among others: [Mention]) -> String {
        if noteTitle != nil { return title }
        guard kind == .file || kind == .photo else { return title }
        let stem = (title as NSString).deletingPathExtension
        let clash = others.contains {
            $0.id != id && ($0.kind == .file || $0.kind == .photo)
                && ($0.title as NSString).deletingPathExtension == stem
        }
        return clash || stem.isEmpty ? title : stem
    }

    /// What the list shows small: the folder a file is in, or the part's
    /// component.
    var detail: String {
        switch kind {
        case .part: component ?? ""
        case .photo, .marked: ""
        case .board: "Board"
        case .component: "Component"
        case .file, .folder: (name as NSString).deletingLastPathComponent
        }
    }

    /// All of it, for a row too long to show whole: a file's or folder's path
    /// in the project, a part with its component.
    var fullText: String {
        switch kind {
        case .part: component.map { "\(name) · \($0)" } ?? name
        case .photo, .marked, .board, .component: title
        case .file, .folder: name
        }
    }

    /// The component a part is filed in, when it is in one.
    var component: String?

    /// A project's markdown note (a `.md` file) is offered by its title, the
    /// first heading ("Style guide"), not its file name. It is still the file:
    /// the same `[file notes/style.md]` is sent, so `mentions.py` reads it as
    /// it does any file. Not part of `id`, and not kept by `Wire`.
    var noteTitle: String?

    /// A markdown note of the project, by its title.
    static func note(path: String, title: String) -> Mention {
        let shown = title.trimmingCharacters(in: .whitespacesAndNewlines)
        return Mention(kind: .file, name: path, noteTitle: shown.isEmpty ? nil : shown)
    }

    var symbol: String {
        switch kind {
        case .part: "cube"
        case .photo: "photo"
        case .marked: "scribble"
        case .board: "scribble.variable"
        case .component: "shippingbox"
        case .folder: "folder"
        case .file: noteTitle != nil ? "note.text" : Self.fileSymbol(name)
        }
    }

    /// What a sent message remembers of a mention: enough to draw it.
    struct Wire: Codable, Hashable {
        var kind: String
        var name: String
        init(_ mention: Mention) { kind = mention.kind.rawValue; name = mention.name }
        var mention: Mention { Mention(kind: Kind(rawValue: kind) ?? .file, name: name) }
    }

    /// The bridge's `mentions` entry.
    var wire: [String: String] {
        kind == .part || kind == .photo || kind == .marked || kind == .board || kind == .component ? ["kind": kind.rawValue, "name": name]
            : ["kind": kind.rawValue, "path": name]
    }

    nonisolated static func fileSymbol(_ path: String) -> String {
        switch (path as NSString).pathExtension.lowercased() {
        case "png", "jpg", "jpeg", "gif", "webp", "bmp", "heic": "photo"
        case "step", "stp", "stl", "obj", "3mf", "f3d", "iges", "igs", "dxf", "dwg", "fcstd": "cube.transparent"
        default: "doc.text"
        }
    }
}

enum MentionText {
    /// The `@` being typed: where it starts, and what follows it.
    struct Query: Equatable {
        /// The offset of the `@` in the text.
        var start: Int
        /// What has been typed after it, without a leading quote.
        var text: String
    }

    /// The `@` the caret is at the end of, if it is one being typed. An `@` only
    /// counts at the start of the text or after whitespace — `a@b.com` is an
    /// address, not a mention — and ends at whitespace unless it was quoted.
    static func activeQuery(in text: String, caret: Int) -> Query? {
        let chars = Array(text)
        guard caret >= 0, caret <= chars.count else { return nil }
        var i = caret - 1
        while i >= 0 {
            let c = chars[i]
            if c == "@" { break }
            if c == "\n" || c == "\u{FFFC}" { return nil }
            i -= 1
        }
        guard i >= 0 else { return nil }
        if i > 0, !chars[i - 1].isWhitespace { return nil }
        var body = String(chars[(i + 1)..<caret])
        if body.hasPrefix("\"") {
            body.removeFirst()
            if body.contains("\"") { return nil }
        } else if body.contains(where: \.isWhitespace) {
            return nil
        }
        return Query(start: i, text: body)
    }

    /// Where the editor's own offsets sit in a string, and back. The text view
    /// counts UTF-16 units and the query code counts Characters, and they differ
    /// for an emoji or an accent; both directions refuse an offset that is not
    /// in the text rather than trap on it: the text view's offset can be from the
    /// text as it was a moment ago, and measuring that crashed the app once.
    static func characterOffset(utf16 location: Int, in text: String) -> Int? {
        guard location >= 0, location <= text.utf16.count else { return nil }
        let index = String.Index(utf16Offset: location, in: text)
        return text.distance(from: text.startIndex, to: index)
    }

    /// The UTF-16 range of the Characters `start..<end` of *text*.
    static func utf16Range(characters start: Int, _ end: Int, in text: String) -> NSRange? {
        let count = text.count
        guard start >= 0, start <= end, end <= count else { return nil }
        let lower = text.index(text.startIndex, offsetBy: start)
        let upper = text.index(text.startIndex, offsetBy: end)
        return NSRange(lower..<upper, in: text)
    }

    /// The candidates the query matches, best first. Names that start with
    /// what was typed come before names that contain it, before paths that
    /// contain it, before letters found in order; a part beats a file on a tie,
    /// and a shallower path beats a deeper one.
    static func rank(_ candidates: [Mention], query: String, limit: Int = 8) -> [Mention] {
        let needle = query.lowercased()
        func score(_ m: Mention) -> Int? {
            if needle.isEmpty { return 0 }
            let title = m.title.lowercased(), path = m.name.lowercased()
            if title.hasPrefix(needle) { return 0 }
            if title.contains(needle) { return 1 }
            if path.contains(needle) { return 2 }
            return inOrder(needle, in: title) ? 3 : nil
        }
        let scored = candidates.compactMap { m in score(m).map { (m, $0) } }
        return scored.sorted { a, b in
            if a.1 != b.1 { return a.1 < b.1 }
            if (a.0.kind == .part) != (b.0.kind == .part) { return a.0.kind == .part }
            let depthA = a.0.name.filter { $0 == "/" }.count, depthB = b.0.name.filter { $0 == "/" }.count
            if depthA != depthB { return depthA < depthB }
            return a.0.name.localizedStandardCompare(b.0.name) == .orderedAscending
        }
        .prefix(limit).map(\.0)
    }

    private static func inOrder(_ needle: String, in haystack: String) -> Bool {
        var rest = needle[...]
        for c in haystack where c == rest.first {
            rest.removeFirst()
            if rest.isEmpty { return true }
        }
        return rest.isEmpty
    }

    /// A sent message, cut at its `[kind name]` references: the words, and each
    /// reference in place, so the bubble can draw a pill where the user put one.
    enum Segment: Equatable {
        case text(String)
        case mention(Mention)
    }

    /// Only references the message actually recorded (*mentions*) are cut out,
    /// so a `[file x]` the user typed by hand stays words. Longer tokens are
    /// tried first, so `[file a.step]` is never read as `[file a]`.
    static func segments(in text: String, mentions: [Mention]) -> [Segment] {
        let known = mentions.sorted { $0.inlineToken.count > $1.inlineToken.count }
        guard !known.isEmpty else { return text.isEmpty ? [] : [.text(text)] }
        var out: [Segment] = []
        var words = ""
        var i = text.startIndex
        while i < text.endIndex {
            if text[i] == "[", let hit = known.first(where: { text[i...].hasPrefix($0.inlineToken) }) {
                if !words.isEmpty { out.append(.text(words)); words = "" }
                out.append(.mention(hit))
                i = text.index(i, offsetBy: hit.inlineToken.count)
            } else {
                words.append(text[i])
                i = text.index(after: i)
            }
        }
        if !words.isEmpty { out.append(.text(words)) }
        return out
    }

    /// The message as plain words, each reference as its name: for the name a
    /// new design is given, and for an answer to a question, which carries no
    /// attachments.
    static func plain(_ text: String, mentions: [Mention]) -> String {
        segments(in: text, mentions: mentions).map {
            switch $0 {
            case .text(let words): words
            case .mention(let mention): mention.label(among: mentions)
            }
        }.joined()
    }
}

enum ProjectFiles {
    /// Folders never worth offering: what a tool wrote, not what the user made.
    nonisolated static let skipped: Set<String> = [
        "node_modules", "__pycache__", ".git", "venv", ".venv", "build", "dist",
        "DerivedData", "self_correction_logs", "Pods",
    ]
    /// A folder an earlier version exported a run into, straight inside the
    /// project: the run id then the request. Intuition CAD's own working papers, not
    /// the person's files, so never offered. Exports now go into the hidden
    /// `.athena` folder, which the hidden-file rule already leaves out. The
    /// same pattern as `projects.py`'s `_RUN_FOLDER`; a test reads both.
    nonisolated static let runFolderPattern = #"^\d{8}_\d{6}( .*)?(\(\d+\))?$"#

    nonisolated static func isRunFolder(_ name: String) -> Bool {
        name.range(of: runFolderPattern, options: .regularExpression) != nil
    }

    nonisolated static let maxDepth = 4
    nonisolated static let maxEntries = 1500

    /// The files and folders in a project, as paths relative to it, breadth
    /// first so a big folder cannot crowd out the top level. Hidden files and
    /// the folders above are left out; a folder that cannot be read is skipped.
    nonisolated static func list(root: URL) -> [Mention] {
        var out: [Mention] = []
        var level = [(url: root, path: "")]
        let fm = FileManager.default
        for _ in 0..<maxDepth {
            var next: [(url: URL, path: String)] = []
            for dir in level {
                let entries = (try? fm.contentsOfDirectory(
                    at: dir.url, includingPropertiesForKeys: [.isDirectoryKey],
                    options: [.skipsHiddenFiles])) ?? []
                for url in entries.sorted(by: { $0.lastPathComponent.localizedStandardCompare($1.lastPathComponent) == .orderedAscending }) {
                    let name = url.lastPathComponent
                    let isDirectory = (try? url.resourceValues(forKeys: [.isDirectoryKey]).isDirectory) ?? false
                    let path = dir.path.isEmpty ? name : "\(dir.path)/\(name)"
                    if isDirectory {
                        if skipped.contains(name) || isRunFolder(name) { continue }
                        out.append(Mention(kind: .folder, name: path))
                        next.append((url, path))
                    } else {
                        out.append(Mention(kind: .file, name: path))
                    }
                    if out.count >= maxEntries { return out }
                }
            }
            level = next
        }
        return out
    }
}
