import Foundation

// @-mentions in the message box.
//
// Typing `@` opens a list of what the message can point at: the parts of the
// design as it stands, and the files and folders of its project. Picking one
// writes `@name` into the text, so the message still reads as a sentence, and
// the app sends what each `@name` refers to alongside it (`mentions.py` turns
// that into text for the lead). Everything here is pure: strings in, strings
// out, so it is tested without a screen.

/// One thing an `@` can refer to.
struct Mention: Identifiable, Hashable {
    enum Kind: String { case part, file, folder }

    var kind: Kind
    /// A part's name, or a file's or folder's path relative to the project.
    var name: String

    var id: String { "\(kind.rawValue):\(name)" }

    /// A part's name, or a file's or folder's own name, extension and all.
    var title: String {
        kind == .part ? name : (name as NSString).lastPathComponent
    }

    /// What is shown for it: the name, without the file type — the icon says
    /// what kind it is — unless another entry shown with it would then read
    /// the same (`bracket.step` beside `bracket.png`).
    func label(among others: [Mention]) -> String {
        guard kind == .file else { return title }
        let stem = (title as NSString).deletingPathExtension
        let clash = others.contains {
            $0.id != id && $0.kind == .file && ($0.title as NSString).deletingPathExtension == stem
        }
        return clash || stem.isEmpty ? title : stem
    }

    /// What the list shows small: the folder a file is in, or the part's
    /// component.
    var detail: String {
        switch kind {
        case .part: component ?? ""
        case .file, .folder: (name as NSString).deletingLastPathComponent
        }
    }

    /// The component a part is filed in, when it is in one.
    var component: String?

    var symbol: String {
        switch kind {
        case .part: "cube"
        case .folder: "folder"
        case .file: Self.fileSymbol(name)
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
        kind == .part ? ["kind": "part", "name": name] : ["kind": kind.rawValue, "path": name]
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

    /// How many characters of *text* come before *index*, or nil when the index
    /// is not one of its own. The selection and the text are separate values
    /// and SwiftUI updates one before the other, so for a moment the caret can
    /// be an index into the text as it WAS — past the end of the text as it is.
    /// Measuring that traps, which is how typing `@` closed the app.
    static func caretOffset(_ index: String.Index, in text: String) -> Int? {
        guard index >= text.startIndex, index <= text.endIndex else { return nil }
        return text.distance(from: text.startIndex, to: index)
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
            if c == "\n" { return nil }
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

    /// The text with the `@` being typed taken out, and where the caret goes.
    /// Picking an entry does not write its name into the message: it becomes a
    /// chip above the box, so the `@query` is removed rather than replaced. A
    /// space on both sides of it would leave two, so one goes.
    static func remove(_ query: Query, from text: String, caret: Int) -> (text: String, caret: Int) {
        var chars = Array(text)
        let end = min(max(caret, query.start), chars.count)
        chars.removeSubrange(query.start..<end)
        let at = query.start
        let before = at > 0 ? chars[at - 1] : nil
        if at < chars.count, chars[at] == " ", before == " " || before == nil { chars.remove(at: at) }
        return (String(chars), at)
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

    /// Every `@token` in the text, as written, in order. A token is `@"..."` or
    /// `@` and the run of non-space characters after it, and only counts at
    /// the start or after whitespace.
    static func tokens(in text: String) -> [(range: Range<String.Index>, name: String)] {
        var found: [(Range<String.Index>, String)] = []
        var i = text.startIndex
        while i < text.endIndex {
            guard text[i] == "@", i == text.startIndex || text[text.index(before: i)].isWhitespace else {
                i = text.index(after: i)
                continue
            }
            let after = text.index(after: i)
            if after < text.endIndex, text[after] == "\"",
               let close = text[text.index(after: after)...].firstIndex(of: "\"") {
                let end = text.index(after: close)
                found.append((i..<end, String(text[text.index(after: after)..<close])))
                i = end
                continue
            }
            var end = after
            while end < text.endIndex, !text[end].isWhitespace { end = text.index(after: end) }
            found.append((i..<end, String(text[after..<end])))
            i = end
        }
        return found
    }

    /// The candidates the text actually refers to. A token that names nothing
    /// is left as plain text, and trailing punctuation is forgiven
    /// (`see @base.`), because the sentence goes on after a mention.
    static func referenced(in text: String, among candidates: [Mention]) -> [Mention] {
        var byName: [String: Mention] = [:]
        // Parts win a clash with a file of the same name.
        for m in candidates.sorted(by: { $0.kind != .part && $1.kind == .part }) { byName[m.name] = m }
        var out: [Mention] = []
        for token in tokens(in: text) {
            var name = token.name
            while !name.isEmpty {
                if let m = byName[name] {
                    if !out.contains(m) { out.append(m) }
                    break
                }
                guard let last = name.last, ",.;:!?)]}".contains(last) else { break }
                name.removeLast()
            }
        }
        return out
    }
}

enum ProjectFiles {
    /// Folders never worth offering: what a tool wrote, not what the user made.
    nonisolated static let skipped: Set<String> = [
        "node_modules", "__pycache__", ".git", "venv", ".venv", "build", "dist",
        "DerivedData", "self_correction_logs", "Pods",
    ]
    /// A folder an earlier version exported a run into, straight inside the
    /// project: the run id then the request. Athena's own working papers, not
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
